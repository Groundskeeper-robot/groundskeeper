"""Plan is for the attached head: a plan whose areas are labelled for other heads is refused (a mow plan with the snow
blower on), and the pickers name each plan's heads. Area labels use the head numbers ([static read] app 3.19.10:
1 snow blower, 2 blower, 3 lawn mower, 4 Smart Cover). Synthetic plans and maps only."""
import pytest

from app import control, why
from tests.test_phase2 import good_ctx, make_controller, run

MOW, SNOW = 3, 1
LABELS = {1: [SNOW], 11: [MOW], 34: [MOW], 50: []}
PLANS = [{"id": 1, "name": "Mow All", "areaIds": [11, 34]}, {"id": 2, "name": "Driveway", "areaIds": [1]},
         {"id": 3, "name": "Both", "areaIds": [1, 34]}, {"id": 4, "name": "Unlabelled", "areaIds": [50]}]


def ctx(head, age=5.0, labels=LABELS):
    return good_ctx(plans=PLANS, head_type=head, head_age_s=age, area_labels=labels, conditions="Dry")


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


def test_a_plan_with_one_area_for_the_head_passes():
    c = head_check(SNOW, 3)
    assert c["ok"] is True and "snow blower, lawn mower" in c["detail"]


@pytest.mark.parametrize("head, age", [
    (None, 5.0), (SNOW, None), (SNOW, 500.0),                   # none reported; no time; past Robot online's limit
    (SNOW, -1.0), (True, 5.0), ("1", 5.0), (SNOW, True),        # the clock went back; not a whole number
])
def test_a_head_that_is_not_known_fails_closed(head, age):
    c = head_check(head, 2, age=age)                              # even the snow plan: the head can't be confirmed
    assert c["ok"] is None and c["hard"] is True and "not known" in c["detail"]


@pytest.mark.parametrize("head, plan_id, why_text", [
    (10, 1, "the attached head has no area label"),              # Lawn Mini: no label of its own in the app
    (SNOW, 4, "none of the plan's areas is labelled for a head"),
])
def test_when_the_map_cannot_say_it_is_listed_and_does_not_block(head, plan_id, why_text):
    c = head_check(head, plan_id)
    assert c["ok"] is None and c["hard"] is False and c["detail"] == f"not known: {why_text}"


def test_garbage_labels_are_ignored():
    labels = {11: ["3", None, 3.0, True], 34: "3"}
    assert control.plan_heads(PLANS[0], labels) == set()
    assert control.area_labels({"areas": [{"id": 11, "labels": [3]}, {"id": "x", "labels": [1]}, {"id": 2},
                                          "junk", {"id": 5, "labels": "1"}]}) == {11: [3]}


def test_the_controller_refuses_and_sends_nothing(tmp_path):
    store, cloud, c = make_controller(tmp_path, ctx=ctx(SNOW), enabled=True)
    r = run(c.send("start_plan", {"plan_id": 1}, override=True))   # an override doesn't touch a hard check
    assert not r["sent"] and "Plan is for the attached head" in r["refused"] and cloud.sent == []


def test_the_reason_is_explained():
    assert why.CHECKS["Plan is for the attached head"][0] == "plan_head"


def test_the_plan_lists_name_each_plans_heads():
    from app import main
    raw = {"areas": [{"id": a, "labels": l} for a, l in LABELS.items()]}
    got = {p["id"]: p["heads"] for p in main._with_heads(PLANS, raw)}
    assert got == {1: ["lawn mower"], 2: ["snow blower"], 3: ["snow blower", "lawn mower"], 4: []}
    assert "heads" not in PLANS[0]                                # the robot's plans are not changed
