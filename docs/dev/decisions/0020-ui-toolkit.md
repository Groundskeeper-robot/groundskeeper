# 0020. The panel's own UI toolkit: tokens, components with helpers, rules that only tighten

- **Status:** Accepted
- **Date:** 2026-12-06
- **Links:** `docs/dev/ui-design.md`, `web/AGENTS.md`, `brand/GUIDELINES.md`, `brand/tokens.json`; #308; #255, #254

## Context
The panel's look grew page by page. #255 and the PRs after it gave it tokens for every colour, scale variables for
type, space and radius, a list of components and the guard tests that keep them. That list covered actions, cards,
dialogs and states. The pages use about twice as many recurring parts, and the rest were built by hand under several
names each: form fields in five layouts, `<details>` folds under eight classes, notes six ways, four tab styles, six
tag classes, key fields written per page. A contributor had no way to know which version was right, and nothing
stopped a ninth.

Three rules also pulled against each other. The contribution docs said to put an explanation in a `title` tooltip;
the layout rules said a `title` does not exist on a touch screen. Head colours (#254) were drawn as map-shape colours
but two of them sat on status colours: the snow blower's blue on the robot and `info`, the blower's amber on `warn` and
the held robot. The Smart Cover's violet sat on the edge-pass track.

## Decision
- **Our own toolkit, no framework.** Colours are the tokens in `web/style.css` (equal to `brand/tokens.json`, tested);
  sizes are the scale variables; components are classes in `web/style.css` with a helper in `web/app.js` that builds
  each one. No CSS framework, web components or build step: the panel stays plain JS served as it is.
- **`docs/dev/ui-design.md` is the authority.** Its Components table lists every part a page may use. A one-off is a
  bug; a part the table lacks is added there, with its helper, in the PR that needs it.
- **The table now covers** form fields (field, select, number with unit, slider, stepper), the secret field, fold,
  note, tabs, table, tag, bar, popover and legend, and a stale state; dates go through `app.js` helpers only.
- **Every key and token** the panel keeps is shown masked, set, replaced and deleted with the secret field. The server
  never sends one back.
- **Help text:** a short label, with the one-sentence explanation behind an ⓘ (`.tip`, which shows in the toast on a
  touch screen). A `title` may only repeat what is already on screen.
- **Head colours are their own family.** They never share a hue with a status colour, the robot or another map
  shape. The snow blower, blower and Smart Cover colours change; `tests/test_area_colours.py` keeps every head at a
  perceptual distance from every other map colour.
- **Rules only tighten.** Each hand-built pattern the table replaces has a guard in `tests/test_guards.py` holding
  today's count per file; the count can go down, never up.
- **Changing the toolkit is a change of its own.** A new part, a changed rule, a new UI library (such as a chart
  package) and new tokens each have a set path, written in `docs/dev/ui-design.md` → Changing these rules. A new
  library always starts with an ADR, is vendored with a checksum, and is wrapped by one helper.

## Consequences
- A contributor builds from the table or adds to it; the guard tests name the helper to use when they fail.
- Adding a component costs a line in the table, a helper and a test, which is the point: the panel keeps one of each.
- Existing pages move onto the helpers in the PR that adds them; anything left is listed in the guard baselines and
  shrinks as pages are touched.
- Mockups for UI work are kept in `docs/design/mockups/`, built from the tokens; `tools/design/` is retired.

## Enforced by
`docs/dev/ui-design.md` (Components), `web/AGENTS.md`, `tests/test_guards.py` (tokens, inline styles, browser dialogs,
raw sizes and the toolkit baselines), `tests/test_area_colours.py`, the PR template and `.coderabbit.yaml`.
