"use strict";

// All text goes in through textContent (never innerHTML): pod names, run names and so on can't inject markup.
const $ = (id) => document.getElementById(id);
const SVG = "http://www.w3.org/2000/svg";
const VIOLET = "#B07BFF", GREEN = "#39FFB0", MAGENTA = "#FF3DF2", CYAN = "#22E3FF", AMBER = "#FFB547", RED = "#FF4D6D";
// Each node keeps its colour once it has one: the first three are fixed, new workers take the next free colour.
const NODE_COLORS = new Map([["master01", MAGENTA], ["k8s01", CYAN], ["k8s02", AMBER]]);
const SPARE_COLORS = ["#8CFF5A", "#FF8A5B", "#6C8CFF", "#D9A6FF", "#FFE45B", "#5BFFE0"];
const colorOf = (name) => {
  if (!NODE_COLORS.has(name)) NODE_COLORS.set(name, SPARE_COLORS[(NODE_COLORS.size - 3) % SPARE_COLORS.length]);
  return NODE_COLORS.get(name);
};
const REFRESH_MS = 10000;
const LIVE_MS = 5000;
const DASH = "–";

function el(tag, props = {}, ...children) {
  const node = document.createElement(tag);
  const { color, ...rest } = props;
  Object.assign(node, rest);
  if (color) node.style.setProperty("--c", color);
  node.append(...children);
  return node;
}
function svg(tag, attrs) {
  const node = document.createElementNS(SVG, tag);
  for (const [key, value] of Object.entries(attrs)) node.setAttribute(key, value);
  return node;
}
const pad = (n) => String(n).padStart(2, "0");
const clamp = (v, lo, hi) => Math.max(lo, Math.min(hi, v));
const sum = (list, pick) => list.reduce((total, item) => total + pick(item), 0);
const known = (value, format = String) => (value === null || value === undefined ? DASH : format(value));
const isAppPod = (pod) => /-(uat|prd)$/.test(pod.namespace);
const pair = (label, value) => el("span", {}, `${label} `, el("strong", { textContent: value }));
const pressed = (attr, value) => {
  for (const b of document.querySelectorAll(`[data-${attr}]`)) b.setAttribute("aria-pressed", String(b.dataset[attr] === value));
};
// Replaces a container's content only when its data changed, so scrolling and keyboard focus survive a refresh.
const drawn = new Map();
function render(id, data, build) {
  const key = JSON.stringify(data);
  if (drawn.get(id) === key) return;
  drawn.set(id, key);
  $(id).replaceChildren(...build());
}

// ----- Header: view toggle and clock -----
let hour12 = true;
let state = null;
const timeText = (d, seconds = false) => {
  const h = hour12 ? d.getHours() % 12 || 12 : pad(d.getHours());
  const suffix = hour12 ? (d.getHours() < 12 ? " AM" : " PM") : "";
  return `${h}:${pad(d.getMinutes())}${seconds ? `:${pad(d.getSeconds())}` : ""}${suffix}`;
};
function drawClock() {
  const d = new Date();
  $("clock").textContent = timeText(d, true);
  const day = ["SUN", "MON", "TUE", "WED", "THU", "FRI", "SAT"][d.getDay()];
  const month = ["JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"][d.getMonth()];
  $("date").textContent = `${day} ${pad(d.getDate())} ${month} ${d.getFullYear()}`;
}
for (const button of document.querySelectorAll("[data-clock]")) {
  button.addEventListener("click", () => {
    hour12 = button.dataset.clock === "12";
    pressed("clock", button.dataset.clock);
    drawClock();
    if (state) drawAlerts(state.alerts);
  });
}
// The open tab is kept in the address (#net, #topo), so a refresh stays on it.
function showView(view) {
  pressed("view", view);
  $("view-dash").hidden = view !== "dash";
  $("view-net").hidden = view !== "net";
  $("view-topo").hidden = view !== "topo";
}
for (const button of document.querySelectorAll("[data-view]")) {
  button.addEventListener("click", () => {
    showView(button.dataset.view);
    history.replaceState(null, "", button.dataset.view === "dash" ? location.pathname + location.search : `#${button.dataset.view}`);
  });
}
{
  const wanted = location.hash.slice(1);
  if (["net", "topo"].includes(wanted)) showView(wanted);
}

// ----- Dashboard -----
function drawTotals(vms) {
  const measured = vms.filter((vm) => vm.ramTotal);
  const ramTotal = sum(measured, (vm) => vm.ramTotal);
  const disks = vms.filter((vm) => vm.diskTotal);
  const diskTotal = sum(disks, (vm) => vm.diskTotal);
  const ringLength = 2 * Math.PI * 86;
  render("ring-ram", measured.map((vm) => [vm.name, vm.ramUsed, vm.ramTotal]), () => {
    let start = 0;
    return measured.map((vm) => {
      const length = (vm.ramUsed / ramTotal) * ringLength;
      const color = colorOf(vm.name);
      const arc = svg("circle", { cx: 110, cy: 110, r: 86, stroke: color, "stroke-dasharray": `0 ${start} ${Math.max(0, length - 2)} ${ringLength}` });
      arc.style.filter = `drop-shadow(0 0 6px ${color})`;
      start += length;
      return arc;
    });
  });
  const latest = vms.map((vm) => vm.cpu).filter((v) => v !== null);
  const average = latest.length ? Math.round(sum(latest, (v) => v) / latest.length) : null;
  const circle = 2 * Math.PI * 64;
  $("avg-cpu").textContent = known(average, (v) => `${v}%`);
  $("ring-cpu").setAttribute("stroke-dasharray", `${((average ?? 0) / 100) * circle} ${circle}`);
  render("totals", vms.map((vm) => [vm.up, vm.ramUsed, vm.ramTotal, vm.diskPct, vm.diskTotal]), () => [
    pair("RAM", measured.length ? `${sum(measured, (vm) => vm.ramUsed).toFixed(1)} / ${ramTotal.toFixed(1)} GB` : DASH),
    pair("VMs", vms.length ? `${vms.filter((vm) => vm.up).length} / ${vms.length} up` : DASH),
    ...vms.map((vm) => el("span", {}, el("i", { className: "swatch", color: colorOf(vm.name), textContent: "■ " }),
      `${vm.name} ${known(vm.ramUsed, (v) => `${v.toFixed(1)} GB`)}`)),
    pair("Disk", disks.length ? `${Math.round(sum(disks, (vm) => vm.diskPct * vm.diskTotal) / diskTotal)}% of ${Math.round(diskTotal)} GB` : DASH),
  ]);
}

// ----- Graph: CPU, memory or disk, live or over the last 15 to 60 minutes -----
const METRICS = { cpu: "CPU use", mem: "Memory use", disk: "Disk use" };
let metric = "cpu";
let range = "live";
let graph = null; // the last answer for the selected range
let graphTimer = 0;
let graphRequest = 0;

const lastValue = (points) => points.findLast((v) => v !== null) ?? null;

// Under each VM's bar: what the percentage is of.
function amount(vm) {
  if (!vm) return DASH;
  if (metric === "cpu") return known(vm.cores, (v) => `${v} cores`);
  const [used, total] = metric === "mem" ? [vm.ramUsed, vm.ramTotal] : [vm.diskUsed, vm.diskTotal];
  return total ? `${used.toFixed(1)} / ${total.toFixed(1)} GB` : DASH;
}

function drawGraph() {
  const live = range === "live";
  $("graph-title").textContent = `${METRICS[metric]} · ${live ? "live" : `last ${range} min`}`;
  $("graph-from").textContent = live ? "-1 min" : `-${range} min`;
  const series = graph?.series[metric] ?? {};
  const names = Object.keys(series).length ? Object.keys(series) : (state?.vms ?? []).map((vm) => vm.name);
  // A missing point leaves a gap in the line.
  const x = (t, points) => (t * 600) / (points.length - 1);
  const y = (v) => 190 - v * 1.5;
  const path = (points) => points.map((v, t) => (v === null ? "" : `${t && points[t - 1] !== null ? "L" : "M"}${x(t, points).toFixed(1)} ${y(v).toFixed(1)}`)).join(" ");
  render("graph-lines", [live, names.map((name) => series[name])], () => names.filter((name) => series[name]).flatMap((name) => {
    const line = svg("path", { class: "line", stroke: colorOf(name), d: path(series[name]) });
    line.style.filter = `drop-shadow(0 0 5px ${colorOf(name)})`;
    const last = series[name].findLastIndex((v) => v !== null);
    if (!live || last < 0) return [line];
    // Live view: a dot on the newest reading.
    return [line, svg("circle", { cx: Math.min(596, x(last, series[name])), cy: y(series[name][last]), r: 4, fill: colorOf(name) })];
  }));
  const rows = names.map((name) => ({ name, value: series[name] ? lastValue(series[name]) : null, detail: amount(state?.vms.find((vm) => vm.name === name)) }));
  $("graph-now").classList.toggle("big", live);
  render("graph-now", rows, () => rows.map(({ name, value, detail }) => {
    const bar = el("i");
    bar.style.width = `${value ?? 0}%`;
    return el("div", { color: colorOf(name) },
      el("div", { className: "between" }, el("span", { textContent: name }), el("strong", { textContent: known(value, (v) => `${Math.round(v)}%`) })),
      el("div", { className: "bar" }, bar),
      el("span", { className: "dim", textContent: detail }));
  }));
}

async function refreshGraph() {
  clearTimeout(graphTimer);
  const request = ++graphRequest;
  const wait = range === "live" ? LIVE_MS : REFRESH_MS;
  let answer = null;
  let note = `${range === "live" ? "new reading" : "refreshes"} every ${wait / 1000} s`;
  try {
    const reply = await fetch(`api/graph?range=${range}`, { signal: AbortSignal.timeout(15000) });
    if (!reply.ok) throw new Error(`the server answered ${reply.status}`);
    answer = await reply.json();
    if (answer.source !== "ok") note = "Prometheus can't be read";
  } catch (error) {
    console.error("Graph refresh failed:", error);
    note = "offline: showing the last readings";
  }
  if (request !== graphRequest) return; // another range was picked while waiting
  if (answer) graph = answer;
  $("graph").classList.toggle("stale", !answer);
  $("graph-note").textContent = note;
  drawGraph();
  graphTimer = setTimeout(refreshGraph, wait);
}

for (const button of document.querySelectorAll("[data-metric]")) {
  button.addEventListener("click", () => {
    metric = button.dataset.metric;
    pressed("metric", metric);
    drawGraph();
  });
}
for (const button of document.querySelectorAll("[data-range]")) {
  button.addEventListener("click", () => {
    range = button.dataset.range;
    pressed("range", range);
    graph = null; // never show one range's lines under another's title
    drawGraph();
    refreshGraph();
  });
}

function drawVms(vms) {
  const cards = vms.map((vm) => ({ ...vm, cpu: known(vm.cpu, (v) => `${Math.round(v)}%`) }));
  render("vms", cards, () => cards.map((vm) => {
    const [text, kind] = vm.up === true ? ["UP", "up"] : vm.up === false ? ["DOWN", "up down"] : ["UNKNOWN", "up unknown"];
    return el("div", { className: "hud", color: colorOf(vm.name) },
      el("div", { className: "between" }, el("span", { className: "vm-name", textContent: vm.name }), el("span", { className: kind, textContent: text })),
      el("span", { className: "mono", textContent: [vm.ip, vm.role].filter(Boolean).join(" · ") }),
      el("div", { className: "stats" }, pair("CPU", vm.cpu),
        pair("RAM", vm.ramTotal ? `${vm.ramUsed.toFixed(1)}/${vm.ramTotal.toFixed(1)} GB` : DASH),
        pair("Disk", known(vm.diskPct, (v) => `${v}%`))));
  }));
}

function drawHeat(usage) {
  // Each point is the average of the hour before its time stamp; shown in this browser's time zone.
  const key = (d) => `${d.toDateString()} ${d.getHours()}`;
  const values = new Map(usage.map(([time, value]) => [key(new Date((time - 3600) * 1000)), value]));
  const today = new Date();
  render("heat", [today.toDateString(), usage], () => Array.from({ length: 7 }, (_, i) => {
    const day = new Date(today.getFullYear(), today.getMonth(), today.getDate() - 6 + i);
    const name = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"][day.getDay()];
    const cells = Array.from({ length: 24 }, (_, h) => {
      const v = values.get(key(new Date(day.getFullYear(), day.getMonth(), day.getDate(), h)));
      if (v === undefined) return el("i", { className: "none", title: `${name} ${pad(h)}:00 · no data` });
      // Homelab CPU is usually low: the colour reaches full strength at 50%.
      const s = clamp(v * 2, 0, 1);
      const cell = el("i", { title: `${name} ${pad(h)}:00 · ${Math.round(v * 100)}% CPU` });
      cell.style.background = `rgba(${Math.round(34 + 221 * s)},${Math.round(227 - 166 * s)},${Math.round(255 - 13 * s)},${(0.15 + s * 0.85).toFixed(2)})`;
      if (s > 0.6) cell.style.boxShadow = "0 0 8px rgba(255,61,242,.7)";
      return cell;
    });
    return el("div", { className: "heat-row" }, el("span", { textContent: name }), ...cells);
  }));
}

function drawPods(vms, pods) {
  render("nodes", [vms.map((vm) => vm.name), pods.map((p) => [p.name, p.node])], () => vms.map((vm) => {
    const mine = pods.filter((p) => p.node === vm.name);
    return el("div", { className: "node", color: colorOf(vm.name) },
      el("span", { className: "node-name", textContent: vm.name }),
      el("div", { className: "node-pods" }, ...mine.map((p) => el("i", { className: isAppPod(p) ? "app" : "", title: p.name }))),
      el("span", { className: "mono", textContent: mine.length }));
  }));
  const age = (seconds) => known(seconds, (s) => (s >= 86400 ? `${Math.floor(s / 86400)}d` : s >= 3600 ? `${Math.floor(s / 3600)}h` : `${Math.floor(s / 60)}m`));
  const rows = pods.map((p) => [p.name, p.namespace, p.node, known(p.restarts), age(p.age)]);
  $("pod-total").textContent = pods.length ? `${pods.length} running · apps listed first` : "no pod data";
  render("pods", rows, () => rows.map((row) => el("tr", { color: row[2] ? colorOf(row[2]) : undefined }, ...row.map((value) => el("td", { textContent: value })))));
}

function drawApps(apps) {
  const link = (app, env, color) => {
    const { url, pods } = app[env];
    const label = el("strong", { textContent: url ? `Open ${env.toUpperCase()} ↗` : `${env.toUpperCase()}: no link` });
    const count = el("span", { textContent: `${pods} ${pods === 1 ? "pod" : "pods"} running` });
    if (!url) return el("span", { className: "app-link off", color }, label, count);
    return el("a", { className: "app-link", href: url, target: "_blank", rel: "noopener noreferrer", color }, label, count);
  };
  render("apps", apps, () => (apps.length ? apps.map((app) => el("div", { className: "app-card" },
    el("span", { className: "app-name", textContent: app.name }),
    el("div", { className: "app-links" }, link(app, "uat", CYAN), link(app, "prd", AMBER))))
    : [el("span", { className: "dim", textContent: "No applications found." })]));
}

function drawRuns(runs, source) {
  const colors = { ok: GREEN, failed: RED, waiting: AMBER, running: CYAN, other: "#5FB6CC" };
  const ago = (time) => {
    const m = Math.max(0, Math.floor((Date.now() - Date.parse(time)) / 60000));
    return m >= 1440 ? `${Math.floor(m / 1440)}d` : m >= 60 ? `${Math.floor(m / 60)}h` : `${m}m`;
  };
  const rows = runs.map((run) => ({ ...run, ago: ago(run.updated) }));
  const note = source === "loading" ? "Loading from GitHub…" : source === "error" ? "GitHub can't be read: list may be old." : "";
  render("runs", [rows, note], () => [
    ...rows.map((run) => {
      const name = run.url ? el("a", { href: run.url, target: "_blank", rel: "noopener noreferrer", textContent: run.name })
        : el("span", { textContent: run.name });
      name.className = "run-name";
      name.title = `${run.name}: ${run.result}`;
      return el("div", { className: "run", color: colors[run.result] }, el("i"), name, el("span", { className: "mono", textContent: run.ago }));
    }),
    ...(note ? [el("span", { className: "dim", textContent: note })] : []),
  ]);
}

function drawAlerts(alerts) {
  const texts = alerts.map((a) => ({ warn: a.warn, text: a.at ? `${a.text} at ${timeText(new Date(a.at * 1000))}` : a.text }));
  render("alerts", texts, () => texts.map((a) => el("span", { className: a.warn ? "warn" : "", textContent: a.text })));
}

// ----- Network diagram (coordinates are pixels in #scene) -----
function drawLegend(vms) {
  const entries = [["Cloud (GitHub)", VIOLET], ...vms.map((vm) => [`${vm.name}: ${vm.name === "master01" ? "control plane" : "worker"}`, colorOf(vm.name)]),
    ["Network link", GREEN], ["Small square: service or app pod (+N: more not drawn)", "#CFEFFF"]];
  render("legend", entries, () => entries.map(([label, color]) => el("div", { className: "legend", color }, el("i"), label)));
}

function box({ x, y, w, d, color, label = "", sub = "", tip, fill = 15, size = "" }) {
  const node = el("div", { className: `box ${size}`, title: tip, color }, el("b", { textContent: label }), el("span", { textContent: sub }));
  Object.assign(node.style, { left: `${x}px`, top: `${y}px`, width: `${w}px`, height: `${d}px` });
  node.style.setProperty("--fill", `${fill}%`);
  return node;
}
const centre = ({ x, y, w, d }) => [x + w / 2, y + d / 2];
// Where the straight line from a box's centre towards a point leaves the box.
function boxEdge(rect, [tx, ty]) {
  const [cx, cy] = centre(rect);
  const reach = Math.min(rect.w / 2 / Math.abs(tx - cx), rect.d / 2 / Math.abs(ty - cy));
  return [cx + (tx - cx) * reach, cy + (ty - cy) * reach];
}
// A link runs from the edge of one box to the edge of the other, so it never crosses their labels.
function link(from, to, color, seconds) {
  const [x1, y1] = boxEdge(from, centre(to));
  const [x2, y2] = boxEdge(to, centre(from));
  const node = el("div", { className: "link", color }, el("i"));
  const angle = (Math.atan2(y2 - y1, x2 - x1) * 180) / Math.PI;
  Object.assign(node.style, { left: `${x1}px`, top: `${y1}px`, width: `${Math.hypot(x2 - x1, y2 - y1)}px`, transform: `rotate(${angle}deg)` });
  node.firstChild.style.animationDuration = `${seconds}s`;
  return node;
}
// What the diagram takes from the live data: each VM's subtitle and its app pods.
function sceneData() {
  const vms = state?.vms ?? [];
  const pods = state?.pods ?? [];
  return vms.map((vm) => {
    const sub = [vm.ip, vm.up === false ? "DOWN" : known(vm.ramTotal, (v) => `${v} GB`)].filter(Boolean).join(" · ");
    return { name: vm.name, sub, role: vm.role, apps: pods.filter((p) => p.node === vm.name && isAppPod(p)).map((p) => p.name) };
  });
}

const SQUARES = 7; // most squares drawn in one VM box
const WORKERS_PER_COLUMN = 3;
let scene = "";
let sceneSize = [1000, 700];
function buildScene() {
  const data = sceneData();
  const key = JSON.stringify(data);
  if (key === scene) return;
  scene = key;
  const control = data.find((vm) => vm.name === "master01");
  const workers = data.filter((vm) => vm !== control);
  // Workers go down a column, three to a column; the scene grows to the right (and down) as workers are added.
  const columns = Math.max(1, Math.ceil(workers.length / WORKERS_PER_COLUMN));
  const rows = Math.max(1, Math.min(workers.length, WORKERS_PER_COLUMN));
  const spacing = rows <= 2 ? 300 : 210;
  const span = (rows - 1) * spacing + 180; // height of the workers' area
  const width = 460 + columns * 340 + 200;
  const height = Math.max(700, 200 + span + 20);
  sceneSize = [width, height];
  const cloud = { x: width / 2 - 280, y: 10, w: 560, d: 130 };
  const middle = 200 + span / 2 - 60;
  const sw = { x: 460 + columns * 340, y: middle + 5, w: 190, d: 120 };
  const ops = { x: 10, y: middle - 110, w: 310, d: 220 };
  const place = workers.map((vm, i) => ({ vm, rect: { x: 420 + Math.floor(i / WORKERS_PER_COLUMN) * 340, y: 200 + (i % WORKERS_PER_COLUMN) * spacing, w: 310, d: 180 }, color: colorOf(vm.name) }));
  const vmBox = (vm, rect, tip, color) => box({ ...rect, color, label: vm.name, sub: vm.sub, tip, size: "vm" });
  // Small squares along the top of a VM box: what runs on it. Those that don't fit are counted ("+5").
  const cubes = (rect, tips, color) => {
    const row = tips.slice(0, SQUARES).map((tip, i) => box({ x: rect.x + 16 + i * 35, y: rect.y + 20 + (i % 2) * 8, w: 30, d: 30, color, tip, fill: 35 }));
    const rest = tips.slice(SQUARES);
    if (!rest.length) return row;
    const more = el("div", { className: "more", textContent: `+${rest.length}`, title: rest.join("\n"), color });
    Object.assign(more.style, { left: `${rect.x + 16 + SQUARES * 35}px`, top: `${rect.y + 28}px` });
    return [...row, more];
  };
  const apps = (vm) => vm.apps.map((pod) => `${vm.name} · ${pod}`);
  const seconds = [1.9, 2.1, 1.7, 2.3, 2.0, 1.8];
  // Later boxes are drawn over earlier ones.
  $("scene").replaceChildren(
    box({ ...cloud, color: VIOLET, label: "GITHUB CLOUD", sub: "Actions · GHCR · repos", size: "big", fill: 10, tip: "GitHub" }),
    ...(control ? [link(sw, ops, GREEN, 2.4)] : []),
    ...place.map(({ rect }, i) => link(sw, rect, GREEN, seconds[i % seconds.length])),
    ...(control ? place.map(({ rect }, i) => link(ops, rect, MAGENTA, seconds[(i + 2) % seconds.length])) : []),
    ...(control ? [link(ops, cloud, VIOLET, 2)] : []),
    ...(place.length ? [link(place[0].rect, cloud, VIOLET, 2.2)] : []),
    ...(control ? [vmBox(control, ops, "master01: k3s control plane, runner, OpenBao, Ansible", MAGENTA)] : []),
    ...place.map(({ vm, rect, color }) => vmBox(vm, rect, `${vm.name}: ${vm.role}`, color)),
    box({ ...sw, color: GREEN, label: "vSwitch", sub: "192.168.0.0/24", size: "mini", tip: "Virtual switch to your home network" }),
    ...(control ? cubes(ops, ["master01 · k3s server", "master01 · OpenBao", "master01 · runner"], MAGENTA) : []),
    ...place.flatMap(({ vm, rect, color }) => cubes(rect, apps(vm), color)),
  );
  const [w, h] = sceneSize;
  Object.assign($("scene").style, { width: `${w}px`, height: `${h}px`, margin: `${-h / 2}px 0 0 ${-w / 2}px` });
  fitScene();
}
// The diagram is scaled to fill the space it has.
function fitScene() {
  const { width, height } = $("stage").getBoundingClientRect();
  if (width && height) $("scene").style.transform = `scale(${Math.min(width / sceneSize[0], height / sceneSize[1]).toFixed(3)})`;
}
new ResizeObserver(fitScene).observe($("stage"));

// ----- Topology: what runs where, and what appeared or disappeared since the page was opened -----
const GHOST_MS = 4000; // how long something destroyed stays on screen, in red
const NODE_ORDER = ["master01"];
const cluster = { nodes: new Map(), apps: new Map(), pods: new Map(), seen: false };
const changes = [];
const items = new Map(); // drawn elements, kept by key so that what moves glides and only what is new pops in
let showSystem = false;
let selected = null;

const short = (text, length) => (text.length > length ? `${text.slice(0, length - 1)}…` : text);
function note(text, color) {
  changes.unshift({ text, color, at: timeText(new Date(), true) });
  changes.length = Math.min(changes.length, 10);
}

// Brings one kind of thing up to date, noting what appeared, changed or was destroyed.
function merge(known, current, describe) {
  for (const [key, now] of current) {
    const old = known.get(key);
    if (cluster.seen && (!old || old.gone)) note(`+ ${describe(now)} appeared`, now.ready ? GREEN : AMBER);
    else if (old && old.ready !== now.ready) note(`${now.ready ? "●" : "▲"} ${describe(now)} ${now.ready ? "ready" : "not ready"}`, now.ready ? GREEN : AMBER);
    known.set(key, now);
  }
  for (const [key, old] of known) {
    if (current.has(key) || old.gone) continue;
    const ghost = { ...old, gone: true };
    known.set(key, ghost);
    note(`× ${describe(ghost)} destroyed`, RED);
    setTimeout(() => {
      if (known.get(key) !== ghost) return; // it came back
      known.delete(key);
      drawTopology();
    }, GHOST_MS);
  }
}

function updateTopology({ topology, apps }) {
  // No cluster data: keep the last picture rather than showing everything as destroyed.
  $("view-topo").classList.toggle("stale", !topology);
  if (!topology) {
    $("topo-note").textContent = cluster.seen ? "No cluster data: showing the last readings." : "No cluster data.";
    return;
  }
  $("topo-note").textContent = "Solid = ready · dashed = not ready · red = destroyed (fades after a few seconds)";
  const found = new Map(apps.flatMap((app) => ["uat", "prd"].filter((env) => app[env].url || app[env].pods)
    .map((env) => [`${app.name}-${env}`, { name: app.name, env, url: app[env].url }])));
  for (const { namespace } of topology.pods) {
    const match = namespace.match(/^(.+)-(uat|prd)$/);
    if (match && !found.has(namespace)) found.set(namespace, { name: match[1], env: match[2], url: null });
  }
  for (const [key, app] of found) app.ready = topology.pods.some((p) => p.namespace === key && p.ready);
  merge(cluster.nodes, new Map(topology.nodes.map((n) => [n.name, n])), (n) => `node ${n.name}`);
  merge(cluster.apps, found, (a) => `${a.name} (${a.env})`);
  merge(cluster.pods, new Map(topology.pods.map((p) => [`${p.namespace}/${p.name}`, p])), (p) => p.name);
  cluster.seen = true;
  drawTopology();
}

function keep(key, layer, create) {
  let item = items.get(key);
  if (!item) {
    item = create();
    items.set(key, item);
    $(layer).append(item);
  }
  item.dataset.seen = "1";
  return item;
}
function hexagon(key, [x, y], { radius, color, label, sub = "", state = "", info }) {
  const node = keep(key, "topo-items", () => {
    const outer = svg("g", { tabindex: 0, role: "button" });
    const inner = svg("g", { class: "pop" });
    inner.append(svg("title", {}), svg("polygon", {}), svg("circle", { r: 3 }), svg("text", { class: "name" }), svg("text", { class: "sub" }));
    outer.append(inner);
    const choose = () => { selected = key; drawTopology(); };
    outer.addEventListener("click", choose);
    outer.addEventListener("keydown", (e) => {
      if (e.key !== "Enter" && e.key !== " ") return;
      e.preventDefault();
      choose();
    });
    return outer;
  });
  node.style.transform = `translate(${x}px, ${y}px)`;
  node.style.color = state === "gone" ? RED : state === "notready" ? AMBER : color;
  node.setAttribute("class", `hex ${state}${selected === key ? " selected" : ""}`);
  const [title, shape, , name, small] = node.firstChild.children;
  title.textContent = info[0];
  const corners = [0, 1, 2, 3, 4, 5].map((i) => (i * Math.PI) / 3);
  shape.setAttribute("points", corners.map((a) => `${(radius * Math.sin(a)).toFixed(1)},${(-radius * Math.cos(a)).toFixed(1)}`).join(" "));
  name.textContent = label;
  name.setAttribute("y", radius + 20);
  small.textContent = sub;
  small.setAttribute("y", radius + 39);
  node.info = info;
}
function curve(key, [x1, y1], [x2, y2], color, state = "") {
  const path = keep(key, "topo-edges", () => svg("path", {}));
  const middle = (y1 + y2) / 2;
  const d = `M${x1} ${y1}C${x1} ${middle} ${x2} ${middle} ${x2} ${y2}`;
  path.setAttribute("d", d);
  path.style.d = `path("${d}")`; // lets browsers that can, animate the change
  path.style.stroke = state === "gone" ? RED : color;
  path.setAttribute("class", `edge ${state}`);
}
const podState = (pod) => (pod.gone ? "gone" : pod.ready ? "" : "notready");

function drawTopology() {
  for (const item of items.values()) item.dataset.seen = "";
  const pods = [...cluster.pods].filter(([, p]) => showSystem || isAppPod(p));
  const order = (name) => (NODE_ORDER.includes(name) ? NODE_ORDER.indexOf(name) : NODE_ORDER.length);
  // master01 usually runs only system pods: its box is drawn only when there is something to put in it.
  const names = [...cluster.nodes.keys()].filter((name) => name !== "master01" || pods.some(([, p]) => p.node === name))
    .sort((a, b) => order(a) - order(b) || a.localeCompare(b));
  if (pods.some(([, p]) => !p.node)) names.push(""); // pods still waiting for a node
  const width = 1200 / Math.max(1, names.length);
  const perRow = Math.max(1, Math.floor((width - 16) / 120));
  const rows = Math.max(1, ...names.map((name) => Math.ceil(pods.filter(([, p]) => p.node === name).length / perRow)));
  const boxHeight = Math.max(260, 70 + rows * 108);
  $("topo-svg").setAttribute("viewBox", `0 0 1200 ${415 + boxHeight}`);

  const places = new Map();
  names.forEach((name, i) => {
    const left = i * width + 8, inner = width - 16;
    const info = cluster.nodes.get(name);
    const mine = pods.filter(([, p]) => p.node === name);
    const down = Boolean(info) && (info.gone || info.ready === false);
    const box = keep(`node ${name}`, "topo-nodes", () => {
      const group = svg("g", {});
      group.append(svg("rect", { y: 405, rx: 14 }), svg("text", { class: "node-title" }), svg("text", { class: "sub", "text-anchor": "end" }));
      return group;
    });
    box.setAttribute("class", `nodebox${down ? " down" : ""}`);
    box.style.color = down ? RED : name ? colorOf(name) : AMBER;
    const [rect, title, status] = box.children;
    for (const [key, value] of Object.entries({ x: left, width: inner, height: boxHeight })) rect.setAttribute(key, value);
    title.textContent = name || "no node yet";
    title.setAttribute("x", left + 16);
    title.setAttribute("y", 387 + boxHeight);
    const ready = mine.filter(([, p]) => p.ready && !p.gone).length;
    status.textContent = !info ? "" : info.gone ? "REMOVED" : info.ready === false ? "NOT READY"
      : `${info.ready ? "UP" : "UNKNOWN"} · ${ready} ready`;
    status.setAttribute("x", left + inner - 16);
    status.setAttribute("y", 387 + boxHeight);
    mine.forEach(([key], n) => {
      const row = Math.floor(n / perRow);
      const inRow = Math.min(perRow, mine.length - row * perRow);
      places.set(key, [left + inner / 2 + ((n % perRow) - (inRow - 1) / 2) * 120, 455 + row * 108]);
    });
  });

  // Each app sits above its pods, without overlapping its neighbours.
  const apps = [...cluster.apps].map(([key, app]) => {
    // Pods still waiting for a node don't pull their app to the side.
    const xs = pods.filter(([id, p]) => p.namespace === key && p.node && places.has(id)).map(([id]) => places.get(id)[0]);
    const workers = names.filter((name) => name && name !== "master01");
    const usual = names.indexOf(app.env === "prd" ? workers.at(-1) : workers[0]);
    return { key, app, x: xs.length ? sum(xs, (x) => x) / xs.length : usual < 0 ? 600 : (usual + 0.5) * width };
  }).sort((a, b) => a.x - b.x || a.key.localeCompare(b.key));
  const gap = Math.min(180, 1080 / Math.max(1, apps.length - 1));
  apps.forEach((a, i) => { a.x = Math.max(a.x, i ? apps[i - 1].x + gap : 60); });
  for (let i = apps.length - 1; i >= 0; i -= 1) apps[i].x = Math.min(apps[i].x, i === apps.length - 1 ? 1140 : apps[i + 1].x - gap);

  if (cluster.seen) {
    hexagon("home", [600, 36], { radius: 28, color: VIOLET, label: "Home network", info: ["Home network", "Where requests come from"] });
    hexagon("traefik", [600, 152], { radius: 28, color: GREEN, label: "Traefik", sub: "ingress", info: ["Traefik", "Sends each web address to its app"] });
    curve("from home", [600, 92], [600, 120], GREEN);
  }
  for (const { key, app, x } of apps) {
    const mine = [...cluster.pods.values()].filter((p) => p.namespace === key && !p.gone);
    const ready = mine.filter((p) => p.ready).length;
    const color = app.env === "prd" ? AMBER : CYAN;
    const state = app.gone ? "gone" : ready ? "" : "empty";
    hexagon(`app ${key}`, [x, 296], { radius: 30, color: state === "empty" ? RED : color, label: short(app.name, 16),
      sub: `${app.env.toUpperCase()} · ${ready} ready`, state,
      info: [`${app.name} (${app.env.toUpperCase()})`, `Namespace ${key}`, app.gone ? "Destroyed" : `${ready} of ${mine.length} pods ready`, app.url ?? "No web address"] });
    // Only an app with a web address is reached through Traefik.
    if (app.url) curve(`to app ${key}`, [600, 224], [x, 264], color, state);
    for (const [id, pod] of pods) {
      if (pod.namespace !== key || !places.has(id)) continue;
      const [px, py] = places.get(id);
      curve(`to pod ${id}`, [x, 362], [px, py - 26], color, podState(pod));
    }
  }
  for (const [key, pod] of pods) {
    if (!places.has(key)) continue;
    const status = pod.gone ? "destroyed" : pod.ready ? "" : "not ready";
    hexagon(`pod ${key}`, places.get(key), { radius: 24, color: pod.node ? colorOf(pod.node) : GREEN,
      label: isAppPod(pod) ? pod.name.split("-").pop() : short(pod.name, 12), sub: status, state: podState(pod),
      info: [pod.name, `Namespace ${pod.namespace}`, `Node ${pod.node || "none yet"}`, `Status ${status || "ready"}`] });
  }
  for (const [key, item] of items) {
    if (item.dataset.seen) continue;
    item.remove();
    items.delete(key);
  }

  const info = items.get(selected)?.info;
  render("topo-detail", info ?? null, () => (info
    ? [el("strong", { textContent: info[0] }), ...info.slice(1).map((text) => el("span", { className: "mono", textContent: text }))]
    : [el("span", { className: "dim", textContent: "Click a hexagon for details." })]));
  render("topo-log", changes, () => (changes.length
    ? changes.map((c) => el("div", { className: "run", color: c.color }, el("i"),
      el("span", { className: "run-name", textContent: c.text, title: c.text }), el("span", { className: "mono", textContent: c.at })))
    : [el("span", { className: "dim", textContent: "Nothing has changed yet." })]));
}
$("topo-system").addEventListener("click", () => {
  showSystem = !showSystem;
  $("topo-system").setAttribute("aria-pressed", String(showSystem));
  drawTopology();
});

// ----- Live data -----
function setStatus(text, ok, footer) {
  $("status").textContent = text;
  $("status").classList.toggle("ok", ok);
  $("footer").textContent = footer;
}
function draw() {
  const { vms, usage, pods, apps, alerts, runs, sources } = state;
  $("brand-sub").textContent = `${vms.length} VMs · k3s`;
  drawTotals(vms);
  drawLegend(vms);
  drawGraph();
  drawVms(vms);
  drawHeat(usage);
  drawPods(vms, pods);
  drawApps(apps);
  drawRuns(runs, sources.github);
  drawAlerts(alerts);
  buildScene();
  updateTopology(state);
}
async function refresh() {
  try {
    const reply = await fetch("api/state", { signal: AbortSignal.timeout(15000) });
    if (!reply.ok) throw new Error(`the server answered ${reply.status}`);
    state = await reply.json();
    draw();
    const live = state.sources.prometheus === "ok";
    setStatus(live ? "LIVE" : "NO DATA", live,
      `${live ? "Live" : "No live data"} from Prometheus on master01 and GitHub's public pipeline runs. Updated ${timeText(new Date(state.generated * 1000), true)}.`);
    for (const view of ["view-dash", "view-net"]) $(view).classList.remove("stale");
  } catch (error) {
    // Keep what was last shown, but dimmed and labelled: it is no longer current.
    console.error("Refresh failed:", error);
    setStatus("OFFLINE", false, state
      ? `The dashboard server can't be reached. Showing data from ${timeText(new Date(state.generated * 1000), true)}.`
      : "The dashboard server can't be reached.");
    for (const view of ["view-dash", "view-net", "view-topo"]) $(view).classList.add("stale");
  }
  setTimeout(refresh, REFRESH_MS);
}

buildScene();
drawLegend([]);
drawClock();
setInterval(drawClock, 1000);
refresh();
refreshGraph();
