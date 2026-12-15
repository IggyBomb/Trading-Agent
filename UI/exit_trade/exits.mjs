// EXIT TRADE: the API behind the button on the dashboard. Its own Lambda, on purpose: it takes
// requests from the browser, so it must not hold the Cognito client secret or the CloudFront
// private key, and a mistake here must not be able to break sign-in (UI/aws_auth/index.mjs).
//
// Phase 1 only RECORDS requests; nothing is closed here:
//   GET  /api/exits         the exit requests, so the page can show "exit requested" badges
//   POST /api/exits         an editor asks to close a trade NOW; stored as PENDING
// There is no cancel: the browser asks "are you sure?" first, and after that the request is
// final (a cancel would let a player wait for news and then take the exit back).
// Your laptop applies PENDING exits later (phase 2): it prices the exact minute with yfinance
// and closes the trade in its own database, which stays the only source of truth.
//
// Who is calling comes from the `tsess` cookie that the sign-in Lambda sets (same
// SESSION_SECRET in both). CloudFront only lets signed-in visitors reach this path at all.
//
// No dependencies, so it pastes straight into the Lambda console editor. Setup, diagram and
// the rules: UI/exit_trade/README.txt

import { createHmac, timingSafeEqual } from "node:crypto";
import { DynamoDBClient, UpdateItemCommand, QueryCommand } from "@aws-sdk/client-dynamodb";
import { S3Client, GetObjectCommand } from "@aws-sdk/client-s3";

const {
  SITE_URL,                // https://<dist>.cloudfront.net (the only Origin accepted)
  SESSION_SECRET,          // the SAME value as in the sign-in Lambda
  SITE_BUCKET,             // the bucket holding api/data.json (to check a trade is open)
  EXIT_TABLE,              // the exits table, not the users table
  PORTFOLIO = "main",      // whose trades these are (one portfolio for now)
} = process.env;

const ddb = EXIT_TABLE ? new DynamoDBClient({}) : null;
const s3 = SITE_BUCKET ? new S3Client({}) : null;

// ----------------------------------------------------------- session cookie

export function readSession(event, secret = SESSION_SECRET) {
  if (!secret) return null;
  const all = [...(event.cookies || []), ...String(event.headers?.cookie || "").split(";")];
  const raw = all.map(c => c.trim()).find(c => c.startsWith("tsess="));
  if (!raw) return null;
  const [body, mac] = raw.slice(6).split(".");
  if (!body || !mac) return null;
  const want = createHmac("sha256", secret).update(body).digest();
  const got = Buffer.from(mac, "base64url");
  if (got.length !== want.length || !timingSafeEqual(got, want)) return null;   // edited or forged
  const s = JSON.parse(Buffer.from(body, "base64url"));
  return s.exp * 1000 > Date.now() ? s : null;
}

// ----------------------------------------------------------- market hours

// An exit is only allowed while the stock's own exchange is trading, so every exit has a real
// traded price at its exact minute. Hours are computed in each exchange's time zone, so summer
// time is handled. Holidays and half-days are NOT known here: the laptop rejects an exit when
// it finds no price at that minute. The page has a copy of this table to grey the button out;
// this one is the rule.
export const EXCHANGES = {
  US: { name: "New York",  tz: "America/New_York", open: 9 * 60 + 30, close: 16 * 60 },
  MI: { name: "Milan",     tz: "Europe/Rome",      open: 9 * 60,      close: 17 * 60 + 30 },
  AS: { name: "Amsterdam", tz: "Europe/Amsterdam", open: 9 * 60,      close: 17 * 60 + 30 },
  PA: { name: "Paris",     tz: "Europe/Paris",     open: 9 * 60,      close: 17 * 60 + 30 },
  DE: { name: "Xetra",     tz: "Europe/Berlin",    open: 9 * 60,      close: 17 * 60 + 30 },
  L:  { name: "London",    tz: "Europe/London",    open: 8 * 60,      close: 16 * 60 + 30 },
};

export function marketStatus(ticker, now = new Date()) {
  const suffix = String(ticker).includes(".") ? String(ticker).split(".").pop().toUpperCase() : "US";
  const ex = EXCHANGES[suffix];
  if (!ex) return { open: false, name: `exchange .${suffix}` };     // unknown: refuse, never guess
  const p = Object.fromEntries(new Intl.DateTimeFormat("en-GB", {
    timeZone: ex.tz, weekday: "short", hour: "2-digit", minute: "2-digit", hourCycle: "h23",
  }).formatToParts(now).map(x => [x.type, x.value]));
  const mins = Number(p.hour) * 60 + Number(p.minute);
  const weekday = !["Sat", "Sun"].includes(p.weekday);
  return { open: weekday && mins >= ex.open && mins < ex.close, name: ex.name };
}

// ------------------------------------------------------------ exit requests

// Own table (EXIT_TABLE), one item per trade: PK "PORTFOLIO#<name>", SK "TRADE#<id>", status
// PENDING / CANCELLED / APPLIED / REJECTED, and a `history` list with every step (who, what,
// when) as the audit trail. Keyed by portfolio so more portfolios (more users) later are just
// more PKs; today there is one, "main".
const toAttr = v => v === null || v === undefined ? { NULL: true }
  : typeof v === "string" ? { S: v } : typeof v === "number" ? { N: String(v) }
  : typeof v === "boolean" ? { BOOL: v } : Array.isArray(v) ? { L: v.map(toAttr) }
  : { M: Object.fromEntries(Object.entries(v).map(([k, x]) => [k, toAttr(x)])) };
const fromAttr = a => "S" in a ? a.S : "N" in a ? Number(a.N) : "BOOL" in a ? a.BOOL
  : "NULL" in a ? null : "L" in a ? a.L.map(fromAttr)
  : "M" in a ? Object.fromEntries(Object.entries(a.M).map(([k, x]) => [k, fromAttr(x)])) : undefined;
const vals = o => Object.fromEntries(Object.entries(o).map(([k, v]) => [k, toAttr(v)]));
const PORTFOLIO_PK = `PORTFOLIO#${PORTFOLIO}`;
const exitKey = id => ({ PK: { S: PORTFOLIO_PK }, SK: { S: `TRADE#${id}` } });

const json = (statusCode, body) => ({
  statusCode, body: JSON.stringify(body),
  headers: { "Content-Type": "application/json", "Cache-Control": "no-store" },
});

// The trade as the dashboard last published it: must exist and be OPEN. Its hourly price is
// the provisional exit price shown until the laptop works out the exact one.
async function publishedTrade(id) {
  const res = await s3.send(new GetObjectCommand({ Bucket: SITE_BUCKET, Key: "api/data.json" }));
  const data = JSON.parse(await res.Body.transformToString());
  return { row: (data.portfolio || []).find(r => r.id === id), served: data.served || null };
}

async function requestExit(s, id) {
  const { row, served } = await publishedTrade(id);
  if (!row || row.status !== "OPEN") return json(409, { error: "This trade is not open." });
  const mk = marketStatus(row.ticker);
  if (!mk.open) return json(409, { error: `${mk.name} is closed: a trade can only be closed while its market is open.` });
  const now = new Date().toISOString();
  try {
    await ddb.send(new UpdateItemCommand({
      TableName: EXIT_TABLE, Key: exitKey(id),
      UpdateExpression: "SET #s = :p, trade_id = :id, ticker = :t, requested_at = :now, " +
        "by_email = :e, by_name = :n, prov_price = :pp, prov_pct = :pc, prov_as_of = :pa, " +
        "history = list_append(if_not_exists(history, :none), :ev) REMOVE result_note",
      // a second click, or a second editor, cannot replace a request that is waiting (PENDING)
      // or that the laptop is closing right now (APPLYING)
      ConditionExpression: "attribute_not_exists(PK) OR NOT (#s IN (:p, :a))",
      ExpressionAttributeNames: { "#s": "status" },
      ExpressionAttributeValues: vals({
        ":p": "PENDING", ":a": "APPLYING", ":id": id, ":t": row.ticker, ":now": now, ":e": s.email, ":n": s.name,
        ":pp": row.last_price ?? null, ":pc": row.pct ?? null, ":pa": served,
        ":none": [], ":ev": [{ at: now, action: "REQUESTED", by: s.email }],
      }),
    }));
  } catch (e) {
    if (e.name === "ConditionalCheckFailedException") return json(409, { error: "An exit is already pending or being applied for this trade." });
    throw e;
  }
  console.log(`exit requested: trade ${id} ${row.ticker} by ${s.email}`);
  return json(200, { ok: true });
}

async function listExits(s) {
  const res = await ddb.send(new QueryCommand({
    TableName: EXIT_TABLE, KeyConditionExpression: "PK = :pk",
    ExpressionAttributeValues: vals({ ":pk": PORTFOLIO_PK }),
  }));
  const exits = (res.Items || []).map(i => Object.fromEntries(Object.entries(i).map(([k, a]) => [k, fromAttr(a)])))
    .map(x => ({
      trade_id: x.trade_id, ticker: x.ticker, status: x.status, requested_at: x.requested_at,
      prov_price: x.prov_price, prov_pct: x.prov_pct, prov_as_of: x.prov_as_of,
      result_note: x.result_note ?? null,
      by_name: s.editor ? x.by_name : undefined,   // who pressed it: editors only
    }));
  return json(200, { editor: !!s.editor, exits });
}

async function exitsRoute(event, path) {
  if (!SESSION_SECRET || !ddb || !s3) return json(503, { error: "Exits are not configured." });
  const s = readSession(event);
  if (!s) return json(401, { error: "Please sign in again." });
  const method = event.requestContext?.http?.method || "GET";
  if (method === "GET" && path === "/api/exits") return listExits(s);
  if (method !== "POST") return json(405, { error: "Method not allowed." });

  // Cross-site request protection: a custom header cannot be sent from another site without a
  // CORS preflight, which this function never approves; and the Origin must be our own.
  // Never answer 403 here: the distribution turns every 403 into the login page with status
  // 200 (that is how signed-out visitors reach it), which would hide these messages.
  const h = event.headers || {};
  if (h["x-requested-by"] !== "dashboard" || (h.origin && h.origin !== SITE_URL)) {
    return json(400, { error: "Refused." });
  }
  if (!s.editor) return json(401, { error: "Only editors can close trades." });

  let body;
  try { body = JSON.parse(event.isBase64Encoded ? Buffer.from(event.body || "", "base64").toString() : event.body || "{}"); }
  catch { return json(400, { error: "Bad request." }); }
  const id = Number(body.id);
  if (!Number.isInteger(id) || id <= 0) return json(400, { error: "Bad trade id." });

  if (path === "/api/exits") return requestExit(s, id);
  return json(404, { error: "Not found." });           // includes the old /api/exits/cancel
}

// ------------------------------------------------------------------ handler

export const handler = async (event) => {
  try {
    return await exitsRoute(event, event.rawPath || "/");
  } catch (e) {
    console.error("exits failed", e);
    return json(500, { error: "Something went wrong; nothing was changed." });
  }
};
