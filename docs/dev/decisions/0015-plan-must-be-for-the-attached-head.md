# 0015. A plan must be for the attached head

- **Status:** Accepted
- **Date:** 2026-11-29
- **Links:** #249, #250, #257, ADR 0009

## Context
ADR 0009 decided which mowing rules the snow blower skips, and said every other rule applies to every head unchanged.
Nothing looked at which head a plan is for: with the snow blower on, Live offered the robot's mow plans and the start
checks passed them, so a mow plan could drive the snow blower over the lawn. The robot's map says which heads a
feature is for: each area carries `labels` in the robot's head numbers, and a sidewalk carries a `head_type`
([static read] Yarbo app 3.19.10, `docs/dev/map-writes.md`). Only four heads have a label of their own (1 snow
blower, 2 blower, 3 lawn mower, 4 Smart Cover); the Mower Pro, Lawn Mini, Plower and trimmer have none. The app also
knows a robot error "Head does not support this plan" (−13, static read, never seen), so the robot may refuse such a
start itself; the panel does not rely on that. Since #250 the panel can also write an area's labels from Map Studio.

## Decision
- **A plan is for the heads of its features**: its areas' labels and its sidewalks' heads (a sidewalk counts as the
  snow blower's, a patrol line as the Smart Cover's, a path memory as no head's). The Mower Pro counts as a lawn mower.
- **"Plan is for the attached head" is a hard start check**, for every actor, and no override reaches it. It refuses
  a plan whose features are labelled, none of them for the head on the robot. A plan with at least one feature for
  the attached head passes.
- **It fails closed** when the head is not known (none reported within the robot-online limit, not a whole number, a
  negative code), when a plan feature's labels cannot be read, and when an id names both an area and a sidewalk.
- **It does not block where the map cannot say**: a head with no label of its own, or a plan none of whose features
  is labelled. It is listed as not known. Blocking those would stop every start on such a robot or map.
- **The robot's map is the source of truth.** The labels come from the map the panel last read, and from the robot's
  area records where the map leaves them out; the panel keeps no list of its own of which plan is for which head. A
  labels write from Map Studio is a map write like any other (ADR 0014): behind the map-writing switch, made by a
  person, read back and put back on a mismatch.
- It only ever refuses. It relaxes nothing that ADR 0009 keeps for other heads.

## Consequences
- A plan whose areas are all labelled for other heads never starts: a mow plan with the snow blower on, a snow plan
  with the mower on. A mixed plan, with one feature for the attached head, passes, and its other features are
  included; whether the robot then drives them with the wrong head is not known. An unlabelled map gives no
  protection: the check says "not known".
- An area relabelled in the Yarbo app counts as it was until the panel next reads the map.
- The panel now writes an input of one of its own interlocks. Relabelling an area lets a plan through, as it would
  in the app; the write is in the control log.
- Live hides the plans for other heads; Schedule lists every plan with its heads. A schedule window has its own head
  (mower = the lawn mower or Mower Pro, snow, any), and a window for a head that isn't attached is skipped without a
  notification. So a Lawn Mini, Plower or trimmer runs only "any" windows.
- A head with no label (Lawn Mini, Plower, trimmer) and no head at all pass this check as "not known", and under
  ADR 0009 they get the full mower rules, the Plower included though it clears snow. Revisit once one of them is
  seen on a robot.
- Each rule that depends on the head is tested with the snow blower and with a head it doesn't relax (ADR 0009).

## Enforced by
`app/control.py` (`head_check`, `area_labels`, `plan_heads`, `HEAD_LABEL`, `SIDEWALK_LABEL`, `check`), `app/ops.py`
(`context`, `_plan_area_labels`), `app/scheduler.py` (`HEADS`), `app/main.py` (`_with_heads`), `app/why.py`
(`plan_head`), `app/mapwrite.py` (the labels read-back), `tests/test_plan_head.py`, `tests/start_plan_flow.cjs`
(Live's plan picker), `tests/test_phase2.py` (a window for another head is skipped).
