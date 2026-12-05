"""Maintenance items by head (§15): the snow blower has its own items, an item for the head that is not attached is
paused (its count stands still, it is not due, no reminder), and an install from before items had a head keeps
everything it stored. All synthetic."""
import asyncio
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from app import main, maintenance
from app.ops import Ops
from app.store import Store

DAY = 86400.0
MOWER, MOWER_PRO, SNOW = 3, 5, 1
REMINDED = ("overdue", "due", "due soon")            # what the daily reminder lists (Ops._alert_loop)


def counters(day=1000.0, **over):
    return {"blade_hours": 0, "distance_km": 0, "mows": 0, "runs": 0, "snow_runs": 0, "charge_cycles": 0, "days": day,
            "head_change": 0, **over}


def fresh(day=1000.0):
    """The defaults, as stored on a new install on `day`."""
    items = maintenance.default_items(counters(day))
    for it in items:
        it["done_at"] = day * DAY
        if it["unit"] == "days":
            it["baseline"] = day
    return items


def by_key(items, c):
    return {i["key"]: i for i in maintenance.status(items, c)}


def at(items, head, day, **over):
    """The robot reports `head` on `day`: the items after it, and their status."""
    c = counters(day, **over)
    items, _ = maintenance.apply_head(items, c, head, now=day * DAY)
    return items, by_key(items, c)


# -- the defaults ------------------------------------------------------------------------------------------------------
def test_each_default_says_which_head_it_is_for():
    heads = {i["key"]: i["head"] for i in maintenance.default_items(counters())}
    assert heads["blades"] == heads["deck"] == "mower"
    assert all(heads[k] == "any" for k in ("track_grease", "tracks", "lenses", "battery", "season"))
    snow = {k for k, h in heads.items() if h == "snow"}
    assert snow == {"snow_chute", "snow_auger", "snow_shear_pins", "snow_scraper", "snow_preseason", "snow_lubricate",
                    "snow_storage"}


def test_the_snow_blower_defaults_are_per_run_as_needed_or_seasonal_never_hours():
    snow = {i["key"]: i for i in maintenance.default_items(counters()) if i["head"] == "snow"}
    assert {i["unit"] for i in snow.values()} == {"snow_runs", "as_needed", "head_on", "head_off"}
    assert snow["snow_chute"]["interval"] == snow["snow_auger"]["interval"] == 1        # every run
    assert snow["snow_shear_pins"]["interval"] is None and snow["snow_scraper"]["interval"] is None
    assert snow["snow_preseason"]["unit"] == snow["snow_lubricate"]["unit"] == "head_on"
    assert snow["snow_storage"]["unit"] == "head_off"
    st = maintenance.status(list(snow.values()), counters())
    assert all(i["recommended"]["source"].startswith("https://") for i in st)


# -- paused for the other head -----------------------------------------------------------------------------------------
@pytest.mark.parametrize("head", [MOWER, MOWER_PRO, 10])
def test_with_a_mower_attached_the_snow_blower_items_are_paused(head):
    items, st = at(fresh(), head, 1000.0)
    for key in ("snow_chute", "snow_auger", "snow_shear_pins", "snow_scraper", "snow_preseason", "snow_lubricate"):
        assert st[key]["due"] == "paused" and st[key]["paused"]
        assert st[key]["paused_why"] == "Paused while the mower is attached."
    assert not st["blades"]["paused"] and st["blades"]["due"] == "ok" and st["blades"]["paused_why"] is None
    assert st["deck"]["due"] == "set an interval"


def test_with_the_snow_blower_attached_the_mower_items_are_paused_and_not_reminded():
    items, st = at(fresh(), SNOW, 1000.0)
    _, st = at(items, SNOW, 1200.0, snow_runs=0)                  # a winter longer than the blades' 90 days
    assert st["blades"]["due"] == "paused" and st["deck"]["due"] == "paused"
    assert st["blades"]["paused_why"] == "Paused while the snow blower is attached."
    assert st["blades"]["used"] == 0 and st["blades"]["pct"] == 0          # the count stood still
    assert not [k for k, i in st.items() if i["head"] == "mower" and i["due"] in REMINDED]
    assert st["track_grease"]["due"] == "overdue"                          # an item for any head still counts
    assert not st["snow_chute"]["paused"]


def test_the_season_service_is_for_any_head_and_never_paused():
    for head in (MOWER_PRO, SNOW):
        _, st = at(fresh(), head, 1000.0, head_change=1)
        assert st["season"]["head"] == "any" and st["season"]["due"] == "due" and not st["season"]["paused"]


def test_with_no_head_reported_nothing_is_paused():
    items, changed = maintenance.apply_head(fresh(), counters(), None)
    assert not changed and not any(i["paused"] for i in maintenance.status(items, counters()))
    _, st = at(fresh(), None, 1100.0)
    assert st["blades"]["due"] == "overdue" and st["snow_chute"]["due"] == "ok"


@pytest.mark.parametrize("head", [0, 2, 4, 11, 99, 42, -1])
def test_a_head_the_panel_cannot_place_pauses_nothing(head):
    """No head attached (0), a blower, a Smart Cover, a number nobody knows: every item counts and reminds."""
    _, st = at(fresh(), head, 1100.0)
    assert not any(i["paused"] for i in st.values())
    assert st["blades"]["due"] == "overdue"
    items, _ = at(fresh(), SNOW, 1000.0)                          # and it wakes what the snow blower had paused
    _, st = at(items, head, 1001.0)
    assert not any(i["paused"] for i in st.values())


@pytest.mark.parametrize("head", ["1", 1.0, True, None])
def test_a_head_report_that_is_no_whole_number_changes_nothing(head):
    paused, _ = at(fresh(), SNOW, 1000.0)
    again, changed = maintenance.apply_head(paused, counters(1050.0), head, now=1050.0 * DAY)
    assert not changed and again == paused                        # what the last report set stands


def test_a_panel_restart_does_not_wake_the_other_heads_items():
    """After a restart the head is not known until the robot reports it: the stored pause stands meanwhile."""
    paused, _ = at(fresh(), SNOW, 1000.0)
    _, st = at(paused, None, 1150.0)
    assert st["blades"]["due"] == "paused" and st["blades"]["due"] not in REMINDED


# -- a head change mid-season ------------------------------------------------------------------------------------------
def test_a_head_change_mid_season_keeps_the_count_and_skips_the_time_away():
    items, st = at(fresh(), MOWER_PRO, 1000.0)
    items, st = at(items, MOWER_PRO, 1020.0)
    assert st["blades"]["used"] == pytest.approx(20)
    items, st = at(items, SNOW, 1020.0)                           # the snow blower goes on
    assert st["blades"]["due"] == "paused" and st["blades"]["used"] == pytest.approx(20)
    items, st = at(items, SNOW, 1130.0)
    assert st["blades"]["used"] == pytest.approx(20)              # 110 winter days are not counted
    items, st = at(items, MOWER_PRO, 1130.0)                      # and comes off again
    assert st["blades"]["due"] == "ok" and st["blades"]["used"] == pytest.approx(20)
    items, st = at(items, MOWER_PRO, 1195.0)
    assert st["blades"]["used"] == pytest.approx(85) and st["blades"]["due"] == "due soon"
    assert st["blades"]["done_at"] == 1000.0 * DAY                # when it was last done is still the truth


def test_a_paused_item_marked_done_starts_again_from_zero():
    items, _ = at(fresh(), MOWER_PRO, 1000.0)
    items, _ = at(items, SNOW, 1050.0)
    blades = next(i for i in items if i["key"] == "blades")
    maintenance.mark_done(blades, counters(1100.0), "new set", now=1100.0 * DAY)
    items, st = at(items, SNOW, 1120.0)
    assert st["blades"]["due"] == "paused" and st["blades"]["used"] == 0 and st["blades"]["note"] == "new set"
    items, st = at(items, MOWER_PRO, 1150.0)
    items, st = at(items, MOWER_PRO, 1160.0)
    assert st["blades"]["used"] == pytest.approx(10)


# -- per run, as needed, once a season ---------------------------------------------------------------------------------
def test_a_per_run_check_is_due_after_a_snow_run_until_marked_done():
    items, st = at(fresh(), SNOW, 1000.0)
    assert st["snow_chute"]["due"] == "ok"
    items, st = at(items, SNOW, 1001.0, snow_runs=1)
    assert st["snow_chute"]["due"] == "due" and st["snow_auger"]["due"] == "due"
    maintenance.mark_done(next(i for i in items if i["key"] == "snow_chute"), counters(1001.0, snow_runs=1))
    _, st = at(items, SNOW, 1001.0, snow_runs=1)
    assert st["snow_chute"]["due"] == "ok" and st["snow_auger"]["due"] == "due"


def test_an_as_needed_item_is_never_due():
    _, st = at(fresh(), SNOW, 2000.0, snow_runs=400)
    for key in ("snow_shear_pins", "snow_scraper"):
        assert st[key]["due"] == "as needed" and st[key]["pct"] is None and st[key]["due"] not in REMINDED


def test_the_pre_winter_items_come_due_when_the_snow_blower_goes_on():
    items, st = at(fresh(), MOWER_PRO, 1000.0)
    items, st = at(items, SNOW, 1100.0)
    assert st["snow_preseason"]["due"] == "due" and st["snow_lubricate"]["due"] == "due"
    maintenance.mark_done(next(i for i in items if i["key"] == "snow_preseason"), counters(1101.0), now=1101.0 * DAY)
    items, st = at(items, SNOW, 1150.0)
    assert st["snow_preseason"]["due"] == "ok" and st["snow_lubricate"]["due"] == "due"
    items, st = at(items, MOWER_PRO, 1250.0)
    assert st["snow_preseason"]["due"] == "paused"
    items, st = at(items, 2, 1400.0)                              # a blower for the leaves, between the two
    assert st["snow_preseason"]["due"] == "ok"
    items, st = at(items, SNOW, 1460.0)                           # the next winter
    assert st["snow_preseason"]["due"] == "due"


def test_a_seasonal_item_is_not_due_just_because_the_panel_first_sees_its_head():
    _, st = at(fresh(), SNOW, 1010.0)                             # some days after the items were made
    assert st["snow_preseason"]["due"] == "ok" and st["snow_storage"]["due"] == "ok"
    _, st = at(fresh(), MOWER_PRO, 1010.0)
    assert st["snow_storage"]["due"] == "ok"


def test_off_season_storage_comes_due_when_the_snow_blower_comes_off_and_is_not_paused():
    items, st = at(fresh(), SNOW, 1000.0)
    items, st = at(items, MOWER_PRO, 1100.0)
    assert st["snow_storage"]["due"] == "due" and not st["snow_storage"]["paused"]
    stored = [dict(i) for i in items]
    maintenance.mark_done(next(i for i in items if i["key"] == "snow_storage"), counters(1101.0), now=1101.0 * DAY)
    _, st = at(items, MOWER_PRO, 1150.0)
    assert st["snow_storage"]["due"] == "ok"
    _, st = at(stored, SNOW, 1300.0)                              # never done, and the head is back on: no longer asked
    assert st["snow_storage"]["due"] == "ok"


def test_snow_runs_count_only_runs_with_the_snow_blower(tmp_path):
    store = Store(str(tmp_path))
    for head in (SNOW, SNOW, MOWER_PRO, None):
        store.start_run(0, head, None)
    c = maintenance.counters_from(store, 0)
    assert c["snow_runs"] == 2 and c["mows"] == 1 and c["runs"] == 4


# -- an install from before items had a head ---------------------------------------------------------------------------
OLD = [   # defaults version 1, as stored: no head; the user deleted "Deck cleaning" and added an item of their own
    {"id": "a1", "key": "blades", "name": "Blades: replace", "unit": "days", "interval": 60, "done_at": 990 * DAY,
     "baseline": 990.0, "note": "flipped"},
    {"id": "a2", "key": "track_grease", "name": "Tracks: grease", "unit": "days", "interval": 14, "done_at": 995 * DAY,
     "baseline": 995.0, "note": ""},
    {"id": "a3", "key": "battery", "name": "Battery health review", "unit": "charge_cycles", "interval": 500,
     "done_at": 900 * DAY, "baseline": 12, "note": ""},
    {"id": "a4", "key": "season", "name": "Season service (head change)", "unit": "head_change", "interval": 1,
     "done_at": 900 * DAY, "baseline": 2, "note": ""},
    {"id": "a5", "key": None, "name": "Sharpen the spare blades", "unit": "blade_hours", "interval": 25,
     "done_at": 950 * DAY, "baseline": 4.5, "note": ""},
    {"id": "a6", "key": None, "name": "Wash the charging pads", "unit": "runs", "interval": 20, "done_at": 950 * DAY,
     "baseline": 7, "note": "vinegar"},
]


def panel(tmp_path, head, items=None, version=None):
    store = Store(str(tmp_path))
    if items is not None:
        store.set_setting("maintenance_items", items)
    if version is not None:
        store.set_setting("maintenance_defaults", version)
    o = SimpleNamespace(store=store, rec=SimpleNamespace(head_type=head))
    o.maintenance = lambda: Ops.maintenance(o)
    state = SimpleNamespace(rec=SimpleNamespace(store=store), ops=o)
    return store, o, SimpleNamespace(app=SimpleNamespace(state=state))


def test_an_install_from_before_heads_keeps_its_items_and_history(tmp_path):
    store, o, _ = panel(tmp_path, None, [dict(i) for i in OLD], version=1)
    view = {i["id"]: i for i in o.maintenance()["items"]}
    for old in OLD:                                              # nothing stored is lost or reset
        assert {k: view[old["id"]][k] for k in old} == old
    assert view["a1"]["head"] == "mower" and view["a5"]["head"] == "mower"         # counted in blade-motor hours
    assert all(view[i]["head"] == "any" for i in ("a2", "a3", "a4", "a6"))
    keys = [i["key"] for i in view.values()]
    assert "deck" not in keys                                    # a default the user deleted stays deleted
    assert sorted(k for k in keys if k and k.startswith("snow_")) == sorted(
        k for k in maintenance.RECOMMENDED if k.startswith("snow_"))
    assert store.setting("maintenance_defaults") == maintenance.DEFAULTS_VERSION == 2
    stored = store.setting("maintenance_items")
    assert o.maintenance()["items"] and store.setting("maintenance_items") == stored    # once: nothing more is added
    assert [e["kind"] for e in store.events()].count("maintenance_defaults") == 1


def test_an_install_from_before_heads_pauses_for_the_head_attached(tmp_path):
    store, o, _ = panel(tmp_path, SNOW, [dict(i) for i in OLD], version=1)
    view = {i["id"]: i for i in o.maintenance()["items"]}
    assert view["a1"]["due"] == "paused" and view["a5"]["due"] == "paused"
    assert view["a2"]["due"] != "paused" and view["a1"]["interval"] == 60 and view["a1"]["note"] == "flipped"
    assert not any(i["paused"] for i in view.values() if i["head"] == "snow")


def test_the_first_defaults_reach_today_in_one_step(tmp_path):
    """An install older still (before Yarbo's intervals) takes both upgrades on its first look."""
    first = [{"id": "b1", "name": "Blades: inspect or replace", "unit": "blade_hours", "interval": 40, "done_at": 0,
              "baseline": 3, "note": ""},
             {"id": "b2", "name": "Deck cleaning", "unit": "mows", "interval": None, "done_at": 0, "baseline": 0,
              "note": ""}]
    store, o, _ = panel(tmp_path, MOWER_PRO, first)
    view = {i["key"]: i for i in o.maintenance()["items"]}
    assert view["blades"]["id"] == "b1" and view["blades"]["interval"] == 40 and view["blades"]["baseline"] == 3
    assert view["blades"]["head"] == view["deck"]["head"] == "mower" and view["track_grease"]["head"] == "any"
    assert view["snow_chute"]["due"] == "paused"


def test_a_new_install_starts_with_heads_and_the_view_names_them(tmp_path):
    store, o, _ = panel(tmp_path, None)
    view = o.maintenance()
    assert view["heads"] == {"any": "Any head", "mower": "Mower", "snow": "Snow blower"}
    assert {i["head_label"] for i in view["items"]} == set(view["heads"].values())
    assert store.setting("maintenance_defaults") == 2 and not store.events()


# -- the routes --------------------------------------------------------------------------------------------------------
def run(coro):
    return asyncio.run(coro)


def sent(view):
    """What the page sends back: the fields it knew before items had a head."""
    return [{k: i[k] for k in ("id", "key", "name", "unit", "interval", "done_at", "baseline", "note")}
            for i in view["items"]]


def test_a_client_that_sends_no_head_keeps_each_items_head_and_pause(tmp_path):
    store, o, request = panel(tmp_path, SNOW)
    before = o.maintenance()
    body = sent(before)
    next(i for i in body if i["key"] == "blades")["interval"] = 45
    after = {i["key"]: i for i in run(main.maintenance_items(request, body))["items"]}
    assert after["blades"]["interval"] == 45 and after["blades"]["head"] == "mower" and after["blades"]["paused"]
    stored = {i["key"]: i for i in store.setting("maintenance_items")}
    was = next(i for i in before["items"] if i["key"] == "blades")
    assert stored["blades"]["paused_at"] == was["paused_at"] and after["snow_chute"]["head"] == "snow"


def test_a_new_item_takes_the_head_it_is_given(tmp_path):
    store, o, request = panel(tmp_path, SNOW)
    body = sent(o.maintenance()) + [{"name": "Edge trimmer line", "unit": "mows", "interval": 10, "head": "mower"},
                                    {"name": "Wax the chute", "unit": "snow_runs", "interval": 5, "head": "snow"},
                                    {"name": "Check the bumper", "unit": "runs", "interval": 30}]
    after = {i["name"]: i for i in run(main.maintenance_items(request, body))["items"]}
    assert after["Edge trimmer line"]["due"] == "paused" and after["Wax the chute"]["due"] == "ok"
    assert after["Check the bumper"]["head"] == "any"


@pytest.mark.parametrize("item", [
    {"name": "x", "unit": "days", "interval": 5, "head": "plough"},
    {"name": "x", "unit": "head_on", "interval": 1},                       # which head? it has to say
    {"name": "x", "unit": "head_off", "interval": 1, "head": "any"},
    {"name": "x", "unit": "hours", "interval": 5},
    {"name": " ", "unit": "days", "interval": 5},
    {"name": "x", "unit": "days", "interval": 0},
])
def test_a_bad_item_is_refused_and_nothing_is_saved(tmp_path, item):
    store, o, request = panel(tmp_path, MOWER_PRO)
    stored = (o.maintenance(), store.setting("maintenance_items"))[1]
    with pytest.raises(HTTPException) as e:
        run(main.maintenance_items(request, [item]))
    assert e.value.status_code == 400 and store.setting("maintenance_items") == stored


def test_marking_a_paused_item_done_keeps_it_paused(tmp_path):
    store, o, request = panel(tmp_path, SNOW)
    blades = next(i for i in o.maintenance()["items"] if i["key"] == "blades")
    after = {i["key"]: i for i in run(main.maintenance_done(request, blades["id"], {"note": "new set"}))["items"]}
    assert after["blades"]["due"] == "paused" and after["blades"]["note"] == "new set" and after["blades"]["used"] == 0
    assert after["blades"]["done_at"] > blades["done_at"] - 1
