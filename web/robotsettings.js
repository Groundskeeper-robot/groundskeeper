/* Robot → Settings (#robot/settings/<section>): the robot's own settings, one section at a time, chosen from the list
   on the left as in Settings. Each section is one or more settingsEditor cards (app.js): changes wait in the card
   until Save, which asks first; the server saves, reads back and puts the old values back on a mismatch. Edits stay
   in their card while another section is open, and the list says how many wait.
   Loaded after settings.js and uses its helpers (switchCtl, phoneNav, srow, disable) and app.js's (h, fill, fold,
   dot, getJSON, putJSON, postJSON, stateLine, settingsEditor, headName). Nothing here sends anything but three saves
   and Find my Yarbo, each captured or statically read and gated on the server: the snow blower's Work Preferences
   (app/snowprefs.py, ADR 0022), the dead-reckoning limits (app/lowcfd.py), the robot's sound and its locating sound
   (app/devicesettings.py, control.DEVICE, ADR 0024). Security only shows what the robot reports. */
"use strict";

const RSECTIONS = [
  ["snow", "Snow preferences", "The snow blower's Work Preferences, as the Yarbo app has them"],
  ["security", "Security", "Sentry Mode, the child lock and person detection, as the robot reports them"],
  ["sound", "Sound", "The robot's voice, alerts and volume"],
  ["rtk", "Driving without RTK", "How far the robot may drive when it loses its RTK fix, before it stops"],
];
// find: Find my Yarbo's card (kept, so its buttons keep focus), why it can't go (from the Security read), the last
// send ({play, at}) and whether one is on its way.
const rset = { section: "snow", eds: {}, head: undefined, offline: false,
               find: { box: null, blocked: null, sent: null, busy: false } };
const SNOW_BLOWER = 1;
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

// Security (ADR 0024): Sentry Mode, the child lock and person detection, read only. Unknown is shown as unknown,
// never as off. The robot takes the child lock command only on a Yarbo Mini (protocol.md → Device settings).
const SHOWN = [["on", "on"], ["off", "off"], ["unknown", "unknown"]];
const onOff = (v) => (v === true || v === 1 ? "on" : v === false || v === 0 ? "off" : "unknown");
const shownRow = (key, label, help, value, more = {}) => ({ key, label, help, value, kind: "choice", options: SHOWN,
  why: null, ...more });

function securitySpec() {
  return {
    key: "security", title: "Protections", what: "the robot's protections",
    read: async () => {
      const d = await getJSON("/api/robot/security");
      rset.find.blocked = d.find_blocked || null;
      const lockWhy = d.mini === true ? null : d.mini === false
        ? "on this model the Yarbo app's child lock is a lock in the phone; the robot takes it only on a Yarbo Mini"
        : "the panel can't tell this robot's model, and the robot takes it only on a Yarbo Mini";
      return {
        rows: [
          shownRow("sentry", "Sentry Mode", "Keeps the robot locked, connected and monitored while using little power.",
                   onOff(d.sentry), { tip: "While it is on, the panel refuses runs and resumes itself. Stop, Pause and " +
                                           "Return to dock still work." }),
          shownRow("child_lock", "Child lock", "The robot's own lock, as it reports it.", onOff(d.child_lock),
                   { why: lockWhy }),
          shownRow("person_detect", "Person detection", "The robot's own person detection, as it reports it.",
                   onOff(d.person_detect)),
        ],
        blocked: "the panel only shows these; switch them in the Yarbo app",
        foot: d.sentry === true ? note("warn", h("b", null, "Sentry Mode is on."), " The panel refuses runs and " +
          "resumes until it is off: turn it off in the Yarbo app. Stop, Pause and Return to dock still work.") : null,
        unanswered: d.answered === false, age_s: d.age_s,
      };
    },
    write: () => Promise.reject(new Error("the panel only shows these")),       // never: the card is read-only
    offline: () => robotOffline(),
    onchange: () => { drawRobotSettingsNav(); drawFind(); },
  };
}

// Sound (ADR 0024): on/off and volume are saved together, the voice in a message of its own (app/devicesettings.py).
const soundRow = (f) => ({ key: f.key, label: f.label, help: f.help, value: f.value, why: f.why || null, kind: f.type,
  min: f.min, max: f.max, step: f.step, unit: f.unit, options: f.options });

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

const RS_SPECS = { snow: snowSpec, security: securitySpec, sound: soundSpec, rtk: cfdSpec };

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

function drawFind() {
  const f = rset.find;
  if (!f.box) f.box = h("div", { class: "scard" });
  const why = robotOffline() ? "the robot is offline" : f.blocked;
  const off = !!why || f.busy;
  fill(f.box, cardHead("Find my Yarbo"),
    srow("Locating sound", "Plays the robot's locating sound, as the Yarbo app's Find my Yarbo does; it moves nothing.",
      h("span", { class: "row gap wrap" },
        disable(btn("Play sound", () => findSend(true), "btn slim", { "data-key": "find:play" }), off),
        disable(btn("Stop sound", () => findSend(false), "btn slim", { "data-key": "find:stop" }), off))),
    f.sent ? h("p", { class: "shelp" }, `${f.sent.play ? "Play" : "Stop"} sent ${clock(f.sent.at)}. The robot does ` +
      "not say whether it played.") : null,
    why ? h("p", { class: "shelp" }, `Not now: ${why}.`) : null);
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
  const ed = rset.eds[id], n = ed ? ed.count() : 0;
  if (n) return [AMBER, `${n} change${n > 1 ? "s" : ""} not saved`];
  if (id === "snow" && headNow() !== SNOW_BLOWER) return [MUTED, "Snow blower not on the robot"];
  if (!ed || !ed.d) return [MUTED, ""];
  const val = (k) => (ed.d.rows.find((r) => r.key === k) || {}).value;
  if (id === "security") {
    const s = val("sentry");
    return [s === "on" ? AMBER : s === "off" ? GREEN : MUTED, `Sentry ${s}`];
  }
  if (id === "sound") {
    // Green only when both are known: an unknown on/off or volume is not a sound that is set.
    const on = val("enable_sound"), vol = val("volume"), known = typeof on === "boolean" && typeof vol === "number";
    return [known ? GREEN : MUTED, `${onOff(on)} · ${typeof vol === "number" ? `${vol}%` : "—"}`];
  }
  const editable = ed.d.rows.filter((r) => !r.why).length;
  return [GREEN, id === "snow" ? `${editable} of ${ed.d.rows.length} to change` : `${editable} limits`];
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
  if (id === "snow" && rset.head !== SNOW_BLOWER) {
    // As the app: the snow blower's preferences only while it is on the robot. The editor is kept, with any changes
    // waiting and any save on its way, so a head reading that blinks (null, then the snow blower again) loses nothing;
    // it reads the robot again when the section shows it.
    const ed = rset.eds.snow, n = ed ? ed.count() : 0;
    const now = rset.head === null ? "not reported yet" : headName(rset.head);
    fill(sec, head, h("div", { class: "scard" }, cardHead("Snow blower preferences"),
      stateLine("empty", `Shows while the snow blower is the head on the robot. The head now: ${now}.`),
      n || (ed && ed.busy) ? h("p", { class: "shelp" },
        n ? `${n} change${n > 1 ? "s wait" : " waits"} for it to come back.`
        : "A save is on its way; it shows here when the snow blower is back.") : null));
    return;
  }
  const ed = rsEditor(id);
  fill(sec, head, ed.box, id === "security" ? drawFind() : null);
  if (!ed.busy) ed.open();                       // read the robot each time the section opens; edits stay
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
}, 30000);
