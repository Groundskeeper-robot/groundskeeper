# 0021. Map Studio may delete an area no plan uses; adding areas stays in the app

- **Status:** Proposed
- **Date:** 2026-12-06
- **Links:** #18, #310; `docs/dev/map-writes.md` → Areas; ADR 0013, ADR 0014, ADR 0017, ADR 0020

## Context
Both commands are known: `save_clean_area` without an id adds an area and `del_clean_area {id}` deletes one. What
the app does around them (**[static read]**, Yarbo app 3.20.2, the same in 3.19.10):

- **Every new area's outline comes from the robot**: driven by hand, followed along an edge by the robot, or one of
  two areas from splitting an area along a driven route. The app has no way to draw an area on the map. It takes the
  new id from the reply and sends no settings with it; the new area's settings page opens, and saves only if the user
  presses Save.
- **A delete asks once**, with the same sentence for every kind: "The plan and schedule containing this Area will be
  deleted." It doesn't say which. The app sends no plan or schedule change itself and re-reads the plans afterwards,
  so the robot drops them (**inferred**). The app's error table gives `del_clean_area`'s −3 as "the current plan is
  paused and cannot be deleted", so the robot refuses a delete while a plan is paused (not yet seen from the robot).
  The app makes no backup first and has no undo.
- **The robot reuses freed ids, across kinds** (`map-writes.md`), while the app keeps all kinds in one id table and
  shows a plan's missing ids by leaving them out.

The panel has tried adding an area by command once (ADR 0013): the robot stored it and previewed its stripes, but
would not route to it (WP005), and that state stayed on the robot until it was switched off and on again.

## Decision
- **Delete, from Map Studio, by a person only** (no scheduler, guard, MCP tool, Home Assistant or API token), through
  `MapWriter` with the gates every write has: map writing on, the robot on its charger (ADR 0017), no plan open (a
  paused one included), the link allowing writes.
- **Refused while any plan names the area**, in the plans Map Studio showed or in a fresh `read_all_plan` under the
  writer's lock, as a sidewalk delete is. The panel never relies on the robot dropping plans; the user takes the area
  out of its plans first (Map Studio's plan editor). Schedule windows follow their plans, so none can lose its plan
  this way.
- **Refused while any pathway, dead end or sidewalk links to the area**, read from a fresh `get_map` under the
  writer's lock (its `connectids`, else `start_id`/`end_id`, as the app reads links: a link is the area's own id, so 0
  and −1 never are). What the robot does to a link whose area is gone is not known, so the panel doesn't find out by
  deleting. The user deletes or reshapes that feature first, in Map Studio.
- **Before the send**: the robot backup (#230), the local map version, the plans read under the lock, and every area's
  settings kept as one version (as a settings write does). **The confirm is `confirmDialog`'s danger kind (ADR 0020)
  and names the area**; it says the area's mow settings go with it and that the robot backup in History is the only
  way back.
- **After it**: the map, every area's settings and the plans are read back and compared with what was kept before the
  send (that area gone, everything else as before). Anything else that changed is put back, as the other writes do
  (`AGENTS.md`): an area's record with `save_clean_area` in place, its settings with `save_mower_area_params`, a plan
  with `save_plan`; a link the robot re-drew is reported, since the panel never writes links. The deleted area itself
  is the one exception: no command puts an area back with its id. Only restoring the whole robot backup
  (`map_recovery`) does, and that also deletes every plan and resets every area's settings, so the panel names that
  path and leaves the choice to the user.
- **Adding an area is not offered**, from a drawn outline or otherwise. The app has no such path and the robot has
  refused to route an area made that way; outlines stay the robot's own, recorded in the app. Revisit only with a
  static read or capture that shows what makes an area routable.

## Consequences
- An area some plan uses, or a pathway, dead end or sidewalk links to, takes more than one step to delete; that is the
  point. The robot re-links pathways on every area save (`docs/dev/map-writes.md`), so links are read at the send, not
  from the page.
- Its settings and id are gone, short of restoring the whole robot backup. The robot can give that id to the next
  feature of any kind, so the panel must never show an old record by matching its area id against a later map; a run
  analysed before the delete keeps its result, one analysed afterwards has no row for the deleted area.
- This delete is part of #18; adding areas moves to #310 and waits on research: a static read of
  what the app's recording sends besides the save, and a comparison of an app-made area's record with a panel-made
  one. A docked robot test (add, plan, route preview, delete) follows only if that research names a cause, since a
  failed route preview can leave WP005 on the robot until it is switched off and on.

## Enforced by
Today `app/mapwrite.py` refuses both (`WHY_NOT`, `WHY_NOT_AREA_DELETE`) and `del_clean_area` is not in its
`WRITE_COMMANDS`. The build replaces the delete refusal with the rules above and its tests; the add refusal stays.
