"""What the panel may publish to the robot, and the checks every send goes through.

`READ_ONLY_COMMANDS` are the read requests (named get_/read_, or listed in COMPUTE_ONLY with a reason): the recorder,
backups and Map Studio send only these, through app.link.RobotLink.read. `check_command` lets through only the run
commands in control.CATALOGUE and the captured writes in mapwrite.WRITE_COMMANDS, never cmd_vel. Everything goes
through the Yarbo cloud (app/cloud.py); the robot's own broker on the home network is closed by current firmware.
"""
READ_ONLY_COMMANDS = frozenset({
    "get_device_msg",
    "get_map",
    "read_all_plan",
    "get_plan_feedback",   # the running plan's progress, or "no plan working"
    "read_all_clean_area", # every area's full record (what an in-place area save starts from)
    "read_mower_area_params",  # one area's mow settings, by id
    "read_gps_ref",
    "read_low_cfd_config",
    "read_tow_params",
    "get_all_map_backup",        # the robot's list of its own map backups (id, name, timestamp)
    "get_map_buckup_from_id",    # one backup's map, by id (sic: the robot's spelling)
    "read_mower_pathway_params", # one pathway's mowing settings, by id
    "read_deadend_params",       # one dead end's settings, by id (id 0 in the reply = the robot's defaults)
    "get_wifi_list",             # the Wi-Fi networks the robot hears (a ~4 s scan): the survey and Health → Network
    "get_connect_wifi_name",     # the Wi-Fi network it is on (no answer when none): Health → Network
    "read_schedules",            # the robot's own schedules (made in the app): the Schedule page warns about them
    "read_no_charge_period",     # its no-charging periods (made in the app): Health lists them, Schedule warns (#246)
    "read_area_params",          # a snow blower area's settings, by id (Map Studio's Snow tab shows them)
    "read_pathway_params",       # a pathway's snow blower settings, by id
    "read_sidewalk_params",      # a snow blower sidewalk's or a Smart Cover patrol line's settings, by id
    "read_sam_area_params",      # an area's Smart Cover settings, by id (Map Studio's Smart Cover rows, read only; #321)
    "read_sam_pathway_params",   # a pathway's Smart Cover settings, by id
    "read_global_params",        # the global settings ({"id": 1}, as the app reads them): snow switches, snow preferences
    "get_grid_map_mirror",       # the obstacles the robot detected (polygons), read when someone presses Refresh
}) | {
    "preview_snowbot_area_path", # COMPUTE_ONLY: the planned mowing route for an area outline (the app's preview)
    "preview_plan_path",         # COMPUTE_ONLY: a whole plan's route, driving between areas included (the app's)
    "check_map_connectivity",    # COMPUTE_ONLY: which of a plan's areas the robot can't reach, before a start (#229)
}
# Requests that are not named get_/read_ but only make the robot compute and answer (nothing on it changes). Each one is
# listed here by name, so the read-only test still catches anything else.
# check_map_connectivity only answers which of the ids it is given are disconnected or invalid: the app sends it before
# every start, and it is on Yarbo's own read-only set ([static read], docs/dev/protocol.md).
# preview_plan_path: the app sends no follow-up command for it [static read] (app 3.20.2). That the robot only
# computes is **inferred**: a docked robot stayed docked and idle once, and the command is in Yarbo's own read-only set
# (which also holds commands that are not reads, so that supports it without proving it). Whether it leaves state on the
# robot is open (protocol.md → Plan preview); the panel holds it back while a plan runs (main.plan_preview).
COMPUTE_ONLY = frozenset({"preview_snowbot_area_path", "preview_plan_path", "check_map_connectivity"})


class ReadOnlyViolation(Exception):
    """Raised for any attempt to publish something other than a read request."""


def check_read_only(cmd: str) -> None:
    if cmd not in READ_ONLY_COMMANDS:
        raise ReadOnlyViolation(f"refusing to publish {cmd!r}: only read requests are allowed")


def check_command(cmd: str) -> None:
    """A command the panel may send: a run command or a captured write. cmd_vel never."""
    from . import control, mapwrite          # imported here: both modules sit above this one
    if cmd in control.HARD_BLOCKED or cmd not in (set(control.CATALOGUE) | set(mapwrite.WRITE_COMMANDS)):
        raise ReadOnlyViolation(f"refusing to publish {cmd!r}: not a run command or a captured write")
