# How the login works

Written 2026-12-12, after building it. The dashboard is a set of static files on S3 behind
CloudFront, with no server of its own. This describes the one exception: the sign-in, which
is the only part of the system that runs code on AWS.

Placeholders are used throughout for the pool id, client id, domain and distribution. None
of them is a secret, but the repository is public and there is no reason to publish them.
The real values live in `secrets/aws.json`, which is not in git. Credentials — the Cognito
client secret and the CloudFront private key — live only in the Lambda's environment
variables and in `secrets/`, never in a file that is committed.

## The problem it solves

CloudFront is a CDN. It serves files quickly and has no idea who is asking. So the question
is how to let six investors read the dashboard and nobody else, without running a server.

The answer is **signed cookies**. CloudFront can be told: serve this only if the request
carries a cookie containing a permission slip signed by a key I trust. A small Lambda issues
that slip once, after a successful Google sign-in. Every request after that is checked by
CloudFront itself, at the edge, for free.

The alternative — verifying a token on every request — means Lambda@Edge, which runs on
every file and every image and has no free tier. Signed cookies move the whole check to
sign-in time: the function runs once per session, and the dashboard's own requests stay
ordinary cache hits.

## The pieces

| Piece | What it does |
|---|---|
| **Cognito user pool** | holds the identities; talks to Google on our behalf |
| **Google OAuth client** | the actual sign-in; Cognito is registered as its redirect target |
| **Lambda** `UI/aws_auth/index.mjs` | swaps the code for tokens, verifies them, records the visit, mints the cookies |
| **CloudFront key group** | the public half of an RSA key pair; CloudFront checks signatures with it |
| **DynamoDB** | one row per person, one per day they signed in |
| **S3** | the dashboard itself, private, reachable only through CloudFront |

### Why the key pair has two halves

The Lambda holds the **private** key and uses it to sign the permission slip. CloudFront
holds the **public** key and uses it to check the signature. CloudFront can verify a pass
without being able to forge one — so even if its configuration leaked, nobody could mint a
session. It is a wax seal: the private key is the signet ring, the public key is knowing
what the seal looks like.

## The flow

```mermaid
sequenceDiagram
    autonumber
    actor U as Browser
    participant CF as CloudFront
    participant S3 as S3 private bucket
    participant CG as Cognito
    participant GO as Google
    participant LA as Lambda /auth/callback
    participant DB as DynamoDB

    Note over U,CF: 1. Arriving with no cookie
    U->>CF: GET /
    CF-->>U: no signed cookie, 403 rewritten to login.html as 200
    U->>CF: GET /login.html
    CF->>S3: this path needs no cookie
    S3-->>CF: login.html
    CF-->>U: the sign-in page

    Note over U,GO: 2. Proving who you are
    U->>CG: click Continue with Google
    CG->>GO: redirect, carrying Cognito's own redirect URI
    GO-->>U: account chooser and consent
    GO->>CG: POST to /oauth2/idpresponse
    CG-->>U: 302 to /auth/callback?code=...

    Note over U,DB: 3. Turning the code into a session
    U->>CF: GET /auth/callback?code=...
    CF->>LA: /auth/* behaviour, caching disabled
    LA->>CG: POST /oauth2/token, authenticated with the client secret
    CG-->>LA: id_token
    LA->>CG: GET /.well-known/jwks.json
    CG-->>LA: the pool's public signing keys
    Note over LA: verify RS256 signature,<br/>issuer, audience, expiry
    LA->>DB: PutItem DAY#today (if new), UpdateItem PROFILE
    Note over LA: sign a policy with the<br/>CloudFront private key
    LA-->>U: 302 to / plus three CloudFront-* cookies

    Note over U,S3: 4. Every request after that
    U->>CF: GET / with the cookies
    Note over CF: check the signature<br/>with the public key
    CF->>S3: allowed
    S3-->>CF: index.html
    CF-->>U: the dashboard
```

Steps 1 to 3 happen once per session. Step 4 is every request thereafter, and no code of
ours runs in it.

## Which paths need a cookie

CloudFront decides this per path pattern. Getting this wrong is the one way to lock
yourself out, because if the login page itself needs a cookie, nobody can ever obtain one.

| Path | Origin | Signed cookie required |
|---|---|---|
| `/login.html` | S3 | no |
| `/privacy.html` | S3 | no |
| `/auth/*` | Lambda | no |
| everything else, `/api/*` included | S3 | **yes** |

A 403 from the default behaviour is rewritten to `/login.html` with a **200**, so a visitor
without a cookie sees the sign-in page rather than an XML error. The 200 matters: returning
the login page under a 403 would make browsers and crawlers treat it as an error.

## What is stored about a person

Two items per user, both written by the Lambda, both keyed on the Cognito subject id —
never on an email address, so a person can be deleted with one key.

| PK | SK | Holds |
|---|---|---|
| `USER#<sub>` | `PROFILE` | email, name, `logins`, `active_days`, `first_seen`, `last_seen` |
| `USER#<sub>` | `DAY#2026-12-12` | nothing but a `ttl`; expires itself after 400 days |

`active_days` only increments when the day row is newly created, using a conditional write.
So it counts **days the person came back**, not clicks: signing in three times in one
afternoon still counts once.

The session cookie's lifetime is therefore the sampling interval. At the current 8 hours, a
return visit the same evening is not counted separately. Shorten `COOKIE_HOURS` to resolve
more finely, at the cost of more sign-ins.

Answering the usual questions costs one key lookup each, no scan:

- how many people — count the `PROFILE` rows
- how often one person returns — their `active_days`
- who signed in once and never came back — `active_days == 1`
- how long since someone visited — `last_seen`

Recording a visit can fail without costing anyone their sign-in: the write is wrapped and
its error only logged. The practical consequence is that a misconfigured table does not
announce itself — an empty table has to be noticed by looking.

## Where each value lives

| Value | Where | Secret |
|---|---|---|
| pool id, client id, domain, callback | `secrets/aws.json`, and the Lambda's environment | no |
| CloudFront key pair id | `secrets/aws.json`, and the Lambda's environment | no |
| Cognito client secret | the Lambda's environment only | **yes** |
| CloudFront private key | `secrets/cf_private_key.pem` and the Lambda's environment | **yes** |
| Google client secret | pasted into Cognito | **yes** |

`publish_dashboard.py` reads `secrets/aws.json` and builds the sign-in link into
`login.html`. With no `cognito` block there, the button renders disabled and says so,
rather than linking somewhere broken.

`login.html` and `privacy.html` are produced by the build on purpose: `load_site.py` syncs
with `--delete`, so anything in the bucket the build does not produce is removed on the next
nightly run. The build has to be the whole definition of the site.

## The Lambda's permissions

Its execution role can do exactly two things: write its own CloudWatch logs, and `PutItem`
or `UpdateItem` on the one table. No read, no delete, nothing else.

This is worth keeping that way. The function is reachable from the public internet through
its function URL, which makes it the one part of the system a stranger can touch. It was
first created on a shared `PowerUserRole`, which would have given that one publicly
reachable component near-total access to the account.

## When it breaks

The function logs one line per failure path; look in CloudWatch under **Monitor**.

| Symptom | Cause |
|---|---|
| redirect loop | the key in the key group is not the pair of the private key in the environment |
| 403 on the login page | the `/login.html` behaviour is missing or requires a cookie |
| `redirect_mismatch` from Cognito | the callback is not in the app client's **allowed callback list** — the default redirect URI field is a different setting, and it must be in both |
| the Google button never appears | Google exists on the pool but is not enabled on the app client; those are two separate switches |
| `token endpoint 400` | `REDIRECT_URI` here differs from the one Cognito was sent, character for character |
| `wrong audience` | `CLIENT_ID` belongs to a different app client than the one that signed in |
| 502 from `/auth/callback` | the Lambda origin is missing the `AllViewerExceptHostHeader` origin request policy, or is set to HTTP rather than HTTPS |
| sign-in works, table stays empty | `USER_TABLE` or the policy's table ARN does not match the table's real name |

## Still outstanding

- The privacy notice has no contact address. The build warns about it on every run. GDPR
  requires a reachable address for data requests before a real user signs in, and the page
  already tells people their name, email and visit dates are stored.
- The prices shown come from the laptop's own market data source. Serving them to third
  parties is a licensing question, not a technical one, and it is unresolved.
