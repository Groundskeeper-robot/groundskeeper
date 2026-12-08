"""The head table (app/heads.py): every head set the app uses comes from it, and the sets are what they were when
they were written out by hand."""
from app import control, heads, scheduler, telemetry


def test_the_derived_sets_are_the_ones_written_out_before():
    assert telemetry.HEAD_TYPES == {0: "None", 1: "Snow Blower", 2: "Blower", 3: "Mower", 4: "Smart Cover",
                                    5: "Mower Pro", 10: "Lawn Mini", 11: "Plower", 99: "Trimmer"}
    assert telemetry.MOWER_HEADS == {3, 5, 10} and telemetry.SNOW_HEADS == {1}
    assert scheduler.HEADS == {"mower": {3, 5, 10}, "snow": {1}, "any": None}
    assert scheduler.WINDOW_HEADS == {"mower": {3, 5, 10}, "snow": {1, 11}, "any": None}
    assert control.HEAD_LABEL == {1: 1, 2: 2, 3: 3, 4: 4, 5: 3, 10: 3}
    assert control.SNOW_RULE_HEADS == (1, 11)
    assert control.SNOW_BLOWER in control.SNOW_RULE_HEADS and heads.BY_ID[control.SNOW_BLOWER].group == "snow"


def test_every_head_in_a_group_has_an_area_label_and_a_window():
    for h in heads.HEADS:
        if h.group:
            assert h.area_label in control.AREA_LABELS and h.window == h.group, h
    assert len(heads.BY_ID) == len(heads.HEADS)


def test_only_the_heads_a_maintainer_has_are_not_marked_untested():
    """ADR 0025: the mark comes off a head only once someone here can prove its writes; an unknown head is untested."""
    assert heads.ids(owned=True) == {1, 4, 5}
    assert [i for i in (0, 1, 2, 3, 4, 5, 10, 11, 99, 42) if heads.untested(i)] == [0, 2, 3, 10, 11, 99, 42]
    # not a plain int: untested, even where it would compare equal to an owned head (True == 1, 5.0 == 5)
    assert all(heads.untested(x) for x in (None, True, "1", 5.0))
