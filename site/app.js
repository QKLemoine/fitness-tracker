const css = (v) => getComputedStyle(document.documentElement).getPropertyValue(v).trim();
const SPORTS = ["Run", "Ride", "Swim", "Other"];
const COLOR = { Run: css("--run"), Ride: css("--ride"), Swim: css("--swim"), Other: css("--other") };
const TEXT2 = css("--text-secondary"), GRID = css("--grid"), SURFACE = css("--surface-1");
const state = { sports: new Set(["Run", "Ride", "Swim"]), range: "90" };
let ALL = [], map, routeLayer, charts = {};

// ---------- helpers ----------
const decode = (s) => {
  const pts = []; let i = 0, lat = 0, lng = 0;
  while (i < s.length) {
    for (const which of [0, 1]) {
      let shift = 0, res = 0, b;
      do { b = s.charCodeAt(i++) - 63; res |= (b & 0x1f) << shift; shift += 5; } while (b >= 0x20);
      const d = res & 1 ? ~(res >> 1) : res >> 1;
      which ? (lng += d) : (lat += d);
    }
    pts.push([lat / 1e5, lng / 1e5]);
  }
  return pts;
};
const mmss = (s) => `${Math.floor(s / 60)}:${String(Math.round(s % 60)).padStart(2, "0")}`;
const hms = (s) => { const h = Math.floor(s / 3600), m = Math.round((s % 3600) / 60); return h ? `${h}h ${m}m` : `${m}m`; };
const fmtDate = (d) => new Date(d).toLocaleDateString(undefined, { month: "short", day: "numeric", year: "numeric" });
const num = (n, d = 0) => n.toLocaleString(undefined, { maximumFractionDigits: d, minimumFractionDigits: d });
const weekStart = (d) => { const x = new Date(d); x.setHours(0, 0, 0, 0); x.setDate(x.getDate() - ((x.getDay() + 6) % 7)); return x; };

function inRange(a) {
  if (state.range === "all") return true;
  const d = new Date(a.date), now = new Date();
  if (state.range === "ytd") return d.getFullYear() === now.getFullYear();
  return now - d <= Number(state.range) * 86400e3;
}
const filtered = () => ALL.filter((a) => state.sports.has(a.sport) && inRange(a));

function rollingMedian(points, days = 42) {
  // points sorted by x; median of y over the trailing window, one value per point
  return points.map((p, i) => {
    const win = [];
    for (let j = i; j >= 0 && p.x - points[j].x <= days * 86400e3; j--) win.push(points[j].y);
    win.sort((a, b) => a - b);
    return { x: p.x, y: win[Math.floor(win.length / 2)] };
  });
}

// ---------- chart defaults ----------
Chart.defaults.color = TEXT2;
Chart.defaults.font.family = getComputedStyle(document.body).fontFamily;
Chart.defaults.font.size = 11;
Chart.defaults.borderColor = GRID;
Chart.defaults.plugins.legend.display = false;
Chart.defaults.plugins.tooltip.backgroundColor = "#262626";
Chart.defaults.plugins.tooltip.borderColor = "#3a3a3a";
Chart.defaults.plugins.tooltip.borderWidth = 1;
Chart.defaults.plugins.tooltip.padding = 10;
Chart.defaults.plugins.tooltip.titleColor = "#efefef";
Chart.defaults.plugins.tooltip.bodyColor = "#cfcfcf";
Chart.defaults.maintainAspectRatio = false;

const timeAxis = { type: "time", time: { tooltipFormat: "MMM d, yyyy" }, grid: { display: false }, ticks: { maxTicksLimit: 7 } };

function trendChart(id, acts, sport, value, { reverse = false, fmt = (v) => num(v, 1), label }) {
  const pts = acts.filter((a) => a.sport === sport).map((a) => ({ x: +new Date(a.date), y: value(a), a }))
    .filter((p) => Number.isFinite(p.y)).sort((p, q) => p.x - q.x);
  charts[id]?.destroy();
  const canvas = document.getElementById(id);
  canvas.parentElement.querySelector(".empty")?.remove();
  canvas.style.display = pts.length ? "" : "none";
  if (!pts.length) {
    canvas.insertAdjacentHTML("afterend", `<div class="empty">No ${sport.toLowerCase()} data in this range</div>`);
    return;
  }
  charts[id] = new Chart(canvas, {
    data: {
      datasets: [
        { type: "scatter", label, data: pts, pointRadius: 4, pointHoverRadius: 6, pointHitRadius: 8,
          // filled = outdoor with GPS; hollow ring = indoor / no GPS
          backgroundColor: pts.map((p) => (p.a.nogps || p.a.indoor ? "transparent" : COLOR[sport] + "99")),
          borderColor: pts.map((p) => (p.a.nogps || p.a.indoor ? COLOR[sport] : SURFACE)),
          borderWidth: pts.map((p) => (p.a.nogps || p.a.indoor ? 2 : 1)) },
        { type: "line", label: "6-week median", data: rollingMedian(pts), borderColor: COLOR[sport], borderWidth: 2, pointRadius: 0, pointHitRadius: 0, cubicInterpolationMode: "monotone" },
      ],
    },
    options: {
      interaction: { mode: "nearest", intersect: true },
      scales: { x: timeAxis, y: { reverse, grid: { color: GRID }, border: { display: false }, ticks: { callback: fmt } } },
      plugins: {
        tooltip: {
          filter: (i) => i.datasetIndex === 0,
          callbacks: {
            title: (items) => items[0]?.raw.a.name,
            label: (i) => `${fmtDate(i.raw.x)} · ${label}: ${fmt(i.raw.y)}${i.raw.a.indoor ? " · indoor" : i.raw.a.nogps ? " · no GPS" : ""}`,
          },
        },
      },
    },
  });
}

// ---------- per-sport trend cards with a metric switch ----------
// Every activity lands in at least one metric (Time needs nothing but a duration),
// so indoor sessions without distance or GPS still show up.
const METRICS = {
  "c-pace": { sport: "Run", list: [
    ["Pace", (a) => (a.dist > 200 ? a.time / (a.dist / 1000) : NaN), { reverse: true, fmt: mmss, label: "Pace", unit: "min/km" }],
    ["Distance", (a) => (a.dist ? a.dist / 1000 : NaN), { fmt: (v) => `${num(v, 1)} km`, label: "Distance", unit: "km" }],
    ["Time", (a) => a.time / 60, { fmt: (v) => `${Math.round(v)} min`, label: "Time", unit: "minutes" }],
  ] },
  "c-power": { sport: "Ride", list: [
    ["Speed", (a) => (a.dist > 500 ? a.dist / 1000 / (a.time / 3600) : NaN), { fmt: (v) => `${num(v, 1)} km/h`, label: "Avg speed", unit: "km/h" }],
    ["Power", (a) => a.watts ?? NaN, { fmt: (v) => `${Math.round(v)} W`, label: "Avg power", unit: "watts" }],
    ["Distance", (a) => (a.dist ? a.dist / 1000 : NaN), { fmt: (v) => `${num(v, 1)} km`, label: "Distance", unit: "km" }],
    ["Time", (a) => a.time / 60, { fmt: (v) => `${Math.round(v)} min`, label: "Time", unit: "minutes" }],
  ] },
  "c-swim": { sport: "Swim", list: [
    ["Pace", (a) => (a.dist > 50 ? a.time / (a.dist / 100) : NaN), { reverse: true, fmt: mmss, label: "Pace", unit: "min per 100 m" }],
    ["Distance", (a) => (a.dist ? a.dist : NaN), { fmt: (v) => `${num(v)} m`, label: "Distance", unit: "metres" }],
    ["Time", (a) => a.time / 60, { fmt: (v) => `${Math.round(v)} min`, label: "Time", unit: "minutes" }],
  ] },
};
const metricChoice = {};

function renderMetric(id, acts) {
  const def = METRICS[id];
  const card = document.getElementById(id).closest(".card");
  const pick = metricChoice[id] || def.list[0][0];
  const [name, fn, opts] = def.list.find((m) => m[0] === pick);
  let bar = card.querySelector(".metric-bar");
  if (!bar) {
    bar = document.createElement("div");
    bar.className = "metric-bar";
    card.querySelector(".card-head").after(bar);
    bar.addEventListener("click", (e) => {
      const m = e.target.closest("button")?.dataset.m;
      if (m) { metricChoice[id] = m; render(); }
    });
  }
  bar.innerHTML = def.list.map(([m]) => `<button data-m="${m}" aria-pressed="${m === name}">${m}</button>`).join("")
    + `<span class="muted">${opts.unit} · hollow = indoor / no GPS · line = 6-week median</span>`;
  trendChart(id, acts, def.sport, fn, opts);
}


// ---------- goals: compare current fitness with an event's field ----------
const LEVEL_COLORS = ["#338ced", "#2370cd", "#1b64be", "#1757ac", "#0f4a96", "#0e3d7e"]; // fastest brightest
const RECENT_DAYS = 56;
const RIEGEL = 1.06, OFF_BIKE = 1.08;
let goalIdx = 0;
const goalCharts = {};

function recent(acts, sport, days = RECENT_DAYS) {
  const cut = Date.now() - days * 86400e3;
  return acts.filter((a) => a.sport === sport && +new Date(a.date) >= cut);
}
const median = (xs) => { const v = [...xs].sort((a, b) => a - b); return v.length ? v[Math.floor((v.length - 1) / 2)] : NaN; };
const bestN = (xs, n = 3) => median([...xs].sort((a, b) => a - b).slice(0, n)); // median of the n fastest

// Race-time projection from a single activity, for one leg. Returns seconds or NaN.
function projectFrom(a, seg) {
  const f = seg.course_factor || 1;
  if (seg.sport === "Swim") return a.dist >= 300 ? (a.time / a.dist) * seg.distance_m * f : NaN;
  if (seg.sport === "Ride") return !a.indoor && a.dist >= 10000 ? (a.time / a.dist) * seg.distance_m * f : NaN;
  if (seg.sport === "Run") {
    const cands = [];
    if (a.dist >= 1000) cands.push(a.time * Math.pow(seg.distance_m / a.dist, RIEGEL));
    const E = { "1 mile": 1609.34, "2 mile": 3218.69, "5k": 5000, "10k": 10000, "15k": 15000, "10 mile": 16093.4, "Half-Marathon": 21097.5 };
    for (const [k, d] of Object.entries(E)) if (a.efforts?.[k]) cands.push(a.efforts[k] * Math.pow(seg.distance_m / d, RIEGEL));
    return cands.length ? Math.min(...cands) * (seg.multi ? OFF_BIKE : 1) * f : NaN;
  }
  return NaN;
}

function legStatus(seg, acts) {
  const rec = recent(acts, seg.sport);
  const proj = rec.map((a) => projectFrom(a, seg)).filter(Number.isFinite);
  const out = { proj: proj.length ? bestN(proj) : NaN, n: proj.length, note: "" };
  if (seg.sport === "Ride") {
    const w = rec.map((a) => a.watts).filter(Boolean);
    out.watts = w.length ? -bestN(w.map((x) => -x)) : NaN; // median of top 3 average powers
    if (!proj.length && rec.some((a) => a.indoor)) out.note = "only indoor rides recently; projection uses outdoor rides";
  }
  if (seg.sport === "Run") {
    const longest = Math.max(0, ...rec.map((a) => a.dist));
    if (proj.length && longest < 8000) out.note = `low confidence: longest recent run ${num(longest / 1000, 1)} km`;
  }
  if (!proj.length && !out.note) out.note = `no ${seg.label.toLowerCase()} sessions in the last ${RECENT_DAYS / 7} weeks`;
  return out;
}

// Where a time lands in the field, in words ("top 25%", "top half", ...).
const LEVEL_WORDS = { "Top 10%": "top 10% of the field", "Top 25%": "top 25% of the field", "Median": "top half of the field",
  "Beginner (75th pct)": "beginner range (top 75%)", "Back of pack (90th pct)": "back of the pack (top 90%)" };
function levelOf(t, bench, levels) {
  if (!Number.isFinite(t)) return null;
  for (const l of levels) if (t <= bench[l]) return LEVEL_WORDS[l] || `within ${l}`;
  return "slowest 10% of the field";
}
const hmsLong = (s) => { s = Math.round(s); const h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60), x = s % 60; return `${h ? h + ":" + String(m).padStart(2, "0") : m}:${String(x).padStart(2, "0")}`; };

function bulletHTML(bench, levels, you) {
  const vals = levels.map((l) => bench[l]);
  let lo = Math.min(vals[0] * 0.9, Number.isFinite(you) ? you * 0.97 : Infinity);
  let hi = Math.max(vals.at(-1) * 1.1, Number.isFinite(you) ? you * 1.03 : 0);
  const pos = (t) => ((t - lo) / (hi - lo)) * 100;
  const edges = [lo, ...vals, hi];
  let html = '<div class="bullet">';
  for (let i = 0; i < edges.length - 1; i++)
    html += `<div class="band" style="left:${pos(edges[i])}%;width:${pos(edges[i + 1]) - pos(edges[i])}%;background:${LEVEL_COLORS[i]}" title="${i === 0 ? "faster than " + levels[0] : i === edges.length - 2 ? "slower than " + levels.at(-1) : levels[i - 1] + " – " + levels[i]}"></div>`;
  vals.forEach((v, i) => (html += `<div class="tick" style="left:${pos(v)}%" title="${levels[i]}">${hmsLong(v)}</div>`));
  if (Number.isFinite(you)) html += `<div class="you" style="left:${pos(you)}%"></div><div class="you-label" style="left:${pos(you)}%">You ${hmsLong(you)}</div>`;
  return html + "</div>";
}

function renderGoals(acts) {
  const goals = window.FT_GOALS || [];
  const box = document.getElementById("goals");
  box.hidden = !goals.length;
  if (!goals.length) return;
  const pick = document.getElementById("goal-pick");
  if (!pick.options.length) {
    pick.innerHTML = goals.map((g, i) => `<option value="${i}">${g.name}</option>`).join("");
    pick.hidden = goals.length < 2;
    pick.onchange = () => { goalIdx = +pick.value; renderGoals(ALL); };
  }
  const g = goals[goalIdx];
  const L = g.levels;
  document.getElementById("goal-title").textContent = `Goal · ${g.name}`;
  if (g.date) {
    const day = new Date(g.date + "T12:00:00");
    const weeks = Math.round((day - Date.now()) / (7 * 86400e3));
    document.getElementById("goal-when").textContent = `${fmtDate(day)} · ${g.location} · ${weeks > 0 ? weeks + " weeks to go" : "past"}`;
  }
  document.getElementById("goal-sub").textContent =
    `Your projection uses your fastest sessions from the last ${RECENT_DAYS / 7} weeks, adjusted for this course. Bars show where the field finishes each leg.`;

  const multi = g.segments.length > 1;
  g.segments.forEach((s) => (s.multi = multi));
  let finish = 0, finishOk = true, rows = "";
  rows += `<div class="goal-legend">${["Faster than " + L[0], ...L.slice(0, -1).map((l, i) => `${l} – ${L[i + 1]}`), "Slower than " + L.at(-1)]
    .map((t, i) => `<span><i style="background:${LEVEL_COLORS[i]}"></i>${t}</span>`).join("")}<span><i style="background:#fff"></i>You (projected)</span></div>`;
  for (const seg of g.segments) {
    const st = legStatus(seg, acts);
    const lvl = levelOf(st.proj, seg.benchmarks_s, L);
    const gap = Number.isFinite(st.proj) ? st.proj - seg.benchmarks_s["Median"] : NaN;
    if (Number.isFinite(st.proj)) finish += st.proj; else finishOk = false;
    let verdict = Number.isFinite(st.proj)
      ? `<b>${hmsLong(st.proj)}</b> · ${lvl}<br><span class="muted">${gap > 0 ? hmsLong(gap) + " slower than median" : hmsLong(-gap) + " faster than median"}</span>`
      : `<span class="muted">No projection yet</span>`;
    if (seg.sport === "Ride") {
      const need = seg.watts_needed["Median"];
      verdict += `<br><span class="muted">Median needs ~${need} W${Number.isFinite(st.watts) ? ` · you average ${Math.round(st.watts)} W` : " · no power data yet"}</span>`;
    }
    if (st.note) verdict += `<br><span class="muted">${st.note}</span>`;
    rows += `<div class="leg"><div class="leg-name">${seg.label}<span class="muted">${num(seg.distance_m / 1000, 1)} km${seg.elevation_m ? ` · ↑${seg.elevation_m} m` : ""}</span></div>
      ${bulletHTML(seg.benchmarks_s, L, st.proj)}<div class="leg-verdict">${verdict}</div></div>`;
  }
  const tr = g.transitions_s?.["Median"] || 0;
  const fin = finishOk ? finish + tr : NaN;
  if (multi) rows += `<div class="leg"><div class="leg-name">Finish<span class="muted">incl. ~${hmsLong(tr)} transitions</span></div>
    ${bulletHTML(g.finish_s, L, fin)}<div class="leg-verdict">${finishOk ? `<b>${hmsLong(fin)}</b> · ${levelOf(fin, g.finish_s, L)}${g.cutoff_s ? `<br><span class="muted">cut-off ${hmsLong(g.cutoff_s)}</span>` : ""}` : `<span class="muted">Needs a projection for every leg</span>`}</div></div>`;
  document.getElementById("goal-legs").innerHTML = rows;

  // Trends: what each session projects to, over time, against the field's levels.
  const wrap = document.getElementById("goal-trends");
  wrap.innerHTML = g.segments.map((seg) => `<div class="card"><div class="card-head"><h2>${seg.label} vs field over time</h2>
      ${seg.sport === "Ride" ? '<div class="metric-bar" style="margin:0"><button data-m="time">Projected time</button><button data-m="power">Power</button></div>' : ""}</div>
      <div class="chart"><canvas id="gt-${seg.sport}"></canvas></div></div>`).join("");
  for (const seg of g.segments) {
    const bar = wrap.querySelector(`#gt-${seg.sport}`).closest(".card").querySelector(".metric-bar");
    const mode = goalCharts.rideMode || "time";
    if (bar) {
      bar.querySelectorAll("button").forEach((b) => b.setAttribute("aria-pressed", b.dataset.m === mode));
      bar.onclick = (e) => { const m = e.target.closest("button")?.dataset.m; if (m) { goalCharts.rideMode = m; renderGoals(ALL); } };
    }
    goalTrend(seg, acts, L, seg.sport === "Ride" && mode === "power");
  }

  document.getElementById("goal-notes").innerHTML = `<ul>${g.notes.map((n) => `<li>${n}</li>`).join("")}
    <li>Projections: ${multi ? "swim and bike scale your recent pace to the race distance; " : ""}run uses Riegel (exponent ${RIEGEL}) from your best recent run or effort${multi ? `, plus ${Math.round((OFF_BIKE - 1) * 100)}% for running off the bike` : ""}. Each is multiplied by the course factor.</li>
    ${g.segments.some((s) => s.watts_needed) ? `<li>Power needed assumes a ${g.assumptions.weight_kg} kg rider${g.assumptions.weight_set ? "" : " (not set: add athlete.weight_kg in config.json)"}, CdA ${g.assumptions.cda}, and the course's climbing.</li>` : ""}
    </ul><p>Sources: ${g.sources.map((u) => `<a href="${u}" target="_blank" rel="noopener">${new URL(u).hostname}</a>`).join(" · ")} (checked ${g.researched})</p>`;
}

const endLabels = {
  id: "endLabels",
  afterDatasetsDraw(chart) {
    const { ctx, chartArea } = chart;
    chart.data.datasets.forEach((ds, i) => {
      if (!ds.endLabel || !chart.isDatasetVisible(i)) return;
      const pt = chart.getDatasetMeta(i).data.at(-1);
      if (!pt || pt.y < chartArea.top || pt.y > chartArea.bottom) return;
      ctx.save(); ctx.font = "10px " + Chart.defaults.font.family; ctx.fillStyle = TEXT2; ctx.textAlign = "right";
      ctx.fillText(ds.endLabel, chartArea.right - 2, pt.y - 4); ctx.restore();
    });
  },
};

function goalTrend(seg, acts, levels, power) {
  const id = `gt-${seg.sport}`;
  goalCharts[id]?.destroy();
  const canvas = document.getElementById(id);
  const pts = acts.filter((a) => a.sport === seg.sport)
    .map((a) => ({ x: +new Date(a.date), y: power ? a.watts ?? NaN : projectFrom(a, seg), a }))
    .filter((p) => Number.isFinite(p.y)).sort((p, q) => p.x - q.x);
  if (!pts.length) {
    canvas.insertAdjacentHTML("afterend", `<div class="empty">${power ? "No rides with power data yet" : `No ${seg.label.toLowerCase()} sessions to project from yet`}</div>`);
    canvas.style.display = "none";
    return;
  }
  const x0 = pts[0].x, x1 = Math.max(pts.at(-1).x, Date.now());
  const show = ["Top 25%", "Median", "Beginner (75th pct)"].filter((l) => levels.includes(l));
  const ref = power ? seg.watts_needed : seg.benchmarks_s;
  const fmt = power ? (v) => `${Math.round(v)} W` : hmsLong;
  goalCharts[id] = new Chart(canvas, {
    data: { datasets: [
      { type: "scatter", label: power ? "Ride power" : "Projected", data: pts, pointRadius: 4, pointHoverRadius: 6, pointHitRadius: 8,
        backgroundColor: COLOR[seg.sport] + "99", borderColor: SURFACE, borderWidth: 1 },
      { type: "line", label: "6-week median", data: rollingMedian(pts), borderColor: COLOR[seg.sport], borderWidth: 2, pointRadius: 0, pointHitRadius: 0, cubicInterpolationMode: "monotone" },
      ...show.map((l, i) => ({ type: "line", label: l, endLabel: `${l.replace(/ \(.*/, "")} ${fmt(ref[l])}`,
        data: [{ x: x0, y: ref[l] }, { x: x1, y: ref[l] }], borderColor: ["#9c9c9c", "#cfcfcf", "#6f6f6f"][i],
        borderDash: [5, 4], borderWidth: 1.5, pointRadius: 0, pointHitRadius: 0 })),
    ] },
    options: {
      interaction: { mode: "nearest", intersect: true },
      scales: { x: { ...timeAxis, min: x0 - 3 * 86400e3, max: x1 + 3 * 86400e3 }, y: { reverse: !power, grid: { color: GRID }, border: { display: false }, ticks: { callback: fmt } } },
      plugins: { tooltip: { filter: (i) => i.datasetIndex === 0, callbacks: {
        title: (it) => it[0]?.raw.a.name,
        label: (i) => `${fmtDate(i.raw.x)} · ${power ? "avg power" : "projects to"} ${fmt(i.raw.y)}`,
      } } },
    },
    plugins: [endLabels],
  });
}

// ---------- render ----------
function renderTiles(acts) {
  const dist = acts.reduce((s, a) => s + a.dist, 0) / 1000;
  const time = acts.reduce((s, a) => s + a.time, 0);
  const elev = acts.reduce((s, a) => s + a.elev, 0);
  const tiles = [
    ["Activities", num(acts.length), ""],
    ["Distance", num(dist), "km"],
    ["Moving time", num(time / 3600, 1), "h"],
    ["Elevation", num(elev), "m"],
  ];
  for (const s of ["Run", "Ride", "Swim"]) if (state.sports.has(s)) {
    const d = acts.filter((a) => a.sport === s).reduce((t, a) => t + a.dist, 0) / 1000;
    tiles.push([`${s} distance`, num(d, s === "Swim" ? 1 : 0), "km"]);
  }
  document.getElementById("tiles").innerHTML = tiles
    .map(([l, v, u]) => `<div class="tile"><div class="label">${l}</div><div class="value">${v}<span class="unit">${u}</span></div></div>`).join("");
}

function renderMap(acts) {
  routeLayer.clearLayers();
  const bounds = [];
  let n = 0;
  for (const a of acts) {
    if (!a.route) continue;
    n++;
    for (const seg of a.route) {
      const pts = decode(seg);
      bounds.push(...pts);
      L.polyline(pts, { color: COLOR[a.sport], weight: 2, opacity: 0.45, smoothFactor: 1.2 })
        .bindPopup(`<b>${a.name}</b><br>${fmtDate(a.date)} · ${num(a.dist / 1000, 1)} km · ${hms(a.time)}`)
        .on("mouseover", function () { this.setStyle({ opacity: 1, weight: 4 }); this.bringToFront(); })
        .on("mouseout", function () { this.setStyle({ opacity: 0.45, weight: 2 }); })
        .addTo(routeLayer);
    }
  }
  // Activities without GPS (pool swims, indoor rides, treadmill): one badge per place and sport.
  const groups = new Map();
  for (const a of acts) {
    if (a.route || !a.spot) continue;
    const k = `${a.spot[0]},${a.spot[1]},${a.sport}`;
    if (!groups.has(k)) groups.set(k, { spot: a.spot, sport: a.sport, list: [] });
    groups.get(k).list.push(a);
  }
  let off = 0;
  for (const g of groups.values()) {
    off += g.list.length;
    const size = Math.round(26 + Math.min(18, Math.sqrt(g.list.length) * 4));
    const icon = L.divIcon({
      className: "spot-icon",
      html: `<div class="spot" style="--c:${COLOR[g.sport]};width:${size}px;height:${size}px">${g.list.length}</div>`,
      // Side by side per sport (Run left, Ride middle, Swim right) so badges never overlap at any zoom.
      iconSize: [size, size],
      iconAnchor: [size / 2 + ({ Run: 1.2, Swim: -1.2 }[g.sport] || 0) * 40, size / 2 + (g.sport === "Other" ? -40 : 0)],
    });
    const rows = [...g.list].sort((a, b) => b.date.localeCompare(a.date));
    const km = rows.reduce((t, a) => t + a.dist, 0) / 1000, hrs = rows.reduce((t, a) => t + a.time, 0) / 3600;
    L.marker([g.spot[0], g.spot[1]], { icon, riseOnHover: true })
      .bindPopup(`<b>${rows.length} ${g.sport.toLowerCase()}${rows.length === 1 ? "" : "s"} without GPS</b>`
        + `<div class="muted">${g.spot[2]} · ${num(km, 1)} km · ${num(hrs, 1)} h</div><div class="spot-list">`
        + rows.slice(0, 25).map((a) => `${fmtDate(a.date)} · ${a.name}${a.dist ? ` · ${num(a.dist / 1000, 1)} km` : ""} · ${hms(a.time)}`).join("<br>")
        + (rows.length > 25 ? `<br>… and ${rows.length - 25} more` : "") + "</div>")
      .addTo(routeLayer);
    bounds.push([g.spot[0], g.spot[1]]);
  }
  document.getElementById("route-count").textContent =
    `${n} routes · ${off} without GPS shown as numbered circles (indoor, pool, treadmill)`;
  if (bounds.length) map.fitBounds(bounds, { padding: [30, 30], maxZoom: 14 });
}

function renderWeekly(acts) {
  const weeks = new Map();
  for (const a of acts) {
    const k = +weekStart(a.date);
    if (!weeks.has(k)) weeks.set(k, { Run: 0, Ride: 0, Swim: 0, Other: 0 });
    weeks.get(k)[a.sport] += a.time / 3600;
  }
  // fill empty weeks so gaps show as gaps
  const keys = [...weeks.keys()].sort((a, b) => a - b);
  if (keys.length) for (let t = keys[0]; t <= keys.at(-1); t += 7 * 86400e3) {
    const k = +weekStart(t + 43200e3);
    if (!weeks.has(k)) weeks.set(k, { Run: 0, Ride: 0, Swim: 0, Other: 0 });
  }
  const xs = [...weeks.keys()].sort((a, b) => a - b);
  charts.weekly?.destroy();
  charts.weekly = new Chart(document.getElementById("c-weekly"), {
    type: "bar",
    data: {
      labels: xs,
      datasets: SPORTS.filter((s) => state.sports.has(s)).map((s) => ({
        label: s, data: xs.map((x) => weeks.get(x)[s]), backgroundColor: COLOR[s],
        borderColor: SURFACE, borderWidth: { top: 2 }, borderSkipped: "bottom", borderRadius: 3, stack: "t",
      })),
    },
    options: {
      plugins: {
        legend: { display: true, position: "top", align: "end", labels: { boxWidth: 8, boxHeight: 8, usePointStyle: true, pointStyle: "circle" } },
        tooltip: { mode: "index", intersect: false, callbacks: {
          title: (i) => `Week of ${fmtDate(+i[0].label)}`,
          label: (i) => ` ${i.dataset.label}: ${num(i.raw, 1)} h`,
          footer: (items) => `Total: ${num(items.reduce((s, i) => s + i.raw, 0), 1)} h`,
        } },
      },
      scales: {
        x: { ...timeAxis, stacked: true, time: { unit: "month" }, offset: true },
        y: { stacked: true, grid: { color: GRID }, border: { display: false }, ticks: { callback: (v) => `${v} h` } },
      },
    },
  });
}

function renderBests(acts) {
  const names = ["1k", "1 mile", "5k", "10k", "Half-Marathon", "Marathon"];
  const best = (list, n) => list.reduce((b, a) => (a.efforts?.[n] && (!b || a.efforts[n] < b.efforts[n]) ? a : b), null);
  const runsAll = ALL.filter((a) => a.sport === "Run"), runs = acts.filter((a) => a.sport === "Run");
  const rows = names.map((n) => [n, best(runs, n), best(runsAll, n)]).filter(([, , all]) => all);
  document.getElementById("bests").innerHTML = rows.length
    ? `<tr><th>Distance</th><th class="num">In range</th><th class="num">All-time</th><th>Set</th></tr>` +
      rows.map(([n, r, a]) => `<tr><td>${n}</td><td class="num">${r ? mmss(r.efforts[n]) : "–"}</td><td class="num">${mmss(a.efforts[n])}</td><td class="muted">${fmtDate(a.date)}</td></tr>`).join("")
    : `<tr><td class="empty">Best efforts appear once runs are synced with details</td></tr>`;

  // best 5k per month
  const months = new Map();
  for (const a of runs) if (a.efforts?.["5k"]) {
    const d = new Date(a.date), k = +new Date(d.getFullYear(), d.getMonth(), 1);
    if (!months.has(k) || a.efforts["5k"] < months.get(k).y) months.set(k, { x: k, y: a.efforts["5k"], a });
  }
  const pts = [...months.values()].sort((p, q) => p.x - q.x);
  charts.fivek?.destroy();
  charts.fivek = new Chart(document.getElementById("c-5k"), {
    type: "line",
    data: { datasets: [{ data: pts, borderColor: COLOR.Run, backgroundColor: COLOR.Run, borderWidth: 2, pointRadius: 4, pointBorderColor: SURFACE, pointBorderWidth: 2, pointHoverRadius: 6, pointHitRadius: 10, tension: 0.25 }] },
    options: {
      interaction: { mode: "nearest", intersect: false, axis: "x" },
      scales: { x: { ...timeAxis, time: { unit: "month", tooltipFormat: "MMMM yyyy" } }, y: { reverse: true, grid: { color: GRID }, border: { display: false }, ticks: { callback: mmss } } },
      plugins: { tooltip: { callbacks: { label: (i) => ` ${mmss(i.raw.y)} · ${i.raw.a.name}` } } },
    },
  });
}

function renderTable(acts) {
  const rows = [...acts].sort((a, b) => b.date.localeCompare(a.date));
  const pace = (a) => a.sport === "Run" ? `${mmss(a.time / (a.dist / 1000))} /km`
    : a.sport === "Swim" ? `${mmss(a.time / (a.dist / 100))} /100m`
    : `${num(a.dist / 1000 / (a.time / 3600), 1)} km/h`;
  document.getElementById("act-count").textContent = `${rows.length} in range`;
  document.getElementById("acts").innerHTML =
    `<thead><tr><th>Date</th><th>Activity</th><th class="num">Distance</th><th class="num">Time</th><th class="num">Pace / speed</th><th class="num">HR</th><th class="num">Watts</th><th class="num">Elev</th></tr></thead><tbody>` +
    rows.slice(0, 300).map((a) => `<tr>
      <td class="muted">${fmtDate(a.date)}</td>
      <td><span class="sport-dot" style="background:${COLOR[a.sport]}"></span>${a.name}<span class="muted"> · ${a.type}</span></td>
      <td class="num">${num(a.dist / 1000, 2)} km</td><td class="num">${hms(a.time)}</td><td class="num">${a.dist ? pace(a) : "–"}</td>
      <td class="num">${a.hr ? Math.round(a.hr) : "–"}</td><td class="num">${a.watts ? Math.round(a.watts) : "–"}</td><td class="num">${a.elev} m</td></tr>`).join("") + "</tbody>";
}

function render() {
  const acts = filtered();
  renderTiles(acts);
  renderMap(acts);
  renderWeekly(acts);
  renderMetric("c-pace", acts);
  trendChart("c-eff", acts, "Run", (a) => a.hr ? (a.dist / (a.time / 60)) / a.hr : NaN, { fmt: (v) => num(v, 2), label: "m per beat" });
  renderMetric("c-power", acts);
  renderMetric("c-swim", acts);
  renderBests(acts);
  renderGoals(ALL); // goals look at your recent sessions regardless of the filters above
  renderTable(acts);
}

function renderChips() {
  document.getElementById("sports").innerHTML = SPORTS.map((s) =>
    `<button class="chip" data-s="${s}" aria-pressed="${state.sports.has(s)}"><span class="dot" style="background:${COLOR[s]}"></span>${s}</button>`).join("");
}

// ---------- data: Supabase (signed in) or a local file (?data=sample-data.json) ----------
let sb = null;
async function loadData() {
  const file = new URLSearchParams(location.search).get("data");
  const cfg = window.FT_CONFIG || {};
  if (file || !cfg.supabaseUrl) {
    const res = await fetch(file || "data.json", { cache: "no-store" });
    return res.json();
  }
  sb = window.supabase.createClient(cfg.supabaseUrl, cfg.supabaseKey);
  const { data: { session } } = await sb.auth.getSession(); // also completes a magic-link sign-in from the URL
  if (location.hash.includes("access_token") || location.search.includes("code=")) history.replaceState(null, "", location.pathname);
  if (!session) { showSignIn(); return null; }
  document.getElementById("signout").hidden = false;
  const { data, error } = await sb.from("dashboard").select("data").eq("id", 1).maybeSingle();
  if (error) throw error;
  if (!data) {
    showSignIn(`Signed in as ${session.user.email}, but that account can't see this dashboard.`);
    return null;
  }
  return data.data;
}

function showSignIn(note = "") {
  const gate = document.getElementById("gate");
  gate.hidden = false;
  document.getElementById("gate-note").textContent = note;
  const form = document.getElementById("gate-form");
  form.onsubmit = async (e) => {
    e.preventDefault();
    const email = form.email.value.trim();
    const btn = form.querySelector("button");
    btn.disabled = true;
    const { error } = await sb.auth.signInWithOtp({
      email, options: { shouldCreateUser: false, emailRedirectTo: location.origin + location.pathname },
    });
    btn.disabled = false;
    document.getElementById("gate-note").textContent = error
      ? `Couldn't send the link: ${error.message}`
      : `Check ${email} for a sign-in link. Open it in this browser.`;
  };
}

async function main() {
  document.getElementById("signout").onclick = async () => { await sb?.auth.signOut(); location.reload(); };
  map = L.map("map", { zoomControl: true, preferCanvas: true }).setView([33.77, -84.39], 11);
  L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
    maxZoom: 19, attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors',
  }).addTo(map);
  routeLayer = L.layerGroup().addTo(map);

  const data = await loadData();
  if (!data) return; // waiting for sign-in
  ALL = data.activities;
  window.FT_GOALS = data.goals || [];
  document.getElementById("updated").textContent = `Updated ${new Date(data.updated).toLocaleString()} · ${ALL.length} activities`;

  renderChips();
  document.getElementById("sports").addEventListener("click", (e) => {
    const s = e.target.closest(".chip")?.dataset.s;
    if (!s) return;
    state.sports.has(s) ? state.sports.delete(s) : state.sports.add(s);
    renderChips(); render();
  });
  document.getElementById("range").addEventListener("change", (e) => { state.range = e.target.value; render(); });
  render();
}
main();
