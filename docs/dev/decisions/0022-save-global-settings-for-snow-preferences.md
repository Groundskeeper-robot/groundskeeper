# 0022. The panel saves the robot's global settings, for six snow blower preferences only

- **Status:** Accepted
- **Date:** 2026-12-06
- **Links:** #319; `docs/dev/map-writes.md` → Global settings; ADR 0003, ADR 0014, ADR 0016, ADR 0017

## Context
The Yarbo app's Work Preference page has six snow blower settings (Auger in Work Plan, Turn off Auger Battery Level,
Snow Intake Effect, Auger Anti-freeze Mode, Docking Station Cleaning Times and Docking Station Snow Throw Direction)
that the panel could neither show nor change. All six are keys of the robot's global settings, which the app reads
with `read_global_params` and saves with one `save_global_params` carrying the whole record as its model holds it
(a docked capture of app 3.20.2, and a **[static read]** of that version for the six controls). The same record holds
the app's two snow schedule switches, which ADR 0016 has the panel read and never write, and about fifty keys the
panel has no business with: battery thresholds, speed limits, detection switches. Until now the panel never sent
this save at all.

## Decision
- **`save_global_params` joins the write commands, for `app/snowprefs.py` alone.** It may change the six preference
  keys, each within the app's own range or choices, and nothing else. Every other key of the save goes back exactly
  as it was just read, the two snow schedule switches included.
- **The save is the app's.** The keys the app's save carries, in its order; the twelve keys the app leaves out stay
  out. A read that lacks one of the save's keys, or carries a key neither list knows, is not saved back: the app
  would send a default for the first, and a save could reset the second.
- **Gated as every settings write (ADR 0017), and one check more.** Map writing on, the robot on its charger, no
  plan running, fresh data; and the snow blower must be the head on the robot by a fresh report, as the app offers
  these only then. Unknown fails closed. A person's session only: no API token, assistant, scheduler or guard.
- **Read back and put back.** The record is read fresh under the writer's lock, kept in the panel's version history,
  sent, read back and compared key by key, the left-out keys too; a mismatch sends the previous record again.
- **Anti-freeze asks twice.** Switching Auger Anti-freeze on makes the auger turn by itself every 30 minutes with
  nobody starting it. The server refuses that change without an explicit confirmation in the request, and the page
  asks with its danger dialog. Switching it off needs none.
- **No robot backup first.** A robot backup holds the map; whether it holds the global settings is not known. The
  record as read is kept in the panel instead.

## Consequences
- The six preferences can be read and set without the app. The panel can now change how the auger behaves in a
  plan and whether it turns unattended, so these writes are the person's alone.
- The panel now sends the snow schedule switches' values back to the robot, unchanged. If the app flips one between
  the panel's read and its save, the panel's save puts the old value back; the read is taken under the lock right
  before the send to keep that window to a second or two.
- If the robot reset a left-out key on a save, the read-back would show it and the panel could not put it back
  (those keys are never sent). The app's own captured saves kept them, with values that looked like defaults, so a
  merge and a replace-with-defaults are not yet told apart.
- A firmware or app version that adds a global key stops these saves until the key lists are read again.
- The Snow Intake Effect steps and the Cleaning Times values are **inferred** from the app's controls; the first
  save of each on a robot is checked by the read-back like any other.

## Enforced by
`app/snowprefs.py` (`KEYS`, `caller`, `payload`, `write`), `app/globalrecord.py` (`MODEL_KEYS`, `LEFT_OUT`,
`Caller`, `read_problem`, `payload`, `differs`, `write`), `app/writeseq.py` (`Record`, `write`: the read,
version, send, read-back and put-back),
`app/main.py` (`_snow_prefs_block`, `put_snow_preferences`), `app/mapwrite.py` (`WRITE_COMMANDS`, `_audit_args`),
`app/auth.py` (`TOKEN_WRITES` does not list the route), `tests/test_snow_prefs.py`,
`tests/test_global_record.py`,
`tests/test_start_conditions.py` (`test_read_global_params_is_a_read_and_its_save_cannot_change_the_switches`).
