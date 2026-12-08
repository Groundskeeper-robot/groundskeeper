# 0025. A write's first proof where there is no harmless test object, and heads nobody here owns

- **Status:** Accepted
- **Date:** 2026-12-06
- **Links:** ADR 0014, 0017, 0021, 0022; #319, #328, #332, #345

## Context
ADR 0014 lets a command come from a static read of the official app, and asks each write to be proved first on a
harmless object: a test area, a copy, something whose loss costs nothing. Some writes have none. The global settings
record (ADR 0022) is one record per robot, and an area delete (ADR 0021) can't be tried on a spare area that the app
won't let you make from the panel. Some heads have no owner among the maintainers: no Blower (head 2) or Trimmer is
on a robot here, so their writes can never be proved on one (#328, #332). And an **inferred** fact (from code shape,
not a read value) has twice been close to loosening a rule.

## Decision
- **Identity replay is a first proof where there is no harmless object.** Read the record, write back exactly what was
  read, read again and compare. It proves the command, the payload shape and the read-back on the real thing without
  changing anything. The first changed write follows only once that passes, with the owner's go.
- **Writes for a head nobody here owns may be built from the static read,** marked "untested on a robot" in the UI,
  the docs and the control log, behind a danger confirm that says so. They follow every other write rule (switch,
  charger where it applies, read-back, put back on a mismatch). The mark comes off only after a proof on that head,
  reported by an owner.
- **An inferred fact may tighten a rule, never loosen one.** A check is loosened only on a static read or a capture.

## Consequences
- The global record and other single-instance writes can ship without a spare robot.
- Blower and Trimmer owners get the settings, with clear warning; a wrong field from the static read fails the
  read-back and is put back rather than left.
- An identity replay can't catch a field the robot ignores on write; the first real change still needs the owner's
  eyes on the app.

## Built
Built in the PR for phases 7 and 5 (#345, for #328 and #332); accepted by the maintainer on 2026-12-08. It amends
ADR 0014: where a write has no harmless test object, the identity replay is its first proof. Nothing here has been
sent to a robot yet: each write keeps its untested mark until its proof is recorded.
- **The identity replay** is `app/globalrecord.py` `replay`, through the one write sequence (`app/writeseq.py`), for
  the global settings record: `POST /api/snow-preferences/replay` and Robot → Settings → Snow preferences → Proof save.
  It is ok only when the read-back matches and the robot's reply confirmed the save (an unchanged record reads back
  the same after a refusal). A person, a danger confirm, the snow preferences' gate and the planning flag down. It is
  in `control.UNPROVED` (`global_params_replay`) until `docs/dev/protocol.md` has its **Replayed on a robot** line;
  a test keeps the two in step. No robot backup is made first: as ADR 0022 says, the record as read is kept in the
  panel's version history instead.
- **The untested mark for heads nobody here owns** comes from `app/heads.py`: `owned` per head, `untested(head)`, and
  `untested(head, trimmer=True)` for the trimmer module, which nobody here has (`TRIMMER_OWNED`). It drives the rows
  and the shared editor's confirm sentence in the page, the events (each starts "untested on a robot") and the control
  log entry of every save and put-back (`globalrecord.Caller.untested`, `writeseq.Record.audit`).
- **The Leaf Blower and the trimmer** (`app/headprefs.py`, callers of the shared writer, from a **[static read]** of
  app 3.20.2): `enable_blower_bypass`; `en_trimmer`, `trimming_moving_speed`, `trimmer_line_feed_frequency`, with
  `trimmer_blade_speed` read-only and sent back as read. Each write needs a person, the danger confirm, map writing,
  the charger, no plan (planning flag known) and no recharge under way (refused; the app's pause is not copied), and
  the head, and for the trimmer `trimmer_comm_status` 1 on a Mower, Mower Pro or Smart Cover, by a fresh report.
- **Inferred facts that tightened a rule:** Line Feed Frequency 1 to 30 only (the app allows 0 and up); a moving speed
  off the app's three choices, other than 0.0, read-only; the trimmer report read from `RunningStatusMSG` (a robot
  that never reports it keeps the trimmer's settings shut); the trimmer gated on its report for the Smart Cover too,
  where the app shows it for that head regardless.
- **Open questions** are listed in `docs/dev/protocol.md` → Work Preferences of heads nobody here owns → Open
  questions. Each write there **needs a first send** with an owner of the head.

## Enforced by
`app/globalrecord.py` (`replay`, `Caller.untested`, `audit`), `app/writeseq.py` (`Record.audit`), `app/heads.py`
(`owned`, `untested`, `TRIMMER_OWNED`), `app/headprefs.py`, `app/control.py` (`UNPROVED`), `app/main.py`
(`replay_snow_preferences`, `_head_prefs_block`), `web/robotsettings.js` and `web/app.js` (the untested rows and the
confirm), `tests/test_global_record.py`, `tests/test_head_prefs.py`, `tests/test_head_prefs_js.py`,
`tests/test_heads.py`.
