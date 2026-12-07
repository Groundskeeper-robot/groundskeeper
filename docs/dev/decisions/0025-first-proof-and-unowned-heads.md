# 0025. A write's first proof where there is no harmless test object, and heads nobody here owns

- **Status:** Proposed
- **Date:** 2026-12-06
- **Links:** ADR 0014, 0017, 0021, 0022; #319, #328, #332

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

## Enforced by
To be built: `app/mapwrite.py` (the identity-replay step), the untested mark in `app/control.py` and the confirm in
the web UI, `tests/test_guards.py`.
