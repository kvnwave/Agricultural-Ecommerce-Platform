# UI Polish Design — contrast, dropdowns, category search, date, footer

**Status:** approved 2026-12-03.
**Date:** 2026-12-03
**Source:** owner request, five interface issues raised as one batch.

## Intent

Close five interface defects in one pass: text that is unreadable on the brand
green, dropdowns that drop out of the brand look, a 271-option category picker
with no way to narrow it, a ready date typed by hand, and a footer that floats
above the bottom of a short page.

Nothing here changes a marketplace rule. Field names, URL names, context
variables and POST contracts stay as they are; the date keeps accepting and
rendering ISO values.

## Goals

1. No black text on green, and no white text below WCAG AA on a filled green.
2. Every native `<select>` reads as the same branded picker.
3. The listing form's category field can be narrowed by typing.
4. "Available from" opens the browser's calendar.
5. The footer rests at the bottom of the viewport on a short page and moves
   down when the content needs more height.

## Non-goals

- The auth pages' `--color-brand` family. It carries the same white-on-green
  contrast defect, but it is a separate, recently approved design; recorded as
  a follow-up rather than folded in here.
- Grouped (`<optgroup>`) categories. The search field solves the scroll; the
  grouping was a separate proposal that was never implemented.
- New date rules. No `min` on the date field, because editing an older listing
  must not be blocked by a past ready date.
- A JavaScript framework, a new endpoint, or a build-pipeline change.

## Constraints

- Django 6.1 templates, vanilla JS, Tailwind v4 compiled through `npm run
  build`; the built `static/css_output/output.css` is committed.
- CSP is `script-src 'self' 'nonce-…'`: the new category script is a static
  file, like `card-menu.js`.
- No new dependencies.
- Commit convention: lowercase type, area in parentheses, no co-author footer.

## Approaches considered

### Text on green

1. **A darker fill token (chosen).** Keep `--color-leaf` as the light accent
   (tints, borders, icons) and add `--color-leaf-solid` (#4E7A2F, 5.1:1 with
   white) plus `--color-leaf-solid-hover` (#3C5F24) for filled controls. Only
   the fills move, so the palette still reads as the same green.
2. **Darken `--color-leaf` everywhere.** One token, but it also darkens every
   border, chip and wash, which is a bigger visual change than was asked for.
3. **Keep the shade and use ink text on every fill.** This is the complaint.

### Dropdowns

1. **One `.form-select` class, themed with `appearance: base-select` (chosen).**
   Every native select carries the class; browsers that support a customisable
   select get the rounded panel with brand-soft hover and a solid-green checked
   row, the rest keep the chevron. No JavaScript, no new markup contract.
2. **A custom listbox for every select.** Consistent across browsers, but it
   replaces ten working controls and needs focus management for each.
3. **Only the chevron.** What the listing form already has; the owner asked
   for the brand look, which includes the open panel.

### Category search

1. **A search field with a listbox built from the select's own options
   (chosen).** No new endpoint, no duplicated taxonomy: the options already in
   the DOM are the source, choosing one sets the select and fires `change`, so
   the reference panel still refreshes. Mirrors the location autocomplete in
   the same form.
2. **Filter the `<select>`'s options in place.** Fewer moving parts, but
   setting `hidden` on `<option>` is unreliable across browsers, and a closed
   select shows nothing while the farmer types.
3. **A server endpoint returning matches.** Reuses `/listings/suggest/`'s
   shape, but adds a request per keystroke to fill a list the page already
   holds.

## Decisions taken with the owner

| Decision | Choice |
|---|---|
| Green | A darker action green for fills; leaf stays the light accent |
| Dropdown scope | Every native select, including the staff pages |
| Category | Search field on the listing form, native select retained |
| Date | Native `type="date"` calendar |
| Footer | Bottom of the viewport on short pages |

## Design

### 1. Contrast — `assets/css/input.css` and the filled controls

Theme tokens gain:

- `--color-leaf-solid: #4E7A2F` — 5.1:1 against white, so a 12–16 px label
  clears AA.
- `--color-leaf-solid-hover: #3C5F24` — the hover shade, darker still.

Filled controls move from `bg-leaf`/`hover:bg-leaf-deep` to
`bg-leaf-solid`/`hover:bg-leaf-solid-hover`, and their `focus-visible` ring
from `outline-leaf` to `outline-leaf-solid` so the ring keeps its 5:1 edge on
white. The `home.html` calls to action move from `text-ink` to `text-white` on
the same fill.

The three checked states painted in CSS follow: `.price-toggle`'s selected
label, `.condition-pill`'s checked pill, and the on switch's track.

Tints (`bg-leaf/10`, `/15`), borders (`border-leaf/60`), and text accents
(`text-leaf-deep`) are untouched.

### 2. Dropdowns — `assets/css/input.css` and ten selects

`.form-select` becomes the one select style:

- the sheet's chevron (today's `#listing-form select` / `.form-select` rule),
- `cursor: pointer` and `accent-color: var(--color-leaf-solid)`,
- inside `@supports (appearance: base-select)`: `appearance: base-select`, a
  `::picker(select)` panel with the market's radius, border, paper background
  and soft shadow, and options that round, highlight on `background:
  var(--color-leaf/10)` with `text-leaf-deep`, and take the solid green with
  white text when checked.

The `#listing-form select` selector is dropped in favour of the class, which
`ListingForm.__init__` adds to every select widget. The other selects
(`pricing/history.html`, `staffpanel/users.html`, `staffpanel/audit.html`,
`staffpanel/admin_report.html`) gain the class in their templates.

### 3. Category search — `listings/listing_form.html`, `static/js/category-picker.js`

Markup: above the category select, a labelled `type="search"` input with
`role="combobox"`, `aria-expanded` and `aria-controls`, and a
`role="listbox"` panel using the existing `.location-suggestions` look. The
select itself stays visible and is still what submits.

Script: reads `#id_category`'s options once (skipping the empty choice, reading
an `<optgroup>` label when one exists), filters case-insensitively on the
option text when the input has a character, renders at most eight matches with
the parent name as a second line, and on pick sets `select.value`, dispatches
`change` (so htmx refreshes the reference panel), and closes the panel.
Arrow keys move, Enter picks, Escape closes; clicking outside closes. Without
JavaScript the select behaves exactly as today.

### 4. Available from — `listings/forms.py`

`ListingForm.__init__` replaces the field's widget with
`forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d")`. The browser
renders its calendar; the submitted and re-rendered value stays ISO and the
existing validation (required, malformed input rejected) is unchanged.

### 5. Footer — `templates/base.html`

`body` becomes `flex min-h-dvh flex-col`, and the footer `mt-auto`, so a short
page holds the footer at the bottom of the viewport and a long page pushes it
below the content. A page's own `<main>` keeps its vertical padding, which is
the gap above the rule.

## Work order

One docs commit, then five commits — one per issue, tests with the change:

0. `docs (specs): record the design for the UI polish pass`
1. `fix (ui): carry white text on the green with a darker fill`
2. `fix (ui): give every dropdown the branded picker`
3. `feat (listings): let a farmer search the category list`
4. `fix (listings): pick the ready date from a calendar`
5. `fix (templates): keep the footer at the bottom of a short page`

## Verification

- `python manage.py test --settings=config.settings_test`
- `python manage.py makemigrations --check --dry-run`
- `npm run build`, then `git diff --exit-code -- static/css_output/output.css`
- Live preview at 127.0.0.1:8000: one browser tab per commit on the page it
  changes (`/`, `/listings/`, `/listings/new/`), closed once approved.

## Open items and calls made by the builder

- **Auth brand contrast** is not fixed here; the login and signup primary
  button is still white on `#7EAD52` (2.6:1). Follow-up, not this batch.
- **Staff pages keep their own select widths**; only the picker chrome is
  shared, so no layout shifts on the dense tables.
- **`bg-leaf/90` status banner** in the owner card is a tint of the solid bar,
  not a text fill, and is unchanged.
- **No `min` on the date field** so editing an older listing is not blocked.
