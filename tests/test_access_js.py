"""Settings → Access (web/settings.js): the Metrics switch is there with sign-in off (PANEL_AUTH=off) too, where
the API tokens are not. The page script is run in node against stubs; no browser."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent


@pytest.mark.node      # tests/conftest.py: skipped without node, fails in CI
def test_the_metrics_switch_shows_with_sign_in_off_and_on():
    out = subprocess.run([shutil.which("node"), str(ROOT / "tests" / "access_flow.cjs"), str(ROOT / "web" / "settings.js")],
                         capture_output=True, encoding="utf-8", timeout=60, check=True).stdout
    got = json.loads(out)
    assert "Metrics" in got["off"] and "Off" in got["off"]
    assert not any("token" in n.lower() for n in got["off"])         # tokens mean nothing with sign-in off
    assert "Metrics" in got["on"] and "New token" in got["on"]
    assert "Could not load the list" in got["failed"]                # a failed fetch offers Retry...
    assert "Could not load the list" not in got["empty"]             # ...an empty answer does not
    assert got["button"] == "Switch metrics off"
    assert got["saved"][0] == ["/api/settings/metrics_enabled", False]


@pytest.mark.node
def test_with_oidc_on_the_client_secret_is_a_secret_field_with_replace_and_delete():
    out = subprocess.run([shutil.which("node"), str(ROOT / "tests" / "access_flow.cjs"), str(ROOT / "web" / "settings.js")],
                         capture_output=True, encoding="utf-8", timeout=60, check=True).stdout
    got = json.loads(out)
    assert got["oidc"] == {"set": True, "key": "oidc_secret", "name": "client secret", "older": None}
    assert got["saved"][1:] == [["/api/integrations/oidc", {"client_secret": "s3cret"}],    # Replace
                                ["/api/integrations/oidc", {"client_secret": False}],       # Delete: env's, off
                                ["/api/integrations/oidc", {"client_secret": None}]]        # Delete: back to env's
