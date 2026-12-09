# UI design: navigation, colours, charts and components

The rules behind the panel's navigation, top bar, palette, charts and the parts every page is built from. The palette
lives as tokens on `:root` in `web/style.css`; the JavaScript reads the same CSS variables, so the map, legends, chips
and charts never hard-code a colour. Type, spacing, radius and voice are in `brand/GUIDELINES.md`; the token values
in `brand/tokens.json`, which `tests/test_guards.py` keeps equal to `style.css` in both themes.

Older code doesn't follow every rule below yet. Don't copy a departure; bring code you touch in line.

## Navigation

Six items: **Live · Runs · Map Studio · Schedule · Robot · Settings**.

- **Robot** holds Health, Maintenance, Events and Settings as tabs. Health and Maintenance are both "the robot
  itself" (its condition now and its upkeep), visited rarely and never together with Live. Events is the log of
  everything, read after something happened, usually from a link (an alert, a refused command, a run). Settings is
  the robot's own settings, the ones the Yarbo app sets on it, in sections as Settings has them; Health only shows
  what the robot reports. Settings (the nav item) is the panel's own.
- **Help** is not a nav item: a **?** beside every page title opens that page's help, and a Help link sits at the
  foot of the side nav (and in the phone menu's overflow).
- Old addresses keep working: `#insights` opens Runs and `#data` Settings → Raw data (`MOVED` in `web/app.js`).
  `#health`, `#maintenance` and `#events` are the Robot tabs' own addresses; Robot → Settings is
  `#robot/settings/<section>`, and `#settings/robot` (now Yarbo account) opens `#settings/account`.
- Fewer items matter most on a phone, where a long nav row scrolls sideways and hides its last items.

## Top bar

- **Problems first**, tinted in their colour: a robot error, a charging problem, the robot not moving or waiting
  for an RTK fix, no data, a guard, a run waiting for the user.
- **Switches, not status chips:** Control (and Map writing while Map Studio is open) are buttons. Off → on asks the
  user to type ENABLE, the same confirmation as Settings → Safety; on → off is one click.
- **Status chips are links** to where the user can act: Cloud and broker → Settings → Yarbo account; battery and RTK →
  Health; lawn → Settings → Lawn conditions.
- Nothing is repeated elsewhere on the page (the robot card does not repeat the Control state).

## Colours

The rule: **three families that never share a hue**. Status colours mean good or bad; map-shape colours name a kind
of feature; track and analysis colours describe a measurement. Neutral data is drawn in neutral colours.

| Family | Token | Colour (dark theme) | Used for |
|---|---|---|---|
| Status | `--ok` | green `#8BD49A` | ok, on, RTK fixed |
| | `--warn` | amber `#F0B955` | caution, held, RTK float |
| | `--bad` | coral `#F08A6E` | error, refused, not moving |
| | `--info` | sky `#79B8F0` | robot working, information |
| Map shapes | `--area` | white `#E8EEEA`, dashed | an area with no head set (others take their head's colour) |
| | `--nogo` | red `#E5484D`, hatched fill | no-go zones |
| | `--novis` | sky `#79B8F0`, dashed | no-vision zones |
| | `--fence` | yellow `#E8D44D` | electric fence |
| | `--road` | grey `#69736E` road | pathways |
| | `--sidewalk`, `--route` | pale grey | sidewalks; a planned route (Map Studio) |
| | `--obstacle` | cyan `#22E0F0` | obstacles the robot detected: solid when on in the app's list, dashed when off |
| | `--dock-on` / `--dock-off` | white / grey, dark outline | charging and start points: on / switched off in the app (never a status or track green) |
| Heads | `--head-mower`, `-snow`, `-blower`, `-cover`, each `-fill` | magenta, blue, ochre, mauve; never a status, robot or other map colour | areas by head, the snow throw line, head tags |
| Robot | `--robot` / `--robot-held` / `--robot-error` | sky / amber / coral | the marker: working, held, error |
| On the map | `--onmap`, `--nogo-label`, `--cam-label`, `--camera`, `--map-ink` | white … dark | labels, handles |
| Track | `--trk-fixed` / `--trk-float` | green / amber | RTK fixed / float |
| | `--trk-single` | red-orange `#F2784B` | single-point track (weak, not an error) |
| Analysis | `--gap` | pink `#FF5FA2`, dashed | gaps |
| | `--offplan` | pink `#FF5FA2` | off-plan stretches (both mean "missed the plan") |
| | `--edge` | violet `#B79CF0` | edge passes |
| Data | `--series-1..4` | sky, slate `#9AA7B4`, violet, teal `#4FD1C5` | neutral chart series, the Events groups |
| | `--ramp-1..4` | sky, green, amber, coral (fixed) | a track coloured by a measured value, and its legend |
| Edit state | `--edit` | chartreuse `#7CFC00` (fixed) | Map Studio's selection, hover, drawing and handles |

Problems these rules prevent, all seen in an earlier palette:

1. **Two views disagreeing** on what a colour means (no-go amber on one map and coral on another).
2. **One colour meaning a shape and a measurement on the same map** (a mowing area and an RTK-fixed track both green,
   so the coverage swath merged with the area outline).
3. **The error colour on weak-but-normal data** (a single-point track drawn in the error colour reads as a fault).
4. **Status colours on neutral data** (one blade motor in amber, the other in coral, read as "bad").

A lawn mower area is magenta, not green, because of problem 2: green is `--ok` and the RTK-fixed track, which is drawn
inside mowing areas. `tests/test_area_colours.py` keeps the mower colour away from both.

The robot marker is sky blue with a pulsing ring while it works and amber when held mid-plan. The Problem areas
overlay keeps its own five colours (`--prob-*`), because it is shown on its own. The 3D map's robot model has its own
`--robot-body`, `-frame`, `-track`, `-trim`, `-stop` and `-light`, used nowhere else.

**Selection and edits are states, not shapes.** Hover, selection, a shape being drawn, and a draft's added or removed
parts must not reuse a shape's, the robot's or a status colour: a selected no-vision zone has to look different from
an unselected one. Map Studio draws the selected shape, the one under the pointer, a shape being drawn, picked corners
and the add-a-corner midpoints in `--edit` (chartreuse `#7CFC00`), as does drawing a camera's view on Live;
`tests/test_area_colours.py` keeps it at least 0.11 (OKLab) from every shape, head, status, robot, track and ramp
colour. A draft's added and removed parts still use the status colours; they move to their own tokens when that code
is next changed.

**The ramp** (`--ramp-1..4`, cool to hot) colours a track by a measured value, on the map and in its legend swatch.
It is a map colour, the same in both themes, so the swatch matches the line.

**The Events list** marks its groups (commands, robot and runs, map, panel) in the data colours (`--series-*`): a
group is neither good nor bad.

**Live and Map Studio draw a shape the same way**, swatches and legends included: the `.sw` classes are the legend
for every map.

**Light theme:** follows from the tokens (`prefers-color-scheme`, plus a switch in Settings → This panel and a
sun/moon button), with darker variants of the same hues for contrast on white. Text contrast on the dark background
is about 8:1 (muted `#A3B1AA` on `#0E1311`). Low-opacity fills (10–18 %) are hard to see on bright roofs and
concrete in aerial photos; shapes rely on outlines and hatching, not fill alone. The status colours (`ok`, `warn`,
`bad`, `info`) read at 4.5:1 or more in every theme: as a word on a surface, as a tag's text on its own 12% tint,
and under `on-accent` text on a solid fill (`tests/test_status_contrast.py`, measured from `brand/tokens.json`). In
light they are darker than the logo's grass and dot.

**Winter theme** (#135): `data-winter` on `<html>` (Settings → This panel → Winter theme: Off, Auto while the snow
blower is the attached head, Always; per browser, like the theme, and set before the first paint from what the page
last saw). Its blocks in `style.css` follow the light ones and override only surfaces, borders, `link`, `barfill`,
`overlay` and `label` (darker in light) with cooler values, the same tokens in its dark and light blocks; other text,
status and map colours stay, so JS that read them once at start stays right (`label` is read by CSS only). `frost` is
its accent (the current nav icon, a tint on the top bar and the nav). `brand/tokens.json` gives each overridden token
`winter-dark` and `winter-light` values (overlays: a missing one falls back to `dark` or `light`);
`tests/test_winter_theme.py` keeps them equal to the CSS and checks 4.5:1 for every text token but `dim` on `bg`,
`card`, `card2`, `side`, `current`, `sel` and the frost-tinted top of the nav, and 3:1 for `frost` on `current`.

**Snow on the map** (#155): `--snow` and `--snow-wall` are map colours (one value in both themes). With the snow
blower as the head (Live: attached; a run's page: the run's) the clearing areas are drawn on one canvas under the
outlines (a MapLibre canvas source) and the driven path is erased from it at `SNOW_DECK_M` (`coverage.DEFAULT_DECK_M`
for the snow blower), so the photo shows through. The snow-covered areas' outlines and the snow-throw lines get a
`--map-ink` edge so they read on white. MapLibre drapes a canvas over raised ground only within the one tile it
places it in, so the flat layer is hidden in 3D and `web/robot3d.js` draws the same canvas instead, as a grid in the
robot's three.js layer: each point on the ground (`queryTerrainElevation`) raised by the drawn depth times the Height
menu where the canvas has snow, the canvas as its texture (alpha test). The depth is `/api/snow/drawn`
(`weather.snow_now`: measured, last measured within 2 h, else the default), named in the legend's Snow line.

## Charts

ApexCharts draws every chart (ADR 0034), only through the helpers in `web/charts.js`: a page calls them and never
the library (`tests/test_guards.py` checks). The helper keeps the title, the latest value, the legend and the states;
the library draws the plot.

- `chart()` for values over time; `trendStat()` for a reading with its trend; `donut()` for shares of a whole;
  `ring()` for levels out of 100; `timeline()` for what was going on over a stretch of time. Each has a row in
  Components. A new kind of chart is a new helper there, never a call to the library from a page.
- a value axis with light gridlines, and a time axis at round times in the browser's own 12 or 24 hour form
  (times within two days, dates beyond, at most one a day);
- a hover (or touch) readout of value and time, with a crosshair, shown on every chart of the page at once;
- with a mouse, a drag zooms every chart of the page into that stretch, and **Reset zoom** beside the chart's name
  goes back; on a touch screen a drag scrolls the page;
- a stretch with no samples is left open, not drawn across; a value per run (`chart(…, { perRun: true })`) gets a dot;
- a stretch of time that matters (a mow on Health) is shaded behind the lines in its own colour;
- a donut or a ring always has its rows beside it with the same numbers, so nothing is told by the picture alone;
- neutral series in the data colours; status colours only where the value itself is good or bad;
- no two series with different units on one axis;
- only the panel's own words and numbers go into a chart: the library writes markup, so never a name a person typed;
- nothing moves: animations are off (Accessibility);
- long tables (such as firmware history) folded behind a `fold()` that gives the count ("History (5)") so they do not
  push the useful cards down;
- one set of time ranges, **24 h · 7 days · 30 days** (a `.seg`), wherever a chart can change its range;
- no data in the range says so in the chart's place ("No samples in the last 24 h"); a failed request is the error
  state (States), never an empty axis or "collecting".

## Components

Build from these; a one-off button, card, field or fold is a bug (ADR 0020). A part this table lacks is added here,
with its helper in `web/app.js` and its class in `web/style.css`, in the PR that needs it. Sizes are the CSS's; on a
phone (≤ 700 px) every target is at least 32 px tall. Type, spacing and radius come from the scale variables
(`brand/GUIDELINES.md` → Space, radius, borders); a small layout tweak uses a utility class (`web/AGENTS.md`), not
`style:`.

| Part | Class or helper | Use |
|---|---|---|
| Button | `btn(label, onclick, cls, extra)`, `.btn` (40 px) | any action; `.slim` (32 px) inside lists and rows |
| Primary | `.btn.pri` (`ok` fill) | the one action a card or dialog is for; at most one per group, placed first |
| Danger | `.btn.danger` (`bad` fill) | Pause in the emergency card; a destructive confirm |
| Stop | `.btn.stopbtn` (`bad` outline) | Stop, beside Pause |
| Big | `.btn.huge` (76 px) | the emergency card only |
| Text action | `.linkbtn` (`.inline` inside a line of text) | an action inside a sentence ("check again") |
| Choice of a few | `.seg` (buttons with `.on` and `aria-pressed`) | one-of-n views and ranges |
| Map tool | `.tool` in `.maptools` | map overlays; less used ones go behind More on a phone |
| Tabs | `tabs(items, current, onpick, label, {wide, cls})`, `.tabs` `.tab` | page tabs, Map Studio's tabs, head tabs (an item's `cls` `headtag hN` colours it by head); `role="tab"`, `aria-selected`, arrow keys, Home and End; `wide` to share a panel's width |
| Icon button | `.ibtn` + `aria-label` | an action with an outline icon and no word |
| On/off | `.switch` (`switchCtl`) | a setting; the master switches (Control, Map writing) are the typed ENABLE below |
| Chip | `.chip`, `.chipgroup` | top-bar status, each a link to where you act |
| Tag | `tag(text, kind)`, `.tag` | a short label on a row (free, key, sharp, added by you); kinds `ok`, `warn`, `bad`, `info`; `.count` for a number on a tab; `headTag(type)` for a head with its colour |
| Card | `.card`, `cardHead(title, ...aside)` | every block of content; its header row is `cardHead`, not hand-built |
| State | `stateLine(kind, text, retry)` | a card's loading, empty, error or stale line (States below) |
| Server call | `sendJSON`, `getJSON`, `putJSON`, `postJSON` | every request; a refusal throws the reason |
| Stat | `.stat` | a value with its name, in a grid |
| Chart | `chart(title, series, unit, digits, height, {bands})`, `.chart` | values over time (Charts above) |
| Trend stat | `trendStat(label, points, {color, unit, digits})`, `.stat.trend` in `.trendstats` | a reading now with its trend under it; moving over the trend reads a past value in its place |
| Donut | `donut(rows, {title})`, `.besides` | shares of a whole, its rows beside it |
| Ring | `ring(rows)`, `.besides` | levels out of 100 (charge, battery health), its rows beside it |
| Timeline | `timeline(spans, kinds, {from, to, totals, label})`, `.timeline` | what was going on over a stretch of time, one row of blocks, each kind's time in the key |
| Attention | `.card.attention` | a card that needs the user now (a run waiting to start) |
| Message | `toast()` | the result of an action; the only floating element |
| Live region | `announce(text, {urgent})`, `liveRegion(attrs, {urgent, tag})` | what a screen reader is told without moving focus (Accessibility below); never `aria-live` by hand |
| Dialog | `confirmDialog()`, or `openDialog()` for a big one | a question or short form; Esc closes |
| Settings row | `srow(name, help, control)` | every setting |
| Robot settings editor | `settingsEditor(spec)`, `.scard.edcard` | a group of the robot's own settings (Robot → Settings): source and Refresh, rows, one Save; Saving below |
| Help | `tip(text)`, `.tip` (ⓘ) | one sentence; a tap shows it in the toast on a touch screen |
| Field | `field(label, control, {help, error, tip, why})`, `.fld` | every input outside a settings row: its label, at most one help line, an error under it (`aria-invalid`, `aria-describedby`) |
| Select | `field()` around a `select.field` | one of a list longer than a `.seg` holds |
| Number with unit | `unitField(attrs, unit)`, `.unitfield` | a measured value; the unit after it, the value in `mono` |
| Slider | `slider(attrs, show)`, `.sliderctl` | a value along a range; its value shown beside it in an `<output>` |
| Stepper | `stepper(value, {min, max, step, show, onchange})`, `.stepper` | a small whole number; 32 px buttons, the value in an `<output>` |
| Secret field | `secretField(name, {set, source, hint, onsave, ondelete, open, ontoggle})`, `.secret` | every key, token or secret address the panel keeps: masked when set, says where it comes from (`hint` when unset), Replace…, Delete… (asks first); a refusal keeps focus in the box; never shown again. A page that redraws on a timer passes `open`/`ontoggle` so an open box stays open |
| Fold | `fold({summary, count, open, ontoggle}, ...body)`, `.fold` | a long or rarely needed part (a history, every check, an edit log); the summary gives the count |
| Note | `note(kind, ...text)`, `.note` | a short explanation or warning in a card; kinds `info`, `warn`, `bad`; an icon and a bold first sentence, never colour alone |
| Bar | `bar(value, max, {label, kind})`, `.level` | a level or progress; neutral unless the value itself is good or bad |
| Table | `.tbl` in `.tablewrap` | rows of the same kind of thing; the wrap scrolls sideways on a phone |
| Popover | `popover(...body)`, `.pop` | a map feature's details, a small floating panel (the ⓘ is `tip`) |
| Legend | `.legend`, `.sw` swatches | the key to every map; Live and Map Studio share it |

- **Help** is the ⓘ, not a `title`. A `title` may only repeat what is already on screen (a shortened name, an icon's
  word): on a touch screen it never shows.
- **Disabled** buttons and fields say why in a line next to them, not only in `title` (a disabled button gets no tap
  or hover).
- **Selected or on** is shown by the class and by the matching ARIA state (`aria-pressed`, `aria-current` or
  `aria-selected`), never by colour alone.
- **Icons** are outline SVG on the 24 grid (`brand/GUIDELINES.md` → Iconography). Text glyphs (▶ ■ ▾ ✓) are a
  departure; replace them when the control is touched.

## Confirming

- **Moving the robot or writing its map never happens on one click.** The emergency card's Pause, Resume, Stop and
  Return to dock, and a scheduled run's Start it, are two taps on the same button (`.armed`, 4 s); the Control card's
  commands open a confirm dialog with the checks. Sending a draft, saving a shape's settings or undoing that save,
  restoring or saving a backup, and saving or deleting a plan confirm with `confirmDialog`. The server's checks decide
  either way; the JS shows the reason it returns.
- **Switching Control or Map writing on** asks for the typed word ENABLE in one dialog used everywhere,
  `askEnable(name, what)`. A wrong word says so and keeps the dialog open. Switching off is one click.
- **Destructive panel actions** (delete a backup, revoke a token, forget a network) confirm in the dialog with a
  `.btn.danger` (`confirmDialog({ danger: true })`; every question starts focus on Cancel, so Enter alone never
  confirms), not the browser's `confirm()`. The title asks the question; one sentence under it says what goes and whether it can be
  undone; a list says what a send or a restore will do.
- Nothing else confirms. A change that can be undone in one step is not asked about.

## States

Every card that loads something has four states, worded the same way everywhere, drawn with `stateLine()`:

- **Loading:** the card's frame with "Loading…" in `muted`. No spinners.
- **Empty:** what isn't there yet, and what will fill it.
- **Error:** "Could not load *X*: *reason*." in `bad`, with **Try again**. A failed request never shows as an empty
  card or a chart that is still "collecting".
- **Stale:** a value older than its refresh says how old ("12 min ago") in `muted`, with a clock icon
  (`stateLine("stale", …)`).

## Saving

- A setting saves when it changes and the toast says "Saved." A refused value says why and keeps what the user typed.
- A form whose fields only make sense together (a schedule window, an integration address and token) has a Save
  button and saves nothing until it is pressed.
- A change that reaches the robot goes through Confirming above.
- **The robot's own settings** (Robot → Settings) are edited in `settingsEditor()`, never saved on change: edits
  wait in the card, each changed row saying what the robot has, until one **Save N changes to the robot**, which
  lists them old → new in `confirmDialog` and saves them together. Opening another section saves nothing; the
  section list says how many changes wait. What the save did stays in the card, in a live region, until the next
  change or Refresh. A row's `kind` picks its control: `bool` a switch, `number` a number box with its unit, `int`
  or more than three options a stepper, `choice` a segmented row, `slider` a `slider()` on the row's min, max and
  step (Sound's volume) that stages its value as it moves.

## Copy

- A label (button, tab, field, column) is one to three words. A button is a verb ("Save to the robot"), not a noun.
- Help under a setting or behind ⓘ is one sentence. More goes in the Help pages (`docs/user/`), linked.
- An error says what failed, then why, then what to do: "Could not save the window: the end is before the start."
  A refusal from the server is shown as it comes, since it already names the check and where to change it.
- "Settings → *Section*" in copy is always a link to `#settings/<section>`; so is "Map Studio", "Health" or any other
  page named as a place to go.
- No capitals for emphasis ("could NOT"); say why it matters instead.

## Formats

- **Dates and times** go through the helpers in `app.js`, which follow the viewer's locale, so 12 or 24 hours is the
  browser's choice: `clock` (a time), `when` (a moment), `day` (a day: "Today", "Nov 27"), `date` (a full stamp, for
  backups and exports), `dur` (a length of time). Don't call `toLocaleString` or `toLocaleDateString` with options of
  your own; the guard tests count them.
- **Today and yesterday** are words; older dates are "Nov 27"; a date in another year adds the year.
- **Durations:** "45 s", "12 min", "2.4 h" (`dur`); a countdown or time left, "about 79 min left".
- **Units** take a space ("15 cm", "2.4 km", "12.6 V", "410 m²"); **percent** doesn't ("72%").
- **No value** is "—", not 0, "n/a" or blank.
- **Measured values** (coordinates, voltages, raw readings) are set in `mono`; words and labels never are.

## Words

The panel's nouns are in `brand/GUIDELINES.md` → Voice. One verb per action:

| Action | Say | Not |
|---|---|---|
| Put something on the robot (a setting, a map change, a plan) | Save to the robot ("Save 2 changes to the robot") | Send to robot, push |
| Read again from the robot or a source | Refresh | Reload, Fetch, Read now |
| Take away something the panel holds | Delete | Remove, Clear (except clearing a field) |
| End a token's access | Revoke | Delete |
| Turn a switch | Switch on / Switch off | Enable, Disable, ON |
| What must pass before a command | checks | gates, interlocks, start rules (in UI copy) |
| After a failure | Try again | Retry, Again |

A button that opens a dialog ends in "…"; one that acts at once doesn't. Sentence case; "on" and "off" lower case.

## Layout and screen sizes

| Width | Layout |
|---|---|
| > 900 px | side nav, one- or two-row top bar, Live's map beside a 420 px panel |
| 701–900 px, or a phone on its side | nav row at the top, one-row top bar; "Links ok" until a link isn't |
| ≤ 700 px | bottom nav (always in view), top bar of at most two rows, everything stacked |

- A page of cards of very different heights (Health, Runs → overview) lays them out in columns (`.healthgrid`,
  at least 340 px each) that each fill from the top, never in rows, so a short card leaves no hole beside a tall one;
  one card can span every column (`.card.span`). Cards then read down each column.
- No sideways page scroll at 375 px. A row that may not fit (chips, map tools) either wraps or folds behind More;
  a sideways scroller needs a visible fade.
- On a phone the thing you came for leads: Live's run controls, the section you opened in Settings.
- Information in a `title` doesn't exist on a touch screen. Anything a user needs to act is on screen or a tap away.
- Map editing works with touch as well as a mouse: every right-click, Shift-drag or key has a button too. Map Studio
  and Align listen to MapLibre's touch events beside the mouse's (one finger drags; two still pan and pinch), a
  finger reaches a handle 14 px away (`TOUCH_PAD`), and a tap on a corner picks it (Shift-click's touch version).
  Delete corner, Pick all corners and Undo point are the buttons for right-click, Shift-drag and Backspace.
  `tests/test_studio_touch_js.py` drives the real handlers. Not yet: the drawing aids that need a held key (Shift's
  15° steps, Alt).

## Accessibility

- Focus: the 2 px `info` outline on every interactive part (`brand/GUIDELINES.md` → Colour).
- Every control has a name a screen reader can say: the visible word, or an `aria-label` that names the item
  ("Show Back lawn on the map", not "Show"). Never the setting's key.
- Status is a word as well as a colour. A live region announces changes, not every redraw: `announce(text)` speaks
  through the page's own region and only says text that is new (the same text counts as new again after 5 s with no
  call for it, or after a different text); `urgent` interrupts. A card that keeps a result on
  screen makes its own with `liveRegion()` and keeps it across redraws (`fillAround`). No page writes `aria-live` or
  `role="status"` itself (`tests/test_live_regions.py`). Announced: a run starting or ending, a guard pausing or
  docking the robot, a robot error, a run waiting for a yes (`statusAnnouncements` in `web/ops.js`), an emergency
  button armed, a save's result, the value a stepper's button changed, the camera tile's and imagery wizard's
  messages. Not announced: the top bar's chips, which redraw on every update.
- Tabs that switch content are `role="tab"` with `aria-selected` and arrow keys, or links with `aria-current`.
- Redraws keep focus (`fill()` and a stable `data-key`; `web/AGENTS.md`).
- Motion: only the robot's ring and an armed button's countdown bar, and the ring stops under reduced motion. No
  smooth scrolling, nothing slides in, and charts draw without animation.
- A chart is a picture with a name (`role="img"` and an `aria-label` with its range); the numbers it shows are also
  in words next to it (the latest value, the rows beside a donut or ring, each kind's time under a timeline).

## Changing these rules

This file is the authority for how the panel looks and behaves (ADR 0020). A UI change follows it, or changes it in
the open, in one of four ways.

1. **A new part** (a component the table lacks): add its row to Components, its helper to `web/app.js`, its class to
   `web/style.css` and a test, in the PR that needs it. Check the pages for hand-built copies of it first, and if
   there are any, add a guard to `tests/test_guards.py` → `TOOLKIT` with today's count.
2. **A changed rule** (a different look for a part, a new state, a reworded Formats or Words rule): its own PR, or a
   commit that says so. The rule here, the helper and its CSS, the guard and the pages change together, and the PR
   says what changed and why. A guard count may go up only in such a PR, with the reason in the PR and next to the
   count. Reversing a decision an ADR made takes a new ADR that supersedes it (`docs/dev/decisions/README.md`).
3. **A new UI library** (a chart package, an icon set, a CSS kit, a date or form library): an ADR first. It says
   what the panel's own part cannot do, and the library's size, licence and upkeep. It also says how it is vendored:
   pinned in the `Dockerfile` with its checksum, listed in `THIRD_PARTY_NOTICES.md` and in `CONTRIBUTING.md` → Set
   up, and never loaded from a CDN (`tests/test_guards.py` checks). It says how it takes the tokens in both themes
   and the winter theme, and which helper wraps it: pages call the helper, never the library. Once the ADR is
   accepted, the section here (Charts, Components) names the library as the one way, and the old way moves onto it
   in the same PR or is listed with a guard. One library per job: a second chart package is not added beside the
   first.
4. **New tokens** (a colour, a size): in `web/style.css` (both themes) and `brand/tokens.json` together; the tests
   keep them equal. A map colour also passes `tests/test_area_colours.py`.

Any of these that changes what people see starts with mockups in `docs/design/mockups/` and a maintainer's review
of them, then the PR. The PR template's UI line and `web/AGENTS.md` point back here.
