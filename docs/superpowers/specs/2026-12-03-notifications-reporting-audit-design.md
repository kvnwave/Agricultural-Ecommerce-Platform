# SRS 5–7 — Notifications, reporting, and audit design

Branch: `system/notifications-reporting-audit`.

This record follows the SRS's own section numbers (5, 6, 7) and the decisions
taken before the work started. Each section lists what the product must do and
the rules the implementation holds to.

## Decisions taken before the build

| Question | Decision |
| --- | --- |
| How fast the current market price appears | 10 seconds under normal load |
| "500 users … response time beyond 3 seconds" | Read as "within 3 seconds per action" |
| Search and filter speed | No fixed number in the SRS; state what is achievable in the commit description |
| Buyer notice for a saved search | Build the whole saved-search feature |
| Per-admin commodity report | Build it |
| Crossed-out clause in the admin action log | Ignored |
| Where the price source and timestamp appear | Only the screens that show the reference price |
| Audit log retention | Kept forever |
| SRS numbering | The SRS's own numbers: 5, 6, 7 |
| Farmer price-change notice recipients | Farmers with an active, paid listing in that commodity and unit |
| Price-change comparison | The previous trading day's median |
| Failed sign-ins before lockout | 5 |
| Lockout duration | 15 minutes |
| Unlocking a locked account | Times out, password reset, or staff unlock |
| Filipino support | All pages, emails, and staff headings |
| Commit order and checks | Commits 1–19 in order, full checks after each |
| Publishing | Nothing is pushed |

## SRS 5 — Notifications

### A moved market price reaches the farmers selling it

After the daily snapshot, `notify_price_changes` compares each commodity/unit
row with the immediately preceding trading day. A missing previous day sends
nothing rather than comparing against an older row. A moved median creates one
notification for
each farmer with an active, paid listing in that commodity and unit:

- the title names the commodity;
- the body shows the old and new median, the unit, and the direction;
- the link opens the price history filtered to that trading day;
- the same day is never announced twice to the same farmer, including when the
  command is re-run or a missed day is backfilled;
- free-only and inactive farmers get nothing;
- email respects the profile toggle, and the queued delivery uses a
  per-farmer, per-commodity, per-day dedupe key.

An unchanged median, a first day with nothing to compare, or a missing
previous trading day writes nothing.
The command supports `--date` and `--dry-run` and runs after
`snapshot_reference_prices` for the same day.

### A saved search tells the buyer when a listing matches

A signed-in visitor can save the browse filters they are looking at, or build
the same filter set on `/listings/saved-searches/`. A saved search stores
words, category, condition, free/paid, location and a price range; at least
one criterion is required, so an empty save cannot notify on everything.

When a listing becomes live (created active, edited to active, or restored),
each saved search that matches it produces one in-app notice and one queued
email for its owner. The listing's own farmer is skipped, as is an inactive
account, and a match is never repeated for the same search and listing; a
partial unique constraint makes that hold under concurrent requests. The page
is paginated 24 rows at a time, and one account may keep at most 50 searches,
so a publish cannot scan an unbounded list. The
criteria are evaluated with the same database rules browse uses, so the alert
and the search page agree. Saved searches are listed, created and removed on
their own page; the profile toggle still governs the email.

## SRS 6 — Reporting and audit

### A farmer's own price report

The farmer dashboard and every listing page already put the reference price
beside the asking price and link to that commodity's history. That is the
per-farmer report the SRS asks for, so no separate export is added; the work
here adds the price's source and timestamp to the same panels (commit 9).

### Staff reporting

The SRS asks for price reporting per farmer and per admin, over a date range.
The per-admin commodity report is built here (commit 7): `/staff/reports/per-admin/`
takes an inclusive date range and an optional staff member, then shows a
summary of the price entries each admin raised and settled (with the
commodities involved) and a newest-first detail table. An entry is a
`PriceFlag`, which snapshots the commodity, asking price and unit; no second
table of entries is introduced. The monitor already names the farmer on every
price row, which is the per-farmer view.

### Audit log

Staff actions are recorded in an append-only log: who acted, on what, when,
and a short detail line. Entries are never edited or deleted, and the log is
kept forever. Only staff actions are in scope; ordinary buyer and farmer
activity is not copied into it. The crossed-out clause in the SRS is ignored.

**Retention: forever.** There is no purge command, no TTL and no scheduled
deletion. The model refuses `save()` on an existing row, `delete()`, queryset
deletes, queryset updates and bulk updates, and the Django admin is read-only.
The migration that moves the log into `auditlog` copies the old rows before
dropping the old table. Keeping the log is a
product rule, not a job that has to be scheduled.

## SRS 7 — Performance, security, and language

### Sign-in lockout

Five failed sign-ins lock the account for 15 minutes. The counters live on
`Profile` (`failed_login_count`, `locked_until`), and every sign-in entry point
refuses a locked account before checking the password: the allauth form, the
Django admin form and social login. The admin form also counts failures, so
`/control-panel/login/` cannot bypass the limit. Every failure gets the same
message, whether the address exists, is locked, or the password is wrong. The
lock ends three ways, as the SRS asks: it times out, the person completes a
password reset (the reset form clears it), or staff press Unlock sign-in on
the staff users page, which is recorded in the audit log. A successful sign-in
clears the count. An expired lock resets its counter so one new failure starts
a fresh window, and the profile row is locked while the counter changes. An
unknown address is not counted.

### Performance

The current market price must appear within 10 seconds under normal load, and
every marketplace action within 3 seconds for the 500-user target. Search and
filter speed has no separate fixed number: the committed behaviour is a flat
query budget with the report indexes, measured on a 300-listing catalogue at
about 70 ms for a filtered browse (5 queries), 28 ms for a listing detail with
its reference panel (4 queries) and 29 ms for price history (4 queries).
`PerformanceBudgetTests` asserts both the wall-clock bounds and the query
counts, so a change that makes a page scale with the catalogue fails the
suite. These are single-request measurements, not a 500-user load test.

### Language

English is the source language; Filipino is a full translation target.
`LANGUAGES` lists both, `LocaleMiddleware` reads the session/cookie, and the
`/i18n/setlang/` POST sets it, also saving `Profile.language` for a signed-in
visitor so the choice follows them and queued email can be rendered in it. Both
shells show a button for the other language. The catalog is
`locale/fil/LC_MESSAGES/django.po`, compiled by the dependency-free
`scripts/compile_po.py` (the machines have no gettext); both files are
committed. Commit 10 carries the switcher and the shared navigation; commit 11
extends the catalog to the page copy, emails and staff headings. English copy
stays in the templates inside `{% translate %}`. The queued email is rendered
inside `translation.override(recipient.profile.language)`, so a visitor who chose
Filipino gets a Filipino email; an account with no choice gets English.

### Price source and timestamp

Every screen that shows the reference price also shows where it came from and
which trading day it describes: the listing detail panel and the reusable
reference panel show the sample size, the trading date and "from the
marketplace"; the history page names the source in its introduction and dates
every row; the staff price page names each external source and its date. No
screen that does not show a reference price gains a source line.

## Transport security

TLS 1.2+ ends at the proxy; Django trusts `X-Forwarded-Proto` through
`SECURE_PROXY_SSL_HEADER`, redirects plain HTTP, and marks the session and
CSRF cookies secure with HSTS. Postgres uses `sslmode=require`. The app never
terminates TLS itself, so `test_the_proxy_header_is_trusted_for_https` is the
pin the SRS's TLS clause can have here.

## One farmer's activity report

`/staff/users/<id>/report/` snapshots a farmer's listings and deals for the
chosen range when Generate is pressed: counts, gross, deal states, reviews,
open price flags and open reports. The row is append-only, so a later price
edit or deal cannot restate it; save, delete, queryset update and bulk update
are refused, and a backwards range is swapped. The link
sits on farmer rows only; a buyer target is 403 and generating is audited.

## The audit app

The entry lives in its own `auditlog` app so every module depends on it
without depending on the staff panel: `AuditEntry` snapshots the actor's label
and the subject's label, names the action, the source panel and the target
user/listing, and `auditlog.record.record` is the one writer. `staffpanel.audit`
maps each action to its source panel and keeps the old call sites unchanged.
Save, delete, a bulk delete, a queryset update and a bulk update are refused,
the admin is read-only, and the page stays at `/staff/audit/`. The migration
from `staffpanel` copies existing rows before deleting the old table.

## Saved searches: kept by decision

SRS 5's saved-search notice was struck in the plan (no model, no page). The
product decision was to keep the feature, so the branch ships `SavedSearch`,
`/listings/saved-searches/`, `notify_saved_search_matches` and its email. A
reviewer should read the struck clause as superseded, not as missing work: the
matching rule compares a saved search's category, unit and price range with a
new listing, one notification per (saved search, listing), and skips the
owner's own listings.

## Per-admin report: kept by decision, retention permanent

SRS 6's per-admin commodity report was struck in the plan. The product
decision was to keep it, so `/staff/reports/per-admin/` ships with a summary
and per-admin detail rows over a 30-day default range. A reviewer reads the
struck clause as superseded.

Audit retention is permanent, not one year: "1 year" is a minimum, so the
audit log is never pruned. There is no sweep command and no deletion path;
deleting an account sets the actor link to null and keeps `actor_label`, so
the trail survives the account it names. The account-deletion tests already
pin that anonymization.

## Availability and data accuracy

99% uptime and a four-hour restore are operating terms for the host and the
database, not code in this repository. What the code guarantees is that a deal
and its price rows are written in one transaction, so a crash cannot record
half an order, and that a snapshot day is written once. "Older than 24 hours"
is read as "not today's trading day": the Outdated chip compares
`trading_date` with the local date, so no timer is involved, and the existing
tests pin it. The daily jobs (snapshot, notify, email drain) are the recovery
checklist after an outage.

## Scalability and low-bandwidth operation

Views hold no per-process state: sessions, cache and the outbox are rows or
the database cache, Redis only when `REDIS_URL` is set, and production uses
the pooler. A new commodity or a new published-price source is a row, not a
schema change (`Category`, `ExternalPrice.source`), which the external-price
import test already proves. Pages are server-rendered and htmx is optional,
cards load a 400 px thumbnail lazily, and there is no SPA, client router or
web font, so the site stays usable on a slow connection.

## Performance budget

The 10-second bound governs the reference price, and "beyond 3 seconds" is
read as "within 3 seconds per action" (Q2), not as a 500-user deadline.
Search and filter speed keeps the query budget below (Q3). `QueryBudgetTests`
seeds 300 listings and states the constants once: the lookup fragment costs
`REFERENCE_LOOKUP_QUERIES = 2` queries, a listing detail
`LISTING_DETAIL_QUERIES = 4`, and a browse page `BROWSE_PAGE_QUERIES = 4`.
The development machine measured roughly 70 ms for browse, 28 ms for a detail
and 29 ms for history at that size; those are a baseline, not a 500-user load
test. The wall-clock bound is checked on deployment.
