# 0028. Waypoint navigation and Follow Me: the panel recognises them and never starts them

- **Status:** Accepted
- **Date:** 2026-12-07
- **Links:** #331, #22; ADR 0002, 0005, 0014, 0023; `docs/dev/protocol.md` → Waypoint navigation and Follow Me

## Context
The Yarbo app can move the robot outside a work plan in two ways. **[static read]** (app 3.20.2, the same commands
in 3.19.10; details in `docs/dev/protocol.md`):

- **Waypoint navigation.** The owner taps a target on the map; the app refuses one inside a no-go zone or off every
  area, pathway and patrol line (its own check, not the robot's), warns on a weak RTK signal and in tow mode, then
  sends `start_way_point {"points": [{x, y, phi}, ...]}` in the map's local frame, with no reply awaited. It sends no
  blade or head command with it. A paused drive is resumed with `resume_way_point {}`, also unanswered. The app
  reads a drive from `StateMSG.on_mul_points` 1, and a paused one from `planning_paused` 13, which it titles
  "Waypoint Navigation" (how the app interprets the fields; no capture shows the robot reporting them).
- **Follow Me (Beta)** is on the app's camera page. The app's text says the robot follows a person with its own
  vision, so it follows whoever the cameras pick, not the phone's position (#331 guessed the phone). Start sends
  `set_follow_state {"state": 1}`, re-sent every 2 s while it runs; `hands_free_follow {state}` (15 s reply) lets it go
  on with the phone's screen off, which the app says to use with caution. The app reads `robot_follow_state` (no capture
  shows the robot reporting it); the SDK shows it as an on/off "Follow Mode" (**inferred** 1 on, 0 off; the app stores it and no reader was found).

Not settled: whether the blades or the head run during either, how the robot treats a point inside a no-go zone or
off the map when the app's check is skipped, and whether a waypoint drive shows as a plan in the robot's planning
fields (and so as a run in the panel). Today the panel names neither: pause 13 is in none of its tables, so a paused
waypoint drive reads as "Paused by the robot (reason 13)".

Both move a bladed robot to where a person points it, and Follow Me needs the person beside the robot by design. ADR
0002 (amended by 0023) allows motion only through the panel's catalogue, which has neither.

## Decision
Agreed by the maintainer on 2026-12-08, as recommended except for the guards on a waypoint drive, which stay:
- **Recognise, read only.** The panel reads `on_mul_points` and `robot_follow_state` (tolerating their absence) and
  names pause 13. `on_mul_points` 1 counts only off the charger with no plan under way (`planning` 1, 2 or 3): a flag
  left over after a drive must not make a docked robot a drive, nor tag a mow (maintainer's call, 2026-12-08). Live says "Waypoint drive (from the app)" or "Following a person (from the app)"; a stretch of
  either is labelled as such in the history, not counted as a mow or an unknown run. A plan and a drive from the app
  are runs of their own: one that starts within the idle time of the other ends that run, so a mow is never kept in a
  drive's run. No new request is needed: both are in the device message the panel already reads.
- **Never start them.** `start_way_point`, `resume_way_point`, `set_follow_state` and `hands_free_follow` stay out of
  the catalogue for every actor. Follow Me is out for good: the panel has no view of whom the robot follows.
- **The guards stay on a waypoint drive.** A detected waypoint drive moves a bladed robot as a plan does, so every
  guard that acts on a run acts on it the same way (a person or pet in view, rain, everyone leaving), and resuming
  after one stays opt-in (ADR 0005, unchanged). They watch it from when it is recognised, before it moves and opens
  a run, as they watch a plan. Recognising a drive only adds coverage; nothing is exempted. What the
  robot does with a guard's pause or dock mid-drive needs a capture; until then the guard's own retry and its
  notification say what it saw.
- **Follow Me** keeps whatever guard coverage it gets today: this ADR adds none and removes none. Whether a guard
  should act on it (the person in view is its target) is left to a later ADR, once a capture shows how it reports.
- A person's Stop and Return to dock stay on Live, as for any state; what the robot does with them mid-drive needs a
  capture, so Live says so.

## Consequences
- An owner who drives the robot from the app sees it named in the panel instead of an unknown pause or a phantom run.
- The panel offers no "go to this spot", so a missed patch (#22) is still mown from the app or by a plan.
- Until a drive has been seen, how the run detector treats one is a guess; the label may need tuning once observed.

**What would change it:** for waypoints, a capture of a drive from the app (the point list, the blades, the robot's
planning fields, and what Stop and a no-go point do) and a use the panel needs; then a new ADR naming
`start_way_point` as a catalogue command with a plan's start checks, blades off, and the app's no-go and on-map
checks on the server. For Follow Me, nothing short of the panel seeing what the robot follows.

## Enforced by
`app/control.py` (`CATALOGUE` has none of the four) and `app/commands.py` (`check_command`);
`tests/test_guards.py` `test_the_robot_is_sent_nothing_but_run_commands_and_captured_writes`;
`tests/test_app_drives.py`.

## Built
- `app/telemetry.py` reads `StateMSG.on_mul_points` and `StateMSG.robot_follow_state` (absent is unknown) and names
  pause 13 "waypoint navigation" (`app/why.py`: resume or end it in the app).
- `app/runs.py`: a waypoint drive is its own activity, "waypoint drive (from the app)", even standing still; the
  guards act on it with no plan open (`app/ops.py` `BUSY`), and a start is refused while one runs (Not already
  running). Follow Me keeps the activity it had, and the guard coverage with it; it is named on Live only.
- A run started by either is stored with its kind (`runs.kind`); Runs tags it and filters by it, and Insights leaves
  those runs out.
