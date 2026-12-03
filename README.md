# Agricultural E-commerce Platform

A marketplace for Philippine produce, built with Django and server-rendered
templates. Farmers list what they have harvested, buyers search it, save what
they like, and the two sides talk and settle a price in chat.

[![CI](https://github.com/kvnwave/Agricultural-Ecommerce-Platform/actions/workflows/ci.yml/badge.svg)](https://github.com/kvnwave/Agricultural-Ecommerce-Platform/actions/workflows/ci.yml)
[![CodeQL](https://github.com/kvnwave/Agricultural-Ecommerce-Platform/actions/workflows/codeql.yml/badge.svg)](https://github.com/kvnwave/Agricultural-Ecommerce-Platform/actions/workflows/codeql.yml)
![Django](https://img.shields.io/badge/Django-6.1-092E20?logo=django&logoColor=white)
![Python](https://img.shields.io/badge/Python-3.14-3776AB?logo=python&logoColor=white)

## Table of Contents

- [About](#about)
- [Features](#features)
- [Tech Stack](#tech-stack)
- [Architecture](#architecture)
- [Project Structure](#project-structure)
- [Getting Started](#getting-started)
- [Configuration](#configuration)
- [Deployment](#deployment)
- [Security](#security)
- [Tests](#tests)
- [How to Contribute](#how-to-contribute)
- [What's Next](#whats-next)
- [License](#license)
- [Acknowledgements](#acknowledgements)
- [Author](#author)

## About

Farmers post a listing: the commodity, a price per unit and the day it is
ready. Buyers browse a feed of what is available, narrow it down by category,
condition, price or place, and save what they are watching. When someone is
interested, they open a chat with the farmer, and either side can put a number
on the table as an offer. Accepting an offer records the deal, which is what
the sales page, the ratings and the staff panels all read from.

Two things shape the design more than anything else:

- **Places are barangays, not cities.** The location field suggests PSA PSGC
  barangays, because "Lucena City" is far too coarse for a meet-up point.
- **Prices are public.** The marketplace publishes its own reference price per
  commodity (a category plus a unit) from the median of recent asking prices,
  so a farmer posting tomatoes can see what tomatoes have been fetching.

Everything is rendered on the server. There is no REST API, no SPA, and no
separate frontend build; htmx handles the small in-place updates, and the pages
keep working without JavaScript.

## Features

| Feature | What it does |
| --- | --- |
| Email login with verification | Mandatory email confirmation, optional Google sign-in |
| Buyer and farmer roles | Chosen at signup; a buyer can upgrade, officers are granted by staff |
| Profiles | Display name, photo, cover, location, farm details, notification and language preferences |
| Two-factor authentication | TOTP plus recovery codes, required for staff |
| Listings | Create, edit, delete, up to 5 photos, draft/active/sold-out/archived/expired, ready date, on-device draft autosave |
| Browse and search | Continuous scroll, instant search with typo tolerance, filters for category, condition, price, location |
| Saved listings | One heart per listing, a saved page, and saved-search alerts by email |
| Places and markets | PSGC barangay suggestions, and the nearest public markets from OpenStreetMap |
| Reviews and follows | A rating for each accepted deal, and a follow that floats a farmer higher in the feed |
| Chat | Live WebSocket conversations, quick replies, price offers with a low-offer warning |
| Orders | The deal recorded when an offer is accepted, with sales and purchase history |
| Reference prices | Daily median and middle half per commodity, its history page, and outside prices imported for comparison |
| Notifications | In-app, plus an email outbox drained by a command; market-price notices for farmers |
| Staff tools | Monitoring, price flags, complaints, accounts, farmer reports, an append-only audit log |
| Filipino | English source strings with a Filipino catalog, per-account language preference |

## Tech Stack

- **Django 6.1.3** and **Python 3.14**, with **django-allauth 65.22** for
  login, Google sign-in and TOTP
- **Django Channels 4.3** with **Daphne**, so one ASGI process serves HTTP and
  the chat WebSocket
- **SQLite** for local development, **Supabase Postgres** in production
- **Supabase Storage** over the S3 protocol (django-storages) for photos
- **Tailwind CSS v4** through its npm CLI, with **htmx 2.0.11** vendored in
  `static/js/`
- **WhiteNoise** for collected static files
- **Mailjet's HTTPS API** (or Gmail SMTP) for email

## Architecture

```
 browser ── HTTP ──┐
                   ├── Daphne (ASGI) ── Django ─┬── SQLite (dev) / Supabase Postgres
 browser ── WS ────┘        │                   ├── Supabase Storage or media/
                            │                   ├── Mailjet (HTTPS) or SMTP
                            │                   └── Redis channel layer (only when REDIS_URL is set)
                            └── templates render the page, including every htmx fragment

 scheduler ── management commands ── the same Django code
```

A few consequences worth knowing before reading the code:

- **One process, two protocols.** `daphne` serves HTTP and upgrades the chat
  socket, which a WSGI worker cannot do. Running more than one process needs a
  shared channel layer; set `REDIS_URL`.
- **The database URL decides a lot.** The web process uses Supabase's
  transaction pooler on port 6543, while migrations, `createcachetable` and the
  data imports go through `config.settings_direct` and `DIRECT_URL` (port
  5432), because the pooler cannot hold the session state those commands need.
- **Photos never touch the app filesystem in production.** Supabase Storage is
  configured through `SUPABASE_S3_*`; without it uploads go to `media/`.
- **Email is queued, not sent inline.** Chat notifications write rows, and
  `send_notification_emails` drains them, so a slow SMTP server never delays a
  WebSocket broadcast.
- **Nothing is computed in the browser.** The reference price, the market
  suggestions and every filtered list arrive already rendered.

## Project Structure

```
config/          Settings, URLs, database URL handling, storage, mail, rate limits
accounts/        Custom user, profile, signup, lockout, username policy, allauth adapters
listings/        Categories, listings, photos, likes, saved searches, places, views
chat/            Conversations, messages, offers, the WebSocket consumer
orders/          The deal recorded when an offer is accepted
reviews/         Ratings tied to an accepted offer
pricing/         Reference prices, their history, and imported outside prices
notifications/   In-app notifications, the email outbox, and its commands
staffpanel/      Staff monitoring, price flags, complaints, farmer reports
auditlog/        The append-only staff action log
templates/       Every page: marketplace, account, allauth shells, email
assets/css/      Tailwind source and theme tokens
static/          Built CSS and vendored JavaScript
locale/fil/      The Filipino catalog (edit the .po, then compile the .mo)
scripts/         Small tools, including the dependency-free .po compiler
docs/            Design specs written before larger changes
AGENTS.md        The route/context/form contract for agents and contributors
```

`AGENTS.md` is the detailed one. When a view, a template or a product rule
changes, it changes in the same commit.

## Getting Started

You need Python 3.14, Node.js 20 or newer, and Git.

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

Generate a secret key with:

```bash
python -c "from django.core.management.utils import get_random_secret_key as k; print(k())"
```

Then run two terminals, because the CSS is watched separately from Django:

```bash
# 1. rebuild Tailwind on change
npm run watch

# 2. Django (Daphne replaces the development server)
python manage.py runserver
```

Open <http://127.0.0.1:8000/>. The admin sits at `/control-panel/` unless
`DJANGO_ADMIN_PATH` says otherwise. Build the CSS once without watching with
`npm run build`.

The two imports load the committed snapshots: 42,036 barangays and the public
markets from OpenStreetMap. Both are idempotent, and an empty table is
supported — the location field falls back to plain text.

If you want something to look at, `python manage.py seed_demo_listings` creates
a demo farmer with eight listings and real produce photos, and
`seed_simulation --count 50` adds a busier feed with Filipino names.
`delete_demo_listings` and `delete_simulation_data` remove them again.

### Compile the translations

Development machines usually have no gettext, so the repository ships a small
compiler:

```bash
.venv/bin/python scripts/compile_po.py locale/fil/LC_MESSAGES/django.po locale/fil/LC_MESSAGES/django.mo
```

Commit both the `.po` and the `.mo`. A Filipino speaker can edit the wording in
the browser at `/control-panel/rosetta/files/project/` (staff only); rosetta
writes the `.po` but does not compile it, so run the command afterwards.

## Configuration

Everything is environment variables. Copy `.env.example`, and never commit
`.env`: the example ships with production-safe defaults, which means local
development must set `DEBUG=True`.

| Variable | Purpose |
| --- | --- |
| `SECRET_KEY` | Django signing key. Required. |
| `DEBUG` | `True` locally, `False` in production. |
| `ALLOWED_HOSTS` | Comma-separated hostnames. |
| `DATABASE_URL` | `sqlite:///db.sqlite3` locally, the Supabase transaction pooler in production. |
| `DIRECT_URL` | Direct or session connection (port 5432) used by `config.settings_direct`. |
| `DB_SSL_REQUIRE` | Force TLS for remote databases; defaults to on outside `DEBUG`. |
| `LOCAL_DB_WRITES` | Set to `1` to allow writes while `DEBUG` points at the shared Supabase database. |
| `CSRF_TRUSTED_ORIGINS` | Public HTTPS origins. |
| `TRUST_X_FORWARDED_PROTO` | Trust the proxy's `X-Forwarded-Proto`, only when the proxy overwrites it. |
| `DJANGO_ADMIN_PATH` | Admin URL path; defaults to `control-panel/`. |
| `DAPHNE_BIND` | Interface the `Procfile` binds; loopback by default. |
| `REDIS_URL` | Channel layer for chat; required with more than one process. |
| `SUPABASE_S3_ENDPOINT`, `SUPABASE_S3_ACCESS_KEY`, `SUPABASE_S3_SECRET_KEY`, `SUPABASE_BUCKET`, `SUPABASE_S3_REGION` | Supabase Storage. Without them uploads go to `media/`. |
| `SUPABASE_S3_QUERYSTRING_AUTH`, `SUPABASE_S3_CUSTOM_DOMAIN` | Signed URLs for a private bucket, and an optional custom domain. |
| `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET` | Google login; the button appears only when both are set. |
| `MFA_TOTP_ISSUER` | Name shown in authenticator apps. |
| `STAFF_MFA_REQUIRED` | Defaults to `True`. `False` is a documented break-glass measure only. |
| `MAILJET_API_KEY`, `MAILJET_SECRET_KEY` | Transactional mail over HTTPS. Both set switches production off SMTP. |

### Email

Local development prints messages to the console. Production uses Mailjet's
Send API when both keys are set and falls back to Gmail SMTP otherwise, since
some hosts block outbound SMTP ports.

To send real mail from `runserver` while `DEBUG` stays on, set
`EMAIL_SMTP_IN_DEBUG=True`; leave it unset for ordinary work so nothing leaves
the machine by accident. A Gmail sender needs an **App Password** with 2-Step
Verification on, it must match `DEFAULT_FROM_EMAIL`, and one account tops out
at 500 messages a day.

A message the API refuses raises `MailjetError`, which the account adapter
catches and reports in the flash stack, so signup still completes instead of
returning a 500. Accounts created while delivery was down stay unverified and
need a verification resend once mail works again.

Links inside email are absolute and come from the `django.contrib.sites` row.
For a LAN demo the row points at `192.168.x.x:8000`, and that address also has
to be in `ALLOWED_HOSTS` and `CSRF_TRUSTED_ORIGINS`, with the server bound to
every interface. Set it back to the public domain when you deploy, or every
link in every email breaks.

### Google login

Create a Web OAuth client and register these redirect URIs:

```
http://localhost:8000/accounts/google/login/callback/
http://127.0.0.1:8000/accounts/google/login/callback/
https://<your-domain>/accounts/google/login/callback/
```

Social signup goes through `/accounts/social/<provider>/start/<role>/` so the
person picks buyer or farmer before Google sends them back.

## Deployment

1. Set `DEBUG=False`, a fresh `SECRET_KEY`, `ALLOWED_HOSTS` and
   `CSRF_TRUSTED_ORIGINS`. Behind a TLS-terminating proxy, set
   `TRUST_X_FORWARDED_PROTO=True` and make the proxy **replace** the header.
2. Point `DATABASE_URL` at the Supabase transaction pooler (port 6543) and
   `DIRECT_URL` at the session pooler (port 5432). The free tier has no IPv4
   add-on, so the session pooler is the only direct route from an IPv4 host.
3. Migrate and import on the direct connection:
   `python manage.py migrate --settings=config.settings_direct`, then the same
   for `import_psgc`, `import_public_markets` and `createcachetable`.
4. Configure `SUPABASE_S3_*` so photos survive a redeploy.
5. Change the `example.com` row in **Admin → Sites** to your domain.
6. Run `collectstatic --noinput`. The `Procfile` starts
   `daphne -b ${DAPHNE_BIND:-127.0.0.1} -p ${PORT:-8000} config.asgi:application`;
   the proxy must forward `Upgrade` and `Connection` for chat, and its body
   limit should be at least 30 MB.
7. Set `DJANGO_ADMIN_PATH` to something unguessable and restrict that path at
   the proxy. Django's admin login sits outside allauth's throttles.
8. Schedule the commands: `send_notification_emails` every 1–2 minutes,
   `snapshot_reference_prices` once per trading day, `expire_listings` daily.
9. Run `python manage.py check --deploy`. `W005` and `W021` are expected until
   every subdomain is HTTPS-only.

### Vercel

Vercel detects Django from `manage.py` and, because both `WSGI_APPLICATION` and
`ASGI_APPLICATION` are set, loads the ASGI app (`config.asgi:application`) as a
single function. `vercel.json` runs `build.py`, which collects static files and,
on a production deployment only, applies migrations over `DIRECT_URL`.
`.python-version` pins Python 3.14, the version CI and local development use.
`.vercelignore` keeps `.venv/`, `node_modules/`, uploads and `.env` out of the
upload.

Set these project environment variables before the first build:

| Variable | Value on Vercel |
| --- | --- |
| `SECRET_KEY`, `DJANGO_ADMIN_PATH` | As in production; settings refuse to load without them when `DEBUG` is false. |
| `DEBUG` | `False` |
| `ALLOWED_HOSTS` | Only extra hosts: the deployment URL and the project's production domain Vercel assigns are accepted automatically. |
| `CSRF_TRUSTED_ORIGINS` | Those Vercel origins are added automatically too; list a custom domain here. |
| `DATABASE_URL` | Supabase transaction pooler (port 6543). |
| `DIRECT_URL` | Supabase session pooler (port 5432); production builds migrate here. |
| `REDIS_URL` | Chat: the in-memory channel layer only coordinates one function instance. |
| `SUPABASE_S3_*`, `SUPABASE_BUCKET` | Photos; the function filesystem is ephemeral. |
| `MAILJET_API_KEY`, `MAILJET_SECRET_KEY` | Account mail, over HTTPS rather than SMTP. |

Differences from the `Procfile` host:

- Static files are collected at build time and served from the CDN; WhiteNoise
  covers local development.
- SQLite cannot work: the function filesystem is read-only, so a database file
  accepts the build's migrations and then refuses the first session write. The
  build stops with an explanation unless `DATABASE_URL` is the Supabase
  transaction pooler (and `DIRECT_URL` the session pooler). Pointing both hosts
  at the database the other deployment already uses is the whole migration; no
  data has to be copied.
- The filesystem is writable only at `/tmp` and does not survive a deployment,
  so SQLite, `media/` and anything else written to disk are gone after the next
  one.
- Every request and WebSocket connection runs in a function instance. The
  scheduled commands (`send_notification_emails`, `snapshot_reference_prices`,
  `expire_listings`) need Vercel Cron or another scheduler; the build does not
  start them.
- A preview deployment skips migrations by design, because it shares the
  production database. Run
  `python manage.py migrate --settings=config.settings_direct` by hand when a
  preview needs newer tables.

## Security

- allauth throttles login, signup, password reset and email confirmation through
  the shared database cache, so the limits hold across workers. Five failed
  sign-ins lock an account for 15 minutes; every entry point enforces it.
- `config.ratelimit.RequestRateLimitMiddleware` caps every request at 600/min
  per signed-in account and 240/min per anonymous address. Static files, media
  and `/healthz/` are exempt. Search, likes, listing creation, reviews, follows
  and uploads have lower per-action limits on top.
- A staff account must enrol a TOTP authenticator before any page loads.
- The CSP is enforced by `SECURE_CSP` and violations are posted to
  `/csp-report/`; inline scripts use the per-request `csp_nonce`.
- Uploads are re-encoded to strip EXIF and GPS, capped at 5 MB and 12 megapixels
  each.
- A local server pointed at the shared Supabase database refuses POST, PUT,
  PATCH and DELETE until `LOCAL_DB_WRITES=1` is set, so a stray click cannot
  change production data.
- Blocked requests and failed sign-ins go to the `security` logger for the
  platform to alert on.
- Never put the Supabase `service_role` key in Django, and disable the Supabase
  Data API or revoke its `anon` and `authenticated` grants.

## Tests

```bash
python manage.py test --settings=config.settings_test
```

The suite is about 995 tests and covers models, forms, permissions, search,
chat, notifications, pricing, the staff panels and every rendered template.
`config.settings_test` pins SQLite even when `.env` points at Supabase, because
the test runner creates and drops a real database.

Before opening a pull request, also run:

```bash
python manage.py makemigrations --check --dry-run
npm run build
git diff --exit-code -- static/css_output/output.css
```

CI runs the same checks and adds `check --deploy` with production-like
variables, `collectstatic`, a `pip-audit` of `requirements.txt`, Dependabot and
CodeQL.

## How to Contribute

1. Read [AGENTS.md](AGENTS.md) first. It carries the route, context and form
   contract, the product rules that are not up for casual change, and the
   verification steps.
2. Branch off the current work, keep a change to one subject, and run the
   checks above before you push.
3. Follow the commit style already in the log: `type (area): lowercase summary`,
   for example `fix (listings): keep the picker notes out of the form`.
4. Keep the design specs in `docs/superpowers/specs/` in step with the code.
   A reviewer should never have to choose between the two.
5. If you change copy, add it to the template with `{% translate %}` and to
   `locale/fil/LC_MESSAGES/django.po`, then compile the `.mo`.

Bug reports are most useful with the URL, the account role, and what you
expected to see.

## What's Next

- **SMS notifications.** The profile preference is stored and visible in the
  admin, but no sender exists yet.
- **A real search index.** Search uses `icontains`, which cannot use an index;
  a Postgres trigram or full-text index is the next step before the listing
  table grows.
- **A scheduler in the repository.** The three commands above assume a cron job
  the project does not ship.
- **A logo.** The header and the auth pages still render the word `logo`.
- **Celery.** Pinned in `requirements-future.txt` and deliberately not
  installed; move a package into `requirements.txt` when code starts importing
  it.

Analytics was removed from the project and is intentionally not planned.

## License

There is no `LICENSE` file yet, which means all rights are reserved for now. If
you want to use, fork or redistribute this code, open an issue and ask first.

## Acknowledgements

- [Philippine Statistics Authority](https://psa.gov.ph/) for the PSGC
  hierarchy, republished by
  [open-admin-data/philippines-administrative-divisions](https://github.com/open-admin-data/philippines-administrative-divisions)
  (CC-BY-4.0)
- [OpenStreetMap](https://www.openstreetmap.org/copyright) contributors for the
  public markets (ODbL)
- [Wikimedia Commons](https://commons.wikimedia.org/) contributors for the
  category and demo photographs, credited per file in
  `listings/data/category_photo_credits.json` and `demo_photo_credits.json`
- [randomuser.me](https://randomuser.me/) for the simulated farms' portraits
- The Django, django-allauth, Django Channels, htmx and Tailwind teams
- [Supabase](https://supabase.com/) for Postgres and object storage, and
  [Mailjet](https://www.mailjet.com/) for transactional mail

## Author

Built by [Kevin Aguilera (@kvnwave)](https://github.com/kvnwave). Open an
issue on this repository for questions, bug reports or collaboration.
