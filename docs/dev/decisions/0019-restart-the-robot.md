# 0019. The panel may restart the robot, and holds starts and writes until it is back

- **Status:** Accepted
- **Date:** 2026-12-06 (accepted by ADR 0023: built before its status was changed)
- **Links:** design §10.1, §10.3; `docs/dev/protocol.md` → System; #55; ADR 0014, ADR 0017

## Context
The Yarbo app's Settings → **Restart Yarbo System** sends `restart_container` (**[static read]**, Yarbo app 3.19.10:
an empty payload, a 15 s wait for the reply). The robot then goes silent for about two minutes and comes back by
itself, idle. A restart is the usual cure for a robot that has stopped answering parts of the protocol, and until now
it meant opening the app. It is a new class of command for the panel: it does not move the robot, but it drops every
link the robot has and ends whatever it was doing, and for two minutes the panel's picture of the robot is old.

## Decision
- **`restart_container` joins the catalogue.** `shutdown` does not: once off, nothing can switch the robot back on
  from afar.
- **Who and when.** A person at the panel only (no scheduler, guard, assistant or API token); the robot on its
  charger; no plan open, a paused one included; no write and no firmware update under way; no start this panel sent
  still waiting to show in the robot's state; not already restarting. All hard, unknown fails closed, no override.
- **While it restarts nothing else goes.** From the send until the robot has been seen quiet (nothing for 30 s) and is
  then heard again, at most 5 minutes, starts and resumes are refused ("Not restarting", hard) and so is every write
  to the robot (`Controller.start_settling`). A reply with a non-zero `state` ends the hold at once.
- **Afterwards the panel only looks.** It notes the robot's return in Events and, once a full report from after the
  return has arrived, notifies if a robot that was on its charger reports no charging. It sends nothing to fix it.

## Consequences
- A robot that never goes quiet after the send holds starts and writes for the full 5 minutes, and Events say it may
  not have restarted.
- A panel restart during the robot's restart loses the follow-up (no return event, no charging look); "Robot online"
  still holds starts until the robot reports again.
- The reply text and the charging-off return come from a third-party record (unverified, ADR 0014); the reply's
  `state` is the only part the panel relies on, and the charging notice only reports.

## Enforced by
`app/control.py` (`CATALOGUE`, `check` for `restart_container` and "Not restarting", `restarting`,
`Controller.start_settling`), `app/ops.py` (`_restart_track`, `restarting`, `_check_restart`), `tests/test_restart.py`.
