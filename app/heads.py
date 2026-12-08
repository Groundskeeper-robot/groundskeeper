"""The robot's heads, in one table: what each HeadMsg.head_type is called, which group it counts in, the area label the
app gives it, and which rules and schedule windows it falls under. telemetry, control and scheduler read their head
sets from here. Some lists still keep their own copy and are to move here: store's last-snow-clear query (1, 11),
maintenance.FIRST_MOW_HEADS, mapstudio.AREA_HEADS, areasettings' MOWER_PRO/MOWER, and the web side's head words and
head_type checks; adding a head means checking those too.

Sources: the names follow the official HA integration's option list; 10, 11 and 99 come from the official app's head
list (app 3.19.10, **[static read]**, docs/dev/robot-states.md). The area labels are a **[static read]** of app
3.19.10 (docs/dev/map-writes.md); the Lawn Mini's is **inferred**."""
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


HEADS = (
    Head(0, "None"),
    Head(1, "Snow Blower", group="snow", area_label=1, snow_rules=True, window="snow", owned=True),
    Head(2, "Blower", area_label=2),
    Head(3, "Mower", group="mower", area_label=3, window="mower"),
    Head(4, "Smart Cover", area_label=4, owned=True),
    Head(5, "Mower Pro", group="mower", area_label=3, window="mower", owned=True),
    Head(10, "Lawn Mini", group="mower", area_label=3, window="mower"),
    # The Plower runs in a snow window and gets the cold floor (ADR 0016), by its head number alone (none seen on a
    # robot); its runs are not counted, worded or maintained as the Snow Blower's.
    Head(11, "Plower", snow_rules=True, window="snow"),
    Head(99, "Trimmer"),
)
BY_ID = {h.id: h for h in HEADS}


def untested(head_id) -> bool:
    """Writes for this head have no robot here to prove them (ADR 0025); an unknown head counts as untested, and so does
    anything that is not a plain int (True == 1 in Python: a JSON true must not pass for the Snow Blower)."""
    if type(head_id) is not int:
        return True
    h = BY_ID.get(head_id)
    return not (h and h.owned)


def ids(**match) -> frozenset:
    """The head ids whose fields equal `match`, e.g. ids(group="mower")."""
    return frozenset(h.id for h in HEADS if all(getattr(h, k) == v for k, v in match.items()))
