"""Robot → Settings → Security, Sound and Find my Yarbo in the page (web/robotsettings.js): Security is read-only and
shows unknown as unknown, the child lock says why it is read-only off a Yarbo Mini, Sentry Mode on says what it holds;
Sound saves through the shared editor with what the page saw; Find my Yarbo plays and stops and claims no more than
that it was sent. tests/device_settings_flow.cjs runs the real page code in node against stubs; no browser."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
pytestmark = pytest.mark.node      # tests/conftest.py: skipped without node, fails in CI


@pytest.fixture(scope="module")
def flow():
    out = subprocess.run([shutil.which("node"), str(ROOT / "tests" / "device_settings_flow.cjs")],
                         capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


def test_security_shows_what_the_robot_reports_and_unknown_as_unknown(flow):
    on, unknown = flow["securityOn"], flow["securityUnknown"]
    assert (on["lock"], on["person"]) == ("unknown", "on")
    assert (unknown["sentry"], unknown["person"]) == ("unknown", "unknown")


def test_person_detection_on_says_off_stays_in_the_app(flow):
    assert "the panel only switches it on; switch it off in the Yarbo app" in flow["securityOn"]["all"]


def test_the_child_lock_says_why_off_a_mini_and_is_marked_untested(flow):
    assert "Untested on a robot" in flow["securityOn"]["lockWhy"]
    assert "only on a Yarbo Mini" not in flow["securityUnknown"]["lockWhy"]          # a Mini: it may be switched


def test_an_unproved_command_says_untested_in_its_row_and_its_confirm(flow):
    """control.UNPROVED: a row the server marks untested says so, and its confirm names it; one not marked doesn't."""
    assert "Untested on a robot" in flow["securityOn"]["all"]
    assert "Untested on a robot: Sentry Mode is built from the Yarbo app's code" in flow["saves"]["sentryOn"]["text"]
    assert "Untested on a robot" not in flow["saves"]["person"]["text"]      # person detection isn't marked here
    assert "Sentry Mode is built" in flow["saves"]["both"]["text"]


def test_sentry_on_says_what_the_panel_holds_and_what_still_works(flow):
    text = flow["securityOn"]["all"]
    assert "refuses runs" in text and "Stop, Pause and Return to dock still work" in text
    assert "refuses runs" not in flow["securityUnknown"]["all"]
    assert flow["securityOn"]["tip"] == 1


def test_sentry_both_ways_asks_with_the_danger_confirm_and_says_what_is_not_known(flow):
    on, off = flow["saves"]["sentryOn"], flow["saves"]["sentryOff"]
    assert on["title"] == "Switch Sentry Mode on?" and on["danger"] is True and "not known yet" in on["text"]
    assert on["put"] == ["PUT", "/api/robot/security", {"changes": {"sentry": True}, "expect": {"sentry": False},
                                                         "confirm": True}]
    assert off["title"] == "Switch Sentry Mode off?" and off["danger"] is True and "anyone at the robot" in off["text"]
    assert off["put"][2]["changes"] == {"sentry": False} and off["put"][2]["confirm"] is True


def test_person_detection_on_asks_with_the_plain_confirm_and_a_mix_with_the_danger_one(flow):
    person, both = flow["saves"]["person"], flow["saves"]["both"]
    assert person["title"] == "Switch person detection on?" and person["danger"] is False
    assert person["put"][2] == {"changes": {"person_detect": True}, "expect": {"person_detect": False}, "confirm": True}
    assert both["danger"] is True and both["put"][2]["confirm"] is True
    assert "Sentry Mode on" in both["text"] and "Person detection on" in both["text"]


def test_the_geo_fence_alert_switches_on_with_the_plain_confirm_and_needs_the_charger(flow):
    fence = flow["fence"]
    assert fence["asked"]["title"] == "Switch the geo-fence alert on?" and fence["asked"]["danger"] is False
    assert fence["put"] == ["PUT", "/api/robot/geo-fence", {"changes": {"enable_elec_fence": True},
                                                            "expect": {"enable_elec_fence": False},
                                                            "confirm": True}]
    assert "switch it off in the Yarbo app" in fence["after"]
    assert "Read-only now: the robot must be on its charger" in flow["fenceDocked"]


def test_no_charging_periods_are_shown_read_only_with_their_states(flow):
    ch = flow["charging"]
    assert ch["n"] == 2 and ch["save"] is True
    assert "22:00–06:00 next day" in ch["all"] and "12:00–14:00 same day" in ch["all"] and "unknown" in ch["all"]
    assert "change them in the card below" in ch["all"]
    assert "No no-charging periods" in flow["chargingNone"]
    assert "Not known yet: the robot has not answered" in flow["chargingUnread"]
    assert "nothing has been read yet" in flow["chargingUnread"] and "No no-charging" not in flow["chargingUnread"]


def test_no_charging_periods_say_unknown_not_none_when_the_robot_did_not_answer(flow):
    t = flow["chargingQuietNone"]
    assert "Not known now. At the last read the robot had none." in t and "these are from an earlier read" in t
    assert "it has reported none" not in t and "No no-charging periods" not in t


def test_a_period_whose_offset_is_not_readable_says_so(flow):
    t = flow["chargingNoOffset"]
    assert "Every day, offset unknown." in t and "null" not in t and "undefined" not in t


def test_find_my_yarbo_blocked_says_why_and_offers_nothing(flow):
    blocked = flow["findBlocked"]
    assert blocked["play"] is True and blocked["stop"] is True
    assert "Not now: map writing is switched off" in blocked["text"]


def test_find_my_yarbo_plays_and_stops_and_claims_only_a_send(flow):
    find = flow["find"]
    assert find["calls"] == [["POST", "/api/robot/find", {"play": True}], ["POST", "/api/robot/find", {"play": False}]]
    assert "Stop sent 10:42" in find["text"] and "does not say whether it played" in find["text"]
    assert find["same"] is True                                    # redrawn in place: focus is not lost


def test_sound_saves_the_changes_with_what_the_page_saw(flow):
    sound = flow["sound"]
    assert sound["put"] == ["PUT", "/api/robot/sound", {"changes": {"volume": 60, "voice_locale": "japanese"},
                                                         "expect": {"volume": 40, "voice_locale": "en_amanda"}}]
    assert sound["asked"]["items"] == ["Volume: 40% → 60%", "Voice: English (Amanda) → Japanese"]
    assert "puts the old ones back" in sound["asked"]["text"]
    assert sound["edits"] == {} and "read back" in sound["text"]


def test_the_volume_is_a_slider_on_the_servers_range_showing_its_value(flow):
    vol = flow["volume"]
    assert {k: vol[k] for k in ("tag", "min", "max", "step", "value", "label", "shown")} == {
        "tag": "slider", "min": 0, "max": 100, "step": 1, "value": 40, "label": "Volume", "shown": "40%"}
    assert vol["dragged"] == {"edits": {"volume": 55}, "same": True}    # staged while dragging, the card kept
    assert vol["help"] == ""                                              # no help of its own: never "null"


def test_a_robot_that_did_not_answer_shows_what_it_last_reported_and_when(flow):
    quiet = flow["quiet"]
    assert "The robot did not answer: last reported 300 s ago" in quiet["all"]
    assert quiet["src"] == "stale" and "Could not load" not in quiet["all"]
    assert "The robot did not answer: it has reported none of these yet" in flow["quietNone"]


def test_the_confirm_says_person_detection_is_never_put_back(flow):
    for label in ("person", "both"):
        assert "except person detection: it stays on" in flow["saves"][label]["text"], label
        assert "puts the old ones back if they don't match" in flow["saves"][label]["text"]
    assert "except person detection" not in flow["saves"]["sentryOn"]["text"]


def test_a_failed_save_says_person_detection_stayed_on(flow):
    t = flow["keptOn"]
    assert "The panel put the other old values back. Person detection stayed on" in t
    assert "The panel put the old values back." not in t


def test_find_my_yarbo_is_off_until_the_security_read_says_it_may_play(flow):
    loading, failed, read = flow["findLoading"], flow["findFailed"], flow["findRead"]
    assert loading["play"] is True and loading["stop"] is True and "Loading…" in loading["text"]
    assert failed["play"] is True and failed["stop"] is True and failed["retry"] == "function"
    assert "Could not load whether it may play: no answer from the panel." in failed["text"]
    assert read["play"] is False and "Not now" not in read["text"] and "Loading" not in read["text"]


def test_find_my_yarbo_keeps_focus_while_a_send_is_on_its_way(flow):
    """aria-disabled, not disabled: a disabled button drops keyboard focus; the busy guard stops a second send."""
    busy = flow["findBusy"]
    assert busy["disabled"] is False and busy["aria"] == "true" and busy["posts"] == 1


def test_the_section_list_says_unknown_for_charging_unless_the_robot_answered(flow):
    nav = flow["chargingNav"]
    assert nav["unanswered"] == "unknown" and nav["quietNone"] == "unknown"
    assert nav["none"] == "0 no-charging periods" and nav["two"] == "2 no-charging periods"


def test_periods_are_changed_one_at_a_time_after_a_worded_confirm(flow):
    blocked = flow["periodsBlocked"]
    assert blocked["add"] is True and blocked["del"] is True and "Not now: the robot is not on its charger" in blocked["text"]
    assert "untested on a robot" in blocked["text"] and "UTC-5:00" in blocked["text"]
    sw = flow["periodSwitch"]
    assert sw["asked"]["title"] == "Switch period 1 off?" and "charges again from 22:00 to 06:00" in sw["asked"]["text"]
    assert "Untested on a robot" in sw["asked"]["text"]
    assert sw["post"] == ["POST", "/api/robot/charging", {"op": "switch", "id": 1, "enable": False, "confirm": True,
                                                          "expect": {"start": "22:00", "end": "06:00", "enabled": True,
                                                                     "utc_offset_min": -300}}]
    add = flow["periodAdd"]
    assert "won't charge from 13:00 to 15:00, every day" in add["asked"]["text"] and "UTC-5:00" in add["asked"]["text"]
    assert add["post"][2] == {"op": "add", "start": "13:00", "end": "15:00", "enable": False, "confirm": True}
    assert "Saved and read back" in add["text"]
    assert "Not saved." in flow["periodFailed"] and "Put back as it was" in flow["periodFailed"]


def test_the_period_result_is_said_by_its_own_live_region_kept_across_redraws(flow):
    live = flow["periodLive"]
    assert live["role"] == "status" and live["kept"] is True and "Not saved." in live["text"]


def test_a_switched_off_period_changed_is_said_to_stay_off(flow):
    assert "won't charge from 11:00 to 14:00" in flow["periodChangeOff"]
    assert "once it is switched on (it stays switched off)" in flow["periodChangeOff"]


def test_a_lost_answer_or_a_server_error_is_not_called_not_saved(flow):
    for label in ("lost", "server"):
        t = flow[f"periodError_{label}"]
        assert "Not checked." in t and "may have changed" in t and "Not saved." not in t, label
    assert "Not saved." in flow["periodError_refused"] and "Nothing was sent." in flow["periodError_refused"]
