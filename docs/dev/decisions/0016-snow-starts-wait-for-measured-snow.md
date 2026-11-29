# 0016. Snow starts wait for measured snow, and never loosen a check

- **Status:** Proposed
- **Date:** 2026-11-29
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
- **Start conditions only decide when a start is wanted.** They never loosen a check. Every start check still applies,
  among them Plan is for the attached head (ADR 0015), No firmware update in progress (which the scheduler cannot
  override), battery, the yard-clear check, presence, the phone-app check, errors and a write in progress.
- **Only a fresh measured reading can start the robot by itself.** A snow-depth reading at the yard, under 30 minutes
  old, can meet a condition for an auto-start window. An estimate (a summed amount or rate) can only open a window
  that asks a person to confirm. A `snowy` condition alone meets no amount condition. A reading is drawn on the map
  for up to 2 hours.
- **The default depth never meets anything.** The depth drawn on the map when nothing is measured is for drawing only.
- **Unknown fails.** A missing, stale or estimated reading counts as unmet for assistants and API tokens, as the other
  run rules do.
- **"New snow" counts from the end of the last snow-blower run that finished its plan.** A run stopped part way, or
  one ended by a head change or opened by driving without a plan, does not reset it.
- **Conditions live on the schedule window**, beside its head, so two windows can wait for different things.
- **A cold floor the setting can only raise.** No snow start below −25 °C, the minimum Yarbo publishes; the owner's
  coldest-start setting can only be warmer.
- **The battery minimum is the mower's setting for now.** Cold cells hold less, so the snow blower gets a value of its
  own once recorded snow runs show how much.
- **Repeats are bounded.** A window may start again once its conditions are met again, at most once an hour, and
  never while a run is open.
- **The app's Auto Schedule is flagged, not fought.** The panel reads the robot's schedules (ADR 0003); a schedule
  record carries `is_weather_schedule` (seen in a capture, 0 there), **inferred** to mark one the app made from the
  weather. The panel flags such a schedule as skipping the run rules, and the docs say to turn Auto Schedule off when
  the panel schedules snow.
- These rules are the snow blower's only (head type 1, as in ADR 0009).

## Open before this can be accepted
1. A capture of an Auto Schedule record, to confirm `is_weather_schedule` marks it, and whether the app's toggle
   itself can be read.
2. Which weather services' snow amounts count as an estimate worth offering (Pirate Weather and Tomorrow.io are the
   candidates in #154), and whether their entity names can be picked out reliably.
3. Whether the Plower (head 11) gets these rules too; no Plower has been seen on a robot.

## Consequences
- Owners without a depth sensor get confirm-to-start windows, not automatic ones. That is the cost of not trusting an
  area forecast to move the robot.
- A sensor over a spot that drifts or is shovelled by hand will misreport; the readout shows the source and age so a
  person can see why a window waited or started.
- An area with no throw direction set makes the robot refuse a snow plan (error −25); the panel names it, and a
  condition being met doesn't change that.
- Each rule needs guard tests for the snow blower and for a head that does not relax anything (ADR 0009).
- Clearing after dark stays as ADR 0009 left it, to be revisited once snow runs have been recorded (#239).
- Becomes Accepted in the PR that builds #156 with #154 and the rest of #126.

## Enforced by
Nothing yet. To be added with #126, #154 and #156: `app/scheduler.py`, `app/control.py`, `app/weather.py` and guard
tests in `tests/test_head_rules.py`.
