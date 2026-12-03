# Page Width and Photo Gallery Design — page container, profile panels, listing photos

**Status:** approved 2026-12-03.
**Date:** 2026-12-03
**Source:** owner request, three interface issues raised as one batch.

## Intent

Close three interface defects in one pass:

1. On a phone the marketplace pages are wider than the screen and cut off on
   the right, so the layout reads as leaning right.
2. On a desktop the profile page's container changes width from tab to tab.
3. A listing with several photos offers no way to move between them without
   leaving the page.

Nothing here changes a marketplace rule. URL names, context variables, form
fields, template paths and the strings the tests assert stay as they are.

## Findings

Both layout defects are one defect, measured on a running server:

- `base.html` makes `<body>` a column flex container
  (`flex min-h-dvh flex-col`) so a short page keeps the footer at the bottom.
  Every page renders `<main class="mx-auto max-w-…">` as a direct flex child,
  and `margin-inline: auto` is what stops a flex item from stretching: the
  item sizes to **fit-content** instead of the frame's width.
- At a 1440 px viewport, the profile `<main>` is 992 px wide on the Listings
  tab and 560 px on the About tab, because each panel's content decides the
  width. That is issue 2.
- At a 390 px viewport, the profile `<main>` is 429 px wide inside a 390 px
  frame, the document's `scrollWidth` is 439, and everything is clipped on the
  right. That is issue 1.
- `listings/categories.html` already carries `w-full` on its `<main>` for
  exactly this reason.

## Goals

1. Every page container is the width of its frame, at every viewport.
2. Every profile section shares one container width, so switching tabs does
   not resize the page.
3. A listing with more than one photo can be browsed photo by photo without a
   reload or a new tab.

## Non-goals

- No gallery on listing cards, browse, saved, or the profile grids. They keep
  the single cover photo.
- No lightbox or full-screen viewer. The photo's own file still opens in a new
  tab through a link.
- No change to photo storage, thumbnails, `position` ordering, or the 5-photo
  cap. The gallery keeps serving the full stored image, as the detail page
  does today (`NEEDS_ATTENTION.txt` records why there is no display copy).
- No change to the auth shells: `account/base_auth.html` and `bare.html` do
  not use the marketplace `body`, and their `.auth-page` width is unlayered
  CSS that a base-layer rule cannot override.
- The phone's 10 px `body` inset stays. It is a long-standing frame, it is
  symmetric, and the fix does not depend on it.

## Approaches considered

### The page container

1. **One base-layer rule (chosen).** `main { width: 100% }` inside the
   existing `@layer base` block. Percentages still resolve against the frame,
   so `mx-auto` keeps centring a capped page and `max-w-*` keeps its cap. One
   rule covers all 34 page containers and every page written later; the same
   bug cannot come back with a new template.
2. **`w-full` on all 34 `<main>` tags.** Follows the precedent already set by
   `categories.html` and is explicit per page, but it is a 34-file diff for one
   defect and the next new page reintroduces the bug.
3. **Drop `mx-auto`.** Removes the centring that keeps a capped page in the
   middle of a wide window, so every page would need a wrapper instead.

### Photos

1. **A scroll-snap strip (chosen).** All photos sit in one horizontal track,
   one per frame, with arrows, a counter and the thumbnail index. Native swipe
   on touch, native arrow keys once the track has focus, anchors for the
   thumbnails, so the strip works without JavaScript and a small script only
   adds the arrows, the counter and the active thumbnail.
2. **Swap the hero in place.** One image whose `src` the arrows change. The
   smallest script, but no swipe on a phone, which is where the request
   matters most.
3. **A full-screen lightbox.** A dialog with swipe and arrow keys, the page
   keeping a static cover. Replaces today's full-size link, more code, and most
   of it duplicates option 1.

## Decisions taken with the owner

| Decision | Choice |
|---|---|
| Page width | One base-layer rule, not 34 template edits |
| Photo browsing | Scroll-snap strip with arrows, counter and thumbnails |

## Design

### 1. Page container — `assets/css/input.css`

Inside the existing `@layer base` block:

```css
/* A page's `<main>` is a flex item of the column `body` that holds the footer
   at the bottom. `margin-inline: auto` turns off the item's stretch, so
   without an explicit width it sizes to its content: the profile page changed
   width per tab, and on a phone the container outgrew the frame. */
main {
  width: 100%;
}
```

`categories.html` keeps its `w-full`; it now says the same thing twice, which
is harmless and not worth a churn commit.

### 2. Profile sections — no template change

Every panel is a block child of `<main>`, so with the container pinned they all
render at one width. `Listings`, `About`, `Reviews`, `Sales`, `Orders` and
`Settings` measure the same at every viewport.

### 3. Photo strip — `listings/listing_detail.html`, `listing-gallery.js`

**Markup.** The photo section keeps its `aria-label`. The single cover image
becomes a track:

- `data-gallery-track`, `flex snap-x snap-mandatory overflow-x-auto
  scroll-smooth rounded-xl border border-mist`, `tabindex="0"` so the arrow
  keys scroll it natively.
- one `<figure id="photo-{{ forloop.counter }}">` per photo, `w-full shrink-0
  snap-center`, holding the full stored image at `aspect-[4/3] object-cover`
  with its `alt_text`.
- no photos: the existing "No photo yet" placeholder, unchanged.

**Below the track, only when there is more than one photo:**

- a line holding the counter `1 / N` (`aria-live="polite"`) and a
  **View full size** link that opens the current photo's file in a new tab;
- the thumbnail row, now listing **every** photo (today it starts at the
  second, because the cover sat above it), each a `<a href="#photo-N">` whose
  sr-only text reads "Show photo N". The anchor scrolls the track on its own,
  so the index works without JavaScript; the current one is ringed.
- overlay **Previous photo** / **Next photo** buttons. They carry `hidden` in
  the markup and the script reveals them, because without JavaScript a static
  pair of arrows would lie about where they lead.

**`static/js/listing-gallery.js`** (deferred, CSP-safe static file like
`card-menu.js`), one component per page:

- exits unless a track has at least two slides;
- reveals the arrows and disables previous at the first photo and next at the
  last;
- on scroll (throttled with `requestAnimationFrame`) computes
  `round(scrollLeft / clientWidth)`, writes the counter, moves the ring and
  `aria-current` to that thumbnail, and points the full-size link at that
  photo;
- arrow buttons scroll by one frame; a thumbnail click jumps to its slide and
  keeps the anchor as its no-JS behaviour;
- no state of its own beyond the scroll position, so a resize only needs the
  next scroll event to re-sync.

**CSS.** `.gallery-track` keeps a thin scrollbar (`scrollbar-width: thin`)
rather than hiding it: with JavaScript the arrows, counter and thumbnails are
the affordance, and without it the scrollbar is the only honest one left.

**Translations.** New copy is wrapped in `{% translate %}` and added to
`locale/fil/LC_MESSAGES/django.po`, then compiled with
`scripts/compile_po.py`; both files are committed. The counter is numeric and
carries no words.

## Work order

One docs commit, then one commit per issue. Two of the three reported issues
share a cause, so they share the commit that fixes it; splitting them would
leave the first commit half-fixed.

0. `docs (specs): record the design for the page width and photo strip`
1. `fix (ui): size the page container to its frame` — the phone's right-hand
   cut-off and the profile width per section, with the rebuilt stylesheet.
2. `feat (listings): browse a listing's photos in one strip`

## Verification

- `python manage.py test --settings=config.settings_test`
- `python manage.py makemigrations --check --dry-run`
- `npm run build`, then `git diff --exit-code -- static/css_output/output.css`
- Live preview at 127.0.0.1:8000, one browser tab per commit on the page it
  changes — the profile at phone width, the profile at desktop width, a
  multi-photo listing — closed once approved. A multi-photo listing is needed
  for the third tab, since the seeded listings carry one photo each.

## Open items and calls made by the builder

- **Two issues, one commit.** The mobile cut-off and the per-section width are
  the same `margin-inline: auto` on a flex item, so the batch carries two fix
  commits for three issues.
- **The thumbnails stop opening the raw file.** Their job becomes "show me
  that photo", which is the request; the raw file moves to the **View full
  size** link beside the counter, kept in step with the visible photo by the
  script (without JavaScript it points at the cover).
- **The strip is per listing, not per card.** Cards keep the cover thumbnail,
  so browse and saved are untouched.
- **No autoplay, no swipe hint, no preloading.** The images are the ones the
  page already served; a listing with five photos still requests five full
  images, as it does today.
