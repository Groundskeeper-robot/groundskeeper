// What Live and Health say for charging_status 4 (chargingText in web/app.js), with and without the end of the
// no-charging period (#246). Run by tests/test_no_charge_periods.py. Synthetic states; clock() is stubbed.
"use strict";
const fs = require("fs");
const vm = require("vm");

const src = fs.readFileSync(require("path").join(__dirname, "..", "web", "app.js"), "utf8");
const at = src.indexOf("const chargingText ="), end = src.indexOf(";\n", at) + 2;
if (at < 0 || end < 2) throw new Error("chargingText not found in web/app.js");
const box = { clock: (ts) => `t${ts}` };
vm.createContext(box);
vm.runInContext(`${src.slice(at, end)}\nthis.chargingText = chargingText;`, box);
const label = "No-charging period";
process.stdout.write(JSON.stringify({
  withEnd: box.chargingText({ charging_status: 4, charging_label: label, no_charge_until: 1000 }),
  noEnd: box.chargingText({ charging_status: 4, charging_label: label, no_charge_until: null }),
  hot: box.chargingText({ charging_status: 5, charging_label: "Charging delayed", no_charge_until: 1000 }),
}));
