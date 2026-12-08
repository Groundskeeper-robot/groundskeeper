# 0030. Clearing a robot error (`clear_plan_state`) is sent as a resume, by a person, for the app's codes only

- **Status:** Proposed
- **Date:** 2026-12-07
- **Links:** #228; ADR 0002, 0005, 0014, 0024; `docs/dev/robot-states.md` → Confirming a dialog sends
  `clear_plan_state`

## Context
**[static read]** (app 3.19.10, rechecked in 3.20.2): when the owner confirms one of 46 error or pause dialogs (32
planning errors, 4 recharge errors, 10 pauses), the app sends `clear_plan_state {"state": <code>}` with the code that
opened it, and nothing else: no reply is awaited, no resume follows, nothing is read. Dismissing a dialog sends
nothing; −12 (WP005) gets only a toast and −25 nothing. In 3.20.2 a trimmer's error may first open a guide page, whose
completion sends the same command. The SDK doesn't have it.

ADR 0024 decided the rule in one line: `clear_plan_state` is a resume, with every check a resume gets. It left the
build waiting for a capture. This ADR writes that rule out.

**What the static read can't settle.** The app's code only says what the app sends; what follows on screen comes from
the robot's next reports. Whether the robot then only drops the shown code, ends the plan, or carries on by itself is
firmware behaviour, and the app shows no text that says which. A command that may set a stopped bladed robot moving
must be seen doing so before it is offered.

## Decision
Agreed by the maintainer on 2026-12-08, as recommended:
- **A resume.** `clear_plan_state` is in the run catalogue, and `control.check` gives it every check a resume gets:
  Control on, the emergency stop released, Sentry Mode off, no restart under way, the guards' conditions (yard clear,
  rain, dark) as for a resume, and whatever a resume needs that is added later.
- **By a person only.** Narrower than a resume's actors: no scheduler, no guard auto-resume (ADR 0005), no assistant,
  no API token. This amends ADR 0024's "the same actors"; the PR that builds it and marks this Accepted adds the
  Amended by line to ADR 0024.
- **The app's codes only, and only the one showing.** The panel offers "Clear this error" only for the 46 codes whose
  dialog sends it, only while the robot reports that exact code in that field, and sends exactly that code. Never
  −12, −25, a code outside the list, or a code that has since changed. A confirm names the error and says the robot
  may carry on.
- **Once, confirmed by state.** No reply comes, so the panel watches the field: the code gone within a short wait is
  done; still there is "not cleared". Nothing repeats it.
- **After the capture.** Built only once the capture below is recorded in `docs/dev/robot-states.md`; if it shows
  the robot carries on by itself, the confirm says so; if it shows the plan ends, the action is named "Clear and end".

**The capture still needed.** With the panel recording (telemetry, and Map Studio → Record an app edit for the app's
messages), the owner confirms one of these dialogs in the Yarbo app, at least once each kind:
1. **A pause dialog mid-plan** (bumper 5 or track slippage 6 are the common ones): the decisive case. Record
   `on_going_planning`, `planning_paused`, `error_code`, `on_going_recharging`, `plan_msg` and the position for two
   minutes after the confirm, before anyone presses Resume. Moving without a resume makes it a resume in fact; staying
   paused makes it an acknowledgement.
2. **A planning error at the dock**, for example −13 (the head doesn't support the plan; **inferred** to be raised
   before the robot leaves the dock): shows the command's payload and which fields reset, with nothing moving.
Real codes and timings stay with the maintainer; only the behaviour goes in the docs.

## Consequences
- The panel can't clear an error until the capture exists; the owner uses the app, as today.
- An error the panel clears gets the same scrutiny as a resume, so clearing can't be a way round a guard.
- The 46 codes need one table saying which are clearable (today they are spread over `app/telemetry.py` and
  `app/why.py`), as #228 notes.

**What would change it:** a capture showing the robot only drops the code and never moves until a resume; then the
maintainer may treat it as a lighter command (still a person's, still the app's codes only).

## Enforced by
Nothing yet: `app/control.py` (`CATALOGUE` has no `clear_plan_state`), `tests/test_guards.py`
`test_the_robot_is_sent_nothing_but_run_commands_and_captured_writes`. When built: `control.check` and its tests.

**Still Proposed** until the capture above is recorded and the command is built from it: the catalogue entry with a
resume's checks and the person-only rule, the table of the 46 clearable codes, the offer only for the code showing,
and the confirm-by-state. The PR that builds it marks this Accepted.
