# 0023. Accepted ADRs are corrected by a later ADR and an Amended by line

- **Status:** Accepted
- **Date:** 2026-12-06
- **Links:** ADR 0001; ADR 0002, 0009, 0011, 0014, 0015, 0016, 0019

## Context
The rules say never to edit an accepted ADR's decision; the only way to change one is to supersede it whole. Most
later ADRs change a small part of an earlier one: 0018 replaced what 0009 said about the after-dark guard, 0017 added
the charger rule to 0014's writes, 0016 let the Plower run a snow window. Nothing on the earlier ADR says so, apart
from a hand-written note in a few Links lines, so a reader of 0015 still finds "a Plower or trimmer runs only 'any'
windows". An audit of every ADR found these out of step with the code or with a later ADR:

- **0002** lists five run commands as the only ones that move the robot. The catalogue now has more (Restart, ADR
  0019), and 0002's real rule is that nothing outside the catalogue and the proved writes is sent: its tests already
  hold that.
- **0011** asks a Bluetooth route to keep 0004, which 0014 superseded.
- **0015** says a Plower or trimmer runs only "any" windows; under 0016 the Plower also runs a snow window
  (`app/scheduler.py` `WINDOW_HEADS`). Its decision was also reworded after acceptance (#260, #262), against the
  rules.
- **0016** says only a fresh measured reading can start the robot by itself. It means among conditions: a snow window
  with no conditions and auto-start on starts on the clock like any window (ADR 0003, `Scheduler.tick`).
- **0019** is built and tested (`tests/test_restart.py`) but still said Proposed.

## Decision
- **A later ADR may amend part of an accepted one.** The earlier ADR keeps its decision text and gains one line under
  its Status: `- **Amended by:** NNNN` (several numbers, comma-separated). The amending ADR names the earlier one and
  says exactly what changes. Superseding stays for replacing a decision whole.
- **This ADR is the amendment for the drift above:**
  - 0002's command list is an example, not the list: the panel moves the robot only through `control.CATALOGUE`
    commands under `check`, and `cmd_vel` and motor commands stay blocked.
  - 0011's condition reads "keeps 0002 and 0014".
  - 0015: the Plower runs "any" windows and snow windows (ADR 0016); the trimmer runs "any" windows. The decision as
    it stands, reworded after acceptance, is the one in force.
  - 0016's "only a fresh measured reading can start the robot by itself" applies to windows with conditions. A snow
    window with none is a clock window.
- **0019 is Accepted**, a status fix with no change to its decision.
- 0009 is marked amended by 0018, 0014 by 0017.

## Consequences
- A reader sees at the top of an ADR that something later changed it, and which ADR to read.
- An amendment can't be checked for meaning, only for pointing both ways; a reviewer still reads it against the
  original.
- Many amendments to one ADR mean it should be superseded with a fresh one.

## Enforced by
`tests/test_decisions.py` (`test_an_amendment_points_both_ways`);
the rules in `docs/dev/decisions/README.md`.
