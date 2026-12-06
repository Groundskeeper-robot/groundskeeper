"""Notifications: a failed send says why, and never writes the address it was sent to (#312).

A webhook address often carries its own secret: a token in its path or query, or a host name of its own (Pipedream
and the like). httpx puts the whole URL in a refused reply's message, so that text must not reach the log."""
import asyncio
import logging

import httpx

from app.notify import Notifier

HOOK = "https://hooks.example.test/api/webhooks/1234/s3cr3t-hook-token?wait=yes&key=qk-77"
SECRETS = ("s3cr3t-hook-token", "qk-77", "/api/webhooks", "hooks.example.test")


class Store:
    def __init__(self, **settings):
        self.settings, self.events = settings, []

    def setting(self, name):
        return self.settings.get(name)

    def event(self, kind, text):
        self.events.append((kind, text))


def send(handler, caplog, **settings):
    n = Notifier(Store(**settings), "http://192.0.2.20:8123", "ha-token")
    n.http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    with caplog.at_level(logging.WARNING, logger="app.notify"):
        sent = asyncio.run(n.send("test", "Title", "Body"))
    return n, sent, " ".join(r.getMessage() for r in caplog.records)


def test_a_refused_webhook_says_the_status_and_never_the_address(caplog):
    n, sent, logged = send(lambda req: httpx.Response(404), caplog, webhook_url=HOOK)
    assert sent == {"webhook": False}
    assert "404" in logged and "404" in n.last_error
    for s in SECRETS:
        assert s not in logged and s not in n.last_error, s


def test_an_unreachable_webhook_says_so_without_the_address(caplog):
    def handler(req):
        # the worst case: a connection error whose own text quotes the address
        raise httpx.ConnectError(f"cannot reach {req.url}", request=req)

    n, sent, logged = send(handler, caplog, webhook_url=HOOK)
    assert sent == {"webhook": False}
    assert "connect" in logged
    for s in SECRETS:
        assert s not in logged and s not in n.last_error, s


def test_a_slow_webhook_says_it_timed_out(caplog):
    def handler(req):
        raise httpx.ReadTimeout("", request=req)

    n, sent, logged = send(handler, caplog, webhook_url=HOOK)
    assert "no answer in time" in logged
    assert all(s not in logged for s in SECRETS)


def test_a_refused_home_assistant_notify_says_the_status_without_the_service_address(caplog):
    n, sent, logged = send(lambda req: httpx.Response(401), caplog, ha_notify_service="notify.mobile_app_demo")
    assert sent == {"ha": False}
    assert "401" in logged
    assert "/api/services/notify" not in logged and "mobile_app_demo" not in logged
    assert "ha-token" not in logged


def test_a_working_webhook_logs_nothing(caplog):
    seen = []

    def handler(req):
        seen.append(str(req.url))
        return httpx.Response(204)

    n, sent, logged = send(handler, caplog, webhook_url=HOOK)
    assert sent == {"webhook": True} and seen == [HOOK] and logged == "" and n.last_error == ""
