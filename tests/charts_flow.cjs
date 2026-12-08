// The chart helpers (web/charts.js, ADR 0034) on a small DOM (tests/mini_dom.cjs), with a stand-in for the chart
// library that keeps the options each chart was given. Run by tests/test_charts_js.py. Synthetic values only.
"use strict";
const fs = require("fs");
const path = require("path");
const vm = require("vm");
const { Element, Text, makeDocument } = require("./mini_dom.cjs");

const doc = makeDocument();
doc.head = new Element("head");
doc.documentElement.append(doc.head);

// What a page element needs beyond mini_dom: a class to look up, `hidden`, a width once laid out, closest(".x").
Object.defineProperty(Element.prototype, "clientWidth", { get() { return this.isConnected ? 400 : 0; } });
Element.prototype.closest = function closest(sel) {
  for (let n = this; n && n.getAttribute; n = n.parentNode) {
    if ((n.getAttribute("class") || "").split(" ").includes(sel.slice(1))) return n;
  }
  return null;
};
Object.defineProperty(Element.prototype, "id", { get() { return this.getAttribute("id") || ""; } });
Object.defineProperty(Element.prototype, "style", { get() { return (this._style ||= {}); } });

const h = (tag, attrs, ...kids) => {
  const el = new Element(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v === null || v === undefined || v === false) continue;
    if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
    else if (k === "hidden") el.hidden = true;
    else el.setAttribute(k, v);
  }
  el.append(...kids.flat(Infinity).filter((k) => k !== null && k !== undefined && k !== false)
    .map((k) => (k instanceof Element || k instanceof Text ? k : String(k))));
  return el;
};
const fill = (el, ...kids) => {
  el.replaceChildren(...kids.flat(Infinity).filter((k) => k !== null && k !== undefined)
    .map((k) => (typeof k === "string" ? k : k)));
};

// The library's stand-in: it keeps what it was given and what was done to it.
const made = [];
class FakeChart {
  constructor(el, options) { Object.assign(this, { el, options, rendered: false, destroyed: false, updates: [] }); made.push(this); }
  render() { this.rendered = true; return Promise.resolve(); }
  destroy() { this.destroyed = true; }
  updateOptions(o) { this.updates.push(o); }
  resetSeries() { this.reset = true; }
}
// Layout: a chart waits for its element's first size. resize() is the browser laying the page out.
const watched = [];
class FakeResizeObserver {
  constructor(fn) { this.fn = fn; this.on = true; }
  observe(el) { watched.push({ el, ob: this }); }
  disconnect() { this.on = false; }
}
const resize = () => { for (const w of watched) if (w.ob.on) w.ob.fn(); };
const tick = () => new Promise((done) => setTimeout(done, 0));

// The browser's locale, pinned: charts.js writes times the way the default locale does (12 or 24 hours, month or day
// first), so the test must not take the machine's own.
const intlIn = (locale) => Object.assign(Object.create(Intl), {
  DateTimeFormat: function DateTimeFormat(l, o) { return new Intl.DateTimeFormat(l && l.length ? l : locale, o); },
});
const box = {
  document: doc, h, fill, Math, Number, String, Object, Array, Set, Promise, Error, Intl: intlIn("en-US"), Date,
  setTimeout, clearTimeout,
  ResizeObserver: FakeResizeObserver,
  tok: (name, fallback) => fallback || name,
  num: (v, d = 0) => (v === null || v === undefined ? "—" : Number(v).toFixed(d)),
  when: (s) => `at ${s}`, dur: (s) => `${Math.round(s / 60)} min`,
  kv: (k, ...v) => h("div", { class: "kv" }, h("span", { class: "muted" }, k), h("span", null, ...v)),
  btn: (label, onclick, cls, extra = {}) => h("button", { class: cls, onclick, ...extra }, label),
  stateLine: (kind, text, retry) => h("p", { class: `stateline ${kind}` }, text, retry ? h("button", { onclick: retry }, "Try again") : null),
  SERIES: ["s1", "s2", "s3", "s4"],
};
box.window = { matchMedia: () => ({ matches: false }), ApexCharts: undefined };
vm.createContext(box);
vm.runInContext(fs.readFileSync(path.join(__dirname, "..", "web", "charts.js"), "utf8") +
  "\nthis.api = { chart, trendStat, donut, ring, timeline, chartWord, chartPoints, charts };", box);
const api = box.api;
// The same file in a 24-hour, day-first locale.
const gb = vm.createContext({ ...box, Intl: intlIn("en-GB") });
vm.runInContext(fs.readFileSync(path.join(__dirname, "..", "web", "charts.js"), "utf8") +
  "\nthis.formats = [CHART_CLOCK, CHART_DAY];", gb);
const text = (n) => (n ? n.textContent : null);
const view = h("div", { class: "view", id: "p-health" });
doc.body.append(view);
const show = (...nodes) => { view.replaceChildren(...nodes.flat()); resize(); return tick(); };

(async () => {
  const out = {};

  // --- the library does not load: the chart says so, and Try again tries again
  const failing = api.chart("Battery", [{ points: [[1, 50], [2, 60]], color: "c" }], "%", 0);
  await show(failing);
  const script = doc.head.lastChild;
  script.onerror();
  await tick(); await tick();
  const plot = failing.childNodes[1];
  out.failed = { text: text(plot), role: plot.getAttribute("role"), script: script.getAttribute("src") };
  box.window.ApexCharts = FakeChart;
  plot.all().find((e) => e.tagName === "BUTTON").listeners.click[0]();
  await tick();
  out.retried = { made: made.length, text: text(plot) };

  // --- too few points: no chart, the panel's own words
  out.collecting = text(api.chart("Satellites", [{ points: [[1, 20]], color: "c" }]));

  // --- a chart: the panel's header, the library's options
  made.length = 0;
  const pts = [[1000, 20], [1060, 21], [1120, 22], [5000, 25], [5060, 24]];
  const one = api.chart("Satellites", [{ points: pts, color: "s1" }], "", 0, undefined,
                        { bands: [{ start: 1000, end: 1120, color: "m" }] });
  const two = api.chart("Blade motors", [{ points: pts, color: "s1", label: "left<b>" }, { points: pts, color: "s3", label: "right" }], "°C", 0);
  const perRun = api.chart("Pace", [{ points: pts, color: "s1" }], "", 0, undefined, { perRun: true });
  await show(one, two, perRun);
  const [a, b, c] = made, o = a.options;
  out.lines = { telemetry: { markers: o.markers.size, curve: o.stroke.curve, breaks: o.series[0].data.filter((p) => p[1] === null).length },
                perRun: { markers: c.options.markers.size, curve: c.options.stroke.curve, data: c.options.series[0].data } };
  out.formats = { us: [o.xaxis.labels.format], gb: gb.formats };
  out.chart = {
    header: text(one.childNodes[0]), twoHeader: text(two.childNodes[1 - 1]), legend: text(two.childNodes[2]),
    label: one.childNodes[1].getAttribute("aria-label"), role: one.childNodes[1].getAttribute("role"),
    animations: o.chart.animations.enabled, group: o.chart.group, sameGroup: b.options.chart.group === o.chart.group,
    toolbar: o.chart.toolbar.show, zoom: o.chart.zoom.enabled, type: o.chart.type,
    data: o.series[0].data, names: b.options.series.map((s) => s.name), colors: b.options.colors,
    bands: o.annotations.xaxis.map((x) => [x.x, x.x2, x.fillColor]), axis: o.xaxis.labels.format,
    markers: o.markers.size, readout: o.tooltip.y.formatter(42), resetHidden: one.childNodes[0].all()
      .find((e) => e.tagName === "BUTTON").hidden === true,
  };
  // a zoom on one: its Reset zoom shows; Reset zoom resets every linked chart and hides again
  o.chart.events.zoomed(null, { xaxis: { min: 1000e3, max: 1100e3 } });
  const reset = one.childNodes[0].all().find((e) => e.tagName === "BUTTON");
  await tick();
  out.zoom = { shown: reset.hidden === false, reticked: a.updates.length > 0 && b.updates.length > 0 };
  reset.listeners.click[0]();
  out.zoom.reset = [a.reset === true, b.reset === true, reset.hidden === true];

  // --- a percent takes no space, every other unit does
  made.length = 0;
  await show(api.chart("Battery", [{ points: pts, color: "c" }], "%", 0), api.chart("Voltage", [{ points: pts, color: "c" }], "V", 1));
  out.units = made.map((c) => c.options.tooltip.y.formatter(5));

  // --- a redraw: the old charts are destroyed when the next one is drawn
  const before = [...api.charts.live];
  await show(api.chart("CPU", [{ points: pts, color: "c" }], "°C", 0));
  out.sweep = { destroyed: before.every((c) => c.chart.destroyed), live: api.charts.live.length };

  // --- a reading with its trend: the hover reads back in the stat, leaving puts the latest back
  made.length = 0;
  const stat = api.trendStat("HaLow signal", [[10, -60], [20, -58], [30, -61]], { unit: "dBm" });
  await show(stat);
  const name = stat.childNodes[0], value = stat.childNodes[1];
  out.trend = { now: [text(name), text(value)], sparkline: made[0].options.chart.sparkline.enabled };
  made[0].options.tooltip.custom({ dataPointIndex: 1 });
  out.trend.hover = [text(name), text(value)];
  stat.childNodes[2].listeners.pointerleave[0]();
  out.trend.left = [text(name), text(value)];
  out.trend.none = api.trendStat("CPU", []) === null;
  out.trend.single = text(api.trendStat("CPU", [[1, 50]], { unit: "°C" }));

  // --- donut and ring: rows beside the picture, the first named in the middle
  made.length = 0;
  const d = api.donut([{ label: "RTK fixed", value: 92, color: "g" }, { label: "RTK float", value: 8, color: "a" }],
                      { title: "Share of samples by fix type" });
  const r = api.ring([{ label: "Charge", value: 130, color: "g" }, { label: "Health", value: 98, color: "t" }]);
  await show(d, r);
  out.donut = { rows: text(d.childNodes[1]), label: d.childNodes[0].getAttribute("aria-label"),
                centre: made[0].options.plotOptions.pie.donut.labels.total.formatter() };
  out.ring = { rows: text(r.childNodes[1]), series: made[1].options.series };
  out.empty = [api.donut([]), api.ring([])];

  // --- a timeline: one row of blocks, the kinds that occur, each with its time
  made.length = 0;
  const kinds = [{ key: "work", label: "Mowing", color: "m" }, { key: "charger", label: "On the charger", color: "t" },
                 { key: "idle", label: "Idle", color: "i" }];
  const spans = [{ kind: "charger", start: 0, end: 600 }, { kind: "work", start: 600, end: 4200 },
                 { kind: "charger", start: 4300, end: 7200 }];
  const [bar, key] = api.timeline(spans, kinds, { from: 0, to: 7200, totals: { work: 3700, charger: 3500 } });
  await show(bar, key);
  const t = made[0].options;
  out.timeline = { key: text(key), label: bar.getAttribute("aria-label"), names: t.series.map((s) => s.name),
                   blocks: t.series.map((s) => s.data.map((x) => x.y)), range: [t.xaxis.min, t.xaxis.max],
                   summed: text(api.timeline(spans, kinds)[1]), nothing: api.timeline([], kinds) };

  // a kind whose stretches were all too short to draw keeps its place in the key, with its time
  const paused = [...kinds, { key: "paused", label: "Paused", color: "p" }];
  out.timeline.keptByTotal = text(api.timeline(spans, paused, { totals: { work: 3600, charger: 3500, paused: 600 } })[1]);

  // --- the library throws while drawing: the error line, not a blank box, and the chart is not kept
  box.window.ApexCharts = class extends FakeChart { render() { throw new Error("bad options"); } };
  const broken = api.chart("Voltage", [{ points: pts, color: "c" }], "V", 1);
  await show(broken);
  out.drawFailed = { text: text(broken.childNodes[1]), live: api.charts.live.length };
  box.window.ApexCharts = FakeChart;

  // --- the panel's own words only
  out.word = api.chartWord(`a<img src=x onerror="1">&'b\``);
  out.gaps = api.chartPoints([[0, 1], [10, 2], [20, 3], [500, 4], [510, 5]], false);
  out.joined = api.chartPoints([[0, 1], [10, 2], [500, 4]], true);

  process.stdout.write(JSON.stringify(out));
})().catch((e) => { console.error(e); process.exit(1); });
