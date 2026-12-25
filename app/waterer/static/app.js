// Plant Waterer dashboard (ESP32 or GIGA)
"use strict";

const $ = (id) => document.getElementById(id);
const css = (name) => getComputedStyle(document.documentElement).getPropertyValue(name).trim();
let LIVE = null;           // last /api/live answer
let histHours = 168, corrDays = 30;
const seenAlerts = new Set();

async function api(path, body) {
  const opt = body === undefined ? {} : { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) };
  const r = await fetch(path, opt);
  const j = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(j.error || j.detail || r.statusText);
  return j;
}

function msg(el, text, err) { el.textContent = text || ""; el.classList.toggle("err", !!err); }
const fmt = (v, d = 0) => (v === null || v === undefined || Number.isNaN(v)) ? "–" : Number(v).toFixed(d);
const fmtTime = (ts) => new Date(ts * 1000).toLocaleString([], { weekday: "short", hour: "2-digit", minute: "2-digit" });
const fmtDate = (ts) => new Date(ts * 1000).toLocaleString([], { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" });
const toDate = (ts) => new Date(ts * 1000);
function dur(h) {
  if (h === null || h === undefined) return "–";
  if (h < 1 / 60) return "now";
  if (h < 1) return `${Math.round(h * 60)} min`;
  if (h < 48) return `${h.toFixed(1)} h`;
  return `${(h / 24).toFixed(1)} days`;
}
function soilPct(soil, c) { return soil == null ? null : Math.max(0, Math.min(100, (c.air - soil) / (c.air - c.water) * 100)); }

// ------------------------------------------------------------------ Plotly helpers
function baseLayout(extra) {
  const ink = css("--ink"), grid = css("--grid");
  return Object.assign({
    paper_bgcolor: "rgba(0,0,0,0)", plot_bgcolor: "rgba(0,0,0,0)",
    font: { family: "system-ui, -apple-system, Segoe UI, sans-serif", size: 12, color: ink },
    margin: { l: 52, r: 52, t: 36, b: 40 },
    xaxis: { gridcolor: grid, zerolinecolor: grid }, yaxis: { gridcolor: grid, zerolinecolor: grid },
    legend: { orientation: "h", y: -0.18 },
  }, extra || {});
}
const CFG = { displaylogo: false, responsive: true, modeBarButtonsToRemove: ["lasso2d", "select2d"] };
// Plotly 3 ignores plain-string axis titles; turn them into { text }.
function fixTitles(layout) {
  for (const [k, v] of Object.entries(layout)) {
    if (/^[xy]axis\d*$/.test(k) && v && typeof v.title === "string") v.title = { text: v.title, font: { size: 12 } };
  }
  return layout;
}
function plot(id, data, layout) { Plotly.react(id, data, fixTitles(baseLayout(layout)), CFG); }
function empty(id, text) {
  plot(id, [], { title: { text: "", font: { size: 13 } }, xaxis: { visible: false }, yaxis: { visible: false },
    annotations: [{ text, showarrow: false, font: { color: css("--soft"), size: 13 } }] });
}

// ------------------------------------------------------------------ plant buddy
const hex = (h) => { h = h.trim().replace("#", ""); return [0, 2, 4].map((i) => parseInt(h.slice(i, i + 2), 16)); };
const mix = (a, b, t) => { const A = hex(a), B = hex(b); return "#" + A.map((v, i) => Math.round(v + (B[i] - v) * t).toString(16).padStart(2, "0")).join(""); };
const clamp01 = (v) => Math.max(0, Math.min(1, v));
const MOUTH = { happy: "M91 198Q100 206 109 198", meh: "M92 200L108 200", sad: "M91 203Q100 195 109 203", open: "M95 199Q100 207 105 199Q100 202 95 199" };
function updatePlant(s, c, ctrl, alerts) {
  const svg = $("plant"), pct = soilPct(s.soil, c), dryP = soilPct(ctrl.dry, c), wetP = soilPct(c.wet_target, c);
  // 1 = freshly watered, 0 = well past the dry threshold
  const h = clamp01((pct - (dryP - 12)) / Math.max(1, wetP - (dryP - 12)));
  svg.style.setProperty("--d", `${Math.round((1 - h) * 42)}deg`);
  svg.style.setProperty("--leafc", mix(css("--leaf"), css("--leaf-dry"), 1 - h));
  $("plantSoil").style.fill = mix(css("--soil-wet"), css("--soil-dry"), 1 - h);
  svg.classList.toggle("pumping", !!s.pumping);
  svg.classList.toggle("reverse", !!s.pumping && s.pump_dir < 0);
  const noWet = alerts.some((a) => a.kind === "no_wetting" && !a.acked);
  let mood, face, sad = false, warn = false;
  if (s.pumping && s.pump_dir > 0) { mood = "Drinking…"; face = "open"; }
  else if (s.pumping) { mood = "Pulling water back"; face = "meh"; }
  else if (s.state === "lockout") { mood = "Help! Still dry after watering"; face = "sad"; sad = true; }
  else if (noWet) { mood = "The water isn't reaching me"; face = "sad"; sad = true; }
  else if (s.state === "soak") { mood = "Soaking it in"; face = "happy"; }
  else if (s.state === "dry_wait" || pct < dryP) { mood = "Thirsty, watering soon"; face = "meh"; warn = true; }
  else if (h < 0.45) { mood = "Getting a little dry"; face = "meh"; warn = true; }
  else { mood = "Happy and hydrated"; face = "happy"; }
  $("plantMood").textContent = mood;
  $("plantMood").classList.toggle("sad", sad);
  $("plantMood").classList.toggle("warn", warn);
  $("plantMouth").setAttribute("d", MOUTH[face]);
  $("meterFill").style.width = clamp01(pct / 100) * 100 + "%";
  $("meterDry").style.left = clamp01(dryP / 100) * 100 + "%";
  $("meterWet").style.left = clamp01(wetP / 100) * 100 + "%";
}

// ------------------------------------------------------------------ live
async function refreshLive() {
  let j;
  try { j = await api("/api/live"); } catch (e) { $("conn").textContent = "app not responding"; $("conn").className = "pill bad"; return; }
  LIVE = j;
  renderSetup(j);
  renderBaselines(j.calib, j.controller);
  $("simBadge").hidden = !j.sim;
  const conn = $("conn");
  conn.textContent = j.connected ? (j.sim ? "Simulator running" : `${j.board === "esp32" ? "ESP32" : "GIGA"} connected`) : (j.error || "not connected");
  conn.className = "pill " + (j.connected ? "ok" : "bad");
  conn.title = j.error || "";

  const s = j.status, c = j.calib, ctrl = j.controller;
  if (s) {
    $("tSoil").textContent = fmt(soilPct(s.soil, c)) + " %";
    $("tSoilSub").textContent = `reading ${fmt(s.soil)} · dry at ${ctrl.dry}`;
    updatePlant(s, c, ctrl, j.alerts || []);
    const q = s.rssi == null ? null : s.rssi > -60 ? "strong" : s.rssi > -70 ? "good" : s.rssi > -80 ? "weak" : "poor";
    $("tSig").textContent = q ? q[0].toUpperCase() + q.slice(1) : "–";
    $("tSigSub").textContent = s.rssi == null ? "" : `${s.rssi} dBm`;
    $("tTemp").textContent = fmt(s.temp, 1) + " °C";
    $("tHum").textContent = fmt(s.hum, 0) + " %";
    const names = { wet: "Moist", dry_wait: "Dry, waiting", watering: "Watering", soak: "Soaking in", lockout: "Stopped" };
    $("tState").textContent = s.pumping ? (s.pump_dir < 0 ? "Pumping back" : "Pumping") : (names[s.state] || s.state);
    $("tStateSub").textContent = s.state === "lockout" ? "still dry after max tries" :
      s.state === "dry_wait" ? `dry for ${dur(s.dry_for_ms / 3600000)} of ${dur(ctrl.hold_min / 60)}` :
      ctrl.auto ? "automatic watering on" : "automatic watering OFF";
  }
  const r = j.rec || {};
  $("tNext").textContent = !ctrl.auto ? "off" : r.next_water_h == null ? "–" : "in " + dur(r.next_water_h);
  $("tNextSub").textContent = r.rate_now != null ? `drying ${fmt(r.rate_now, 1)} /h now` : "needs the model";
  if (j.last_watering) {
    const w = j.last_watering;
    $("tLast").textContent = fmtTime(w.ts_end);
    $("tLastSub").textContent = w.src === "U" ? "watered by hand" :
      `${fmt(w.dur_s)} s ${w.dir < 0 ? "reverse" : ""} · ${SRC[w.src] || w.src}`;
  }
  const hold = $("hold");
  if (!holding) hold.classList.toggle("on", !!(s && s.pumping && s.pump_src === "H"));

  renderAlerts(j.alerts || []);
  fillCtrlOnce(ctrl);
  liveChart(j);
}

function liveChart(j) {
  const rec = j.recent || [];
  if (!rec.length) return empty("liveChart", "Waiting for readings…");
  const x = rec.map((r) => toDate(r.ts));
  plot("liveChart", [
    { x, y: rec.map((r) => r.soil), name: "soil reading", line: { color: css("--s1"), width: 2 } },
    { x, y: rec.map((r) => r.temp), name: "temp °C", yaxis: "y2", line: { color: css("--s2"), width: 1.5 } },
    { x, y: rec.map((r) => r.hum), name: "humidity %", yaxis: "y2", line: { color: css("--s3"), width: 1.5 } },
  ], { margin: { l: 52, r: 52, t: 10, b: 30 }, showlegend: true, legend: { orientation: "h", y: 1.15 },
    yaxis: { title: "soil", autorange: "reversed", gridcolor: css("--grid") },
    yaxis2: { overlaying: "y", side: "right", title: "°C / %", showgrid: false } });
}

function renderAlerts(alerts) {
  const box = $("alerts");
  box.hidden = !alerts.length;
  box.innerHTML = "";
  for (const a of alerts) {
    const div = document.createElement("div");
    div.className = "alert";
    div.innerHTML = `<div><b></b><p></p><span class="when"></span></div><button class="ghost">Dismiss</button>`;
    div.querySelector("b").textContent = a.title;
    div.querySelector("p").textContent = a.message;
    div.querySelector(".when").textContent = fmtDate(a.ts);
    div.querySelector("button").onclick = async () => { await api("/api/alerts/ack", { id: a.id }); refreshLive(); };
    box.appendChild(div);
    if (!seenAlerts.has(a.id)) {
      seenAlerts.add(a.id);
      if (window.Notification && Notification.permission === "granted" && seenAlerts.size > 0 && booted) {
        new Notification(a.title, { body: a.message });
      }
    }
  }
}
let booted = false;

// ------------------------------------------------------------------ pump controls
let holding = false, holdTimer = null;
const dirValue = () => Number(document.querySelector("input[name=dir]:checked").value);

async function holdTick() {
  try { await api("/api/pump/hold", { dir: dirValue() }); msg($("pumpMsg"), dirValue() < 0 ? "Pumping in reverse…" : "Pumping…"); }
  catch (e) { msg($("pumpMsg"), e.message, true); stopHold(); }
}
function startHold() {
  if (holding) return;
  holding = true;
  $("hold").classList.add("on");
  $("holdText").textContent = "Pumping… let go to stop";
  holdTick();
  holdTimer = setInterval(holdTick, 250);
}
async function stopHold() {
  if (!holding) return;
  holding = false;
  clearInterval(holdTimer);
  $("hold").classList.remove("on");
  $("holdText").textContent = "Hold to pump";
  try { await api("/api/pump/stop", {}); msg($("pumpMsg"), "Stopped."); } catch (e) { msg($("pumpMsg"), e.message, true); }
}
function setupPump() {
  const b = $("hold");
  b.addEventListener("pointerdown", (e) => { e.preventDefault(); b.setPointerCapture(e.pointerId); startHold(); });
  for (const ev of ["pointerup", "pointercancel", "lostpointercapture"]) b.addEventListener(ev, stopHold);
  b.addEventListener("keydown", (e) => { if ((e.key === " " || e.key === "Enter") && !e.repeat) { e.preventDefault(); startHold(); } });
  b.addEventListener("keyup", (e) => { if (e.key === " " || e.key === "Enter") stopHold(); });
  b.addEventListener("blur", stopHold);
  window.addEventListener("blur", stopHold);
  document.addEventListener("visibilitychange", () => { if (document.hidden) stopHold(); });

  $("run").onclick = async () => {
    try { await api("/api/pump/run", { seconds: Number($("runSecs").value), dir: dirValue() }); msg($("pumpMsg"), `Running ${$("runSecs").value} s ${dirValue() < 0 ? "in reverse" : ""}…`); }
    catch (e) { msg($("pumpMsg"), e.message, true); }
  };
  $("stop").onclick = async () => { try { await api("/api/pump/stop", {}); msg($("pumpMsg"), "Stopped."); } catch (e) { msg($("pumpMsg"), e.message, true); } };
  $("reset").onclick = async () => { try { await api("/api/reset", {}); msg($("pumpMsg"), "Cleared. Automatic watering will try again."); } catch (e) { msg($("pumpMsg"), e.message, true); } };
}

// ------------------------------------------------------------------ watering settings
let ctrlFilled = false;
function fillCtrl(c) {
  $("cDry").value = c.dry; $("cHold").value = c.hold_min; $("cPump").value = c.pump_s; $("cSoak").value = c.soak_min;
  $("cTemp").value = c.max_temp; $("cTries").value = c.max_tries; $("cSpeed").value = c.speed; $("cAuto").checked = c.auto;
}
function fillCtrlOnce(c) { if (!ctrlFilled) { fillCtrl(c); ctrlFilled = true; } }
async function saveCtrl() {
  const controller = { dry: +$("cDry").value, hold_min: +$("cHold").value, pump_s: +$("cPump").value, soak_min: +$("cSoak").value,
    max_temp: +$("cTemp").value, max_tries: +$("cTries").value, speed: +$("cSpeed").value, auto: $("cAuto").checked };
  try { const j = await api("/api/settings", { controller }); fillCtrl(j.settings.controller); msg($("ctrlMsg"), "Saved; sent to the plant waterer."); }
  catch (e) { msg($("ctrlMsg"), e.message, true); }
}

// ------------------------------------------------------------------ feedback
async function applyFeedback() {
  try {
    const j = await api("/api/adjust", { kind: $("fKind").value, pct: +$("fPct").value, note: $("fNote").value });
    const a = j.before, b = j.after;
    const parts = [];
    if (a.pump_s !== b.pump_s) parts.push(`pump ${a.pump_s} → ${b.pump_s} s`);
    if (a.hold_min !== b.hold_min) parts.push(`dry period ${a.hold_min} → ${b.hold_min} min`);
    if (a.dry !== b.dry) parts.push(`dry at ${a.dry} → ${b.dry}`);
    msg($("fMsg"), "Done: " + (parts.join(", ") || "no change needed"));
    $("fNote").value = "";
    fillCtrl(b);
    refreshAdjustments();
  } catch (e) { msg($("fMsg"), e.message, true); }
}

function describeChange(a) {
  const x = a.before, y = a.after, parts = [];
  if (x.pump_s !== y.pump_s) parts.push(`pump ${fmt(x.pump_s, 1)}→${fmt(y.pump_s, 1)} s`);
  if (x.hold_min !== y.hold_min) parts.push(`dry period ${fmt(x.hold_min)}→${fmt(y.hold_min)} min`);
  if (x.dry !== y.dry) parts.push(`dry at ${x.dry}→${y.dry}`);
  return parts.join(", ") || "no change";
}

async function refreshAdjustments() {
  const j = await api("/api/adjustments");
  $("evalDays").textContent = j.eval_days;
  const p = j.preference;
  const pt = (k) => `${k} ${p[k].pct >= 0 ? "+" : ""}${p[k].pct.toFixed(1)} % (${p[k].wins} worked, ${p[k].losses} didn't, ${p[k].pending} pending)`;
  $("prefText").textContent = "Learned from your feedback: " + pt("amount") + " · " + pt("frequency");
  const tb = document.querySelector("#adjTable tbody");
  tb.innerHTML = "";
  if (!j.adjustments.length) {
    tb.innerHTML = `<tr><td colspan="6" class="hint">No changes yet. Use "How's the plant doing?" above.</td></tr>`;
    return;
  }
  for (const a of j.adjustments) {
    const tr = document.createElement("tr");
    const kind = a.kind === "amount" ? "amount" : "how often";
    const auto = a.auto_outcome ? `<span class="${a.auto_outcome === "success" ? "good" : "bad"}">${a.auto_outcome === "success" ? "worked" : "didn't work"}</span> (${fmt(a.auto_score * 100)} % in range vs ${fmt((a.baseline_score ?? NaN) * 100)} % before)` : `<span class="hint">waiting ${j.eval_days} days</span>`;
    tr.innerHTML = `<td>${fmtDate(a.ts)}</td><td>${kind} ${a.pct > 0 ? "+" : ""}${fmt(a.pct)} %</td><td>${a.source === "user" ? "you" : "model"}</td>
      <td>${describeChange(a)}</td><td>${auto}</td>
      <td class="verdict"><button class="ghost ok">Worked</button><button class="ghost no">Didn't work</button></td>`;
    if (a.note) tr.children[1].title = a.note;
    const [ok, no] = tr.querySelectorAll(".verdict button");
    if (a.outcome === "success") ok.classList.add("sel");
    if (a.outcome === "failure") no.classList.add("sel");
    ok.onclick = async () => { await api(`/api/adjustments/${a.id}/outcome`, { outcome: a.outcome === "success" ? null : "success" }); refreshAdjustments(); };
    no.onclick = async () => { await api(`/api/adjustments/${a.id}/outcome`, { outcome: a.outcome === "failure" ? null : "failure" }); refreshAdjustments(); };
    tb.appendChild(tr);
  }
}

// ------------------------------------------------------------------ history
async function refreshHistory() {
  const j = await api(`/api/history?hours=${histHours}`);
  if (!j.readings.length) return empty("histChart", "No readings saved yet.");
  const R = j.readings, x = R.map((r) => toDate(r.ts));
  const pct = (v) => soilPct(v, j.calib);
  const shapes = [], annotations = [];
  const fwd = j.waterings.filter((w) => w.dir > 0), rev = j.waterings.filter((w) => w.dir < 0);
  const data = [
    { x, y: R.map((r) => pct(r.soil)), name: "soil moisture %", line: { color: css("--s1"), width: 2 } },
    { x, y: R.map((r) => r.temp), name: "temp °C", yaxis: "y2", line: { color: css("--s2"), width: 1.2 } },
    { x, y: R.map((r) => r.hum), name: "humidity %", yaxis: "y2", line: { color: css("--s3"), width: 1.2 } },
    { x: fwd.map((w) => toDate(w.ts_end)), y: fwd.map(() => 100), mode: "markers", name: "watering",
      marker: { symbol: fwd.map((w) => (w.src === "U" ? "circle" : "triangle-down")), size: 10, color: css("--s1") },
      text: fwd.map((w) => (w.src === "U" ? "watered by hand" : `${fmt(w.dur_s)} s, ${SRC[w.src] || w.src}`)), hoverinfo: "text+x" },
  ];
  if (rev.length) data.push({ x: rev.map((w) => toDate(w.ts_end)), y: rev.map(() => 96), mode: "markers", name: "reverse",
    marker: { symbol: "triangle-up", size: 9, color: css("--s4") } });
  for (const a of j.adjustments) {
    shapes.push({ type: "line", x0: toDate(a.ts), x1: toDate(a.ts), yref: "paper", y0: 0, y1: 1, line: { color: css("--s4"), dash: "dot", width: 1 } });
    annotations.push({ x: toDate(a.ts), yref: "paper", y: 1.02, text: `${a.kind} ${a.pct > 0 ? "+" : ""}${Math.round(a.pct)}%`, showarrow: false, font: { size: 10, color: css("--s4") } });
  }
  if (j.dry_soil) {
    shapes.push({ type: "line", xref: "paper", x0: 0, x1: 1, y0: pct(j.dry_soil), y1: pct(j.dry_soil), line: { color: css("--s2"), dash: "dot", width: 1 } });
    annotations.push({ xref: "paper", x: 1, y: pct(j.dry_soil), text: "your dry baseline", showarrow: false, yshift: -9, xanchor: "right", font: { size: 10, color: css("--s2") } });
  }
  shapes.push({ type: "line", xref: "paper", x0: 0, x1: 1, y0: pct(j.dry), y1: pct(j.dry), line: { color: css("--danger"), dash: "dash", width: 1 } });
  annotations.push({ xref: "paper", x: 0, y: pct(j.dry), text: "dry threshold", showarrow: false, yshift: 9, xanchor: "left", font: { size: 10, color: css("--danger") } });
  shapes.push({ type: "line", xref: "paper", x0: 0, x1: 1, y0: pct(j.wet_target), y1: pct(j.wet_target), line: { color: css("--s1"), dash: "dot", width: 1 } });
  annotations.push({ xref: "paper", x: 0, y: pct(j.wet_target), text: "wet target", showarrow: false, yshift: 9, xanchor: "left", font: { size: 10, color: css("--s1") } });
  plot("histChart", data, { shapes, annotations, yaxis: { title: "soil moisture %", range: [0, 104], gridcolor: css("--grid") },
    yaxis2: { overlaying: "y", side: "right", title: "°C / humidity %", showgrid: false } });
}

// ------------------------------------------------------------------ correlations
async function refreshCorr() {
  const j = await api(`/api/correlations?days=${corrDays}`);
  const labels = ["soil reading", "temperature", "humidity", "drying rate", "day of year"];
  if (j.n_hours < 8) { empty("corrHeat", "Needs a few hours of data."); empty("corrScatter", ""); return; }
  const z = j.matrix.map((row) => row.map((v) => (v === null ? null : v)));
  plot("corrHeat", [{ type: "heatmap", z, x: labels, y: labels, zmin: -1, zmax: 1,
    colorscale: [[0, "#B3362D"], [0.5, "#F4F2EC"], [1, "#00767B"]],
    text: z.map((row) => row.map((v) => (v === null ? "n/a" : v.toFixed(2)))), texttemplate: "%{text}", hoverongaps: false,
    colorbar: { title: "r", thickness: 10 } }],
  { title: { text: `Correlation (r), ${j.n_hours} hourly averages`, font: { size: 13 } }, margin: { l: 96, r: 20, t: 40, b: 80 }, yaxis: { autorange: "reversed" } });

  const P = j.points, t = P.ts.map((v) => toDate(v));
  const ok = P.rate.map((v) => v !== null);
  const pick = (arr) => arr.filter((_, i) => ok[i]);
  const color = P.ts.map((v) => v), ckw = { colorscale: "Viridis", size: 5, opacity: 0.7 };
  plot("corrScatter", [
    { x: pick(P.temp), y: pick(P.rate), mode: "markers", name: "vs temperature", marker: Object.assign({ color: pick(color) }, ckw), xaxis: "x", yaxis: "y" },
    { x: pick(P.hum), y: pick(P.rate), mode: "markers", name: "vs humidity", marker: Object.assign({ color: pick(color) }, ckw), xaxis: "x2", yaxis: "y" },
    { x: P.temp, y: P.soil, mode: "markers", name: "soil vs temp", marker: Object.assign({ color }, ckw), xaxis: "x", yaxis: "y2" },
    { x: P.hum, y: P.soil, mode: "markers", name: "soil vs humidity", marker: Object.assign({ color }, ckw), xaxis: "x2", yaxis: "y2" },
  ], { showlegend: false, title: { text: "Drying rate and soil reading vs conditions (colour = time)", font: { size: 13 } },
    grid: { rows: 2, columns: 2, pattern: "independent" },
    xaxis: { title: "temp °C", gridcolor: css("--grid"), anchor: "y2" }, xaxis2: { title: "humidity %", gridcolor: css("--grid"), anchor: "y2" },
    yaxis: { title: "drying /h", gridcolor: css("--grid"), domain: [0.55, 1] }, yaxis2: { title: "soil", gridcolor: css("--grid"), domain: [0, 0.45] },
    margin: { l: 56, r: 16, t: 40, b: 46 } });
}

// ------------------------------------------------------------------ model
async function refreshModel() {
  const j = await api("/api/model");
  const m = j.model, rec = j.rec, ctrl = j.controller, box = $("modelSummary");
  if (!m) { box.textContent = "No model yet."; return; }
  const d = m.drying, r = m.response, p = m.preference;
  let html = "";
  if (d.ok) {
    const c = d.coef_per_unit, sg = (v) => (v >= 0 ? "+ " : "− ") + Math.abs(v).toFixed(4);
    html += `<div class="eq">drying rate (soil counts per hour) =
  ${c.intercept.toFixed(3)} ${sg(c.temp)} × temp(°C) ${sg(c.hum)} × humidity(%)
  ${sg(c.season_sin)} × sin(season) ${sg(c.season_cos)} × cos(season) ${sg(c.soil)} × soil reading</div>`;
    html += `<div><b>Fit:</b> R² ${d.r2.toFixed(2)}${d.r2_holdout != null ? ` (on unseen recent data: ${d.r2_holdout.toFixed(2)})` : ""},
      typical error ${d.rmse.toFixed(2)} counts/h, from ${d.n} dry-spell hours over ${d.span_days.toFixed(0)} days.
      Last fit ${fmtDate(m.ts)}.${d.season_held ? " Season terms are held near zero until there is about a year of data, because a few months can't separate season from weather." : ""}</div>`;
  } else {
    html += `<div><b>Drying model:</b> ${d.message}</div>`;
  }
  html += `<div><b>Watering response:</b> ${r.per_s ? `each second of pumping lowers the reading by about ${r.per_s.toFixed(2)} (from ${r.n} waterings)` : "learning from the next few waterings"}.
    <b>Your feedback:</b> amount ${p.amount.pct >= 0 ? "+" : ""}${p.amount.pct.toFixed(1)} %, frequency ${p.frequency.pct >= 0 ? "+" : ""}${p.frequency.pct.toFixed(1)} %.</div>`;
  const recBits = [];
  if (rec.pump_s != null) recBits.push(`pump <b>${rec.pump_s.toFixed(1)} s</b> (now ${ctrl.pump_s} s)`);
  if (rec.hold_min != null) recBits.push(`dry period <b>${rec.hold_min.toFixed(0)} min</b> (now ${ctrl.hold_min} min)`);
  if (rec.dry_span_h != null) recBits.push(`soil takes about <b>${dur(rec.dry_span_h)}</b> to dry from the wet target to the dry threshold`);
  html += `<div class="rec"><b>Recommendation:</b> ${recBits.join("; ") || "not enough data yet"}.${rec.notes.length ? " " + rec.notes.join(" ") : ""}</div>`;
  box.innerHTML = html;

  if (!d.ok) { for (const id of ["mEffects", "mPred", "mPartial", "mSeason"]) empty(id, "Waiting for enough data"); }
  else {
    const names = { temp: "temperature", hum: "humidity", season_sin: "season (sin)", season_cos: "season (cos)", soil: "soil level" };
    const keys = Object.keys(d.std_effect);
    plot("mEffects", [{ type: "bar", orientation: "h", y: keys.map((k) => names[k]), x: keys.map((k) => d.std_effect[k]),
      marker: { color: keys.map((k) => (d.std_effect[k] >= 0 ? css("--s2") : css("--s3"))) } }],
    { title: { text: "Effect of a typical change (1 SD) on drying rate", font: { size: 13 } }, xaxis: { title: "counts per hour", gridcolor: css("--grid") }, margin: { l: 100, r: 20, t: 40, b: 44 } });

    const pa = d.pred_vs_actual, lo = Math.min(...pa.actual, ...pa.pred), hi = Math.max(...pa.actual, ...pa.pred);
    plot("mPred", [
      { x: pa.pred, y: pa.actual, mode: "markers", marker: { size: 4, color: css("--s1"), opacity: 0.5 }, name: "hours" },
      { x: [lo, hi], y: [lo, hi], mode: "lines", line: { color: css("--soft"), dash: "dot" }, name: "perfect" }],
    { title: { text: "Predicted vs measured drying rate", font: { size: 13 } }, showlegend: false,
      xaxis: { title: "predicted /h", gridcolor: css("--grid") }, yaxis: { title: "measured /h", gridcolor: css("--grid") } });

    const P = d.partial;
    plot("mPartial", [
      { x: P.temp.x, y: P.temp.y, name: "temperature (°C)", line: { color: css("--s2") } },
      { x: P.hum.x, y: P.hum.y, name: "humidity (%)", line: { color: css("--s3") }, xaxis: "x2" }],
    { title: { text: "Drying rate as temperature or humidity changes (others at average)", font: { size: 13 } },
      xaxis: { title: "temperature °C", gridcolor: css("--grid"), domain: [0, 0.46] }, xaxis2: { title: "humidity %", gridcolor: css("--grid"), domain: [0.54, 1], anchor: "y" },
      yaxis: { title: "counts per hour", gridcolor: css("--grid") } });

    const S = P.doy;
    plot("mSeason", [{ x: S.x, y: S.y, name: "predicted", line: { color: css("--s1") } }],
      { title: { text: "Drying rate through the year (average weather)", font: { size: 13 } },
        xaxis: { title: "day of year", gridcolor: css("--grid"), range: [1, 365] }, yaxis: { title: "counts per hour", gridcolor: css("--grid") },
        shapes: [{ type: "rect", x0: S.observed[0], x1: S.observed[1], yref: "paper", y0: 0, y1: 1, fillcolor: css("--tint"), opacity: 0.6, line: { width: 0 }, layer: "below" }],
        annotations: [{ x: (S.observed[0] + S.observed[1]) / 2, yref: "paper", y: 1, text: "days with data", showarrow: false, font: { size: 10, color: css("--soft") } }] });
  }

  if (r.events.length) {
    plot("mResponse", [{ x: r.events.map((e) => e.dur_s), y: r.events.map((e) => e.drop), mode: "markers", text: r.events.map((e) => fmtDate(e.ts)),
      marker: { color: css("--s1"), size: 7 }, name: "waterings" },
    ...(r.per_s ? [{ x: [0, Math.max(...r.events.map((e) => e.dur_s))], y: [0, r.per_s * Math.max(...r.events.map((e) => e.dur_s))], mode: "lines", line: { dash: "dot", color: css("--soft") }, name: "model" }] : [])],
    { title: { text: "How much each watering wetted the soil", font: { size: 13 } }, showlegend: false,
      xaxis: { title: "pump seconds", gridcolor: css("--grid") }, yaxis: { title: "reading drop (wetter)", gridcolor: css("--grid") } });
  } else empty("mResponse", "No complete waterings yet");

  const H = j.history.filter((h) => h.r2 != null);
  if (H.length) plot("mHistory", [
    { x: H.map((h) => toDate(h.ts)), y: H.map((h) => h.r2), name: "R²", line: { color: css("--s1") } },
    { x: H.map((h) => toDate(h.ts)), y: H.map((h) => h.coef && h.coef.temp), name: "temp coefficient", yaxis: "y2", line: { color: css("--s2") } },
    { x: H.map((h) => toDate(h.ts)), y: H.map((h) => h.coef && h.coef.hum), name: "humidity coefficient", yaxis: "y2", line: { color: css("--s3") } }],
  { title: { text: "How the model has changed with each refit", font: { size: 13 } }, yaxis: { title: "R²", range: [0, 1], gridcolor: css("--grid") },
    yaxis2: { overlaying: "y", side: "right", title: "coefficient", showgrid: false } });
  else empty("mHistory", "Model history appears after a few refits");
}

// ------------------------------------------------------------------ first-time Wi-Fi setup
const SRC = { A: "automatic", H: "hold button", M: "timed run", U: "by hand" };
function renderSetup(j) {
  const show = !j.sim && !j.connected;
  $("setupCard").hidden = !show;
  if (!show) return;
  const ap = j.setup_ap, sent = j.wifi_sent, aw = j.auto_wifi || {};
  $("setupCard").classList.toggle("auto", !!aw.available);
  $("setupForm").hidden = !ap;
  $("setupSent").hidden = !(sent && !ap);
  $("setupSteps").hidden = !!(ap || sent);
  $("setupAuto").hidden = !!(ap || sent);
  $("wCancel").hidden = !aw.active;
  if (ap) {
    $("setupFound").textContent = `Found your plant waterer (${ap.board === "giga" ? "GIGA" : "ESP32"}), waiting for Wi-Fi.`;
    const sel = $("wNet"), keep = sel.value;
    const names = ap.networks.map((n) => n.ssid);
    const sig = (r) => (r > -60 ? "strong" : r > -75 ? "ok" : "weak");
    const want = ap.networks.map((n) => `${n.ssid}|${sig(n.rssi)}`).join("\n");
    if (sel.dataset.list !== want) {             // only rebuild when the list changes, so typing isn't lost
      sel.innerHTML = "";
      for (const n of ap.networks) sel.add(new Option(`${n.ssid} (${sig(n.rssi)})${/5g/i.test(n.ssid) ? " – 5 GHz, won't work" : ""}`, n.ssid));
      sel.add(new Option("Other (type its name)…", ""));
      sel.dataset.list = want;
      // this computer's own network, minus any 2G/5G ending: "Home_5G" here picks "Home_2G" or "Home" there
      const base = (n) => (n || "").toLowerCase().replace(/[\s_-]*(2\.4|2|5)\s*g(hz)?$/, "").trim();
      const mine = aw.home && ap.networks.find((n) => base(n.ssid) === base(aw.home) && !/5g/i.test(n.ssid));
      if (names.includes(keep)) sel.value = keep;
      else if (mine) sel.value = mine.ssid;
      else { const best = ap.networks.find((n) => !/5g/i.test(n.ssid)); sel.value = best ? best.ssid : ""; }
      $("wOtherL").hidden = sel.value !== "";
    }
    $("setupStatus").textContent = "This computer is on the plant waterer's setup Wi-Fi for now.";
  } else if (sent) {
    $("sentSsid").textContent = $("sentSsid2").textContent = sent.ssid;
    $("sentAuto").hidden = !sent.auto;
    $("sentManual").hidden = !!sent.auto;
    $("setupStatus").textContent = "Looking for the plant waterer…";
  } else if (j.setup_fail) {
    $("setupStatus").textContent = j.setup_fail;
  } else {
    $("setupStatus").textContent = j.configured
      ? `Can't reach the plant waterer at ${j.host} right now${j.finding ? "; looking for it on your network…" : "."} ` +
        "If it's new to this Wi-Fi, or the Wi-Fi name or password changed, follow these steps."
      : (j.finding ? "Looking for your plant waterer on this network… " : (j.error || "") + " ") +
        "If this is the first time, follow these steps.";
  }
}
async function sendWifi() {
  const ssid = $("wNet").value || $("wOther").value.trim();
  if (!ssid) return msg($("wMsg"), "Choose your Wi-Fi network, or type its name.", true);
  const auto = !$("wCancel").hidden;
  msg($("wMsg"), auto ? "Sending, then putting this computer back on its Wi-Fi (up to 30 s)…" : "Sending…");
  $("wSend").disabled = true;
  try {
    await api("/api/device_wifi", { ssid, password: $("wPass").value });
    $("wPass").value = "";
    msg($("wMsg"), "");
    refreshLive();
  } catch (e) { msg($("wMsg"), e.message, true); }
  finally { $("wSend").disabled = false; }
}
async function setupAuto() {
  msg($("setupMsg"), "Joining the plant waterer's Wi-Fi (up to 30 s; this computer's internet pauses meanwhile)…");
  $("setupAuto").disabled = true;
  try { await api("/api/setup/start", {}); msg($("setupMsg"), ""); refreshLive(); }
  catch (e) { msg($("setupMsg"), e.message, true); }
  finally { $("setupAuto").disabled = false; }
}
async function setupCancel() {
  msg($("wMsg"), "Putting this computer back on its Wi-Fi…");
  try { await api("/api/setup/leave", {}); msg($("wMsg"), ""); refreshLive(); }
  catch (e) { msg($("wMsg"), e.message, true); }
}
async function setupFind() {
  msg($("setupMsg"), "Looking (up to 15 s)…");
  try {
    const j = await api("/api/scan");
    const good = j.found.find((f) => f.key_ok);
    if (j.setup) msg($("setupMsg"), "Found it in setup mode: pick your Wi-Fi above.");
    else if (good) { msg($("setupMsg"), `Found it at ${good.host}. Connecting…`); }
    else if (j.found.length) msg($("setupMsg"), `Found a plant waterer at ${j.found[0].host}, but its key is different. Open Settings and type the App key you chose.`, true);
    else msg($("setupMsg"), `Not found on ${j.ip || "this network"} yet. If its blue light blinks slowly, it's waiting for Wi-Fi: see step 2.`, true);
    refreshAll();
  } catch (e) { msg($("setupMsg"), e.message, true); }
}

// ------------------------------------------------------------------ baselines and hand watering
let wetCountdown = null;
function renderBaselines(c, ctrl) {
  const show = (v, el, sub, what) => {
    $(el).textContent = v ? v : "–";
    $(sub).textContent = v ? `${fmt(soilPct(v, c))} % moisture` : "not recorded";
  };
  show(c.dry_soil, "bDry", "bDrySub");
  show(c.wet_soil, "bWet", "bWetSub");
  const sg = c.suggest_dry;
  $("suggestRow").hidden = !(sg && Math.abs(sg - ctrl.dry) >= 5);
  if (sg) $("suggestText").textContent = `From your baselines, water when the reading passes ${sg} ("Dry at" is now ${ctrl.dry}).`;
}
async function record(point) {
  try {
    const r = await api("/api/calibrate", { point });
    msg($("baseMsg"), `${point === "dry_soil" ? "Dry" : "Wet"} baseline saved: ${r.value} (average of ${r.samples} reading${r.samples === 1 ? "" : "s"}).`);
    refreshLive(); refreshHistory();
  } catch (e) { msg($("baseMsg"), e.message, true); }
}
function stopCountdown() {
  clearInterval(wetCountdown); wetCountdown = null;
  const b = $("recWet"); b.disabled = false; b.classList.remove("ready"); b.textContent = "Record wet reading";
}
async function handWatered() {
  try { await api("/api/watered", {}); } catch (e) { return msg($("baseMsg"), e.message, true); }
  msg($("baseMsg"), "Hand watering logged. Let it soak in: the wet reading is ready in 1 minute.");
  refreshLive(); refreshHistory();
  const b = $("recWet"), end = Date.now() + 60000;
  clearInterval(wetCountdown);
  b.disabled = true; b.classList.remove("ready");
  const tick = () => {
    const left = Math.ceil((end - Date.now()) / 1000);
    if (left > 0) { b.textContent = `Wet reading in 0:${String(left).padStart(2, "0")}`; return; }
    clearInterval(wetCountdown); wetCountdown = null;
    b.disabled = false; b.classList.add("ready"); b.textContent = "Record wet reading now";
    msg($("baseMsg"), "1 minute is up: press \"Record wet reading now\".");
    if (window.Notification && Notification.permission === "granted") new Notification("Ready for the wet reading", { body: "The water has had a minute to soak in." });
  };
  tick(); wetCountdown = setInterval(tick, 500);
}

// ------------------------------------------------------------------ sensor test (serial-monitor style)
let stTimer = null, stSoil = [];
const stRows = [];
function checkSensors(st, c) {
  const out = [];
  const raw = st.soil_raw;
  stSoil.push(raw); if (stSoil.length > 10) stSoil.shift();
  const spread = stSoil.length >= 5 ? Math.max(...stSoil) - Math.min(...stSoil) : 0;
  const esp = st.board === "esp32", soilPin = esp ? "D34" : "A0", dhtPin = esp ? "D4" : "D2";
  if (raw == null) out.push(["bad", "Soil sensor", `No reading from ${soilPin}.`]);
  else if (raw <= 5) out.push(["warn", "Soil sensor", `Reads ${raw}. In water that's normal${esp ? " for this sensor" : ""}. Out of water, the yellow signal wire to ${soilPin} is loose, or the sensor has no power (red on +, black on −).`]);
  else if (raw >= 1015) out.push(["bad", "Soil sensor", `Reads ${raw} (the maximum): check the yellow signal wire to ${soilPin} and that the sensor's red wire is on 3.3 V.`]);
  else if (spread > 60) out.push(["warn", "Soil sensor", `Jumping around (${spread} counts over 10 s): check the GND wire and the joint in the long cable.`]);
  else if (raw >= c.air - 25) out.push(["warn", "Soil sensor", `Reads ${raw}, close to "in air" (${c.air}): it's in air or bone-dry soil.`]);
  else if (raw <= c.water + 25) out.push(["ok", "Soil sensor", `Reads ${raw}, close to "in water" (${c.water}): soaking wet or in water.`]);
  else out.push(["ok", "Soil sensor", `Working: ${raw} (${fmt(soilPct(raw, c))} % moisture).`]);
  if (st.temp == null || st.hum == null) out.push(["bad", "DHT22", `Not answering: check its middle (out) wire on ${dhtPin} and its + and − wires.`]);
  else if (st.temp < -10 || st.temp > 60 || st.hum <= 0 || st.hum > 100) out.push(["warn", "DHT22", `Odd values (${st.temp} °C, ${st.hum} %): check the wiring.`]);
  else out.push(["ok", "DHT22", `Working: ${fmt(st.temp, 1)} °C, ${fmt(st.hum, 0)} % humidity. Calibrated at the factory: nothing to set.`]);
  const r = st.rssi;
  if (r == null) out.push(["warn", "Wi-Fi", "No signal reading."]);
  else out.push([r > -70 ? "ok" : "warn", "Wi-Fi", `${r > -60 ? "Strong" : r > -70 ? "Good" : r > -80 ? "Weak: move it closer to the router" : "Poor: move it closer to the router"} (${r} dBm)${st.wifi ? ` on ${st.wifi}` : ""}.`]);
  $("stChecks").innerHTML = out.map(([k, t, m]) => `<div class="check-item ${k}"><b>${k === "ok" ? "✓" : k === "warn" ? "!" : "✗"} ${t}</b>${m}</div>`).join("");
}
async function stTick() {
  let j;
  try { j = await api("/api/sensors"); } catch (e) {
    $("stChecks").innerHTML = `<div class="check-item bad"><b>✗ Plant waterer</b>${e.message}</div>`; return;
  }
  const st = j.status, c = j.calib;
  const t = new Date(j.ts * 1000).toLocaleTimeString([], { hour12: false }) + "." + String(Math.floor((j.ts % 1) * 1000)).padStart(3, "0");
  const cells = [t, st.soil_raw, fmt(st.soil, 1), `${fmt(soilPct(st.soil, c))} %`, st.temp == null ? "nan" : fmt(st.temp, 2),
    st.hum == null ? "nan" : fmt(st.hum, 1), st.state, st.rssi];
  stRows.push(cells.join("\t"));
  const tr = document.createElement("tr");
  tr.innerHTML = cells.map((v, i) => `<td class="${v === "nan" ? "badv" : ""}">${v}</td>`).join("");
  const body = $("stBody");
  body.appendChild(tr);
  while (body.children.length > 300) { body.removeChild(body.firstChild); stRows.shift(); }
  if ($("stAuto").checked) $("stMon").scrollTop = $("stMon").scrollHeight;
  checkSensors(st, c);
}
function stToggle() {
  if (stTimer) { clearInterval(stTimer); stTimer = null; $("stToggle").textContent = "Start test"; return; }
  stSoil = []; stTick(); stTimer = setInterval(stTick, 1000); $("stToggle").textContent = "Stop test";
}

// ------------------------------------------------------------------ updating the plant waterer's program
const fwName = (fw) => (fw || "").replace("giga-waterer/", "");
function renderFirmware() {
  const f = LIVE && LIVE.firmware;
  $("fwBox").hidden = !f;
  if (!f) return;
  const b = $("fwUpdate");
  if (!f.bundled) { $("fwText").textContent = `On the board: ${fwName(f.board)}.`; b.hidden = true; return; }
  b.hidden = false;
  if (!f.can_update) {
    $("fwText").innerHTML = `On the board: <b>${fwName(f.board)}</b>. Comes with this app: <b>${fwName(f.bundled)}</b>. ` +
      "The board's program is too old to update from here: once, plug it into this computer by USB and run " +
      "<code>bash setup-giga.sh --esp32</code> (build deck Step 13). After that, updates work from here.";
    b.disabled = true;
  } else {
    $("fwText").innerHTML = `On the board: <b>${fwName(f.board)}</b>. Comes with this app: <b>${fwName(f.bundled)}</b>` +
      (f.newer ? ": a newer version." : ": already up to date.");
    b.disabled = false;
    b.textContent = f.newer ? "Update the plant waterer" : "Send it again";
  }
}
async function updateFirmware() {
  const f = LIVE && LIVE.firmware;
  if (!confirm(`Send ${fwName(f && f.bundled)} to the plant waterer over Wi-Fi?\n\nThe pump stops for about a minute while it updates and restarts.`)) return;
  const b = $("fwUpdate");
  b.disabled = true;
  msg($("fwMsg"), "Sending it over Wi-Fi, then waiting for the restart (about a minute)…");
  try {
    const r = await api("/api/firmware/update", {});
    msg($("fwMsg"), `Done: the plant waterer is running ${fwName(r.fw)}.`);
    await refreshLive();
    renderFirmware();
  } catch (e) { msg($("fwMsg"), e.message, true); }
  finally { b.disabled = false; }
}

// ------------------------------------------------------------------ settings dialog
async function openSettings() {
  const j = await api("/api/settings"), s = j.settings;
  $("sHost").value = s.device_host; $("sKey").value = s.api_key; $("sAir").value = s.air; $("sWater").value = s.water;
  $("sWet").value = s.wet_target; $("sCheck").value = s.check_min; $("sDrop").value = s.min_drop; $("sOffline").value = s.offline_alert_min;
  $("sNotify").checked = s.desktop_notify; $("sKeep").value = s.retention_days; $("sRefit").value = s.refit_hours;
  $("sEval").value = s.eval_days; $("sAutoApply").checked = s.auto_apply;
  $("sDrySoil").value = s.dry_soil; $("sWetSoil").value = s.wet_soil; $("sAutoFind").checked = s.auto_find;
  const st = LIVE && LIVE.status;
  $("sWifiNow").textContent = LIVE && LIVE.connected && st && st.wifi ? `The plant waterer is on the Wi-Fi network "${st.wifi}".` : "";
  $("simBox").hidden = !j.sim;
  renderFirmware();
  msg($("sMsg"), ""); msg($("scanMsg"), ""); msg($("fwMsg"), "");
  $("settings").showModal();
}
async function saveSettings() {
  const body = { device_host: $("sHost").value.trim(), api_key: $("sKey").value, air: +$("sAir").value, water: +$("sWater").value,
    wet_target: +$("sWet").value, check_min: +$("sCheck").value, min_drop: +$("sDrop").value, offline_alert_min: +$("sOffline").value,
    desktop_notify: $("sNotify").checked, retention_days: +$("sKeep").value, refit_hours: +$("sRefit").value,
    eval_days: +$("sEval").value, auto_apply: $("sAutoApply").checked,
    dry_soil: +$("sDrySoil").value || 0, wet_soil: +$("sWetSoil").value || 0, auto_find: $("sAutoFind").checked };
  try { await api("/api/settings", body); msg($("sMsg"), "Saved."); refreshAll(); } catch (e) { msg($("sMsg"), e.message, true); }
}
async function scanNet() {
  msg($("scanMsg"), "Looking on your network (up to 10 s)…");
  try {
    const j = await api("/api/scan");
    if (!j.found.length) return msg($("scanMsg"), `Nothing found on ${j.ip || "this network"}. Is the plant waterer switched on and its blue light not blinking? If it blinks, use the setup steps at the top of the page.`, true);
    const f = j.found[0];
    $("sHost").value = f.host;
    msg($("scanMsg"), `Found it at ${f.host}${f.key_ok ? "" : " — but the key doesn't match"}. Press Save.`, !f.key_ok);
  } catch (e) { msg($("scanMsg"), e.message, true); }
}

// ------------------------------------------------------------------ start
function refreshAll() { refreshLive(); refreshHistory(); refreshCorr(); refreshModel(); refreshAdjustments(); }

function wire() {
  setupPump();
  $("saveCtrl").onclick = saveCtrl;
  $("fApply").onclick = applyFeedback;
  $("openSettings").onclick = openSettings;
  $("saveSettings").onclick = saveSettings;
  $("scan").onclick = scanNet;
  $("setupFind").onclick = setupFind;
  $("wSend").onclick = sendWifi;
  $("setupAuto").onclick = setupAuto;
  $("fwUpdate").onclick = updateFirmware;
  $("wCancel").onclick = setupCancel;
  $("wNet").onchange = () => { $("wOtherL").hidden = $("wNet").value !== ""; };
  $("wShow").onchange = () => { $("wPass").type = $("wShow").checked ? "text" : "password"; };
  $("recDry").onclick = () => record("dry_soil");
  $("recWet").onclick = () => { stopCountdown(); record("wet_soil"); };
  $("handWater").onclick = handWatered;
  $("useSuggest").onclick = async () => {
    const v = LIVE && LIVE.calib.suggest_dry; if (!v) return;
    try { const j = await api("/api/settings", { controller: { dry: v } }); fillCtrl(j.settings.controller); msg($("baseMsg"), `"Dry at" set to ${v}.`); refreshLive(); }
    catch (e) { msg($("baseMsg"), e.message, true); }
  };
  $("stToggle").onclick = stToggle;
  $("stClear").onclick = () => { $("stBody").innerHTML = ""; stRows.length = 0; };
  $("stCopy").onclick = async () => {
    const text = ["time\tsoil_raw\tsoil_avg\tmoisture\ttemp_C\thumidity\tstate\trssi", ...stRows].join("\n");
    try { await navigator.clipboard.writeText(text); $("stCopy").textContent = "Copied"; setTimeout(() => { $("stCopy").textContent = "Copy"; }, 1500); } catch (e) { /* clipboard blocked */ }
  };
  $("wifiForget").onclick = async () => {
    if (!confirm("Wipe the Wi-Fi saved on the plant waterer?\n\nIt restarts with the blue light blinking. Then click \"Set up its Wi-Fi\" at the top of this page (or join \"Plant-Waterer-Setup\" on a phone) and pick a network.")) return;
    try { await api("/api/wifi/forget", {}); msg($("sMsg"), "Done. The plant waterer is restarting into setup mode (blue light blinks)."); }
    catch (e) { msg($("sMsg"), e.message, true); }
  };
  $("browserNotify").onclick = async () => {
    if (!window.Notification) return msg($("sMsg"), "This browser has no notifications.", true);
    const p = await Notification.requestPermission();
    msg($("sMsg"), p === "granted" ? "Browser notifications on." : "Browser notifications are blocked.", p !== "granted");
  };
  $("simEmpty").onchange = async (e) => { await api("/api/sim/empty", { on: e.target.checked }); };
  $("refit").onclick = async () => { $("refit").disabled = true; try { await api("/api/model/refit", {}); await refreshModel(); } finally { $("refit").disabled = false; } };
  $("applyRec").onclick = async () => {
    try { const j = await api("/api/model/apply", {}); fillCtrl(j.controller); refreshAdjustments(); refreshModel();
      msg($("ctrlMsg"), j.applied.length ? "Recommendation applied." : "Already matches the recommendation."); }
    catch (e) { msg($("ctrlMsg"), e.message, true); }
  };
  for (const b of document.querySelectorAll("#range button")) b.onclick = () => {
    document.querySelectorAll("#range button").forEach((x) => x.classList.toggle("on", x === b)); histHours = +b.dataset.h; refreshHistory(); };
  for (const b of document.querySelectorAll("#corrRange button")) b.onclick = () => {
    document.querySelectorAll("#corrRange button").forEach((x) => x.classList.toggle("on", x === b)); corrDays = +b.dataset.d; refreshCorr(); };
  window.matchMedia("(prefers-color-scheme: dark)").addEventListener("change", refreshAll);
}

wire();
refreshAll();
setTimeout(() => { booted = true; }, 4000);   // don't pop up old alerts on page load
setInterval(refreshLive, 2000);
setInterval(refreshHistory, 30000);
setInterval(refreshAdjustments, 30000);
setInterval(refreshCorr, 60000);
setInterval(refreshModel, 60000);
