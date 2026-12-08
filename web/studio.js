/* Map Studio (spec §7): inspect, measure, compare versions and robot backups, import/export, and edit.
   Editing is direct: pick a tool in the bar on the map, or click a shape and drag its corners. The first edit starts
   a draft on the server; the robot's map is never changed (the server refuses to write a draft).
   Loaded after app.js and ops.js; uses their helpers (h, fill, kv, card, colored, getJSON, putJSON, setSource,
   checkList, toast, state…). */
"use strict";

const KIND_COLOR = { areas: MAP.area, nogozones: MAP.nogo, novisionzones: MAP.novis, elec_fence: MAP.fence,
                     pathways: MAP.onmap, sidewalks: MAP.sidewalk, deadends: MUTED };
const KIND_ORDER = ["areas", "nogozones", "novisionzones", "elec_fence", "pathways", "sidewalks", "deadends"];
const KIND_NAME = { areas: "Areas", nogozones: "No-go zones", novisionzones: "No-vision zones", elec_fence: "Fences",
                    pathways: "Pathways", sidewalks: "Sidewalks", deadends: "Dead ends" };
const ADD_TOOLS = {
  areas: { label: "Area", noun: "area", closed: true,
           help: "Click around the edge of the area. Yarbo normally records areas by driving them, so a drawn one stays a draft." },
  nogozones: { label: "No-go", noun: "no-go zone", closed: true, help: "Click around the part the robot must stay out of." },
  novisionzones: { label: "No-vision", noun: "no-vision zone", closed: true, help: "Click around where the robot should ignore its cameras." },
  pathways: { label: "Pathway", noun: "pathway", closed: false,
              help: "Click along the route, starting inside one area and ending inside another." },
  sidewalks: { label: "Sidewalk", noun: "sidewalk", closed: false,
               help: "Click along the walk to clear. A new sidewalk is the snow blower's; patrol lines and path memory are made in the app." },
  deadends: { label: "Dead end", noun: "dead end", closed: false,
              help: "Click along the route, starting inside an area: the robot drives out along it and back the same way." },
};
const MOVABLE = new Set(["nogozones", "novisionzones"]);
const ROUTE_GREY = MAP.route;
const STUDIO_LAYERS = ["studio-overlay-fill", "studio-overlay-line", "studio-diff-fill", "studio-diff-old", "studio-diff-new",
                       "studio-sel-fill", "studio-sel-line", "studio-ghost-fill", "studio-ghost-line", "studio-work-fill",
                       "studio-work-line", "studio-work-pts", "studio-handles", "studio-hover-fill", "studio-hover-line",
                       "studio-route-line", "studio-route-transit-case", "studio-route-transit",
                       "studio-route-ends"];
// Tidy (app/tidy.py). Areas only shrink and no-go zones only grow when tidied; see BIAS_NOTE.
const TIDY_KINDS = new Set(["areas", "nogozones", "novisionzones", "pathways", "sidewalks", "deadends"]);
const LINE_KINDS = new Set(["pathways", "sidewalks", "deadends"]);
const TIDY_TOOLS = [
  ["cleanup", "Clean up", "Drop duplicate points and points that sit on a straight line"],
  ["straighten", "Straighten", "Turn wobbly edges into straight lines; real corners stay"],
  ["round", "Round", "Make a near-circle a true circle"],
  ["smooth", "Smooth", "Even out gentle curves; sharp corners stay"],
  ["square", "Square", "Make a four-cornered shape a true rectangle"],
];
const TOOL_LABEL = Object.fromEntries(TIDY_TOOLS.map(([id, label]) => [id, label]));
const BIAS_NOTE = {
  nogozones: "Tidying only ever grows a no-go zone, so it never gets closer to what it protects.",
  areas: "Tidying only ever shrinks an area, so the robot never works past where it was taught.",
  novisionzones: "Tidying only ever shrinks a no-vision zone.",
  pathways: "A pathway keeps its ends within the tolerance, so it still joins the same areas.",
  sidewalks: "A sidewalk keeps its ends within the tolerance.",
  deadends: "A dead end keeps its start within the tolerance, so it still leaves the same area.",
};
const capital = (s) => (s ? s[0].toUpperCase() + s.slice(1) : "");
function loadPref(key, fallback, ok) {
  try { const v = JSON.parse(localStorage.getItem(`yarbo.studio.${key}`)); return ok(v) ? v : fallback; } catch { return fallback; }
}
function savePref(key, v) { try { localStorage.setItem(`yarbo.studio.${key}`, JSON.stringify(v)); } catch { /* per-browser nicety only */ } }

const studio = {
  data: null,        // GET /api/studio
  current: null,     // the robot's map as GeoJSON
  draft: null,       // GET /api/studio/draft, or null
  compare: null,     // GET /api/studio/diff
  sel: null,         // { kind, id }
  edit: null,        // { kind, id, closed, coords } of the selected shape, while its handles are shown
  mode: "select",    // "select" | "measure" | "add:<kind>"
  work: null,        // state of the measure/add tool
  busy: false,       // an edit is on its way to the server
  overlay: null,
  overlayOn: true,
  tol: loadPref("tol", 10, (v) => Number.isFinite(v) && v >= 2 && v <= 30),   // tidy tolerance, cm
  tidy: null,        // { key, tool, loading, result } while a tidy preview is shown
  review: null,      // { tol, rows, picked } of the whole-map review
  shapeMode: "points",                                                    // add tools: points | circle | rectangle
  tidyOnFinish: loadPref("tidyOnFinish", false, (v) => typeof v === "boolean"),
  pw: null,          // { id, loading, data, error, edits, saving } for the selected pathway's mow settings
  pwUndo: {},        // "kind:id" -> the values from before the last settings save there
  advanced: loadPref("advanced", false, (v) => typeof v === "boolean"),   // mow settings: Fine control (finer steps, every value)
  appAdvOpen: loadPref("appAdvOpen", true, (v) => typeof v === "boolean"), // the app's "Advanced settings" section unfolded
  headTab: null,     // the settings tab picked (a head label: 3 mow, 2 blow, 1 snow, 4 Smart Cover); null follows the head
  snow: null,        // { kind, id, loading, data, error }: the selected feature's snow settings (read only)
  route: null,       // { id, source, route, points, length_m, total_time_s } of a route preview on the map
  routeBusy: false,
  pts: new Set(),    // corners of the selected shape picked for nudging (indexes into edit.coords)
  nudgeCm: loadPref("nudgeCm", 5, (v) => Number.isFinite(v) && v >= 0.5 && v <= 100),   // one nudge, cm
  pickFrom: null,    // [lon, lat] of the first picked corner when it was picked: "Moved" is measured from it
  nudgeTimer: null,  // nudges are sent as one draft edit once they pause
};
function setTol(cm) { studio.tol = Math.max(2, Math.min(30, Math.round(cm))); savePref("tol", studio.tol); }

// Lengths and areas in the panel's one unit system (Settings → Lawn conditions → Units, sent with /api/studio): m and
// m², or ft and ft² for "us". The mow settings come from the server already in it (app/areasettings.py in_units).
const usUnits = () => studio.data?.units === "us";
const fmtM2 = (v) => (v == null ? "—" : usUnits() ? `${Math.round(v / 0.09290304).toLocaleString()} ft²`
  : `${Math.round(v).toLocaleString()} m²`);
const fmtM = (v) => {
  if (v == null) return "—";
  const us = usUnits(), x = us ? v / 0.3048 : v;
  return `${x < 10 ? x.toFixed(us ? 1 : 2) : Math.round(x).toLocaleString()} ${us ? "ft" : "m"}`;
};
const fmtKm = (m) => (usUnits() ? `${(m / 1609.344).toFixed(1)} mi` : `${(m / 1000).toFixed(1)} km`);
const featName = (f) => f.name || `${(f.label || f.kind).toLowerCase()} ${f.id}`;
const keyOf = (o) => `${o.kind}:${o.id}`;
const changeCount = () => (studio.draft ? studio.draft.diff.added.length + studio.draft.diff.removed.length + studio.draft.diff.changed.length : 0);

/* ------------------------------------------------------------- geometry */
function lonlatToM(ring) {   // [[lon, lat]] -> metres around the first point
  if (!ring.length) return [];
  const [lon0, lat0] = ring[0], kx = 111320 * Math.cos(lat0 * Math.PI / 180), ky = 110540;
  return ring.map(([lon, lat]) => [(lon - lon0) * kx, (lat - lat0) * ky]);
}
function lengthM(coords, closed) {
  const p = lonlatToM(coords);
  let d = 0;
  for (let i = 1; i < p.length + (closed ? 1 : 0); i++) {
    const a = p[i - 1], b = p[i % p.length];
    d += Math.hypot(b[0] - a[0], b[1] - a[1]);
  }
  return d;
}
function areaM2(coords) {
  const p = lonlatToM(coords);
  let a = 0;
  for (let i = 0; i < p.length; i++) { const [x1, y1] = p[i], [x2, y2] = p[(i + 1) % p.length]; a += x1 * y2 - x2 * y1; }
  return Math.abs(a) / 2;
}
function inRing([x, y], ring) {
  let inside = false;
  for (let i = 0, j = ring.length - 1; i < ring.length; j = i++) {
    const [xi, yi] = ring[i], [xj, yj] = ring[j];
    if ((yi > y) !== (yj > y) && x < xi + (y - yi) * (xj - xi) / (yj - yi)) inside = !inside;
  }
  return inside;
}
function pxToSegment(p, a, b) {
  const dx = b.x - a.x, dy = b.y - a.y, len = dx * dx + dy * dy;
  const t = len ? Math.max(0, Math.min(1, ((p.x - a.x) * dx + (p.y - a.y) * dy) / len)) : 0;
  return Math.hypot(p.x - (a.x + t * dx), p.y - (a.y + t * dy));
}
function coordsOf(f) {    // a feature's outline without the closing point
  const g = f.geometry;
  if (g.type === "Polygon") return g.coordinates[0].slice(0, -1);
  if (g.type === "LineString") return g.coordinates.slice();
  return [g.coordinates];
}
function studioFit(coords) {
  if (!coords.length) return;
  const b = coords.reduce((acc, [x, y]) => [Math.min(acc[0], x), Math.min(acc[1], y), Math.max(acc[2], x), Math.max(acc[3], y)],
                          [Infinity, Infinity, -Infinity, -Infinity]);
  state.map.fitBounds([[b[0], b[1]], [b[2], b[3]]], { padding: 90, maxZoom: 21, duration: 400 }, REVEAL);
}

/* --------------------------------------------------------------- map setup */
function studioMapInit() {
  const map = state.map;
  for (const id of ["studio-overlay", "studio-diff", "studio-sel", "studio-ghost", "studio-work", "studio-handles", "studio-hover"]) map.addSource(id, { type: "geojson", data: EMPTY });
  const poly = ["==", ["geometry-type"], "Polygon"];
  map.addLayer({ id: "studio-overlay-fill", type: "fill", source: "studio-overlay", filter: poly, paint: { "fill-color": MAP.onmap, "fill-opacity": 0.06 } });
  map.addLayer({ id: "studio-overlay-line", type: "line", source: "studio-overlay", paint: { "line-color": MAP.onmap, "line-width": 1.5, "line-dasharray": [1, 1.5] } });
  map.addLayer({ id: "studio-diff-fill", type: "fill", source: "studio-diff", filter: ["all", poly, ["in", ["get", "status"], ["literal", ["added", "new", "removed"]]]],
                 paint: { "fill-color": ["match", ["get", "status"], "removed", CORAL, "added", GREEN, AMBER], "fill-opacity": 0.18 } });
  map.addLayer({ id: "studio-diff-old", type: "line", source: "studio-diff", filter: ["in", ["get", "status"], ["literal", ["removed", "old"]]],
                 paint: { "line-color": CORAL, "line-width": 2.5, "line-dasharray": [2, 1.5] } });
  map.addLayer({ id: "studio-diff-new", type: "line", source: "studio-diff", filter: ["in", ["get", "status"], ["literal", ["added", "new"]]],
                 paint: { "line-color": ["match", ["get", "status"], "added", GREEN, AMBER], "line-width": 3 } });
  map.addLayer({ id: "studio-hover-fill", type: "fill", source: "studio-hover", filter: poly, paint: { "fill-color": MAP.edit, "fill-opacity": 0.18 } });
  map.addLayer({ id: "studio-hover-line", type: "line", source: "studio-hover", layout: { "line-join": "round", "line-cap": "round" },
                 paint: { "line-color": MAP.edit, "line-width": 7, "line-opacity": 0.75 } });
  map.addLayer({ id: "studio-sel-fill", type: "fill", source: "studio-sel", filter: poly, paint: { "fill-color": MAP.edit, "fill-opacity": 0.14 } });
  map.addLayer({ id: "studio-sel-line", type: "line", source: "studio-sel", layout: { "line-join": "round" },
                 paint: { "line-color": MAP.edit, "line-width": 3.5 } });
  // The route preview (an area's or a whole plan's): a solid grey line over the shapes, like the app's, with a sky blue
  // dot where it starts and an amber one where it ends. A plan's driving between areas is the same grey, dashed on a
  // dark casing: it mostly follows the pathways, whose own centre line is a thin pale dash.
  map.addSource("studio-route", { type: "geojson", data: EMPTY });
  map.addSource("studio-route-ends", { type: "geojson", data: EMPTY });
  const routeWidth = ["interpolate", ["linear"], ["zoom"], 15, 1, 18, 1.6, 20, 2.5, 22, 4];
  const transit = ["==", ["get", "transit"], true];
  map.addLayer({ id: "studio-route-line", type: "line", source: "studio-route", filter: ["!", transit],
                 layout: { "line-join": "round", "line-cap": "round" },
                 paint: { "line-color": ROUTE_GREY, "line-opacity": 0.95, "line-width": routeWidth } });
  map.addLayer({ id: "studio-route-transit-case", type: "line", source: "studio-route", filter: transit,
                 layout: { "line-join": "round", "line-cap": "round" },
                 paint: { "line-color": MAP.ink, "line-opacity": 0.85,
                          "line-width": ["interpolate", ["linear"], ["zoom"], 15, 3, 18, 4.5, 20, 6, 22, 9] } });
  map.addLayer({ id: "studio-route-transit", type: "line", source: "studio-route", filter: transit,
                 layout: { "line-join": "round", "line-cap": "butt" },
                 paint: { "line-color": ROUTE_GREY, "line-dasharray": [2, 1.5],
                          "line-width": ["interpolate", ["linear"], ["zoom"], 15, 1.5, 18, 2.5, 20, 3.5, 22, 6] } });
  map.addLayer({ id: "studio-route-ends", type: "circle", source: "studio-route-ends",
                 paint: { "circle-radius": 6, "circle-color": ["match", ["get", "end"], "start", SKY, AMBER],
                          "circle-stroke-color": MAP.ink, "circle-stroke-width": 2 } });
  map.addLayer({ id: "studio-ghost-fill", type: "fill", source: "studio-ghost", filter: poly, paint: { "fill-color": MAP.edit, "fill-opacity": 0.12 } });
  map.addLayer({ id: "studio-ghost-line", type: "line", source: "studio-ghost", layout: { "line-join": "round" },
                 paint: { "line-color": MAP.edit, "line-width": 2.5, "line-dasharray": [2, 1.2] } });
  map.addLayer({ id: "studio-work-fill", type: "fill", source: "studio-work", filter: poly, paint: { "fill-color": MAP.edit, "fill-opacity": 0.2 } });
  map.addLayer({ id: "studio-work-line", type: "line", source: "studio-work", filter: ["!=", ["geometry-type"], "Point"], paint: { "line-color": MAP.edit, "line-width": 2.5 } });
  map.addLayer({ id: "studio-work-pts", type: "circle", source: "studio-work", filter: ["==", ["geometry-type"], "Point"],
                 paint: { "circle-radius": ["case", ["boolean", ["get", "first"], false], 8, ["boolean", ["get", "snap"], false], 6, 5],
                          "circle-color": ["case", ["boolean", ["get", "snap"], false], MAP.edit, MAP.onmap],
                          "circle-stroke-color": ["case", ["boolean", ["get", "snap"], false], MAP.onmap, MAP.edit], "circle-stroke-width": 2 } });
  map.addLayer({ id: "studio-handles", type: "circle", source: "studio-handles",
                 layout: { "circle-sort-key": ["case", ["boolean", ["get", "picked"], false], 2, ["==", ["get", "role"], "vertex"], 1, 0] },   // picked corners on top, midpoints under
                 paint: { "circle-radius": ["case", ["boolean", ["get", "picked"], false], 7.5, ["==", ["get", "role"], "vertex"], 6, 4.5],
                          "circle-color": ["case", ["boolean", ["get", "picked"], false], MAP.edit, ["==", ["get", "role"], "vertex"], MAP.onmap, MAP.ink],
                          "circle-opacity": ["case", ["==", ["get", "role"], "vertex"], 1, 0.8],
                          // a midpoint (add a corner) is a dark dot ringed in the edit colour; corners are ringed in ink
                          "circle-stroke-color": ["case", ["==", ["get", "role"], "mid"], MAP.edit, MAP.ink],
                          "circle-stroke-width": ["case", ["==", ["get", "role"], "vertex"], 2, ["==", ["get", "role"], "mid"], 1.5, 1] } });

  if (state.view === "studio") map.boxZoom.disable();   // a page opened on Studio: Shift-drag picks corners, not zooms
  map.on("click", onStudioClick);
  map.on("mousedown", (e) => onStudioMouseDown(e, "mouse"));
  map.on("touchstart", onStudioTouchStart);
  map.on("contextmenu", "studio-handles", onHandleRightClick);
  map.on("mousemove", onStudioHover);
  document.addEventListener("keydown", onStudioKey);
  setStudioLayers(state.view === "studio");
  syncStudioMap();  // the panel may have loaded its data before the map finished loading
  const shown = studio.route?.route ? [studio.route.route] : studio.plans?.route?.route.features;   // and a route preview
  if (shown) showRoute(shown, false);
}

function setStudioLayers(on) {
  const map = state.map;
  if (!map) return;
  for (const id of STUDIO_LAYERS) if (map.getLayer(id)) map.setLayoutProperty(id, "visibility", on ? "visible" : "none");
  if (on && !studio.overlayOn) for (const id of ["studio-overlay-fill", "studio-overlay-line"]) map.setLayoutProperty(id, "visibility", "none");
}

function studioViewChanged(name) {
  const bar = $(".studiobar");
  if (state.map) state.map.boxZoom[name === "studio" ? "disable" : "enable"]();   // Shift-drag picks corners in Studio
  if (name === "studio") {
    setStudioLayers(true);
    applyLayerVisibility();          // camera coverage off unless the Cameras tool asks; the run layers step aside
    if (!bar && $(".mapwrap")) $(".mapwrap").append(h("div", { class: "studiobar", role: "toolbar", "aria-label": "Map editing" }));
    renderStudio();
  } else {
    flushNudge();
    setMode("select");
    selectFeature(null);
    setStudioLayers(false);
    applyLayerVisibility();
    bar?.remove();
    $(".studiopanel")?.remove();
  }
}

/* ----------------------------------------------------------- data + map sync */
async function loadStudio() {
  const [d, cur, ov] = await Promise.all([getJSON("/api/studio"), getJSON("/api/studio/geojson?ref=current").catch(() => EMPTY),
                                          getJSON("/api/studio/overlay").catch(() => EMPTY)]);
  studio.data = d;
  studio.current = cur;
  studio.overlay = ov;
  studio.draft = d.draft ? await getJSON("/api/studio/draft").catch(() => null) : null;
  studio.appEdit = (await getJSON("/api/studio/app-edit").catch(() => ({}))).session || null;
  pollAppEdit();
}

const activeGeo = () => (studio.draft ? studio.draft.geojson : studio.current) || EMPTY;
const activeFeatures = () => (studio.draft ? studio.draft.features : studio.data?.features) || [];
const findGeo = (sel) => sel && activeGeo().features.find((f) => f.properties.kind === sel.kind && f.properties.id === sel.id);
const findRow = (sel) => sel && activeFeatures().find((f) => f.kind === sel.kind && f.id === sel.id);
const editable = (sel) => !!sel && !!KIND_COLOR[sel.kind] && sel.kind !== "elec_fence";

// Hovering (or tabbing to) a row in the shape list lights that shape up on the map.
function hoverShape(f) {
  const g = f && findGeo(f);
  setSource("studio-hover", g ? { type: "FeatureCollection", features: [g] } : EMPTY);
}

// What a pathway joins, by area name. The robot links each end to the area it sits in; an end in no area is the dock
// when a charging point is within 3 m of it, otherwise a pathway's shows amber (a route through it can fail, e.g.
// WP005). A walkway ending outside the areas is normal.
function pathJoins(row) {
  const names = Object.fromEntries(activeFeatures().filter((f) => f.kind === "areas").map((f) => [f.id, f.name || `area ${f.id}`]));
  const g = findGeo(row), cs = g ? coordsOf(g) : [];
  const docks = ((state.mapData && state.mapData.geojson.features) || [])
    .filter((f) => f.properties.kind === "charging" && f.geometry.type === "Point").map((f) => f.geometry.coordinates);
  const end = (id, p) => (id > 0 ? names[id] || `area ${id}`
    : p && docks.some((d) => metres(p, d) < 3) ? "dock" : row.kind === "pathways" ? colored(AMBER, "no area") : "outside the areas");
  return [end(row.start_id, cs[0]), " → ", end(row.end_id, cs[cs.length - 1])];
}

function syncStudioMap() {
  if (!state.map || !state.map.getSource("studio-diff")) return;
  setSource("studio-overlay", studio.overlay || EMPTY);
  setSource("studio-diff", studio.compare ? studio.compare.overlay : studio.draft ? studio.draft.overlay : EMPTY);
  drawSelection();
}

// The selected shape with its handles: white corners to drag, dark midpoints ringed in the edit colour to add a corner.
function drawSelection() {
  if (!state.map || !state.map.getSource("studio-sel")) return;
  const e = studio.edit;
  if (!e) {
    setSource("studio-sel", EMPTY);
    setSource("studio-handles", EMPTY);
    drawNudgePanel();
    return;
  }
  const c = e.coords, n = c.length;
  const outline = e.closed ? { type: "Polygon", coordinates: [[...c, c[0]]] } : { type: "LineString", coordinates: c };
  setSource("studio-sel", { type: "FeatureCollection", features: [{ type: "Feature", properties: {}, geometry: outline }] });
  const feats = c.map((p, i) => ({ type: "Feature", properties: { role: "vertex", idx: i, picked: studio.pts.has(i) }, geometry: { type: "Point", coordinates: p } }));
  for (let i = 0; i < n - (e.closed ? 0 : 1); i++) {
    const a = c[i], b = c[(i + 1) % n];
    feats.push({ type: "Feature", properties: { role: "mid", idx: i + 1 }, geometry: { type: "Point", coordinates: [(a[0] + b[0]) / 2, (a[1] + b[1]) / 2] } });
  }
  setSource("studio-handles", { type: "FeatureCollection", features: e.locked ? [] : feats });
  drawNudgePanel();
}

// quiet: highlight on the map only, leaving the panel as it is (typing in it must not be interrupted).
function selectFeature(sel, zoom, quiet = false) {
  if (studio.tidy && (!sel || keyOf(sel) !== studio.tidy.key)) clearTidy();
  forgetSnow(sel);
  if (studio.cover && (!sel || sel.kind !== studio.cover.kind || sel.id !== studio.cover.id)) studio.cover = null;
  if (!sel || !studio.sel || keyOf(sel) !== keyOf(studio.sel)) { flushNudge(); clearPicks(); }
  if (!sel || !studio.areaDel || sel.kind !== "areas" || sel.id !== studio.areaDel.id) studio.areaDel = null;
  if (sel) studio.areaDone = null;
  studio.sel = sel;
  const f = findGeo(sel);
  studio.edit = f && editable(sel)
    ? { kind: sel.kind, id: sel.id, closed: f.geometry.type === "Polygon", coords: coordsOf(f), locked: !!studio.compare }
    : null;
  drawSelection();
  if (!quiet) { renderStudioPanel(); renderBar(); }
  if (f && zoom) studioFit(coordsOf(f));
}

function refreshSelection() {   // after the draft changed: re-read the selected shape from it
  if (!studio.sel) return;
  if (!findGeo(studio.sel)) { selectFeature(null); return; }
  const f = findGeo(studio.sel);
  // Nudges still waiting to be sent are newer than the draft: keep them on screen.
  if (studio.edit && !studio.nudgeTimer) {
    const next = coordsOf(f);
    if (next.length !== studio.edit.coords.length) clearPicks();   // corners added or removed: the picks no longer match
    studio.edit.coords = next;
  }
  drawSelection();
}

function pickFeature(lngLat) {
  const map = state.map, p = map.project(lngLat), pt = [lngLat.lng, lngLat.lat];
  let best = null;
  for (const f of activeGeo().features) {
    const g = f.geometry, kind = f.properties.kind;
    if (!KIND_COLOR[kind]) continue;
    if (g.type === "LineString") {
      const pts = g.coordinates.map((c) => map.project(c));
      const d = Math.min(...pts.slice(1).map((b, i) => pxToSegment(p, pts[i], b)));
      if (d <= 8 && (!best || best.rank > 0 || d < best.d)) best = { f, rank: 0, d };
    } else if (g.type === "Polygon" && inRing(pt, g.coordinates[0])) {
      const area = f.properties.area_m2 ?? Infinity;
      if (!best || (best.rank === 1 && area < best.area)) best = { f, rank: 1, area };
    }
  }
  return best && { kind: best.f.properties.kind, id: best.f.properties.id };
}

/* The corner and midpoint handles under a point, nearest first. A finger covers more than a pointer, so a touch looks
   `pad` px around it (TOUCH_PAD). */
const TOUCH_PAD = 14;
function handlesAt(point, pad = 0) {
  const map = state.map;
  if (!map.getLayer("studio-handles")) return [];
  const at = pad ? [[point.x - pad, point.y - pad], [point.x + pad, point.y + pad]] : point;
  const hits = map.queryRenderedFeatures(at, { layers: ["studio-handles"] });
  if (!pad) return hits;
  const away = (f) => { const q = map.project(f.geometry.coordinates); return Math.hypot(q.x - point.x, q.y - point.y); };
  return hits.map((f) => [away(f), f]).sort((a, b) => a[0] - b[0]).map(([, f]) => f);
}

function onStudioClick(e) {
  if (state.view !== "studio" || studio.mode !== "select") return;
  // A touch on a handle was dealt with on touchend; the tap's click that follows must not select (or drop) a shape.
  if (studio.touchedAt && Date.now() - studio.touchedAt < 700) return;
  if (handlesAt(e.point).length) return;   // corner and midpoint presses are handled on mousedown
  const picked = pickFeature(e.lngLat);
  if (picked) setStudioTab("yard", true);
  selectFeature(picked, false);
}

function onStudioHover(e) {
  if (state.view !== "studio" || studio.mode !== "select" || studio.dragging) return;
  const canvas = state.map.getCanvas();
  if (handlesAt(e.point).length) canvas.style.cursor = "grab";
  else if (studio.edit && MOVABLE.has(studio.edit.kind) && studio.edit.closed && inRing([e.lngLat.lng, e.lngLat.lat], studio.edit.coords)) canvas.style.cursor = "move";
  else canvas.style.cursor = pickFeature(e.lngLat) ? "pointer" : "";
}

/* ----------------------------------------------------- dragging: corners, midpoints, whole zones
   By mouse or by touch (one finger; two fingers still pinch the map). A tap on a corner with a finger picks it (as
   Shift-click does with a mouse), which brings up the panel that moves it by steps and deletes it. */
const PRESS = { mouse: { move: "mousemove", end: ["mouseup"] }, touch: { move: "touchmove", end: ["touchend", "touchcancel"] } };
const oneFinger = (e) => !e.originalEvent || !e.originalEvent.touches || e.originalEvent.touches.length <= 1;

function onStudioTouchStart(e) {
  if (oneFinger(e)) onStudioMouseDown(e, "touch");
}

function onStudioMouseDown(e, how = "mouse") {
  if (state.view !== "studio" || studio.mode !== "select" || !studio.edit || studio.edit.locked || studio.busy) return;
  if (how === "mouse" && e.originalEvent && e.originalEvent.button !== 0) return;
  if (how === "mouse" && e.originalEvent && e.originalEvent.shiftKey) { pickCornersBox(e); return; }
  const w = studio.edit, hits = handlesAt(e.point, how === "touch" ? TOUCH_PAD : 0);
  // Only the nearest handle is taken (a finger's reach can hold a corner and the midpoint beside it).
  const top = hits[0], role = top && top.properties.role;
  const v = role === "vertex" ? top : null, m = role === "mid" ? top : null;
  const inside = MOVABLE.has(w.kind) && w.closed && inRing([e.lngLat.lng, e.lngLat.lat], w.coords);
  if (!v && !m && !inside) return;          // anywhere else the map pans as usual
  e.preventDefault();
  const map = state.map, start = [e.lngLat.lng, e.lngLat.lat], orig = w.coords.map((c) => c.slice());
  const startPt = e.point;
  let move;
  let changed = false;
  // A click that wobbles a few pixels is a click, not a drag: nothing changes until the pointer really moves.
  const wobble = (ev) => !changed && Math.hypot(ev.point.x - startPt.x, ev.point.y - startPt.y) < 5;
  if (v || m) {
    const idx = (v || m).properties.idx;
    let added = false;
    // A midpoint becomes a new corner: at once with the mouse, as before; with a finger only once it really moves,
    // so a finger resting near a midpoint adds nothing.
    const addCorner = () => {
      const a = w.coords[idx - 1], b = w.coords[idx % w.coords.length];
      w.coords.splice(idx, 0, [(a[0] + b[0]) / 2, (a[1] + b[1]) / 2]);
      added = changed = true;
    };
    if (m && how === "mouse") { addCorner(); drawSelection(); }
    move = (ev) => {
      if (wobble(ev)) return;
      if (m && !added) addCorner();
      changed = true;
      w.coords[idx] = [ev.lngLat.lng, ev.lngLat.lat];
      drawSelection();
    };
  } else {
    move = (ev) => {
      if (wobble(ev)) return;
      changed = true;
      const dx = ev.lngLat.lng - start[0], dy = ev.lngLat.lat - start[1];
      w.coords = orig.map(([x, y]) => [x + dx, y + dy]);
      drawSelection();
    };
  }
  const ev = PRESS[how], follow = (x) => { if (oneFinger(x)) move(x); };
  studio.dragging = true;
  map.dragPan.disable();
  map.getCanvas().style.cursor = "grabbing";
  map.on(ev.move, follow);
  const end = () => {
    for (const name of ev.end) map.off(name, end);
    map.off(ev.move, follow);
    map.dragPan.enable();
    studio.dragging = false;
    map.getCanvas().style.cursor = "";
    if (how === "touch" && (v || m)) studio.touchedAt = Date.now();
    if (!changed) {
      if (how === "touch" && v) togglePick(v.properties.idx);     // a tap on a corner, not a drag
      return;
    }
    if (m) clearPicks();          // a new corner shifts the indexes after it
    flushNudge();
    draftEdit({ op: "shape", kind: w.kind, id: w.id, coords: w.coords });
  };
  for (const name of ev.end) map.on(name, end);
}

// Pick a corner, or drop it from the picks (Shift-click with a mouse, a tap with a finger).
function togglePick(i) {
  flushNudge();
  if (studio.pts.has(i)) studio.pts.delete(i); else studio.pts.add(i);
  markPickOrigin();
  drawSelection();
}

/* Delete corners: the picked ones (the nudge panel's Delete), or the one right-clicked. A shape keeps at least 3
   corners and a path 2; one edit, so one Undo puts them back. */
function deleteCorners(idxs) {
  const w = studio.edit;
  if (!w || w.locked || !idxs.length) return;
  const min = w.closed ? 3 : 2;
  if (w.coords.length - idxs.length < min) {
    toast(`A ${w.closed ? "shape" : "path"} needs at least ${min} corners.`);
    return;
  }
  flushNudge();
  clearPicks();
  const gone = new Set(idxs);
  w.coords = w.coords.filter((_, i) => !gone.has(i));
  drawSelection();
  draftEdit({ op: "shape", kind: w.kind, id: w.id, coords: w.coords });
}

function onHandleRightClick(e) {
  const f = e.features?.find((x) => x.properties.role === "vertex");
  const w = studio.edit;
  if (state.view !== "studio" || studio.mode !== "select" || !w || !f) return;
  e.preventDefault();
  deleteCorners([f.properties.idx]);
}

/* ------------------------------------------------- picking corners and nudging them
   With a shape selected, Shift-drag a box to pick the corners inside it (Ctrl+Shift adds to the picks), or
   Shift-click a corner (tap it, on a touch screen) to add or drop it. The picked corners then move together by a set step (0.5 cm and up) with
   the arrow keys or the panel's arrows, north / south / east / west. Nudges that follow each other quickly are sent
   as one draft edit, so one Undo takes back a burst of them. */
const ARROWS = { ArrowUp: [0, 1], ArrowDown: [0, -1], ArrowLeft: [-1, 0], ArrowRight: [1, 0] };
const NUDGE_STEPS = [1, 2, 5, 10, 25];

function clearPicks() {
  studio.pts = new Set();
  studio.pickFrom = null;
}

// Start measuring "Moved" again from where the picked corners are now.
function markPickOrigin() {
  const w = studio.edit, i = Math.min(...studio.pts);
  studio.pickFrom = w && Number.isFinite(i) && w.coords[i] ? { i, at: w.coords[i].slice() } : null;
}

function pickCornersBox(e) {
  const w = studio.edit;
  if (!w || w.locked) return;
  e.preventDefault();
  const map = state.map, wrap = $(".mapwrap"), a = e.point, add = e.originalEvent.ctrlKey || e.originalEvent.metaKey;
  const box = h("div", { class: "pickbox" });
  wrap.append(box);
  let b = a;
  const draw = () => Object.assign(box.style, { left: `${Math.min(a.x, b.x)}px`, top: `${Math.min(a.y, b.y)}px`,
                                               width: `${Math.abs(b.x - a.x)}px`, height: `${Math.abs(b.y - a.y)}px` });
  draw();
  const move = (ev) => { b = ev.point; draw(); };
  studio.dragging = true;
  map.dragPan.disable();
  map.on("mousemove", move);
  map.once("mouseup", () => {
    map.off("mousemove", move);
    map.dragPan.enable();
    studio.dragging = false;
    box.remove();
    flushNudge();
    if (Math.hypot(b.x - a.x, b.y - a.y) < 5) {   // a Shift-click: add or drop the corner under it
      const v = handlesAt(a).find((x) => x.properties.role === "vertex");
      if (!v) return;
      togglePick(v.properties.idx);
      return;
    } else {
      const [x0, x1] = [Math.min(a.x, b.x), Math.max(a.x, b.x)], [y0, y1] = [Math.min(a.y, b.y), Math.max(a.y, b.y)];
      const inside = w.coords.map((c, i) => [map.project(c), i])
        .filter(([p]) => p.x >= x0 && p.x <= x1 && p.y >= y0 && p.y <= y1).map(([, i]) => i);
      if (!add) studio.pts = new Set();
      for (const i of inside) studio.pts.add(i);
      if (!inside.length && !add) toast("No corners of the selected shape in that box.");
    }
    markPickOrigin();
    drawSelection();
  });
}

// Move the picked corners by one step: x east (+) / west (-), y north (+) / south (-).
function nudgePicked(x, y) {
  const w = studio.edit;
  if (!w || w.locked || !studio.pts.size) return;
  const m = studio.nudgeCm / 100, lat = w.coords[0][1];
  const dLon = (x * m) / (M_LAT * Math.cos((lat * Math.PI) / 180)), dLat = (y * m) / M_LAT;
  for (const i of studio.pts) if (w.coords[i]) w.coords[i] = [w.coords[i][0] + dLon, w.coords[i][1] + dLat];
  drawSelection();
  clearTimeout(studio.nudgeTimer);
  studio.nudgeTimer = setTimeout(flushNudge, 700);
}

// Send nudges still waiting (after a pause, before another edit, on leaving the shape or Studio).
function flushNudge() {
  if (!studio.nudgeTimer) return;
  clearTimeout(studio.nudgeTimer);
  studio.nudgeTimer = null;
  const w = studio.edit;
  if (w) draftEdit({ op: "shape", kind: w.kind, id: w.id, coords: w.coords.map((c) => c.slice()) });
}

function setNudgeCm(v) {
  if (!Number.isFinite(v)) return;
  studio.nudgeCm = Math.max(0.5, Math.min(100, Math.round(v * 2) / 2));
  savePref("nudgeCm", studio.nudgeCm);
  drawNudgePanel(true);
}

const fmtCm = (m) => `${Math.round(Math.abs(m) * 1000) / 10} cm`;
function movedText() {
  const o = studio.pickFrom, w = studio.edit, now = o && w && w.coords[o.i], parts = [];
  if (!now) return "Not moved yet";
  const n = (now[1] - o.at[1]) * M_LAT, e = (now[0] - o.at[0]) * M_LAT * Math.cos((o.at[1] * Math.PI) / 180);
  if (Math.abs(n) >= 0.0005) parts.push(`${fmtCm(n)} ${n > 0 ? "north" : "south"}`);
  if (Math.abs(e) >= 0.0005) parts.push(`${fmtCm(e)} ${e > 0 ? "east" : "west"}`);
  return parts.length ? `Moved ${parts.join(", ")}` : "Not moved yet";
}

/* The panel while corners are picked: how many, the arrows, the step, and how far they have moved. Rebuilt only when
   one of those changes, so a drag elsewhere does not redraw it on every frame. The map's own arrow-key panning is off
   while it is up, so the arrow keys move corners instead. */
function drawNudgePanel(force = false) {
  const w = studio.edit, on = !!(w && !w.locked && studio.pts.size && studio.mode === "select" && state.view === "studio");
  const kb = state.map && state.map.keyboard;
  if (kb && state.view === "studio") kb[on ? "disable" : "enable"]();
  const cur = $(".nudgepanel");
  if (!on) { cur?.remove(); studio.nudgeSig = null; return; }
  const sig = `${keyOf(w)}|${studio.pts.size}|${studio.nudgeCm}|${movedText()}|${w.coords.length}`;
  if (cur && !force && studio.nudgeSig === sig) return;
  studio.nudgeSig = sig;
  const row = findRow(studio.sel), n = studio.pts.size, step = studio.nudgeCm;
  const arrow = (x, y, label, glyph) => h("button", { type: "button", class: "btn nudgebtn", title: `Move ${label} ${step} cm`,
    "aria-label": `Move ${label} ${step} cm`, onclick: () => nudgePicked(x, y) }, glyph);
  const el = h("div", { class: "alignpanel studiopanel nudgepanel", role: "dialog", "aria-label": "Move picked corners" },
    h("p", { class: "label" }, `${n} corner${n === 1 ? "" : "s"} picked`, row ? h("span", { class: "muted" }, ` · ${featName(row)}`) : null),
    h("div", { class: "nudgepad" },
      h("span"), arrow(0, 1, "north", "↑"), h("span"),
      arrow(-1, 0, "west", "←"), h("span", { class: "nudgestep mono" }, `${step} cm`), arrow(1, 0, "east", "→"),
      h("span"), arrow(0, -1, "south", "↓"), h("span")),
    h("div", { class: "row gap nudgesteps" },
      h("span", { class: "muted small" }, "Step"),
      NUDGE_STEPS.map((c) => h("button", { type: "button", class: `btn slim${c === step ? " on" : ""}`, onclick: () => setNudgeCm(c) }, `${c}`)),
      h("input", { class: "field nudgecm", type: "number", min: 0.5, max: 100, step: 0.5, value: step, "aria-label": "Step in centimetres",
                   onchange: (e) => setNudgeCm(parseFloat(e.target.value)) }),
      h("span", { class: "muted small" }, "cm")),
    h("p", { class: "small" }, movedText()),
    h("div", { class: "row gap wrap" },
      btn("Pick all corners", () => { flushNudge(); w.coords.forEach((_, i) => studio.pts.add(i)); markPickOrigin(); drawSelection(); },
          "btn slim", { "data-key": "nudge-all" }),
      btn(n === 1 ? "Delete corner" : `Delete ${n} corners`, () => deleteCorners([...studio.pts]), "btn slim",
          { "data-key": "nudge-delete" }),
      btn("Done", () => { flushNudge(); clearPicks(); drawSelection(); }, "btn slim", { "data-key": "nudge-done" })),
    h("p", { class: "muted small" }, "Arrow keys move them too. Tap a corner (or Shift-click it) to add or drop it; Shift-drag a box to pick corners, Ctrl+Shift-drag to add more. Undo takes back a burst of moves."));
  if (cur) cur.replaceWith(el); else { $(".studiopanel")?.remove(); $(".mapwrap").append(el); }
}

/* ------------------------------------------------------------------ modes */
function setMode(mode) {
  const map = state.map;
  flushNudge();
  if (studio.work?.off) studio.work.off();
  studio.work = null;
  studio.mode = mode;
  clearTidy();
  $(".studiopanel")?.remove();
  if (map && map.getSource("studio-work")) {
    setSource("studio-work", EMPTY);
    map.getCanvas().style.cursor = "";
    map.doubleClickZoom.enable();
  }
  if (mode !== "select") selectFeature(null);
  if (mode === "measure") startMeasure();
  else if (mode.startsWith("add:")) startAdd(mode.slice(4));
  renderBar();
}

// Take back the last point placed (Backspace, or the panel's Undo point on a touch screen).
function undoPoint() {
  if (!studio.work?.pts?.length) return;
  studio.work.pts.pop();
  studio.work.redraw();
}

function onStudioKey(e) {
  if (confirmDialog.open) return;                   // a dialog is open: its keys are its own (app.js confirmDialog)
  if (e.defaultPrevented || state.view !== "studio" || e.target.closest?.("input, textarea, select")) return;
  const undoKey = e.key === "z" && (e.ctrlKey || e.metaKey);
  if (studio.work?.pts && (e.key === "Backspace" || undoKey)) {
    e.preventDefault();
    undoPoint();
  } else if (e.key === "Enter" && studio.work?.finish) studio.work.finish();
  else if (ARROWS[e.key] && studio.mode === "select" && studio.pts.size && studio.edit && !studio.edit.locked) {
    e.preventDefault();
    const [x, y] = ARROWS[e.key];
    nudgePicked(x, y);
  } else if (e.key === "Escape") {
    if (studio.mode !== "select") setMode("select");
    else if (studio.pts.size) { flushNudge(); clearPicks(); drawSelection(); }
    else selectFeature(null);
  } else if (undoKey && studio.mode === "select") { e.preventDefault(); undoEdit(); }
  else if (e.key === "F2" && studio.mode === "select" && studio.sel && editable(studio.sel)) { e.preventDefault(); setStudioTab("yard", true); startRename(findRow(studio.sel)); }
  else if ((e.key === "Delete" || e.key === "Backspace") && studio.mode === "select" && studio.sel && editable(studio.sel)) {
    e.preventDefault();
    deleteSelected();
  }
}

function floatPanel(...children) {
  $(".studiopanel")?.remove();
  const el = h("div", { class: "alignpanel studiopanel", role: "dialog" }, ...children);
  $(".mapwrap").append(el);
  return el;
}

/* Drawing aids. While placing points: a point within 10 px of an existing corner lands on it, within 8 px of an
   edge lands on the edge; Shift turns the new segment in 15° steps from the previous one (or from east for the
   first); Alt places it exactly where clicked. */
const M_LAT = 111320;                         // as app/geo.py and the SDK
const mPerLon = (lat) => 111320 * Math.cos(lat * Math.PI / 180);

function angleSnap(p, pts) {
  const last = pts[pts.length - 1], kx = mPerLon(last[1]);
  const dx = (p[0] - last[0]) * kx, dy = (p[1] - last[1]) * M_LAT, len = Math.hypot(dx, dy);
  if (!len) return p;
  let ref = 0;
  if (pts.length >= 2) { const prev = pts[pts.length - 2]; ref = Math.atan2((last[1] - prev[1]) * M_LAT, (last[0] - prev[0]) * kx); }
  const step = Math.PI / 12, ang = ref + Math.round((Math.atan2(dy, dx) - ref) / step) * step;
  return [last[0] + len * Math.cos(ang) / kx, last[1] + len * Math.sin(ang) / M_LAT];
}

function snapLngLat(lngLat, ev, w) {
  const map = state.map, oe = ev && ev.originalEvent, raw = [lngLat.lng, lngLat.lat];
  if (oe && oe.shiftKey && w && w.pts.length) return { p: angleSnap(raw, w.pts), how: "angle" };
  if (oe && oe.altKey) return { p: raw, how: null };
  const px = map.project(lngLat);
  const shapes = activeGeo().features.filter((f) => KIND_COLOR[f.properties.kind]);
  let best = null;
  for (const f of shapes) {
    for (const c of coordsOf(f)) {
      const q = map.project(c), d = Math.hypot(q.x - px.x, q.y - px.y);
      if (d <= 10 && (!best || d < best.d)) best = { d, p: c, how: "corner" };
    }
  }
  if (best) return best;
  for (const f of shapes) {
    const cs = coordsOf(f), closedF = f.geometry.type === "Polygon";
    for (let i = 0; i < cs.length - (closedF ? 0 : 1); i++) {
      const a = map.project(cs[i]), b = map.project(cs[(i + 1) % cs.length]);
      const dx = b.x - a.x, dy = b.y - a.y, L = dx * dx + dy * dy;
      if (!L) continue;
      const t = Math.max(0, Math.min(1, ((px.x - a.x) * dx + (px.y - a.y) * dy) / L));
      const qx = a.x + t * dx, qy = a.y + t * dy, d = Math.hypot(px.x - qx, px.y - qy);
      if (d <= 8 && (!best || d < best.d)) { const ll = map.unproject([qx, qy]); best = { d, p: [ll.lng, ll.lat], how: "edge" }; }
    }
  }
  return best || { p: raw, how: null };
}

// Click-to-place points for Measure and the Add tools. A click on the last point is ignored (double-clicks), except
// that it finishes a pathway; a click on the first point closes a shape.
function pointTool({ closed, onRedraw, onFinish }) {
  const map = state.map;
  const w = { pts: [], hover: null, snap: null };
  studio.work = w;
  map.doubleClickZoom.disable();
  map.boxZoom.disable();                         // Shift is the angle snap while drawing, not box zoom
  map.getCanvas().style.cursor = "crosshair";
  const near = (a, b, tol) => { const pa = map.project(a), pb = map.project(b); return Math.hypot(pa.x - pb.x, pa.y - pb.y) <= tol; };
  w.redraw = () => {
    const ring = w.hover && w.pts.length ? [...w.pts, w.hover] : w.pts;
    const feats = w.pts.map((p, i) => ({ type: "Feature", properties: { first: closed && i === 0 && w.pts.length >= 3 }, geometry: { type: "Point", coordinates: p } }));
    if (closed && ring.length >= 3) feats.push({ type: "Feature", properties: {}, geometry: { type: "Polygon", coordinates: [[...ring, ring[0]]] } });
    else if (ring.length >= 2) feats.push({ type: "Feature", properties: {}, geometry: { type: "LineString", coordinates: ring } });
    if (w.hover && w.snap) feats.push({ type: "Feature", properties: { snap: true }, geometry: { type: "Point", coordinates: w.hover } });
    setSource("studio-work", { type: "FeatureCollection", features: feats });
    onRedraw(w);
  };
  const click = (e) => {
    const raw = [e.lngLat.lng, e.lngLat.lat];
    if (closed && w.pts.length >= 3 && near(raw, w.pts[0], 12)) { w.finish?.(); return; }
    if (w.pts.length && near(raw, w.pts[w.pts.length - 1], 8)) {
      if (!closed && w.pts.length >= 2) w.finish?.();   // a path ends with a second click on its last point
      return;
    }
    w.pts.push(snapLngLat(e.lngLat, e, w).p);
    w.redraw();
  };
  const move = (e) => { const s = snapLngLat(e.lngLat, e, w); w.hover = s.p; w.snap = s.how; w.redraw(); };
  const out = () => { w.hover = null; w.snap = null; w.redraw(); };
  map.on("click", click);
  map.on("mousemove", move);
  map.on("mouseout", out);
  w.off = () => { map.off("click", click); map.off("mousemove", move); map.off("mouseout", out); };   // box zoom stays off in Studio (Shift-drag picks corners)
  if (onFinish) w.finish = () => onFinish(w);
  w.redraw();
  return w;
}

// Circle and rectangle: a fixed number of clicks (2 or 3), the shape follows the cursor until the last one.
function shapeTool({ need, build, describe, onFinish }) {
  const map = state.map;
  const w = { pts: [], hover: null, snap: null };
  studio.work = w;
  map.doubleClickZoom.disable();
  map.boxZoom.disable();
  map.getCanvas().style.cursor = "crosshair";
  w.redraw = () => {
    const ring = build(w.hover ? [...w.pts, w.hover] : w.pts);
    const feats = w.pts.map((p) => ({ type: "Feature", properties: {}, geometry: { type: "Point", coordinates: p } }));
    if (ring && ring.length >= 3) feats.push({ type: "Feature", properties: {}, geometry: { type: "Polygon", coordinates: [[...ring, ring[0]]] } });
    else if (w.pts.length && w.hover) feats.push({ type: "Feature", properties: {}, geometry: { type: "LineString", coordinates: [...w.pts, w.hover] } });
    if (w.hover && w.snap) feats.push({ type: "Feature", properties: { snap: true }, geometry: { type: "Point", coordinates: w.hover } });
    setSource("studio-work", { type: "FeatureCollection", features: feats });
    describe(w, ring);
  };
  const click = (e) => {
    w.pts.push(snapLngLat(e.lngLat, e, w).p);
    if (w.pts.length >= need) { w.hover = null; w.finish(); return; }
    w.redraw();
  };
  const move = (e) => { const s = snapLngLat(e.lngLat, e, w); w.hover = s.p; w.snap = s.how; w.redraw(); };
  map.on("click", click);
  map.on("mousemove", move);
  w.off = () => { map.off("click", click); map.off("mousemove", move); };
  w.finish = () => {
    const ring = build(w.pts.length >= need ? w.pts.slice(0, need) : [...w.pts, ...(w.hover ? [w.hover] : [])]);
    if (!ring || ring.length < 3) { w.pts = w.pts.slice(0, need - 1); toast("Not finished yet: keep clicking."); w.redraw(); return; }
    onFinish(ring);
  };
  w.redraw();
  return w;
}

// n points around c through e (in metres): about every 40 cm, 16 to 48 of them; `outside` puts the polygon around
// the circle so nothing inside the drawn circle is left out (used for no-go zones).
function circleRing(c, e, outside) {
  if (!c || !e) return null;
  const kx = mPerLon(c[1]), r = Math.hypot((e[0] - c[0]) * kx, (e[1] - c[1]) * M_LAT);
  if (r < 0.2) return null;
  const n = Math.max(16, Math.min(48, Math.ceil(2 * Math.PI * r / 0.4)));
  const R = outside ? r / Math.cos(Math.PI / n) : r;
  return Array.from({ length: n }, (_, i) => [c[0] + R * Math.cos(2 * Math.PI * i / n) / kx, c[1] + R * Math.sin(2 * Math.PI * i / n) / M_LAT]);
}

// A rectangle from one side (a → b) and how far the third click is from that side.
function rectRing(a, b, c) {
  if (!a || !b || !c) return null;
  const kx = mPerLon(a[1]);
  const toM = (p) => [(p[0] - a[0]) * kx, (p[1] - a[1]) * M_LAT], toLL = (m) => [a[0] + m[0] / kx, a[1] + m[1] / M_LAT];
  const B = toM(b), C = toM(c), L = Math.hypot(B[0], B[1]);
  if (L < 0.2) return null;
  const nrm = [-B[1] / L, B[0] / L], d = C[0] * nrm[0] + C[1] * nrm[1];
  if (Math.abs(d) < 0.2) return null;
  return [[0, 0], B, [B[0] + nrm[0] * d, B[1] + nrm[1] * d], [nrm[0] * d, nrm[1] * d]].map(toLL);
}
const metres = (a, b) => Math.hypot((b[0] - a[0]) * mPerLon(a[1]), (b[1] - a[1]) * M_LAT);

function startMeasure() {
  const read = h("p", { class: "small" });
  floatPanel(h("p", { class: "label" }, "Measure"),
    h("p", { class: "muted small" }, "Click points on the map. Backspace removes the last one; Esc ends."), read,
    h("div", { class: "row gap" },
      btn("Undo point", () => undoPoint(), "btn", { "data-key": "measure-undo" }),
      h("button", { type: "button", class: "btn", onclick: () => { studio.work.pts = []; studio.work.redraw(); } }, "Clear"),
      h("button", { type: "button", class: "btn", onclick: () => setMode("select") }, "Done")));
  pointTool({ closed: true, onRedraw: (w) => {
    const pts = w.hover && w.pts.length ? [...w.pts, w.hover] : w.pts;
    if (pts.length < 2) { read.textContent = "Distance —"; return; }
    read.textContent = `Distance ${fmtM(lengthM(pts, false))}` + (pts.length >= 3 ? ` · closed shape ${fmtM2(areaM2(pts))}, perimeter ${fmtM(lengthM(pts, true))}` : "");
  } });
}

async function finishAdd(kind, coords, tidyAfter) {
  setMode("select");
  if (!(await draftEdit({ op: "add", kind, coords }))) return;
  const row = studio.draft.diff.added.filter((r) => r.kind === kind).pop();     // what this edit added
  const added = row && activeFeatures().find((f) => f.kind === kind && f.id === row.id);
  if (!added) return;
  if (tidyAfter) {
    // Only when it would change something, so a clean drawing does not get an empty step or an error toast.
    let res = null;
    try { res = (await sendJSON("POST", "/api/studio/tidy/preview", { kind, id: added.id, tol: 0.05, tools: ["straighten"] })).tools.straighten; }
    catch { /* leave it as drawn */ }
    if (res && res.ok) await draftEdit({ op: "tidy", kind, id: added.id, tool: "straighten", tol: 0.05 });
  }
  setStudioTab("yard", true);
  selectFeature({ kind, id: added.id }, false);
  toast(`Added ${featName(added)} to the draft. F2 renames it.`);
}

function startAdd(kind) {
  const t = ADD_TOOLS[kind];
  const mode = t.closed ? studio.shapeMode : "points";
  const status = h("p", { class: "small" });
  const finish = h("button", { type: "button", class: "btn pri", onclick: () => studio.work?.finish() }, `Add ${t.noun}`);
  const seg = t.closed ? h("div", { class: "seg", role: "group", "aria-label": "How to draw it" },
    [["points", "Points"], ["circle", "Circle"], ["rectangle", "Rectangle"]].map(([id, label]) =>
      h("button", { type: "button", class: id === mode ? "on" : null, "aria-pressed": String(id === mode),
                    onclick: () => { if (id !== mode) { studio.shapeMode = id; setMode(`add:${kind}`); } } }, label))) : null;
  const howTo = {
    points: [t.help, t.closed ? " Click the first point again, or press Enter, to finish." : " Click the last point again, or press Enter, to finish."],
    circle: ["Click the centre, then click again at the edge.", kind === "nogozones" ? " The zone is drawn just outside the circle, so all of it stays out of bounds." : ""],
    rectangle: ["Click two corners along one side, then click to set how deep it is."],
  }[mode];
  const tidyBox = mode === "points" ? h("label", { class: "row gap small" },
    h("input", { type: "checkbox", checked: studio.tidyOnFinish || null,
                 onchange: (e) => { studio.tidyOnFinish = e.target.checked; savePref("tidyOnFinish", e.target.checked); } }),
    "Straighten when finished (within 5 cm)") : null;
  floatPanel(h("p", { class: "label" }, `New ${t.noun}`), seg,
    h("p", { class: "muted small" }, ...howTo),
    h("p", { class: "muted tiny" }, "New points land on nearby corners and edges; hold Shift for 15° steps, Alt to place freely. Backspace removes the last click; Esc cancels."),
    tidyBox, status, h("div", { class: "row gap wrap" }, finish,
      mode === "points" ? btn("Undo point", () => undoPoint(), "btn", { "data-key": "add-undo" }) : null,
      h("button", { type: "button", class: "btn", onclick: () => setMode("select") }, "Cancel")));
  if (mode === "circle") {
    shapeTool({ need: 2, build: (p) => circleRing(p[0], p[1], kind === "nogozones"),
      describe: (w, ring) => {
        status.textContent = ring ? `Radius ${fmtM(metres(w.pts[0] || w.hover, w.hover || w.pts[1]))} · ${fmtM2(areaM2(ring))}` : (w.pts.length ? "Now click at the edge." : "Click the centre.");
        finish.disabled = !(w.pts.length >= 1 && ring);
      },
      onFinish: (ring) => finishAdd(kind, ring, false) });
    return;
  }
  if (mode === "rectangle") {
    shapeTool({ need: 3, build: (p) => rectRing(p[0], p[1], p[2]),
      describe: (w, ring) => {
        const a = w.pts[0], b = w.pts[1] || w.hover;
        status.textContent = ring ? `${fmtM(metres(ring[0], ring[1]))} × ${fmtM(metres(ring[1], ring[2]))} · ${fmtM2(areaM2(ring))}`
          : w.pts.length === 1 && b ? `Side ${fmtM(metres(a, b))}` : w.pts.length ? "Click the second corner." : "Click the first corner.";
        finish.disabled = !(w.pts.length >= 2 && ring);
      },
      onFinish: (ring) => finishAdd(kind, ring, false) });
    return;
  }
  pointTool({
    closed: t.closed,
    onRedraw: (w) => {
      const need = t.closed ? 3 : 2;
      if (w.pts.length < need) status.textContent = `${w.pts.length} point${w.pts.length === 1 ? "" : "s"}; at least ${need} needed.`;
      else status.textContent = t.closed ? `${w.pts.length} corners · ${fmtM2(areaM2(w.pts))}` : `${w.pts.length} points · ${fmtM(lengthM(w.pts, false))}`;
      finish.disabled = w.pts.length < need || (t.closed && areaM2(w.pts) < 0.5);
    },
    onFinish: async (w) => {
      const need = t.closed ? 3 : 2;
      if (w.pts.length < need) { toast(`Add at least ${need} points first.`); return; }
      await finishAdd(kind, w.pts.slice(), studio.tidyOnFinish);
    },
  });
}

/* ------------------------------------------------------------- draft calls */
const draftBase = () => (studio.draft ? studio.draft.meta.updated : null);

// Another window changed the draft: show its version rather than overwrite it.
async function onConflict(e) {
  toast(e.message);
  if (e.status === 409) await refreshStudio();
}

// Edits go to the server one after another, each on top of the draft the previous one produced (tabbing through
// the Names list can fire two renames within a moment). Resolves to whether this edit landed.
let editChain = Promise.resolve();
function draftEdit(edit) {
  const run = editChain.then(() => sendDraftEdit(edit));
  editChain = run.catch(() => false);
  return run;
}

async function sendDraftEdit(edit) {
  studio.busy = true;
  let ok = false;
  try {
    studio.draft = await sendJSON("POST", "/api/studio/draft/edit", { ...edit, base: draftBase() });
    studio.compare = null;
    ok = true;
  } catch (e) { await onConflict(e); }
  studio.busy = false;
  if (ok) forgetPreviews();                    // shapes changed: previews no longer describe them
  syncStudioMap();
  refreshSelection();
  renderStudioPanel();
  renderBar();
  return ok;
}

async function draftAction(method, url, body, msg) {
  try {
    const r = await sendJSON(method, url, body);
    if (msg) toast(msg);
    return r;
  } catch (e) { toast(e.message); return null; }
}

async function undoEdit() {
  if (studio.busy) return;
  if (!studio.draft?.meta.undo) { toast("Nothing to undo."); return; }
  let v;
  try { v = await sendJSON("POST", "/api/studio/draft/undo", { base: draftBase() }); } catch (e) { await onConflict(e); return; }
  studio.draft = v;
  forgetPreviews();
  syncStudioMap();
  refreshSelection();
  renderStudioPanel();
  renderBar();
}

async function deleteSelected() {
  const row = findRow(studio.sel);
  if (row && row.kind === "areas" && onRobot("areas", row.id)) return deleteArea(row);   // its own action (ADR 0021)
  if (!row || !(await confirmDialog({ title: `Delete ${featName(row)} from the draft?`, action: "Delete",
                                  danger: true }))) return;
  const sel = studio.sel;
  selectFeature(null);
  draftEdit({ op: "delete", kind: sel.kind, id: sel.id });
}

async function startDraft(from) {
  if (changeCount() && !(await confirmDialog({ title: "Replace the current draft?", text: "Its edits will be lost.",
                                           action: "Replace", danger: true }))) return;
  const v = await draftAction("POST", "/api/studio/draft", { from }, "Draft started.");
  if (!v) return;
  studio.draft = v;
  studio.compare = null;
  await refreshStudio();
}

async function discardDraft() {
  if (changeCount() && !(await confirmDialog({ title: "Discard the draft and all its edits?", action: "Discard",
                                           danger: true }))) return;
  setMode("select");
  try {
    await sendJSON("DELETE", `/api/studio/draft${studio.draft ? `?base=${studio.draft.meta.updated}` : ""}`);
    toast("Draft discarded.");
  } catch (e) { await onConflict(e); return; }
  studio.draft = null;
  await refreshStudio();
}

async function compareWith(a, b = "current") {
  try { studio.compare = await getJSON(`/api/studio/diff?a=${encodeURIComponent(a)}&b=${encodeURIComponent(b)}`); }
  catch (e) { toast(e.message); return; }
  setMode("select");
  selectFeature(null);
  syncStudioMap();
  const all = studio.compare.overlay.features.flatMap(coordsOf);
  if (all.length) studioFit(all);
}

async function fetchBackup(id, button) {
  if (button) { button.disabled = true; button.textContent = "Fetching…"; }
  try {
    const r = await sendJSON("POST", `/api/studio/backups/${id}/fetch`);
    toast(`Backup ${id} fetched: ${Object.entries(r.counts).map(([k, n]) => `${n} ${k}`).join(", ")}.`);
  } catch (e) { toast(e.message); }
  await refreshStudio();
}

async function saveBackup(button) {
  const text = "It takes one of the robot's backup slots, as the app's Save Current Map does.";
  if (!(await confirmDialog({ title: "Save a backup of the robot's map now?", action: "Save now", text }))) return;
  if (button) button.disabled = true;
  try { const r = await sendJSON("POST", "/api/studio/backups/save"); toast(`Saved “${r.backup.name}”.`); }
  catch (e) { toast(e.message); }
  await refreshStudio();
}

async function deleteBackup(b) {
  if (!(await confirmDialog({ title: `Delete the robot's backup “${b.name || b.id}” (id ${b.id})?`, action: "Delete",
                          text: "This cannot be undone.", danger: true }))) return;
  try {
    const r = await sendJSON("POST", `/api/studio/backups/${b.id}/delete`, { confirm: true });
    toast(r.ok ? `Deleted “${b.name || b.id}”.` : `Not deleted: ${r.error}`);
  } catch (e) { toast(e.message); }
  await refreshStudio();
}

async function renameBackup(b) {
  const name = await confirmDialog({ title: `Rename the robot's backup “${b.name || b.id}” (id ${b.id})`, action: "Rename",
                                 input: { label: "New name", value: b.name || "" } });
  if (name == null || !name.trim() || name.trim() === b.name) return;
  try {
    const r = await sendJSON("POST", `/api/studio/backups/${b.id}/rename`, { name: name.trim() });
    toast(r.ok ? `Renamed to “${name.trim()}” (read back from the robot).` : `Not renamed: ${r.error}`);
  } catch (e) { toast(e.message); }
  await refreshStudio();
}

const backupDate = (ts) => (ts ? new Date(ts * (ts > 1e11 ? 1 : 1000)).toLocaleString() : "—");

async function restoreBackup(b) {
  let pv;
  try { pv = await sendJSON("GET", `/api/studio/backups/${b.id}/preview`); } catch (e) { toast(e.message); return; }
  if (pv.blocked) { toast(`Cannot restore now: ${pv.blocked}.`); return; }
  const p = pv.preview, names = (list) => list.map((a) => `“${a.name}”`).join(", ");
  const items = [
    p.plans_deleted.some((x) => x.remade) ? `The robot deletes every plan; the panel makes these again afterwards (same name and areas): ${p.plans_deleted.filter((x) => x.remade).map((x) => x.name).join(", ")}.` : null,
    p.plans_deleted.some((x) => !x.remade) ? `These plans are lost (the backup lacks some of their areas): ${p.plans_deleted.filter((x) => !x.remade).map((x) => x.name).join(", ")}.` : null,
    p.plans_deleted.length ? null : "There are no plans to lose.",
    p.areas_removed.length ? `These areas are not in the backup and will be gone, with their settings: ${names(p.areas_removed)}.` : null,
    p.areas_added.length ? `These areas come back from the backup with default settings: ${names(p.areas_added)}.` : null,
    p.areas_kept.length ? `Mow settings are put back for: ${names(p.areas_kept)} (once the restored map is confirmed).` : null,
    ...p.areas_kept.filter((a) => a.was !== a.name).map((a) => `“${a.was}” goes back to its name in the backup, “${a.name}”.`),
    "The map as it is now is kept in History for reference; areas the backup lacks and their settings cannot be put back automatically. For a full undo, Save now (a robot backup) first."].filter((x) => x !== null);
  const title = `Replace the robot's map with the backup “${b.name || b.id}” from ${backupDate(b.timestamp)}?`;
  if (!(await confirmDialog({ title, items, text: "The robot must stay docked and idle; this can take a minute.",
                          action: "Restore", danger: true }))) return;
  studio.busy = true;
  renderStudioPanel();
  toast("Restoring on the robot…");
  try {
    const r = await sendJSON("POST", `/api/studio/backups/${b.id}/restore`, { confirm: true, keep_settings: true });
    toast(restoreSummary(r));
  } catch (e) { toast(e.message); }
  studio.busy = false;
  await refreshStudio();
}

/* The robot backup a write made first (#230), as a sentence starting with a space: "" when it had none to make. */
function robotBackupText(rb) {
  if (!rb || !rb.note) return "";
  return ` ${rb.note[0].toUpperCase()}${rb.note.slice(1)}.`;
}

function restoreSummary(r) {
  if (!r.ok) return `Not restored: ${r.error}`;
  const plans = ((r.plans_made || []).length ? ` Plans made again: ${r.plans_made.map((p) => p.name).join(", ")}.` : "") +
    (r.plans_lost.length ? ` Make these plans again (Plans tab): ${r.plans_lost.map((p) => (p.why ? `${p.name} (${p.why})` : p.name)).join(", ")}.` : "");
  const bad = [...r.settings.filter((x) => !x.ok).map((x) => x.name), ...r.settings_not_applied.map((x) => x.name)];
  return `Restored “${r.restored_from.name}”.` + (r.map_matches_backup ? "" : " The map could not be confirmed — check it in the app.") +
         (bad.length ? ` Settings not put back: ${bad.join(", ")}.` : "") + plans +
         ((r.problems || []).length ? ` Problems: ${r.problems.join("; ")}.` : "") +
         (r.cloud_backup === false ? " The cloud copy was not updated." : "");
}

async function refreshBackups(button) {
  if (button) { button.disabled = true; button.textContent = "Asking the robot…"; }
  await draftAction("POST", "/api/studio/backups/refresh", undefined, "Backup list refreshed.");
  await refreshStudio();
}

/* ----------------------------------------------------------- import overlay */
function parseKML(text) {
  const doc = new DOMParser().parseFromString(text, "application/xml");
  const coords = (el) => el.textContent.trim().split(/\s+/).map((t) => t.split(",").slice(0, 2).map(Number)).filter((c) => c.length === 2 && c.every(Number.isFinite));
  const feats = [];
  for (const pm of doc.getElementsByTagName("Placemark")) {
    const name = pm.getElementsByTagName("name")[0]?.textContent || "";
    for (const poly of pm.getElementsByTagName("Polygon")) {
      const ring = poly.getElementsByTagName("coordinates")[0];
      if (ring) feats.push({ type: "Feature", properties: { name }, geometry: { type: "Polygon", coordinates: [coords(ring)] } });
    }
    for (const ls of pm.getElementsByTagName("LineString")) {
      const c = ls.getElementsByTagName("coordinates")[0];
      if (c) feats.push({ type: "Feature", properties: { name }, geometry: { type: "LineString", coordinates: coords(c) } });
    }
    for (const pt of pm.getElementsByTagName("Point")) {
      const c = pt.getElementsByTagName("coordinates")[0];
      if (c) feats.push({ type: "Feature", properties: { name }, geometry: { type: "Point", coordinates: coords(c)[0] } });
    }
  }
  return feats;
}

function parseGeoJSON(text) {
  const j = JSON.parse(text);
  if (j.type === "FeatureCollection") return j.features;
  if (j.type === "Feature") return [j];
  if (j.type && j.coordinates) return [{ type: "Feature", properties: {}, geometry: j }];
  throw new Error("not GeoJSON");
}

async function importOverlay(file) {
  try {
    const text = await file.text();
    const feats = /\.kml$/i.test(file.name) || text.trimStart().startsWith("<") ? parseKML(text) : parseGeoJSON(text);
    if (!feats.length) throw new Error("no shapes found in the file");
    await putJSON("/api/studio/overlay", { type: "FeatureCollection", name: file.name, features: feats });
    studio.overlay = await getJSON("/api/studio/overlay");
    studio.overlayOn = true;
    setStudioLayers(true);
    syncStudioMap();
    studioFit(feats.flatMap((f) => (f.geometry.type === "Point" ? [f.geometry.coordinates] : coordsOf(f))));
    toast(`Imported ${feats.length} shape${feats.length === 1 ? "" : "s"} from ${file.name}.`);
  } catch (e) { toast(`Import failed: ${e.message}`); }
  renderStudioPanel();
}

/* --------------------------------------------------------------- the map bar */
function renderBar() {
  const bar = $(".studiobar");
  if (!bar || !studio.data) return;
  const tool = (mode, label, title) => h("button", { type: "button", class: `tool${studio.mode === mode ? " on" : ""}`, title,
    "aria-pressed": String(studio.mode === mode), onclick: () => setMode(studio.mode === mode ? "select" : mode) }, label);
  const n = changeCount(), errors = studio.draft ? studio.draft.issues.filter((i) => i.level === "error").length : 0;
  fill(bar,
    tool("select", "Select", "Click a shape to select it, then drag its corners"),
    h("span", { class: "sep" }),
    h("span", { class: "barlabel" }, "Add"),
    Object.entries(ADD_TOOLS).map(([kind, t]) => tool(`add:${kind}`, `+ ${t.label}`, `Draw a new ${t.noun}`)),
    h("span", { class: "sep" }),
    tool("measure", "Measure", "Measure a distance or an area"),
    h("button", { type: "button", class: "tool", title: "Undo the last edit (Ctrl+Z)", disabled: !studio.draft?.meta.undo || null, onclick: undoEdit }, "Undo"),
    h("span", { class: "sep" }),
    studio.draft
      ? h("span", { class: "barstatus" },
          h("button", { type: "button", class: "tool on", title: "Review the draft and save it to the robot", onclick: showDraft },
            `Draft · ${n} change${n === 1 ? "" : "s"}`, errors ? colored(CORAL, ` · ${errors} error${errors === 1 ? "" : "s"}`) : null),
          h("button", { type: "button", class: "tool", onclick: discardDraft }, "Discard"))
      : h("span", { class: "barstatus muted small" }, "No edits yet"));
}

/* ------------------------------------------------------------------- panel */
async function refreshStudio() {
  forgetPreviews();
  forgetAreaDelete();
  try { await loadStudio(); } catch (e) { fill($("#p-studio"), h("p", { class: "muted pad" }, e.message)); return; }
  syncStudioMap();
  refreshSelection();
  renderStudioPanel();
  renderBar();
}

async function renderStudio() {
  if (!studio.data) fill($("#p-studio"), stateLine("loading", "Loading the map…", null, "pad"));
  await refreshStudio();
}

/* ------------------------------------------------------------------ panel
   Tabs (Yard · Plans · History · More). Yard is the draft (when there is one) on top, then the selected shape and
   the list of shapes. Explanations live in tooltips: the panel shows states, numbers and
   one-line errors, and warns in words only before something that cannot be taken back. */
const STUDIO_TABS = [["yard", "Yard"], ["plans", "Plans"], ["history", "History"], ["more", "More"]];
const DRAFT_ONLY = new Set(["elec_fence"]);
Object.assign(studio, {
  tab: loadPref("tab", "yard", (v) => STUDIO_TABS.some(([id]) => id === v)),     // "shapes" / "draft" (before Yard) fall back
  renaming: null,     // { key, where: "sel" | "list" } while a name is edited in place (one editor at a time)
  tolOpen: null,      // which tolerance chip is open ("sel" | "list")
  showAll: {},        // per long list: shown in full
});

const stacked = () => STACKED.matches;    // the panel sits under the map

// `quiet`: switch without redrawing (the caller is about to redraw anyway).
function setStudioTab(id, quiet = false) {
  const panel = $("#p-studio");
  if (studio.tab !== id) {
    studio.tab = id;
    if (id === "yard") forgetAreaDelete();     // plans or links may have changed on another tab
    savePref("tab", id);
    if (panel) panel.scrollTop = 0;
    if (!quiet) renderStudioPanel();
  }
  if (panel && stacked() && !quiet) panel.scrollIntoView({ block: "start", behavior: "smooth" });
}

const ICONS = {
  pencil: "M4 20h4L19 9l-4-4L4 16v4zM14 6l4 4",
  target: "M12 2v4M12 18v4M2 12h4M18 12h4M12 8a4 4 0 1 0 0 8 4 4 0 0 0 0-8z",
  trash: "M4 7h16M10 11v6M14 11v6M6 7l1 13h10l1-13M9 7V4h6v3",
  x: "M6 6l12 12M18 6L6 18",
  eye: "M2 12s4-7 10-7 10 7 10 7-4 7-10 7S2 12 2 12zM12 9a3 3 0 1 0 0 6 3 3 0 0 0 0-6z",
  eyeoff: "M3 3l18 18M10.6 5.1A10 10 0 0 1 12 5c6 0 10 7 10 7a17 17 0 0 1-3.2 3.9M6.6 6.6C3.8 8.4 2 12 2 12s4 7 10 7c1.6 0 3-.4 4.3-1",
  help: "M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18zM9.5 9a2.5 2.5 0 1 1 3.5 2.3c-.6.3-1 .9-1 1.6V14M12 17.5v.01",
  info: "M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18zM12 11v6M12 7.5v.01",
};
const icon = (name) => svg("svg", { viewBox: "0 0 24 24", class: "sico", "aria-hidden": "true" }, svg("path", { d: ICONS[name] }));
const ibtn = (name, title, onclick, extra = {}) =>
  h("button", { type: "button", class: "ibtn", title, "aria-label": title, onclick, ...extra }, icon(name));
const swatch = (kind) => h("span", { class: "swatch", style: `background:${KIND_COLOR[kind] || MUTED}` });

/* ----------------------------------------------------- renaming in place */
function startRename(f, where = "sel") {
  if (!f || studio.compare || !editable(f)) return;
  studio.renaming = { key: keyOf(f), where, value: f.name || "", fresh: true };
  renderStudioPanel();
}
let panelRendering = false;      // true while renderStudioPanel swaps the DOM: blurs then are ours, not the user's
const isRenaming = (f, where) => !!studio.renaming && studio.renaming.key === keyOf(f) && studio.renaming.where === where;

function nameEditor(f) {
  const r = studio.renaming;
  const keepCaret = (e) => { if (studio.renaming === r) r.caret = [e.target.selectionStart, e.target.selectionEnd]; };
  const commit = (v) => { if (v && v !== (f.name || "")) draftEdit({ op: "rename", kind: f.kind, id: f.id, name: v }); };
  const input = h("input", { class: "field slim namefield", value: r.value, maxlength: 40, autocomplete: "off", spellcheck: "false",
    "data-key": "rename", "aria-label": `New name for ${featName(f)}`, title: "Enter saves, Esc cancels",
    oninput: (e) => { if (studio.renaming === r) { r.value = e.target.value; keepCaret(e); } },
    onkeyup: (e) => keepCaret(e), onmouseup: (e) => keepCaret(e), onselect: (e) => keepCaret(e),
    onkeydown: (e) => {
      if (e.key !== "Enter" && e.key !== "Escape") return;
      e.preventDefault();
      e.stopPropagation();
      if (studio.renaming !== r) return;
      studio.renaming = null;
      if (e.key === "Enter" && e.target.value.trim() !== (f.name || "")) commit(e.target.value.trim());
      else renderStudioPanel();
    },
    // Leaving the field keeps what was typed. Our own redraw also blurs it (the panel rebuilds the field): ignore that.
    // No full redraw here, or the control the user just pressed would be replaced before its click lands.
    onblur: (e) => {
      if (panelRendering || studio.renaming !== r) return;
      studio.renaming = null;
      const v = e.target.value.trim();
      e.target.replaceWith(h("span", { class: f === findRow(studio.sel) ? "selname" : "ellipsis" }, v || featName(f)));
      if (v !== (f.name || "")) setTimeout(() => commit(v), 150);
    },
    onclick: (e) => e.stopPropagation() });
  input.restore = () => {            // after a redraw: same text, same caret
    if (!input.isConnected || studio.renaming !== r) return;
    if (document.activeElement !== input) input.focus({ preventScroll: true });
    if (r.fresh) { input.select(); r.fresh = false; r.caret = [0, input.value.length]; }
    else if (r.caret) input.setSelectionRange(r.caret[0], r.caret[1]);
  };
  requestAnimationFrame(input.restore);
  return input;
}

/* ------------------------------------------------------------ shapes tab */
function emptyHint() {
  const keys = ["Pick a shape to select it. Drag a white corner to move it, an orange dot to add a corner; right-click a corner to remove it.",
    "No-go and no-vision zones can be dragged whole.",
    "+ Area, + No-go, + No-vision, + Pathway, + Sidewalk and + Dead end on the map draw new shapes; Shift snaps to 15°, Alt places freely.",
    "Del deletes · Ctrl+Z undoes · Esc deselects · F2 renames.",
    "Edits go into a draft; nothing reaches the robot until you save it to the robot."].join("\n");
  return h("div", { class: "card" },
    fold({ summary: [h("span", { class: "muted small" }, "Pick a shape on the map or in the list."), icon("help")],
           cls: "hintfold" },
      h("ul", { class: "small keys" }, keys.split("\n").map((k) => h("li", null, k)))));
}

function tolChip(id, onSet) {
  const rule = `Tidy tolerance: no part of the outline moves further than ${studio.tol} cm.`;
  if (studio.tolOpen !== id) {
    return h("button", { type: "button", class: "chipbtn", title: rule, "aria-label": rule, "data-key": `chip:${id}`,
      onclick: () => { studio.tolOpen = id; renderStudioPanel(); } }, `${studio.tol} cm ▾`);
  }
  return h("span", { class: "tolpop row gap" }, h("span", { class: "grow" }, tolSlider(() => { studio.tolOpen = null; onSet(); })),
    ibtn("x", "Close", () => { studio.tolOpen = null; renderStudioPanel(); }, { "data-key": `chip:${id}` }));
}

function selectedCard() {
  const row = findRow(studio.sel);
  if (!row) return null;
  const max = row.kind === "areas" ? (studio.data.max_points_areas || studio.data.max_points) : studio.data.max_points;
  const canEdit = editable(studio.sel) && !studio.compare;
  const renaming = isRenaming(row, "sel");
  const stat = (text, title, color) => h("span", { class: "stat2", title, style: color ? `color:${color}` : null }, text);
  const cfd = row.low_cfd && Object.keys(row.low_cfd).length ? row.low_cfd : null;
  return h("div", { class: "card selcard" },
    h("div", { class: "selhead" },
      swatch(row.kind),
      renaming ? nameEditor(row) : h("span", { class: "selname", title: featName(row) }, featName(row)),
      !renaming && canEdit ? ibtn("pencil", "Rename (F2)", () => startRename(row), { "data-key": "pen:sel" }) : null,
      h("span", { class: "selactions" },
        ibtn("target", "Zoom to it", () => { const f = findGeo(studio.sel); if (f) studioFit(coordsOf(f)); }, { "data-key": "zoom" }),
        row.enable != null && canEdit
          ? ibtn(row.enable ? "eye" : "eyeoff", row.enable ? "On: click to switch it off" : "Off: click to switch it on",
                 () => draftEdit({ op: "enable", kind: row.kind, id: row.id, enable: !row.enable }), { "aria-pressed": String(!!row.enable), "data-key": "eye" })
          : null,
        canEdit ? ibtn("trash", "Delete (Del)", deleteSelected) : null,
        ibtn("x", "Deselect (Esc)", () => selectFeature(null)))),
    h("p", { class: "muted tiny selsub" }, `${row.label} · id ${row.id}`, row.enable === false ? colored(AMBER, " · off") : null),
    row.kind === "areas" ? areaHeads(row, canEdit) : null,
    h("div", { class: "stats2" },
      stat(`${row.points} / ${max} pts`, row.points > max ? `Over the ${max} points the robot accepts` : `Points; the robot accepts up to ${max}`, row.points > max ? CORAL : null),
      row.area_m2 != null ? stat(row.robot_area_m2 != null && Math.abs(row.robot_area_m2 - row.area_m2) >= 1 ? `${fmtM2(row.area_m2)} (robot ${fmtM2(row.robot_area_m2)})` : fmtM2(row.area_m2),
                               "Area; the robot measures a little inside the drawn edge") : null,
      stat(fmtM(row.length_m), row.area_m2 != null ? "Perimeter" : "Length"),
      row.slope_deg != null
        ? stat(`slope dir ${Math.round(row.slope_deg)}°`, "Slope direction (0–360°), drawn in the app") : null,
      cfd ? stat("low-cfd", `Low-confidence limits: area ${cfd.area_max_low_cfd_dis ?? "—"} · path ${cfd.path_max_low_cfd_dis ?? "—"}`) : null),
    row.start_id !== undefined ? h("p", { class: "small m-0 mt-8" }, h("span", { class: "muted" }, "Joins "), pathJoins(row)) : null,
    canEdit && !studio.pts.size ? h("p", { class: "muted small m-0 mt-8" },
      h("b", null, "Tip: "), "hold Shift and drag a box over the corners to pick many at once (Ctrl+Shift adds more); then drag one of them, or use the arrow keys, to move them all.") : null,
    canEdit && row.points > max ? h("div", { class: "mt-8" },
      btn(`Simplify to ${max} points`, () => draftEdit({ op: "simplify", kind: row.kind, id: row.id, target: max }), "btn slim pri")) : null,
    row.kind === "areas" && onRobot("areas", row.id) ? h("p", { class: "muted small m-0 mt-8" }, "Reshaping and renaming are sent in place ",
      tip("The area keeps its id, so plans, pathway links and its settings stay attached. The map and area records are kept here first (History), and the robot gets one backup of the panel's own; afterwards the panel reads the map back and sends the old area again if the shape, the pathway links or anything else does not match. Big size changes ask first. Adding an area is done in the app; Delete area, below, deletes one.")) : null,
    row.kind === "novisionzones" && onRobot("novisionzones", row.id) ? h("p", { class: "muted small m-0 mt-8" },
      "On/off, reshaping and renaming are sent in place ",
      tip("The zone keeps its id. Afterwards the panel reads the map back and sends the old zone again if anything does not match. New zones (+ No-vision) and deletes are sent too; a new zone asks first, since the robot ignores its cameras there. Obstacle bypass is changed in the app for now."),
      row.bypass ? h("span", null, h("br"), h("span", { title: "The app's obstacle bypass for this zone; changed in the app for now" }, `Obstacle bypass: ${row.bypass}`)) : null) : null,
    row.kind === "novisionzones" && !onRobot("novisionzones", row.id) ? h("p", { class: "small", style: `margin:8px 0 0;color:${AMBER}` },
      "A new no-vision zone stays in the draft: adding one has not been captured yet.") : null,
    row.kind === "sidewalks" && row.head_type !== 1 ? h("p", { class: "small studiowarn" },
      "Changes to a patrol line or a path memory stay in the draft: change it in the Yarbo app.") : null,
    DRAFT_ONLY.has(row.kind) ? h("p", { class: "small", style: `margin:8px 0 0;color:${AMBER}` },
      "Changes to these stay in the draft: the panel cannot send them yet. ",
      h("a", { href: "#", onclick: (e) => { e.preventDefault(); setStudioTab("more"); } }, "Record an app edit")) : null,
    canEdit ? tidySection(row) : null,
    row.kind === "deadends" && onRobot(row.kind, row.id) ? mowSettings(row) : null,
    ["areas", "pathways", "sidewalks"].includes(row.kind) && onRobot(row.kind, row.id) ? headSettings(row) : null,
    row.kind === "areas" && onRobot("areas", row.id) && !studio.compare ? areaDeleteSection(row) : null,
    studio.compare ? h("p", { class: "muted tiny m-0 mt-8" }, "Stop comparing to edit.") : null);
}

/* ------------------------------------------------------- pathway mow settings */
// Read straight from the robot when a pathway is selected; a change goes to the robot on Save (not into the draft),
// is read back and checked, and the previous settings are put back if the robot kept something else.
const onRobot = (kind, id) => (studio.current?.features || []).some((f) => f.properties.kind === kind && f.properties.id === id);

/* Mow settings: a pathway's (save_mower_pathway_params) or an area's (save_mower_area_params). The server says which
   fields exist and which may change; keys can be nested ("first_clean_params.plan_speed"). A field with `show` is
   stored in metres and shown in inches, as the app does. */
const SETTINGS_URL = { pathways: (id) => `/api/pathways/${id}/settings`, areas: (id) => `/api/areas/${id}/settings`,
                       deadends: (id) => `/api/deadends/${id}/settings` };
const getPath = (o, key) => key.split(".").reduce((x, k) => (x && typeof x === "object" ? x[k] : undefined), o);

async function loadSettings(kind, id, keepEdits = null) {
  const pw = { kind, id, loading: true, data: null, error: null, edits: keepEdits || {}, saving: false };
  studio.pw = pw;
  try {
    pw.data = await sendJSON("GET", SETTINGS_URL[kind](id));
  } catch (e) {
    pw.error = e.status === 404 ? "not on the robot yet" : e.message;
  }
  pw.loading = false;
  if (studio.pw === pw) renderStudioPanel();
}

async function saveSettings(kind, id, changes, label = "Saved") {
  const pw = studio.pw, key = `${kind}:${id}`;
  // A write to the robot asks first (docs/dev/ui-design.md → Confirming), Undo too: it is a write of the old values.
  const what = { areas: "area", pathways: "pathway", deadends: "dead end" }[kind] || "shape";
  // {put_back}: Undo restore, from the copy the server kept before Restore defaults, not a set of changes
  const whole = changes.put_back !== undefined && Object.keys(changes).length === 1;
  // Undo of a save carries `_undo`: the id of the copy the server kept before that save, so a value off today's
  // height table (another head's) can still go back
  const { _undo, ...edits } = changes;
  changes = edits;
  const n = Object.keys(changes).length, undo = label === "Undone";
  const yes = await confirmDialog({
    title: undo ? `Put back this ${what}'s settings from before your last ${whole ? "restore" : "save"}?`
                : `Save ${n} setting${n === 1 ? "" : "s"} for this ${what} to the robot?`,
    text: "The robot gets them now; the panel reads them back and puts them back if they don't match.",
    action: undo ? "Put back" : "Save to robot", returnTo: '[data-key="pw:save"]' });
  if (!yes) return;
  pw.saving = true;
  renderStudioPanel();
  let failed = false;
  try {
    const head = pw && pw.data && "mower_head" in pw.data ? { mower_head: pw.data.mower_head } : {};
    const r = await sendJSON("PUT", SETTINGS_URL[kind](id), whole ? { put_back: changes.put_back }
      : { changes, ...head, ...(_undo !== undefined ? { undo: _undo } : {}) });
    if (r.ok && !r.unchanged) {
      // Undo carries what the save changed with it too (Target height after a new mowing height), where editable
      const editable = new Set(((pw && pw.data && pw.data.fields) || []).filter((f) => f.editable).map((f) => f.key));
      const keys = [...new Set([...Object.keys(changes), ...(r.changed || []).filter((k) => editable.has(k))])];
      studio.pwUndo[key] = label === "Undone" || whole ? null
        : { ...Object.fromEntries(keys.map((k) => [k, getPath(r.before, k)])), ...(r.undo != null ? { _undo: r.undo } : {}) };
      const links = (r.problems || []).length ? ` But: ${r.problems.join("; ")}.` : "";
      const bk = robotBackupText(r.robot_backup);
      toast(`${label}: the robot has the new settings (read back and checked).${links}${bk}`);
    } else if (r.ok) {
      studio.pwUndo[key] = null;
      toast("Nothing to change: the robot already has these settings.");
    } else {
      failed = !r.unverified;
      toast(`Not saved: ${r.error}.${r.rollback_ok === false ? " The previous settings could NOT be put back; check in the app." : ""}` +
            robotBackupText(r.robot_backup));
    }
  } catch (e) {
    failed = true;
    toast(`Not saved: ${e.message}${robotBackupText(e.data?.robot_backup)}`);
  }
  pw.saving = false;
  if (studio.pw === pw) await loadSettings(kind, id, failed ? pw.edits : null);   // keep the edits after a failure
}

/* Restore defaults (#235): the app's restore for one area's mow settings (del_mower_area_params). Asks first, as every
   write does; afterwards Undo puts the whole earlier record back. */
async function restoreDefaults(id) {
  const pw = studio.pw, key = `areas:${id}`;
  const yes = await confirmDialog({
    title: "Put this area's mow settings back to the robot's defaults?",
    text: "Every setting of this area goes back to what the robot starts a new area with, as the Yarbo app's restore "
      + "does. The panel keeps the settings it has now, and Undo puts them back.",
    action: "Restore defaults", danger: true, returnTo: '[data-key="pw:defaults"]' });
  if (!yes) return;
  pw.saving = true;
  renderStudioPanel();
  try {
    const r = await sendJSON("POST", `/api/areas/${id}/settings/defaults`);
    if (r.ok && !r.unchanged) {
      studio.pwUndo[key] = r.put_back ? { put_back: r.put_back } : null;
      const links = (r.problems || []).length ? ` But: ${r.problems.join("; ")}.` : "";
      toast(`Restored: the area is on the robot's defaults (read back and checked).${links}${robotBackupText(r.robot_backup)}`);
    } else if (r.ok) {
      toast("Nothing to restore: the area is already on the robot's defaults.");
    } else {
      if (r.put_back) studio.pwUndo[key] = { put_back: r.put_back };       // a read-back in doubt: Undo stays offered
      toast(`Not restored: ${r.error}.${r.rollback_ok === false ? " The previous settings could NOT be put back; check in the app." : ""}` +
            robotBackupText(r.robot_backup));
    }
  } catch (e) {
    toast(`Not restored: ${e.message}${robotBackupText(e.data?.robot_backup)}`);
  }
  pw.saving = false;
  if (studio.pw === pw) await loadSettings("areas", id);
}

/* Delete an area (#18, ADR 0021): its own action, never part of a send. The server says whether anything uses it (a
   plan, or a pathway, dead end or sidewalk linking to it) from what the panel holds, and checks again with fresh reads
   when it is sent; it keeps everything first and puts back anything else the robot changed. */
// The delete check is asked again after a refresh or a return to the Yard tab; never while a delete is running.
function forgetAreaDelete() {
  if (!studio.areaDeleting) studio.areaDel = null;
}

async function loadAreaDelete(id) {
  const ad = { id, loading: true, data: null, error: null, busy: false };
  studio.areaDel = ad;
  try { ad.data = await getJSON(`/api/areas/${id}/delete`); } catch (e) { ad.error = e.message; }
  ad.loading = false;
  if (studio.areaDel === ad) renderStudioPanel();
}

function areaDeleteSection(row) {
  if (!studio.areaDel || studio.areaDel.id !== row.id) loadAreaDelete(row.id);
  const ad = studio.areaDel;
  const body = ad.loading ? stateLine("loading", "Checking whether anything uses it…")
    : ad.error ? stateLine("error", `Could not check whether anything uses it: ${ad.error}`, () => loadAreaDelete(row.id))
    : null;
  if (body) return h("div", { class: "seldel" }, body);
  const d = ad.data;
  const links = [
    (d.plans || []).length ? h("a", { href: "#", onclick: (e) => { e.preventDefault(); setStudioTab("plans"); } }, "Open plans") : null,
    ...(d.links || []).map((l) => h("a", { href: "#", onclick: (e) => { e.preventDefault(); selectFeature({ kind: l.kind, id: l.id }, true); } },
      `Select the ${l.label.toLowerCase()}${l.name ? ` “${l.name}”` : ""}`))].filter(Boolean);
  return h("div", { class: "seldel" },
    btn(ad.busy ? "Deleting…" : "Delete area…", () => deleteArea(row), "btn slim",
        { disabled: d.blocked || ad.busy || studio.areaDeleting || null, "data-key": "area:delete" }),
    d.blocked
      ? note("warn", h("b", null, "Not yet: "), `${d.blocked[0].toUpperCase()}${d.blocked.slice(1)}.`,
             h("div", { class: "row" }, ...links,
               h("a", { href: "#", onclick: (e) => { e.preventDefault(); loadAreaDelete(row.id); } }, "Check again")))
      : h("p", { class: "muted small m-0" }, "No plan uses it and nothing links to it. Its mow settings go with it."));
}

async function deleteArea(row) {
  const ad = studio.areaDel && studio.areaDel.id === row.id ? studio.areaDel : null;
  if (studio.areaDeleting) { toast("A delete is still running."); return; }
  if (!ad || ad.loading) { toast("Still checking whether anything uses it."); return; }
  if (ad.data?.blocked) { toast(`Not yet: ${ad.data.blocked}.`); return; }
  const name = ad.data ? ad.data.name : row.name || "";     // the robot's name: a draft may have renamed it
  const shown = name || `area ${row.id}`;
  const yes = await confirmDialog({
    title: `Delete area “${shown}”?`,
    text: "Its mow settings go with it. Only restoring the whole robot backup in History brings it back, and that "
      + "restore also deletes every plan and resets every area's mow settings.",
    items: ["Kept first, here: the map, the plans and every area's mow settings. The panel tries to make a robot backup "
              + "too; the result says if it couldn't.",
            "Afterwards other areas and their mow settings, and the plans, are put back if the robot changed them; "
              + "any other change is reported."],
    action: "Delete area", danger: true, returnTo: '[data-key="area:delete"]' });
  if (!yes) return;
  ad.busy = true;
  studio.areaDeleting = row.id;
  renderStudioPanel();
  let r;
  try {
    r = await sendJSON("POST", `/api/areas/${row.id}/delete`, { name });
  } catch (e) {
    // A 4xx is a refusal before anything was sent; anything else (a timeout, a proxy, a server error) may have come
    // after the robot changed, so the result is unknown.
    const before = e.status >= 400 && e.status < 500;
    r = { ok: false, error: e.message, refused: before, unknown: !before, robot_backup: e.data?.robot_backup };
  }
  ad.busy = false;
  studio.areaDeleting = null;
  studio.areaDel = null;
  studio.areaDone = { name: shown, r };
  const still = studio.sel && studio.sel.kind === "areas" && studio.sel.id === row.id;
  if (r.deleted && still) selectFeature(null, false, true);
  if (r.refused) renderStudioPanel();
  else await refreshStudio();
}

// The outcome of the last delete, where the area's card was, until something else is selected.
function areaDoneCard() {
  const done = studio.areaDone;
  if (!done) return null;
  const r = done.r, back = r.put_back || [], problems = r.problems || [];
  const close = ibtn("x", "Close", () => { studio.areaDone = null; renderStudioPanel(); });
  const more = [back.length ? `Put back: ${back.map((p) => p.what + (p.ok ? "" : " (NOT put back)")).join(", ")}.` : null,
                problems.length ? `Reported: ${problems.join("; ")}.` : null, robotBackupText(r.robot_backup) || null]
    .filter(Boolean).join(" ");
  const histLink = h("div", { class: "row" },
    h("a", { href: "#", onclick: (e) => { e.preventDefault(); setStudioTab("history"); } }, "History"));
  const why = String(r.error || "").replace(/^sent, but /, "");
  const body = r.unverified || r.unknown
    ? note("warn", h("b", null, `Area “${done.name}”: ${r.unknown ? "result not known" : "sent, but not confirmed"}. `),
           `${why[0]?.toUpperCase() || ""}${why.slice(1)}.`,
           r.unknown ? " Reload Map Studio to see whether the robot still has it." : null, more ? ` ${more}` : null, histLink)
    : !r.deleted
    ? note("bad", h("b", null, "Not deleted: "), `${r.error}.`, r.refused ? " Nothing was changed." : null,
           !r.refused && more ? ` ${more}` : null, r.refused ? null : histLink)
    : r.ok && !back.length && !problems.length
      ? note("info", h("b", null, `Area “${done.name}” deleted. `), "The map and every other area read back as before.",
             robotBackupText(r.robot_backup), histLink)
      : note("warn", h("b", null, `Area “${done.name}” deleted; the robot changed something else. `), more,
             r.error ? ` ${r.error}.` : null, histLink);
  return h("div", { class: "card" }, h("div", { class: "row gap" }, h("div", { class: "grow" }, body), close));
}

/* The route preview: the robot plans the mowing route for the area (its saved settings, the robot's or the draft's
   outline) and answers with the path and its time. Nothing on the robot changes. */
// Draw a route preview: `features` are LineStrings in driving order (one per area).
function showRoute(features, fit) {
  const lines = features.filter((f) => f.geometry.coordinates.length > 1);
  setSource("studio-route", { type: "FeatureCollection", features: lines });
  const pt = (c, end) => ({ type: "Feature", properties: { end }, geometry: { type: "Point", coordinates: c } });
  setSource("studio-route-ends", lines.length ? { type: "FeatureCollection", features: [
    pt(lines[0].geometry.coordinates[0], "start"), pt(lines.at(-1).geometry.coordinates.at(-1), "end")] } : EMPTY);
  if (fit && lines.length) studioFit(lines.flatMap((f) => f.geometry.coordinates));
}

async function previewRoute(aid, source = "robot") {
  studio.routeBusy = true;
  renderStudioPanel();
  try {
    const r = await sendJSON("POST", `/api/areas/${aid}/preview`, { source });
    studio.route = r;
    showRoute([r.route], false);
  } catch (e) { toast(`No preview: ${e.message}`); }
  studio.routeBusy = false;
  renderStudioPanel();
}

function hideRoute() {
  studio.route = null;
  if (studio.plans) studio.plans.route = null;
  showRoute([], false);
  renderStudioPanel();
}

// fresh: ask the robot again, whatever the panel kept (Preview again).
async function previewPlan(p, fresh = false) {
  const pl = studio.plans;
  pl.routeBusy = p.id;
  renderStudioPanel();
  try {
    const r = await sendJSON("POST", `/api/plans/${p.id}/preview`, fresh ? { fresh: true } : undefined);
    studio.route = null;
    pl.route = r;
    showRoute(r.route.features, true);
    if (r.missing.length) toast(`No route for: ${r.missing.map((m) => `${m.name || `area ${m.id}`} (${m.why})`).join(", ")}.`);
  } catch (e) { toast(`No preview: ${e.message}`); }
  pl.routeBusy = null;
  renderStudioPanel();
}

function planRouteLine(pl, p) {
  const r = pl.route && pl.route.id === p.id ? pl.route : null;
  if (!r) return null;
  return h("p", { class: "small m-0 mt-4" },
    h("b", null, r.total_time_s ? `About ${dur(r.total_time_s)}` : "Route"), ` · ${fmtKm(r.length_m)}`,
    r.transit_m ? `, ${fmtM(r.transit_m)} of it between areas ` : " ",
    tip("The robot's own route for the whole plan, as the app's Preview shows it. Dashed is driving between areas. "
        + "Kept until the map, the plan or the head changes or anything but a read is sent to the robot."),
    h("span", { class: "muted tiny block" },
      r.areas.map((a) => `${a.name || `area ${a.id}`} ${fmtKm(a.length_m)}`).join(" → "),
      " · sky blue is the start, amber the end",
      r.kept ? ` · kept, asked ${when(r.asked_at)}` : "",
      r.unfit?.length ? ` · doesn't fit the map: ${r.unfit.map((a) => a.name || `area ${a.id}`).join(", ")}`
        : r.checked ? "" : " · not checked against the map"),
    h("span", { class: "row gap mt-4" },
      btn("Hide", hideRoute, "btn slim"),
      btn("Preview again", () => previewPlan(p, true), "btn slim",
          { disabled: pl.routeBusy != null || null, title: "Ask the robot for this route again, not the kept copy" })));
}

function routeSection(row, edited) {
  const r = studio.route && studio.route.id === row.id ? studio.route : null;
  const draftChanged = !!studio.draft && studio.draft.diff.changed.some((c) => c.kind === "areas" && c.id === row.id);
  return h("div", { class: "routebox" },
    h("div", { class: "row gap wrap" },
      btn(studio.routeBusy ? "Planning…" : "Preview the route", () => previewRoute(row.id, "robot"), "btn slim",
          { disabled: studio.routeBusy || null, "data-key": "route:robot", title: "Ask the robot to plan this area's mowing route (about 10 s). It only computes; nothing changes." }),
      draftChanged ? btn("Preview the draft's outline", () => previewRoute(row.id, "draft"), "btn slim",
          { disabled: studio.routeBusy || null, "data-key": "route:draft", title: "The same, for the outline in your draft (before it is sent)" }) : null,
      r ? btn("Hide", hideRoute, "btn slim", { "data-key": "route:hide" }) : null),
    r ? h("p", { class: "small m-0 mt-6" },
      h("b", null, r.total_time_s ? `About ${dur(r.total_time_s)}` : "Route"), ` · ${num(r.length_m / 1000, 1)} km of driving · `,
      h("span", { class: "muted" }, r.source === "draft" ? "the draft's outline, saved settings" : "as on the robot"),
      h("span", { class: "muted tiny block" }, "Sky blue is where it starts, amber where it ends.")) : null,
    edited ? h("p", { class: "muted tiny m-0 mt-4" }, "The preview uses the settings saved on the robot: save first to see your changes in it.") : null);
}

// One setting row, drawn the way the app draws it (levels, choices, sliders, -/+). `fine` (Fine control) swaps in finer
// steps and plain number boxes; a choice the robot value of which is not matched yet cannot be picked.
function settingRow(f, ctx) {
  const { cur, pw, fine, locked, locks, setEdit, same } = ctx;
  const control = f.control || (f.type === "bool" ? "bool" : f.levels ? "levels" : f.editable ? "number" : "value");
  if (control === "pending") {
    return h("div", { class: "pwrow ro", title: f.help },
      h("span", { class: "small" }, f.label),
      h("span", { class: "muted small" }, f.options ? f.options.map((o) => o[1]).join(" · ") : "", " ", tag(f.pending || "not matched yet")));
  }
  const v = f.key in pw.edits ? pw.edits[f.key] : getPath(cur, f.key);
  const show = f.show, unit = show ? show.unit : f.unit || "";
  const shown = (x) => (show && typeof x === "number" ? Number((x / show.per).toFixed(show.digits)) : x);
  // f.round: the robot's own grid (pathway offsets: 0.1 m); a slider's inch step lands ~1 mm off it, so snap back
  const snap = (x) => (f.round !== undefined && Math.abs(x - Number(x.toFixed(f.round))) <= 0.005 ? Number(x.toFixed(f.round)) : x);
  const stored = (n) => (show ? snap(Number((n * show.per).toFixed(4))) : n);
  const tidy = (x) => (typeof x === "number" && !Number.isInteger(x) ? Number(x.toFixed(3)) : x);
  const ro = !f.editable || !!locks[f.key];
  const off = locked || ro || null;
  const optLabel = (x) => (f.options || []).find((o) => o[0] !== null && same(o[0], x))?.[1];
  const known = (x) => (f.known && f.known[String(x)] ? ` (${f.known[String(x)]})` : "");
  const text = (x) => (f.type === "bool" ? (x ? "on" : "off")
    : optLabel(x) || `${tidy(shown(x)) ?? "—"}${unit ? ` ${unit}` : ""}${known(x)}${f.levels?.find((l) => same(l[0], x)) ? ` · ${f.levels.find((l) => same(l[0], x))[1]}` : ""}`);
  const step = show ? (fine ? show.fine ?? show.adv_step ?? show.step : show.step) : (fine ? f.fine ?? f.step : f.step);
  const numberBox = () => {
    const lo = shown(f.min), hi = shown(f.max);
    return h("span", { class: "row gap items-center" },
      h("input", { class: "field pwnum", type: "number", min: lo, max: hi, step, value: tidy(shown(v)), "data-key": `pw:${f.key}`,
                   "aria-label": f.label, title: f.help, disabled: off,
                   onchange: (e) => {
                     const raw = e.target.value.trim(), n = Number(raw);
                     if (raw === "" || !Number.isFinite(n) || n < lo || n > hi || (f.integer && !Number.isInteger(n))) {
                       if (raw !== "") toast(`${f.label}: ${lo} to ${hi} ${unit}${f.integer ? ", whole numbers" : ""}`.trim());
                       renderStudioPanel();
                       return;
                     }
                     setEdit(f.key, stored(n));
                   } }),
      h("span", { class: "muted small" }, unit));
  };
  let ctl, stack = false;
  if (control === "value" || (ro && ["number", "slider", "table"].includes(control))) {
    ctl = h("span", { class: "muted small mono", title: locks[f.key] ? `Read-only: ${locks[f.key]}` : f.help }, text(v));
  } else if (control === "bool") {
    ctl = h("label", { class: "switch", title: f.help },
      h("input", { type: "checkbox", role: "switch", "aria-label": f.label, "data-key": `pw:${f.key}`, checked: v || null,
                   disabled: off, onchange: (e) => setEdit(f.key, e.target.checked) }),
      h("span", { class: "track", "aria-hidden": "true" }));
    const pic = f.diagram ? settingDiagram(f.key, v) : null;
    if (pic) { stack = true; ctl = h("span", { class: "levels" }, ctl, pic); }
  } else if ((control === "levels" || (control === "choice" && f.min !== undefined)) && fine && !ro) {
    ctl = numberBox();
  } else if (control === "levels" || control === "choice") {
    const opts = control === "levels" ? f.levels : f.options;
    const on = opts.find((o) => o[0] !== null && same(o[0], v));
    // f.conflicts: an option the app refuses while another setting has a value (Spiral with U-Turn), checked against
    // what is about to be saved, so picking one crosses out the other
    const now = (k) => (k in pw.edits ? pw.edits[k] : getPath(cur, k));
    const clash = (x) => (f.conflicts || []).find((c) => same(c.value, x) && same(now(c.key), c.other));
    const clashes = opts.map(([x]) => clash(x)).filter((c) => c && !(on && same(on[0], c.value)));
    stack = true;
    ctl = h("span", { class: "levels" },
      h("span", { class: "seg slimseg", role: "group", "aria-label": f.label }, opts.map(([x, name]) => h("button", {
        type: "button", class: on && x !== null && same(on[0], x) ? "on" : "", "aria-pressed": String(!!on && x !== null && same(on[0], x)),
        title: x === null ? `${name}: not matched to the robot yet` : clash(x) ? clash(x).why
          : control === "levels" ? `${name}: ${x} ${unit}` : name,
        "data-key": `pw:${f.key}:${x}`, disabled: off || x === null || !!clash(x) || null, onclick: () => setEdit(f.key, x) }, name))),
      on ? (control === "levels" ? h("span", { class: "muted tiny" }, `${v} ${unit}`) : null)
         : (v === null || v === undefined) && locks[f.key] ? null          // the lock line below says why
         : h("span", { class: "muted tiny" }, v === null || v === undefined ? "not read"
           : `stored ${tidy(shown(v))}${unit ? ` ${unit}` : ""}${known(v)}${control === "levels" ? " (set with Fine control)" : ""}`),
      clashes.map((c) => h("span", { class: "muted tiny", "data-key": `pw:${f.key}:clash` }, c.why)),
      f.diagram && on ? settingDiagram(f.key, v) : null);
  } else if (control === "slider") {
    const lo = show ? f.min / show.per : f.min, hi = show ? f.max / show.per : f.max;   // unrounded: the steps start on the grid
    const label = (x) => `${Number(x).toFixed(show ? show.digits : 0)}${unit ? ` ${unit}` : ""}`;
    const out = h("span", { class: "sliderval mono small" }, label(shown(v)));
    ctl = h("span", { class: "sliderctl" },
      h("input", { type: "range", min: lo, max: hi, step, value: shown(v), "aria-label": f.label, title: f.help,
                   "data-key": `pw:${f.key}`, disabled: off,
                   oninput: (e) => { out.textContent = label(e.target.value); },
                   onchange: (e) => setEdit(f.key, stored(Number(e.target.value))) }),
      out);
  } else if (control === "table") {
    // Mowing height: − and + walk the app's table for the mower head (f.options, lowest cut first); a stored value
    // off the table steps to the nearest one in that direction. Below f.low_below (in, or cm in metric), the app's
    // warning shows.
    const opts = f.options || [], lowUnit = f.low_unit || "in";
    const inch = (x) => { const o = opts.find((p) => same(p[0], x)); return o ? parseFloat(o[1]) : null; };
    const i = opts.findIndex((o) => same(o[0], v)), cur = inch(v);
    const lower = i > 0 ? opts[i - 1] : i < 0 ? [...opts].reverse().find((o) => o[0] > v) : null;     // higher position = lower cut
    const higher = i >= 0 && i < opts.length - 1 ? opts[i + 1] : i < 0 ? opts.find((o) => o[0] < v) : null;
    const low = cur !== null && f.low_below !== undefined && cur < f.low_below;
    stack = low;
    ctl = h("span", { class: "levels" },
      h("span", { class: "row gap items-center" },
        h("button", { type: "button", class: "ibtn stepbtn", disabled: off || !lower || null, "aria-label": `Lower ${f.label}`,
                      "data-key": `pw:${f.key}:-`, onclick: () => setEdit(f.key, lower[0]) }, "−"),
        h("span", { class: "mono small stepval" }, cur !== null ? `${cur.toFixed(1)} ${lowUnit}` : `stored ${v}${known(v)}`),
        h("button", { type: "button", class: "ibtn stepbtn", disabled: off || !higher || null, "aria-label": `Raise ${f.label}`,
                      "data-key": `pw:${f.key}:+`, onclick: () => setEdit(f.key, higher[0]) }, "+")),
      low ? h("span", { class: "tiny warntext" }, `Below ${f.low_below} ${lowUnit}: Yarbo advises against cutting this low.`)
        : null);
  } else if (control === "stepper") {
    const move = (d) => {
      const n = Math.min(f.max, Math.max(f.min, Number(((typeof v === "number" ? v : 0) + d).toFixed(4))));
      setEdit(f.key, f.integer ? Math.round(n) : n);
    };
    ctl = ro ? h("span", { class: "row gap items-center" },
                h("button", { type: "button", class: "ibtn stepbtn", disabled: true, title: f.help, "aria-label": `Lower ${f.label}` }, "−"),
                h("span", { class: "mono small", title: f.help }, text(v)),
                h("button", { type: "button", class: "ibtn stepbtn", disabled: true, title: f.help, "aria-label": `Raise ${f.label}` }, "+"))
      : fine ? numberBox()
      : h("span", { class: "row gap items-center" },
          h("button", { type: "button", class: "ibtn stepbtn", disabled: off || v <= f.min || null, "aria-label": `Lower ${f.label}`,
                        "data-key": `pw:${f.key}:-`, onclick: () => move(-f.step) }, "−"),
          h("span", { class: "mono small stepval" }, text(v)),
          h("button", { type: "button", class: "ibtn stepbtn", disabled: off || v >= f.max || null, "aria-label": `Raise ${f.label}`,
                        "data-key": `pw:${f.key}:+`, onclick: () => move(f.step) }, "+"));
  } else {
    ctl = numberBox();
  }
  // a lock (the robot's values don't fit the app's, or could not be read) says why on screen, under the control, as
  // docs/dev/ui-design.md asks of anything disabled: a title alone is lost on a touch screen
  const lockWhy = locks[f.key] ? h("span", { class: "muted tiny", "data-key": `pw:${f.key}:lock` }, `Read-only: ${locks[f.key]}.`) : null;
  return h("div", { class: `pwrow${ro ? " ro" : ""}${f.key in pw.edits ? " changed" : ""}${stack || lockWhy ? " stack" : ""}`,
                    title: ro ? `${f.help} ${locks[f.key] ? `Read-only: ${locks[f.key]}.` : "Read-only for now."}` : f.help },
    h("span", { class: "small" }, f.label), ctl, lockWhy);
}

/* A small drawing for a choice, under the control, as the app shows one (drawn for the panel, nothing of the app's):
   the route patterns' lanes and boundary obstacle avoidance on and off. Green: this mow's lanes; dashed: the next
   mow's, turned by the pattern's step; blue dot: where the robot starts; amber: an obstacle. The step turning the
   lanes between mows and what Adaptive and boundary avoidance do on the ground are inferred (docs/dev/map-writes.md). */
const DIA_LANES = [16, 24, 32, 40, 48, 56, 64, 72];
const DIA_SNAKE = `M18 16 ${DIA_LANES.slice(1).map((y, i) => `${i % 2 ? "H18 A4 4 0 0 0" : "H114 A4 4 0 0 1"} ${i % 2 ? 18 : 114} ${y}`).join(" ")} H${DIA_LANES.length % 2 ? 114 : 18}`;
const DIA_ROWS = DIA_LANES.map((y) => `M18 ${y} H114`).join(" ");
const DIAGRAMS = {
  "route_pattern:0": ["Parallel: straight lanes, back and forth", [["lane", DIA_SNAKE], ["start", 18, 16]]],
  "route_pattern:1": ["Spiral: lanes run round the area, from the edge in",
    [["lane", "M16 15 H116 V73 H24 V23 H108 V65 H32 V31 H100 V57 H40 V39 H92 V49 H50"], ["start", 16, 15]]],
  "route_pattern:2": ["Checkerboard: this mow's lanes, and the next mow's turned 90 degrees",
    [["lane", DIA_ROWS], ["next", [22, 34, 46, 58, 70, 82, 94, 106].map((x) => `M${x} 14 V74`).join(" ")]]],
  "route_pattern:3": ["Diamond: this mow's lanes, and the next mow's turned 60 degrees",
    [["lane", DIA_ROWS], ["next", Array.from({ length: 13 }, (_, i) => `M${-36 + 13 * i} 82 L${8 + 13 * i} 6`).join(" "), "inner"]]],
  "route_pattern:4": ["Adaptive: the robot picks the lanes to suit the area's shape",
    [["shape", "M12 62 L36 12 L120 20 L114 78 L26 80 Z"],
     ["lane", [14, 22, 30, 38, 46, 54, 62, 70, 78].map((y) => `M0 ${y} H140`).join(" "), "adapt", "rotate(5.4 66 46)"],
     ["start", 39, 19]]],
  "boundary_avoidance:true": ["On: the edge pass steers round something on the boundary",
    [["ghost", "M28 40 H104 M28 52 H104 M28 64 H104"], ["lane", "M14 74 V14 H50 C56 14 56 31 66 31 C76 31 76 14 82 14 H118 V74 Z"],
     ["obstacle", 66, 12]]],
  "boundary_avoidance:false": ["Off: the edge pass keeps to the boundary line",
    [["ghost", "M28 40 H104 M28 52 H104 M28 64 H104"], ["lane", "M14 74 V14 H118 V74 Z"], ["obstacle", 66, 12]]],
};
const DIA_CLIP = { inner: () => svg("rect", { x: 12, y: 12, width: 108, height: 64, rx: 5 }),
                   adapt: () => svg("path", { d: "M18 61 L39 18 L114 25 L109 73 L29 74 Z" }) };
function settingDiagram(key, v) {
  const d = DIAGRAMS[`${key}:${v}`];
  if (!d) return null;
  const [label, parts] = d;
  const clips = [], kids = [];
  if (!parts.some((p) => p[0] === "shape")) kids.push(svg("rect", { class: "d-area", x: 6, y: 6, width: 120, height: 76, rx: 9 }));
  for (const [kind, a, b, c] of parts) {
    if (kind === "start") kids.push(svg("circle", { class: "d-start", cx: a, cy: b, r: 3.2 }));
    else if (kind === "obstacle") kids.push(svg("circle", { class: "d-obstacle", cx: a, cy: b, r: 7 }));
    else if (kind === "shape") kids.push(svg("path", { class: "d-area", d: a }));
    else {
      const cls = { lane: "d-lane", next: "d-next", ghost: "d-ghost" }[kind];
      let el = svg("path", { class: cls, d: a, ...(c ? { transform: c } : {}) });
      if (b) {
        const id = `dia-clip-${b}`;
        clips.push(svg("clipPath", { id }, DIA_CLIP[b]()));
        el = svg("g", { "clip-path": `url(#${id})` }, el);
      }
      kids.push(el);
    }
  }
  return svg("svg", { class: "dia", viewBox: "0 0 132 88", role: "img", "aria-label": label, "data-key": `pw:${key}:diagram` },
    clips.length ? svg("defs", {}, clips) : null, kids);
}

// An area's head labels (which heads it is for, in the robot's head numbers; app/mapstudio.py AREA_HEADS): a toggle
// each when editing (a draft edit, sent with the area like a rename), tags otherwise. At least one stays on.
const AREA_HEADS = [[3, "Lawn mower"], [1, "Snow blower"], [2, "Blower"], [4, "Smart Cover"]];
function areaHeads(row, canEdit) {
  const on = Array.isArray(row.labels) ? row.labels : null;
  if (on === null) return h("p", { class: "muted small m-0 mt-4" }, "Heads: not in the robot's map");
  // A second click before the first edit lands builds on that one, not on what was on screen (edits run in order).
  const set = (id) => {
    const p = studio.headPending;
    const base = p && p.id === row.id ? p.labels : on;
    const next = base.includes(id) ? base.filter((x) => x !== id) : [...base, id];
    if (!next.length) { toast("An area is for at least one head"); return; }
    const mine = studio.headPending = { id: row.id, labels: next };
    draftEdit({ op: "labels", kind: "areas", id: row.id, labels: next })
      .finally(() => { if (studio.headPending === mine) studio.headPending = null; });
  };
  const shown = canEdit ? AREA_HEADS : AREA_HEADS.filter(([id]) => on.includes(id));
  return h("div", { class: "row gap headtags", style: "flex-wrap:wrap;margin:6px 0 0" },
    shown.length ? shown.map(([id, name]) => canEdit
      ? h("button", { type: "button", class: `btn slim headtag h${id}`, "aria-pressed": String(on.includes(id)),
                      "data-key": `head-${id}`, title: on.includes(id) ? `For the ${name.toLowerCase()}: click to remove`
                        : `Not for the ${name.toLowerCase()}: click to add`, onclick: () => set(id) }, name)
      : h("span", { class: `headtag h${id}`, "aria-pressed": "true" }, name))
      : h("span", { class: "muted small" }, "No heads set in the app"));
}

// Settings per head: the robot keeps each head's settings in a record of its own, so a feature shows a tab for each
// head it can be used with, Mow / Blow / Snow (one head: no tab bar). An area's heads are its labels; lawn mower (3),
// no labels, or labels the map leaves out (the server then reads the area's record and keeps it read-only for another
// head's area) is the mow settings editor. A pathway can be used with any of them; a sidewalk of head type 1 is the snow
// blower's. The open tab follows the head on the robot when it is one of them. The mow settings are edited here, the
// snow blower's are shown read-only (snowSettings), the others say they are set in the app.
const HEAD_TABS = {
  3: ["Mow", null],
  2: ["Blow", "Set in the Yarbo app: the panel doesn't read the blower's settings yet."],
  1: ["Snow", null],
  4: ["Smart Cover", null],
};
const TAB_ORDER = [3, 2, 1, 4];
const ATTACHED_LABEL = { 1: 1, 2: 2, 3: 3, 4: 4, 5: 3, 10: 3 };   // HeadMsg.head_type → its area label (app/heads.py)
function featureHeads(row) {
  if (row.kind === "pathways") return [3, 2, 1, 4];
  if (row.kind === "sidewalks") return row.head_type === 1 ? [1] : row.head_type === 4 ? [4] : [];
  const labels = Array.isArray(row.labels) ? row.labels.filter((x) => HEAD_TABS[x]) : null;
  return labels && labels.length ? TAB_ORDER.filter((x) => labels.includes(x)) : [3];
}
// The tabs are the toolkit's tabs() (web/app.js), in each head's colour: one tab in the Tab order (the open one),
// Left/Right (and Home/End) move between them and open the one moved to (docs/dev/ui-design.md → Accessibility).
function pickHeadTab(id) {
  studio.headTab = id;
  if (id !== 1) studio.snow = null;               // the Snow tab closed: read again when it opens
  if (id !== 4) studio.cover = null;              // ...and the Smart Cover's
  renderStudioPanel();
}
function headSettings(row) {
  const heads = featureHeads(row);
  if (!heads.length) return null;
  const attached = ATTACHED_LABEL[(((typeof state !== "undefined" && state.status) || {}).robot || {}).head_type];
  const picked = heads.includes(studio.headTab) ? studio.headTab : heads.includes(attached) ? attached : heads[0];
  const body = picked === 3 ? mowSettings(row) : picked === 1 ? snowSettings(row) : picked === 4 ? coverSettings(row)
    : h("div", { class: "tidybox", "data-key": `headnote-${picked}` },
        h("p", { class: "label m-0" }, `${HEAD_TABS[picked][0]} settings`),
        h("p", { class: "muted small m-0" }, HEAD_TABS[picked][1]));
  if (heads.length === 1) return body;
  return [tabs(heads.map((id) => ({ id, label: HEAD_TABS[id][0], cls: `headtag h${id}` })), picked, pickHeadTab,
               "Settings for each head", { key: "headtab", controls: "headpanel", cls: "headtabs mt-8" }),
    h("div", { role: "tabpanel", id: "headpanel", "aria-label": `${HEAD_TABS[picked][0]} settings` }, body)];
}

// The Smart Cover's settings for an area, pathway or patrol line (#321): read from the robot, read only, with the
// app's names; a value the panel can't name shows the robot's number. Changed in the Yarbo app.
function loadCover(kind, id) {
  const sc = studio.cover = { kind, id, loading: true, data: null, error: null, at: null };
  getJSON(`/api/smart-cover/${kind}/${id}`)
    .then((d) => { sc.data = d; sc.at = Date.now() / 1000; })
    .catch((e) => { sc.error = e.message; })
    .finally(() => { sc.loading = false; if (studio.cover === sc) renderStudioPanel(); });
  return sc;
}
function coverSettings(row) {
  const kind = row.kind;
  if (!onRobot(kind, row.id)) {
    return h("div", { class: "tidybox" }, h("p", { class: "label m-0" }, "Smart Cover settings"),
      h("p", { class: "muted small m-0" }, "Save the draft to the robot first."));
  }
  const mine = studio.cover && studio.cover.id === row.id && studio.cover.kind === kind;
  const sc = mine ? studio.cover : loadCover(kind, row.id);
  const read = () => { if (!sc.loading) { loadCover(kind, row.id); renderStudioPanel(); } };
  const head = cardHead(["Smart Cover settings ", tag("read only", "")],
    btn("Refresh", read, "btn slim", { "aria-disabled": sc.loading ? "true" : null, "data-key": "cover:refresh",
                                       title: "Read the settings from the robot again" }));
  const box = (...kids) => h("div", { class: "tidybox", "data-key": "cover" }, head, ...kids);
  if (sc.loading) return box(stateLine("loading", "Loading…"));
  if (sc.error) return box(stateLine("error", `Could not load the Smart Cover settings: ${String(sc.error).replace(/\.$/, "")}.`,
                                     () => { read(); $('[data-key="cover:refresh"]')?.focus({ preventScroll: true }); }));
  const d = sc.data;
  return box(
    h("p", { class: "muted small m-0" }, `Read from the robot ${clock(sc.at)}. Change these in the Yarbo app.`),
    d.id_zero ? h("p", { class: "muted small m-0" }, `The robot answered with id 0. For mower and snow areas that means nothing ` +
      `is saved yet; for the Smart Cover that is inferred, not confirmed.`) : null,
    d.rows.map((f) => h("div", { class: "pwrow ro", title: f.note || null },
      h("span", { class: "small" }, f.label, f.note ? [" ", tip(f.note)] : null),
      h("span", { class: f.named ? "muted small" : "muted small mono" }, f.shown))));
}

function mowSettings(row) {
  const kind = row.kind;
  if (!onRobot(kind, row.id)) {
    return h("div", { class: "tidybox" }, h("p", { class: "label m-0" }, "Mow settings"),
      h("p", { class: "muted small m-0" }, "Save the draft to the robot first: a new pathway gets its settings once it is on the robot."));
  }
  const pw = studio.pw, fine = studio.advanced;
  if (!pw || pw.id !== row.id || pw.kind !== kind) { loadSettings(kind, row.id); return h("div", { class: "tidybox" }, h("p", { class: "muted small" }, "Reading the settings…")); }
  const head = h("div", { class: "row gap", style: "justify-content:space-between;align-items:center" },
    h("p", { class: "label m-0" }, "Mow settings ", tip("Read from the robot just now, laid out as in the Yarbo app. Saving writes to the robot straight away (not to the draft) and reads it back to check; a mismatch puts the old settings back. Fine control adds finer steps and the robot's other values.")),
    h("span", { class: "row gap items-center" },
      h("label", { class: "switch small", title: "Finer steps than the app, and the robot's values the app does not show" },
        h("input", { type: "checkbox", role: "switch", "aria-label": "Fine control", "data-key": "pw:advanced", checked: fine || null,
                     onchange: (e) => { studio.advanced = e.target.checked; savePref("advanced", studio.advanced); renderStudioPanel(); } }),
        h("span", { class: "track", "aria-hidden": "true" }), h("span", { class: "muted small" }, "Fine control")),
      btn("Reload", () => loadSettings(kind, row.id), "btn slim", { disabled: pw.loading || pw.saving || null, title: "Read the settings from the robot again" })));
  if (pw.loading) return h("div", { class: "tidybox" }, head, h("p", { class: "muted small m-0" }, "Reading the settings…"));
  if (pw.error) return h("div", { class: "tidybox" }, head, h("p", { class: "small", style: `margin:0;color:${AMBER}` }, `Could not read them: ${pw.error}`));
  const { settings: cur, blocked, locks = {} } = pw.data;
  const same = (a, b) => (typeof a === "number" && typeof b === "number" ? Math.abs(a - b) < 1e-4 : a === b);
  const ctx = { cur, pw, fine, locks, same, locked: !!blocked || pw.saving,
    setEdit: (k, v) => { if (same(v, getPath(cur, k))) delete pw.edits[k]; else pw.edits[k] = v; renderStudioPanel(); } };
  const fields = pw.data.fields.filter((f) => f.simple !== false || fine);       // pathways: their raw extras with Fine control
  const sections = [];
  for (const f of fields) {
    const name = f.section || "";
    if (name === "Not in the app" && !fine) continue;
    if (!sections.length || sections[sections.length - 1].name !== name) sections.push({ name, fields: [] });
    sections[sections.length - 1].fields.push(f);
  }
  const body = sections.map((sec) => {
    const rows = sec.fields.map((f) => settingRow(f, ctx));
    if (sec.name === "Area settings" && pw.data.labels) {
      rows.push(h("div", { class: "pwrow ro", title: "The area's labels in the app (the area's own record)" },
        h("span", { class: "small" }, "Labels"), h("span", { class: "muted small" }, pw.data.labels.join(", ") || "none")));
    }
    if (sec.name === "Advanced settings") {
      return fold({ summary: h("span", { class: "pwgroup" }, "Advanced settings"), open: studio.appAdvOpen,
                    ontoggle: (now) => { studio.appAdvOpen = now; savePref("appAdvOpen", now); }, cls: "pwsection" },
        rows);
    }
    return [sec.name ? h("p", { class: "muted tiny pwgroup" }, sec.name) : null, rows];
  });
  const n = Object.keys(pw.edits).length, undo = studio.pwUndo[`${kind}:${row.id}`];
  return h("div", { class: "tidybox" }, head,
    pw.data.defaults ? h("p", { class: "muted small m-0" }, `On the robot's defaults: these were never set for this ${pw.kind === "deadends" ? "dead end" : "area"}.`) : null,
    "mower_head" in pw.data ? h("p", { class: "muted tiny m-0", "data-key": "pw:mowerhead" }, pw.data.mower_head
      ? `Mowing heights are the app's for the ${pw.data.mower_head === 5 ? "Mower Pro" : "mower"} (${pw.data.mower_head_from}).`
      : "Mowing height and Boundary obstacle avoidance are read-only until the panel sees a mower head: they depend on which mower it is.") : null,
    body,
    blocked ? h("p", { class: "small", style: `margin:0;color:${AMBER}` }, `Read-only now: ${blocked}.`) : null,
    h("div", { class: "row gap wrap" },
      btn(pw.saving ? "Saving…" : n ? `Save ${n} change${n > 1 ? "s" : ""} to the robot` : "Save to the robot",
          () => saveSettings(kind, row.id, { ...pw.edits }), "btn slim pri",
          { disabled: !n || ctx.locked || null, title: blocked || "Writes to the robot now, then reads it back to check", "data-key": "pw:save" }),
      n ? btn("Reset", () => { pw.edits = {}; renderStudioPanel(); }, "btn slim", { disabled: pw.saving || null, "data-key": "pw:reset" }) : null,
      undo && !n ? btn(undo.put_back ? "Undo restore" : "Undo last save", () => saveSettings(kind, row.id, undo, "Undone"), "btn slim",
                       { disabled: ctx.locked || null, title: undo.put_back ? "Put back the settings from before the restore" : "Put back the values from before your last save", "data-key": "pw:undo" }) : null,
      kind === "areas" && !pw.data.defaults && !n ? btn("Restore defaults", () => restoreDefaults(row.id), "btn slim",
          { disabled: ctx.locked || null, title: blocked || "Put every mow setting of this area back to the robot's defaults, as the app's restore does", "data-key": "pw:defaults" }) : null),
    kind === "areas" ? routeSection(row, n > 0) : null);
}

/* Snow settings: a snow blower area's, pathway's or sidewalk's (read_area_params / read_pathway_params /
   read_sidewalk_params, from a static read of the app: docs/dev/map-writes.md). The server gives each row its section,
   the app's label and the value as shown (the stored number first); a row the static read settled is `editable`, with
   its control, and is drawn by settingRow like the mow settings. Saving writes to the robot (save_area_params /
   save_pathway_params / save_sidewalk_params), reads back and puts the old values back on a mismatch. Fine control
   adds the robot's other values. */
const snowSame = (a, b) => (typeof a === "number" && typeof b === "number" ? Math.abs(a - b) < 1e-4 : a === b);
function loadSnow(kind, id, keepEdits = null) {
  const sn = { kind, id, loading: true, data: null, error: null, edits: keepEdits || {}, saving: false };
  studio.snow = sn;
  sendJSON("GET", `/api/snow-settings/${kind}/${id}`)
    .then((d) => {
      sn.data = d;
      // Edits kept after a failed save stay only where the fresh read still lets them be made and still changes
      // something (a second pass is not editable once Work twice went off in the app meanwhile).
      for (const [k, v] of Object.entries(sn.edits)) {
        const f = (d.fields || []).find((x) => x.key === k);
        if (!f || !f.editable || snowSame(v, getPath(d.record || {}, k))) delete sn.edits[k];
      }
    }, (e) => { sn.error = (e && e.message) || "no answer"; })
    .finally(() => { sn.loading = false; if (studio.snow === sn) renderStudioPanel(); });
  return sn;
}
const SNOW_NOUN = { areas: "area", pathways: "pathway", sidewalks: "sidewalk" };
// A value as the confirm lists it: the option's name where the row has one, else the number.
const snowValue = (f, v) => {
  const o = ((f && f.options) || []).find((x) => snowSame(x[0], v));
  return o ? String(o[1]) : v === undefined || v === null ? "—" : String(v);
};
async function saveSnow(sn) {
  const n = Object.keys(sn.edits).length, noun = SNOW_NOUN[sn.kind];
  if (!n || sn.saving) return;
  const items = Object.entries(sn.edits).map(([k, v]) => {
    const f = ((sn.data && sn.data.fields) || []).find((x) => x.key === k);
    const old = getPath((sn.data && sn.data.record) || {}, k);
    return `${f ? `${f.section} · ${f.label}` : k}: ${snowValue(f, old)} → ${snowValue(f, v)}`;
  });
  // A write to the robot asks first (docs/dev/ui-design.md → Confirming), listing each change.
  const yes = await confirmDialog({
    title: `Save ${n} snow setting${n === 1 ? "" : "s"} for this ${noun} to the robot?`,
    text: "The robot gets them now, after a map backup; the panel reads them back and puts the old ones back if they "
          + "don't match.",
    items, action: "Save to robot", returnTo: '[data-key="snow:save"]' });
  if (!yes || studio.snow !== sn) return;
  sn.saving = true;
  renderStudioPanel();
  let failed = false;
  try {
    const r = await sendJSON("PUT", `/api/snow-settings/${sn.kind}/${sn.id}`, { changes: { ...sn.edits } });
    const bk = robotBackupText(r.robot_backup);
    if (r.ok && r.unchanged) toast("Nothing to change: the robot already has these settings.");
    else if (r.ok) toast(`Saved: the robot has the new settings (read back and checked).${bk}`);
    else {
      failed = !r.unverified;
      const lost = r.rollback_ok === false ? " The previous settings could NOT be put back; check in the app." : "";
      toast(`Not saved: ${r.error}.${lost}${bk}`);
    }
  } catch (e) {
    failed = true;
    toast(`Not saved: ${e.message}${robotBackupText(e.data?.robot_backup)}`);
  }
  sn.saving = false;
  if (studio.snow === sn) { loadSnow(sn.kind, sn.id, failed ? sn.edits : null); renderStudioPanel(); }
}
// The settings read stays while its feature's Snow tab is open (a redraw, Fine control) and is forgotten when the
// selection or the tab moves on, so coming back reads them again (they may have been changed in the app meanwhile).
function forgetSnow(sel) {
  if (studio.snow && (!sel || sel.kind !== studio.snow.kind || sel.id !== studio.snow.id)) studio.snow = null;
}
function snowSettings(row) {
  const kind = row.kind, fine = studio.advanced;
  const mine = studio.snow && studio.snow.id === row.id && studio.snow.kind === kind;
  const sn = mine ? studio.snow : loadSnow(kind, row.id);
  // Refresh is drawn in every state and stays focusable while loading (aria-disabled, not disabled), so keyboard focus
  // stays on it across the redraws, a failed read included. Try again is the state line's own button, gone once the
  // read starts: focus moves to Refresh, which does the same thing, rather than dropping to the page.
  const read = () => { if (!sn.loading && !sn.saving) { loadSnow(kind, row.id); renderStudioPanel(); } };
  const retry = () => { read(); $('[data-key="snow:refresh"]')?.focus({ preventScroll: true }); };
  const fineSwitch = h("label", { class: "switch small", title: "Show the robot's values the app does not show" },
    h("input", { type: "checkbox", role: "switch", "aria-label": "Fine control", "data-key": "snow:advanced",
                 checked: fine || null,
                 onchange: (e) => {
                   studio.advanced = e.target.checked;
                   savePref("advanced", studio.advanced);
                   renderStudioPanel();
                 } }),
    h("span", { class: "track", "aria-hidden": "true" }), h("span", { class: "muted small" }, "Fine control"));
  // The robot's body (the server works it out from the serial, which never reaches the page) picks the app's auger
  // table and, where the panel can tie it to one, the deflector's formula; the rows come worked out from the server.
  const body = sn.data && sn.data.body;
  const head = cardHead(["Snow settings ",
      tip("Read from the robot and laid out as in the Yarbo app. Each value is the number the robot stores, with the "
          + "app's name for it where the panel can tell. Saving writes to the robot straight away (not to the draft) "
          + "and reads it back to check; a mismatch puts the old settings back. Fine control adds the robot's values "
          + "the app does not show. "
          + (!sn.data ? ""
             : body ? `The panel reads this robot's body from its serial number as ${body}, the app's name for it, and `
                      + "uses that body's numbers where it knows them."
             : "Where the app's numbers depend on the robot's body and the panel can't tell it from the serial "
               + "number, both are given."))],
    h("span", { class: "row gap items-center" }, sn.error ? null : fineSwitch,
      btn("Refresh", read, "btn slim", { "aria-disabled": sn.loading || sn.saving ? "true" : null,
                                         "data-key": "snow:refresh",
                                         title: "Read the settings from the robot again" })));
  const box = (...kids) => h("div", { class: "tidybox", "data-key": "snow" }, head, ...kids);
  if (sn.loading) return box(stateLine("loading", "Loading…"));
  if (sn.error) {
    const why = String(sn.error).replace(/\.$/, "");
    return box(stateLine("error", `Could not load the snow settings: ${why}.`, retry));
  }
  const blocked = sn.data.blocked;
  const same = snowSame;
  const cur = sn.data.record || {};
  const ctx = { cur, pw: sn, fine: false, locks: {}, same, locked: !!blocked || sn.saving,
    setEdit: (k, v) => {
      if (same(v, getPath(cur, k))) delete sn.edits[k]; else sn.edits[k] = v;
      renderStudioPanel();
    } };
  const fields = (sn.data.fields || []).filter((f) => fine || f.section !== "Not in the app");
  const sections = [];
  for (const f of fields) {
    const last = sections[sections.length - 1];
    if (!last || last.name !== f.section) sections.push({ name: f.section, rows: [] });
    sections[sections.length - 1].rows.push(f.editable
      ? [settingRow(f, ctx), f.note && !(f.key in sn.edits)
          ? h("p", { class: "muted tiny m-0 snownote" }, `On the robot: ${f.note}`) : null]
      : h("div", { class: "pwrow ro", title: f.help },
          h("span", { class: "small" }, f.label),
          h("span", { class: /^[\d−-]/.test(f.shown || "") ? "muted small mono" : "muted small" }, f.shown ?? "—")));
  }
  const n = Object.keys(sn.edits).length;
  return box(
    sn.data.defaults ? h("p", { class: "muted small m-0",
                                title: "The Yarbo app saves these when its settings page is opened, even with nothing "
                                       + "changed." },
      `On the robot's defaults: nothing is saved for this ${SNOW_NOUN[kind]} yet.`) : null,
    sections.map((sec) => [h("p", { class: "muted tiny pwgroup" }, sec.name), sec.rows]),
    blocked ? h("p", { class: "small snowwarn m-0" }, `Read-only now: ${blocked}.`) : null,
    h("div", { class: "row gap wrap" },
      btn(sn.saving ? "Saving…" : n ? `Save ${n} change${n > 1 ? "s" : ""} to the robot` : "Save to the robot",
          () => saveSnow(sn), "btn slim pri",
          { disabled: !n || ctx.locked || null, "data-key": "snow:save",
            title: blocked || "Writes to the robot now, then reads it back to check" }),
      n ? btn("Reset", () => { sn.edits = {}; renderStudioPanel(); }, "btn slim",
              { disabled: sn.saving || null, "data-key": "snow:reset" }) : null));
}

function tidySection(row) {
  if (!TIDY_KINDS.has(row.kind)) return null;
  const t = studio.tidy && studio.tidy.key === keyOf(row) ? studio.tidy : null;
  const tools = TIDY_TOOLS.filter(([id]) => !LINE_KINDS.has(row.kind) || (id !== "round" && id !== "square"));
  const res = t && t.result, rule = BIAS_NOTE[row.kind];
  let body = null;
  if (t && t.loading) body = h("p", { class: "muted small m-0" }, "Working it out…");
  else if (res && res.ok) {
    body = h("div", { class: "tidyres row gap wrap" },
      h("span", { class: "small grow", title: "The dashed blue outline on the map is the result" },
        `${TOOL_LABEL[t.tool]}: ${res.before} → ${res.after} pts · moves ≤ ${Math.round(res.max_move * 100)} cm`),
      btn("Apply", () => draftEdit({ op: "tidy", kind: row.kind, id: row.id, tool: t.tool, tol: t.tol }), "btn slim pri",
          { disabled: studio.busy || null, title: "Put the result in the draft" }),
      btn("Cancel", () => { clearTidy(); renderStudioPanel(); }));
  } else if (res) {
    const need = res.needs_tol ? Math.ceil(res.needs_tol * 100) : null;
    body = h("div", { class: "tidyres row gap wrap" },
      h("span", { class: "small", style: `flex:1;color:${AMBER}`, title: need ? capital(res.why) : null },
        need ? `${TOOL_LABEL[t.tool]} needs ${need} cm` : `${TOOL_LABEL[t.tool]}: ${res.why}.`),
      need ? btn(`Use ${need} cm`, () => { setTol(need); previewTidy(row, t.tool); }) : null);
  }
  return h("div", { class: "tidybox" },
    h("div", { class: "row gap wrap" },
      h("span", { class: "label m-0", title: rule }, "Tidy"),
      tools.map(([id, label, title]) => h("button", { type: "button", class: `btn slim${t && t.tool === id ? " on" : ""}`,
        title: `${title}. ${rule}`, disabled: studio.busy || null, onclick: () => previewTidy(row, id) }, label)),
      tolChip("sel", () => (t ? previewTidy(row, t.tool) : renderStudioPanel()))),
    body);
}

function issuesByShape() {
  const list = studio.draft ? studio.draft.issues : (studio.data.issues || []);
  const out = new Map();
  for (const i of list) {
    if (i.id == null) continue;
    const k = `${i.kind}:${i.id}`;
    if (!out.has(k)) out.set(k, []);
    out.get(k).push(i);
  }
  return out;
}

function shapesCard() {
  const feats = activeFeatures();
  if (!feats.length) return card("Shapes", h("p", { class: "muted small" }, "The map has not been read yet."));
  const groups = KIND_ORDER.map((k) => [k, feats.filter((f) => f.kind === k)]).filter(([, l]) => l.length);
  const sel = studio.sel && keyOf(studio.sel), locked = !!studio.compare;
  const rv = studio.review && studio.review.rows ? studio.review : null;
  const sugg = rv ? new Map(rv.rows.map((x) => [keyOf(x), x])) : null;
  const issues = issuesByShape();

  const rowEl = (f) => {
    const k = keyOf(f), renaming = isRenaming(f, "list"), iss = issues.get(k) || [], s = sugg && sugg.get(k);
    const issueText = iss.map((i) => `${i.msg}${!studio.draft ? " (already on the robot)" : ""}`).join("\n");
    const dot = iss.length ? h("span", { class: "idot", tabindex: "0", role: "img", title: issueText, "aria-label": issueText,
      style: `background:${iss.some((i) => i.level === "error") ? CORAL : AMBER}` }) : null;
    let right;
    if (s && s.ok) right = h("span", { class: "muted tiny", title: `Moves at most ${Math.round(s.max_move * 100)} cm` }, `${TOOL_LABEL[s.tool]} · ${s.before} → ${s.after}`);
    else if (s) right = btn(`${TOOL_LABEL[s.tool]}: use ${Math.ceil(s.needs_tol * 100)} cm`, (e) => { e.stopPropagation(); setTol(Math.ceil(s.needs_tol * 100)); findCleanups(); },
                            "btn slim", { title: `${TOOL_LABEL[s.tool]} needs a tolerance of ${Math.ceil(s.needs_tol * 100)} cm`, "data-key": `use:${k}` });
    else right = h("span", { class: "muted tiny" }, f.area_m2 != null ? fmtM2(f.area_m2) : fmtM(f.length_m));
    const pick = () => selectFeature({ kind: f.kind, id: f.id }, true);
    return h("div", { class: `shaperow${k === sel ? " on" : ""}`, onclick: (e) => { if (!renaming && e.target === e.currentTarget) pick(); },
        onmouseenter: () => hoverShape(f), onmouseleave: () => hoverShape(null), onfocusin: () => hoverShape(f), onfocusout: () => hoverShape(null),
        onkeydown: (e) => {
          if (e.key !== "F2" || e.target.closest("input")) return;
          e.preventDefault();
          e.stopPropagation();                   // the document's F2 would rename the selected shape instead
          startRename(f, "list");
        } },
      s && s.ok ? h("input", { type: "checkbox", checked: rv.picked.has(k) || null, "aria-label": `Tidy ${featName(f)}`, "data-key": `tick:${k}`,
        onchange: (e) => { if (e.target.checked) rv.picked.add(k); else rv.picked.delete(k); showReviewGhosts(); renderStudioPanel(); } }) : null,
      renaming ? nameEditor(f)
        : h("button", { type: "button", class: "shapebtn", "data-key": `row:${k}`, "aria-current": k === sel ? "true" : null, onclick: pick },
            f.start_id !== undefined
              ? h("span", { class: "shapetext" }, h("span", { class: "ellipsis" }, featName(f)), h("span", { class: "muted tiny ellipsis" }, pathJoins(f)))
              : h("span", { class: "ellipsis" }, featName(f)),
            f.enable === false ? tag("off") : null),
      renaming ? null : dot,
      renaming ? null : right,
      !renaming && editable(f) && !locked ? ibtn("pencil", `Rename ${featName(f)} (F2)`, (e) => { e.stopPropagation(); startRename(f, "list"); },
                                                 { class: "ibtn rowedit", "data-key": `pen:${k}` }) : null);
  };

  let reviewBar = null;
  if (studio.review && studio.review.loading) reviewBar = h("p", { class: "muted small m-0 mb-6" }, "Checking every shape…");
  else if (rv) {
    const okRows = rv.rows.filter((x) => x.ok), picked = okRows.filter((x) => rv.picked.has(keyOf(x)));
    const more = rv.rows.length - okRows.length;
    reviewBar = h("div", { class: "reviewbar" },
      h("span", { class: "small grow" }, rv.rows.length ? `${okRows.length} to tidy${more ? ` · ${more} need more tolerance` : ""}` : `Nothing to tidy at ${Math.round(rv.tol * 100)} cm`),
      okRows.length ? btn(`Apply ${picked.length}`, () => draftEdit({ op: "tidy_many", tol: rv.tol, items: picked.map((x) => ({ kind: x.kind, id: x.id, tool: x.tool })) }),
        "btn slim pri", { disabled: locked || studio.busy || !picked.length || null, title: "Put the ticked cleanups in the draft as one edit (one Undo)" }) : null,
      ibtn("x", "Close the suggestions", () => { studio.review = null; clearTidy(); renderStudioPanel(); }));
  }
  return h("div", { class: "card" },
    cardHead(`Shapes · ${feats.length}`,
      h("span", { class: "row gap" },
        tolChip("list", () => (rv ? findCleanups() : renderStudioPanel())),
        rv || (studio.review && studio.review.loading) ? null
          : btn("Tidy all…", findCleanups, "btn slim", { disabled: locked || null,
              title: "Suggest one cleanup per shape (shown dashed on the map); tick the ones you want and apply them as one draft edit" }))),
    reviewBar,
    groups.map(([k, list]) => h("div", { class: "fgroup" },
      h("p", { class: "small fhead" }, h("span", { class: "row gap" }, swatch(k), `${KIND_NAME[k]} · ${list.length}`,
        DRAFT_ONLY.has(k) ? [tag("draft only"), tip("Changes to these stay in the draft: they cannot be sent to the robot yet.")] : null)),
      list.map(rowEl))),
    !studio.draft && (studio.data.issues || []).length ? fold({ summary: h("span", { class: "muted small" },
        `${studio.data.issues.length} issue${studio.data.issues.length === 1 ? "" : "s"} on the robot's map`), cls: "issuefold" },
      h("div", { class: "linklist" }, studio.data.issues.map(issueRow))) : null);
}

/* ------------------------------------------------------------ tidy state */
function showGhost(geoms) {
  setSource("studio-ghost", { type: "FeatureCollection", features: geoms.filter(Boolean).map((g) => ({ type: "Feature", properties: {}, geometry: g })) });
}
let previewSeq = 0;
function forgetPreviews() {
  previewSeq++;
  studio.review = null;
  studio.tidy = null;
  setSource("studio-ghost", EMPTY);
}
function clearTidy() {
  studio.tidy = null;
  if (studio.review && studio.review.rows) showReviewGhosts(); else setSource("studio-ghost", EMPTY);
}
function tolSlider(onSet) {
  const label = h("span", { class: "muted small", style: "min-width:44px;text-align:right" }, `${studio.tol} cm`);
  return h("div", { class: "row gap" },
    h("input", { type: "range", min: 2, max: 30, step: 1, value: studio.tol, "aria-label": "Tidy tolerance in centimetres",
                 style: "flex:1;accent-color:var(--info)", title: "No part of the outline moves further than this",
                 oninput: (e) => { label.textContent = `${e.target.value} cm`; },
                 onchange: (e) => { setTol(Number(e.target.value)); onSet(); } }),
    label);
}

async function previewTidy(row, tool) {
  const key = keyOf(row), tol = studio.tol / 100, seq = ++previewSeq;
  studio.tidy = { key, tool, tol, loading: true };
  renderStudioPanel();
  let r;
  try { r = await sendJSON("POST", "/api/studio/tidy/preview", { kind: row.kind, id: row.id, tol, tools: [tool] }); }
  catch (e) { if (seq === previewSeq) { toast(e.message); clearTidy(); renderStudioPanel(); } return; }
  if (seq !== previewSeq) return;                                  // superseded meanwhile
  const res = r.tools[tool];
  studio.tidy = { key, tool, tol, result: res };
  showGhost(res && res.ok ? [res.geometry] : []);
  renderStudioPanel();
}

function showReviewGhosts() {
  const rv = studio.review;
  showGhost(rv && rv.rows ? rv.rows.filter((x) => x.ok && rv.picked.has(keyOf(x))).map((x) => x.geometry) : []);
}

async function findCleanups() {
  const seq = ++previewSeq;
  studio.tidy = null;
  studio.review = { loading: true };
  renderStudioPanel();
  try {
    const r = await sendJSON("POST", "/api/studio/tidy/review", { tol: studio.tol / 100 });
    if (seq !== previewSeq) return;                                // the map changed meanwhile
    studio.review = { tol: r.tol, rows: r.rows, picked: new Set(r.rows.filter((x) => x.ok).map(keyOf)) };
  } catch (e) { if (seq !== previewSeq) return; toast(e.message); studio.review = null; }
  showReviewGhosts();
  renderStudioPanel();
}

/* ------------------------------------------------------------- draft tab */
function changeList(d, onPick) {
  const line = (r, color, text) => h("button", { type: "button", class: "linkrow", onclick: () => onPick(r) },
    h("span", { class: "row gap" }, swatch(r.kind), h("span", null, r.name || `${r.label.toLowerCase()} ${r.id}`)), colored(color, text));
  const rows = [
    ...d.added.map((r) => line(r, GREEN, "added")),
    ...d.removed.map((r) => line(r, CORAL, "removed")),
    ...d.changed.map((r) => line(r, AMBER, r.changes.join(" · "))),
  ];
  return rows.length ? h("div", { class: "linklist" }, rows) : stateLine("empty", "No differences.");
}

// Select a changed shape; a removed one is not in the draft, so show where it was.
function focusChange(r, overlay) {
  if (findRow({ kind: r.kind, id: r.id })) { selectFeature({ kind: r.kind, id: r.id }, true); return; }
  const f = (overlay.features || []).find((x) => x.properties.kind === r.kind && x.properties.id === r.id);
  if (f) studioFit(coordsOf(f));
}

const issueRow = (i) => h("button", { type: "button", class: "linkrow", onclick: () => i.id != null && selectFeature({ kind: i.kind, id: i.id }, true) },
  h("span", null, i.name || `${i.kind} ${i.id ?? ""}`), colored(i.level === "error" ? CORAL : i.level === "warning" ? AMBER : MUTED, i.msg));

// The bar's "Draft · N changes": bring the draft card (top of Yard) into view.
function showDraft() {
  setStudioTab("yard");
  $("#draftcard")?.scrollIntoView({ block: "start", behavior: "smooth" });
}

function draftSection() {
  const d = studio.draft;
  if (!d) return [lastWriteCard()];
  const m = d.meta, n = changeCount();
  const fresh = d.issues.filter((i) => i.level === "error" || i.level === "warning"), existing = d.issues.filter((i) => i.level === "existing");
  const exp = (fmt) => h("a", { class: "btn slim", href: `/api/studio/export?ref=draft&fmt=${fmt}` }, fmt.toUpperCase());
  return [lastWriteCard(), h("div", { class: "card attention", id: "draftcard" },
    cardHead(`Draft · ${n} change${n === 1 ? "" : "s"}`,
      h("span", { class: "row gap" }, btn("Undo", undoEdit, "btn slim", { disabled: !m.undo || null, title: "Undo the last edit (Ctrl+Z)" }), btn("Discard", discardDraft, "btn slim", { title: "Throw the draft away" }))),
    h("p", { class: "muted tiny m-0 mb-6" }, `From ${m.from_label} · last edit ${when(m.updated)}`),
    m.stale ? h("p", { class: "small warntext" }, "The robot's map has changed since this draft was started.") : null,
    changeList(d.diff, (r) => focusChange(r, d.overlay)),
    sendSection(d, fresh),
    existing.length ? fold({ summary: "Issues already on the robot", count: existing.length },
      h("div", { class: "linklist" }, existing.map(issueRow))) : null,
    fold({ summary: "Edit log and export" },
      h("ol", { class: "small log" }, m.log.map((l) => h("li", null, l))),
      h("div", { class: "row gap wrap mt-6" }, exp("geojson"), exp("kml"), exp("json"))))];
}

function sendSection(d, fresh) {
  const send = d.send, ready = d.checks.every((c) => c.ok);
  return h("div", null,
    h("p", { class: "label m-0 mt-12 mb-6" }, "Save to the robot ", tip(studio.data.write.reason)),
    h("p", { class: "whyline muted tiny" }, studio.data.write.reason),
    send.blocked.length ? h("div", { class: "blockedlist" },
      h("p", { class: "small warntext m-0 mb-4" }, "Can't be sent yet. ", h("span", { class: "muted" }, "These stay in the draft; everything else can still be sent.")),
      send.blocked.map((b) => h("div", { class: "vrow" },
        h("span", null, h("span", { class: "row gap" }, h("b", null, b.name || `${b.label} ${b.id}`), tip(capital(b.why))),
          h("span", { class: "whyline muted tiny" }, capital(b.why))),
        btn("Revert", () => draftEdit({ op: "revert", kind: b.kind, id: b.id }), "btn slim", { title: "Put it back as it is on the robot" })))) : null,
    send.steps.length ? h("ol", { class: "small log", title: "Sent in this order" }, send.steps.map((st) => h("li", { title: st.cmd }, st.label))) : null,
    checkList(d.checks),
    fresh.length ? h("div", { class: "linklist" }, fresh.map(issueRow)) : null,
    h("div", { class: "row gap wrap mt-8" },
      btn("Save to the robot", sendDraft, "btn pri", { disabled: !ready || studio.busy || null, title: "Asks to confirm first; then reads the map back and undoes anything that does not match" }),
      send.enabled ? btn("Map writing off", () => setMapWriting(false), "btn slim", { title: "Stop the panel from changing the robot's map" })
                   : btn("Map writing on…", () => setMapWriting(true), "btn slim", { title: "Let the panel change the robot's map (asks you to type ENABLE)" })));
}

async function setMapWriting(on) {
  if (on && !(await askEnable("map writing", "the panel change the robot's map (no-go zones, pathways, dead ends, sidewalks, area and no-vision zone edits, pathway and dead-end settings, plans)"))) return;
  try { await putJSON("/api/settings/map_write_enabled", on); toast(on ? "Map writing is on." : "Map writing is off."); }
  catch (e) { toast(e.message); }
  await refreshStudio();
}

async function sendDraft() {
  const d = studio.draft;
  // The stamp of the draft whose steps the dialogs show: an edit queued behind them can replace studio.draft, and
  // sending its newer stamp would write steps nobody confirmed. The old one gets the server's 409 and a reload.
  const base = draftBase();
  const areas = d.send.steps.some((st) => st.cmd === "save_clean_area");
  const n = d.send.steps.length;
  if (!(await confirmDialog({ title: `Save ${n} change${n === 1 ? "" : "s"} to the robot?`, action: "Save to the robot",
                          items: d.send.steps.map((st) => st.label),
                          text: (areas ? "The map and area records are kept here first (Map Studio → History). " : "")
                                + "Afterwards the map is read back and compared with the draft; anything that does not "
                                + "match is undone." }))) return;
  const big = d.send.steps.filter((st) => st.big);
  const why = "These are big ones: an area's size changing by over a quarter, a no-vision zone added, switched on, "
              + "grown or moved, a sidewalk deleted (its snow settings go with it), or shapes put back from an older version.";
  if (big.length && !(await confirmDialog({ title: "Please confirm these changes", action: "Save to the robot", danger: true,
                                        items: big.map((st) => st.label), text: why }))) return;
  studio.busy = true;
  setMode("select");
  selectFeature(null);
  toast("Saving to the robot…");
  try {
    const r = await sendJSON("POST", "/api/studio/draft/apply", { confirm: true, base, allow_big: big.length > 0,
                                                                 confirmed: d.send.steps.map((st) => st.label) });
    toast(`Written and verified: ${r.steps.length} command${r.steps.length === 1 ? "" : "s"}.` +
          (r.kept_in_draft?.length ? ` Kept in the draft (can't be sent yet): ${r.kept_in_draft.join(", ")}.` : "") +
          robotBackupText(r.robot_backup));
  } catch (e) {
    const r = e.data || {};
    if (e.status === 502) toast(`Not written: ${r.error || (r.problems || []).join("; ")}. ${r.rollback_ok ? "Everything was undone." : "Undo did not fully succeed: check the map."}` +
                                robotBackupText(r.robot_backup));
    else await onConflict(e);
  }
  studio.busy = false;
  await refreshStudio();
}

function lastWriteCard() {
  const w = studio.data?.write?.last;
  if (!w || Date.now() / 1000 - w.at > 6 * 3600) return null;
  const good = w.ok;
  return h("div", { class: `card${good ? "" : " attention"}` },
    h("p", { class: "label" }, good ? "Last write" : "Last write failed"),
    h("p", { class: "small", style: `color:${good ? GREEN : CORAL}` },
      good ? `Written and verified ${when(w.at)}: ${w.steps.length} command${w.steps.length === 1 ? "" : "s"}${w.cloud_backup ? "; cloud backup queued" : ""}.`
           : `${when(w.at)}: ${w.error || (w.problems || []).join("; ")}`),
    w.robot_backup ? h("p", { class: "small muted" }, robotBackupText(w.robot_backup).trim()) : null,
    w.steps.length ? h("ol", { class: "small log" }, w.steps.map((st) => h("li", null, st.label, st.new_id != null ? h("span", { class: "muted tiny" }, ` · new id ${st.new_id}`) : null))) : null,
    !good ? h("p", { class: "small", style: `color:${w.rollback_ok ? GREEN : CORAL}` },
      w.rollback_ok ? "Everything that was sent has been undone; the robot's map is as it was." : "The undo did not fully succeed. Check the map, and restore from History if needed.") : null,
    !good && w.rollback?.length ? fold({ summary: "Undo steps", count: w.rollback.length }, h("ol", { class: "small log" }, w.rollback.map((n) => h("li", null, n)))) : null);
}

function compareCard() {
  const c = studio.compare;
  if (!c) return null;
  const d = c.diff;
  return h("div", { class: "card attention" },
    cardHead(["Comparing ", tip("Dashed red = before · orange = after · green = new")],
      ibtn("x", "Stop comparing", () => { studio.compare = null; syncStudioMap(); selectFeature(studio.sel); })),
    h("p", { class: "small m-0 mb-4" }, `${c.a_label} → ${c.b_label}`),
    h("p", { class: "muted tiny m-0 mb-6" }, `${d.added.length} added · ${d.removed.length} removed · ${d.changed.length} changed · ${d.unchanged} unchanged`),
    changeList(d, (r) => { const f = (c.overlay.features || []).find((x) => x.properties.kind === r.kind && x.properties.id === r.id); if (f) studioFit(coordsOf(f)); }),
    h("div", { class: "row gap mt-8" }, btn("Restore as a draft", () => startDraft(c.a), "btn slim pri", { title: "Start a draft from this version" })));
}

/* ---------------------------------------------------- history and more */
// The newest few of a long list, with a toggle for the rest.
function shortList(id, rows, n = 5) {
  if (rows.length <= n) return rows;
  const all = !!studio.showAll[id];
  return [...(all ? rows : rows.slice(0, n)),
    h("button", { type: "button", class: "linkbtn morebtn", "data-key": `more:${id}`, onclick: () => { studio.showAll[id] = !all; renderStudioPanel(); } },
      all ? "Show fewer" : `Show all ${rows.length}`)];
}

function historyTab() {
  const s = studio.data;
  const dated = (ts) => date(ts > 1e11 ? ts / 1000 : ts);     // versions are in ms, backups in s
  const ours = s.versions.map((v, i) => h("div", { class: "vrow" },
    h("span", null, i === 0 ? h("b", null, "Current") : dated(v.fetched), h("span", { class: "muted tiny" }, ` · ${v.sha.slice(0, 7)}`),
      // ADR 0027: every shape moved by one offset is the app's drift correction (or the like), named as one change
      v.shift ? [" ", titled(h("span", { class: "tag info" }, "map shifted"), "Every area, pathway and no-go zone moved the same way, as the Yarbo app's Correct Map Drift does. Compare shows the old outlines."),
                 h("span", { class: "muted tiny" }, ` ${num(v.shift.m, 1)} m ${v.shift.direction} · every shape, one offset`)] : null),
    i === 0 ? h("span", { class: "muted tiny" }, `read ${dated(v.fetched)}`)
      : h("span", { class: "row gap" }, btn("Compare", () => compareWith(v.ref), "btn slim", { title: "Show what changed since this version" }),
          btn("Draft", () => startDraft(v.ref), "btn slim", { title: "Start a draft from this version (nothing reaches the robot until you save it to the robot)" }))));
  const manual = s.backups.filter((b) => !b.auto).length, slots = s.backup_slots || 10, lr = s.last_restore;
  const backups = s.backups.map((b) => h("div", { class: "brow" },
    h("div", { class: "bmeta", title: `Backup id ${b.id}` },
      h("span", { class: "bname" }, b.name || `#${b.id}`),
      h("span", { class: "muted tiny" }, `${dated(b.timestamp)}${b.auto ? " · automatic" : ""}`)),
    h("div", { class: "bact" },
      b.fetched
        ? [btn("Compare", () => compareWith(`backup:${b.id}`)), btn("Draft", () => startDraft(`backup:${b.id}`), "btn slim", { title: "Start a draft from this backup (nothing reaches the robot until you save it to the robot)" })]
        : btn("Fetch", (e) => fetchBackup(b.id, e.target), "btn slim", { title: "Read this backup from the robot (a read; it changes nothing)" }),
      btn("Restore", () => restoreBackup(b), "btn slim", { title: "Replace the robot's map with this backup (shows what changes first; plans have to be made again)", disabled: studio.busy || null }),
      ibtn("pencil", "Rename this backup on the robot", () => renameBackup(b), { disabled: studio.busy || null }),
      ibtn("trash", "Delete this backup from the robot", () => deleteBackup(b), { disabled: studio.busy || null }))));
  return [
    h("div", { class: "card" },
      h("p", { class: "label" }, "This panel's versions ", tip("A new version is recorded each time the robot's map changes, and before every change the panel sends; there is no limit. Draft starts a draft from one: sending it puts those shapes back on the robot (areas in place, after asking).")),
      ours.length ? shortList("versions", ours) : stateLine("empty", "None yet.")),
    h("div", { class: "card" },
      cardHead(["Robot backups ", tip("The robot's own map backups. Fetching one is a read; Save, Rename, Delete and Restore change the robot and need map writing on.")],
        h("span", { class: "row gap" }, btn("Save now", (e) => saveBackup(e.target), "btn slim", { title: "Make a backup of the robot's map as it is now (the app's Save Current Map)", disabled: manual >= slots || studio.busy || null }),
          btn("Refresh", (e) => refreshBackups(e.target), "btn slim", { title: "Ask the robot for its backup list" }),
          btn("Read map now", async (e) => { e.target.disabled = true; await draftAction("POST", "/api/studio/reload", undefined, "Map read from the robot."); await refreshStudio(); },
              "btn slim", { title: "Read the robot's current map again" }))),
      s.backups.length ? h("p", { class: "small", style: `margin:0 0 6px;color:${manual >= slots ? AMBER : "inherit"}` },
        `${manual} of ${slots} backup slots used`, manual >= slots ? " · full: delete one to save another" : "") : null,
      lr ? h("p", { class: "small", style: `margin:0 0 6px;color:${lr.ok && lr.map_matches_backup ? "inherit" : AMBER}` },
        h("b", null, "Last restore: "), `${backupDate(lr.at)} · `, restoreSummary(lr)) : null,
      backups.length ? shortList("backups", backups) : stateLine("empty", "No backup list yet."))];
}

function toolsCard() {
  const ov = studio.overlay;
  const hasOv = ov && ov.features && ov.features.length;
  const exp = (fmt) => h("a", { class: "btn slim", href: `/api/studio/export?ref=current&fmt=${fmt}` }, fmt.toUpperCase());
  const file = h("input", { type: "file", accept: ".geojson,.json,.kml", hidden: true, onchange: (e) => e.target.files[0] && importOverlay(e.target.files[0]) });
  return card("Import and export",
    h("div", { class: "row gap wrap" }, h("span", { class: "muted small" }, "The robot's map:"), exp("geojson"), exp("kml"), exp("json")),
    h("div", { class: "row gap wrap mt-8" },
      file, btn(hasOv ? "Replace reference" : "Import reference…", () => file.click(), "btn slim",
        { title: "Show a GeoJSON or KML file (a survey, an old export) under the map for tracing. Display only; it never reaches the robot." }),
      hasOv ? btn(studio.overlayOn ? "Hide" : "Show", () => { studio.overlayOn = !studio.overlayOn; setStudioLayers(true); renderStudioPanel(); }) : null,
      hasOv ? btn("Remove", async () => { await draftAction("DELETE", "/api/studio/overlay"); studio.overlay = EMPTY; syncStudioMap(); renderStudioPanel(); }) : null),
    hasOv ? h("p", { class: "muted tiny m-0 mt-6" }, `${ov.name || "imported"} · ${ov.features.length} shapes, white dotted`) : null);
}

/* Plans: make one or change its name, areas and sidewalks (save_plan, captured 2026-10-10; a sidewalk's id goes in
   areaIds too, [static read] app 3.19.10). Delete… in the editor removes one (del_plan). */
async function loadPlans(fresh = true) {
  if (studio.plans && studio.plans.saving) return;      // a reorder owns the list until its read-back is in
  const pl = studio.plans = { ...(studio.plans || {}), loading: true, error: null };
  try { Object.assign(pl, await getJSON(`/api/plans${fresh ? "?fresh=true" : ""}`)); }
  catch (e) {
    pl.error = e.message;
    if (fresh) try { Object.assign(pl, await getJSON("/api/plans")); } catch { /* keep the error */ }
  }
  pl.loading = false;
  if (studio.plans === pl) renderStudioPanel();
}

function editPlan(p) {
  studio.plans.edit = p ? { id: p.id, name: p.name || "", areaIds: [...(p.areaIds || [])] } : { id: null, name: "", areaIds: [] };
  checkPlan(0);
  renderStudioPanel();
  $('[data-key="plan:name"]')?.focus();
}

// The plan editor offers the snow blower's sidewalks (head_type 1) to pick: a patrol line or a path memory is another
// head's, made and planned in the app. One already in the plan is listed too, so it can be taken out.
const snowWalks = (pl) => (pl.sidewalks || []).filter((s) => s.head_type === 1);

// Would the plan be saved? The server's own check (POST /api/plans/check, the same rules as a save), asked after each
// change: its reason is shown under the list and Send waits for it. The panel keeps no copy of the rules here.
// A check that fails to answer leaves Send on: the save checks again.
function checkPlan(wait = 250) {
  const pl = studio.plans, e = pl && pl.edit;
  if (!e) return;
  clearTimeout(checkPlan.t);
  const seq = e.checkSeq = (e.checkSeq || 0) + 1;
  e.check = { ...(e.check || {}), pending: true };
  checkPlan.t = setTimeout(async () => {
    let r;
    try { r = await sendJSON("POST", "/api/plans/check", { id: e.id, name: e.name.trim(), areaIds: e.areaIds }); }
    catch (err) { r = { ok: null, why: null }; }
    if (pl.edit !== e || e.checkSeq !== seq) return;            // the editor moved on: a newer check is coming
    const was = e.check;
    e.check = { ok: r.ok, why: r.why || null, pending: false };
    if (was.ok !== e.check.ok || was.why !== e.check.why) keepCaret(renderStudioPanel);
  }, wait);
}

// An answer can land while the name is being typed: the redraw gives focus back (fill), and this keeps the caret where
// it was instead of at the start of the field.
function keepCaret(redraw) {
  const f = document.activeElement, k = f?.dataset?.key;
  const sel = k && typeof f.selectionStart === "number" ? [f.selectionStart, f.selectionEnd, f.selectionDirection] : null;
  redraw();
  const g = sel && $(`[data-key="${k}"]`);
  if (g && g.setSelectionRange) { if (document.activeElement !== g) g.focus(); g.setSelectionRange(...sel); }
}

const planCount = (n, one) => `${n} ${one}${n === 1 ? "" : "s"}`;

// A failed plan save or delete, said plainly. One that went out but could not be read back (unverified) may have
// happened already: it must not say "Not saved" or "Not deleted", or the user tries it again blind.
function planFailText(r, deleting) {
  if (r.unverified) return `Sent, but not checked: ${r.error}. ${deleting ? "The plan may be deleted already"
    : "The robot may have it already"}: reload before trying again.`;
  return `${deleting ? "Not deleted" : "Not saved"}: ${r.error}.${r.rollback_ok === false
    ? " The previous plan could not be put back; check it in the app." : ""}`;
}

// After a send or a delete the control that was focused may be gone or switched off: land on the next thing to do.
function planFocus() {
  const at = document.activeElement;
  if (at && at !== document.body && at.isConnected && !at.disabled) return;
  for (const k of ["plan:send", "plans:new", "plans:refresh"]) {
    const el = $(`[data-key="${k}"]`);
    if (el && !el.disabled) { el.focus(); return; }
  }
}

async function savePlan() {
  const pl = studio.plans, e = pl.edit;
  const walks = new Set((pl.sidewalks || []).map((s) => s.id)), nWalk = e.areaIds.filter((id) => walks.has(id)).length;
  const what = [e.areaIds.length > nWalk ? planCount(e.areaIds.length - nWalk, "area") : null,
                nWalk ? planCount(nWalk, "sidewalk") : null].filter(Boolean).join(" and ");
  const yes = await confirmDialog({
    title: `Save “${e.name.trim() || "this plan"}” to the robot?`,
    text: e.id == null ? `The robot gets the new plan with its ${what}; the panel reads the plans back to check it.`
      : `The robot gets the plan with its ${what}; the panel reads it back and puts the old plan back if it doesn't match.`,
    action: "Save to the robot", returnTo: '[data-key="plan:name"]' });
  if (!yes || pl.edit !== e) return;
  pl.saving = true;
  renderStudioPanel();
  try {
    const body = { name: e.name.trim(), areaIds: e.areaIds };
    const r = await sendJSON(e.id == null ? "POST" : "PUT", e.id == null ? "/api/plans" : `/api/plans/${e.id}`, body);
    if (r.ok) {
      toast(r.unchanged ? "Nothing to change: the robot already has this plan." : `Saved “${r.plan.name}” to the robot (read back from it).`);
      pl.edit = null;
    } else {
      toast(planFailText(r, false));
    }
    if (r.plans) pl.plans = r.plans;
    if (!r.ok && r.half_made) await offerHalfMade(r.half_made);
  } catch (err) {
    toast(`Not saved: ${err.message}`);
  }
  pl.saving = false;
  renderStudioPanel();
  planFocus();
}

// A new plan the robot lists in another shape than was sent (audit Q9): offered for removal, never removed on its own.
async function offerHalfMade(got) {
  const pl = studio.plans;
  const yes = await confirmDialog({
    title: `Remove the half-made plan “${got.name || `Plan ${got.id}`}”?`,
    text: "The robot lists the new plan, but not as it was sent. Remove it from the robot (del_plan, read back), or " +
      "keep it and fix it with Edit.", action: "Remove it", cancel: "Keep it", danger: true,
    returnTo: '[data-key="plans:new"]' });
  if (!yes) return;
  try {
    const r = await sendJSON("DELETE", `/api/plans/${got.id}`);
    toast(r.ok ? "Removed the half-made plan (read back: gone from the robot)." : planFailText(r, true));
    if (r.plans) pl.plans = r.plans;
  } catch (err) {
    toast(`Not removed: ${err.message}`);
  }
}

// Reorder (sort_plan; ADR 0033): each move sends the whole order at once, as the app does, and reads it back. The
// robot's order is then shown; one it lists differently is said and nothing is sent back. Untested on a robot.
async function movePlan(p, to) {
  const pl = studio.plans, ids = pl.plans.map((x) => x.id), from = ids.indexOf(p.id);
  if (pl.saving || from < 0 || to < 0 || to >= ids.length || to === from) return;
  const order = [...ids];
  order.splice(to, 0, ...order.splice(from, 1));
  const was = pl.plans;
  pl.plans = order.map((id) => was.find((x) => x.id === id));         // shown at once; put back if it fails
  pl.saving = true;
  pl.ordering = p.id;
  renderStudioPanel();
  try {
    const r = await sendJSON("PUT", "/api/plans-order", { ids: order, expect: ids });
    if (r.ok) toast(r.unchanged ? "The robot already has this order." : `Moved “${p.name || `Plan ${p.id}`}” (read back from the robot).`);
    else toast(r.unverified ? `Sent, but not checked: ${r.error}. Reload before moving again.` : `Not moved: ${r.error}.`);
    pl.plans = r.plans || was;
  } catch (err) {
    toast(`Not moved: ${err.message}`);
    pl.plans = was;
  }
  pl.saving = false;
  pl.ordering = null;
  renderStudioPanel();
  const k = $(`[data-key="plan:${to < from ? "up" : "down"}:${p.id}"]`);
  if (k && !k.disabled) k.focus(); else planFocus();
}

async function deletePlan() {
  const pl = studio.plans, e = pl.edit, p = (pl.plans || []).find((x) => x.id === e.id);
  if (!p || !await confirmDialog({ title: `Delete “${p.name}”?`, danger: true, action: "Delete",
    text: "The plan goes from the robot and can't be undone from the panel; New plan can make it again.",
    returnTo: '[data-key="plan:name"]' })) return;
  pl.saving = true;
  renderStudioPanel();
  const del = (force) => sendJSON("DELETE", `/api/plans/${p.id}${force ? "?force=true" : ""}`);
  try {
    let r;
    try { r = await del(false); }
    catch (err) {
      if (err.status !== 409 || !/schedule window/.test(err.message)
          || !await confirmDialog({ title: `Delete “${p.name}” anyway?`, text: `${capital(err.message)}.`,
                                    action: "Delete anyway", danger: true, returnTo: '[data-key="plan:name"]' })) throw err;
      r = await del(true);
    }
    if (r.ok) { toast(`Deleted “${p.name}” (read back: gone from the robot).`); pl.edit = null; }
    else toast(planFailText(r, true));
    if (r.plans) pl.plans = r.plans;
  } catch (err) {
    toast(`Not deleted: ${err.message}`);
  }
  pl.saving = false;
  renderStudioPanel();
  planFocus();
}

// A feature's heads as read-only tags (the .headtag colours of Map Studio's areaHeads); nothing when none are known.
const PLAN_HEADS = [...AREA_HEADS, [99, "Trimmer"]];          // a path memory is the trimmer's
function planHeadTags(labels) {
  const shown = PLAN_HEADS.filter(([id]) => (labels || []).includes(id));
  return shown.length ? h("span", { class: "row gap wrap headtags" },
    shown.map(([id, name]) => h("span", { class: `headtag on h${id}` }, name))) : null;
}

function planEditor(pl) {
  const e = pl.edit, all = [...pl.areas, ...(pl.sidewalks || [])], known = new Set(all.map((f) => f.id));
  const toggle = (id, on) => {
    e.areaIds = on ? [...e.areaIds, id] : e.areaIds.filter((x) => x !== id);
    e.touched = true;
    checkPlan();
    renderStudioPanel();
  };
  const c = e.check || {};
  const ok = e.areaIds.length && !pl.blocked && !pl.saving && c.ok !== false;   // the server's check decides
  const pick = (f, kind) => {
    const i = e.areaIds.indexOf(f.id);
    return h("label", { class: "vrow planrow", onmouseenter: () => hoverShape({ kind, id: f.id }),
                        onmouseleave: () => hoverShape(null) },
      h("span", { class: "row gap wrap" },
        h("input", { type: "checkbox", checked: i >= 0 || null, "data-key": `plan:${kind}:${f.id}`,
                     onchange: (ev) => toggle(f.id, ev.target.checked) }),
        f.name, planHeadTags(f.labels)),
      i >= 0 ? h("span", { class: "muted tiny" }, `#${i + 1}`) : null);
  };
  const walks = (pl.sidewalks || []).filter((s) => s.head_type === 1 || e.areaIds.includes(s.id));
  return h("div", { class: "card plans" },
    h("p", { class: "label" }, e.id == null ? "New plan" : `Edit plan ${e.id}`),
    h("input", { type: "text", class: "field slim", maxlength: "40", autocomplete: "off", placeholder: "Plan name", value: e.name, "data-key": "plan:name",
                 "aria-label": "Plan name", oninput: (ev) => { e.name = ev.target.value; e.touched = true; checkPlan(400); } }),
    h("p", { class: "muted small plansec" }, "Areas and sidewalks, in the order picked ",
      tip("The robot may reorder them itself (the app's “self order”, kept on as the app sends it).")),
    pl.areas.map((a) => pick(a, "areas")),
    walks.length ? h("p", { class: "muted small plansec" }, "Sidewalks ",
      tip("A sidewalk is cleared with the snow blower, so a plan with one is a snow plan. Patrol lines and path memory are planned in the app.")) : null,
    walks.map((s) => pick(s, "sidewalks")),
    e.areaIds.some((id) => !known.has(id)) ? h("p", { class: "small planwarn" }, "This plan names an area or sidewalk that is no longer on the map.") : null,
    // a new plan says why only once something was picked or typed: "give the plan a name" first thing is noise
    c.ok === false && c.why && (e.touched || e.id != null)
      ? h("p", { class: "small planwarn" }, `Can't save: ${c.why}.`) : null,
    pl.blocked ? h("p", { class: "muted small planwhy" }, `Saving is off: ${pl.blocked}.`) : null,
    h("div", { class: "row gap wrap planbtns" },
      btn(pl.saving ? "Saving…" : "Save to the robot…", savePlan, "btn pri", { disabled: !ok || null, "data-key": "plan:send",
        title: "Asks first, then sends save_plan and reads the plans back; a changed plan that does not match is put back" }),
      btn("Cancel", () => { pl.edit = null; renderStudioPanel(); planFocus(); }, "btn slim", { disabled: pl.saving || null }),
      e.id != null ? btn("Delete…", deletePlan, "btn slim planend", { disabled: pl.saving || !!pl.blocked || null,
                                                                     title: "Delete this plan from the robot (asks first)" }) : null));
}

function plansTab() {
  const pl = studio.plans;
  const head = (busy) => h("div", { class: "cardhead" },
    h("p", { class: "label" }, "Plans on the robot ",
      tip("A plan is a list of areas (and, for the snow blower, sidewalks) to do in one go. Live's control card and Schedule windows start plans. Edit → Delete removes one.")),
    btn(busy ? "Refreshing…" : "Refresh", () => loadPlans(), "btn slim", { disabled: busy || (pl && pl.saving) || null, "data-key": "plans:refresh" }));
  if (!pl || (pl.loading && !pl.plans)) {
    if (!pl) loadPlans();
    return h("div", { class: "card plans" }, head(true), h("p", { class: "muted small" }, "Loading…"));
  }
  if (!pl.plans) {                       // neither a fresh read nor the last one: the error state
    return h("div", { class: "card plans" }, head(false),
      h("p", { class: "small planbad" }, `Could not load the plans: ${pl.error || "no answer"}.`),
      btn("Try again", () => loadPlans(), "btn slim", { "data-key": "plans:retry" }));
  }
  const names = new Map([...(pl.areas || []), ...(pl.sidewalks || [])].map((a) => [a.id, a.name]));
  const list = h("div", { class: "card plans" },
    head(pl.loading),
    pl.error ? h("p", { class: "small planwarn" }, `Could not read them fresh: ${pl.error}. Showing the last ones read.`) : null,
    pl.plans.length > 1 ? h("p", { class: "muted small m-0" }, "Order as the app shows them. ",
      pl.order_untested ? tag("order untested on a robot", "warn") : null) : null,
    pl.plans.length ? pl.plans.map((p, i) => h("div", { class: `vrow planrow${pl.ordering === p.id ? " moving" : ""}`,
        draggable: !pl.saving && !pl.blocked && pl.plans.length > 1 ? "true" : null,
        ondragstart: (ev) => { ev.dataTransfer.setData("text/plain", String(p.id)); ev.dataTransfer.effectAllowed = "move"; },
        ondragover: (ev) => { if (!pl.saving && !pl.blocked) ev.preventDefault(); },
        ondrop: (ev) => {
          ev.preventDefault();
          const moved = pl.plans.find((x) => String(x.id) === ev.dataTransfer.getData("text/plain"));
          if (moved) movePlan(moved, i);
        } },
      h("span", { class: "planname" }, h("b", null, p.name || `Plan ${p.id}`),
        h("span", { class: "muted tiny planareas" }, (p.areaIds || []).map((id) => names.get(id) || `area ${id} (not on the map)`).join(" → ")),
        planRouteLine(pl, p)),
      h("span", { class: "row gap" },
        btn(pl.routeBusy === p.id ? "Planning…" : "Preview", () => previewPlan(p), "btn slim",
            { disabled: pl.routeBusy != null || null,
              title: "Ask the robot for this plan's whole route, driving between areas included, and show it on "
                     + "the map. It only computes; nothing moves." }),
        pl.plans.length > 1 ? btn("↑", () => movePlan(p, i - 1), "btn slim", { "data-key": `plan:up:${p.id}`,
          "aria-label": `Move ${p.name || `plan ${p.id}`} up`, disabled: i === 0 || pl.saving || !!pl.blocked || null }) : null,
        pl.plans.length > 1 ? btn("↓", () => movePlan(p, i + 1), "btn slim", { "data-key": `plan:down:${p.id}`,
          "aria-label": `Move ${p.name || `plan ${p.id}`} down`,
          disabled: i === pl.plans.length - 1 || pl.saving || !!pl.blocked || null }) : null,
        btn("Edit", () => editPlan(p), "btn slim", { disabled: pl.saving || null }))))
      : stateLine("empty", "No plans on the robot yet. New plan makes one."),
    h("div", { class: "row gap wrap planbtns" },
      btn("New plan", () => editPlan(null), "btn slim", { "data-key": "plans:new",
        disabled: pl.saving || !((pl.areas || []).length || snowWalks(pl).length) || null }),
      pl.blocked && studio.data?.write && !studio.data.write.enabled ? btn("Map writing on…", () => setMapWriting(true), "btn slim") : null),
    pl.blocked && !pl.edit ? h("p", { class: "muted small planwhy" }, `Saving is off: ${pl.blocked}.`) : null);
  return [pl.edit ? planEditor(pl) : null, list];
}

/* Record an app edit: the way to learn a command the panel has never seen (e.g. the app's area edit). */
async function appEdit(action) {
  try {
    const r = await sendJSON("POST", "/api/studio/app-edit", { action, minutes: 30 });
    studio.appEdit = r.session;
    if (action === "stop") await refreshStudio();
  } catch (e) { toast(e.message); }
  renderStudioPanel();
  pollAppEdit();
}

function pollAppEdit() {
  clearTimeout(studio.appEditTimer);
  const s = studio.appEdit;
  if (!s || s.ended) return;
  studio.appEditTimer = setTimeout(async () => {
    try { studio.appEdit = (await getJSON("/api/studio/app-edit")).session; } catch { /* keep */ }
    if (state.view === "studio" && studio.tab === "more") renderStudioPanel();
    pollAppEdit();
  }, 3000);
}

function appEditCard() {
  const s = studio.appEdit;
  const head = h("p", { class: "label" }, "Record an app edit ",
    tip("To teach the panel a command it has never seen (like the app's area edit): start, do the edit in the Yarbo app, then stop. Everything the app sends and the robot answers is kept, and the map is compared before and after. The panel sends nothing but reads."));
  if (!s || s.ended) {
    const changes = s && s.map_changes;
    return h("div", { class: "card" }, head,
      s ? h("div", { class: "small" },
        h("p", { class: "m-0 mb-4" }, `Last recording: ${Object.values(s.kept).reduce((a, b) => a + b, 0)} messages kept`),
        Object.keys(s.kept).length ? h("p", { class: "muted tiny m-0 mb-4" }, Object.entries(s.kept).map(([k, n]) => `${k} ×${n}`).join(" · ")) : null,
        changes ? h("p", { class: "m-0 mb-6" }, changes.length
          ? ["Map changes: ", changes.map((c) => `${c.what} ${c.kind.replace(/s$/, "")} “${c.name || c.id}”${c.changes ? ` (${c.changes.join(", ")})` : ""}`).join("; ")]
          : "The map did not change.") : null,
        settingsSaves(s),
        s.map_error ? h("p", { class: "warntext m-0" }, `Could not read the map afterwards: ${s.map_error}`) : null) : null,
      btn("Start recording (30 min)", () => appEdit("start"), "btn slim pri", { "data-key": "appedit:start" }));
  }
  const left = Math.max(0, Math.round((s.until - Date.now() / 1000) / 60));
  const kept = Object.entries(s.kept);
  return h("div", { class: "card attention" }, head,
    h("p", { class: "small m-0 mb-6" }, h("b", null, "Recording"), ` · ${left} min left. Do the edit in the Yarbo app now, then stop.`),
    settingsSaves(s),
    kept.length ? h("p", { class: "muted tiny m-0 mb-6" }, kept.map(([k, n]) => `${k} ×${n}`).join(" · "))
                : h("p", { class: "muted tiny m-0 mb-6" }, "Nothing from the app yet."),
    btn("Stop and compare the map", () => appEdit("stop"), "btn slim pri", { "data-key": "appedit:stop" }));
}

// Each area-settings save the app made during a recording, as the fields it changed (one change per save makes each
// app option's robot value plain).
function settingsSaves(s) {
  const saves = (s && s.settings_changes) || [];
  if (!saves.length) return null;
  return h("div", { class: "small m-0 mb-6" }, h("b", null, "Settings saved in the app"),
    h("ul", { class: "log" }, saves.map((c) => h("li", null,
      h("span", { class: "muted" }, `${clock(c.ts)} ${c.name || `area ${c.id}`}: `),
      !c.baseline ? "saved (no earlier copy to compare with)"
        : c.changes.length ? c.changes.map((x) => `${x.label || x.key} ${JSON.stringify(x.from)} → ${JSON.stringify(x.to)}`).join("; ")
        : "saved, nothing changed"))));
}

function capturesCard() {
  const caps = studio.data.captures;
  return h("div", { class: "card" },
    h("p", { class: "label" }, "Captured writes ", tip("Commands other apps send that change the robot (reads are not kept). To learn a command, do it once in the Yarbo app while this panel runs.")),
    caps.length ? shortList("captures", caps.map((c) => h("div", { class: "vrow" },
      h("span", null, c.name, h("span", { class: "muted tiny" }, ` · ${when(c.ts)} · ${c.bytes.toLocaleString()} B`)),
      h("a", { class: "btn slim", href: `/api/studio/captures/${c.id}`, target: "_blank", rel: "noopener" }, "View"))))
      : stateLine("empty", "None yet."));
}

/* -------------------------------------------------------------- assembly */
function tabsBar() {
  const n = changeCount(), errs = studio.draft ? studio.draft.issues.filter((i) => i.level === "error").length : 0;
  const shown = studio.draft && (n || errs);
  return h("div", { class: "stabs" }, tabs(STUDIO_TABS.map(([id, label]) => ({
    id, label, count: id === "yard" && shown ? n : null, countKind: errs ? "bad" : "",
    countLabel: errs ? `${errs} error${errs === 1 ? "" : "s"}` : `${n} change${n === 1 ? "" : "s"}` })),
  studio.tab, (id) => setStudioTab(id), "Map Studio", { wide: true }));
}

function renderStudioPanel() {
  const panel = $("#p-studio");
  if (!panel || !studio.data || state.view !== "studio") return;
  const top = panel.scrollTop, focused = document.activeElement?.dataset?.key || null;
  if (studio.renaming && !findRow(Object.fromEntries([["kind", studio.renaming.key.split(":")[0]], ["id", Number(studio.renaming.key.split(":")[1])]]))) studio.renaming = null;
  const body = studio.tab === "history" ? historyTab()
    : studio.tab === "plans" ? plansTab()
    : studio.tab === "more" ? [appEditCard(), toolsCard(), capturesCard()]
    : [draftSection(), areaDoneCard(), selectedCard() || (studio.areaDone ? null : emptyHint()), shapesCard()];
  hoverShape(null);
  panelRendering = true;
  try { fill(panel, tabsBar(), compareCard(), body); } finally { panelRendering = false; }
  panel.scrollTop = top;
  if (focused && focused !== "rename") $(`[data-key="${focused}"]`, panel)?.focus({ preventScroll: true });
  else if (studio.renaming) $('[data-key="rename"]', panel)?.restore?.();
}
