"""Why the robot cannot run, in one set of words: what is wrong and what fixes it.

Every place that explains a start that would be refused, a schedule window that was skipped, a run that stopped
early or a robot that paused itself turns its raw cause into Reasons here, so Live, Schedule, a run's page, Events
and notifications all say the same thing. A Reason is a plain dict (it goes straight into JSON):
  {code, title, fix, detail, link, severity: "block" | "warn" | "info", source}
"""
from . import telemetry


def reason(code: str, title: str, fix: str, detail: str = "", link: str | None = None, severity: str = "block",
           source: str = "") -> dict:
    return {"code": code, "title": title, "fix": fix, "detail": detail, "link": link, "severity": severity,
            "source": source}


# The start checks (control.check), by name: (code, title when it fails, fix, link).
CHECKS = {
    "Robot online": ("offline", "The robot is not reporting",
                     "Check that it is powered on and on the network (HaLow or Wi-Fi)", "#settings/account"),
    "Route to the robot": ("no_route", "The panel cannot reach the robot",
                           "Check the Yarbo cloud in Settings → Yarbo account: sign in, or wait while it reconnects",
                           "#settings/account"),
    "Plan exists": ("plan_missing", "That plan is not on the robot",
                    "Pick another plan, or make it again in the Yarbo app", "#help/not-yet"),
    "Plan is for the attached head": ("plan_head", "That plan is for another head",
                                      "Pick a plan for the head that is on the robot (its areas' labels in the Yarbo "
                                      "app say which head each is for), or swap the head", "#live"),
    "Areas connected": ("connectivity", "The robot reports areas of the plan it can't reach",
                        "Join them to the rest with a pathway, or take them out of the plan, in the Yarbo app. A "
                        "person can start anyway with the override", "#help/safety"),
    "Start point": ("start_point", "That start point is not valid",
                    "Pick a whole number from 0 to 99 percent of the plan", "#help/live"),
    "No active error": ("robot_error", "The robot has an active error",
                        "Clear the error on the robot or in the Yarbo app", "#health"),
    # #236: the panel never sends the unlock; clearing it is for a person at the robot or in the Yarbo app.
    "Emergency stop off": ("estop_on", "The robot's emergency stop is on",
                           "Pressed: pull the stop button on the robot back up. Locked: check around the robot, then "
                           "unlock it in the Yarbo app", "#help/live"),
    # ADR 0024: the panel's own hold while the robot reports Sentry Mode on; a person switches it off.
    "Sentry Mode off": ("sentry_on", "Sentry Mode is on",
                        "Turn it off in Robot → Settings → Security or the Yarbo app. Stop, Pause and Return to dock "
                        "still work",
                        "#robot/settings/security"),
    "Battery": ("battery", "The battery is too low", "Let it charge on the dock", "#settings/rules"),
    "Not already running": ("running", "A run is already going", "Wait for it to finish, or stop it", "#live"),
    # A start or resume this panel sent has not shown in the robot's state yet (control.check, #69).
    "No start just sent": ("start_settling", "A start was just sent",
                           "Wait a moment for the robot to show it running; Stop, Pause and Return to dock still work",
                           "#live"),
    "No write to the robot in progress": ("writing", "A change is being written to the robot",
                                          "Wait a minute for the map, settings or Wi-Fi change to finish", "#events"),
    "No firmware update in progress": ("firmware_update", "The robot reports a firmware update in progress",
                                       "Wait for the update to finish (Robot → Health shows its progress)", "#health"),
    "Yard clear (Frigate)": ("yard", "Someone (or an animal) is in the yard, or the cameras cannot tell",
                             "Wait until the yard is clear; check Frigate if the cameras are down", "#settings/cameras"),
    "Phone app not driving it": ("phone_app", "The Yarbo app is driving it, or the panel cannot tell",
                                 "Close the robot's screen in the Yarbo app. If the panel cannot tell, sign in to the "
                                 "Yarbo cloud (it shows the app's keep-awake) or start from the panel yourself",
                                 "#settings/account"),
    "Lawn dry": ("lawn", "The lawn is not dry", "Wait for it to dry; the expected time is on Live", "#settings/lawn"),
    "Someone home (Alarmo)": ("presence", "Nobody is home, or Home Assistant cannot tell",
                              "Starts need someone home; check Home Assistant if it is down", "#settings/ha"),
    "Warm enough for snow": ("cold", "It is too cold for a snow run, or the panel cannot tell",
                             "Wait for it to warm up. With no reading, check the weather station or the Home "
                             "Assistant temperature sensor", "#settings/rules"),
}
# "Areas connected" when the robot calls an area invalid (control.connectivity_check's detail starts with
# MAP_INVALID): a pathway doesn't fix that, and nobody can start anyway.
MAP_INVALID = "not valid on the robot's map"
MAP_INVALID_CHECK = ("map_invalid", "The plan names areas that are not on the robot's map",
                     "The panel is reading the map again; check the plan in the Yarbo app", "#help/safety")

# The robot's own pause reasons (telemetry.PAUSE_REASONS), when it paused itself mid-plan.
PAUSES = {
    2: ("charging_break", "Charging mid-plan", "Nothing: it goes back out by itself when charged", "info"),
    3: ("power_restart", "The robot restarted", "Check it, then resume from Live or the app", "block"),
    4: ("estop", "The emergency stop is pressed", "Release the stop button on the robot, then resume", "block"),
    5: ("bumper", "The bumper was hit", "Clear what it hit, then resume", "block"),
    6: ("stuck", "Track slippage: it may be stuck", "Free it (see the map and cameras), then resume", "block"),
    7: ("fault", "The robot reports a fault", "See Health for the error, fix it, then resume", "block"),
    9: ("rain", "The robot's rain sensor stopped it", "Wait for the rain to pass and the lawn to dry", "block"),
    13: ("waypoint", "Paused by the robot: waypoint navigation", "Resume or end it in the Yarbo app", "info"),
}


def from_check(c: dict) -> dict:
    code, title, fix, link = CHECKS.get(c["name"], ("check", c["name"], "See the start rules", "#settings/rules"))
    if code == "connectivity" and c["ok"] is False and str(c.get("detail") or "").startswith(MAP_INVALID):
        code, title, fix, link = MAP_INVALID_CHECK
    if c["ok"] is None or c.get("detail") == "unknown":
        title = f"Cannot tell: {c['name'].lower()}"
        if code == "battery":
            fix = "Wait for the robot to report its charge"
        elif code in ("lawn", "cold"):
            fix = "Check the weather station or the Home Assistant weather sensors"
        elif code == "estop_on":
            fix = "Wait for the robot to report its emergency stop; Robot → Health shows what it last said"
        elif code == "sentry_on":
            fix = "Wait for the robot to report Sentry Mode; Robot → Settings → Security shows what it last said"
        elif code == "connectivity":
            fix = "Check again in a minute: the robot gave no clear answer to the connectivity check"
    return reason(code, title, fix, str(c.get("detail") or ""), link,
                  "block" if c.get("hard") else "warn", "check")


def from_checks(checks: list[dict], enabled: bool = True, plans: list | None = None, override: bool = False) -> list[dict]:
    """The reasons a start would be refused, most important first (none when it would go out)."""
    out = []
    if not enabled:
        out.append(control_off())
    if plans is not None and not plans:
        out.append(no_plans())
    for c in checks:
        failed = (c["hard"] and c["ok"] is not True) or (not c["hard"] and c["ok"] is False and not override)
        if not failed or (plans is not None and not plans and c["name"] == "Plan exists"):
            continue
        out.append(from_check(c))
    return out


def control_off() -> dict:
    return reason("control_off", "Control is switched off", "Switch it on in Settings → Safety", "", "#settings/safety",
                  source="switch")


def no_plans() -> dict:
    return reason("no_plans", "There are no plans on the robot",
                  "Make a plan in the Yarbo app; the panel cannot create plans yet", "", "#help/not-yet",
                  source="plans")


def no_plan_chosen() -> dict:
    return reason("no_plan_chosen", "This window has no plan", "Edit the window and pick a plan", "", "#schedule",
                  source="schedule")


def wrong_head(wanted: str) -> dict:
    return reason("wrong_head", f"The attached head is not a {wanted} head",
                  f"Fit the {wanted} head, or set the window's head to any", "", "#schedule", source="schedule")


def conditions_unmet(cond: dict) -> dict:
    """A snow window waiting for its start conditions (#156): not a fault, so it is info, and nobody is told."""
    waiting = [i["label"] + ("" if i["now"] is not None else " (unknown)")
               for i in cond.get("items", []) if not i["met"]]
    return reason("conditions", "Waiting for its snow conditions",
                  "It starts when they are met; the window's conditions are on Schedule",
                  ("Not yet: " if cond.get("mode") == "all" else "None yet of: ") + ", ".join(waiting), "#schedule",
                  "info", "schedule")


def conditions_holding(held_s: float) -> dict:
    """An auto-start window whose conditions are met, waiting for them to hold (startconds.AUTO_HOLD_S)."""
    return reason("conditions", "Its snow conditions are met; checking they hold",
                  "It starts by itself once they have held for 10 minutes without a break",
                  f"Met for {int(held_s // 60)} min", "#schedule", "info", "schedule")


def repeat_waiting() -> dict:
    """A repeating snow window that already started today (#156)."""
    return reason("conditions", "Started today; waiting to start again",
                  "It starts again after a clear that finishes its plan, once its conditions have gone and come back, "
                  "at least an hour after the last start", "", "#schedule", "info", "schedule")


def wont_charge(battery, minimum, until: float) -> dict:
    """On the dock below the start minimum, inside a no-charging period that lasts to a window's end (#246).
    `until` (epoch s) is when the period ends, for the page to show in the viewer's own clock."""
    out = reason("wont_charge", "It won't charge in time",
                 "A no-charging period set in the Yarbo app (Work Preference) runs past the window: change it there, "
                 "or move the window",
                 f"{battery}% (minimum {minimum}%)", "#health", "warn", "robot")
    out["until"] = until
    return out


def charge_late(battery, minimum, until: float) -> dict:
    """As wont_charge, but the period ends inside the window: it can start once charged, if before the end (#246)."""
    out = reason("charge_late", "It may start late",
                 "It can't charge until a no-charging period set in the Yarbo app (Work Preference) ends: change it "
                 "there, or move the window",
                 f"{battery}% (minimum {minimum}%)", "#health", "info", "robot")
    out["until"] = until
    return out


def from_window(checks: list[dict], text: str) -> list[dict]:
    """A schedule window's last check (scheduler.last_eval) as reasons."""
    if checks:
        return from_checks(checks)
    if text.startswith("no plan chosen"):
        return [no_plan_chosen()]
    if text.startswith("attached head is not a "):
        return [wrong_head(text.removeprefix("attached head is not a ").removesuffix(" head"))]
    return [reason("other", text, "", source="schedule")] if text and text != "ok" else []


def from_pause(code) -> dict | None:
    """Why the robot paused itself (planning_paused), or None for a person's pause (1) or no pause."""
    if isinstance(code, bool) or not isinstance(code, (int, float)) or code != int(code):
        return None
    code = int(code)
    if code in (0, 1):
        return None
    code_, title, fix, sev = PAUSES.get(code, ("paused", f"Paused by the robot (reason {code})",
                                               "See Health, then resume", "block"))
    return reason(code_, title, fix, telemetry.PAUSE_REASONS.get(code, ""), "#live", sev, "robot")


def from_error(label: str | None) -> dict | None:
    """A robot plan / recharge error label ("WP017 Exceeded boundary") with the status dictionary's fix."""
    if not label:
        return None
    wp = label.split()[0]
    known = telemetry.STATUS_DICTIONARY.get(wp)
    return reason("robot_error", known[0] if known else label, known[1] if known else "See Health and the Yarbo app",
                  label, "#health", source="robot")


def from_end(end: str | None) -> dict | None:
    """Why a run ended, for anything but a finished plan or a run still going."""
    if not end or end == "plan finished":
        return None
    if end.startswith("error"):
        return reason("run_error", f"The run stopped on {end}", "See Health for the error and fix it before the next run",
                      end, "#health", source="run")
    if end == "recorder restarted":
        return reason("panel_restart", "The panel restarted during the run", "Nothing to fix: the robot carried on",
                      end, "#events", "info", "run")
    if end == "head changed":
        return reason("head_changed", "The head was changed during the run",
                      "Nothing to fix: what the robot did after the swap is a run of its own", end, "#events", "info",
                      "run")
    if end == "paused, not resumed":
        return reason("not_resumed", "The run was paused and never resumed",
                      "Resume sooner next time: a long pause ends the run", end, "#live", "warn", "run")
    if end == "returned to dock":
        # Also how a normal finish looks when the plan's own progress was not read: information, not a warning.
        return reason("docked_early", "Back on the dock; the panel did not see the plan finish",
                      "If the yard is not done, see Events for that time (a guard, rain, low battery or a person)",
                      end, "#events", "info", "run")
    return reason("stopped", "The run was stopped before the plan finished",
                  "Someone pressed stop (panel or app), or the robot stopped; see Events", end, "#events", "warn", "run")


def line(r: dict) -> str:
    """One line for a notification or a log: "Title. Fix." """
    return f"{r['title']}. {r['fix']}." if r.get("fix") else f"{r['title']}."


def lines(reasons: list[dict]) -> str:
    return " ".join(line(r) for r in reasons)
