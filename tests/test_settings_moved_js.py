"""Settings' old section addresses (web/settings.js SECTION_MOVED): #settings/robot, the Yarbo sign-in before it was
renamed, opens Yarbo account and the address is rewritten; #settings/account opens directly. The page script is run in
node against stubs; no browser."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent


@pytest.mark.node      # tests/conftest.py: skipped without node, fails in CI
def test_the_old_robot_address_opens_yarbo_account():
    out = subprocess.run([shutil.which("node"), str(ROOT / "tests" / "settings_moved_flow.cjs")],
                         capture_output=True, encoding="utf-8", timeout=60, check=True).stdout
    got = json.loads(out)
    assert got["robot"]["replaced"] == ["#settings/account"]          # the old hash is rewritten, not pushed
    assert got["robot"]["drawn"] and all(d == ["account", True] for d in got["robot"]["drawn"])
    assert got["account"]["replaced"] == []                           # the new address needs no rewrite
    assert got["account"]["drawn"] and all(d == ["account", True] for d in got["account"]["drawn"])
