// Map Studio's settings per head (headSettings in web/studio.js): a tab for each head a feature can be used with,
// Mow / Blow / Snow, and none when there is one. The tabs are the toolkit's tabs() from web/app.js. Run by
// tests/test_area_settings_js.py. Synthetic rows only.
"use strict";
const fs = require("fs");
const vm = require("vm");

const src = fs.readFileSync(require("path").join(__dirname, "..", "web", "studio.js"), "utf8");
const at = src.indexOf("const HEAD_TABS"), end = src.indexOf("\nfunction mowSettings(", at);
if (at < 0 || end < 0) throw new Error("headSettings not found in web/studio.js");
const app = fs.readFileSync(require("path").join(__dirname, "..", "web", "app.js"), "utf8");
const tabsSrc = app.slice(app.indexOf("function tabs("), app.indexOf("\n// A tag: "));
let focused = null;                                   // the data-key tabs() moved focus to
const box = {
  // tabs() finds the tab to focus among the page's [data-key] elements after the redraw
  document: { querySelectorAll: () => ["headtab-1", "headtab-2", "headtab-3", "headtab-4"].map((k) => ({
    dataset: { key: k }, focus: () => { focused = k; } })) },
  h: (tag, attrs, ...kids) => ({ tag, attrs: attrs || {}, kids: kids.flat(Infinity).filter((k) => k) }),
  mowSettings: () => ({ tag: "mow", attrs: {}, kids: [] }),
  snowSettings: () => ({ tag: "snow", attrs: {}, kids: [] }),
  onRobot: () => true, getJSON: () => new Promise(() => {}),
  // the Smart Cover tab (#321) shows its loading state: its rows are tested in tests/test_smart_cover.py
  cardHead: () => ({ tag: "head", attrs: {}, kids: [] }), tag: () => "", btn: () => null,
  stateLine: (kind) => ({ tag: kind, attrs: {}, kids: [] }),   // the Smart Cover tab reads a feature the robot has
  renderStudioPanel() {}, studio: { headTab: null }, state: { status: { robot: { head_type: 1 } } },
};
vm.createContext(box);
vm.runInContext(`${tabsSrc}\n${src.slice(at, end)}\nthis.headSettings = headSettings;`, box);
const find = (n, test) => (n && test(n) ? [n] : []).concat(...((n && n.kids) || []).map((k) => find(k, test)));
function view(row) {
  const out = [].concat(box.headSettings(row));
  const tabs = out.flatMap((n) => find(n, (x) => x.attrs && x.attrs.role === "tab"));
  const last = out[out.length - 1], body = last && last.attrs.role === "tabpanel" ? last.kids[0] : last;
  const list = out.find((n) => n && n.attrs.role === "tablist");
  return { tabs: tabs.map((t) => t.kids.join("")), open: !body ? null : ["mow", "snow"].includes(body.tag) ? body.tag : body.attrs["data-key"],
           tabAttrs: tabs.map((t) => [t.attrs["aria-selected"], t.attrs.tabindex, t.attrs["aria-pressed"]]),
           panel: last && last.attrs.role === "tabpanel" ? last.attrs["aria-label"] : null,
           listLabel: list ? list.attrs["aria-label"] : null,
           cls: tabs.map((x) => x.attrs.class),
           // a key on the open tab
           key: (k) => { let prevented = false; focused = null;
                         const open = tabs.find((x) => x.attrs["aria-selected"] === "true");
                         open.attrs.onkeydown({ key: k, preventDefault: () => { prevented = true; },
                                                currentTarget: { dataset: { key: open.attrs["data-key"] } } });
                         return { focused, prevented }; },
           click: (name) => tabs.find((t) => t.kids.join("") === name).attrs.onclick() };
}
const out = {};
const area = (labels) => ({ kind: "areas", id: 1, labels });
for (const [k, v] of [["snow", [1]], ["mower", [3]], ["none", []], ["unread", null], ["cover", [4]]]) {
  const r = view(area(v)); out[k] = { tabs: r.tabs, open: r.open };
}
out.mowAndBlow = (({ tabs, open }) => ({ tabs, open }))(view(area([3, 2])));     // snow attached, not one of them
out.allThree = (({ tabs, open }) => ({ tabs, open }))(view(area([1, 2, 3])));    // snow attached: Snow opens
const pw = view({ kind: "pathways", id: 52 });
out.pathway = { tabs: pw.tabs, open: pw.open };
pw.click("Mow");                                                                // a tab picked stays picked
out.pathwayAfterMow = view({ kind: "pathways", id: 52 }).open;
box.studio.headTab = null; box.state.status.robot.head_type = 5;               // Mower Pro attached
out.pathwayMowerPro = view({ kind: "pathways", id: 52 }).open;
// a sidewalk: the snow blower's (head type 1) has its one tab's settings and no tab bar; a patrol line the Smart Cover's
out.walk = (({ tabs, open }) => ({ tabs, open }))(view({ kind: "sidewalks", id: 30, head_type: 1 }));
out.patrol = (({ tabs, open }) => ({ tabs, open }))(view({ kind: "sidewalks", id: 31, head_type: 4 }));
// the tabs: role tab, aria-selected, one in the Tab order; arrows move and open the next, wrapping round
box.studio.headTab = null; box.state.status.robot.head_type = 1;
const t = view({ kind: "pathways", id: 52 });
out.tabAttrs = t.tabAttrs;
out.panel = t.panel;
out.listLabel = t.listLabel;
out.cls = t.cls;
out.right = t.key("ArrowRight");
out.afterRight = view({ kind: "pathways", id: 52 }).open;
out.wrapRight = view({ kind: "pathways", id: 52 }).key("ArrowRight").focused;
out.afterWrap = view({ kind: "pathways", id: 52 }).open;
out.left = view({ kind: "pathways", id: 52 }).key("ArrowLeft").focused;
out.end = view({ kind: "pathways", id: 52 }).key("End").focused;
out.other = view({ kind: "pathways", id: 52 }).key("a");
process.stdout.write(JSON.stringify(out));
