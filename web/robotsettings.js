/* Robot → Settings (#robot/settings/<section>): the robot's own settings, one section at a time, chosen from the list
   on the left as in Settings. Each section is one or more settingsEditor cards (app.js): changes wait in the card
   until Save, which asks first; the server saves, reads back and puts the old values back on a mismatch. Edits stay
   in their card while another section is open, and the list says how many wait.
   Loaded after settings.js and uses its helpers (switchCtl, phoneNav) and app.js's (h, fill, fold, dot, getJSON,
   putJSON, stateLine, settingsEditor, headName). Nothing here sends anything but the two saves, both captured or
   statically read and gated on the server: the snow blower's Work Preferences (app/snowprefs.py, ADR 0022) and the
   dead-reckoning limits (app/lowcfd.py). */
"use strict";

const RSECTIONS = [
  ["snow", "Snow preferences", "The snow blower's Work Preferences, as the Yarbo app has them"],
  ["rtk", "Driving without RTK", "How far the robot may drive when it loses its RTK fix, before it stops"],
];
const rset = { section: "snow", eds: {}, head: undefined, offline: false };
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

const RS_SPECS = { snow: snowSpec, rtk: cfdSpec };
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
  fill(sec, head, ed.box);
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
