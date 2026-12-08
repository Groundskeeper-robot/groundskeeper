"""The chart helpers in web/charts.js (ADR 0034, docs/dev/ui-design.md → Charts), run on a small DOM with a stand-in
for the chart library (tests/charts_flow.cjs): what each helper hands the library and what it keeps as the panel's
own words. Synthetic values only."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
pytestmark = pytest.mark.node      # tests/conftest.py: skipped without node, fails in CI


@pytest.fixture(scope="module")
def r() -> dict:
    out = subprocess.run([shutil.which("node"), str(ROOT / "tests" / "charts_flow.cjs")],
                         capture_output=True, encoding="utf-8", timeout=60, check=True).stdout
    return json.loads(out)


def test_a_library_that_does_not_load_is_an_error_line_with_try_again(r):
    assert r["failed"]["script"] == "/vendor/apexcharts.min.js"          # vendored, never a CDN
    assert r["failed"]["text"].startswith("Could not draw this chart: the chart library is missing")
    assert r["failed"]["role"] is None                                    # no picture: the line is read as it is
    assert r["retried"] == {"made": 1, "text": ""}                        # Try again draws it


def test_too_few_points_say_so_in_the_panels_words(r):
    assert r["collecting"] == "Satellitescollecting…"


def test_a_chart_keeps_its_header_and_hands_the_plot_to_the_library(r):
    c = r["chart"]
    assert c["header"] == "Satellites Reset zoom24" and c["resetHidden"]
    assert c["label"] == "Satellites: 20 to 25" and c["role"] == "img"
    assert c["animations"] is False and c["toolbar"] is False             # nothing moves (ui-design → Accessibility)
    assert c["group"] == "p-health" and c["sameGroup"]                   # one page's charts are linked
    assert c["zoom"] is True and c["type"] == "area"
    assert c["bands"] == [[1000000, 1120000, "m"]]                       # a stretch of work shaded behind
    assert c["axis"] == "h:mm TT"                                         # times within a day, en-US (pinned)
    assert c["data"][0] == [1000000, 20]                                  # seconds become milliseconds


def test_names_reach_the_library_without_markup(r):
    assert r["chart"]["names"] == ["leftb", "right"]
    assert r["word"] == "aimg src=x onerror=1b"
    assert r["chart"]["legend"] == "left<b>right"                         # the panel's legend is text, as typed


def test_a_zoom_shows_reset_and_reset_undoes_it_on_every_linked_chart(r):
    assert r["zoom"] == {"shown": True, "reticked": True, "reset": [True, True, True]}


def test_units_follow_the_formats_rule(r):
    assert r["units"] == ["5%", "5.0 V"]


def test_a_redraw_destroys_the_charts_it_replaced(r):
    assert r["sweep"] == {"destroyed": True, "live": 1}


def test_a_trend_reads_a_past_value_in_the_stat_itself(r):
    t = r["trend"]
    assert t["now"] == ["HaLow signal", "-61 dBm"] and t["sparkline"]
    assert t["hover"] == ["at 20", "-58 dBm"] and t["left"] == t["now"]
    assert t["none"] and t["single"] == "CPU50 °C"


def test_a_donut_and_a_ring_carry_their_numbers_beside_them(r):
    assert r["donut"] == {"rows": "Share of samples by fix typeRTK fixed92%RTK float8%",
                          "label": "RTK fixed 92%, RTK float 8%", "centre": "92%"}
    assert r["ring"]["series"] == [100, 98]                               # drawn within 0..100
    assert r["empty"] == [None, None]


def test_a_timeline_draws_the_kinds_that_occur_with_their_time(r):
    t = r["timeline"]
    assert t["names"] == ["Mowing", "On the charger"]                     # Idle never occurred: no block, no key
    assert t["blocks"] == [[[600000, 4200000]], [[0, 600000], [4300000, 7200000]]]
    assert t["range"] == [0, 7200000]
    assert t["key"] == "Mowing62 minOn the charger58 min"                 # the server's totals
    assert t["summed"] == "Mowing60 minOn the charger58 min"              # summed from the spans without them
    assert t["label"].startswith("What was going on: Mowing 62 min") and t["nothing"] is None


def test_telemetry_breaks_at_a_gap_however_few_samples_and_a_value_per_run_is_joined(r):
    # Five samples with an hour between two of them: broken there, a smooth line, no dots.
    assert r["lines"]["telemetry"] == {"markers": 0, "curve": "monotoneCubic", "breaks": 1}
    per_run = r["lines"]["perRun"]
    assert per_run["markers"] == 3 and per_run["curve"] == "straight"    # a dot per run, straight between
    assert None not in [p[1] for p in per_run["data"]]                    # days without a run are no gap


def test_times_follow_the_locale_not_the_machine(r):
    assert r["formats"]["us"] == ["h:mm TT"]
    assert r["formats"]["gb"] == ["HH:mm", "d MMM"]                       # 24 hours, the day before the month


def test_a_stretch_with_no_samples_is_left_open(r):
    assert r["gaps"][3] == [20001, None] and len(r["gaps"]) == 6
    assert r["joined"] == [[0, 1], [10000, 2], [500000, 4]]               # a value per run is joined up


def test_a_kind_too_short_to_draw_keeps_its_time_in_the_key(r):
    assert r["timeline"]["keptByTotal"] == "Mowing60 minOn the charger58 minPaused10 min"


def test_a_chart_the_library_cannot_draw_is_an_error_line(r):
    assert r["drawFailed"] == {"text": "Could not draw this chart: bad options.Try again", "live": 0}
