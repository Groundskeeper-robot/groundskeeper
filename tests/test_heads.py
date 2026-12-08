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


def test_the_leftover_head_lists_come_from_the_table_and_are_what_they_were():
    from app import areasettings, maintenance, mapstudio
    assert mapstudio.AREA_HEADS == {1: "Snow blower", 2: "Blower", 3: "Lawn mower", 4: "Smart Cover"}
    assert control.AREA_LABELS == {1: "snow blower", 2: "blower", 3: "lawn mower", 4: "Smart Cover", 99: "trimmer"}
    assert areasettings.AREA_LABELS == {1: "Snow Blower", 2: "Blower", 3: "Lawn Mower", 4: "SAM"}
    assert (areasettings.MOWER_PRO, areasettings.MOWER) == (5, 3)
    assert maintenance.FIRST_MOW_HEADS == {3, 5}
    assert control.SNOW_BLOWER == 1
    assert heads.ids(window="snow") == {1, 11}                     # store.last_clear_end's snow runs


def test_the_named_heads_are_the_tables_own():
    named = {heads.SNOW_BLOWER: "Snow Blower", heads.BLOWER: "Blower", heads.MOWER: "Mower",
             heads.SMART_COVER: "Smart Cover", heads.MOWER_PRO: "Mower Pro"}
    assert {i: heads.BY_ID[i].name for i in named} == named
    assert {a.id for a in heads.AREA_LABELS} == {h.area_label for h in heads.HEADS if h.area_label}


def test_the_work_preferences_and_the_trimmers_hosts_follow_the_apps_head_pages():
    """[static read] app 3.20.2: the snow blower's and the Leaf Blower's preferences with their head only; the trimmer
    module on a Mower, Mower Pro or Smart Cover, never on the Trimmer head type."""
    assert heads.ids(prefs="snow") == {1} and heads.ids(prefs="blower") == {2}
    assert heads.ids(trimmer_host=True) == {3, 4, 5}


def test_the_trimmer_module_is_untested_on_every_head_while_nobody_here_has_one():
    assert heads.TRIMMER_OWNED is False
    assert all(heads.untested(i, trimmer=True) for i in (1, 3, 4, 5, None))
    assert not heads.untested(5) and heads.untested(5, trimmer=True)


# -- the web side's copies (no build step to share the table): each held equal to it ----------------------------------
def _js(name: str) -> str:
    from pathlib import Path
    return (Path(__file__).resolve().parent.parent / "web" / name).read_text(encoding="utf-8")


def _js_object(src: str, pattern: str) -> dict:
    """{int: str or int} from a one-line JS object literal found by `pattern` (its first group)."""
    import re
    body = re.search(pattern, src, re.S).group(1)
    out = {}
    for k, v in re.findall(r"(\d+)\s*:\s*(\"[^\"]*\"|\d+)", body):
        out[int(k)] = v.strip('"') if v.startswith('"') else int(v)
    return out


def test_the_web_head_names_kinds_and_labels_are_the_tables():
    import re
    from app import mapstudio
    app, studio, rs = _js("app.js"), _js("studio.js"), _js("robotsettings.js")
    names = _js_object(app, r"function headName\(t\) \{\s*return \{(.*?)\}\[t\]")
    assert names == {**{h.id: h.name for h in heads.HEADS}, 0: "no head"}
    assert _js_object(app, r"const HEAD_KIND = \{(.*?)\};") == {h.id: h.group for h in heads.HEADS if h.group}
    assert _js_object(studio, r"const ATTACHED_LABEL = \{(.*?)\};") == control.HEAD_LABEL
    pairs = re.search(r"const AREA_HEADS = \[(.*?)\];", studio).group(1)
    assert {int(k): v for k, v in re.findall(r"\[(\d+), \"([^\"]+)\"\]", pairs)} == mapstudio.AREA_HEADS
    assert re.search(r"const SNOW_BLOWER = (\d+);", rs).group(1) == str(heads.SNOW_BLOWER)
    assert re.search(r"const BLOWER = (\d+);", rs).group(1) == str(heads.BLOWER)
    hosts = re.search(r"const TRIMMER_HOSTS = \[([\d, ]+)\];", rs).group(1)
    assert {int(x) for x in hosts.split(",")} == heads.ids(trimmer_host=True)
