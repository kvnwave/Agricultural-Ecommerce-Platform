# Review headings, Google logo, allauth styling, Tagalog, auth footer — design

Status: awaiting approval. Date: 2026-12-03.

Five independent items. Each is one commit; the five together are one batch.

## Intent

1. **A lone role heading reads as a warning.** Every farmer's Reviews tab prints
   "As a seller" above their reviews even though they have only ever been
   rated as a seller. The split only earns a label when a person has reviews in
   both roles, which is what the two pills already show.
2. **The Google row is text only.** The real four-colour Google mark already
   exists as `partials/google_icon.html` and is used on the sign-in and sign-up
   buttons; the Settings "Google account" row and the Connected accounts dialog
   show the words alone.
3. **Some account pages are allauth's raw markup.** Login, signup and password
   reset were hand-built in the auth card, but the packaged pages never were:
   `account/email.html` (add / make primary / re-send / remove), the whole MFA
   flow every staff member is forced through, `password_change`,
   `reauthenticate`, the sessions list, and the social error pages.
4. **Tagalog covers part of the UI and reads flatly.** The catalog holds 96
   strings, all translated; about sixty templates contain no translate tag at
   all, so browse, listing detail, the cards, the profile pages and the listing
   form stay English. Wording quality is a second, separate problem: only a
   Filipino speaker can judge it.
5. **The language switch sits inside the sign-in card.** On the auth pages the
   button is in a strip inside the card, which makes it read as part of the
   form rather than as a page-level choice.

## Goals

- No role heading when a profile has reviews in one role only; both pills stay
  when it has two.
- The Google mark appears wherever the Google account is named: the Settings
  row and the Connected accounts dialog.
- Every allauth page the app reaches renders in marketplace markup, with
  forms that match the rest of the site.
- The pages people read daily are translatable and translated, and a Filipino
  speaker can fix the wording in a browser without git or gettext.
- The auth pages carry the language switch in a page footer below the card.

## Non-goals

- No new language, no second locale, no per-user language switching (that
  already exists).
- No staff-panel translation and no email-body translation in this batch.
- No change to authentication behaviour, MFA policy, or the routes themselves.
- No machine translation as the shipped wording.

## Constraints

- allauth owns the account flows; overriding its templates is the supported
  extension point, and `account/base_manage.html` / `base_entrance.html` are
  already overridden to extend the marketplace shell.
- Automated tests assert the current headings, so the review-heading change
  updates those tests rather than deleting them.
- Development machines have no gettext; the catalog is compiled with
  `scripts/compile_po.py`, and both `.po` and `.mo` are committed.
- `django-rosetta` 0.10.4 is the released version and is tested against Django
  6.0; 6.1 support is only in the unreleased 0.10.5. It must be verified here,
  not assumed.
- `SECURE_CSP` is enforced: no inline scripts or styles in new templates, and
  the Google mark stays an inline SVG.
- The CSS build is committed and CI-checked, so new Tailwind classes ship with
  their built file.

## Approaches

### 3. The packaged allauth pages

- **A. Override allauth's element templates.** Chosen. allauth 65 renders its
  packaged pages from `allauth/elements/*.html` — `field`, `form`, `button`,
  `panel`, `alert`, `badge`, `table`, headings and `p`. Overriding those with
  the marketplace's markup restyles the email form, the MFA flow, the password
  pages, the sessions list and the error pages in one small set of files, and
  any future allauth page inherits it.
- B. Hand-build every packaged page like login and signup. Full control, but
  twelve to fifteen templates to write and keep in step with allauth.
- C. Style only the email and password pages, leaving MFA in default markup.
  Rejected: staff cannot use the site without the MFA pages.

### 4. Tagalog

- **A. django-rosetta for review, plus wrapping the high-traffic pages.**
  Chosen. Rosetta is a Django app, no service account and no keys: a Filipino
  speaker opens `/control-panel/rosetta/`, edits the `fil` strings, saves, and
  the `.po` is written in the repo. I wrap the pages people read and seed a
  first-pass Filipino translation; the reviewer corrects the wording.
- B. A SaaS translation platform (Crowdin, Lokalise, Weblate). No such service
  is available through the provider index here, and each needs an account,
  keys and a sync pipeline for one language pair.
- C. DeepL prefill, no reviewer. DeepL does support Tagalog, but machine
  Filipino is exactly the flat wording being complained about.
- D. Wrap everything. Left for a later batch: staff panels and email bodies are
  read by two or three people.

## Design

### 1. Review section headings — `fix (reviews)`

`templates/accounts/_reviews_panel.html`: drop the single-section `<h2>`. The
role pills stay for the two-section case, and the empty state keeps naming the
role it belongs to (`No seller reviews yet.`).

Tests in `reviews/tests.py`: the single-section cases stop asserting
"As a seller"/"As a buyer" and assert the heading is absent; the two-section
cases keep asserting both pills, and the `As a buyer · 1` pill assertion stays.

### 2. Google logo — `feat (accounts)`

- `accounts/_profile_settings.html`: the Google row's heading becomes the mark
  plus "Google account", the mark sized to the row (`h-5 w-5 shrink-0`).
- `accounts/_security_google.html`: each connected row shows the Google mark
  when that account's provider is Google, before the brand name. The mark comes
  from the existing `partials/google_icon.html`; `.auth-google-icon` already
  sets a 20px box, so the partial needs no variant.
- A test asserts the mark's `<svg>` path data appears on the settings card when
  Google is connected, so removing the include is caught.

### 3. Packaged allauth pages — `feat (accounts)`

New overrides under `templates/allauth/elements/`: `form`, `field`, `button`,
`panel`, `alert`, `badge`, `table`, `h1`, `h2`, `p`. Each carries the
marketplace's Tailwind classes and honours the tags allauth passes where it
matters — a `danger,delete` button is red, a `secondary` one is outlined.

The pages then render inside the existing shells: `account/base_manage.html`
already extends `base.html` with `#main`, and `mfa/base_*` inherit it. Where an
element override is not enough — the TOTP QR and secret layout, the recovery
code list — a page override is added as well, decided in the preview.

Tests: the email page, the MFA index and the sessions list render with the
marketplace card class and no unstyled `<p>`/`<table>` default markup.

### 4. Tagalog — `feat (i18n)`

**Tooling.** `django-rosetta` added to `requirements.txt` and `INSTALLED_APPS`,
mounted under the configurable admin path (`/control-panel/rosetta/`) so it
sits behind the same staff gate, with `ROSETTA_LANGUAGES = [("fil", "Filipino")]`,
`ROSETTA_MAIN_LANGUAGE = "en"` and `ROSETTA_SHOW_AT_ADMIN_PANEL = True`.
Because gettext is absent, auto-compilation is off and the `.mo` is still built
with `scripts/compile_po.py`; the AGENTS translation section gains that step.

**Coverage.** Wrap the visible copy with `{% translate %}` / `{% blocktranslate %}`
on the surfaces a buyer or farmer reads day to day:

- Browse: `listings/listings.html`, `_listing_card.html`, `_results.html`,
  `partials/pagination.html`, `_card_menu.html`
- Detail: `listings/listing_detail.html`, `_like_button.html`
- Profile set: `accounts.html`, `public_profile.html`, `_profile_header.html`,
  `_profile_tabs.html`, `_profile_listings.html`, `_about_panel.html`,
  `_reviews_panel.html`, `_orders_panel.html`, `_sales_panel.html`,
  `_profile_settings.html`
- Chat: `chat/inbox.html`, `chat/thread.html`, `chat/_offer_panel.html`
- Notifications: `notifications/notifications.html`
- The form labels those pages render: `listings/forms.py` field labels and
  help text, and `accounts/forms.py` for `ProfileForm`

**Wording.** A first-pass Filipino translation for every new string, written to
read like a market conversation rather than a literal gloss. It is a draft: the
reviewer's pass in rosetta is what makes it native, and the catalog records
that.

**Left for later.** `staffpanel/*`, the email bodies, and the privacy notice
are untouched.

### 5. Auth footer — `fix (accounts)`

`templates/account/base_auth.html`: the language switch leaves the
`border-t` strip inside `.auth-card` and becomes a page footer below the card.
`assets/css/input.css` gains `.auth-page-footer`, and `.auth-page` becomes a
column that keeps the card centred in the free space while the footer sits at
the bottom of the viewport; the built `output.css` ships with it.

## Calls I made

- Rosetta, not a SaaS platform: no localization service is available through
  the provider index, and a single language pair does not need a pipeline.
- Element overrides rather than hand-built pages, so the whole packaged set —
  including pages added by an allauth upgrade — inherits the look.
- Page-level overrides only where elements cannot carry the layout (QR, recovery
  codes), decided by looking at the rendered page.
- Form labels are translated in Python, because a translated template around
  English field labels reads half-finished.
- The Tagalog seed is a draft by design; the reviewer finishes it.

## Verification

- `python manage.py test --settings=config.settings_test`
- `npm run build`, then `git diff --exit-code -- static/css_output/output.css`
- `python manage.py makemigrations --check --dry-run`
- `python scripts/compile_po.py locale/fil/.../django.po locale/fil/.../django.mo`
- Live preview: a profile's Reviews tab with one role, Settings' Google row,
  the Connected accounts dialog, the MFA index and email page, the sign-in page
  footer, and browse switched to Filipino.
- Rosetta loads on this Django version and a saved string reaches the page.

## What is left to the builder

- Picking the page-level overrides after seeing the packaged pages rendered.
- Deciding, string by string, where Filipino keeps the English loanword because
  that is what a market seller actually says ("stock", "order", "delivery").
- If rosetta 0.10.4 does not run on Django 6.1, report it and keep the catalog
  hand-edited rather than pinning an unreleased package.
