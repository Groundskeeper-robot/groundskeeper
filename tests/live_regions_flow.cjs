// Live regions (#315): liveRegion and announce in web/app.js on a small DOM (tests/mini_dom.cjs), and
// statusAnnouncements in web/ops.js, which picks from two status updates what a screen reader is told. Run by
// tests/test_live_regions.py. Synthetic statuses only.
"use strict";
const vm = require("vm");
const { Node, makeDocument, cut } = require("./mini_dom.cjs");

const document = makeDocument();
const timers = [];
const box = { document, Node, SVG_NS: "", setTimeout: (fn) => timers.push(fn) };
vm.createContext(box);
vm.runInContext(cut("app.js", "function h(tag, attrs", "const num = ")
  + cut("app.js", "function liveRegion(", "// A popover's box")
  + cut("ops.js", "const GUARD_NAMES", "// The top bar's alerts from ops")
  + "\nthis.h = h; this.liveRegion = liveRegion; this.announce = announce; this.announcer = announcer;"
  + " this.statusAnnouncements = statusAnnouncements;", box);
const out = {};
const attrs = (el) => ({ tag: el.tagName, ...el.attributes });

out.polite = attrs(box.liveRegion({ class: "edresult" }));
out.urgent = attrs(box.liveRegion({}, { urgent: true }));
out.output = attrs(box.liveRegion({}, { tag: "output" }));

// announce: the page's region is made on first use and filled a moment later (a region is heard once it is in the
// page); after that, only text that is new goes in.
const regions = () => document.body.childNodes.map((k) => ({ ...k.attributes, text: k.textContent }));
box.announce("A run started.");
out.madeEmpty = regions();
timers.splice(0).forEach((fn) => fn());
out.madeFilled = regions();
const polite = box.announcer.polite;
polite.textContent = "";                              // what a reader would have taken
box.announce("A run started.");                        // the same again (a redraw): nothing goes in
out.repeat = polite.textContent;
box.announce("");                                      // nothing to say
box.announce(null);
out.nothing = polite.textContent;
box.announce("The run ended.");
out.next = { text: polite.textContent, same: box.announcer.polite === polite, timers: timers.length };
box.announce("Rain guard paused the robot.", { urgent: true });
timers.splice(0).forEach((fn) => fn());
out.both = regions();

// statusAnnouncements: what changed between two updates.
const st = (more = {}) => ({ state: "idle", robot: { error_code: null }, run: null,
                             ops: { guards: [], pending: null }, ...more });
const say = (a, b) => box.statusAnnouncements(a, b).map((x) => `${x.urgent ? "!" : ""}${x.text}`);
out.first = say(null, st({ run: { id: 4 } }));                     // the first update: nothing was "changed"
out.same = say(st(), st());
out.started = say(st(), st({ run: { id: 4 } }));
out.stillOn = say(st({ run: { id: 4 } }), st({ run: { id: 4 } }));
out.nextRun = say(st({ run: { id: 4 } }), st({ run: { id: 5 } }));
out.ended = say(st({ run: { id: 4 } }), st());
const rain = (acted, why = "rain 2.0 mm/h") => ({ key: "rain", active: true, acted, why });
out.guardPaused = say(st({ ops: { guards: [rain(null)] } }), st({ ops: { guards: [rain("pause")] } }));
out.guardStill = say(st({ ops: { guards: [rain("pause")] } }), st({ ops: { guards: [rain("pause", "rain 3.0 mm/h")] } }));
out.guardDocked = say(st({ ops: { guards: [rain("pause")] } }), st({ ops: { guards: [rain("dock")] } }));
out.guardSeeing = say(st(), st({ ops: { guards: [{ key: "person", active: true, acted: null, why: "a person" }] } }));
out.error = say(st(), st({ state: "error", robot: { error_code: 31 } }));
out.errorStill = say(st({ state: "error", robot: { error_code: 31 } }), st({ state: "error", robot: { error_code: 31 } }));
out.waiting = say(st(), st({ ops: { guards: [], pending: { plan: "Front lawn" } } }));

process.stdout.write(JSON.stringify(out));
