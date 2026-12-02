# Agricultural E-commerce Platform

A Django marketplace for agricultural products. Farmers post produce listings. Buyers browse and save them.

> **Frontend handoff:** the marketplace templates are present and passing. See
> [AGENTS.md](AGENTS.md) for the route/context/form contract, working rules,
> and verification steps.

## Status

| Feature | State |
| --- | --- |
| Email login with mandatory verification, optional Google login, buyer/farmer roles | Done |
| Profile: display name, photo, notification and Google-avatar preferences | Done |
| Username change with a 7-day cooldown and full history | Done |
| Two-factor authentication (TOTP + recovery codes; required for staff) | Done |
| Farmer listings: create, edit, delete, up to 5 photos, draft/active/sold-out/archived/expired, ready date, on-device draft autosave | Done |
| Browse, instant search with autocomplete and typo tolerance, filters, saved listings | Done |
| Listing location suggestions from the PSA PSGC barangay list, with fuzzy matching | Done |
| Two-level category taxonomy (271 categories) with category pages | Done |
| Sold-out status with restock note | Done |
| Buyer/farmer chat over WebSocket, including price offers | Done |
| Notifications: in-app + email outbox | Done; SMS deferred |
| Rate limiting, CSP, and security-event logging | Done |
| Marketplace frontend templates | Done |
| Analytics | Deliberately absent |

Chat is a live WebSocket conversation between a buyer and a listing's farmer.
A new message creates an in-app notification for the recipient and queues at
most one email per conversation per 10 minutes. `chat/notify.py` only writes
rows; a management command drains the email outbox, so SMTP latency never
delays the WebSocket broadcast. The outbox needs a scheduler; until one runs
`send_notification_emails`, in-app notifications still work and email rows stay
`pending`. SMS notifications are a stored profile preference with no sender yet.

Analytics was removed from the project and is intentionally not planned.

## Stack

- Django 6.1.3, django-allauth 65.22 (email + Google login, TOTP two-factor)
- SQLite for local development, Supabase Postgres for production
- Supabase Storage (S3 protocol, via django-storages) for uploaded photos
- Tailwind CSS v4 (npm CLI) and htmx for the server-rendered pages
- Django Channels 4.3 with Daphne for chat WebSockets, served by the same ASGI process as HTTP
- Django templates: every page is server-rendered, including the marketplace,
  account, and allauth pages

## Requirements

- Python 3.14
- Node.js 20 or newer, and npm
- Git

## Setup

```bash
git clone https://github.com/kvnwave/Agricultural-Ecommerce-Platform.git
cd Agricultural-Ecommerce-Platform

python3 -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt
npm install

cp .env.example .env             # then set SECRET_KEY and DEBUG=True
python manage.py migrate
python manage.py createcachetable
python manage.py import_psgc
python manage.py import_public_markets
python manage.py createsuperuser
```

Generate a secret key:

```bash
python -c "from django.core.management.utils import get_random_secret_key as k; print(k())"
```

### Listing location data

The listing form's Location field suggests Philippine places instead of
searching a public geocoder. The data is the PSA **PSGC 3Q 2026** hierarchy:
17 regions, 84 provinces, 1,634 cities and municipalities, and 42,036
barangays, with coordinates and postal codes. Public OSM-based geocoders do
not carry barangays — Lucena City's "Market View" is not in OpenStreetMap at
all — so "Marketview Lucena" used to return the city alone. Nominatim also
forbids autocomplete in its usage policy.

- The rows live in `PhilippinePlace`, loaded from the committed
  `listings/data/psgc_places.csv.gz` by `python manage.py import_psgc`. Run it
  after `migrate`; it is idempotent and safe to rerun.
- The file was generated from the CC-BY-4.0 mirror
  [open-admin-data/philippines-administrative-divisions](https://github.com/open-admin-data/philippines-administrative-divisions)
  (last updated 2026-09-08), which republishes the PSA PSGC release. Its
  header comment records the version and licence; the form carries the
  "Philippine Statistics Authority (PSGC)" attribution.

The "Direct to market" panel reads a second committed snapshot instead of
calling a geocoder from the browser:

- Public markets live in `PublicMarket`, loaded from
  `listings/data/public_markets.csv.gz` by
  `python manage.py import_public_markets`. Run it after `migrate`; it is
  idempotent and safe to rerun. The data is every `amenity=marketplace`
  element inside the Philippines from OpenStreetMap (c) OpenStreetMap
  contributors, ODbL.
- The panel anchors on the typed Location, resolved against the PSGC table,
  and shows the nearest markets within 25 km (widening once to 50 km). No
  browser geolocation and no live Overpass call, so the answer is immediate
  and does not depend on a third party being up.
- To refresh the snapshot deliberately, run
  `python manage.py import_public_markets --fetch --save`; it takes a couple of
  minutes against Overpass and rewrites the committed CSV. Do not run it during
  a deploy.
- Matching is in `listings/locations.py`: prefix, substring, and one-edit typo
  tolerance over whole words, plus a space-stripped comparison so
  "marketview" matches "Market View". Every query token must match the name
  or a parent, so "marketview lucena" narrows instead of widening.
- An empty table is supported: the endpoint returns no suggestions and the
  field stays free text.

## Run

Use two terminals.

```bash
# 1. Tailwind (rebuilds CSS on change)
npm run watch

# 2. Django
python manage.py runserver
```

Open `http://127.0.0.1:8000/`. Admin is at `/control-panel/` by default; change it with `DJANGO_ADMIN_PATH`.

Build CSS once without watching: `npm run build`.

The app is now an ASGI application because chat uses WebSockets.
`python manage.py runserver` still works: Daphne is installed and replaces the
development server. Production runs the same ASGI server, and the `Procfile`
web process is:

```bash
daphne -b ${DAPHNE_BIND:-127.0.0.1} -p ${PORT:-8000} config.asgi:application
```

The default bind is loopback, so the app is reachable only through the proxy on the same host. A platform whose router reaches the container from outside (for example a PaaS that injects `PORT`) must set `DAPHNE_BIND=0.0.0.0`, and then the platform's firewall must not expose the port publicly.

Daphne is a declared dependency in `requirements.txt`. One process serves both
HTTP and the WebSocket upgrade, which a WSGI worker (Gunicorn) cannot do.

Serving more than one process needs a shared channel layer; set `REDIS_URL`.
A single process uses Django's in-memory channel layer and needs no Redis.
In `DEBUG`, a `REDIS_URL` that cannot be reached falls back to that in-memory
layer with a warning in the console, so chat works without Redis installed.

### Development login

There is no development auto-login. Use `createsuperuser` for staff access and
sign up normally to review buyer/farmer pages.

Authentication pages render under `/accounts/` (for example,
`/accounts/login/`). Marketplace pages render from `templates/listings/`; the
route, context, and form contract is in [AGENTS.md](AGENTS.md).

## Environment Variables

Copy `.env.example` to `.env`. Never commit `.env`. The example ships with
production-safe defaults (`DEBUG=False`), so local development must set
`DEBUG=True`; without it Django serves static files through WhiteNoise from
`staticfiles/` after `collectstatic`, and expects a real mail server.

Required for local development:

| Variable | Purpose |
| --- | --- |
| `SECRET_KEY` | Django signing key. |
| `DEBUG` | `True` locally, `False` in production. |
| `ALLOWED_HOSTS` | Comma-separated hostnames. |
| `DATABASE_URL` | Database URL. Use `sqlite:///db.sqlite3` locally. |

Optional:

| Variable | Purpose |
| --- | --- |
| `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET` | Google login. The button only appears when both are set. |
| `DIRECT_URL` | Direct or session Supabase connection (port 5432), used by `config.settings_direct` for `migrate` and `createcachetable`. |
| `DB_SSL_REQUIRE` | Force TLS for remote databases. |
| `CSRF_TRUSTED_ORIGINS` | Public HTTPS origins, needed in production. |
| `DJANGO_ADMIN_PATH` | Admin URL path. Defaults to `control-panel/`. |
| `TRUST_X_FORWARDED_PROTO` | Trust the proxy's `X-Forwarded-Proto`. Enable only when the proxy overwrites it. |
| `DAPHNE_BIND` | Interface the `Procfile` web process listens on. Defaults to `127.0.0.1`; set `0.0.0.0` only when the platform routes traffic into the container. |
| `SUPABASE_S3_ENDPOINT`, `SUPABASE_S3_ACCESS_KEY`, `SUPABASE_S3_SECRET_KEY`, `SUPABASE_BUCKET`, `SUPABASE_S3_REGION` | Supabase Storage. Without these, uploads go to `media/`. |
| `SUPABASE_S3_QUERYSTRING_AUTH`, `SUPABASE_S3_CUSTOM_DOMAIN` | Signed URLs for a private bucket, and an optional custom storage domain. |
| `MFA_TOTP_ISSUER` | Name shown in authenticator apps. |
| `STAFF_MFA_REQUIRED` | Defaults to `True`. Set `False` only as a documented break-glass measure. |
| `MAILJET_API_KEY`, `MAILJET_SECRET_KEY` | Transactional mail over the Mailjet HTTPS API. Both set switches production from SMTP to the API. |
| `REDIS_URL` | Chat channel layer, e.g. `redis://127.0.0.1:6379/0`. Leave empty for the in-memory layer; required when running more than one process. With `DEBUG=True`, an unreachable Redis falls back to memory and logs a warning; production always uses the configured Redis so a broken layer is visible instead of silently splitting workers. |

### Email

Local development prints email to the console. Production sends through
**Mailjet's HTTPS API** when `MAILJET_API_KEY` and `MAILJET_SECRET_KEY` are set,
and through Gmail SMTP otherwise. The API is the route that works on hosts
which block outbound SMTP, and it needs no Google App Password.

To deliver real mail from `runserver` while `DEBUG` stays on, set
`EMAIL_SMTP_IN_DEBUG=True`. The production backend is then selected in
development (Mailjet if its keys are set, otherwise SMTP), so mail actually
leaves the machine. Leave it unset for ordinary work so nothing is sent by
accident.

| Variable | Value for Gmail |
| --- | --- |
| `EMAIL_HOST` | `smtp.gmail.com` |
| `EMAIL_PORT` | `587` (STARTTLS; `465` requires `EMAIL_USE_TLS=False` and `EMAIL_USE_SSL=True`) |
| `EMAIL_HOST_USER` | The Gmail address itself. It has to match the address in `DEFAULT_FROM_EMAIL`, or Gmail rejects or rewrites the sender. |
| `EMAIL_HOST_PASSWORD` | A 16-character **App Password** from Google Account → Security → App passwords. Not the account password; 2-Step Verification must be on. |
| `DEFAULT_FROM_EMAIL` | `AgriCommerce <the same gmail address>`. |
| `EMAIL_USE_TLS`, `EMAIL_USE_SSL` | `True` and `False` for port 587. Set only one. |
| `EMAIL_SMTP_IN_DEBUG` | `True` to send real mail while `DEBUG=True`; unset keeps the console backend. |

**Sending through Mailjet (works where SMTP is blocked).** Render's free web
services block outbound traffic to SMTP ports 25, 465 and 587 (since September
2025), so Gmail SMTP times out there. `config/mailjet.py` posts to
`https://api.mailjet.com/v3.1/send` over port 443 instead; settings select it
whenever both keys are present, and fall back to SMTP when they are not.

| Variable | Value |
| --- | --- |
| `MAILJET_API_KEY` | The **API Key** from Mailjet → Account → API Key Management. |
| `MAILJET_SECRET_KEY` | The **Secret Key** beside it. Set both or neither; one alone stops the app at startup. |
| `DEFAULT_FROM_EMAIL` | The sender you validated in Mailjet, e.g. `AgriCommerce <you@gmail.com>`. Mailjet refuses an unvalidated sender. |

Setup: create a Mailjet account, add and validate the sender address under
**Senders**, then put the two keys and `DEFAULT_FROM_EMAIL` in the deployment's
environment. No Python package is needed — the backend uses `requests`, which
is already a dependency.

A message the API refuses (for example an unvalidated sender) raises
`MailjetError`; `accounts.adapters.AccountAdapter` catches it, logs on
`accounts.mail`, and warns in the flash stack, so signup still completes instead
of returning a 500. Accounts created while delivery was down stay unverified and
need a verification resend once mail works.

Gmail caps a single account at 500 messages a day. With a domain, add its SPF
and DKIM records in Mailjet and send from `sender@yourdomain`; a Gmail sender
relayed through Mailjet lands in spam, because Mailjet cannot align DKIM for a
domain it does not control.

Every message is multipart — a plain-text part plus the branded HTML part built
from `templates/email/base_email.html`. Account overrides live in
`templates/account/email/`, the security mails in `templates/accounts/email/`,
and chat notifications in `templates/notifications/email/`.

Links inside email are absolute and come from the `django.contrib.sites` row.
For a demo the row points at the presenting machine's LAN address
(`192.168.x.x:8000`); set it back to the public domain at deployment, or every
link in every email breaks.

That address needs three things to work, all of them outside the Site row: it
must be listed in `ALLOWED_HOSTS`, its origin must be in
`CSRF_TRUSTED_ORIGINS` (for example `http://192.168.1.57:8000`), and the server
must listen on every interface — `python manage.py runserver 0.0.0.0:8000`. On
the default loopback binding the machine will not answer its own LAN address,
so the emailed link times out even on the machine that sent it.

To check the credentials without a deployment, send one message through the
same backend production uses:

```bash
python manage.py shell <<'PY'
import os
from django.conf import settings
from django.core.mail import EmailMessage
from django.core.mail.backends.smtp import EmailBackend

with EmailBackend(
    host=os.environ["EMAIL_HOST"],
    port=int(os.environ.get("EMAIL_PORT", 587)),
    username=os.environ["EMAIL_HOST_USER"],
    password=os.environ["EMAIL_HOST_PASSWORD"],
    use_tls=True,
    timeout=10,
) as backend:
    sent = backend.send_messages(
        [EmailMessage("AgriCommerce test", "It works.", settings.DEFAULT_FROM_EMAIL, ["you@example.com"])]
    )
print("sent:", sent)
PY
```

A `535 5.7.8 Username and Password not accepted` there means the App Password
is wrong rather than the network being unreachable. App Passwords are 16
lowercase letters; one missing character fails exactly this way, and a pasted
value that still contains the display spaces fails too.

Notification email is queued in the database. Run
`python manage.py send_notification_emails` from a scheduler every 1–2 minutes;
until then, in-app notifications work but email stays queued.

## Google Login

In Google Cloud Console, create a Web OAuth client and add these redirect URIs:

```
http://localhost:8000/accounts/google/login/callback/
http://127.0.0.1:8000/accounts/google/login/callback/
https://<your-domain>/accounts/google/login/callback/
```

Social signup goes through `/accounts/social/<provider>/start/<role>/` so the user picks buyer or farmer first.

## Security

- allauth throttles login, signup, password reset, and email confirmation through
  the shared database cache, so the limits hold across workers.
- `config.ratelimit.RequestRateLimitMiddleware` caps every request at 600/min per
  signed-in account and 240/min per anonymous address. Static files, media, and
  `/healthz/` are exempt.
- Search, likes, listing creation, and profile uploads have their own lower
  action limits on top of the app-wide cap.
- Blocked requests and failed sign-ins are written to the `security` logger for
  the platform log drain to alert on.
- The CSP is enforced by `SECURE_CSP`; violations are posted to `/csp-report/`.
  Inline scripts use the per-request `csp_nonce`.
- Staff accounts must enroll a TOTP authenticator before using the site.

## Main Routes

| Route | Purpose |
| --- | --- |
| `/categories/` | Category index (parent categories and subcategories) |
| `/categories/<public_id>/<slug>/` | One category and its public listings |
| `/listings/` | Browse and search listings |
| `/listings/suggest/` | Search autocomplete JSON (`q`) |
| `/listings/<uuid>/` | Listing detail |
| `/listings/liked/` | Saved listings |
| `/listings/mine/` | Farmer dashboard |
| `/listings/new/` | Create a listing (farmers only) |
| `/listings/<uuid>/edit/` | Edit an owned listing |
| `/listings/<uuid>/delete/` | Delete an owned listing |
| `/listings/<uuid>/like/` | Save or remove a saved listing (POST) |
| `/accounts/` | Profile: display name, photo, email/Google-avatar preferences, two-factor enrollment, farmer upgrade |
| `/accounts/become-farmer/` | Switch a buyer account to selling (POST) |
| `/accounts/username/` | Change username (first change immediate, then 7-day cooldown) |
| `/accounts/social/<provider>/start/<role>/` | Start Google signup as a buyer or farmer |
| `/accounts/2fa/` | Enroll or manage two-factor authentication |
| `/chat/` | Inbox of the signed-in user's conversations |
| `/chat/<uuid>/` | One conversation with its last 50 messages |
| `/chat/start/<listing-uuid>/` | Start or reopen a conversation about a listing (POST, buyers) |
| `/chat/<uuid>/history/` | Message JSON for the browser script (`before`/`after` cursor) |
| `/chat/<uuid>/offer/` | Send a per-unit price offer (POST, buyer) |
| `/chat/<uuid>/offer/<offer-uuid>/respond/` | Accept or decline an offer (POST, farmer) |
| `/notifications/` | Your notifications (login required) |
| `/healthz/` | Dependency-free liveness check |
| `/control-panel/` | Django admin (staff; path configurable) |

Signed-in users manage their profile at `/accounts/`: display name, photo,
email-notification preference, whether the Google photo is used when no photo
is uploaded, optional two-factor enrollment, and the buyer-to-farmer upgrade.
`sms_notifications` is stored on the profile and visible in the admin, but no
SMS sender exists yet, so SMS delivery stays deferred.

Browse filters: `q`, `category`, `condition`, `pricing` (`free` or `paid`), `page`.
`q` is split into words (all must match) across title, description, category,
and the farmer's display name. Unknown filter values are ignored.

Results refresh in place as you type and the box offers autocomplete from
`suggest/?q=` (categories first, then listing titles), so "mang" suggests Mango
and Mangosteen. If the exact search finds nothing, a typo-tolerant fallback
scores the newest public listings, so "tomatos" still finds "Tomatoes".

Search currently uses `icontains`, which cannot use a normal index. Before the
listing table grows, add a Postgres trigram (`pg_trgm`) or full-text index and
switch the query to it.

## Project Structure

```
config/          Settings, URLs, storage helper
accounts/        Custom user, profile, signup
listings/        Categories, listings, images, likes
chat/            Buyer/farmer conversations, consumer, and WebSocket route
notifications/   In-app notifications and email outbox
templates/       Base shell, marketplace pages, auth pages, and profile pages
assets/          Tailwind source
static/          Built CSS and vendored JavaScript
AGENTS.md        Agent instructions and frontend contract
```

All marketplace and placeholder templates are present under `templates/`.
`templates/base.html`, `templates/account/`, `templates/socialaccount/`, and
`templates/accounts/` keep login, signup, email verification, password reset,
and the profile pages working. New marketplace templates should live under
`templates/` and extend `base.html`.

`requirements-future.txt` pins infrastructure packages (Celery) that the app
does not import yet, so they stay out of the deployed environment until a
feature needs them.

## Agent Instructions

The frontend teammate's agent should read [AGENTS.md](AGENTS.md) first. It
carries the working contract:

- Every route, URL name, HTTP method, and permission rule.
- The exact context variables each view passes, including pagination,
  search/filter values, forms, and listing/profile model fields.
- Form fields, file-upload limits, CSRF requirements, and redirect targets.
- The template inventory, styling rules, known traps, and definition of done.

The short version: keep the existing templates, extend `base.html`, use
`{% url %}` with the documented names, and include `{% csrf_token %}` in every
POST form. The views already supply the variables; no Python changes are needed
for a visual change.

## Tests

```bash
python manage.py test --settings=config.settings_test
```

The suite runs 488 tests covering models, forms, permissions, search, chat,
notifications, rate limiting, and every rendered template.

CI runs that suite, checks for missing migrations, runs `check --deploy` with a production-like environment, verifies `collectstatic`, and audits `requirements.txt` with `pip-audit`. Dependabot and CodeQL are configured in `.github/`.

Demo listings, when present, belong to the `demo-farmer@example.com` account.
Remove them, their photos, and that account with
`python manage.py delete_demo_listings`; `--dry-run` reports the counts first.
Removal is permanent, including the stored photos.

## Deployment

1. Set `DEBUG=False`, a unique `SECRET_KEY`, `ALLOWED_HOSTS`, and `CSRF_TRUSTED_ORIGINS`. If the app sits behind a proxy that terminates TLS, set `TRUST_X_FORWARDED_PROTO=True` and make the proxy **replace** `X-Forwarded-Proto` with its own scheme; a forwarded client value would let plain HTTP bypass the HTTPS redirect. Leave it off when the app is exposed directly.
2. Configure `EMAIL_HOST`, `DEFAULT_FROM_EMAIL`, and credentials (the Mailjet values above). allauth sends verification links, so signup fails without working SMTP, and the app refuses to boot when `EMAIL_HOST` or `DEFAULT_FROM_EMAIL` is empty with `DEBUG=False`.
3. Point `DATABASE_URL` at the Supabase transaction pooler (port 6543) and `DIRECT_URL` at the **Session pooler** string (port 5432). The free tier has no IPv4 add-on and the direct connection is IPv6-only, so the session pooler is the only option that works from an IPv4 host. The web process only ever uses `DATABASE_URL`.
4. Run migrations on the direct connection: `python manage.py migrate --settings=config.settings_direct`. Then load the committed snapshots on the same direct connection: `python manage.py import_psgc --settings=config.settings_direct` and `python manage.py import_public_markets --settings=config.settings_direct`. Both are idempotent; without them the Location autocomplete and the "Direct to market" panel render their empty states.
5. Create the shared cache table on the direct connection: `python manage.py createcachetable --settings=config.settings_direct`. allauth's login throttles use it.
6. Configure `SUPABASE_S3_*` so uploads persist. The app filesystem is disposable.
7. Change the default `example.com` row in **Admin → Sites** to your domain.
8. Run `python manage.py collectstatic --noinput`. WhiteNoise serves the collected static files from `staticfiles/`.
   The `Procfile` starts `daphne -b ${DAPHNE_BIND:-127.0.0.1} -p ${PORT:-8000} config.asgi:application`, so HTTP and chat WebSockets are served by the same ASGI process. Daphne is single-process: to scale out, run several instances behind the proxy and set `REDIS_URL` so messages cross processes — without it, each process has its own in-memory layer and users on different workers cannot see each other's messages. The proxy must forward the `Upgrade` and `Connection` headers and keep the socket open for long-lived connections.
9. Run `python manage.py check --deploy`. `W005` and `W021` are expected until every subdomain is HTTPS-only; enabling HSTS subdomains or preload early can make HTTP-only subdomains unreachable and is slow to undo.
10. Set the proxy request body limit to at least 30 MB (nginx: `client_max_body_size 30m;`). Django spools oversized bodies to disk before form validation, so the proxy should reject them first.
11. CSP is enforced by `SECURE_CSP`; violations are posted to `/csp-report/`. Inline scripts use the per-request `csp_nonce`. Review the reports before adding external sources, and check allauth's email-management pages if you change `script-src`.
12. Set `DJANGO_ADMIN_PATH` to a deployment-specific value and restrict that path at the proxy (IP allowlist or VPN). Django’s admin login is outside allauth’s rate limits, so the proxy is the throttle.
13. Schedule `python manage.py send_notification_emails` every 1–2 minutes (Render Cron Job or equivalent). Without it, in-app notifications still work but email deliveries stay `pending`.
14. Schedule `python manage.py snapshot_reference_prices` once per trading day (Render Cron Job). Without it, the reference panels show the last snapshot with its date, or say there is not enough recent data.
15. Import the department's published prices with `python manage.py import_external_prices <file.csv> --source "Department of Agriculture"`. The file needs `category,unit,date,price`; re-importing corrects a row, an unknown category is reported, and no screen types a price in.
16. Schedule `python manage.py expire_listings` once a day (Render Cron Job). Without it, no listing ever expires. `--days N` overrides `LISTING_EXPIRY_DAYS` for one run, `--dry-run` reports first, and a listing with a pending or accepted offer is skipped until the deal settles.

## Supabase Notes

- Supabase's direct connection (port 5432) is IPv6-only, and the free tier has no IPv4 add-on. Use the **Session pooler** string for `DIRECT_URL`; it runs migrations fine.
- Passwords with reserved characters (`[`, `]`, `#`, `/`, `:`, `?`, `@`, spaces) are percent-encoded by `config/database.py` before parsing, so a password copied verbatim from the dashboard still works. A literal `%` is escaped as well, while an existing `%XX` escape is left intact.
- Django connects directly to Postgres. Disable the Supabase Data API, or revoke the `anon` and `authenticated` grants on `public`, so `accounts_user` is not exposed.
- Never put the Supabase `service_role` key in Django.
- Set `SUPABASE_S3_REGION` to the region shown in **Storage → S3 connection**. A wrong region causes `SignatureDoesNotMatch`.
- Public bucket: leave `SUPABASE_S3_QUERYSTRING_AUTH` empty. Private bucket: set it to `True`.

## Troubleshooting

| Symptom | Fix |
| --- | --- |
| `DATABASE_URL must be set` | Add `DATABASE_URL` to `.env`, for example `sqlite:///db.sqlite3` locally. |
| Google button missing | Set both Google credentials and restart. |
| `redirect_uri_mismatch` | Register the exact callback URL in Google Cloud Console. |
| CSRF failure on deployed forms | Add the `https://` origin to `CSRF_TRUSTED_ORIGINS`. |
| Cursor errors on Supabase | Run schema commands with `--settings=config.settings_direct` so they use `DIRECT_URL`, not the transaction pooler. |
| `nodename nor servname provided` for the direct host | Supabase's direct connection is IPv6-only. Copy the **Session pooler** string (port 5432) into `DIRECT_URL` instead. |
| `password authentication failed` on the pooler | Check the password is not still wrapped in the `[ ]` from the connection-string placeholder, then reset it in **Database settings** and re-copy both strings. |
| `does not appear to be an IPv4 or IPv6 address` | A password contains `[` or `]`. `config/database.py` percent-encodes reserved password characters, so update the app if this still appears. |
| Uploaded photos missing after redeploy | Configure `SUPABASE_S3_*`. |
| Chat never connects and logs `Connect call failed ('127.0.0.1', 6379)` with `DEBUG=False` | `REDIS_URL` is set but no Redis is running. Start Redis there, or clear `REDIS_URL` for the in-memory layer. Local development (`DEBUG=True`) falls back to memory automatically. |
| `zsh: no matches found` on a pip install with brackets | Quote the package name, e.g. `"psycopg[binary]"`. |