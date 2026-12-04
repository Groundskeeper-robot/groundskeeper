"""Store.latest_version() is the last one saved, even when two saves share a timestamp (time.time() can repeat on
Windows)."""
from unittest import mock

from app.store import Store


def test_versions_saved_in_the_same_clock_tick_keep_the_last_as_latest(tmp_path):
    store = Store(str(tmp_path))
    with mock.patch("app.store.time.time", return_value=1000.0):
        for i in range(20):
            assert store.save_version("map", {"n": i})
            assert store.latest_version("map") == {"n": i}
        # content seen before becomes the latest again, in the same tick too
        assert store.save_version("map", {"n": 3})
        assert store.latest_version("map") == {"n": 3}
