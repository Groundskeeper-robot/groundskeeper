// Is Live's status card shown (statusCardShown in web/app.js)? Run by tests/test_status_card_js.py. Synthetic states.
// Also the emergency stop's words (stopOn, stopText, #236), with colours and tooltips stubbed to plain values.
"use strict";
const fs = require("fs");
const vm = require("vm");

const src = fs.readFileSync(require("path").join(__dirname, "..", "web", "app.js"), "utf8");
const at = src.indexOf("function statusCardShown("), end = src.indexOf("\n}\n", at) + 3;
if (at < 0 || end < 3) throw new Error("statusCardShown not found in web/app.js");
const so = src.indexOf("const stopOn = "), stEnd = src.indexOf("\n}\n", src.indexOf("function stopText(", so)) + 3;
if (so < 0 || stEnd < 3) throw new Error("stopOn / stopText not found in web/app.js");
const box = { CORAL: "coral", MUTED: "muted", colored: (c, t) => `${c}:${t}`,
              titled: (el, title) => `${el} [${title}]` };
vm.createContext(box);
// Map drift (ADR 0027) and the Smart Cover's fence (#322) keep the card too.
const dr = src.indexOf("const driftOn = "), drEnd = src.indexOf("\n", src.indexOf("const fenceOut = ")) + 1;
if (dr < 0 || drEnd < 1) throw new Error("driftOn / fenceOut not found in web/app.js");
vm.runInContext(`${src.slice(dr, drEnd)}\n${src.slice(so, stEnd)}\n${src.slice(at, end)}\nthis.statusCardShown = statusCardShown;
this.stopText = stopText;`, box);
const docked = (robot, extra) => ({ state: "docked", activity: "docked", run: null, robot, ...extra });
const stop = (state, label, fix = null) => ({ stop_button: { state, label, fix } });
const out = {
  docked: docked({}),
  charging: docked({ charging_status: 1, charging_label: null }),
  failed: docked({ charging_status: 3, charging_label: "Charging failed" }),
  noChargePeriod: docked({ charging_status: 4, charging_label: "No-charging period" }),
  hot: docked({ charging_status: 5, charging_label: "Charging delayed" }),
  idleNoChargePeriod: { state: "idle", activity: "idle", run: null,
                        robot: { charging_status: 4, charging_label: "No-charging period" } },
  ota: docked({}, { ota: { in_progress: true, progress: 42 } }),
  error: docked({ error_code: -3 }),
  run: docked({}, { run: { id: "r1", plan: {} } }),
  mowing: { state: "mowing", activity: "mowing", run: null, robot: {} },
  stopOff: docked(stop(0, "off")),
  stopPressed: docked(stop(1, "pressed", "pull the stop button on the robot back up")),
  stopLocked: docked(stop(3, "locked", "unlock it in the Yarbo app")),
  stopUnknown: docked(stop(null, "unknown")),
  stopOdd: docked(stop(2, "unknown")),
};
for (const k of Object.keys(out)) out[k] = box.statusCardShown(out[k]);
out.text = {
  off: box.stopText(stop(0, "off")),
  pressed: box.stopText(stop(1, "pressed", "pull the stop button on the robot back up")),
  locked: box.stopText(stop(3, "locked", "unlock it in the Yarbo app")),
  unknown: box.stopText(stop(null, "unknown")),
  odd: box.stopText(stop(2, "unknown")),
  missing: box.stopText({}),
};
process.stdout.write(JSON.stringify(out));
