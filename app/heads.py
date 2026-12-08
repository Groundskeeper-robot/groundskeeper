"""The robot's heads, in one table: what each HeadMsg.head_type is called, which group it counts in, the area label the
app gives it, which rules and schedule windows it falls under, which Work Preferences the app shows with it, and
whether a maintainer has it. telemetry, control, scheduler, store, maintenance, mapstudio, areasettings and the
Work Preferences modules read their head sets and head numbers from here. The web side keeps its own copies (it has
no build step to share them): tests/test_heads.py holds each one equal to this table, so adding a head means
changing both.

Sources: the names follow the official HA integration's option list; 10, 11 and 99 come from the official app's head
list (app 3.19.10, **[static read]**, docs/dev/robot-states.md). The area labels are a **[static read]** of app
3.19.10 (docs/dev/map-writes.md); the Lawn Mini's is **inferred**. Which heads carry the trimmer module, and which
heads' Work Preferences the app shows, are a **[static read]** of app 3.20.2 (docs/dev/protocol.md → Work
Preferences of heads nobody here owns)."""
from dataclasses import dataclass


@dataclass(frozen=True)
class Head:
    id: int                      # HeadMsg.head_type
    name: str                    # the panel's name for it (telemetry.HEAD_TYPES)
    group: str | None = None     # "mower" or "snow": how its runs are counted, worded and maintained; None for others
    area_label: int | None = None    # the area label (an area's `labels`) a plan for it needs (control.HEAD_LABEL)
    snow_rules: bool = False     # a snow head: the cold floor applies (ADR 0016; only the Snow Blower relaxes, ADR 0009)
    window: str | None = None    # the schedule window kind it may run in (scheduler.WINDOW_HEADS)
    owned: bool = False          # a maintainer has this head, so its writes can be proven on a robot; writes for any
    #                              other head are marked "untested on a robot" (ADR 0025)
    prefs: str | None = None     # the Work Preferences the app shows only with this head: "snow" (app/snowprefs.py),
    #                              "blower" (app/headprefs.py)
    trimmer_host: bool = False   # the trimmer module fits it: the app shows the trimmer's rows only with one of these
    #                              heads on and the robot reporting the trimmer (app/headprefs.py)
    periods: bool = False        # the app offers its no-charging periods page only with this head on ([static read]
    #                              app 3.20.2; ADR 0029): the panel's period writes go only then (app/nocharge.py)


HEADS = (
    Head(0, "None"),
    Head(1, "Snow Blower", group="snow", area_label=1, snow_rules=True, window="snow", owned=True, prefs="snow"),
    Head(2, "Blower", area_label=2, prefs="blower"),
    Head(3, "Mower", group="mower", area_label=3, window="mower", trimmer_host=True, periods=True),
    Head(4, "Smart Cover", area_label=4, owned=True, trimmer_host=True),
    Head(5, "Mower Pro", group="mower", area_label=3, window="mower", owned=True, trimmer_host=True,
         periods=True),
    Head(10, "Lawn Mini", group="mower", area_label=3, window="mower", periods=True),
    # The Plower runs in a snow window and gets the cold floor (ADR 0016), by its head number alone (none seen on a
    # robot); its runs are not counted, worded or maintained as the Snow Blower's.
    Head(11, "Plower", snow_rules=True, window="snow", periods=True),
    # The app's Trimmer head type gets no Work Preferences of its own: the trimmer the app sets up is a module on a
    # mower or the Smart Cover (trimmer_host).
    Head(99, "Trimmer"),
)
BY_ID = {h.id: h for h in HEADS}

# The heads the code names one by one (each checked against the table by tests/test_heads.py).
SNOW_BLOWER, BLOWER, MOWER, SMART_COVER, MOWER_PRO = 1, 2, 3, 4, 5

# The trimmer module: nobody here has one, so its settings are untested on a robot on every head it fits (ADR 0025).
TRIMMER_OWNED = False

# The heads "mower runs" counted before maintenance defaults version 2, which added the Lawn Mini (app/maintenance.py).
FIRST_MOW_HEADS = frozenset({MOWER, MOWER_PRO})


@dataclass(frozen=True)
class AreaLabel:
    id: int        # a value of an area's `labels`, in the robot's head numbers
    name: str      # Map Studio's name for it (mapstudio.AREA_HEADS)
    words: str     # in plans and refusals (control.AREA_LABELS)
    app: str       # the app's own word for it in the area record (areasettings.AREA_LABELS)


# The four labels the app offers an area ([static read] app 3.19.10); Smart Cover only on some robot bodies.
AREA_LABELS = (
    AreaLabel(1, "Snow blower", "snow blower", "Snow Blower"),
    AreaLabel(2, "Blower", "blower", "Blower"),
    AreaLabel(3, "Lawn mower", "lawn mower", "Lawn Mower"),
    AreaLabel(4, "Smart Cover", "Smart Cover", "SAM"),
)
PATH_MEMORY_LABEL = 99           # a path memory's head: the trimmer's (control.AREA_LABELS words it "trimmer")


def untested(head_id, trimmer: bool = False) -> bool:
    """Writes for this head have no robot here to prove them (ADR 0025); an unknown head counts as untested, and so does
    anything that is not a plain int (True == 1 in Python: a JSON true must not pass for the Snow Blower). trimmer:
    the write is the trimmer module's, untested on any head while nobody here has one."""
    if trimmer and not TRIMMER_OWNED:
        return True
    if type(head_id) is not int:
        return True
    h = BY_ID.get(head_id)
    return not (h and h.owned)


def ids(**match) -> frozenset:
    """The head ids whose fields equal `match`, e.g. ids(group="mower")."""
    return frozenset(h.id for h in HEADS if all(getattr(h, k) == v for k, v in match.items()))
