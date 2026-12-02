# Listing Detail: Footer, Action Row, Order Hierarchy

**Status:** approved — owner approved the short design on 2026-12-02.
**Date:** 2026-12-02
**Scope:** `templates/listings/listing_detail.html` and the pill variant of
`templates/listings/_like_button.html`. No view, URL, model or product-rule
change.

## Intent

The detail page buries the seller and the report action inside the buying
panel, stacks Save on a row of its own under the chat buttons, and renders
"Getting your order" as one flat list where the method, the place and the note
all read at the same weight. Three independent interface fixes, shipped as
three commits.

## Goals

1. A page footer carrying the farmer's profile photo, public name and
   `@username`, linked to the shopfront, with "Report this listing" beside it.
2. Save on the same line as Message seller and Make an offer.
3. Each pick-up method in "Getting your order" reads in three levels: method
   name, then where or how, then the note.

## Non-goals

- No change to who may message, offer, save, report or edit. `can_message`,
  `can_like`, `is_owner` keep their meaning.
- The card's 32px round heart is untouched; only the detail page's pill moves.
- No copy change to any test-asserted string, and no new reference price,
  notification or chat behaviour.
- The duplicated location at the top of the panel (under category/condition)
  and in the Pickup row is left alone; removing it is a separate decision.

## Constraints

- `Getting your order`, `Pickup`, `Direct to market`, `Delivery`, the market
  names, `Contact the farmer to arrange pickup.` and `arrange the drop-off with
  the farmer in chat once you agree.` stay in the markup verbatim.
- `Direct to market —` must never appear as one string (a test asserts its
  absence), so the method name and its sentence stay in separate elements.
- Avatar comes from `partials/avatar.html`; 44px minimum hit areas.
- Commit convention: lowercase type, area in parentheses, no co-author footer.

## Approaches considered

**Seller placement.** (a) A page footer below the two-column grid, spanning the
content width — *chosen*: it matches "product detail footer", gives the report
action a home away from the primary buttons, and works at every width with one
`flex-col sm:flex-row` rule. (b) Regroup the existing panel block — cheapest,
but leaves the seller competing with the buying actions and is not a footer.
(c) A sticky bar at the bottom of the viewport — real estate on a phone for
information that is not needed while choosing quantity or price.

**Order hierarchy.** (a) One bordered row per method with an icon tile and
three type levels — *chosen*: readable on a phone, and the icons carry the
method at a glance. (b) A two-column definition list (label left, detail
right) — collapses badly below `sm`. (c) A numbered timeline — implies a
sequence the three options do not have.

## Design

### 1. Detail footer

New `<footer>` as the last child of `<main>`, below the grid:
`mt-6 flex flex-col gap-3 rounded-2xl border border-mist bg-paper px-4 py-3
shadow-sm sm:flex-row sm:items-center sm:justify-between`.

- Identity: one link to `farmer_profile`, `min-h-11`, holding the avatar
  (`avatar_class='h-11 w-11'`) and two lines — `public_name` (semibold, ink)
  and `@username` (xs, `text-mute-strong`).
- Report: for a signed-in non-owner, a red underlined "Report this listing"
  to `report_create?listing=<uuid>`, `self-start` on a phone.
- The `Seller:` line and the report paragraph leave the buying panel. Owner
  Edit/Delete stay there.

### 2. Action row

One `flex flex-wrap items-center gap-2` row in the panel holds Message seller,
Make an offer and the Save pill, in that order. Anonymous visitors get the
three log-in links in the same row. The pill variant gains `px-4 py-2
text-sm` and `gap-1.5` so its height matches the buttons beside it; the card's
compact heart keeps its classes. The row renders only when it has at least one
action (owner sees neither chat nor save).

### 3. "Getting your order" rows

A `space-y-2` list, one `flex gap-3 rounded-xl border border-mist bg-paper p-3`
row per method: a 36px leaf-tinted icon tile (pin, storefront, truck), then

- method name — `text-sm font-semibold text-ink`;
- where or how — `text-sm text-ink/70`;
- notes — `text-xs text-mute`;

with the market names as the existing chips inside their own row. The delivery
sentence reads "You arrange the drop-off with the farmer in chat once you
agree." so it opens a line and still contains the asserted sentence.

## Verification

- `python manage.py test listings chat --settings=config.settings_test` per
  commit, then the full suite, `makemigrations --check --dry-run`, and
  `npm run build` with a clean `output.css` diff.
- Live preview at 1280px and phone width; snapshot for the owner to review.

## Revision: 2026-12-02 follow-up

The owner reviewed the landed page and asked for three changes, each its own
commit:

1. **Footer gap.** The page's `py-8` stacked on the site footer's `mt-10`, so
the detail page now ends at the seller footer (`pt-8 pb-0`) and only the site
footer's own margin separates the two.
2. **One column.** The two-column grid is gone: the photo, the details and the
seller footer stack in a `max-w-3xl` column at every width, and the cover is a
4:3 hero instead of a fixed 384px box. Long description lines were the reason
to cap the measure rather than span the full `max-w-6xl` container.
3. **Hierarchy below the price.** The description gets a `Description` heading
and `leading-relaxed` body. The readiness date becomes a tinted row with a
calendar icon, replacing a line that read like the stock note; the stock line
is muted and `Bulk orders welcome` is a chip. The phrase
`Available from <date>` stays one text run, because a test asserts it
contiguously.
