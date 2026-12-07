# 0024. Robot device settings and one-shot commands: who, when, and which way

- **Status:** Proposed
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

## Enforced by
To be built: `app/control.py` (the new class in `CATALOGUE`, its checks), `tests/test_guards.py` (the class is
closed, protections only tighten, person-only commands).
