# 0032. One start at a time: a claimed confirmation and a hold while a start settles

- **Status:** Accepted
- **Date:** 2026-12-08
- **Links:** ADR 0019; #69

## Context
The robot shows a plan running up to a minute after a start. The start check **Not already running** reads the
panel's run and the robot's plan flag, so in that minute it still says idle. A schedule confirmation read the
pending start, awaited the send, and cleared it only afterwards: a second **Start it** in that window (a second
phone, a double tap past the arming) queued a second `start_plan` behind the controller's lock, and it passed every
check. A resume pressed while a start settles has the same gap.

## Decision
- **A pending start is claimed before it is sent.** `Ops.confirm_pending` reads and clears it with no await between;
  a second confirm finds nothing and is told the start is already being sent. The claim is never handed back: a
  refused or failed send logs the window as failed, and a person starts again from Live. Handing it back after a
  refusal would be safe only if nothing went out, and an error part-way through a send can't prove that.
- **No start or resume while one settles.** While a start or resume this panel sent has not shown in the robot's state
  (`Controller.start_showing`, at most `LATE_WATCH_S`), `control.check` lists **No start just sent**, hard, and refuses
  another start or resume from every actor, a person's override included. `Controller.send` asks its own record under
  the lock, so the hold never depends on the context reporting it. Pause, stop and dock never wait. The hold ends
  when the start is confirmed running (its confirmation, or any check, sees the robot show the plan running; a later
  pause does not bring it back, so a Resume after one goes), or the robot refuses it in its reply (state not 0), or
  after `LATE_WATCH_S` (3 minutes). A send that raised, or failed part-way, keeps the hold: nothing proves the
  command never reached the robot. A confirmation or refusal ends only its own start's hold, never a newer one's.

## Consequences
A second press of Start in the minute after a start is refused, with the reason and when to try again. An automatic
start in that minute is refused and logged. If the robot never shows the plan, starts wait up to 3 minutes; Stop,
Pause and Return to dock are never held.

## Enforced by
`app/control.py` (`check`, `Controller.send`, `Controller.preview`), `app/ops.py` (`Ops.confirm_pending`),
`app/why.py`; `tests/test_start_claim.py` (`test_two_confirms_at_once_send_exactly_one_start`,
`test_no_start_or_resume_while_one_is_settling`, `test_stop_pause_and_dock_still_go_while_a_start_is_settling`,
`test_a_resume_goes_after_the_start_was_confirmed_running_and_the_robot_paused`,
`test_an_older_starts_confirmation_leaves_a_newer_starts_hold`, `test_a_start_the_robot_refused_holds_nothing`,
`test_a_start_whose_send_failed_part_way_still_holds`).
