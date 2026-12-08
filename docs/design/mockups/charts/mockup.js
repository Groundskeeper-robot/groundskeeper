"use strict";
/* Mockup: the Health page's charts drawn twice from the same made-up readings, with the panel's own chart() and with
   ApexCharts behind the same call.
     1. copied from web/app.js on GitHub main (1e5ef75); only fill() is cut down (no focus keeping here)
     2. what the change would add: the same call, drawn by ApexCharts
     3. the mockup itself: made-up readings and the page
   Nothing here is a real reading, run, time or place. */

/* ------------------------------------------------------------ 1. from web/app.js */
const $ = (sel, el = document) => el.querySelector(sel);
const SVG_NS = "http://www.w3.org/2000/svg";
const tok = (name, fallback) => { try { return getComputedStyle(document.documentElement).getPropertyValue(name).trim() || fallback; } catch { return fallback; } };

function h(tag, attrs, ...children) {
  const el = document.createElement(tag);
  setAttrs(el, attrs);
  append(el, children);
  return el;
}
function svg(tag, attrs, ...children) {
  const el = document.createElementNS(SVG_NS, tag);
  setAttrs(el, attrs);
  append(el, children);
  return el;
}
function setAttrs(el, attrs) {
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v === null || v === undefined || v === false) continue;
    if (k === "class") el.setAttribute("class", v);
    else if (k === "style") el.style.cssText = v;
    else if (k.startsWith("on") && typeof v === "function") el.addEventListener(k.slice(2), v);
    else el.setAttribute(k, v === true ? "" : String(v));
  }
}
function append(el, children) {
  for (const c of children.flat(Infinity)) {
    if (c === null || c === undefined || c === false || c === "") continue;
    el.append(c instanceof Node ? c : document.createTextNode(String(c)));
  }
}
function fill(el, ...children) {
  const kids = children.flat(Infinity).filter((c) => c !== null && c !== undefined && c !== false);
  el.replaceChildren(...kids);
}

const num = (v, digits = 0) => (v === null || v === undefined || Number.isNaN(Number(v)) ? "—" : Number(v).toFixed(digits));
const when = (ts) => (ts ? new Date(ts * 1000).toLocaleString([], { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" }) : "—");
const clock = (ts) => (ts ? new Date(ts * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }) : "—");
const mono = (text) => h("span", { class: "mono" }, text);
const kv = (k, ...v) => h("div", { class: "kv" }, h("span", { class: "muted" }, k), h("span", null, ...v));
const card = (title, ...content) => h("div", { class: "card" }, h("p", { class: "label" }, title), ...content);
const colored = (color, text) => h("span", { style: `color:${color}` }, text);
function btn(label, onclick, cls = "btn slim", extra = {}) {
  return h("button", { type: "button", class: cls, onclick, ...extra }, label);
}

/** series: [{points: [[ts, v]], color, label}]. One chart for the whole panel: the latest value in the header, a value
 *  scale (low, middle, high) with light gridlines, times along the foot, and a hover / touch readout of every series
 *  at that time. Neutral data uses SERIES colours; status colours only where the value is good or bad. */
function chart(title, series, unit = "", digits = 1, height = 90) {
  const live = series.filter((s) => s.points && s.points.length);
  const all = live.flatMap((s) => s.points);
  if (all.length < 2) return h("div", { class: "chart" }, kv(title, "collecting…"));
  const W = 400, H = height, pad = 6;
  const xs = all.map((p) => p[0]), ys = all.map((p) => p[1]);
  const x0 = Math.min(...xs), x1 = Math.max(...xs);
  let y0 = Math.min(...ys), y1 = Math.max(...ys);
  if (y0 === y1) { y0 -= 1; y1 += 1; }
  const sx = (x) => ((x - x0) / Math.max(1, x1 - x0)) * W;
  const sy = (y) => H - pad - ((y - y0) / (y1 - y0)) * (H - 2 * pad);
  const fmt = (v) => `${num(v, digits)}${unit ? ` ${unit}` : ""}`;
  const grid = [y0, (y0 + y1) / 2, y1].map((v) => svg("line", { x1: 0, x2: W, y1: sy(v), y2: sy(v), class: "gridline",
                                                                "vector-effect": "non-scaling-stroke" }));
  const lines = live.filter((s) => s.points.length > 1).map((s) =>
    svg("polyline", { points: s.points.map((p) => `${sx(p[0]).toFixed(1)},${sy(p[1]).toFixed(1)}`).join(" "),
                      fill: "none", stroke: s.color, "stroke-width": 2, "vector-effect": "non-scaling-stroke" }));
  const cross = svg("line", { x1: 0, x2: 0, y1: 0, y2: H, class: "crosshair", "vector-effect": "non-scaling-stroke", visibility: "hidden" });
  const tip = h("div", { class: "charttip", hidden: true });
  const ticks = h("div", { class: "yticks", "aria-hidden": "true" },
    [y1, (y0 + y1) / 2, y0].map((v) => h("span", { style: `top:${(sy(v) / H) * 100}%` }, num(v, digits))));
  // The value of each series at time t: its nearest sample.
  const at = (pts, t) => {
    let lo = 0, hi = pts.length - 1;
    while (hi - lo > 1) { const mid = (lo + hi) >> 1; if (pts[mid][0] < t) lo = mid; else hi = mid; }
    return Math.abs(pts[lo][0] - t) <= Math.abs(pts[hi][0] - t) ? pts[lo] : pts[hi];
  };
  const plot = h("div", { class: "plot", style: `height:${height}px` },
    svg("svg", { class: "spark", viewBox: `0 0 ${W} ${H}`, preserveAspectRatio: "none", role: "img",
                 "aria-label": `${title}: ${fmt(y0)} to ${fmt(y1)}`, style: `height:${height}px` }, grid, lines, cross),
    ticks, tip);
  const show = (e) => {
    const box = plot.getBoundingClientRect();
    const f = Math.min(1, Math.max(0, (e.clientX - box.left) / box.width));
    const t = x0 + f * (x1 - x0);
    cross.setAttribute("x1", f * W); cross.setAttribute("x2", f * W); cross.setAttribute("visibility", "visible");
    const rows = live.map((s) => { const p = at(s.points, t); return h("div", null, h("i", { style: `background:${s.color}` }),
      s.label ? `${s.label} ` : "", h("b", null, fmt(p[1]))); });
    fill(tip, h("div", { class: "muted" }, when(at(live[0].points, t)[0])), rows);
    tip.hidden = false;
    tip.style.left = f > 0.6 ? "" : `${f * 100 + 2}%`;
    tip.style.right = f > 0.6 ? `${(1 - f) * 100 + 2}%` : "";
  };
  const hide = () => { cross.setAttribute("visibility", "hidden"); tip.hidden = true; };
  plot.addEventListener("pointermove", show);
  plot.addEventListener("pointerdown", show);
  plot.addEventListener("pointerleave", hide);
  const latest = live.map((s) => s.points[s.points.length - 1][1]);
  const legend = live.length > 1
    ? h("div", { class: "chartlegend" }, live.map((s) => h("span", null, h("i", { style: `background:${s.color}` }), s.label)))
    : null;
  return h("div", { class: "chart" },
    h("div", { class: "kv" }, h("span", { class: "muted" }, title),
      h("span", { class: "mono" }, latest.map((v) => num(v, digits)).join(" · ") + (unit ? ` ${unit}` : ""))),
    plot,
    h("div", { class: "axis" }, h("span", null, when(x0)), h("span", null, when(x1))),
    legend);
}

/* ------------------------------------------------------------ 2. the same call, drawn by ApexCharts */
// The header (title and latest value), the legend and the "collecting…" line stay the panel's own; ApexCharts draws
// the plot only. It draws into an element that is already on the page, and chart() returns one that is not there
// yet, so the drawing is queued: mountCharts() runs once fill() has put the nodes in, and dropCharts() destroys the
// charts a redraw replaces. In the panel both would hang off fill(). Colours come from the tokens at draw time.
const apex = { queue: [], live: [], n: 0, onzoom: null };
const coarse = matchMedia("(pointer: coarse)").matches;
const themeMode = () => (document.documentElement.dataset.theme === "light" ? "light" : "dark");
// Nothing moves (docs/dev/ui-design.md → Accessibility): the built charts draw without animation, and so does this.
const motion = () => ({ enabled: false });
const still = { hover: { filter: { type: "none" } }, active: { filter: { type: "none" } } };
// The time axis. ApexCharts puts its ticks on round times only when it formats the labels itself, with its own date
// patterns; a formatter of ours (clock(), day()) gets evenly spaced ticks at odd minutes. So the pattern is picked to
// match the browser's locale (12 or 24 hours, month or day first): clock times within two days, dates beyond, and it
// is picked again when a zoom changes the stretch of time shown.
const HOUR12 = new Intl.DateTimeFormat([], { hour: "numeric" }).resolvedOptions().hour12;
const MONTH_FIRST = new Intl.DateTimeFormat([], { month: "short", day: "numeric" }).formatToParts(new Date())
  .filter((p) => p.type === "month" || p.type === "day")[0].type === "month";
const axisFormat = (ms) => (ms <= 2 * 86400e3 ? (HOUR12 ? "h:mm TT" : "HH:mm") : (MONTH_FIRST ? "MMM d" : "d MMM"));
function retick(c, ms) {
  const format = axisFormat(ms);
  if (c.w.config.xaxis.labels.format !== format) c.updateOptions({ xaxis: { labels: { format } } }, false, false, false);
}
const readout = () => ({ fontFamily: tok("--sans", "system-ui, sans-serif"), fontSize: tok("--fs-small", "12.5px") });

/** The same arguments as chart(). `look`: "same" copies today's chart line for line; "new" is the restyle: smooth
 *  filled lines, a taller plot that draws itself in, and `bands` ([{a, b}], seconds) shaded behind the lines. */
function apexChart(title, series, unit = "", digits = 1, height = 120, { look = "same", bands = [] } = {}) {
  const live = series.filter((s) => s.points && s.points.length);
  const all = live.flatMap((s) => s.points);
  if (all.length < 2) return h("div", { class: "chart" }, kv(title, "collecting…"));
  const xs = all.map((p) => p[0]), ys = all.map((p) => p[1]);
  const span = (Math.max(...xs) - Math.min(...xs)) * 1000;
  const fmt = (v) => `${num(v, digits)}${unit ? ` ${unit}` : ""}`;
  const single = live.length === 1, fresh = look === "new";
  const label = tok("--label", "#93A29A"), accent = tok("--info", "#79B8F0");
  const options = {
    chart: {
      type: single || fresh ? "area" : "line", height, id: `health-${apex.n += 1}`, group: "health",
      background: "transparent", fontFamily: tok("--mono", "monospace"), foreColor: label, parentHeightOffset: 0,
      animations: motion(fresh), toolbar: { show: false },
      zoom: { enabled: !coarse, type: "x", autoScaleYaxis: true, allowMouseWheelZoom: false,
              zoomedArea: { fill: { color: accent, opacity: 0.18 }, stroke: { color: accent, opacity: 0.5, width: 1 } } },
      // A zoom on one chart zooms the whole group, but only the chart that was dragged hears of it.
      events: { zoomed: (c, { xaxis }) => {
        if (!xaxis || !Number.isFinite(xaxis.max - xaxis.min)) return;
        const ms = xaxis.max - xaxis.min;
        setTimeout(() => apex.live.forEach((l) => { if (l.time) retick(l.chart, ms); }), 0);
        if (apex.onzoom) apex.onzoom();
      } },
    },
    theme: { mode: themeMode() },
    series: live.map((s) => ({ name: s.label || title, data: s.points.map((p) => [p[0] * 1000, p[1]]) })),
    colors: live.map((s) => s.color),
    stroke: { width: fresh ? 2.5 : 2, curve: fresh ? "monotoneCubic" : "straight" },
    fill: !fresh && !single ? { type: "solid", opacity: 1 }
      : { type: "gradient", gradient: { shadeIntensity: 0, opacityFrom: fresh ? (single ? 0.5 : 0.22) : 0.22, opacityTo: fresh ? 0.02 : 0, stops: [0, 100] } },
    dataLabels: { enabled: false }, legend: { show: false },
    markers: { size: 0, strokeWidth: fresh ? 2 : 0, strokeColors: tok("--card", "#141B18"), hover: { size: fresh ? 5 : 4 } },
    states: still,
    grid: { borderColor: tok("--rule", "#1E2723"), strokeDashArray: fresh ? 3 : 0, padding: { top: -14, right: 6, bottom: -4, left: 6 },
            xaxis: { lines: { show: false } }, yaxis: { lines: { show: true } } },
    annotations: { xaxis: bands.map((b) => ({ x: b.a * 1000, x2: b.b * 1000, fillColor: tok("--head-mower", "#E062E6"),
                                              opacity: 0.1, borderColor: "transparent" })) },
    xaxis: {
      type: "datetime", tooltip: { enabled: false }, axisBorder: { show: false }, axisTicks: { show: false },
      crosshairs: { show: true, stroke: { color: tok("--text3", "#C9D4CE"), width: 1, dashArray: 3 } },
      labels: { datetimeUTC: false, format: axisFormat(span), style: { colors: label, fontSize: "11px" } },
    },
    yaxis: { tickAmount: fresh ? 4 : 3, labels: { minWidth: 36, style: { colors: label, fontSize: "11px" }, formatter: (v) => num(v, digits) } },
    tooltip: {
      theme: themeMode(), shared: true, intersect: false, style: readout(),
      x: { formatter: (ms) => when(ms / 1000) },
      y: { formatter: (v) => fmt(v), title: { formatter: (name) => (single ? "" : `${name} `) } },
    },
  };
  const mount = h("div", { class: "apexplot", style: `height:${height}px`, role: "img",
                           "aria-label": `${title}: ${fmt(Math.min(...ys))} to ${fmt(Math.max(...ys))}` });
  apex.queue.push({ mount, options, span, time: true });
  const latest = live.map((s) => s.points[s.points.length - 1][1]);
  const legend = single ? null
    : h("div", { class: "chartlegend" }, live.map((s) => h("span", null, h("i", { style: `background:${s.color}` }), s.label)));
  return h("div", { class: "chart" },
    h("div", { class: "kv" }, h("span", { class: "muted" }, title),
      h("span", { class: "mono" }, latest.map((v) => num(v, digits)).join(" · ") + (unit ? ` ${unit}` : ""))),
    mount, legend);
}
function mountCharts() {
  const queue = apex.queue;
  apex.queue = [];
  for (const q of queue) {
    const c = new ApexCharts(q.mount, q.options);
    apex.live.push({ chart: c, span: q.span, time: !!q.time });
    c.render();
  }
}
function dropCharts() {
  for (const { chart: c } of apex.live) c.destroy();
  apex.live = [];
  apex.queue = [];
}

/* ------------------------------------------------------------ 2b. the new look's other parts */
// What today's chart() has no counterpart for: a number with its trend in a tile, a ring gauge, a donut and a
// timeline. Each is one ApexCharts chart type, and none of them is on the page today.
function later(cls, label, options) {
  const mount = h("div", { class: cls, role: "img", "aria-label": label });
  apex.queue.push({ mount, options });
  return mount;
}
// A reading now, with its trend over the range under it. Moving over the trend reads the value at that time back in
// the tile itself (the time takes the name's place), so no readout covers the number; ApexCharts' own readout is
// only the hook that says which sample the pointer is over, and its box is hidden in the CSS.
function nowTile(name, points, color, unit = "", digits = 0) {
  const fmt = (v) => `${num(v, digits)}${unit ? ` ${unit}` : ""}`;
  const at = h("span", { class: "muted small" }), value = h("b", { class: "mono" });
  const show = (p) => { at.textContent = p ? when(p[0]) : name; value.textContent = fmt((p || points[points.length - 1])[1]); };
  show();
  const mount = later("sparkmount", `${name} over the range`, {
    chart: { type: "area", height: 46, sparkline: { enabled: true }, background: "transparent", animations: motion() },
    theme: { mode: themeMode() },
    series: [{ name, data: points.map((p) => [p[0] * 1000, p[1]]) }],
    colors: [color], stroke: { width: 2, curve: "monotoneCubic" }, states: still,
    fill: { type: "gradient", gradient: { shadeIntensity: 0, opacityFrom: 0.45, opacityTo: 0.02, stops: [0, 100] } },
    markers: { size: 0, strokeWidth: 2, strokeColors: tok("--card2", "#0F1512"), hover: { size: 4 } },
    xaxis: { type: "datetime", crosshairs: { show: false } },
    tooltip: { enabled: !coarse, theme: themeMode(), custom: ({ dataPointIndex }) => { show(points[dataPointIndex]); return ""; } },
  });
  mount.addEventListener("pointerleave", () => show());
  return h("div", { class: "stat nowtile" }, at, value, mount);
}
// Shares of a whole as a donut: `share` is [[name, percent, colour]], the first one named in the middle.
function shareDonut(share) {
  const label = tok("--label", "#93A29A");
  return later("donut", share.map((s) => `${s[0]} ${s[1]}%`).join(", "), {
    chart: { type: "donut", height: 150, background: "transparent", fontFamily: tok("--sans", "sans-serif"), animations: motion() },
    theme: { mode: themeMode() },
    series: share.map((s) => s[1]), labels: share.map((s) => s[0]), colors: share.map((s) => s[2]),
    stroke: { width: 2, colors: [tok("--card", "#141B18")] }, dataLabels: { enabled: false }, legend: { show: false }, states: still,
    plotOptions: { pie: { expandOnClick: false, donut: { size: "74%", labels: { show: true,
      name: { show: true, offsetY: 20, fontSize: "11.5px", color: label },
      value: { show: true, offsetY: -12, fontSize: "24px", fontFamily: tok("--mono", "monospace"), fontWeight: 600,
               color: tok("--text", "#E6ECE8"), formatter: (v) => `${v}%` },
      total: { show: true, showAlways: true, label: share[0][0], fontSize: "11.5px", color: label, formatter: () => `${share[0][1]}%` } } } } },
    tooltip: { theme: themeMode(), style: readout(), fillSeriesColor: false, y: { formatter: (v) => `${v}%` } },
  });
}
// Two levels out of 100 as rings: `rings` is [[name, percent, colour]], the first one named in the middle.
function ringGauge(rings) {
  const label = tok("--label", "#93A29A");
  return later("gauge", rings.map((r) => `${r[0]} ${r[1]}%`).join(", "), {
    chart: { type: "radialBar", height: 190, background: "transparent", fontFamily: tok("--sans", "sans-serif"), animations: motion() },
    theme: { mode: themeMode() },
    series: rings.map((r) => r[1]), labels: rings.map((r) => r[0]), colors: rings.map((r) => r[2]),
    stroke: { lineCap: "round" }, states: still, grid: { padding: { top: -14, bottom: -18, left: -8, right: -8 } },
    plotOptions: { radialBar: { startAngle: -135, endAngle: 135, hollow: { size: "50%" },
      track: { background: tok("--sel", "#1E2924"), margin: 5 },
      dataLabels: {
        name: { offsetY: 20, fontSize: "11.5px", color: label },
        value: { offsetY: -14, fontSize: "24px", fontFamily: tok("--mono", "monospace"), fontWeight: 600,
                 color: tok("--text", "#E6ECE8"), formatter: (v) => `${v}%` },
        total: { show: true, label: rings[0][0], fontSize: "11.5px", color: label, formatter: () => `${rings[0][1]}%` } } } },
  });
}
// What the robot was doing, as one row of blocks along the same time axis: `segs` is [{mode, a, b}], seconds.
function activityLine(segs, kinds) {
  const span = (segs[segs.length - 1].b - segs[0].a) * 1000, label = tok("--label", "#93A29A");
  const used = kinds.filter(([k]) => segs.some((s) => s.mode === k));
  return later("timeline", "What the robot was doing over the range", {
    chart: { type: "rangeBar", height: 78, background: "transparent", fontFamily: tok("--mono", "monospace"), foreColor: label,
             parentHeightOffset: 0, animations: motion(), toolbar: { show: false }, zoom: { enabled: false } },
    theme: { mode: themeMode() },
    plotOptions: { bar: { horizontal: true, barHeight: "64%", rangeBarGroupRows: true } },
    series: used.map(([k, name]) => ({ name, data: segs.filter((s) => s.mode === k).map((s) => ({ x: "Robot", y: [s.a * 1000, s.b * 1000] })) })),
    colors: used.map((k) => k[2]),
    fill: { type: "solid", opacity: 1 }, stroke: { width: 0 }, dataLabels: { enabled: false }, legend: { show: false }, states: still,
    grid: { borderColor: tok("--rule", "#1E2723"), padding: { top: -20, right: 6, bottom: -6, left: 6 },
            xaxis: { lines: { show: false } }, yaxis: { lines: { show: false } } },
    xaxis: { type: "datetime", min: segs[0].a * 1000, max: segs[segs.length - 1].b * 1000,
             axisBorder: { show: false }, axisTicks: { show: false },
             labels: { datetimeUTC: false, format: axisFormat(span), style: { colors: label, fontSize: "11px" } } },
    yaxis: { show: false },
    // Every word in it is this file's own (a kind's name, times, a length), so building it as markup is safe.
    tooltip: { theme: themeMode(), style: readout(), custom: ({ seriesIndex, dataPointIndex, w }) => {
      const s = w.config.series[seriesIndex], [a, b] = s.data[dataPointIndex].y;
      return `<div class="apexcharts-tooltip-title">${s.name} · ${howLong((b - a) / 1000)}</div>`
        + `<div class="apexcharts-tooltip-text">${when(a / 1000)} to ${when(b / 1000)}</div>`;
    } },
  });
}

/* ------------------------------------------------------------ 3. the mockup: made-up readings and the page */
// Thirty days of invented samples, one every five minutes, ending now: a robot that mows for a few hours every other
// day, goes back to charge, and otherwise sits on its dock. The last mow started six hours ago, so the 24 h range
// has something in it.
const STEP = 300, N = 30 * 288;
const READINGS = (() => {
  let seed = 20261208;
  const rnd = () => { seed = (seed + 0x6D2B79F5) | 0; let t = Math.imul(seed ^ (seed >>> 15), 1 | seed);
                      t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t; return ((t ^ (t >>> 14)) >>> 0) / 4294967296; };
  const jit = (a) => (rnd() - 0.5) * 2 * a;
  const end = Math.floor(Date.now() / 1000 / STEP) * STEP, every = 48 * 3600;
  const out = { sats: [], dop: [], halow: [], battery: [], volt: [], cellmax: [], bladeL: [], bladeR: [], cpu: [], mode: [] };
  let mode = "idle", batt = 100, topup = false, heat = 0, spin = 0, load = 0, sat = 29, dayOff = 0, lastDay = null;
  for (let i = 0; i < N; i += 1) {
    const ts = end - (N - 1 - i) * STEP, d = new Date(ts * 1000), hr = d.getHours() + d.getMinutes() / 60;
    if (d.getDate() !== lastDay) { lastDay = d.getDate(); dayOff = jit(3); }
    const sinceStart = (((ts - (end - 6 * 3600)) % every) + every) % every;
    if (mode === "idle" && sinceStart < STEP) mode = "mow";
    if (mode === "mow") { batt -= 2.3 + jit(0.5); if (batt <= 24) mode = "charge"; }
    else if (mode === "charge") { batt += 2.6 + jit(0.3); if (batt >= 100) { batt = 100; mode = "idle"; } }
    else if (topup) { batt += 0.5; if (batt >= 100) { batt = 100; topup = false; } }
    else { batt -= 0.012; if (batt < 97) topup = true; }
    const air = 12 + 6 * Math.sin(((hr - 9) / 24) * 2 * Math.PI) + dayOff;
    heat += ((mode === "mow" ? 9 : mode === "charge" ? 7 : 0) - heat) * 0.18;
    spin += ((mode === "mow" ? 1 : 0) - spin) * 0.3;
    load += ((mode === "mow" ? 9 : mode === "charge" ? 3 : 0) - load) * 0.2;
    sat += (29 - sat) * 0.05 + jit(0.8);
    const shade = mode === "mow" && rnd() > 0.3 ? Math.max(0, Math.sin(i / 3.1)) * 5 : 0;
    const sats = Math.round(Math.min(34, Math.max(21, sat - shade)));
    out.sats.push([ts, sats]);
    out.dop.push([ts, Math.max(0.4, 0.5 + (31 - sats) * 0.035 + jit(0.05)) + (rnd() > 0.996 ? 0.6 : 0)]);
    out.halow.push([ts, Math.round(mode === "mow" ? -60 - 12 * Math.abs(Math.sin(i / 4.7)) + jit(2) : -52 + jit(1))]);
    out.battery.push([ts, Math.round(batt)]);
    out.volt.push([ts, 24.1 + batt * 0.047 + (mode === "charge" ? 0.45 : mode === "mow" ? -0.35 : 0) + jit(0.03)]);
    out.cellmax.push([ts, Math.round(air + 5 + heat + jit(0.4))]);
    out.bladeL.push([ts, Math.round(air + 2 + spin * 27 + jit(1.2))]);
    out.bladeR.push([ts, Math.round(air + 2 + spin * 31 + jit(1.2))]);
    out.cpu.push([ts, Math.round(46 + air * 0.4 + load + jit(0.7))]);
    out.mode.push([ts, mode]);
  }
  return out;
})();
// A range's samples: all of 24 h, every sixth of 7 days, every 24th of 30 days, always ending on the latest.
function pick(points, hours) {
  const k = hours === 24 ? 1 : hours === 168 ? 6 : 24, out = [];
  for (let i = points.length - 1; i >= points.length - hours * 12 && i >= 0; i -= k) out.push(points[i]);
  return out.reverse();
}
// What the robot was doing over a range, as back-to-back stretches: [{mode, a, b}] in seconds.
function stretches(hours) {
  const m = READINGS.mode, segs = [];
  for (let i = Math.max(0, m.length - hours * 12); i < m.length; i += 1) {
    const last = segs[segs.length - 1];
    if (last && last.mode === m[i][1]) last.b = m[i][0];
    else segs.push({ mode: m[i][1], a: last ? last.b : m[i][0], b: m[i][0] });
  }
  return segs;
}
const howLong = (s) => { const m = Math.round(s / 60); return s >= 2 * 86400 ? `${num(s / 86400, 1)} days` : `${Math.floor(m / 60)} h ${String(m % 60).padStart(2, "0")} min`; };

const state = { hours: 24, view: window.innerWidth > 900 ? "both" : "apex", look: "new" };
const readings = () => Object.fromEntries(Object.entries(READINGS).map(([k, v]) => [k, pick(v, state.hours)]));
const SHARE = [["RTK fixed", 96, "--trk-fixed"], ["RTK float", 3, "--trk-float"], ["Single", 1, "--trk-single"]];
const cellBars = (temps) => { const tmax = Math.max(30, ...temps);
  return h("div", { class: "cells", role: "img", "aria-label": "Battery cell temperatures now" },
    temps.map((t) => h("div", { class: "cell" }, h("div", { style: `height:${Math.max(6, (t / tmax) * 48)}px` }), `${num(t)}°`))); };

// The four Health cards that hold charts, as renderHealth() builds them; `mk` draws each chart.
function healthCards(mk) {
  const d = readings(), last = (k) => d[k][d[k].length - 1][1];
  const S = [1, 2, 3, 4].map((n) => tok(`--series-${n}`, "#79B8F0")), MUTED = tok("--muted", "#A3B1AA");
  return h("div", { class: "healthgrid" },
    card("Positioning",
      kv("Now", colored(MUTED, "RTK fixed")),
      kv("Satellites · heading DOP", `${num(last("sats"))} · ${num(last("dop"), 2)}`),
      kv("Correction age", "0.8 s"),
      h("p", { class: "muted small" }, "Share of samples by fix type"),
      SHARE.map(([k, v, c]) => h("div", { class: "sharerow" }, h("span", null, k),
        h("div", { class: "bar" }, h("div", { class: "fillbar", style: `width:${v}%;background:${tok(c, "#8BD49A")}` })), mono(`${num(v)}%`))),
      mk("Satellites", [{ points: d.sats, color: S[0] }], "", 0),
      mk("Heading DOP", [{ points: d.dop, color: S[2] }], "", 2)),
    card("Link",
      kv("HaLow now", `${num(last("halow"))} dBm`),
      mk("HaLow signal", [{ points: d.halow, color: S[0] }], "dBm", 0),
      kv("Robot", "local · connected"),
      kv("Messages · read requests", "18204 · 36"),
      kv("Home Assistant", "publishing")),
    card("Power",
      kv("Charge · health", `${num(last("battery"))}% · 97%`),
      kv("Voltage · current", `${num(last("volt"), 1)} V · 0.12 A`),
      cellBars([0, -1, 0, -1, -2, 0, -1, -1].map((o) => last("cellmax") + o)),
      mk("Battery", [{ points: d.battery, color: S[0] }], "%", 0),
      mk("Voltage", [{ points: d.volt, color: S[1] }], "V", 1),
      mk("Hottest cell", [{ points: d.cellmax, color: S[2] }], "°C", 0)),
    card("Head and compute",
      kv("Head", "Lawn Mower Pro"),
      mk("Blade motors", [{ points: d.bladeL, color: S[0], label: "left" }, { points: d.bladeR, color: S[2], label: "right" }], "°C", 0),
      mk("CPU temperature", [{ points: d.cpu, color: S[1] }], "°C", 0)));
}

// The same four cards restyled around what ApexCharts adds, with one new card across the top.
function newLookCards() {
  const d = readings(), last = (k) => d[k][d[k].length - 1][1];
  const S = [1, 2, 3, 4].map((n) => tok(`--series-${n}`, "#79B8F0")), MUTED = tok("--muted", "#A3B1AA");
  const segs = stretches(state.hours), bands = segs.filter((s) => s.mode === "mow");
  const kinds = [["mow", "Mowing", tok("--head-mower", "#E062E6")], ["charge", "Charging", tok("--series-4", "#4FD1C5")],
                 ["idle", "Docked", tok("--line3", "#3A4A42")]];
  const total = (k) => segs.filter((s) => s.mode === k).reduce((t, s) => t + s.b - s.a, 0);
  const mk = (title, series, unit, digits) => apexChart(title, series, unit, digits, 168, { look: "new", bands });
  const share = SHARE.map(([k, v, c]) => [k, v, tok(c, "#8BD49A")]);
  const rings = [["Charge", last("battery"), tok("--ok", "#8BD49A")], ["Health", 97, tok("--series-4", "#4FD1C5")]];
  const keyed = (rows) => rows.map(([name, value, color]) => kv([h("i", { class: "key", style: `background:${color}` }), name], value));
  return h("div", { class: "healthgrid" },
    h("div", { class: "card span" },
      h("p", { class: "label" }, state.hours === 24 ? "Last 24 hours" : state.hours === 168 ? "Last 7 days" : "Last 30 days"),
      h("div", { class: "nowtiles" },
        nowTile("Satellites", d.sats, S[0]),
        nowTile("HaLow signal", d.halow, S[3], "dBm"),
        nowTile("Hottest cell", d.cellmax, S[2], "°C"),
        nowTile("CPU", d.cpu, S[1], "°C")),
      activityLine(segs, kinds),
      h("div", { class: "chartlegend wrap" },
        kinds.map(([k, name, color]) => h("span", null, h("i", { style: `background:${color}` }), name, mono(howLong(total(k))))),
        h("span", { class: "muted" }, "Mowing is shaded on the charts below."))),
    card("Positioning",
      kv("Now", colored(MUTED, "RTK fixed")),
      kv("Satellites · heading DOP", `${num(last("sats"))} · ${num(last("dop"), 2)}`),
      kv("Correction age", "0.8 s"),
      h("div", { class: "besides" }, shareDonut(share),
        h("div", { class: "grow" }, h("p", { class: "muted small m-0" }, "Share of samples by fix type"),
          keyed(share.map(([k, v, c]) => [k, `${num(v)}%`, c])))),
      mk("Satellites", [{ points: d.sats, color: S[0] }], "", 0),
      mk("Heading DOP", [{ points: d.dop, color: S[2] }], "", 2)),
    card("Link",
      kv("HaLow now", `${num(last("halow"))} dBm`),
      mk("HaLow signal", [{ points: d.halow, color: S[0] }], "dBm", 0),
      kv("Robot", "local · connected"),
      kv("Messages · read requests", "18204 · 36"),
      kv("Home Assistant", "publishing")),
    card("Power",
      h("div", { class: "besides" }, ringGauge(rings),
        h("div", { class: "grow" },
          keyed(rings.map(([k, v, c]) => [k, `${num(v)}%`, c])),
          kv("Voltage · current", `${num(last("volt"), 1)} V · 0.12 A`))),
      cellBars([0, -1, 0, -1, -2, 0, -1, -1].map((o) => last("cellmax") + o)),
      mk("Battery", [{ points: d.battery, color: S[0] }], "%", 0),
      mk("Voltage", [{ points: d.volt, color: S[1] }], "V", 1),
      mk("Hottest cell", [{ points: d.cellmax, color: S[2] }], "°C", 0)),
    card("Head and compute",
      kv("Head", "Lawn Mower Pro"),
      mk("Blade motors", [{ points: d.bladeL, color: S[0], label: "left" }, { points: d.bladeR, color: S[2], label: "right" }], "°C", 0),
      mk("CPU temperature", [{ points: d.cpu, color: S[1] }], "°C", 0)));
}

const seg = (el, items, current, pick1) => fill(el, items.map(([v, t]) =>
  h("button", { type: "button", class: v === current ? "on" : "", "data-key": `${el.id}-${v}`, "aria-pressed": String(v === current),
                onclick: () => pick1(v, `${el.id}-${v}`) }, t)));

// `focus`: the control to hand keyboard focus back to after the redraw (the panel's fill() does this itself).
function draw(focus) {
  dropCharts();
  const loaded = typeof ApexCharts === "function";
  const reset = btn("Reset zoom", () => {
    apex.live.forEach(({ chart: c, span, time }) => { if (time) { c.resetSeries(true, true); retick(c, span); } });
    reset.hidden = true;
  }, "btn slim", { hidden: true });
  apex.onzoom = () => { reset.hidden = false; };
  const today = state.view === "apex" ? null : h("section", { class: "cmpcol", "aria-label": "Today's charts" },
    h("div", { class: "cmphead" }, h("h2", null, "Today"), h("span", { class: "muted small" }, "the panel's own SVG chart")),
    healthCards(chart));
  const next = state.view === "today" ? null : h("section", { class: "cmpcol", "aria-label": "ApexCharts" },
    h("div", { class: "cmphead" }, h("h2", null, "ApexCharts"),
      h("span", { class: "muted small" }, coarse ? "readouts are linked across the charts" : "drag across a chart to zoom; readouts are linked"),
      reset),
    !loaded ? h("p", { class: "stateline error pad", role: "alert" }, "Could not load ApexCharts from its CDN.")
            : state.look === "new" ? newLookCards() : healthCards(apexChart));
  const hours = h("div", { class: "seg", role: "group", "aria-label": "Time window", id: "hours" });
  seg(hours, [[24, "24 h"], [168, "7 days"], [720, "30 days"]], state.hours, (v, key) => { state.hours = v; draw(key); });
  fill($("#p-health"),
    h("div", { class: "healthbar" },
      h("p", { class: "muted small m-0" }, "Everything the robot reports about itself: now, and over time."), hours),
    h("div", { class: `cmp${today && next ? "" : " single"}` }, today, next));
  if (loaded) mountCharts();
  seg($("#viewseg"), [["both", "Side by side"], ["today", "Today"], ["apex", "ApexCharts"]], state.view, (v, key) => { state.view = v; draw(key); });
  seg($("#lookseg"), [["new", "New look"], ["same", "Same look"]], state.look, (v, key) => { state.look = v; draw(key); });
  const batt = READINGS.battery[READINGS.battery.length - 1][1];
  $("#battnow").textContent = `${num(batt)}%`;
  if (focus) { const el = $(`[data-key="${focus}"]`); if (el) el.focus({ preventScroll: true }); }
}

$("#themebtn").addEventListener("click", () => {
  const root = document.documentElement;
  root.dataset.theme = root.dataset.theme === "light" ? "dark" : "light";
  draw();
});
// The nav and the tabs are drawn for context; they go nowhere.
document.addEventListener("click", (e) => { if (e.target.closest('a[href="#"]')) e.preventDefault(); });
draw();
