"""scripts/check_public.py: a run cited by its number is refused (AGENTS.md -> Privacy); the same words used for
durations, ranges and the verb "runs" are not."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import check_public  # noqa: E402


@pytest.mark.parametrize("text", ["see run 4 at the dock", "Run 7 showed gaps", "runs 6 and 7 stayed apart",
                                  "runs 6/7", "run 12: stuck"])
def test_a_run_cited_by_its_number_is_caught(text):
    assert check_public.RUN_CITE.search(text)


@pytest.mark.parametrize("text", ["an upkeep task runs 30 s after start", "it runs 1\u00d7 to 300\u00d7",
                                  "each runs 0 to 42", "runs 2 times a day", "progress 0..100 to run 0..100",
                                  "a run of 10% more", "the run's id", "rerun 3"])
def test_durations_ranges_and_the_verb_are_not(text):
    assert not check_public.RUN_CITE.search(text)
