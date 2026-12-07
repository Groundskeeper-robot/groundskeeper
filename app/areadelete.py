"""Deleting a mowing area from Map Studio (#18, ADR 0021).

The command is the app's `del_clean_area {"id": N}`. Its settings, its id and (the robot drops them, **inferred**) the
plans that use it go with it; no command puts an area back with its id. So the panel deletes only an area nothing
else uses, and puts back anything else the delete changed:

* Refused while any plan names the area (a fresh `read_all_plan` under the writer's lock), any pathway, dead end or
  sidewalk links to it (a fresh `get_map`: `connectids`, else `start_id`/`end_id`, as the app reads links; a link is
  the area's own id) or any no-go zone belongs to it (its `area_id`). The user takes it out of those first.
* Before the send: the map and every area's record as a local "prewrite" version, every area's settings as one
  version (`area_params:all`), the plans, and the robot backup (#230).
* After it: the map, the area records, every other area's settings and the plans are read back. Another area whose
  record or settings changed is put back (`save_clean_area` in place, `save_mower_area_params`); a plan that changed or
  went is saved again (`save_plan`). A link or any other feature the robot changed is reported: the panel never
  writes links. The deleted area is the one thing not put back: only restoring the whole robot backup
  (`map_recovery`) brings its id back, and that also deletes every plan and resets every area's settings.
* The robot refuses the delete while a plan is paused (the app's error table: −3, **[static read]** app 3.20.2).
* A settings copy kept for the deleted id can never be sent again (`areasettings.deleted_after`): the robot gives freed
  ids to the next feature of any kind, so an old Undo could otherwise land on a new area. The mark is made as soon as
  the delete is sent, unless the robot answered with a refusal: a delete that went unanswered may still happen.

Only a person deletes: the route needs a signed-in session (no API token, no MCP tool, no scheduler or guard)."""
import copy
import time

from . import mapstudio
from .areasettings import DELETED, _put_back_before, area_record, differs, keep_every_area, read_settings
from .mapwrite import AREA_KEYS, AREA_SAVE, PLAN_KEYS, PLAN_SAVE, VERIFY_M, WriteRefused, _plan_differs, _same, plans_list

DELETE = "del_clean_area"
LINKED_KINDS = ("pathways", "deadends", "sidewalks")


class NoSuchArea(ValueError):
    """The area is not on the robot (raised before anything is sent)."""


def links_to(m: dict, aid: int) -> list[dict]:
    """The pathways, dead ends and sidewalks that link to area `aid`, read as the app reads links [static read, app
    3.19.10]: `connectids` when the record has them, else `start_id` then `end_id`. 0 and −1 are never an area's id."""
    out = []
    for kind in LINKED_KINDS:
        for f in m.get(kind) or []:
            ids = f.get("connectids")
            if not (isinstance(ids, list) and ids):
                ids = [f.get("start_id"), f.get("end_id")]
            if aid in ids:
                out.append({"kind": kind, "id": f.get("id"), "name": f.get("name") or "",
                            "label": mapstudio.KIND_LABELS.get(kind, kind)})
    return out


def zones_of(m: dict, aid: int) -> list[dict]:
    """The no-go zones that belong to area `aid` (their `area_id`), in the rows links_to gives."""
    return [{"kind": "nogozones", "id": z.get("id"), "name": z.get("name") or "",
             "label": mapstudio.KIND_LABELS.get("nogozones", "no-go zone")}
            for z in m.get("nogozones") or [] if z.get("area_id") == aid]


def plans_naming(plans: list, aid: int) -> list[str]:
    return [str(p.get("name") or p.get("id")) for p in plans if aid in p["areaIds"]]


def _named(rows: list[dict]) -> str:
    return ", ".join(f"{r['label'].lower()} “{r['name'] or r['id']}”" for r in rows)


def refusal(m: dict, plans, aid: int) -> str | None:
    """Why area `aid` may not be deleted, from a map and the plans (None: it may). Plans that can't be read refuse."""
    if mapstudio.find(m, "areas", aid) is None:
        return "the robot has no such area"
    checked = plans_list(plans)
    if checked is None:
        return "the robot's plans could not be checked for it"
    used, linked, zones = plans_naming(checked, aid), links_to(m, aid), zones_of(m, aid)
    why, fix = [], []
    if used:
        why.append(f"the plan{'s' if len(used) > 1 else ''} {', '.join(f'“{n}”' for n in used)} "
                   f"use{'' if len(used) > 1 else 's'} it")
        fix.append(f"take it out of {'them' if len(used) > 1 else 'the plan'}")
    if linked:
        one = len(linked) == 1
        why.append(f"{_named(linked)} link{'s' if one else ''} to it")
        fix.append(f"delete or move {'that' if one else 'those'}")
    if zones:
        one = len(zones) == 1
        why.append(f"{_named(zones)} belong{'s' if one else ''} to it")
        fix.append(f"delete {'that zone' if one else 'those zones'}")
    return f"{_and(why)}; {_and(fix)} first" if why else None


def _and(parts: list[str]) -> str:
    return parts[0] if len(parts) == 1 else f"{', '.join(parts[:-1])} and {parts[-1]}"


def _record_moved(a: dict, b: dict, gps_ref) -> bool:
    """Another area's record changed: a key the app sends differs, or the outline moved more than VERIFY_M."""
    for k in AREA_KEYS:
        if k in ("range", "ref"):
            continue
        if not _same(a.get(k), b.get(k)):
            return True
    pa, pb = mapstudio.local(a, gps_ref), mapstudio.local(b, gps_ref)
    return len(pa) != len(pb) or mapstudio.max_move(pa, pb, True) > VERIFY_M


async def _reads(writer, read_plans) -> tuple[dict, dict, list]:
    try:
        m = await writer.read_map()
        records = await writer.read_areas()
        plans = await read_plans()
    except Exception as exc:
        raise WriteRefused(f"could not read the map, the areas and the plans first ({str(exc) or type(exc).__name__})")
    return m, records, plans


async def delete_area(writer, aid: int, read_plans, read_params, gps_ref, check=None, name: str | None = None) -> dict:
    """read_plans: async () -> the robot's plans; read_params: async (area id) -> its settings. name: the area's name
    as the person saw it; a fresh read that names it otherwise refuses (the map changed under the page). Raises
    WriteRefused before anything is sent, ValueError when there is no such area; after the send it returns what
    happened."""
    async with writer.lock:
        why = check() if check else None
        if why:
            raise WriteRefused(why)
        m, records, plans = await _reads(writer, read_plans)
        area = mapstudio.find(m, "areas", aid)
        if area is None:
            raise NoSuchArea(f"area {aid} is not on the robot")
        if name is not None and (area.get("name") or "") != name:
            raise WriteRefused("the area's name on the robot changed since the page read it; reload and check")
        why = refusal(m, plans, aid)
        if why:
            raise WriteRefused(why)
        label = f"area {aid} “{area.get('name') or aid}”"
        others = [i for i in records if i != aid]
        writer.store.save_version("prewrite", {"at": time.time(), "map": m,
                                               "area_records": {str(k): v for k, v in records.items()}})
        kept = await keep_every_area(writer, read_params, records, f"before deleting {label}")
        if kept["unread"]:      # nothing to compare or put back for those: refuse rather than delete blind
            ids = ", ".join(sorted(kept["unread"]))
            raise WriteRefused(f"the mow settings of area{'s' if len(kept['unread']) > 1 else ''} {ids} could not be "
                               "read first; try again")
        every = writer.store.version(writer.store.versions_like("area_params:all")[0]["id"])["json"]["settings"]
        kept_settings = {i: every[str(i)] for i in others if str(i) in every}
        bk = await writer.backup_first(f"delete {label}", DELETE)
        sent = await writer._send(DELETE, {"id": aid})
        if not sent["sent"]:
            writer.store.event("area_delete_failed", f"{label}: not sent ({sent.get('error')})")
            return {"ok": False, "error": f"not sent ({sent.get('error')})", "robot_backup": bk}
        note = "" if sent["ok"] else f" (no confirmation from the robot: {sent.get('error') or sent.get('msg')})"
        if sent.get("state") == -3:
            note = " (the robot refused it: a plan is paused)"
        refused = not sent["ok"] and sent.get("state") not in (None, 0)
        if not refused:     # it may be gone now or a moment later: no copy kept for this id is sent again
            writer.store.save_version(DELETED.format(aid), {"at": time.time(), "area": area, "name": area.get("name")})
        after_map = await writer._read_back()
        put_back, problems = await _check_and_put_back(writer, aid, m, after_map, records, kept_settings, plans,
                                                       read_plans, read_params, gps_ref)
        if after_map is None:
            writer.store.event("area_delete_unverified", f"{label}: sent, but the map could not be read back{note}"
                               + (f"; put back: {', '.join(p['what'] for p in put_back)}" if put_back else "")
                               + (f"; {'; '.join(problems)}" if problems else ""))
            return {"ok": False, "unverified": True, "robot_backup": bk, "put_back": put_back, "problems": problems,
                    "error": f"sent, but the map could not be read back{note}; reload Map Studio to see what the robot has"}
        gone = mapstudio.find(after_map, "areas", aid) is None
        if gone and refused:
            writer.store.save_version(DELETED.format(aid), {"at": time.time(), "area": area, "name": area.get("name")})
        if not gone:
            writer.store.event("area_delete_failed", f"{label}: still on the robot{note}"
                               + (f"; {'; '.join(problems)}" if problems else ""))
            return {"ok": False, "error": f"the robot still lists it{note}", "put_back": put_back, "problems": problems,
                    "robot_backup": bk}
        writer.store.save_version("map", after_map)
        failed = [p for p in put_back if not p["ok"]]
        detail = (f"{label}{note}" + (f"; put back: {', '.join(p['what'] for p in put_back)}" if put_back else "")
                  + (f"; {'; '.join(problems)}" if problems else ""))
        writer.store.event("area_deleted" if not failed else "area_delete_put_back_failed", detail)
        try:
            await writer._send("upload_cloud_map_backup", {"email": writer.account() or ""})
        except Exception:
            pass
        out = {"ok": not failed, "deleted": {"id": aid, "name": area.get("name") or ""}, "put_back": put_back,
               "problems": problems, "robot_backup": bk, "kept": kept}
        if failed:
            out["error"] = "the area is deleted, but " + ", ".join(p["what"] for p in failed) + " could not be put back - check the app"
        return out


async def _confirm_put_back(writer, put_back, records, read_plans, gps_ref) -> None:
    """An acknowledged put-back is not proof: read the areas and plans again and mark any record or plan that still
    differs from what was kept as not put back. Settings put-backs read themselves back already."""
    areas = [p for p in put_back if "area" in p]
    plans = [p for p in put_back if "plan" in p]
    if areas:
        try:
            now = await writer.read_areas()
        except Exception:
            now = None
        for p in areas:
            back = (now or {}).get(p["area"])
            p["ok"] = bool(p["ok"] and back is not None and not _record_moved(records[p["area"]], back, gps_ref))
    if plans:
        try:
            now = plans_list(await read_plans())
        except Exception:
            now = None
        by_id = {q.get("id"): q for q in now or []}
        for p in plans:
            p["ok"] = bool(p["ok"] and now is not None and not _plan_differs(by_id.get(p["plan"].get("id")), p["plan"]))
    for p in put_back:
        p.pop("area", None)
        p.pop("plan", None)


async def _check_and_put_back(writer, aid, m, after_map, records, kept_settings, plans, read_plans, read_params,
                              gps_ref) -> tuple[list[dict], list[str]]:
    """Every other area's record and settings and every plan, as they were; put back what isn't. Returns (what was put
    back, each with ok), problems that are only reported). after_map None (it could not be read back): the other
    features are not compared."""
    put_back, problems = [], []
    try:
        records_after = await writer.read_areas()
    except Exception as exc:
        records_after = None
        problems.append(f"could not read the areas back ({str(exc) or type(exc).__name__})")
    for i, rec in records.items():
        if i == aid or records_after is None:
            continue
        now = records_after.get(i)
        name = rec.get("name") or i
        if now is None:
            problems.append(f"area {i} “{name}” is gone too; only the robot backup in History brings it back")
            continue
        if _record_moved(rec, now, gps_ref):
            r = await writer._send(AREA_SAVE, area_record(rec), rollback=True)
            put_back.append({"what": f"area “{name}”", "ok": bool(r["ok"]), "area": i})
    for i, before in kept_settings.items():
        if records_after is not None and i not in records_after:
            continue
        now, err = await read_settings(read_params, i)
        if now is None:
            problems.append(f"could not read area {i}'s settings back ({err})")
            continue
        if differs(now, before):     # the record as it was before the delete: the changed one must not go back
            ok = await _put_back_before(writer, i, before, records[i], read_params)
            put_back.append({"what": f"the settings of area “{records[i].get('name') or i}”", "ok": ok})
    try:
        plans_after = plans_list(await read_plans())
    except Exception:
        plans_after = None
    if plans_after is None:
        problems.append("could not read the plans back")
    else:
        by_id = {p.get("id"): p for p in plans_after}
        for old in plans_list(plans) or []:
            if _plan_differs(by_id.get(old.get("id")), old):
                r = await writer._send(PLAN_SAVE, {k: copy.deepcopy(old.get(k)) for k in PLAN_KEYS}, rollback=True)
                put_back.append({"what": f"plan “{old.get('name') or old.get('id')}”", "ok": bool(r["ok"]),
                                 "plan": old})
    await _confirm_put_back(writer, put_back, records, read_plans, gps_ref)
    if after_map is None:
        return put_back, problems
    d = mapstudio.diff(m, after_map, gps_ref)
    for r in d["removed"] + d["added"] + d["changed"]:
        if r["kind"] == "areas":
            continue                       # the deleted one, and the others above
        what = "gone" if r in d["removed"] else "new" if r in d["added"] else "; ".join(r.get("changes") or [])
        problems.append(f"{r['label'].lower()} “{r['name'] or r['id']}”: {what}")
    return put_back, problems
