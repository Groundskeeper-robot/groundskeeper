// What Live and Health say for charging_status 4 (chargingText in web/app.js), with and without the end of the
// no-charging period (#246), and Health's line for each period (noChargeLine). Run by
// tests/test_no_charge_periods.py. Synthetic states; clock() is stubbed.
"use strict";
const fs = require("fs");
const vm = require("vm");

const src = fs.readFileSync(require("path").join(__dirname, "..", "web", "app.js"), "utf8");
const grab = (name) => {
  const at = src.indexOf(`const ${name} =`), end = src.indexOf(";\n", at) + 2;
  if (at < 0 || end < 2) throw new Error(`${name} not found in web/app.js`);
  return src.slice(at, end);
};
const box = { clock: (ts) => `t${ts}` };
vm.createContext(box);
vm.runInContext([grab("chargingText"), grab("utcOffsetText"), grab("noChargeLine"),
  "this.chargingText = chargingText; this.noChargeLine = noChargeLine;"].join("\n"), box);
const label = "No-charging period";
const p = { start: "23:00", end: "06:00", next_day: true, enabled: true, utc_offset_min: -300 };
process.stdout.write(JSON.stringify({
  withEnd: box.chargingText({ charging_status: 4, charging_label: label, no_charge_until: 1000 }),
  noEnd: box.chargingText({ charging_status: 4, charging_label: label, no_charge_until: null }),
  hot: box.chargingText({ charging_status: 5, charging_label: "Charging delayed", no_charge_until: 1000 }),
  sameOffset: box.noChargeLine(p, -300),
  otherOffset: box.noChargeLine(p, 60),
  halfHour: box.noChargeLine({ ...p, next_day: false, utc_offset_min: 330 }, 0),
  noOffset: box.noChargeLine({ ...p, utc_offset_min: null }, 0),
  offUnknown: [box.noChargeLine({ ...p, enabled: false }, -300), box.noChargeLine({ ...p, enabled: null }, -300)],
}));
