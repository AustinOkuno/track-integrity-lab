// Track Integrity Lab demo: renders data/demo.json (written by `tilab export-demo`).
// Plain ES module, no dependencies, no external hosts. Every string from the
// data file is feed data and reaches the DOM only through textContent.

const FAULT_COLORS = {
  position_jump: "#ff922b",
  duplicate_id: "#9775fa",
  spoof_cluster: "#f06595",
  altitude_spike: "#339af0",
  kinematic: "#fcc419",
  source_dropout: "#adb5bd",
  gradual_drift: "#22b8cf",
  replay_ghost: "#e599f7",
  timestamp_skew: "#ffa8a8",
  identity_swap: "#94d82d",
};
const TP = "#40c057";
const FP = "#ff6b6b";
const MISSED = "#ffffff";
const TRACK_COLORS = { aircraft: "#8ea4bf", vessel: "#7fb8a6" };
const LAND = "#1a2230";
const SEA = "#0b1622";
const BORDER = "#3a4a5f";

// --------------------------------------------------------------------- geography
// Coarse hand-made outlines (lon, lat), good to a few km: orientation only.
const TEXAS = [
  [-106.62, 31.98], [-103.06, 32.0], [-103.04, 36.5], [-100.0, 36.5], [-100.0, 34.56],
  [-99.2, 34.4], [-98.5, 34.13], [-97.95, 33.88], [-97.2, 33.85], [-96.6, 33.85],
  [-95.85, 33.85], [-95.3, 33.88], [-94.48, 33.64], [-94.04, 33.55], [-94.04, 33.02],
  [-94.04, 31.99], [-93.82, 31.6], [-93.55, 31.18], [-93.6, 30.5], [-93.72, 30.06],
  [-93.84, 29.7], [-94.37, 29.55], [-94.75, 29.33], [-95.1, 29.1], [-95.3, 28.9],
  [-95.9, 28.62], [-96.4, 28.4], [-96.8, 28.1], [-97.0, 27.85], [-97.2, 27.6],
  [-97.35, 27.2], [-97.4, 26.7], [-97.15, 25.96], [-97.5, 25.88], [-98.0, 26.06],
  [-98.6, 26.25], [-99.1, 26.5], [-99.45, 27.0], [-99.5, 27.5], [-100.1, 28.15],
  [-100.4, 28.6], [-100.65, 29.1], [-101.0, 29.37], [-101.4, 29.77], [-102.0, 29.8],
  [-102.4, 29.77], [-102.7, 29.65], [-103.0, 29.0], [-103.3, 28.98], [-103.8, 29.27],
  [-104.4, 29.6], [-104.7, 30.1], [-105.0, 30.7], [-105.6, 31.1], [-106.2, 31.5],
];
// Gulf coastline from Mexico to Louisiana; land is everything "north-west" of it.
const COAST = [
  [-97.75, 22.0], [-97.7, 24.0], [-97.45, 25.3], [-97.15, 25.96], [-97.4, 26.7],
  [-97.35, 27.2], [-97.2, 27.6], [-97.0, 27.85], [-96.8, 28.1], [-96.4, 28.4],
  [-95.9, 28.62], [-95.3, 28.9], [-95.1, 29.1], [-94.75, 29.33], [-94.37, 29.55],
  [-93.84, 29.7], [-93.3, 29.77], [-92.6, 29.6], [-92.0, 29.55], [-91.3, 29.3],
  [-90.5, 29.1], [-89.4, 29.0], [-88.5, 30.3], [-86.0, 30.4], [-84.0, 30.0],
];
const LAND_POLY = [...COAST, [-84.0, 40.0], [-110.0, 40.0], [-110.0, 22.0]];
const BAYS = [
  // Galveston Bay
  [[-94.72, 29.37], [-94.88, 29.42], [-95.02, 29.55], [-95.02, 29.7], [-95.1, 29.745],
   [-95.24, 29.735], [-95.0, 29.78], [-94.85, 29.75], [-94.7, 29.7], [-94.65, 29.55]],
  // Corpus Christi Bay
  [[-97.04, 27.83], [-97.2, 27.88], [-97.42, 27.86], [-97.42, 27.78], [-97.2, 27.68],
   [-97.06, 27.75]],
  // Matagorda Bay
  [[-96.4, 28.42], [-96.1, 28.6], [-96.25, 28.68], [-96.55, 28.6]],
];
const CITIES = [
  ["Houston", 29.76, -95.37], ["San Antonio", 29.42, -98.49], ["Austin", 30.27, -97.74],
  ["Corpus Christi", 27.8, -97.4], ["Galveston", 29.3, -94.8], ["Freeport", 28.95, -95.36],
];

// --------------------------------------------------------------------- helpers
const $ = (id) => document.getElementById(id);
const LIST_PAGE = 25;
const nice = (s) => String(s).replaceAll("_", " ");
const pct = (x) => (x == null ? "–" : `${(100 * x).toFixed(1)}%`);

function hashColor(name) {
  let h = 0;
  for (const c of String(name)) h = (h * 31 + c.codePointAt(0)) >>> 0;
  return `hsl(${h % 360} 70% 66%)`;
}
const faultColor = (ft) => FAULT_COLORS[ft] ?? hashColor(ft);

function fmtT(t) {
  const s = Math.max(0, Math.round(t));
  return `${String(Math.floor(s / 60)).padStart(2, "0")}:${String(s % 60).padStart(2, "0")}`;
}

function el(tag, props = {}, ...children) {
  const n = document.createElement(tag);
  for (const [k, v] of Object.entries(props)) {
    if (k === "class") n.className = v;
    else if (k === "style") Object.assign(n.style, v);
    else if (k.startsWith("on")) n.addEventListener(k.slice(2), v);
    else if (k === "text") n.textContent = v;
    else n.setAttribute(k, v);
  }
  for (const c of children) n.append(c instanceof Node ? c : document.createTextNode(String(c)));
  return n;
}

/** Index of the last point with time <= t, or -1. */
function lastAtOrBefore(pts, t) {
  let lo = 0;
  let hi = pts.length - 1;
  let ans = -1;
  while (lo <= hi) {
    const mid = (lo + hi) >> 1;
    if (pts[mid][0] <= t) { ans = mid; lo = mid + 1; } else hi = mid - 1;
  }
  return ans;
}

// --------------------------------------------------------------------- state
const S = {
  data: null,
  t: 0,
  duration: 0,
  playing: false,
  speed: 30,
  selected: null, // track key
  selectedItem: null, // list item id
  view: { cx: 0, cy: 0, k: 1 }, // centre lon/lat, px per degree of latitude
  home: null,
  cosLat: 1,
  tracks: new Map(),
  dirty: true,
  listKey: "",
  listLimit: 25,
};

// --------------------------------------------------------------------- data prep
function prepare(data) {
  for (const tr of data.tracks) {
    const clean = tr.points.filter((p) => p[3] == null);
    // Faulted runs: consecutive faulted points of one type.
    const runs = [];
    let cur = null;
    tr.points.forEach((p, i) => {
      // A cloned ID interleaves the clone's reports with the real ones: keep the
      // clone's points in one run so it draws as its own path, not a zigzag.
      if (p[3] == null) { if (cur?.type !== "duplicate_id") cur = null; return; }
      const stale = cur && p[0] - cur.pts[cur.pts.length - 1][0] > 60;
      if (!cur || cur.type !== p[3] || stale) { cur = { type: p[3], pts: [], idx: [] }; runs.push(cur); }
      cur.pts.push(p);
      cur.idx.push(i);
    });
    S.tracks.set(tr.key, { ...tr, clean, runs, labels: [], events: [] });
  }
  for (const lb of data.labels) S.tracks.get(lb.track_key)?.labels.push(lb);
  for (const ev of data.events) S.tracks.get(ev.track_key)?.events.push(ev);
  S.duration = data.meta.duration_s;
  const [la0, lo0, la1, lo1] = data.meta.bounds;
  S.cosLat = Math.cos(((la0 + la1) / 2) * Math.PI / 180);

  // One list of things worth looking at: every detection plus every missed fault.
  const items = data.events.map((ev) => ({
    id: `e${ev.id}`, t: ev.t, kind: ev.matched ? "tp" : "fp", name: ev.rule,
    key: ev.track_key, msg: ev.message, ref: ev,
  }));
  for (const lb of data.labels) {
    if (!lb.detected) {
      items.push({
        id: `l${lb.id}`, t: lb.start, kind: "missed", name: lb.fault_type, key: lb.track_key,
        msg: `${nice(lb.fault_type)} injected ${fmtT(lb.start)}–${fmtT(lb.end)}, no detector fired`,
        ref: lb,
      });
    }
  }
  items.sort((a, b) => a.t - b.t || a.id.localeCompare(b.id));
  S.items = items;
  S.homeBounds = [la0, lo0, la1, lo1];
}

/** Position of a track at time t for a marker: exact point if one exists. */
function posAt(tr, t, preferFault) {
  const pts = preferFault ? tr.points : (tr.clean.length ? tr.clean : tr.points);
  const i = lastAtOrBefore(pts, t);
  if (i < 0) return pts[0] ?? null;
  const nxt = pts[i + 1];
  return nxt && Math.abs(nxt[0] - t) < Math.abs(pts[i][0] - t) ? nxt : pts[i];
}

// --------------------------------------------------------------------- projection
const map = $("map");
const ctx = map.getContext("2d");
let W = 0;
let H = 0;

function fitHome() {
  const [la0, lo0, la1, lo1] = S.homeBounds;
  const padLat = (la1 - la0) * 0.08 + 0.05;
  const padLon = (lo1 - lo0) * 0.06 + 0.05;
  const spanLat = la1 - la0 + 2 * padLat;
  const spanLon = (lo1 - lo0 + 2 * padLon) * S.cosLat;
  // Leave room at the bottom for the legend overlay.
  const k = Math.min(W / spanLon, (H - 70) / spanLat);
  S.view = { cx: (lo0 + lo1) / 2, cy: (la0 + la1) / 2 - 30 / k, k };
  S.home = { ...S.view };
}

const px = (lon) => (lon - S.view.cx) * S.view.k * S.cosLat + W / 2;
const py = (lat) => -(lat - S.view.cy) * S.view.k + H / 2;
const toLon = (x) => (x - W / 2) / (S.view.k * S.cosLat) + S.view.cx;
const toLat = (y) => -(y - H / 2) / S.view.k + S.view.cy;

function resize() {
  const dpr = window.devicePixelRatio || 1;
  for (const c of [map, scrub]) {
    const r = c.getBoundingClientRect();
    c.width = Math.max(1, Math.round(r.width * dpr));
    c.height = Math.max(1, Math.round(r.height * dpr));
  }
  const r = map.getBoundingClientRect();
  const firstFit = !S.home || W === 0;
  W = r.width;
  H = r.height;
  if (S.data && firstFit) fitHome();
  S.dirty = true;
}

// --------------------------------------------------------------------- map drawing
function pathPoly(poly) {
  ctx.beginPath();
  poly.forEach(([lon, lat], i) => (i ? ctx.lineTo(px(lon), py(lat)) : ctx.moveTo(px(lon), py(lat))));
  ctx.closePath();
}

function drawBase() {
  ctx.fillStyle = SEA;
  ctx.fillRect(0, 0, W, H);
  pathPoly(LAND_POLY);
  ctx.fillStyle = LAND;
  ctx.fill();
  ctx.fillStyle = SEA;
  for (const b of BAYS) { pathPoly(b); ctx.fill(); }
  pathPoly(TEXAS);
  ctx.strokeStyle = BORDER;
  ctx.lineWidth = 1;
  ctx.setLineDash([4, 4]);
  ctx.stroke();
  ctx.setLineDash([]);
  ctx.beginPath();
  COAST.forEach(([lon, lat], i) => (i ? ctx.lineTo(px(lon), py(lat)) : ctx.moveTo(px(lon), py(lat))));
  ctx.strokeStyle = "#33465c";
  ctx.lineWidth = 1.2;
  ctx.stroke();

  // Graticule every degree.
  ctx.strokeStyle = "rgba(140,160,190,0.07)";
  ctx.fillStyle = "rgba(160,176,196,0.55)";
  ctx.font = "11px system-ui, sans-serif";
  ctx.lineWidth = 1;
  for (let lon = Math.ceil(toLon(0)); lon <= toLon(W); lon++) {
    const x = Math.round(px(lon)) + 0.5;
    ctx.beginPath(); ctx.moveTo(x, 0); ctx.lineTo(x, H); ctx.stroke();
    ctx.fillText(`${Math.abs(lon)}°W`, x + 3, H - 6);
  }
  for (let lat = Math.ceil(toLat(H)); lat <= toLat(0); lat++) {
    const y = Math.round(py(lat)) + 0.5;
    ctx.beginPath(); ctx.moveTo(0, y); ctx.lineTo(W, y); ctx.stroke();
    ctx.fillText(`${lat}°N`, 6, y - 4);
  }

  ctx.font = "12px system-ui, sans-serif";
  for (const [name, lat, lon] of CITIES) {
    const x = px(lon);
    const y = py(lat);
    ctx.fillStyle = "rgba(200,210,225,0.6)";
    ctx.fillRect(x - 1.5, y - 1.5, 3, 3);
    ctx.strokeStyle = "rgba(11,22,34,0.85)";
    ctx.lineWidth = 3;
    ctx.strokeText(name, x + 5, y - 4);
    ctx.fillStyle = "rgba(200,210,225,0.6)";
    ctx.fillText(name, x + 5, y - 4);
  }
  ctx.font = "italic 13px system-ui, sans-serif";
  ctx.fillStyle = "rgba(120,150,185,0.5)";
  ctx.fillText("Gulf of Mexico", px(-95.2), py(28.25));
  ctx.font = "600 13px system-ui, sans-serif";
  ctx.fillStyle = "rgba(160,176,196,0.3)";
  ctx.fillText("T E X A S", px(-99.4), py(31.2));
}

function strokePts(pts, from = 0, to = pts.length) {
  ctx.beginPath();
  let started = false;
  let prevT = null;
  for (let i = from; i < to; i++) {
    const p = pts[i];
    const x = px(p[2]);
    const y = py(p[1]);
    // Break the line across long reporting gaps (outages, dropouts).
    if (!started || (prevT != null && p[0] - prevT > 180)) { ctx.moveTo(x, y); started = true; } else ctx.lineTo(x, y);
    prevT = p[0];
  }
  ctx.stroke();
}

function marker(x, y, shape, fill, size = 5, stroke = "#0b1622") {
  ctx.beginPath();
  if (shape === "diamond") {
    ctx.moveTo(x, y - size); ctx.lineTo(x + size, y); ctx.lineTo(x, y + size); ctx.lineTo(x - size, y);
    ctx.closePath();
  } else {
    ctx.arc(x, y, size, 0, Math.PI * 2);
  }
  ctx.fillStyle = fill;
  ctx.fill();
  ctx.lineWidth = 1.5;
  ctx.strokeStyle = stroke;
  ctx.stroke();
}

function aircraftGlyph(x, y, heading, color, size) {
  ctx.save();
  ctx.translate(x, y);
  ctx.rotate(heading);
  ctx.beginPath();
  ctx.moveTo(0, -size * 1.3);
  ctx.lineTo(size * 0.85, size);
  ctx.lineTo(0, size * 0.45);
  ctx.lineTo(-size * 0.85, size);
  ctx.closePath();
  ctx.fillStyle = color;
  ctx.fill();
  ctx.restore();
}

function drawMap() {
  ctx.setTransform(map.width / W, 0, 0, map.height / H, 0, 0);
  drawBase();
  const t = S.t;
  const sel = S.selected;
  const dim = sel != null;

  // 1. Whole tracks (faint) and the last two minutes (brighter).
  ctx.lineJoin = "round";
  for (const tr of S.tracks.values()) {
    if (tr.key === sel) continue;
    const base = TRACK_COLORS[tr.kind] ?? "#999";
    ctx.strokeStyle = base;
    ctx.globalAlpha = dim ? 0.12 : 0.22;
    ctx.lineWidth = 1;
    strokePts(tr.clean);
    const i1 = lastAtOrBefore(tr.clean, t);
    const i0 = lastAtOrBefore(tr.clean, t - 120);
    if (i1 > 0) {
      ctx.globalAlpha = dim ? 0.25 : 0.7;
      ctx.lineWidth = 1.5;
      strokePts(tr.clean, Math.max(0, i0), i1 + 1);
    }
  }
  ctx.globalAlpha = 1;
  if (sel && S.tracks.has(sel)) {
    const tr = S.tracks.get(sel);
    ctx.strokeStyle = "#e6edf3";
    ctx.lineWidth = 2.2;
    strokePts(tr.clean.length ? tr.clean : tr.points);
  }

  // 2. Faulted runs, coloured per fault type; dim until the scrubber reaches them.
  for (const tr of S.tracks.values()) {
    for (const run of tr.runs) {
      const reached = run.pts[0][0] <= t;
      const c = faultColor(run.type);
      ctx.globalAlpha = (reached ? 0.95 : 0.3) * (dim && tr.key !== sel ? 0.4 : 1);
      ctx.strokeStyle = c;
      if (run.pts.length === 1) {
        // A single bad point: draw the excursion from the clean track and back.
        const i = run.idx[0];
        const p = run.pts[0];
        const prev = tr.points.slice(0, i).reverse().find((q) => q[3] == null);
        const next = tr.points.slice(i + 1).find((q) => q[3] == null);
        ctx.setLineDash([4, 3]);
        ctx.lineWidth = 1.4;
        ctx.beginPath();
        if (prev) ctx.moveTo(px(prev[2]), py(prev[1])); else ctx.moveTo(px(p[2]), py(p[1]));
        ctx.lineTo(px(p[2]), py(p[1]));
        if (next) ctx.lineTo(px(next[2]), py(next[1]));
        ctx.stroke();
        ctx.setLineDash([]);
        marker(px(p[2]), py(p[1]), "circle", c, 3.5);
      } else {
        ctx.lineWidth = 2.6;
        strokePts(run.pts);
      }
    }
  }
  ctx.globalAlpha = 1;

  // 3. Current positions.
  for (const tr of S.tracks.values()) {
    const pts = tr.clean.length ? tr.clean : tr.points;
    const i = lastAtOrBefore(pts, t);
    if (i < 0 || t - pts[i][0] > 90) continue;
    const p = pts[i];
    const isSel = tr.key === sel;
    const color = isSel ? "#ffffff" : (tr.clean.length ? TRACK_COLORS[tr.kind] ?? "#ccc" : faultColor(p[3]));
    ctx.globalAlpha = dim && !isSel ? 0.45 : 1;
    if (tr.kind === "aircraft") {
      const q = pts[Math.max(0, i - 1)];
      const h = Math.atan2(px(p[2]) - px(q[2]), -(py(p[1]) - py(q[1])));
      aircraftGlyph(px(p[2]), py(p[1]), i > 0 ? h : 0, color, isSel ? 6 : 4.5);
    } else {
      marker(px(p[2]), py(p[1]), "circle", color, isSel ? 5 : 3.5);
    }
    // A fault run in progress gets its own marker (e.g. the clone of a cloned ID).
    for (const run of tr.runs) {
      if (run.pts.length < 2 || run.pts[0][0] > t || run.pts[run.pts.length - 1][0] < t - 10) continue;
      const fp = run.pts[lastAtOrBefore(run.pts, t)];
      marker(px(fp[2]), py(fp[1]), "circle", faultColor(run.type), 4.5);
    }
  }
  ctx.globalAlpha = 1;

  // 4. Detections reached so far (TP / FP diamonds) and missed faults (dashed rings).
  for (const tr of S.tracks.values()) {
    const fade = dim && tr.key !== sel ? 0.35 : 1;
    for (const lb of tr.labels) {
      if (lb.detected || lb.end > t) continue;
      const p = posAt(tr, lb.start, true);
      if (!p) continue;
      ctx.globalAlpha = fade;
      ctx.setLineDash([3, 3]);
      ctx.strokeStyle = MISSED;
      ctx.lineWidth = 1.6;
      ctx.beginPath();
      ctx.arc(px(p[2]), py(p[1]), 10, 0, Math.PI * 2);
      ctx.stroke();
      ctx.setLineDash([]);
    }
    for (const ev of tr.events) {
      if (ev.t > t) continue;
      const p = posAt(tr, ev.t, true);
      if (!p) continue;
      ctx.globalAlpha = fade;
      marker(px(p[2]), py(p[1]), "diamond", ev.matched ? TP : FP, ev.matched ? 5 : 6.5);
    }
  }
  ctx.globalAlpha = 1;
}

// --------------------------------------------------------------------- timeline
const scrub = $("scrubber");
const sctx = scrub.getContext("2d");
const PAD = 12;

function tx(t, w) { return PAD + (t / S.duration) * (w - 2 * PAD); }

function drawScrubber() {
  const r = scrub.getBoundingClientRect();
  const w = r.width;
  const h = r.height;
  sctx.setTransform(scrub.width / w, 0, 0, scrub.height / h, 0, 0);
  sctx.fillStyle = "#0f151d";
  sctx.fillRect(0, 0, w, h);
  const d = S.data;
  sctx.font = "10px system-ui, sans-serif";
  sctx.textBaseline = "middle";

  const laneF = 8;
  const laneE = 34;
  sctx.fillStyle = "rgba(154,168,184,0.85)";
  // Axis ticks every 2 minutes, or 5 on narrow screens so labels don't collide.
  const step = w < 600 ? 300 : 120;
  for (let s = 0; s <= S.duration; s += step) {
    const x = Math.round(tx(s, w)) + 0.5;
    sctx.fillStyle = "rgba(154,168,184,0.18)";
    sctx.fillRect(x, 0, 1, h - 14);
    sctx.fillStyle = "rgba(154,168,184,0.85)";
    sctx.textAlign = s === 0 ? "left" : "center";
    sctx.fillText(fmtT(s), x, h - 7);
  }
  sctx.textAlign = "left";

  // Fault intervals (lane 1).
  for (const lb of d.labels) {
    const x0 = tx(lb.start, w);
    const x1 = Math.max(x0 + 3, tx(lb.end, w));
    sctx.fillStyle = faultColor(lb.fault_type);
    sctx.globalAlpha = S.selected && lb.track_key !== S.selected ? 0.3 : 0.9;
    sctx.fillRect(x0, laneF, x1 - x0, 16);
    if (!lb.detected) {
      sctx.globalAlpha = 1;
      sctx.strokeStyle = MISSED;
      sctx.setLineDash([2, 2]);
      sctx.strokeRect(x0 - 2.5, laneF - 2.5, x1 - x0 + 5, 21);
      sctx.setLineDash([]);
    }
  }
  sctx.globalAlpha = 1;
  // Detections (lane 2): true positives short, false positives tall.
  for (const ev of d.events) {
    const x = Math.round(tx(ev.t, w)) + 0.5;
    sctx.globalAlpha = S.selected && ev.track_key !== S.selected ? 0.3 : 1;
    sctx.fillStyle = ev.matched ? TP : FP;
    sctx.fillRect(x - 1, ev.matched ? laneE + 4 : laneE, 2, ev.matched ? 14 : 22);
  }
  sctx.globalAlpha = 1;

  // Cursor.
  const cx = tx(S.t, w);
  sctx.fillStyle = "rgba(108,182,255,0.12)";
  sctx.fillRect(PAD, 0, cx - PAD, h - 14);
  sctx.fillStyle = "#6cb6ff";
  sctx.fillRect(cx - 1, 0, 2, h - 14);
  sctx.beginPath();
  sctx.moveTo(cx - 6, 0); sctx.lineTo(cx + 6, 0); sctx.lineTo(cx, 7); sctx.closePath();
  sctx.fill();
}

function setTime(t, { stop = false } = {}) {
  S.t = Math.min(S.duration, Math.max(0, t));
  if (stop) setPlaying(false);
  scrub.setAttribute("aria-valuenow", String(Math.round(S.t)));
  scrub.setAttribute("aria-valuetext", `${fmtT(S.t)} of ${fmtT(S.duration)}`);
  const start = new Date(Date.parse(S.data.meta.start) + S.t * 1000);
  $("clock").textContent = `${fmtT(S.t)} / ${fmtT(S.duration)}  ·  ${start.toISOString().slice(11, 19)} UTC`;
  updateChips();
  S.dirty = true;
}

function updateChips() {
  const box = $("status-chips");
  box.replaceChildren();
  const t = S.t;
  for (const lb of S.data.labels) {
    if (!lb.track_key.startsWith("source:") || t < lb.start || t > lb.end) continue;
    box.append(el("span", { class: "chip", style: { borderColor: faultColor(lb.fault_type) },
      text: `Injected: ${nice(lb.fault_type)} on ${lb.track_key}` }));
  }
  for (const ev of S.data.events) {
    if (!ev.track_key.startsWith("source:") || t < ev.t || t > ev.t + 60) continue;
    box.append(el("span", { class: "chip", style: { borderColor: ev.matched ? TP : FP },
      text: `${ev.matched ? "Detected" : "False alarm"}: ${nice(ev.rule)} on ${ev.track_key}` }));
  }
}

// --------------------------------------------------------------------- playback
function setPlaying(on) {
  S.playing = on;
  $("play").setAttribute("aria-label", on ? "Pause" : "Play");
  $("play-icon").textContent = on ? "❚❚" : "▶";
  if (on && S.t >= S.duration) setTime(0);
}

let lastFrame = null;
function frame(ts) {
  if (S.playing && lastFrame != null) {
    const next = S.t + ((ts - lastFrame) / 1000) * S.speed;
    if (next >= S.duration) { setTime(S.duration); setPlaying(false); } else setTime(next);
  }
  lastFrame = ts;
  if (S.dirty && S.data) {
    S.dirty = false;
    drawMap();
    drawScrubber();
  }
  requestAnimationFrame(frame);
}

// --------------------------------------------------------------------- panel
function tile(value, label, hint) {
  return el("div", { class: "tile", title: hint },
    el("div", { class: "v", text: value }), el("div", { class: "k", text: label }),
    el("div", { class: "h", text: hint }));
}

function renderMetrics() {
  const m = S.data.metrics;
  $("tiles").replaceChildren(
    tile(pct(m.precision), "Precision", "detections that were real faults"),
    tile(pct(m.recall), "Recall", "injected faults caught"),
    tile(m.false_alarms_per_track_hour.toFixed(2), "False alarms", "per track-hour"),
  );
  $("counts").textContent =
    `${m.n_events} detections (${m.true_events} true, ${m.false_events} false) · ` +
    `${m.n_faults} faults (${m.detected_faults} caught) · ${S.data.tracks.length} tracks · ` +
    `${m.track_hours.toFixed(1)} track-hours · ${m.n_observations.toLocaleString("en-US")} messages`;

  const fb = $("fault-table").tBodies[0];
  fb.replaceChildren();
  for (const ft of S.data.fault_types) {
    const f = m.per_fault[ft];
    if (!f) continue;
    fb.append(el("tr", {},
      el("td", {}, el("span", { class: "swatch", style: { background: faultColor(ft) } }), nice(ft)),
      el("td", { class: "num", text: f.n_faults }),
      el("td", { class: "num", text: f.detected }),
      el("td", { class: "num", text: pct(f.recall) }),
      el("td", { class: "num", text: f.latency_mean_s == null ? "–" : `${f.latency_mean_s.toFixed(1)} s` })));
  }
  const rb = $("rule-table").tBodies[0];
  rb.replaceChildren();
  for (const [rule, r] of Object.entries(m.per_rule)) {
    rb.append(el("tr", {},
      el("td", { text: nice(rule) }),
      el("td", { class: "num", text: r.events }),
      el("td", { class: "num", text: r.true_events }),
      el("td", { class: "num", text: pct(r.events ? r.true_events / r.events : null) })));
  }
}

function renderLegend() {
  const lg = $("legend");
  lg.replaceChildren();
  const sw = (draw) => {
    const c = el("canvas", { width: "28", height: "16", "aria-hidden": "true" });
    c.style.width = "14px";
    c.style.height = "8px";
    const g = c.getContext("2d");
    g.scale(2, 2);
    draw(g);
    return c;
  };
  const icon = (draw) => {
    const c = el("canvas", { width: "28", height: "28", "aria-hidden": "true" });
    c.style.width = "14px";
    c.style.height = "14px";
    const g = c.getContext("2d");
    g.scale(2, 2);
    draw(g);
    return c;
  };
  const row = (iconEl, label) => el("div", { class: "row" }, iconEl, el("span", { text: label }));
  lg.append(el("div", { class: "head", text: "Tracks" }));
  for (const [kind, c] of Object.entries(TRACK_COLORS)) {
    lg.append(row(sw((g) => { g.fillStyle = c; g.fillRect(0, 3, 14, 2); }), kind));
  }
  lg.append(el("div", { class: "head", text: "Scoring" }));
  const dia = (c) => icon((g) => {
    g.beginPath(); g.moveTo(7, 1.5); g.lineTo(12.5, 7); g.lineTo(7, 12.5); g.lineTo(1.5, 7); g.closePath();
    g.fillStyle = c; g.fill();
  });
  lg.append(row(dia(TP), "true positive"));
  lg.append(row(dia(FP), "false positive"));
  lg.append(row(icon((g) => {
    g.setLineDash([2, 2]); g.strokeStyle = MISSED; g.lineWidth = 1.4;
    g.beginPath(); g.arc(7, 7, 5.5, 0, Math.PI * 2); g.stroke();
  }), "missed fault"));
  lg.append(el("div", { class: "row" }));
  lg.append(el("div", { class: "head", text: "Injected faults" }));
  for (const ft of S.data.fault_types) {
    lg.append(row(sw((g) => { g.fillStyle = faultColor(ft); g.fillRect(0, 2, 14, 4); }), nice(ft)));
  }
}

function populateTypeFilter() {
  const sel = $("f-type");
  const names = [...new Set([...S.data.rules, ...S.data.fault_types])].sort();
  for (const n of names) sel.append(el("option", { value: n, text: nice(n) }));
}

function trackName(key) {
  const tr = S.tracks.get(key);
  return tr?.callsign ? `${tr.callsign} (${key})` : key;
}

function renderList() {
  const status = $("f-status").value;
  const type = $("f-type").value;
  const q = $("f-text").value.trim().toLowerCase();
  const ul = $("event-list");
  ul.replaceChildren();
  let n = 0;
  const key = `${status}|${type}|${q}`;
  if (key !== S.listKey) { S.listKey = key; S.listLimit = LIST_PAGE; }
  for (const it of S.items) {
    if (status !== "all" && it.kind !== status) continue;
    if (type && it.name !== type) continue;
    if (q) {
      const hay = `${trackName(it.key)} ${it.msg} ${it.name} ${(S.tracks.get(it.key)?.callsigns ?? []).join(" ")}`.toLowerCase();
      if (!hay.includes(q)) continue;
    }
    n++;
    if (n > S.listLimit && it.id !== S.selectedItem) continue;
    const label = { tp: "TRUE", fp: "FALSE", missed: "MISSED" }[it.kind];
    const btn = el("button", {
      type: "button",
      class: it.id === S.selectedItem ? "selected" : "",
      "aria-label": `${fmtT(it.t)} ${nice(it.name)} on ${trackName(it.key)}: ${label}. Jump to this time.`,
      onclick: () => select(it),
    },
    el("span", { class: "t", text: fmtT(it.t) }),
    el("span", { class: "what", text: `${nice(it.name)} · ${trackName(it.key)}` }),
    el("span", { class: `badge ${it.kind}`, text: label }),
    el("span", { class: "msg", text: it.msg }));
    ul.append(el("li", {}, btn));
  }
  const shown = ul.children.length;
  $("list-count").textContent = n === S.items.length
    ? `${n} items · showing ${shown}`
    : `${n} of ${S.items.length} match · showing ${shown}`;
  const more = $("more");
  more.hidden = shown >= n;
  more.textContent = `Show ${Math.min(LIST_PAGE, n - shown)} more`;
}

function select(it) {
  S.selectedItem = it.id;
  selectTrack(S.tracks.has(it.key) ? it.key : null);
  setTime(it.kind === "missed" ? it.ref.end : it.t, { stop: true });
  // Bring the point into view if it is off-screen.
  const tr = S.tracks.get(it.key);
  const p = tr && posAt(tr, it.t, true);
  if (p) {
    const x = px(p[2]);
    const y = py(p[1]);
    if (x < 40 || x > W - 40 || y < 40 || y > H - 40) { S.view.cx = p[2]; S.view.cy = p[1]; }
  }
  // On narrow screens the list sits below the map: bring the map back into view.
  if (matchMedia("(max-width: 860px)").matches) {
    $("map").scrollIntoView({ behavior: "smooth", block: "start" });
  }
  renderList();
}

function selectTrack(key) {
  S.selected = key;
  const card = $("track-card");
  if (!key) { card.hidden = true; S.dirty = true; return; }
  const tr = S.tracks.get(key);
  const close = el("button", { type: "button", class: "close", "aria-label": "Close track details",
    onclick: () => { S.selectedItem = null; selectTrack(null); renderList(); } }, "×");
  const list = el("ul");
  for (const lb of tr.labels) {
    list.append(el("li", { text: `${nice(lb.fault_type)} at ${fmtT(lb.start)}: ${lb.detected ? `caught at ${fmtT(lb.first_detection)}` : "missed"}` }));
  }
  const fps = tr.events.filter((e) => !e.matched);
  for (const ev of fps) list.append(el("li", { text: `false alarm: ${nice(ev.rule)} at ${fmtT(ev.t)}` }));
  if (!tr.labels.length && !fps.length) list.append(el("li", { text: "no faults injected, no alarms" }));
  const names = tr.callsigns.length > 1 ? `callsigns seen: ${tr.callsigns.join(", ")}` : "";
  card.replaceChildren(close,
    el("h3", { text: tr.callsign ?? key }),
    el("p", { class: "sub", text: `${tr.kind} · ${key}${names ? ` · ${names}` : ""}` }),
    list);
  card.hidden = false;
  S.dirty = true;
}

// --------------------------------------------------------------------- interaction
function zoomAt(factor, x = W / 2, y = H / 2) {
  const lon = toLon(x);
  const lat = toLat(y);
  const k = Math.min(Math.max(S.view.k * factor, S.home.k * 0.5), S.home.k * 60);
  S.view.k = k;
  S.view.cx = lon - (x - W / 2) / (k * S.cosLat);
  S.view.cy = lat + (y - H / 2) / k;
  S.dirty = true;
}

function nearestTrack(x, y) {
  let best = null;
  let bestD = 14 * 14;
  for (const tr of S.tracks.values()) {
    const pts = tr.clean.length ? tr.clean : tr.points;
    const i = lastAtOrBefore(pts, S.t);
    const cand = [];
    if (i >= 0 && S.t - pts[i][0] <= 90) cand.push(pts[i]);
    for (const run of tr.runs) cand.push(...run.pts);
    for (const p of cand) {
      const d = (px(p[2]) - x) ** 2 + (py(p[1]) - y) ** 2;
      if (d < bestD) { bestD = d; best = tr.key; }
    }
  }
  return best;
}

function bindMap() {
  let drag = null;
  map.addEventListener("wheel", (e) => {
    e.preventDefault();
    const r = map.getBoundingClientRect();
    zoomAt(Math.exp(-e.deltaY * 0.0015), e.clientX - r.left, e.clientY - r.top);
  }, { passive: false });
  map.addEventListener("pointerdown", (e) => {
    drag = { x: e.clientX, y: e.clientY, cx: S.view.cx, cy: S.view.cy, moved: false };
    map.setPointerCapture(e.pointerId);
  });
  map.addEventListener("pointermove", (e) => {
    if (!drag) return;
    const dx = e.clientX - drag.x;
    const dy = e.clientY - drag.y;
    if (Math.abs(dx) + Math.abs(dy) > 3) { drag.moved = true; map.classList.add("dragging"); }
    S.view.cx = drag.cx - dx / (S.view.k * S.cosLat);
    S.view.cy = drag.cy + dy / S.view.k;
    S.dirty = true;
  });
  map.addEventListener("pointerup", (e) => {
    if (drag && !drag.moved) {
      const r = map.getBoundingClientRect();
      const key = nearestTrack(e.clientX - r.left, e.clientY - r.top);
      S.selectedItem = null;
      selectTrack(key);
      renderList();
    }
    drag = null;
    map.classList.remove("dragging");
  });
  $("zoom-in").addEventListener("click", () => zoomAt(1.5));
  $("zoom-out").addEventListener("click", () => zoomAt(1 / 1.5));
  $("zoom-reset").addEventListener("click", () => { S.view = { ...S.home }; S.dirty = true; });
}

function bindTimeline() {
  const tAt = (clientX) => {
    const r = scrub.getBoundingClientRect();
    return ((clientX - r.left - PAD) / (r.width - 2 * PAD)) * S.duration;
  };
  let down = false;
  scrub.addEventListener("pointerdown", (e) => {
    down = true;
    scrub.setPointerCapture(e.pointerId);
    setTime(tAt(e.clientX), { stop: true });
  });
  scrub.addEventListener("pointermove", (e) => { if (down) setTime(tAt(e.clientX)); });
  scrub.addEventListener("pointerup", () => { down = false; });
  scrub.addEventListener("keydown", (e) => {
    const step = e.shiftKey ? 60 : 10;
    const keys = {
      ArrowRight: S.t + step, ArrowUp: S.t + step, ArrowLeft: S.t - step, ArrowDown: S.t - step,
      PageUp: S.t + 120, PageDown: S.t - 120, Home: 0, End: S.duration,
    };
    if (e.key in keys) { e.preventDefault(); setTime(keys[e.key], { stop: true }); }
    if (e.key === " ") { e.preventDefault(); setPlaying(!S.playing); }
  });
  $("play").addEventListener("click", () => setPlaying(!S.playing));
  $("speed").addEventListener("change", (e) => { S.speed = Number(e.target.value); });
  for (const id of ["f-status", "f-type"]) $(id).addEventListener("change", renderList);
  $("f-text").addEventListener("input", renderList);
}

// --------------------------------------------------------------------- benchmark (optional)
function fmtCell(v) {
  if (typeof v === "number") return Number.isInteger(v) ? String(v) : v.toFixed(3);
  if (v == null) return "–";
  if (typeof v === "object") return JSON.stringify(v);
  return String(v);
}

/** results.json is written by `tilab report` (10 simulated days, bootstrap CIs). */
async function loadBenchmark() {
  let res;
  try {
    res = await fetch("data/results.json", { cache: "no-cache" });
  } catch {
    return;
  }
  if (!res.ok) return;
  let doc;
  try { doc = await res.json(); } catch { return; }
  if (!doc || !Array.isArray(doc.per_fault) || !doc.summary) return;
  const ci = (k) => {
    const v = doc.summary[k];
    return Array.isArray(v) ? `${v[0].toFixed(3)} [${v[1].toFixed(3)}, ${v[2].toFixed(3)}]` : "–";
  };
  const table = $("bench-table");
  const heads = [["Fault", ""], ["Faults", "num"], ["Caught", "num"], ["Recall", "num"], ["p50", "num"]];
  table.tHead.replaceChildren(el("tr", {}, ...heads.map(([h, c]) => el("th", { scope: "col", class: c, text: h }))));
  table.tBodies[0].replaceChildren(...doc.per_fault.map((r) => el("tr", {},
    el("td", {}, el("span", { class: "swatch", style: { background: faultColor(r.fault_type) } }), nice(r.fault_type)),
    el("td", { class: "num", text: fmtCell(r.faults) }),
    el("td", { class: "num", text: fmtCell(r.detected) }),
    el("td", { class: "num", text: pct(r.recall) }),
    el("td", { class: "num", text: r.latency_p50_s == null ? "–" : `${r.latency_p50_s.toFixed(1)} s` }))));
  $("bench-note").textContent =
    `${doc.seeds.length} simulated days. Recall ${ci("recall")}, precision per alarm ` +
    `${ci("precision_alarms")}, false alarms per track-hour ${ci("false_alarms_per_track_hour")} ` +
    "(95 % bootstrap CI). p50 = median delay from fault start to first detection. Generated by `tilab report`.";
  $("bench").hidden = false;
  renderHero(doc);
}

/** Headline numbers from the multi-day benchmark (results.json), shown above the map. */
function renderHero(doc) {
  const mid = (k) => (Array.isArray(doc.summary[k]) ? doc.summary[k][0] : null);
  const range = (k, f) => {
    const v = doc.summary[k];
    return Array.isArray(v) ? `95% CI ${f(v[1])}–${f(v[2])}` : "";
  };
  const faults = doc.per_fault.reduce((a, r) => a + (r.faults ?? 0), 0);
  const kpi = (v, k, sub) => el("div", { class: "kpi" },
    el("span", { class: "v", text: v }), el("span", { class: "k", text: k }), el("span", { class: "s", text: sub }));
  const fa = mid("false_alarms_per_track_hour");
  const thr = doc.throughput?.all?.obs_per_s;
  $("kpis").replaceChildren(
    kpi(pct(mid("recall")), "recall", range("recall", pct)),
    kpi(pct(mid("precision_alarms")), "precision", range("precision_alarms", pct)),
    kpi(fa == null ? "–" : fa.toFixed(2), "false alarms / track-hr", range("false_alarms_per_track_hour", (x) => x.toFixed(2))),
    kpi(String(faults), "faults injected", `${doc.seeds.length} simulated days`),
    ...(thr ? [kpi(`${Math.round(thr / 1000)}k`, "msgs / s", "all detectors, one core")] : []),
  );
  $("hero").hidden = false;
  S.dirty = true;
}

function bindLegend() {
  const btn = $("legend-toggle");
  const lg = $("legend");
  const set = (open) => {
    btn.setAttribute("aria-expanded", String(open));
    lg.hidden = !open;
  };
  // Open by default only where the map has room for it next to the tracks.
  set(matchMedia("(min-width: 1181px) and (min-height: 800px)").matches);
  btn.addEventListener("click", () => set(lg.hidden));
}

// --------------------------------------------------------------------- boot
async function main() {
  let data;
  try {
    const res = await fetch("data/demo.json");
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    data = await res.json();
  } catch (err) {
    $("loading").textContent = `Could not load data/demo.json (${err.message}). Run \`tilab export-demo\`.`;
    return;
  }
  S.data = data;
  prepare(data);
  $("loading").remove();
  scrub.setAttribute("aria-valuemax", String(S.duration));
  renderMetrics();
  renderLegend();
  bindLegend();
  populateTypeFilter();
  $("more").addEventListener("click", () => { S.listLimit += LIST_PAGE; renderList(); });
  renderList();
  bindMap();
  bindTimeline();
  new ResizeObserver(resize).observe(map);
  new ResizeObserver(() => { S.dirty = true; resize(); }).observe(scrub);
  resize();
  const start = Number(new URLSearchParams(location.search).get("t"));
  setTime(Number.isFinite(start) && start > 0 ? start : S.duration);
  requestAnimationFrame(frame);
  loadBenchmark();
}

main();
