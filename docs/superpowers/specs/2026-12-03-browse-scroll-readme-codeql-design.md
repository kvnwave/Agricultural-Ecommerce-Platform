# Continuous browse, a README that reads like a person wrote it, and the URL check CodeQL flagged

Status: approved 2026-12-03.
Branch: `system/review-fixes`.
Scope: three issues, three commits.

## 1. Browse loads the next page as you reach the bottom

Browse stops paging and appends instead. Saved listings, category pages, the
farmer dashboard, and the profile panels keep `partials/pagination.html`; the
request named browse only.

**The view does not change.** `listings_view` still pages at
`LISTINGS_PER_PAGE = 24`, still resolves `page` the documented way (a
non-integer is page 1, an out-of-range number is the last page), and still
answers `X-Listings-Fragment: 1` with `listings/_results.html`. Nothing about
the query budget moves: one page is still the same five queries, because a
page is still one request.

**The markup.** `_results.html` wraps the cards in
`<ul data-listing-grid>` and replaces its `partials/pagination.html` include
with a new `listings/_next_page.html`:

- with a next page, a `[data-listing-sentinel]` block holding a real
  `<a href="?page=N+1">Load more listings</a>` and an empty
  `role="status"` line for announcements;
- on the last page, one muted line: "You've seen every listing."

The link is built with `{% querystring %}`, so it carries every current filter
and only moves `page`. It is a working link on its own: without JavaScript a
visitor pages exactly as before, and `?page=3` still renders page three alone,
which keeps deep links and the back button honest.

**The script.** `static/js/browse-scroll.js`, loaded from
`listings/listings.html` in `extra_body` and cache-busted by a new
`scroll_js_version` context value:

- one `IntersectionObserver` with a 600px bottom margin watching the current
  sentinel; no scroll listener and no polling;
- on intersect, fetch the link's `href` with `X-Listings-Fragment: 1`, then
  append the response's `ul[data-listing-grid]` children to the live grid and
  swap the sentinel for the response's own;
- one request in flight at a time; the anchor is checked with `isConnected`
  before anything is written, so a filter change or a back navigation cannot
  append a stale page;
- `htmx.process(grid)` after the append, because the new cards' save hearts and
  More menus are htmx controls that only work once htmx has seen them;
- a failure leaves the link in place and says so in the status line rather than
  swallowing the error.

Appending, not `innerHTML`, is the whole point: the page keeps its scroll
position, its focus, and the cards already on screen. The browser search script
that swaps `#listing-results` does the opposite on purpose — a new search is a
new list.

**Accessibility and the footer.** The sentinel is a real link, so a keyboard
visitor tabs to it and presses Enter; the status line reports "Loading…" and
then "48 listings shown". Auto-loading means the footer is only reached after
the last page, which is the accepted cost of the requested behaviour.

**Tests.** `test_browse_paginates_listings` keeps its page sizes and gains the
sentinel assertions: page one carries `?page=2` and the sentinel, page two
carries none and renders the end line, and the sentinel keeps `q` and the other
filters. No existing browse test asserts "Page 1 of N".

**Docs.** AGENTS.md's pagination rule, browse note, template inventory and
script table are updated in the same commit, and this spec's status moves to
accepted.

## 2. README gets the article's fifteen sections

The README is rewritten to the structure in the linked article — title and
introduction, table of contents, About, Features, Tech Stack, Architecture,
Project Structure, Getting Started, Configuration, Security, How to Contribute,
What's Next, License, Acknowledgements, Author — and kept shorter than today's
477 lines by moving the contract material back to AGENTS.md, where it already
lives.

It stays accurate rather than aspirational: the feature table gains reviews,
follows, saved searches, the reference price, the staff panels, reports and the
Filipino catalog; the route table gains the price, order, staff, review and
saved-search routes; the browse filter list gains `location`, `min_price` and
`max_price`; the suite is described as "about 990 tests" instead of 488; setup
gains the translation compile step.

Prose is plain and first-person where it helps ("two terminals, because the
CSS needs watching"), keeps the concrete reasons the existing README is good at
(why barangays need PSGC, why Mailjet, why the session pooler), and drops the
"frontend handoff" framing, which is years out of date.

There is no `LICENSE` file in the repository, so the License section says
exactly that instead of inventing a licence. Author credits `kvnwave`.

## 3. The CodeQL alert is a URL read as a string

`config/settings.py` decides whether the local read-only guard applies with

```python
REMOTE_DATABASE = "sqlite" not in DATABASE_URL and (
    "supabase.co" in DATABASE_URL or "supabase.com" in DATABASE_URL
)
```

which is `py/incomplete-url-substring-sanitization` alert #2. It cuts both
ways: a password containing `sqlite` silently disables the guard against a
remote database, and a host such as `supabase.com.example` enables it.

The fix parses the URL once, in `config/database.py`, beside the helpers that
already do this work:

```python
def is_supabase_database_url(url): ...
```

- empty or unparseable URL: not Supabase;
- SQLite scheme: not Supabase (this replaces the `"sqlite" not in` test);
- a Postgres scheme whose hostname is `supabase.co` or `supabase.com`, or ends
  with `.supabase.co` or `.supabase.com`: Supabase.

`config/settings.py` then reads `REMOTE_DATABASE = is_supabase_database_url(DATABASE_URL)`.
Hosts are compared after parsing, so a lookalike host, a password or a path
containing the vendor name no longer changes the answer.

Tests in `config/tests.py` cover the pooler host, a `db.<ref>.supabase.co`
host, `supabase.com.evil`, `supabase.com` in the password, SQLite, and an
empty URL; the existing local-guard tests stay as they are.

## Verification

- `.venv/bin/python manage.py test --settings=config.settings_test`
- `npm run build`, then `git diff --exit-code -- static/css_output/output.css`
- `makemigrations --check --dry-run`
- `.venv/bin/python scripts/compile_po.py …` for the two new browse strings
- browse in the browser: scroll to the bottom twice, watch cards append and the
  footer arrive, then reload `?page=2` and confirm it still shows one page.
