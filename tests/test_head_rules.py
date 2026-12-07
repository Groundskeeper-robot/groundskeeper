"""Run rules that depend on the attached head (ADR 0009): only a snow blower named in a recent message skips Lawn
dry, and it keeps every other rule. The rain guard's half is in test_runs.py, the recorder's in test_poses.py."""
import pytest

from app import control


# -- ADR 0009: only a fresh snow blower report relaxes a mowing rule -----------------------------------------------
# No head heard, no head, leaf blower, mower, Smart Cover, Mower Pro, and values that are not a head type at all.
NOT_THE_SNOW_BLOWER = [None, 0, 2, 3, 4, 5, 6, "1", True, 1.0, 1.5, [1]]
WET = {"plans": [{"id": 1}], "error_code": 0, "battery": 90, "running": False, "route_state": "connected",
       "yard": {"ok": True, "detail": "clear", "events": []}, "phone_app_active": False, "conditions": "Wet",
       "presence": True, "writing": False, "air_temp_c": -3.0,
       "connectivity": {"disconnected": [], "invalid": []},
       "stop_button": 0, "stop_age_s": 5.0,   # the emergency stop off (#236)
       "sentry": False, "sentry_age_s": 5.0}  # Sentry Mode off (ADR 0024)
STARTS = [("start_plan", {"plan_id": 1}, "user"), ("start_plan", {"plan_id": 1}, "scheduler"),
          ("start_plan", {"plan_id": 1}, "mcp"), ("start_plan", {"plan_id": 1}, "token"),
          ("resume", {}, "guard"), ("resume", {}, "mcp"), ("resume", {}, "token")]


def _checked(cmd, args, actor, **ctx):
    ctx = {**WET, "snapshot_age_s": 5, "head_age_s": 5, **ctx}
    checks = control.check(cmd, args, ctx, control.GATE_DEFAULTS, actor)
    return control.verdict(checks, override=False), {c["name"]: c for c in checks}


def test_only_a_fresh_snow_blower_report_counts_as_the_snow_blower():
    assert control.snow_blower(1, 0) and control.snow_blower(1, control.ONLINE_S - 1)
    for head in NOT_THE_SNOW_BLOWER:
        assert not control.snow_blower(head, 5), f"head {head!r} must get the mowing rules (ADR 0009)"
    for age in (None, control.ONLINE_S, control.ONLINE_S + 1, -1, -0.5, "5", True):
        assert not control.snow_blower(1, age), f"a report aged {age!r} must get the mowing rules (ADR 0009)"


@pytest.mark.parametrize("cmd, args, actor", STARTS)
def test_lawn_dry_is_listed_but_not_checked_for_the_snow_blower(cmd, args, actor):
    (ok, reason), by_name = _checked(cmd, args, actor, head_type=1)
    assert ok, f"a wet lawn refused a snow blower's {cmd} from {actor}: {reason}"
    lawn = by_name["Lawn dry"]
    assert lawn["ok"] is None and not lawn["hard"] and lawn["detail"] == control.NOT_FOR_SNOW


@pytest.mark.parametrize("cmd, args, actor", [s for s in STARTS if s[2] != "user"])
@pytest.mark.parametrize("head", NOT_THE_SNOW_BLOWER)
def test_lawn_dry_still_refuses_every_other_head(cmd, args, actor, head):
    (ok, reason), _ = _checked(cmd, args, actor, head_type=head)
    assert not ok and "Lawn dry" in reason, f"head {head!r} skipped Lawn dry (ADR 0009: only the snow blower does)"


@pytest.mark.parametrize("cmd, args, actor", [s for s in STARTS if s[2] != "user"])
def test_lawn_dry_still_refuses_when_the_head_report_is_missing_or_stale(cmd, args, actor):
    (ok, reason), _ = _checked(cmd, args, actor)                                    # no head in the context at all
    assert not ok and "Lawn dry" in reason
    # The robot is online, but no message has named the head lately (or ever): the snapshot's age is not the head's.
    for age in (control.ONLINE_S, None, -1):
        (ok, reason), _ = _checked(cmd, args, actor, head_type=1, head_age_s=age)
        assert not ok and "Lawn dry" in reason and "Robot online" not in reason, f"head age {age!r}"


@pytest.mark.parametrize("cmd, args, actor", [s for s in STARTS if s[2] in control.STRICT_ACTORS])
@pytest.mark.parametrize("over, name", [({"yard": {"ok": False, "detail": "person", "events": []}}, "Yard clear"),
                                        ({"yard": {"ok": None, "detail": "no Frigate", "events": []}}, "Yard clear"),
                                        ({"phone_app_active": True}, "Phone app"),
                                        ({"phone_app_active": None}, "Phone app"),
                                        ({"presence": False}, "Someone home"),
                                        ({"presence": None}, "Someone home"),
                                        ({"error_code": 7}, "No active error"),
                                        ({"writing": True}, "write to the robot")])
def test_the_snow_blower_keeps_every_other_rule(cmd, args, actor, over, name):
    (ok, reason), _ = _checked(cmd, args, actor, head_type=1, **over)
    assert not ok and name in reason, f"the snow blower skipped '{name}' (ADR 0009 relaxes Lawn dry and nothing else)"


def test_the_snow_blower_keeps_the_battery_rule():
    (ok, reason), _ = _checked("start_plan", {"plan_id": 1}, "scheduler", head_type=1, battery=5)
    assert not ok and "Battery" in reason


# -- ADR 0016: the cold floor, for the snow heads only ---------------------------------------------------------------
SNOW_HEADS = [1, 11]                                  # the Snow Blower, and the Plower by its head number alone
UNATTENDED = [s for s in STARTS if s[2] != "user"]
DRY_START = {**WET, "conditions": "Dry"}             # so the Plower, which keeps Lawn dry, is judged on the cold alone


def _cold(cmd, args, actor, head, temp, cfg=None, override=False):
    ctx = {**DRY_START, "snapshot_age_s": 5, "head_age_s": 5, "head_type": head, "air_temp_c": temp}
    checks = control.check(cmd, args, ctx, {**control.GATE_DEFAULTS, **(cfg or {})}, actor)
    return control.verdict(checks, override=override), {c["name"]: c for c in checks}


@pytest.mark.parametrize("cmd, args, actor", STARTS)
@pytest.mark.parametrize("head", SNOW_HEADS)
def test_no_snow_start_below_the_robots_limit_even_with_an_override(cmd, args, actor, head):
    if cmd == "resume" and actor == "user":
        return
    (ok, reason), by_name = _cold(cmd, args, actor, head, -25.5, override=True)
    assert not ok and "Warm enough for snow" in reason and by_name["Warm enough for snow"]["hard"]


@pytest.mark.parametrize("cmd, args, actor", STARTS)
@pytest.mark.parametrize("head", SNOW_HEADS)
def test_at_the_limit_and_above_a_snow_start_goes(cmd, args, actor, head):
    for temp in (-25, -25.0, -10, 3):
        (ok, reason), by_name = _cold(cmd, args, actor, head, temp)
        assert ok, f"{temp} °C refused a {cmd} from {actor} with head {head}: {reason}"
        assert by_name["Warm enough for snow"]["ok"] is True


@pytest.mark.parametrize("head", SNOW_HEADS)
def test_the_owners_warmer_limit_refuses_unattended_starts_and_a_person_may_override(head):
    warmer = {"snow_min_temp_c": -10}
    for cmd, args, actor in UNATTENDED:
        (ok, reason), _ = _cold(cmd, args, actor, head, -15, warmer, override=True)
        assert not ok and "coldest start set" in reason, (cmd, actor)
    (ok, reason), by_name = _cold("start_plan", {"plan_id": 1}, "user", head, -15, warmer)
    assert not ok and "can be overridden" in reason and not by_name["Warm enough for snow"]["hard"]
    (ok, _), _ = _cold("start_plan", {"plan_id": 1}, "user", head, -15, warmer, override=True)
    assert ok


@pytest.mark.parametrize("head", SNOW_HEADS)
def test_a_setting_colder_than_the_limit_never_lowers_it(head):
    for bad in (-40, "-40", None, True):
        (ok, reason), _ = _cold("start_plan", {"plan_id": 1}, "scheduler", head, -30, {"snow_min_temp_c": bad})
        assert not ok and "robot's limit" in reason, f"setting {bad!r} lowered the floor"


@pytest.mark.parametrize("head", SNOW_HEADS)
@pytest.mark.parametrize("temp", [None, "−3", True, float("nan")])
def test_no_temperature_refuses_unattended_snow_starts_and_shows_unknown_to_a_person(head, temp):
    for cmd, args, actor in UNATTENDED:
        (ok, reason), _ = _cold(cmd, args, actor, head, temp)
        assert not ok and "Warm enough for snow" in reason, (cmd, actor, temp)
    (ok, reason), by_name = _cold("start_plan", {"plan_id": 1}, "user", head, temp)
    cold = by_name["Warm enough for snow"]
    assert ok and cold["ok"] is None and not cold["hard"]


@pytest.mark.parametrize("head", [None, 0, 2, 3, 4, 5, 6])
def test_a_fresh_report_of_another_head_or_none_has_no_cold_floor(head):
    (ok, _), by_name = _cold("start_plan", {"plan_id": 1}, "scheduler", head, -40)
    assert "Warm enough for snow" not in by_name


@pytest.mark.parametrize("head", ["1", True, 1.0, 1.5, [1]])
def test_a_head_value_that_is_not_a_head_number_keeps_the_cold_floor(head):
    assert control.cold_floor_applies(head, 5)


@pytest.mark.parametrize("actor", ["guard", "mcp", "token"])
@pytest.mark.parametrize("head", [1, 11, 3, None])
@pytest.mark.parametrize("age", [control.ONLINE_S, 3600, None, -1, True])
def test_an_unattended_resume_with_a_stale_or_unknown_head_keeps_the_cold_floor(actor, head, age):
    # Only a relaxation needs a fresh report (ADR 0009); a snow head named long ago, or no head known, keeps it.
    ctx = {**DRY_START, "snapshot_age_s": 5, "head_age_s": age, "head_type": head, "air_temp_c": -40}
    ok, reason = control.verdict(control.check("resume", {}, ctx, control.GATE_DEFAULTS, actor), override=True)
    assert not ok and "robot's limit" in reason, (actor, head, age)


def test_a_stale_snow_head_start_is_refused_by_both_checks():
    ctx = {**DRY_START, "snapshot_age_s": 5, "head_age_s": None, "head_type": 1, "air_temp_c": -40}
    names = {c["name"]: c for c in control.check("start_plan", {"plan_id": 1}, ctx, control.GATE_DEFAULTS, "user")}
    assert names["Warm enough for snow"]["ok"] is False and names["Warm enough for snow"]["hard"]


def test_the_plower_keeps_lawn_dry():
    (ok, reason), by_name = _cold("start_plan", {"plan_id": 1}, "scheduler", 11, -3)
    assert ok and by_name["Lawn dry"]["ok"] is True
    ctx = {**WET, "snapshot_age_s": 5, "head_age_s": 5, "head_type": 11}
    ok, reason = control.verdict(control.check("start_plan", {"plan_id": 1}, ctx, control.GATE_DEFAULTS,
                                               "scheduler"), override=False)
    assert not ok and "Lawn dry" in reason            # ADR 0009's relaxations stay the Snow Blower's
