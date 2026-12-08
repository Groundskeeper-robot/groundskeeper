# 0034. ApexCharts draws the panel's charts, behind the panel's own helpers

- **Status:** Accepted
- **Date:** 2026-12-08
- **Links:** ADR 0020, 0008; `docs/dev/ui-design.md` → Charts, Changing these rules; `THIRD_PARTY_NOTICES.md`

## Context
Every chart on Health, Runs → Trends and Lawn conditions (sixteen) comes from one helper, `chart()` in `web/app.js`:
about 55 lines that draw lines in SVG with three y ticks, a first and a last time label and a hover readout. It
cannot zoom into a stretch of time, link the readout across the charts on a page, mark the time axis at round times,
shade a stretch of time (a mow) behind a line, or draw anything but lines. Each further chart type would be one more
hand-built part.

A mockup drew Health both ways. Drawn line for line by ApexCharts the page looked the same: a library by itself
changes behaviour, not looks. The gain is in what `chart()` has no counterpart for: a reading with its trend in a
tile, a timeline of what the robot was doing, a donut of the fix-type shares, a ring for charge and battery health.

ApexCharts 8.10.0, as `docs/dev/ui-design.md` → Changing these rules asks:

- **Size:** one file, 981 KB (283 KB gzipped; the panel serves files as they are). MapLibre is 803 KB, three.js
  692 KB. At run time it adds its own stylesheet (33 KB) and a small `<style>` per chart.
- **Licence:** ApexCharts' own dual licence (the LICENSE.md file in its package), not an open-source one: free under the
  limits it sets (revenue, operating budget and funding, each counted with related organisations), paid above them
  or to ship it inside a product sold to customers. The maintainer's call: a free open-source panel with no revenue is inside the free licence, going by the
  author's own account of who the terms are aimed at. The image is already for noncommercial use only (ADR 0008).
- **Upkeep:** released steadily since 2018 and fast of late: three major versions in five months. Paid chart types
  ship in the same package as opt-in imports; the default bundle leaves them out.

## Decision
- **ApexCharts is the panel's one chart library**, pinned at 8.10.0, the default bundle only: no paid import.
- **Vendored like the others:** fetched by the `Dockerfile` with its checksum into the vendor folder, listed in
  `THIRD_PARTY_NOTICES.md` and `CONTRIBUTING.md` → Set up, never loaded from a CDN. It is loaded when the first chart
  is drawn, not when the panel opens, as three.js is for the 3D map.
- **Pages never call it.** The helpers live in `web/charts.js`, the one file that names the library. `chart()`
  keeps its arguments and draws through it; each further chart type (tile with
  trend, donut, ring, timeline) gets one helper and a row in `docs/dev/ui-design.md` → Components. The title, latest
  value, legend and the loading, empty and error states stay the panel's own; the library draws the plot.
- **Colours are the tokens, read when a chart is drawn**, so the dark, light and winter themes each get their own;
  the library's readout is restyled in `web/style.css` to the panel's.
- **Only the panel's own words and numbers go into a chart.** The library writes labels and readouts as markup, so a
  robot, area or plan name is never passed to it. No chart carries one today.
- **All sixteen charts move in the PR that builds this**, and the hand-drawn chart goes. The Charts rules change in
  that PR: a full time axis at round times in the browser's 12 or 24 hour form, a drag to zoom (off on a touch
  screen, where a drag scrolls), linked readouts on a page, and on Health a mow shaded behind every line.

## Consequences
- The first chart drawn costs a 981 KB download, cached after that; the image grows by the same.
- Zoom, linked readouts and four chart types for no chart code of ours: a wrapper of about 75 lines replaces 55, and
  the four helpers are about 90 more.
- Health grows to about 1.4 times its height: a card of tiles and the timeline on top, taller charts.
- The library has its own ways, found in the mockup: it puts ticks on round times only when it formats the time
  axis itself, so the pattern is picked from the browser's locale; and a zoom reaches every linked chart but tells
  only the one that was dragged.
- An upgrade is a PR of its own: the changelog read, the screenshots looked at. A major version may change options.
- Whoever reuses the panel in a product they sell needs their own ApexCharts licence, beside the SDK's (ADR 0008).
- Revisit if the free licence stops covering an open-source project, if releases stop, or if the size hurts on a
  phone. The helpers hide the library, so another one, or the old SVG chart, can go behind the same calls.

## Enforced by
The `Dockerfile` pin and checksum; `THIRD_PARTY_NOTICES.md`; the helpers in `web/charts.js`;
`tests/test_guards.py` (`test_only_charts_js_names_the_chart_library`, which also checks that animations stay off,
and `test_nothing_loads_from_a_cdn_at_runtime`); `tests/test_charts_js.py` for the helpers; and
`docs/dev/ui-design.md` → Charts, Components. The mockup is in `docs/design/mockups/charts/`.
