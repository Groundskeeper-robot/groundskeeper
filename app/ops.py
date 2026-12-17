"""Phase 2 orchestration: cloud session, control, gates, during-run guards, the scheduler, alerts, maintenance and
the follow-cam. Kept out of the recorder so recording stays simple and always on."""
import asyncio
import concurrent.futures
import contextvars
import logging
import math
import threading
import time
from collections import deque
from datetime import datetime

from . import conditions, control, maintenance, robotbody, telemetry, writegate
from . import why as reasons
from . import demo_robot
from .cloud import CloudTransport
from .runtime import found_sn
from .link import RobotLink
from .control import Controller
from .backups import Backups
from .mapwrite import BOOKKEEPING, MapWriter
from .network import Network
from .frigate import Frigate
from .ha import presence_from
from .notify import Notifier
from .runs import PROGRESSING
from .runs import on_charger
from .runs import parse_plan_feedback
from . import scheduler as scheduler_mod
from . import startconds
from .scheduler import Scheduler

log = logging.getLogger(__name__)
PHONE_APP_COMMANDS = {"set_working_state", "cmd_vel", "smart_vision_control"}
GUARD_GAP_S = 60          # at least this long between two guard RESUME attempts (pause and dock are never held back)
RESUME_BACKOFF_S = 300    # after the resume checks fail, wait this long before looking again
GUARD_RETRY_S = 20        # a protective command that was refused or not confirmed is sent again after this (doubling)
GUARD_RETRY_MAX_S = 160
GUARD_HYST_S = 30         # a condition must stay gone this long before the guard counts it as cleared (Frigate flaps)
BLIND_S = 60              # the person guard's cameras unreachable this long before the owner is told (_guard_blind)
GUARD_CARRY_S = 300       # after a restart, a detection seen this recently in the same run is the same one (no new notice)
GUARD_SAVE_S = 30         # an active detection is written to the database at most this often
RESUME_MAX_S = 3600       # a guard pause older than this is left for a person to resume
STUCK_CLEAR_M = 3.0       # a stuck alert clears once the robot is this far from where it got stuck
_UNSEEN = object()        # no charging_status seen yet by this process
# Activities where there is nothing for a guard to pause (or send home): the robot is already stopped or heading in.
NOT_PAUSABLE = {"paused", "charging_break", "returning", "docking", "docked", "idle"}
NOT_DOCKABLE = {"charging_break", "returning", "docking", "docked"}
RESTART_CHARGE_CHECK_S = 120   # #55: how long after the robot is back from a restart its charging is looked at
RESTART_SHOW_S = 15 * 60       # a restart shows in the status this long after it was sent
BUSY = {"mowing", "transit", "planning", "moving", "waypoint"}   # waypoint: ADR 0028, the guards act on it
# How each guard is named in Settings → Run rules → During a run, for its notices (#54).
GUARD_RULES = {"person": "person guard", "rain": "rain guard", "away": "everyone-left guard", "dark": "after-dark guard"}
CONNECTIVITY_REUSE_S = 60  # a start check's answer from the robot that a preview may reuse (a start always asks again)
CONNECTIVITY_KEPT = 8      # answers kept for previews, one per plan's areas and map read (oldest dropped)
AFTER_CHARGE_S = 120      # the robot counts as leaving its charger if it was charging mid-plan this recently (it can
                          # pass through idle for a moment on its way out)
# The longer yard-clear window of the guard's own resume, in minutes: set by Ops._resume_as_guard around its preview
# and send, read by Ops.yard_window. It is the server's own record, never the request's (a command's args come from
# whoever asked, and must not say how far back the yard check looks).
_GUARD_YARD_MIN = contextvars.ContextVar("guard_yard_minutes", default=None)


def point_in_ring(lon: float, lat: float, ring: list) -> bool:
    inside = False
    n = len(ring)
    for i in range(n):
        (x1, y1), (x2, y2) = ring[i], ring[(i + 1) % n]
        if (y1 > lat) != (y2 > lat) and lon < x1 + (lat - y1) * (x2 - x1) / (y2 - y1):
            inside = not inside
    return inside


class Ops:
    def __init__(self, cfg, rec):
        self.cfg, self.rec, self.store = cfg, rec, rec.store
        # The Yarbo cloud is the only route to the robot (app/link.py); the demo has a stand-in that opens no socket.
        self.cloud = (demo_robot.DemoCloud(rec) if getattr(cfg, "demo", False)
                      else CloudTransport(cfg.data_dir, rec.sn, self._from_cloud, on_sn=self._cloud_found_sn))
        self._loop: asyncio.AbstractEventLoop | None = None
        # After a sign-in the cloud checks a serial kept from the account against the new account (never mid-run).
        self.cloud.sn_source = self._kept_sn_source
        self.cloud.on_forget = self._cloud_forgot_sn
        self.link = RobotLink(rec, self.cloud, self.store, mark_sent=rec.mark_sent)
        rec.link = self.link
        self.frigate = Frigate(cfg.frigate_url)
        self.notifier = Notifier(self.store, cfg.ha_url, cfg.ha_token)
        rec.on_sn = self.robot_changed
        self.controller = Controller(self.store, self.link, self.context, self.expect_reply, lambda: self.rec.t)
        self.controller.light_context = self.beat_context
        self.scheduler = Scheduler(self.store)
        self.confirming: dict | None = None     # the pending start a confirm has claimed and is sending
        self.map_writer = MapWriter(self.store, self.link.write_command,
                                    self.expect_reply, rec.reload_map,
                                    rec.read_pathway_params, lambda: self.cloud.username, rec.read_area_records,
                                    rec.read_deadend_params, rec.request_snow_params)
        self.backups = Backups(self.store, self.map_writer,
                               lambda cmd, payload: (rec.request_area_params(payload["id"]) if cmd == "read_mower_area_params"
                                                     else rec.request(cmd, payload=payload)),
                               rec.reload_map, rec.read_area_records)
        self.map_writer.before_write = self.backups.before_write          # one robot backup before each write (#230)
        self.network = Network(self.store, rec, self.map_writer)
        # A start and a write never overlap (#57, #69): each side asks the other right before it sends.
        self.controller.writing = self.map_writer.lock.locked
        self.controller.restarting = self.restarting
        # ADR 0024: the device settings and one-shot commands go behind the map-writing switch and the route only
        # (the one write gate, without the charger: they may go wherever the robot is).
        self.controller.device_gate = lambda: writegate.why(rec, self, docked=False)
        self.device_lock = asyncio.Lock()   # one save of the robot's own settings at a time (app/devicesettings.py)
        self.map_writer.start_block = self.write_hold
        self.phone_app_at = 0.0
        self._follow, self._follow_next = None, (None, 0.0)  # follow-cam: shown, and a new pick and since when
        self.presence_cache = (0.0, None)
        self._connectivity_cache: dict = {}     # (ids, map read at) -> (at, answer), for previews to reuse
        self._connectivity_woke: deque = deque(maxlen=CONNECTIVITY_KEPT)   # (ids, map read at) a re-read was asked for
        # Guard conditions during a plan: key -> {active, since, clear_since, why, acted, acted_at, tries}
        self.guards: dict[str, dict] = {}
        # The person guard's cameras could not be asked during this run (Frigate set up, but no answer): the run it was
        # said for, so the owner hears it once per run (_guard_blind), and why, from the last look.
        self._blind_run, self._yard_blind, self._blind_since = None, None, None
        # The after-dark guard (_left_charger_after_dark): last seen charging mid-plan, when it left, which run is out
        self._charged_at, self._charged_saved, self._left_at, self._night_out, self._dark_kept = 0.0, 0.0, None, None, None
        self._guard_saved: dict[str, float] = {}     # when each active detection was last written (guard_detections)
        self._guard_boot: dict | None = None         # what the previous process kept (read once, on first use)
        self._guard_cmd_at = 0.0          # last guard resume attempt
        self._resume: dict | None = None  # a guard resume waiting for the robot to confirm it
        self._last_error = 0
        self._cloud_alerted = False
        self._head = None
        self._maint_head = None             # the head the maintenance items were last paused or resumed for
        self._stuck_at: tuple | None = None   # (x, y) where the stuck alert fired
        self._lost_since: float | None = None
        self._rtk_wait = False                # told that the robot is standing still waiting for an RTK fix
        self._fence_out = False               # told that the Smart Cover left its electronic fence (#322)
        self._codes: dict = {}                # last plan / recharge error code reported, so each alerts once
        self._pause_code = None               # the robot's own pause reason last seen, so each pause alerts once
        self._charge_code = _UNSEEN           # charging_status last seen, so entering 3, 4 or 5 is said once
        # #55: the restart being followed (the controller's restart_at), when the robot was heard again, and whether
        # the charging check after it and the "no word" notice were done.
        self._restart = {"at": None, "quiet_at": None, "back_at": None, "charge_checked": False, "silent_said": False}

    # -- plumbing ----------------------------------------------------------------------------------------------
    def _from_cloud(self, topic: str, data, ts: float) -> None:
        """Cloud messages join the recorder's queue (so DeviceMSG and replies are handled once, in one place)
        and also feed phone-app detection."""
        parts = topic.split("/", 3)
        ours = None
        if len(parts) == 4 and parts[2] == "app" and parts[3] in PHONE_APP_COMMANDS:
            ours = self.rec.own_echo(parts[3], ts, data)      # decided once here; the recorder is handed the verdict
            if not ours:
                self.phone_app_at = ts
        self.rec._from_thread(topic, data, ts, ours)

    def phone_app_active(self, quiet: float) -> bool | None:
        """Is the Yarbo app open on someone's phone? The robot streams DeviceMSG about once a second while the app is
        connected (seen on the local broker; the panel's own reads come back on data_feedback), and the app's
        own keep-awake shows on the cloud. A stream is proof the app is open; its absence is not yet proof it is closed
        (not shown for every kind of app session), so without the cloud "no stream" is unknown, which still blocks the
        starts nobody watches (scheduler, assistant, guard resume). Right after the panel starts or a route comes up,
        quiet is unknown until the route has been up for the quiet window."""
        now = time.time()
        streaming = now - self.rec.app_stream_at < quiet
        # The demo's stand-in sees no phone app at all, so it can't say the app is closed.
        sees_app = self.cloud.state == "connected" and getattr(self.cloud, "takes_commands", True)
        if sees_app and now - getattr(self.cloud, "connected_since", 0.0) >= quiet:
            return streaming or now - self.phone_app_at < quiet
        return True if streaming else None

    def phone_app_seen_at(self) -> float:
        """The last sign of the phone app: its keep-awake, or the robot streaming DeviceMSG while it is open."""
        return max(self.phone_app_at, self.rec.app_stream_at)

    def expect_reply(self, cmd: str) -> asyncio.Future:
        fut = self.rec.loop.create_future()
        waiters = self.rec._pending.setdefault(cmd, [])
        waiters[:] = [f for f in waiters if not f.done()]   # run commands rarely get a reply: prune old waiters
        waiters.append(fut)
        self.rec._sent[cmd] = time.time()
        return fut

    async def start(self) -> None:
        self._loop = asyncio.get_running_loop()
        if getattr(self.cfg, "demo", False):
            pass                                     # DEMO=1 never uses a cloud session, even one left in DATA_DIR
        elif await asyncio.to_thread(self.cloud.restore):
            self.cloud.start()
        if self.frigate.enabled:
            await self.frigate.cameras()  # prime the list so status() reports a real count
        await asyncio.gather(self._scheduler_loop(), self._guard_loop(), self._alert_loop())

    async def close(self) -> None:
        tasks = list(self.controller._tasks)
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        self.cloud.stop()
        await self.frigate.close()
        await self.notifier.close()

    # -- settings changes (Settings → integrations) -----------------------------------------------------------
    def robot_changed(self, sn: str) -> None:
        """The recorder found or was given another serial: the cloud session must subscribe to that robot."""
        if self.cloud.sn == sn:
            return
        self.cloud.sn = sn
        if self.cloud._thread and self.cloud._thread.is_alive():
            asyncio.get_running_loop().run_in_executor(None, self.cloud.restart)

    def _kept_sn_source(self) -> str | None:
        """Where the kept serial came from, for the cloud's check after a sign-in; None defers the check while the
        robot is mowing (a run is open or its flags say a plan is going): the guards must keep watching it. Also
        deferred while a map or settings write holds the writer's lock: its later steps and its rollback publish to
        the cloud's current serial, which must not change under it (#213)."""
        if self.rec.run_id or self.rec.plan_active() is True or self.map_writer.lock.locked():
            return None
        return found_sn(self.store).get("from")

    def _cloud_forgot_sn(self, sn: str, stop: threading.Event) -> bool:
        """From the cloud worker thread: the signed-in account has no robot with serial `sn`. Decided and done on the
        event loop, where the map writer's lock lives: a write that holds it keeps the serial (False, the cloud asks
        again later), and none can start before the serial is gone, so no write publishes to snowbot/None/...
        (#213). Also False when the worker was stopped meanwhile (a new sign-in owns the check now), and when
        there is no loop to ask or it does not answer: fail closed."""
        loop = self._loop
        if loop is None:
            return False
        answer: concurrent.futures.Future = concurrent.futures.Future()

        def decide() -> None:
            if not answer.set_running_or_notify_cancel():
                return                                  # the worker gave up waiting: nothing is done
            try:
                if stop.is_set() or self.map_writer.lock.locked() or self.cloud.sn != sn:
                    answer.set_result(False)
                    return
                if not self.rec.forget_account_sn(sn):      # a run or plan started since the cloud's check: it
                    answer.set_result(False)                # keeps the robot, so the cloud keeps its route too
                    return
                self.cloud.sn = None                        # (if the forget raises, the serial stays set)
                answer.set_result(True)
            except BaseException as exc:
                answer.set_exception(exc)

        try:
            loop.call_soon_threadsafe(decide)
            return answer.result(timeout=10)
        except concurrent.futures.TimeoutError:
            if answer.cancel():                         # not yet running: it will now do nothing
                return False
            return answer.result()                      # running: it is quick, wait it out
        except RuntimeError:
            return False                                # the loop is closed

    def _cloud_found_sn(self, sn: str) -> None:
        """From the cloud worker thread: the account's only robot gave the serial. Kept on the event loop."""
        if self._loop:
            self._loop.call_soon_threadsafe(self.rec.use_found_sn, sn, False)

    async def apply_frigate(self) -> None:
        await self.frigate.configure(self.cfg.frigate_url)

    async def apply_home_assistant(self) -> None:
        await self.rec.ha.configure(self.cfg.ha_url, self.cfg.ha_token)
        self.notifier.configure(self.cfg.ha_url, self.cfg.ha_token)

    # -- context for interlocks --------------------------------------------------------------------------------
    async def presence(self) -> bool | None:
        """True if someone is home per the configured HA entity (Alarmo), False if armed away, None if unknown."""
        entity = self.store.setting("presence_entity")
        ha = self.rec.ha
        if not (entity and ha.enabled):
            return None
        at, value = self.presence_cache
        if time.time() - at < 30:
            return value
        try:
            r = await ha._client.get(f"{ha.url}/api/states/{entity}")
            r.raise_for_status()
            value = presence_from({"entity_id": entity, **r.json()})
        except Exception as exc:
            log.warning("presence lookup failed: %s", exc)
            value = None
        self.presence_cache = (time.time(), value)
        return value

    def yard_cameras(self) -> list[str]:
        return self.store.setting("yard_cameras", []) or []

    def yard_window(self, g: dict) -> float:
        """How many minutes back the yard check looks: the window in Settings, or the guard's longer one while it
        asks for its own resume. Never shorter than the one in Settings."""
        guard = _GUARD_YARD_MIN.get()
        return g["yard_clear_minutes"] if guard is None else max(guard, float(g["yard_clear_minutes"]))

    async def yard_status(self, minutes: float, labels) -> dict:
        if not self.frigate.enabled or not self.yard_cameras():
            return {"ok": None, "detail": "Frigate not set up" if not self.frigate.enabled else "no yard cameras chosen",
                    "events": [], "set_up": False}
        d = await self.frigate.detections(self.yard_cameras(), labels, minutes * 60)
        if not d["ok"]:          # set up, and no answer: the check is blind, not switched off (_guard_blind)
            return {"ok": None, "detail": d.get("reason", "Frigate unreachable"), "events": [], "set_up": True}
        ev = d["events"]
        if not ev:
            return {"ok": True, "detail": f"nothing in the last {minutes:g} min", "events": []}
        names = ", ".join(sorted({f"{e['label']} on {e['camera']}" for e in ev}))
        return {"ok": False, "detail": names, "events": ev}

    def write_hold(self, cmd: str) -> str | None:
        """The writer asks this at a write's first send (#69): a start still settling holds every write back, and
        anything but backup bookkeeping needs the plan state known to be idle and the robot on its charger
        (ADR 0017). Fails closed. The map-writing switch is asked again for every command, bookkeeping too: it can
        be switched off while a writer reads the record after the route's gate."""
        if not writegate.switched_on(self.rec):
            return f"{writegate.SWITCH_OFF}; nothing was sent"
        why = self.controller.start_settling()
        if why or cmd in BOOKKEEPING:
            return why
        # The robot's planning flag too: at a plan's start a "no plan working" reply can still be newer than it.
        # (Not planning_paused: it can outlive a plan; Map Studio's Idle row reads the same flag.)
        busy = writegate.docked_idle(self.rec, planning_flag=True)
        return f"{busy}; nothing was sent" if busy else None

    def beat_context(self) -> dict:
        """What a keep-awake beat's checks read (control.check): no awaits, so a beat never holds the controller's
        lock across a Frigate or Home Assistant timeout."""
        r = self.rec
        return {"snapshot_age_s": round(time.time() - r.snapshot_at, 1) if r.snapshot_at else None,
                "route_state": self.link.state}

    def air_temp_c(self) -> float | None:
        """The air temperature for the cold floor (ADR 0016): Lawn conditions' newest reading, None unless it was
        taken within control.TEMP_MAX_AGE_S: by the Tempest, or by a Home Assistant sensor's own last report (not
        when the panel polled it)."""
        i = (self.rec.conditions or {}).get("inputs") or {}
        t, at = i.get("temp_c"), i.get("temp_at")
        if isinstance(t, bool) or not isinstance(t, (int, float)):
            return None
        if isinstance(at, bool) or not isinstance(at, (int, float)):
            return None
        if not math.isfinite(t):
            return None
        return float(t) if 0 <= time.time() - at <= control.TEMP_MAX_AGE_S else None

    async def context(self, args: dict) -> dict:
        r = self.rec
        writer = getattr(self, "map_writer", None)
        # Read before the first await too (#269): with the lock held the labels below are the map's from before the
        # write, and a write that ends, or starts and ends, during a later await must not let a start be judged on
        # them. Fails closed.
        wrote, holds = bool(writer and writer.lock.locked()), writer.lock.holds if writer else None
        # Awaited first: the head and its age below are read together, with no await between them (a head report
        # arriving during a read must not pair one report's head with another's time).
        area_labels = await self._plan_area_labels(args)
        connectivity = await self._plan_connectivity(args)
        g = control.gates(self.store)
        # The last awaits: the robot's state below (plan, charger, restart) is read after them, so a plan started
        # from the phone app during a lookup is not missed (#55: a restart must not end it).
        yard = await self.yard_status(self.yard_window(g), g["yard_labels"])    # never from args
        presence = await self.presence()
        t = r.t
        snap_age = round(time.time() - r.snapshot_at, 1) if r.snapshot_at else None
        quiet = g["phone_app_quiet_s"]
        sentry, sentry_age = r.device_setting("sentry")
        # Sentry Mode on sent from here and not reported since: on, whatever the last report said (sentry_held)
        if self.controller.sentry_held(r.device.get("sentry")):
            sentry, sentry_age = True, 0.0
        return {
            "snapshot_age_s": snap_age,
            "route_state": self.link.state,
            "plans": r.plans,
            "error_code": int(t.get("error_code") or 0),
            "battery": t.get("battery"),
            "running": bool(r.run_id) or bool(r.plan_active()) or r.activity == "waypoint",
            "plan_active": r.plan_active(),             # None = not known (a restart needs False, #55)
            "on_charger": on_charger(t) if t.get("charging") is not None else None,
            "restarting": self.restarting(),
            "start_settling": self.controller.start_showing(),
            "planning": t.get("planning"),              # the robot's planning flag (Sentry or the child lock on waits)
            "yard": yard,
            "phone_app_active": self.phone_app_active(quiet),
            "conditions": (r.conditions or {}).get("state"),
            "air_temp_c": self.air_temp_c(),        # ADR 0016's cold floor for a snow head
            "presence": presence,
            "writing": (wrote or writer.lock.locked() or writer.lock.holds != holds) if writer else None,
            "firmware_update": r.ota_in_progress(),     # #232: None unless the robot reports one under way
            # ADR 0009: the head and the age of the message that named it, not the merged snapshot's
            "head_type": r.head_type,
            "area_labels": area_labels,         # which heads each area is for (the plan's head check)
            "sidewalk_ids": control.sidewalk_ids(r.map_raw),   # which of them are sidewalks (their head is the plan's)
            "head_age_s": time.time() - r.head_at if r.head_at else None,    # not rounded: -0.01 is not 0
            # #236: the emergency stop and the age of the message that carried it, read together like the head
            "stop_button": r.stop_button,
            "stop_age_s": time.time() - r.stop_at if r.stop_at else None,
            # ADR 0024: Sentry Mode and the age of the message that carried it, the same way
            "sentry": sentry,
            "sentry_age_s": sentry_age,
            "mini": robotbody.is_mini(getattr(r, "sn", None)),   # the child lock goes to a Yarbo Mini only
            "connectivity": connectivity,       # the robot's answer for the plan's areas (Areas connected, #229)
            "area_names": control.feature_names(r.map_raw),
        }

    async def _plan_connectivity(self, args: dict) -> dict:
        """The robot's check_map_connectivity answer for the plan's areas (Recorder.check_connectivity), or
        {"unknown": why}. Asked only with a plan, and only of a robot that is online, not running and not being
        written to (each of those refuses a start anyway; a write can change what joins up). A start
        (control.FRESH_LABELS) always asks the robot, inside the controller's lock like the head check's read; a
        preview (Live's start checks, the scheduler's look, the Home Assistant summary) may reuse an answer for the
        same areas and the same map up to CONNECTIVITY_REUSE_S old, a refusal too (a firmware that refuses the check
        is not asked on every preview). A preview asks only a robot that is plainly stopped (no plan by its own flags,
        idle or docked), and never queues behind a check already waiting for the robot: that one may be a start's,
        holding the controller's lock. An area the robot calls invalid means the map has changed: it is read again, as
        the app does, once per plan's areas and map read."""
        r = self.rec
        plan = next((p for p in r.plans or [] if p.get("id") == control.plan_id_of(args or {})), None)
        if plan is None:
            return {"unknown": "no such plan"}
        ids = plan.get("areaIds")
        online = bool(r.snapshot_at) and 0 <= time.time() - r.snapshot_at < control.ONLINE_S
        writer = getattr(self, "map_writer", None)
        if not online:
            return {"unknown": "the robot is not reporting"}
        if r.run_id or r.plan_active():
            return {"unknown": "not asked while a plan runs"}
        if writer and writer.lock.locked():
            return {"unknown": "not asked during a write to the robot"}
        key = (repr(ids), r.map_fetched)
        if not control.FRESH_LABELS.get():
            if r.plan_active() is not False or r.activity not in ("idle", "docked"):
                return {"unknown": "not asked while the robot is moving, or the robot does not say it has no plan"}
            hit = self._connectivity_cache.get(key)
            if hit and 0 <= time.time() - hit[0] < CONNECTIVITY_REUSE_S:
                return hit[1]
            if r.connectivity_busy():
                return {"unknown": "a check is in progress; try again in a moment"}
        got = await r.check_connectivity(ids if isinstance(ids, list) else [])
        self._connectivity_cache.pop(key, None)         # an unknown answer replaces a good one (it is not reused)
        if "unknown" not in got or got.get("refused"):
            self._connectivity_cache[key] = (time.time(), got)
            while len(self._connectivity_cache) > CONNECTIVITY_KEPT:
                del self._connectivity_cache[next(iter(self._connectivity_cache))]     # the oldest
        if got.get("invalid") and key not in self._connectivity_woke:
            self._connectivity_woke.append(key)
            r.wake_map()
        return got

    async def _plan_area_labels(self, args: dict) -> dict:
        """The area labels for the head check, as the area settings route reads them (main._area_labels): from the
        map, and where get_map leaves a plan area's labels out, from the robot's own area records. A failed read leaves
        them None, so the check refuses (fail closed). Only a start's plan areas are read, and only when needed.

        When a start is being sent (control.FRESH_LABELS) to a robot that is online, not running and not being written
        to (each of those refuses the start anyway), every plan area is also read from the records. This runs inside
        the controller's lock, so a Pause waits for it (the read's usual timeout: a shorter one would let a late reply
        answer the next reader, as replies match by topic). An area whose record disagrees with the map, or has gone,
        becomes None, so the start is refused until the map is read again, which is asked for at once (ADR 0015):
        never the looser of the two, since a write that ended during the read can leave either one behind. If the read
        fails, the map's labels stand."""
        labels = control.area_labels(self.rec.map_raw)
        plan = next((p for p in self.rec.plans or [] if p.get("id") == control.plan_id_of(args or {})), None)
        walks = control.sidewalk_ids(self.rec.map_raw)        # a sidewalk's head is on the map: no record to read
        missing = [aid for aid in control.unread_areas(plan, labels) if aid in labels and aid not in walks]
        r = self.rec
        online = bool(r.snapshot_at) and 0 <= time.time() - r.snapshot_at < control.ONLINE_S
        writer = getattr(self, "map_writer", None)
        writing = bool(writer and writer.lock.locked())
        check_again = control.FRESH_LABELS.get() and online and not writing and not (r.run_id or r.plan_active())
        fresh = [aid for aid in (plan or {}).get("areaIds") or []
                 if aid in labels and aid not in walks and aid not in missing] if check_again else []
        if missing or fresh:
            try:
                records = await self.rec.read_area_records()
            except Exception as exc:
                log.info("could not read the area records for the head check: %s", type(exc).__name__)
                return labels
            for aid in missing:
                got = (records.get(aid) or {}).get("labels")
                labels[aid] = list(got) if isinstance(got, list) else None
            changed = False
            for aid in fresh:
                if aid not in records:                             # gone from the robot since the map was read
                    labels[aid], changed = None, True
                    continue
                got = records[aid].get("labels")
                if isinstance(got, list) and sorted(map(repr, got)) != sorted(map(repr, labels[aid] or [])):
                    log.info("area %s: labels %r on the robot, %r on the map; refusing this start and reading the "
                             "map again", aid, got, labels[aid])
                    labels[aid], changed = None, True              # relabelled since the map was read: refuse, re-read
            if changed:
                r.wake_map()
        return labels

    # -- scheduler ---------------------------------------------------------------------------------------------
    async def _evaluate_window(self, w: dict):
        if w.get("plan_id") is None:
            return False, [], "no plan chosen for this window"
        ctx = await self.context({"plan_id": w["plan_id"]})
        checks = control.check("start_plan", {"plan_id": w["plan_id"]}, ctx, control.gates(self.store), "scheduler")
        # Raising a confirmation does not need a route to the robot or to know about the phone app or the areas'
        # connectivity (confirming does: it asks the robot again); keep those checks visible but soft.
        # Only for a window that asks first: an auto-start window sends at once, and the send keeps them hard.
        # #236: an emergency stop not known is listed too, for the person who confirms; pressed or locked still refuses.
        # ADR 0024: so is Sentry Mode not known; on still refuses.
        if not w.get("auto_start"):
            for c in checks:
                if c["name"] == "Route to the robot" or (c["ok"] is None and c["name"] in (
                        "Phone app not driving it", "Areas connected", "Emergency stop off", "Sentry Mode off")):
                    c["hard"] = False
                    c["ok"] = c["ok"] or None
        ok, reason = control.verdict(checks, override=False)
        return ok, checks, reason

    def wont_charge(self, start_ts: float | None, end_ts: float | None = None,
                    now: float | None = None) -> dict | None:
        """Why a window from `start_ts` to `end_ts` will find the battery short (#246): the robot is on its charger
        below the start minimum and reports charging_status 4 (not charging: a no-charging period), inside a period
        that lasts past that start, so it can't charge before then. Lasting to the window's end too, the window can't
        start at all; ending inside it, the window may start late (it keeps trying each minute until its end). None
        when that is not so, or not known (no period read, no battery reported, charging started from the app). A
        period that only begins later is not judged: how fast it charges until then is not known."""
        if start_ts is None:
            return None
        now = time.time() if now is None else now
        t, minimum = self.rec.t, control.gates(self.store)["min_battery_pct"]
        battery = t.get("battery")
        known = isinstance(battery, (int, float)) and not isinstance(battery, bool)
        # Status 4 only: in a period the app offers Start Charging (robot-states.md), and then it reports charging.
        if not known or not battery < minimum or telemetry.whole_number(t.get("charging")) != 4:   # NaN is not low
            return None
        until = scheduler_mod.no_charge_until(self.rec.no_charge_periods, now)
        if until is None or until <= start_ts:
            return None
        if end_ts is not None and until < end_ts:
            return reasons.charge_late(battery, minimum, until)
        return reasons.wont_charge(battery, minimum, until)

    def plan_name(self, plan_id) -> str:
        return next((p.get("name") for p in self.rec.plans if p.get("id") == plan_id), f"plan {plan_id}")

    def camera_for_plan(self, plan_id) -> str | None:
        polys = self.store.setting("camera_polygons", {}) or {}
        areas = next((p.get("areaIds") for p in self.rec.plans if p.get("id") == plan_id), []) or []
        feats = (self.rec.map_geojson or {}).get("features", [])
        for f in feats:
            if f["properties"].get("kind") == "areas" and f["properties"].get("id") in areas:
                ring = f["geometry"]["coordinates"][0]
                lon = sum(c[0] for c in ring) / len(ring)
                lat = sum(c[1] for c in ring) / len(ring)
                for cam, poly in polys.items():
                    if point_in_ring(lon, lat, poly):
                        return cam
        cams = self.yard_cameras()
        return cams[0] if cams else None

    async def _raise_pending(self, w: dict, checks: list) -> None:
        date = self.scheduler.occurrence(w, datetime.now())   # an overnight window: the evening it began
        cam = self.camera_for_plan(w["plan_id"])
        pending = {"window_id": w["id"], "date": date, "plan_id": w["plan_id"], "plan": self.plan_name(w["plan_id"]),
                   "window": w.get("name") or f"{w['start']}-{w['end']}", "created": time.time(), "camera": cam,
                   "checks": checks}
        self.store.set_setting("schedule_pending", pending)
        self.store.log_schedule(w["id"], date, "pending", {"plan": pending["plan"]})
        base = self.cfg.panel_url
        await self.notifier.send(
            "start_pending", f"Ready to start {pending['plan']}",
            "All gates pass. Open the panel to confirm (expires in 30 min)."
            + (" Its snow conditions rest on an estimate, not a measured depth, so it asks first."
               if w.get("auto_start") else "")
            + ("" if self.controller.enabled() else " Control is switched off, so confirming will not start it yet."),
            url=f"{base}/#live" if base else None,
            image=self._signed_snapshot(base, cam))

    def _signed_snapshot(self, base: str | None, cam: str | None) -> str | None:
        """The notification's camera image: the phone fetches it with no session, so the link is signed and expires
        within the hour (app/auth.py sign_path)."""
        if not base or not cam:
            return None
        from .auth import Auth
        return base + Auth(self.store).sign_path(f"/api/frigate/snapshot/{cam}.jpg")

    async def _auto_start(self, w: dict) -> None:
        date = self.scheduler.occurrence(w, datetime.now())
        result = await self.controller.send("start_plan", {"plan_id": w["plan_id"]}, actor="scheduler")
        if self._connectivity_unknown_only(result):
            # The look reused a recent answer and the start's own ask got none (a timeout, the Yarbo app asking at the
            # same moment, a late answer still possible). Refused, but not the window's outcome: the next minute looks
            # and asks again. If the window ends this way it is logged as skipped, with this reason.
            log.info("auto-start of window %s refused for now: %s", w.get("id"), result.get("refused"))
            checks, reason = result.get("checks") or [], str(result.get("refused") or "")
            self.scheduler.last_eval[f"{w['id']}:{date}"] = {
                "at": time.time(), "checks": checks, "ok": False, "reason": reason,
                "why": reasons.from_window(checks, reason)}
            return
        self.store.log_schedule(w["id"], date, "started" if result.get("sent") else "failed",
                                {"result": result.get("refused") or result.get("error") or result.get("msg")})
        body = reasons.lines(result.get("why") or []) or str(result.get("refused") or result.get("msg") or "")
        blind = self._start_blind(result)
        if blind:
            body = "\n".join(x for x in (body, blind) if x)
        await self.notifier.send("auto_start", f"{'Started' if result.get('sent') else 'Could not start'} "
                                 f"{self.plan_name(w['plan_id'])}", body)

    def _start_blind(self, result: dict) -> str | None:
        """An automatic start that went while the yard cameras could not be asked (Frigate set up, but no answer). The
        check stays soft for the scheduler, as for a person: the cameras are a second opinion on the robot's own
        detection (design §11), so an outage leaves the start where a panel without Frigate always is. Nobody is
        watching an automatic start, so the notification says so instead."""
        if not result.get("sent") or not self.frigate.enabled or not self.yard_cameras():
            return None
        yard = next((c for c in result.get("checks") or [] if c["name"] == "Yard clear (Frigate)"), None)
        if yard is None or yard["ok"] is not None or not control.gates(self.store).get("yard_clear_required", True):
            return None
        return f"The yard cameras could not be asked before it started ({yard['detail']})."

    @staticmethod
    def _connectivity_unknown_only(result: dict) -> bool:
        """Was a start refused only because Areas connected could not tell? A disconnected or invalid answer, any other
        failed check, or an error is not this."""
        if result.get("sent") or result.get("error") or not result.get("checks"):
            return False
        failed = [c for c in result["checks"]
                  if (c["hard"] and c["ok"] is not True) or (not c["hard"] and c["ok"] is False)]
        return bool(failed) and all(c["name"] == "Areas connected" and c["ok"] is None for c in failed)

    async def _skipped(self, w: dict, why: list[dict], reason: str = "") -> None:
        if any(r["code"] in ("wrong_head", "conditions") for r in why):
            return          # a mower window through the snow season, a snow window with no snow: not news every day
        base = self.cfg.panel_url
        when = "last night" if scheduler_mod.crosses_midnight(w) else "today"     # an overnight window ends next morning
        await self.notifier.send("skipped", f"Skipped {w.get('name') or self.plan_name(w.get('plan_id'))} {when}",
                                 reasons.lines(why) or (reason if reason and reason != "ok" else
                                                        "another start was waiting for confirmation"),
                                 url=f"{base}/#schedule" if base else None)

    async def confirm_pending(self) -> dict:
        """One confirmed start per pending entry. The entry is claimed (read and cleared) with no await in between,
        before the send: a second confirm in the moments the first is sending finds nothing and is refused, instead
        of queueing a second start_plan behind the controller's lock. The claim is never handed back, whatever the
        outcome: a refused start is logged as failed and a person starts again from Live, so nothing goes out twice.
        ADR 0032."""
        p = self.scheduler.pending()
        if not p:
            if self.confirming:
                return {"ok": False, "error": f"{self.confirming.get('plan') or 'that start'} is already being started"}
            return {"ok": False, "error": "nothing is waiting for confirmation"}
        self.scheduler.clear_pending()
        self.confirming = p
        try:
            result = await self.controller.send("start_plan", {"plan_id": p["plan_id"]}, actor="user",
                                                wait="background")
        finally:
            self.confirming = None
        self.store.log_schedule(p["window_id"], p["date"], "confirmed" if result.get("sent") else "failed",
                                {"result": result.get("refused") or result.get("error") or result.get("msg")})
        return result

    def dismiss_pending(self) -> dict:
        p = self.scheduler.pending()
        if p:
            self.store.log_schedule(p["window_id"], p["date"], "dismissed", {})
            self.scheduler.clear_pending()
        return {"ok": True}

    def snow_readings(self, now: float | None = None) -> dict:
        """The start-condition readings now (#156), from the weather rows and the end of the last finished clear."""
        now = time.time() if now is None else now
        clear_end = self.store.last_clear_end()
        rows = self.store.weather_since(now - startconds.LOOKBACK_S)
        return {"values": startconds.readings(rows, now, clear_end), "clear_end": clear_end}

    def _conditions_for_tick(self):
        """conditions(window) for one scheduler tick: the weather is read once, at the first window that needs it."""
        values: list = []

        def conditions(w: dict) -> dict:
            if not values:
                values.append(self.snow_readings()["values"])
            return startconds.evaluate(w["conditions"], values[0])
        return conditions

    def _window_head(self):
        """The head a schedule window is matched against: the last message that itself named a head (Recorder.head_type,
        an int or None), not the merged snapshot's. Its age doesn't matter here: matching only ever skips a window
        quietly, and a window that is judged still meets the start checks, whose head check needs a fresh report."""
        return self.rec.head_type

    async def _scheduler_loop(self) -> None:
        while True:
            try:
                await self.scheduler.tick(datetime.now(), self._window_head(), self._evaluate_window,
                                          self._raise_pending, self._auto_start, self._skipped,
                                          self._conditions_for_tick())
            except Exception:
                log.exception("scheduler tick failed")
            await asyncio.sleep(60)

    # -- guards during a run -----------------------------------------------------------------------------------
    # Each guard watches one condition (someone in the yard, rain, everyone left) and is LEVEL-triggered: while the
    # condition holds and the robot is still working, it keeps sending its pause/dock (every GUARD_RETRY_S) until the
    # robot's state confirms it. A condition counts as cleared only after GUARD_HYST_S without it.
    # Auto-resume (opt-in, gate guard_resume) only undoes a pause the guard itself sent AND saw confirmed, only while
    # the robot has sat paused ever since (no state change, no command from anyone else, same plan session per a fresh
    # plan reply), only within RESUME_MAX_S, and only through the controller's guard-resume interlocks (yard clear on
    # the cameras, someone home, lawn dry, phone app quiet - unknown fails). An unconfirmed resume is not retried.
    # Docking is never undone automatically.
    async def _guard_conditions(self, g: dict) -> dict[str, tuple[bool | None, str]]:
        """key -> (active: True / False / None = unknown, why)."""
        out = {}
        if g["guard_person"] != "ignore":
            yard = await self.yard_status(1, g["yard_labels"])
            live = [e for e in yard["events"] if e.get("in_progress")]
            out["person"] = (bool(live) if yard["ok"] is not None else None,
                             f"{live[0]['label']} on {live[0]['camera']}" if live else "someone in the yard")
            self._yard_blind = yard["detail"] if yard["ok"] is None and yard.get("set_up") else None
        else:
            self._yard_blind = None
        if g["guard_rain"] != "ignore":
            raining = (self.rec.conditions or {}).get("raining")
            out["rain"] = (None if self.rec.conditions is None else bool(raining), "rain")
        if g["guard_everyone_left"] != "ignore":
            present = await self.presence()
            out["away"] = (None if present is None else present is False, "everyone left (Alarmo armed away)")
        if g.get("guard_after_dark", "ignore") != "ignore":
            out["dark"] = (self._left_charger_after_dark(), "it left the charger after dark")
        return out

    def _left_charger_after_dark(self) -> bool:
        """A plan that stopped to charge heads back out by itself when the battery is full, at any hour (seen on a
        real mow, after dark). True from the moment it leaves the charger mid-plan while it is dark at the
        yard, until sunrise, so a second try the same night is sent home too. Not when a person sent it out (their
        command came around the departure), not when it left before sunset, not without the yard's location. The
        armed state and the last charging time are kept in the database, so a panel restart mid-departure keeps it."""
        r, now = self.rec, time.time()
        ref = getattr(r, "gps_ref", None)
        if self._night_out is None and self._dark_kept is None:
            self._dark_kept = self.store.setting("guard_after_dark_state") or {}
            if self._dark_kept.get("run") == r.run_id and now < (self._dark_kept.get("until") or 0):
                self._night_out = r.run_id
            self._charged_at = max(self._charged_at, float(self._dark_kept.get("charged_at") or 0))
        if r.activity == "charging_break":
            self._charged_at, self._left_at = now, None
            if now - self._charged_saved >= 60:
                self._charged_saved = now
                self._keep_dark(charged_at=now)
        elif (r.activity in BUSY and self._left_at is None and 0 < now - self._charged_at < AFTER_CHARGE_S):
            self._left_at = now
            person = self._people_cmd_at() >= self._charged_at - AFTER_CHARGE_S
            if ref and conditions.is_dark(now, *ref) and not person:
                self._night_out = r.run_id
                self._keep_dark(run=r.run_id, until=conditions.next_sunrise_ts(now, *ref) or now + 12 * 3600)
        dark = conditions.is_dark(now, *ref) if ref else None
        if not dark and self._night_out is not None:
            self._night_out = None
            self._keep_dark(run=None, until=None)
        return bool(dark) and self._night_out is not None and self._night_out == r.run_id

    def _keep_dark(self, **change) -> None:
        kept = {**(self.store.setting("guard_after_dark_state") or {}), **change}
        self.store.set_setting("guard_after_dark_state", kept)
        self._dark_kept = kept

    @staticmethod
    def _new_guard() -> dict:
        return {"active": False, "seen_at": 0.0, "since": None, "clear_since": None, "why": "", "notified": False,
                "warned": False, "pending": None, "tried_at": 0.0, "tries": 0, "acted": None, "acted_at": 0.0,
                "owner": None, "snoozed": False, "held": False, "held_at": None}

    def _people_cmd_at(self) -> float:
        """Last time a person told the robot something: this panel (not the guard), the phone app, another client."""
        return max(self.controller.last_human_cmd_at, getattr(self.rec, "foreign_cmd_at", 0) or 0)

    def _drop_ownership(self, why: str) -> None:
        held = [k for k, st in self.guards.items() if st["acted"] == "pause"]
        for k in held:
            self.guards[k].update(acted=None, owner=None)
        if held:
            self.store.event("guard_released", f"guard pause handed back to people: {why}")

    async def _guard_tick(self) -> None:
        r = self.rec
        # ADR 0028: a waypoint drive started in the app is guarded from the start, as a plan is, before it moves and
        # opens a run (manual driving is not: no activity of its own).
        if not (r.run_id or r.plan_active() or r.activity == "waypoint"):
            self.guards.clear()
            self._resume = None
            self._blind_run, self._blind_since = None, None      # an outage is timed afresh in the next run
            return
        if not self.controller.enabled():
            self._drop_ownership("control switched off")
        g = control.gates(self.store)
        # After dark, a pause would leave the robot on the lawn all night: only dock, notify or ignore apply.
        dark = g.get("guard_after_dark", "ignore")
        actions = {"person": g["guard_person"], "rain": g["guard_rain"], "away": g["guard_everyone_left"],
                   "dark": "dock" if dark == "pause" else dark}
        conds = await self._guard_conditions(g)
        now = time.time()
        # ADR 0009: sleet and wet snow read as rain, and that is when the snow blower is needed. With it attached (by a
        # fresh report) the rain guard only notifies, whatever its setting; "ignore" is not in conds at all.
        snow = self._snow_blower(now)
        if actions["rain"] in ("pause", "dock") and "rain" in conds and snow:
            actions["rain"] = "notify"
            conds["rain"] = (conds["rain"][0], "rain (the snow blower carries on)")
        # ADR 0018: snow is cleared when it falls, often at night. For a run that has named the snow blower the
        # after-dark guard does not apply: dropped here like a guard set to "ignore", so nothing is sent and nothing
        # is notified. Judged for the run, not by a fresh report, so a dropout mid-clear does not bring the guard back.
        if self._snow_run():
            conds.pop("dark", None)
        for key in [k for k in self.guards if k not in conds]:      # switched to "ignore" since
            self.guards.pop(key)
        for key, (active, why) in conds.items():
            st = self.guards.setdefault(key, self._new_guard())
            if active:
                st.update(seen_at=now, why=why)
            on = bool(active) or (st["active"] and (active is None or now - st["seen_at"] < GUARD_HYST_S))
            if on and not st["active"]:
                st.update(active=True, since=now, clear_since=None, notified=self._guard_carried(key, now),
                          warned=False, snoozed=False, tries=0, held=False, held_at=None)
            elif not on and st["active"]:
                st.update(active=False, clear_since=now)
            if st["active"]:
                self._guard_remember(key, now)
            if st["active"]:
                await self._guard_hold(key, st, actions[key])
        await self._guard_blind(r.run_id or "plan", now)
        await self._guard_confirmations()
        await self._guard_docked(g)
        await self._guard_resume(g)

    async def _guard_blind(self, run, now: float) -> None:
        """Say once per run when the person guard can't ask the yard cameras (Frigate set up, but no answer). The guard
        then stays quiet, like a guard with nothing to see, so without this the owner would not know it is not
        watching. It sends nothing to the robot: the cameras are a second opinion on the robot's own person detection
        (design §11), so an outage leaves the run where a panel without Frigate always is. Not for Frigate that isn't
        set up, or a person guard set to ignore. Only once the cameras have stayed unreachable for BLIND_S, so one
        request that times out is not news."""
        if not self._yard_blind:
            self._blind_since = None
            return
        if self._blind_since is None:
            self._blind_since = now
        if now - self._blind_since < BLIND_S or self._blind_run == run:
            return
        self._blind_run = run
        await self.notifier.send("guard", "Guard: the yard cameras can't be asked",
                                 f"{self._yard_blind}. The person guard can't see the yard until Frigate answers; "
                                 "the robot's own person detection still works.")

    def _snow_blower(self, now: float) -> bool:
        """Is the snow blower attached, by the last message that named a head, while it is fresh?"""
        r = self.rec
        return control.snow_blower(r.head_type, now - r.head_at if r.head_at else None)

    def _snow_run(self) -> bool:
        """ADR 0018: has a message during the open run named the snow blower? A head change ends the run
        (Recorder._head_swapped), so a run that named it once is a snow run until it ends, however old that report
        is by now. No open run, a head not named since the run began, a later message naming another head or no
        whole number at all: not a snow run (fail closed)."""
        r = self.rec
        return (r.run_id is not None and type(r.head_type) is int and r.head_type == control.SNOW_BLOWER
                and r.head_at >= r.run_started > 0)

    def _guard_carried(self, key: str, now: float) -> bool:
        """Is this the same detection as one the previous process already notified (same run, seen within
        GUARD_CARRY_S)? Then it carries on quietly; the guard state itself was in memory and starts again. Only what
        was kept when this process started counts, and each key once: a person who leaves and comes back later in
        the same run is a new detection and is notified."""
        if self._guard_boot is None:
            self._guard_boot = self.store.setting("guard_detections") or {}
        seen = (self._guard_boot.get("keys") or {}).pop(key, None)
        run = self.rec.run_id
        return run is not None and self._guard_boot.get("run") == run and seen is not None and now - seen < GUARD_CARRY_S

    def _guard_remember(self, key: str, now: float) -> None:
        """Keep an active detection in the database (every GUARD_SAVE_S), for _guard_carried after a restart."""
        last = self._guard_saved.get(key, 0.0)
        if now - last < GUARD_SAVE_S:
            return
        self._guard_saved[key] = now
        kept = self.store.setting("guard_detections") or {}
        if kept.get("run") != self.rec.run_id:
            kept = {"run": self.rec.run_id, "keys": {}}
        kept.setdefault("keys", {})[key] = now
        self.store.set_setting("guard_detections", kept)

    async def _guard_hold(self, key: str, st: dict, action: str) -> None:
        """While the condition holds: make sure the robot is paused (or heading home), not just asked once."""
        act, now = self.rec.activity, time.time()
        if action not in ("pause", "dock") or not self.controller.enabled():
            if not st["notified"]:
                st["notified"] = True
                await self.notifier.send("guard", f"Guard: {st['why']}", "notify only" + (
                    "" if self.controller.enabled() else " (control is switched off)"))
            return
        if st["pending"] or st["snoozed"]:
            return
        # held, not acted: a confirmed pause that was handed back to people (not "ours") clears acted, yet the guard
        # did hold the robot during this detection, so a person's resume after it is still their override (#53).
        # Once it has held the robot, counted from that: a command from before it overrides nothing. Not
        # carried over a restart on purpose (the safe side: one more pause, then the person's next resume wins).
        since = st["held_at"] or st["since"] or 0
        if (st["acted"] or st["tries"] or st["held"]) and self._people_cmd_at() > since and act in BUSY:
            # A person resumed or started it while the guard was holding: their call, for this detection only.
            st["snoozed"] = True
            await self.notifier.send("guard", f"Guard: {st['why']}", "overridden by a person for this detection; "
                                     "it applies again the next time the condition appears")
            return
        if act == "moving" and not self.rec.plan_active():
            return                       # driven by hand, no plan: nothing a pause would change
        if (action == "pause" and act in NOT_PAUSABLE) or (action == "dock" and act in NOT_DOCKABLE):
            if not st["notified"]:
                st["notified"] = True
                await self.notifier.send("guard", f"Guard: {st['why']}",
                                         f"nothing sent: the robot is already {self.rec.status()['state']}")
            return
        if now - st["tried_at"] < min(GUARD_RETRY_MAX_S, GUARD_RETRY_S * 2 ** max(0, st["tries"] - 1)):
            return
        r = self.rec
        if not (r.run_id or r.plan_active() or r.activity == "waypoint"):
            return       # the run, plan or drive that let this tick in has ended during its awaits: nothing to hold
        st["tried_at"] = now
        st["tries"] += 1
        cmd = "pause" if action == "pause" else "cmd_recharge"
        result = await self.controller.send(cmd, actor="guard", wait=False)
        if result.get("sent"):
            st["pending"] = {"cmd": cmd, "action": action, "at": now}
            if not st["notified"]:
                st["notified"] = True
                await self.notifier.send("guard", f"Guard: {st['why']}", f"{action}: sent (the {GUARD_RULES[key]}, "
                                         "Settings → Run rules → During a run)")
        elif not st["warned"]:
            st["warned"] = True
            await self.notifier.send("guard", f"Guard: {st['why']}",
                                     f"{action} NOT sent ({result.get('refused') or result.get('error')}); retrying")

    async def _guard_confirmations(self) -> None:
        """Watch the robot's state for the guard commands sent with wait=False."""
        r, now = self.rec, time.time()
        for key, st in self.guards.items():
            p = st["pending"]
            if not p:
                continue
            timeout, test, meaning = control.CONFIRM[p["cmd"]]
            if test(r.t):
                # Own the pause only if it is clearly ours: it landed after we sent it and nobody else spoke since.
                ours = (r.activity_at >= p["at"] - 1 and self._people_cmd_at() < p["at"]
                        and self.phone_app_seen_at() < p["at"] and r.plan is not None and r.plan.active
                        and r.plan.session is not None)
                st.update(pending=None, acted=p["action"], acted_at=now, warned=False, tries=0, held=True,
                          held_at=st["held_at"] or now,
                          owner={"activity_at": r.activity_at, "session": r.plan.session} if ours else None)
                await self.notifier.send("guard", f"Guard: {st['why']}", f"{p['action']}: done, {meaning}" + (
                    ". On a real run, Return to dock ended the plan: the next schedule window starts it again"
                    if key == "dark" else ""))
            elif now - p["at"] > timeout:
                st["pending"] = None
                if st["tries"] in (1, 3):
                    await self.notifier.send("guard", f"Guard: {st['why']}", f"{p['action']}: no change seen in "
                                             f"{timeout} s" + ("; sending again" if st["tries"] == 1 else
                                                               " after 3 tries; still trying, check the robot"))
        rs = self._resume
        if rs:
            timeout, test, meaning = control.CONFIRM["resume"]
            if test(r.t) or now - rs["at"] > timeout:
                self._resume = None
                for k in rs["keys"]:
                    if k in self.guards:
                        self.guards[k].update(acted=None, owner=None)
                ok = test(r.t)
                await self.notifier.send("guard", "Guard: resume", f"done, {meaning}" if ok else
                                         f"no change seen in {timeout} s; left paused for a person")

    async def _guard_resume(self, g: dict) -> None:
        r, now = self.rec, time.time()
        held = [k for k, st in self.guards.items() if st["acted"] == "pause"]
        if not held or self._resume:
            return
        sts = [self.guards[k] for k in held]
        first = min(st["acted_at"] for st in sts)
        # Ownership: the robot must have sat paused, untouched, ever since the guard's pause was confirmed.
        # ...and still paused for the guard's reason (1): an e-stop, bumper, stuck, fault or rain pause on top of
        # it is the robot's own call and must never be resumed by the panel.
        if (r.activity != "paused" or not control.CONFIRM["pause"][1](r.t)
                or any(st["owner"] is None or st["owner"]["activity_at"] != r.activity_at for st in sts)):
            self._drop_ownership(f"the robot is now {r.status()['state']}")
            return
        if self._people_cmd_at() > first or self.phone_app_seen_at() > first:
            self._drop_ownership("someone else sent the robot a command")
            return
        if any(not st["owner"]["session"] for st in sts):
            self._drop_ownership("the paused plan could not be identified")
            return
        if not g["guard_resume"]:
            return
        if now - first > RESUME_MAX_S:
            self._drop_ownership(f"paused over {RESUME_MAX_S // 60} min")
            await self.notifier.send("guard", "Guard: not resuming", "paused too long; resume it yourself")
            return
        after = float(g["guard_resume_after_min"]) * 60
        if any(st["active"] or st["pending"] for st in self.guards.values()):
            return
        if any(st["clear_since"] is None or now - st["clear_since"] < after for st in sts):
            return
        if now - self._guard_cmd_at < GUARD_GAP_S:
            return
        self._guard_cmd_at = now
        preview = await self._resume_as_guard(g)
        if not preview.get("would_send"):
            self._guard_cmd_at = now + RESUME_BACKOFF_S - GUARD_GAP_S     # look again in 5 min, not every minute
            if not any(st["warned"] for st in sts):
                for st in sts:
                    st["warned"] = True
                await self.notifier.send("guard", "Guard: not resuming yet", str(preview.get("reason")))
            return
        try:
            plan = parse_plan_feedback(await r.request("get_plan_feedback", timeout=10))
        except Exception as exc:
            log.info("guard resume: no plan status (%s)", exc)
            return
        sessions = {st["owner"]["session"] for st in sts}
        if plan is None or not plan.active or plan.session not in sessions:
            self._drop_ownership("the paused plan is no longer the one in progress")
            return
        result = await self._resume_as_guard(g, send=True)
        whys = ", ".join(st["why"] for st in sts)
        if result.get("sent"):
            self._resume = {"at": now, "keys": held}
            await self.notifier.send("guard", "Guard: resuming", f"clear for {after / 60:g} min after {whys}")
        elif not any(st["warned"] for st in sts):
            for st in sts:
                st["warned"] = True
            await self.notifier.send("guard", "Guard: not resuming yet", str(result.get("refused") or result.get("error")))

    async def _resume_as_guard(self, g: dict, send: bool = False) -> dict:
        """The guard's own resume, previewed or sent. Its yard check looks back over the resume delay when that is
        longer than the start's window: the yard has to have been clear that long."""
        window = _GUARD_YARD_MIN.set(max(float(g["guard_resume_after_min"]), float(g["yard_clear_minutes"])))
        try:
            if send:
                return await self.controller.send("resume", {}, actor="guard", wait=False)
            return await self.controller.preview("resume", {}, actor="guard")
        finally:
            _GUARD_YARD_MIN.reset(window)

    async def _guard_docked(self, g: dict) -> None:
        """A guard sent the robot home, the cause has gone, and the robot heads back out by itself (a mid-plan
        charging break resumes on its own). That is a resume nobody checked: run the guard-resume interlocks and,
        if they fail, send it home again."""
        r = self.rec
        for st in self.guards.values():
            if st["acted"] != "dock" or st["active"] or st["pending"] or r.activity not in BUSY:
                continue
            preview = await self._resume_as_guard(g)
            if preview.get("would_send"):
                st.update(acted=None, owner=None)
                await self.notifier.send("guard", f"Guard: {st['why']}",
                                         "the robot went back out by itself; the resume checks pass")
            elif self.controller.enabled() and time.time() - st["tried_at"] >= GUARD_RETRY_S:
                st["tried_at"] = time.time()
                result = await self.controller.send("cmd_recharge", actor="guard", wait=False)
                if result.get("sent"):
                    st["pending"] = {"cmd": "cmd_recharge", "action": "dock", "at": time.time()}
                await self.notifier.send("guard", f"Guard: {st['why']}", "the robot went back out by itself but "
                                         f"{preview.get('reason')}; sending it home again")

    async def _guard_loop(self) -> None:
        while True:
            await asyncio.sleep(5)
            try:
                self.controller.keep_awake_tick()           # §13: say when the Cameras tile's keep-awake has stopped
            except Exception:
                log.exception("keep-awake check failed")
            try:
                await self._guard_tick()
            except Exception:
                log.exception("guard check failed")

    def guard_status(self) -> list[dict]:
        return [{"key": k, "active": st["active"], "why": st["why"], "acted": st["acted"],
                 "pending": (st["pending"] or {}).get("action"), "since": st["since"],
                 "clear_since": st["clear_since"]} for k, st in self.guards.items()]

    # -- alerts and maintenance --------------------------------------------------------------------------------
    async def _alert_loop(self) -> None:
        last_maint_day = None
        while True:
            await asyncio.sleep(30)
            try:
                t = self.rec.t
                err = int(t.get("error_code") or 0)
                if err and err != self._last_error:
                    await self.notifier.send("robot_error", "Yarbo error", f"error code {err}")
                self._last_error = err
                await self._check_robot_alerts()
                await self._check_fence()
                await self._check_charging()
                await self._check_restart()
                head = t.get("head_type")
                if head is not None and self._head is not None and head != self._head:
                    n = (self.store.setting("head_changes", 0) or 0) + 1
                    self.store.set_setting("head_changes", n)
                    await self.notifier.send("head_changed", "Head changed", f"now {self.rec.status()['robot']['head']}")
                if head is not None:
                    self._head = head
                self._maintenance_head()
                if self.cloud.state == "needs login" and not self._cloud_alerted:
                    await self.notifier.send("cloud_login", "Yarbo cloud needs a new sign-in",
                                             "Settings → Yarbo account")
                    self._cloud_alerted = True
                elif self.cloud.state == "connected":
                    self._cloud_alerted = False
                today = datetime.now().strftime("%Y-%m-%d")
                if today != last_maint_day and datetime.now().hour >= 8:
                    last_maint_day = today
                    due = [i for i in self.maintenance()["items"] if i["remind"]]
                    if due:
                        await self.notifier.send("maintenance", "Maintenance due",
                                                 ", ".join(f"{i['name']} ({i['due']})" for i in due))
            except Exception:
                log.exception("alert check failed")

    async def _check_fence(self) -> None:
        """#322: notify once when the Smart Cover reports it left its electronic fence (patrol_feedback), once more
        when it reports it is back. Untested on a robot: the message is a static read, never seen here yet."""
        out = getattr(self.rec, "out_of_fence", None)
        if out is True and not self._fence_out:
            url = f"{self.cfg.panel_url}/#live" if self.cfg.panel_url else None
            await self.notifier.send("out_of_fence", "Smart Cover left its electronic fence",
                                     "reported by its patrol messages (untested on a robot); check the map and cameras",
                                     url=url)
        elif out is False and self._fence_out:
            await self.notifier.send("back_in_fence", "Smart Cover is back inside its electronic fence",
                                     "reported by its patrol messages")
        self._fence_out = out is True

    async def _check_robot_alerts(self) -> None:
        """Stuck (the robot's flag, or progressing without getting anywhere) and lost contact during a run. Each
        notifies once and once more when it clears; stuck clears only when the robot really got somewhere (or
        stopped working), so a robot rocking on the spot does not flap."""
        r = self.rec
        t, tr = r.t, r.trouble()
        url = f"{self.cfg.panel_url}/#live" if self.cfg.panel_url else None
        # The robot's own stuck signals (flag, pause reason 6, recharge -9) or the panel's stall detection. The flag
        # alone is not trusted (docs/dev/robot-states.md): it comes on for a few seconds in normal work, a snow blower
        # reversing to throw included, so it raises the alert only once it has held with the wheels stopped
        # (Recorder._track_flag, timed per message). Once raised, the plain flag still counts as stuck, so a robot
        # rocking to get free does not clear and raise the alert again.
        own = t.get("planning_paused") == 6 or t.get("recharging") == -9
        robot_stuck = own or bool(tr.get("flag_held"))
        still_stuck = own or bool(t.get("stuck"))
        stuck_now = robot_stuck or tr["stalled"]
        x, y = t.get("x"), t.get("y")
        # Standing still without a fix, blades stopped: the robot waits for its fix (not stuck). Said once, and
        # once more when it drives on; if it still stands once the fix is back, the stuck alert below takes over.
        rtk_wait = tr.get("rtk_wait", False) and not robot_stuck and self._stuck_at is None
        if rtk_wait and not self._rtk_wait:
            self._rtk_wait = True
            # Only a mower has blades to report; with any other head the wait is said without them (#134).
            blades = ", blades stopped" if telemetry.head_kind(t.get("head_type")) == "mower" else ""
            await self.notifier.send("stuck", "Yarbo is waiting for an RTK fix",
                                     f"{r.status()['state']}{blades}, no RTK fix for {tr['stalled_s'] / 60:.0f} "
                                     "min; it carries on by itself once the fix is back", url=url)
        elif self._rtk_wait and not tr.get("rtk_wait", False) and not tr["lost_contact"] \
                and (tr.get("data_age_s") or 0) <= 60:          # stale data says nothing about the fix
            self._rtk_wait = False
            await self.notifier.send("stuck", "Yarbo is no longer waiting for an RTK fix",
                                     f"RTK {telemetry.rtk_label(t.get('rtk_status'))}; the robot is {r.status()['state']}")
        if self._stuck_at is None:
            if stuck_now:
                self._stuck_at = (x, y)
                why = ("the robot reports it is stuck" if robot_stuck else
                       f"{r.status()['state']} but it has not moved in {tr['stalled_s'] / 60:.0f} min")
                await self.notifier.send("stuck", "Yarbo may be stuck", f"{why}; check the map and cameras", url=url)
        else:
            sx, sy = self._stuck_at
            moved = None not in (x, y, sx, sy) and ((x - sx) ** 2 + (y - sy) ** 2) ** 0.5 > STUCK_CLEAR_M
            if r.activity not in PROGRESSING and not still_stuck:
                self._stuck_at = None
                await self.notifier.send("stuck", "Stuck alert cleared", f"the robot is now {r.status()['state']}")
            elif moved and not (still_stuck or tr["stalled"]):
                self._stuck_at = None
                await self.notifier.send("stuck", "Yarbo is moving again",
                                         f"more than {STUCK_CLEAR_M:g} m from where it got stuck")
        st = r.status()
        first = not self._codes                 # after a restart: learn the current codes, do not re-announce them
        for key, label in (("plan_error", "Plan error"), ("recharge_error", "Return-to-dock error")):
            now_err = st.get(key)
            if key == "recharge_error" and t.get("recharging") == -9:
                now_err = None                  # "stuck" is already the stuck alert
            if now_err and now_err != self._codes.get(key) and not first:
                await self.notifier.send("robot_error", f"Yarbo: {label}", now_err, url=url)
            self._codes[key] = now_err
        # The robot paused itself (bumper, e-stop, rain...): say why and what to do, once per pause. Stuck has its
        # own alert above; a charging break is routine.
        paused = getattr(r, "run_id", None) is not None and getattr(r, "activity", None) == "paused"
        held = reasons.from_pause(t.get("planning_paused")) if paused else None
        code = held["code"] if held else None
        if code != self._pause_code and held and code not in ("stuck", "charging_break") and not first:
            await self.notifier.send("robot_paused", f"Yarbo paused: {held['title']}", held["fix"], url=url)
        self._pause_code = code
        if tr["lost_contact"] and self._lost_since is None:
            self._lost_since = r.update_at
            await self.notifier.send("lost_contact", "No data from Yarbo",
                                     f"the panel has had nothing from the robot for {tr['data_age_s'] / 60:.0f} min "
                                     "during a run (weak network, out of range, or the Yarbo cloud is down)", url=url)
        elif not tr["lost_contact"] and self._lost_since is not None:
            gap = max(0.0, r.update_at - self._lost_since)
            self._lost_since = None
            await self.notifier.send("lost_contact", "Yarbo is reporting again",
                                     f"after about {gap / 60:.0f} min without data")

    def _heard_at(self) -> float | None:
        return max(self.rec.update_at or 0.0, self.rec.heartbeat_at or 0.0) or None

    def _restart_track(self, now: float) -> dict:
        """The restart being followed, reset for a new one, with the moment the robot was first seen quiet (no word
        for control.RESTART_GAP_S after the send). Asked on every check and every 30 s alert tick, so a two-minute
        silence is always seen."""
        at, st = self.controller.restart_at, self._restart
        if st["at"] != at:
            st.update(at=at, quiet_at=None, back_at=None, charge_checked=False, silent_said=False)
        if at is not None and st["quiet_at"] is None and now - max(self._heard_at() or 0.0, at) >= control.RESTART_GAP_S:
            st["quiet_at"] = now
        return st

    def restarting(self) -> bool:
        """A restart this panel sent is under way (control.restarting): the robot is expected to be silent."""
        now = time.time()
        st = self._restart_track(now)
        return control.restarting(self.controller.restart_at, self._heard_at(), now, st["quiet_at"])

    def restart_status(self) -> dict | None:
        at = self.controller.restart_at
        if at is None or time.time() - at > RESTART_SHOW_S:
            return None
        return {"at": at, "restarting": self.restarting(), "back_at": self._restart["back_at"]}

    async def _check_restart(self) -> None:
        """After a restart (#55): an event when the robot is heard again, and a look at its charging a little later.
        Seen once, the robot came back with its charging off; the panel says so and sends nothing (switching charging
        back on is a separate command). No word at all within control.RESTART_MAX_S is said too."""
        now = time.time()
        at, st = self.controller.restart_at, self._restart_track(now)
        if at is None:
            return
        if st["back_at"] is None:
            heard = self._heard_at()
            if st["quiet_at"] and heard and heard > st["quiet_at"]:
                st["back_at"] = heard
                self.store.event("robot_restarted", f"the robot is reporting again, {heard - at:.0f} s after the "
                                                    "restart was sent")
            elif now - at >= control.RESTART_MAX_S and not st["silent_said"]:
                st["silent_said"] = True
                if st["quiet_at"] is None:      # it never went quiet: the restart may not have happened
                    self.store.event("robot_restarted", "the robot kept reporting after the restart was sent; it "
                                                        "may not have restarted")
                else:
                    await self.notifier.send("lost_contact", "No word from Yarbo after its restart",
                                             f"nothing from the robot {control.RESTART_MAX_S // 60} min after the "
                                             "restart was sent; check it in the Yarbo app or at the robot")
            return
        # Its charging is judged on a full report from after it came back, never on the merged one from before.
        if (not st["charge_checked"] and now - st["back_at"] >= RESTART_CHARGE_CHECK_S
                and (self.rec.snapshot_at or 0) > st["back_at"]):
            st["charge_checked"] = True
            # A run since it came back explains a robot off its charger: only an idle one is said.
            if not on_charger(self.rec.t) and not (self.rec.run_id or self.rec.plan_active()):
                url = f"{self.cfg.panel_url}/#health" if self.cfg.panel_url else None
                await self.notifier.send("charging", "Yarbo isn't charging after its restart",
                                         "it was on its charger when it restarted and now reports no charging. Check "
                                         "it sits on the dock, or switch wireless charging on in the Yarbo app.",
                                         url=url)

    async def _check_charging(self) -> None:
        """charging_status 3, 4 and 5 (docs/dev/robot-states.md): an Events line when the robot enters one, and a
        notification for 3, charging failed, since a robot that does not charge is not ready for the next window.
        Once per episode: the value must leave and come back to be said again. After a restart the current value is
        learnt, not announced (as for the plan and recharge errors). No data says nothing, so it is not a change."""
        code = telemetry.whole_number(self.rec.t.get("charging"))
        if code is None:
            return
        prev = self._charge_code
        self._charge_code = code
        known = telemetry.charging_status(code)
        if prev is _UNSEEN or code == prev or not known:
            return
        label, meaning = known
        if code == 3:
            url = f"{self.cfg.panel_url}/#live" if self.cfg.panel_url else None
            await self.notifier.send("charging", f"Yarbo: {label}", meaning, url=url)   # the notifier logs the event
        else:
            self.store.event("charging", f"{label}: {meaning}")

    def _maintenance_head(self) -> None:
        """Pause or resume the maintenance items when the reported head changes, so a pause starts at the change and
        not at the next look at the list. Remembered only once it worked: a failure is tried again next time."""
        head = self.rec.head_type
        if head != self._maint_head:
            self.maintenance()
            self._maint_head = head

    def maintenance(self) -> dict:
        counters = maintenance.counters_from(self.store, self.store.setting("head_changes", 0) or 0)
        items = self.store.setting("maintenance_items")
        have, saved = self.store.setting("maintenance_defaults") or 0, items
        if items is None:
            items = maintenance.default_items(counters)
        elif have < maintenance.DEFAULTS_VERSION:
            if have < 2:                    # first: the stored counts, before anything new is counted from now
                items = maintenance.keep_mow_counts(items, maintenance.mows_added(self.store))
            if have < 1:
                items = maintenance.upgrade(items, counters)
                self.store.event("maintenance_defaults",
                                 "maintenance intervals set to Yarbo's recommendations where unset")
            items = maintenance.add_heads(items, counters)
            self.store.event("maintenance_defaults", "maintenance items carry a head: snow blower items added, and "
                                                     "the other head's items pause")
        # The last message that itself named a head (Recorder.head_type), as the schedule uses; None changes nothing.
        items, changed = maintenance.apply_head(items, counters, self.rec.head_type)
        if changed or items is not saved:
            self.store.set_setting("maintenance_items", items)
            self.store.set_setting("maintenance_defaults", maintenance.DEFAULTS_VERSION)
        return {"counters": counters, "items": maintenance.status(items, counters), "units": maintenance.UNITS,
                "heads": maintenance.HEAD_NAMES}

    # -- follow-cam --------------------------------------------------------------------------------------------
    FOLLOW_HOLD_S = 10

    def follow_camera(self) -> dict:
        """The camera whose coverage holds the robot, and `covered`: whether any coverage holds it (Live's camera layout
        shows the map instead when none does). A new answer must hold for FOLLOW_HOLD_S before the follow-cam switches:
        a docked robot's position jitters across the edge of two coverages, and every switch restarts the live stream
        or swaps the big picture."""
        pick = self._follow_pick()
        now, cur = time.time(), self._follow
        key = lambda d: (d["camera"], d["covered"])
        if cur and key(pick) != key(cur) and cur["camera"] in (self.store.setting("camera_polygons", {}) or {}):
            if self._follow_next[0] != key(pick):
                self._follow_next = (key(pick), now)
            if now - self._follow_next[1] < self.FOLLOW_HOLD_S:
                return cur
        self._follow, self._follow_next = pick, (None, 0.0)
        return pick

    def _follow_pick(self) -> dict:
        pos = self.rec.status()["robot"]["position"]
        polys = self.store.setting("camera_polygons", {}) or {}
        if pos.get("lon") is not None:
            for cam, ring in polys.items():
                if point_in_ring(pos["lon"], pos["lat"], ring):
                    return {"camera": cam, "covered": True, "reason": "covers the robot's position"}
        cams = self.yard_cameras()
        return {"camera": cams[0] if cams else None, "covered": False,
                "reason": "no camera polygon covers the robot; showing the first yard camera" if cams else
                          "choose yard cameras in Settings"}

    def why_now(self) -> dict:
        """What Live shows under "why": the robot's own reason for a pause, and how the last run ended when it did
        not finish its plan (within the last 12 h)."""
        t = self.rec.t
        paused = self.rec.run_id is not None and self.rec.activity == "paused"
        held = reasons.from_pause(t.get("planning_paused")) if paused else None
        last = None
        if self.rec.run_id is None:
            runs = self.store.runs(1)
            if runs and runs[0].get("ended") and time.time() - runs[0]["ended"] < 12 * 3600:
                last = reasons.from_end(runs[0].get("end_reason"))
                if last:
                    last = {**last, "run_id": runs[0]["id"], "ended": runs[0]["ended"]}
        return {"held": held, "last_run": last}

    def status(self) -> dict:
        return {"cloud": self.cloud.status(), "control_enabled": self.controller.enabled(), "why": self.why_now(),
                "map_write_enabled": bool(self.store.setting("map_write_enabled", False)),
                "frigate": self.frigate.status(), "notify": self.notifier.channels(),
                "pending": self.scheduler.pending(), "guards": self.guard_status(),
                "last_command": self.controller.last, "link": self.link.status(), "restart": self.restart_status(),
                "phone_app_seen_s": (round(time.time() - max(self.phone_app_at, self.rec.app_stream_at))
                                     if max(self.phone_app_at, self.rec.app_stream_at) else None)}
