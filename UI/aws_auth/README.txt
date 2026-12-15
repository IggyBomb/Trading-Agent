UI/aws_auth - the sign-in callback that runs on AWS
===================================================

index.mjs is the only code of this project that does not run on the laptop. Cognito sends
the browser to /auth/callback?code=... after a Google sign-in; this swaps the code for
tokens, verifies the id token, records the visit, mints CloudFront signed cookies and
redirects to the dashboard. Phase A (the Cognito pool and Google) is already done; this is
phase B. Read docs/AWS_HOSTING.md for the design and the cost.

No dependencies. node:crypto does the RS256 verification and signs the CloudFront policy,
fetch is global on Node 20+, and the DynamoDB client ships with the runtime. Paste the file
into the Lambda console editor; there is nothing to build or package.


WHY SIGNED COOKIES RATHER THAN CHECKING A TOKEN PER REQUEST
-----------------------------------------------------------
Verifying a JWT on every request means Lambda@Edge, which runs on every image and every
JSON file and has no free tier. Signed cookies move the whole check to sign-in time: this
function runs once per session, CloudFront enforces the cookie itself at the edge for free,
and the dashboard's own requests stay pure cache hits.


ENVIRONMENT VARIABLES
---------------------
Set these on the function (Configuration -> Environment variables). CLIENT_SECRET and
CF_PRIVATE_KEY are credentials: they belong here and nowhere else, never in this repo,
which is public.

    COGNITO_DOMAIN   https://<prefix>.auth.<region>.amazoncognito.com
    CLIENT_ID        the app client id
    CLIENT_SECRET    the app client secret
    REDIRECT_URI     https://<dist>.cloudfront.net/auth/callback   (exactly as Cognito has it)
    USER_POOL_ID     <region>_xxxxxxxxx
    SITE_URL         https://<dist>.cloudfront.net                 (no trailing slash)
    CF_KEY_PAIR_ID   the CloudFront public key id, starts with K
    CF_PRIVATE_KEY   the private key, full PEM including the BEGIN/END lines, on ONE line
                     with literal \n where the newlines were: the console's field is a
                     single line. index.mjs turns them back into newlines.
    COOKIE_HOURS     8      optional; also the interval the visit counter can resolve
    USER_TABLE       unset for phase B; set it in phase C and the counting starts

If the app client has no client secret, the quick-start wizard made a public client. Do not
rebuild the pool: add a second app client of type "traditional web application", with the
same callback URL and Google enabled, and use its id and secret here.


BUILD ORDER, AND THE ONE STEP THAT LOCKS YOU OUT
------------------------------------------------
Do these in order. Step 7 is what starts enforcing the login, so it goes last: with no
working /auth/* behaviour in front of it, it locks you out of your own site.

 1. A key pair for the cookies, on the laptop (git bash has openssl):
        openssl genrsa -out cf_private_key.pem 2048
        openssl rsa -pubout -in cf_private_key.pem -out cf_public_key.pem
    Keep both in secrets/ , which is gitignored. The private key is the thing that can mint
    a session for anyone; treat it like a password.

 2. CloudFront -> Key management -> Public keys -> Create: paste cf_public_key.pem.
    Note the id (K...). That is CF_KEY_PAIR_ID.

 3. CloudFront -> Key management -> Key groups -> Create: add that public key.

 4. Lambda -> Create function, newest Node.js runtime (26.x at the time of writing; anything
    from 20 up has global fetch, JWK import in node:crypto and the bundled AWS SDK v3).
    Paste index.mjs, set the variables above.
    Timeout 10s is plenty. Phase C also needs dynamodb:UpdateItem and dynamodb:PutItem on
    the one table added to its execution role.

 5. That function -> Configuration -> Function URL -> Create, auth type NONE.
    It is reachable directly, but it can do nothing without a valid Cognito code, and a code
    requires having signed in. Tighten it later with OAC if you want.

 6. CloudFront -> Origins -> Add origin: the function URL's domain (no https://, no path).
    Then Behaviors -> Create:
        path /auth/*  -> that origin, cache policy CachingDisabled,
                         origin request policy AllViewerExceptHostHeader
    AllViewerExceptHostHeader matters: the query string carries the code, and a Lambda
    function URL rejects a forwarded Host header that is not its own.

 7. Still in Behaviors, create two more, both pointing at the S3 origin and both WITHOUT a
    trusted key group:
        /login.html
        /privacy.html
    Without these the login page needs a cookie to be read, which only a login can give you.
    This is the circular lockout, and it is the usual way this goes wrong.

 8. Error pages -> Create custom error response: 403 -> /login.html -> 200. This is what
    turns "no cookie" into the login page instead of an XML error. Harmless on its own,
    because nothing answers 403 yet, so it goes before the step that makes things 403.

 9. LAST, and this is the one that closes the gate: the default behaviour (*) -> Edit ->
    Restrict viewer access -> yes -> trusted key group -> the one from step 3. Until this,
    the site is public; after it, every path except the three above needs a signed cookie.

Then open the site signed out. You should land on login.html, get Google, and come back to
a working dashboard. publish_dashboard.py already builds login.html with the right sign-in
link from secrets/aws.json.


WHAT TO CHECK WHEN IT DOES NOT WORK
-----------------------------------
The function logs to CloudWatch; every failure path there is one line. In order of how
often they happen:

    redirect loop            the cookies are set but the default behaviour rejects them:
                             the key in the key group is not the pair of CF_PRIVATE_KEY
    403 on login.html        step 7 was skipped
    token endpoint 400       REDIRECT_URI here differs from the one Cognito was sent,
                             character for character
    wrong audience           CLIENT_ID is from a different app client than signed in
    502 from /auth/callback  the function URL origin is missing the origin request policy

EXIT TRADE (since 2026-12-14)
-----------------------------
This function only sets one more cookie, `tsess` (who you are, and whether you are in the
Cognito group `editors`), signed with:
    SESSION_SECRET   random string, the SAME value as in the exits Lambda. Unset = no cookie.
    (optional) EDITOR_GROUP   default: editors
The exit routes themselves are a separate Lambda, on purpose: UI/exit_trade/exits.mjs.
Description, diagram and setup: UI/exit_trade/README.txt
