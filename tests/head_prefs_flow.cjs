// Robot → Settings → Leaf blower, Trimmer and the snow section's identity replay (web/robotsettings.js; app/headprefs.py,
// ADR 0025): each head's card only with its head on, every row marked untested, every save asking with the danger
// style, and the replay's verdict in its card. Run by tests/test_head_prefs_js.py. All synthetic.
"use strict";
const fs = require("fs");
const path = require("path");
const vm = require("vm");

const src = fs.readFileSync(path.join(__dirname, "..", "web", "robotsettings.js"), "utf8");
const body = src.slice(src.indexOf("const RSECTIONS"), src.indexOf("// \"Read from the robot"));
const flat = (kids) => kids.flat(Infinity).filter((k) => k !== null && k !== undefined && k !== false && k !== "");
const sec = { kids: [] }, nav = { kids: [] }, cur = {}, panel = {};
const asked = [], posted = [];
let answer = null, confirmAnswer = true;
const box = {
  state: { status: { robot: { head_type: 2 }, transport: { robot: { connected: true, last_message_age_s: 1 } } },
           view: "robotsettings" },
  $: (sel) => ({ "#p-robotsettings .ssec": sec, "#p-robotsettings": panel, ".snav": nav, ".sfoldcur": cur }[sel] ?? null),
  dot: () => null, phoneNav: () => false,
  h: (tag, attrs, ...kids) => ({ tag, attrs: attrs || {}, kids: flat(kids) }),
  fill: (el, ...kids) => { el.kids = flat(kids); },
  cardHead: (t) => ({ tag: "head", attrs: {}, kids: [t] }),
  stateLine: (kind, text) => ({ tag: "state", attrs: { kind }, kids: [text] }),
  headName: (t) => `head ${t}`,
  getJSON: async (url) => ({ fields: [
    { key: "trimming_moving_speed", label: "Trimming moving speed", help: "How fast.", value: 0.0, why: null,
      type: "choice", unit: "m/s", unlisted: "not set", options: [[0.1, "0.1 m/s"]], untested: true }],
    blocked: null, url }),
  putJSON: () => new Promise(() => {}),
  postJSON: async (url, b) => { posted.push([url, b]); if (answer instanceof Error) throw answer; return answer; },
  confirmDialog: async (o) => { asked.push(o); return confirmAnswer; },
  clock: () => "12:00", edCap: (x) => `${x[0].toUpperCase()}${x.slice(1)}`,
  srow: (name, help, ctl) => ({ tag: "srow", attrs: {}, kids: [name, help, ctl] }),
  disable: (el, off) => { el.attrs.disabled = !!off; return el; },
  btn: (label, onclick, cls, extra) => ({ tag: "button", attrs: { ...(extra || {}) }, kids: [label], onclick }),
  tag: (t) => t, note: (k, ...b) => ({ tag: `note-${k}`, attrs: {}, kids: flat(b) }),
  MUTED: "m", AMBER: "a", GREEN: "g",
  settingsEditor: (spec) => ({ spec, box: { tag: "editor", attrs: {}, kids: [] }, busy: null, edits: {}, d: null,
                               open() {}, count() { return 0; } }),
  drawRobotSettingsNav: () => {},
};
vm.createContext(box);
vm.runInContext(`${body}\nthis.rset = rset; this.draw = drawRobotSettingsSection; this.rsStatus = rsStatus;` +
  "this.drawReplay = drawReplay; this.replaySend = replaySend; this.RS_SPECS = RS_SPECS;", box);
const text = (n) => (typeof n === "string" ? n : ((n && n.kids) || []).map(text).join(" "));
const shows = (section, t) => {
  box.rset.section = section;
  box.state.status.robot.head_type = t;
  box.draw();
  return { card: sec.kids.some((k) => k.tag === "editor"), text: text(sec), status: box.rsStatus(section) };
};

(async () => {
  const out = {};
  out.blower = { on: shows("blower", 2), off: shows("blower", 1) };
  out.trimmer = { pro: shows("trimmer", 5), cover: shows("trimmer", 4), mower: shows("trimmer", 3),
                  trimmerHead: shows("trimmer", 99), none: shows("trimmer", null) };
  // The rows as the page gets them: untested said in the help, "not set" kept for the choice the robot holds none of.
  const spec = box.RS_SPECS.trimmer();
  const d = await spec.read();
  out.row = d.rows[0];
  out.ask = spec.ask({ en_trimmer: false, trimmer_line_feed_frequency: 12 });
  out.blowerAsk = box.RS_SPECS.blower().ask({ enable_blower_bypass: true });
  // The snow section draws the replay card under the snow editor.
  const snow = shows("snow", 1);
  out.snowHasReplay = sec.kids.includes(box.rset.replay.box);
  const button = () => box.rset.replay.box.kids.find((k) => k.tag === "srow").kids[2];
  out.beforeRead = button().attrs.disabled;                                   // off until the snow read says it may go
  box.rset.replay.read = true;
  box.rset.replay.blocked = "the robot must be on its charger";
  box.drawReplay();
  out.blocked = { disabled: button().attrs.disabled, text: text(box.rset.replay.box) };
  box.rset.replay.blocked = null;
  box.drawReplay();
  out.open = button().attrs.disabled;
  answer = { ok: true, matched: true, at: 1 };
  await box.replaySend();
  out.matched = { text: text(box.rset.replay.box), asked: asked.at(-1), posted: posted.at(-1) };
  answer = { ok: false, matched: false, error: "the robot kept different values for recharge_battery",
             rollback_ok: true };
  await box.replaySend();
  out.differed = text(box.rset.replay.box);
  answer = { ok: false, matched: true, error: "the read-back matched, but the robot did not confirm the save (busy)" };
  await box.replaySend();
  out.unconfirmed = text(box.rset.replay.box);
  confirmAnswer = false;
  const n = posted.length;
  await box.replaySend();
  out.cancelled = posted.length === n;
  out.snow = snow.card;
  process.stdout.write(JSON.stringify(out));
})();
