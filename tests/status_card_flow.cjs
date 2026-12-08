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
  // ADR 0028: Follow Me (or a waypoint drive) the robot reports while it stands still keeps the card; plain idle not
  followStill: { state: "idle", activity: "idle", run: null, robot: {}, app_drive: "follow" },
  waypointStill: { state: "idle", activity: "idle", run: null, robot: {}, app_drive: "waypoint" },
  idle: { state: "idle", activity: "idle", run: null, robot: {}, app_drive: null },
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
// Health's map-drift line (ADR 0027) follows the report both ways between Health's full redraws (updateDriftRow)
{
  const dr0 = src.indexOf("// Health's map-drift line follows"), dr1 = src.indexOf("function updateRestartRow(");
  if (dr0 < 0 || dr1 < 0) throw new Error("updateDriftRow not found in web/app.js");
  const row = { drawn: [] };
  const hb = { state: { view: "health", driftKey: undefined }, document: { getElementById: (id) => (id === "drift-row" ? row : null) },
               fill: (el, kid) => el.drawn.push(kid), kv: (k, v) => `${k}: ${v}`,
               driftText: (r) => (r.map_drift.drift === true ? "drift reported" : r.map_drift.drift === false ? "none reported" : "not known") };
  vm.createContext(hb);
  vm.runInContext(`${src.slice(dr0, dr1)}\nthis.updateDriftRow = updateDriftRow;`, hb);
  const at = (drift) => ({ robot: { map_drift: { drift } } });
  for (const d of [false, false, true, true, false, null]) hb.updateDriftRow(at(d));
  hb.state.view = "live";
  hb.updateDriftRow(at(true));                         // not on Health: nothing drawn
  out.driftRow = row.drawn;
  // Leave Health with drift shown, drift clears meanwhile, Health is drawn again (driftRow), then drift comes back
  hb.h = (tag, attrs, kid) => kid;
  vm.runInContext("this.driftRow = driftRow;", hb);
  row.drawn = [];
  hb.state.view = "health";
  hb.updateDriftRow(at(true));
  hb.state.view = "live";
  hb.updateDriftRow(at(false));
  hb.state.view = "health";
  out.reopened = hb.driftRow(at(false).robot);         // renderHealth's draw records what it drew
  hb.updateDriftRow(at(true));
  out.afterReopen = row.drawn;
}
process.stdout.write(JSON.stringify(out));
