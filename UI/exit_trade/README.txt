UI/exit_trade - the EXIT TRADE button
=====================================
Started 2026-12-14. Part 1 (the button and the request) and part 2 (apply_exits.py: your laptop
applying the requests to the database, since 2026-12-15) are both built. Part 2 needs the
laptop's AWS keys to be allowed to read and update the exits table: see "PART 2" below.

An editor (Cognito group `editors`, starting with Andrea) presses EXIT TRADE on an open trade
while its market is open. AWS records WHO and the exact WHEN. Your laptop later prices that
exact minute with yfinance and closes the trade in its own database, which stays the only
source of truth.


WHERE THE CODE IS
-----------------
  UI\exit_trade\exits.mjs   its own Lambda: routes /api/exits (list, request) and the
                            market-hours rule. Holds no sign-in secrets.
  UI\aws_auth\index.mjs     the sign-in Lambda. For this feature it only sets the `tsess`
                            cookie (who you are, editor or not).
  UI\dashboard\index.html   the button, its "are you sure?" dialog, the "exit requested" badge
  UI\exit_trade\apply_exits.py   part 2, runs on the laptop: closes the requested trades
  tests\test_apply_exits.py     its tests (in-memory database, fake prices, fake exits table)

  Who is an editor: members of the Cognito group named in EDITOR_GROUP on the sign-in
  Lambda (default `editors`; this deployment's group is called `admin`).

  Why two Lambdas: the one that takes requests from the browser must not hold the Cognito
  client secret or the CloudFront private key, and a mistake in the exit code must not be able
  to break sign-in. They share one value, SESSION_SECRET (the sign-in one signs the cookie,
  this one checks it).


ONE EXIT, START TO FINISH
-------------------------

   Andrea, on the dashboard, presses EXIT TRADE on FOXA (button only for editors,
   greyed out while FOXA's exchange is closed)
            |
            |  POST /api/exits {id: 29}   + header X-Requested-By, + session cookie tsess
            v
   +-----------------------------------+
   | CloudFront  /api/exits*           |  signed cookies required, no caching
   +-----------------------------------+
            |
            v
   +-----------------------------------+      refused, nothing stored:
   | Lambda trading-ui-exits           |----> 401 not signed in / not an editor
   |  1. session cookie valid?         |      400 not sent by the dashboard
   |  2. in group `editors`?           |      409 trade not open / its market is closed /
   |  3. trade OPEN in data.json?  <---+---.       an exit already pending
   |  4. its market open right now?    |    |
   |  5. time = AWS clock              |    |  S3: api/data.json (the 15-minute prices)
   +-----------------------------------+    |  -> provisional return
            |                               |
            v                               |
   +-----------------------------------+    |
   | DynamoDB exits table              |----'
   |  PK PORTFOLIO#main, SK TRADE#29   |
   |  status PENDING, requested_at,    |
   |  by, provisional price and %,     |
   |  history [REQUESTED ...]          |
   +-----------------------------------+
            |                                      PART 2 (apply_exits.py)
            |  every page polls GET /api/exits     your laptop, start of each 15-minute run
            v  once a minute                       and of the nightly run:
   FOXA row turns red: "Exit requested            - reads the PENDING exits
   15:42 by Andrea · +3.10% provisional"          - yfinance 1-minute bar at 15:42
   No undo: the "are you sure?" dialog is the     - close_position(29, price, day, note)
   only safeguard                                 - marks it APPLIED (or REJECTED:
                                                    no price at that minute = holiday)
                                                  - rebuild + upload: FOXA in Closed


THE RULES, AND WHERE EACH IS ENFORCED
-------------------------------------
  only editors            Lambda (session cookie, signed at sign-in from the Cognito group)
  only while its market   page greys the button; Lambda refuses; laptop rejects holidays
  is open                   New York 09:30-16:00, Milan/Amsterdam/Paris/Xetra 09:00-17:30,
                            London 08:00-16:30, each in its own time zone
  one pending per trade   DynamoDB condition: a second click gets "already pending"
  no cancel               the browser asks "are you sure?"; after that the request is final
                            (no route exists to withdraw it). A mistaken exit can only be
                            undone by you: python portfolio_human/portfolio_human.py reopen <id>
  no forged requests      session cookie is HMAC-signed; POST needs X-Requested-By and our
                            own Origin; the cookie is SameSite=Strict and only sent to /api/exits

  Group changes take effect at the next sign-in (at most 8 hours): the session cookie
  records editor or not when it is issued.


WHY A TABLE OF ITS OWN, KEYED BY PORTFOLIO
------------------------------------------
  The visits table holds people's emails. In part 2 the laptop's keys (trading-ui-updater)
  must read and update exits; with their own table those keys never reach the emails.
  Keyed PK "PORTFOLIO#<name>": today one portfolio, "main". More users with their own
  portfolios later = more PKs, no redesign. Free: the account's free tier is 25 read and
  25 write units in total, and each table uses 1 + 1.


SETUP  (console; do it in this order)
-------------------------------------
  0. DynamoDB -> Create table: name <exits table>, partition key PK (String), sort key SK
     (String), Customize -> Provisioned, read 1, write 1, auto scaling off. No TTL: the
     exit history is the audit trail and stays.

  1. A session secret (once). In PowerShell it goes on the clipboard, never on screen:
       $b = New-Object byte[] 32; [Security.Cryptography.RNGCryptoServiceProvider]::Create().GetBytes($b); [Convert]::ToBase64String($b) | Set-Clipboard

  2. The SIGN-IN Lambda (trading-ui-auth-callback):
       - paste the new UI\aws_auth\index.mjs, Deploy
       - environment variables: add SESSION_SECRET (from step 1); EDITOR_GROUP is optional
         (default "editors"). It needs NO exit variables: remove SITE_BUCKET and EXIT_TABLE.
       - its role keeps only the users table (PutItem, UpdateItem) and the log permission.

  3. A role for the exits Lambda: IAM -> Roles -> Create role -> AWS service -> Lambda ->
     attach AWSLambdaBasicExecutionRole -> name trading-ui-exits-role. Then add this inline
     policy:
       {
         "Version": "2012-10-17",
         "Statement": [
           { "Sid": "Exits", "Effect": "Allow",
             "Action": ["dynamodb:UpdateItem", "dynamodb:Query"],
             "Resource": "arn:aws:dynamodb:<region>:<account>:table/<exits table>" },
           { "Sid": "ReadPublishedTrades", "Effect": "Allow",
             "Action": "s3:GetObject",
             "Resource": "arn:aws:s3:::<bucket>/api/data.json" }
         ]
       }

  4. The exits Lambda: Lambda -> Create function -> name trading-ui-exits, newest Node.js,
     use the existing role trading-ui-exits-role. Paste UI\exit_trade\exits.mjs (file named
     index.mjs in the console, handler index.handler), Deploy. Timeout 10 seconds.
       environment variables:
         SESSION_SECRET   the SAME value as in the sign-in Lambda (copy it from there)
         SITE_URL         https://<distribution>.cloudfront.net
         SITE_BUCKET      the bucket name
         EXIT_TABLE       the exits table
       Configuration -> Function URL -> Create -> Auth type NONE (CloudFront is the gate).

  5. CloudFront -> the distribution:
       Origins -> Create origin: the new Function URL's hostname only (no https://, no
         trailing slash), protocol HTTPS only, name exits-lambda.
       Behaviors -> Create behavior:
         Path pattern            /api/exits*
         Origin                  exits-lambda
         Viewer protocol         Redirect HTTP to HTTPS
         Allowed HTTP methods    GET, HEAD, OPTIONS, PUT, POST, PATCH, DELETE
         Cache policy            CachingDisabled
         Origin request policy   AllViewerExceptHostHeader
         Restrict viewer access  Yes -> trading-ui-key-group
       It must sit ABOVE Default (*) in the list (new behaviours do).

  6. Cognito -> the user pool -> Groups -> Create group "editors".
     Andrea: add his Gmail to the Google test users (Google Cloud console, OAuth consent
     screen -> Audience), let him sign in once (that creates his user), then add him to
     `editors`, then he signs in again. Add yourself the same way to test.

  7. Upload the page:  python UI\aws_loaders\load_site.py --build

  Test: sign in again (to get the session cookie). On an open trade whose market is open
  you should see EXIT TRADE. Pressing it and confirming REALLY closes the trade at the next
  price refresh: test on a position you mean to close.


PART 2: APPLY_EXITS.PY  (on the laptop)
---------------------------------------
  Runs as step 0 of the 15-minute refresh (UI\refresh_price\refresh_live.py) and as the first step
  of the 22:45 launcher (scan_shadow_breakout.py), so an exit requested at 15:42 is closed at the
  next :30 and shown on the site minutes later. For each PENDING request:

    1. the trade must still be OPEN in your database  (else REJECTED: "already closed")
    2. the first price at or after the click, never one from before it: the Close of the
       1-minute bar that holds the click; if nothing traded that minute, the Open of the next
       bar (within 10 min). If Yahoo has not reached the click yet, it waits for the next run.
       yfinance keeps 1-minute bars for about 8 days; older -> 5-minute bars; older than ~58
       days -> REJECTED.
    3. claim it (PENDING -> APPLYING; while APPLYING, a new click on the same trade is refused)
    4. portfolio_human.close_position(): the SAME code as `portfolio_human.py close`, with that
       price, the exchange's own date, and the note
       "EXIT TRADE by <name> at <local time> (1-minute bar) [exit-req <UTC time>]"
    5. APPLIED, with exit_price, exit_day, price_method, return_pct. REJECTED keeps the reason in
       result_note, and the trade stays open; the editor sees the reason on the page and may
       press EXIT TRADE again.

  It never closes anything nobody asked for.
  Price not available YET (Yahoo behind, no network): the request stays PENDING and is retried
  at the next run, for up to 3 hours after the click, then REJECTED.
  Holidays: no bar exists, so the request is REJECTED and the trade stays open.
  A run that died between steps 3 and 5 is recovered at the next run: the note's [exit-req ...]
  marker tells whether the trade was closed (-> APPLIED) or not (-> back to PENDING).
  AWS unreachable or the keys refused: a warning in the log; the 15-minute price refresh carries on.

  By hand (repo root):
    python UI\exit_trade\apply_exits.py --list       what is in the exits table
    python UI\exit_trade\apply_exits.py --dry-run    price every request, change nothing
    python UI\exit_trade\apply_exits.py              apply them

  Setup, once:
    - secrets\aws.json gets   "exits": {"table": "<exits table>", "portfolio": "main"}
    - the IAM user whose keys the loaders use (profile in secrets\aws.json) needs, besides its
      S3 and CloudFront permissions, this policy (IAM -> Users -> that user -> Add permissions ->
      Create inline policy -> JSON). Only the exits table; not the users table:
        {
          "Version": "2012-10-17",
          "Statement": [
            { "Sid": "ApplyExits", "Effect": "Allow",
              "Action": ["dynamodb:Query", "dynamodb:UpdateItem"],
              "Resource": "arn:aws:dynamodb:<region>:<account>:table/<exits table>" }
          ]
        }
      Test with:  python UI\exit_trade\apply_exits.py --list   (an AccessDenied means this step)

  Tests: python -m pytest tests\test_apply_exits.py   (25 tests, no network, no AWS).
  Never run against the real database by accident: the tests use an in-memory one.


WHEN SOMETHING LOOKS WRONG
--------------------------
  no EXIT TRADE buttons at all     not in `editors`, or signed in before being added: sign in
                                   again. Or /api/exits not reachable: check step 5.
  "Please sign in again."          no session cookie: SESSION_SECRET was set after you signed
                                   in, the 8 hours ran out, or the two Lambdas have DIFFERENT
                                   SESSION_SECRET values
  "Exits are not configured."      SESSION_SECRET, SITE_BUCKET or EXIT_TABLE is missing on
                                   the exits Lambda (step 4)
  "Something went wrong..."        the exits Lambda's CloudWatch log has an "exits failed"
                                   line; AccessDenied there = step 3
