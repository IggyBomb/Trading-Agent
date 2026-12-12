# Hosting the dashboard on AWS

Design agreed 2026-12-06. Not built yet. This is the plan of record for putting
`UI/dashboard/` in front of outside users (investors) while the laptop keeps doing all the work.

**This file is in git and the repo is public.** Every name below is a placeholder: no account id,
bucket name, domain, user-pool id or key material belongs in this file. Keep those in
`secrets/` or in AWS itself.

## The idea in one paragraph

The laptop keeps its existing schedule. One new step at the end renders the dashboard's API
replies to flat JSON files and syncs them to a private S3 bucket. CloudFront serves them. The
site is read-only, so **no code runs on AWS to serve a page** -- that is what keeps the bill at
roughly the price of the domain name. Users sign in with Google (or Facebook), and the only
compute that ever runs is one function per login.

## MVP scope (current target, set 2026-12-06)

The immediate goal is only to **test the interface** with it hosted. So the first build is the two
boxes that serve files, and nothing else:

| In the MVP | Deferred |
|---|---|
| `publish_dashboard.py` and the `index.html` edits | Cognito and the login page |
| S3 bucket + CloudFront + OAC | the DynamoDB user table |
| the `*.cloudfront.net` domain as-is | ACM certificate, custom domain, Route 53 |
| Basic Auth in a CloudFront Function, if it should not be public | the price refresher |

Running cost of the MVP: **about two cents a month** -- S3 requests only. No certificate, no
domain, no database, no VPC.

Two notes on not painting ourselves into a corner:

- **Test the interface on localhost first.** `python -m http.server` inside `staging/` exercises
  every interface change there is. AWS adds sharing, not testing. If it works on localhost it works
  on CloudFront.
- **The Basic Auth function is throwaway and that is fine.** It is about fifteen lines, free within
  the 2M monthly CloudFront Function invocations, and swapping it for Cognito later means detaching
  the function and adding the signed-cookie behaviours. The bucket, the distribution and the
  publish step are untouched by that change, so nothing built now has to be unbuilt.

The rest of this document is the full design, kept so the MVP does not get built in a direction
that has to be undone.

## Why there is no server

`UI/dashboard/server.py` exposes five read endpoints and one write. All five reads are daily
snapshots already, so they can be rendered ahead of time:

| Endpoint today | Becomes | Notes |
|---|---|---|
| `GET /api/data` | `api/data.json` | ~600 KB: portfolio, scans, certs, market context |
| `GET /api/perf` | `api/perf.json` | the equal-weight lines vs the S&P |
| `GET /api/live` | `api/live.json` | nightly snapshot from `fetch_live()`; label it as the previous close |
| `GET /api/report?f=` | `api/report/<slug>.json` | one file per picks-report spec |
| `GET /report?f=` | `reports/<name>.pdf` | 46 files, ~5 MB |
| `POST /api/jobs` | **stays local** | starting `run_pipeline.sh` from a CDN is not a thing |

The path-allowlist safety of `/report` carries over for free: the publish step only copies files
that `report_index()` returns, so there is no path to traverse.

## The pieces

| Where | What | Why |
|---|---|---|
| Laptop | `publishing/publish_dashboard.py` (new) | renders the JSON above into a staging dir, then `aws s3 sync` |
| S3 | one private bucket, ~15 MB | block all public access; no website hosting |
| CloudFront | one distribution + Origin Access Control | TLS, caching, and the signed-cookie check |
| ACM | one certificate, **in us-east-1** | CloudFront reads certs only from that region |
| Cognito | user pool, Essentials tier, Google as IdP | the login page ("Managed Login") |
| Lambda | one function URL, `/auth/*` | runs once per login, never per request |
| DynamoDB | one table, provisioned 1 WCU / 1 RCU | users and login counts |
| SSM Parameter Store | the cookie signing key, SecureString | free; Secrets Manager would be $0.40/month |

Region: **`eu-north-1`** (Stockholm) for everything except the ACM certificate.

Ireland was the first choice, but a new AWS account has most regions disabled by default --
`eu-west-1` was among the 18 switched off, while Stockholm was already enabled. It is an EU
region, which was the only thing that actually mattered (data residency, once the Cognito
user table exists), and the cost is the same at this size. CloudFront serves from edge
locations, so the bucket's region does not affect what a user in Dublin sees. To use a
disabled region instead, enable it first under Account -> Regions.

## There is no VPC and no availability zone

Decided 2026-12-06, and it is the reason the bill is what it is. Every service in this design is a
regional or global managed service reached over a public endpoint secured by IAM and signatures.
None of them sits in a VPC, so there is no subnet, no route table and no AZ to choose.

| Service | Lives in a VPC? | AZ to pick? |
|---|---|---|
| S3 | no, regional endpoint | no (the storage class decides AZ redundancy) |
| CloudFront | no, global edge network | no |
| Cognito | no, regional | no |
| DynamoDB | no, regional; replicated across 3 AZs for you | no |
| Lambda | only if you deliberately attach it | no, unless attached |

The things a VPC exists for -- EC2, RDS, ECS, ALB, ElastiCache -- appear nowhere here. That is
deliberate.

**Building a network would make this more expensive, not less.** The VPC, its subnets, route
tables, internet gateway and security groups are all free, but the moment a private subnet needs
to reach the internet you need a NAT Gateway, which is charged by the hour and comes to roughly
$33 a month before data processing. Interface VPC endpoints are about $7.20 a month each. Gateway
endpoints for S3 and DynamoDB are free, but they only help traffic that originates inside a VPC,
which none of ours does.

Concretely: attaching the login function to a VPC would cost it internet access, so reaching
Cognito's token endpoint would then require a NAT Gateway. That one decision would multiply the
whole bill by about sixty and buy nothing, because the services were never reachable *through* a
VPC in the first place.

If an EC2 instance or an RDS database ever enters this design, revisit the above. Until then,
create no network.

### The one place "one availability zone" is a real option

S3 offers **One Zone-IA**, which keeps data in a single AZ and costs less per GB than Standard.
It is the wrong choice here, for two reasons that have nothing to do with durability:

- **30-day minimum storage duration.** An object deleted sooner is still billed for the remaining
  days. The publish step overwrites `data.json`, `perf.json` and `live.json` *every night*, so each
  overwrite leaves a pro-rated charge behind. One 600 KB file rewritten daily bills roughly as
  thirty copies at once.
- **128 KB minimum billable object size.** Most of our JSON files are smaller than that and would
  each be billed as 128 KB.

Against that, the saving on a 15 MB bucket is about $0.0002 a month. Daily churn plus a 30-day
minimum means One Zone-IA would cost *more* than Standard here while also being less available.

**Use S3 Standard.** For small files that are overwritten daily it is both the cheapest and the
most durable option.

## Creating the bucket and the distribution

This is step 2 of the build order. Six resources, no network.

### The bucket

| Setting | Value | Why |
|---|---|---|
| Region | `eu-north-1` (Stockholm) | EU data residency; already enabled on the account |
| Block Public Access | all four settings **on** | the bucket is never public; CloudFront reaches it via OAC |
| Object Ownership | Bucket owner enforced (ACLs disabled) | the modern default |
| Default encryption | SSE-S3 | on by default, free |
| Storage class | Standard | see above |
| Versioning | **off** | a new version of `data.json` every night, forever, is pure cost |

Versioning off is a deliberate call: the bucket is a *cache of the laptop's state*, not a system of
record. The DB and the reports on the laptop are the source of truth, and the publish step can
rebuild the whole bucket at any time. If versioning is ever switched on, pair it with a lifecycle
rule that expires noncurrent versions, or the bucket grows without limit.

### The distribution

| Setting | Value | Why |
|---|---|---|
| Origin | the bucket's **REST** endpoint | the website endpoint cannot be used with OAC |
| Origin access | **OAC**, SigV4 signing | the legacy OAI is deprecated |
| Price class | **100** (North America + Europe) | the users are European; the other edges cost more |
| Compression | on | 600 KB of JSON goes out as roughly 60 KB, free |
| Viewer protocol | redirect HTTP to HTTPS | |
| Minimum TLS | TLSv1.2_2021 | |
| Default root object | `index.html` | |
| Cache: `reports/*` | long TTL, a year | a report PDF never changes once written |
| Cache: everything else | 60 second TTL | publishing is nightly; keeps origin requests near zero |

The bucket policy must grant `s3:GetObject` to the `cloudfront.amazonaws.com` service principal
**with a `Condition` on `AWS:SourceArn` matching this distribution's ARN**. Without that condition
any CloudFront distribution in any AWS account could read the bucket. The console's OAC wizard
offers to write this policy for you -- take it, then read it.

### The certificate and the domain

The certificate must be requested in **us-east-1** regardless of where everything else lives,
because that is the only region CloudFront reads certificates from. Use DNS validation.

**A Route 53 hosted zone is avoidable.** If the domain is already registered somewhere, point a
CNAME for a subdomain such as `app.<domain>` at the CloudFront domain name and add it as an
alternate domain name on the distribution. That removes the last $0.50 and brings the running cost
to about two cents a month. The catch is that a CNAME cannot sit at the zone apex, so a bare
`<domain>` would need Route 53's ALIAS record (or a registrar offering ALIAS/ANAME). A subdomain
is free; the apex costs $0.50.

### How to create it

There are only six resources and the OAC wizard writes the trickiest part, so do the first pass in
the console to see the pieces fit together, then capture it as a CloudFormation template once it
works. Reaching for infrastructure-as-code before understanding what OAC does to a bucket policy
makes the first failure much harder to read.

## Publishing from the laptop

Appended to the 22:45 task. It builds a **staging directory** and syncs that -- it never syncs the
repo, because `.env`, `secrets/` and `RISK.local.md` sit next to the data and must not be
reachable by an allowlist mistake.

```
staging/
  index.html            hosted variant: no Jobs tab
  login.html
  privacy.html
  api/data.json
  api/perf.json
  api/live.json
  api/report/<slug>.json
  reports/<ticker>_trade_report_<date>.pdf
```

It reuses what already exists in `server.py`: `data_payload`, `portfolio_perf`, `fetch_live` and
`report_index`.

### Changes needed in `index.html`

Five small edits, all behind a build flag so local development keeps working as it does today:

1. `fetch("/api/data")` and `fetch("/api/perf")` become relative paths to the `.json` files.
2. `/api/report?f=<path>` becomes `api/report/<slug>.json`; the publish step and the page must
   derive the slug the same way.
3. `/report?f=<path>` becomes `reports/<basename>`.
4. Drop the Jobs tab. A POST button that 403s on a CDN is worse than no button.
5. `market_status()` is computed server-side and would freeze at publish time. It is pure
   timezone maths -- move it into the page's JavaScript.

**Verify it before AWS exists.** Serve `staging/` with `python -m http.server` and the dashboard
should behave exactly as it does today, minus the Jobs tab. If it renders from flat files on
localhost it will render from CloudFront.

## Login

The usual Cognito-on-CloudFront pattern puts Lambda@Edge on viewer-request to validate a JWT.
**Do not.** It runs on every request including every asset, and Lambda@Edge has no free tier.

Use CloudFront **signed cookies** instead. The expensive verification happens once, at login;
after that CloudFront checks the cookie signature natively at no marginal cost.

```
1. no signed cookie            -> CloudFront 403
2. custom error response       -> /login.html (static, unsigned behaviour)
3. "Continue with Google"      -> Cognito Managed Login -> Google
4. Cognito redirects           -> /auth/callback (Lambda function URL)
5. the function                -> exchanges the code, verifies the ID token,
                                  writes to DynamoDB, mints signed cookies, 302 to /
6. every later request         -> CloudFront validates the signature. No compute.
```

Three CloudFront behaviours:

| Path pattern | Origin | Signed cookie required |
|---|---|---|
| `/login*`, `/privacy*` | S3 | no |
| `/auth/*` | Lambda function URL | no |
| `*` | S3 | **yes** (trusted key group) |

Cookie lifetime 12-24 hours. When it lapses the user bounces through the login page and Cognito's
own session usually re-authenticates them silently. That re-auth is the login event we count.

Tier: **Essentials**, which is the default for new pools and the tier that includes Managed Login.
Lite is cheaper per MAU above the free tier but does not list Managed Login.

## The user table

One DynamoDB table, provisioned at 1 WCU / 1 RCU, which sits inside the perpetual free tier of
25 WCU / 25 RCU / 25 GB. On-demand mode would bill from the first request; provisioned is both
simpler and free at this size.

| Item | Partition / sort key | Holds |
|---|---|---|
| Profile | `USER#<cognito sub>` / `PROFILE` | email, name, provider, first_seen, last_seen, login_count, **active_days** |
| Per user per day | `USER#<cognito sub>` / `DAY#<date>` | logins that day |
| Daily rollup | `STATS#<date>` / `TOTAL` | logins, unique users |
| All time | `STATS#ALL` / `TOTAL` | total registered users |

Every write is an atomic `UpdateItem` with `ADD`: no read-before-write, so concurrent logins
cannot race. The new-user count comes free -- write the profile with
`ConditionExpression: attribute_not_exists(PK)` and bump `STATS#ALL` only when that succeeds,
rather than catching `ConditionalCheckFailedException`.

TTL on the `DAY#` items, 400 days. It caps growth and gives a retention policy to point at.

`active_days` is the one that answers "does this person keep coming back". Increment it on the
PROFILE item only when the day's `DAY#` item is newly created -- the same
`attribute_not_exists` trick -- so the answer is a single `GetItem`, no query and no scan.

### What you can answer

| Question | How |
|---|---|
| How many users do we have | `GetItem` on `STATS#ALL` |
| How many came today | `GetItem` on `STATS#<date>` |
| How often does one user come back | `GetItem` on their `PROFILE`: `active_days` and `login_count` |
| Which days did one user come | `Query` `PK = USER#<sub>`, `SK begins_with DAY#` |
| Did they ever come back at all | `active_days == 1` means they signed in once and never returned |
| How long since they last came | `last_seen` on the PROFILE |

Every one of those is a key lookup or a single-partition query. Nothing needs a table scan, which
is why 1 RCU is enough.

### What this measures, exactly

**Logins, not page views** (decided 2026-12-06). A page-view counter would need a beacon request on
every page load, which puts compute back on the request path. Sessions were judged enough.

The consequence worth knowing: **the signed-cookie lifetime is the sampling interval.** While a
user's cookie is valid the callback function never runs, so a second visit inside that window is
invisible. With a 24-hour cookie, `active_days` is therefore a count of *days the user came back*,
not of visits -- a person who opens the dashboard three times before dinner counts once.

That is a dial, not a limitation. Shorten the cookie and returns get finer:

| Cookie lifetime | `active_days` counts | Logins per user per day |
|---|---|---|
| 24 hours | days active | ~1 |
| 8 hours | morning / afternoon / evening | ~1-3 |
| 1 hour | roughly sessions | a handful |

Re-authentication is a silent redirect, not a new consent prompt: Cognito keeps its own session
independently of the CloudFront cookie, so the user sees a flicker at most. The extra function
invocations stay far inside the free tier at any of these settings. Start at 8 hours -- it
distinguishes a return visit from a page refresh without making `active_days` meaningless.

IAM for the login function -- two actions, no wildcard on the bucket:

- `dynamodb:UpdateItem` on the one table
- `ssm:GetParameter` on the one signing-key parameter

## Cost

| Item | Monthly |
|---|---|
| S3 storage and requests (Standard, ~15 MB) | $0.02 |
| CloudFront (1 TB and 10M requests free, permanently) | $0.00 |
| Cognito Essentials (10,000 MAU free for social sign-in, non-expiring) | $0.00 |
| DynamoDB (inside the 25 WCU / 25 RCU / 25 GB free tier) | $0.00 |
| Lambda (a few thousand logins) | $0.00 |
| SSM Parameter Store, standard tier | $0.00 |
| ACM certificate | $0.00 |
| Route 53 hosted zone (**avoidable** -- see the domain note above) | $0.00-0.50 |
| VPC, NAT Gateway, availability zones | $0.00 -- none exist in this design |
| **Total** | **about $0.02, or $0.52 with a Route 53 apex domain** |

Add roughly $12/year if a domain has to be registered. Federated login and the user table add
nothing, because the signed-cookie design keeps per-request compute at zero and everything else
lands in a free tier that does not expire.

## Deferred

**Automatic price refresh** (deferred 2026-12-06). The intent is a scheduled Lambda that refreshes
the open trades' prices and recomputes gain/loss, every 15 minutes during market hours. The
groundwork is already favourable: `mark()` in `portfolio_human/portfolio_human.py` is pure -- no DB,
no network -- and for an open trade the arithmetic is only

```
pct          = (last_close / entry_price - 1) * 100
sp500_pct    = (spx_close / sp500_entry - 1) * 100
vs_sp500_pts = pct - sp500_pct
```

`entry_price`, `entry_date` and `sp500_entry` are frozen at purchase, so the function needs no
database and no history -- only the latest close per ticker and for `^GSPC`. It would read a small
`api/positions.json` published nightly and write `api/live.json` with `Cache-Control: max-age=60`
(never invalidate; CloudFront gives only 1,000 free invalidation paths a month).

Do not put `yfinance` in that function: it drags in pandas and numpy, so a ~100 MB layer and slow
cold starts, for work the function does not need.

## Two things that are not technical choices

**Market-data licensing.** The prices come from `yfinance`. Local and personal, that is your own
use. Serving them to outside investors is redistribution, which Yahoo's terms do not permit, and
it gets sharper once an AWS IP is doing the fetching on a schedule. Providers with a free tier and
terms that allow display to end users (Finnhub, Twelve Data, Alpha Vantage) are a single REST call,
so the code is no more complex. Entry prices and S&P baselines in the DB are unaffected either way.

**Personal data.** Storing names, emails and login logs for EU users makes this a GDPR controller
relationship, supervised by the Irish DPC. Before the first real user signs in:

- a privacy notice reachable *from the login page, before* anyone clicks a provider button
- a lawful basis -- access control is defensible as legitimate interest; the analytics are weaker
  ground and are the part that may need consent
- a stated retention period (the TTL above)
- deletion on request -- the `USER#<sub>` partition key makes that one query and one delete, which
  is why it is designed in rather than retrofitted

The disclaimer in `No financial Advice/disclaimer.py` belongs on the login page too.

## Where this got to

As of 2026-12-11 the hosting MVP is live and self-updating. What is done, and what is not,
so that picking this up again does not mean working it out from scratch.

Done and verified on the live site:

  - publishing/publish_dashboard.py bakes the server's replies into flat files
  - the bucket is private; CloudFront reads it through OAC; the bare URL serves the dashboard
  - a scoped IAM user (PutObject/DeleteObject/ListBucket on the one bucket) uploads it
  - aws_loaders/load_site.py does that upload, and is step 7 of the 22:45 task
  - login.html and privacy.html are built by the publish step, so the --delete sync cannot
    remove them. Both degrade honestly until secrets/aws.json gains a cognito block and a
    privacy_contact: the sign-in button is disabled and the build says so.

Not done:

  - AUTHENTICATION. The URL is public. Anyone holding it reads the positions, entry prices,
    stops, targets and the written analysis.
  - the visit counting that was the point of the login (phase C, the DynamoDB table)
  - DeleteObject has never been exercised; it first matters the day a position closes
  - the privacy notice has no contact address, which GDPR requires before a real sign-in
  - the prices are still redistributed from the laptop's own source (see below)

Cognito, phase A done (2026-12-11, verified by a real Google sign-in). A user pool exists
in the same region as the bucket on the Essentials tier, with an app client, the Cognito-hosted
domain, Google as an identity provider, and Google enabled on the app client. Signing in with
Google returns the browser to /auth/callback?code=..., which is the whole of phase A: the
AccessDenied there is expected, because nothing serves that path yet. The pool id, app client
id, domain and callback are in secrets/aws.json (not in git), and publish_dashboard.py builds
the sign-in link into login.html from them.

Two settings cost time and are worth knowing again. The app client's default redirect URI is
not the allowed-callback list: the callback has to be in BOTH, or Cognito answers
redirect_mismatch. And a provider existing on the pool does not offer it on the sign-in page;
the app client has its own list of providers it may use.

What remains:

  1. Phase B. The Lambda itself is written: aws_auth/index.mjs, no dependencies, pastes into
     the console editor. Its README has the environment variables and the build order. What
     is left is console work: an RSA key pair and a CloudFront key group for the cookies, the
     function and its URL, a /auth/* behaviour, behaviours for login.html and privacy.html
     that do NOT require a cookie, and only then the default behaviour restricted to the key
     group, plus a 403 -> /login.html error response. That last-but-one step is what starts
     enforcing the login, so it goes last; doing it early locks you out of your own site, as
     does forgetting the login.html behaviour. Every CloudFront change takes minutes to
     deploy, so this is slow to iterate and not a tired-at-midnight job.
  2. Phase C, the user table: one DynamoDB item per user and one per day they signed in, both
     written by that Lambda, with a TTL on the daily items.
  3. A contact address in the privacy notice, which the build warns about until it is set.

The client secret belongs in the Lambda's environment variables and nowhere else. Not in this
repo, which is public, and not in a chat.

## Build order

1. The publish step and the `index.html` edits. Verifiable on localhost, no AWS account needed.
2. Bucket, OAC, CloudFront, certificate, domain -- see "Creating the bucket and the
   distribution" above. The site works, open to anyone who has the URL.
3. Cognito, the login function, the trusted key group and the signed-cookie behaviours.
4. The DynamoDB table and the counters.
5. Later: the price refresher.

Facebook needs App Review plus Business Verification and a published privacy policy URL before
anyone outside the dev account can use it. Google needs an OAuth client and a redirect URI, about
twenty minutes. Ship Google first; adding Facebook later is config, not code.
