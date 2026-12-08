# Charts mockup (ADR 0034)

Health drawn from made-up readings, as approved before ApexCharts was built in: the panel's old SVG chart next to
ApexCharts behind the same call (**Same look**), and the look that was built (**New look**: a card of trends and a
timeline of what the robot was doing on top, a donut for the fix types, a ring for charge and battery health, the
time spent mowing shaded behind every chart). Runs → Trends and Lawn conditions use the same `chart()` with no
change of layout, so they have no mockup of their own.

Open `index.html` from a local server at the repository's root (for example `python -m http.server`, then
`/docs/design/mockups/charts/`): it uses the panel's own `web/style.css`. Unlike the panel, the mockup loads
ApexCharts from a CDN (pinned, with its integrity hash), so it can also be published as a design artifact.

The built helpers are in `web/charts.js`; where they differ from the mockup, they win. The mockup's hover box on
the timeline is built from markup; the panel uses the library's own readout, restyled in `web/style.css`, so that
no markup string is ever built.
