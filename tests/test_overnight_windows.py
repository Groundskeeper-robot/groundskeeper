"""Schedule windows that cross midnight (#241): synthetic times only. The scheduler runs on the panel's naive local
clock (`datetime.now()`), so a window is read in wall-clock times."""
import asyncio
from datetime import datetime

import pytest

from app import scheduler
from app.store import Store

MON, TUE, SUN = 0, 1, 6


def run(coro):
    return asyncio.run(coro)


def night(**kw):
    return scheduler.validate({"id": "n1", "days": [MON], "start": "22:00", "end": "05:00", "plan_id": 1,
                               "head": "snow", **kw})


def test_an_end_before_the_start_is_saved_as_ending_the_next_day():
    w = night()
    assert w["start"] == "22:00" and w["end"] == "05:00" and scheduler.crosses_midnight(w)
    assert not scheduler.crosses_midnight(scheduler.validate({"start": "09:00", "end": "14:00"}))
    with pytest.raises(ValueError):
        scheduler.validate({"start": "09:00", "end": "09:00"})


def test_the_night_belongs_to_the_day_it_starts_on():
    w = night()
    assert scheduler.active_occurrence(w, datetime(2026, 12, 7, 21, 59)) is None         # Monday, before it opens
    assert scheduler.active_occurrence(w, datetime(2026, 12, 7, 22, 0)) == "2026-12-07"
    assert scheduler.active_occurrence(w, datetime(2026, 12, 8, 2, 0)) == "2026-12-07"   # Tuesday 02:00: Monday's
    assert scheduler.active_occurrence(w, datetime(2026, 12, 8, 5, 0)) is None           # ended
    assert scheduler.active_occurrence(w, datetime(2026, 12, 8, 23, 0)) is None          # Tuesday isn't ticked
    assert scheduler.active_occurrence(w, datetime(2026, 12, 7, 2, 0)) is None           # Sunday night isn't either


def test_sunday_night_runs_into_monday_morning():
    w = night(days=[SUN])
    assert scheduler.active_occurrence(w, datetime(2026, 12, 6, 23, 30)) == "2026-12-06"  # Sunday
    assert scheduler.active_occurrence(w, datetime(2026, 12, 7, 4, 59)) == "2026-12-06"   # Monday morning
    assert scheduler.ended_occurrence(w, datetime(2026, 12, 7, 5, 0)) == "2026-12-06"


def test_next_occurrence_and_its_end():
    w = night()
    start, end = scheduler.next_span(w, datetime(2026, 12, 6, 12, 0))                      # Sunday noon
    assert (start, end) == (datetime(2026, 12, 7, 22, 0), datetime(2026, 12, 8, 5, 0))
    start, end = scheduler.next_span(w, datetime(2026, 12, 8, 3, 0))                       # inside it
    assert (start, end) == (datetime(2026, 12, 8, 3, 0), datetime(2026, 12, 8, 5, 0))
    assert scheduler.next_occurrence(w, datetime(2026, 12, 8, 6, 0)) == datetime(2026, 12, 14, 22, 0)


def test_a_day_window_is_unchanged():
    w = scheduler.validate({"days": [TUE], "start": "09:00", "end": "14:00"})
    assert scheduler.active_occurrence(w, datetime(2026, 12, 8, 10, 0)) == "2026-12-08"
    assert scheduler.active_occurrence(w, datetime(2026, 12, 8, 14, 0)) is None
    assert scheduler.next_span(w, datetime(2026, 12, 8, 15, 0)) == (datetime(2026, 12, 15, 9, 0),
                                                                     datetime(2026, 12, 15, 14, 0))


def test_the_clock_change_night_still_ends_at_its_time():
    # The first Sunday of November: the window still ends at 05:00 on the wall clock (an hour longer in real time).
    w = night(days=[SUN])
    assert scheduler.next_span(w, datetime(2026, 11, 1, 12, 0)) == (datetime(2026, 11, 1, 22, 0),
                                                                    datetime(2026, 11, 2, 5, 0))
    assert scheduler.active_occurrence(w, datetime(2026, 11, 2, 1, 30)) == "2026-11-01"


def test_a_night_starts_at_most_once_and_is_logged_under_its_evening(tmp_path):
    store = Store(str(tmp_path))
    s = scheduler.Scheduler(store)
    s.save_windows([night(auto_start=True)])
    started = []

    async def evaluate(w):
        return True, [], "ok"

    async def raise_pending(w, checks):
        raise AssertionError("an auto-start window must not ask")

    async def auto(w):
        started.append(w["id"])
        store.log_schedule(w["id"], scheduler.occurrence_date(w, now), "started", {})

    for now in (datetime(2026, 12, 7, 23, 0), datetime(2026, 12, 8, 0, 30), datetime(2026, 12, 8, 2, 0)):
        run(s.tick(now, 1, evaluate, raise_pending, auto))
    assert started == ["n1"]
    assert store.schedule_outcome("n1", "2026-12-07") == "started"
    assert store.schedule_outcome("n1", "2026-12-08") is None


def test_a_night_that_never_passes_is_skipped_under_its_evening(tmp_path):
    store = Store(str(tmp_path))
    s = scheduler.Scheduler(store)
    s.save_windows([night()])
    skips = []

    async def evaluate(w):
        return False, [], "Too cold"

    async def noop(*a):
        raise AssertionError("must not run")

    async def on_skip(w, why, reason):
        skips.append(reason)

    run(s.tick(datetime(2026, 12, 7, 22, 30), 1, evaluate, noop, noop, on_skip))
    run(s.tick(datetime(2026, 12, 8, 4, 59), 1, evaluate, noop, noop, on_skip))           # still Monday's night
    assert skips == [] and store.schedule_outcome("n1", "2026-12-07") is None
    run(s.tick(datetime(2026, 12, 8, 5, 1), 1, evaluate, noop, noop, on_skip))
    run(s.tick(datetime(2026, 12, 8, 5, 2), 1, evaluate, noop, noop, on_skip))            # logged once
    assert skips == ["Too cold"]
    assert store.schedule_outcome("n1", "2026-12-07") == "skipped"
    assert store.schedule_outcome("n1", "2026-12-08") is None


def test_upcoming_names_the_running_night_and_its_end(tmp_path):
    store = Store(str(tmp_path))
    s = scheduler.Scheduler(store)
    s.save_windows([night()])
    store.log_schedule("n1", "2026-12-07", "dismissed", {})
    (u,) = s.upcoming(datetime(2026, 12, 8, 3, 0))
    assert u["active"] and u["today"] == "dismissed"
    assert u["next_end"] == datetime(2026, 12, 8, 5, 0).timestamp()
