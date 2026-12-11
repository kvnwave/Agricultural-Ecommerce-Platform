# Detail note, category photos, farmer sales — design

Status: accepted. Date: 2026-12-03.

Three independent, small changes. Each is one commit; the three together are
one batch.

## Intent

1. **The buyer note is invisible as a note.** The farmer's message to buyers
   (`Listing.meetup_notes`, labelled "Notes for the buyer" in
   `listings/forms.py`) is rendered on the detail page twice, unlabelled, at
   10px grey: once under the location beside the title and once inside the
   Pickup row. A buyer cannot tell it apart from address or delivery detail.
2. **The category index is letters, not produce.** Every parent row draws a
   monogram tile — the first letter of the name in a dark rounded square. A
   buyer scanning for "Eggs" or "Fish" reads letters instead of food.
3. **A farmer's deals are a page away.** `/accounts/` shows purchases
   (`Order.objects.filter(buyer=user)`) and hides that tab from a farmer
   without purchase history. A farmer's sales live only on `/orders/sales/`,
   reachable from the Sales button on `/listings/mine/`, so the profile they
   land on says nothing about what they have sold.

## Goals

- The detail page states the farmer's note once, under its own label, at a
  readable size.
- Each parent category row on `/categories/` carries a real photograph of that
  kind of produce, held in the configured media storage (Supabase Storage in
  production, `media/` locally). Subcategory links carry a plain dot marker.
- A farmer's own profile has a **Sales** tab beside **Orders**, showing the
  same income, counts and accepted-offer history as `/orders/sales/`.

## Non-goals

- No taxonomy edit, and no photograph per subcategory (~200 rows).
- No new bucket: icons share the configured bucket under a `categories/`
  prefix.
- No change to the public shopfront `/farmers/<username>/`: it still shows
  listings, about and reviews, and still never shows orders or sales.
- No change to the `farmer_sales` URL, view contract or `orders/sales.html`, so
  the dashboard button and the existing tests keep working.
- No product-behavior change: roles, permissions, pricing, listing rules and
  status transitions are untouched.

## Constraints

- URL names, context variable names, form field names, template paths and
  strings the tests assert stay as they are.
- `_profile_tabs.html` is shared by both profile pages and driven by `?tab=`;
  `PROFILE_TABS` and `PUBLIC_PROFILE_TABS` in `accounts/views.py` are the
  allow-lists, and the public list must not gain a tab.
- The category taxonomy is frozen in `listings/category_data.py` behind data
  migrations. Photo mapping therefore lives in presentation, keyed by `slug`.
- Uploads do not live in the repository. `STORAGES["default"]` writes to
  `media/` locally and to Supabase Storage when `SUPABASE_S3_*` is configured,
  so an image field is the only way a photograph is served from Supabase.
  `config.images.make_thumbnail` is the existing derivative helper, and
  `SECURE_CSP` already admits the Supabase host to `img-src` when it is set.
  WhiteNoise still collects `static/`, and the CSS build is committed and
  CI-checked.
- `tests` assert current headings and markup; the changes must keep the suite
  green and add assertions for the new behavior.

## Approaches

### 1. The buyer note

- **A. One labelled block, both stray mentions removed.** Chosen.
- B. Label the note where it already sits in the Pickup row and drop the
  header duplicate — smaller diff, but the note stays 10px grey inside a
  delivery method and is easy to skim past.
- C. Keep the markup and add only an accessible label — no visible
  distinction, which is the thing being asked for.

A wins because the note is the farmer speaking to the buyer, not a property of
the pickup place, so it earns its own row.

Design: one panel after the stock row, before Description —
`rounded-xl border border-mist bg-paper px-3 py-2`, a label
`text-[11px] font-semibold uppercase tracking-wide text-mute` reading
"Note from the farmer", and the body `text-sm leading-relaxed text-ink/80`
with `linebreaks`. Empty renders nothing. The note is removed from the header
location block and from the Pickup row; the Pickup row keeps its location and
its "contact the farmer" fallback.

### 2. Category photographs

- **A. One `Category.icon` image field, written through the configured storage,
  so production serves it from Supabase.** Chosen.
- B. Photographs committed under `static/img/categories/` — what I proposed
  first. Ruled out by the decision that photos are hosted on Supabase:
  `static/` is collected by WhiteNoise from the repository, so a file there
  never reaches the bucket.
- C. A slug→URL map in code pointing at bucket URLs. No images in local
  development, no validation, no way for staff to replace a wrong photo, and
  the map breaks when the bucket or domain changes.
- D. An illustrated SVG set or emoji — rejected in favour of real photographs.

Design:

- **Storage.** `Category.icon = models.ImageField(upload_to=…, blank=True)`,
  served by `STORAGES["default"]`: `media/` locally, Supabase Storage when
  `SUPABASE_S3_*` is set. Objects land under `categories/<slug>/<uuid>.<ext>`
  in the same bucket as listing photos, which `SECURE_CSP` already admits to
  `img-src`. This is the reversal of my earlier call: hosting the photographs
  on Supabase makes them media, and the media backend is the only route to the
  bucket.
- **Seeding.** A management command, `fetch_category_photos`, fetches each
  parent's lead Wikipedia image through the existing
  `listings/demo_photos.subject_photo` (Commons, free licences only), crops it
  square to 256×256 with Pillow, and assigns it to the row through the storage
  backend, so a production run writes to Supabase. It skips a category that
  already has an icon unless `--overwrite` is passed, and reports the slugs it
  could not fetch. Nothing is fetched at page load.
- **Credits.** `listings/data/category_photo_credits.json`, keyed by slug, with
  author, licence, Commons file page — the convention already used by
  `demo_photo_credits.json` — and the stored object name. The command rewrites
  the entries it seeds.
- **Restoring a database that lacks the rows.** The photograph name lives in
  the database, so a deployment pointed at its own database shows the monogram
  even when the objects are already in the bucket — which is what happened on
  Render. `restore_category_photos` reads the recorded object name from the
  credits file, checks that storage holds it, and fills an empty `icon`;
  `--dry-run` reports first. It downloads nothing and skips a category that
  already has a photograph. This is the command a new deployment runs after
  `migrate`, instead of fetching 19 images from Commons a second time.
- **Template.** A parent row renders `category.icon.url` when the field is set
  and falls back to the current monogram when it is not, so a category added
  before its photo exists still reads. The tile is
  `<img width="48" height="48" loading="lazy" alt="">` with
  `h-12 w-12 rounded-2xl bg-mist object-cover`, on both parent shapes: the
  `<summary>` of a parent with children and the anchor of a parent without.
  No template tag and no view change.
- **Admin.** `icon` joins `CategoryAdmin`'s fields, so staff can replace a
  photograph that does not read at 48px.
- **Subcategories.** A subcategory carries its own photograph too: the index's
  child link draws a 24px round tile, and the category page's strip draws the
  92px tile it already had. A child without a photograph keeps the 4px
  `bg-mute` dot before the label, so the row still reads; the "All <parent>"
  link keeps no marker. The article for a child is found from its name (the
  Filipino gloss in brackets dropped) and accepted only when the title starts
  with that name, which is why an odd name keeps the dot instead of a wrong
  picture.

### 3. Farmer sales on the profile

- **A. A Sales tab on the owner profile, beside Orders, fed by a shared sales
  context.** Chosen.
- B. One Orders tab merging purchases and sales — money in and money out in
  one list reads wrong.
- C. A sales section under the Listings tab — pushes the farmer's own produce
  below the fold.

Design:

- `orders/views.py` gains `sales_context(user, page_number=None)`, the seller
  twin of `purchases_context`, returning `sales_page_obj`, `sales`, `income`,
  the three counts and `has_sales`. `sales()` renders from it, so the page and
  the tab cannot drift.
- `accounts/views.py`: `PROFILE_TABS` gains `"sales"`. `profile_view` adds the
  sales context when the account is a farmer, and a buyer requesting
  `?tab=sales` falls back to listings, mirroring the existing orders rule.
  `PUBLIC_PROFILE_TABS` is unchanged.
- `accounts/_profile_tabs.html`: for the owner who is a farmer, a Sales tab
  sits between Reviews and Orders. Tab order: Listings, About, Reviews, Sales,
  Orders, Settings — Orders still appears only with purchase history, or for a
  buyer.
- New `accounts/_sales_panel.html`, shaped like `_orders_panel.html` but
  counting income rather than spending and naming the buyer rather than the
  farmer. Pagination reuses `?page=`, as the orders panel already does.
- `AGENTS.md`'s line "Orders is a buyer's tab: a farmer has the sales page
  instead" is updated in the same change, and this spec's status is set to
  accepted.

## Calls I made (check these while reading)

- Photographs live on `Category` after all. My first call kept them in
  presentation, which only works for repository assets; hosting them on
  Supabase means the field has to be media, with its migration and admin
  field.
- The monogram remains as the fallback for a missing photo, even though no
  parent should ship without one.
- Photo credits are still committed as JSON, following the existing
  demo-photo convention rather than two more model fields. The command keeps
  the file in step; replacing a photograph by hand means editing it too.
- The standalone `/orders/sales/` page stays exactly as it is; the profile tab
  is additive.
- The Sales tab reuses `?page=` like the orders panel, so the query-string
  contract does not grow a second paginator parameter.

## Working rules for the batch

- Three commits, one per item, in the repository's existing style:
  `fix (listings): …`, `feat (categories): …`, `feat (accounts): …`. No
  co-author or attribution trailer.
- The design doc itself is committed separately as a `docs (specs): …` commit.
- Each UI change is shown in the live preview, and one snapshot PNG per change
  is produced for review, left untracked, and deleted once confirmed.

## Verification

- `python manage.py test --settings=config.settings_test`
- `npm run build`, then `git diff --exit-code -- static/css_output/output.css`
- `python manage.py makemigrations --check --dry-run`; the new
  `Category.icon` migration ships in the categories commit.
- `python manage.py fetch_category_photos` against local `media/`, then the
  preview: `/listings/<id>/`, `/categories/` and `/accounts/?tab=sales`.
- The same command run against a Supabase-configured environment is what
  populates the bucket; it is not part of the deploy.
- `python manage.py restore_category_photos --dry-run` against the deployment's
  database, then without `--dry-run`, restores rows left empty when the fetch
  ran only against a local database.

## What is left to the builder

- Choosing the Commons article per parent (Vegetables, Fruits, Root Crops and
  Tubers, Grains and Cereals, Legumes and Beans, Nuts and Seeds, Herbs and
  Spices, Mushrooms, Meat, Poultry, Eggs, Fish, Shellfish and Crustaceans,
  Dried and Processed Seafood, Animal Feed, Seeds and Planting Material, Farm
  Inputs, Processed Farm Products, Honey and Bee Products), and re-shooting any
  lead image that does not read at 48px.
- Exact dot size and row spacing at 375px, and the dot's alignment against a
  wrapped subcategory label.
- Test additions: the note renders once under its label; a parent row carries
  its photograph; a farmer sees the Sales tab with their income; a buyer does
  not; a buyer's `?tab=sales` falls back to listings.
