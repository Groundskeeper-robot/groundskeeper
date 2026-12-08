"""Robot → Settings → Leaf blower, Trimmer and the snow section's identity replay (web/robotsettings.js, ADR 0025), run
in Node by tests/head_prefs_flow.cjs: each head's card only with its head on, every row and save marked untested,
every save asking with the danger style, and the replay's verdict in its card."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture(scope="module")
def flow():
    out = subprocess.run([shutil.which("node"), str(ROOT / "tests" / "head_prefs_flow.cjs")], capture_output=True,
                         encoding="utf-8", timeout=60, check=True).stdout
    return json.loads(out)


@pytest.mark.node                  # tests/conftest.py: skipped without node, fails in CI
def test_each_heads_card_shows_only_with_its_head_on(flow):
    assert flow["blower"]["on"]["card"] and not flow["blower"]["off"]["card"]
    assert "Shows while the leaf blower is the head on the robot." in flow["blower"]["off"]["text"]
    assert flow["blower"]["off"]["status"] == ["m", "Leaf blower not on the robot"]
    t = flow["trimmer"]
    assert t["pro"]["card"] and t["cover"]["card"] and t["mower"]["card"]
    assert not t["trimmerHead"]["card"] and not t["none"]["card"]          # the Trimmer head type gets no rows
    assert t["trimmerHead"]["status"] == ["m", "No trimmer head on the robot"]


@pytest.mark.node
def test_every_row_says_it_is_untested_and_keeps_not_set(flow):
    row = flow["row"]
    assert row["untested"] is True and "Untested on a robot" in row["help"]
    assert row["unlisted"] == "not set" and row["kind"] == "choice"


@pytest.mark.node
def test_every_heads_save_asks_with_the_danger_style_saying_what_it_does(flow):
    assert flow["ask"]["danger"] and flow["ask"]["confirm"] and "spinning" in flow["ask"]["text"]
    assert "line" in flow["ask"]["text"]
    assert flow["blowerAsk"]["danger"] and "obstacles" in flow["blowerAsk"]["text"]


@pytest.mark.node
def test_the_replay_card_waits_for_the_snow_read_and_its_gate(flow):
    assert flow["snow"] and flow["snowHasReplay"]
    assert flow["beforeRead"] is True
    assert flow["blocked"]["disabled"] and "Not now: the robot must be on its charger." in flow["blocked"]["text"]
    assert "Untested on a robot" in flow["blocked"]["text"]
    assert flow["open"] is False


@pytest.mark.node
def test_the_replay_asks_with_the_danger_style_and_says_what_the_read_back_showed(flow):
    asked = flow["matched"]["asked"]
    assert asked["danger"] and "exactly as read" in asked["text"] and "Untested on a robot" in asked["text"]
    assert flow["matched"]["posted"] == ["/api/snow-preferences/replay", {"confirm": True}]
    assert "the read-back matched and the robot confirmed the save" in flow["matched"]["text"]
    assert "Not proved." in flow["differed"] and "put the settings back as read" in flow["differed"]
    assert "Not proved yet." in flow["unconfirmed"] and "did not confirm" in flow["unconfirmed"]
    assert flow["unconfirmed"].count("read-back matched") == 1
    assert flow["cancelled"]


def test_the_unlisted_words_are_the_shared_editors():
    app = (ROOT / "web" / "app.js").read_text(encoding="utf-8")
    assert 'if (row.kind === "choice" && row.unlisted) return row.unlisted;' in app
