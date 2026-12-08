# web/: the front end

Local rules for the UI. The top-level `AGENTS.md` comes first; the design rules (palette, charts, components,
confirming, states, saving, words, screen sizes, accessibility) are in `docs/dev/ui-design.md`, and
the name, logo, voice and palette in `brand/GUIDELINES.md` (tokens in `brand/tokens.json`, kept equal to `style.css`).

- **Plain JS, no build step, no framework.** Files are served as they are. `web/vendor/` (MapLibre, three.js) is
  git-ignored and vendored by the Dockerfile with checksums; never load from a CDN. A new UI library (charts, icons,
  a CSS kit), a changed rule or a new part follows `docs/dev/ui-design.md` → Changing these rules: a library needs
  an ADR first.
  The Agora Web SDK is vendored there the same way, and ApexCharts, which draws the charts (ADR 0034).
- **Charts go through `charts.js`.** A page calls `chart()`, `trendStat()`, `donut()`, `ring()` or `timeline()`
  (`docs/dev/ui-design.md` → Charts) and never the library: `charts.js` is the one file that names it, loads it when
  the first chart is drawn, and takes its colours from the tokens. Only the panel's own words and numbers go into a
  chart; the library writes its labels as markup, so a robot, area or plan name is never passed to it.
- **Shared helpers in `app.js`:** one per component in `docs/dev/ui-design.md` → Components: `btn()`, `cardHead()`,
  `stateLine()`, `confirmDialog()`, `field()`, `secretField()`, `fold()`, `note()`, `tabs()`, `tag()`, `bar()`,
  `stepper()` and the rest, the date helpers (`clock`, `when`, `day`, `date`, `dur`), and `sendJSON()` for every
  server call. Use them; don't build a one-off. The guard tests count the hand-built versions (raw `fetch()`,
  `<details>`, password inputs, tab roles, date options) and fail if a file gains one (ADR 0020).
- **DOM through `h(tag, attrs, ...children)`** (`app.js`) or `createElement` + `textContent`. Never `innerHTML`,
  `outerHTML`, `insertAdjacentHTML` or `document.write`: robot and map names are user data.
- **Colours through tokens.** Define them in `style.css` (`:root`, plus the light theme block) and read them with
  `tok("--name", "#fallback")`; map colours via `MAP`, chart series via `SERIES`. Map colours are the same in both
  themes. `tests/test_guards.py` fails if a JS, HTML or CSS file gains a hard-coded colour,
  or if `brand/tokens.json` and `style.css` disagree in either theme.
- **Less text, and help behind ⓘ.** Labels are short; the one-sentence explanation goes behind `tip()` (ⓘ, which
  shows in the toast on a touch screen) or in the Help pages (`docs/user/`). A `title` may only repeat what is
  already on screen: on a phone it never shows. A paragraph on screen won't be read.
- **Settings rows** are `srow(name, help, control)` inside the right `sec*` function in `settings.js`; every
  "Settings → X" in copy is a deep link (`#settings/<section>`).
- **Redraws keep keyboard focus.** Draw through `fill()`; it hands focus back to the control with the same
  `data-key`, so give a control that a redraw rebuilds a stable `data-key`. A two-tap control (the emergency buttons)
  is marked `data-nofocus` while armed, so focus is never given back to it: a stray Space or Enter would be its
  second tap.
- **Robot-moving buttons** never act on one click: the server's interlocks decide, and the UI shows the reason it
  returns. Don't duplicate interlock logic in JS.
- **No inline styles for a look.** Colour, font size, spacing and radius go in a class in `style.css`, with values
  from the scale variables (`var(--fs-*)`, `var(--space-*)`, `var(--radius-*)`). A margin or flex tweak uses the
  utility classes at the end of `style.css` (`m-0`, `mt-8`, `mb-12`, `m-12`, `pullup`, `between`, `items-center`,
  `grow`, …); a fixed status colour on text is `warntext`, `badtext` or `oktext`. `style:` is for
  values computed at run time (a bar's width, a position). The guard tests hold today's counts of inline styles per
  file and of raw px sizes in `style.css`, and fail if either grows.
- **No browser dialogs.** Ask with `confirmDialog()` (a yes or no, a typed word, a short text) or `askEnable()`
  from `app.js`, never `confirm()` or `prompt()`; the guard tests fail if a file gains one (`docs/dev/ui-design.md` →
  Confirming).
- **Works on a phone.** Check at 375 px wide: no horizontal scroll, tap targets at least 32 px.
- **Map interactions can't be tested in a hidden browser.** Use `scripts/e2e_studio.py` or `scripts/screenshots.py`
  (headless Edge or Chrome with Playwright) against the demo, never against a panel connected to a robot.
- After a visible change, run `scripts/screenshots.py` and look at every image you affected.
- **A new page, card or dialog is done when:** it is built from the components in `docs/dev/ui-design.md`; it was
  looked at 375 px wide and in the light theme; every control works with a keyboard and with touch; its loading,
  empty and error states are drawn; and the copy follows Copy, Formats and Words there.
