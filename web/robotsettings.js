/* Robot → Settings (#robot/settings/<section>): the robot's own settings, one section at a time, chosen from the list
   on the left as in Settings. Each section is one or more settingsEditor cards (app.js): changes wait in the card
   until Save, which asks first; the server saves, reads back and puts the old values back on a mismatch. Edits stay
   in their card while another section is open, and the list says how many wait.
   Loaded after settings.js and uses its helpers (switchCtl, phoneNav, srow, disable) and app.js's (h, fill, fold,
   dot, getJSON, putJSON, postJSON, stateLine, settingsEditor, headName, utcOffsetText). Nothing here sends anything
   but the saves and Find my Yarbo, each captured or statically read and gated on the server: the snow blower's Work
   Preferences and the global record's identity replay (app/snowprefs.py, app/globalrecord.py, ADR 0022, ADR 0025),
   the Leaf Blower's and the trimmer's preferences (app/headprefs.py, ADR 0025, untested on a robot), the
   dead-reckoning limits (app/lowcfd.py), the robot's sound, its protections and its locating sound
   (app/devicesettings.py, control.DEVICE, ADR 0024), the geo-fence alert (app/geofence.py, ADR 0024), and the
   no-charging periods (app/nocharge.py, ADR 0029, untested on a robot), changed one at a time from the card under
   their list. */
"use strict";

const RSECTIONS = [
  ["snow", "Snow preferences", "The snow blower's Work Preferences, as the Yarbo app has them"],
  ["blower", "Leaf blower", "The leaf blower's Obstacle Avoidance Mode, as the Yarbo app's General settings has it"],
  ["trimmer", "Trimmer", "The trimmer's Work Preferences, as the Yarbo app has them with a trimmer fitted"],
  ["security", "Security", "Sentry Mode, the child lock and the robot's protections, as the Yarbo app's General " +
    "settings has them"],
  ["sound", "Sound", "The robot's voice, alerts and volume"],
  ["charging", "Charging", "When the robot may not charge"],
  ["rtk", "Driving without RTK", "How far the robot may drive when it loses its RTK fix, before it stops"],
];
// find: Find my Yarbo's card (kept, so its buttons keep focus), the Security read it waits on (read: null or
// "loading", "ok", "error" with its error), why it can't go (from that read), the last send ({play, at}) and whether
// one is on its way.
// replay: the identity replay's card (kept), whether a replay is on its way, what the last one said, and from the
// snow preferences' read: why it can't go now, whether it is still untested, and whether that read has come.
const rset = { section: "snow", eds: {}, head: undefined, offline: false,
               find: { box: null, read: null, error: null, blocked: null, sent: null, busy: false },
               replay: { box: null, busy: false, result: null, blocked: null, untested: true, read: false },
               // periods: the card under the no-charging list (ADR 0029): the list as last read, why it can't be
               // changed now, the offset a save carries, the open form ({op, id, start, end, enable}) and the last result.
               periods: { box: null, live: null, list: null, blocked: null, offset: null, zone: null, untested: true, read: false, busy: false, error: null,
                          form: null, result: null } };
// HeadMsg.head_type values (app/heads.py; tests/test_heads.py keeps these equal to it).
const SNOW_BLOWER = 1;
const BLOWER = 2;
const TRIMMER_HOSTS = [3, 4, 5];                // the heads the trimmer module fits: Mower, Smart Cover, Mower Pro
// The heads' sections show their card only while their head is on the robot, as in the app.
const HEAD_SECTIONS = {
  snow: ["Snow blower preferences", "Shows while the snow blower is the head on the robot.",
         (t) => t === SNOW_BLOWER, "Snow blower not on the robot"],
  blower: ["Leaf blower", "Shows while the leaf blower is the head on the robot.", (t) => t === BLOWER,
           "Leaf blower not on the robot"],
  trimmer: ["Trimmer", "Shows while a Mower, Mower Pro or Smart Cover is the head on the robot, with a trimmer fitted.",
            (t) => TRIMMER_HOSTS.includes(t), "No trimmer head on the robot"],
};
const headAway = (id, t) => !!HEAD_SECTIONS[id] && !HEAD_SECTIONS[id][2](t);
const OFFLINE_S = 120;           // no message from the robot for this long: offline (its last values stay, read-only)

// The robot is offline: the link is down, or nothing has come from it for a while.
function robotOffline(s = state.status) {
  const t = s && s.transport && s.transport.robot;
  if (!t) return false;
  return t.connected === false || (typeof t.last_message_age_s === "number" && t.last_message_age_s > OFFLINE_S);
}
const headNow = () => (state.status && state.status.robot ? state.status.robot.head_type ?? null : null);

/* ------------------------------------------------------------- the editors */
// The snow blower's six Work Preferences (#319; ADR 0022), as the server lists them (app/snowprefs.py fields()).
const snowRow = (f) => ({ key: f.key, label: f.label, help: f.help, value: f.value, why: f.why || null,
  kind: f.type === "bool" ? "bool" : f.type === "int" ? "int" : "choice", min: f.min, max: f.max, unit: f.unit,
  options: f.options, invert: !!f.invert });

const snowSpec = () => ({
  key: "prefs", title: "Snow blower preferences", what: "the preferences",
  read: async () => {
    const d = await getJSON("/api/snow-preferences");
    // The identity replay below goes under the same gate, and says whether it is still untested (control.UNPROVED).
    Object.assign(rset.replay, { blocked: d.blocked || null, untested: d.replay_untested !== false, read: true });
    if (rset.replay.box) drawReplay();
    return { rows: d.fields.map(snowRow), blocked: d.blocked };
  },
  // Switching the auger's anti-freeze on asks with the danger style and tells the server it was confirmed.
  ask: (edits) => (edits.anti_freeze_ctl === true
    ? { danger: true, confirm: true, text: "Auger anti-freeze on: the auger will turn by itself for 2 seconds every " +
        "30 minutes, with nobody starting it. Keep people and pets clear of the auger." } : {}),
  write: (changes, expect, asked) => putJSON("/api/snow-preferences", { changes, expect, confirm: !!asked.confirm }),
  after: (r) => (r.fields ? r.fields.map(snowRow) : null),
  offline: () => robotOffline(),
  onchange: () => drawRobotSettingsNav(),
});

// Work Preferences of heads nobody here owns (ADR 0025; app/headprefs.py): the Leaf Blower's Obstacle avoidance mode
// (#328) and the trimmer's settings (#332). Every row is untested on a robot and says so (its help, and the shared
// editor's confirm); every save asks with the danger style, saying what the change does. `unlisted`: a choice the robot
// holds none of (a moving speed of 0.0) reads "not set".
const headRow = (f) => ({ key: f.key, label: f.label, help: untestedHelp(f), value: f.value, why: f.why || null,
  kind: f.type, min: f.min, max: f.max, unit: f.unit, options: f.options, unlisted: f.unlisted || null,
  untested: !!f.untested });
const HEAD_SAYS = {
  enable_blower_bypass: "Obstacle avoidance mode changes how the robot handles obstacles on its later blower runs.",
  en_trimmer: "With the trimmer on, later plans run its line along the edges, spinning.",
  trimming_moving_speed: "The moving speed is how fast the robot drives while it trims.",
  trimmer_line_feed_frequency: "The line feed frequency sets how often the trimmer feeds out line during runs.",
};
const headSpec = (which, title, what) => () => ({
  key: which, title, what,
  read: async () => {
    const d = await getJSON(`/api/${which}-preferences`);
    return { rows: d.fields.map(headRow), blocked: d.blocked };
  },
  ask: (edits) => ({ danger: true, confirm: true, text: Object.keys(edits).map((k) => HEAD_SAYS[k]).filter(Boolean)
    .join(" ") }),
  write: (changes, expect, asked) => putJSON(`/api/${which}-preferences`, { changes, expect,
                                                                          confirm: !!asked.confirm }),
  after: (r) => (r.fields ? r.fields.map(headRow) : null),
  offline: () => robotOffline(),
  onchange: () => drawRobotSettingsNav(),
});

// How far the robot may drive without an RTK fix (#51, app/lowcfd.py): the app's PPVS (Beta) page under Yarbo Lab.
// The three distances save whole; the two switches are shown as the robot has them.
function cfdSpec() {
  let fields = [];
  const rows = (settings) => fields.map((f) => ({ key: f.key, label: f.label, help: f.help, value: settings[f.key],
    why: f.editable ? null : "the panel only reads it", kind: f.type === "bool" ? "bool" : "number", min: f.min,
    max: f.max, step: f.step, unit: f.unit }));
  return {
    key: "cfd", title: "Driving without RTK", what: "the limits",
    lead: h("p", { class: "shelp edlead" }, "The Yarbo app's PPVS (Beta) page, under Yarbo Lab."),
    read: async () => {
      const d = await getJSON("/api/low-cfd");
      fields = d.fields;
      return { rows: rows(d.settings), blocked: d.blocked,
        foot: d.areas ? h("p", { class: "shelp" }, `The robot also keeps its own limits for ${d.areas} ` +
          `area${d.areas === 1 ? "" : "s"} (Map Studio shows them); those are set in the Yarbo app, and whether they ` +
          "win over these is not known yet.") : null };
    },
    // A longer limit warns, with the danger style: the robot can drift further off its path without RTK.
    ask: (edits, byKey) => (Object.entries(edits).some(([k, x]) => x > byKey[k].value)
      ? { danger: true, text: "A longer limit lets the robot drive further on its own reckoning when RTK drops out, " +
          "where it can drift off its path." } : {}),
    write: (changes, expect) => putJSON("/api/low-cfd", { changes, expect }),
    after: (r) => (r.after ? rows(r.after) : null),
    offline: () => robotOffline(),
    onchange: () => drawRobotSettingsNav(),
  };
}

// Security (ADR 0024): Sentry Mode and the child lock both ways (the child lock on a Yarbo Mini only), person detection
// and the geo-fence alert on only. Unknown is shown as unknown, never as off. Sentry Mode and the child lock ask with
// the danger confirm, saying what the robot will and won't do; switching a protection on asks with the plain one.
const SHOWN = [["on", "on"], ["off", "off"], ["unknown", "unknown"]];
const onOff = (v) => (v === true || v === 1 ? "on" : v === false || v === 0 ? "off" : "unknown");
const shownRow = (key, label, help, value, more = {}) => ({ key, label, help, value, kind: "choice", options: SHOWN,
  why: null, ...more });
const SENTRY_TIP = "While it is on, the panel refuses runs and resumes itself. Stop, Pause and Return to dock still work.";
// A command with no first proof on a robot yet (control.UNPROVED) says so in its row; the shared editor's confirm says
// it again (web/app.js doSave).
const UNTESTED = "Untested on a robot: built from the Yarbo app's code.";
const untestedHelp = (f) => (f.untested ? [f.help, UNTESTED].filter(Boolean).join(" ") : f.help);   // help may be null
// A row as the server lists it: a switch, or "unknown" in words while the robot hasn't reported it.
const secRow = (f) => {
  const more = { why: f.why || null, tip: f.key === "sentry" ? SENTRY_TIP : null, untested: !!f.untested };
  const help = untestedHelp(f);
  return f.value === null || f.value === undefined ? shownRow(f.key, f.label, help, "unknown", more)
    : { key: f.key, label: f.label, help, value: f.value, kind: "bool", ...more };
};
// What each change does, as the Confirm board words it: what is known, and what is not known yet, in those words.
const SECURITY_SAYS = {
  "sentry:true": "Sentry Mode on: the robot stays locked and connected, tracking its GPS position, using little power; " +
    "its cameras and Find my Yarbo keep working. It won't start a run or a resume from the panel while it is on: the " +
    "panel refuses them itself. Whether the robot also refuses them, and whether it alerts you if it is moved, is not " +
    "known yet.",
  "sentry:false": "Sentry Mode off: the robot takes runs, schedules and commands again, with every check as usual. " +
    "It won't stay locked: anyone at the robot can use its controls.",
  "child_lock:true": "Child lock on (Yarbo Mini only): the robot restricts its own controls, as the Yarbo app says. " +
    "What it does mid-run is not known yet, so the panel switches it on only with no plan open.",
  "child_lock:false": "Child lock off: the robot's own controls work again.",
  "person_detect:true": "Person detection on: the robot uses its own person detection. Switching it off stays in the " +
    "Yarbo app.",
};
const SECURITY_TITLES = { "sentry:true": "Switch Sentry Mode on?", "sentry:false": "Switch Sentry Mode off?",
  "child_lock:true": "Switch the child lock on?", "child_lock:false": "Switch the child lock off?",
  "person_detect:true": "Switch person detection on?" };

function securitySpec() {
  return {
    key: "security", title: "Protections", what: "the robot's protections",
    read: async () => {
      // Find my Yarbo waits on this read: its buttons stay off until it says whether the sound may play.
      const f = rset.find;
      f.read = "loading";
      if (f.box) drawFind();
      let d;
      try {
        d = await getJSON("/api/robot/security");
      } catch (e) {
        f.read = "error";
        f.error = e.message || String(e);
        throw e;
      }
      f.read = "ok";
      f.blocked = d.find_blocked || null;
      f.untested = !!d.find_untested;
      return {
        rows: d.fields.map(secRow), blocked: d.blocked, sentry: d.sentry,
        foot: d.sentry === true ? note("warn", h("b", null, "Sentry Mode is on."), " The panel refuses runs and " +
          "resumes until it is off. Stop, Pause and Return to dock still work.") : null,
        unanswered: d.answered === false, age_s: d.age_s,
      };
    },
    // Danger for Sentry Mode and the child lock either way; plain for a protection switched on (Jeff's Q8). Person
    // detection is never switched off, not even to undo a failed save, and the dialog says so.
    ask: (edits) => {
      const keys = Object.entries(edits).map(([k, v]) => `${k}:${v}`);
      const danger = keys.some((k) => !k.startsWith("person_detect"));
      return { danger, confirm: true, title: keys.length === 1 ? SECURITY_TITLES[keys[0]] : null,
               text: keys.map((k) => SECURITY_SAYS[k]).filter(Boolean).join(" "),
               putBack: "person_detect" in edits ? "The panel reads the settings back and puts the old ones back if " +
                 "they don't match, except person detection: it stays on, as the panel never switches it off." : null };
    },
    write: (changes, expect, asked) => putJSON("/api/robot/security", { changes, expect, confirm: !!asked.confirm }),
    after: () => null,                    // read the robot again: the Sentry note and the list follow what it has now
    offline: () => robotOffline(),
    onchange: () => { drawRobotSettingsNav(); drawFind(); },
  };
}

// The geo-fence alert (ADR 0024): in the robot's global settings record, so saved on the charger with no plan, as the
// other settings records are (app/geofence.py). On only.
const fenceSpec = () => ({
  key: "fence", title: "Geo-fence alert", what: "the geo-fence alert",
  read: async () => {
    const d = await getJSON("/api/robot/geo-fence");
    return { rows: d.fields.map(secRow), blocked: d.blocked };
  },
  ask: () => ({ title: "Switch the geo-fence alert on?", text: "Geo-fence alert on: you get a notification if the " +
    "robot leaves its geo-fence. Switching it off stays in the Yarbo app." }),
  write: (changes, expect) => putJSON("/api/robot/geo-fence", { changes, expect, confirm: true }),   // after the confirm
  after: (r) => (r.fields ? r.fields.map(secRow) : null),
  offline: () => robotOffline(),
  onchange: () => drawRobotSettingsNav(),
});

// No-charging periods (#324; ADR 0029): listed as the robot has them, daily, at the offset of the device that saved
// them. The list stays read-only; the card under it (drawPeriods) adds, changes, switches and deletes one at a time.
const chargingSpec = () => ({
  key: "charging", title: "No-charging periods", what: "the no-charging periods",
  lead: h("p", { class: "shelp" }, "The robot does not charge during a period, every day. Runs the panel starts " +
    "still check the battery first."),
  read: async () => {
    let d;
    try { d = await getJSON("/api/robot/charging"); }
    catch (err) {
      rset.periods.error = err.message;                // the card below says so, not "Loading…" for ever
      if (rset.periods.box) drawPeriods();
      throw err;
    }
    rset.periods.error = null;
    const known = Array.isArray(d.periods), list = known ? d.periods : [], quiet = d.answered === false;
    Object.assign(rset.periods, { list: known ? list : null, blocked: d.blocked || null, offset: d.offset || null, zone: d.zone || null,
                                  untested: d.untested !== false, read: true });
    if (rset.periods.box) drawPeriods();
    const here = -new Date().getTimezoneOffset();
    // The offset the period was saved at, when it isn't this browser's; one the panel can't read says so.
    const at = (m) => (m === null || m === undefined ? ", offset unknown"
      : m !== here ? `, at ${utcOffsetText(m)}` : "");
    return {
      rows: list.map((p, i) => shownRow(`period:${p.id ?? i}`,
        `${p.start || "?"}–${p.end || "?"} ${p.next_day ? "next day" : "same day"}`,
        `Every day${at(p.utc_offset_min)}.`, onOff(p.enabled))),
      blocked: "change them in the card below, one period at a time",
      // Not answered: what it has now is not known, never "none".
      foot: !known ? stateLine("empty", "Not known yet: the robot has not answered. Refresh to ask again.")
        : !list.length && quiet ? stateLine("empty", "Not known now. At the last read the robot had none.")
        : !list.length ? stateLine("empty", "No no-charging periods. The robot charges whenever it is on its charger.")
        : h("p", { class: "shelp" }, "These are the periods the robot reports. Whether it keeps them when the head " +
            "changes is not known: a period made for mowing may still hold charging with the snow blower on."),
      unanswered: quiet, age_s: null, answered: d.answered === true && known,
      quiet: !known ? "nothing has been read yet" : "these are from an earlier read",
    };
  },
  readOnly: true,
  write: () => Promise.reject(new Error("the panel only shows these")),       // never: the card is read-only
  offline: () => robotOffline(),
  onchange: () => drawRobotSettingsNav(),
});

// Sound (ADR 0024): on/off and volume are saved together, the voice in a message of its own (app/devicesettings.py).
// The volume (0 to 100 %) is a slider, as in the app.
const soundRow = (f) => ({ key: f.key, label: f.label, help: untestedHelp(f), value: f.value, why: f.why || null,
  kind: f.key === "volume" && f.type === "number" ? "slider" : f.type, min: f.min, max: f.max, step: f.step, unit: f.unit, options: f.options, untested: !!f.untested });

const soundSpec = () => ({
  key: "sound", title: "Sound", what: "the sound settings",
  read: async () => {
    const d = await getJSON("/api/robot/sound");
    return { rows: d.fields.map(soundRow), blocked: d.blocked, unanswered: d.answered === false, age_s: d.age_s };
  },
  write: (changes, expect) => putJSON("/api/robot/sound", { changes, expect }),
  after: (r) => (r.fields ? r.fields.map(soundRow) : null),
  offline: () => robotOffline(),
  onchange: () => drawRobotSettingsNav(),
});

const RS_SPECS = { snow: snowSpec, security: securitySpec, fence: fenceSpec, sound: soundSpec,
                   charging: chargingSpec, rtk: cfdSpec,
                   blower: headSpec("blower", "Leaf blower preferences", "the leaf blower's preferences"),
                   trimmer: headSpec("trimmer", "Trimmer preferences", "the trimmer's preferences") };

/* ------------------------------------------------------------- no-charging periods */
// ADR 0029: one period a message, as the app sends them; the server reads the list back and puts a change back (or
// deletes an add) that the robot lists differently. Each asks first, in words, with the plain confirm.
const PERIOD_RE = /^([01]\d|2[0-3]):[0-5]\d$/;
const periodWords = (start, end) => `won't charge from ${start} to ${end}${end < start ? " the next day" : ""}, every day`;
const shownPeriod = (p) => ({ start: p.start ?? null, end: p.end ?? null, enabled: p.enabled ?? null,
                               utc_offset_min: p.utc_offset_min ?? null });

async function periodSend(op, p = null) {
  const ps = rset.periods;
  if (ps.busy) return;
  const f = ps.form || {};
  let body, title, text;
  // A new period takes the panel's time zone; a change keeps the period's own (app/nocharge.py).
  const tz = op === "add" && ps.offset ? ` Saved at the panel's time zone, UTC${ps.offset}.`
    : op === "change" && p && p.utc_offset_min != null ? ` It keeps its time zone, ${utcOffsetText(p.utc_offset_min)}.` : "";
  if (op === "add" || op === "change") {
    if (!PERIOD_RE.test(f.start || "") || !PERIOD_RE.test(f.end || "")) { ps.result = { kind: "bad", text: "Starts and Ends: a time as HH:MM." }; drawPeriods(); return; }
    if (f.start === f.end) { ps.result = { kind: "bad", text: "Starts and Ends can't be the same time." }; drawPeriods(); return; }
    title = op === "add" ? "Add this no-charging period?" : `Change period ${p.id}?`;
    const off = op === "add" ? !f.enable : p.enabled === false;      // a change keeps the period switched as it is
    text = `The robot ${periodWords(f.start, f.end)}` + (!off ? "." : op === "add" ? " once it is switched on (it is added switched off)."
      : " once it is switched on (it stays switched off).") + tz;
    body = op === "add" ? { op, start: f.start, end: f.end, enable: !!f.enable } : { op, id: p.id, start: f.start, end: f.end, expect: shownPeriod(p) };
  } else if (op === "switch") {
    const on = !p.enabled;
    title = `Switch period ${p.id} ${on ? "on" : "off"}?`;
    text = on ? `The robot ${periodWords(p.start, p.end)}.` : `The robot charges again from ${p.start} to ${p.end}; the period is kept, switched off.`;
    body = { op, id: p.id, enable: on, expect: shownPeriod(p) };
  } else {
    title = `Delete period ${p.id}?`;
    text = `The robot charges again from ${p.start || "?"} to ${p.end || "?"}. The Yarbo app has no undo for this.`;
    body = { op, id: p.id, expect: shownPeriod(p) };
  }
  if (ps.untested) text += " Untested on a robot: built from the Yarbo app's code.";
  const go = await confirmDialog({ title, text, action: op === "delete" ? "Delete" : op === "add" ? "Add" : op === "change" ? "Save" : "Switch",
                                   returnTo: `[data-key="period:${op}:${p ? p.id : "new"}"]` });
  if (!go) return;
  ps.busy = true;
  ps.result = null;
  drawPeriods();
  try {
    const r = await postJSON("/api/robot/charging", { ...body, confirm: true });
    ps.result = r.ok ? { kind: "ok", text: "Saved and read back." }
      : r.unverified ? { kind: "warn", text: `Sent, but not checked: ${r.error}. Refresh to read the robot again.` }
      : { kind: "bad", text: `${edCap(r.error)}.${r.rollback_ok === true ? " Put back as it was." : r.rollback_ok === false ? " Could not be put back: check it in the Yarbo app." : ""}` };
    if (Array.isArray(r.periods)) ps.list = r.periods;
    if (r.ok) ps.form = null;
  } catch (e) {
    // A refusal (4xx) is the server's before anything went. A lost answer or a server error may come after the send:
    // the period may have changed, so it is not called "not saved".
    ps.result = e.status >= 400 && e.status < 500 ? { kind: "bad", text: `${e.message}. Nothing was sent.` }
      : { kind: "warn", text: `${String(e.message || "no answer").replace(/\.$/, "")}: the period may have changed. Refresh to read the robot again.` };
  }
  ps.busy = false;
  if (rset.eds.charging) rset.eds.charging.refresh();       // the list above follows what the robot has now
  drawPeriods();
}

function periodForm(p) {
  const ps = rset.periods, f = ps.form, op = p ? "change" : "add";
  const time = (key, label) => h("label", { class: "fld" }, h("span", { class: "fld-label" }, label),
    h("input", { class: "field", type: "time", value: f[key] || "", "data-key": `period:${key}`,
                 oninput: (e) => { f[key] = e.target.value; } }));
  return h("div", { class: "row gap wrap", role: "group", "aria-label": p ? `Change period ${p.id}` : "New period" },
    time("start", "Starts"), time("end", "Ends"),
    p ? null : h("label", { class: "row gap" }, h("input", { type: "checkbox", checked: !!f.enable, "data-key": "period:enable",
      onchange: (e) => { f.enable = e.target.checked; } }), "Switched on"),
    btn(p ? "Save" : "Add", () => periodSend(op, p), "btn slim pri", { "data-key": `period:${op}:${p ? p.id : "new"}` }),
    btn("Cancel", () => { ps.form = null; ps.result = null; drawPeriods(); }, "btn slim", { "data-key": "period:cancel" }));
}

function drawPeriods() {
  const ps = rset.periods;
  if (!ps.box) ps.box = h("div", { class: "scard" });
  const why = robotOffline() ? "the robot is offline" : ps.blocked;
  const off = !!why || !ps.read || ps.busy;
  const list = ps.list || [], f = ps.form, r = ps.result;
  const row = (p) => {
    const editing = f && f.op === "change" && f.id === p.id;
    return srow(`${p.start || "?"}–${p.end || "?"}${p.next_day ? " next day" : ""}`, `Period ${p.id} · ${onOff(p.enabled)}`,
      editing ? periodForm(p) : h("span", { class: "row gap wrap" },
        disable(btn(p.enabled ? "Switch off" : "Switch on", () => periodSend("switch", p), "btn slim",
                    { "data-key": `period:switch:${p.id}` }), off || p.enabled == null || !p.start || !p.end),
        disable(btn("Change", () => { ps.form = { op: "change", id: p.id, start: p.start, end: p.end }; ps.result = null; drawPeriods(); },
                    "btn slim", { "data-key": `period:edit:${p.id}` }), off || p.enabled == null || !p.start || !p.end || p.utc_offset_min == null),
        disable(btn("Delete", () => periodSend("delete", p), "btn slim", { "data-key": `period:delete:${p.id}` }), off)));
  };
  // The result is said by the card's own live region, kept across redraws (fillAround; docs/dev/ui-design.md).
  if (!ps.live) ps.live = liveRegion({ class: "edresult" });
  fill(ps.live, !r ? null : r.kind === "ok" ? h("p", { class: "stateline" }, tag("saved", "ok"), ` ${r.text}`)
    : note(r.kind, h("b", null, r.kind === "bad" ? "Not saved." : "Not checked."), ` ${r.text}`));
  fillAround(ps.box, ps.live, [cardHead("Change periods", ps.untested ? tag("untested on a robot", "warn") : null),
    h("p", { class: "shelp" }, "One period at a time, as the Yarbo app saves them. The panel reads the list back " +
      "after each change and puts it back if the robot lists something else." +
      (ps.offset && !ps.zone ? ` New periods use the panel's time zone, UTC${ps.offset}; a change keeps the period's own.` : "")),
    ...list.map(row),
    f && f.op === "add" ? periodForm(null)
      : disable(btn("Add a period", () => { ps.form = { op: "add", start: "", end: "", enable: false }; ps.result = null; drawPeriods(); },
                    "btn slim", { "data-key": "period:new" }), off || !Array.isArray(ps.list) || !!ps.zone),
    ps.zone && !why ? h("p", { class: "shelp" }, `Adding: ${ps.zone}.`) : null,
    why ? h("p", { class: "shelp" }, `Not now: ${why}.`)
      : !ps.read && ps.error ? stateLine("error", `Could not read the periods: ${String(ps.error).replace(/\.$/, "")}. Refresh above to try again.`)
      : !ps.read ? stateLine("loading", "Loading…") : null,
    ps.busy ? stateLine("loading", "Saving and reading back…") : null], []);
  return ps.box;
}

/* ------------------------------------------------------------- the identity replay */
// ADR 0025: the first proof for the robot's global settings, which have no harmless copy to try a change on. One
// press saves the settings back exactly as read and reads them back; the card says whether the read-back matched.
// Untested on a robot until its first send is recorded (control.UNPROVED); the danger confirm says so.
async function replaySend() {
  const rp = rset.replay;
  if (rp.busy) return;
  const go = await confirmDialog({
    title: "Save the settings back unchanged?",
    text: "The panel reads the robot's global settings, saves them back exactly as read, and reads them back to " +
      "compare. Nothing should change; if the read-back differs, the panel puts the settings back as read." +
      (rp.untested ? " Untested on a robot: this is the first proof of the panel's save of these settings." : ""),
    action: "Replay", danger: true, returnTo: '[data-key="replay:go"]' });
  if (!go) return;
  rp.busy = true;
  rp.result = null;
  drawReplay();
  try {
    const r = await postJSON("/api/snow-preferences/replay", { confirm: true });
    rp.result = r.ok ? { kind: "ok", text: `Replayed ${clock(r.at || Date.now() / 1000)}: the read-back matched and ` +
        "the robot confirmed the save." }
      : r.matched === true ? { kind: "warn", text: `${edCap(r.error)}.` }        // the robot did not confirm it
      : r.matched === null || r.matched === undefined ? { kind: "warn", text: `Sent, but not checked: ${r.error}.` }
      : { kind: "bad", text: `The read-back differed: ${r.error}. ${r.rollback_ok ? "The panel put the settings " +
          "back as read." : "Check them in the Yarbo app."}` };
  } catch (e) {
    rp.result = { kind: "bad", text: `${e.message}. ${e.status >= 400 && e.status < 500 ? "Nothing was sent." : ""}` };
  }
  rp.busy = false;
  drawReplay();
}

function drawReplay() {
  const rp = rset.replay;
  if (!rp.box) rp.box = h("div", { class: "scard" });
  // Off until the snow preferences' read has said it may go; while a replay is on its way the button is
  // aria-disabled, not disabled, so focus stays on it (replaySend's busy guard keeps a second press out).
  const why = robotOffline() ? "the robot is offline" : rp.blocked;
  const off = !!why || !rp.read;
  const r = rp.result;
  fill(rp.box, cardHead("Proof save"),
    srow("Save unchanged", untestedHelp({ untested: rp.untested, help: "Saves the robot's global settings back " +
        "exactly as read, then reads them back: the first proof that the robot takes the panel's save. Nothing " +
        "changes." }),
      disable(btn(rp.busy ? "Replaying…" : "Replay", () => replaySend(), "btn slim",
                  { "data-key": "replay:go", "aria-disabled": rp.busy && !off ? "true" : null }), off)),
    why ? h("p", { class: "shelp" }, `Not now: ${why}.`) : null,
    !r ? null : r.kind === "ok" ? h("p", { class: "stateline" }, tag("matched", "ok"), ` ${r.text}`)
      : note(r.kind, h("b", null, r.kind === "bad" ? "Not proved." : "Not proved yet."), ` ${r.text}`));
  return rp.box;
}

/* ------------------------------------------------------------- Find my Yarbo */
// A one-shot command, not a setting: its own small card, no Save (ADR 0024). The robot doesn't answer and reports no
// playing state, so both Play and Stop are always offered and the card says only what was sent.
async function findSend(play) {
  const f = rset.find;
  if (f.busy) return;
  f.busy = true;
  drawFind();
  try {
    const r = await postJSON("/api/robot/find", { play });
    f.sent = { play, at: r.at };
  } catch (e) {
    toast(`Could not ${play ? "play" : "stop"} the sound: ${e.message}`);
  }
  f.busy = false;
  drawFind();
}

// Off until the Security read has said the sound may play (loading and a failed read say so on screen). While a send
// is on its way the buttons are aria-disabled, not disabled, so keyboard focus stays on the one pressed; findSend's
// busy guard keeps a second press from sending. The server checks again either way.
function drawFind() {
  const f = rset.find;
  if (!f.box) f.box = h("div", { class: "scard" });
  const known = f.read === "ok", why = robotOffline() ? "the robot is offline" : known ? f.blocked : null;
  const off = !!why || !known;
  const retry = () => { if (rset.eds && rset.eds.security) rset.eds.security.refresh(); };
  const button = (label, play) => disable(btn(label, () => findSend(play), "btn slim",
    { "data-key": `find:${play ? "play" : "stop"}`, "aria-disabled": f.busy && !off ? "true" : null }), off);
  fill(f.box, cardHead("Find my Yarbo"),
    srow("Locating sound", untestedHelp({ untested: f.untested,
      help: "Plays the robot's locating sound, as the Yarbo app's Find my Yarbo does; it moves nothing." }),
      h("span", { class: "row gap wrap" }, button("Play sound", true), button("Stop sound", false))),
    f.sent ? h("p", { class: "shelp" }, `${f.sent.play ? "Play" : "Stop"} sent ${clock(f.sent.at)}. The robot does ` +
      "not say whether it played.") : null,
    why ? h("p", { class: "shelp" }, `Not now: ${why}.`)
      : f.read === "error" ? stateLine("error", `Could not load whether it may play: ${f.error}.`, retry)
      : !known ? stateLine("loading", "Loading…") : null);
  return f.box;
}
// A section's editor, made once and kept, so its edits wait while another section is open.
const rsEditor = (id) => rset.eds[id] || (rset.eds[id] = settingsEditor(RS_SPECS[id]()));

/* ------------------------------------------------------------- the page */
function renderRobotSettings(section) {
  const panel = $("#p-robotsettings");
  if (section && RSECTIONS.some(([id]) => id === section)) rset.section = section;
  if (!$(".settings", panel)) {
    fill(panel, h("div", { class: "settings" },
      fold({ summary: ["Sections", h("span", { class: "sfoldcur" })], open: true, cls: "sfold" },
        h("nav", { class: "snav", "aria-label": "Robot settings sections" })),
      h("section", { class: "ssec", "aria-label": "Robot settings" })));
  }
  // On a phone the list is a fold, as in Settings: open on #robot/settings, shut once a section is chosen.
  $(".sfold", panel).open = !section || !phoneNav();
  drawRobotSettingsNav();
  drawRobotSettingsSection();
}

// One dot and one line per section: what waits for Save, or what the section holds.
function rsStatus(id) {
  const ed = rset.eds[id];
  // Security holds two editors: the protections and the geo-fence alert.
  const n = (ed ? ed.count() : 0) + (id === "security" && rset.eds.fence ? rset.eds.fence.count() : 0);
  if (n) return [AMBER, `${n} change${n > 1 ? "s" : ""} not saved`];
  if (headAway(id, headNow())) return [MUTED, HEAD_SECTIONS[id][3]];
  if (!ed || !ed.d) return [MUTED, ""];
  const val = (k) => (ed.d.rows.find((r) => r.key === k) || {}).value;
  if (id === "security") {
    const s = onOff(ed.d.sentry);
    return [s === "on" ? AMBER : s === "off" ? GREEN : MUTED, `Sentry ${s}`];
  }
  if (id === "charging") {
    // A count only from a read the robot answered: none from an unanswered one is unknown, never "0".
    const n = ed.d.rows.length;
    if (!ed.d.answered && !n) return [MUTED, "unknown"];
    return [MUTED, `${n} no-charging period${n === 1 ? "" : "s"}`];
  }
  if (id === "sound") {
    // Green only when both are known: an unknown on/off or volume is not a sound that is set.
    const on = val("enable_sound"), vol = val("volume"), known = typeof on === "boolean" && typeof vol === "number";
    return [known ? GREEN : MUTED, `${onOff(on)} · ${typeof vol === "number" ? `${vol}%` : "—"}`];
  }
  const editable = ed.d.rows.filter((r) => !r.why).length;
  return [GREEN, HEAD_SECTIONS[id] ? `${editable} of ${ed.d.rows.length} to change` : `${editable} limits`];
}

function drawRobotSettingsNav() {
  const panel = $("#p-robotsettings");
  if (!panel || !$(".snav", panel)) return;
  $(".sfoldcur", panel).textContent = `· ${RSECTIONS.find(([x]) => x === rset.section)[1]}`;
  fill($(".snav", panel), RSECTIONS.map(([id, name]) => {
    const [color, caption] = rsStatus(id), on = id === rset.section;
    // data-key: the caption changes after the first read, so fill() finds a focused link by its key, not its text.
    return h("a", { class: `sitem${on ? " on" : ""}`, href: `#robot/settings/${id}`, "aria-current": on ? "page" : null,
                    "data-key": `rs:${id}`,
                    onclick: () => { if (phoneNav()) $(".sfold", panel).open = false; } },
      dot(color), h("span", { class: "stitle" }, name), h("span", { class: "scap" }, caption));
  }));
}

function drawRobotSettingsSection() {
  const sec = $("#p-robotsettings .ssec");
  const [id, name, blurb] = RSECTIONS.find(([x]) => x === rset.section);
  const head = h("div", { class: "shead" }, h("h2", null, name), h("p", { class: "muted" }, blurb));
  rset.head = headNow();
  rset.offline = robotOffline();
  if (headAway(id, rset.head)) {
    // As the app: a head's preferences only while it is on the robot. The editor is kept, with any changes waiting and
    // any save on its way, so a head reading that blinks (null, then the head again) loses nothing; it reads the robot
    // again when the section shows it.
    const ed = rset.eds[id], n = ed ? ed.count() : 0;
    const now = rset.head === null ? "not reported yet" : headName(rset.head);
    fill(sec, head, h("div", { class: "scard" }, cardHead(HEAD_SECTIONS[id][0]),
      stateLine("empty", `${HEAD_SECTIONS[id][1]} The head now: ${now}.`),
      n || (ed && ed.busy) ? h("p", { class: "shelp" },
        n ? `${n} change${n > 1 ? "s wait" : " waits"} for it to come back.`
        : "A save is on its way; it shows here when the head is back.") : null));
    return;
  }
  const ed = rsEditor(id), fence = id === "security" ? rsEditor("fence") : null;
  fill(sec, head, ed.box, fence ? fence.box : null, id === "security" ? drawFind() : null,
       id === "snow" ? drawReplay() : null, id === "charging" ? drawPeriods() : null);
  if (!ed.busy) ed.open();                       // read the robot each time the section opens; edits stay
  if (fence && !fence.busy) fence.open();
}

// The status stream: a head swap redraws the open section (the snow section shows or hides its card), and the robot
// going offline or coming back redraws it too (read-only with its last values; read again once back).
function robotSettingsStatus(s) {
  if (state.view !== "robotsettings") return;
  const head = (s.robot && s.robot.head_type) ?? null, off = robotOffline(s);
  if (head !== rset.head || off !== rset.offline) {
    drawRobotSettingsSection();
    drawRobotSettingsNav();
  }
}

// Changes waiting for Save: the page does not reload itself under them (app.js reloadIfOutdated).
const robotSettingsBusy = () => Object.values(rset.eds).some((ed) => ed.count() || ed.busy);

// "Read from the robot … ago" keeps up while the section is open.
setInterval(() => {
  if (state.view !== "robotsettings" || document.hidden) return;
  const ed = rset.eds[rset.section];
  if (ed) ed.tick();
  if (rset.section === "security" && rset.eds.fence) rset.eds.fence.tick();
}, 30000);
