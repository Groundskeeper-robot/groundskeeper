# 0031. Fence writes and adding areas stay parked

- **Status:** Accepted
- **Date:** 2026-12-07
- **Links:** #307, #310; ADR 0013, 0014, 0021, 0024, 0025; `docs/dev/map-writes.md` → Not yet known, Areas → Add

## Context
Two map writes were researched and left unbuilt. This records why, so neither is picked up by accident.

**Fences (#307).** **[static read]** (app 3.20.2, the same in 3.19.10; `docs/dev/map-writes.md`): the app's Geo Fence
page shows and edits one fence, the first on the map. A new one is `save_elec_fence {name, range, ref}`, a reshape
the same with its `id`, and the page's Delete sends `del_all_elec_fence`, which deletes every fence. There is no
single-fence delete and no rename (`del_elec_fence` appears only in the app's error table). The fence is the outline
for the geo-fence alert, which promises a notification when the robot leaves it (ADR 0024 lets the panel switch that
alert on); nothing in the app says the robot drives by it. #307's body predates this read: a single add and reshape do
exist. Map Studio keeps fence changes in the draft (`DRAFT_ONLY` in `web/studio.js`).

**Adding areas (#310).** ADR 0021 keeps adding areas in the app: every new area's outline comes from the robot (driven
or edge-followed), and an area the panel added by command was stored but refused by route planning (WP005, ADR 0013),
a state that held until the robot was switched off and on. What the app sends around its save when it records an area
(the trail recording, a second save with the new id, `set_auto_mapping_state {"state": 0, "dir": 1}`) is documented;
which of those, if any, makes an area routable is not.

## Decision
Agreed by the maintainer on 2026-12-08, as recommended: both stay parked. Nothing is built for it, so it is Accepted
as it stands.
- **Fences:** no fence write from the panel. The fence only drives an alert the app shows, the app edits one fence,
  and the only delete removes all of them, so the panel would add a second editor for one outline with a delete it
  can't scope. Fence drafts stay draft-only, and `docs/user/not-yet.md` keeps its line.
- **Adding areas:** ADR 0021 stands. No add, from a drawn outline or otherwise.

## Consequences
- Fences and new areas are made in the Yarbo app. Map Studio still shows fences and can draft one, unsent.
- #307 and #310 stay open as research, not as build tasks.

**What would unpark them:**
- *Fences:* the maintainer wanting fence edits in the panel. The add and reshape are known from the static read, and
  a reshape of the one fence back to itself is an identity replay (ADR 0025), so a first proof is possible: save the
  fence exactly as read, read the map back, compare. That replay on the real fence needed ADR 0025 accepted
  first; that prerequisite is met (0025 is Accepted), so only the maintainer's wish and go remain. Delete would stay out unless a single-fence delete appears in a
  later app or a capture.
- *Areas:* a static read or capture that names what makes an app-recorded area routable and a command-made one not
  (for example comparing the two records as the robot stores them, or the app's finishing messages), followed by the
  docked test ADR 0021 describes (add, plan, route preview, delete) with the owner's go, knowing a failed preview can
  leave WP005 until a power cycle.

## Enforced by
`app/mapwrite.py` (`WHY_NOT`: adding an area is refused), `web/studio.js` (`DRAFT_ONLY`: fences stay in the draft);
`tests/test_guards.py` `test_the_robot_is_sent_nothing_but_run_commands_and_captured_writes`.
