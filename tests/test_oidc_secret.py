"""The OIDC client secret as a Settings entry (#313): OIDC_CLIENT_SECRET seeds it, one saved in Settings wins and is
used from the next sign-in on without a restart, Delete hands it back to the environment's or switches that off, the
API never returns it, and only a signed-in person can change it. The provider is the fake from tests/test_oidc.py."""
import base64
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app import config, main, oidc
from app.runtime import Runtime
from app.store import Store
from tests.test_oidc import CLIENT, PANEL, SECRET, panel, sign_in, signed_in  # noqa: F401  (panel is a fixture)

ROTATED = "rotated-secret"


@pytest.fixture
def setup(panel, monkeypatch):  # noqa: F811
    old = getattr(main.app.state, "cfg", None)

    def make(**env):
        p = panel(**env)
        main.app.state.cfg = Runtime(config.load(), p.store)
        main.app.state.ops = SimpleNamespace()
        return p
    yield make
    main.app.state.cfg = old


def sent_secret(p) -> str | None:
    """The secret the last token request carried (client_secret_basic), or None for a public client."""
    header = p.idp.token_requests[-1]["auth"]
    return base64.b64decode(header[6:]).decode().partition(":")[2] if header else None


def put(p, value, client=None):
    return (client or p.c).put("/api/integrations/oidc", json={"client_secret": value})


def test_a_secret_saved_in_settings_is_used_from_the_next_sign_in_without_a_restart(setup):
    p = setup()
    assert sign_in(p).headers["location"] == "/" and sent_secret(p) == SECRET          # the environment's
    r = put(p, ROTATED)
    assert r.status_code == 200 and r.json()["changed"] == ["client_secret"]
    assert r.json()["fields"]["client_secret"] == {"source": "setting", "env_name": "OIDC_CLIENT_SECRET",
                                                   "set": True, "env_set": True}
    p.idp.secret = ROTATED                                                             # rotated at the provider
    p.c.post("/api/auth/logout")
    assert sign_in(p).headers["location"] == "/" and signed_in(p) and sent_secret(p) == ROTATED


def test_the_api_never_returns_the_secret(setup):
    p = setup()
    sign_in(p)
    r = put(p, ROTATED)
    assert ROTATED not in r.text and SECRET not in r.text
    shown = main.app.state.cfg.describe()                       # what GET /api/settings returns as "integrations"
    assert shown["oidc"]["client_secret"]["set"] is True
    assert ROTATED not in str(shown) and SECRET not in str(shown)
    assert not any(ROTATED in str(e) for e in p.store.events())                        # names only in the log


def test_delete_hands_back_to_the_environment_and_false_switches_it_off(setup):
    p = setup()
    sign_in(p)
    put(p, ROTATED)
    r = put(p, None)
    assert r.json()["fields"]["client_secret"]["source"] == "env"
    assert main.app.state.oidc.settings.client_secret == SECRET
    r = put(p, False)                                                                  # the environment's, off
    assert r.json()["fields"]["client_secret"] == {"source": "setting", "env_name": "OIDC_CLIENT_SECRET",
                                                   "set": False, "env_set": True}
    assert main.app.state.oidc.settings.client_secret == ""                            # a public client: PKCE only


def test_an_empty_secret_is_refused_and_nothing_changes(setup):
    p = setup()
    sign_in(p)
    assert put(p, "   ").status_code == 400
    assert main.app.state.oidc.settings.client_secret == SECRET


def test_only_a_signed_in_person_can_change_it(setup):
    p = setup()
    assert put(p, ROTATED).status_code == 401                                          # not signed in
    sign_in(p)
    token = p.c.post("/api/auth/tokens", json={"name": "script"}).json()["token"]
    bot = TestClient(main.app, base_url=PANEL, headers={"Authorization": f"Bearer {token}"})
    assert put(p, ROTATED, bot).status_code == 403                                     # an API token is not a person
    assert main.app.state.oidc.settings.client_secret == SECRET


def test_a_secret_saved_before_a_restart_is_used_after_it(tmp_path, monkeypatch):
    monkeypatch.setenv("OIDC_CLIENT_SECRET", SECRET)
    store = Store(str(tmp_path))
    store.set_setting("integrations", {"oidc": {"client_secret": ROTATED}})
    cfg = Runtime(config.load(), store)
    settings = oidc.Settings(issuer="https://idp.example.test/", client_id=CLIENT, client_secret=SECRET, name="x",
                             scopes="openid", allowed_groups=frozenset({"g"}), groups_claim="groups",
                             allowed_domains=frozenset(), auto_login=False, panel=PANEL, redirect_uri=PANEL + "/cb")
    assert oidc.with_secret(settings, cfg.oidc_client_secret).client_secret == ROTATED
    store.set_setting("integrations", {"oidc": {"client_secret": False}})
    assert oidc.with_secret(settings, Runtime(config.load(), store).oidc_client_secret).client_secret == ""
    assert oidc.with_secret(None, ROTATED) is None                                     # OIDC off: stays off
