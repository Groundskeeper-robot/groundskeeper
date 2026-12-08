// A sandbox for the robot settings editor (settingsEditor in web/app.js) and the specs of Robot → Settings
// (web/robotsettings.js): both are cut out of the real files and run on a plain tree of tags, attributes and
// children, with the server and the dialog replaced. Used by cfd_card_flow.cjs and snow_prefs_card_flow.cjs.
"use strict";
const fs = require("fs");
const path = require("path");
const vm = require("vm");

const WEB = path.join(__dirname, "..", "web");
function cut(file, from, to) {
  const src = fs.readFileSync(path.join(WEB, file), "utf8");
  const a = src.indexOf(from), b = src.indexOf(to, a);
  if (a < 0 || b < 0) throw new Error(`${from} not found in web/${file}`);
  return src.slice(a, b);
}

function sandbox() {
  const flat = (kids) => kids.flat(Infinity).filter((k) => k !== null && k !== undefined && k !== false && k !== "");
  const box = {
    calls: [], toasts: [], asked: [], answer: null, yes: true, offline: false,
    state: { status: null },
    document: { activeElement: null },                       // no focus in the card: draw leaves focus alone
    h: (tag, attrs, ...kids) => ({ tag, attrs: attrs || {}, kids: flat(kids), hidden: !!(attrs && attrs.hidden) }),
    liveRegion: (attrs = {}) => ({ tag: "live", attrs: { ...attrs, role: "status" }, kids: [] }),
    append: (el, kids) => { el.kids.push(...flat(kids)); },
    fill: (el, ...kids) => { el.kids = flat(kids); },
    // kept: the node each fillAround left in place (the live region), in order
    kept: [],
    fillAround: (el, keep, before, after) => { box.kept.push(keep); el.kids = flat([before, keep, after]); },
    btn: (label, onclick, cls, extra = {}) => ({ tag: "button", attrs: { class: cls, onclick, ...extra }, kids: [label],
                                                 textContent: label, disabled: false, hidden: false }),
    cardHead: (t, ...aside) => ({ tag: "head", attrs: {}, kids: flat([t, aside]) }),
    stateLine: (kind, text, retry, cls) => ({ tag: "state", attrs: { kind, retry, cls }, kids: [text] }),
    note: (kind, ...body) => ({ tag: "note", attrs: { kind }, kids: flat(body) }),
    tag: (text, kind) => ({ tag: "tag", attrs: { kind }, kids: [text] }),
    tip: (text) => ({ tag: "tip", attrs: { text }, kids: [] }),
    mono: (text) => ({ tag: "mono", attrs: {}, kids: [text] }),
    num: (v, d = 0) => (v === null || v === undefined ? "—" : Number(v).toFixed(d)),
    clock: () => "10:42", dur: (s) => `${Math.round(s)} s`,
    toast: (t) => box.toasts.push(t),
    switchCtl: (name, on, onchange, key) => ({ tag: "switch", attrs: { "data-key": key, on, onchange }, kids: [] }),
    stepper: (value, o) => ({ tag: "stepper", attrs: { "data-key": o.key, value, ...o }, kids: [] }),
    unitField: (attrs, unit) => ({ tag: "unitfield", attrs: { ...attrs, unit }, kids: [] }),
    slider: (attrs, show) => ({ tag: "slider", attrs: { ...attrs, shown: show(Number(attrs.value)) }, kids: [] }),
    // box.during: what happens while the dialog is open (a re-read, the robot going offline), before it answers
    confirmDialog: async (o) => { box.asked.push(o); if (box.during) await box.during(); return box.yes; },
    getJSON: (url) => { box.calls.push(["GET", url]); return box.answer("GET"); },
    putJSON: (url, body) => { box.calls.push(["PUT", url, body]); return box.answer("PUT", body); },
    drawRobotSettingsNav: () => {},
    // Robot → Settings → Security's Find my Yarbo card is drawn by the page, not the editor: its state and helpers
    // ... and the Snow preferences' Proof save card (drawn only once its box exists)
    rset: { find: { box: null, blocked: null, sent: null, busy: false },
      replay: { box: null, busy: false, result: null, blocked: null, untested: true, read: false },
      periods: { box: null, list: null, blocked: null, offset: null, zone: null, untested: true, read: false, busy: false, error: null,
                 form: null, result: null } },
    srow: (name, help, ...ctl) => ({ tag: "srow", attrs: {}, kids: flat([name, help, ctl]) }),
    disable: (el, off) => { el.disabled = Boolean(off); return el; },
    utcOffsetText: (m) => (m == null ? "UTC?" : `UTC${m < 0 ? "-" : "+"}${Math.floor(Math.abs(m) / 60)}:00`),
    postJSON: (url, body) => { box.calls.push(["POST", url, body]); return box.answer("POST", body); },
  };
  vm.createContext(box);
  vm.runInContext(cut("app.js", "const EDITOR_STALE_S", "/* ------------------------------------------------------------------ map */")
    + cut("robotsettings.js", "const SNOW_BLOWER", "/* ------------------------------------------------------------- the page */")
    + "\nthis.settingsEditor = settingsEditor; this.snowSpec = snowSpec; this.cfdSpec = cfdSpec;"
    + " this.securitySpec = securitySpec; this.soundSpec = soundSpec; this.drawFind = drawFind;"
    + " this.fenceSpec = fenceSpec; this.chargingSpec = chargingSpec;"
    + " this.drawPeriods = drawPeriods;", box);
  // The specs ask robotOffline() by name: point it at the sandbox's switch.
  vm.runInContext("robotOffline = () => this.offline;", box);
  return box;
}

const find = (n, test) => (n && typeof n === "object" && test(n) ? [n] : [])
  .concat(...((n && n.kids) || []).map((k) => find(k, test)));
const text = (n) => (typeof n === "string" ? n : ((n && n.kids) || []).map(text).join(""));
const tick = () => new Promise((r) => setTimeout(r, 0));

module.exports = { sandbox, find, text, tick };
