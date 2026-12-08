/* Phase 2 UI: control, pending confirmations, follow-cam, schedule, maintenance, camera polygons (Settings is settings.js).
   Loaded after app.js and uses its helpers (h, fill, kv, card, chip, getJSON, putJSON, state, setSource, toast…).
   Commands only go out through POST /api/control/send or the pending confirmation, both behind the server's
   catalogue, master switch and interlocks. */
"use strict";

const DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];
// As app/ops.py: the states in which a pause or a return to dock would do nothing.
const NOT_PAUSABLE = new Set(["paused", "charging_break", "returning", "docking", "docked", "idle"]);
const NOT_DOCKABLE = new Set(["charging_break", "returning", "docking", "docked"]);
const ops = { followTimer: null, pinnedCam: null, confirm: null, editing: null, drawing: null, planId: null, watch: null,
              mode: savedLiveMode(), camAway: false, arm: null, sending: null, mini: null, feed: null, runSend: null };
// While a confirmed command is on its way (ops.runSend, until its result is shown), no second one is offered but one
// that only stops the robot or sends it home: those are never held up (the emergency card has its own, ops.sending).
const SAFE_WHILE_SENDING = new Set(["stop", "pause", "cmd_recharge"]);
const sendingBlocks = (cmd) => !!ops.runSend && !SAFE_WHILE_SENDING.has(cmd);

// A run command the panel has not answered within SEND_WAIT_MS: the request left, so it may have reached the robot,
// and the toast says so rather than "not sent". The page keeps holding it (the caller's ops.sending / ops.runSend)
// until the answer is in, so the same command can't be sent a second time while the first may still be going; Stop,
// Pause and Return to dock are never held up by it (SAFE_WHILE_SENDING). report(answer) runs when the answer comes.
// Resolves when the request settles, answered or failed.
const SEND_WAIT_MS = 20000;
const mayHaveBeenSent = (label) => `${label}: may have been sent. The panel did not answer in ${SEND_WAIT_MS / 1000} s; `
  + "check the robot and Events before sending it again.";
function sendWithin(request, label, report) {
  const timer = setTimeout(() => toast(mayHaveBeenSent(label)), SEND_WAIT_MS);
  return request.then(report).catch((err) => toast(err.message)).finally(() => clearTimeout(timer));
}

// A view opened straight from its URL can render before the first SSE status arrives.
async function currentStatus() {
  if (!state.status) { try { state.status = await getJSON("/api/status"); } catch { /* the stream will fill it */ } }
  return state.status || {};
}

function checkList(checks) {
  return h("ul", { class: "rules" }, (checks || []).map((c) => h("li", null,
    dot(c.ok === true ? GREEN : c.ok === false ? (c.hard ? CORAL : AMBER) : MUTED),
    h("span", null, h("b", null, c.name), " ", h("span", { class: "muted" }, c.detail),
      c.ok === false && !c.hard ? h("span", { class: "muted" }, " (soft)") : null))));
}

// Why it cannot run (app/why.py): what is wrong, what fixes it, and where. The same words on Live, Schedule and runs.
const WHY_COLOR = { block: CORAL, warn: AMBER, info: MUTED };
function whyList(reasons) {
  return h("ul", { class: "rules whylist" }, (reasons || []).map((r) => h("li", null,
    dot(WHY_COLOR[r.severity] || MUTED),
    h("span", null, h("b", null, r.title), r.detail ? h("span", { class: "muted" }, ` · ${r.detail}`) : null,
      r.until ? h("span", { class: "muted" }, ` · no charging until ${clock(r.until)}`) : null,
      r.fix ? h("span", { class: "whyfix" }, r.fix, r.link ? [" ", h("a", { href: r.link }, "→")] : null) : null))));
}
const whyHead = (reasons) => `${reasons[0].title}${reasons.length > 1 ? ` (+${reasons.length - 1} more)` : ""}`;

// Live: the robot paused itself, or the last run ended without finishing its plan.
function whyCard(w) {
  if (!w || (!w.held && !w.last_run)) return null;
  const items = [w.held, w.last_run].filter(Boolean);
  return h("div", { class: `card${w.held && w.held.severity === "block" ? " attention" : ""}` },
    h("p", { class: "label" }, w.held ? "Why it stopped" : "Last run"),
    whyList(items),
    w.last_run ? h("p", { class: "muted tiny m-0 mt-4" },
      h("a", { href: `#runs/${w.last_run.run_id}` }, "Open the run"), ` · ended ${when(w.last_run.ended)}`) : null);
}

/* --------------------------------------------------------------- chips */
const GUARD_NAMES = { person: "Person guard", rain: "Rain guard", away: "Everyone-left guard", dark: "After-dark guard" };
/* What a screen reader is told when a status update changes something the reader did not ask for (announce() in
   app.js): a run starting or ending, a guard pausing or docking the robot, the robot reporting an error, a run waiting
   for a yes. `prev` is the status before (null on the first: nothing is said about what was already so). Returns
   [{ text, urgent }]. */
function statusAnnouncements(prev, s) {
  if (!prev || !s) return [];
  const out = [], say = (text, urgent = false) => out.push({ text, urgent });
  if (s.run && (!prev.run || prev.run.id !== s.run.id)) say("A run started.");
  else if (!s.run && prev.run) say("The run ended.");
  const acted = (st) => Object.fromEntries(((st.ops && st.ops.guards) || []).filter((g) => g.acted).map((g) => [g.key, g]));
  const was = acted(prev);
  for (const [key, g] of Object.entries(acted(s))) {
    if (was[key] && was[key].acted === g.acted) continue;
    say(`${GUARD_NAMES[key] || "A guard"} ${g.acted === "dock" ? "sent the robot to its dock" : "paused the robot"}` +
        `${g.why ? `: ${g.why}` : ""}.`, true);
  }
  const err = (st) => (st.state === "error" ? String((st.robot && st.robot.error_code) || "") || "unknown" : null);
  if (err(s) && err(s) !== err(prev)) say(`The robot reports an error (code ${err(s)}).`, true);
  const waiting = (st) => (st.ops && st.ops.pending ? st.ops.pending.plan : null);
  if (waiting(s) && waiting(s) !== waiting(prev)) say(`A run is waiting for you to start it: ${waiting(s)}.`);
  return out;
}

// The top bar's alerts from ops (a run waiting for a yes, guards); also where a command's result is announced.
function opsAlerts(s) {
  const o = s.ops;
  if (!o) return [];
  const lc = o.last_command, w = ops.watch;
  if (w && lc && lc.at === w.at && lc.done) {
    toast(lc.confirmed ? `${w.label}: done, ${lc.confirm}` : lc.confirmed === false ? `${w.label}: sent, but ${lc.confirm}`
          : `${w.label}: sent (${lc.confirm})`);
    ops.watch = null;
  }
  return [
    o.pending ? alertChip("#live", AMBER, h("b", null, "Waiting for you"), ` · ${o.pending.plan}`) : null,
    ...(o.guards || []).filter((g) => g.active || g.acted).map((g) =>
      titled(alertChip("#settings/rules", AMBER, h("b", null, GUARD_NAMES[g.key] || "Guard"),
                       ` · ${g.acted === "pause" ? "paused for" : g.acted === "dock" ? "docked for" : "seeing"} ${g.why}`),
             `${GUARD_NAMES[g.key] || "A guard"}: Settings → Run rules → During a run`)),
  ];
}

// The top bar's switches, which it shows as one group.
function opsSwitches(s) {
  const o = s.ops;
  if (!o) return [];
  return [
    switchChip("control_enabled", "Control", o.control_enabled, "let the panel send commands to the robot"),
    state.view === "studio" ? switchChip("map_write_enabled", "Map writing", o.map_write_enabled, "let Map Studio change the robot's map") : null,
  ];
}

// Grouped with the other connection chips (HaLow, Wi-Fi, RTK) in the top bar: "Cloud" while connected, else its state.
function cloudChip(s) {
  const c = s.ops && s.ops.cloud;
  if (!c) return null;
  const ok = c.state === "connected";
  return titled(chipLink("#settings/account", ok ? GREEN : c.state === "needs login" ? CORAL : MUTED,
                         connLabel("Cloud", ok ? "" : `: ${c.state}`)),
                `Yarbo cloud: ${c.state}`);
}

// A switch in the top bar: on asks for ENABLE (as in Settings → Safety), off is one click. Logged as in Settings.
function switchChip(key, label, on, what) {
  return h("button", { type: "button", class: `chip switchchip${on ? " on" : ""}`, "aria-pressed": on ? "true" : "false",
                       title: on ? `${label} is on: click to switch it off` : `Switch ${label.toLowerCase()} on…`,
    onclick: async () => {
      if (!on && !(await askEnable(label.toLowerCase(), what))) return;
      try { await putJSON(`/api/settings/${key}`, !on); toast(`${label} ${on ? "off" : "on"}.`); }
      catch (e) { toast(e.message); return; }
      try { state.status = await getJSON("/api/status"); renderChips(state.status); } catch { /* the stream catches up */ }
      if (state.view === "settings") renderSettings();
    } },
    h("span", { class: "minitrack", "aria-hidden": "true" }), label, h("span", { class: "swstate" }, on ? " ON" : " off"));
}

/* -------------------------------------------------------- live extras */
// Live, top to bottom: what the robot is doing, a run waiting for a yes, Control, the follow-cam. In the camera
// layout the follow-cam takes the map's slot, the emergency buttons lead the panel and the small map comes next.
// When no camera's coverage holds the robot (and none is pinned), the camera layout puts the map back in the big
// slot until one does; the emergency buttons stay at the top of the panel. On a phone the map layout's panel sits under
// the map, so during a run the emergency buttons lead it there too (Control's own buttons are a screen further down).
const PHONE_LIVE = STACKED;
PHONE_LIVE.addEventListener("change", () => { if (state.view === "live") refreshLive(); });
const runGoing = (s) => !!s.run || (!!s.activity && !["docked", "idle"].includes(s.activity));
async function liveExtras(s) {
  const o = s.ops || {};
  // Live can render before the map's plan list arrives; an empty picker would send plan_id 0.
  if (!state.plansCache.length) { try { state.plansCache = (await getJSON("/api/plans")).plans || []; } catch { /* none yet */ } }
  const [fc, robotCams] = await Promise.all([followCamData(), camerasCard(s)]);   // cameras.js: the robot's own cameras
  const rest = [whyCard(o.why), o.pending ? pendingCard(o.pending, o.control_enabled) : null, controlCard(s),
                robotCams];
  if (ops.mode === "camera") {
    const away = !fc.pinned && (!fc.cam || fc.covered === false);
    if (away !== ops.camAway) { ops.camAway = away; syncLiveMode(); }
    const show = emergencyShown(s), pinned = show && PHONE_LIVE.matches;
    document.body.classList.toggle("ecpinned", pinned);
    const ecard = show ? emergencyCard(s, pinned) : null;
    if (away) return [ecard, camAwayCard(fc), statusCard(s), ...rest];
    drawCamStage(fc, s);
    return [ecard, miniMapCard(), statusCard(s), ...rest];
  }
  const pinned = PHONE_LIVE.matches && runGoing(s);
  document.body.classList.toggle("ecpinned", pinned);
  return [pinned ? emergencyCard(s, true) : null, statusCard(s), ...rest, followCamCard(fc)];
}

/* ---------------------------------------------------------- live layout
   Map (the yard map big, the follow-cam a card) or Camera (the follow-cam big, the map a small card in the panel).
   One class on .layout; the map itself (#map) is moved between its slot and the card, so there is one map. The
   choice is per browser. */
function savedLiveMode() { try { return localStorage.getItem("yarbo.liveView") === "camera" ? "camera" : "map"; } catch { return "map"; } }

function setLiveMode(mode) {
  ops.mode = mode === "camera" ? "camera" : "map";
  try { localStorage.setItem("yarbo.liveView", ops.mode); } catch { /* no storage: this page only */ }
  ops.arm = null;
  syncLiveMode();
  refreshLive();
}

function syncLiveMode() {
  // Drawing camera coverage and aligning imagery need the big map, so they show the map layout while they last.
  const live = state.view === "live", cam = live && ops.mode === "camera" && !ops.camAway && !ops.drawing
    && !state.align;
  const bar = $("#liveview");
  bar.hidden = !live;
  for (const b of $$("[data-mode]", bar)) {
    if (b.dataset.mode === ops.mode) b.setAttribute("aria-current", "true"); else b.removeAttribute("aria-current");
    b.onclick = () => { if (b.dataset.mode !== ops.mode) setLiveMode(b.dataset.mode); };
  }
  $(".layout").classList.toggle("cam", cam);
  $("#camstage").hidden = !cam;
  if (!cam) { clearCamStage(); }
  const el = MAP_EL, home = cam ? miniSlot() : $(".mapwrap");
  if (el.parentElement !== home) {
    home.prepend(el);
    requestAnimationFrame(() => { if (state.map) { state.map.resize(); fitYard(); } });
  }
  lockMiniMap(cam);
}

// The small map is an overview of the whole yard: it cannot be panned or zoomed away from that (Map layout gives the
// full map). Switched only when the layout changes, so it leaves Map Studio's own settings alone.
const MINI_LOCKED = ["dragPan", "scrollZoom", "doubleClickZoom", "touchZoomRotate", "keyboard"];
function lockMiniMap(on) {
  if (!state.map || ops.miniLocked === on) return;
  ops.miniLocked = on;
  for (const k of MINI_LOCKED) state.map[k][on ? "disable" : "enable"]();
  sync3d(false);                                   // the small map is flat; back in the map layout, 3D comes back
  if (on) fitYard();
}

function miniSlot() { return (ops.mini ||= h("div", { class: "minimap" })); }

// Kept as one element across renders: it holds the live map while the camera layout is on.
function miniMapCard() {
  ops.miniCard ||= h("div", { class: "card" },
    cardHead("Map",
      h("button", { type: "button", class: "linkbtn small", onclick: () => setLiveMode("map") }, "Map layout")),
    miniSlot(),
    // The imagery's credit, which its terms ask for: the big map's credit line stays in the big slot (#203).
    h("p", { id: "minicredit", class: "muted tiny minicredit" }));
  // Set on every draw: the card is kept while the map layout is on, and the imagery can change meanwhile.
  $(".minicredit", ops.miniCard).textContent = state.imgCredit || "";
  return ops.miniCard;
}

// In the camera layout while no camera sees the robot: why the map is big, and the chips to pin a camera anyway.
function camAwayCard(d) {
  return h("div", { class: "card" },
    cardHead("Follow-cam",
      d.yard ? yardLine(d.yard) : null),
    h("p", { class: "muted small m-0 mt-4 mb-4" }, d.cam
      ? "No camera sees the robot, so the map is shown. The camera comes back when the robot drives into view."
      : ["No yard camera is set up, so the map is shown. Pick yard cameras and draw what each covers in ",
         h("a", { href: "#settings/cameras" }, "Settings → Cameras"), "."]),
    camChips(d));
}

function clearCamStage() {
  const st = $("#camstage");
  if (st && st.childElementCount) st.replaceChildren();
}

// The follow-cam big, with the camera chips top left, the yard check top right and a strip of the robot's state.
// The picture element is kept while the camera stays the same, so a status update does not reload it.
function drawCamStage(d, s) {
  const st = $("#camstage");
  if (!st) return;
  if (!d.cam) {
    stopFeed();
    fill(st, h("div", { class: "camempty" }, h("p", null, "No yard camera sees the robot."),
      h("p", { class: "muted small" }, "Pick yard cameras and draw what each covers in ", h("a", { href: "#settings/cameras" }, "Settings → Cameras"), ".")));
    return;
  }
  const r = s.robot || {}, plan = (s.run && s.run.plan) || {};
  fill(st, camFeed(d.cam, 720),
    h("div", { class: "camtl" }, camChips(d), h("span", { class: "camname" }, d.pinned ? `${shortCam(d.cam)} (pinned)` : `${shortCam(d.cam)} · ${d.reason || "auto"}`)),
    d.yard ? h("div", { class: "camtr" }, yardLine(d.yard)) : null,
    h("div", { class: "cambar" },
      h("span", { class: "state", style: `color:${stateColor(s)}` }, dot(stateColor(s)), s.pause_reason ? `paused: ${s.pause_reason}` : s.state),
      h("span", null, h("b", { class: "mono" }, `${num(r.battery)}%`), " battery"),
      r.rtk ? h("span", null, r.rtk.label) : null,
      plan.progress_pct !== null && plan.progress_pct !== undefined ? h("span", null, `${num(plan.progress_pct)}% of the plan`) : null,
      s.stalled ? h("span", { class: "badtext" }, `not moving for ${dur(s.stalled_s)}`) : null,
      s.rtk_wait ? h("span", { class: "warntext" }, `waiting for an RTK fix for ${dur(s.stalled_s)}`) : null));
}

/* The emergency block: one big button that pauses a running plan or resumes a paused one (the robot's own
   planning_paused decides which, through its activity), with Stop and Return to dock under it. The same command
   path and checks as the Control card; the confirmation is a second tap within 4 s instead of a dialog. */
// The Yarbo cloud carries commands; the reason when it doesn't.
const routeOk = (o) => (o.link ? !!o.link.commands : !!(o.cloud && o.cloud.state === "connected"));
const noRouteWhy = (o) => [`No route to the robot: the Yarbo cloud is ${(o.cloud || {}).state || "not set up"}. `,
  h("a", { href: "#settings/account" }, "Settings → Yarbo account"), "."];

// pinned: on a phone during a run the card sits at the bottom of the screen, its buttons in one row (style.css).
function emergencyCard(s, pinned = false) {
  const o = s.ops || {}, on = o.control_enabled;
  const act = s.activity, known = !!act && !s.lost_contact && s.state !== "waiting for data";
  const running = !!s.run || !["docked", "idle"].includes(act);
  const held = HELD.has(act);
  const main = held ? ["resume", "Resume", "▶"] : ["pause", "Pause", "❚❚"];
  const can = {
    pause: !known || !NOT_PAUSABLE.has(act), resume: !known || held,
    stop: !known || running, cmd_recharge: !known || !NOT_DOCKABLE.has(act),
  };
  const off = !on || !routeOk(o);
  const arm = ops.arm && Date.now() < ops.arm.until ? ops.arm : null;
  // Armed: the whole button turns amber, says what the second tap does, and a bar drains over the 4 s. Live redraws on
  // every status event, so the bar starts part-way through (a negative delay) rather than over again.
  // A send on its way (held until it is answered, however long) holds its own button, and Resume; Stop, Pause and
  // Return to dock stay usable whatever else is on its way.
  const button = (cmd, label, icon, cls) => {
    const armed = arm && arm.cmd === cmd, busy = ops.sending === cmd;
    return h("button", { type: "button", class: `btn ${cls}${armed ? " armed" : ""}`, "data-cmd": cmd,
      "data-key": `emerg-${cmd}`,
      "data-nofocus": armed ? "" : null,   // armed: a redraw must not leave focus on it (Space or Enter would send)
      disabled: off || !can[cmd] || busy || (!!ops.sending && !SAFE_WHILE_SENDING.has(cmd)) || null,
      onclick: () => emergencyTap(cmd, label) },
      icon ? h("span", { class: "eicon", "aria-hidden": "true" }, icon) : null,
      busy ? `${label}…` : armed ? h("span", { class: "armtext" }, h("b", null, `Tap again to ${label.toLowerCase()}`),
        h("small", null, "or wait to cancel")) : label,
      armed ? h("span", { class: "armbar", "aria-hidden": "true", style: `animation-delay:-${4000 - (arm.until - Date.now())}ms` }) : null);
  };
  const armedLabel = arm && { pause: "Pause", resume: "Resume", stop: "Stop", cmd_recharge: "Return to dock" }[arm.cmd];
  const why = !on ? ["Control is off. ", h("a", { href: "#settings/safety" }, "Switch it on"), " to use these."]
            : !routeOk(o) ? noRouteWhy(o)
            : known && !can[main[0]] ? `Nothing to ${main[1].toLowerCase()}: the robot is ${s.state}.` : null;
  return h("div", { class: `card ecard${pinned ? " pinned" : ""}` },
    button(main[0], main[1], main[2], held ? "pri huge" : "danger huge"),
    h("div", { class: "ehalf" }, button("stop", "Stop", "■", ""),
      button("cmd_recharge", pinned ? "Dock" : "Return to dock", "⌂", "")),          // pinned: a third of a phone
    armedLabel ? h("p", { class: "armhint" }, armedText(armedLabel))
      : h("p", { class: "muted small ehint m-0 mt-8" }, why || (pinned ? "Two taps: the first arms, the second sends."
        : "These need two taps: the first arms the button (it turns amber), the second sends.")));
}

// The second tap must come at least this long after the first: a bounce, a held key or a habitual double-click (500 ms
// is the usual system double-click time) is not a decision.
const ARM_MIN_GAP_MS = 600;
const armedText = (label) => `Armed: tap “${label}” again within 4 seconds to send it.`;
async function emergencyTap(cmd, label) {
  // Never leave a two-tap button focused, on any tap (an ignored one too): Space or Enter on it would be the next tap.
  const f = document.activeElement;
  if (f && f.closest && f.closest(".ecard")) f.blur();
  // Its own send, or (for Resume) any send, still on its way: as the button's disabled says, nothing goes.
  if (ops.sending === cmd || (ops.sending && !SAFE_WHILE_SENDING.has(cmd))) return;
  const a = ops.arm;
  // A bounce or key repeat, not a second tap: ignore it, and the button stays armed.
  if (a && a.cmd === cmd && Date.now() - a.at < ARM_MIN_GAP_MS) return;
  if (!a || a.cmd !== cmd || Date.now() > a.until) {
    ops.arm = { cmd, at: Date.now(), until: Date.now() + 4000 };
    refreshLive();
    announce(armedText(label));                  // the button that was pressed has lost focus: say what it now does
    setTimeout(() => { if (ops.arm && ops.arm.cmd === cmd && Date.now() >= ops.arm.until) { ops.arm = null; refreshLive(); } }, 4100);
    return;
  }
  ops.arm = null;
  // A stop sent while another send is held does not take the hold over: its answer must not lift the other's.
  const holds = !ops.sending;
  if (holds) ops.sending = cmd;
  refreshLive();
  await sendWithin(postJSON("/api/control/send", { cmd, args: {}, confirm: true, override: false }), label,
                   (r) => reportSend(r, label));
  if (holds && ops.sending === cmd) ops.sending = null;
  refreshLive();
}

// What a send came back with; a result still on its way arrives on the stream (opsAlerts).
function reportSend(r, label) {
  if (r.sent && r.confirmed === null && r.at) ops.watch = { at: r.at, label };
  toast(!r.sent ? `${label}: not sent: ${r.refused || r.error}`
        : r.confirmed ? `${label}: done, ${r.confirm}`
        : r.confirmed === false ? `${label}: sent, but ${r.confirm}` : `${label}: sent, checking that the robot follows…`);
}

// The heads a plan is for, from its areas' labels (server: control.AREA_LABELS, /api/plans `heads`), and whether the
// attached head is one of them: true, false, or null when the panel can't tell. The start check decides; this only
// says so beside the plan. Head numbers to label names as control.HEAD_LABEL (Mower Pro counts as a lawn mower).
const HEAD_LABEL_NAME = { 1: "snow blower", 2: "blower", 3: "lawn mower", 4: "Smart Cover", 5: "lawn mower",
                          10: "lawn mower" };
const planOption = (p) => (p.heads && p.heads.length ? `${p.name} · ${p.heads.join(", ")}` : p.name);
// true / false, or null when it can't be told. A plan runs with a head only when every labelled feature is for it
// (`runs_with`, ADR 0015): a plan mixing lawn and snow areas is for neither. Older servers send only `heads`.
function planFitsHead(p, headType) {
  const want = HEAD_LABEL_NAME[headType];
  if (!p || !want) return null;
  if (Array.isArray(p.runs_with)) return p.runs_with.includes(want);
  if (p.runs_with === null || !p.heads || !p.heads.length) return null;
  return p.heads.includes(want);
}

function planAreas(p) {
  const names = {};
  for (const f of (state.mapData && state.mapData.geojson.features) || []) {
    if (f.properties.kind === "areas" || f.properties.kind === "sidewalks") names[f.properties.id] = f.properties.name;
  }
  return (p.areaIds || []).map((id) => names[id] || `area ${id}`).join(", ");
}

/* ---------------------------------------------------------- readiness
   What a start of a plan would face right now (POST /api/control/preview: reads only, nothing is sent). One block,
   shown on Live (in Control, folded) and on Schedule; the rules themselves are edited in Settings → Run rules.
   Checked at most every 30 s per plan; every block on screen for that plan is redrawn when the answer comes. */
const ready = { cache: new Map(), busy: new Set(), open: false };

function readinessView(planId, full = false) {
  const key = String(planId), c = ready.cache.get(key);
  const el = h("div", { class: "readiness", "data-plan": key, "data-full": full ? "1" : "" });
  if (c) drawReadiness(el, c, full, planId);
  else fill(el, h("p", { class: "muted small m-0" }, "Checking the start rules…"));
  if (!c || Date.now() - c.at > 30000) refreshReadiness(planId);
  return el;
}

async function refreshReadiness(planId) {
  const key = String(planId);
  if (ready.busy.has(key)) return;
  ready.busy.add(key);
  let c;
  try { c = { at: Date.now(), r: await postJSON("/api/control/preview", { cmd: "start_plan", args: { plan_id: planId } }) }; }
  catch (e) { c = { at: Date.now(), error: e.message }; }
  ready.busy.delete(key);
  ready.cache.set(key, c);
  for (const el of $$(`.readiness[data-plan="${key}"]`)) drawReadiness(el, c, el.dataset.full === "1", planId);
}

function drawReadiness(el, c, full, planId) {
  const again = h("button", { type: "button", class: "linkbtn inline", onclick: () => refreshReadiness(planId) }, "check again");
  if (c.error) {
    fill(el, stateLine("error", `Could not check the start rules: ${c.error}`, () => refreshReadiness(planId)));
    return;
  }
  const r = c.r, hard = r.checks.some((x) => x.ok === false && x.hard);
  // The reasons beyond "control is off" (that one is said on its own when it is the only one).
  const reasons = (r.why || []).filter((x) => x.code !== "control_off");
  const [color, text] = r.would_send ? [GREEN, "Every start check passes"]
    : reasons.length ? [reasons.some((x) => x.severity === "block") ? CORAL : AMBER,
        full ? (reasons.length > 1 ? `Can't start, for ${reasons.length} reasons:` : "Can't start:")   // the list says them
        : `Can't start: ${whyHead(reasons)}`]
    : !r.enabled && r.reason === "ok" ? [MUTED, "Every start check passes (control is off, so nothing would be sent)"]
    : [hard ? CORAL : AMBER, `A start would be refused: ${r.reason}`];
  const head = h("span", { class: "readyhead small" }, dot(color), h("span", null, text));
  const foot = h("p", { class: "muted tiny m-0 mt-2" }, `Checked at ${clock(c.at / 1000)} · `, again, " · ",
    h("a", { href: "#settings/rules" }, "the rules"));
  const why = (r.why || []).length && !r.would_send ? whyList(r.why) : null;
  const checks = fold({ summary: "Every check", count: (r.checks || []).length, key: "ready-checks" }, checkList(r.checks));
  if (full) fill(el, h("p", { class: "m-0" }, head), why, why ? checks : checkList(r.checks), foot);
  else fill(el, fold({ key: "ready-summary", summary: head, open: ready.open, ontoggle: (now) => { ready.open = now; },
                       cls: "readyfold" }, why, why ? checks : checkList(r.checks), foot));
}

function pendingCard(p, controlOn) {
  return h("div", { class: "card attention" },
    h("p", { class: "label" }, "Ready to start"),
    h("div", { class: "big", style: "font-size:22px" }, p.plan),
    h("p", { class: "muted small" }, `Window ${p.window} · raised ${clock(p.created)} · expires 30 min after`),
    p.camera ? h("img", { class: "snap", alt: `Current view from ${p.camera}`, src: `/api/frigate/snapshot/${encodeURIComponent(p.camera)}.jpg?height=360&t=${Date.now()}` }) : null,
    checkList(p.checks),
    controlOn ? null : h("p", { class: "muted small" }, "Control is switched off, so confirming is logged but does not start the robot."),
    h("div", { class: "row gap" }, pendingStartButton(p),
      h("button", { type: "button", class: "btn", "data-key": "pending-dismiss", onclick: async () => {
        try { await postJSON("/api/schedule/pending/dismiss"); } catch (err) { toast(err.message); }
        redrawPending();
      } }, "Not now")),
    h("p", { class: "muted small m-0 mt-8" }, "Two taps: the first arms Start it, the second starts the robot."));
}

// Start it moves the robot, so it is two taps like the emergency card's (docs/dev/ui-design.md → Confirming): the
// first arms it for 4 s (amber, "Tap again to start", a draining bar), the second sends. It is on Live and Schedule.
const PENDING = "pending-start";
const redrawPending = () => (state.view === "schedule" ? renderSchedule() : refreshLive());
// Start it is off while it, the emergency card's Resume or a confirmed command is on its way, until answered.
const pendingHeld = () => (!!ops.sending && !SAFE_WHILE_SENDING.has(ops.sending)) || sendingBlocks(PENDING);
function pendingStartButton(p) {
  const arm = ops.arm && ops.arm.cmd === PENDING && Date.now() < ops.arm.until ? ops.arm : null;
  const busy = ops.sending === PENDING;
  const el = h("button", { type: "button", class: `btn pri${arm ? " armed" : ""}`, "data-key": "pending-start",
    "data-nofocus": arm ? "" : null, disabled: pendingHeld() || null, onclick: () => pendingStartTap(p) },
    busy ? "Starting…" : arm ? h("span", { class: "armtext" }, h("b", null, "Tap again to start"),
      h("small", null, "or wait to cancel")) : "Start it",
    arm ? h("span", { class: "armbar", "aria-hidden": "true" }) : null);
  // A redraw mid-countdown starts the bar part-way through, as the emergency card's does.
  if (arm) el.lastChild.style.animationDelay = `-${4000 - (arm.until - Date.now())}ms`;
  return el;
}
async function pendingStartTap(p) {
  const f = document.activeElement;              // never left focused: Space or Enter on it would be the second tap
  if (f && f.dataset && f.dataset.key === PENDING) f.blur();
  if (pendingHeld()) return;                     // a start (or Resume) still on its way, however long it takes
  const a = ops.arm;
  if (a && a.cmd === PENDING && Date.now() - a.at < ARM_MIN_GAP_MS) return;   // a bounce, not a decision
  if (!a || a.cmd !== PENDING || Date.now() > a.until) {
    ops.arm = { cmd: PENDING, at: Date.now(), until: Date.now() + 4000 };
    redrawPending();
    announce("Armed: tap “Start it” again within 4 seconds to start the robot.");
    setTimeout(() => {
      if (ops.arm && ops.arm.cmd === PENDING && Date.now() >= ops.arm.until) { ops.arm = null; redrawPending(); }
    }, 4100);
    return;
  }
  ops.arm = null;
  ops.sending = PENDING;
  redrawPending();
  await sendWithin(postJSON("/api/schedule/pending/confirm"), `Start ${p.plan}`,
                   (r) => toast(r.sent ? `Started ${p.plan}.` : `Not started: ${r.refused || r.error || r.msg}`));
  if (ops.sending === PENDING) ops.sending = null;
  redrawPending();
}

// Which camera the follow-cam shows (pinned, or the one whose coverage holds the robot), the yard cameras, the yard check.
async function followCamData() {
  let fc = null, cams = [];
  try { fc = await getJSON("/api/followcam"); } catch { /* frigate off */ }
  try { cams = (await getJSON("/api/frigate/cameras")).yard || []; } catch { /* ignore */ }
  return { cam: ops.pinnedCam || (fc && fc.camera) || null, pinned: !!ops.pinnedCam, reason: fc && fc.reason,
           covered: fc ? fc.covered : null, cams, yard: fc && fc.yard };
}

const yardLine = (yard) => h("span", { class: "small", style: `color:${yard.ok === false ? CORAL : yard.ok ? GREEN : MUTED}` },
  yard.ok === false ? `Yard not clear: ${yard.detail}` : yard.ok ? "Yard clear" : yard.detail);

const camChips = (d) => (d.cams.length > 1 ? h("div", { class: "camchips" },
  h("button", { type: "button", class: `btn slim${ops.pinnedCam ? "" : " on"}`, "data-key": "yardcam-auto",
                onclick: () => { ops.pinnedCam = null; refreshLive(); } }, "Auto"),
  d.cams.map((c) => h("button", { type: "button", class: `btn slim${ops.pinnedCam === c ? " on" : ""}`,
                                 "data-key": `yardcam-cam-${c}`,
                                 onclick: () => { ops.pinnedCam = c; refreshLive(); } }, c.replace(/_frigate$/, "")))) : null);

function followCamCard(d) {
  return h("div", { class: "card" },
    cardHead("Follow-cam",
      d.yard ? yardLine(d.yard) : null),
    d.cam ? camFeed(d.cam, 360, "snap")
          : h("p", { class: "muted small" }, "Pick yard cameras in ", h("a", { href: "#settings/cameras" }, "Settings"), " to see the robot here."),
    d.cam ? h("p", { class: "muted small" }, d.pinned ? `${d.cam} (pinned)` : `${d.cam} · ${d.reason}`) : null,
    d.cam ? h("p", { class: "small m-0 mt-4" }, h("button", { type: "button", class: "linkbtn", onclick: () => setLiveMode("camera") }, "Camera layout"),
              h("span", { class: "muted" }, ": the picture big, with pause and stop beside it")) : null,
    camChips(d));
}

/* The follow-cam picture: Frigate's live MJPEG through the panel (/api/frigate/stream), one <img> kept across the
   renders Live does on every status event so the stream is not restarted. It runs only while it is on screen (Live,
   tab visible); if the stream fails it falls back to a snapshot every 3 s and tries the stream again every 30 s.
   An MJPEG that ends quietly (Frigate restarted) just freezes, so the stream is also reopened every 5 minutes. */
const FEED_RENEW_MS = 5 * 60000;
const FEED_FPS = 5;  // Frigate sends high-quality JPEGs: 720p at 5 fps is ~10 Mbit/s
function camFeed(cam, height, cls) {
  const key = `${cam}|${height}`;
  if (ops.feed && ops.feed.key !== key) stopFeed();
  if (!ops.feed) {
    const img = h("img", { id: "followimg", alt: `Live view from ${cam}` });
    ops.feed = { key, cam, height, img, mode: null, failedAt: 0 };
    img.onerror = () => {
      const f = ops.feed;
      if (f && f.img === img && f.mode === "stream") { f.mode = "snap"; f.failedAt = Date.now(); feedTick(); }
    };
    playFeed();
  } else if (ops.feed.mode !== "stream") {
    setTimeout(feedTick, 0);  // back on Live: resume once the picture is on the page
  }
  ops.feed.img.className = cls || "";
  return ops.feed.img;
}

function playFeed() {
  const f = ops.feed;
  if (!f) return;
  const c = encodeURIComponent(f.cam);
  if (f.mode !== "snap") {
    f.mode = "stream";
    f.startedAt = Date.now();
    f.img.src = `/api/frigate/stream/${c}.mjpeg?height=${f.height}&fps=${FEED_FPS}&t=${Date.now()}`;
  } else {
    f.img.src = `/api/frigate/snapshot/${c}.jpg?height=${f.height}&t=${Date.now()}`;
  }
}

// Ends the stream's connection (an <img> keeps loading it even off screen).
function pauseFeed() {
  const f = ops.feed;
  if (f && (f.mode === "stream" || f.mode === "snap")) {
    f.img.removeAttribute("src");
    f.mode = f.mode === "snap" ? "snap-paused" : null;
  }
}

function stopFeed() {
  if (!ops.feed) return;
  pauseFeed();
  ops.feed.img.onerror = null;
  ops.feed = null;
}

function feedTick() {
  const f = ops.feed;
  if (!f) return;
  const onScreen = f.img.isConnected && state.view === "live" && !document.hidden;
  if (!onScreen) { pauseFeed(); return; }
  if (f.mode === "snap-paused") f.mode = "snap";
  if (f.mode === "snap" && Date.now() - f.failedAt > 30000) f.mode = null;  // try the stream again
  if (f.mode !== "stream" || Date.now() - f.startedAt > FEED_RENEW_MS) playFeed();
}

function startFollowTimer() {
  clearInterval(ops.followTimer);
  ops.followTimer = setInterval(feedTick, 3000);
  document.addEventListener("visibilitychange", feedTick);
}

function controlCard(s) {
  const o = s.ops || {};
  const on = o.control_enabled;
  // Only the plans that can run with the head on the robot: a plan for another head would only be refused by the
  // start check (Plan is for the attached head). One the panel can't judge (no labels, head not known) stays listed.
  const headType = s.robot && s.robot.head_type;
  const allPlans = state.plansCache || [];
  const plans = allPlans.filter((p) => planFitsHead(p, headType) !== false);
  const otherHead = allPlans.length - plans.length;
  // Live re-renders on every status event, so the picked plan lives in ops.planId, not in the <select>.
  if (!plans.some((p) => p.id === ops.planId)) ops.planId = plans[0]?.id ?? null;
  const plan = plans.find((p) => p.id === ops.planId);
  // The plan is read once, at the click, for both the confirmation's name and what is sent. This draw's `plan` can be
  // a moment old: after another plan is picked, the redraw waits on the cameras, and a click in between used to open
  // "Start <the old plan>" while sending the new one.
  const startPicked = () => {
    const p = (state.plansCache || []).find((x) => x.id === ops.planId);
    openConfirm("start_plan", p ? `Start ${p.name}` : "Start plan", { plan_id: ops.planId });
  };
  const disabled = !on || !routeOk(o);
  // Only what makes sense in the robot's state is offered; when the state is unknown, everything is (the server's
  // interlocks still decide).
  const act = s.activity, known = stateKnown(s);
  const running = !!s.run || !["docked", "idle"].includes(act);
  // A missing route is said once: by the start checks under Start when they are shown, else here.
  // Only when those checks, as last asked (they are cached for 30 s), already show a refusal: a pass from before the
  // route dropped would leave Start off with nothing saying why.
  const shownChecks = plan ? ready.cache.get(String(plan.id))?.r : null;
  // The route is said by those checks only when they show it failing: a refusal for the battery alone says nothing
  // about a route that dropped since (#203).
  const checksShown = (!known || !running) && plans.length && shownChecks && !shownChecks.would_send
    && (shownChecks.checks || []).some((x) => x.name === "Route to the robot" && x.ok === false);
  const why = !on ? ["Control is switched off. ", h("a", { href: "#settings/safety" }, "Switch it on in Settings"), "."]
            : !routeOk(o) && !checksShown ? noRouteWhy(o) : null;
  const no = (ok, text) => (known && !ok ? text : null);
  const idle = {
    start_plan: no(!running, "A run is already going."),
    pause: no(!NOT_PAUSABLE.has(act), `Nothing to pause: the robot is ${s.state}.`),
    resume: no(HELD.has(act), `Nothing to resume: the robot is ${s.state}.`),
    stop: no(running, `Nothing to stop: the robot is ${s.state}.`),
    cmd_recharge: no(!NOT_DOCKABLE.has(act), act === "docked" ? "Already on the dock." : `Already on its way: ${s.state}.`),
  };
  // One main action per state, and a button only where it does something: docked, the plan and Start; a run going,
  // Pause (or Resume when held) and Return to dock, with Stop on a row of its own, never next to Start. A button the
  // state rules out is left out rather than shown greyed. Where the emergency card is on screen (the camera layout, a
  // phone during a run) it holds the run's buttons, so this card does not repeat them.
  const showStart = !known || !running;
  const showRun = (!known || running) && !emergencyShown(s);
  const held = known && HELD.has(act);
  const btn = (cmd, label, cls = "") => (idle[cmd] ? null : h("button", { type: "button", class: `btn ${cls}`.trim(),
    "data-key": `ctl-${cmd}`, disabled: disabled || sendingBlocks(cmd) || null,
    onclick: () => openConfirm(cmd, label) }, label));
  const runPlan = s.run?.plan?.plan_id != null ? (state.plansCache || []).find((p) => p.id === s.run.plan.plan_id) : null;
  const pct = s.run?.plan?.progress_pct, left = s.run?.plan?.left_s;
  const runLine = known && running ? h("div", { class: "ctlrun" },
    h("span", { class: "ctlrunname" }, runPlan ? runPlan.name : held ? "Plan held" : s.state),
    pct !== null && pct !== undefined ? h("span", { class: "muted small mono" },
      `${num(pct)}% of the plan${left ? ` · about ${dur(left)} left` : ""}`) : null) : null;
  // The emergency card has no Resume while the state is unknown (it shows Pause then), so this card keeps it.
  const runButtons = !showRun ? (!known && emergencyShown(s) ? [btn("resume", "Resume")] : null) : held
    ? [btn("resume", "Resume…", "pri wide"), h("div", { class: "ctlgrid" }, btn("cmd_recharge", "Return to dock"),
        btn("stop", "Stop", "stopbtn"))]
    : [h("div", { class: "ctlgrid" }, btn("pause", "Pause"), btn("cmd_recharge", "Return to dock"),
        known ? null : btn("resume", "Resume")), btn("stop", "Stop", "stopbtn wide")];
  // During a run with the emergency card on screen, the run's buttons are there (with what is in their way: control
  // off, no route) and its progress is in the status card: this card has nothing left.
  if (known && running && emergencyShown(s)) return null;
  // Why Start or Resume is off while a command is on its way, on screen (a title never shows on a phone): under Start
  // when Start is drawn, above the run's buttons otherwise (paused, with Return to dock on its way).
  const onWay = ops.runSend && sendingBlocks("resume") ? h("p", { class: "muted small" },
    `“${ops.runSend.label}” is on its way…`) : null;
  const batt = s.robot?.battery;
  return h("div", { class: `card${held ? " attention" : ""}` },
    cardHead("Control",
      known ? h("span", { class: "small", "data-key": "control-state" },
        h("span", { style: `color:${stateColor(s)}` }, s.pause_reason ? `paused: ${s.pause_reason}` : s.state),
        typeof batt === "number" ? h("span", { class: "muted" }, ` · ${num(batt)}%`) : null) : null),
    why ? h("p", { class: "muted small" }, why) : null,
    showStart ? (plans.length ? [
      h("label", { for: "ctlplan", class: "muted small" }, "Plan"),
      h("select", { id: "ctlplan", class: "field", "data-key": "ctl-plan",
        onchange: (e) => { ops.planId = Number(e.target.value); closeConfirm(); refreshLive(); } },
        plans.map((p) => h("option", { value: p.id, selected: p.id === ops.planId || null }, planOption(p)))),
      h("p", { class: "muted small m-0 pullup mb-8" }, `Covers ${planAreas(plan) || "no areas"}`,
        otherHead ? ` · ${otherHead} more for other heads (not listed)` : null),
      h("button", { type: "button", class: "btn pri wide ctlstart", "data-key": "ctl-start_plan",
        disabled: disabled || !plan || !!idle.start_plan || sendingBlocks("start_plan") || null,
        title: idle.start_plan || null,
        onclick: startPicked }, plan ? `Start ${plan.name}…` : "Start plan…"),
      onWay,
      readinessView(plan.id)]
      : otherHead
        ? h("p", { class: "muted small" }, `No plan on the robot is for the ${HEAD_LABEL_NAME[headType]}: `,
            `${otherHead === 1 ? "its plan is" : `its ${otherHead} plans are`} for other heads. Make one in the Yarbo `,
            `app with areas labelled for the ${HEAD_LABEL_NAME[headType]}; it appears here.`)
        : h("p", { class: "muted small" }, "No plans on the robot. Make them in the Yarbo app; they appear here (",
          h("a", { href: "#help/not-yet" }, "the panel cannot make plans yet"), ").")) : null,
    runLine,
    showStart ? null : onWay,
    runButtons ? h("div", { class: "ctlrunbtns" }, runButtons) : null,
    // Stopped out in the yard (idle, off the dock): no run, but it can still be sent home.
    known && !running && !idle.cmd_recharge && !emergencyShown(s)
      ? h("div", { class: "ctlrunbtns" }, btn("cmd_recharge", "Return to dock")) : null);
}

// The emergency card (two-tap Pause, Stop, Return to dock) is on screen: in the camera layout while a run goes (or the
// state is unknown), and on a phone while a run goes, where it is pinned to the bottom of the screen in both layouts.
// Docked or idle none of its buttons would do anything, so it is not shown then (the Control card has Start and, out in
// the yard, Return to dock). The camera layout keeps it while the state is unknown: everything is offered then.
function emergencyShown(s) {
  if (ops.mode === "camera") return runGoing(s) || !stateKnown(s);
  return PHONE_LIVE.matches && runGoing(s);
}

function stateKnown(s) {
  return !!s.activity && !s.lost_contact && s.state !== "waiting for data";
}

/* A command's confirmation is a modal over the page (it used to open under the buttons, below the fold on a phone or
   in the camera layout). It lives outside Live, so the redraw on every status event leaves it alone; Esc, Cancel or a
   tap outside closes it. Its head says whether the command would go; Send is offered only when it would (soft
   checks: once the override is ticked), so a refused start is never a button that seems to do nothing. */
// Runs whose progress says nothing about where the next start should be: finished, cut by a restart, never resumed,
// or ended by a change of robot or head (the next run is another robot's, or another head's, #203).
const NO_LEFT_OFF = new Set(["plan finished", "recorder restarted", "paused, not resumed", "robot changed",
                             "head changed"]);

// How far the newest run got, when it was this plan and ended before the plan finished: {pct, ended}, else null. pct
// is the robot's last progress reading (area done of the plan's area, asked once a minute), rounded down so a start
// there overlaps rather than skips. Not offered after a run this panel itself started part-way (the control log,
// newest first): what the robot reports as progress after such a start is not known yet.
function leftOffAt(run, planId, log) {
  if (!run || !run.ended || NO_LEFT_OFF.has(run.end_reason)) return null;
  if (!String(run.plan_session || "").startsWith(`${planId}:`)) return null;
  if (typeof run.plan_progress_pct !== "number") return null;
  const startPct = (l) => { try { return JSON.parse(l.args).start_percent; } catch { return null; } };
  // The robot can take a few minutes to act on a start, and the run opens when it does.
  const start = (log || []).find((l) => l.cmd === "start_plan" && l.sent && l.ts <= run.started + 60
                                        && l.ts >= run.started - 600);
  if (start && startPct(start)) return null;
  const pct = Math.floor(run.plan_progress_pct);
  return pct >= 1 && pct <= 99 ? { pct, ended: run.ended } : null;
}

async function lastRunLeftOff(planId) {
  try {
    // Only the start commands: a page of the whole log could leave out the run's own start after a long run (#203).
    const [runs, log] = await Promise.all([getJSON("/api/runs?limit=1"),
                                           getJSON("/api/control/log?cmd=start_plan&limit=20")]);
    return leftOffAt((runs.runs || [])[0], planId, log.log);
  } catch { return null; }    // no hint; the box is left empty
}

// A typed start point: a whole number from 1 to 99, else null (0 is the beginning, which has its own button).
function startPct(text) {
  const t = String(text ?? "").trim();
  if (!/^\d{1,2}$/.test(t)) return null;
  const v = Number(t);
  return v >= 1 && v <= 99 ? v : null;
}

// One place makes both what the confirmation says and what Send sends, so the two cannot differ. A start from the
// beginning carries no start point at all, as before.
function startChoice(base, planId, pct) {
  return { label: pct ? `${base} from ${pct}%` : base,
           args: pct ? { plan_id: planId, start_percent: pct } : { plan_id: planId } };
}

// Another start point picked in the confirmation: the checks are asked again for exactly what Send would now send, and
// Send is off until they are back. An override ticked for the earlier choice does not carry over.
function pickStartPoint(c, pct) {
  if (c.sending) return undefined;      // Send was pressed: what is on its way cannot be changed any more
  c.startAt.pct = pct;
  c.startAt.invalid = false;
  ({ label: c.label, args: c.args } = startChoice(c.startAt.base, c.startAt.planId, pct));
  c.preview = null; c.error = null; c.override = false;
  drawConfirm();
  return previewConfirm(c);
}

// What the command would face (reads only). An answer for args that were replaced meanwhile is dropped: the checks on
// screen must be the ones for what Send sends.
async function previewConfirm(c) {
  const args = c.args;
  let preview = null, error = null;
  try { preview = await postJSON("/api/control/preview", { cmd: c.cmd, args }); }
  catch (e) { error = e.message; }
  if (ops.confirm !== c || c.args !== args) return;
  c.preview = preview; c.error = error;
  drawConfirm();
}

// The run confirm, in the panel's one dialog (confirmDialog, app.js): the action first, Cancel second, focus on Cancel.
// Its body (the start point, the checks, the override) is drawn here and drawn again as the checks come back; the
// action stays off until they allow a send. Pressing it closes the dialog at once, so nothing in it can send again or
// change what is sent while the request is on its way (c.sending: a late start point is not taken up either).
async function openConfirm(cmd, label, args = {}, previewOnly = false) {
  if (!previewOnly && sendingBlocks(cmd)) { toast(`“${ops.runSend.label}” is still on its way.`); return; }
  closeConfirm();
  const start = cmd === "start_plan";
  // A start a person is about to send can begin part-way through the plan: picked here, for this one start.
  const startAt = start && !previewOnly
    ? { base: label, planId: args.plan_id, pct: 0, leftOff: null, mode: "begin", typed: null, invalid: false } : null;
  const box = h("div", { class: "confirmbody" });
  const c = ops.confirm = { cmd, label, args, previewOnly, preview: null, override: false, box, startAt, ctl: null };
  const answer = confirmDialog({
    title: previewOnly ? `Gate check · ${label}` : start ? `${label}?` : `Send “${label}”?`,
    body: box, action: previewOnly ? null : start ? "Start" : "Send", actionKey: "confirm-send",
    cancel: previewOnly ? "Close" : "Cancel", onopen: (ctl) => { c.ctl = ctl; } });
  drawConfirm();
  if (startAt) {
    lastRunLeftOff(startAt.planId).then((v) => {
      if (v && ops.confirm === c) { startAt.leftOff = v; drawConfirm(); }
    });
  }
  previewConfirm(c);
  await sendConfirmed(c, await answer);
}

// The dialog's answer: only a yes sends, once, with what the dialog showed. Until its result is shown, ops.runSend
// holds it: Start and the other commands are off (sendingBlocks), and the page does not reload for an update (app.js).
// Stop, Pause and Return to dock never wait. Sent alone, one holds like any other until its answer; sent while Resume
// is on its way, it must not take the hold over, or its answer would lift it with Resume still going. Two held
// commands cannot overlap: a second is refused while one is on its way (openConfirm), and only one dialog is ever open.
async function sendConfirmed(c, yes) {
  if (ops.confirm === c) ops.confirm = null;
  if (!yes || c.previewOnly || c.sending) return;
  c.sending = true;
  if (!ops.runSend || !SAFE_WHILE_SENDING.has(c.cmd)) ops.runSend = c;
  refreshLive();
  try {
    await sendWithin(postJSON("/api/control/send", { cmd: c.cmd, args: c.args, confirm: true, override: c.override }),
                     c.label, (r) => reportSend(r, c.label));
  }
  finally { if (ops.runSend === c) ops.runSend = null; }
  refreshLive();
}

function closeConfirm() {
  const c = ops.confirm;
  ops.confirm = null;
  if (c && c.ctl) c.ctl.close(false);
}

function drawConfirm() {
  const c = ops.confirm, p = c.preview;
  const softOnly = p && !p.would_send && p.checks.every((x) => x.hard ? x.ok === true : true);
  const start = c.cmd === "start_plan";
  const canSend = p && p.enabled && !c.startAt?.invalid
    && (p.would_send || (softOnly && c.override && start));
  // A typed start point: keep the caret in the box across the redraw its own checks cause.
  const typing = document.activeElement?.dataset?.key === "confirm-from" ? document.activeElement : null;
  const caret = typing ? [typing.selectionStart, typing.selectionEnd, typing.selectionDirection] : null;
  fill(c.box,
    c.error ? h("p", { class: "small badtext" }, c.error) : null,
    c.startAt ? startAtRow(c) : null,
    c.startAt?.invalid ? null : p ? checksBlock(c, p) : h("p", { class: "muted small" }, "Checking interlocks…"),
    p && !p.enabled ? h("p", { class: "muted small" }, "Control is switched off; nothing will be sent.") : null,
    !c.previewOnly && softOnly && c.cmd === "start_plan" ? h("label", { class: "row gap small" },
      h("input", { type: "checkbox", "data-key": "confirm-override", checked: c.override || null, onchange: (e) => { c.override = e.target.checked; drawConfirm(); } }),
      start ? "Start anyway" : "Override the soft checks above") : null);
  // The dialog's action: what it would send, and off until the checks allow it.
  const act = c.ctl && c.ctl.action;
  if (act) {
    act.textContent = start ? (c.startAt?.pct ? `Start from ${c.startAt.pct}%` : "Start") : "Send";
    act.disabled = !canSend || !!c.sending;
  }
  const box = c.box.querySelector?.('[data-key="confirm-from"]');
  if (typing && box) { box.focus(); box.setSelectionRange?.(...caret); }     // where the caret was, not the end
  else if (c.ctl && !c.ctl.box.contains(document.activeElement)) c.ctl.cancel.focus();  // a redraw drops focus
}

// The checks as one line: all pass (a green dot), or how many fail, each failing one spelled out with its reason.
// "Show all" opens the full list.
function checksBlock(c, p) {
  const checks = p.checks || [];
  const fails = checks.filter((x) => (x.hard ? x.ok !== true : x.ok === false));
  const hard = fails.some((x) => x.hard);
  const what = c.cmd === "start_plan" ? "start checks" : "checks";
  const head = !fails.length ? `All ${checks.length} ${what} pass`
    : `${checks.length - fails.length} of ${checks.length} ${what} pass`;
  return h("div", { class: "checksum" },
    h("button", { type: "button", class: "checkshead", "aria-expanded": String(!!c.showAll), "data-key": "confirm-checks",
      onclick: () => { c.showAll = !c.showAll; drawConfirm(); } },
      dot(!fails.length ? GREEN : hard ? CORAL : AMBER), h("span", { class: "grow" }, head),
      h("span", { class: "muted small" }, c.showAll ? "Hide ▴" : "Show all ▾")),
    fails.length && !c.showAll ? h("ul", { class: "checkfails" }, fails.map((x) => h("li", null,
      h("b", { style: `color:${x.hard ? CORAL : AMBER}` }, x.name), x.detail ? `: ${x.detail}` : null,
      x.hard ? null : h("span", { class: "muted" }, c.cmd === "start_plan" ? " (soft: you can start anyway)" : " (soft)"))))
      : null,
    c.showAll ? checkList(checks) : null);
}

// The confirmation's "Start at" list. It lives in the dialog, not on Live: Live redraws on every status event, which
// would shut an open list, and here the choice is in view when Send is pressed.
function startAtRow(c) {
  const s = c.startAt, left = s.leftOff, part = s.mode === "part";
  const leftDay = left ? day(left.ended) : "";
  const typed = (text) => {
    if (c.sending) return;
    s.typed = text;
    const v = startPct(text);
    if (v === null) { s.invalid = true; c.preview = null; drawConfirm(); return; }
    if (v !== s.pct || s.invalid) pickStartPoint(c, v);
  };
  const seg = (mode, label, key) => h("button", { type: "button", class: s.mode === mode ? "on" : null,
    "aria-pressed": String(s.mode === mode), "data-key": key, disabled: c.sending || null,
    onclick: () => {
      if (s.mode === mode) return;
      s.mode = mode;
      if (mode === "begin") { s.invalid = false; pickStartPoint(c, 0); return; }
      typed(s.typed ?? (left ? String(left.pct) : ""));
    } }, label);
  return h("div", { class: "startat" },
    h("span", { class: "muted small" }, "Start at"),
    h("div", { class: "seg fullseg", role: "group", "aria-label": "Start at" },
      seg("begin", "The beginning", "confirm-begin"), seg("part", "Part-way", "confirm-part")),
    part ? [
      h("label", { class: "row gap items-center m-0 mt-8" },
        h("span", null, "From"),
        h("input", { class: "field pctbox", type: "text", inputmode: "numeric", maxlength: "2", "data-key": "confirm-from",
          value: s.typed ?? "", disabled: c.sending || null,
          "aria-invalid": s.invalid && String(s.typed ?? "").trim() ? "true" : null,      // empty: not wrong yet
          oninput: (e) => typed(e.target.value) }),
        h("span", null, "% of the plan")),
      h("p", { class: "muted small m-0 mt-4" },
        s.invalid ? "A whole number from 1 to 99."
        : left && s.pct === left.pct ? `Filled in from the last run: it stopped at ${left.pct}% (${leftDay}).`
        : left ? `The last run stopped at ${left.pct}% (${leftDay}).` : "A whole number from 1 to 99.")] : null);
}

function refreshLive() {
  if (state.status && state.view === "live") renderLive(state.status);
}

/* ------------------------------------------------------------- schedule */
async function renderSchedule() {
  const panel = $("#p-schedule");
  let d;
  try { d = await getJSON("/api/schedule"); } catch (e) { fill(panel, h("p", { class: "muted pad" }, e.message)); return; }
  await currentStatus();
  state.plansCache = d.plans;
  const planName = (id) => (d.plans.find((p) => p.id === id) || {}).name || (id === null ? "no plan" : `plan ${id}`);
  // The start checks for the plan the next window would run (or the robot's first plan).
  const checkPlan = (d.windows.find((w) => w.enabled && w.plan_id !== null) || {}).plan_id ?? d.plans[0]?.id ?? null;
  const save = async (windows) => {
    try { await putJSON("/api/schedule/windows", windows); toast("Schedule saved."); } catch (e) { toast(e.message); }
    ops.editing = null;
    renderSchedule();
  };
  const upcoming = d.upcoming.map((u) => {
    const w = u.window, ev = u.last_eval;
    return h("div", { class: "card" },
      h("div", { class: "row gap between wrap" },
        h("b", null, w.name || planName(w.plan_id)),
        h("span", { class: "muted small" }, u.active ? "window open now" : u.next ? `next ${when(u.next)}` : "no upcoming window")),
      kv("Plan", planName(w.plan_id)),
      kv("When", `${w.days.map((x) => DAYS[x]).join(", ") || "no days"} · ${w.start}–${w.end}${w.end < w.start ? " next day" : ""}`),
      kv("Head", w.head), kv("Start", w.auto_start ? "automatically (if control is on)" : "ask me first"),
      u.conditions_now ? conditionsView(u.conditions_now, d.snow, w) : null,
      u.today ? kv("Today", u.today) : null,
      u.wont_charge ? whyList([u.wont_charge]) : null,
      ev ? h("div", null,
        h("p", { class: "muted small" }, `Checked at ${clock(ev.at)}: ${ev.ok ? "every check passes" : (ev.why || []).length ? "it won't start yet, because" : ev.reason}`),
        ev.ok || !(ev.why || []).length ? checkList(ev.checks) : whyList(ev.why)) : null,
      h("div", { class: "row gap" },
        h("button", { type: "button", class: "btn slim", onclick: () => { ops.editing = { ...w }; renderSchedule(); } }, "Edit"),
        h("button", { type: "button", class: "btn slim", onclick: () => save(d.windows.map((x) => (x.id === w.id ? { ...x, enabled: !x.enabled } : x))) }, w.enabled ? "Disable" : "Enable"),
        h("button", { type: "button", class: "btn slim", onclick: async () => {
          if (await confirmDialog({ title: "Delete this window?", action: "Delete", danger: true }))
            save(d.windows.filter((x) => x.id !== w.id));
        } }, "Delete")));
  });
  fill(panel,
    h("div", { class: "healthbar" },
      h("p", { class: "muted small m-0" }, "The panel owns scheduling. Inside a window it checks the gates every minute and asks you to confirm once they all pass."),
      h("button", { type: "button", class: "btn pri", onclick: () => { ops.editing = { days: [1, 4], start: "09:00", end: "14:00", head: "mower", plan_id: d.plans[0]?.id ?? null, enabled: true, auto_start: false, name: "" }; renderSchedule(); } }, "Add window")),
    d.pending ? h("div", { class: "pad0" }, pendingCard(d.pending, state.status?.ops?.control_enabled)) : null,
    robotSchedulesCard(d.robot_schedules, planName, d.snow_switches),
    ops.editing ? windowEditor(ops.editing, d, save) : null,
    h("div", { class: "healthgrid" },
      h("div", { class: "card" },
        h("p", { class: "label" }, checkPlan === null ? "Right now" : `Right now · ${planName(checkPlan)}`),
        readinessView(checkPlan, true)),
      upcoming.length ? upcoming : h("div", { class: "card" }, stateLine("empty", "No windows yet."))),
    h("div", { class: "card m-12" }, h("p", { class: "label" }, "History"),
      d.log.length ? d.log.map((l) => h("div", null,
        kv(`${when(l.ts)} · ${l.outcome}`, `${planName((d.windows.find((w) => w.id === l.window_id) || {}).plan_id)}${(l.detail.why || []).length ? "" : ` ${l.detail.reason || l.detail.result || ""}`}`),
        (l.detail.why || []).length ? whyList(l.detail.why) : null))
                   : stateLine("empty", "Nothing yet.")));
}

// Schedules saved in the Yarbo app live on the robot and start runs without any of the panel's run rules (#64). The
// panel never writes them; it says they are there. So for the app's Automatically Schedules switch (ADR 0016), which
// has the robot or Yarbo's cloud make snow schedules by itself.
function robotSchedulesCard(list, planName, switches) {
  const auto = switches && switches.creates_schedules;
  if ((!list || !list.length) && !auto) return null;
  list = list || [];
  const runs = list.filter((s) => !s.patrol), patrols = list.filter((s) => s.patrol);
  return h("div", { class: "card m-12" },
    h("p", { class: "label" }, h("span", { class: "warntext" }, "On the robot itself")),
    auto ? h("p", { class: "small m-0 mb-6" },
      "Automatically Schedules is on in the Yarbo app: the robot may start snow runs by itself, with none of the "
      + "panel's checks. Switch it off on the app's Schedule page (shown with the snow blower attached) while the "
      + `panel schedules snow. (As of ${when(switches.at)}.)`) : null,
    runs.length === 0 ? null : h("p", { class: "small m-0 mb-6" },
      `${runs.length === 1 ? "A schedule was" : `${runs.length} schedules were`} saved in the Yarbo app. They start runs without the run rules (dry lawn, yard clear, someone home, daylight). Remove them in the app to let the panel decide.`),
    runs.map((s) => kv(s.name || `Schedule ${s.id}`,
      `${s.enabled ? "on" : "off"} · ${planName(s.plan_id)} · ${s.days.join(", ") || "no days"} · ${s.start_utc || "?"}–${s.end_utc || "?"} UTC`)),
    // Smart Cover patrols (schedule_type 4, #321): made in the app, run by the robot itself; the guards still act on
    // a patrol the panel sees.
    patrols.length ? h("p", { class: "small m-0 mt-8 mb-6" }, "Smart Cover patrols, made in the Yarbo app. The robot " +
      "runs these itself; the panel's guards still act on a patrol it sees. Change or delete them in the app.") : null,
    patrols.map((s) => kv(h("span", null, h("b", null, "Patrol"), ` · ${s.name || `Schedule ${s.id}`}`),
      `${s.enabled ? "on" : "off"} · ${s.days.join(", ") || "no days"} · ${s.start_utc || "?"}–${s.end_utc || "?"} UTC `,
      tag("from the app", ""))));
}

function windowEditor(w, d, save) {
  const controlOn = state.status?.ops?.control_enabled;
  return h("div", { class: "card m-12" },
    h("p", { class: "label" }, w.id ? "Edit window" : "New window"),
    h("div", { class: "formgrid" },
      field("Name (optional)", h("input", { class: "field", value: w.name || "", oninput: (e) => { w.name = e.target.value; } })),
      field("Plan", h("select", { class: "field", onchange: (e) => { w.plan_id = Number(e.target.value); } },
        d.plans.map((p) => h("option", { value: p.id, selected: p.id === w.plan_id }, planOption(p))))),
      field("From", h("input", { class: "field", type: "time", value: w.start, oninput: (e) => { w.start = e.target.value; } })),
      field("To", h("input", { class: "field", type: "time", value: w.end, oninput: (e) => { w.end = e.target.value; } })),
      field("Head", h("select", { class: "field", onchange: (e) => {
        w.head = e.target.value;
        if (w.head !== "snow") { w.conditions = null; w.repeat = false; }       // start conditions are snow-only
        renderSchedule();
      } },
        ["mower", "snow", "any"].map((x) => h("option", { value: x, selected: x === w.head }, x))))),
    w.head === "snow" ? conditionsEditor(w, d.snow) : null,
    h("fieldset", { class: "days" }, h("legend", { class: "muted small" }, "Days"),
      DAYS.map((name, i) => h("label", null, h("input", { type: "checkbox", checked: w.days.includes(i) || null,
        onchange: (e) => { w.days = e.target.checked ? [...new Set([...w.days, i])] : w.days.filter((x) => x !== i); } }), name))),
    h("label", { class: "row gap small" }, h("input", { type: "checkbox", checked: w.auto_start || null, onchange: (e) => { w.auto_start = e.target.checked; } }),
      "Start automatically when every gate passes", controlOn ? null : h("span", { class: "muted" }, " (only works once control is on)")),
    h("div", { class: "row gap" },
      h("button", { type: "button", class: "btn pri", onclick: () => {
        // The editor holds a copy; replace (or add) it in the saved list.
        getJSON("/api/schedule").then((cur) => save(w.id ? cur.windows.map((x) => (x.id === w.id ? w : x)) : [...cur.windows, w]));
      } }, "Save"),
      h("button", { type: "button", class: "btn", onclick: () => { ops.editing = null; renderSchedule(); } }, "Cancel")));
}

/* ------------------------------------------------- snow start conditions (#156) */
// A reading's value in the user's units: lengths are stored in mm and shown in cm or in; minutes stay minutes.
const condUnit = (unit, units) => (unit === "mm" ? (units === "us" ? "in" : "cm") : unit === "min" ? "min" : "");
const condShow = (unit, units, v) => (unit === "mm" ? Math.round(v / (units === "us" ? 25.4 : 10) * 10) / 10 : v);
const condStore = (unit, units, v) => (unit === "mm" ? Math.round(v * (units === "us" ? 25.4 : 10) * 10) / 10 : v);
const COND_START = { mm: 50, min: 30 };      // a new condition's first value: about 2 in, half an hour
const COND_TIP = "Only a measured snow depth lets an automatic window start by itself; a start that rests on an "
  + "estimate or on whether it is snowing asks you first. Unknown counts as not met. New snow counts from the end of "
  + "the last snow run that finished its plan.";

function conditionsView(c, snow, w) {
  const units = snow && snow.units;
  const len = (unit, v) => `${num(condShow(unit, units, v), 1)} ${condUnit(unit, units)}`;
  const now = (i) => (i.now == null ? "unknown" : i.unit ? len(i.unit, i.now) : i.now ? "yes" : "no");
  return h("div", null,
    kv(titled(h("span", null, "Starts when"), COND_TIP), `${c.mode === "all" ? "all of these" : "any of these"} are met`
      + `${w.repeat ? ", again after each clear" : ""}`),
    c.items.map((i) => kv(i.label,
      colored(i.met ? GREEN : MUTED, i.met ? "met" : "not yet"),
      ` · now ${now(i)}${i.value != null ? ` · needs ${len(i.unit, i.value)}` : ""}`)),
    c.met && w.auto_start && !c.measured_only ? h("p", { class: "muted small m-0" },
      "Met on an estimate, so it will ask you first.") : null);
}

function conditionsEditor(w, snow) {
  const units = snow && snow.units, readings = (snow && snow.readings) || {};
  const conds = w.conditions || { mode: "all", items: [] };
  const set = (next) => {
    w.conditions = next.items.length ? next : null;
    if (!w.conditions) w.repeat = false;
    renderSchedule();
  };
  const row = (it, idx) => {
    const r = readings[it.reading] || {};
    return h("div", { class: "row gap items-center wrap" },
      h("select", { class: "field", "aria-label": "Reading", onchange: (e) => {
        const nr = readings[e.target.value] || {};
        const fresh = { reading: e.target.value, value: nr.range ? COND_START[nr.unit] : null };
        set({ ...conds, items: conds.items.map((x, j) => (j === idx ? fresh : x)) });
      } }, Object.entries(readings).map(([k, v]) => h("option", { value: k, selected: k === it.reading }, v.label))),
      r.range ? h("input", { class: "field condnum", type: "number", step: "any", "aria-label": `${r.label} at least`,
        value: it.value == null ? "" : condShow(r.unit, units, it.value),
        onchange: (e) => {
          it.value = e.target.value === "" ? null : condStore(r.unit, units, Number(e.target.value));
        } }) : null,
      r.range ? h("span", { class: "muted small" }, condUnit(r.unit, units)) : null,
      btn("Remove", () => set({ ...conds, items: conds.items.filter((_, j) => j !== idx) }), "btn slim"));
  };
  return h("fieldset", { class: "conds" },
    h("legend", { class: "muted small" }, titled(h("span", null, "Start conditions (optional)"), COND_TIP)),
    conds.items.length > 1 ? h("label", null, "Start when",
      h("select", { class: "field", onchange: (e) => set({ ...conds, mode: e.target.value }) },
        h("option", { value: "all", selected: conds.mode === "all" || null }, "all are met"),
        h("option", { value: "any", selected: conds.mode === "any" || null }, "any is met"))) : null,
    conds.items.map(row),
    conds.items.length < 6 ? btn("Add a condition", () => set({ ...conds, items: [...conds.items,
      { reading: "new_snow", value: COND_START.mm }] }), "btn slim") : null,
    conds.items.length ? h("label", null,
      h("input", { type: "checkbox", checked: w.repeat || null, onchange: (e) => { w.repeat = e.target.checked; } }),
      titled(h("span", null, "Start again the same day after each clear"),
        "After a start, it waits for its conditions to be unmet and then met again, at least an hour later. A clear "
        + "that was stopped does not count, so it never starts over and over.")) : null);
}

/* ---------------------------------------------------------- maintenance */
const maint = { pausedOpen: false };       // whether the fold of paused items is open, kept across redraws

async function renderMaintenance() {
  const panel = $("#p-maintenance");
  if (!panel.firstChild) fill(panel, stateLine("loading", "Loading…", null, "pad"));
  let d;
  try { d = await getJSON("/api/maintenance"); }
  catch (e) {
    fill(panel, stateLine("error", `Could not load maintenance: ${e.message}`, renderMaintenance, "pad"));
    return;
  }
  // A refusal keeps what was typed (no redraw); the server keeps when each item was last done and where its count starts.
  const saveItems = async (items) => {
    try { await putJSON("/api/maintenance/items", items); } catch (e) { toast(e.message); return; }
    renderMaintenance();
  };
  const raw = d.items.map(({ id, key, name, unit, interval, note, head }) => ({ id, key, name, unit, interval, note, head }));
  const DUE_KIND = { overdue: "bad", due: "bad", "due soon": "warn", ok: "ok" };   // tag and bar kinds
  const UNIT = { blade_hours: "h", distance_km: "km", mows: "runs", runs: "runs", snow_runs: "runs", charge_cycles: "charges", days: "days", head_change: "" };
  const count = (it, v) => `${num(v, ["mows", "runs", "snow_runs", "charge_cycles", "head_change"].includes(it.unit) ? 0 : 1)}${UNIT[it.unit] ? ` ${UNIT[it.unit]}` : ""}`;
  // Units with no number to set: once per head change, when the item's head goes on or comes off, or as needed.
  const NO_COUNT = ["head_change", "head_on", "head_off", "as_needed"];
  const markDone = async (it) => {
    try {
      await postJSON(`/api/maintenance/${it.id}/done`, {});
      toast(`${it.name}: marked done.`);
    } catch (e) { toast(e.message); }
    renderMaintenance();
  };
  const card = (it) => h("div", { class: "card" },
    cardHead(it.name, h("span", { class: "row gap items-center" },      // one group, so the two wrap together
      it.head !== "any" ? tag(it.head_label) : null,
      tag(it.due, DUE_KIND[it.due] || ""))),
    h("p", { class: "muted small" }, it.unit_label),
    it.paused ? h("p", { class: "muted small m-0 mb-6" }, it.paused_why) : null,
    it.recommended ? h("p", { class: "muted tiny m-0 mb-6" },
      h("a", { href: it.recommended.source, target: "_blank", rel: "noopener" }, it.recommended.says),
      it.recommended.interval !== null && (it.recommended.interval !== it.interval || it.recommended.unit !== it.unit)
        ? [" · ", h("button", { type: "button", class: "linkbtn inline",
            onclick: () => saveItems(raw.map((x) => (x.id === it.id ? { ...x, interval: it.recommended.interval, unit: it.recommended.unit } : x))) },
            `use ${count({ unit: it.recommended.unit }, it.recommended.interval)}`)] : null) : null,
    it.pct !== null ? bar(Math.min(100, it.pct), 100, { kind: DUE_KIND[it.due] || "" }) : null,
    NO_COUNT.includes(it.unit) ? kv("Last done", when(it.done_at))
      : kv("Since last done",
        `${count(it, it.used)}${it.interval ? ` of ${count(it, it.interval)}` : ""} · ${when(it.done_at)}`),
    !NO_COUNT.includes(it.unit) ? field("Interval",
      h("input", { class: "field", type: "number", min: "0", step: "any", value: it.interval ?? "", placeholder: "your choice", "data-key": `maint-int-${it.id}`,
        onchange: (e) => saveItems(raw.map((x) => (x.id === it.id ? { ...x, interval: e.target.value ? Number(e.target.value) : null } : x))) })) : null,
    h("div", { class: "row gap" },
      btn("Mark done", () => markDone(it), "btn slim",
        { "data-key": `maint-done-${it.id}`, "aria-label": `Mark ${it.name} done` }),
      btn("Delete…", async () => {
        if (await confirmDialog({ title: `Delete “${it.name}”?`, action: "Delete", danger: true }))
          saveItems(raw.filter((x) => x.id !== it.id));
      }, "btn slim", { "data-key": `maint-del-${it.id}`, "aria-label": `Delete ${it.name}` })));
  const active = d.items.filter((it) => !it.paused), paused = d.items.filter((it) => it.paused);
  // The attached head pauses every paused item, so they share one reason.
  const why = paused.length ? paused[0].paused_why.replace(/\.$/, "") : "";
  fill(panel,
    h("div", { class: "healthbar" },
      h("p", { class: "muted small m-0" }, "Counters come from recorded runs. Intervals start at Yarbo's own advice where it gives one; “Mark done” restarts the count."),
      h("span", { class: "muted small" }, `blade ${num(d.counters.blade_hours, 1)} h · ${num(d.counters.distance_km, 1)} km · ${d.counters.runs} runs (${d.counters.snow_runs} snow) · ${d.counters.charge_cycles} charges`)),
    active.length ? h("div", { class: "healthgrid" }, active.map(card))
      : stateLine("empty", paused.length ? "Every item is paused." : "No maintenance items yet. Add one below.", null,
        "pad"),
    paused.length ? fold({ key: "maint-paused", summary: h("span", { class: "muted small" }, why), count: paused.length,
                           open: maint.pausedOpen, ontoggle: (now) => { maint.pausedOpen = now; }, cls: "maintfold" },
      h("div", { class: "healthgrid" }, paused.map(card))) : null,
    h("div", { class: "card m-12" }, cardHead("Add an item"),
      h("div", { class: "formgrid" },
        field("Name", h("input", { class: "field", id: "mnew" })),
        field("For",
          h("select", { class: "field", id: "mnewhead" },
            Object.entries(d.heads).map(([k, v]) => h("option", { value: k }, v)))),
        field("Counts",
          h("select", { class: "field", id: "mnewunit" }, Object.entries(d.units).map(([k, v]) => h("option", { value: k }, v)))),
        field("Interval", h("input", { class: "field", id: "mnewint", type: "number", min: "0", step: "any" }))),
      btn("Add", () => {
        const name = $("#mnew").value.trim(), unit = $("#mnewunit").value, head = $("#mnewhead").value;
        if (!name) { toast("Give it a name."); return; }
        if (["head_on", "head_off"].includes(unit) && head === "any") { toast("Pick the head it goes on or comes off: Mower or Snow blower."); return; }
        const typed = $("#mnewint").value ? Number($("#mnewint").value) : null;
        const interval = NO_COUNT.includes(unit) ? (unit === "as_needed" ? null : 1) : typed;
        saveItems([...raw, { name, unit, head, interval }]);
      }, "btn pri")));
}

/* ------------------------------------------------- camera polygons on map */
const shortCam = (c) => c.replace(/_frigate$/, "").replace(/_/g, " ");

// Area of a [[lon, lat], ...] ring in m²: shoelace in metres around the first corner (fine at yard scale).
function ringAreaM2(ring) {
  if (!ring || ring.length < 3) return 0;
  const [lon0, lat0] = ring[0], kx = 111320 * Math.cos(lat0 * Math.PI / 180), ky = 110540;
  const pts = ring.map(([lon, lat]) => [(lon - lon0) * kx, (lat - lat0) * ky]);
  let a = 0;
  for (let i = 0; i < pts.length; i++) {
    const [x1, y1] = pts[i], [x2, y2] = pts[(i + 1) % pts.length];
    a += x1 * y2 - x2 * y1;
  }
  return Math.abs(a) / 2;
}

const validPolys = (polys) => Object.fromEntries(Object.entries(polys || {}).filter(([, r]) => ringAreaM2(r) >= 1));

function opsMapInit() {
  const map = state.map;
  ops.camMarkers = [];
  for (const id of ["cameras", "draw"]) map.addSource(id, { type: "geojson", data: EMPTY });
  map.addLayer({ id: "cameras-fill", type: "fill", source: "cameras", paint: { "fill-color": MAP.camera, "fill-opacity": 0.06 } }, "track-line");
  map.addLayer({ id: "cameras-line", type: "line", source: "cameras", paint: { "line-color": MAP.camera, "line-width": 1.5, "line-dasharray": [0.5, 2] } }, "track-line");
  map.addLayer({ id: "draw-fill", type: "fill", source: "draw", filter: ["==", ["geometry-type"], "Polygon"], paint: { "fill-color": MAP.edit, "fill-opacity": 0.25 } });
  map.addLayer({ id: "draw-line", type: "line", source: "draw", filter: ["!=", ["geometry-type"], "Point"], paint: { "line-color": MAP.edit, "line-width": 2.5 } });
  map.addLayer({ id: "draw-pts", type: "circle", source: "draw", filter: ["==", ["geometry-type"], "Point"],
                 paint: { "circle-radius": ["case", ["get", "first"], 8, 5], "circle-color": MAP.onmap,
                          "circle-stroke-color": MAP.edit, "circle-stroke-width": 2 } });
  loadCameraPolygons();
}

// Zones load after this file's layers are added and also slot in under the track, which would bury the coverage.
function raiseCameraLayers() {
  const map = state.map;
  if (!map || !map.getLayer("track-line")) return;
  for (const id of ["cameras-fill", "cameras-line"]) if (map.getLayer(id)) map.moveLayer(id, "track-line");
}

function applyCamVisibility() {
  (ops.camMarkers || []).forEach((m) => { m.getElement().style.display = camerasVisible() && state.layers.labels ? "" : "none"; });
}

async function loadCameraPolygons() {
  let d;
  try { d = await getJSON("/api/frigate/cameras"); } catch { return; }
  const polys = validPolys(d.polygons);
  setSource("cameras", { type: "FeatureCollection", features: Object.entries(polys).map(([cam, ring]) => ({
    type: "Feature", properties: { cam }, geometry: { type: "Polygon", coordinates: [[...ring, ring[0]]] } })) });
  raiseCameraLayers();
  (ops.camMarkers || []).forEach((m) => m.remove());
  ops.camMarkers = Object.entries(polys).map(([cam, ring]) => new maplibregl.Marker({ element: h("div", { class: "zlabel cam" }, shortCam(cam)) })
    .setLngLat(centroid([...ring, ring[0]])).addTo(state.map));
  applyCamVisibility();
}

// `back` is where to return once drawing is over (Settings → Cameras); drawing itself happens on the Live map.
function startDraw(camera, back = null) {
  if (ops.drawing) { ops.drawing.back = null; ops.drawing.finish(false); }   // pre-empted: stay on the map
  $(".drawpanel")?.remove();
  if (location.hash !== "#live") location.hash = "#live";
  const map = state.map;
  const d = { camera, pts: [], hover: null, back };
  ops.drawing = d;
  syncLiveMode();
  map.doubleClickZoom.disable();
  map.getCanvas().style.cursor = "crosshair";
  if (!state.layers.cameras) $('.tool[data-layer="cameras"]')?.click();
  requestAnimationFrame(() => { if (!state.fitted) state.fitted = fitYard(); });

  const near = (a, b, tol) => { const pa = map.project(a), pb = map.project(b); return Math.hypot(pa.x - pb.x, pa.y - pb.y) <= tol; };
  const status = h("p", { class: "small" });
  const save = h("button", { type: "button", class: "btn pri", onclick: () => d.finish(true) }, "Save");
  const undo = h("button", { type: "button", class: "btn", onclick: () => { d.pts.pop(); redraw(); } }, "Undo");
  const redraw = () => {
    const pts = d.pts, ring = d.hover && pts.length ? [...pts, d.hover] : pts;
    const feats = pts.map((p, i) => ({ type: "Feature", properties: { first: i === 0 && pts.length >= 3 }, geometry: { type: "Point", coordinates: p } }));
    if (ring.length >= 3) feats.push({ type: "Feature", properties: {}, geometry: { type: "Polygon", coordinates: [[...ring, ring[0]]] } });
    else if (ring.length === 2) feats.push({ type: "Feature", properties: {}, geometry: { type: "LineString", coordinates: ring } });
    setSource("draw", { type: "FeatureCollection", features: feats });
    const area = ringAreaM2(pts);
    status.textContent = pts.length < 3 ? `${pts.length} corner${pts.length === 1 ? "" : "s"} so far; at least 3 needed.`
                                        : `${pts.length} corners · ${Math.round(area)} m². Click the first corner (or Save) to finish.`;
    save.disabled = !(pts.length >= 3 && area >= 1);
    undo.disabled = !pts.length;
  };
  const onClick = (e) => {
    const p = [e.lngLat.lng, e.lngLat.lat];
    if (d.pts.length >= 3 && near(p, d.pts[0], 12)) { d.finish(true); return; }
    if (d.pts.length && near(p, d.pts[d.pts.length - 1], 8)) return;  // a double-click or a shaky click: same corner
    d.pts.push(p);
    redraw();
  };
  const onMove = (e) => { if (d.pts.length) { d.hover = [e.lngLat.lng, e.lngLat.lat]; redraw(); } };
  const onOut = () => { d.hover = null; redraw(); };
  const onKey = (e) => {
    if (e.target.closest?.("input, textarea, select")) return;
    if (e.key === "Escape") d.finish(false);
    else if (e.key === "Enter") d.finish(true);
    else if (e.key === "Backspace" || (e.key === "z" && (e.ctrlKey || e.metaKey))) { e.preventDefault(); d.pts.pop(); redraw(); }
  };
  const panel = h("div", { class: "alignpanel drawpanel", role: "dialog", "aria-label": `Draw coverage for ${shortCam(camera)}` });
  d.finish = async (keep) => {
    if (ops.drawing !== d) return;
    if (keep && !(d.pts.length >= 3 && ringAreaM2(d.pts) >= 1)) { toast("Add at least 3 separate corners first."); return; }
    map.off("click", onClick);
    map.off("mousemove", onMove);
    map.off("mouseout", onOut);
    document.removeEventListener("keydown", onKey);
    map.doubleClickZoom.enable();
    map.getCanvas().style.cursor = "";
    ops.drawing = null;
    syncLiveMode();
    setSource("draw", EMPTY);
    const leave = () => { panel.remove(); if (d.back) location.hash = d.back; };
    if (!keep) { leave(); return; }
    let cams;
    try {
      cams = await getJSON("/api/frigate/cameras");
      await putJSON("/api/settings/camera_polygons", { ...validPolys(cams.polygons), [camera]: d.pts });
    } catch (e) { toast(e.message); leave(); return; }
    await loadCameraPolygons();
    const left = cams.yard.filter((c) => c !== camera && !(ringAreaM2(cams.polygons[c]) >= 1));
    fill(panel,
      h("p", { class: "label" }, `Saved: ${shortCam(camera)} · ${Math.round(ringAreaM2(d.pts))} m²`),
      h("p", { class: "muted small" }, left.length ? "Yard cameras still without coverage:" : "Every yard camera has its coverage."),
      left.length ? h("div", { class: "camchips" }, left.map((c) => h("button", { type: "button", class: "btn slim", onclick: () => startDraw(c, d.back) }, shortCam(c)))) : null,
      h("div", { class: "row gap" }, h("button", { type: "button", class: "btn", onclick: leave }, "Done")));
  };
  map.on("click", onClick);
  map.on("mousemove", onMove);
  map.on("mouseout", onOut);
  document.addEventListener("keydown", onKey);
  fill(panel,
    h("p", { class: "label" }, `Coverage: ${shortCam(camera)}`),
    h("img", { class: "snap", alt: `What ${shortCam(camera)} sees now`, src: `/api/frigate/snapshot/${encodeURIComponent(camera)}.jpg?height=240&t=${Date.now()}` }),
    h("p", { class: "muted small" }, "Click the corners of the ground this camera can see. Click the first corner again to finish. Backspace undoes a corner; Esc cancels."),
    status,
    h("div", { class: "row gap" }, save, undo, h("button", { type: "button", class: "btn", onclick: () => d.finish(false) }, "Cancel")));
  $(".mapwrap").append(panel);
  redraw();
}

startFollowTimer();
