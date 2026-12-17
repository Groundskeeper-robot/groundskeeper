"""The recorder: listens to the robot, keeps the latest state, writes telemetry, runs, map versions and events.

Polling policy (read requests only):
* community_yarbo and the phone app already ask for get_device_msg often; their replies arrive on
  data_feedback and we consume them passively.
* We only ask ourselves when the latest full snapshot is older than POLL_IDLE_S (or POLL_ACTIVE_S during a run).
* Map, plans, GPS reference and low-confidence config are read on start and every MAP_REFRESH_S.
* Wi-Fi survey (Settings → Yarbo account, off by default): get_wifi_list every WIFI_POLL_S while a run is moving. It
  is a ~4 s scan on the robot, so "next" (one run, then off by itself) comes first, to check the link stays healthy
  while it scans.
"""
import asyncio
from collections import deque
from collections.abc import Callable
import copy
import hashlib
import json
import logging
import math
import statistics
import threading
import time
from pathlib import Path

from . import control, corrections, coverage, demo_robot, geo, planned as planned_mod, problems, scheduler, telemetry
from .commands import READ_ONLY_COMMANDS
from .edges import EdgeIndex
from .codec import decode_map, decode_any, locate_map, redact
from .conditions import ConditionsConfig, evaluate
from .config import Config
from .ha import HAPublisher, entities_from
from .imagery import Imagery
from .runs import (HELD, MOVING_SPEED, PAUSE_CAP_S, PROGRESSING, PlanStatus, RunDetector, RunStats, activity, activity_label,
                   app_drive, plan_under_way, PLAN_WAITS,
                   end_reason, is_moving, parse_plan_feedback, plan_flags_active, progressing)
from .runtime import FOUND_SN, found_sn, valid_sn
from .store import Store
from .tempest import TempestListener
from . import weather as weather_mod

log = logging.getLogger(__name__)

# Replies we already keep elsewhere (the snapshot and the decoded map), so they are not stored as raw replies.
SKIP_REPLIES = {"get_device_msg", "get_map"}
# A backup's map can come back under any of these reply topics (seen in the wild); it is stored as backup:{id}.
BACKUP_REPLIES = ("get_map_buckup_from_id", "get_map_backup_from_id", "get_map_backup", "map_backup")
SKIP_REPLIES |= set(BACKUP_REPLIES)
SWITCHES_STALE_S = 24 * 3600    # the app's Auto Schedule switches read longer ago than this are unknown
# Replies that change on every poll (signal strengths) are shown live but never versioned in the database. The route
# previews are computed answers, thousands of points each, so they are not versioned either.
VOLATILE_REPLIES = {"get_wifi_list", "get_connect_wifi_name", "get_plan_feedback", "preview_plan_path",
                    "preview_snowbot_area_path"}
# The app's own wait for a plan preview (protocol.md → Plan preview), and how many previews are kept.
PLAN_PREVIEW_WAIT_S = 90
PLAN_PREVIEWS_KEPT = 20
VOLATILE_REPLIES |= {"check_map_connectivity"}   # an answer about the areas asked, not the robot's state
# How often to ask for the running plan's progress while a plan is in progress (and soon after any state change).
PLAN_POLL_S = 60
PLAN_REPLIES_KEPT = 3     # full plan replies kept per run (see _keep_plan_reply)
PLAN_STEPS_KEPT = 60      # plan replies kept per run where the plan's state changed, paths left out (_keep_plan_step)
FLAG_HOLD_S = problems.OWN_MIN_S   # StateMSG.stuck counts as the robot saying it is stuck once held this long
# Joystick and keep-alive traffic would flood the capture table; their names are enough.
NOT_CAPTURED = {"cmd_vel", "heart_beat", "set_working_state"}
# A recording session ("Record an app edit", Map Studio → More) keeps everything except these high-rate streams,
# which are only counted. Replies to the panel's own periodic reads are skipped too (they are huge and not news).
SESSION_COUNT_ONLY = {("app", "cmd_vel"), ("app", "heart_beat"), ("app", "set_working_state"), ("device", "DeviceMSG"),
                      ("device", "heart_beat")}
PATROL_TOPIC = "patrol_feedback"    # the Smart Cover's patrol messages on device/ (#322; [static read], unproved)
SESSION_SKIP_REPLIES = {"get_device_msg", "get_map", "get_plan_feedback", "read_gps_ref", "read_all_plan",
                        "read_low_cfd_config", "get_wifi_list", "get_connect_wifi_name", "get_grid_map_mirror"}
SESSION_MAX_ENTRIES = 3000
SESSION_MAX_BYTES = 200_000     # per message
# The panel's own sends of these two are matched to their echoes one for one (Recorder.own_echo), not by a time window:
# the Cameras tile sends a keep-awake every 4 s, so any window longer than that would hide the phone app's own beats.
COUNTED_OWN = frozenset({"set_working_state", "smart_vision_control"})
OWN_ECHO_S = 5            # an echo of our own send is seen within this long of it (the other commands)
# How long a credit for an echo of COUNTED_OWN lasts before it counts as unmatched. Not measured yet: the panel logs
# what it sees (Recorder.own_echo_stats), and these err towards "the phone app" until it is.
OWN_ECHO_COUNTED_S = 1.5
OWN_TRUST_LATENCY_S = 0.3   # only a match this quick can be ours; a slower one is the app's
# Trusted only while EVERY one of the last OWN_TRUST_WINDOW credits was matched quickly: one miss withdraws it. With the
# panel's beats jittered (control.KEEP_AWAKE_JITTER_S), the app's beats cannot keep landing just after each of ours.
OWN_TRUST_WINDOW = 10
OWN_FRESH_S = 15          # no send of these for this long: the next one starts afresh (trust is earned again)
OWN_LOG_EVERY = 50        # log what the matching has seen every this many credits (for measuring the above)
# Sends that leave the kept plan previews alone: the keep-alive beats and camera-on, {"state": 1} every few seconds
# while an app is open. Any other command that is not a read (a map or settings write, a run command, driving) may
# change the route the robot would plan, so the kept previews go (Recorder._forget_plan_previews).
PREVIEW_KEEPING = COUNTED_OWN | {"heart_beat"}
# Commands that mean a person (phone app, another client) is steering the robot: a guard gives up its pause.
PEOPLE_COMMANDS = {"start_plan", "pause", "resume", "stop", "cmd_recharge", "cmd_vel"}
# While doing one of these the robot should be getting somewhere; standing still for minutes means it is stuck
# (seen while mowing: "mowing", wheels at 0, position frozen for minutes, and the robot's own stuck flag stayed 0).
# (PROGRESSING / progressing() live in runs.py; "planning route" is left out: it can stand still while it computes.)
STALL_RADIUS_M = 1.0
STALL_ALERT_S = 180       # progressing but within STALL_RADIUS_M this long = probably stuck
FIX_HOLD_S = 10           # after waiting for an RTK fix, the fix must hold this long before the wait is over
# Firmware update reports (device/ota_feedback, [static read] app 3.19.10, docs/dev/protocol.md). How often the robot
# reports progress is not known, so a progress report counts as an update in progress for this long. Progress is taken
# to run 0..100 (not confirmed): only a value strictly between the two is "in progress". `state` is kept as reported,
# its meanings are not known. deployment_id is never read: it may identify the robot or the account.
OTA_RECENT_S = 600
OTA_DONE = 100
OTA_VERSIONS_NOTED = 8    # versions whose events are remembered (a flapping report writes each line once)
STALL_GAP_S = 60          # a longer gap in the data starts a fresh comparison (no stall measured across an outage)
LOST_CONTACT_S = 120      # no data at all this long during a run = lost contact
_NO_HEAD = object()       # telemetry.get default: this message names no head
_NO_STOP = object()       # ...and this one carries no emergency stop state
POSES_KEPT = 64           # position samples kept for /api/stream's pose events (~1 a second while it moves)
POSE_RESET_S = 30         # nothing newer by the robot's clock this long: take the next sample anyway (its clock was set back)
WIFI_POLL_S = 30          # Wi-Fi survey: one scan this often while a run is moving
WIFI_MODES = ("off", "next", "on")    # off · next run only (then off by itself) · every run
WIFI_SAVE_S = 60          # the open run's survey counters are kept in the database this often (a restart loses no more)
WIFI_TEST_MIN_S = 600     # a "next run" survey with less moving time than this (a short drive) does not use up the test
WIFI_TIMEOUT_S = 120      # an ask unanswered this long counts as unanswered; only then is the next one sent
# While mowing the robot often takes 30-60 s to answer, and an ask sent after a 60 s timeout can be answered
# together with the old one (two answers a split second apart). So: a longer timeout, a repeat inside WIFI_DUP_S
# is dropped, and only an answer within WIFI_FRESH_S of our ask is placed on the map (later, the robot has moved on).
WIFI_FRESH_S = 12
WIFI_DUP_S = 3
WIFI_NEAR_S = 10          # a pause in the robot's messages starting this soon after an ask is put down to the scan
GAP_S = 3                 # no message from the robot this long (it sends ~2 a second) counts as a pause
WIFI_KEEP_DAYS = 90       # survey rows (they hold neighbours' network names) are deleted after this


BLADE_OFF_RPM = 100       # blades slower than this (both) are stopped; mowing they turn at a few thousand


def waiting_for_fix(t: dict) -> bool:
    """No RTK fix and the blades stopped: the robot holds still until its fix comes back. Blades the robot does not
    report (a snow head) do not count against it."""
    rtk = t.get("rtk_status")
    if rtk is None or int(rtk) == 4:
        return False
    rpms = [abs(v) for v in (t.get("blade_rpm_l"), t.get("blade_rpm_r")) if isinstance(v, (int, float))]
    return not rpms or max(rpms) < BLADE_OFF_RPM


SNOW_STALE_S = 60         # the same for a timed-out snow settings read (read_area_params, …)
DEADEND_STALE_S = 60      # a timed-out dead-end settings read may still be answered this long after
CONNECTIVITY_TIMEOUT_S = 15   # check_map_connectivity: the app waits 15 s for it ([static read], docs/dev/protocol.md)
CONNECTIVITY_STALE_S = 60     # a timed-out connectivity check may still be answered this long after
PLAN_JOIN_MAX_S = 36 * 3600   # a resume of the same plan session this long after the previous run still joins it
FIRMWARE_SETTLE_S = 60    # a new firmware version counts once it has been reported this long without a break



def _ids_key(ids) -> tuple | None:
    """A list of area ids as a sorted tuple, or None when it is not a list of whole numbers."""
    if not isinstance(ids, list) or not all(type(i) is int for i in ids):
        return None
    return tuple(sorted(set(ids)))


def connectivity_answer(reply, want: tuple) -> dict:
    """A check_map_connectivity reply as {"disconnected", "invalid"} (each a sorted list of the ids asked about), or
    {"unknown": why}. [static read] app 3.20.2: state 0 and `data.disconnected`, `data.invalid`, each a list of ids.
    Anything else fails closed: a refusal, a missing or malformed list, or an id that wasn't asked about (the answer is
    then someone else's). A refusal or an answer that can't be read is also marked "refused": the robot itself answered
    so, and asking again at once would most likely get the same (Ops lets previews reuse it for a while)."""
    if not isinstance(reply, dict) or reply.get("state") != 0:
        st = reply.get("state") if isinstance(reply, dict) else None
        msg = str(reply.get("msg") or "")[:80] if isinstance(reply, dict) else ""
        return {"unknown": f"the robot refused the check (state {st}{': ' + msg if msg else ''})", "refused": True}
    data = decode_any(reply.get("data"))
    out = {}
    for key in ("disconnected", "invalid"):
        got = _ids_key(data.get(key)) if isinstance(data, dict) else None
        if got is None:
            return {"unknown": "the robot's answer could not be read", "refused": True}
        if not set(got) <= set(want):
            return {"unknown": "the robot's answer names areas that were not asked about (another request's answer)"}
        out[key] = list(got)
    return out


def _finite(v):
    """v when it is a finite number, else None (bools are not numbers here)."""
    return v if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) else None


OBSTACLES_CMD = "get_grid_map_mirror"
OBSTACLES_KEPT = "obstacles_kept"   # store setting: the last good list, {sn, at, items}, one row replaced per read


def _int(v, default: int | None) -> int | None:
    """v when it is a whole number (never a bool), else the default."""
    return v if type(v) is int else default


def parse_obstacles(body) -> tuple[list[dict], str | None]:
    """The obstacles in a get_grid_map_mirror reply ({state, msg, data}) and the reply's error, if any. As the app
    reads it ([static read], docs/dev/protocol.md → Detected obstacles): `data` is a list of {id, state, area_id,
    label, range}; state, area_id and label default to 0, range to []; only an obstacle with at least 3 points is
    kept. An item without a whole-number id, or a point without finite x and y, is left out."""
    if not isinstance(body, dict):
        return [], "no reply"
    if body.get("state") != 0:
        return [], str(body.get("msg") or f"the robot answered state {body.get('state')}")
    data = decode_any(body.get("data"))
    if not isinstance(data, list):
        return [], "the reply holds no obstacle list"
    out = []
    for item in data:
        if not isinstance(item, dict) or _int(item.get("id"), None) is None:
            continue
        pts = [{"x": float(p["x"]), "y": float(p["y"])} for p in item.get("range") or []
               if isinstance(p, dict) and _finite(p.get("x")) is not None and _finite(p.get("y")) is not None]
        if len(pts) < 3:
            continue
        state = _int(item.get("state"), 0)
        out.append({"id": item["id"], "state": state, "on": state == 1, "area_id": _int(item.get("area_id"), 0),
                    "label": _int(item.get("label"), 0), "range": pts})
    return out, None


def _ota_text(v, limit: int) -> str | None:
    """A short printable string from a firmware update report, or None (anything but a non-empty string)."""
    if not isinstance(v, str):
        return None
    v = "".join(ch for ch in v[:limit * 4] if ch.isprintable()).strip()[:limit]     # never scan a huge string whole
    return v or None


class PlanPreviewRefused(Exception):
    """A plan preview that was not asked for now (a plan runs) or that the robot could not plan."""


class Recorder:
    sn: str | None = None            # the robot followed (set in __init__; a bare object made in a test has none)
    received, last_message_at = 0, 0.0
    # Bumped each time the kept plan previews go, and when another client last asked for one (preview_plan_path).
    _plan_preview_gen, _foreign_preview_at = 0, 0.0

    def __init__(self, cfg: Config, store: Store, imagery: Imagery, sn: str):
        self.cfg, self.store, self.imagery, self.sn = cfg, store, imagery, sn
        self.loop: asyncio.AbstractEventLoop | None = None
        self.queue: asyncio.Queue = asyncio.Queue()
        self.transport = None        # DEMO=1 only: the made-up robot (demo_robot.DemoTransport)
        self.link = None             # app.link.RobotLink, set by Ops: every read goes through the Yarbo cloud
        self.received = 0            # messages from the robot, and when the last one came
        self.last_message_at = 0.0
        self.reads_sent = 0
        self.foreign_cmds: dict[str, float] = {}   # PEOPLE_COMMANDS seen from other clients, by name
        self.app_stream_at = 0.0     # last unrequested DeviceMSG: the robot streams them only while the phone app is open
        self.on_sn: Callable[[str], None] | None = None  # told when the serial is found or changed (Ops follows)
        self._robot_lock = asyncio.Lock()
        self._map_wake = asyncio.Event()                 # read the map now (another robot), not at the next refresh
        self._state_sn = sn              # the robot the live state belongs to (what _restore loads is the kept one's)
        self.started_at = time.time()

        self.snapshot: dict = {}
        self.snapshot_at = 0.0          # last full get_device_msg reply
        # ADR 0009: the head as the last message that itself carried one named it, and when. The snapshot is merged,
        # so its head_type outlives the message it came in; the run rules read this pair instead.
        self.head_type, self.head_at = None, 0.0
        # The emergency stop the same way (#236): its value as the last message that carried it said, and when.
        self.stop_button, self.stop_at = None, 0.0
        # The robot's own settings (telemetry.DEVICE_SETTINGS: Sentry Mode, the child lock, sound...) the same way:
        # name -> (value, when the last message that carried it came). Sentry Mode is a start check (control).
        self.device: dict[str, tuple] = {}
        # ADR 0027: map drift (bit 53 of `bds`) the same way. Only some messages carry `bds`, so the last one counts.
        self.map_drift, self.drift_at = None, 0.0
        # #322: the Smart Cover's patrol messages (device/patrol_feedback, [static read] app 3.20.2) carry one key,
        # is_out_elec_fence. Untested on a robot: no patrol has been recorded. None = never reported.
        self.out_of_fence, self.fence_at = None, 0.0
        self.update_at = 0.0            # last update of any kind
        self.heartbeat: dict = {}
        self.heartbeat_at = 0.0
        self.ota: dict | None = None    # the latest firmware update report (_on_ota), None = none since start
        self.t: dict = {}               # flat values from the latest snapshot
        self.poses: deque = deque(maxlen=POSES_KEPT)   # position samples in the robot's pose order (see _note_pose)
        self.pose_seq = 0
        self._pose_rt: float | None = None      # the robot's time (odom_ts) of the newest sample kept
        self._pose_at = 0.0                     # when that sample arrived

        self.gps_ref: tuple[float, float] | None = None
        self.map_raw: dict | None = None
        self.map_geojson: dict | None = None
        self.map_fetched = 0.0
        self.plans: list = []
        self.cfd: dict | None = None
        self.robot_schedules: list | None = None   # the robot's own (app-made) schedules; None = not read yet
        self.snow_switches: dict | None = None     # the app's Auto Schedule switches (scheduler.snow_switches)
        self._switches_task: asyncio.Task | None = None
        self.no_charge_periods: list | None = None  # its no-charging periods (scheduler.no_charge_periods), None unread
        self._no_charge_seen = None                 # charging_status at the last poll (read the periods on entering 4)
        self.yard: dict | None = imagery.yard_meta

        self.detector = RunDetector(cfg.run_idle_end_s)
        self.run_id: int | None = None
        self.run_stats: RunStats | None = None
        self.run_started = 0.0
        self.run_head: int | None = None  # the head the open run was recorded with (a change ends the run)
        self.run_kind: str | None = None  # ADR 0028: "waypoint" / "follow" once the open run is seen to be one
        self._run_planned = False         # the open run has seen the robot's planning flag up (a plan's run)
        self.activity = "idle"            # runs.activity() of the latest snapshot
        self.activity_at = 0.0            # when it last changed
        self.plan: PlanStatus | None = None   # latest get_plan_feedback, parsed
        self.plan_at = 0.0
        self.run_plan: PlanStatus | None = None  # the last in-progress feedback seen during the open run
        self._plan_wait: int | None = None  # the named plan wait (PLAN_WAITS) last logged for the open run
        self._plan_asked = 0.0
        self._plan_due = False            # ask for plan status soon (state changed)
        self._plan_silent = False         # warned that the flags say "plan" but no plan reply comes
        self.foreign_cmd_at = 0.0         # last run command from anyone but this panel
        self.session: dict | None = None  # an "app edit" recording in progress
        self._stall_anchor: tuple[float, float, float] | None = None   # (x, y, since) while progressing
        self._stall_seen = 0.0
        self._stall_waiting = False       # waiting for an RTK fix (waiting_for_fix), until the fix holds FIX_HOLD_S
        self._fix_back_at: float | None = None   # when the fix came back during such a wait
        self.stalled_s = 0.0              # how long it has been "working" without getting anywhere
        self._flag_since: float | None = None   # StateMSG.stuck on, wheels stopped, since (robot message time)
        self._flag_seen: float | None = None    # the last message that said so
        self._plan_step_sig = None        # the last plan reply kept by _keep_plan_step

        self.last_row_at = 0.0
        self.last_raw_at = 0.0
        self.last_poll_at = 0.0
        self.firmware: dict = store.firmware_last()
        self._fw_pending: dict[str, tuple[str, float]] = {}   # component -> (new version, first seen) not yet settled
        self._corrections = corrections.GapTracker()          # RTK correction gaps, an event when each one ends
        self.replies: dict[str, dict] = {}     # latest data_feedback per topic, from anyone's request
        self._pending: dict[str, list[asyncio.Future]] = {}
        self._backup_lock = asyncio.Lock()
        self._pathway_lock = asyncio.Lock()
        self._no_charge_lock = asyncio.Lock()
        self._deadend_timeouts: list[float] = []      # reads of dead-end settings that timed out (a late answer may come)
        self._area_lock = asyncio.Lock()
        self._records_lock = asyncio.Lock()       # read_all_clean_area: replies match by topic, so one read at a time
        self._preview_lock = asyncio.Lock()
        self._plan_preview_lock = asyncio.Lock()  # preview_plan_path: one at a time (replies match by topic)
        self._plan_previews: dict[tuple, tuple[dict, float]] = {}   # (plan, percent, basis) -> (reply data, when)
        self._connectivity_lock = asyncio.Lock()     # check_map_connectivity: one at a time (replies match by topic)
        self._connectivity_late = 0.0                # when one last went unanswered (its answer may still come)
        self._connectivity_sent: deque = deque(maxlen=8)   # [time, ids, answered] of the panel's own checks
        self._connectivity_seen: deque = deque(maxlen=16)  # (time, ids) of every check seen asked on app/ (ours too)
        self._snow_lock = asyncio.Lock()
        self._obstacle_lock = asyncio.Lock()      # get_grid_map_mirror: one read at a time (replies match by topic)
        self._obstacles: dict | None = None       # its last good list, {sn, at, items}: kept in the store too
        self._obstacles_failed: dict | None = None   # the newest answer, when refused or odd: {sn, at, error}
        self._snow_timeouts: dict[str, list[float]] = {}   # per snow read: when one timed out (a late answer may come)
        self._sent: dict[str, float] = {}
        self._own_lock = threading.Lock()         # own_echo is called from the cloud thread and the event loop

        self.tempest: TempestListener | None = None      # made by apply_weather()
        self.conditions: dict | None = None
        self.ha_weather = weather_mod.HAWeather(self._ha_state)
        self.ha = HAPublisher(cfg.ha_url, cfg.ha_token)
        self._analysing: set[int] = set()
        self._edge_src: tuple | None = None       # (map_raw object, gps_ref) the index was built from
        self._edge_index: EdgeIndex | None = None
        self._signal_cache: dict = {}
        self.wifi_survey: dict | None = None      # the open run's survey counters (see _poll_wifi)
        self._wifi_asked = 0.0
        self._wifi_waiting: tuple | None = None   # (ts, x, y) of our unanswered get_wifi_list
        self._wifi_foreign_at = 0.0               # another client's get_wifi_list (its answer is not ours to time)
        self._wifi_answer_at = 0.0                # the last get_wifi_list answer (a repeat right after is dropped)
        self._robot_at = 0.0                      # the robot's last message of any kind (not our own echoes)
        self._run_summaries: dict = {}            # run_id -> ((rows, last ts, write_gen), problems summary)
        self._problem_lock = asyncio.Lock()

        self._restore()

    def _restore(self) -> None:
        ref = self.store.latest_version("gps_ref")
        if ref:
            self._set_ref(ref)
        raw = self.store.latest_version("map")
        if raw:
            self.map_raw = raw
            self.map_geojson = geo.map_to_geojson(raw, self.gps_ref)
        self.plans = (self.store.latest_version("plans") or {}).get("data", [])
        self.cfd = self.store.latest_version("cfd")
        for topic, item in self.store.latest_replies().items():
            self.replies[topic] = {"ts": item["changed"], "changed": item["changed"], "data": item["data"]}
        kept = self.store.setting(OBSTACLES_KEPT)
        self._obstacles = kept if isinstance(kept, dict) and isinstance(kept.get("items"), list) else None
        closed = self.store.close_orphan_runs()
        if closed:
            self.store.event("run_closed", f"{closed} run(s) left open by a previous process")
        redone = self.store.recompute_all_runs_once()
        if redone:
            self.store.event("runs_recomputed", f"totals of {redone} run(s) worked out again from their stored rows")
        self._settle_old_surveys(time.time())

    def _settle_old_surveys(self, now: float) -> None:
        """A surveyed run cut off by a restart and never joined again (it ended too long ago to be) still gets its
        report, from the counters kept with it, and they are then dropped."""
        for key in self.store.settings_like("wifi_survey_run:"):
            try:
                rid = int(key.split(":", 1)[1])
            except ValueError:
                self.store.delete_setting(key)
                continue
            run = self.store.run(rid)
            if run is None or (run.get("ended") and now - run["ended"] > PAUSE_CAP_S):
                self._finish_wifi_survey(rid)

    # -- plumbing ----------------------------------------------------------------------------------------------
    def _own(self) -> dict:
        """The matching state of COUNTED_OWN (created on first use: some tests build a bare Recorder). `beats`: our
        send times not yet matched, per command. `hist`: how each of our recent credits ended (True = matched quickly,
        False = expired unmatched), counted separately from the messages, so the app's beats cannot stand in for them.
        `lat`: the delays of recent quick matches, for measuring."""
        fresh = {"beats": {}, "hist": deque(maxlen=OWN_TRUST_WINDOW), "lat": deque(maxlen=50),
                 "slow": deque(maxlen=50), "trusted": False, "note": None, "was_lost": False, "last": 0.0, "n": 0}
        return self.__dict__.setdefault("_own_state", fresh)

    def _own_judge(self, st: dict) -> None:
        """Trusted only while every one of the last OWN_TRUST_WINDOW credits was matched quickly."""
        now = len(st["hist"]) == OWN_TRUST_WINDOW and all(st["hist"])
        if st["trusted"] and not now:
            st["trusted"], st["note"], st["was_lost"] = False, "lost", True
        elif now and not st["trusted"]:
            st["trusted"] = True
            if st["was_lost"]:
                st["was_lost"], st["note"] = False, "back"

    def _own_expire(self, st: dict, name: str, before: float) -> None:
        """Credits older than `before` were never matched by an echo: each one counts against the matching."""
        q = st["beats"].setdefault(name, deque(maxlen=16))
        while q and q[0] < before:
            q.popleft()
            st["hist"].append(False)
        self._own_judge(st)

    def own_echo_stats(self) -> dict:
        """What the matching has seen lately (logged when trust changes; for measuring the constants above)."""
        st = self.__dict__.get("_own_state")
        if not st:
            return {"trusted": False, "recent": [], "latency_ms": None}
        with self.__dict__.setdefault("_own_lock", threading.Lock()):
            lat, slow = sorted(st["lat"]), sorted(st["slow"])
            hist = list(st["hist"])

        def ms(xs):
            return None if not xs else {"n": len(xs), "median": round(statistics.median(xs) * 1000),
                                        "max": round(xs[-1] * 1000)}
        return {"trusted": st["trusted"], "recent": hist, "latency_ms": ms(lat), "slow_ms": ms(slow)}

    def _own_flush(self) -> None:
        """Say once that the matching was given up, or came back. Called on the event loop (never from the cloud thread:
        the store is not for it)."""
        st = self.__dict__.get("_own_state")
        if not st or not st["note"]:
            return
        with self.__dict__.setdefault("_own_lock", threading.Lock()):
            note, st["note"] = st["note"], None
        log.info("own-echo matching %s: %s", note, self.own_echo_stats())
        if note == "lost":
            self.store.event("cloud_echo_missing", "the panel's own commands are not all echoed back quickly, so the "
                             "panel's keep-awake and camera-on count as the phone app's while the cameras are open")
        elif note == "back":
            self.store.event("cloud_echo_seen", "the panel's own commands are echoed back again, so they no longer "
                             "count as the phone app's")

    def mark_sent(self, cmd: str) -> Callable[[], None]:
        """The panel is about to send `cmd` (RobotLink calls this before every send): its echo is ours. Returns an undo
        for a send that fails: it puts back what this call changed, including the credit of a COUNTED_OWN command."""
        now = time.time()
        before = self._sent.get(cmd)
        self._sent[cmd] = now
        self._forget_plan_previews(cmd)  # a write or run command of ours may change the route (not undone with it)
        was = after = None
        if cmd in COUNTED_OWN:
            with self.__dict__.setdefault("_own_lock", threading.Lock()):
                st = self._own()
                self._own_expire(st, cmd, now - OWN_ECHO_COUNTED_S)
                was = (st["last"], list(st["hist"]), st["trusted"])
                if now - st["last"] > OWN_FRESH_S:
                    # A new session: trust earned earlier says nothing about the cloud now, so it is earned again
                    # (quietly: this is not the cloud failing).
                    st["hist"].clear()
                    st["trusted"] = False
                    after = (list(st["hist"]), st["trusted"])
                st["last"] = now
                st["n"] += 1
                st["beats"].setdefault(cmd, deque(maxlen=16)).append(now)
                periodic = st["n"] % OWN_LOG_EVERY == 0
            if periodic:
                log.info("own-echo matching: %s", self.own_echo_stats())
            self._own_flush()

        def undo() -> None:
            if before is None:
                self._sent.pop(cmd, None)
            else:
                self._sent[cmd] = before
            if was is None:
                return
            with self._own_lock:
                q = st["beats"].get(cmd)
                if not q or now not in q:
                    return                    # an echo (or expiry) already took the credit: nothing of ours is left
                q.remove(now)
                st["n"] -= 1
                if st["last"] == now:         # no later send: the session clock goes back
                    st["last"] = was[0]
                if after is not None and (list(st["hist"]), st["trusted"]) == after:
                    st["hist"].clear()        # nothing has judged since: the trust the reset threw away comes back
                    st["hist"].extend(was[1])
                    st["trusted"] = was[2]
        return undo

    def own_echo(self, name: str, ts: float, data) -> bool:
        """Is the message `name` that arrived at `ts` the echo of something this panel sent? Decided once per message
        (ops decides for a cloud message and hands the verdict on; the recorder decides for the rest).

        Most commands: sent within the last OWN_ECHO_S. The keep-awake and camera-on (COUNTED_OWN): each of our sends is
        a credit for ONE echo, so the Yarbo app's own beats, arriving seconds after ours, still count as the app's. What
        we send is always {"state": 1}: anything else is never ours and takes no credit.

        It fails closed, towards "the phone app" (the interlock then reads "active"): a message is ours only while the
        matching is trusted, and it is trusted only while every one of our last OWN_TRUST_WINDOW credits was matched
        within OWN_TRUST_LATENCY_S. If the cloud stops echoing, our credits go unmatched (an app beat can take one only
        by landing just after ours, and the panel's jitter keeps that from repeating), so trust goes at the first miss.
        A quick match while untrusted is only a probe, and the message still counts as the app's."""
        if name not in COUNTED_OWN:
            return ts - self._sent.get(name, 0) < OWN_ECHO_S
        if not isinstance(data, dict) or not (type(data.get("state")) is int and data["state"] == 1):
            return False                          # undecodable, or not what we send: never ours, takes no credit
        with self.__dict__.setdefault("_own_lock", threading.Lock()):
            st = self._own()
            self._own_expire(st, name, ts - OWN_ECHO_COUNTED_S)
            q = st["beats"].setdefault(name, deque(maxlen=16))
            if not (q and q[0] <= ts):            # a credit recorded after the message arrived is not its echo
                return False
            if ts - q[0] > OWN_TRUST_LATENCY_S:   # too slow to be an echo: the app's; the credit is left to expire
                st["slow"].append(ts - q[0])      # (kept for measuring: a slow echo would show here)
                return False
            st["lat"].append(ts - q.popleft())
            st["hist"].append(True)
            self._own_judge(st)
            return st["trusted"]

    def _from_thread(self, topic: str, data, ts: float, ours: bool | None = None) -> None:
        """`ours`: the verdict the caller already reached (ops, for a cloud message), so it is decided once."""
        if self.loop:
            self.loop.call_soon_threadsafe(self.queue.put_nowait, (topic, data, ts, ours))

    async def run(self) -> None:
        self.loop = asyncio.get_running_loop()
        await self.apply_robot()
        await self.apply_weather()
        loops = [self._consume(), self._poll(), self._refresh_loop(), self._housekeeping(), self._conditions_loop(),
                 self._ha_loop(), self._ha_weather_loop()]
        if getattr(self.cfg, "demo", False):
            loops.append(self._demo_weather_loop())
        await asyncio.gather(*loops)

    async def _demo_weather_loop(self) -> None:
        """DEMO=1: made-up weather every 5 minutes, so the lawn conditions stay current (no Tempest, no HA)."""
        from .demo import weather_row
        while True:
            self.store.add_weather(weather_row(time.time()))
            self.evaluate_conditions()
            await asyncio.sleep(300)

    def can_read(self) -> bool:
        """A read can go out: the Yarbo cloud is connected (or the demo robot, in tests without Ops)."""
        if self.link is not None:
            return self.link.read_route() is not None
        return bool(self.transport and self.transport.connected)

    def _send_read(self, cmd: str, payload: dict | None = None) -> str | None:
        """Publish a read request through the link (the Yarbo cloud)."""
        if self.link is not None:
            route = self.link.read(cmd, payload)
        else:
            self.transport.request(cmd, payload)
            route = "demo"
        self.reads_sent += 1         # counted once it went
        return route

    async def request(self, cmd: str, timeout: float = 15, payload: dict | None = None, replies: tuple = ()):
        """Send a read request and wait for its data_feedback reply (on `cmd` or any of `replies`)."""
        if not self.can_read():
            raise ConnectionError(self.robot_status()["error"] or "the robot is not set up")
        fut = self.loop.create_future()
        names = (cmd, *replies)
        for n in names:
            self._pending.setdefault(n, []).append(fut)
        self._sent[cmd] = time.time()
        try:
            self._send_read(cmd, payload)
            return await asyncio.wait_for(fut, timeout)
        finally:
            for n in names:
                waiters = self._pending.get(n, [])
                if fut in waiters:
                    waiters.remove(fut)

    # -- map backups (the robot keeps its own; reading them is a plain read request) ---------------------------
    def backups(self) -> list[dict]:
        rep = (self.replies.get("get_all_map_backup") or {}).get("data") or \
            self.store.latest_version("reply:get_all_map_backup") or {}
        items = decode_any(rep.get("data")) if isinstance(rep, dict) else None
        fetched = {v["kind"].split(":", 1)[1]: v["fetched"] for v in self.store.versions_like("backup:%")}
        out = []
        for b in items if isinstance(items, list) else []:
            if isinstance(b, dict) and "id" in b:
                out.append({"id": b["id"], "name": b.get("name") or "", "timestamp": b.get("timestamp"),
                            "auto": bool(b.get("is_auto_backup")), "fetched": fetched.get(str(b["id"]))})
        return sorted(out, key=lambda b: b.get("timestamp") or 0, reverse=True)

    async def reload_map(self) -> dict:
        """A fresh get_map (used around map writes): stores a version if it changed and updates the live map."""
        reply = await self.request("get_map", timeout=30)
        raw = decode_map(reply.get("data"))
        self.store.save_version("map", raw)
        self.map_raw = raw
        self.map_geojson = geo.map_to_geojson(raw, self.gps_ref)
        self.map_fetched = time.time()
        return raw

    async def read_area_records(self, timeout: float = 15) -> dict:
        """{id: full area record} from read_all_clean_area (the robot's own copy, incl. keys get_map leaves out).
        Serialised: replies are matched by topic only, so two reads in flight would share one answer."""
        async with self._records_lock:
            reply = await self.request("read_all_clean_area", timeout=timeout)
        data = reply.get("data")
        items = data.get("data") if isinstance(data, dict) else data
        if reply.get("state") != 0 or not isinstance(items, list):
            raise ValueError(f"no area records (state {reply.get('state')}: {reply.get('msg')})")
        return {a["id"]: a for a in items if isinstance(a, dict) and isinstance(a.get("id"), int)}

    async def request_area_params(self, aid: int) -> dict:
        """The raw reply to read_mower_area_params. Replies are matched by topic only, so these reads are serialised
        (the settings editor and a backup restore both make them)."""
        async with self._area_lock:
            return await self.request("read_mower_area_params", timeout=10, payload={"id": int(aid)})

    async def request_snow_params(self, cmd: str, fid: int) -> dict:
        """The reply to one of the snow blower's settings reads (app.snowsettings.READS), which the app waits 15 s for.
        Serialised, and replies are matched by topic only, so as with read_deadend_params: an answer with id 0 (the
        robot's defaults) can't say which feature it is for, and while an earlier read of the same command timed out
        within SNOW_STALE_S (its answer, or the phone app's, may still come), an answer that isn't for this id is
        dropped and the read asked again. Otherwise the reply is returned as it came; the caller checks it."""
        if cmd not in ("read_area_params", "read_pathway_params", "read_sidewalk_params", "read_sam_area_params",
                       "read_sam_pathway_params"):        # the Smart Cover's reads: the same id-0 answer inferred (#321)
            raise ValueError(f"not a snow or Smart Cover settings read: {cmd}")
        async with self._snow_lock:
            for _ in range(3):
                try:
                    reply = await self.request(cmd, timeout=15, payload={"id": int(fid)})
                except asyncio.TimeoutError:
                    self._snow_timeouts.setdefault(cmd, []).append(time.time())
                    raise
                data = decode_any(reply.get("data")) if isinstance(reply, dict) else None
                if not isinstance(data, dict) or reply.get("state") != 0 or data.get("id") == int(fid):
                    return reply
                recent = [t for t in self._snow_timeouts.get(cmd, []) if time.time() - t < SNOW_STALE_S]
                self._snow_timeouts[cmd] = recent
                if not recent:
                    return reply
                recent.pop(0)                    # that was the late answer: one fewer outstanding
            raise ValueError(f"no answer that is clearly for id {fid}; try again")

    async def preview_area_path(self, payload: dict) -> dict | None:
        """The robot's planned route for an area outline with that area's saved mow settings: {path: [{x, y, phi}],
        total_time (s)}. The app asks for it while editing; it takes ~10 s for the big area. Serialised (replies match
        by topic only)."""
        async with self._preview_lock:
            reply = await self.request("preview_snowbot_area_path", timeout=60, payload=payload)
        data = decode_any(reply.get("data")) if isinstance(reply.get("data"), str) else reply.get("data")
        return data if reply.get("state") == 0 and isinstance(data, dict) else None

    def _plan_preview_basis(self, pid: int) -> str:
        """What a plan's preview depends on that the panel holds: the map, its reference, the plan's own record (its
        areas) and the head on. The area settings (edge laps, angle, speed) are not here: they are per area
        (read_mower_area_params), so any write clears the kept previews instead (_forget_plan_previews)."""
        plan = next((p for p in self.plans or [] if isinstance(p, dict) and p.get("id") == pid), None)
        blob = json.dumps([self.map_raw, self.gps_ref, plan, self.head_type], sort_keys=True, default=str)
        return hashlib.sha1(blob.encode()).hexdigest()

    def _forget_plan_previews(self, cmd: str) -> None:
        """`cmd` was sent (by the panel or another client): unless it is a read or a keep-alive beat
        (PREVIEW_KEEPING), it may change what the robot would plan (a setting, the map, the robot's position), so the
        kept plan previews go, and a preview being asked now is not kept either."""
        if cmd in READ_ONLY_COMMANDS or cmd in PREVIEW_KEEPING or cmd.startswith(("get_", "read_")):
            return
        self._plan_previews = {}
        self._plan_preview_gen += 1

    async def preview_plan_path(self, pid: int, percent: int = 0, check: Callable[[], str | None] | None = None,
                                fresh: bool = False) -> tuple[dict, float, bool]:
        """The robot's own route for a whole plan, driving between areas included, as the app's Preview asks for it
        (preview_plan_path {id, percent}; protocol.md → Plan preview). Returns the reply's data, when it was asked,
        and whether it came from the panel's copy: a preview is kept per plan, start point, plan record, map and head,
        and all of them go when a command that is not a read is sent, by the panel or another client. `fresh` asks the
        robot again whatever is kept. One request at a time, never repeated; `check` (why it may not be sent now, or
        None) is asked only when the robot would be. A reply is not kept when the kept previews went during the wait or
        another client asked for a preview then (its reply comes on the same topic). Raises PlanPreviewRefused for
        `check`'s reason or a planning error, ValueError for any other answer, TimeoutError after the app's wait."""
        async with self._plan_preview_lock:
            basis = self._plan_preview_basis(pid)
            key = (int(pid), int(percent), basis)
            kept = None if fresh else self._plan_previews.get(key)
            if kept is not None:
                return kept[0], kept[1], True
            why = check() if check else None
            if why:
                raise PlanPreviewRefused(why)
            at, gen = time.time(), self._plan_preview_gen
            reply = await self.request("preview_plan_path", timeout=PLAN_PREVIEW_WAIT_S,
                                       payload={"id": int(pid), "percent": int(percent)})
            data = decode_any(reply.get("data")) if isinstance(reply.get("data"), str) else reply.get("data")
            state = reply.get("state")
            if state == -5:                    # data.state is the planning error's code (the app shows its text)
                code = data.get("state") if isinstance(data, dict) else None
                raise PlanPreviewRefused(f"the robot could not plan it (planning error {code}"
                                         f"{': ' + str(reply['msg']) if reply.get('msg') else ''})")
            if state != 0 or not isinstance(data, dict):
                raise ValueError(f"no route (state {state}: {reply.get('msg') or 'no message'})")
            if data.get("planId") != pid:      # the official app's preview of another plan answers on the same topic
                raise ValueError(f"the answer was for plan {data.get('planId')}, not this one; try again")
            if gen != self._plan_preview_gen or self._foreign_preview_at >= at:
                return data, at, False         # shown, but something changed meanwhile or the reply may be theirs
            # This plan's previews for an older map or plan record go: they can never be asked for again.
            self._plan_previews = {k: v for k, v in self._plan_previews.items() if k[2] == basis or k[0] != pid}
            if len(self._plan_previews) >= PLAN_PREVIEWS_KEPT:
                self._plan_previews.pop(next(iter(self._plan_previews)))
            self._plan_previews[key] = (data, at)
            return data, at, False

    async def check_connectivity(self, ids: list) -> dict:
        """check_map_connectivity for a plan's area ids (#229; docs/dev/protocol.md): {"disconnected": [ids],
        "invalid": [ids]}, or {"unknown": why} when the answer can't be trusted. The robot only computes it.

        Serialised, as replies match by topic only. Nothing in the answer says which request it is for, so it counts as
        unknown (never as connected) while an earlier check that went unanswered may still be answered
        (CONNECTIVITY_STALE_S), when someone else (the Yarbo app) asked about other areas around the same time, and
        when it names an area that wasn't asked about. A refusal, a timeout or an answer that can't be read is unknown
        too.

        An ask that went out and took no answer, however it ended (a timeout, or the caller cancelled: a browser that
        went away, an assistant that gave up, a shutdown), leaves its answer still to come, so the next
        CONNECTIVITY_STALE_S count as unknown. Only a ConnectionError, which request() raises before anything is sent
        (no route, the cloud did not take it), leaves nothing to come."""
        want = _ids_key(ids)
        if not want:
            return {"unknown": "the plan names no areas to check"}
        async with self._connectivity_lock:
            if time.time() - self._connectivity_late < CONNECTIVITY_STALE_S:
                return {"unknown": "an earlier check went unanswered and its answer may still come; try again in a "
                                   "minute"}
            mine = [time.time(), want, False]           # when, which areas, answered
            self._connectivity_sent.append(mine)
            pending = True                              # its answer may still come, until taken or known never sent
            try:
                reply = await self.request("check_map_connectivity", timeout=CONNECTIVITY_TIMEOUT_S,
                                           payload={"ids": list(ids)})
                mine[2], pending = True, False
            except asyncio.TimeoutError:
                return {"unknown": f"no answer in {CONNECTIVITY_TIMEOUT_S} s"}
            except ConnectionError as exc:              # raised before the send: nothing went, nothing will come
                pending = False
                return {"unknown": f"could not ask the robot ({type(exc).__name__})"}
            except Exception as exc:
                return {"unknown": f"could not ask the robot ({type(exc).__name__})"}
            finally:
                if pending:                             # cancellation included (it is not an Exception)
                    self._connectivity_late = time.time()
            if self._other_connectivity_ask(want, mine[0] - CONNECTIVITY_TIMEOUT_S):
                return {"unknown": "the Yarbo app (or an earlier check left unanswered) asked about other areas at the "
                                   "same time; try again"}
        return connectivity_answer(reply, want)

    def connectivity_busy(self) -> bool:
        """A connectivity check is waiting for the robot (Ops' previews don't queue behind it)."""
        return self._connectivity_lock.locked()

    def _other_connectivity_ask(self, want: tuple, since: float) -> bool:
        """Did anyone else ask check_map_connectivity about other areas since `since`? Its answer could be the one
        taken for ours. An ask about the same areas gets the same answer. The echo of one of the panel's own earlier
        asks is left out only when that ask took its answer: one that went unanswered may be what answered this one."""
        for ts, ids in self._connectivity_seen:
            if ts < since or ids == want:
                continue
            if not any(ids == ask and done and abs(ts - at) < OWN_ECHO_S for at, ask, done in self._connectivity_sent):
                return True
        return False

    async def read_area_params(self, aid: int) -> dict | None:
        """One area's mowing settings; id 0 in them means never saved (the robot's defaults)."""
        reply = await self.request_area_params(aid)
        data = reply.get("data")
        return data if reply.get("state") == 0 and isinstance(data, dict) else None

    async def reload_plans(self) -> list:
        """A fresh read_all_plan, kept as the current plans (and a version when they changed)."""
        reply = await self.request("read_all_plan")
        if not isinstance(reply.get("data"), dict):
            raise ValueError("the robot returned no plan list")
        self.plans = reply["data"].get("data") or []
        self.store.save_version("plans", reply["data"])
        return self.plans

    async def read_deadend_params(self, did: int) -> dict | None:
        """One dead end's settings. Serialised with the pathway reads (replies are matched by topic). The robot answers
        id 0 for a dead end whose settings were never saved (its defaults), so an id-0 answer cannot say which dead
        end it is for: while an earlier read that timed out may still be answering (DEADEND_STALE_S), an id-0 or
        other-id answer is dropped and the read asked again. Only an answer carrying this id is unambiguous."""
        async with self._pathway_lock:
            for _ in range(3):
                try:
                    reply = await self.request("read_deadend_params", timeout=10, payload={"id": int(did)})
                except asyncio.TimeoutError:
                    self._deadend_timeouts.append(time.time())
                    raise
                data = reply.get("data")
                if reply.get("state") != 0 or not isinstance(data, dict):
                    return None
                if data.get("id") == int(did):
                    return data
                recent = [t for t in self._deadend_timeouts if time.time() - t < DEADEND_STALE_S]
                self._deadend_timeouts = recent
                if data.get("id") == 0 and not recent:
                    return data
                if recent:
                    self._deadend_timeouts.pop(0)          # that was the late answer: one fewer outstanding
                    continue
                raise ValueError(f"the robot answered for dead end {data.get('id')} instead of {did}; try again")
            raise ValueError(f"no unambiguous answer for dead end {did}; try again")

    async def read_pathway_params(self, pid: int) -> dict | None:
        """One pathway's settings. Replies are matched by topic only, so reads are serialised and a reply that
        carries another pathway's id (a late answer to an earlier read) is refused rather than trusted."""
        async with self._pathway_lock:
            reply = await self.request("read_mower_pathway_params", timeout=10, payload={"id": int(pid)})
        data = reply.get("data")
        if reply.get("state") != 0 or not isinstance(data, dict):
            return None
        if data.get("id") != int(pid):
            raise ValueError(f"the robot answered for pathway {data.get('id')} instead of {pid}; try again")
        return data

    async def read_no_charge_periods(self, timeout: float = 15, strict: bool = False) -> list | None:
        """Read the robot's no-charging periods (#246), at each map refresh, when charging_status turns 4, and around
        a period write (app/nocharge.py). Serialised: replies are matched by topic only. No reply or an unusable one
        keeps what was known, and returns it, or None when `strict` (a write must compare what the robot says now)."""
        async with self._no_charge_lock:
            try:
                found = scheduler.no_charge_periods(await self.request("read_no_charge_period", timeout=timeout))
            except asyncio.TimeoutError:
                log.info("read_no_charge_period: no reply")
                return None if strict else self.no_charge_periods
        if found is not None:
            self.no_charge_periods = found
        return found if strict else self.no_charge_periods

    def _read_on_no_charge(self) -> asyncio.Task | None:
        """On entering charging_status 4 (a no-charging period) read the periods once, so Live can say when it ends."""
        code, task = telemetry.whole_number(self.t.get("charging")), None
        if code == 4 and self._no_charge_seen != 4 and not self._no_charge_lock.locked():
            task = self.loop.create_task(self._read_no_charge_quietly())
        self._no_charge_seen = code
        return task

    async def _read_no_charge_quietly(self) -> None:
        try:
            await self.read_no_charge_periods()
        except Exception as exc:
            log.info("read_no_charge_period failed: %s", type(exc).__name__)

    async def refresh_backups(self) -> list[dict]:
        await self.request("get_all_map_backup", timeout=10)
        await asyncio.sleep(0)  # let _handle store the reply first
        return self.backups()

    # -- detected obstacles (get_grid_map_mirror; §7.3) ---------------------------------------------------------------
    def obstacles_reading(self) -> bool:
        return self._obstacle_lock.locked()

    async def read_obstacles(self) -> dict:
        """Ask the robot for the obstacles it detected, once, when someone presses Refresh (never on a timer: no
        capture of this read yet). One at a time, 15 s as the app waits; replies match by topic only, so an answer to
        the phone app's own read is kept the same way. Returns obstacles()."""
        async with self._obstacle_lock:
            await self.request(OBSTACLES_CMD, timeout=15)
        await asyncio.sleep(0)       # let _handle keep the reply first
        return self.obstacles()

    def _on_obstacles(self, sn: str, reply: dict, ts: float) -> None:
        """Keep an answer to get_grid_map_mirror (anyone's: replies match by topic). A good list replaces the kept
        one, in memory and in the store, with the serial of the robot that sent it and the answer's time; a refused or
        odd answer is noted beside it and never replaces it."""
        items, error = parse_obstacles(reply)
        if error:
            self._obstacles_failed = {"sn": sn, "at": ts, "error": error}
            return
        self._obstacles, self._obstacles_failed = {"sn": sn, "at": ts, "items": items}, None
        self.store.set_setting(OBSTACLES_KEPT, self._obstacles)

    def obstacles(self) -> dict:
        """The last good list get_grid_map_mirror gave the panel, as polygons on the map, and the newest answer's
        error with its time when that one was refused or odd (the list stays). Kept in the store with the robot's
        serial, so it outlives a restart (_restore) and never stands for another robot: a list or an error from
        another serial is ignored, after a restart too (_forget_robot_state clears memory only). Asks the robot
        nothing."""
        def mine(d):
            return d if isinstance(d, dict) and self.sn and d.get("sn") == self.sn else None
        kept, failed = mine(self._obstacles), mine(self._obstacles_failed)
        fc = geo.obstacles_to_geojson(kept["items"] if kept else [], self.map_raw or {}, self.gps_ref)
        return {"read_at": kept["at"] if kept else None, "error": failed["error"] if failed else None,
                "error_at": failed["at"] if failed else None, "reading": self.obstacles_reading(), "geojson": fc,
                "count": len(fc["features"]), "on": sum(1 for f in fc["features"] if f["properties"]["on"])}

    async def fetch_backup(self, bid: int) -> dict:
        async with self._backup_lock:
            reply = await self.request("get_map_buckup_from_id", timeout=40, payload={"id": int(bid)},
                                       replies=BACKUP_REPLIES[1:])
        raw = locate_map(reply.get("data"))
        if raw is None:
            raise ValueError(f"backup {bid}: no map in the reply (state {reply.get('state')}: {reply.get('msg')})")
        self.store.save_version(f"backup:{int(bid)}", raw)
        return raw

    # -- message handling --------------------------------------------------------------------------------------
    async def _consume(self) -> None:
        while True:
            topic, data, ts, ours = await self.queue.get()
            try:
                self._handle(topic, data, ts, ours)
            except Exception:
                log.exception("failed to handle %s", topic)

    def _handle(self, topic: str, data, ts: float, ours: bool | None = None) -> None:
        parts = topic.split("/", 3)
        if len(parts) < 4:
            return
        if self.sn and parts[1] != self.sn:
            return                       # another robot's (queued before a switch): never this one's state or reply
        self.received += 1               # counted here, for the robot followed
        channel, name = parts[2], parts[3]
        if channel == "device":
            self.last_message_at = ts    # robot_status "heard": the robot itself, not an echo of a request on app/
        if channel == "app":
            if ours is None:
                ours = self.own_echo(name, ts, data)          # decided here, once, for the session record and below
            self._own_flush()
            if name == "check_map_connectivity":
                self._connectivity_seen.append((ts, _ids_key(data.get("ids") if isinstance(data, dict) else None)))
        if self.session and not self.session.get("ended"):
            self._session_record(channel, name, data, ts, ours)
        if channel == "device":
            self._robot_heard(ts)
        if channel == "device" and name == "data_feedback" and isinstance(data, dict):
            reply_to = data.get("topic")
            for fut in self._pending.pop(reply_to, []):
                if not fut.done():
                    fut.set_result(data)
            if reply_to == "get_device_msg" and isinstance(data.get("data"), dict):
                self._ingest(data["data"], ts, full=True)
            if reply_to == "get_wifi_list":
                self._on_wifi(data, ts)
            if reply_to == "get_plan_feedback":
                self._on_plan(parse_plan_feedback(data), ts)
                if self.run_id is not None:
                    self._keep_plan_step(data, ts)
                if self.run_id is not None and data.get("state") == 0 and isinstance(data.get("data"), dict):
                    self._keep_plan_reply(data["data"], ts)
                    self._keep_plan_paths(data["data"], ts)
            elif isinstance(reply_to, str) and reply_to not in SKIP_REPLIES:
                body = {"state": data.get("state"), "msg": data.get("msg"), "data": data.get("data")}
                changed = reply_to not in VOLATILE_REPLIES and self.store.save_version(f"reply:{reply_to}", redact(body))
                previous = self.replies.get(reply_to, {})
                self.replies[reply_to] = {"ts": ts, "changed": ts if changed else previous.get("changed", ts),
                                          "data": body}
            if reply_to == OBSTACLES_CMD:
                self._on_obstacles(parts[1], data, ts)
        elif channel == "device" and name == "DeviceMSG" and isinstance(data, dict):
            # The robot streams these only while the phone app is connected; the panel's own reads come back on
            # data_feedback, never here. Every one counts (the demo robot's aside): if one were ever caused by the
            # panel's own read, the result is "app open", which blocks automatic starts - the safe direction.
            if not getattr(self.cfg, "demo", False):
                self.app_stream_at = ts
            self._ingest(data, ts, full=False)
        elif channel == "device" and name == "heart_beat" and isinstance(data, dict):
            self.heartbeat, self.heartbeat_at = data, ts
        elif channel == "device" and name == "ota_feedback":
            self._on_ota(data, ts)
        elif channel == "device" and name == PATROL_TOPIC:
            self._on_patrol(data, ts)
        elif channel == "app":
            if not ours and name in PEOPLE_COMMANDS:
                self.foreign_cmd_at = ts
                self.foreign_cmds[name] = ts     # by command: a late echo of the panel's own is told apart
            if not ours and name == "get_wifi_list":
                self._wifi_foreign_at = ts
            if not ours:
                if name == "preview_plan_path":
                    self._foreign_preview_at = ts       # its reply comes on the same topic as ours
                self._forget_plan_previews(name)        # another client's write or run command
            safe = json.dumps(redact(data))                 # never keep another client's secrets
            if not ours and self.store.command_seen(name, ts, safe[:300]):
                self.store.event("new_command_seen", f"another client sent {name} {safe[:200]}")
            if not ours and not name.startswith(("get_", "read_")) and name not in NOT_CAPTURED:
                self.store.add_capture(name, ts, safe)

    def _on_patrol(self, data, ts: float) -> None:
        """A patrol message (#322): `is_out_elec_fence` true or false, as the app reads it. Anything else in it, or a
        value that is not a bool, changes nothing. Ops notifies on leaving and on coming back (_check_fence), and the
        notification is the event: logged once, never twice."""
        data = decode_any(data)
        out = data.get("is_out_elec_fence") if isinstance(data, dict) else None
        if not isinstance(out, bool):
            return
        self.out_of_fence, self.fence_at = out, ts

    def _ingest(self, snap: dict, ts: float, full: bool) -> None:
        telemetry.deep_merge(self.snapshot, snap)
        self.update_at = ts
        head = telemetry.get(snap, "HeadMsg.head_type", _NO_HEAD)
        if head is not _NO_HEAD:         # anything but a whole number is no head type at all (ADR 0009: fail closed)
            self.head_type, self.head_at = (head if type(head) is int else None), ts
        stop = telemetry.get(snap, telemetry.STOP_BUTTON_PATH, _NO_STOP)
        if stop is not _NO_STOP:        # a value that is not a whole number is no value (unknown, never off)
            self.stop_button, self.stop_at = telemetry.whole_number(stop), ts
        for name, value in telemetry.device_settings(snap).items():
            self.device[name] = (value, ts)
        drift = telemetry.map_drift(snap)
        if drift is not telemetry._NO_BDS:
            if drift and not self.map_drift and self.drift_at:
                self.store.event("map_drift", "the robot reports map drift (correct it in the Yarbo app)")
            self.map_drift, self.drift_at = drift, ts
        if full:
            self.snapshot_at = ts
        t = telemetry.extract(self.snapshot)
        if t.get("x") is not None and t.get("y") is not None and self.gps_ref:
            t["lon"], t["lat"] = geo.to_lonlat(self.gps_ref, t["x"], t["y"])
        elif t.get("rtk_lat") and t.get("rtk_lon"):
            t["lon"], t["lat"] = t["rtk_lon"], t["rtk_lat"]
        self.t = t
        if isinstance(snap.get("CombinedOdom"), dict):
            self._note_pose(t, ts, telemetry.extract({"CombinedOdom": snap["CombinedOdom"]}).get("odom_ts"))
        self._track_firmware(ts)
        self._track_run(ts, t)
        # Only an update that carries the age: a partial one keeps the last age while the clock moves on.
        gap = self._corrections.feed(ts, t) if "rtcm_age" in snap else None
        if gap:
            self.store.event("rtk_corrections_gap", corrections.describe(gap))

        # ~1 s rows while it moves; parked mid-plan (paused, charging break) one row every 10 s is plenty.
        every = (10 if self.activity in HELD and not is_moving(t) else 0.9) if self.run_id else self.cfg.poll_idle_s
        due = ts - self.last_row_at >= every
        if due:
            row = {k: v for k, v in t.items() if k != "cell_temps"}
            row["ts"], row["run_id"] = ts, self.run_id
            self.store.add_telemetry(row)
            self.last_row_at = ts
        if full and ts - self.last_raw_at >= self.cfg.raw_every_s:
            self.store.add_raw(ts, self.snapshot)
            self.last_raw_at = ts

    def _note_pose(self, t: dict, ts: float, rt: float | None) -> None:
        """Keep a position sample for the 3D robot and Follow (/api/stream's pose events). After a long dropout the
        robot sends a backlog of old poses mixed with new ones, so a sample not newer by the robot's own clock
        (rt: this message's own odom_ts, not the merged snapshot's) than the newest kept is dropped: drawn, it
        would send the robot back on a detour. The same time again is the same pose. An older one is taken after
        POSE_RESET_S without anything newer (the robot's clock was set back). Samples without a time are kept in
        arrival order. A lon or lat that is not a finite number is no position; a non-finite tilt, speed or heading is
        kept as null (#177: NaN and infinity are not JSON, and /api/stream's pose event would not parse)."""
        if _finite(t.get("lon")) is None or _finite(t.get("lat")) is None:
            return
        last = self._pose_rt
        if rt is not None and last is not None and (rt == last or rt < last and ts - self._pose_at < POSE_RESET_S):
            return
        if rt is not None:
            self._pose_rt = rt
        self._pose_at = ts
        self.pose_seq += 1
        sp = [v for v in (_finite(t.get("speed_l")), _finite(t.get("speed_r"))) if v is not None]
        self.poses.append({"seq": self.pose_seq, "t": rt, "lon": t["lon"], "lat": t["lat"],
                           "heading": telemetry.heading_deg(_finite(t.get("phi"))), "pitch": _finite(t.get("pitch")),
                           "roll": _finite(t.get("roll")), "speed": round(sum(sp) / len(sp), 3) if sp else None})

    def poses_since(self, seq: int) -> list[dict]:
        """The kept position samples after `seq` (pose_seq when the caller last looked), oldest first."""
        return [p for p in self.poses if p["seq"] > seq]

    # -- "record an app edit": learn a command by doing it once in the Yarbo app ----------------------------------
    def _session_record(self, channel: str, name: str, data, ts: float, ours: bool | None = None) -> None:
        s = self.session
        if ts > s["until"]:
            return
        key = f"{channel}/{name}"
        s["counts"][key] = s["counts"].get(key, 0) + 1
        if (channel, name) in SESSION_COUNT_ONLY:
            return
        if channel == "device" and name == "data_feedback" and isinstance(data, dict):
            reply_to = data.get("topic")
            if reply_to in SESSION_SKIP_REPLIES and ts - self._sent.get(reply_to, 0) < 5:
                return                                  # our own read, answered
            key = f"reply/{reply_to}"
        if channel == "app" and (self.own_echo(name, ts, data) if ours is None else ours):
            return                                      # our own request
        if len(s["entries"]) >= SESSION_MAX_ENTRIES:
            s["dropped"] += 1
            return
        data = redact(data)
        text = json.dumps(data, default=str)
        s["entries"].append({"ts": ts, "key": key, "bytes": len(text),
                             "data": data if len(text) <= SESSION_MAX_BYTES else text[:SESSION_MAX_BYTES]})

    async def start_session(self, minutes: float = 30) -> dict:
        if self.session and not self.session.get("ended"):
            return self.session_view()
        now = time.time()
        before = await self.reload_map()
        params = {}
        for a in before.get("areas") or []:                 # the baseline the app's settings saves are compared with
            try:
                p = await self.read_area_params(a["id"])
            except Exception:
                p = None
            if p is not None:
                params[a["id"]] = p
        self.session = {"id": int(now), "started": now, "until": now + minutes * 60, "counts": {}, "entries": [],
                        "dropped": 0, "map_before": copy.deepcopy(before), "params_before": params}
        self.store.event("app_edit_recording", f"recording app commands and robot messages for {minutes:g} min")
        return self.session_view()

    async def stop_session(self) -> dict:
        s = self.session
        if not s or s.get("ended"):
            return self.session_view()
        s["ended"] = time.time()
        try:
            after = await self.reload_map()
        except Exception as exc:
            after, s["map_error"] = None, str(exc)
        s["map_after"] = copy.deepcopy(after)
        if after is not None and self.gps_ref:
            from . import mapstudio
            d = mapstudio.diff(s["map_before"], after, self.gps_ref)
            s["map_changes"] = [{"what": what, "kind": r["kind"], "id": r["id"], "name": r.get("name"),
                                 "changes": r.get("changes")} for what in ("added", "removed", "changed") for r in d[what]]
        path = Path(self.cfg.data_dir) / "captures" / f"app-edit-{s['id']}.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(s, default=str))
        s["file"] = str(path)
        self.store.event("app_edit_recorded", f"{len(s['entries'])} messages kept; "
                         f"{len(s.get('map_changes') or [])} map change(s); saved to {path.name}")
        return self.session_view()

    def session_view(self) -> dict | None:
        s = self.session
        if not s:
            return None
        if not s.get("ended") and time.time() > s["until"] and self.loop:
            self.loop.create_task(self.stop_session())       # ran out of time
        keys: dict = {}
        for e in s["entries"]:
            keys[e["key"]] = keys.get(e["key"], 0) + 1
        from . import areasettings
        names = {a.get("id"): a.get("name") for a in (s.get("map_before") or {}).get("areas") or []}
        return {"id": s["id"], "started": s["started"], "until": s["until"], "ended": s.get("ended"),
                "kept": keys, "counted": s["counts"], "dropped": s["dropped"],
                "map_changes": s.get("map_changes"), "map_error": s.get("map_error"), "file": s.get("file"),
                "settings_changes": areasettings.settings_changes(s["entries"], s.get("params_before") or {}, names)}

    def _track_firmware(self, ts: float) -> None:
        """A component's version counts once the robot has reported it for FIRMWARE_SETTLE_S without a break: the
        chassis read 74.10.180 for ~15 s between two 2.1.46 readings once, and that was two
        firmware_changed events. A component never seen before is taken at once (nothing to compare with)."""
        pending = self._fw_pending
        for component, version in telemetry.firmware(self.snapshot).items():
            if self.firmware.get(component) == version:
                pending.pop(component, None)
                continue
            if component in self.firmware:
                first = pending.get(component)
                if first is None or first[0] != version:
                    pending[component] = (version, ts)
                    continue
                if ts - first[1] < FIRMWARE_SETTLE_S:
                    continue
                pending.pop(component)
                self.store.event("firmware_changed", f"{component}: {self.firmware[component]} -> {version}")
            self.store.firmware_add(component, version)
            self.firmware[component] = version

    def _on_ota(self, data, ts: float) -> None:
        """A firmware update report: keep the version, progress and state it carries, each as the last valid value
        (a field missing or not understood leaves the last one). A different version starts a new record, but not a
        new hold: the last in-progress report of any version holds starts (ota_in_progress) until its own record
        reports OTA_DONE or OTA_RECENT_S pass. Events, once per version per panel run (the
        latest OTA_VERSIONS_NOTED versions remembered): when it is first reported, when its progress first appears
        and when it reaches OTA_DONE, so a robot that flips between two versions does not flood Events."""
        if not isinstance(data, dict):
            return
        version = _ota_text(data.get("update_version"), 40)
        progress = _finite(data.get("progress"))
        raw_state = data.get("state")
        state = raw_state if type(raw_state) is int else _ota_text(raw_state, 20)
        o = self.ota
        if o is None or (version is not None and o["version"] is not None and version != o["version"]):
            o = self.ota = {"version": None, "progress": None, "progress_at": None, "state": None, "at": ts}
        o["at"] = ts
        if version is not None and o["version"] is None:
            o["version"] = version
            if "reported" not in self._ota_noted(version):
                self._ota_noted(version).add("reported")
                self.store.event("firmware_update_reported", f"the robot reports a firmware update to {version}")
        if state is not None:
            o["state"] = state
        if progress is None:
            return
        o["progress"], o["progress_at"] = progress, ts
        hold = self._ota_hold
        if 0 < progress < OTA_DONE:
            self._ota_hold = {"rec": o, "version": o["version"], "progress": progress, "at": ts}
        elif progress == OTA_DONE and hold is not None and (
                hold["rec"] is o or (hold["version"] is not None and hold["version"] == o["version"])):
            self._ota_hold = None                # the held update itself reports it finished
        # Any other progress (0, below 0, above OTA_DONE) leaves a hold as it is: its end is not known (fail closed).
        noted = self._ota_noted(o["version"])
        what = f"firmware update to {o['version']}" if o["version"] else "firmware update"
        if progress >= OTA_DONE and "end" not in noted:
            noted.update(("start", "end"))
            self.store.event("firmware_update_progress", f"{what}: {progress:g}%")
        elif "start" not in noted:
            noted.add("start")
            self.store.event("firmware_update_progress", f"{what} started: {progress:g}%")

    def _ota_noted(self, version: str | None) -> set:
        """Which events were written for this version (None: a report that named none), oldest versions forgotten."""
        seen = self.__dict__.setdefault("_ota_seen", {})
        if version not in seen:
            seen[version] = set()
            while len(seen) > OTA_VERSIONS_NOTED:
                seen.pop(next(iter(seen)))
        return seen[version]

    _ota_hold: dict | None = None    # the last in-progress report, of whichever version (see _on_ota)

    def ota_in_progress(self, now: float | None = None) -> dict | None:
        """The firmware update the robot last reported as under way (progress strictly between 0 and OTA_DONE),
        within OTA_RECENT_S, of whichever version; None otherwise. A report from the future (the server's clock went
        back) counts as recent: this only ever holds a start back."""
        hold = self._ota_hold
        now = time.time() if now is None else now
        if hold is None or now - hold["at"] >= OTA_RECENT_S:
            return None
        return {"version": hold["version"], "progress": hold["progress"]}

    def ota_view(self, now: float) -> dict | None:
        """The latest firmware update report for the status payload (never its deployment_id). in_progress: this
        report's own update is the one holding starts."""
        o = self.ota
        if not o:
            return None
        hold = self._ota_hold
        return {"version": o["version"], "progress": o["progress"], "state": o["state"], "at": o["at"],
                "progress_at": o["progress_at"],
                "in_progress": self.ota_in_progress(now) is not None and hold is not None and hold["rec"] is o}

    def plan_active(self, ts: float | None = None) -> bool | None:
        """Is a plan in progress? The robot's flags decide; a "no plan working" reply that is newer than the last
        state change overrides a flag left set (planning_paused can outlive a plan); with no flags at all a recent
        reply decides."""
        ts = ts or time.time()
        flags = plan_flags_active(self.t)
        if self.plan is not None and not self.plan.active and self.plan_at >= self.activity_at:
            return False
        if flags is None and self.plan is not None and ts - self.plan_at < 3 * PLAN_POLL_S:
            return self.plan.active
        return flags

    def _track_run(self, ts: float, t: dict) -> None:
        act = activity(t)
        if act != self.activity:
            if self.activity_at and {act, self.activity} & {"paused", "charging_break"}:
                head = t.get("head_type")
                self.store.event("activity", f"{activity_label(self.activity, head)} -> {activity_label(act, head)}")
            self.activity, self.activity_at, self._plan_due = act, ts, True
        self._track_stall(ts, t, act)
        self._track_flag(ts, t)
        if self._head_swapped():
            # A different head (or none) is a different job: the run so far ends here, and the next movement starts
            # a run of its own with the new head. Without this one run carried on through a swap from one head to
            # the next, recorded as the head it started with.
            self.detector.close()
            self._end_run("head changed")
        kind, planned = app_drive(t), plan_under_way(t)
        if self.run_id is not None and ((self.run_kind and planned) or (kind and self._run_planned)):
            # ADR 0028: a plan and a drive from the app are runs of their own. One that starts within the idle time
            # of the other ends that run here, so a mow is never kept in a drive's run or tagged as one.
            self.detector.close()
            self._end_run("a plan started" if planned else "a drive from the Yarbo app started")
        change = self.detector.update(ts, t, self.plan_active(ts))
        if change == "start":
            # The plan's name comes with its first plan reply (_on_plan). StateMSG.plan_msg is not a name: it is
            # the robot's status text ("Goal canceled ", a route error's advice, a snow head's NO_THROW_ZONE …).
            self.run_id = self.store.start_run(ts, t.get("head_type"), None)
            self.run_kind, self._run_planned = None, False
            self.run_stats, self.run_started, self.run_plan, self._plan_due = RunStats(), ts, None, True
            self._plan_wait = None
            head = t.get("head_type")
            self.run_head = head if type(head) is int else None
            self.store.event("run_started", f"run {self.run_id} ({telemetry.head_label(t.get('head_type'))})")
        if self.run_id is not None:
            self._run_planned = self._run_planned or planned
            if kind and self.run_kind is None and not self._run_planned:
                self.store.set_run_kind(self.run_id, kind)       # ADR 0028: the first kind seen sticks
                self.run_kind = kind
        if self.run_id is not None and self.run_stats is not None:
            if act not in HELD or is_moving(t):
                self.run_stats.add(t)
            elif t.get("error_code"):                      # parked: only an error still counts
                self.run_stats.max_error = max(self.run_stats.max_error, int(t["error_code"]))
        if change == "end" and self.run_id is not None:
            self._end_run(end_reason(t, self.run_stats, self.run_plan, self.detector.paused_out))

    def _head_swapped(self) -> bool:
        """Has a message named a head other than the open run's since the run started? Only a message that itself
        carried a head counts (ADR 0009: the merged snapshot keeps an old head), and only a whole number on both
        sides: a run recorded with no known head, or a report the panel can't read, ends nothing."""
        return (self.run_id is not None and self.run_stats is not None and self.run_head is not None
                and type(self.head_type) is int and self.head_at >= self.run_started
                and self.head_type != self.run_head)

    def _end_run(self, reason: str) -> None:
        self.store.end_run(self.run_id, max(self.detector.last_moving, self.run_started), reason, self.run_stats)
        self.store.event("run_ended", f"run {self.run_id}: {reason}, {self.run_stats.distance_m:.0f} m")
        finished = self.run_id
        self.run_id, self.run_stats, self.run_plan, self.run_head = None, None, None, None
        try:
            self._finish_wifi_survey(finished)
        except Exception:
            log.exception("Wi-Fi survey wrap-up failed")
        if self.loop:
            self.loop.create_task(self.analyze_run(finished))

    def _track_flag(self, ts: float, t: dict) -> None:
        """How long StateMSG.stuck has been on with the wheels stopped, by each message as it arrives (the alerts look
        only every 30 s). It comes on for a few seconds in normal work, so trouble() reports it held only past
        FLAG_HOLD_S (the run's problem areas use the same rule, app/problems.py OWN_MIN_S). A gap in the messages
        longer than STALL_GAP_S starts it again."""
        speeds = [abs(v) for v in (t.get("speed_l"), t.get("speed_r")) if isinstance(v, (int, float))]
        on = bool(t.get("stuck")) and max(speeds, default=0) <= MOVING_SPEED
        if on and self._flag_since is not None and ts - (self._flag_seen or ts) <= STALL_GAP_S:
            self._flag_seen = ts
        elif on:
            self._flag_since = self._flag_seen = ts
        else:
            self._flag_since = self._flag_seen = None

    def _track_stall(self, ts: float, t: dict, act: str) -> None:
        x, y = t.get("x"), t.get("y")
        if not progressing(t, act) or x is None or y is None:      # not on the dock either (it waits there)
            self._stall_anchor, self.stalled_s, self._stall_waiting, self._fix_back_at = None, 0.0, False, None
            return
        a, gap = self._stall_anchor, ts - self._stall_seen
        self._stall_seen = ts
        # Waiting for an RTK fix (waiting_for_fix) lasts until the fix has been back FIX_HOLD_S, so a fix that
        # flickers does not end the wait each time; then the clock restarts: the robot gets STALL_ALERT_S from then
        # to move before it counts as stuck.
        restart = False
        if waiting_for_fix(t):
            self._stall_waiting, self._fix_back_at = True, None
        elif self._stall_waiting:
            self._fix_back_at = self._fix_back_at or ts
            if ts - self._fix_back_at >= FIX_HOLD_S:
                self._stall_waiting, self._fix_back_at, restart = False, None, True
        if (a is None or gap > STALL_GAP_S or ((x - a[0]) ** 2 + (y - a[1]) ** 2) ** 0.5 > STALL_RADIUS_M
                or restart):
            self._stall_anchor, self.stalled_s = (x, y, ts), 0.0
        else:
            self.stalled_s = ts - a[2]

    def _keep_plan_reply(self, data: dict, ts: float) -> None:
        """The run's first full plan reply, to learn the robot's own plan from; again when the kept one carried no
        paths or was of another plan session and this one has paths (a run's first reply can be the week before's
        finished plan), at most PLAN_REPLIES_KEPT in all."""
        key = f"plan_feedback:{self.run_id}"
        kept = self.store.latest_version(key)
        old = (kept or {}).get("data") or {}
        if kept is None or (data.get("cleanPathProgress") and len(self.store.versions(key)) < PLAN_REPLIES_KEPT and (
                not old.get("cleanPathProgress") or planned_mod.reply_session(old) != planned_mod.reply_session(data))):
            self.store.save_version(key, {"ts": ts, "data": data})

    def _keep_plan_step(self, reply: dict, ts: float) -> None:
        """A plan reply whose state differs from the last one kept for the open run (the reply's state, the plan's
        state, the area or path being worked and its passes, the finished ids, runningState), with its paths left out: the plan's
        steps through the run, its last one included, so how a plan ended can be read afterwards (a sidewalk plan's
        progress can stay at 0 to the end; #132). At most PLAN_STEPS_KEPT a run (plan_step:<run>)."""
        data = reply.get("data") if isinstance(reply.get("data"), dict) else {}
        finished = tuple(sorted(f.get("id") for f in data.get("finishIds") or [] if isinstance(f, dict)
                                and isinstance(f.get("id"), int)))
        passes = tuple((i.get("id"), i.get("type")) for i in data.get("cleanPathProgress") or [] if isinstance(i, dict))
        sig = (self.run_id, reply.get("state"), data.get("state"), data.get("cleanAreaId"), finished,
               data.get("runningState"), passes)
        if sig == getattr(self, "_plan_step_sig", None):
            return
        key = f"plan_step:{self.run_id}"
        over = reply.get("state") != 0 or data.get("state") not in (1, 2, 3, 6)   # no plan, not working, done, error
        if len(self.store.versions(key)) >= PLAN_STEPS_KEPT + (5 if over else 0):   # room kept for how it ended
            return
        self._plan_step_sig = sig
        body = {k: v for k, v in data.items() if k != "cleanPathProgress"}
        body["cleanPathProgress"] = [{k: v for k, v in item.items() if k not in ("path", "path_slope")}
                                     for item in data.get("cleanPathProgress") or [] if isinstance(item, dict)]
        self.store.save_version(key, {"ts": ts, "state": reply.get("state"), "msg": reply.get("msg"), "data": body})

    def _keep_plan_paths(self, data: dict, ts: float) -> None:
        """The robot's path for each pass of each area of the plan (the edge, type 1, and the fill, type 0: see
        app/planned.py), the first time a reply carries it this run (a run's first reply can have none: the path appears
        once the robot starts the area), with where the robot stood on it (clean_index) and the plan session. Kept
        per run, area and pass for planned-vs-driven. Until 2026-10-19 only an area's first entry was kept
        (plan_path:<run>:<area>), so a run was compared with only part of its plan."""
        session = planned_mod.reply_session(data)
        for item in data.get("cleanPathProgress") or []:
            if not isinstance(item, dict) or not isinstance(item.get("id"), int):
                continue
            ptype = item["type"] if isinstance(item.get("type"), int) else None
            path = [p for p in item.get("path") or [] if isinstance(p, dict) and "x" in p and "y" in p]
            key = f"plan_path:{self.run_id}:{item['id']}:{ptype}"
            kept = self.store.latest_version(key) if len(path) >= 2 else {}
            if len(path) >= 2 and (kept is None or (session and kept.get("session") != session)):   # or a stale one
                self.store.save_version(key, {"ts": ts, "area_id": item["id"], "type": ptype, "session": session,
                                              "clean_index": item.get("clean_index"), "path": path})

    def _log_plan_wait(self, plan: PlanStatus) -> None:
        """A named plan wait (PLAN_WAITS: the auger or the chute) the open run's plan reports, as one event when it
        starts, for the run's page and Events. The plan is asked about once a minute while a run goes, so a short
        wait between two replies is not seen."""
        n = plan.running_state if plan.running_state in PLAN_WAITS else None
        if n is not None and n != self._plan_wait:
            self.store.event("plan_wait", f"{PLAN_WAITS[n][0]} (plan state {n})")
        self._plan_wait = n

    def _on_plan(self, plan: PlanStatus | None, ts: float) -> None:
        """A get_plan_feedback reply (ours or the phone app's). Tags the open run with its plan session, and joins it
        onto the previous run when that one was the same plan session (a resume after a pause or a charging break
        that outlasted the run, or a panel restart mid-plan), up to PLAN_JOIN_MAX_S after it. That was PAUSE_CAP_S,
        which a run closed by that very cap can never meet (its end is its last movement, PAUSE_CAP_S before it
        closed): a run paused one day and its resume the next morning stayed apart. Never on a reply
        that says the plan is (nearly) done: a new run's first reply can be the last plan's, finished (even the
        week before's), and must not pull the new run into that one."""
        if plan is None:
            return
        self.plan, self.plan_at = plan, ts
        if not plan.active or self.run_id is None or self.run_stats is None:
            self._plan_wait = None                   # the plan stopped: a wait after it is a new one
            return
        self.run_plan = plan
        self._log_plan_wait(plan)
        name = next((p.get("name") for p in self.plans
                     if isinstance(p, dict) and p.get("id") == plan.plan_id and isinstance(p.get("name"), str)), None)
        self.store.set_run_plan(self.run_id, plan.session, plan.progress_pct, name=name)
        if not plan.session:
            return
        prev = self.store.previous_run(self.run_id)
        if (prev and prev.get("plan_session") == plan.session and prev.get("ended")
                and self.run_started - prev["ended"] < PLAN_JOIN_MAX_S and not plan.complete
                and prev.get("end_reason") != "plan finished"
                and (None in (prev.get("head_type"), (self.store.run(self.run_id) or {}).get("head_type"))
                     or prev.get("head_type") == (self.store.run(self.run_id) or {}).get("head_type"))
                and (prev.get("plan_progress_pct") is None or plan.progress_pct is None
                     or plan.progress_pct + 1 >= prev["plan_progress_pct"])):   # progress never goes back in a session
            merged_from = self.run_id
            merged = self.store.merge_runs(prev["id"], self.run_id, reopen=True, from_stats=self.run_stats)
            if merged:
                self.store.event("run_joined", f"run {self.run_id} continues run {prev['id']} (same plan session)")
                last_xy = self.run_stats.last_xy
                self.run_id, self.run_started = prev["id"], prev["started"]
                if self.run_head is None and type(prev.get("head_type")) is int:
                    self.run_head = prev["head_type"]
                self.run_stats = RunStats.from_run(merged)
                self.run_stats.last_xy = last_xy
                self._join_survey(prev["id"], merged_from)

    # -- the robot (Settings → Yarbo account, else the environment) ------------------------------------------------
    async def apply_robot(self) -> dict:
        """Follow the serial the panel found before, so the cloud subscribes to that robot. With none kept yet, the
        cloud finds it on the Yarbo account (app/cloud.py). DEMO=1 starts the made-up robot instead."""
        async with self._robot_lock:
            if getattr(self.cfg, "demo", False):
                old, self.transport = self.transport, None
                if old:
                    await asyncio.to_thread(old.stop)    # joins the demo robot's thread: not on the loop
                return self._apply_demo_robot()
            self._follow(found_sn(self.store).get("sn"))   # with none kept yet, the cloud finds it on the account
            return self.robot_status()

    def _follow(self, sn: str | None) -> None:
        if sn and sn != self.sn:
            # Another robot's state, or state of unknown origin (restored at start with no serial kept), never stands
            # for this one.
            if self._state_sn != sn and (self._state_sn or self.map_raw is not None or self.snapshot):
                self._forget_robot_state()
            self.sn, self._state_sn = sn, sn
            if self.on_sn:
                self.on_sn(sn)

    def _forget_robot_state(self) -> None:
        """Another robot from now on: nothing the last one reported may stand for it. Its open run is closed, the
        checks before a command see no snapshot (unknown state blocks) until the new robot reports, and its map is
        read at once."""
        self.ota, self._ota_hold = None, None    # its firmware update is not the next robot's
        self.__dict__.pop("_ota_seen", None)
        if self.run_id is not None:
            finished, stats = self.run_id, self.run_stats or RunStats()
            self.store.end_run(finished, max(self.detector.last_moving, self.run_started), "robot changed", stats)
            self.store.event("run_ended", f"run {finished}: robot changed, {stats.distance_m:.0f} m")
            self.run_id, self.run_stats, self.run_plan = None, None, None
            try:
                self._finish_wifi_survey(finished)
            except Exception:
                log.exception("Wi-Fi survey wrap-up failed")
        self.wifi_survey, self._wifi_waiting = None, None
        self.replies = {}                # its map backups and Wi-Fi lists are not the next robot's
        self._obstacles, self._obstacles_failed = None, None   # nor its obstacles (the stored list carries its serial)
        self.snapshot, self.snapshot_at, self.update_at, self.t = {}, 0.0, 0.0, {}
        self.head_type, self.head_at = None, 0.0
        self.stop_button, self.stop_at = None, 0.0
        self.device = {}
        self.heartbeat, self.heartbeat_at = {}, 0.0
        self.poses.clear()
        self._pose_rt, self._pose_at = None, 0.0
        self.gps_ref, self.map_raw, self.map_geojson, self.map_fetched = None, None, None, 0.0
        self.plans, self.cfd, self.robot_schedules, self.snow_switches = [], None, None, None
        if self._switches_task is not None:          # a read in flight is the old robot's answer
            self._switches_task.cancel()
            self._switches_task = None
        self.plans, self.cfd, self.robot_schedules = [], None, None
        self._plan_previews = {}
        self.no_charge_periods, self._no_charge_seen = None, None
        self.activity, self.activity_at = "idle", 0.0
        self.plan, self.plan_at, self.run_plan = None, 0.0, None
        self.detector = RunDetector(self.cfg.run_idle_end_s)
        self.app_stream_at, self._stall_anchor = 0.0, None
        self.received, self.last_message_at = 0, 0.0     # nothing heard from the next robot yet
        self._map_wake.set()

    def wake_map(self) -> None:
        """Read the map now rather than at the next refresh."""
        self._map_wake.set()

    def forget_account_sn(self, sn: str) -> bool:
        """The signed-in Yarbo account has no robot with serial `sn`: forget it and its state; the cloud finds the
        robot on this account again. A serial kept since (another robot chosen meanwhile) is left alone. Returns False
        when it kept `sn` because the robot is mowing, True otherwise."""
        if self.sn == sn and (self.run_id or self.plan_active() is True):
            # It started mowing after the cloud's check: keep it (the guards must go on watching) and send the
            # cloud back to it.
            if self.on_sn:
                self.on_sn(sn)
            return False
        kept = found_sn(self.store)
        if kept.get("sn") == sn:
            self.store.delete_setting(FOUND_SN)
            self.store.event("robot_found", "robot serial forgotten: not on the signed-in Yarbo account")
        if self.sn == sn:
            self._forget_robot_state()
            self.sn, self._state_sn = None, None
        return True

    def keep_sn(self, sn: str, source: str = "account") -> bool:
        """Keep a found serial so a restart knows the robot without asking the account again. The Yarbo account is the
        only source now, so it replaces whatever was kept (an older install may have one from the robot's heart_beat,
        or typed in Settings). Returns whether `sn` is now the kept serial."""
        if getattr(self.cfg, "demo", False) or not valid_sn(sn):
            return False
        if found_sn(self.store) == {"sn": sn, "from": source}:
            return True
        self.store.set_setting(FOUND_SN, {"sn": sn, "from": source})
        self.store.event("robot_found", f"robot serial kept (from the {source.replace('_', ' ')})")   # no value
        return True

    def use_found_sn(self, sn: str, chosen: bool = True) -> bool:
        """The Yarbo account gave the serial: the one a person chose in Settings → Yarbo account (`chosen`), or the
        account's only robot, found by the cloud's own lookup. A lookup never replaces a robot already followed: a
        choice made while it ran wins. Never while a run is open: the new robot's telemetry would be recorded into
        the old robot's run."""
        if self.sn and self.sn != sn and (not chosen or self.run_id):
            return False
        if not self.keep_sn(sn, "account"):
            return False
        self._follow(sn)
        return True

    def _apply_demo_robot(self) -> dict:
        """DEMO=1: the made-up robot (app/demo_robot.py) instead of any broker. It carries on the mow the demo history
        left in progress (app/demo.py)."""
        sim, now = self.store.setting("demo_sim") or {}, time.time()
        at = sim.get("at", now)
        robot = demo_robot.DemoRobot(at, plan_id=sim.get("plan_id", 1), progress=sim.get("progress", 0.4),
                                     session_start=sim.get("session_start"),
                                     speed=getattr(self.cfg, "demo_speed", 1.0) or 1.0)
        robot.advance(now)
        if self.sn != demo_robot.DEMO_SN:
            self.sn = demo_robot.DEMO_SN
            if self.on_sn:
                self.on_sn(self.sn)
        self.transport = demo_robot.DemoTransport(self.sn, self._from_thread, robot)
        self.transport.start()
        self.store.event("recorder_started", f"demo robot {self.sn} (synthetic yard)")
        return self.robot_status()

    def robot_status(self) -> dict:
        """The way to the robot (the Yarbo cloud, or the demo robot): connected, what came in, and why not."""
        now, demo = time.time(), getattr(self.cfg, "demo", False)
        if self.link is not None:
            connected = self.link.read_route() is not None
            error = "" if connected else f"Yarbo cloud {getattr(self.link.cloud, 'state', 'not set up')}"
        else:
            connected = bool(self.transport and self.transport.connected)
            error = "" if connected else "not set up"
        if not self.sn and not demo:
            error = error or "waiting for the robot's serial"
        # The cloud can be up while the robot is not: "heard" needs a message from the robot itself lately (the panel
        # asks for its state every poll_idle_s, so twice that, and at least two minutes).
        window = max(120.0, 2 * float(getattr(self.cfg, "poll_idle_s", 60) or 60))
        heard = bool(connected and self.last_message_at and now - self.last_message_at < window)
        return {
            "connected": connected,      # a route to the robot is up (reads can go out)
            "heard": heard,              # and the robot itself has answered lately
            "via": "demo robot" if demo else "Yarbo cloud",
            "last_message_age_s": round(now - self.last_message_at, 1) if self.last_message_at else None,
            "received": self.received,
            "read_requests_sent": self.reads_sent,
            "error": error,
        }

    async def apply_weather(self) -> None:
        """Listen for the Tempest hub on the UDP port in effect (0 or unset = off); restarts the listener on a change."""
        if self.tempest:
            self.tempest.stop()
            self.tempest = None
        port = self.cfg.tempest_port
        if port:
            self.tempest = TempestListener(int(port), self._on_weather, self._on_weather_event,
                                           self.weather_config()["station"])
            await self.tempest.start()

    def weather_config(self) -> dict:
        return weather_mod.config(self.store.setting("weather_sources"))

    def tempest_age_s(self) -> float | None:
        t = self.tempest
        return time.time() - t.last_obs_at if t and t.last_obs_at else None

    def apply_weather_sources(self) -> None:
        """A changed station pick applies at once; source choices are read on every row."""
        if self.tempest:
            self.tempest.station = self.weather_config()["station"]
        self.evaluate_conditions()

    def apply_panel(self) -> None:
        self.detector.idle_end_s = self.cfg.run_idle_end_s

    # -- Wi-Fi survey: which networks the robot hears where, for the Signal map ----------------------------------
    def wifi_mode(self) -> str:
        mode = self.store.setting("wifi_survey", "off")
        return mode if mode in WIFI_MODES else "off"

    def _surveying(self) -> bool:
        """A run is open, the survey is on and the robot is not parked (a pause or charging break mid-plan)."""
        return (self.run_id is not None and self.wifi_mode() != "off"
                and not (self.activity in HELD and not is_moving(self.t)))

    def _robot_heard(self, ts: float) -> None:
        """Any message from the robot. During a survey, a pause longer than GAP_S is counted, split by whether it
        began within WIFI_NEAR_S of an ask (the scan's doing?) or not (the yard's normal), so the test run compares
        the two itself."""
        last, self._robot_at = self._robot_at, max(self._robot_at, ts)
        s = self.wifi_survey
        if s is None or not last or ts - last <= GAP_S or not self._surveying():
            return
        gap = ts - last
        near = 0 <= last - self._wifi_asked <= WIFI_NEAR_S
        k = "near" if near else "other"
        s[f"gaps_{k}"] += 1
        s[f"gap_s_{k}"] += gap
        s[f"gap_max_{k}"] = max(s[f"gap_max_{k}"], gap)

    def _poll_wifi(self, now: float) -> None:
        """While a surveyed run moves: ask for the Wi-Fi list every WIFI_POLL_S, never with an ask still out (a slow
        robot is not given more scans to do), and count the moving time the test is judged on."""
        if not self._surveying():
            return
        s = self.wifi_survey
        if s is None:
            s = self.wifi_survey = {"asked": 0, "answered": 0, "unanswered": 0, "late": 0, "repeats": 0,
                                    "reply_s": [], "scans": 0,
                                    "moving_s": 0, "_tick": now, "gaps_near": 0, "gap_s_near": 0.0,
                                    "gap_max_near": 0.0, "gaps_other": 0, "gap_s_other": 0.0, "gap_max_other": 0.0}
        s["moving_s"] += min(2.0, max(0.0, now - s["_tick"]))
        s["_tick"] = now
        if now - s.get("_saved", 0) >= WIFI_SAVE_S:
            s["_saved"] = now
            self._save_survey()
        w = self._wifi_waiting
        if w is not None and now - w[0] >= WIFI_TIMEOUT_S:
            s["unanswered"] += 1
            self._wifi_waiting = w = None
        # never within WIFI_DUP_S of the last answer: anything arriving then is that answer's repeat, not ours
        if (w is None and self.can_read() and now - self._wifi_asked >= WIFI_POLL_S
                and now - self._wifi_answer_at >= WIFI_DUP_S):
            try:
                self._sent["get_wifi_list"] = self._wifi_asked = now
                self._send_read("get_wifi_list")
                self._wifi_waiting = (now, self.t.get("x"), self.t.get("y"))
                s["asked"] += 1
            except Exception as exc:
                log.warning("Wi-Fi list request failed: %s", exc)

    def _on_wifi(self, data: dict, ts: float) -> None:
        """A get_wifi_list answer during a survey. Only an answer to our own ask (no other client's ask in between),
        within WIFI_FRESH_S, is stored, at the middle of the scan; the rest is only counted. Off keeps nothing. The
        same name heard twice (several access points or bands) keeps its strongest signal."""
        s, w = self.wifi_survey, self._wifi_waiting
        if s is None:
            return
        if ts - self._wifi_answer_at < WIFI_DUP_S:
            s["repeats"] += 1
            return
        self._wifi_answer_at = ts
        ours = w is not None and self._wifi_foreign_at < w[0]
        if w is not None:
            self._wifi_waiting = None
            if ours:
                s["answered"] += 1
                s["reply_s"].append(ts - w[0])
        if not ours or not self._surveying():
            return
        if ts - w[0] > WIFI_FRESH_S:
            s["late"] += 1
            return
        x, y = self.t.get("x"), self.t.get("y")
        if data.get("state") != 0 or x is None or y is None or ts - self.update_at > 10:
            return
        if w[1] is not None and w[2] is not None:
            x, y = (x + w[1]) / 2, (y + w[2]) / 2
        body = decode_any(data.get("data"))
        items = body.get("wifi_list") if isinstance(body, dict) else body
        if not isinstance(items, list):
            return
        best: dict[str, tuple[float, bool]] = {}
        for it in items:
            if not isinstance(it, dict):
                continue
            name = str(it.get("wifi_name") or "").strip()
            try:
                signal = float(it.get("signal"))
            except (TypeError, ValueError):
                continue
            if not name or not math.isfinite(signal):
                continue
            signal = max(0.0, min(100.0, signal))
            saved = it.get("saved") in (True, 1, "1", "true", "True") or best.get(name, (0.0, False))[1]
            best[name] = (max(signal, best.get(name, (0.0, False))[0]), saved)
        self.store.add_wifi_scan(ts, self.run_id, x, y, [(n, v, sv) for n, (v, sv) in best.items()])
        s["scans"] += 1

    def _save_survey(self) -> None:
        """Keep the open run's survey counters in the database (they were in memory only: a run's verdict covered
        only the time since its last restart)."""
        if self.wifi_survey is not None and self.run_id is not None:
            self.store.set_setting(f"wifi_survey_run:{self.run_id}",
                                   {k: v for k, v in self.wifi_survey.items() if not k.startswith("_")})

    @staticmethod
    def _add_survey(a: dict | None, b: dict | None) -> dict | None:
        """Two pieces of one run's survey counters as one: counts and times add up, the longest pause is the longer."""
        if not a or not b:
            return dict(b or a) if (a or b) else None
        out = dict(a)
        for k, v in b.items():
            if k.startswith("_"):
                out[k] = v
            elif k.startswith("gap_max"):
                out[k] = max(a.get(k, 0), v)
            elif isinstance(v, list):
                out[k] = list(a.get(k) or []) + v
            elif isinstance(v, (int, float)):
                out[k] = a.get(k, 0) + v
        return out

    def _join_survey(self, prev_id: int, cur_id: int) -> None:
        """A run joined onto the earlier piece of its plan session: its survey carries on from that piece's."""
        before = self.store.setting(f"wifi_survey_run:{prev_id}")
        if before:
            live = self.wifi_survey or self.store.setting(f"wifi_survey_run:{cur_id}")
            self.wifi_survey = self._add_survey(before, live)
            if self.wifi_survey is not None:
                self.wifi_survey.setdefault("_tick", time.time())
        self.store.delete_setting(f"wifi_survey_run:{cur_id}")
        self._save_survey()

    def _finish_wifi_survey(self, run_id: int) -> None:
        """At the end of a surveyed run: one event with how the scanning went (the whole run, across restarts). A
        "next run" survey then switches itself off, unless the run moved too briefly to tell anything."""
        s, self.wifi_survey, self._wifi_waiting = self.wifi_survey, None, None
        if s is None:
            s = self.store.setting(f"wifi_survey_run:{run_id}")
        self.store.delete_setting(f"wifi_survey_run:{run_id}")
        if s is None:
            return
        med = statistics.median(s["reply_s"]) if s["reply_s"] else None
        pauses = lambda k: (f"{s[f'gaps_{k}']} (longest {s[f'gap_max_{k}']:.1f} s)" if s[f"gaps_{k}"] else "none")
        detail = (f"run {run_id}, {round(s['moving_s'] / 60)} min moving: asked {s['asked']} times, "
                  f"{s['answered']} answers" + (f" (median {med:.1f} s, slowest {max(s['reply_s']):.0f} s)" if med is not None else "")
                  + (f", {s['unanswered']} unanswered" if s["unanswered"] else "")
                  + (f", {s['late']} too late to place" if s["late"] else "")
                  + (f", {s['repeats']} repeated" if s["repeats"] else "")
                  + f", {s['scans']} scans stored; pauses in the robot's messages over {GAP_S} s: "
                    f"within {WIFI_NEAR_S} s of a scan {pauses('near')}, otherwise {pauses('other')}")
        if self.wifi_mode() == "next":
            if s["moving_s"] >= WIFI_TEST_MIN_S:
                self.store.set_setting("wifi_survey", "off")
                detail += "; test run done, survey switched off"
            else:
                detail += f"; under {WIFI_TEST_MIN_S // 60} min of driving, so the test waits for the next run"
        self.store.event("wifi_survey", detail)

    # -- loops -------------------------------------------------------------------------------------------------
    async def _poll(self) -> None:
        while True:
            await asyncio.sleep(1)
            now = time.time()
            readable = self.can_read()
            if not readable:
                continue
            if readable and (self.run_id or self._plan_due or plan_flags_active(self.t)):
                if now - self._plan_asked > (5 if self._plan_due else PLAN_POLL_S):
                    self._plan_asked, self._plan_due = now, False
                    try:
                        self._sent["get_plan_feedback"] = now
                        self._send_read("get_plan_feedback")
                    except Exception as exc:
                        log.warning("plan status request failed: %s", exc)
            if plan_flags_active(self.t) and self._plan_asked and now - max(self.plan_at, self.activity_at) > 300:
                if not self._plan_silent:
                    self._plan_silent = True
                    self.store.event("plan_status_silent", "the robot's flags say a plan is in progress but it has "
                                     "not answered a plan-status request for 5 min; the run is held open meanwhile")
            elif self.plan_at > self.activity_at:
                self._plan_silent = False
            self._read_on_no_charge()
            try:
                self._poll_wifi(now)
            except Exception:
                log.exception("Wi-Fi survey poll failed")
            interval = self.cfg.poll_active_s if self.run_id else self.cfg.poll_idle_s
            if (readable and now - self.snapshot_at > interval
                    and now - self.last_poll_at > max(1.0, interval / 2)):
                self.last_poll_at = now
                try:
                    self._sent["get_device_msg"] = now
                    self._send_read("get_device_msg")
                except Exception as exc:
                    log.warning("poll failed: %s", exc)

    async def _refresh_loop(self) -> None:
        while True:
            if self.can_read():
                try:
                    await self.refresh_map()
                    try:
                        await asyncio.wait_for(self._map_wake.wait(), self.cfg.map_refresh_s)
                    except asyncio.TimeoutError:
                        pass
                    self._map_wake.clear()
                    continue
                except Exception as exc:
                    log.warning("map refresh failed: %s", exc)
            await asyncio.sleep(15)

    async def refresh_map(self) -> None:
        ref = await self.request("read_gps_ref")
        if isinstance(ref.get("data"), dict):
            self._set_ref(ref["data"])
            self.store.save_version("gps_ref", ref["data"])
        reply = await self.request("get_map", timeout=30)
        raw = decode_map(reply.get("data"))
        changed = self.store.save_version("map", raw)
        if changed and self.map_raw is not None:
            self.store.event("map_changed", "the robot's map differs from the last stored version")
        self.map_raw = raw
        self.map_geojson = geo.map_to_geojson(raw, self.gps_ref)
        self.map_fetched = time.time()
        plans = await self.request("read_all_plan")
        if isinstance(plans.get("data"), dict):
            self.plans = plans["data"].get("data") or []
            self.store.save_version("plans", plans["data"])
        try:
            cfd = await self.request("read_low_cfd_config")
            if isinstance(cfd.get("data"), dict):
                self.cfd = cfd["data"]
                self.store.save_version("cfd", cfd["data"])
        except asyncio.TimeoutError:
            log.info("read_low_cfd_config: no reply")
        try:
            found = scheduler.robot_schedules(await self.request("read_schedules"))
            if found is not None:
                before = self.robot_schedules
                self.robot_schedules = found
                if found and not before:
                    self.store.event("robot_schedule_seen", f"the robot has {len(found)} schedule(s) of its own (made "
                                     "in the Yarbo app); they start runs without the panel's run rules")
        except asyncio.TimeoutError:
            log.info("read_schedules: no reply")
        # A shorter wait than the app's 15 s: a robot that doesn't answer it holds up the rest of the refresh
        await self.read_no_charge_periods(timeout=8)
        bbox, far = self.yard_bounds()
        if far:
            log.warning("%d map shape(s) lie more than %.0f km from the yard and are left out of its outline",
                        len(far), geo.FAR_M / 1000)
        if bbox:
            self.yard = await self.imagery.ensure_yard(geo.pad(bbox, 60))
        # Read on the side: the app waits up to 60 s for this answer, and a map refresh someone is waiting on (a backup
        # preview) must not. One read at a time, since replies are matched by topic only.
        if self._switches_task is None or self._switches_task.done():
            self._switches_task = asyncio.create_task(self._read_snow_switches())
        log.info("map refreshed: %d features, %d plans", len(self.map_geojson["features"]), len(self.plans))

    async def _read_snow_switches(self) -> None:
        """The app's Auto Schedule switches (ADR 0016), read after each map refresh as the app reads them:
        read_global_params {"id": 1}, waiting up to 60 s ([static read] app 3.19.10 and 3.20.2). Only read here: the
        panel's one save of the global settings (app.snowprefs, ADR 0022) sends both back as read. The reply's id is
        not checked: the app reads {"id": 1} and a robot whose settings were never saved answers 0 (protocol.md)."""
        try:
            found = scheduler.snow_switches(await self.request("read_global_params", timeout=60, payload={"id": 1}))
        except asyncio.CancelledError:
            raise
        except Exception as exc:                     # a side task: nothing else may stop on it
            log.info("read_global_params: no reply (%s)", type(exc).__name__)
            return
        if found is None:
            return
        found["at"] = time.time()
        before, self.snow_switches = self.snow_switches, found
        if found["creates_schedules"] and not (before or {}).get("creates_schedules"):
            self.store.event("robot_auto_schedule_on", "Automatically Schedules is on in the Yarbo app: the robot "
                             "may start snow runs with none of the panel's checks")

    def snow_switches_now(self) -> dict | None:
        """The app's Auto Schedule switches as last read, or None once that is SWITCHES_STALE_S old (unknown)."""
        sw = self.snow_switches
        return sw if sw and 0 <= time.time() - sw.get("at", 0) <= SWITCHES_STALE_S else None

    def yard_bounds(self) -> tuple[list[float] | None, list[dict]]:
        """The yard's [west, south, east, north] and the map shapes left out of it as too far away (geo.yard_bounds):
        what the map opens on, where imagery and terrain are fetched for."""
        return geo.yard_bounds(self.map_geojson, self.gps_ref) if self.map_geojson else (None, [])

    def _set_ref(self, data: dict) -> None:
        ref = data.get("ref") or {}
        if isinstance(ref.get("latitude"), (int, float)) and isinstance(ref.get("longitude"), (int, float)):
            self.gps_ref = (float(ref["latitude"]), float(ref["longitude"]))

    async def _housekeeping(self) -> None:
        while True:
            await asyncio.sleep(3600)
            pruned = self.store.prune_raw(self.cfg.raw_keep_days)
            if pruned:
                log.info("pruned %d raw snapshots", pruned)
            self.store.prune_wifi(WIFI_KEEP_DAYS)

    # -- weather and conditions ------------------------------------------------------------------------------
    def _on_weather(self, row: dict) -> None:
        row = weather_mod.filter_tempest(row, self.weather_config(), 0.0)
        self.store.add_weather({k: row[k] for k in ("ts", "temp_c", "rh", "dew_c", "rain_mm", "precip_type",
                                                     "solar", "uv", "wind_avg", "wind_gust", "pressure",
                                                     "lightning", "battery_v") if k in row})
        self.evaluate_conditions()

    async def _ha_state(self, entity: str) -> dict | None:
        if not self.ha.enabled:
            raise RuntimeError("Home Assistant is not connected")
        r = await self.ha._client.get(f"{self.ha.url}/api/states/{entity}")
        if r.status_code == 404:
            return None
        r.raise_for_status()
        return r.json()

    async def _ha_weather_loop(self) -> None:
        """Every minute: the HA sensors chosen in Settings → Lawn conditions, for the inputs they feed now."""
        while True:
            try:
                cfg = self.weather_config()
                inputs = ("rain", "temp", "humidity", "soil", *weather_mod.SNOW_INPUTS)
                if self.ha.enabled and any(cfg["ha"].get(k) for k in inputs):
                    row = await self.ha_weather.read(cfg, self.tempest_age_s())
                    if row:
                        self.store.add_weather(row)
                        self.evaluate_conditions()
            except Exception:
                log.exception("HA weather read failed")
            await asyncio.sleep(60)

    def _on_weather_event(self, kind: str, msg: dict) -> None:
        if kind == "rain_started":
            self.store.event("rain_started", "Tempest reported the start of rain")
        self.evaluate_conditions()

    def conditions_config(self) -> ConditionsConfig:
        return ConditionsConfig.from_dict(self.store.setting("conditions"))

    def evaluate_conditions(self) -> dict | None:
        now = time.time()
        cfg = self.conditions_config()
        weather = self.store.weather_since(now - max(cfg.lookback_h, 14) * 3600)
        if not weather:
            self.conditions = None
            return None
        lat, lon = self.gps_ref if self.gps_ref else (None, None)
        wcfg = self.weather_config()
        age = self.tempest_age_s()
        rain_from = weather_mod.source_for(wcfg, "rain", age)
        last_rain = self.tempest.last_rain_start if self.tempest and rain_from == "tempest" else None
        self.conditions = evaluate(now, weather, last_rain, self.t.get("rain"), lat, lon, cfg, wcfg["units"])
        self.conditions["sources"] = {k: weather_mod.source_for(wcfg, k, age) for k in weather_mod.INPUTS}
        self.conditions["ha_weather"] = self.ha_weather.status()
        self.conditions["snow"] = weather_mod.snow_now(weather, now, wcfg["snow_default_mm"])
        return self.conditions

    async def _conditions_loop(self) -> None:
        while True:
            try:
                self.evaluate_conditions()
            except Exception:
                log.exception("conditions evaluation failed")
            await asyncio.sleep(60)

    async def _ha_loop(self) -> None:
        while True:                          # keeps going even when HA is off: it can be switched on in Settings
            if self.ha.enabled:
                try:
                    runs = self.store.runs(1)
                    await self.ha.push(entities_from(self.status(), self.conditions, runs[0] if runs else None))
                except Exception:
                    log.exception("HA publish failed")
            await asyncio.sleep(self.ha.interval_s)

    # -- run analysis --------------------------------------------------------------------------------------------
    def areas_local(self) -> list[dict]:
        if not self.map_raw or not self.gps_ref:
            return []
        return [{"id": a.get("id"), "name": a.get("name") or "", "poly": geo.feature_poly_local(a, self.gps_ref)}
                for a in self.map_raw.get("areas") or []]

    def nogos_local(self) -> list[list[tuple[float, float]]]:
        if not self.map_raw or not self.gps_ref:
            return []
        return [geo.feature_poly_local(z, self.gps_ref) for z in self.map_raw.get("nogozones") or []
                if z.get("enable", True)]

    def edge_index(self) -> EdgeIndex | None:
        """Area and no-go boundaries for telling edge passes from fill; rebuilt when the map changes."""
        src = self._edge_src
        if src is None or src[0] is not self.map_raw or src[1] != self.gps_ref:   # identity, not id(): ids get reused
            rings = [a["poly"] for a in self.areas_local()] + self.nogos_local()
            self._edge_index, self._edge_src = (EdgeIndex(rings) if rings else None), (self.map_raw, self.gps_ref)
        return self._edge_index

    def edge_labels(self, rows: list, xy, planning, open_end: bool) -> list:
        """Edge labels for `rows` (context first, then the new batch). Driving between areas or planning a route is
        never an edge pass, even alongside a boundary. Pure CPU: callers run it off the event loop."""
        idx = self.edge_index()
        if idx is None:
            return [None] * len(rows)
        labels = idx.classify([(xy(r) if None not in xy(r) else None) for r in rows], open_end=open_end)
        return [0 if (lab and planning(r) in (2, 3)) else lab for r, lab in zip(rows, labels)]

    async def signal_cells(self, metric: str, days: float) -> list[dict]:
        """Cached per metric until a run row is added; the grid itself is built off the event loop."""
        if not self.gps_ref:
            return []
        since = time.time() - days * 86400
        n, last = self.store.signal_stamp(since)
        key = (metric, round(days, 3), n, last, self.gps_ref)
        if self._signal_cache.get(metric, (None,))[0] == key:
            return self._signal_cache[metric][1]
        points = self.store.signal_points(since)
        cells = self._rings(await asyncio.to_thread(coverage.signal_grid, points, metric))
        self._signal_cache[metric] = (key, cells)
        return cells

    async def wifi_cells(self, days: float, network: str | None) -> dict:
        """The Wi-Fi survey for the Signal map: the networks heard, and one network's signal per cell (by default
        the first in wifi_networks' order: a saved one, else the one heard best across the yard)."""
        since = time.time() - days * 86400
        stamp = (round(days, 3), *self.store.wifi_stamp(since))
        nets = self._signal_cache.get("wifi_nets")
        if nets is None or nets[0] != stamp:
            nets = self._signal_cache["wifi_nets"] = (stamp, self.store.wifi_networks(since))
        networks = nets[1]
        names = [n["name"] for n in networks]
        network = network if network in names else (names[0] if names else None)
        if not self.gps_ref or network is None:
            return {"networks": networks, "network": network, "cells": []}
        key = (*stamp, network, self.gps_ref)
        hit = self._signal_cache.get("wifi")
        if hit is None or hit[0] != key:
            points = self.store.wifi_points(since, network)
            cells = self._rings(await asyncio.to_thread(coverage.signal_grid, points, "wifi"))
            hit = self._signal_cache["wifi"] = (key, cells)
        return {"networks": networks, "network": network, "cells": hit[1]}

    def _rings(self, cells: list[dict]) -> list[dict]:
        """Each grid cell's outline in lon/lat, for the map."""
        for c in cells:
            x0, y0, s = c["i"] * c["cell_m"], c["j"] * c["cell_m"], c["cell_m"]
            c["ring"] = [geo.to_lonlat(self.gps_ref, x, y) for x, y in
                         ((x0, y0), (x0 + s, y0), (x0 + s, y0 + s), (x0, y0 + s), (x0, y0))]
        return cells

    async def problem_map(self, days: float, run_id: int | None = None, run_ids: set | None = None) -> dict:
        """Problem areas (app/problems.py) for the runs of the last `days`, or one run. Each run is summarised once
        (in a worker thread, on its own read-only connection) and reused until it gets new rows or runs are
        merged; only a run that is still recording is redone. One computation at a time: concurrent requests wait
        for it and then hit the cache."""
        if not self.gps_ref:
            return {"cells": [], "spots": [], "events": []}
        async with self._problem_lock:
            since = math.floor((time.time() - days * 86400) / 3600) * 3600     # an hourly window, not a sliding one
            stamps = self.store.run_stamps(since, run_id)
            if run_ids is not None:                 # only these runs (e.g. Insights: mows, not test drives)
                stamps = {k: v for k, v in stamps.items() if k in run_ids}
            summaries = []
            for rid, stamp in stamps.items():
                key = (*stamp, self.store.write_gen)
                hit = self._run_summaries.get(rid)
                if hit is None or hit[0] != key:
                    rows = await asyncio.to_thread(Store.read_run_rows, self.store.path, rid, problems.COLUMNS)
                    hit = (key, await asyncio.to_thread(problems.summarise_run, rows))
                    self._run_summaries[rid] = hit
                summaries.append(hit[1])
            if run_id is None and run_ids is None:  # forget runs that left the window (and merged-away ones)
                for rid in [r for r in self._run_summaries if r not in stamps]:
                    del self._run_summaries[rid]
            res = await asyncio.to_thread(problems.combine, summaries)
        ll = lambda x, y: geo.to_lonlat(self.gps_ref, x, y)
        for c in res["cells"]:
            x0, y0, s = c["i"] * c["cell_m"], c["j"] * c["cell_m"], c["cell_m"]
            c["ring"] = [ll(x, y) for x, y in ((x0, y0), (x0 + s, y0), (x0 + s, y0 + s), (x0, y0 + s), (x0, y0))]
        for p in res["spots"]:
            p["lon"], p["lat"] = ll(p["x"], p["y"])
        res["events"] = [{**e, **dict(zip(("lon", "lat"), ll(e["x"], e["y"])))} if e["x"] is not None else dict(e)
                         for e in res["events"]]
        return res

    @staticmethod
    def deck_m(head_type) -> float:
        """The head's width: every deck of a type is the same, so it is fixed, never a setting."""
        return coverage.DEFAULT_DECK_M.get(int(head_type) if head_type is not None else -1, 0.53)

    async def analyze_run(self, run_id: int, force: bool = False) -> dict | None:
        """Coverage and gaps of a run (cached once it has ended). Earlier runs of the same plan session count as
        mowed already (coverage.analyze `before`)."""
        cached = None if force else self.store.analysis_get(run_id)
        if cached and cached.get("v") == coverage.VERSION:
            return cached
        run = self.store.run(run_id)
        if not run or run_id in self._analysing or not self.gps_ref:
            return cached
        self._analysing.add(run_id)
        try:
            points = self.store.run_points(run_id)
            earlier = self.store.earlier_session_runs(run_id)
            before = [self.store.run_points(e["id"]) for e in earlier]
            result = await asyncio.to_thread(coverage.analyze, points, self.areas_local(), self.nogos_local(),
                                             self.deck_m(run.get("head_type")), before=before)
            result["earlier_runs"] = [e["id"] for e in earlier]
            for area in result["areas"]:
                for gap in area["gaps"]:
                    gap["hull_lonlat"] = [geo.to_lonlat(self.gps_ref, x, y) for x, y in gap["hull"]]
                    gap["centroid_lonlat"] = geo.to_lonlat(self.gps_ref, *gap["centroid"])
            now_run = self.store.run(run_id)       # re-read: a resume may have reopened it meanwhile
            if now_run and now_run.get("ended"):
                self.store.analysis_set(run_id, result)
            return result
        finally:
            self._analysing.discard(run_id)

    # -- views -------------------------------------------------------------------------------------------------
    def status(self) -> dict:
        now = time.time()
        t = self.t
        error = int(t.get("error_code") or 0)
        act = self.activity if self.snapshot else None
        if not self.snapshot:
            state = "waiting for data"
        elif error:
            state = "error"
        elif act == "idle" and t.get("working_state") == 1:
            state = "awake"
        else:
            state = activity_label(act, t.get("head_type"))     # mowing, clearing or working: by the head (#134)
        pp = int(t.get("planning_paused") or 0)
        pause_reason = telemetry.PAUSE_REASONS.get(pp, f"reason {pp}") if act == "paused" and pp not in (0, 1) else None
        plan_error = telemetry.code_label(telemetry.PLAN_ERRORS, t.get("planning"))
        recharge_error = telemetry.code_label(telemetry.RECHARGE_ERRORS, t.get("recharging"))
        charging = telemetry.charging_status(t.get("charging")) or (None, None)
        stop = control.stop_known(self.stop_button, now - self.stop_at if self.stop_at else None)
        plan = self.plan if self.plan and now - self.plan_at < 10 * PLAN_POLL_S else None
        run = None
        if self.run_id and self.run_stats:
            rp = self.run_plan
            run = {"id": self.run_id, "started": self.run_started,
                   "distance_m": round(self.run_stats.distance_m, 1), "points": self.run_stats.points,
                   "held_since": self.detector.held_since, "plan": rp.view() if rp else None}
        return {
            "now": now,
            "sn": self.sn,
            "state": state,
            "activity": act,
            "pause_reason": pause_reason,     # the state stays "paused"; why, when the robot paused itself
            # ADR 0028: "waypoint" or "follow" while the robot drives for the Yarbo app; never started by the panel
            "app_drive": app_drive(t),
            "plan_error": plan_error,
            "recharge_error": recharge_error,
            "activity_since": self.activity_at or None,
            **self.trouble(now),
            "plan": {**plan.view(), "age_s": round(now - self.plan_at)} if plan else None,
            "snapshot_age_s": round(now - self.snapshot_at, 1) if self.snapshot_at else None,
            "heartbeat_age_s": round(now - self.heartbeat_at, 1) if self.heartbeat_at else None,
            "transport": {
                "robot": self.robot_status(),
                "cloud": {"note": "see ops.cloud in /api/status"},
            },
            "robot": {
                "battery": t.get("battery"),
                "battery_health": t.get("battery_health"),
                "voltage_v": round(t["voltage_mv"] / 1000, 2) if t.get("voltage_mv") else None,
                "current_a": round(t["current_ma"] / 1000, 2) if t.get("current_ma") is not None else None,
                "charging_status": t.get("charging"),
                "charging_label": charging[0],      # charging_status 3, 4 and 5 only; else None
                "charging_hint": charging[1],
                # #236: off, pressed, locked or unknown (no recent report, or a value without a meaning here)
                "stop_button": {"state": stop, "label": telemetry.stop_button(stop),
                                "fix": telemetry.STOP_BUTTON_FIX.get(stop)},
                # ADR 0027: as the last message with `bds` said (True, False, or None: never reported / unreadable)
                "out_of_fence": {"out": self.out_of_fence,
                                 "age_s": round(now - self.fence_at) if self.fence_at else None},
                "map_drift": {"drift": self.map_drift,
                              "age_s": round(now - self.drift_at) if self.drift_at else None},
                # #246: when the no-charging period it is in now ends (epoch s), and the periods as read
                "no_charge_until": scheduler.no_charge_until(self.no_charge_periods, now),
                "no_charge_periods": self.no_charge_periods,
                "working_state": t.get("working_state"),
                "error_code": error,
                "head": telemetry.head_label(t.get("head_type")),
                "head_type": t.get("head_type"),
                "position": {"lon": t.get("lon"), "lat": t.get("lat"), "x": t.get("x"), "y": t.get("y"),
                             "heading": telemetry.heading_deg(t.get("phi")), "t": t.get("odom_ts")},
                "rtk": {"status": t.get("rtk_status"), "label": telemetry.rtk_label(t.get("rtk_status")),
                        "sats": t.get("sats"), "heading_dop": t.get("heading_dop"), "rtcm_age": t.get("rtcm_age"),
                        "confidence": t.get("odom_conf"), "shared_sats": t.get("heading_multi")},
                "halow_dbm": t.get("halow"),
                "cell_temps": t.get("cell_temps") or [],
                "pitch": t.get("pitch"),
                "roll": t.get("roll"),
                "rain_sensor": t.get("rain"),
                "cpu_temp": t.get("cpu_temp"),
                "blade": {"rpm": [t.get("blade_rpm_l"), t.get("blade_rpm_r")],
                          "temp": [t.get("blade_temp_l"), t.get("blade_temp_r")]},
                "speed": [t.get("speed_l"), t.get("speed_r")],
            },
            "run": run,
            "firmware": self.firmware,
            "ota": self.ota_view(now),        # a firmware update the robot reported (device/ota_feedback)
            "map": {"features": len(self.map_geojson["features"]) if self.map_geojson else 0,
                    "fetched": self.map_fetched or None, "plans": len(self.plans)},
            "uptime_s": round(now - self.started_at),
            "conditions": {"state": self.conditions["state"], "dry_by": self.conditions["dry_by"]}
            if self.conditions else None,
            "tempest": self.tempest.status() if self.tempest else None,
            "ha": self.ha.status(),
            "demo": bool(getattr(self.cfg, "demo", False)),
        }

    def trouble(self, now: float | None = None) -> dict:
        """Stuck / lost-contact signals, shared by the status payload and the alerts so they always agree. Standing
        still without an RTK fix and with the blades stopped is the robot waiting for its fix, not stuck
        (rtk_wait): it can stand like that for several minutes on float, and drives on as soon
        as the fix comes back. With the blades turning, or a fix, standing still is stuck."""
        now = now or time.time()
        fresh = self.update_at and now - self.update_at <= STALL_GAP_S
        stalled_s = round(self.stalled_s) if fresh else 0
        long_stop = stalled_s >= STALL_ALERT_S
        rtk_wait = long_stop and self._stall_waiting
        held = (round(self._flag_seen - self._flag_since) if fresh and getattr(self, "_flag_since", None) is not None
                else 0)
        return {"stalled_s": stalled_s, "stalled": long_stop and not rtk_wait, "rtk_wait": rtk_wait,
                "flag_held": held >= FLAG_HOLD_S,
                "lost_contact": bool(self.run_id) and bool(self.update_at) and now - self.update_at > LOST_CONTACT_S,
                "data_age_s": round(now - self.update_at, 1) if self.update_at else None}

    def device_setting(self, name: str, now: float | None = None):
        """(value, age in s) of one of the robot's own settings (telemetry.DEVICE_SETTINGS) from the last message that
        carried it; (None, None) when none has. The caller decides how old is too old."""
        value, at = self.device.get(name, (None, None))
        if at is None:
            return None, None
        return value, (now or time.time()) - at

    def snapshot_copy(self) -> dict:
        return copy.deepcopy(self.snapshot)
