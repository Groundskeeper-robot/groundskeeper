# 0017. Every write but backup bookkeeping needs the robot on its charger

- **Status:** Accepted
- **Amended by:** 0024
- **Date:** 2026-12-05
- **Links:** design §7.4, ADR 0014

## Context
Design §7.4, the Safety help page and `docs/dev/map-writes.md` say a write to the robot happens only while it is
docked with no plan running. The code held that for a Map Studio write, a backup restore and a Wi-Fi join or forget.
A plan save or delete and a settings save (an area's, a pathway's, a dead end's) checked only that no plan was
running, and `AGENTS.md` had written that gap down as the rule. So a robot standing idle out in the yard, after a
stop or an error, took those writes. The panel knows less about such a robot than about a docked one: a start from
the Yarbo app shows only once the robot reports the plan, so "idle" can be seconds out of date.

## Decision
- **Every write to the robot other than backup bookkeeping needs the robot on its charger**, as well as no plan
  running: Map Studio writes, a restore, a Wi-Fi join or forget, and now plan and settings writes too.
- **One definition.** On its charger means the robot reports a charging status above 0 (`runs.on_charger`), the
  reading the run detector and the older write gates already used.
- **It fails closed.** No charging status reported counts as off the charger and refuses.
- **It is asked again at the last moment.** The route's gate asks before anything is sent, and the writer asks
  again just before a write's first command, for every command outside `mapwrite.BOOKKEEPING`, whichever route asked
  for the write. A bookkeeping command sent first does not answer for a write that follows it.
- **Backup bookkeeping keeps its exception**: saving, listing, renaming and deleting a robot backup change nothing
  the robot drives by, so they may go off the charger and during a plan, as before.
- A write that has started is still never cut short, and putting things back after a failed write is never held
  back by this check.

## Consequences
- A plan or a setting can no longer be changed while the robot stands idle off its charger: send it home first, or
  make the change in the Yarbo app. The editors say why ("the robot must be on its charger") and send nothing.
- A robot on its dock that reports a charging status of 0 is refused like one in the yard. Revisit if a docked robot
  is seen reporting 0. The statuses the app has a message for (3 charging failed, 4 a no-charging period, 5 charging
  delayed; `docs/dev/robot-states.md`) are above 0 and count as on the charger.
- The writer's own check reads the robot's last reported state, however old; only the routes' gates also ask that
  the data is recent.
- The rule now sits in the writer as well as in each route, so a new kind of write gets it without a gate of its own.

## Enforced by
`app/main.py` (`_pathway_write_block`, `_backup_block`, `_network_write_block`, `_write_checks`), `app/ops.py`
(`write_hold`), `app/mapwrite.py` (`MapWriter._send`, `BOOKKEEPING`), `app/runs.py` (`on_charger`),
`tests/test_docked_writes.py`, `tests/test_phase2.py`
(`test_the_writer_asks_that_the_robot_is_on_its_charger_before_it_sends`), `tests/test_network.py`.
