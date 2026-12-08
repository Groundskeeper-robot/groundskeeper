# 0027. Map drift correction: the panel shows drift and never sends `correct_map`

- **Status:** Accepted
- **Date:** 2026-12-07
- **Links:** #326; ADR 0002, 0014, 0017, 0025; `docs/dev/protocol.md` → Map drift correction

## Context
The Yarbo app has a "Correct Map Drift" item in its map view's More menu. What it does there, **[static read]** (app
3.20.2, the same command in 3.19.10; details in `docs/dev/protocol.md`):

- It sends `correct_map {}` and nothing else: no backup first, no read before or after, and no confirm in this path.
  The app carries a confirm text (the dock not moved, the robot parked on it, a strong RTK signal), but no code
  was found that shows it. It waits 15 s; for a refusal the app shows −3 as a charging station read error, −4
  as not charging and −5 as no fixed RTK (the app's texts; when the robot returns each is not captured). The app's "Map drift corrected" text is not used either: a success shows nothing.
- The app raises "Map drift detected, please correct before proceeding" from one flag in the robot's compact status
  word `bds`. No named field for it was found in the device message.
- After a change of positioning service, the app's guide tells the owner the change causes map drift and to pick
  Correct Map Drift. The app's assistant can send it too.

Not settled by the read: what the robot changes. **Inferred**: it re-anchors the map to the dock as the robot now
measures it, moving every area, pathway, no-go zone and dead end at once, or moving the dock's recorded position.
Whether a robot backup taken before it (`map_recovery`) puts the old map back is not known, and that restore also
deletes every plan and resets every area's settings (`docs/dev/map-writes.md` → Map backups).

So one command, with no harmless test object (it acts on the whole map) and no identity replay (it carries no
record, ADR 0025), can move every boundary a bladed robot mows by, based on a reading the panel cannot check: that
the dock has not moved and the robot sits square on it. A wrong correction is a map the robot drives off its lawn by.

## Decision
Agreed by the maintainer on 2026-12-08, as recommended:
- **The panel never sends `correct_map`.** It stays out of the catalogue and of the write commands, for every actor.
  Correcting drift stays in the Yarbo app, with the owner at the robot.
- **The panel shows drift instead.** When the robot's report carries the map-drift flag, Live and Health say so
  ("Map drift detected: correct it in the Yarbo app, More → Correct Map Drift"). A report without the flag shows
  nothing; no start is refused on it until a capture shows the panel receives the flag at all.
- **The panel shows what a correction did.** When a fresh map read moves every feature by about the same offset, Map
  Studio's history names it a map shift with its distance and direction, not an edit, so the owner can see how far
  the app's correction moved the yard.

## Consequences
- The panel cannot fix drift; the owner opens the app. That matches the robot's own preconditions (docked, charging,
  fixed RTK) and keeps the one check the robot can't make (the dock has not moved) with a person standing there.
- Showing the flag needs the panel to receive `bds` (or a named field) through the cloud; that is not yet known. If
  it never arrives, the warning stays empty and the history's shift view is the only signal.
- A whole-map shift is shown as such, so it is not mistaken for many small edits.

**What would change it:** a capture of the app's correction (the map before and after, and a backup restore of it)
that shows exactly what moves and that the old map comes back; and the maintainer wanting it in the panel. Then a new
ADR could allow it for a person only: a robot backup first, docked, charging and RTK fixed checked by the panel, a
danger confirm that says the dock must not have moved, the map read back and the shift shown, never automatic.

## Enforced by
`app/control.py` (`CATALOGUE` has no `correct_map`) and `app/commands.py` (`check_command`);
`tests/test_guards.py` `test_the_robot_is_sent_nothing_but_run_commands_and_captured_writes`;
`tests/test_app_drives.py` `test_the_panel_never_sends_the_drift_correction_or_an_app_drive`.

## Built
- `app/telemetry.py` `map_drift`: bit 53 of the top-level `bds`, a whole number (a digit string is read too);
  anything else is no value, never "no drift". The cloud copy carries `bds` in some snapshots only, so `app/recorder.py` holds the last value seen and logs a `map_drift` event when it
  turns on (not for the first report after a restart).
- Live's status card and Health → Errors show the line in amber while it is set, with where to correct it in the
  app (`web/app.js` `driftNote`, `driftText`).
- `app/mapshift.py`: Map Studio's History names a version that moved every area, pathway and no-go zone by the same
  offset (within 0.15 m of each other, at least 0.2 m) a map shift, with its distance and direction (the
  maintainer's call, 2026-12-08). `tests/test_app_drives.py`, `tests/test_map_shift.py`.
