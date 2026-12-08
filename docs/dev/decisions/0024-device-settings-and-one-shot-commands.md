# 0024. Robot device settings and one-shot commands: who, when, and which way

- **Status:** Accepted
- **Date:** 2026-12-06
- **Links:** #228, #323, #329, #330; ADR 0002, 0005, 0014, 0017, 0019, 0022

## Context
The app sends a family of commands that are neither runs nor map writes: the robot's sound (`set_sound_param`), Find
my Yarbo (`song_cmd`, `cmd_buzzer`), the child lock (`set_child_lock`), Sentry Mode (`set_sentry_mode`), the robot's
own person detection (`set_person_detect`), the geo-fence switch (`enable_elec_fence` in the global settings record),
and clearing a stopped plan's error (`clear_plan_state`) (**[static read]**, Yarbo app 3.19.10). The panel has two
command classes today, run commands (`control.CATALOGUE`, `check`) and map writes (`MapWriter`, ADR 0014 and 0017),
and none of these fits either cleanly. Several are protections: turning person detection or the fence off makes the
robot less safe; the child lock and Sentry are owner choices both ways. Each issue asked for its own ADR; one class
answers them together.

## Decision
- **A third class, device settings and one-shot commands,** in the catalogue with its own checks. Each command is
  listed by name; anything not listed stays refused.
- **Map writing is their switch.** They are behind the same switch as map writes, not a new one, and go through
  `RobotLink` and the control log like every command.
- **No charger, except the global record.** Sound, Find my Yarbo, the child lock, Sentry and person detection may be
  sent wherever the robot is. Anything written through `save_global_params` (the fence switch among it) keeps ADR
  0017's charger rule and ADR 0022's whole-record care: read, change the one field, write, read back.
- **Protections only tighten from the panel.** Person detection and the geo-fence may be switched on, never off: off
  stays in the app.
- **Owner choices go both ways, with a danger confirm, by a person.** The child lock and Sentry may be turned on and
  off by a person at the panel (ADR 0025), each with a danger confirm that says what the robot will and won't do.
  No scheduler, guard, assistant or API token sends them.
- **The whole class is person-only to start with,** sound and Find my Yarbo included. Opening one of them to an
  assistant or an API token is a later decision.
- **`clear_plan_state` is a resume.** It gets every check a resume gets, and the same actors.
- Every setting is read back where the robot reports it; a mismatch is reported and, for a setting, put back.

## Consequences
- The fence and person detection can't be switched off from the panel even by their owner; the app stays the way.
- No charger for sound, the child lock or Sentry means one can land mid-run, as from the app. What the robot does
  with Sentry or the child lock switched on mid-run is a static-read question to settle before each is built.
- Each command is still proved on the robot under ADR 0014 before it is offered (with the owner's go each time).

## Built
Accepted by the owner in the PR that built it. Everything in this decision except `clear_plan_state` is built;
`clear_plan_state` waits for a capture (#228) and, when built, follows the rule above. ADR 0017 carries
`- **Amended by:** 0024` (sound, Find my Yarbo and the protections are sent off the charger) and ADR 0003 carries
`- **Amended by:** 0024` (ADR 0023), for the amendment below.
- **Offered before the first proof, marked.** The owner chose to offer these commands before their first robot proof,
  each marked "untested on a robot" in its row and confirm (`control.UNPROVED`), as ADR 0025 marks heads nobody here
  owns, rather than keep them off until a **Replayed on a robot** line exists (AGENTS.md). The owner's go is still
  asked for each first send; a command's mark comes off when its line is recorded in `docs/dev/protocol.md`.
- **The class:** `control.DEVICE` holds `song_cmd`, `set_sound_param`, `set_sentry_mode`, `set_child_lock` and
  `set_person_detect`, each in `CATALOGUE` with its own check. All are for a person only, refused while the robot
  restarts, and sent only while map writing is on and a route to the robot is known (the map-writing gate, without
  the charger). Control does not have to be on. The ones that are settings (`control.SAVED`) go out only from
  `app/devicesettings.py`'s saves, never from `/api/control/send`. `cmd_buzzer` is not built.
- **Sound** is read from `StateMSG`, saved, read back, and put back on a mismatch.
- **Find my Yarbo** is one-shot with no reply and no confirm: it moves nothing and the robot reports no playing state.
- **Sentry Mode** goes both ways with a danger confirm, read back from `StateMSG`. On a mid-plan switch-on, the static
  read leaves what the robot does open (it needs a capture), so the panel switches Sentry Mode **on only with no plan
  open**, a paused one included, no start of the panel's still settling and the robot's planning flag down; unknown
  refuses, a planning flag missing or not a whole number too; off goes any time. Sentry Mode on refuses every start and resume as a hard check; unknown is handled as the
  emergency stop is. Stop, Pause and Return to dock are never checked against it.
- **Sentry Mode on is held as on from the send.** Once the panel sends it, every start and resume is refused, from
  anyone, until a report stored after the send says what the robot has. A robot refusal (reply state not 0) or a send
  that never went out ends the hold; an unanswered send keeps it until a later report. If nothing is reported again
  it ends after the Robot online limit, when the last report is stale as well, so the unknown rule holds instead.
- **The child lock** goes both ways the same way, **to a Yarbo Mini only** (the app sends it to no other model; an
  unknown model refuses). Untested on a robot: nobody here has a Mini. Other robots show it read-only with the reason.
- **Person detection** goes on only, with the plain confirm; a put-back never switches it off.
- **Every switch needs the page's confirm.** Sentry Mode, the child lock, person detection and the geo-fence alert are
  saved only with `confirm: true` from the page's confirm (danger or plain); the server answers 400 without it.
- **The geo-fence alert** (`enable_elec_fence`, the switch whose text promises a notification when the robot leaves
  its geo-fence) goes on only, with the plain confirm, through the global-record writer (`app/geofence.py`) and so on
  the charger with no plan, read back and put back on a mismatch. A put-back restores the record as read, so it can
  set the switch back to off; that is the restore, not an off from the panel.
- **No-charging periods** are shown read-only in Robot → Settings → Charging. The panel sends no period command.
- **Not built yet:** `clear_plan_state` (needs a capture first, #228).
- **Not yet proved on the robot (ADR 0014):** none of these commands has been sent from the panel through the cloud;
  each needs a first send with the owner's go.

## Amends 0003
A no-charging period (`save_no_charge_period` and its siblings, made in the Yarbo app) is a device setting, not a
schedule in ADR 0003's sense: it starts nothing; it only keeps the robot from charging for a daily time range
(**inferred** from the static read, app 3.20.2). 0003's "never writes a robot-side schedule" does not cover it. The
panel still sends no period command; it shows them, and the existing no-charge check keeps a window from starting on
a battery the robot was not allowed to top up.

## Enforced by
`app/control.py` (`DEVICE`, `SAVED`, `check`, `sentry_check`, `Controller.send`'s gates), `app/devicesettings.py`
(the sound and protections saves and read-back), `app/geofence.py` (the one key, on only), `tests/test_guards.py`
(the class is closed and person-only; protections only tighten), `tests/test_sentry.py`, `tests/test_sound.py`,
`tests/test_find_yarbo.py`, `tests/test_protections.py`.
