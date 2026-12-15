// Auth callback for the dashboard: the one piece of code that runs on AWS.
//
// Cognito sends the browser here with ?code=... after a Google sign-in. This
//   1. swaps that code for tokens      (needs the client secret, so it cannot live in the page)
//   2. verifies the id token itself    (signature, issuer, audience, expiry)
//   3. records the visit in DynamoDB   (only if USER_TABLE is set; see phase C)
//   4. mints CloudFront signed cookies (what actually unlocks the site)
//   5. redirects to the dashboard
//
// It also sets one more cookie, `tsess`: who you are and whether you are an editor, signed with
// SESSION_SECRET. The EXIT TRADE function (UI/exit_trade/exits.mjs, a separate Lambda) reads it.
// It lives in its own function so that nothing it does can break sign-in, and so that it never
// holds the Cognito client secret or the CloudFront private key.
//
// No dependencies: node:crypto verifies RS256 and signs the CloudFront policy, fetch is
// global on the Node 20+ runtime, and the DynamoDB client is bundled with it. So this file
// pastes straight into the Lambda console editor with nothing to build.
//
// Read docs/AWS_HOSTING.md for how it sits behind CloudFront.

import { createPublicKey, createVerify, createSign, createHmac } from "node:crypto";
import { DynamoDBClient, UpdateItemCommand, PutItemCommand } from "@aws-sdk/client-dynamodb";

const {
  COGNITO_DOMAIN,          // https://<prefix>.auth.<region>.amazoncognito.com
  CLIENT_ID,
  CLIENT_SECRET,           // set in the console, never in the repo
  REDIRECT_URI,            // https://<dist>.cloudfront.net/auth/callback
  USER_POOL_ID,            // eu-north-1_xxxxxxxxx
  SITE_URL,                // https://<dist>.cloudfront.net
  CF_KEY_PAIR_ID,          // the CloudFront public key id, K...
  CF_PRIVATE_KEY: CF_PRIVATE_KEY_RAW,   // the matching private key, PEM (see below)
  USER_TABLE,              // optional: leave unset until phase C
  COOKIE_HOURS = "8",      // how long a session lasts; also the visit-counting interval
  AWS_REGION,
  SESSION_SECRET,          // random string shared with the exits Lambda; unset = no tsess cookie
  EDITOR_GROUP = "editors",   // the Cognito group whose members may close trades
} = process.env;

// The Lambda console's environment-variable field is a single line, so a PEM has to be
// pasted with literal \n in place of its newlines. Accept either form.
const CF_PRIVATE_KEY = (CF_PRIVATE_KEY_RAW || "").replace(/\\n/g, "\n");

const ISSUER = `https://cognito-idp.${AWS_REGION}.amazonaws.com/${USER_POOL_ID}`;
const ddb = USER_TABLE ? new DynamoDBClient({}) : null;

// ---------------------------------------------------------------- id token

let jwksCache = null;   // module scope: survives between invocations on a warm container

async function publicKeyFor(kid) {
  if (!jwksCache || !jwksCache[kid]) {
    const res = await fetch(`${ISSUER}/.well-known/jwks.json`);
    if (!res.ok) throw new Error(`jwks fetch failed: ${res.status}`);
    const { keys } = await res.json();
    jwksCache = Object.fromEntries(keys.map(k => [k.kid, k]));
  }
  const jwk = jwksCache[kid];
  if (!jwk) throw new Error("unknown signing key");
  return createPublicKey({ key: jwk, format: "jwk" });
}

const b64url = s => Buffer.from(s.replace(/-/g, "+").replace(/_/g, "/"), "base64");

async function verifyIdToken(token) {
  const [h, p, sig] = String(token).split(".");
  if (!h || !p || !sig) throw new Error("malformed token");

  const header = JSON.parse(b64url(h));
  if (header.alg !== "RS256") throw new Error(`unexpected alg ${header.alg}`);

  const ok = createVerify("RSA-SHA256")
    .update(`${h}.${p}`)
    .verify(await publicKeyFor(header.kid), b64url(sig));
  if (!ok) throw new Error("bad signature");

  const claims = JSON.parse(b64url(p));
  // Checking these is the whole point: a valid signature on someone else's token, or on an
  // expired one, is still not a sign-in to this app.
  if (claims.iss !== ISSUER) throw new Error("wrong issuer");
  if (claims.aud !== CLIENT_ID) throw new Error("wrong audience");
  if (claims.token_use !== "id") throw new Error("not an id token");
  if (claims.exp * 1000 < Date.now()) throw new Error("expired");
  return claims;
}

// ------------------------------------------------------- cloudfront cookies

// CloudFront wants its own base64 alphabet, and RSA-SHA1 specifically.
const cfB64 = buf => buf.toString("base64").replace(/\+/g, "-").replace(/=/g, "_").replace(/\//g, "~");

function signedCookies(expiresAt) {
  const policy = JSON.stringify({
    Statement: [{
      Resource: `${SITE_URL}/*`,
      Condition: { DateLessThan: { "AWS:EpochTime": expiresAt } },
    }],
  });
  const signature = createSign("RSA-SHA1").update(policy).sign(CF_PRIVATE_KEY);
  const attrs = `Path=/; Secure; HttpOnly; SameSite=Lax; Max-Age=${expiresAt - Math.floor(Date.now() / 1000)}`;
  return [
    `CloudFront-Policy=${cfB64(Buffer.from(policy))}; ${attrs}`,
    `CloudFront-Signature=${cfB64(signature)}; ${attrs}`,
    `CloudFront-Key-Pair-Id=${CF_KEY_PAIR_ID}; ${attrs}`,
  ];
}

// ------------------------------------------------------------- visit record

// One item per person, one per day they signed in. active_days only moves when the day item
// is new, so it counts days returned rather than redirects. A failure here must never cost
// someone their sign-in, so the caller swallows it.
async function recordVisit(claims) {
  if (!ddb) return;
  const sub = claims.sub;
  const day = new Date().toISOString().slice(0, 10);
  let firstToday = false;

  try {
    await ddb.send(new PutItemCommand({
      TableName: USER_TABLE,
      Item: {
        PK: { S: `USER#${sub}` },
        SK: { S: `DAY#${day}` },
        ttl: { N: String(Math.floor(Date.now() / 1000) + 400 * 86400) },
      },
      ConditionExpression: "attribute_not_exists(PK)",
    }));
    firstToday = true;
  } catch (e) {
    if (e.name !== "ConditionalCheckFailedException") throw e;
  }

  await ddb.send(new UpdateItemCommand({
    TableName: USER_TABLE,
    Key: { PK: { S: `USER#${sub}` }, SK: { S: "PROFILE" } },
    UpdateExpression:
      "SET email = :e, #n = :n, last_seen = :now, first_seen = if_not_exists(first_seen, :now) " +
      "ADD logins :one" + (firstToday ? ", active_days :one" : ""),
    ExpressionAttributeNames: { "#n": "name" },
    ExpressionAttributeValues: {
      ":e": { S: claims.email || "" },
      ":n": { S: claims.name || claims.given_name || "" },
      ":now": { S: new Date().toISOString() },
      ":one": { N: "1" },
    },
  }));
}

// ----------------------------------------------------------- session cookie

// CloudFront's cookies say "may read the site" but not WHO you are, and the exit routes need
// that. `tsess` carries it, HMAC-signed so it cannot be edited in the browser. Path=/api/exits:
// it is only ever sent to the exit routes. Group membership is read here, at sign-in, so adding
// or removing an editor takes effect at their next sign-in (at most COOKIE_HOURS).
export function makeSession(claims, expiresAt, secret = SESSION_SECRET) {
  const groups = claims["cognito:groups"] || [];
  const body = Buffer.from(JSON.stringify({
    sub: claims.sub, email: claims.email || "", name: claims.given_name || claims.name || "",
    editor: groups.includes(EDITOR_GROUP), exp: expiresAt,
  })).toString("base64url");
  return `${body}.${createHmac("sha256", secret).update(body).digest("base64url")}`;
}

// ------------------------------------------------------------------ handler

const redirect = (to, cookies = []) => ({
  statusCode: 302,
  headers: { Location: to, "Cache-Control": "no-store" },
  cookies,
});

export const handler = async (event) => {
  const q = event.queryStringParameters || {};

  // Cognito reports its own failures here too; send those back to the login page rather than
  // showing a stack trace.
  if (q.error) {
    console.warn("cognito returned an error", q.error, q.error_description);
    return redirect(`${SITE_URL}/login.html?e=${encodeURIComponent(q.error)}`);
  }
  if (!q.code) return redirect(`${SITE_URL}/login.html`);

  try {
    const res = await fetch(`${COGNITO_DOMAIN}/oauth2/token`, {
      method: "POST",
      headers: {
        "Content-Type": "application/x-www-form-urlencoded",
        Authorization: "Basic " + Buffer.from(`${CLIENT_ID}:${CLIENT_SECRET}`).toString("base64"),
      },
      body: new URLSearchParams({
        grant_type: "authorization_code",
        client_id: CLIENT_ID,
        code: q.code,
        redirect_uri: REDIRECT_URI,
      }),
    });
    if (!res.ok) throw new Error(`token endpoint ${res.status}: ${await res.text()}`);

    const { id_token } = await res.json();
    const claims = await verifyIdToken(id_token);

    try {
      await recordVisit(claims);
    } catch (e) {
      console.error("visit not recorded", e);   // never block a sign-in over analytics
    }

    const expiresAt = Math.floor(Date.now() / 1000) + Number(COOKIE_HOURS) * 3600;
    const cookies = signedCookies(expiresAt);
    if (SESSION_SECRET) {
      const age = expiresAt - Math.floor(Date.now() / 1000);
      cookies.push(`tsess=${makeSession(claims, expiresAt)}; Path=/api/exits; Secure; HttpOnly; SameSite=Strict; Max-Age=${age}`);
    }
    console.log(`signed in ${claims.email}`);
    return redirect(`${SITE_URL}/`, cookies);
  } catch (e) {
    console.error("sign-in failed", e);
    return redirect(`${SITE_URL}/login.html?e=signin_failed`);
  }
};
