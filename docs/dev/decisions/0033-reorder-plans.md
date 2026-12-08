# 0033. Plans may be reordered (`sort_plan`) by a person, read back, never put back

- **Status:** Accepted
- **Date:** 2026-12-08
- **Links:** #325; ADR 0002, 0014, 0017, 0023; `docs/dev/protocol.md` → Plan order

## Context
The Yarbo app reorders its plan list with `sort_plan {"ids": [...]}`, **[static read]** (app 3.20.2): the list carries
every plan id in the new order, not only the one moved. The app checks nothing before sending it (no running plan, no
head), applies the move on screen at once, puts the list back if the call fails (−1 "failed to sort plan", −2
unknown), and does not read the plans again. **Inferred:** the order only changes how the list is shown; nothing
found runs plans by it, and schedules point to plans by id. The command is not in the SDK and has not been sent from
here.

## Decision
Agreed by the maintainer on 2026-12-08 (audit Q6, Q7):
- `sort_plan` joins the captured writes (`mapwrite.WRITE_COMMANDS`), sent only by `mapwrite.sort_plans` from Map
  Studio → Plans, by a person (no token, assistant or scheduler), behind the map-writing switch, with no plan open,
  and, as every write, with the robot on its charger (ADR 0017).
- Exactly the app's message: every plan id once, in the new order. The plans are read fresh first and must be in
  the order the page showed; the list is kept as a version before the send.
- Read back afterwards. A different order is reported, and nothing is sent back for order alone: the order is
  display only (inferred), and a second reorder would be a guess. No robot backup first: a restore would wipe plans
  and area settings to undo something that only orders a list.
- This amends ADR 0014's rule that a mismatch is undone where the panel can put the old state back: for
  `sort_plan` the panel could send the old order, but a mismatch is only reported.
- Each ↑ or ↓ (or a drag) sends the whole order at once, as the app does; no dialog, since nothing runs from it.
- Marked "untested on a robot" (`control.UNPROVED` names it) until a reorder at the robot is recorded (ADR 0014).

## Consequences
- An owner can keep the panel's and the app's plan lists in the same order without the app.
- If the order turns out to matter to the robot (a capture showing it runs plans by position), this ADR is amended
  (ADR 0023) to add a start check or a confirm.

## Enforced by
`app/mapwrite.py` `sort_plans`, `order_problem`; `PUT /api/plans-order` (`app/main.py`); `tests/test_plan_order.py`.
