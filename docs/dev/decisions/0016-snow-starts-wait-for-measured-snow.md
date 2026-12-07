# 0016. Snow starts wait for measured snow, and never loosen a check

- **Status:** Accepted
- **Amended by:** 0023
- **Date:** 2026-11-29 (revised 2026-12-05: estimates, the cold floor and the Plower settled; accepted 2026-12-06 with
  #156, the Auto Schedule point rewritten around the app's two switches)
- **Links:** #126, #154, #156, ADR 0003, ADR 0009, ADR 0015

## Context
ADR 0009 settled which mowing rules the snow blower skips (Lawn dry; the rain guard only notifies) and left the snow
blower's own rules for a later ADR "once their weather inputs are chosen". The Tempest cannot measure snow: its
haptic sensor needs a drop's impact. #154 chose the input: a Home Assistant entity, preferring a snow-depth sensor at
the yard, then a weather service's snow amount or rate (an area estimate), then a `snowy` condition with no amount.
#156 proposes start conditions built from these readings, so a schedule window can wait for, say, 2 in of new snow, or
for the snow to stop. A start on a sensor reading is the robot moving because of a number nobody looked at, and the
panel runs every schedule itself (ADR 0003), so which readings may do that is a safety decision. The official app can
also create snow schedules by itself from a forecast (Auto Schedule), with none of the panel's checks.

## Decision
- **Conditions are for snow schedule windows only.** They decide when a window wants a start; a start from Live, an
  assistant or an API token has none. A window with conditions is a snow window, not an "any" one.
- **They never loosen a check.** Every start check still applies, among them Plan is for the attached head
  (ADR 0015), No firmware update in progress (which the scheduler cannot override), battery, the yard-clear check,
  presence, the phone-app check, errors and a write in progress.
- **Only a fresh measured reading can start the robot by itself.** A snow-depth reading at the yard, under 30 minutes
  old, can meet a condition for an auto-start window. An estimate (a summed amount or rate), or a condition built on
  the `snowy` state (such as "stopped snowing"), can only open a window that asks a person to confirm. A reading is
  drawn on the map for up to 2 hours.
- **Any amount or rate entity is an estimate.** The owner maps a Home Assistant entity to the amount or rate input by
  hand, whatever it comes from (a weather service, a heated gauge). The panel names no weather service, and never
  sorts a reading into measured or estimate by its entity's name: the input it is mapped to decides.
- **The default depth never meets anything.** The depth drawn on the map when nothing is measured is for drawing only.
- **Unknown is unmet.** A missing or stale reading meets no condition, so the window waits.
- **"New snow" counts from the end of the last snow-blower run that finished its plan.** A run stopped part way, or
  one ended by a head change or opened by driving without a plan, does not reset it.
- **Conditions live on the schedule window**, beside its head, so two windows can wait for different things. (#156
  had also weighed a per-head setting in Run rules.)
- **A cold floor the setting can only raise.** No snow start below minus 25 °C (minus 13 °F), the bottom of the
  operating temperature Yarbo publishes for the robot with the Snow Blower (the comparison table on
  [yarbo.com's Robotic Snow Blower page](https://www.yarbo.com/collections/robotic-snow-blower), read 2026-12-05);
  the owner's coldest-start setting can only be warmer.
- **The Plower (head 11) is a snow head.** Every rule here applies to it as to the Snow Blower (head 1): a snow
  window matches either, and the cold floor holds for both. No Plower has been seen on a robot, so for it these rules
  rest on the head number alone (static read, app 3.19.10). ADR 0009's two relaxations stay the Snow Blower's.
- **The battery minimum is the mower's setting for now.** Cold cells hold less, so the snow blower gets a value of its
  own (#126 asks for one) once recorded snow runs show how much.
- **Repeats are bounded.** A window set to repeat may start again the same day only after a clear (a Snow Blower or
  Plower run) has finished its plan since its last start, its conditions have been seen unmet after that clear and
  are met again, at least an hour after that start, and never while a run is open (Not already running). Readings
  that flap around a threshold, or clears that keep being stopped, never start it again. A dismissed, expired or
  failed start ends the window's repeats for that day.
- **One glitch never starts the robot.** Every depth is the median of three readings (the depth now and the lowest
  since the clear that new snow counts from), and an auto-start wants its conditions met on measured readings
  without a break for 10 minutes; conditions met more briefly can still ask a person (a window that asks first).
- **The app's Auto Schedule is read and flagged, not fought.** The app's two snow schedule switches are global
  settings, not schedule records: **Snowfall Notification** is `enable_weather_schedule` and **Automatically
  Schedules** is `enable_no_notice`, shown only while the first is on and described by the app as creating a schedule
  by itself (**[static read]**, app 3.20.2; a docked capture switched the first one on with `save_global_params`,
  `docs/dev/map-writes.md`, Global settings). The panel reads them at each map refresh with `read_global_params
  {"id": 1}`, as the app does and waiting as long (60 s; **[static read]**, app 3.19.10 and 3.20.2), a read in
  Yarbo's own read-only set (**[static read]**, app 3.19.10). When both switches are on, the Schedule page says the
  robot may start snow runs with none of the panel's checks and that Automatically Schedules should be switched off
  in the app while the panel schedules snow; a reading more than a day old counts as unknown. The panel never writes
  them: the app saves the whole global record (less 12 keys) to change one, which is not a write the panel makes. It
  also keeps flagging every schedule on the robot as skipping the run rules (ADR 0003), a record with
  `is_weather_schedule` 1 among them (**inferred** to be one made from the weather; **[static read]**, app 3.20.2:
  the app lists such records in an Auto tab but never makes one itself).

## Still to confirm
- The panel's first `read_global_params` on the robot: the docked capture has the app's read and its reply, not the
  panel's. Until a reply is read the Schedule page says nothing about the switches, so the help says to switch
  Automatically Schedules off in the app while the panel schedules snow.
- What the robot or Yarbo's cloud does with `enable_no_notice` on, and whether firmware below 3.4.0 (where the app
  refuses both switches) acts on them: outside the app.
- A capture of a record with `is_weather_schedule` 1; none has been seen.

## Consequences
- Owners without a depth sensor get confirm-to-start windows, not automatic ones. That is the cost of not trusting an
  area forecast to move the robot.
- The panel cannot tell a sensor at the yard from a service's modelled depth for certain, so the depth input is the
  one that can start the robot by itself, and the setting says that only a sensor in the yard counts as measured.
  The entity picker does not offer as likely, and marks, an entity that carries an `attribution` (as weather and
  forecast integrations set) or that is named after a weather entity, as a weather service's model.
- A snow window will match the Plower, which today runs only "any" windows (ADR 0015). It keeps the mower's Lawn dry
  and rain guard (ADR 0009), so with the dry-lawn rule on, its start in falling snow is refused; changing that takes
  an ADR that supersedes 0009.
- A sensor over a spot that drifts or is shovelled by hand will misreport; the readout shows the source and age so a
  person can see why a window waited or started.
- A repeating window logs an outcome per start; the newest one decides what the window does next.
- An area with no throw direction set makes the robot refuse a snow plan (robot error −25); the panel names it, and a
  condition being met doesn't change that.
- Each rule needs guard tests for the snow blower and for a head that does not relax anything (ADR 0009).
- Clearing after dark is ADR 0018's decision: the after-dark guard is not for a snow run (#239).
- Accepted in the PR that builds #156, on top of #154 and #126.

## Enforced by
- The cold floor and the Plower as a snow head (#126): `control.cold_check` in every start, and in a resume by a
  guard, an assistant or a token, unless `control.cold_floor_applies` has a fresh report of no head or another head
  (a stricter rule needs no fresh evidence); the temperature's age is the sensor's own (`temp_ts`, `Ops.air_temp_c`);
  `snow_min_temp_c` refused below −25 °C (`app/main.py`); a snow window matches heads 1 and 11
  (`scheduler.WINDOW_HEADS`). Tests in `tests/test_head_rules.py` and `tests/test_cold_floor.py`.
- The snow readings (#154): only a depth row under `weather.MEASURED_FRESH_S` is measured (`weather.snow_now`); the
  default depth is never a reading. Tests in `tests/test_snowfall.py`.
- The start conditions (#156): `startconds.validate` (snow windows only, through `scheduler.validate`; lengths from
  `MIN_MM`), `startconds.readings` (unknown is None; every depth through `_median3`; new snow from
  `Store.last_clear_end`, a snow run that finished its plan) and `startconds.evaluate` (`measured_only`);
  `Scheduler.tick` waits quietly while they are unmet, auto-starts only on `measured_only` held for `AUTO_HOLD_S`
  and otherwise asks, and repeats only after a finished clear as above; `weather.candidates` marks a weather
  service's depth (`_modelled`); an assistant cannot make or change an auto-start
  window's conditions (`mcp_server.set_schedule_windows`). Tests in `tests/test_start_conditions.py`.
- The Auto Schedule switches: `read_global_params` is in `commands.READ_ONLY_COMMANDS` (the save, ADR 0022, sends both back as read),
  read by `Recorder._read_snow_switches`, parsed by `scheduler.snow_switches` (only a bool counts), and shown on
  Schedule's "On the robot itself" card. Tests in `tests/test_start_conditions.py`.
