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

## Built so far
The first part of this decision is built; the status stays Proposed until the owner accepts it. On acceptance,
ADR 0017 gains `- **Amended by:** 0024` (ADR 0023): sound and Find my Yarbo are sent off the charger.
- **The class:** `control.DEVICE` holds `song_cmd` (Find my Yarbo: play `find yarbo`, stop `null`) and
  `set_sound_param` (`{enable, vol, mode: 0}` or `{voice_locale}`), each in `CATALOGUE` with its own check. Both are
  for a person only, refused while the robot restarts, and sent only while map writing is on and a route to the
  robot is known (the map-writing gate, without the charger). Control does not have to be on. `cmd_buzzer` is not
  built.
- **Sound** is read from `StateMSG`, saved, read back, and put back on a mismatch.
- **Find my Yarbo** is one-shot with no reply and no confirm: it moves nothing and the robot reports no playing state.
- **Sentry Mode, the child lock and person detection** are read and shown, not written. Sentry Mode on refuses every
  start and resume as a hard check; unknown is handled as the emergency stop is (a person's start goes ahead with it
  listed, every unattended start is refused). Stop, Pause and Return to dock are never checked against it.
- **Not built yet:** writing Sentry Mode, the child lock, person detection or the geo-fence; `clear_plan_state`.
- **Not yet proved on the robot (ADR 0014):** neither command has been sent through the cloud; each needs a first
  send with the owner's go.

## Enforced by
`app/control.py` (`DEVICE`, `check`, `sentry_check`, `Controller.send`'s gate), `app/devicesettings.py` (the sound
save and read-back), `tests/test_guards.py` (the class is closed and person-only), `tests/test_sentry.py`,
`tests/test_sound.py`, `tests/test_find_yarbo.py`. Still to be built: protections only tighten.
