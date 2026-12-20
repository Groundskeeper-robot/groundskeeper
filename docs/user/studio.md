# Map Studio
<!-- order: 30 -->

The robot's map: look at it, compare versions, and edit it in a draft before anything is sent.

## Tabs

- **Yard:** your draft on top once you have edited something (the changes, the checks, and Save to the robot), then the selected
  shape with its tools, and every shape in one list. The pencil or F2 renames in place.
- **Plans:** the robot's plans and their areas. **New plan** or **Edit** sets a name and the areas, in mowing order;
  each area shows the heads it is for. When the robot's map has sidewalks for the snow blower they are listed too
  (patrol lines and path memory are planned in the app; one already in a plan is listed so it can be taken out). A
  plan with a sidewalk is a snow plan: after each change the panel checks the plan the way a send would and, if it
  would be refused (an area that isn't for the snow blower beside a sidewalk, a name already used), says why under
  the list and keeps Save off. An area with no heads set is allowed; the start check decides then. **Save to the robot…** asks first, then sends the plan (map writing has to be
  on and the robot on its charger with no plan running); the panel reads the plans back to check, and puts a changed plan back if it doesn't match.
  **Delete…** in the editor removes a plan (it asks first, and again if a schedule window starts it). **Preview** asks the robot
  for the plan's whole route, as the app's Preview does, and draws it on the map as a grey line (sky blue dot at the
  start, amber at the end) with the time it expects. The driving between areas is dashed. Nothing moves: the robot
  is asked to plan the route, not to drive it. The panel keeps the route until the map, the plan or the head changes
  or anything but a read is sent to the robot (a settings change from the panel or the app, say), and says when a
  kept route was asked; **Preview again** asks the robot anew. It asks only while no plan is running.
- **Plan order:** **↑** and **↓** beside a plan (or dragging it) move it in the robot's list, as in the app; the whole
  order is saved at once, then read back, and a different order is reported with nothing sent back.
  Map writing must be on and no plan open. **Untested on a robot**: the list says so. If a new plan's save left one
  on the robot in another shape, the panel offers to delete it; it never deletes one by itself.
- **History:** this panel's map versions and the robot's own backups. Compare any of them with the map now, or
  start a draft from one. **Save now** makes a robot backup (it asks first: it takes one of the robot's backup slots);
  the pencil renames one.
- **A robot backup before every write.** Before the panel changes the robot's map (a Map Studio send, or an area's,
  pathway's or dead end's settings) it saves a robot backup named for the write ("Groundskeeper before area 3"). The
  panel keeps one slot for these: each new one replaces its last, and your own backups are never touched. Rename it
  in History to keep it, and it is yours from then on. When it can't make one (all ten manual slots hold your
  backups, the robot doesn't answer or refuses, or a backup saved in the app at the same moment makes it unclear
  which is the panel's) the write still goes ahead, and the result says why there is no backup. A backup whose name
  the panel could not set counts as yours. Plans are not part of the map and get none.
- **More:** import and export (GeoJSON, KML, raw JSON), captured writes, and **Record an app edit**.

## Editing

Click a shape and its corners are editable: drag a corner, drag a midpoint (a dark dot between two corners) to add
one, right-click to remove one. The selected shape, the one under the pointer and one being drawn are chartreuse, a
colour no shape on the map uses. Delete removes the shape, Ctrl+Z undoes, Esc deselects. The bar under the map tools
adds areas, no-go zones, no-vision zones, pathways, sidewalks and dead ends, as points, circles or rectangles. Shift
snaps to 15° steps; Alt places freely. **Undo point** (or Backspace) takes back the last point placed.

**On a touch screen** it works the same with a finger: tap a shape to select it, drag a corner or a midpoint, or drag
a no-go or no-vision zone from inside to move it whole; two fingers still pan and zoom the map. Tap a corner to pick
it: the panel below opens, with **Delete corner** in place of the right-click. Holding Shift or Alt while drawing
has no touch version yet.

**Moving a group of corners a little at a time:** with a shape selected, Shift-drag a box over the corners to move
(Ctrl+Shift-drag adds more, Shift-click one corner, or tap it, to add or drop it). The picked corners turn chartreuse
and a panel opens:
its arrows, or the arrow keys, move them north, south, east or west by the step you set (1, 2, 5, 10 or 25 cm, or
type any value from 0.5 to 100 cm; the step is remembered). The panel shows how far they have moved since you picked
them. Moves in quick succession are saved as one draft edit, so one Ctrl+Z takes back a burst. Esc or Done drops the
picks; Pick all corners nudges the whole shape; **Delete corner** removes the picked ones (a shape keeps at least
three, a path two), in one edit that one Ctrl+Z puts back.

**Tidy** (Clean up, Straighten, Round, Smooth, Square) previews each change as a dashed outline first. A no-go zone
only grows and an area only shrinks.

**Obstacles** (map tools) shows the obstacles the robot detected, as on Live ([Live → Obstacles](#help/live)), but
a tap selects or draws as usual rather than opening the obstacle's details. A real one that keeps stopping a run is
a candidate for a no-go zone drawn here. The panel never changes the robot's obstacle list.

## Saving to the robot

Map writing must be on ([Safety](#help/safety)) and the robot docked and idle. No-go zones, pathways and dead ends can be
added, changed and deleted; areas can be reshaped, renamed and given their heads in place (the toggles under the
selected area: lawn mower, snow blower, blower, Smart Cover, at least one); no-vision zones can be added, deleted,
switched on or off, reshaped and renamed (adding one asks first: the robot ignores its cameras inside it); the snow
blower's sidewalks can be added, reshaped, renamed and deleted (see Sidewalks below). Adding areas stays in the
Yarbo app, and so does a no-vision zone's obstacle bypass (shown with the app's names
for it). A changed pathway or dead end is saved as a new one and the old one deleted (the robot gives it a new id);
its settings go with it, each read back: a pathway's mow settings, and a dead end's. A pathway that has its own snow
blower settings can't be reshaped here yet: carrying those over isn't tried on a robot, so the send is refused rather
than resetting them to the robot's defaults (reshape it in the Yarbo app). A pathway still on the defaults reshapes
as usual. Every write is read back; a mismatch
undoes everything sent.

**Deleting an area** is its own action, not part of a send: select the area and use **Delete area…** in its card (the
trash icon and the Delete key open the same thing). It is refused while a plan uses the area, a pathway, dead end or
sidewalk links to it, a no-go zone belongs to it, or a draft is open; the card says which, with links to them. Its mow
settings go with it, and only restoring the whole robot backup in History brings it back (that also deletes every plan
and resets every area's settings). The panel keeps the map, the plans and every area's mow settings first, and tries
to make a robot backup too; when that can't be made (all ten manual slots hold your own backups, say), the delete
still goes ahead and the note says so. Afterwards the panel puts back any other area or area's mow settings, and any
plan, that the robot changed. Any other change (a no-go zone or pathway, say) is only reported, for you to check; the
note in the card says what happened.

An area's **Mow settings** (select it) are laid out as in the Yarbo app and saved to the robot once you confirm:
moving speed, obstacle avoidance mode, boundary obstacle avoidance, mowing height, target height, route pattern,
route angle and, under Advanced settings, perimeter direction, turning mode, overlap, the transit path offset, module
gap, mowing order, no-go zone edges, edges order, perimeter mowing and its laps, and the buffers. Changing the
obstacle avoidance mode also changes the robot's sensor bits for the area, as the app does; changing the mowing
height switches Target height off, as the app does.

**Route pattern** is Parallel, Spiral, Checkerboard, Diamond or Adaptive, with a small drawing of the chosen one.
Checkerboard and Diamond are Parallel with the lanes turned 90° or 60° from one mow to the next; Adaptive lets the
robot pick the lanes for the area's shape (both as the app describes them, not yet watched on a robot). Spiral can't
be used with the U-Turn turning mode, as in the app: while one is set the other is crossed out, with the reason.
Picking Parallel after Checkerboard or Diamond also turns their lane rotation off; without that the robot reads it
back as the same pattern again. Spiral keeps the route angle as it is, so save an angle change on its own.

**Boundary obstacle avoidance** decides whether the robot steers round obstacles on its boundary laps. It is a
different setting on the Mower Pro and on the other mowers, so, like the mowing height, it is read only until the
panel has seen a mower head.

**Mowing height** steps through the app's heights for your mower head, in 0.1 in: the Mower Pro's (0.8 to 4.0 in) or
the other mowers' (1.2 to 4.0 in). The panel uses the head on the robot, or, with another head on (the snow blower
in winter), the mower head it last saw mowing; until it has seen one, the height is read only. Below 2.7 in it shows
Yarbo's advice against cutting that low.

Map Studio uses the panel's one unit system, **Settings → Lawn conditions → Units**. With metric (the default) the
mow settings, the heights and the low-cut warning are in cm and m, and lengths and areas in m, m² and km; with US
they are in inches and feet as the app shows them, and lengths in ft, ft² and mi. The robot stores the same values
either way. The fine tools (the nudge step, Tidy's tolerance) stay in cm.

**Restore defaults** puts every mow setting of the area back to what the robot starts a new area with, as the app's
restore does. It asks first; **Undo restore** puts the area's earlier settings back in full. Before any area settings
save or restore the panel reads every area's settings and keeps a copy, so the earlier values are never lost.

A pathway's **Mow settings** (select it) are read from the robot and saved to it once you confirm: speed, obstacle
sensing, trimmer, **blades on**, blade height (the same heights as an area's), turning mode (Smart Turn or Zero
Turn), module gap, and the **transit path offset** with its range and step, in the same units as an area's (the offsets move in the robot's 0.1 m steps: 10 cm in metric). Saving any settings (an area's, a pathway's, a dead end's) needs the same as sending the map: map writing on
and the robot on its charger with no plan running. Otherwise they are shown read-only, with the reason.

Settings come per head: the robot keeps each head's settings apart. A selected area shows those of the heads it is
for, and only those; a pathway, which any head can use, shows them all. With more than one there is a tab each,
**Mow**, **Blow** and **Snow** (and **Smart Cover**), opening on the head on the robot. A patrol line (a sidewalk
for the Smart Cover) has the Smart Cover tab only. A lawn mower area (or one with
no heads set) has its **Mow settings**; a snow blower area has **Snow settings** only. A sidewalk the snow blower
clears has its Snow settings too (a patrol line or path memory has none). Use the tabs with a click, or with the
Left and Right arrow keys once one has focus. Blow says it is set in the Yarbo app. **Smart Cover** reads the
area's, pathway's or patrol line's settings from the robot and shows them read only, with the app's names where the
app's code settles them (patrol level, what it detects, alerts, notifications), marked where they are inferred, and
the robot's number where the meaning isn't known. Change them in the Yarbo app.

**Snow settings** are read from the robot when the tab opens (**Refresh** reads them again). Each row shows the
number the robot stores and, where the panel can tell, the app's name for it. The app's words come from a reading of
its code, and the robot's answers have been seen from a real robot only a few times, so a value the panel can't place
shows as the bare number, and a missing one as "—".

The settings the Yarbo app's page has can be changed here: pick a value, then **Save** (it lists each change, old
and new, and asks first). An edited
row drops its "On the robot" line until it is saved. The save makes a robot backup first, sends the whole record as
the app would, reads it back and checks every value; a mismatch puts the old settings back. **Reset** drops your
edits. Saving needs the same as the mow settings (map writing on, the robot on its charger, no plan running);
otherwise the rows are read only, with the reason. "On the robot's defaults" means nobody has opened those settings
in the Yarbo app yet; the panel won't save over the defaults, so open them once in the app (the app saves them when
they are only opened, even with nothing changed), then change them here. The snow saves have been tried on a real
robot for an area, a pathway and a sidewalk.

Some of the app's numbers depend on the robot's body (its model). The panel works the body out from the robot's
serial number, as the app does, and the info mark by **Snow settings** names it; the serial itself never leaves the
panel's server. When the serial doesn't say, the rows give the numbers for every body, as below. Editing follows the
body too: a first pass's Auger speed mode offers that body's four numbers, or every body's when the panel can't tell
(a pathway's always offers every body's, since which table the app's pathway page uses isn't known). The deflector is
saved from 0 to 42 on every body: the app allows 55 on one body, but which body that is has only been worked out, so
a stored number above 42 is shown and not changed.

- **First pass** (and **Second pass** when Work twice is on, with an area's **Offset**, the second pass shifted by half
  the line spacing):
  - **Auger speed mode**: Quiet, Balanced, Power or Turbo. The numbers behind the modes depend on the robot's body:
    the app calls one body EssentialCore and gives it its own table. With the body known, the mode is named from its
    table (1600 is Quiet on EssentialCore, Power on any other body). Without it, a mode is named when one mode, on
    any body's table, is within 50 of the stored number (1700 is Balanced on the one body that has it; 1600 stays a
    number).
  - **Deflector angle: upper / lower**: the two ends of the app's deflector slider, with the degrees the app shows:
    50 minus the stored number on EssentialCore ("42 · 8°"), 71 minus it on the body the app calls UniversalBody
    ("42 · 29°"). Which bodies take which is partly worked out rather than read from the app, so on any other body,
    or when the body isn't known, the row gives both: "42 · 29° (8° on some robots)".
  - **Auger minimum height**: a push-rod position, 10 to 64; a larger number is a lower auger (10 is about 5.1 cm,
    64 is 0).
  - **Moving speed**: Slowest 0.3 to Fastest 0.7 m/s.
  - **Cleaning mode**: Thin snow (under 2 in) or Heavy snow (over 2 in).
- **Area**: **Overlap** (0, 15 or 30 cm; the robot stores 0.6 m less the overlap) and **Work twice**.
- A **Pathway** has one set of these settings, not a first and second pass, so its rows are listed under Pathway,
  with **Obstacle avoidance (Beta)**, a switch the Yarbo app's pathway page also has (read only here: that the
  switch is this value is a guess). The app's pathway page has no
  Cleaning mode, Overlap or Work twice, and the robot keeps none of them for a pathway.
- For a pathway or a **Sidewalk**, Cleaning mode, Overlap, Work twice and Offset show only when the robot keeps a
  value for them: for a sidewalk it keeps only Work twice.
- **Not in the app**, with **Fine control** on: the chute angles, an area's or a sidewalk's obstacle switch and every
  other value in the robot's record, as stored. These are read only; a save sends them back as read.

The draft is shared by every open window. An edit from a window that is out of date is refused and that window
reloads.
**Save to the robot** sends the draft you confirmed: if it changed while the confirm dialogs were open, the save is
refused and Map Studio shows the draft as it is now. Look it over again before saving it.

## Sidewalks

A sidewalk is a walk the snow blower clears along a line. **+ Sidewalk** draws one; a new sidewalk is always the snow
blower's. Reshaping or renaming one changes it in place, so it keeps its place in your plans and its snow settings.
Deleting one asks first (its snow settings go with it), and a sidewalk a plan uses can't be deleted: take it out of
the plan first. Patrol lines (Smart Cover) and path memory (trimmer) are listed with the sidewalks but are changed
in the Yarbo app; edits to them stay in the draft.

## Dead ends

A dead end is a route the robot drives out along and back the same way (to a shed, a side gate). **+ Dead end** draws
one: start inside an area and click outwards. Select one on the robot for its settings: speed, blades on, trimmer
(read back and checked, like a pathway's). Reshaping or renaming sends a new one and deletes the old, and its settings
go with it.
