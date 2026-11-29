// Map Studio's settings per head (headSettings in web/studio.js): a tab for each head a feature can be used with,
// Mow / Blow / Snow, and none when there is one. Run by tests/test_area_settings_js.py. Synthetic rows only.
"use strict";
const fs = require("fs");
const vm = require("vm");

const src = fs.readFileSync(require("path").join(__dirname, "..", "web", "studio.js"), "utf8");
const at = src.indexOf("const HEAD_TABS"), end = src.indexOf("\nfunction mowSettings(", at);
if (at < 0 || end < 0) throw new Error("headSettings not found in web/studio.js");
const box = {
  h: (tag, attrs, ...kids) => ({ tag, attrs: attrs || {}, kids: kids.flat(Infinity).filter((k) => k) }),
  mowSettings: () => ({ tag: "mow", attrs: {}, kids: [] }),
  renderStudioPanel() {}, studio: { headTab: null }, state: { status: { robot: { head_type: 1 } } },
};
vm.createContext(box);
vm.runInContext(`${src.slice(at, end)}\nthis.headSettings = headSettings;`, box);
const find = (n, test) => (n && test(n) ? [n] : []).concat(...((n && n.kids) || []).map((k) => find(k, test)));
function view(row) {
  const out = [].concat(box.headSettings(row));
  const tabs = out.flatMap((n) => find(n, (x) => x.attrs && x.attrs.role === "tab"));
  const body = out[out.length - 1];
  return { tabs: tabs.map((t) => t.kids.join("")), open: body.tag === "mow" ? "mow" : body.attrs["data-key"],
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
process.stdout.write(JSON.stringify(out));
