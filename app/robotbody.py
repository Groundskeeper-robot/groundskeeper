"""The robot's body (model), worked out from its serial number the way the official app does.

The rule is a static read of Yarbo app 3.20.2 (docs/dev/protocol.md, "The robot's body from its serial"): the
serial's fifth to eighth characters are a model code. The app falls back to a body of its own when the code is not in
its table or the serial is too short; the panel takes those as "not known" rather than guess, so the caller shows
what it would for any body.

The serial is private (AGENTS.md → Privacy): it is read here and never logged or returned; only the body's name
leaves the server, and only where a page needs it."""

# The app's names for its bodies (its DeviceVersion values), as the docs and the Snow tab quote them.
UNIVERSAL_BODY, ESSENTIAL_CORE = "UniversalBody", "EssentialCore"
Y40, Y40_SERIES, Y40X = "Y40", "Y40Series", "Y40X"
MINI, MINI_LIDAR = "YarboMini", "YarboMiniLadar"          # the app's own spelling

# The whole four-character code, checked first.
BY_MODEL_CODE = {"1701": MINI, "1901": MINI_LIDAR, "0101": UNIVERSAL_BODY, "0103": Y40, "0104": Y40_SERIES,
                 "0105": Y40X}
# Then its last two characters alone, the app's older serials.
BY_LEGACY_SEGMENT = {"02": ESSENTIAL_CORE, "03": ESSENTIAL_CORE, "04": Y40_SERIES, "05": Y40_SERIES,
                     "06": Y40_SERIES}


def body_of(serial) -> str | None:
    """The body the app works out from this serial, or None when the app would only fall back to a default (no
    serial, one shorter than 8 characters, or a code in neither table). A Yarbo Mini that reports a LiDAR the app
    counts as the LiDAR Mini; the panel doesn't read that report, so a Mini code gives the plain Mini."""
    if not isinstance(serial, str) or len(serial) < 8:
        return None
    code = serial[4:8]
    return BY_MODEL_CODE.get(code) or BY_LEGACY_SEGMENT.get(code[2:])


def is_mini(serial) -> bool | None:
    """Whether the app counts this robot as a Yarbo Mini (the only model it sends the child lock command to), or None
    when the serial names no body."""
    body = body_of(serial)
    return None if body is None else body in (MINI, MINI_LIDAR)
