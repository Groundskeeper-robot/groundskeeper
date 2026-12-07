// Robot → Settings → Snow preferences when the head reading blinks (web/robotsettings.js drawRobotSettingsSection
// and rsStatus): the snow editor, with its waiting changes or a save on its way, is kept while the section shows its
// empty state, and is the same editor when the snow blower is back. Run by tests/test_robot_settings_tab.py.
"use strict";
const fs = require("fs");
const path = require("path");
const vm = require("vm");

const src = fs.readFileSync(path.join(__dirname, "..", "web", "robotsettings.js"), "utf8");
const body = src.slice(src.indexOf("const RSECTIONS"), src.indexOf("// \"Read from the robot"));
const flat = (kids) => kids.flat(Infinity).filter((k) => k !== null && k !== undefined && k !== false && k !== "");
const sec = { kids: [] };
const made = [];
const box = {
  state: { status: { robot: { head_type: 1 }, transport: { robot: { connected: true, last_message_age_s: 1 } } },
           view: "robotsettings" },
  $: (sel) => (sel === "#p-robotsettings .ssec" ? sec : null),
  h: (tag, attrs, ...kids) => ({ tag, attrs: attrs || {}, kids: flat(kids) }),
  fill: (el, ...kids) => { el.kids = flat(kids); },
  cardHead: (t) => ({ tag: "head", attrs: {}, kids: [t] }),
  stateLine: (kind, text) => ({ tag: "state", attrs: { kind }, kids: [text] }),
  headName: (t) => (t === 0 ? "the lawn mower" : `head ${t}`),
  getJSON: () => new Promise(() => {}), putJSON: () => new Promise(() => {}),
  MUTED: "m", AMBER: "a", GREEN: "g",
  settingsEditor: (spec) => {
    const ed = { key: spec.key, box: { tag: "editor", attrs: {}, kids: [] }, busy: null, edits: {}, d: null, opened: 0,
                 open() { this.opened++; }, count() { return Object.keys(this.edits).length; } };
    made.push(ed);
    return ed;
  },
  drawRobotSettingsNav: () => {},
};
vm.createContext(box);
vm.runInContext(`${body}\nthis.rset = rset; this.draw = drawRobotSettingsSection; this.rsStatus = rsStatus;`, box);
const text = (n) => (typeof n === "string" ? n : ((n && n.kids) || []).map(text).join(""));
const head = (t) => { box.state.status.robot.head_type = t; box.draw(); };

const out = {};
box.rset.section = "snow";
head(1);
const ed = box.rset.eds.snow;
ed.edits = { close_roller_battery: 14 };                       // a change waiting for Save
head(null);                                                    // the head reading blinks
out.blink = { kept: box.rset.eds.snow === ed, text: text(sec), status: box.rsStatus("snow") };
head(1);
out.back = { same: box.rset.eds.snow === ed, made: made.length, edits: ed.edits, shown: sec.kids.includes(ed.box) };
ed.edits = {};
ed.busy = "saving";                                            // a save on its way
head(0);
out.saving = { kept: box.rset.eds.snow === ed, text: text(sec) };
process.stdout.write(JSON.stringify(out));
