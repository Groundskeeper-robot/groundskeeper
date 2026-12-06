"""Areas connected (#229): before a start the panel asks the robot check_map_connectivity for the plan's areas, with
made-up replies. A person may start with areas the robot calls disconnected (as the app lets them); nobody else may,
an invalid area refuses every start, and an answer that can't be trusted counts as unknown, never as connected."""
import asyncio
import time

import pytest

from app import commands, control, why
from app.recorder import CONNECTIVITY_STALE_S, connectivity_answer
from tests.test_phase2 import _ops, good_ctx, make_controller, run
from tests.test_poses import _recorder

SN = "YB0000DEMO0001"
ASK = f"snowbot/{SN}/app/check_map_connectivity"
NAMES = {11: "Back lawn", 12: "Side strip", 13: ""}
CONNECTED = {"disconnected": [], "invalid": []}
DISCONNECTED = {"disconnected": [12], "invalid": []}
INVALID = {"disconnected": [], "invalid": [13]}
UNKNOWN = {"unknown": "no answer in 15 s"}
ACTORS = ["user", "scheduler", "mcp", "token"]


def reply(data, state=0):
    return {"topic": "check_map_connectivity", "state": state, "msg": "", "data": data}


def area_check(conn, actor="user", **over):
    ctx = good_ctx(connectivity=conn, area_names=NAMES, **over)
    checks = control.check("start_plan", {"plan_id": 1}, ctx, dict(control.GATE_DEFAULTS), actor)
    return next(c for c in checks if c["name"] == "Areas connected")


def test_it_is_a_compute_only_read():
    assert "check_map_connectivity" in commands.READ_ONLY_COMMANDS and "check_map_connectivity" in commands.COMPUTE_ONLY
    commands.check_read_only("check_map_connectivity")
    with pytest.raises(commands.ReadOnlyViolation):
        commands.check_command("check_map_connectivity")          # a read, never a command


# -- reading the answer ----------------------------------------------------------------------------------------------
def test_an_answer_lists_the_disconnected_and_invalid_areas():
    assert connectivity_answer(reply({"disconnected": [], "invalid": []}), (11, 12, 13)) == CONNECTED
    assert connectivity_answer(reply({"disconnected": [13, 12], "invalid": [11]}), (11, 12, 13)) == \
        {"disconnected": [12, 13], "invalid": [11]}
    assert connectivity_answer(reply('{"disconnected": [12], "invalid": []}'), (11, 12)) == DISCONNECTED


@pytest.mark.parametrize("bad", [
    reply(None, state=-1),                                   # a refusal
    reply({"disconnected": []}, state=-5),
    reply({"disconnected": []}),                             # a list missing
    reply({"disconnected": [12], "invalid": None}),
    reply({"disconnected": ["12"], "invalid": []}),          # not whole numbers
    reply({"disconnected": [True], "invalid": []}),
    reply({"disconnected": 12, "invalid": []}),
    reply("not json"),
    reply([12]),
    None,
    {"state": 0},
])
def test_anything_else_is_unknown(bad):
    assert "unknown" in connectivity_answer(bad, (11, 12))


def test_an_answer_about_areas_not_asked_is_another_requests():
    got = connectivity_answer(reply({"disconnected": [99], "invalid": []}), (11, 12))
    assert "not asked about" in got["unknown"]


# -- the recorder's read ---------------------------------------------------------------------------------------------
def _reading(tmp_path, answers, during=None):
    """A recorder whose request() hands out `answers` in turn ("timeout" raises); `during(r)` runs while one waits."""
    r = _recorder(tmp_path)
    r.sn = SN
    sent = []

    async def request(cmd, timeout=15, payload=None, replies=()):
        sent.append((cmd, payload, timeout))
        if during:
            during(r)
        a = answers.pop(0)
        if a == "timeout":
            raise asyncio.TimeoutError
        if isinstance(a, Exception):
            raise a
        return a
    r.request = request
    return r, sent


def test_one_request_with_the_plans_ids_and_the_apps_timeout(tmp_path):
    r, sent = _reading(tmp_path, [reply({"disconnected": [12], "invalid": []})])
    assert run(r.check_connectivity([11, 12])) == DISCONNECTED
    assert sent == [("check_map_connectivity", {"ids": [11, 12]}, 15)]


def test_a_timeout_is_unknown_and_so_is_the_next_answer_while_the_late_one_may_come(tmp_path, monkeypatch):
    r, sent = _reading(tmp_path, ["timeout", reply({"disconnected": [], "invalid": []})])
    assert "no answer" in run(r.check_connectivity([11, 12]))["unknown"]
    got = run(r.check_connectivity([11]))                       # the first one's answer could still arrive now
    assert "unanswered" in got["unknown"] and len(sent) == 1    # not even asked
    later = time.time() + CONNECTIVITY_STALE_S + 1
    monkeypatch.setattr(time, "time", lambda: later)
    assert run(r.check_connectivity([11])) == {"disconnected": [], "invalid": []}


def test_a_route_that_is_down_is_unknown(tmp_path):
    r, _ = _reading(tmp_path, [ConnectionError("the robot is not set up")])
    assert "could not ask" in run(r.check_connectivity([11]))["unknown"]


def test_a_plan_with_no_areas_is_not_asked(tmp_path):
    r, sent = _reading(tmp_path, [])
    for ids in ([], None, ["11"]):
        assert "unknown" in run(r.check_connectivity(ids))
    assert sent == []


def test_the_apps_own_check_of_other_areas_makes_the_answer_unknown(tmp_path):
    def app_asks(r):
        r._handle(ASK, {"ids": [21, 22]}, time.time())          # the Yarbo app, about another plan
    r, _ = _reading(tmp_path, [reply({"disconnected": [], "invalid": []})], during=app_asks)
    assert "Yarbo app" in run(r.check_connectivity([11, 12]))["unknown"]


def test_our_own_echo_and_the_apps_check_of_the_same_areas_do_not(tmp_path):
    def echoes(r):
        r._handle(ASK, {"ids": [12, 11]}, time.time())          # our own ask, echoed (or the app's, same areas)
    r, _ = _reading(tmp_path, [reply({"disconnected": [], "invalid": []})] * 2, during=echoes)
    assert run(r.check_connectivity([11, 12])) == CONNECTED
    # The echo of that check is not someone else's when the next one asks about other areas.
    (tmp_path / "b").mkdir()
    r2, _ = _reading(tmp_path / "b", [reply({"disconnected": [], "invalid": []})])
    r2._connectivity_sent.append((time.time(), (11, 12)))
    r2._handle(ASK, {"ids": [11, 12]}, time.time())
    assert run(r2.check_connectivity([13])) == {"disconnected": [], "invalid": []}


def test_checks_are_serialised(tmp_path):
    inflight, most = 0, 0
    r = _recorder(tmp_path)

    async def request(cmd, timeout=15, payload=None, replies=()):
        nonlocal inflight, most
        inflight += 1
        most = max(most, inflight)
        await asyncio.sleep(0.01)
        inflight -= 1
        return reply({"disconnected": [], "invalid": []})
    r.request = request

    async def both():
        return await asyncio.gather(r.check_connectivity([11]), r.check_connectivity([12]))
    assert run(both()) == [CONNECTED, CONNECTED] and most == 1


# -- the start check, per actor --------------------------------------------------------------------------------------
@pytest.mark.parametrize("actor", ACTORS)
def test_all_connected_passes_for_everyone(actor):
    c = area_check(CONNECTED, actor)
    assert c["ok"] is True and "every area" in c["detail"]


def test_disconnected_areas_are_named_and_soft_for_a_person():
    c = area_check({"disconnected": [12, 13], "invalid": []})
    assert c["ok"] is False and c["hard"] is False
    assert c["detail"] == "not connected: Side strip (12), area 13"
    r = why.from_check(c)
    assert r["code"] == "connectivity" and r["severity"] == "warn" and "Side strip" in r["detail"]


@pytest.mark.parametrize("actor", ["scheduler", "mcp", "token"])
def test_disconnected_areas_are_hard_for_everyone_else(actor):
    c = area_check(DISCONNECTED, actor)
    assert c["ok"] is False and c["hard"] is True


@pytest.mark.parametrize("actor", ACTORS)
def test_an_invalid_area_is_hard_for_everyone(actor):
    c = area_check({"disconnected": [12], "invalid": [13]}, actor)
    assert c["ok"] is False and c["hard"] is True
    assert "not valid on the robot's map: area 13" in c["detail"] and "Side strip (12)" in c["detail"]


@pytest.mark.parametrize("conn", [UNKNOWN, None, {}, {"disconnected": [], "invalid": None}, "connected", []])
def test_unknown_is_listed_for_a_person_and_blocks_everyone_else(conn):
    c = area_check(conn, "user")
    assert c["ok"] is None and c["hard"] is False and c["detail"].startswith("unknown")
    assert why.from_check(c)["title"] == "Cannot tell: areas connected"
    for actor in ("scheduler", "mcp", "token"):
        c = area_check(conn, actor)
        assert c["ok"] is None and c["hard"] is True


@pytest.mark.parametrize("head", [1, 3])        # the snow blower relaxes nothing here
@pytest.mark.parametrize("actor", ACTORS)
def test_the_head_changes_nothing(head, actor):
    for conn in (DISCONNECTED, INVALID, UNKNOWN):
        assert area_check(conn, actor, head_type=head) == area_check(conn, actor)


def _send(tmp_path, conn, actor, override=False):
    _, cloud, c = make_controller(tmp_path, ctx=good_ctx(connectivity=conn, area_names=NAMES), enabled=True)
    return run(c.send("start_plan", {"plan_id": 1}, actor=actor, override=override)), cloud


@pytest.mark.parametrize("actor", ACTORS)
def test_a_connected_plan_starts(tmp_path, actor):
    r, cloud = _send(tmp_path, CONNECTED, actor)
    assert r["sent"] and cloud.sent == [("start_plan", {"id": 1})]


def test_a_person_can_start_with_disconnected_areas_only_by_overriding(tmp_path):
    r, cloud = _send(tmp_path, DISCONNECTED, "user")
    assert not r["sent"] and "Areas connected: not connected: Side strip (12)" in r["refused"] and cloud.sent == []
    assert [x["code"] for x in r["why"]] == ["connectivity"]
    r, cloud = _send(tmp_path, DISCONNECTED, "user", override=True)
    assert r["sent"]


@pytest.mark.parametrize("actor", ["scheduler", "mcp", "token"])
@pytest.mark.parametrize("conn", [DISCONNECTED, INVALID, UNKNOWN, None])
def test_nobody_else_starts_without_a_clear_answer(tmp_path, actor, conn):
    r, cloud = _send(tmp_path, conn, actor, override=True)
    assert not r["sent"] and "Areas connected" in r["refused"] and cloud.sent == []


def test_nobody_overrides_an_invalid_area(tmp_path):
    r, cloud = _send(tmp_path, INVALID, "user", override=True)
    assert not r["sent"] and cloud.sent == []


def test_a_person_starts_when_the_answer_is_unknown(tmp_path):
    r, _ = _send(tmp_path, UNKNOWN, "user")
    assert r["sent"]                                             # listed, as the start checks were before #229


def test_the_preview_lists_it(tmp_path):
    _, _, c = make_controller(tmp_path, ctx=good_ctx(connectivity=DISCONNECTED, area_names=NAMES), enabled=True)
    p = run(c.preview("start_plan", {"plan_id": 1}))
    assert not p["would_send"] and any(x["name"] == "Areas connected" and x["ok"] is False for x in p["checks"])
    assert [x["code"] for x in p["why"]] == ["connectivity"]


# -- asked by the panel's context ------------------------------------------------------------------------------------
def _idle_ops(tmp_path, monkeypatch, answers):
    o = _ops(tmp_path, monkeypatch)
    r = o.rec
    r.plans = [{"id": 1, "name": "Mow All", "areaIds": [11, 12]}, {"id": 2, "name": "Snow", "areaIds": [21]}]
    r.map_raw = {"areas": [{"id": 11, "name": "Back lawn"}, {"id": 12, "name": "Side strip"}],
                 "sidewalks": [{"id": 21, "name": "Front walk", "head_type": 1}]}
    r.snapshot_at = time.time()
    r.plan_active = lambda ts=None: False
    asked = []

    async def check(ids):
        asked.append(list(ids))
        return answers.pop(0)
    r.check_connectivity = check
    return o, asked


def test_the_context_asks_for_the_plans_areas_and_names_them(tmp_path, monkeypatch):
    o, asked = _idle_ops(tmp_path, monkeypatch, [dict(DISCONNECTED)])
    ctx = run(o.context({"plan_id": 1}))
    assert asked == [[11, 12]] and ctx["connectivity"] == DISCONNECTED
    assert ctx["area_names"] == {11: "Back lawn", 12: "Side strip", 21: "Front walk"}


def test_a_preview_reuses_a_recent_answer_and_a_start_always_asks(tmp_path, monkeypatch):
    o, asked = _idle_ops(tmp_path, monkeypatch, [dict(CONNECTED), dict(DISCONNECTED), dict(CONNECTED)])
    run(o.context({"plan_id": 1}))
    assert run(o.context({"plan_id": 1}))["connectivity"] == CONNECTED and len(asked) == 1
    token = control.FRESH_LABELS.set(True)                      # what Controller.send sets for a start
    try:
        assert run(o.context({"plan_id": 1}))["connectivity"] == DISCONNECTED and len(asked) == 2
    finally:
        control.FRESH_LABELS.reset(token)
    o.rec.map_fetched = time.time() + 1                          # the map was read again: asked again
    run(o.context({"plan_id": 1}))
    assert len(asked) == 3


def test_an_unknown_answer_is_not_reused(tmp_path, monkeypatch):
    o, asked = _idle_ops(tmp_path, monkeypatch, [dict(UNKNOWN), dict(CONNECTED)])
    assert "unknown" in run(o.context({"plan_id": 1}))["connectivity"]
    assert run(o.context({"plan_id": 1}))["connectivity"] == CONNECTED and len(asked) == 2


def test_an_invalid_area_reads_the_map_again(tmp_path, monkeypatch):
    o, _ = _idle_ops(tmp_path, monkeypatch, [{"disconnected": [], "invalid": [12]}])
    assert not o.rec._map_wake.is_set()
    run(o.context({"plan_id": 1}))
    assert o.rec._map_wake.is_set()


@pytest.mark.parametrize("state", ["offline", "running", "writing", "no plan"])
def test_it_is_not_asked_when_a_start_is_refused_anyway(tmp_path, monkeypatch, state):
    o, asked = _idle_ops(tmp_path, monkeypatch, [dict(CONNECTED)])
    args = {"plan_id": 1}
    if state == "offline":
        o.rec.snapshot_at = time.time() - control.ONLINE_S - 1
    elif state == "running":
        o.rec.plan_active = lambda ts=None: True
    elif state == "no plan":
        args = {"plan_id": 9}

    async def ctx():
        if state == "writing":
            async with o.map_writer.lock:
                return await o.context(args)
        return await o.context(args)
    assert "unknown" in run(ctx())["connectivity"] and asked == []


def test_the_scheduler_raises_a_confirmation_on_unknown_but_never_auto_starts(tmp_path, monkeypatch):
    o, _ = _idle_ops(tmp_path, monkeypatch, [dict(UNKNOWN), dict(UNKNOWN), dict(DISCONNECTED)])
    _, checks, _ = run(o._evaluate_window({"plan_id": 1}))           # asks first: a person confirms (and is asked)
    c = next(c for c in checks if c["name"] == "Areas connected")
    assert c["ok"] is None and c["hard"] is False
    _, checks, _ = run(o._evaluate_window({"plan_id": 1, "auto_start": True}))
    c = next(c for c in checks if c["name"] == "Areas connected")
    assert c["ok"] is None and c["hard"] is True
    _, checks, _ = run(o._evaluate_window({"plan_id": 1}))           # disconnected: never softened
    c = next(c for c in checks if c["name"] == "Areas connected")
    assert c["ok"] is False and c["hard"] is True
