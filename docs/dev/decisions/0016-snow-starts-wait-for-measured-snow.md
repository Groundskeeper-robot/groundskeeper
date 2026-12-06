# 0016. Snow starts wait for measured snow, and never loosen a check

- **Status:** Proposed
- **Date:** 2026-11-29 (revised 2026-12-05, still Proposed: estimates, the cold floor and the Plower settled)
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
- **Repeats are bounded.** A window may start again once its conditions are met again, at most once an hour, and
  never while a run is open.
- **The app's Auto Schedule is flagged, not fought.** The panel reads the robot's schedules and already flags each as
  skipping the run rules (ADR 0003). A schedule record carries `is_weather_schedule` (seen as 0 in a captured
  `save_schedule` reply; the field and the app's Auto Schedule are in app 3.19.10's schedule model, static read),
  **inferred** to mark one the app made from the weather; the panel names such a schedule, and the docs say to turn
  Auto Schedule off when the panel schedules snow.

## Open before this can be accepted
A capture of an Auto Schedule record, to confirm `is_weather_schedule` marks it (a static read of app 3.20.2 shows
the app lists such records in an Auto tab but never makes one itself). The switches themselves can be read: they are
global settings, `enable_weather_schedule` (Snowfall Notification) and `enable_no_notice` (Automatically Schedules),
seen in a docked capture and the static read (`docs/dev/map-writes.md`, Global settings), so the panel could read
them with `read_global_params`. The Decision's "flagged, not fought" point should be rewritten around that before
this is accepted. (Settled on 2026-12-05 and now in the Decision: what counts as an estimate, the cold floor's figure, and
the Plower.)

## Consequences
- Owners without a depth sensor get confirm-to-start windows, not automatic ones. That is the cost of not trusting an
  area forecast to move the robot.
- The panel cannot tell a sensor at the yard from a service's modelled depth, so the depth input is the one that can
  start the robot by itself, and the setting has to say it is for a sensor at the yard.
- A snow window will match the Plower, which today runs only "any" windows (ADR 0015). It keeps the mower's Lawn dry
  and rain guard (ADR 0009), so with the dry-lawn rule on, its start in falling snow is refused; changing that takes
  an ADR that supersedes 0009.
- A sensor over a spot that drifts or is shovelled by hand will misreport; the readout shows the source and age so a
  person can see why a window waited or started.
- A window today has one outcome per day; repeats need an outcome per start.
- An area with no throw direction set makes the robot refuse a snow plan (robot error −25); the panel names it, and a
  condition being met doesn't change that.
- Each rule needs guard tests for the snow blower and for a head that does not relax anything (ADR 0009).
- Clearing after dark is ADR 0018's decision: the after-dark guard is not for a snow run (#239).
- Becomes Accepted in the PR that builds #156 with #154 and the rest of #126.

## Enforced by
- The cold floor and the Plower as a snow head (#126): `control.cold_check` in every start, and in a resume by a
  guard, an assistant or a token, unless `control.cold_floor_applies` has a fresh report of no head or another head
  (a stricter rule needs no fresh evidence); the temperature's age is the sensor's own (`temp_ts`, `Ops.air_temp_c`);
  `snow_min_temp_c` refused below −25 °C (`app/main.py`); a snow window matches heads 1 and 11
  (`scheduler.WINDOW_HEADS`). Tests in `tests/test_head_rules.py` and `tests/test_cold_floor.py`.
- To come with #154 and #156: the snow readings and the start conditions (`app/scheduler.py`, `app/weather.py`).
