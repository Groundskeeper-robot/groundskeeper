"""#233: the panel reads the Yarbo app's own migration answer and warns in Health when the app has moved the robot to
a broker the panel doesn't use. Read only: it never changes the panel's broker. No network: httpx.get is faked."""
import httpx

from app import cloud
from app.cloud import CloudTransport, app_migrated


def test_the_answer_is_read_only_when_it_is_clear():
    assert app_migrated({"success": True, "data": {"migrated": True}}) is True
    assert app_migrated({"success": True, "data": {"migrated": False}}) is False
    assert app_migrated({"data": {"migrated": True}}) is True                       # no success key: still clear
    for unclear in ({"success": False, "data": {"migrated": True}}, {"data": {"migrated": "yes"}}, {"data": None},
                    {}, [], None, "migrated"):
        assert app_migrated(unclear) is None


def transport(tmp_path):
    return CloudTransport(str(tmp_path), "YB0000DEMO0001", lambda *a: None)


def test_a_moved_robot_is_flagged_and_the_broker_is_left_alone(tmp_path, monkeypatch):
    asked = []

    def get(url, params=None, headers=None, timeout=None):
        asked.append((url, params, headers))
        return httpx.Response(200, json={"success": True, "data": {"migrated": True}})

    monkeypatch.setattr(cloud.httpx, "get", get)
    t = transport(tmp_path)
    t.broker = "new (broker.example.com)"
    t._check_app_broker("tok")
    assert t.app_moved is True and t.status()["app_moved"] is True
    assert t.broker == "new (broker.example.com)"
    assert asked == [(cloud.APP_MIGRATION_QUERY_URL, {"sn": "YB0000DEMO0001"}, {"Authorization": "Bearer tok"})]


def test_a_failed_or_refused_query_says_nothing(tmp_path, monkeypatch):
    t = transport(tmp_path)
    t.app_moved = True
    for reply in (httpx.Response(401, json={}), httpx.Response(200, content=b"not json"),
                  httpx.ConnectError("offline")):
        def get(url, params=None, headers=None, timeout=None, reply=reply):
            if isinstance(reply, Exception):
                raise reply
            return reply
        monkeypatch.setattr(cloud.httpx, "get", get)
        t._check_app_broker("tok")
        assert t.app_moved is None
        t.app_moved = True
