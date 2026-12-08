# Decisions

Architecture decision records (ADRs): **why** Groundskeeper is the way it is. Each record is one decision, its
context and what follows from it. How things work now is described in [`../design.md`](../design.md) and
[`../architecture.md`](../architecture.md); this folder keeps the reasons, so a later change can see what it would
undo.

## When a change needs one

Write an ADR in the same PR (or before it, for a decision that comes first) when the change:

- adds, removes or loosens a **safety rule**: an interlock, a guard, a default, who may send what, or a rule in
  `tests/test_guards.py`;
- changes **how the panel reaches the robot**: a route, a transport, or a class of command it may send;
- is **hard to reverse**: a storage format people's databases depend on, a dependency or licence, removing a
  feature;
- **overrides** an earlier ADR. Agree that in the issue first.

Most PRs need none: a fix, a new read, a UI change, a setting with a safe default. When unsure, ask in the issue.

## Rules

- **Never edit an accepted ADR's decision.** To replace a decision, write a new ADR and mark the old one
  `Superseded by NNNN`. To change part of one, write a new ADR that names it and says what changes; the PR that
  accepts the new one adds `- **Amended by:** NNNN` under the old one's Status (ADR 0023). Fixing a typo or a broken
  link is fine.
- **Proposed** means agreed in principle and not built yet; it becomes **Accepted** in the PR that builds it.
  **Rejected** means it was tried or weighed and not taken; a record rejected after it was built may add an
  `## Outcome` section saying what was removed and why.
- Name the code or test that enforces the decision, so a reader can check it still holds without trusting the prose.
- Keep it short: a page at most. No real robot data, dates of runs or readings (the privacy rules in `AGENTS.md`).
- Number in order, four digits, and add a line to the index below. `tests/test_decisions.py` checks the format and
  the index.

## Template

```markdown
# NNNN. Title in a few words

- **Status:** Proposed | Accepted | Superseded by NNNN | Rejected
- **Amended by:** NNNN (only once a later ADR changes part of this one)
- **Date:** YYYY-MM-DD
- **Links:** #issue, #PR

## Context
What forces the decision: the robot's behaviour, a constraint, what went wrong.

## Decision
What we do, in a few sentences.

## Consequences
What follows, good and bad, and what would make us revisit it.

## Enforced by
The code and tests that hold the decision in place.
```

## Index

| ADR | Decision | Status |
|---|---|---|
| [0001](0001-record-decisions.md) | Record decisions as ADRs | Accepted |
| [0002](0002-no-manual-driving.md) | Never drive the robot by hand (`cmd_vel` blocked) | Accepted |
| [0003](0003-panel-owns-scheduling.md) | The panel owns scheduling and never writes robot schedules | Accepted |
| [0004](0004-writes-from-captures-read-back.md) | Robot writes only from captures, read back and undone on a mismatch | Superseded by 0014 |
| [0005](0005-guard-resume-opt-in.md) | Guards act by themselves; resuming after a guard is opt-in | Accepted |
| [0006](0006-rtk-not-a-start-gate.md) | RTK is not a panel-side start gate | Accepted |
| [0007](0007-yarbo-cloud-only.md) | Yarbo cloud only: no local route | Accepted |
| [0008](0008-sdk-noncommercial-licence.md) | Use Yarbo SDK 0.3.0 under PolyForm Noncommercial | Accepted |
| [0009](0009-head-aware-run-rules.md) | Run rules depend on the attached head (the after-dark guard: see 0018) | Accepted |
| [0010](0010-robot-video-through-yarbos-agora.md) | Robot video through Yarbo's Agora channel, as a host that publishes nothing | Accepted |
| [0011](0011-bluetooth-local-control-open.md) | Bluetooth local control: open to contributors, not planned | Accepted |
| [0012](0012-start-part-way-through-a-plan.md) | A start may begin part-way through the plan | Accepted |
| [0013](0013-patch-mow-temporary-area.md) | Mow a patch through a temporary area the panel adds and removes | Rejected |
| [0014](0014-commands-from-captures-or-static-reads.md) | Robot commands from a capture or a static read of the official app; writes proved, read back and undone | Accepted |
| [0015](0015-plan-must-be-for-the-attached-head.md) | A plan must be for the attached head (hard start check, labels from the robot's map) | Accepted |
| [0016](0016-snow-starts-wait-for-measured-snow.md) | Snow starts wait for measured snow and never loosen a check | Accepted |
| [0017](0017-writes-need-the-robot-on-its-charger.md) | Every write but backup bookkeeping needs the robot on its charger | Accepted |
| [0018](0018-after-dark-guard-not-for-a-snow-run.md) | The after-dark guard is not for a snow run; every other run keeps it | Accepted |
| [0019](0019-restart-the-robot.md) | The panel may restart the robot, and holds starts and writes until it is back | Accepted |
| [0020](0020-ui-toolkit.md) | The panel's own UI toolkit: tokens, components with helpers, rules that only tighten | Accepted |
| [0021](0021-delete-mowing-areas-not-add.md) | Map Studio may delete an area no plan uses; adding areas stays in the app | Accepted |
| [0022](0022-save-global-settings-for-snow-preferences.md) | The panel saves the robot's global settings, for six snow blower preferences only | Accepted |
| [0023](0023-amend-accepted-adrs.md) | Accepted ADRs are corrected by a later ADR and an Amended by line | Accepted |
| [0024](0024-device-settings-and-one-shot-commands.md) | Robot device settings and one-shot commands: Map writing is their switch, protections only tighten | Accepted |
| [0025](0025-first-proof-and-unowned-heads.md) | Identity replay as a first proof; writes for unowned heads marked untested | Accepted |
| [0026](0026-who-counts-as-a-person.md) | Who counts as a person: a signed-in session or `PANEL_AUTH=off`, never a token or the MCP server | Accepted |
| [0027](0027-map-drift-show-never-send.md) | Map drift correction: the panel shows drift and never sends `correct_map` | Accepted |
| [0028](0028-waypoints-and-follow-me-recognised-never-sent.md) | Waypoint navigation and Follow Me: recognised, never started by the panel | Accepted |
| [0029](0029-edit-no-charging-periods.md) | No-charging periods: a person may add, change, switch and delete them, as the app allows | Accepted |
| [0030](0030-clear-plan-state-is-a-resume.md) | Clearing a robot error (`clear_plan_state`) is a resume, by a person, for the app's codes only | Proposed |
| [0031](0031-fences-and-adding-areas-stay-parked.md) | Fence writes and adding areas stay parked | Accepted |
| [0032](0032-one-start-at-a-time.md) | One start at a time: a claimed confirmation; no start or resume while one settles | Accepted |
| [0033](0033-reorder-plans.md) | Plans may be reordered (`sort_plan`) by a person, read back, never put back | Accepted |
| [0034](0034-apexcharts-draws-the-charts.md) | ApexCharts draws the panel's charts, behind the panel's own helpers | Accepted |
