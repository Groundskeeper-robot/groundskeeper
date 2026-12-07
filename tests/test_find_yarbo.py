"""Find my Yarbo (ADR 0024; docs/dev/protocol.md → Device settings): song_cmd {"song_name": "find yarbo"} plays the
robot's locating sound and {"song_name": "null"} stops it, nothing else. A person at the panel only, behind the
map-writing switch and the route (not Control, not the charger), through the controller and its log. All synthetic:
nothing reaches a robot."""
import asyncio
import time
from types import SimpleNamespace

import pytest

from app import control, main, mcp_server
from tests.test_mcp import call
from tests.test_phase2 import FakeCloud, _ops, good_ctx, make_controller, run

PLAY, STOP = {"song_name": "find yarbo"}, {"song_name": "null"}


def device_controller(tmp_path, ctx=None, gate=None):
    store, cloud, c = make_controller(tmp_path, ctx=ctx)          # Control is off: it is not this class's switch
    c.device_gate = lambda: gate
    return store, cloud, c


@pytest.mark.parametrize("args", [PLAY, STOP])
def test_a_person_plays_and_stops_the_sound_as_the_app_does(tmp_path, args):
    store, cloud, c = device_controller(tmp_path)
    r = run(c.send("song_cmd", args, wait=False))
    assert r["sent"] and cloud.sent == [("song_cmd", args)]
    assert store.control_log()[0]["cmd"] == "song_cmd" and store.control_log()[0]["sent"] == 1


@pytest.mark.parametrize("name", [None, "", "Find Yarbo", "find yarbo ", "beep", "NULL", 0, True, ["find yarbo"]])
def test_no_other_song_is_sent(tmp_path, name):
    store, cloud, c = device_controller(tmp_path)
    r = run(c.send("song_cmd", {"song_name": name}, wait=False))
    assert not r["sent"] and cloud.sent == []


def test_extra_keys_never_reach_the_robot(tmp_path):
    store, cloud, c = device_controller(tmp_path)
    assert run(c.send("song_cmd", {**PLAY, "volume": 1, "state": 1}, wait=False))["sent"]
    assert cloud.sent == [("song_cmd", PLAY)]


@pytest.mark.parametrize("actor", ["scheduler", "guard", "mcp", "token", ""])
def test_only_a_person_plays_it(tmp_path, actor):
    store, cloud, c = device_controller(tmp_path)
    r = run(c.send("song_cmd", PLAY, actor=actor, wait=False))
    assert not r["sent"] and "People only" in r["refused"] and cloud.sent == []


def test_it_waits_for_the_map_writing_switch_not_control(tmp_path):
    store, cloud, c = make_controller(tmp_path, enabled=True)        # Control on, the device gate not wired
    r = run(c.send("song_cmd", PLAY, wait=False))
    assert not r["sent"] and "not wired" in r["refused"] and cloud.sent == []
    c.device_gate = lambda: "map writing is switched off (Settings → Safety)"
    r = run(c.send("song_cmd", PLAY, wait=False))
    assert not r["sent"] and r["refused"].startswith("map writing is switched off") and cloud.sent == []
    assert not any(x["code"] == "control_off" for x in r["why"])     # Control is not what holds it


def test_the_robot_may_be_anywhere_running_or_in_sentry(tmp_path):
    ctx = good_ctx(running=True, on_charger=False, battery=5, sentry=True, error_code=-12, writing=True)
    store, cloud, c = device_controller(tmp_path, ctx=ctx)
    assert run(c.send("song_cmd", PLAY, wait=False))["sent"]


@pytest.mark.parametrize("over", [{"restarting": True}, {"snapshot_age_s": None}, {"route_state": "no route"}])
def test_not_while_restarting_offline_or_out_of_reach(tmp_path, over):
    store, cloud, c = device_controller(tmp_path, ctx=good_ctx(**over))
    assert not run(c.send("song_cmd", PLAY, wait=False))["sent"] and cloud.sent == []


def test_it_is_not_a_person_taking_over_a_run(tmp_path):
    store, cloud, c = device_controller(tmp_path, ctx=good_ctx(running=True))
    assert run(c.send("song_cmd", PLAY, wait=False))["sent"]
    assert c.last_human_cmd_at == 0.0


def test_an_assistant_has_no_way_to_ask_for_it(tmp_path):
    store, cloud, c = device_controller(tmp_path)
    store.set_setting(mcp_server.SWITCH, True)

    async def api(method, path, json=None, params=None, raw=False):
        return {"ok": True}

    state = SimpleNamespace(rec=SimpleNamespace(store=store), ops=SimpleNamespace(controller=c))
    e = SimpleNamespace(server=mcp_server.PanelMCP(api=api, state=lambda: state), store=store)
    from mcp.server.mcpserver.exceptions import ToolError
    with pytest.raises(ToolError, match="not a command"):
        call(e, "robot_command", command="song_cmd", confirm=True)
    assert "song_cmd" not in mcp_server.COMMANDS and cloud.sent == []


def test_the_buzzer_is_never_in_any_list_of_what_may_be_sent():
    from app import mapwrite
    from app.commands import READ_ONLY_COMMANDS
    for cmds in (control.CATALOGUE, READ_ONLY_COMMANDS, mapwrite.WRITE_COMMANDS):
        assert "cmd_buzzer" not in cmds


# -- the route, with the real Ops wiring ------------------------------------------------------------------------------
def _request(tmp_path, monkeypatch, map_writing=True):
    o = _ops(tmp_path, monkeypatch)
    o.link.cloud = FakeCloud()                                       # a connected cloud that records what it is sent
    o.rec._ingest({"StateMSG": {"charging_status": 0}}, time.time(), full=True)     # fresh data, off its charger
    o.store.set_setting("map_write_enabled", map_writing)
    req = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(rec=o.rec, ops=o)), state=SimpleNamespace())
    return req, o


def find(req, body):
    async def go():
        req.app.state.rec.loop = asyncio.get_running_loop()          # the controller registers for a reply on it
        return await main.robot_find(req, body)
    return asyncio.run(go())


def test_the_route_plays_and_stops_through_the_map_writing_gate(tmp_path, monkeypatch):
    req, o = _request(tmp_path, monkeypatch)
    assert find(req, {"play": True})["sent"]
    assert find(req, {"play": False})["play"] is False
    assert o.link.cloud.sent == [("song_cmd", PLAY), ("song_cmd", STOP)]
    o.store.set_setting("map_write_enabled", False)
    with pytest.raises(main.HTTPException) as e:
        find(req, {"play": True})
    assert e.value.status_code == 409 and "map writing is switched off" in e.value.detail
    assert len(o.link.cloud.sent) == 2


@pytest.mark.parametrize("body", [{}, {"play": 1}, {"play": "true"}, {"song_name": "find yarbo"}])
def test_the_route_takes_only_play_true_or_false(tmp_path, monkeypatch, body):
    req, o = _request(tmp_path, monkeypatch)
    with pytest.raises(main.HTTPException) as e:
        find(req, body)
    assert e.value.status_code == 400 and o.link.cloud.sent == []


def test_an_api_token_is_refused_at_the_route_and_the_checks(tmp_path, monkeypatch):
    from app import auth
    assert ("POST", "/api/robot/find") not in auth.TOKEN_WRITES
    req, o = _request(tmp_path, monkeypatch)
    req.state.who = "token"
    with pytest.raises(main.HTTPException) as e:
        find(req, {"play": True})
    assert "People only" in e.value.detail and o.link.cloud.sent == []
