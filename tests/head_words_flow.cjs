// The pages' wording and tiles by head (#134): headWords, the Runs overview, a run's page, the colour choice, the lawn
// summary and Health (its head tiles, what it asks the server for, and its redraw on a head swap), from web/app.js.
// Run by tests/test_head_words.py, which passes the head types to word as JSON. Synthetic values only.
"use strict";
const fs = require("fs");
const vm = require("vm");

const src = fs.readFileSync(require("path").join(__dirname, "..", "web", "app.js"), "utf8");
const cut = (from, to) => {
  const at = src.indexOf(from), end = src.indexOf(to, at);
  if (at < 0 || end < 0) throw new Error(`${from} not found in web/app.js`);
  return src.slice(at, end + to.length);
};
const fn = (name) => cut(`function ${name}(`, "\n}\n");

// A tree in place of the DOM; text() reads what a person would (the words and the tooltips).
const h = (tag, attrs, ...kids) => ({ tag, attrs: attrs || {}, kids: kids.flat(Infinity).filter((k) => k !== null && k !== undefined && k !== false) });
const text = (n) => (n === null || n === undefined ? "" : typeof n !== "object" ? String(n)
  : Array.isArray(n) ? n.map(text).join(" ")
  : [n.attrs && n.attrs.title, ...(n.kids || []).map(text)].filter(Boolean).join(" "));

const drawn = {}, fills = [], asked = [];
const box = {
  h, drawn, Math,
  state: { status: null, run: null, replayIndex: 0, metric: "rtk", trackColor: "rtk", selectedRun: null, healthHours: 24 },
  fill: (el, ...kids) => { drawn[el.id] = kids.flat(Infinity); fills.push(text(drawn[el.id])); },
  $: (sel) => ({ id: sel, value: null }),
  num: (v, d = 0) => (v === null || v === undefined ? "—" : Number(v).toFixed(d)),
  dur: (s) => `${Math.round(s / 60)} min`, clock: () => "9:00", when: () => "today 9:00", day: () => "Today",
  tip: (t) => h("span", { class: "tip", title: t }),
  fold: ({ summary, count }, ...body) => h("details", { class: "fold" }, h("summary", null, summary, count ?? null), ...body),
  kv: (k, v) => h("div", { class: "kv" }, k, v), card: (title, ...kids) => h("div", { class: "card" }, title, ...kids),
  cardHead: (title, ...aside) => h("div", null, title, ...aside),
  stateLine: (kind, words) => h("p", { class: `stateline ${kind}` }, words),
  chart: (title) => h("div", { class: "chart" }, title),
  // web/charts.js's other helpers (ADR 0034): a node naming what was drawn, as chart() above.
  trendStat: (label, points) => (points && points.length ? h("div", { class: "stat trend" }, label) : null),
  timeline: (spans) => (spans.length ? [h("div", { class: "timeline" }, "timeline")] : null),
  donut: (rows) => (rows.length ? h("div", { class: "besides" }, rows.map((r) => r.label)) : null),
  ring: (rows) => (rows.length ? h("div", { class: "besides" }, rows.map((r) => r.label)) : null),
  batteryColor: () => "g", tok: (name, fallback) => fallback || name,
  HEAD_COLOURS: { mower: { line: "hm" }, snow: { line: "hs" }, blower: { line: "hb" }, cover: { line: "hc" } },
  btn: (label) => h("button", null, label), colored: (c, t) => h("span", null, t),
  whyList: () => null, joinBar: () => null, playButton: () => null, runProblems: () => [],
  openRun() {}, showOnLiveMap() {}, comparePlanned() {}, fitTo() {}, togglePlay() {}, stopPlay() {}, setReplay() {},
  rtkColorExpr: null, edgeColorExpr: null, MAP: {}, MUTED: "m", EDGE: "e", GREEN: "g", CORAL: "c", AMBER: "a", OFFPLAN: "o",
  SERIES: ["s0", "s1", "s2", "s3"], PER_RUN: { perRun: true }, PROBLEM: { stuck: { color: "c", label: "Stuck" } },
  // Health's own needs: every series answers a tick later with one reading, and the server's summary is not there.
  getJSON: () => Promise.resolve(null),
  series: (metric) => { asked.push(metric); return new Promise((done) => setTimeout(() => done([[1, 30]]), 0)); },
  mono: (t) => t, rtkColor: () => "g", correctionsLate: () => false, networkCard: () => null, cfdCard: () => null, snowPrefsCard: () => null, brokerText: (b) => b,
  chargingNote: () => null, noChargeRows: () => null, titled: (n) => n, tag: (t) => h("span", null, t),
  snowReadingsSection: () => [], otaLabel: () => "Update", CORAL: "c",
  stopText: () => null, restartRow: () => null, driftText: () => null, driftRow: () => null,   // Health's restart row (#55): not what these tests check
};
vm.createContext(box);
vm.runInContext([
  fn("headName"), cut("const HEAD_KIND", "?? null) === null;\n"), cut("const RUN_KINDS", ";\n"),
  cut("const METRICS", "\n};\n"), cut("const OPT_COLS", ";\n"), cut("const kmOrM", ";\n"),
  fn("renderColourControl"), fn("lawnSummary"), fn("drawRunsOverview"), fn("pausedFor"), fn("runDuration"), fn("stat"),
  fn("replayText"), fn("runDetail"), fn("plannedSection"), cut("const SNOW_READINGS", "\n}\n"), fn("headTiles"),
  fn("runMetric"),
  cut("const healthHeadChanged", ";\n"), cut("const HEALTH_RANGE", ".doing };\n}\n"),
  cut("async function renderHealth(", "\n}\n"),
  "this.api = { HEAD_KIND, headKind, headWords, runHasBlades, renderColourControl, lawnSummary, drawRunsOverview, runDetail,",
  "             headTiles, runMetric, healthHeadChanged, renderHealth, healthActivity };",
].join("\n"), box);
const api = box.api;

// --- the words, for each head type the robot can name and for values that are no head type at all
const TYPES = JSON.parse(process.argv[2]);
const words = TYPES.map((t) => ({ type: t, kind: api.headKind(t), words: api.headWords(t) }));
const shared = {
  mows: api.headWords([5, 3, 10]), snow: api.headWords([1, 1]), both: api.headWords([5, 1]),
  mowsAndNotHeard: api.headWords([5, null, 3, undefined]), notHeard: api.headWords([null]), single: api.headWords(null),
  otherAndMow: api.headWords([7, 5]), none: api.headWords([]),
};

// --- Runs → overview: three finished runs of one head, or of two
const mow = (id, head) => ({ id, started: 1000 + id * 86400, ended: 4600 + id * 86400, head_type: head, coverage_pct: 96,
  gaps_m2: 1.5, gap_count: 1, m2_per_hour: 300, battery_used: 20, problem_spots: 1, stuck_spots: 0, energy_per_100m2: 2 });
const overview = (heads) => {
  const mows = heads.map((t, i) => mow(i + 1, t));
  const runs = mows.map((m) => ({ ...m, working_s: 3600, distance_m: 900, rtk_fixed_pct: 97, battery_start: 90, battery_end: 70,
    end_reason: "plan finished" })).concat([{ id: 99, started: 500, ended: 560, head_type: heads[0], working_s: 60,
    distance_m: 4, rtk_fixed_pct: 99, battery_start: 90, battery_end: 90, end_reason: "stopped" }]);
  const d = { mows, min_run_m: 50, totals: { mows: mows.length, hours: 3, distance_km: 2.7, covered_m2: 900, coverage_pct: 96,
    m2_per_hour: 300, energy_per_100m2: 2, rtk_fixed_pct: 97, stuck_spots: 0, last_mow: 1000, days_since: 2, days_between: 1 },
    recurring: [{ cause: "stuck", runs: 2, evidence: "stood still twice", lon: 0, lat: 0 }] };
  api.drawRunsOverview({ id: "runs" }, runs, d);
  return text(drawn.runs);
};

// --- Runs → overview's filter by kind (ADR 0028): plans, waypoint drives and Follow Me, each selection in turn
const byKind = () => {
  const one = (id, kind) => ({ id, started: 1000 + id, ended: 2000 + id, head_type: 5, working_s: 600, distance_m: 90,
    rtk_fixed_pct: 99, battery_start: 90, battery_end: 80, end_reason: `reason-${id}`, kind });
  const runs = [one(1, null), one(2, "waypoint"), one(3, "follow"), one(4, null)];
  const d = { mows: [], min_run_m: 50, totals: { mows: 0 }, recurring: [] };
  const shown = () => [1, 2, 3, 4].filter((id) => text(drawn.runs).includes(`reason-${id}`));
  const find = (n, test) => (n && typeof n === "object"
    ? (Array.isArray(n) ? [] : test(n) ? [n] : []).concat(...(Array.isArray(n) ? n : n.kids || []).map((k) => find(k, test))) : []);
  const buttons = () => find(drawn.runs, (x) => x.tag === "button" && x.attrs["aria-pressed"] !== undefined);
  box.state.runKind = null;
  api.drawRunsOverview({ id: "runs" }, runs, d);
  const out = { all: shown(), buttons: buttons().map(text) };
  for (const label of ["Plans", "Waypoint drive", "Follow me", "All"]) {
    buttons().find((b) => text(b) === label).attrs.onclick();
    out[label] = { shown: shown(), pressed: buttons().filter((b) => b.attrs["aria-pressed"] === "true").map(text) };
  }
  box.state.runKind = null;
  api.drawRunsOverview({ id: "runs" }, [one(1, null)], d);
  out.noKinds = buttons().length;
  return out;
};

// --- a run's page: the same synthetic run, driven with each head
const runPage = (head) => {
  box.state.run = {
    id: 7, info: { started: 1000, ended: 4600, working_s: 3600, head_type: head, end_reason: "plan finished", distance_m: 900,
      rtk_fixed_pct: 97, battery_start: 90, battery_end: 70 },
    fields: ["ts", "rtk_status", "sats", "battery", "halow", "blade_cur"], rows: [[1000, 4, 30, 90, -55, 2.4]],
    coverage: { deck_m: head === 1 ? 0.6 : 0.53, cell_m: 0.25, earlier_runs: [6], covered_before_m2: 40,
      areas: [{ name: "Area A", covered_m2: 300, unknown_m2: 2, uncovered_m2: 10, gap_m2: 3, gaps: [], coverage_pct_of_known: 97 }] },
    planned: { off_plan: { features: [] }, on_plan_pct: 92, plan_driven_pct: 95, planned_length_m: 800, driven_m: 900, basis: "today's map" },
    problems: { spots: [] },
  };
  api.renderColourControl();
  const out = { page: text(api.runDetail()), colours: drawn["#trackmetric"].map((o) => o.attrs.value) };
  box.state.run = null;
  return out;
};

// --- the lawn's summary on Live, and Health's tiles, by the head on the robot
const lawn = (head) => {
  box.state.status = head === undefined ? null : { robot: { head_type: head } };
  return api.lawnSummary({ state: "Dry", raining: false, dry_by: null });
};
const tiles = (head, blades) => {
  const node = api.headTiles(head, blades);
  return { cls: node.attrs.class, text: text(node) };
};
const temps = [[[1, 30], [2, 31]], [[1, 29], [2, 30]]];

// --- the colour a run opens with, after a run coloured by each metric; the map's own switch is on edge
const metrics = () => {
  box.state.trackColor = "edge";
  const out = {};
  for (const metric of ["rtk", "edge", "blade", "sats"]) {
    out[metric] = { mower: api.runMetric(metric, { head_type: 5 }), snow: api.runMetric(metric, { head_type: 1 }),
                    none: api.runMetric(metric, { head_type: 0 }), notRecorded: api.runMetric(metric, { head_type: null }) };
  }
  box.state.trackColor = "rtk";
  return out;
};

// --- Health: what it asks for and draws with each head, and its redraw on a head swap
const status = (head) => ({ activity: "docked", transport: { robot: { via: "local", connected: true, received: 1, read_requests_sent: 0 } },
  firmware: {}, robot: { head_type: head, head: head === 1 ? "Snow Blower" : head === 5 ? "Mower Pro" : "none", rtk: { status: 4, label: "RTK fixed",
  sats: 30, heading_dop: 1, rtcm_age: 1 }, halow_dbm: -60, battery: 90, battery_health: 99, voltage_v: 29, current_a: 1,
  cell_temps: [], error_code: 0 } });
const health = async (head) => {
  box.state.status = head === undefined ? null : status(head);
  asked.length = 0; fills.length = 0;
  await api.renderHealth();
  return { asked: [...asked], drawn: fills[fills.length - 1], draws: fills.length };
};
const swap = async () => {
  // A draw for the mower is under way when the snow blower is reported: the stream draws Health again, and only the
  // newer draw may reach the page. The older one finishes first here and must draw nothing.
  box.state.status = status(5); fills.length = 0;
  const first = api.renderHealth();
  box.state.view = "health";
  const after = status(1), changed = api.healthHeadChanged(after);
  box.state.status = after;
  const second = changed ? api.renderHealth() : null;
  await Promise.all([first, second]);
  const out = { changed, draws: fills.filter((f) => f !== "Loading…").length, drawn: fills[fills.length - 1],
                sameAgain: api.healthHeadChanged(status(1)), firstHeard: null, notOnHealth: null };
  box.state.healthHead = null; out.firstHeard = api.healthHeadChanged(status(5));
  box.state.view = "live"; out.notOnHealth = api.healthHeadChanged(status(5));
  return out;
};

// --- Health's activity: /api/health's spans and totals, worded and coloured by the head that did the work
const activity = () => {
  const work = (start, end, head) => ({ kind: "work", start, end, head });
  const got = api.healthActivity({
    spans: [work(0, 600, 5), { kind: "driving", start: 600, end: 700, head: 5 }, work(700, 900, 1), work(900, 1000, 2),
            work(1000, 1100, null), { kind: "charger", start: 1100, end: 2000, head: null }],
    totals: { work: 1050, driving: 100, charger: 900 },
    work_by_head: { 5: 550, 3: 50, 1: 200, 2: 100, none: 150 },
  });
  return { kinds: got.spans.map((s) => s.kind), totals: got.totals,
           bands: got.bands.map((b) => [b.start, b.end, b.color]), doing: got.doing };
};

(async () => process.stdout.write(JSON.stringify({
  activity: activity(), empty: api.healthActivity(null),
  words, shared, headKindTable: api.HEAD_KIND,
  overview: { mows: overview([5, 5, 3]), snow: overview([1, 1, 1]), both: overview([5, 1, 5]), unknown: overview([0, 7, 0]),
              mowsAndNotHeard: overview([5, null, 5]) },
  run: { mower: runPage(5), snow: runPage(1), none: runPage(0), unknown: runPage(7), notRecorded: runPage(null) },
  lawn: { mower: lawn(5), snow: lawn(1), none: lawn(0), unknown: lawn(7), notHeard: lawn(null), noStatus: lawn(undefined) },
  tiles: { mower: tiles(5, temps), snow: tiles(1, null), none: tiles(0, null), unknown: tiles(7, null),
           notHeard: tiles(null, null) },
  metrics: metrics(), byKind: byKind(),
  health: { mower: await health(5), snow: await health(1), none: await health(0), noStatus: await health(undefined) },
  swap: await swap(),
})))();
