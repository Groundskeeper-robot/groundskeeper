"""Plan is for the attached head: a plan whose areas are labelled for other heads is refused (a mow plan with the snow
blower on), and the pickers name each plan's heads. Area labels use the head numbers ([static read] app 3.19.10:
1 snow blower, 2 blower, 3 lawn mower, 4 Smart Cover). Synthetic plans and maps only."""
import pytest

from app import control, why
from tests.test_phase2 import good_ctx, make_controller, run

MOW, SNOW = 3, 1
LABELS = {1: [SNOW], 11: [MOW], 34: [MOW], 50: []}
PLANS = [{"id": 1, "name": "Mow All", "areaIds": [11, 34]}, {"id": 2, "name": "Driveway", "areaIds": [1]},
         {"id": 3, "name": "Both", "areaIds": [1, 34]}, {"id": 4, "name": "Unlabelled", "areaIds": [50]},
         {"id": 5, "name": "Driveway and walk", "areaIds": [1, 3]}, {"id": 6, "name": "Walk", "areaIds": [3]},
         {"id": 7, "name": "No-head walk", "areaIds": [9]}, {"id": 8, "name": "Ambiguous", "areaIds": [11]}]


def ctx(head, age=5.0, labels=LABELS, walks=(3, 5, 7, 9)):
    return good_ctx(plans=PLANS, head_type=head, head_age_s=age, area_labels=labels, conditions="Dry",
                    sidewalk_ids=walks)


def head_check(head, plan_id, **kw):
    checks = control.check("start_plan", {"plan_id": plan_id}, ctx(head, **kw), dict(control.GATE_DEFAULTS), "user")
    return next(c for c in checks if c["name"] == "Plan is for the attached head")


def test_a_mow_plan_with_the_snow_blower_on_is_refused_hard():
    c = head_check(SNOW, 1)
    assert c["ok"] is False and c["hard"] is True
    assert c["detail"] == "snow blower attached, but the plan's areas are for lawn mower"


def test_a_plan_for_the_attached_head_passes():
    assert head_check(SNOW, 2)["ok"] is True
    assert head_check(MOW, 1)["ok"] is True
    assert head_check(5, 1)["ok"] is True                         # Mower Pro counts as a lawn mower


def test_a_plan_mixing_heads_is_refused_for_either():
    """ADR 0015: a plan with a feature labelled for another head is refused, even with one for the attached head."""
    for head in (SNOW, MOW):
        c = head_check(head, 3)
        assert c["ok"] is False and c["hard"] is True and "is for another head" in c["detail"]
    assert "area or sidewalk 34" in head_check(SNOW, 3)["detail"]


def test_an_unlabelled_area_beside_labelled_ones_adds_nothing():
    labels = {**LABELS, 60: []}
    assert head_check(SNOW, 2, labels=labels)["ok"] is True
    plans = PLANS + [{"id": 9, "name": "Driveway and unlabelled", "areaIds": [1, 60]}]
    c = control.check("start_plan", {"plan_id": 9},
                      good_ctx(plans=plans, head_type=SNOW, head_age_s=5.0, area_labels=labels, conditions="Dry"),
                      dict(control.GATE_DEFAULTS), "user")
    assert next(x for x in c if x["name"] == "Plan is for the attached head")["ok"] is True


def test_an_area_labelled_for_two_heads_passes_for_either():
    labels = {**LABELS, 1: [SNOW, MOW]}
    assert head_check(SNOW, 2, labels=labels)["ok"] is True and head_check(MOW, 2, labels=labels)["ok"] is True


@pytest.mark.parametrize("head, age", [
    (None, 5.0), (SNOW, None), (SNOW, 500.0),                   # none reported; no time; past Robot online's limit
    (SNOW, -1.0), (True, 5.0), ("1", 5.0), (SNOW, True),        # the clock went back; not a whole number
])
def test_a_head_that_is_not_known_fails_closed(head, age):
    c = head_check(head, 2, age=age)                              # even the snow plan: the head can't be confirmed
    assert c["ok"] is None and c["hard"] is True and "not known" in c["detail"]


@pytest.mark.parametrize("head, plan_id, why_text", [
    (10, 1, "the attached head has no area label"),              # Lawn Mini: no label of its own in the app
    (0, 1, "the attached head has no area label"),               # no head
    (11, 2, "the attached head has no area label"),              # Plower
    (99, 2, "the attached head has no area label"),              # trimmer
    (SNOW, 4, "none of the plan's areas is labelled for a head"),
])
def test_when_the_map_cannot_say_it_is_listed_and_does_not_block(head, plan_id, why_text):
    c = head_check(head, plan_id)
    assert c["ok"] is None and c["hard"] is False and c["detail"] == f"not known: {why_text}"


def test_garbage_labels_are_ignored():
    labels = {11: ["3", None, 3.0, True], 34: "3"}
    assert control.plan_heads(PLANS[0], labels) == set()
    assert control.area_labels({"areas": [{"id": 11, "labels": [3]}, {"id": "x", "labels": [1]}, {"id": 2},
                                          "junk", {"id": 5, "labels": "1"}]}) == {11: [3], 2: None, 5: None}
    # (no labels key, or labels that aren't a list: not read, None; an id that isn't an int: left out)


def test_the_controller_refuses_and_sends_nothing(tmp_path):
    store, cloud, c = make_controller(tmp_path, ctx=ctx(SNOW), enabled=True)
    r = run(c.send("start_plan", {"plan_id": 1}, override=True))   # an override doesn't touch a hard check
    assert not r["sent"] and "Plan is for the attached head" in r["refused"] and cloud.sent == []


def test_the_reason_is_explained():
    assert why.CHECKS["Plan is for the attached head"][0] == "plan_head"


def test_the_plan_lists_name_each_plans_heads():
    from app import main
    raw = {"areas": [{"id": a, "labels": l} for a, l in LABELS.items()]}
    got = {p["id"]: p["heads"] for p in main._with_heads(PLANS[:4], raw)}
    assert got == {1: ["lawn mower"], 2: ["snow blower"], 3: ["snow blower", "lawn mower"], 4: []}
    runs = {p["id"]: p["runs_with"] for p in main._with_heads(PLANS[:4], raw)}
    assert runs == {1: ["lawn mower"], 2: ["snow blower"], 3: [], 4: None}    # mixed: neither; unlabelled: can't say
    assert "heads" not in PLANS[0]                                # the robot's plans are not changed


def test_a_negative_head_code_fails_closed(tmp_path):
    """CodeRabbit on #249: -1 is not a head; a mow plan must not start on it, even with an override."""
    assert head_check(-1, 1)["hard"] is True and head_check(-1, 1)["ok"] is None
    store, cloud, c = make_controller(tmp_path, ctx=ctx(-1), enabled=True)
    r = run(c.send("start_plan", {"plan_id": 1}, override=True))
    assert not r["sent"] and "Plan is for the attached head" in r["refused"] and cloud.sent == []


@pytest.mark.parametrize("labels", [{**LABELS, 34: None}, {k: v for k, v in LABELS.items() if k != 34}])
def test_an_area_whose_labels_could_not_be_read_fails_closed(labels):
    """CodeRabbit on #249: labels left out of the map (and not read from the records), or an area not on the map,
    may be another head's: refused."""
    c = head_check(SNOW, 1, labels=labels)
    assert c["ok"] is None and c["hard"] is True and "sidewalk 34 could not be read" in c["detail"]


def test_a_head_with_no_label_is_not_blocked_by_unread_labels():
    c = head_check(10, 1, labels={**LABELS, 34: None})          # Lawn Mini: the labels say nothing about it
    assert c["ok"] is None and c["hard"] is False


def _ops_with(map_areas, records=None, fail=False):
    from types import SimpleNamespace
    from app.ops import Ops

    async def read_area_records():
        if fail:
            raise TimeoutError()
        read_area_records.calls += 1
        return records or {}
    read_area_records.calls = 0
    rec = SimpleNamespace(map_raw={"areas": map_areas}, plans=PLANS, read_area_records=read_area_records)
    return SimpleNamespace(rec=rec, _plan_area_labels=Ops._plan_area_labels), read_area_records


def test_labels_left_out_of_the_map_are_read_from_the_area_records():
    o, reader = _ops_with([{"id": 11, "labels": [MOW]}, {"id": 34}], records={34: {"id": 34, "labels": [SNOW]}})
    got = run(o._plan_area_labels(o, {"plan_id": 1}))
    assert got[11] == [MOW] and got[34] == [SNOW] and reader.calls == 1
    o, reader = _ops_with([{"id": 11, "labels": [MOW]}, {"id": 34, "labels": [MOW]}])
    run(o._plan_area_labels(o, {"plan_id": 1}))
    assert reader.calls == 0                                      # nothing missing: no read


def test_a_failed_record_read_leaves_the_labels_unknown():
    o, _ = _ops_with([{"id": 11, "labels": [MOW]}, {"id": 34}], fail=True)
    got = run(o._plan_area_labels(o, {"plan_id": 1}))
    assert got[34] is None and head_check(MOW, 1, labels=got)["hard"] is True


# -- sidewalks in a plan: the app puts a sidewalk's id in a plan's areaIds ([static read] app 3.19.10) ----------------
WALK_MAP = {"areas": [{"id": 1, "labels": [SNOW]}, {"id": 11, "labels": [MOW]}],
            "sidewalks": [{"id": 3, "head_type": 1}, {"id": 5, "head_type": 4}, {"id": 7, "head_type": 99},
                          {"id": 9}, {"id": 11, "head_type": 1}]}


def test_a_sidewalk_counts_as_the_head_it_is_for():
    labels = control.area_labels(WALK_MAP)
    assert labels[3] == [SNOW] and labels[5] == [4] and labels[7] == [99]
    assert labels[9] is None                                     # no head_type: not known
    assert labels[11] is None                                    # an id both an area and a sidewalk: can't tell


def test_a_snow_plan_with_a_sidewalk_passes_with_the_snow_blower_on():
    labels = control.area_labels(WALK_MAP)
    c = head_check(SNOW, 5, labels=labels)
    assert c["ok"] is True and c["hard"] is True


def test_a_sidewalk_only_plan_is_refused_with_the_mower_on():
    c = head_check(MOW, 6, labels=control.area_labels(WALK_MAP))
    assert c["ok"] is False and "snow blower" in c["detail"]


def test_a_sidewalk_without_a_head_or_an_ambiguous_id_fails_closed():
    labels = control.area_labels(WALK_MAP)
    assert head_check(SNOW, 7, labels=labels)["hard"] is True and head_check(SNOW, 7, labels=labels)["ok"] is None
    assert head_check(SNOW, 8, labels=labels)["ok"] is None and head_check(SNOW, 8, labels=labels)["hard"] is True


def test_the_area_record_read_skips_sidewalks():
    o, reader = _ops_with([{"id": 1, "labels": [SNOW]}], records={})
    o.rec.map_raw["sidewalks"] = [{"id": 3, "head_type": 1}]
    o.rec.plans = [{"id": 5, "areaIds": [1, 3]}]
    got = run(o._plan_area_labels(o, {"plan_id": 5}))
    assert got[3] == [SNOW] and reader.calls == 0


def test_the_plan_lists_name_a_sidewalks_head():
    from app import main
    got = main._with_heads([{"id": 5, "name": "Driveway and walk", "areaIds": [1, 3]}], WALK_MAP)
    assert got[0]["heads"] == ["snow blower"]


def test_a_path_memory_plan_is_the_trimmers_and_refused_with_another_head():
    """Review on #257: a path memory (head_type 99) counted as no head and let any head start it."""
    plans = PLANS + [{"id": 9, "name": "Trim", "areaIds": [7]}]
    labels = control.area_labels(WALK_MAP)
    checks = control.check("start_plan", {"plan_id": 9}, {**ctx(SNOW, labels=labels), "plans": plans},
                           dict(control.GATE_DEFAULTS), "user")
    c = next(c for c in checks if c["name"] == "Plan is for the attached head")
    assert c["ok"] is False and c["hard"] is True and "trimmer" in c["detail"]


def test_a_plan_with_a_sidewalk_needs_the_sidewalks_head_whatever_its_areas_say():
    """Review on #257: a mower area plus a snow sidewalk (made in the app) passed with the mower on."""
    plans = PLANS + [{"id": 10, "name": "Mixed", "areaIds": [20, 3]}]
    labels = {**control.area_labels(WALK_MAP), 20: [MOW]}        # (11 is the ambiguous id in WALK_MAP)
    def check(head):
        out = control.check("start_plan", {"plan_id": 10}, {**ctx(head, labels=labels), "plans": plans},
                            dict(control.GATE_DEFAULTS), "user")
        return next(c for c in out if c["name"] == "Plan is for the attached head")
    assert check(MOW)["ok"] is False and "sidewalks are for snow blower" in check(MOW)["detail"]
    assert check(SNOW)["ok"] is False and "area or sidewalk 20" in check(SNOW)["detail"]    # mixed: ADR 0015


# -- labels read fresh when a start is sent (ADR 0015: a relabel in the app counts at once) --------------------------
def test_a_start_reads_every_plan_area_from_the_records():
    o, reader = _ops_with([{"id": 11, "labels": [MOW]}, {"id": 34, "labels": [MOW]}],
                          records={11: {"id": 11, "labels": [MOW]}, 34: {"id": 34, "labels": [SNOW]}})
    token = control.FRESH_LABELS.set(True)
    try:
        got = run(o._plan_area_labels(o, {"plan_id": 1}))
    finally:
        control.FRESH_LABELS.reset(token)
    assert got[34] == [SNOW] and reader.calls == 1                 # relabelled in the app: the record wins
    assert head_check(MOW, 1, labels=got)["ok"] is False


def test_a_failed_fresh_read_keeps_the_maps_labels():
    o, _ = _ops_with([{"id": 11, "labels": [MOW]}, {"id": 34, "labels": [MOW]}], fail=True)
    token = control.FRESH_LABELS.set(True)
    try:
        got = run(o._plan_area_labels(o, {"plan_id": 1}))
    finally:
        control.FRESH_LABELS.reset(token)
    assert got[11] == [MOW] and got[34] == [MOW]


def test_a_record_without_labels_does_not_clear_the_maps():
    o, _ = _ops_with([{"id": 11, "labels": [MOW]}, {"id": 34, "labels": [MOW]}], records={34: {"id": 34}})
    token = control.FRESH_LABELS.set(True)
    try:
        got = run(o._plan_area_labels(o, {"plan_id": 1}))
    finally:
        control.FRESH_LABELS.reset(token)
    assert got[34] == [MOW]


def test_only_a_start_being_sent_asks_for_fresh_labels(tmp_path):
    seen = []
    store, cloud, c = make_controller(tmp_path, ctx=ctx(MOW), enabled=True)

    async def context(args):
        seen.append(control.FRESH_LABELS.get())
        return ctx(MOW)
    c._context = context
    run(c.preview("start_plan", {"plan_id": 1}))
    run(c.send("start_plan", {"plan_id": 1}))
    run(c.send("pause", {}))
    assert seen == [False, True, False] and control.FRESH_LABELS.get() is False
