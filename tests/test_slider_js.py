"""The slider helper (web/app.js), used by the robot settings editor's "slider" rows (Sound's volume): a native range
input, so the keyboard moves it, with its value shown and read out as it moves. The real helper runs on a small DOM
(tests/slider_flow.cjs)."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
pytestmark = pytest.mark.node      # tests/conftest.py: skipped without node, fails in CI


@pytest.fixture(scope="module")
def r() -> dict:
    out = subprocess.run([shutil.which("node"), str(ROOT / "tests" / "slider_flow.cjs")],
                         capture_output=True, encoding="utf-8", timeout=60, check=True).stdout
    return json.loads(out)


def test_it_is_a_native_range_on_the_rows_scale_with_a_name(r):
    assert r["input"] == {"tag": "INPUT", "type": "range", "min": "0", "max": "100", "step": "1", "value": "40",
                          "data-key": "sound:volume", "aria-label": "Volume", "aria-valuetext": "40%"}


def test_its_value_shows_beside_it_and_is_read_out_once(r):
    assert r["output"] == {"tag": "OUTPUT", "text": "40%", "hidden": "true"}     # the input says it; the output shows it


def test_moving_it_updates_what_shows_and_what_is_read_and_runs_the_callers_handler(r):
    assert r["moved"] == {"text": "41%", "valuetext": "41%", "seen": ["41"]}
