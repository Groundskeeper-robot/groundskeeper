"""Maintenance items by head (§15): the snow blower has its own items, an item for a head that is not attached is
paused while another head the panel knows is on (its count stands still, it is not due, no reminder), and an install
from before items had a head keeps everything it stored. All synthetic.

The routes are tested with a small stand-in of their own (`panel`), not test_settings_api's fake_request: the view
needs the real Ops.maintenance and a recorder head to pause by, which FakeOps doesn't have."""
import asyncio
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from app import main, maintenance
from app.ops import Ops
from app.store import Store

DAY = 86400.0
MOWER, MOWER_PRO, SNOW, BLOWER, NO_HEAD = 3, 5, 1, 2, 0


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
    assert snow == {"snow_chute", "snow_auger", "snow_shear_pins", "snow_scraper", "snow_lubricate", "snow_storage"}


def test_the_snow_blower_defaults_are_per_run_as_needed_or_seasonal_never_hours():
    snow = {i["key"]: i for i in maintenance.default_items(counters()) if i["head"] == "snow"}
    assert {i["unit"] for i in snow.values()} == {"snow_runs", "as_needed", "head_on", "head_off"}
    assert snow["snow_chute"]["interval"] == snow["snow_auger"]["interval"] == 1        # every run
    assert snow["snow_shear_pins"]["interval"] is None and snow["snow_scraper"]["interval"] is None
    assert snow["snow_lubricate"]["unit"] == "head_on"
    assert snow["snow_storage"]["unit"] == "head_off"
    st = maintenance.status(list(snow.values()), counters())
    assert all(i["recommended"]["source"].startswith("https://") for i in st)


# -- paused for the other head -----------------------------------------------------------------------------------------
@pytest.mark.parametrize("head", [MOWER, MOWER_PRO, 10])
def test_with_a_mower_attached_the_snow_blower_items_are_paused(head):
    items, st = at(fresh(), head, 1000.0)
    for key in ("snow_chute", "snow_auger", "snow_shear_pins", "snow_scraper", "snow_lubricate"):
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
    assert not [k for k, i in st.items() if i["head"] == "mower" and i["remind"]]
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


@pytest.mark.parametrize("head", [NO_HEAD, 42, -1, 7])
def test_no_head_or_one_the_panel_cannot_place_pauses_nothing(head):
    """No head attached (a swap passes through it), or a number nobody knows: every item counts and reminds."""
    _, st = at(fresh(), head, 1100.0)
    assert not any(i["paused"] for i in st.values())
    assert st["blades"]["due"] == "overdue"
    items, _ = at(fresh(), SNOW, 1000.0)                          # and it wakes what the snow blower had paused
    _, st = at(items, head, 1001.0)
    assert not any(i["paused"] for i in st.values())


@pytest.mark.parametrize("head,name", [(BLOWER, "blower"), (4, "smart cover"), (11, "plower"), (99, "trimmer")])
def test_another_known_head_pauses_the_mower_and_snow_blower_items(head, name):
    """A plower all winter no longer lets the blades come due; neither do a blower's weeks in the autumn."""
    items, _ = at(fresh(), MOWER_PRO, 1000.0)
    items, _ = at(items, head, 1010.0)
    items, st = at(items, head, 1200.0)
    for key in ("blades", "deck", "snow_chute", "snow_lubricate"):
        assert st[key]["due"] == "paused" and st[key]["paused_why"] == f"Paused while the {name} is attached."
    assert st["blades"]["used"] == pytest.approx(10) and not st["blades"]["remind"]
    assert not st["track_grease"]["paused"] and not st["season"]["paused"]


def test_a_paused_item_takes_the_reason_of_the_head_now_on():
    items, st = at(fresh(), SNOW, 1000.0)
    assert st["blades"]["paused_why"] == "Paused while the snow blower is attached."
    items, st = at(items, BLOWER, 1010.0)
    assert st["blades"]["paused_why"] == "Paused while the blower is attached."
    _, st = at(items, MOWER_PRO, 1010.0)
    assert st["snow_chute"]["paused_why"] == "Paused while the mower is attached." and st["blades"]["paused_why"] is None


@pytest.mark.parametrize("head", ["1", 1.0, True, None])
def test_a_head_report_that_is_no_whole_number_changes_nothing(head):
    paused, _ = at(fresh(), SNOW, 1000.0)
    again, changed = maintenance.apply_head(paused, counters(1050.0), head, now=1050.0 * DAY)
    assert not changed and again == paused                        # what the last report set stands


def test_a_panel_restart_does_not_wake_the_other_heads_items():
    """After a restart the head is not known until the robot reports it: the stored pause stands meanwhile."""
    paused, _ = at(fresh(), SNOW, 1000.0)
    _, st = at(paused, None, 1150.0)
    assert st["blades"]["due"] == "paused" and not st["blades"]["remind"]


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
        assert st[key]["due"] == "as needed" and st[key]["pct"] is None and not st[key]["remind"]


def test_the_season_items_come_due_when_the_snow_blower_goes_on():
    items, st = at(fresh(), MOWER_PRO, 1000.0)
    items, st = at(items, SNOW, 1100.0, head_change=1)
    assert st["snow_lubricate"]["due"] == "due" and st["season"]["due"] == "due"     # the pre-winter check
    assert "snow_preseason" not in st                              # one item for it, not two
    maintenance.mark_done(next(i for i in items if i["key"] == "snow_lubricate"), counters(1101.0), now=1101.0 * DAY)
    items, st = at(items, SNOW, 1150.0)
    assert st["snow_lubricate"]["due"] == "ok"
    items, st = at(items, MOWER_PRO, 1250.0)
    assert st["snow_lubricate"]["due"] == "paused"
    items, st = at(items, NO_HEAD, 1400.0)                         # stored headless over the summer
    assert st["snow_lubricate"]["due"] == "ok"
    items, st = at(items, SNOW, 1460.0)                           # the next winter
    assert st["snow_lubricate"]["due"] == "due"


def test_a_seasonal_item_is_not_due_just_because_the_panel_first_sees_its_head():
    _, st = at(fresh(), SNOW, 1010.0)                             # some days after the items were made
    assert st["snow_lubricate"]["due"] == "ok" and st["snow_storage"]["due"] == "ok"
    _, st = at(fresh(), MOWER_PRO, 1010.0)
    assert st["snow_storage"]["due"] == "ok"


def test_a_reseat_through_no_head_sets_nothing_due():
    items, _ = at(fresh(), SNOW, 1000.0)
    items, _ = at(items, NO_HEAD, 1000.01)
    _, st = at(items, SNOW, 1000.02)
    assert st["snow_lubricate"]["due"] == "ok" and st["snow_storage"]["due"] == "ok"


@pytest.mark.parametrize("next_head", [MOWER_PRO, BLOWER])
def test_off_season_storage_comes_due_when_another_head_goes_on_and_is_not_paused(next_head):
    items, st = at(fresh(), SNOW, 1000.0)
    items, st = at(items, NO_HEAD, 1090.0)                        # off, nothing on yet: not counted as the season's end
    assert st["snow_storage"]["due"] == "ok"
    items, st = at(items, next_head, 1100.0)
    assert st["snow_storage"]["due"] == "due" and not st["snow_storage"]["paused"] and st["snow_storage"]["remind"]
    stored = [dict(i) for i in items]
    maintenance.mark_done(next(i for i in items if i["key"] == "snow_storage"), counters(1101.0), now=1101.0 * DAY)
    _, st = at(items, next_head, 1150.0)
    assert st["snow_storage"]["due"] == "ok"
    _, st = at(stored, SNOW, 1300.0)                              # never done, and the head is back on: no longer asked
    assert st["snow_storage"]["due"] == "ok"


def test_a_check_made_at_every_run_is_shown_due_but_not_sent_as_the_daily_reminder():
    _, st = at(fresh(), SNOW, 1000.0, snow_runs=1)
    assert st["snow_chute"]["due"] == "due" and not st["snow_chute"]["remind"]
    assert not st["snow_shear_pins"]["remind"] and not st["blades"]["remind"]     # as needed; paused
    _, st = at(fresh(), MOWER_PRO, 1200.0)
    assert st["blades"]["remind"] and st["track_grease"]["remind"]


def test_snow_runs_count_finished_snow_blower_runs_that_moved(tmp_path):
    store = Store(str(tmp_path))
    for head, ended, metres in ((SNOW, 50, 120), (SNOW, 50, 80), (SNOW, None, None), (SNOW, 50, 0), (MOWER_PRO, 50, 300),
                                (10, 50, 200), (None, 50, 10)):
        rid = store.start_run(0, head, None)
        if ended:
            store.db.execute("UPDATE runs SET ended=?, distance_m=? WHERE id=?", (ended, metres, rid))
    c = maintenance.counters_from(store, 0)
    assert c["snow_runs"] == 2                       # not the one still going, nor the start that went nowhere
    assert c["mows"] == 2 and c["runs"] == 7         # a Lawn Mini run is a mow too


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
    tmp_path.mkdir(parents=True, exist_ok=True)
    store = Store(str(tmp_path))
    if items is not None:
        store.set_setting("maintenance_items", items)
    if version is not None:
        store.set_setting("maintenance_defaults", version)
    o = SimpleNamespace(store=store, rec=SimpleNamespace(head_type=head), _maint_head=None)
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


def test_an_install_upgraded_with_the_snow_blower_on_sees_its_season_items_due(tmp_path):
    store, o, _ = panel(tmp_path, SNOW, [dict(i) for i in OLD], version=1)
    view = {i["key"]: i for i in o.maintenance()["items"]}
    assert view["snow_lubricate"]["due"] == "due" and view["snow_storage"]["due"] == "ok"
    store, o, _ = panel(tmp_path / "mower", MOWER_PRO, [dict(i) for i in OLD], version=1)
    view = {i["key"]: i for i in o.maintenance()["items"]}
    assert view["snow_lubricate"]["due"] == "paused" and view["snow_storage"]["due"] == "ok"


def test_after_a_panel_restart_the_stored_pause_stands_until_the_robot_reports(tmp_path):
    store, o, _ = panel(tmp_path, SNOW)
    o.maintenance()
    stored = store.setting("maintenance_items")
    o.rec.head_type = None                          # a fresh recorder: the head is not heard yet
    view = {i["key"]: i for i in o.maintenance()["items"]}
    assert view["blades"]["due"] == "paused" and store.setting("maintenance_items") == stored


def test_a_new_install_starts_with_heads_and_the_view_names_them(tmp_path):
    store, o, _ = panel(tmp_path, None)
    view = o.maintenance()
    assert view["heads"] == {"any": "Any head", "mower": "Mower", "snow": "Snow blower"}
    assert {i["head_label"] for i in view["items"]} == set(view["heads"].values())
    assert store.setting("maintenance_defaults") == 2 and not store.events()


# -- the routes --------------------------------------------------------------------------------------------------------
def run(coro):
    return asyncio.run(coro)


def sent(view, fields=("id", "key", "name", "unit", "interval", "done_at", "baseline", "note")):
    """What a client sends back; by default the fields a page knew before items had a head."""
    return [{k: i[k] for k in fields} for i in view["items"]]


def age(store, key, days):
    """Move an item's count back `days`, as if it had been counting that long."""
    items = store.setting("maintenance_items")
    for it in items:
        if it["key"] == key:
            it["baseline"] -= days
            it["done_at"] -= days * DAY
    store.set_setting("maintenance_items", items)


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


def test_a_page_left_open_across_a_head_change_cannot_put_back_the_winter(tmp_path):
    store, o, request = panel(tmp_path, MOWER_PRO)
    o.maintenance()
    age(store, "blades", 20)                         # 20 days of mowing on the blades
    o.rec.head_type = SNOW
    o.maintenance()
    items = store.setting("maintenance_items")      # a 120-day winter
    for it in items:
        if it.get("paused_at") is not None:
            it["paused_at"] -= 120 * DAY
            it["paused_base"] -= 120
            it["baseline"] -= 120
    store.set_setting("maintenance_items", items)
    page = o.maintenance()                           # the page is drawn and left open
    o.rec.head_type = MOWER_PRO                      # the mower goes back on
    blades = next(i for i in o.maintenance()["items"] if i["key"] == "blades")
    assert blades["due"] == "ok" and blades["used"] == pytest.approx(20)
    body = sent(page, fields=("id", "key", "name", "unit", "interval", "done_at", "baseline", "note", "head"))
    next(i for i in body if i["key"] == "battery")["interval"] = 600
    after = {i["key"]: i for i in run(main.maintenance_items(request, body))["items"]}
    assert after["blades"]["used"] == pytest.approx(20) and after["blades"]["due"] == "ok"
    assert after["battery"]["interval"] == 600


def test_a_client_cannot_move_when_an_item_was_done_or_where_its_count_starts(tmp_path):
    store, o, request = panel(tmp_path, MOWER_PRO)
    o.maintenance()
    age(store, "blades", 30)
    body = sent(o.maintenance())
    for i in body:
        i["baseline"], i["done_at"] = 0, 1.0
    after = {i["key"]: i for i in run(main.maintenance_items(request, body))["items"]}
    assert after["blades"]["used"] == pytest.approx(30, abs=0.01) and after["blades"]["done_at"] > DAY


def test_a_new_unit_counts_from_when_the_item_was_last_done_or_from_now(tmp_path):
    """Before, an assistant changing an item's unit kept the old start (a day number as a run count): never due."""
    store, o, request = panel(tmp_path, MOWER_PRO)
    o.maintenance()
    age(store, "lenses", 10)
    body = sent(o.maintenance())
    for i in body:
        if i["key"] == "lenses":
            i["unit"], i["interval"] = "runs", 5
        if i["key"] == "track_grease":
            i["interval"] = 7
    after = {i["key"]: i for i in run(main.maintenance_items(request, body))["items"]}
    assert after["lenses"]["used"] == 0 and after["lenses"]["due"] == "ok"
    body = [dict(i, unit="days", interval=14) if i["key"] == "lenses" else i for i in sent(o.maintenance())]
    after = {i["key"]: i for i in run(main.maintenance_items(request, body))["items"]}
    assert after["lenses"]["used"] == pytest.approx(10, abs=0.01)     # days: since it was last done


def test_marking_a_paused_item_done_keeps_it_paused(tmp_path):
    store, o, request = panel(tmp_path, MOWER_PRO)
    o.maintenance()
    age(store, "blades", 40)
    o.rec.head_type = SNOW
    blades = next(i for i in o.maintenance()["items"] if i["key"] == "blades")
    assert blades["due"] == "paused" and blades["used"] == pytest.approx(40, abs=0.01)
    after = {i["key"]: i for i in run(main.maintenance_done(request, blades["id"], {"note": "new set"}))["items"]}
    assert after["blades"]["due"] == "paused" and after["blades"]["note"] == "new set"
    assert after["blades"]["used"] == 0 and after["blades"]["done_at"] > blades["done_at"] + 39 * DAY
    o.rec.head_type = MOWER_PRO
    assert next(i for i in o.maintenance()["items"] if i["key"] == "blades")["used"] == pytest.approx(0, abs=0.01)


# -- the head-change hook in the alert loop -------------------------------------------------------------------------
def test_a_head_change_stamps_the_pause_at_once_and_a_failure_is_tried_again(tmp_path):
    store, o, _ = panel(tmp_path, MOWER_PRO)
    o._maintenance_head = lambda: Ops._maintenance_head(o)
    o._maintenance_head()
    assert o._maint_head == MOWER_PRO
    o.rec.head_type = SNOW
    real, calls = o.maintenance, []

    def busy():
        calls.append(1)
        raise RuntimeError("database is locked")
    o.maintenance = busy
    with pytest.raises(RuntimeError):
        o._maintenance_head()
    assert o._maint_head == MOWER_PRO                # not remembered: the next tick tries again
    o.maintenance = real
    o._maintenance_head()
    blades = next(i for i in store.setting("maintenance_items") if i["key"] == "blades")
    assert o._maint_head == SNOW and blades["paused_at"] is not None
    o.maintenance = busy
    o._maintenance_head()                            # the same head again: nothing to do
    assert calls == [1]


# -- counting snow blower runs by their ends ---------------------------------------------------------------------------
def ended(store, run_id, metres):
    """The recorder ends a run (Store.end_run, as Recorder._end_run does); no samples, so the totals are these."""
    store.end_run(run_id, 0.0, "plan finished", SimpleNamespace(distance_m=metres, points=10, fixed_pct=100.0,
                                                                battery_start=90, battery_end=40, max_error=0))


def chute(o):
    return next(i for i in o.maintenance()["items"] if i["key"] == "snow_chute")


def test_a_snow_job_resumed_after_a_recharge_asks_for_the_check_after_its_real_end(tmp_path):
    store, o, request = panel(tmp_path, SNOW)
    o.maintenance()
    a = store.start_run(100, SNOW, None)
    ended(store, a, 50)                                  # stops for a recharge part-way
    assert chute(o)["due"] == "due"
    run(main.maintenance_done(request, chute(o)["id"], {}))     # the chute is cleared during the break
    b = store.start_run(300, SNOW, None)                 # the same plan session goes on: the recorder joins it
    assert store.merge_runs(a, b, reopen=True)
    assert chute(o)["due"] == "ok" and chute(o)["used"] == 0      # not "-1 runs"
    ended(store, a, 120)                                 # the whole job ends
    assert chute(o)["due"] == "due" and store.run_ends()[str(SNOW)] == 2


def test_the_snow_run_count_carries_on_from_the_runs_on_record(tmp_path):
    """An install whose items were counted from the stored runs sees the same number, then one more per end."""
    store = Store(str(tmp_path))
    for metres in (80, 60, 0):                           # recorded before the count was kept; the last went nowhere
        rid = store.start_run(0, SNOW, None)
        store.db.execute("UPDATE runs SET ended=50, distance_m=? WHERE id=?", (metres, rid))
    mower = store.start_run(0, MOWER_PRO, None)
    store.db.execute("UPDATE runs SET ended=50, distance_m=300 WHERE id=?", (mower,))
    assert maintenance.counters_from(store, 0)["snow_runs"] == 2
    ended(store, store.start_run(60, SNOW, None), 0)     # a start that went nowhere
    assert maintenance.counters_from(store, 0)["snow_runs"] == 2
    ended(store, store.start_run(70, SNOW, None), 90)
    assert maintenance.counters_from(store, 0)["snow_runs"] == 3


def test_the_first_run_to_end_after_the_update_counts_once(tmp_path):
    """No page has read the count yet when the first run ends: the count starts from the runs before that one."""
    store = Store(str(tmp_path))
    rid = store.start_run(0, SNOW, None)
    store.db.execute("UPDATE runs SET ended=50, distance_m=80 WHERE id=?", (rid,))
    ended(store, store.start_run(60, SNOW, None), 90)
    assert maintenance.counters_from(store, 0)["snow_runs"] == 2


def test_a_restart_of_the_panel_in_a_job_is_not_a_stop(tmp_path):
    """The panel closes the run it was recording when it starts again, but the robot went on: nothing comes due then,
    and the job counts once, when the run it is joined back into ends. Also the first start after the update."""
    store, o, _ = panel(tmp_path, SNOW)
    rid = store.start_run(0, SNOW, None)
    store.db.execute("UPDATE runs SET ended=5, distance_m=40 WHERE id=?", (rid,))
    a = store.start_run(10, SNOW, None)                  # open when the panel stopped: rows, never totals
    for i in range(30):
        store.add_telemetry({"ts": 10 + i, "run_id": a, "x": float(i), "y": 0.0, "odom_ts": float(10 + i)})
    assert store.close_orphan_runs() == 1                # before any page has read the count
    assert store.run(a)["ended"] is not None and store.run(a)["distance_m"] > 0
    assert chute(o)["due"] == "ok" and maintenance.counters_from(store, 0)["snow_runs"] == 1
    b = store.start_run(100, SNOW, None)                 # the job goes on: the recorder joins it back
    assert store.merge_runs(a, b, reopen=True)
    ended(store, a, 120)
    assert chute(o)["due"] == "due" and maintenance.counters_from(store, 0)["snow_runs"] == 2


# -- the upgrade keeps mower-run counts while Lawn Mini runs join them ---------------------------------------------
def history(store, mower_pro=5, lawn_mini=12):
    for head, n in ((MOWER_PRO, mower_pro), (10, lawn_mini)):
        for _ in range(n):
            rid = store.start_run(0, head, None)
            store.db.execute("UPDATE runs SET ended=50, distance_m=100 WHERE id=?", (rid,))


@pytest.mark.parametrize("version", [0, 1])
def test_an_upgrade_leaves_counts_in_mower_runs_as_they_were(tmp_path, version):
    """Before, Lawn Mini runs weren't mower runs. Counting them now must not push every mower-run item past its
    interval: 5 Mower Pro runs and 12 Lawn Mini runs on record, items done at the 2nd and the 4th mow."""
    old = [{"id": "d1", "key": "deck", "name": "Deck cleaning", "unit": "mows", "interval": 10, "done_at": 900 * DAY,
            "baseline": 2, "note": ""},
           {"id": "u1", "key": None, "name": "Check the skirt", "unit": "mows", "interval": 4, "done_at": 950 * DAY,
            "baseline": 4, "note": "mine"},
           {"id": "u2", "key": None, "name": "Wash the robot", "unit": "runs", "interval": 30, "done_at": 950 * DAY,
            "baseline": 3, "note": ""}]
    if version == 0:                                     # the first defaults had no keys
        old[0]["key"] = None
    store, o, _ = panel(tmp_path, MOWER_PRO, [dict(i) for i in old], version=version)
    history(store)
    view = {i["id"]: i for i in o.maintenance()["items"]}
    assert view["d1"]["used"] == 3 and view["d1"]["due"] == "ok"
    assert view["u1"]["used"] == 1 and view["u1"]["due"] == "ok"
    assert view["u2"]["used"] == 14                     # runs (any head) always counted the Lawn Mini
    assert o.maintenance()["counters"]["mows"] == 17
    history(store, mower_pro=0, lawn_mini=1)            # from now on a Lawn Mini run counts like any mow
    assert {i["id"]: i for i in o.maintenance()["items"]}["d1"]["used"] == 4


def test_a_new_install_counts_mower_runs_from_its_start(tmp_path):
    store, o, _ = panel(tmp_path, MOWER_PRO)
    history(store)
    o.maintenance()                                      # created now, after the history: nothing to keep
    history(store, mower_pro=1, lawn_mini=1)
    assert next(i for i in o.maintenance()["items"] if i["key"] == "deck")["used"] == 2
