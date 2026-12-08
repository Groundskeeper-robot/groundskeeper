/* Charts (ADR 0034, docs/dev/ui-design.md → Charts): every chart the panel draws, and the one file that names the
   chart library. A page calls a helper from here and never the library:

     chart()      values over time, one or more series on one axis
     trendStat()  a reading now, with its trend under it
     donut()      shares of a whole
     ring()       levels out of 100
     timeline()   what was going on over a stretch of time, as one row of blocks

   ApexCharts (web/vendor/, fetched by the Dockerfile, never a CDN) draws the plot only. The title, the latest value,
   the legend, the rows beside a donut or a ring and the empty and error states are the panel's own, built with h().

   - The library is loaded when the first chart is about to be drawn, not when the panel opens: it is about 1 MB.
   - It draws into an element that is on the page and has a width, and a helper returns one that is not there yet.
     So each chart waits for its element's first layout, which also covers a page that is hidden when its data
     arrives. A chart whose element has left the page is destroyed the next time any chart is drawn.
   - Colours are the tokens, read when a chart is drawn. A theme change reloads the page.
   - Only the panel's own words and numbers go into a chart. The library writes its labels and readouts as markup,
     so a robot, area or plan name must never be passed to it; chartWord() is the last line of defence, not a licence.
   - Nothing moves: animations are off (docs/dev/ui-design.md → Accessibility). */
"use strict";

const CHART_LIB_URL = "/vendor/apexcharts.min.js";
const CHART_LIB_TIMEOUT_MS = 20000;                // a script load that hangs gives up, so the next chart tries again
const CHART_HEIGHT = 168;
const charts = { lib: null, live: [], n: 0 };
// A drag across a chart zooms it. On a touch screen a drag scrolls the page, so there the zoom is off.
const CHART_TOUCH = window.matchMedia("(pointer: coarse)").matches;
const chartWord = (s) => String(s ?? "").replace(/[<>&"'`]/g, "");

function chartsLoad() {
  if (window.ApexCharts) return Promise.resolve(window.ApexCharts);
  charts.lib ||= new Promise((resolve, reject) => {
    const el = h("script", { src: CHART_LIB_URL });
    const timer = setTimeout(() => {
      try { el.remove(); } catch { /* not attached */ }
      reject(new Error("the chart library took too long to load"));
    }, CHART_LIB_TIMEOUT_MS);
    el.onload = () => {
      clearTimeout(timer);
      if (window.ApexCharts) resolve(window.ApexCharts); else reject(new Error("the chart library did not load"));
    };
    el.onerror = () => { clearTimeout(timer); reject(new Error("the chart library is missing (web/vendor/)")); };
    document.head.append(el);
  }).catch((e) => { charts.lib = null; throw e; });
  return charts.lib;
}

/** Destroys every chart whose element is no longer on the page (a redraw replaced it). */
function chartsSweep() {
  charts.live = charts.live.filter((c) => {
    if (c.el.isConnected) return true;
    try { c.chart.destroy(); } catch { /* the library had let go of it already */ }
    return false;
  });
}

/** The element one chart is drawn into: `cls` gives it its size, `label` is what a screen reader is told in the
 *  picture's place, and `build(entry)` returns the library's options once the element is on the page. */
function chartMount(cls, label, build, entry = {}) {
  const el = h("div", { class: cls, role: "img", "aria-label": label });
  Object.assign(entry, { el, chart: null });
  const draw = async () => {
    let Lib;
    try { Lib = await chartsLoad(); } catch (e) {
      el.removeAttribute("role");                  // no picture: the line below is read as it is
      fill(el, stateLine("error", `Could not draw this chart: ${e.message}.`, () => { fill(el); draw(); }));
      return;
    }
    if (!el.isConnected || entry.chart) return;
    el.setAttribute("role", "img");
    chartsSweep();
    const failed = (e) => {
      try { if (entry.chart) entry.chart.destroy(); } catch { /* half drawn */ }
      entry.chart = null;
      charts.live = charts.live.filter((c) => c !== entry);
      el.removeAttribute("role");
      fill(el, stateLine("error", `Could not draw this chart: ${e.message}.`, () => { fill(el); draw(); }));
    };
    try {
      entry.chart = new Lib(el, build(entry));
      charts.live.push(entry);
      Promise.resolve(entry.chart.render()).catch(failed);
    } catch (e) { failed(e); }
  };
  const seen = new ResizeObserver(() => { if (el.clientWidth > 0) { seen.disconnect(); draw(); } });
  seen.observe(el);
  return el;
}

/* ------------------------------------------------------------- what every chart shares */
const chartMode = () => {
  const t = document.documentElement.dataset.theme;
  return t === "light" || t === "dark" ? t : window.matchMedia("(prefers-color-scheme: light)").matches ? "light" : "dark";
};
const chartInk = () => ({ label: tok("--label", "#93A29A"), text: tok("--text", "#E6ECE8"), rule: tok("--rule", "#1E2723"),
                          card: tok("--card", "#141B18"), mono: tok("--mono", "monospace"), sans: tok("--sans", "sans-serif") });
// The parts every chart turns off or sets the same way: no animation, no toolbar, no library legend or data labels,
// and no dimming of what the pointer is over.
const chartBase = (type, height, more = {}) => ({
  type, height, background: "transparent", parentHeightOffset: 0, animations: { enabled: false },
  toolbar: { show: false }, ...more,
});
const CHART_QUIET = { dataLabels: { enabled: false }, legend: { show: false },
                      states: { hover: { filter: { type: "none" } }, active: { filter: { type: "none" } } } };
const chartReadout = (ink) => ({ fontFamily: ink.sans, fontSize: tok("--fs-small", "12.5px") });

// The time axis. The library puts its ticks on round times only when it formats the labels itself, with one date
// pattern for every tick; a formatter of ours (clock(), day()) gets evenly spaced ticks at odd minutes. So the pattern
// is picked from the stretch of time shown, written the way the browser's locale writes a time (12 or 24 hours) and a
// date (month or day first): clock times within two days, dates beyond, month and year past ten months. Over days it
// is also told how many ticks to make, at most one a day, or it ticks every twelve hours and writes each date twice.
// Both are picked again when a zoom changes the stretch shown.
const CHART_HOUR12 = new Intl.DateTimeFormat([], { hour: "numeric" }).resolvedOptions().hour12;
const CHART_MONTH_FIRST = new Intl.DateTimeFormat([], { month: "short", day: "numeric" }).formatToParts(new Date(0))
  .filter((p) => p.type === "month" || p.type === "day")[0].type === "month";
const CHART_CLOCK = CHART_HOUR12 ? "h:mm TT" : "HH:mm", CHART_DAY = CHART_MONTH_FIRST ? "MMM d" : "d MMM";
const DAY_MS = 86400e3;
function chartTicks(ms, width) {
  const format = ms <= 2 * DAY_MS ? CHART_CLOCK : ms <= 300 * DAY_MS ? CHART_DAY : "MMM yyyy";
  const tickAmount = format === CHART_DAY ? Math.max(2, Math.min(Math.round(ms / DAY_MS), Math.floor(width / 64))) : undefined;
  return { format, tickAmount };
}
const chartTimeAxis = (ink, ms, width) => {
  const { format, tickAmount } = chartTicks(ms, width);
  return { type: "datetime", tickAmount, tooltip: { enabled: false }, axisBorder: { show: false }, axisTicks: { show: false },
           labels: { datetimeUTC: false, format, style: { colors: ink.label, fontSize: tok("--fs-cell", "11px") } } };
};
function chartRetick(entry, ms) {
  const { format, tickAmount } = chartTicks(ms, entry.el.clientWidth);
  if (entry.format === format && entry.tickAmount === tickAmount) return;
  Object.assign(entry, { format, tickAmount });
  entry.chart.updateOptions({ xaxis: { tickAmount, labels: { format } } }, false, false, false);
}
// Samples as the library's points (milliseconds), with a break where nothing was recorded: a stretch several times
// longer than the samples' usual spacing (the robot or the panel was out of touch) is not drawn across. A value per
// run (chart()'s perRun) is joined up whatever the spacing: days without a run are no gap.
function chartPoints(points, joined) {
  const data = points.map((p) => [p[0] * 1000, p[1]]);
  if (joined || data.length < 3) return data;
  // The usual spacing of samples: the middle of the steps between them, not counting two at the same second.
  const steps = data.slice(1).map((p, i) => p[0] - data[i][0]).filter((d) => d > 0).sort((x, y) => x - y);
  if (!steps.length) return data;
  const usual = steps[steps.length >> 1];
  return data.flatMap((p, i) => (i && p[0] - data[i - 1][0] > 5 * usual ? [[data[i - 1][0] + 1, null], p] : [p]));
}
const chartSwatch = (color, cls = null) => { const i = h("i", { class: cls }); i.style.background = color; return i; };
const chartRange = (title, values, fmt) => `${title}: ${fmt(Math.min(...values))} to ${fmt(Math.max(...values))}`;
// A value with its unit, as docs/dev/ui-design.md → Formats writes it: a space before a unit, none before a percent.
const chartUnit = (text, unit) => (unit ? `${text}${unit === "%" ? "" : " "}${unit}` : text);

/* ------------------------------------------------------------- values over time */
/** series: [{points: [[ts, v]], color, label}]. The latest value in the header, a value scale with light gridlines,
 *  the time along the foot at round times, and a hover or touch readout of every series at that time, shown on every
 *  chart of the page at once. A drag across the plot zooms every chart of the page into that stretch (never on a touch
 *  screen); Reset zoom then shows on the chart that was dragged. A stretch with no samples is left open, not drawn
 *  across. `bands` ([{start, end, color}], seconds) are stretches of time shaded behind the lines. `perRun`: a value
 *  per run, joined by straight lines with a dot on each, never broken where days went by without a run. Neutral data uses
 *  SERIES colours; status colours only where the value is good or bad. Labels are the panel's own words, never a
 *  name a person typed. */
function chart(title, series, unit = "", digits = 1, height = CHART_HEIGHT, { bands = [], perRun = false } = {}) {
  const live = series.filter((s) => s.points && s.points.length);
  const all = live.flatMap((s) => s.points);
  if (all.length < 2) return h("div", { class: "chart" }, kv(title, "collecting…"));
  const xs = all.map((p) => p[0]), ys = all.map((p) => p[1]);
  const span = (Math.max(...xs) - Math.min(...xs)) * 1000;
  const fmt = (v) => chartUnit(num(v, digits), unit);
  const single = live.length === 1;
  const entry = { time: true, span };
  const linked = () => charts.live.filter((c) => c.time && c.group === entry.group && c.el.isConnected);
  const reset = btn("Reset zoom", () => {
    for (const c of linked()) { c.chart.resetSeries(true, true); chartRetick(c, c.span); c.reset.hidden = true; }
  }, "linkbtn", { hidden: true });
  entry.reset = reset;
  const build = () => {
    const ink = chartInk(), accent = tok("--info", "#79B8F0");
    entry.group = (entry.el.closest(".view") || document.body).id || "page";
    return {
      chart: chartBase("area", height, {
        id: `chart-${charts.n += 1}`, group: entry.group, fontFamily: ink.mono, foreColor: ink.label,
        zoom: { enabled: !CHART_TOUCH, type: "x", autoScaleYaxis: true, allowMouseWheelZoom: false,
                zoomedArea: { fill: { color: accent, opacity: 0.18 }, stroke: { color: accent, opacity: 0.5, width: 1 } } },
        // A zoom on one chart zooms every chart linked to it, but only the one that was dragged hears of it.
        events: { zoomed: (_, { xaxis }) => {
          reset.hidden = false;
          const ms = xaxis ? xaxis.max - xaxis.min : NaN;
          if (Number.isFinite(ms)) setTimeout(() => linked().forEach((c) => chartRetick(c, ms)), 0);
        } },
      }),
      theme: { mode: chartMode() },
      series: live.map((s) => ({ name: chartWord(s.label || title), data: chartPoints(s.points, perRun) })),
      colors: live.map((s) => s.color),
      // A value per run is joined with straight lines: a curve between them would show values nobody measured.
      stroke: { width: 2.5, curve: perRun ? "straight" : "monotoneCubic" },
      fill: { type: "gradient", gradient: { shadeIntensity: 0, opacityFrom: single ? 0.5 : 0.22, opacityTo: 0.02, stops: [0, 100] } },
      // A value per run gets a dot; a day of samples is a line.
      markers: { size: perRun ? 3 : 0, strokeWidth: 2, strokeColors: ink.card, hover: { size: 5 } },
      ...CHART_QUIET,
      grid: { borderColor: ink.rule, strokeDashArray: 3, padding: { top: -14, right: 6, bottom: -4, left: 6 },
              xaxis: { lines: { show: false } }, yaxis: { lines: { show: true } } },
      annotations: { xaxis: bands.map((b) => ({ x: b.start * 1000, x2: b.end * 1000, fillColor: b.color, opacity: 0.1,
                                                borderColor: "transparent" })) },
      xaxis: { ...chartTimeAxis(ink, span, entry.el.clientWidth),
               crosshairs: { show: true, stroke: { color: tok("--text3", "#C9D4CE"), width: 1, dashArray: 3 } } },
      yaxis: { tickAmount: 4, labels: { minWidth: 36, style: { colors: ink.label, fontSize: tok("--fs-cell", "11px") },
                                        formatter: (v) => num(v, digits) } },
      tooltip: { theme: chartMode(), shared: true, intersect: false, style: chartReadout(ink),
                 x: { formatter: (ms) => when(ms / 1000) },
                 y: { formatter: fmt, title: { formatter: (name) => (single ? "" : `${name} `) } } },
    };
  };
  const plot = chartMount("chartplot", chartRange(title, ys, fmt), build, entry);
  plot.style.height = `${height}px`;
  const latest = live.map((s) => s.points[s.points.length - 1][1]);
  return h("div", { class: "chart" },
    h("div", { class: "kv" }, h("span", { class: "muted" }, title, " ", reset),
      h("span", { class: "mono" }, chartUnit(latest.map((v) => num(v, digits)).join(" · "), unit))),
    plot,
    single ? null : h("div", { class: "chartlegend" }, live.map((s) => h("span", null, chartSwatch(s.color), s.label))));
}

/* ------------------------------------------------------------- a reading with its trend */
/** A stat (the name, the latest value) with the range's trend under it. Moving over the trend reads the value at that
 *  time back in the stat itself, the time in the name's place, so no readout covers the number. Nothing is drawn for
 *  no points; one point is a plain stat. */
function trendStat(label, points, { color = SERIES[0], unit = "", digits = 0 } = {}) {
  const pts = (points || []).filter((p) => p && Number.isFinite(p[1]));
  if (!pts.length) return null;
  const fmt = (v) => chartUnit(num(v, digits), unit);
  const name = h("span", { class: "muted small" }), value = h("b", { class: "mono" });
  const show = (p) => { name.textContent = p ? when(p[0]) : label; value.textContent = fmt((p || pts[pts.length - 1])[1]); };
  show();
  if (pts.length < 2) return h("div", { class: "stat trend" }, name, value);
  const data = chartPoints(pts, false);
  const line = chartMount("trendline", chartRange(label, pts.map((p) => p[1]), fmt), () => ({
    chart: chartBase("area", 46, { sparkline: { enabled: true } }),
    theme: { mode: chartMode() },
    series: [{ name: chartWord(label), data }],
    colors: [color], stroke: { width: 2, curve: "monotoneCubic" }, ...CHART_QUIET,
    fill: { type: "gradient", gradient: { shadeIntensity: 0, opacityFrom: 0.45, opacityTo: 0.02, stops: [0, 100] } },
    markers: { size: 0, strokeWidth: 2, strokeColors: tok("--card2", "#0F1512"), hover: { size: 4 } },
    xaxis: { type: "datetime", crosshairs: { show: false } },
    // The library's readout is only the hook that says which sample the pointer is over: it is given no text, and
    // its empty box is hidden (.trendline in style.css). A touch screen has no hover, so there it is off.
    tooltip: { enabled: !CHART_TOUCH, custom: ({ dataPointIndex }) => {
      const at = data[dataPointIndex];
      show(at && at[1] !== null ? [at[0] / 1000, at[1]] : null);
      return "";
    } },
  }));
  line.addEventListener("pointerleave", () => show());
  return h("div", { class: "stat trend" }, name, value, line);
}

/* ------------------------------------------------------------- shares and levels */
// The rows beside a donut or a ring: each value's swatch, name and number, so nothing is told by the picture alone.
const chartKeyRows = (rows) => rows.map((r) =>
  h("div", { class: "kv" }, h("span", { class: "muted" }, chartSwatch(r.color, "sw"), r.label), h("span", null, `${num(r.value)}%`)));
const chartCentre = (ink, first) => ({
  name: { show: true, offsetY: 20, fontSize: tok("--fs-label", "11.5px"), fontFamily: ink.sans, color: ink.label },
  value: { show: true, offsetY: -12, fontSize: tok("--fs-section-title", "20px"), fontFamily: ink.mono, fontWeight: 600,
           color: ink.text, formatter: (v) => `${num(v)}%` },
  total: { show: true, showAlways: true, label: chartWord(first.label), fontSize: tok("--fs-label", "11.5px"),
           fontFamily: ink.sans, color: ink.label, formatter: () => `${num(first.value)}%` },
});
const chartSays = (rows) => rows.map((r) => `${r.label} ${num(r.value)}%`).join(", ");

/** Shares of a whole: rows [{label, value, color}] in percent, largest first; the first is named in the middle.
 *  Returns the donut with its rows beside it, under `title`. */
function donut(rows, { title = null } = {}) {
  if (!rows.length) return null;
  const pie = chartMount("donut", chartSays(rows), () => {
    const ink = chartInk();
    return {
      chart: chartBase("donut", 150, { fontFamily: ink.sans }),
      theme: { mode: chartMode() },
      series: rows.map((r) => Number(r.value)), labels: rows.map((r) => chartWord(r.label)), colors: rows.map((r) => r.color),
      stroke: { width: 2, colors: [ink.card] }, ...CHART_QUIET,
      plotOptions: { pie: { expandOnClick: false, donut: { size: "74%", labels: { show: true, ...chartCentre(ink, rows[0]) } } } },
      tooltip: { theme: chartMode(), style: chartReadout(ink), fillSeriesColor: false, y: { formatter: (v) => `${num(v, 1)}%` } },
    };
  });
  return h("div", { class: "besides" }, pie,
    h("div", { class: "keyrows" }, title ? h("p", { class: "muted small m-0" }, title) : null, chartKeyRows(rows)));
}

/** Levels out of 100 as rings, outermost first: rows [{label, value, color}]; the first is named in the middle.
 *  Returns the rings with their rows beside them. */
function ring(rows) {
  if (!rows.length) return null;
  const gauge = chartMount("ring", chartSays(rows), () => {
    const ink = chartInk();
    return {
      chart: chartBase("radialBar", 170, { fontFamily: ink.sans }),       // .besides .ring in style.css
      theme: { mode: chartMode() },
      series: rows.map((r) => Math.max(0, Math.min(100, Number(r.value)))), labels: rows.map((r) => chartWord(r.label)),
      colors: rows.map((r) => r.color), stroke: { lineCap: "round" }, ...CHART_QUIET,
      grid: { padding: { top: -14, bottom: -18, left: -8, right: -8 } },
      plotOptions: { radialBar: { startAngle: -135, endAngle: 135, hollow: { size: "50%" },
                                  track: { background: tok("--sel", "#1E2924"), margin: 5 },
                                  dataLabels: chartCentre(ink, rows[0]) } },
    };
  });
  return h("div", { class: "besides" }, gauge, h("div", { class: "keyrows" }, chartKeyRows(rows)));
}

/* ------------------------------------------------------------- a stretch of time */
/** One row of blocks along a time axis: `spans` [{kind, start, end}] in seconds, `kinds` [{key, label, color}] in the
 *  order of the key under it. The axis runs `from`..`to` when given (the whole range, whatever was recorded), else
 *  from the first span to the last. Returns the bar and its key, each kind with its time from `totals` (seconds per
 *  kind; summed from the spans when not given). A time with no span stays empty. */
function timeline(spans, kinds, { from = null, to = null, totals = null, label = "What was going on" } = {}) {
  // A kind with time but no block (every one of its stretches too short to draw at this range) is still in the key.
  const used = kinds.filter((k) => spans.some((s) => s.kind === k.key) || (totals && totals[k.key] > 0));
  if (!used.length) return null;
  const a = from ?? Math.min(...spans.map((s) => s.start)), b = to ?? Math.max(...spans.map((s) => s.end));
  const sum = (key) => (totals ? totals[key] : spans.filter((s) => s.kind === key).reduce((t, s) => t + s.end - s.start, 0));
  const bar = chartMount("timeline", `${label}: ${used.map((k) => `${k.label} ${dur(sum(k.key))}`).join(", ")}`, () => {
    const ink = chartInk();
    return {
      chart: chartBase("rangeBar", 78, { fontFamily: ink.mono, foreColor: ink.label, zoom: { enabled: false } }),
      theme: { mode: chartMode() },
      plotOptions: { bar: { horizontal: true, barHeight: "64%", rangeBarGroupRows: true } },
      series: used.map((k) => ({ name: chartWord(k.label), data: spans.filter((s) => s.kind === k.key)
        .map((s) => ({ x: "Robot", y: [s.start * 1000, s.end * 1000] })) })),
      colors: used.map((k) => k.color), fill: { type: "solid", opacity: 1 }, stroke: { width: 0 }, ...CHART_QUIET,
      grid: { borderColor: ink.rule, padding: { top: -20, right: 6, bottom: -6, left: 6 },
              xaxis: { lines: { show: false } }, yaxis: { lines: { show: false } } },
      xaxis: { ...chartTimeAxis(ink, (b - a) * 1000, bar.clientWidth), min: a * 1000, max: b * 1000 },
      yaxis: { show: false },
      tooltip: { theme: chartMode(), style: chartReadout(ink), x: { format: `${CHART_DAY}, ${CHART_CLOCK}` } },
    };
  });
  return [bar, h("div", { class: "chartlegend wrap" },
    used.map((k) => h("span", null, chartSwatch(k.color, "sw"), k.label, h("b", { class: "mono" }, dur(sum(k.key))))))];
}
