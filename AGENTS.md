# Agent instructions

This is the operating manual for AI agents working on the Agricultural
E-commerce Platform. It replaces the deleted `docs/frontend-instructions.md`;
the previous version of that document remains in git history.

## Read this first

- **You are taking over the marketplace frontend.** The Django views, URLs,
  models, forms, permissions, and authentication flow are the contract. The
  markup is not.
- **The current templates are the baseline, not a blank slate.** They render,
  and the full suite passes. Improve them; do not delete them to start over.
- **Do not rename URL names, context variables, form field names, template
  paths, or the strings the tests assert.** Those are the interface between the
  frontend and backend.
- **Run the checks before calling a change done:** the test suite, the CSS
  build, and the migration check. See [Verification](#verification).
- **Ask before changing product behavior.** Pricing, roles, permissions,
  search semantics, listing limits, status rules, and authentication are
  product decisions, not styling choices.
- **Keep the specs in step.** When a decision changes the design or the
  contract, update the matching file in `docs/superpowers/specs/` (and its
  status) in the same change. A reviewer should never have to choose between
  the code and a spec that describes an older decision.

### Source-of-truth order

1. Running code and the test suite.
2. This file for the route/context/form contract and working rules.
3. `README.md` for setup, environment, and deployment.
4. Commit history for earlier variants.

If two sources disagree, stop and reconcile them. Do not silently pick one.

## Project snapshot

A Django marketplace for agricultural products. Farmers post produce listings;
buyers browse and save them.

| Area | State |
| --- | --- |
| Email and Google login, buyer/farmer roles, profile photo | Done |
| Farmer listings: create, edit, delete, up to 5 photos | Done |
| Browse, search, filter, like/save listings | Done |
| Sold-out status with restock note | Done |
| Reviews (accepted-offer ratings) and farmer follows | Done |
| Marketplace frontend templates | Present and passing |
| Buyer/farmer chat (Channels WebSocket) | Done |
| Notifications (in-app + email outbox) | Done, including market-price notices; SMS deferred |

### Stack

- Django 6.1.3, Python 3.14, django-allauth 65.22
- Django Channels 4.3 with Daphne for the chat WebSocket; Redis channel layer
  only when `REDIS_URL` is set
- SQLite for local development; Supabase Postgres for production
- Supabase Storage (S3 protocol, via django-storages) for uploaded photos
- Tailwind CSS v4 through the npm CLI; htmx 2.0.11 vendored in `static/js/`
- The Django admin is themed with django-unfold 0.112 (sidebar, tables, and
  the staff dashboard at the admin index)
- Server-rendered Django templates. There is no REST API, SPA, or separate
  frontend build.
- WhiteNoise serves collected static files in production.

### Deliberately absent

Do not add these without an explicit product decision:

- Analytics. The `analytics` app was removed; do not resurrect it.
- A REST or GraphQL API.
- A JavaScript framework or client-side router.
- Celery or Redis-as-a-broker. Celery is pinned in
  `requirements-future.txt` but not installed; move a package into
  `requirements.txt` only when code starts importing it. Channels and Daphne
  are installed because chat imports them.

## Verification

### Setup

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
npm install
cp .env.example .env      # then set SECRET_KEY and DEBUG=True
python manage.py migrate
python manage.py createcachetable
python manage.py import_psgc
python manage.py import_public_markets
python manage.py createsuperuser
```

### Run

Use two terminals:

```bash
# Terminal 1: rebuild Tailwind CSS on change
npm run watch

# Terminal 2: Django
python manage.py runserver
```

Open `http://127.0.0.1:8000/`. Admin is at `/control-panel/` by default; the
path is configurable with `DJANGO_ADMIN_PATH`.

### Compile translations

The development machines do not ship gettext. Edit the catalog, then build it:

```bash
.venv/bin/python scripts/compile_po.py locale/fil/LC_MESSAGES/django.po locale/fil/LC_MESSAGES/django.mo
```

Commit both the `.po` and the `.mo`.

A Filipino speaker can edit the wording in the browser instead: rosetta sits at
`/control-panel/rosetta/files/project/` (staff only, behind the admin path) and
writes `django.po` directly. It does not compile, so the command above still
builds the `.mo`. A string only appears there once the page that prints it uses
`{% translate %}`.

### Test and check

```bash
python manage.py test --settings=config.settings_test
python manage.py makemigrations --check --dry-run
npm run build
git diff --exit-code -- static/css_output/output.css
python manage.py check --deploy
python manage.py collectstatic --noinput
```

`config.settings_test` deliberately pins the database to local SQLite even if
`.env` points at Supabase. Do not remove that isolation.

`check --deploy` expects production-like environment variables. CI sets them;
run it locally only with a production-like `.env`.

### Development login

There is no development auto-login. Anonymous visitors stay anonymous in
`DEBUG`, so login redirects, 403s, and 404s behave as they do in production.
Use `python manage.py createsuperuser` for staff access.

### Database and storage

- The database is whatever `.env` names. `sqlite:///db.sqlite3` works fully
  offline; a Supabase `DATABASE_URL` makes a local `runserver` show the
  deployment's data, and in that combination `DEBUG` installs
  `config.local_db_guard`, which refuses POST, PUT, PATCH and DELETE until
  `LOCAL_DB_WRITES=1` is set, so a stray click cannot change the shared
  database. Management commands are not covered by that guard. A running
  server keeps the `.env` it started with: `config.env.load_env_file` fills a
  value the process inherited empty, so switching the guard off takes a fresh
  `runserver`, not the autoreloader's restart. **Tests never
  follow this choice:** `config.settings_test` pins SQLite, because Django's
  test runner creates and drops a test database and Supabase will not hand one
  out.
- Production uses Supabase's transaction pooler (port 6543) for the web
  process. Schema commands use `config.settings_direct` and `DIRECT_URL`
  (direct or session connection, port 5432):

  ```bash
  python manage.py migrate --settings=config.settings_direct
  python manage.py createcachetable --settings=config.settings_direct
  ```

- Uploads go to `media/` locally and Supabase Storage when `SUPABASE_S3_*` is
  configured. The app filesystem is disposable in production.
- Never put the Supabase `service_role` key in Django.
- Never commit `.env`, `db.sqlite3`, `media/`, `staticfiles/`, or
  `node_modules/`.

## Architecture map

| Path | Responsibility |
| --- | --- |
| `config/` | Settings, root URLs, database URL handling, storage options |
| `config/mailjet.py` | Django email backend for Mailjet's HTTPS Send API, used when `MAILJET_API_KEY`/`MAILJET_SECRET_KEY` are set so production mail does not need SMTP |
| `config/htmx.py` | `HtmxRedirectMiddleware`: a redirect answered to an htmx request becomes `204` plus `HX-Redirect`, so an expired session loads the login page instead of swapping it into the element that asked |
| `config/permissions.py` | The staff powers — market data, moderation, staff creation — and `capability_required`; `accounts/templatetags/permissions.py` exposes the same check to templates as `can` |
| `config/unfold.py` | The admin theme: site labels, the marketplace green ramp, the sidebar groups, the light-only theme (`THEME`) and the dashboard callback name |
| `config/admin_csp.py` | `AdminCSPMiddleware`: replaces the CSP header for the admin path only, because Unfold's menus need `'unsafe-eval'` and inline styles; every public page keeps `SECURE_CSP` |
| `staffpanel/panel.py` | `panel()`: renders a staff page with `admin.site.each_context`, so every staff screen carries the control panel's shell, sidebar and title |
| `staffpanel/navigation.py` | Sidebar badges (open flags, open reports), the two capability checks behind them, and the environment label |
| `staffpanel/dashboard.py` | The admin index: totals, the open price flags and complaints, the selected item and its evidence. Reads only; every button posts to the existing queue views |
| `accounts/` | Custom user, profile, signup, username policy, role upgrade, allauth adapters |
| `listings/` | Categories, listings, images, likes, views, forms, admin, demo-data command |
| `listings/category_data.py` | Frozen two-level category taxonomy seeded by data migration |
| `listings/locations.py` | Fuzzy PSGC place lookup and `resolve_location` behind the listing form's Location field |
| `listings/data/psgc_places.csv.gz` | PSA PSGC 3Q 2026 places, loaded by `import_psgc` |
| `listings/data/public_markets.csv.gz` | OpenStreetMap public markets, loaded by `import_public_markets` |
| `listings/management/commands/import_psgc.py` | Idempotent PSGC loader for `PhilippinePlace` |
| `listings/management/commands/import_public_markets.py` | Idempotent market snapshot loader; `--fetch --save` refreshes it from Overpass |
| `listings/management/commands/fetch_category_photos.py` | One Commons photograph per category, parent and subcategory, into `Category.icon`, through the configured storage; a subcategory's article is found from its name and accepted only when the title starts with it; skips a category that already has one unless `--overwrite`, reports first with `--dry-run`, and `--parents-only` limits it to the 19 parents |
| `listings/management/commands/restore_category_photos.py` | Fills an empty `Category.icon` from the object name `category_photo_credits.json` records, after checking that storage holds it; downloads nothing, skips a category that already has a photograph, `--dry-run` reports first |
| `listings/data/category_photo_credits.json` | Attribution for the category photographs that command stored (author, licence, file page) |
| `listings/management/commands/seed_demo_listings.py` | Demo farmer (`demo-farmer@example.com`) with eight sample listings and real produce photos; `--drawn-photos` draws them instead; `delete_demo_listings` removes them |
| `listings/management/commands/seed_simulation.py` | 50 simulated farms (`@sim.example.com`) with one listing each, Filipino display names, randomuser.me portraits and a real produce photo per listing; `--count`, `--keep`, `--no-avatars`, `--drawn-photos` |
| `listings/management/commands/delete_simulation_data.py` | Deletes only the `@sim.example.com` accounts and their listings, photos and profiles; `--dry-run` reports first |
| `listings/management/commands/expire_listings.py` | Warns the owner `LISTING_EXPIRY_WARNING_DAYS` before a listing expires, then marks it expired; skips a listing with a pending or accepted offer; `--days`, `--dry-run` |
| `listings/demo_photos.py` | Product photo for a seed listing: the lead image of the produce's Wikipedia article, its licence recorded, with a drawn card as the fallback |
| `listings/data/demo_photo_credits.json` | Attribution for every Commons file the seed commands stored (author, licence, file page) |
| `chat/` | Conversations, messages, the contact log, WebSocket consumer, inbox and thread views |
| `notifications/` | In-app notifications, email outbox, delivery command, and the market-price notice command |
| `orders/` | The deal recorded when a farmer accepts an offer: snapshot of amount, unit, parties and listing title |
| `pricing/` | The marketplace's own reference price per commodity: one daily snapshot of the median asking price and its middle half |
| `pricing/management/commands/snapshot_reference_prices.py` | Writes one reference price row per commodity per trading day; idempotent, and `--date` backfills a missed day |
| `notifications/management/commands/notify_price_changes.py` | After the snapshot, tells farmers with an active paid listing that their commodity's median moved; `--date`, `--dry-run` |
| `pricing/management/commands/import_external_prices.py` | Imports an outside price file (`category,unit,date,price`); a re-import corrects the same source, commodity and day |
| `staffpanel/` | Staff-only monitoring of listings, prices and deals, plus the `PriceFlag` pricing queue, the `Report` complaint queue, and the append-only staff audit log. Every page is served under the control panel's path and rendered inside its shell |
| `auditlog/` | The append-only staff `AuditEntry`: actor and subject snapshot labels, action, source panel, and the read-only admin; written by `staffpanel.audit.record_staff_action` |
| `reviews/` | Ratings tied to an accepted offer; `Follow` itself lives in `accounts/` |
| `templates/` | Base shell, marketplace pages, account pages, allauth shells |
| `assets/css/input.css` | Tailwind source and theme tokens |
| `static/css_output/output.css` | Built CSS; committed and CI-checked |
| `static/js/htmx.min.js` | Vendored htmx |
| `static/js/browse-scroll.js` | Browse only: appends the next page when the bottom comes near, leaving the Load more link for no-JS and keyboard use |
| `static/js/browse-search.js` | Browse only: debounced instant results, search suggestions, and the search box plus filter `<dialog>` controls |
| `static/js/listing-likes.js` | Live card save counts and saved-grid refresh |
| `static/js/card-menu.js` | Card More options menu: closes on Escape/outside click, copies a listing link |
| `static/js/viewport-height.js` | Every page: publishes `visualViewport.height` as `--app-vh`, which the body's minimum height and the thread's full-height column read, so a phone's bottom toolbar and keyboard cannot cover the composer |
| `static/js/flash.js` | Notification dismissal, auto-hide, and popups for failed htmx requests |
| `static/js/security-dialogs.js` | Opens, focuses, and closes the Settings Email/Username/Password dialogs |
| `static/js/profile-dialog.js` | Opens, focuses, and closes the edit-profile dialog; upgrades the server-rendered open dialog to a modal |
| `static/js/email-change.js` | Ticks down the email-change resend cooldown and re-enables the button |
| `static/js/category-picker.js` | Listing form: branded category panel over the native select, one instance per `[data-category-picker]` field |
| `static/js/menu-dialog.js` | Category page: opens and closes the centred `#category-menu` dialog of parent-category links |
| `.github/workflows/` | CI, CodeQL |
| `requirements-future.txt` | Infrastructure packages not imported yet |

### Template inventory

All of these are present and tracked unless noted. New marketplace templates
must live under `templates/` and extend `base.html`.

| Template | Used by | Notes |
| --- | --- | --- |
| `base.html` | Every page | Header, navigation, messages, blocks |
| `admin/index.html` | `admin:index` (the Django admin, themed by Unfold) | The staff dashboard: queue of open flags and complaints, the selected item's detail, and its actions. An account without `MODERATE_LISTINGS` sees totals only |
| `listings/listings.html` | `listings_view` | Browse: search box, saved-search panel, category strip, banner, sort tabs with a `Filters` button, the filter sheet's `<dialog>`, results fragment |
| `listings/_filter_sheet.html` | Inside `listings.html`'s `#filter-dialog` | The filter sheet: a `<details>` row per filter (Category, Condition, Location, Free or paid), the price card with two handles over a two-tone track, its five labels, its value chips and its From/To boxes, and the `Clear all (n)` / `Show N` footer; every field is part of the page's one GET form |
| `listings/categories.html` | `category_index` | Parent categories, expandable subcategories, client-side search; a subcategory row carries its 24px photograph, or the 4px dot when it has none |
| `listings/_category_tile.html` | `listings/categories.html` | 48px parent tile: the category's photograph, or its monogram when `icon` is empty; expects `category` |
| `listings/category_detail.html` | `category_detail` | Shared category page from the "Category expanded" frame: search pill, breadcrumb, title, product count, location row, filter strip (Filter / Category / sort), the subcategory strip, product grid |
| `listings/_subcategory_strip.html` | `category_detail` | Sideways strip of 92 px subcategory tiles with an "All <parent>" tile first and the current category marked; expects `strip_all` and `strip_tiles` |
| `listings/_listing_card.html` | Included by browse, category pages and the saved grid | Expects `listing`; square photo with age and menu, title with the save heart, price and location, seller at the bottom |
| `listings/_card_menu.html` | Both listing cards | More options disclosure: Save/Remove save, Copy link, Report listing (red) |
| `listings/listing_detail.html` | `listing_detail` | Detail, photos, one action row (message, offer, save), seller footer |
| `listings/_like_button.html` | htmx response from `listing_like_toggle` | Expects `listing`, `is_liked`; `compact=True` renders the round cover heart, `bare=True` the plain heart in a card's title row |
| `listings/liked_listings.html` | `liked_listings` | Saved page shell; the grid lives in `_saved_results.html` |
| `listings/_saved_results.html` | `liked_listings` and its fragment response | Saved grid, pagination and empty state; swapped in by `static/js/listing-likes.js` |
| `listings/my_listings.html` | `my_listings` | Farmer dashboard; still the post-create/edit/delete landing page |
| `orders/sales.html` | `farmer_sales` | Sales: income, deal counts and the accepted-offer history |
| `staffpanel/base.html` | — | Shared shell for the staff pages: extends `admin/base.html`, prints the panel title, its note and any flash message |
| `staffpanel/monitor.html` | `staff_monitor` | Staff monitoring: totals, price outliers, latest listings and deals |
| `staffpanel/prices.html` | `staff_prices` | Staff comparison: the marketplace's price beside the imported published price, per commodity |
| `staffpanel/flags.html` | `staff_flags` | Pricing queue: open flags with Clear/Actioned, then recently settled |
| `staffpanel/reports.html` | `staff_reports` | Complaint queue: open reports with Resolved/Dismissed, then recently settled |
| `staffpanel/report_detail.html` | `staff_report_detail` | One report with its deal, listing, contact log, offers and messages |
| `staffpanel/users.html` | `staff_users` | Accounts: search and role/status filters, role switch and suspend/reinstate |
| `staffpanel/farmer_report.html` | `staff_user_report` | One farmer's generate form and earlier activity snapshots; a farmer row links to it |
| `staffpanel/analytics.html` | `staff_analytics` | System report: users, products, prices and transactions over 7/30/90 days |
| `staffpanel/audit.html` | `staff_audit` | Staff action log, newest first, filtered by action, staff member and date range |
| `staffpanel/admin_report.html` | `staff_admin_report` | Commodity price entries per admin over a date range, with a summary and detail rows |
| `staffpanel/report_form.html` | `report_create` | Reporter-facing form: subject summary plus one message box; a report with no target reads "Report a problem" |
| `listings/_owner_listing_card.html` | `my_listings`, profile listings panel | Owner card: status banner, stock/saves pills, Edit/Delete footer |
| `listings/listing_form.html` | `listing_create`, `listing_update` | Create/edit form; the price section fetches the reference panel |
| `pricing/_reference_panel.html` | `reference_lookup` (htmx) | Reference range, sample size and date under the listing form's category and unit, or the not-enough-data note |
| `pricing/history.html` | `reference_history` | Date-range log of one commodity's daily snapshots |
| `listings/listing_confirm_delete.html` | `listing_delete` | Delete confirmation |
| `partials/pagination.html` | Saved, dashboard | Expects `page_obj`; numbered Previous/Next links |
| `listings/_next_page.html` | `listings/_results.html` (browse) | Expects `page_obj`; one "Load more listings" link in `[data-listing-sentinel]` that `browse-scroll.js` follows, or the end line |
| `partials/flash.html` | `base.html` and `account/base_auth.html` | Level-aware message stack in one fixed top-center slot; every message is rendered server-side, plus the icon sprite `flash.js` also references |
| `partials/form_errors.html` | Listing, profile, username, review forms | Top-of-form error summary; expects `form` |
| `partials/avatar.html` | Profile and seller displays | Expects `avatar_user` or current `user`; `avatar_class` overrides the default `h-10 w-10` |
| `partials/back_link.html` | Page headers: listing detail, review form, username change, connected accounts, thread | One arrow and no text; expects `back_url` and `back_label`, the label naming the link for screen readers |
| `partials/category_picker.html` | Listing form, saved searches, price history | Expects `picker_id` and either `field` or `categories` + `selected_category_pk`; the select is what submits |
| `accounts/accounts.html` | `profile_view` | Owner shopfront: header, Listings / About / Reviews / Sales / Orders / Settings tabs, edit-profile dialog |
| `accounts/public_profile.html` | `farmer_profile` | Read-only seller shopfront: header, Listings / About / Reviews tabs, public listings |
| `accounts/_profile_header.html` | Both profile pages | Banner, avatar, name, handle, joined, location, role, rating, follower count and Follow button; expects `profile_user`, `is_owner`, `about_location`, `profile_rating`, `profile_review_count`, `follower_count`, `is_following` |
| `accounts/_profile_tabs.html` | Both profile pages | `?tab=` strip; Listings / About / Reviews, plus Sales for the owner who is a farmer, Orders for a buyer or a farmer with purchases, and Settings for the owner |
| `accounts/_profile_listings.html` | Both profile pages | Listings grid, count, pagination and empty state |
| `accounts/_about_panel.html` | Both profile pages | Joined, location, rating, role, listing count |
| `accounts/_reviews_panel.html` | Both profile pages | Reviews tab: "As a seller" / "As a buyer" sections, entries, `?rpage=` pagination, empty state |
| `accounts/_orders_panel.html` | `profile` (buyers) | Orders tab: spent, deal counts, accepted-offer list, `?page=` pagination, empty state |
| `accounts/_sales_panel.html` | `profile` (farmers) | Sales tab: income, deal counts, accepted-offer list with the buyer's name, `?page=` pagination, empty state; renders the same `sales_context` as `orders/sales.html` |
| `reviews/review_form.html` | `review_create` | Star pills and optional note for an accepted offer |
| `accounts/_profile_form.html` | `accounts.html` | Edit-profile dialog body (`ProfileForm`; avatar, cover, preferences) |
| `accounts/username_change.html` | `username_change` | Username form and cooldown (the no-JS page) |
| `accounts/_profile_settings.html` | `profile`, `security_card` | Owner-only Security card; also the fragment the card refetches after a dialog saves |
| `accounts/_username_dialog.html` | `username_change` (htmx) | Username dialog body |
| `accounts/_security_email.html` | `security_email` | Email addresses dialog body (htmx only); the no-JS page is allauth's packaged `account/email.html` |
| `accounts/_security_password.html` | `security_password` | Change / set password dialog body |
| `accounts/_security_google.html` | `security_google` | Connected Google account dialog body; allauth's `ConnectionsView` renders it |
| `accounts/_email_change.html` | `security_email_change` | Steps of the sign-in email change: warning, code, new address, sent |
| `account/base_entrance.html`, `account/base_manage.html` | allauth shells | Extend `base.html` |
| `account/login.html`, `account/signup.html` | allauth login/signup | Add Google buttons |
| `socialaccount/base_entrance.html`, `socialaccount/base_manage.html` | allauth social shells | Extend `base.html` |
| `chat/inbox.html` | `inbox` (URL name `chat`) | Inbox: unread count, then one hairline row per thread — avatar, name, listing title, last-message preview, date, listing photo, unread badge and the Bulk order chip; expects `conversations` (each with `other`, `unread`, `last_body`, `last_at`) and `unread_chats` |
| `chat/thread.html` | `chat_thread` | Thread: icon back link, who and their rating, a `View profile` link for a farmer, the listing card as a plain summary, the offer panel pinned under it (its own scroll cap), the bubble transcript with `Load older messages` and 12-hour times, and the pill composer that ends the column; there is no tab strip and no modal, the page empties the `footer` block, and its `<main>` is `flex-1`, so the composer holds the bottom of the visible screen above a phone's bottom toolbar |
| `chat/chat.html` | none | Retired placeholder; kept for history |
| `notifications/notifications.html` | `notifications_view` | Activity log: count tabs, day groups, avatar rows with an unread dot, quoted message previews, Decline/Accept on a pending offer, Mark all as read |
| `notifications/email/new_message.txt` / `.html` | Delivery command | New-message email; text part plus HTML alternative |
| `notifications/email/new_offer.txt` / `.html` | Delivery command | New-offer email; text part plus HTML alternative |
| `notifications/email/listing_expiring.txt` / `.html` | Delivery command | Listing-expiry reminder email; text part plus HTML alternative |
| `notifications/email/price_change.txt` / `.html` | Delivery command | Market-price-change email to a farmer with a paid listing |
| `notifications/email/saved_search.txt` / `.html` | Delivery command | Saved-search match email to the visitor who saved it |
| `notifications/email/event.txt` / `.html` | Delivery command | Shared email for a kind with no template of its own: new review, back in stock |
| `partials/language_switch.html` | Both shells | One green POST button offering the other language; the marketplace footer and the auth shell's page footer |
| `locale/fil/LC_MESSAGES/django.po` / `.mo` | `compile_po.py` | Filipino catalog; edit the `.po`, then compile it |
| `listings/saved_searches.html` | `saved_searches` | Create form plus the signed-in visitor's alerts and remove buttons |
| `email/base_email.html` | Every email with an HTML part | Shared shell: brand bar, card, blocks `headline`, `lead`, `cta`, `fallback`, `footer` |
| `email/_button.html` | Emails with a call to action | Green pill button; expects `url` and `label` |
| `account/email/<name>_subject.txt`, `<name>_message.txt` / `.html` | allauth | Subjects and bodies for the six account emails |
| `accounts/email/email_change_code`, `_confirm`, `_done` (`.txt` / `.html`) | `accounts/emails.py` | Sign-in code, confirm-new-address and address-changed mails |
| `listings/_search_panel.html` | `listings.html` | Landing saved-search panel: heading, up to three chips with match counts, `Manage`; expects `saved_search_chips` |
| `listings/_category_strip.html` | `listings.html` | "Categories" heading, then a sideways strip of parent-category photo tiles that ends with a `Show all` tile to `/categories/`; expects `category_tiles` |
| `privacy.html` | `privacy_notice` | RA 10173 notice: what is collected, why, retention, a Security section, owner choices; signup and the footer link it |
| `bare.html` | Error pages (500), allauth shells | Minimal shell without navigation |

## Non-negotiable product decisions

### Accounts and roles

- Email is the login identifier. Usernames are internal handles.
- Each account has exactly one email address (`ACCOUNT_MAX_EMAIL_ADDRESSES = 1`):
  allauth hides its add-address form, and the Settings Email dialog reports
  that the address cannot be changed there rather than offering a second one.
- Email verification is mandatory. An unverified account cannot log in.
- Google login is optional. Buttons appear only when both
  `GOOGLE_CLIENT_ID` and `GOOGLE_CLIENT_SECRET` are set.
- Every user has one profile, created by a `post_save` signal on `User`.
- The profile carries `barangay` for every role, `farm_name` and `farm_size`
  (hectares) for farmers, and `preferred_market` for buyers. `ProfileForm`
  removes the other role's fields, so a posted value the role cannot own is
  ignored rather than stored. `barangay` is filled once from the first
  published listing through `listings.locations.match_location`; later listings
  never overwrite it, and a listing that names only a city leaves it empty.
- Signup asks for a display name as well as the role. It is required, trimmed
  and saved to `Profile.display_name`, because that name is what every card,
  chat and profile page shows; without it a new account reads as
  "Buyer #12". `accounts.forms.save_profile_identity` writes the role and the
  name together.
- Roles are `buyer` and `farmer`, chosen at signup, plus `officer`
  (`Profile.Role.MARKET_OFFICER`) for a market data officer. Signup never
  offers the officer role; only a super-administrator grants or removes it, and
  it holds the market data pages and nothing else. `Profile.set_role()` is the
  only writer of the field: it refuses a value outside the choices, so an
  account cannot end up holding a role no page understands.
- A super-administrator may suspend one account's **market-price access**
  (`Profile.pricing_suspended_at`, `pricing_suspended_by`,
  `pricing_suspension_note`) pending an investigation, without closing the
  account or removing its role. `has_capability(..., MANAGE_MARKET_DATA)` is
  false while it is set, so `/control-panel/staff/prices/`, `/control-panel/staff/flags/` and
  `/control-panel/staff/analytics/` refuse with 403; every other power is untouched. The SRS
  asks for this where an administrator is suspected of manipulated or
  unverified pricing — there is no price-entry screen, so the flag guards the
  market-data pages, not a form.
- A buyer is an ordinary buyer account. The one difference is the listing's
  `bulk_order` flag: the farmer's inbox sorts an inquiry about that listing
  above the rest and marks it `Bulk order`, because it may be a large
  transaction. The buyer's own list keeps plain recency, and no account flag
  exists for it.
- An owner closes their own account from the Settings Danger zone, which first
  re-authenticates them: the password, or the typed username when the account
  has no usable password. Closing sets `is_active=False`, records
  `deactivated_at`/`deactivated_by`, and replaces the password hash so other
  sessions stop authenticating. The staff panel shows "Closed by owner" rather
  than "Suspended". Suspending from that panel opens a small confirmation with
  an optional reason, and the `AuditEntry` keeps the reason when one is typed.
- Deleting is separate from closing and needs the same re-authentication. It
  anonymizes the row (`accounts/deletion.py`): email becomes
  `deleted-<id>@invalid`, username `deleted-<id>`, names, photos, addresses and
  provider tokens go, and listings are archived. Offers, orders and reviews stay
  attached to the anonymous row, whose `Profile.public_name` is "Deleted
  account".
- Farmers can create and manage listings. Buyers can browse and save.
- `user.profile.avatar_url` prefers an uploaded avatar, then the Google
  picture, then an empty string. It is cached per profile instance.

### Usernames

- 3–30 characters.
- Letters, numbers, underscores, and hyphens only.
- Must start and end with a letter or number.
- Stored lowercase; uniqueness is case-insensitive.
- Reserved names such as `admin`, `support`, `farmer`, and `buyer` are
  rejected.
- The first change is immediate. Later changes have a 7-day cooldown.
- Staff bypass the cooldown.
- Every change is recorded in `UsernameHistory`.

### One farmer's report

`staff_user_report` (GET form, POST generate) snapshots one farmer's
listings and deals for a date range: listing count and active count, deal
count and gross, agreed/completed/semi-completed deals, reviews in range,
open price flags and open reports. The figures are written when Generate is
pressed and never recomputed, so a later price edit, deal or settlement
cannot restate them; `FarmerReport.save/delete`, a bulk delete, a queryset
update and a bulk update are refused, and the actor label survives their
deletion. A backwards range is
swapped. The link appears on farmer rows only; a buyer target is 403.
Generating is recorded in the staff audit log.

### Sign-in lockout

Five failed sign-ins lock the account for 15 minutes
(`accounts/lockout.py`, counters on `Profile`). Every entry point enforces it:
the allauth form, Django admin's login form (`MarketplaceAdminAuthenticationForm`)
and social login. A locked account is refused before the password is checked.
Every failed attempt gets the same message, whether the address exists, is
locked, or the password is wrong; the message still names the three ways out:
the lock times out, the person completes a password reset
(`ResetPasswordKeyForm.save` clears it), or staff press Unlock sign-in on the
staff users page (`staff_user_unlock`, recorded in the audit log). A
successful sign-in clears the count. When a lock has expired its counter is
reset, so the next failure starts a fresh five rather than immediately
re-locking. An unknown email is not counted, so attempts against an address
that does not exist cannot lock someone else's account. The counter update
locks the profile row so concurrent attempts cannot lose a failure.

### Listings

- URLs use `listing.public_id` (UUID), never the numeric `id`.
- Statuses: `draft`, `active`, `sold_out`, `archived`, `expired`.
- Public browse and detail show only `active` and `sold_out`.
- Owners can preview their own `draft`, `archived` and `expired` listings;
  everyone else gets 404.
- `expired` means the listing sat idle and left the market.
  `expire_listings` runs daily: it marks `active` and `sold_out` rows whose
  `updated_at` is older than `LISTING_EXPIRY_DAYS` (30) days as `expired`,
  skipping a listing with a pending or accepted offer, and reports through
  `--dry-run` / `--days`. The same run sends one reminder per idle stretch
  `LISTING_EXPIRY_WARNING_DAYS` (3) before the listing expires; saving the
  listing (or restoring it) starts a new warning. The form never offers the
  state: the status select
  omits it, and an expired listing opens as `active` so saving puts it back on
  the market. The dashboard's Restore button does the same.
- `active` requires stock greater than zero.
- `sold_out` clears stock to zero and sets `sold_out_at`; returning to
  `active` or `draft` clears it and the restock note. Archiving a sold-out
  listing keeps `sold_out_at` for the planned notification job. A database
  check constraint enforces the invariant; use `Listing.objects.mark_sold_out()`
  / `mark_active()` for bulk changes. Both update status and stock in one
  statement, because a sold-out row may hold no stock and an active row must:
  `mark_active(quantity=None)` raises a zero stock to one unit as it switches
  (or to the quantity passed), and never in a separate statement the sold-out
  constraint would reject. An accepted offer spends its quantity under a row
  lock in the same transaction as the order: the stock drops by that amount,
  and at zero the listing becomes `sold_out`. An over-stock accept clamps at
  zero rather than going negative.
- The farmer dashboard's card carries a one-tap `Mark sold out` form
  (`listing_status`, POST, owner-scoped). Coming back opens a small panel that
  asks for the stock amount and publishes exactly that; an expired listing
  gets the same panel labelled Restore instead. A missing or unusable amount is
  refused and the listing stays sold out. Drafts and archived listings have no
  switch; they still go through the edit form.
- Free and paid are mutually exclusive: `is_free=True` requires `price=None`;
  `is_free=False` requires a price of at least `0.01`. A database constraint
  enforces this.
- Prices are in Philippine pesos (PHP) per `unit`.
- `available_on` is the day the produce is ready ("Available from"), not
  the day the listing was posted. It is required: the form refuses a listing
  without it, and rows stored before the field became mandatory were
  backfilled from their posting date.
- At most 25 open listings per farmer (archived and expired listings do not
  count).
- A batch is the listing row itself, so a farmer may hold several active
  listings of the same commodity; nothing enforces one per category, and the
  25 open cap counts every batch.
- At most 10 listings created per rolling 24 hours.
- At most 5 photos per listing. Each photo is at most 5 MB and 12 megapixels.
- JPEG, PNG, and WebP only. Uploads are re-encoded to strip EXIF, GPS, and
  other metadata.
- The lowest `position` is the cover. New photos append after the highest
  existing position.
- Each photo also stores a 400 px card copy (`ListingImage.thumbnail`) built
  from the scrubbed upload. Cards and the form previews use it; the detail
  page keeps the full photo. Rows stored before thumbnails existed have an
  empty `thumbnail` and templates fall back to `image`.
- Photos are stored under `listings/<public_id>/<uuid>.<ext>`; the thumbnail
  gets its own random name in the same folder and is deleted with the photo.

### Market price

The marketplace publishes its own reference price per **commodity**, which is
a category plus a unit: a median that mixed ₱/kg with ₱/piece would describe
neither price. `pricing.services` owns the rule, and the staff monitor's
category median reads the same `median_price` helper through
`category_medians()`.

- The sample is the asking prices of the **active, paid** listings from
  active farmers created in the last `SAMPLE_DAYS` (30) days. Free listings
  have no price; draft, archived and sold-out rows are not on the market.
- Fewer than `MIN_SAMPLE` (5) rows: no snapshot, and the page says there is
  not enough recent data instead of showing a number.
- A row is the median plus the middle half (25th–75th percentile) as its
  range, never cheapest–dearest, so one absurd price cannot stretch it.
- `snapshot_reference_prices` writes one row per commodity per trading day
  and is idempotent; a row that already exists is left exactly as it was, so
  the history never changes after the day closes.
- `ReferencePrice` rows are queried through `pricing.services.latest_reference`
  and `pricing.services.history`; nothing else writes them.
- A stored row is **append-only**. `save()` raises on an existing row, a
  row's `delete()`, a bulk queryset delete, a queryset update and a bulk
  update are refused, the category is `PROTECT`, and the admin page has no
  add, change or delete — not even for a superuser. A day is only ever
  superseded by a newer day.
- A low offer — more than 30% below the listing's asking price — uses the
  SRS wording: "Offered price extremely low, kindly consider your next
  action." It appears in the thread, the farmer's notification and the queued
  email, always compared with the asking price the offer was made against.
- `ExternalPrice` is the outside half of the comparison: `source`, commodity,
  `price_date` and `price`, written only by `import_external_prices`. A
  re-import replaces the same source, commodity and day; an unknown category
  or an incomplete row is reported and skipped. The admin page is read-only,
  and there is no screen that types an outside price in.
- The listing form fetches `pricing/_reference_panel.html` from
  `/prices/lookup/` when the category or unit changes. It shows the range,
  sample size and date, or says there are fewer than `MIN_SAMPLE` rows; it
  never accepts a price.
- A listing detail page shows the same reference beside the asking price to
  farmers and buyers alike, with an **Outdated** chip when the newest row is
  not today's trading day. It is never editable from the page.
- `/prices/history/` is the log: one row per trading day for a chosen
  category and unit, newest first, 24 rows a page. An empty range opens on the
  last 30 days, a backwards range is swapped, and a longer range is cut to
  366 days so one request cannot walk the whole log. Both reference panels
  link to it for the commodity they show.
- A moved daily median is pushed, not just displayed: `notify_price_changes`
  tells each farmer with an active paid listing in that commodity and unit
  once per day (see Notifications below).
- Every screen that shows a reference price also names its source and its
  trading day: the listing panel and the reference panel say how many listings
  the row was measured from, the trading date and "from the marketplace"; the
  history page says the source in its introduction and dates every row; the
  staff price page adds each external row's source and date.
- No other screen shows a reference price: browse, the saved grid, profile
  pages and the farmer dashboard carry no reference, on the card or the body.

### Reviews and follows

- A `Review` belongs to an accepted `Offer`; the offer is the proof of the
  deal. Pending and declined offers cannot be reviewed.
- Each side reviews once per offer: buyer → seller (`role="seller"`) and farmer
  → buyer (`role="buyer"`). The role is a snapshot written at creation, so a
  later role change never refiles an old review.
- A review is 1–5 stars plus optional text (1000 characters) and is never
  editable. The form is capped by `REVIEW_RATE`.
- The profile header and About row show the average for the profile's current
  role. The Reviews tab always shows that role's section and adds the other
  only when reviews already exist in it, so a buyer who was rated and later
  started selling keeps both headings.
- `Follow` stores (follower, farmer) once. It never sends a notification: its
  only effect is the browse ordering above. The button submits the state it
  wants (`follow=1` / `follow=0`) rather than a flip, so a double click cannot
  undo it; it keeps the tab through a `tab` field checked against the profile's
  tabs (never a redirect URL), and it is capped by `FOLLOW_RATE`.

### Likes and saved listings

- A user can like a listing once. The like endpoint toggles it.
- `active` and `sold_out` listings can be liked.
- `likes_total` is annotated by the browse, detail, saved, and farmer dashboard
  views. It does not exist on listings fetched any other way.
- Saved listings include `sold_out` listings, newest save first.

### Performance budgets

The SRS budgets are single-request bounds: the reference price must appear
within 10 seconds, and any marketplace action within 3 seconds. The
`PerformanceBudgetTests` seed 300 listings and assert both the wall-clock bound
and a constant query budget for browse search/filters, listing detail with its
reference panel, and price history. On the development machine that dataset
measured roughly 70 ms (7 queries) for browse, 28 ms (4) for a listing detail,
and 29 ms (4) for history; those numbers are a baseline, not a 500-user load
test. Keeping the query count flat is what makes the page cost independent of
catalogue size.

Search and filter speed has no separate fixed figure: the achievable behaviour
is the query budget above, plus the `Listing` indexes on (category, status,
created), (status, created) and (farmer, created), and the price-flag indexes
on (flagged_by, created) and (resolved_by, resolved_at) used by the per-admin
report. Growing beyond that needs full-text/trigram indexing, not a bigger
Python scan.

### Search, filters, and pagination

- `q` is trimmed to 100 characters and split into words. Every word must match
  at least one of title, description, category name, or the farmer's
  `display_name` (case-insensitive substring). The internal username, email,
  first name, and last name are not searchable. There is no fuzzy matching.
- `category` is an exact `Category.slug` match. An unknown slug is ignored and
  the dropdown falls back to "All categories".
- `condition` must be one of `fresh`, `ripe`, `blemished`, `overripe`,
  `processing`; unknown values are ignored.
- `pricing` is `free` or `paid`; other values are ignored.
- `location` is trimmed to 100 characters and matched as a case-insensitive
  substring of `meetup_location`, so `lucena` finds "Lucena City". On top of
  that the text is resolved through the PSGC table
  (`listings.locations.match_location`, the listing form's ranking without its
  centroid requirement) and the place's canonical name is matched too. That is
  what makes a barangay query work: the form stores "Market View, Lucena City,
  Quezon", so `market view` and a near miss such as `markit view` both find it,
  and so does `lucena city`, which every label in that city carries. It does
  not search the notes or the markets, and it never widens to a parent: a
  barangay query does not return listings that name only its city.
- `min_price` and `max_price` are non-negative decimal amounts, inclusive. A
  value that does not parse — letters, a negative number, an empty string — is
  ignored rather than rejected. The range compares `price`, which is NULL on a
  free listing, so a price range never returns free listings; use `pricing=free`
  for those.
- `page` is an integer. A non-integer falls back to page 1; an out-of-range
  number falls back to the last page.
- Each page is 24 items on browse, saved, and the farmer dashboard. Browse
  appends the next page as the visitor reaches the bottom (see Browse); saved
  and the dashboard keep the numbered page links.
- Ordering is newest first with `-id` as a tiebreaker so pagination stays
  stable. A signed-in visitor's browse feed puts the farmers they follow first
  (`-is_followed, -created_at, -id`); anonymous visitors and visitors with no
  follows get the plain newest-first order.

### Currency and time

- Prices display as `₱{{ price|floatformat:2 }}`; show `Free` when
  `listing.is_free`.
- Timezone is `Asia/Manila`.

## Frontend contract

### Base template and blocks

`base.html` owns the header, main navigation, footer, logout form, and
messages. The footer carries the Privacy and Security links and the language
switch; no page adds a second footer. It exposes these blocks:

- `title`
- `extra_head`
- `content`
- `extra_body`

`base.html` opens the body with the shell's skip link:
`<a href="#main" class="skip-link">Skip to content</a>`, styled by `.skip-link`
in `assets/css/input.css` (parked off-screen, pinned top-left on focus). Every
page that extends `base.html` gives its `<main>` `id="main" tabindex="-1"` so
the link moves focus and not just the scroll position. The `bare.html`,
`account/base_auth.html` and `socialaccount/base_entrance.html` shells have no
navigation, so they carry neither the skip link nor the `#main` target.

Do not add a second header, navigation, or logout form. The navigation shows:

- The brand slot links to `/listings/`, so a visitor can always return to the
  marketplace. It currently renders the word `logo` as a placeholder, in the
  header and in `partials/logo.html` on the auth pages; swap both when a logo
  asset exists.
- Categories for everyone (the grid icon). It opens `/categories/`, which is
  otherwise reachable only from a search result. The brand covers Browse.
- Saved, Messages, Notifications and the avatar for signed-in users.
  Messages opens the chat inbox at `/chat/`, so buyers and farmers can return
  to a conversation without starting a new inquiry. Notifications shows the
  user's unread count as a badge on the bell.
- Every icon link carries its icon at every width and adds its label from
  `sm` (640 px), following the Figma "Final" frames on a phone and keeping
  readable text navigation on a desktop. The icon-only phone state is named
  by the link's `aria-label`.
- A page's way back is one arrow and no text (`partials/back_link.html`), as
  the thread header does; the arrow names itself through `back_label`.
- Every popup is a `<dialog>` and sits in the middle of the screen: one rule
  in `assets/css/input.css` gives every dialog `margin: auto` and caps it at
  the viewport minus two rems, so the filter dialog, the over-stock
  confirmation and the profile dialog line up. The one exception is the browse
  filter sheet, which rises from the bottom edge below 640px and is centred
  above it (`assets/css/input.css`).
- No search box and no "Saved searches" link live in the header: the landing
  page's search pill owns search, and its saved-search panel links to
  `/listings/saved-searches/`.
- No selling pill and no Log out button sit in the header. The selling entry
  and Log out belong to the account sheet, so the header stays short.
- The avatar is a button, not a link: it opens `#profile-menu`, a card that
  hangs below the icon (the header is its positioning box). The card carries
  the account's name and email beside the avatar, then Profile (`/accounts/`),
  Sell produce for a farmer (`/listings/new/`) or a green Start selling for a
  buyer (`/accounts/#start-selling`) with the one-line warning that the switch
  cannot be undone, Account settings (`/accounts/?tab=settings`), and Log out
  below a divider, which is the one POST form. `static/js/profile-menu.js`
  toggles it, moves focus to the first item, closes it on Escape or an outside
  click, and keeps the button's `aria-expanded` in step. It is not rendered for
  anonymous visitors.
- The browse page carries no duplicate "Saved listings" / "Sell produce" /
  "Become a farmer" link row; the header is the only navigation.
- Staff for staff accounts only: opens `/control-panel/`. A staff account must
  enrol an authenticator before any page loads, because
  `StaffMFARequiredMiddleware` redirects it to the TOTP setup page.
- Log in and Sign up for anonymous visitors.

### Feedback and error display

An htmx request that hits a redirect — the usual one is a session that ended
and sent a like or a dialog to `/accounts/login/` — must load that page, not
swap it into the element it came from. `config.htmx.HtmxRedirectMiddleware`
answers such a request with `204 No Content` and `HX-Redirect`, which htmx
follows with a full page load.

Every Django message from every view renders through
`templates/partials/flash.html`, in both shells: `base.html` and the standalone
`account/base_auth.html` that login, signup, password reset, social, and MFA
pages extend. Do not add a second success or error banner to a template, and
add `post` actions with `django.contrib.messages` rather than rendering a
one-off notice.

- The level decides the look and the live-region role: an `error` is red and
  uses `role="alert"`, a `warning` is amber and uses `role="alert"`, and
  `success`/`info` are leaf/paper and use `role="status"`. A message is never
  styled as a success just because it is a message.
- `.flash-stack` in `assets/css/input.css` fixes the stack to the top center of
  the viewport (one rule, so the position is identical on every page); items
  stack downward and carry the pointer events, so the header stays clickable
  underneath. `static/js/flash.js` shows the close button and closes every
  message on its own after 3 seconds; the button closes it immediately.
- A form whose fields are rendered by hand includes
  `partials/form_errors.html` at the top: non-field errors plus one linked
  entry per field error. Every field error also stays directly below its own
  control, with `role="alert"` on the paragraph.
- A field with an error puts `field-error` on its wrapper (label, fieldset, or
  `div`). The CSS in `input.css` strokes the control red and `flash.js` sets
  `aria-invalid="true"`; the allauth pages keep using `.auth-field.has-error`,
  which shares the same rules.
- Account email (verification, password reset, address change) is sent by
  `accounts.adapters.AccountAdapter.send_mail`. It catches delivery failures,
  logs them on the `accounts.mail` logger and warns in the flash stack instead
  of raising, because a send that fails after the account row is written   used to return a 500 and strand the new account. Production sends through
  `config/mailjet.MailjetEmailBackend` whenever both Mailjet keys are set,
  which is the route that works on hosts blocking outbound SMTP (Render's free
  tier blocks 25/465/587); SMTP remains the fallback. A failed send therefore
  still shows the page but no verification mail arrives, so fix the mail
  route rather than silencing it.
- An htmx view can answer with `X-Flash-Message` and `X-Flash-Level` headers
  instead of a stored message, because only a fragment is swapped. Failed htmx
  requests, including a 429 from the action throttles, raise an error in the
  same stack through `flash.js`; the app-wide 429 from `config.ratelimit` stays
  plain text on purpose.

### Route summary

| Path | URL name | Methods | Access | Template |
| --- | --- | --- | --- | --- |
| `/` | `home` | GET | Public | `listings/listings.html` (the same view as `/listings/`) |
| `/privacy/` | `privacy_notice` | GET | Public | `privacy.html` |
| `/categories/` | `category_index` | use GET | Public | `listings/categories.html` |
| `/categories/<public_id>/<slug>/` | `category_detail` | GET | Public | `listings/category_detail.html` |
| `/categories/<public_id>/` | `category_detail_bare` | GET | Public | Redirects to the canonical URL |
| `/listings/` | `listings` | any (use GET) | Public | `listings/listings.html` |
| `/listings/suggest/` | `listing_suggestions` | GET | Public | JSON (`q`; category and listing-title autocomplete) |
| `/listings/<uuid>/` | `listing_detail` | any (use GET) | Public; owner can preview non-public | `listings/listing_detail.html` |
| `/listings/locations/` | `location_suggestions` | GET | Public | JSON (`q`; PSGC place suggestions for the listing form and the browse filter's location row; throttled per client) |
| `/listings/markets/` | `nearby_markets` | GET | Signed in | JSON (`location`; nearest `PublicMarket` rows for the listing form) |
| `/listings/<uuid>/like/` | `listing_like_toggle` | POST | Signed in | `listings/_like_button.html` for htmx, otherwise redirect |
| `/listings/<uuid>/status/` | `listing_status` | POST | Owner | Redirects to `my_listings` |
| `/listings/liked/` | `liked_listings` | any (use GET) | Signed in | `listings/liked_listings.html` |
| `/listings/mine/` | `my_listings` | any (use GET) | Farmer | `listings/my_listings.html` |
| `/prices/lookup/` | `reference_lookup` | GET | Public | `pricing/_reference_panel.html` (fragment) |
| `/prices/history/` | `reference_history` | GET | Public | `pricing/history.html` |
| `/orders/` | `buyer_orders` | GET | Signed in | Redirects to `profile?tab=orders` |
| `/orders/sales/` | `farmer_sales` | GET | Farmer | `orders/sales.html` |
| `/control-panel/staff/monitor/` | `staff_monitor` | GET | Staff | `staffpanel/monitor.html` |
| `/control-panel/staff/prices/` | `staff_prices` | GET | Market data | `staffpanel/prices.html` |
| `/control-panel/staff/flags/` | `staff_flags` | GET | Staff | `staffpanel/flags.html` |
| `/control-panel/staff/analytics/` | `staff_analytics` | GET | Staff | `staffpanel/analytics.html` |
| `/control-panel/staff/audit/` | `staff_audit` | GET | Staff | `staffpanel/audit.html` |
| `/control-panel/staff/reports/per-admin/` | `staff_admin_report` | GET | Staff | `staffpanel/admin_report.html` |
| `/control-panel/staff/users/` | `staff_users` | GET | Staff | `staffpanel/users.html` |
| `/control-panel/staff/users/create/` | `staff_user_create` | POST | Superuser | Redirects to `staff_users` |
| `/control-panel/staff/users/<int:user_id>/status/` | `staff_user_status` | POST | Staff | Redirects to `staff_users` |
| `/control-panel/staff/users/<int:user_id>/role/` | `staff_user_role` | POST | Staff | Redirects to `staff_users` |
| `/control-panel/staff/users/<int:user_id>/pricing/` | `staff_user_pricing` | POST | Superuser | Redirects to `staff_users` |
| `/control-panel/staff/users/<int:user_id>/unlock/` | `staff_user_unlock` | POST | Staff | Redirects to `staff_users` |
| `/control-panel/staff/users/<int:user_id>/report/` | `staff_user_report` | GET, POST | Staff | `staffpanel/farmer_report.html` |
| `/control-panel/staff/reports/` | `staff_reports` | GET | Staff | `staffpanel/reports.html` |
| `/control-panel/staff/reports/<int:report_id>/` | `staff_report_detail` | GET | Staff | `staffpanel/report_detail.html` |
| `/control-panel/staff/reports/<int:report_id>/suspend/` | `staff_report_suspend` | POST | Staff | Redirects to `staff_report_detail` |
| `/control-panel/staff/reports/<int:report_id>/resolve/` | `staff_report_resolve` | POST | Staff | Redirects to `staff_reports` |
| `/reports/new/` | `report_create` | GET, POST | Signed in | `staffpanel/report_form.html` |
| `/control-panel/staff/flags/<int:flag_id>/resolve/` | `staff_flag_resolve` | POST | Staff | Redirects to `staff_flags` |
| `/control-panel/staff/listings/<uuid>/flag/` | `staff_flag_price` | POST | Staff | Redirects to `staff_monitor` |
| `/listings/new/` | `listing_create` | GET, POST | Farmer | `listings/listing_form.html` |
| `/listings/<uuid>/edit/` | `listing_update` | GET, POST | Owner | `listings/listing_form.html` |
| `/listings/<uuid>/delete/` | `listing_delete` | GET, POST | Owner | `listings/listing_confirm_delete.html` |
| `/accounts/` | `profile` | GET, POST | Signed in | `accounts/accounts.html` |
| `/farmers/<username>/` | `farmer_profile` | GET | Public | `accounts/public_profile.html` |
| `/farmers/<username>/follow/` | `follow_toggle` | POST | Signed in, not self | Redirects to `farmer_profile`, keeping a known `?tab=` |
| `/accounts/become-farmer/` | `become_farmer` | POST | Signed in | Redirects to `profile` |
| `/accounts/deactivate/` | `profile_deactivate` | POST | Owner, re-authenticated | Redirects to `home` |
| `/accounts/delete/` | `profile_delete` | POST | Owner, re-authenticated | Redirects to `home` |
| `/accounts/username/` | `username_change` | GET, POST | Signed in | `accounts/username_change.html`, or `accounts/_username_dialog.html` for htmx |
| `/accounts/security/email/` | `security_email` | GET, POST | Signed in | `accounts/_security_email.html` (htmx only) |
| `/accounts/security/password/` | `security_password` | GET, POST | Signed in | `accounts/_security_password.html` (htmx only) |
| `/accounts/security/google/` | `security_google` | GET, POST | Signed in | `accounts/_security_google.html` (htmx only) |
| `/accounts/security/email/change/` | `security_email_change` | GET, POST | Signed in | `accounts/_email_change.html` (htmx only) |
| `/accounts/email-change/<token>/` | `security_email_confirm` | GET | Public; the token is the proof | Redirects to `profile?tab=settings` |
| `/accounts/security/card/` | `security_card` | GET | Signed in | `accounts/_profile_settings.html` fragment |
| `/accounts/social/<provider>/start/<role>/` | `social_signup_start` | GET | Public | Redirects to provider |
| `/chat/` | `chat` | GET | Signed in | `chat/inbox.html` |
| `/chat/start/<listing-uuid>/` | `chat_start` | POST | Buyer, not the owner | Redirects to `chat_thread` |
| `/chat/<uuid>/` | `chat_thread` | GET | Participant | `chat/thread.html` |
| `/chat/<uuid>/history/` | `chat_history` | GET | Participant | JSON (`before`/`after` cursor) |
| `/chat/<uuid>/offer-panel/` | `chat_offer_panel` | GET | Participant | `chat/_offer_panel.html` fragment |
| `/chat/<uuid>/offer/` | `chat_offer_create` | POST | Buyer participant | Redirects to `chat_thread` |
| `/chat/<uuid>/offer/<offer-uuid>/respond/` | `chat_offer_respond` | POST | Farmer participant | Redirects to `chat_thread` |
| `/notifications/` | `notifications` | GET | Signed in | `notifications/notifications.html` |
| `/notifications/read/` | `notifications_mark_all_read` | POST | Signed in | Redirects to `notifications`, keeping `?tab=` |
| `/notifications/<int:pk>/open/` | `notifications_open` | GET | Signed in, recipient | Redirects to the row's stored path |
| `/i18n/setlang/` | `set_language` | POST | Public | Redirects to `next` (or back) after setting the language |
| `/listings/saved-searches/` | `saved_searches` | GET | Signed in | `listings/saved_searches.html` |
| `/listings/saved-searches/new/` | `saved_search_create` | POST | Signed in | Redirects to `saved_searches`; invalid input re-renders the page |
| `/listings/saved-searches/<int:pk>/delete/` | `saved_search_delete` | POST | Signed in, owner | Redirects to `saved_searches` |
| `/reviews/<offer-uuid>/new/` | `review_create` | GET, POST | Participant of an accepted offer | `reviews/review_form.html` |
| `/control-panel/` | `admin:index` | GET | Staff | Django admin; path configurable |

allauth owns login, signup, logout, email verification, password reset, email
management, and social login under `/accounts/`.

### Language — `/i18n/setlang/`

`LANGUAGES` is English (source) and Filipino, `LocaleMiddleware` reads the
session/cookie, and `config.language.set_language` wraps Django's view: it
sets the language as usual and, for a signed-in visitor, stores the choice on
`Profile.language` so it follows them and so queued notification email can be
rendered in it. An unknown language is ignored. Each shell shows one button
for the other language (`partials/language_switch.html`): the marketplace
shell puts it in the site footer, and the auth shell puts it in a page footer
below its card. It is not in the header nav.

The catalog is `locale/fil/LC_MESSAGES/django.po`; a staff account edits it in
the browser through rosetta (see "Compile translations"), and development
machines have no gettext, so `python scripts/compile_po.py <in.po> <out.mo>` builds the
`.mo` with a small dependency-free writer that keeps `msgid_plural` entries
(a count-aware string reaches the page in English otherwise). Commit both files. English copy
lives in the templates; wrap it in `{% translate %}` (templates) or
`gettext` (Python) before adding a catalog entry. Queued notification email
renders in the recipient's `Profile.language` (the delivery command wraps the
render in `translation.override`); an account with no choice gets English.

### Access behavior

- "Signed in" uses `@login_required`; anonymous requests redirect to
  `/accounts/login/?next=<original path>`.
- "Farmer" adds a role check; a signed-in buyer gets 403.
- "Owner" filters by `farmer=request.user`; any other signed-in user,
  including a buyer, gets 404. Edit and delete use `login_required` plus an
  owner-scoped lookup, not `farmer_required`, so a buyer who owns a listing
  (for example after a role change) can still manage it.

### Browse — `/listings/`

Context:

| Variable | Type | Notes |
| --- | --- | --- |
| `page_obj` | Django `Page` | Paginated listings |
| `listings` | list | Current page; each has `likes_total`, `is_liked`, `category`, `farmer`, and prefetched `images` |
| `categories` | QuerySet | All categories, ordered by name |
| `conditions` | list of `(value, label)` | `Listing.Condition.choices` |
| `pricing_options` | tuple | `(("free", "Free"), ("paid", "Paid"))` |
| `query` | string | Trimmed/truncated `q` |
| `selected_category` | string | Submitted category slug |
| `selected_condition` | string | Submitted condition value |
| `selected_pricing` | string | Submitted pricing value |
| `selected_location` | string | Trimmed `location`, cut to 100 characters |
| `category_label` | string | The chosen category's name, or `All`: the sheet's row value |
| `condition_label` | string | The chosen condition's label, or `Any` |
| `pricing_label` | string | `Free`, `Paid` or `Any` |
| `filter_count` | int | The five filters in play, for `Clear all (n)`; the search text is not one |
| `price_bounds` | dict or `None` | `low`, `high` and `step` of the price card; `None` when no match has a price |
| `price_scale` | list of 5 decimals | The card's labels, low end to high end in quarters, measured before the band |
| `min_price` | `Decimal` or `None` | Parsed floor for `price`; `None` when ignored |
| `max_price` | `Decimal` or `None` | Parsed ceiling for `price`; `None` when ignored |
| `category_banners` | list | Up to three categories matching the search, linked above the results |
| `category_tiles` | list | Parent categories for the landing strip, at most 12 |
| `stats` | dict | `listings`, `farmers`, `categories`: the whole market, not the filtered page |
| `sort_options` | list of `(value, label)` | The tabs; `following` is absent for an anonymous visitor |
| `selected_sort` | string | `newest`, `price`, `free` or `following`; `newest` when ignored |
| `saved_search_chips` | list | Signed-in visitor's three newest saved searches, each with `label`, `count` and `url` |
| `fuzzy_applied` | boolean | True when the typo fallback produced the results |

The page is the landing page and the marketplace in one, following the Figma
"Final" landing frames: an `sr-only` `h1` (the frame has no visible heading),
the search pill, the saved-search panel, the parent-category strip, the
market-count banner, the sort tabs with a `Filters` button, then the grid.
It is one plain GET form (`browse-filters`) holding the pill, a hidden
`sort` field and the filter `<dialog>`, so every control works without
JavaScript and keeps the others: the tabs are `{% querystring %}` links, the
next-page link keeps every filter, and an `X-Listings-Fragment` request gets
`listings/_results.html` alone.

The filter sheet is one `<dialog>` raised from the bottom edge on a phone and
centred from 640px, holding grouped white rows. It is a column: the handle and
title stay fixed, the rows scroll inside their own box (`min-h-0 flex-1
overflow-y-auto`), and the `Clear all` / `Show` footer stays fixed at the bottom
above `env(safe-area-inset-bottom)`, so a short screen still shows the buttons.
The dialog itself never scrolls (`overflow: hidden`), so a focused field cannot
drag the footer out of view. Each row is a `<details>` whose summary shows the
current answer, so it opens without JavaScript. A multi-line template comment
must use `{% comment %}`, because `{# ... #}` only spans one line and a
multi-line one is printed as text, which pushes the sheet down by its height. The price
card measures the priced matches before the band applies: `low` to `high` in
whole-peso steps, so both handles stay on prices that exist, with five labels in
quarters under the track. A thin track runs grey outside the chosen band and
green inside, and the two chosen values ride above their handles as green chips
(a chip whose handle is at an end stays hidden, because the end chip carries
that number). The script moves `--from` and `--to` custom properties on
`[data-price-card]` and CSS places the band and chips, because the CSP allows no
inline style. The two ₱ boxes are the form's `min_price` and `max_price` (and
only carry a value while the band is narrower than the ends, so a visitor who
ignores the slider still sees free listings), and the footer counts the five
filters and shows the true total, read from `[data-result-count]` in the results
fragment. The location row asks `/listings/locations/` for places two
characters in. `browse-search.js` owns all of this; without it the form still
submits and the sheet closes.

`sort` rules: `newest` keeps the followed-farmers-first order; `price` orders
by price ascending with free (null-priced) listings last; `free` puts free
listings first; `following` keeps only followed farmers' listings and is
ignored for an anonymous visitor, who also does not see its tab. An unknown
value falls back to `newest`. Sorting never changes the saved-search criteria:
the `Save this search` form carries the filters, not the tab.

The saved-search panel opens when the pill gets focus and closes on Escape, an
outside click or the first typed character, when the suggestions take over
(`browse-search.js` owns both). A chip links to that saved search's own
filters; `SavedSearch.public_matches()` counts only public listings, so the
badge cannot promise a row the visitor cannot open.

The banner counts the whole market on every request: the public listing
count, the number of farmers with a public listing, and the category count.
That is two extra queries; they are constants, not per-row work.

Browse has no numbered page links: `listings/_next_page.html` renders one real
"Load more listings" link inside `[data-listing-sentinel]`, and
`static/js/browse-scroll.js` follows it with an `IntersectionObserver` when it
comes within 600px of the viewport, appending the returned fragment's cards to
`[data-listing-grid]` and swapping in the response's own sentinel. One request
runs at a time and a detached sentinel stops a stale page from landing, so a
filter change or a back navigation cannot append the wrong list. The link pages
on its own without JavaScript, `?page=N` still renders that page alone, and the
`role="status"` line reports each load. The saved grid and the dashboard keep
`partials/pagination.html`.

Use `{% url 'listing_detail' listing.public_id %}` for cards,
`{% url 'liked_listings' %}` for saved, and `{% url 'my_listings' %}` for the
dashboard.

`is_liked` is annotated per listing with `with_is_liked` (an `Exists`
subquery for the signed-in user; `False` for anonymous visitors). It exists
only on querysets from the browse view; the saved page hardcodes `True`.
Templates that need the save state on a card must pass it explicitly:

```django
{% include 'listings/_like_button.html' with listing=listing is_liked=listing.is_liked %}
```

### Category index — `/categories/`

Context: `categories` — parent categories (`parent=None`), ordered by name,
with `children` prefetched.

The page is a mobile-first sheet: "All categories", a client-side search
field, and one row per parent category with a photograph tile, the display
name, and the subcategory count. A parent row expands to its subcategory
links; a parent without children links straight through. The tile is
`Category.icon`, a real Commons photograph seeded by `fetch_category_photos`
and served through the configured media backend — Supabase Storage in
production, `media/` locally; a parent without one keeps the older monogram,
so an unseeded clone still reads. Subcategory links carry a dot marker rather
than a tile of their own. There are no other icons: "Close" is a text link
and the subcategory count replaces the chevron.

Search runs in the browser against parent and subcategory display names
(including the Tagalog text in parentheses). Matching a subcategory opens its
parent and hides non-matching siblings. Without JavaScript the whole list still
renders, collapsed.

Subcategory links go to the category detail page, and so does a parent without
children. A parent with children opens on its summary row: the expanded panel
starts with an "All <parent>" link to the parent's own page, followed by its
subcategory links.

### Category detail — `/categories/<public_id>/<slug>/`

Resolved by `Category.public_id`; the slug is decorative. A wrong slug, or no
slug at all (`/categories/<public_id>/`), redirects to the canonical URL, so a
renamed category never breaks an existing link. An unknown ID redirects to
`category_index` with the message "That category could not be found."

One template, `listings/category_detail.html`, serves both levels. Context:

| Variable | Type | Notes |
| --- | --- | --- |
| `category` | `Category` | `parent` select-related, `children` prefetched |
| `product_count` | int | Every public product in scope, zero included |
| `page_obj` | Django `Page` | 24 items per page |
| `listings` | list | Current page; each has `likes_total`, `is_liked`, `category`, `farmer`, and prefetched `images` |

Scope: a parent category includes its own and all subcategory listings in both
the count and the list; a subcategory shows only its own. Only `active` and
`sold_out` listings from active farmers are counted or shown, matching browse.
An empty category renders `0 products` instead of hiding the page.

The page carries browse's own controls, and all of them stay inside the
category: `listings.views.browse_filters` applies `q`, `condition`, `pricing`,
`location`, `min_price`/`max_price` and `sort` to any queryset, and browse and
this page both call it (`listings/views.py` keeps the category slug itself).
The page's one GET form holds the search pill and the filter dialog, so
`browse-search.js` finds its fields and the page answers
`X-Listings-Fragment: 1` with `listings/_results.html`. The filter sheet hides
its Category row here (`hide_category_row`), because the category is the URL.

`strip_all` and `strip_tiles` carry every filter the visitor set, so moving to
a neighbouring category keeps them; `menu_categories` does the same for the
Category menu. A parent page lists its children; a subcategory page lists its
siblings with itself marked `aria-current`. A parent no child points at renders
no strip. `sort_options` and `selected_sort_label` feed the sort menu.

The Category control opens a centred dialog (`#category-menu`, `.menu-dialog`),
not a dropdown: the list of every parent category is too tall and too wide to
hang from a bar in the middle of the page, so it follows the one-popup rule.
`static/js/menu-dialog.js` opens and closes it, and the links inside carry the
filters by `urlencode`, so nothing submits. The sort list stays a small
disclosure, three rows wide, because it fits.

### Browse and saved listing card

`templates/listings/_listing_card.html` is shared by browse and saved pages.
Anatomy, top to bottom:

- A landscape 4:3 (`aspect-[4/3]`) cover photo (or a "No photo yet"
  placeholder), linked to the detail page and served from
  `cover.thumbnail` with a fallback to `cover.image`. The `<img>` carries
  `width="400" height="300"` (the thumbnail's 4:3 box, so a late photo cannot
  shift the layout) and `loading="lazy"`, because cards are usually below the
  fold.
- A timestamp badge (`{{ listing.created_at|age_since }}`) in the top-left
  corner. `age_since` is a custom filter in
  `listings/templatetags/listing_filters.py` that reports one unit only —
  "just now", then minutes, hours, days, weeks, months or years ("19 hours
  ago", never Django's "18 hours, 59 minutes ago") — so the badge stays
  short. The badge column is bounded clear of the two cover buttons and
  truncates rather than sliding under them.
- The cover buttons (the save heart and the three-dot button) carry a white
  `focus-visible` outline (`outline-2 outline-offset-2 outline-white`) because
  a dark ring would vanish against a photo; the card image's hover zoom is
  switched off under `prefers-reduced-motion` (`motion-reduce:*`).
- The save heart plus the More options menu stacked in the top-right corner.
  The menu (`listings/_card_menu.html`) is a `<details>` disclosure: Save/Remove
  save (a normal POST with the state it wants, hidden for the listing's own
  farmer), Copy link (`static/js/card-menu.js` writes the absolute URL to the
  clipboard), and Report listing (red) for signed-in non-owners. The card
  title is the only link to the listing, so the menu has no View listing item;
  the owner card gets Copy link alone. Both cover
  actions use the same 32px circle so the stack reads even, and the 4:3 box
  clips its photo in an inner layer so an open menu is never cut off. The
  save heart lives on the image (the standard save placement on marketplace
  cards) so it is always at the same spot above the card body.
- A full-width banner across the bottom of the cover for a sold-out listing:
  a `Sold out` label with the restock `status_note` alongside it in the same
  strip. The strip has no background of its own: the `Sold out` label is white
  over a cover with the shared `.photo-text` soft shadow, and falls back to
  `text-ink` when the card has no photo, since white on the light placeholder
  is unreadable. The note is a yellow chip (`bg-restock`, `text-ink`). The
  timestamp keeps its dark pill (`rounded-lg bg-black/40` + `backdrop-blur`).
  The owner dashboard card (`_owner_listing_card.html`) is the exception: its
  status banner keeps a solid bar (`bg-leaf/90` for `active`, `bg-ink/75`
  otherwise) because a shadow alone left the 10px status hard to read on a
  photo, and the dashboard exists to show status at a glance.
  The strip spans the cover rather than sitting in the top-left
  corner because a phone card's cover is only ~139px wide — next to the
  timestamp and the heart there is no room for a note, so the strip wraps
  the note onto its own line there and shows both on one line from `sm` up.
- A single-line title (`truncate`, medium weight) with the bold `text-xs`
  price pill (`Free` when `is_free`, otherwise `₱{{ price|floatformat:2 }} /
  {{ listing.unit }}`). The card is mobile-first: on phones the
  title takes the full card width and the price sits on the line below it, and
  from `sm` up they share one row (`items-center`, price right-aligned). A
  side-by-side title at the two-column phone width left the title room for
  only eight or so characters.
- The listing location below the title with a pin icon, always rendered as
  one line in a fixed-height slot (`min-h-4`) so every card in a row keeps
  the same height. The text is `truncate`d with the full value in a `title`
  tooltip for pointer devices. A legacy row with no location reads
  "Location not set" in lighter grey (`text-mute/60`) italic, and its pin is
  `text-mute/40`, so a missing location is distinguishable at a glance.
  The location, seller and saves text use `text-mute-strong` (`#5C6165`,
  6.3:1 on paper and 5.3:1 on mist) rather than `text-mute` (3.3:1), because
  at 11-12px they have to clear WCAG AA. The category and condition pills use
  `text-ink/70` on `bg-mist` for the same reason.
- The category and condition pills in a `flex-nowrap overflow-x-auto` row, so
  they stay on one line and scroll sideways instead of wrapping.
- The like button: `_like_button.html` with `compact=True` when
  `user.is_authenticated`; the compact variant is a 32px dark round heart
  (`bg-black/30`, the same as the three-dot button) whose label is `sr-only`.
  The form sends
  the desired state in a hidden `liked` field (`1`/`0`), so retries are
  idempotent. Anonymous visitors get an equivalent round heart link to
  `account_login` whose `next` is the listing detail page.
- A footer row, separated by a `border-t`, with the seller avatar
  (`partials/avatar.html` with `avatar_class='h-6 w-6'`) and a save count,
  pluralized with `{{ listing.likes_total }} save{{ listing.likes_total|pluralize }}`
  ("0 saves", "1 save", "2 saves") like the other counts in the app. The
  count span is `data-listing-saves="<public_id>"` with `aria-live="polite"`,
  so the like script can rewrite it from the htmx response; the `<article>`
  carries `data-listing-card` for the same reason.
  The restock note is not body content: it lives in the cover's sold-out
  strip, so every card's body and footer are identical whether or not it has
  a note.
- No inquiry action. Chat starts from the detail page ("Message seller"),
  so a card stays a browse/save affordance and accidental taps never open a
  conversation.

Cards in a grid row share one height: the `<li>` and `<article>` are
`h-full`, the content wrapper is `flex flex-1 flex-col`, and each card grid
uses `auto-rows-fr`. The body has no variable-height rows — the location slot
is always present (`min-h-4` at every width), the title is
one clamped line, and the chip row never wraps — so the footer sits directly
under the info in the body's `gap-2` flow (no `mt-auto`) on every card and the
footers line up across a row.

Template comments in these files must stay single-line (`{# ... #}`): Django
only honours a one-line tag, so a wrapped comment renders as visible text
inside the card.

### Listing detail — `/listings/<uuid>/`

Context:

| Variable | Type | Notes |
| --- | --- | --- |
| `listing` | `Listing` | Includes `likes_total` and prefetched `images` |
| `is_owner` | boolean | Signed-in user is `listing.farmer` |
| `can_like` | boolean | Status is `active` or `sold_out`, the farmer is active, and the viewer is not the owner |
| `is_liked` | boolean | Signed-in user saved this listing; false for anonymous |
| `reference` | `ReferencePrice` or `None` | Newest snapshot for the listing's category and unit, up to today |

Useful values:

```django
{{ listing.title }}
{{ listing.category.name }}
{{ listing.get_condition_display }}
{{ listing.get_status_display }}
{{ listing.get_unit_display }}
₱{{ listing.price|floatformat:2 }}   {# show "Free" when listing.is_free #}
{{ listing.stock_quantity|floatformat:"-2" }}
{{ listing.bulk_order }}
{{ listing.status_note }}
{{ listing.description|linebreaks }}
{{ listing.meetup_location }} / {{ listing.meetup_notes }}
{{ listing.direct_to_market }} / {{ listing.markets.all }} / {{ listing.delivery }}
{# listing.meetup is legacy and no longer rendered by any page. #}
{{ listing.farmer.profile.public_name }}
{{ listing.likes_total }}
```

Photos:

```django
{% with cover=listing.cover_image %}
  {% if cover %}
    <img src="{{ cover.image.url }}" alt="{{ cover.alt_text|default:listing.title }}">
  {% endif %}
{% endwith %}

{% for image in listing.images.all %}
  <img src="{{ image.image.url }}" alt="{{ image.alt_text|default:listing.title }}">
  {# image.position is the stored order; the lowest position is the cover #}
{% endfor %}
```

The panel closes with one action row (`flex flex-wrap items-center gap-2`):
Message seller, Make an offer, and the Save pill side by side, so no action sits
on a line of its own. Anonymous visitors get the three matching login links in
the same row. An owner has neither chat nor save, so the row is not rendered.

Below the two-column grid, a page footer carries the seller: the avatar, the
public name and `@username` as one link to `farmer_profile`, with
"Report this listing" (red) beside it for a signed-in non-owner, linking to
`report_create?listing=<uuid>`. The report action is not in the panel.

"Getting your order" is one bordered row per method (pin, storefront, truck
icon tile), each with three levels: the method name (`font-semibold text-ink`),
the place or instruction (`text-ink/70`), then the note (`text-xs text-mute`).
The method name and its sentence stay in separate elements, because a test
asserts that `Direct to market —` never appears as one string.

Anonymous login link:

```django
<a href="{% url 'account_login' %}?next={{ request.path|urlencode }}">
  Log in to save this listing
</a>
```

### Like toggle — `/listings/<uuid>/like/`

- `POST` only. An authenticated `GET` returns 405.
- Anonymous requests redirect to login with `next` set to a page that accepts
  `GET`: the submitted `next`, the referer, or the listing detail page. The
  like URL is never used as `next`.
- The hidden `liked` field sets the desired state (`1` save, `0` remove);
  omitting it keeps the legacy toggle for non-JavaScript callers.
- Saving requires an `active` or `sold_out` listing with an active farmer.
  Removing a save works for any status, so a saved listing can be cleared
  after it is archived.
- Owners cannot save their own listings.
- With `HX-Request: true`, renders `listings/_like_button.html` with `listing`
  (fresh `likes_total`), `is_liked`, and `compact` (`True` when the form
  included `compact=1`).
- Otherwise redirects to a safe `next`, then a same-origin `Referer`, then the
  listing detail. External or malformed destinations are ignored.

Form:

```django
<form method="post" action="{% url 'listing_like_toggle' listing.public_id %}">
  {% csrf_token %}
  <input type="hidden" name="liked" value="{% if is_liked %}0{% else %}1{% endif %}">
  <input type="hidden" name="next" value="{{ request.path }}">
  <button type="submit" aria-pressed="{{ is_liked|yesno:'true,false' }}">
    {% if is_liked %}♥ Saved{% else %}♡ Save{% endif %}
    <span>{{ listing.likes_total }}</span>
  </button>
</form>
```

For htmx, keep `hx-post`, `hx-target="this"`, and `hx-swap="outerHTML"`. The
normal form POST must still work without JavaScript. Script-inserted results
(the browse fragment and the saved grid) must call `htmx.process(container)`
after replacing their markup, because htmx only initializes what it swapped
itself.

The card renders the same partial with `compact=True`: a 32px dark round heart
with an `sr-only` `♥ Saved`/`♡ Save` label, plus
`<input type="hidden" name="compact" value="1">`. The view echoes `compact`
back into the htmx response so the swapped markup keeps the card's round
heart style; the detail page omits the field and gets the full pill. Both
variants contain the `♥ Saved`/`♡ Save` strings the tests assert.

The form also carries `data-listing-like`, `data-listing-id`,
`data-likes-total`, `data-likes-label`, and `data-liked`. The htmx swap
replaces only the form, so `static/js/listing-likes.js` copies the response's
`data-likes-label` (the server-pluralized footer text, e.g. "1 save") into
every `[data-listing-saves="<public_id>"]` on the page (the card footer), and
into the card footer of other open tabs through a `BroadcastChannel`. The
script never builds "N saves" itself, so pluralization lives in the template
only. Without the script the count updates on the next page load, as before.

### Saved listings — `/listings/liked/`

Context: `page_obj`, `listings`. Listings include `category` and `farmer`
select-related and `images` prefetched, and are annotated with
`is_liked=Value(True)` and `likes_total`. Only `active` and `sold_out` are
included, newest save first.

A request carrying `X-Saved-Fragment: 1` renders
`listings/_saved_results.html` instead of the full page: the same two-line
template switch browse uses for `X-Listings-Fragment`. Both templates take
the same context. `static/js/listing-likes.js` refetches the fragment after a
toggle on the saved page, and after a save or removal broadcast from another
tab, so membership, pagination and the empty state always come from the
server. The saved page wraps it in `#saved-results` with `tabindex="-1"` so
focus returns to the grid when the card that held it was replaced.

### Saved searches — `/listings/saved-searches/`

`GET` lists the signed-in visitor's `SavedSearch` rows newest first, 24 a page,
and shows the create form; one account may keep at most 50 rows, because each
publish scans every saved search. `POST /listings/saved-searches/new/` stores one and
`POST /listings/saved-searches/<pk>/delete/` removes an owned row (404 for
anybody else's). A search needs at least one criterion, so an empty save
cannot turn every new listing into a notice, and a reversed price range is
rejected. Saving the exact same criteria twice keeps the first and says so.

`SavedSearch.matches` asks the same database questions browse asks, so the
criteria cannot drift from the page: every word must appear in a searchable
column, category and condition are exact, `pricing` is free or paid, location
is a case-insensitive substring, and the price range never matches a free
listing. When a listing becomes live (created, edited to active, or restored
from sold out), `notify_saved_search_matches` creates one
`Notification` (kind `saved_search`) per matching search, skipping the
listing's own farmer and inactive accounts, and queues one email. The notice
is deduplicated by (search, listing) under a partial unique constraint, so
editing a live listing or restoring it again does not repeat a match, even
when two requests race.

Browse renders a **Save this search** button above the results whenever a
signed-in visitor has at least one filter active; it posts the current
filters to the create route. The nav links signed-in visitors to the page as
"Saved searches".

### Farmer dashboard — `/listings/mine/`

Context: `page_obj`, `listings`. Includes every status, newest first. Each
listing has `likes_total`; `category` is select-related and `images` are
prefetched so `cover_image` costs no extra query. The cards share the
browse/saved card style: 4:3 cover with the `age_since` badge, a
`get_status_display` in the full-width banner across the bottom of the cover
(leaf for `active`, ink for the rest), with the restock `status_note` beside
it exactly as on the browse card, then the same phone-first
body as the browse card: a single-line title (`truncate`, full text in a
`title` tooltip), the bold `text-xs` price pill beneath it on phones and
beside it from `sm` up, and category/stock/saves as a `flex-nowrap`
`overflow-x-auto` pill row that stays on one line. The Edit/Delete footer row
follows the content (no `mt-auto`), so a listing with or without a restock
note keeps the same footer spacing; the note itself is in the cover banner.

### Orders — the profile's `?tab=orders`

The buyer's purchase history lives on the profile, not on a page of its own.
The **Orders** tab appears for every buyer, and for a farmer once the account
has a purchase of its own. A role change from buyer to farmer must not hide a
history that is still in the database; a farmer with no purchases who asks for
`?tab=orders` is sent back to `listings`. `/orders/` stays as a redirect to
`/accounts/?tab=orders` for links already in the wild.

Context comes from `orders.views.purchases_context`: `orders` (the current
page, 24 per page, `?page=`), `order_page_obj`, `spent`, `completed_count`,
`semi_completed_count`, `agreed_count`. Each row shows the listing title
(linked while the listing exists), the farmer's public name, quantity and
unit, unit price, total and a status badge.

`spent` has the same rule as `income` on the sales page: completed and
semi-completed deals only, with the annotated `reviews_count`. The context also
carries `order_count` and `has_purchase_history`, which decide the tab, so a
farmer who bought something before switching roles keeps both the tab and the
history. The panel is only rendered when the tab can be reached; a farmer with
no purchases carries no orders markup.

A farmer's own profile also carries a **Sales** tab, which renders
`sales_context` — the same figures as `/orders/sales/`, so the page and the tab
cannot drift. It sits between Reviews and Orders, and only the owner page has
it: `PUBLIC_PROFILE_TABS` is unchanged, so a shopfront still shows listings,
about and reviews and never a deal. A buyer asking for `?tab=sales` falls back
to listings, exactly as a farmer asking for Orders without a purchase does.

### Sales — `/orders/sales/`

Farmer only (`farmer_required`, so a signed-in buyer gets 403). Context:
`page_obj`, `orders` (24 per page, newest accepted deal first), `income`,
`completed_count`, `semi_completed_count`, `agreed_count`. Each row carries the
listing title (linked when the listing still exists), the buyer's public name,
quantity and unit, unit price, total and a status badge.

`income` sums `total` over **completed and semi-completed** deals only; an
`agreed` deal is accepted but unfinished, so it is counted in the `In progress`
card instead of the money. The status comes from `Order.status`; the view
annotates `reviews_count` so a page of deals costs one query, and totals are
summed in Python — revisit if a seller ever holds thousands of deals. The page
is reached from the Sales button on `/listings/mine/`, and the farmer's own
profile shows the same context as its Sales tab.

### Staff audit log — `/control-panel/staff/audit/`

`GET` only, staff-gated, 50 entries a page newest first. Filters are `action`
(one of `AuditEntry.Action`), `actor` (a user id) and an inclusive `from`/`to`
date range; invalid values are ignored and a backwards range is swapped. Each
row shows when, the snapshotted `actor_label` ("System" when it is blank, e.g.
rows migrated from the old table), the action's display label, the snapshotted
subject label and the detail line.
The monitor links to it as **Audit log**.

Entries are written by staff mutations only, through
`staffpanel.audit.record_staff_action`; the model refuses changes, deletes,
queryset updates and bulk updates, and the admin is read-only. They are kept
forever. The move from `staffpanel` to `auditlog` copies existing rows before
it drops the old table, so a deployment keeps its earlier history.

### Per-admin commodity report — `/control-panel/staff/reports/per-admin/`

`GET` only, staff-gated, defaulting to the last 30 days. `from` and `to` are
inclusive dates (a backwards range is swapped, a range longer than 366 days is
cut to a year), and `actor` narrows to one staff account.

An entry is a `PriceFlag`: it snapshots the commodity, price and unit at the
moment it was raised. The summary counts, per admin, the flags they raised and
those they settled, plus the commodities involved; the detail table combines
both kinds of entry newest first, 50 a page, with the listing link and the
flag's outcome. Deleted accounts keep their entries with a null actor.

### Staff monitor — `/control-panel/staff/monitor/`

Staff only; an anonymous visitor goes to the admin login, while a signed-in
buyer or farmer gets 403. Context: `farmer_count`, `buyer_count`, `active_count`,
`sold_out_count`, `order_count`, `week_order_count`, `gross`, `recent_listings`
(20), `recent_orders` (20), `outliers`, `medians`, `median_ratio`, `min_sample`.

Pricing is judged against the category median: `category_medians()` builds one
median per category from **active, paid** listings and drops any category with
fewer than `MIN_SAMPLE` (5) of them, so a new category reports nothing rather
than flagging every listing. `price_outliers()` then lists an active or
sold-out listing whose price is `OUTLIER_RATIO` (3×) above or below that
median, furthest first, capped at the feed size. Free listings have no price
and are left out of both sides. This is a read-only view: the flagging
workflow, reports and role management build on top of it, and editing a row
still happens in the admin.

#### Market prices — `/control-panel/staff/prices/`

Read-only, behind `manage_market_data`; a signed-in buyer gets 403 and an
anonymous visitor goes to the admin login.
For each commodity with a reference snapshot the page shows the marketplace's
median beside the newest imported `ExternalPrice` on or before that day, with
the percent difference. A commodity with nothing published is listed as
"No published price" instead of being dropped, and `covered_count` /
`missing_count` summarise the page. The monitor links to it.

#### Pricing queue — `/control-panel/staff/flags/`

Context: `open_flags` (every open `PriceFlag`, oldest first) and
`settled_flags` (the last 20 settled). The monitor's outlier rows carry a
**Flag** button and the queue count; a listing that already has an open flag
shows **Flagged** instead.

`PriceFlag` snapshots `listing_title`, `farmer`, `category_name`, `price`,
`unit`, `median_price` and `ratio` when it is raised, so editing the listing
never rewrites the evidence and deleting it leaves the history with
`listing=NULL`. A partial unique constraint allows **one open flag per
listing**: a second attempt answers "already flagged" instead of queueing a
duplicate, and settling the first frees the listing to be flagged again.
`flag_resolve` accepts `outcome=cleared` (the price is fine) or
`outcome=actioned` (it was dealt with), records `resolved_by`/`resolved_at`
and an optional `note`, and refuses an unknown outcome or a second settle.

#### System report — `/control-panel/staff/analytics/`

Read-only totals over a window: `?days=7|30|90`, and any value that is not a
number between 1 and 365 falls back to 30. Context: `days`, `window_options`,
`user_total`, `new_users`, `suspended_users`, `roles`, `listing_states`,
`listing_total`, `new_listings`, `by_category` (top 10 by count),
`median_price`, `deal_total`, `window_deal_count`, `window_gross`,
`all_gross`, `deal_states`, `top_farmers`, `open_flags`, `open_reports`.

Deal state comes from the derived `Order.status`, so the window query annotates
`reviews_count` exactly as the sales and order pages do. State labels come
labelled from the choice classes (`Sold out`, `Semi-completed`) rather than
`capfirst` on the raw value. This is the analytics page the SRS asks for; the
removed `analytics` app stays removed and this lives in `staffpanel`.

#### Accounts — `/control-panel/staff/users/`

Context: `page_obj`, `accounts` (25 per page, newest first), `roles`,
`selected_role`, `selected_status`, `query`, `suspended_count`. `q` is trimmed
to 100 characters and searched across email, username and display name; `role`
is a `Profile.Role` value and `status` is `active` or `suspended`, each ignored
when unknown.

`user_status` flips `is_active`: a suspended account cannot sign in, and browse
already leaves out listings whose farmer is inactive, so their produce leaves
the marketplace without being deleted — reinstating brings it back.
`user_role` switches `profile.role` between buyer and farmer; naming `officer`
(or moving an officer away) needs a superuser, so a plain staff account cannot
mint a privileged role. Both refuse the
staff member's own account, and `user_status` refuses a superuser, so the panel
cannot lock out the person using it.

`user_pricing` toggles one account's market-price access and is superuser-only,
like granting the officer role; the `can_suspend_pricing` context value decides
whether the per-row form is drawn, and the form appears only for a staff
account or an officer. It refuses you your own account, and a second press
restores the access and clears the note.

#### Reports and disputes — `/control-panel/staff/reports/`

Anyone signed in files a report through `/reports/new/`, reached from "Report
this listing" on a listing detail page and from `?user=<username>` for an
account. The **subject comes from the query string, never from the POST body**,
so a report cannot be re-pointed at another listing by editing the form; the
reporter cannot report their own listing or account. `ReportForm` needs at
least 10 characters and caps the message at 2000.

Context: `open_reports` and `settled_reports` (last 20). `report_resolve`
accepts `outcome=resolved` or `outcome=dismissed`, stores the staff note in
`resolution` with `resolved_by`/`resolved_at`, refuses an unknown outcome and
refuses a second settle. `Report` snapshots `subject_label` and keeps
`listing`/`reported_user` nullable with `SET_NULL`, so a deleted listing or a
closed account leaves the complaint readable.

**A dispute opens from the deal it is about.** `report_create?order=<public-id>`
is accepted for the two parties of that deal only — a stranger gets the same
404 a missing id would, so deal ids cannot be probed — and files `kind=ORDER`
with `order`, its listing (nullable), the counterparty as `reported_user`, and
a subject snapshotted as `<listing title> — ₱<total>`. The offer panel shows
"Report it to staff" once an offer is accepted; a legacy offer with no quantity
has no deal row, so it shows no link. The listing, account and general paths
are unchanged, and the subject still comes only from the query string.

**The staff page** `/control-panel/staff/reports/<id>/` (`report_detail`) is the record the
SRS points staff at: the report, the deal snapshot (amount, unit, total and
both parties), the listing snapshot, the `ContactEvent`, every offer, and the
newest 50 messages with the thread's total count. It is read-only evidence —
settling still goes through `report_resolve` — and it never changes the order,
the listing or an account.

**A named reason escalates.** `Report.Reason` is `fraud`, `pricing`, `abuse` or
`other`; the reporter form asks for it and defaults to `other`, so an old-style
message-only report still files. Filing one of the three named kinds writes a
`Notification` (`Kind.REPORT`) to **every active staff account**, pointing at
the report page, and queues no email: staff already hold the queue. `other`
writes nothing, so ordinary complaints stay quiet. `report_suspend` (POST,
staff) suspends the account the report names — `reported_user`, else the
listing's farmer — refusing your own account, a superuser and a second
suspension on the same report, and records `suspended_user`/`suspended_at` on
the report. Reinstating is the ordinary accounts action; nothing suspends
automatically, because the SRS says "possible" suspension.

### Create listing — `/listings/new/`

Context: `form` (`ListingForm`), `is_edit` (always `False`).

Limits are checked before the form is shown and again atomically on POST:

- At most 25 open listings (archived do not count).
- At most 10 creations in a rolling 24-hour window.

When a limit is hit, the view adds an error message and redirects to
`my_listings`; it does not render the form. A valid POST sets the farmer, saves
the listing and photos, adds "Your listing has been created.", and redirects to
`my_listings`. An invalid POST re-renders the form with status 200.

The form must use:

```django
<form method="post" enctype="multipart/form-data">
  {% csrf_token %}
  {{ form.as_p }}
  <button type="submit">List now</button>
  <a href="{% url 'my_listings' %}">Cancel</a>
</form>
```

`{{ form.as_p }}` renders non-field errors. If you render fields manually,
also render `form.non_field_errors`. The current template renders the fields
manually: `condition` as radio pills, `is_free` as a For Sale / For Free
segmented toggle, and `bulk_order`, `direct_to_market`, and `delivery` as
on/off switches styled in CSS. Location and "Notes for the buyer" are their
own always-visible section; there is no meet-up toggle. It renders `non_field_errors` and
per-field errors, a `Clear details` reset button, and the `remove_images`
checkboxes as trash buttons overlaid on the existing photo thumbnails. The
card is full-width (no `max-w` cap). The Status section (`status`,
`status_note`) is hidden on create and shown only when editing; the fields
stay in the DOM so the POST contract is unchanged and `status` keeps its
`active` default. The location input autocompletes Philippine places from the
PSA PSGC list in `listings/locations.py`: regions, provinces,
cities/municipalities, and all 42,036 barangays, matched with the same
prefix/substring/typo ranking as browse search plus a space-stripped
comparison so "marketview" finds "Market View". Toggling
`direct_to_market` reveals nearby public markets: the typed Location is
resolved to a `PhilippinePlace` centroid and the panel fetches
`nearby_markets`, which reads the local `PublicMarket` table (a committed
OpenStreetMap snapshot) within 25 km, widening once to 50 km. Each row is a
checkbox that submits `markets`; at least one is required and the names are
shown on the detail page as "Direct to market — <market>, <market>". There is no
browser geolocation, no live Overpass call, and no cache to miss; a place
with no mapped market gets an honest empty note and a Try again button.
Toggling `delivery` reveals an explanatory note. Both reveals are CSS-only.
Selects use an on-theme custom chevron
(`appearance: none` plus a mute SVG arrow in `input.css`) instead of native
browser chrome.

The create form keeps an on-device draft: `static/js/listing-draft.js` saves
the text, select, radio and checkbox values to `localStorage` per user after a
short pause (7-day expiry; photos and market rows are never stored). The next
visit offers to restore it. The draft is cleared only after a successful
create, via `data-clear-listing-draft` on the `my_listings` page the redirect
lands on; a failed POST keeps it, and `Clear details` discards it.

`ListingForm` fields, in display order:

| Field | Widget / values | Rules |
| --- | --- | --- |
| `title` | text | Required, max 120 characters |
| `category` | select of `Category` | Required |
| `condition` | radio pills (`RadioSelect`); `fresh`, `ripe`, `blemished`, `overripe`, `processing` | Required, defaults to `fresh` |
| `description` | textarea | Required |
| `price` | decimal | At least `0.01`; required when `is_free` is unchecked; must be empty when `is_free` is checked. Rendered with a ₱ prefix and hidden (still in the DOM) while `is_free` is checked; its errors render outside the hidden wrapper |
| `is_free` | checkbox, rendered as a For Sale / For Free toggle | Default unchecked |
| `unit` | `kg`, `g`, `sack`, `piece`, `bunch`, `crate`, `tray`, `box`, `liter`, `dozen` | Required, defaults to `kg` |
| `stock_quantity` | decimal | At least `0`, defaults to `1`; `active` needs stock greater than 0; `sold_out` clears it to 0 |
| `bulk_order` | checkbox | Accept larger orders than listed stock |
| `meetup_location` | text | Required on every save, drafts included; max 255 characters; label "Location"; autocompletes PSA PSGC barangays, cities/municipalities, and provinces |
| `meetup_notes` | textarea | Optional; label "Notes for the buyer"; rendered at 2 rows |
| `direct_to_market` | checkbox | Optional. Requires at least one market: "Pick at least one market or turn off Direct to market." |
| `markets` | checkbox rows from `nearby_markets` (`PublicMarket` pks) | One or more required when `direct_to_market` is checked; all cleared when it is unchecked |
| `delivery` | checkbox | Optional |
| `status` | `draft`, `active`, `sold_out`, `archived` | Required, defaults to `active` |
| `status_note` | text | Max 255 characters; restock note. Cleared when the listing leaves sold-out |
| `images` | multiple file input (`accept="image/*"`) | At least one photo for `active`/`sold_out`; drafts may have none |
| `remove_images` | multiple checkbox | Only present when editing |

Validation messages:

- `Add at least one photo.`
- `Add at most 5 photos.`
- `Each photo must be smaller than 5 MB.`
- `Free listings cannot have a price.`
- `Set a price or mark the listing as free.`
- `Add the listing location.`

Photo rules:

- At most 5 photos per listing, counting remaining existing photos plus new
  ones.
- Each photo at most 5 MiB.
- JPEG, PNG, and WebP only; re-encoded to strip metadata.
- Above 12 megapixels is rejected before re-encoding.
- At most 10 uploaded files per request.
- The lowest `position` is the cover; new photos append after the highest
  existing position. Removing a photo does not renumber the rest.
- `alt_text` has no form field; it is set in the admin and falls back to the
  listing title in templates.

### Edit listing — `/listings/<uuid>/edit/`

Context: `form` (`ListingForm` with `remove_images`), `listing`, `is_edit`
(always `True`). The view locks the listing row inside a transaction before
validating. Show existing photos and let the user tick `remove_images`. At
least one photo must remain; the 5-photo limit counts remaining plus new. On
success: "Your listing has been updated." and redirect to `my_listings`.

After an invalid POST, `listing` holds the submitted values in memory; the
view restores the stored row so the page heading shows the saved title. The
bound form keeps the user's input.

### Delete listing — `/listings/<uuid>/delete/`

Context: `listing`. `GET` shows confirmation; `POST` deletes. Other methods
return 405. On success: "Your listing has been deleted." and redirect to
`my_listings`. Photo files are removed after the transaction commits.

```django
<form method="post">
  {% csrf_token %}
  <p>Delete “{{ listing.title }}”? This cannot be undone.</p>
  <button type="submit">Delete listing</button>
  <a href="{% url 'my_listings' %}">Cancel</a>
</form>
```

### Profile — `/accounts/`

Context: `form` (`ProfileForm`), `cooldown_ends` (datetime or `None`; always
`None` for staff), and the review values shared with `farmer_profile`:
`seller_rating`, `seller_review_count`, `buyer_rating`, `buyer_review_count`,
`profile_rating`, `profile_review_count`, `review_sections`, `review_role`,
`reviews`, `review_page_obj`, plus `follower_count`. Tabs are `listings`,
`about`, `reviews`, `settings`, and `orders` for a buyer; reviews paginate with
`?rpage=` (10 per page)
and switch role with `?rrole=`. `farmer_profile` additionally gets `is_following`.

`ProfileForm` edits `display_name`, `avatar`, `email_notifications`, and
`show_google_avatar`. Use `enctype="multipart/form-data"` and
`{% csrf_token %}`. Success: "Your profile was updated." and redirect to
`profile`. A non-image renders Django's "Upload a valid image..." error with
status 200. An avatar larger than 5 MiB renders "Choose an image smaller than
5 MB." Replacing an avatar deletes the old file after the new one commits.
`POST`s are capped by `PROFILE_UPLOAD_RATE`; over the cap returns a plain-text
429 and changes nothing.

Useful values:

```django
{{ user.get_full_name|default:user.email }}
{{ user.email }}
{{ user.profile.get_role_display }}
{{ user.profile.phone }}
{{ user.profile.location }}
{{ user.profile.avatar_url }}
{{ user.profile.email_notifications }}
{{ user.profile.sms_notifications }}
{% if cooldown_ends %}{{ cooldown_ends|date:"M j, Y" }}{% endif %}
```

Role, phone, and location are not editable through any frontend form yet.
`sms_notifications` is also not editable: it is a stored preference with no
sender, so SMS delivery stays deferred. Email notifications and the Google
avatar opt-in are edited through `ProfileForm`.

Avatar include:

```django
{% include 'partials/avatar.html' with avatar_user=user %}
```

### Changing the sign-in email

`security_email_change` renders the steps into `#email-change` inside the Email
dialog; nothing about the account changes until the mailed link is opened.

1. **Warning** — names the address being replaced.
2. **Code** — a 6-digit code is emailed to the current address (hashed in the
   cache, 10 minutes, 5 attempts). Resends are throttled through
   `config.throttling.allow` under the `email-change` scope and held for 60
   seconds; the dialog shows the countdown and the server refuses an early
   resend. A correct code marks the session for 10 minutes.
3. **New address** — refused without that marker, and refused when the address
   is invalid, unchanged, or already in use.
4. **Sent** — a random single-use token (1 hour) is cached with the user and
   the new address, and its URL is emailed to the new address. Status notices
   name the address masked (`j***e@example.com`), never in full.

`security_email_confirm` swaps `user.email` and the single `EmailAddress` row in
one transaction after locking the user and re-checking the address is still
free; a taken address rolls everything back and leaves the verified address in
place. It then emails the old address that it was replaced, and redirects to
`?tab=settings` with a flash. The link works without a session, because it is
the proof of the new mailbox, and a replayed token changes nothing.

### Settings dialogs — Email, Username, Password, Google

The Security rows on `?tab=settings` open dialogs instead of leaving the page.
Each `Change` link keeps its `href` to the full page and adds `hx-get` into one
of three empty `<dialog>` elements in `accounts/accounts.html`; without
JavaScript the link simply navigates, which is why the allauth pages and
`accounts/username_change.html` stay.

| Path | URL name | Renders |
| --- | --- | --- |
| `/accounts/security/email/` | `security_email` | `SecurityEmailView`, an allauth `EmailView` subclass with our fragment template |
| `/accounts/security/password/` | `security_password` | `PasswordChangeView` / `PasswordSetView` subclass, chosen by `has_usable_password()` |
| `/accounts/security/google/` | `security_google` | `SecurityConnectionsView`, an allauth `ConnectionsView` subclass |
| `/accounts/security/card/` | `security_card` | `_profile_settings.html` alone |

The dialogs are htmx-only: a request without `HX-Request: true` redirects to
the full allauth page, so nothing renders a bare fragment by accident.
Responses:

- invalid POST: the fragment again with the bound form and errors, status 200;
- saved username or password: `204` with `X-Flash-Message`,
  `X-Flash-Level`, and `HX-Trigger: security-done` (the script closes the
  dialog);
- email add / make primary / re-send / remove: the refreshed address list with
  `HX-Trigger: security-changed`, because that dialog stays open.

`#security-card` re-fetches itself through `hx-trigger` on either event, so the
handle, email, and password rows stay accurate. `security-dialogs.js` only
opens, focuses, and closes the dialogs; `flash.js` already renders the header
messages. Subclassing allauth binds to its `template_name` and `post()`; an
upgrade that changes them fails the dialog tests, not the pages.

### Change username — `/accounts/username/`

Context: `form` (`UsernameChangeForm`), `cooldown_ends`.

If `cooldown_ends` is set, hide the form and show the date; the view ignores a
POST during cooldown. On success redirect to `profile` with a success message.
Validation failures render the form with errors.

### Social signup start — `/accounts/social/<provider>/start/<role>/`

- `GET` only; public; no template.
- `<role>` must be `buyer` or `farmer`.
- `<provider>` must be an installed allauth provider with a `<provider>_login`
  URL; `google` is the only one installed.
- A provider that is installed but has no credentials returns 404.
- The view stores the role in the session and redirects to the provider login
  URL. `SOCIALACCOUNT_LOGIN_ON_GET` is on, so the redirect reaches Google
  directly instead of allauth's intermediate "Continue" page.
- Google buttons appear only when both credentials are set.

Use this link when the visitor must choose a role before Google signup:

```django
<a href="{% url 'social_signup_start' 'google' 'farmer' %}">
  Sign up with Google as a farmer
</a>
```

`templates/account/signup.html` renders one link per role.
`templates/account/login.html` renders a plain "Sign in with Google" link for
returning users.

### Chat

One `Conversation` per (listing, buyer); the listing owner cannot start one and
farmers reply inside it. Only buyers start conversations. Deleting a listing
keeps the thread with `listing` set to `NULL` and the `listing_title` snapshot.
Unread counts come from `buyer_last_read_at` / `farmer_last_read_at`; a `NULL`
mark means never opened and must count every message.

**The contact log.** Opening a thread writes one `ContactEvent` — buyer,
farmer, conversation, `listing_public_id`, `listing_title` and `created_at` —
in the same transaction as the conversation. It is written only when the
conversation is created, so reopening a thread logs nothing new. The event is
the audit record, not the thread: the thread's read marks move and its
`listing` link goes `NULL` on deletion, while the event keeps the listing's
public id and title. Contact is allowed on `active` **and** `sold_out`
listings, a deliberate widening of the SRS rule that names only `active`: a
sold-out listing is still publicly listed, and its restock note exists for
exactly that inquiry.

The log is **append-only**: a stored `ContactEvent` refuses `save()`, its own
`delete()` and a bulk queryset delete, and the admin gives `ContactEvent`,
`Conversation`, `Message`, `Offer` and `Order` no delete permission at all —
change and add were already off. Those four stay deletable in code, because
account deletion anonymizes the user row instead of deleting it, while a
model-level block on them would fire inside a real cascade and turn a
legitimate delete into a 500. Each party's own delete is already impossible:
nothing in the UI removes a thread or a message.

- **Inbox** `/chat/`: every conversation where the user is buyer or farmer,
  newest activity first, with `c.other` (the other party) and `c.unread`.
- **Start** `/chat/start/<listing-uuid>/`: `POST` only. Requires a public
  listing, rejects the owner and any non-buyer with 403, and reuses an existing
  conversation. Redirects to the thread.
- **Thread** `/chat/<uuid>/`: last 50 messages ascending, marks the viewer read,
  and passes `chat_config` (`conversation_id`, `user_id`, `history_url`) to
  `static/js/chat.js` through `json_script`. Non-participants get 404.
- **History** `/chat/<uuid>/history/`: JSON for the script. Exactly one of
  `?before=<id>` (50 older, ascending, `has_more`) or `?after=<id>` (200 newer);
  a non-integer or missing cursor returns 400. It does not mark the thread read.
- **Offer panel** `/chat/<uuid>/offer-panel/`: the server-rendered panel alone,
  participants only. A decision broadcasts its message frame with
  `"kind": "offer"`, and `static/js/chat.js` refetches this fragment and swaps
  `#offer-panel`, so an open thread shows the agreed price and the review
  prompt without a reload. The client never reconstructs the panel itself:
  whether "leave a review" shows depends on whether that viewer already
  reviewed, which only the server knows. An offer carries a quantity: the
  panel shows the amount and `Offer.total` (price × quantity), and rows stored
  before the field existed have `quantity=None` and show the price only. Sending an offer appends no chat
  message, so it sends the same refresh as a bare `{"type": "offer"}` frame,
  and the server-rendered panel is also the only place that knows a new offer
  is pending.
- **WebSocket** `/ws/chat/<uuid>/`: `ChatConsumer`. The sender is always
  `scope["user"]`; 2000-character cap; 5 messages per 5 seconds per connection;
  messages are saved before broadcast; malformed JSON is answered with an error
  frame instead of closing the socket.
- `chat/notify.py:notify_new_message` creates the recipient's in-app
  notification and queues any email, called through `transaction.on_commit`.
  It never sends email inline, so a slow SMTP server cannot delay the
  WebSocket broadcast.

**Offers.** A buyer can propose a per-unit price and a quantity inside the
thread; the farmer accepts or declines. One pending offer per conversation
(`chat_one_pending_offer_per_conversation`); a thread allows two declines
(`Conversation.MAX_DECLINED_OFFERS`), after which the buyer can keep messaging
but send no more offers. An offer below 30 % of the asking price is flagged to
the farmer as unusually low. Both actions are `POST`, limited by `OFFER_RATE`,
and write the decision as a chat message (which uses the normal notification
and email path), so the transcript keeps the agreed price. Accepting does **not** change the listing's price or status: the `Offer` row
(`unit_price`, `quantity`, `status`, `decided_at`, `decided_by`) is the audit
record. It **does** create the deal: `orders.Order.record(offer)` runs inside
the locked acceptance and writes one row per offer (`OneToOneField`), holding
`quantity`, `unit`, `unit_price`, `total`, both parties and a `listing_title`
snapshot. Deleting the listing later nulls `Order.listing` and keeps the money
facts; an offer stored before quantities existed records no order. The row is
read-only in the admin and `PROTECT`s its offer, conversation and users.
`Order.status` is derived, never stored: **completed** once both the buyer and
the farmer reviewed the offer, **semi-completed** when seven days pass from
acceptance with fewer than two reviews (`SEMI_COMPLETED_AFTER`) — a message
after acceptance does not reset the clock, because a review is the only action
that settles a deal — otherwise **agreed**. Reviews win over the
clock, so a late review still completes a semi-completed deal and no
scheduled job is needed. **Acceptance never completes a deal:** the SRS states
both readings (p.5 auto-complete on acceptance, p.8 completion after both
reviews), and the revised p.8 rule governs — the offer panel's "Offer accepted
— leave a review" on both sides is what survives of the older line. The
decision and its reasoning live in
`docs/superpowers/specs/2026-12-02-completion-rule-design.md`.

An offer above the listing's published stock is allowed, never refused. The
buyer gets a caution under the quantity field (`offer-stock.js`, driven by
`data-listing-stock`), the farmer sees the two figures on the pending offer,
and accepting such an offer opens a dialog with **Accept anyway** or a stock
field that posts to `chat_offer_stock`. That view raises `stock_quantity` and
reopens a sold-out listing in the same write; zero is refused there because an
active listing must hold stock. An accepted offer also turns the offer panel into a review prompt on both sides: "Offer accepted — leave a review" until that person has reviewed the other, then "You rated <name> N ★".

### Notifications — `/notifications/`

The page is the visitor's own activity log: what happened, what it was worth,
and a row to open or settle. Context: `page_obj` (24 per page),
`notifications` (the current page), `day_groups` (Today, Yesterday, then a
date), `tabs` (key, label, unread count, active, url), `tab` and
`unread_total`. `GET` only and login-gated. The context processor
`notifications.context_processors.unread_count` supplies
`unread_notifications_count` to `base.html`; the nav link and badge appear
only for signed-in users, and the badge counts unread rows only.

Read state is manual. Opening the page marks nothing; a row opens
`notifications_open` (`/notifications/<pk>/open/`), which marks that row read
and redirects to its stored path (another user's row is a 404, and a stored
path that is not this host falls back to the page). "Mark all as read" posts
to `notifications_mark_all_read` (`/notifications/read/`) with the current
`tab`. The tabs are All, Offers, Messages, Deals, Reviews and Market; each
shows its unread count, an unknown `?tab=` reads as All, and the strip
scrolls sideways on a phone. `report` rows belong to staff and appear only
under All.

Kinds: `message`, `offer`, `offer_accepted`, `offer_declined`,
`review_received`, `listing_restocked`, `listing_expiry`, `price_change`,
`saved_search` and `report`. A farmer's pending `offer` row carries Decline
and Accept buttons that post to `chat_offer_respond` with `next=log`, so the
answer returns to `?tab=deals` instead of opening the thread. A settled offer
row shows no buttons.

### What writes a row

- A new message, a new offer and the worker notices keep their existing
  writers.
- Accepting or declining writes `offer_accepted` / `offer_declined` for the
  buyer, with the amount and the listing. In-app only: the decision is also
  written into the thread as a message, and that message's notification
  already queues the email.
- A review writes `review_received` for the rated side, with the stars and the
  note's preview, linking to `?tab=reviews`. One queued email.
- A sold-out listing that returns to the market (the dashboard's Restore, or an
  edit back to `active`) writes `listing_restocked` for every user who saved
  it, never its owner, once per restock: the row must be newer than the
  `sold_out_at` read before the restore cleared it. One queued email per
  saver.
- A follow still writes nothing, by design.

### Market-price change notices

`python manage.py notify_price_changes` (run after
`snapshot_reference_prices` for the same trading day) compares each
commodity/unit row with the immediately preceding trading day. If that day's
snapshot is missing, no notice is sent: comparing against an older row would
announce a false move. When the median moved, every
farmer with an **active, paid** listing in that commodity and unit gets one
in-app notice and one queued email; a free-only farmer has no price to watch
and is skipped, as is an inactive account. The notice names the old and new
median, the unit and the direction, and links to the history filtered to that
day, which is also what makes a repeat run (or a backfill of a day already
announced) idempotent. An unchanged median writes nothing. `--date` selects
the trading day; `--dry-run` reports the moved commodities without writing.

A kind with no template of its own (review, restock) renders through
`notifications/email/event.txt` / `.html`, which shows the row's title, body
and link, so a new kind needs no template pair of its own.

New messages create one `Notification` per message for the recipient (never
the sender), plus at most one queued email per conversation per 10 minutes;
new offers do the same with `dedupe_key="offer:<conversation_id>"`. A saved
search that a newly live listing matches sends its own `saved_search` notice
with `dedupe_key="saved-search:<search_id>:<listing_id>"` (see Saved searches).
The email
is rendered from `notifications/email/new_message.txt` or
`notifications/email/new_offer.txt`, each with an `.html` sibling attached as
the HTML alternative, and sent by
`python manage.py send_notification_emails`, which records `sent`, `failed`,
and retry state on `NotificationDelivery`. A scheduler (Render Cron Job or
equivalent) must run the command every 1–2 minutes; without it, in-app
notifications still work and email rows stay `pending`. Absolute email links
use the `django.contrib.sites` row, so production must point Site 1 at the real
domain (already required by allauth).

### Authentication pages

allauth owns these routes under `/accounts/`:

| URL name | Purpose |
| --- | --- |
| `account_login` | Email/password login |
| `account_signup` | Signup with role choice |
| `account_logout` | Logout |
| `account_reset_password` | Password reset request |
| `account_email` | Email management |
| `account_email_verification_sent` | Verification instructions |
| `google_login` | Start Google login |

Login is by email only; email verification is mandatory. An unverified account
is redirected to `account_email_verification_sent`. `LOGIN_REDIRECT_URL` is
`/listings/`. Development uses the console email backend; production requires
SMTP.

Signup form (`accounts.forms.SignupForm`):

| Field | Values | Notes |
| --- | --- | --- |
| `role` | `buyer`, `farmer` | Radio buttons, "Account type", defaults to buyer, required |
| `username` | text | Optional; "Username (optional)"; 3–30 characters; generated when blank |
| `email` | email | Required and unique; login identifier |
| `password1`, `password2` | password | Standard Django validation |

Rendered field order: `email`, `role`, `password1`, `password2`, `username`.
The form's declared `field_order` is the order above the rendered page; the
template decides what a visitor sees, and the tests do not depend on it.

Social signup form (`accounts.forms.SocialSignupForm`): `role`, `username`,
`email`, in that order; `username` is required here. It appears because
`SOCIALACCOUNT_AUTO_SIGNUP` is off. The role chosen at `social_signup_start` is
preloaded from the session. A Google account whose email matches an existing
local account is linked automatically and skips this form.

### Two-factor authentication

`allauth.mfa` is installed with TOTP and one-time recovery codes; WebAuthn is
left off. Enrollment is optional for buyers and farmers and mandatory for
staff, which allauth cannot express as a setting: `config.mfa`
`StaffMFARequiredMiddleware` redirects a signed-in staff member without an
`Authenticator` row to `mfa_activate_totp`. The `allauth.mfa` routes, the
`account_reauthenticate` fallback, logout, and static files are exempt so
enrollment cannot loop. `STAFF_MFA_REQUIRED=False` is the documented
break-glass switch; delete the staff member's authenticator instead of leaving
it off.

| URL name | Path | Purpose |
| --- | --- | --- |
| `mfa_index` | `/accounts/2fa/` | Enrollment status and management |
| `mfa_activate_totp` | `/accounts/2fa/totp/activate/` | Scan the QR and confirm a code |
| `mfa_deactivate_totp` | `/accounts/2fa/totp/deactivate/` | Remove the authenticator |
| `mfa_view_recovery_codes` | `/accounts/2fa/recovery-codes/` | One-time codes |
| `mfa_authenticate` | `/accounts/2fa/authenticate/` | Second step at login |

The profile page (`/accounts/`) shows `mfa_enabled` and links to
`mfa_index` or `mfa_activate_totp`. Login asks for the authenticator code after
the password and accepts a recovery code in its place. Enrolling needs `qrcode`
for the QR and `fido2` because `allauth.mfa` imports its WebAuthn modules at
URL load; both are pinned in `requirements.txt`. The QR is an inline SVG data
URI, so the CSP `img-src` allows `data:`.

### Request rate limiting

`config.ratelimit.RequestRateLimitMiddleware` caps every request the app
serves, including pages and 404s no view throttles. Signed-in visitors are
keyed by account (`REQUEST_RATE_LIMIT_USER`, 600/min) and anonymous visitors
by address (`REQUEST_RATE_LIMIT_ANONYMOUS`, 240/min); the authenticated cap
stays above every action limit, so a busy account meets `SEARCH_RATE` or
`LIKE_RATE` first, and one account cannot lock out everyone behind the same
NAT. `X-Forwarded-For` is read only when `TRUST_X_FORWARDED_PROTO` is on, and
then only its last hop, because that is the entry a trusted proxy appends.
`STATIC_URL`, `MEDIA_URL`, and `/healthz/` are exempt. Over the cap answers a
plain-text 429 with `Retry-After` and logs `request cap denied` to the
`security` logger. The counter's cache key carries its window start
(`request-cap:<identity hash>:<window>`), so a block ends when the window the
`Retry-After` names ends: `DatabaseCache.incr` re-saves a row with the
backend's default timeout, and a key held only by identity turned the 60
second window into a five minute rolling block that refused clients which had
waited exactly as told. `config.ratelimit._now` is the clock seam its tests
pin. `MARKETPLACE_RATE_LIMITS_ENABLED=False` disables it with the
action throttles.

If the cache is unavailable the middleware counts per process, logs
`request cap cache unavailable` at ERROR, and keeps serving: no request turns
into a 500 and none is unlimited, but each worker enforces the cap on its own,
so the aggregate ceiling is (cap x workers) until the cache returns. It is
defense in depth, not a substitute for the edge proxy's own limit.

`/healthz/` (`config.health.health_check`) answers `ok` without touching the
database or storage, for the host's liveness probe.

## Pagination

Browse, saved, and farmer dashboard provide `page_obj` with 24 items per page.
Browse's links are the single "Load more" link in `listings/_next_page.html`,
which `browse-scroll.js` follows as the visitor scrolls; the numbered strip in
`partials/pagination.html` is used by saved and the dashboard.

| Attribute | Meaning |
| --- | --- |
| `page_obj.number` | Current page |
| `page_obj.paginator.num_pages` | Total pages |
| `page_obj.has_previous` | Whether a previous page exists |
| `page_obj.previous_page_number` | Previous page number |
| `page_obj.has_next` | Whether a next page exists |
| `page_obj.next_page_number` | Next page number |

Django 6.1's `{% querystring %}` preserves current filters while replacing
`page`:

```django
{% if page_obj.has_previous %}
  <a href="{% querystring page=page_obj.previous_page_number %}">Previous</a>
{% endif %}
<span>Page {{ page_obj.number }} of {{ page_obj.paginator.num_pages }}</span>
{% if page_obj.has_next %}
  <a href="{% querystring page=page_obj.next_page_number %}">Next</a>
{% endif %}
```

## Model reference

### Listing

| Field | Type / choices | Notes |
| --- | --- | --- |
| `public_id` | UUID | Use in URLs, not numeric `id` |
| `farmer` | FK `User` | `listing.farmer` |
| `category` | FK `Category` | `listing.category.name`, `.slug`; protected from deletion while listings use it |
| `title` | char(120) | |
| `condition` | `fresh`, `ripe`, `blemished`, `overripe`, `processing` | Use `get_condition_display` |
| `description` | text | |
| `price` | decimal(10,2), nullable | `None` for free; minimum `0.01` |
| `is_free` | boolean | Must agree with `price is null` |
| `unit` | `kg`, `g`, `sack`, `piece`, `bunch`, `crate`, `tray`, `box`, `liter`, `dozen` | Use `get_unit_display` |
| `stock_quantity` | decimal(10,2) | Never negative; default `1`; active requires stock, sold-out clears it |
| `bulk_order` | boolean | |
| `meetup` | boolean | Legacy: rows created before the location rule. Not read or written by the UI |
| `meetup_location` | char(255) | The listing's one location. Required by `clean()` and `ListingForm` for every status; blank allowed at the database level for legacy rows |
| `meetup_notes` | text | Optional notes shown with the location |
| `direct_to_market` | boolean | Requires `market` in the form; legacy true rows stay valid |
| `markets` | M2M `PublicMarket` | The markets the produce goes to; a removed snapshot market loses only that membership |
| `delivery` | boolean | |
| `status` | `draft`, `active`, `sold_out`, `archived` | Use `get_status_display` |
| `status_note` | char(255) | Restock note |
| `sold_out_at` | datetime, nullable | Set when entering sold-out; cleared on return to active/draft; kept when archived; not in `ListingForm` |
| `created_at`, `updated_at` | datetime | |

Helpers:

- `listing.cover_image` returns the first `ListingImage` by `position`, using
  the prefetch cache.
- `listing.images.all` returns all photos ordered by `position`, then `id`.
- `listing.likes_total` exists only on annotated querysets.

Limits: 5 photos (`Listing.MAX_IMAGES`), 25 open listings, 10 creations per
rolling 24 hours.

### Category

Two levels: a parent category (for example Vegetables) and its subcategories
(Tomato, Okra). The seed lives in `listings/category_data.py` and is applied by
the `0009_seed_category_tree` data migration, matching the project's existing
seed-as-data-migration convention.

| Field | Type | Notes |
| --- | --- | --- |
| `public_id` | char(16), unique | Hardcoded URL-safe ID from the seed; generated for admin-created categories. Use it in category URLs, never the numeric `id`. |
| `name` | char(100), unique | English goods name; the local market word follows in parentheses only when the English name is uncommon locally (`Bitter Melon (Ampalaya)`, `Water Spinach (Kangkong)`). Everyday terms are English only (`Tomato`, `Rice`, `Animal Feed`). Unique across parents and subcategories. |
| `slug` | slug(100), unique | Human-readable and globally unique; generated from the name when blank. Use `category.slug` for the browse `category` query parameter. |
| `parent` | FK `Category`, nullable | `None` for a parent category, set for a subcategory. Protected while children exist. |

The taxonomy covers vegetables, fruits, root crops and tubers, grains and
cereals, legumes and beans, nuts and seeds, herbs and spices, mushrooms, meat,
poultry, eggs, fish, shellfish and crustaceans, dried and processed seafood,
animal feed, seeds and planting material, farm inputs, processed farm products,
and honey and bee products. Identifiers are frozen; changing the tree needs a
new data migration rather than editing the seeded rows
(`0010_category_tagalog_names`, `0011_plain_english_category_names`). Display
names are English; a local market word in parentheses is kept only when the
English name is uncommon locally (bitter melon, water spinach, round scad),
never for everyday terms such as tomato, rice, or animal feed. Slugs stay
English so category URLs and the browse `category` filter do not change.

The old seed created Rice, Corn, Tomato, Eggplant, Banana, Mango, Coconut, and
Leafy Greens. The new seed adopts the matching rows by name, so listings stay
attached while those categories gain their public ID and parent. The old
"Leafy Greens" row has no taxonomy match; `0012_remove_placeholder_categories`
deletes that leftover row once nothing points at it. A placeholder that still
had listings or subcategories is left in place, because remapping those
products is a product decision.

### PhilippinePlace

The PSA PSGC hierarchy behind the listing form's Location suggestions:
regions, provinces, cities/municipalities, and barangays. Loaded from
`listings/data/psgc_places.csv.gz` (PSGC 3Q 2026, from the CC-BY-4.0
`open-admin-data/philippines-administrative-divisions` mirror) by
`python manage.py import_psgc`, which is idempotent on `psgc_code`. Not a
data migration: 43,771 rows belong in a command. The table being empty is a
supported state — the endpoint answers with no suggestions and the field
stays free text.

| Field | Type | Notes |
| --- | --- | --- |
| `psgc_code` | char(10), unique | Nine-digit correspondence code in the 3Q 2026 set |
| `name` | char(120) | PSGC English name; a "City" keeps it in the name |
| `name_normalized`, `name_compact` | char(120) | Derived on save; word and run-together forms |
| `search_compact` | char(255) | Name plus parents, compacted: the SQL prefilter |
| `level` | `region`, `province`, `municipality`, `barangay` | All level-3 units are `municipality`, because PSGC names only some of them "City" |
| `city_name`, `province_name`, `region_name` | char(120) | Denormalized parents; `label` is `Market View, Lucena City, Quezon` |
| `latitude`, `longitude` | decimal, nullable | WGS84 centroid from the source |
| `zip_code` | char(4) | Postal code where the source has one |

### PublicMarket

Public markets for the listing form's "Direct to market" panel, taken from
OpenStreetMap (`amenity=marketplace` inside the Philippines) through the
Overpass API. Loaded from `listings/data/public_markets.csv.gz` by
`python manage.py import_public_markets`, which is idempotent on
`(osm_type, osm_id)`; `--fetch --save` refreshes the committed snapshot from
Overpass. That fetch is a maintainer action, never part of a deploy or a
request. Data (c) OpenStreetMap contributors, ODbL.

The endpoint resolves the typed Location to a `PhilippinePlace` centroid and
reads the nearest rows here, so no request waits on a third party. Ways and
relations carry their point in `center`, which is why the old browser code
reported `NaN km` for most markets. The table being empty is a supported
state: the panel shows "No public markets mapped within 50 km."

| Field | Type | Notes |
| --- | --- | --- |
| `osm_type`, `osm_id` | char(8), bigint | Unique together; identifies the OSM element |
| `name` | char(120) | `tags.name`, whitespace-collapsed; unnamed elements are skipped |
| `latitude`, `longitude` | decimal(9,6) | Top-level `lat`/`lon`, else `center` |
| `city_name`, `province_name` | char(120), blank | `addr:city`/`addr:province` when tagged |
| `updated_at` | datetime | Set on import |

`listings/locations.py:resolve_location` returns the `PhilippinePlace` a typed
value means: an exact `label` match first (the autocomplete writes that
string), then the suggestion ranking restricted to rows with coordinates.
Radii are straight-line (`_distance_km`), which ignores water and terrain —
the same limitation the old GPS version had.

### ListingImage

`listing`, `image`, `thumbnail`, `position` (small integer), `alt_text`
(optional, max 200). `image.url` is the full display URL and `thumbnail.url`
the card-sized copy: local `/media/` in development, Supabase Storage in
production. Both files are removed after a delete commits.

### ListingLike

`user`, `listing`, `created_at`, with a unique `user` + `listing` constraint.

### User and Profile

`User` has a unique `email` (case-insensitive at the database), an internal
`username`, `username_changed_at`, and a one-to-one `profile`. `Profile` has
`role`, `display_name`, `phone`, `location`,
`email_notifications`, `sms_notifications`, `avatar`, `avatar_url`,
`created_at`, and `updated_at`.

### Notification

| Field | Type | Notes |
| --- | --- | --- |
| `recipient` | FK `User` | Cascades with the user; `related_name="notifications"` |
| `actor` | FK `User`, nullable | Who caused it; `SET_NULL` |
| `kind` | `message`, `offer`, `listing_expiry`, `report` | `Notification.Kind`; add choices with new events |
| `conversation` | FK `chat.Conversation`, nullable | `SET_NULL` |
| `listing` | FK `Listing`, nullable | `SET_NULL` |
| `title`, `body`, `url` | char | Snapshots, safe after renames or deletions |
| `read_at` | datetime, nullable | Set when the list page is opened |
| `created_at` | datetime | Newest first with `-id` as a tiebreaker |

### NotificationDelivery

The email outbox. One row per `(notification, channel)`, with `channel`
(`email`), `status` (`pending`, `sent`, `failed`, `skipped`), a `dedupe_key`
such as `chat:<conversation_id>`, `attempts`, `next_attempt_at`, `sent_at`,
and `last_error`. The delivery command claims a due row with a conditional
update, sends it, and records the outcome; three failed attempts mark it
`failed`.

## Diagnosing a reported defect

Read the logs before touching a row: `security` holds the sign-in and throttle
lines (address and user id, never a password or an email), `accounts.mail`
holds delivery failures, and `django.request` holds the 500s. A staff-action
question is answered from the `auditlog` rows and their source panel. These
logs and rows are what a defect is traced from before anyone reaches for
production data.

## Styling and accessibility

- Tailwind CSS v4 through the npm CLI. Input: `assets/css/input.css`. Output:
  `static/css_output/output.css`, loaded by `base.html`.
- `npm run watch` rebuilds on change; `npm run build` builds once.
- Theme tokens: `mist` (`#E8EDF2`) page background, `paper` (`#FFFFFF`)
  cards, `ink` (`#1D1A1A`) text, `leaf` (`#8DB355`) and `leaf-deep`
  (`#7C9B46`) primary actions, `mute` (`#8B8E91`) secondary text, font
  `Inter`, and text sizes `text-h1` through `text-h6`, `text-body`,
  `text-small`. The older `bg` (`#000000`) and `fg` (`#F6F8F9`) tokens are
  still defined but no longer used by the templates.
- The whole site is light-themed: `base.html` body is `bg-mist text-ink`,
  the header is `bg-paper` with a `border-mist` bottom edge, nav CTAs are
  leaf pills, cards are `rounded-2xl border border-mist bg-paper shadow-sm`,
  inputs are `rounded-xl` with `border-mist` and a leaf focus ring, and
  selects opt into the custom chevron with the `form-select` class
  (`input.css`). The listing form ("List an item" sheet) uses the same
  tokens; its toggles, pills, and photo previews are styled by component
  rules in `input.css` under the `#listing-form` scope. The enforced CSP
  still allows `connect-src` to Overpass for the form's nearby-markets
  lookup, although the browser no longer calls it: markets now come from the
  local `PublicMarket` table. That allowance is kept deliberately and
  removing it is a separate decision; location suggestions and nearby
  markets are both same-origin, so no geocoder belongs in that list.
- Below 640px, `input.css` shrinks `h1`/`h2`, pads `body`, and pads
  `.container`. `.data-table` cells shrink below 768px.
- Any class not already in `output.css` renders unstyled until you rebuild.
- Use semantic landmarks, labels, and alt text. The like button uses
  `aria-pressed`. Messages render in a `role="status"` region.
- Do not hard-code a second color palette. Extend the existing tokens in
  `assets/css/input.css` if the design needs more.
- `Inter` is declared in the theme but not loaded by `base.html`. Confirm with
  design before relying on it; if it must load, account for the CSP and
  performance cost.

## Forms and security checklist

- Every POST form needs `{% csrf_token %}`.
- Photo forms need `enctype="multipart/form-data"`.
- Render `form.non_field_errors` and per-field errors, or use `{{ form.as_p }}`.
- Keep the `name` attributes produced by Django; do not rename form fields.
- Use `{% url %}` names, not hard-coded paths.
- Do not expose `listing.id`; use `listing.public_id`.
- Keep the `next` parameter on login links when a page is protected.
- Show `messages`; `base.html` already does.
- Do not add a second header, navigation, or logout form.

## Status and permission reference

| Situation | Result |
| --- | --- |
| Anonymous opens a protected page | 302 to `/accounts/login/?next=...` |
| Signed-in buyer opens a farmer-only page | 403 |
| Signed-in non-owner opens edit/delete | 404 |
| Anyone opens a non-public listing they do not own | 404 |
| Authenticated `GET` on the like endpoint | 405 |
| Anonymous request on the like endpoint | 302 to login |
| Missing CSRF token on a POST | 403 |
| Invalid listing/profile POST | 200 with form errors |
| Unverified email tries to log in | 302 to `account_email_verification_sent` |
| Staff without an authenticator opens any page | 302 to `mfa_activate_totp` |
| Request past the app-wide cap | 429 with `Retry-After` |
| Successful create/edit/delete/profile action | 302 with a success message |

403, 404, and 500 use the custom `403.html`, `404.html`, and `500.html`
templates, which extend `bare.html`.

## Test contract

Run:

```bash
python manage.py test --settings=config.settings_test
```

The suite covers `accounts`, `listings`, and `config`. These assertions encode
product behavior; do not weaken them to make a UI change pass:

- Browse and detail contain the listing title, description, `₱100.00` price
  format, meet-up location, and the seller's `profile.public_name`.
- Sold-out listings show `Sold out` and `status_note` on detail, saved, and
  dashboard pages.
- An owner viewing their own draft sees `Your listing is currently draft.`
- The like button shows `♥ Saved` after saving and `♡ Save` otherwise.
- The saved page shows `2 saves` when two users saved a listing.
- The create form shows `Add at least one photo.` on a missing photo.
- Detail pages render `image.image.url` for the cover.
- Signup contains `Account type`, `Buyer`, `Farmer`, and
  `Username (optional)`.
- Allauth pages contain `Sign In`, `Signup`, and `Password Reset`.
- The htmx like response uses `listings/_like_button.html` with `is_liked`.
- Browse exposes `page_obj` with 24 items on page one.
- `marketview lucena` returns `Market View, Lucena City, Quezon` first; the
  location endpoint redirects anonymous visitors to login and 429s past
  `LOCATION_SUGGEST_RATE`.
- Social signup start returns 404 when the provider has no credentials.
- The signup page links Google through `social_signup_start` for each role.
- Navigation shows "Sell produce" only for farmers; buyers see "Start selling"
  instead, and no role sees an "Orders" or "My listings" nav link. The buyer's
  purchase history is the profile's Orders tab; a farmer's own profile carries
  the Sales tab, and `/orders/sales/` stays reachable from the Sales button on
  `/listings/mine/`.

## Backend conventions

Only change Python when the task requires it. Follow the existing patterns.

- **Views:** function-based views with decorators (`@login_required`,
  `@require_POST`, `@require_http_methods`, `@farmer_required`). Keep URL names
  and view function names stable.
- **Queries:** use `select_related`, `prefetch_related`, and annotations to
  avoid N+1 queries. Browse, detail, and saved select-relate
  `farmer__profile` so seller avatars cost no extra query. Use
  `with_likes_total` for like counts; it is a correlated subquery, not a join.
  Use `with_is_liked` to annotate the signed-in user's save state on browse;
  the saved page hardcodes `is_liked=True` instead.
- **Transactions:** use `transaction.atomic` and `select_for_update` for
  limits, edits, and multi-row writes. Do not check a limit outside the lock.
  Never `select_related` a nullable foreign key on the locked queryset: the
  join is an outer join, and Postgres answers `FOR UPDATE cannot be applied to
  the nullable side of an outer join`. SQLite, which development and the test
  suite use, ignores `FOR UPDATE`, so the suite cannot catch it. Read the
  related rows lazily inside the lock instead (`chat/views.py`).
- **Validation:** put rules in forms and models; database constraints are the
  backstop. Do not bypass `full_clean` or the constraints from scripts.
- **Files:** delete replaced or removed files with `transaction.on_commit` and
  `robust=True`. Never delete a file before the database change commits.
- **Images:** re-encode uploads through Pillow; strip EXIF/GPS; enforce size
  and pixel limits before decoding.
- **Migrations:** one logical change per migration. Run
  `makemigrations --check --dry-run`. Use `config.settings_direct` for remote
  schema changes.
- **Settings:** read configuration from environment variables; fail fast on
  missing production values. Never commit secrets.
- **Admin:** custom user admin, read-only username history and likes, listing
  image inline, `likes_total` annotation on the listing changelist.

## Decision guide

### Decide on your own

- Markup, Tailwind classes, responsive layout, and accessibility.
- Extracting or reusing template partials.
- Empty states, loading states, and visual polish.
- Query optimizations that preserve behavior.
- Tests for existing behavior.
- Bug fixes that restore documented behavior.

### Ask the human first

- Changing pricing, roles, permissions, search semantics, listing limits, or
  status rules.
- Renaming URL names, context variables, form fields, or template paths.
- Adding a dependency, API, SPA, Celery, Channels, or Redis.
- Changing authentication, CSP, deployment, or security settings.
- Deleting data, models, or templates.
- Large refactors or design-system changes.
- Changing a test because the product behavior changed.

### Common task playbooks

**Visual-only change**

1. Read the current template and its view.
2. Edit the template and/or Tailwind classes.
3. Preserve URL names, context variables, form field names, and test strings.
4. Run the relevant tests.
5. Run `npm run build` and commit the rebuilt CSS.

**New page**

1. Add the URL name and view following existing permission patterns.
2. Add the template under `templates/`, extending `base.html`.
3. Add the context the template needs, with query optimization.
4. Add tests for anonymous, buyer, farmer, and owner behavior as applicable.
5. Document the route and context in this file.

**New data on an existing page**

1. Add it to the view context, not a template query.
2. Use `select_related`/`prefetch_related`/annotations.
3. Document the variable in this file.
4. Add or update a test.

**Form change**

1. Update the form, template, tests, and this file together.
2. Do not rename existing fields; they are the POST contract.
3. Keep CSRF and multipart settings.
4. Check validation messages and error rendering.

**New dependency**

1. Check whether Django or an existing package already covers it.
2. If not, pin it in `requirements.txt`, run `pip-audit`, and document why.
3. Do not add infrastructure packages to `requirements.txt` until code imports
   them.

**Auth change**

1. Preserve email verification, role selection, and optional Google login.
2. Test both email and Google flows.
3. Check the `social_signup_start` role/session behavior.
4. Do not weaken the provider-credentials check or the direct-login setting
   without documenting the tradeoff.

## Known traps

- `likes_total` exists only on querysets annotated by the browse, detail,
  saved, or farmer dashboard views.
- `is_liked` exists only on querysets from the browse view (annotated with
  `with_is_liked`) and the saved page (hardcoded `True`). Detail computes its
  own `is_liked` context variable. A `{% include %}` with `is_liked` must
  also pass `listing` explicitly — `{% include ... with %}` limits the
  context to the listed variables.
- `{% load listing_filters %}` provides `age_since`; the templatetags package
  must exist before templates using it are requested, otherwise Django
  raises `TemplateSyntaxError: 'listing_filters' is not a registered tag
  library`.
- `listing.cover_image` relies on the prefetched `images` cache. A listing
  fetched without `prefetch_related("images")` can query per card.
- `user.profile.avatar_url` is cached per profile instance. Clear the cache
  after replacing or clearing an avatar; `ProfileForm` already does this.
- `user.profile` is only safe for authenticated users. Check
  `user.is_authenticated` first.
- `DEBUG=True` does not add an auto-login user; protected pages redirect
  normally.
- A staff account created with `createsuperuser` has no authenticator, so it
  lands on the TOTP activation page before it can reach the marketplace or
  `/control-panel/`. Enroll once, or remove the `Authenticator` row through the
  shell rather than turning `STAFF_MFA_REQUIRED` off and leaving it off.
- The like endpoint throttles through Django's database cache, so a local
  database without `python manage.py createcachetable` answers every save
  with `OperationalError: no such table: django_cache` (HTTP 500) and the
  heart appears to do nothing. Run the setup step before testing save. The
  app-wide request cap uses the same cache but degrades to per-process
  counting instead, so pages still load and every request logs
  `request cap cache unavailable` at ERROR until the table exists.
- Tailwind v4 scans every tracked file, including Python docstrings and this
  document, so a utility class written in prose becomes a real rule in
  `output.css`. Describe the class instead of spelling it out, and do not
  commit the stray rule.
- The request cap trusts `X-Forwarded-For` only when `TRUST_X_FORWARDED_PROTO`
  is on. Turning that flag on without a proxy that appends the last hop lets a
  client choose its identity per request; confirm the proxy overwrites or
  appends the header first.
- The internal username is never rendered on public pages. Templates use
  `listing.farmer.profile.public_name`, which falls back to a neutral role
  label when no display name is set.
- Search runs an `icontains` per word across four columns. It is portable but
  cannot use a normal index; plan a trigram or full-text index before the
  listings table grows large. When the exact search returns nothing,
  `listings/search.py` scores the newest `FUZZY_CANDIDATE_LIMIT` public rows in
  Python to tolerate a typo ("tomatos" finds "Tomatoes"). Do not raise that
  limit instead of adding an index.
- The browse page refreshes results in place: `listings_view` renders
  `listings/_results.html` alone when the request carries
  `X-Listings-Fragment: 1`, and `static/js/browse-search.js` swaps that into
  `#listing-results` after a short debounce. Without JavaScript the form still
  submits normally. `listings/urls.py` also exposes `listing_suggestions`
  (`suggest/?q=`), which returns up to `SUGGESTION_LIMIT` JSON autofill entries:
  matching categories first (typing "mang" offers Mango and Mangosteen), then
  public listing titles. Matching uses `listings/search.py` (prefix, then
  substring, then `SequenceMatcher` at `FUZZY_RATIO`), so keep it in sync with
  the ORM search semantics (all words must match).
- `my_listings` select-relates `category`; browse, detail, and saved also
  select-relate `farmer__profile`.
- Replacing or clearing a profile photo deletes the previous file after the
  change commits. Deleting a profile or user removes the stored avatar too.
- `base.html` owns the navigation and logout form. "Sell produce" is only for
  signed-in farmers.
- Notification email is queued, not sent, from the chat path. A scheduler must
  run `python manage.py send_notification_emails`; without it the outbox grows
  with `pending` rows. The 10-minute coalescing window applies to email only.
- Notification email links use the `Site` row, not `request.build_absolute_uri`
  (the queue has no request). A wrong Site domain produces broken email links.
- The category tree is exactly two levels. `Category.parent` is `None` for a
  parent and `PROTECT` stops deleting one that still has children. Seeded IDs
  and slugs are frozen in `listings/category_data.py`; do not regenerate them,
  because category URLs are resolved by `public_id`.
- `static/css_output/output.css` is generated. Never hand-edit it; CI fails if
  it is stale.
- `templates/bare.html` is only for temporary pages. Marketplace pages extend
  `base.html`.
- Supabase's direct connection (port 5432) is IPv6-only, and the free tier has
  no IPv4 add-on. Use the session pooler string for `DIRECT_URL`.
- `Procfile` binds Daphne to `${DAPHNE_BIND:-127.0.0.1}`, not `0.0.0.0`. Set
  `DAPHNE_BIND=0.0.0.0` only on a platform whose router reaches the container
  from outside.
- Public Supabase buckets use permanent object URLs; private buckets use
  signed URLs. A wrong `SUPABASE_S3_REGION` causes `SignatureDoesNotMatch`.
- `SECURE_CSP` is enforced (not report-only); inline scripts need the
  `csp_nonce` template variable. Adding external images or scripts requires
  updating the policy first.
- The admin is the one exception: `config/admin_csp.AdminCSPMiddleware`
  replaces the policy for the admin path with one that allows `'unsafe-eval'`
  and inline styles, because Unfold's sidebar and command search need them.
  That path sits behind the staff sign-in and the mandatory second factor, and
  it keeps `report-uri`. Do not copy that policy to a public page.
- The admin path is configurable and should be restricted at the proxy.
- `Inter` is declared in the Tailwind theme but not loaded by `base.html`.
- `config/asgi.py` calls `get_asgi_application()` before importing
  `chat.routing`; importing routing (and therefore models) first crashes with
  `AppRegistryNotReady`.
- All ORM access in `chat/consumers.py` goes through `database_sync_to_async`.
  Consumer tests use `TransactionTestCase` because that helper runs in another
  thread.
- Chat lives in `scope["user"]`, never a client-supplied `sender_id`. The
  channel layer is in-memory unless `REDIS_URL` is set, so a multi-process
  deployment without Redis will not deliver messages across workers.
- `config/channels.py` probes a configured `REDIS_URL` and, in `DEBUG` only,
  falls back to the in-memory layer with a warning naming the host and port
  (never the password). Production keeps the Redis configuration even when the
  probe fails: silently splitting workers would drop messages.

## Git and CI

- Branch from the latest `origin/main` as `<area>/<topic>`, for example
  `frontend/listing-cards` or `fix/like-redirect`.
- Commit messages use an area prefix and an imperative summary:
  `ui:`, `listings:`, `accounts:`, `fix:`, `perf:`, `security:`, `docs:`,
  `ci:`, `chore:`.
- Explain *why* in the commit body, including tradeoffs.
- Never credit an AI tool in a commit. No `Co-Authored-By: <assistant>` or
  `Generated with …` trailer, no attribution footer, no assistant name in the
  author or committer fields. The commit is authored by the person who made
  the decision and the message reads as theirs, so the history stays free of
  tool attribution.
- Open a pull request against `main`; do not push directly to `main`.
- Keep pull requests focused. Update this file when the contract changes.
- Never commit or push screenshots, page snapshots, browser recordings, or
  other verification artifacts. They are not project files: keep them in the
  system temp folder, and delete any that end up in the working tree before
  staging.
- CI runs the test suite, checks for missing migrations, builds CSS and fails
  if the committed output is stale, runs `check --deploy`, collects static
  files, and audits `requirements.txt` with `pip-audit`.
- Dependabot and CodeQL are configured in `.github/`.

## Definition of done

- [ ] Tests pass with `config.settings_test`.
- [ ] New behavior has tests; existing product assertions still pass.
- [ ] `npm run build` run and `static/css_output/output.css` committed.
- [ ] `makemigrations --check --dry-run` passes.
- [ ] Permissions verified for anonymous, buyer, farmer, and owner.
- [ ] Responsive and keyboard-accessible.
- [ ] CSRF, multipart, and error rendering correct on every form.
- [ ] No secrets, database files, uploaded media, or `node_modules/` staged.
- [ ] No screenshots, snapshots, or verification artifacts staged.
- [ ] Contract changes documented in this file.
- [ ] Commit message explains the decision, not just the diff.

## Historical reference

The deleted `docs/frontend-instructions.md` is available in git history:

```bash
git show de85ead:docs/frontend-instructions.md
```

The marketplace templates are present in `templates/`. For earlier variants,
use `git log -- templates/` and `git show <commit>:<path>`.
