// Plant Waterer app (ESP32 or GIGA): one page, six tabs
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
    tb.innerHTML = `<tr><td colspan="6" class="hint">No changes yet. Use the form above.</td></tr>`;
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
  const color = P.ts.map((v) => v), ckw = { colorscale: [[0, css("--line")], [1, css("--s1")]], size: 5, opacity: 0.7 };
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
    { x: H.map((h) => toDate(h.ts)), y: H.map((h) => h.r2), name: "R²", mode: "lines+markers", line: { color: css("--s1"), width: 2 },
      marker: { size: 8, line: { color: css("--panel"), width: 2 } }, hovertemplate: "%{x}: R² %{y:.2f}<extra></extra>" }],
  { title: { text: "How well the drying model fits, refit by refit", font: { size: 13 } }, showlegend: false,
    yaxis: { title: "R² (1 = perfect)", range: [0, 1], gridcolor: css("--grid") } });
  else empty("mHistory", "Model history appears after a few refits");
}

// ------------------------------------------------------------------ first-time Wi-Fi setup
const SRC = { A: "automatic", S: "schedule", H: "hold button", M: "timed run", U: "by hand" };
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
    else if (j.found.length) msg($("setupMsg"), `Found a plant waterer at ${j.found[0].host}, but its key is different. Type the key you chose under Connection, below.`, true);
    else msg($("setupMsg"), `Not found on ${j.ip || "this network"} yet. If its blue light blinks slowly, it's waiting for Wi-Fi: see step 2.`, true);
    refreshAll();
  } catch (e) { msg($("setupMsg"), e.message, true); }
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
async function scanNet() {
  msg($("scanMsg"), "Looking on your network (up to 10 s)…");
  try {
    const j = await api("/api/scan");
    if (!j.found.length) return msg($("scanMsg"), `Nothing found on ${j.ip || "this network"}. Is the plant waterer switched on and its blue light not blinking? If it blinks, use the setup steps above.`, true);
    const f = j.found[0];
    $("sHost").value = f.host;
    msg($("scanMsg"), `Found it at ${f.host}${f.key_ok ? "" : " — but the key doesn't match"}. Press Save.`, !f.key_ok);
  } catch (e) { msg($("scanMsg"), e.message, true); }
}

// ------------------------------------------------------------------ tabs
const TABS = ["home", "calibrate", "pump", "plant", "model", "setup"];
const START_HASH = location.hash.slice(1);   // a tab named in the address wins over opening Setup
let TAB = null;
function showTab(t) {
  if (!TABS.includes(t)) t = "home";
  const changed = t !== TAB;
  TAB = t;
  for (const b of document.querySelectorAll(".tabs button")) b.setAttribute("aria-selected", String(b.dataset.tab === t));
  for (const s of document.querySelectorAll("section.tab")) s.hidden = s.id !== "tab-" + t;
  if (location.hash !== "#" + t) history.replaceState(null, "", "#" + t);
  if (changed) { onTab(t); window.scrollTo({ top: 0 }); }
}
function onTab(t) {
  if (t === "home") { refreshHistory(); if (LIVE) liveChart(LIVE); }
  if (t === "calibrate") { refreshBaselines(); fillCal(); renderWizard(); }
  if (t === "pump") { refreshFlow(); if (LIVE) $("cSpeed").value = LIVE.controller.speed; }
  if (t === "plant") { loadPlant(); refreshResponses(); }
  if (t === "model") { refreshHealth(); if ($("dryDetails").open) refreshDry(); }
  if (t === "setup") loadSetup();
}

// ------------------------------------------------------------------ live
async function refreshLive() {
  let j;
  try { j = await api("/api/live"); } catch (e) { $("conn").textContent = "app not responding"; $("conn").className = "pill bad"; return; }
  const first = !LIVE;
  LIVE = j;
  renderSetup(j);
  $("simBadge").hidden = !j.sim;
  $("bgBadge").hidden = !j.background_proc;
  const conn = $("conn");
  conn.textContent = j.connected ? (j.sim ? "Simulator running" : `${j.board === "esp32" ? "ESP32" : "GIGA"} connected`) : (j.error || "not connected");
  conn.className = "pill " + (j.connected ? "ok" : "bad");
  conn.title = j.error || "";
  const offline = !j.sim && !j.connected;
  $("homeBanner").hidden = !offline;
  $("homeBannerText").textContent = offline ? (j.setup_ap ? "It's waiting for Wi-Fi: set it up on the Setup tab." :
    "Its Wi-Fi and connection settings are on the Setup tab.") : "";
  const sb = document.querySelector('.tabs button[data-tab="setup"]');
  sb.innerHTML = "Setup" + (offline ? '<span class="dot" title="not connected"></span>' : "");
  if (first && offline && !START_HASH) showTab("setup");
  else if (first) onTab(TAB);            // the open tab's fields that need this first reading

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
  const nx = nextWatering(j);
  $("tNext").textContent = nx.text;
  $("tNextSub").textContent = nx.sub;
  if (j.last_watering) {
    const w = j.last_watering;
    $("tLast").textContent = fmtTime(w.ts_end);
    $("tLastSub").textContent = w.src === "U" ? "watered by hand" :
      `${amountText(w.dur_s, j.flow)} ${w.dir < 0 ? "backward" : ""} · ${SRC[w.src] || w.src}`;
  }
  renderAlerts(j.alerts || []);
  renderPlanSummary(j);
  renderLastResponse(j);
  if (TAB === "home") liveChart(j);
  if (TAB === "calibrate") wizardLive(j);
  if (TAB === "setup") renderWifiBox(j);
  if (TAB === "plant") renderPlanNext(j);
}

function amountText(secs, flow) {
  return flow ? `${fmt(secs * flow.ml_per_s)} mL` : `${fmt(secs)} s`;
}
function nextWatering(j) {
  const ctrl = j.controller, s = j.status, r = j.rec || {};
  if (!ctrl.auto) return { text: "off", sub: "automatic watering is off" };
  const sched = s && s.next_ms != null && s.next_ms >= 0 ? s.next_ms / 3600000 : null;
  const sensorH = ctrl.sensor !== false ? r.next_water_h : null;
  if (sched != null && (sensorH == null || sched <= sensorH)) return { text: "in " + dur(sched), sub: "on the schedule" };
  if (sensorH != null) return { text: "in " + dur(sensorH), sub: `when the soil is dry; it's drying ${fmt(r.rate_now, 1)} /h now` };
  return { text: "–", sub: ctrl.sensor === false ? "" : "when the soil is dry" };
}
function planText(plan, ctrl, flow) {
  const amt = plan.water_ml && flow ? `${plan.water_ml} mL` : `${fmt(ctrl.pump_s)} s of pumping`;
  const every = `every ${fmt(plan.every_days, plan.every_days % 1 ? 2 : 0)} day${plan.every_days === 1 ? "" : "s"}`;
  return { sensor: `When the soil is dry (reading above ${ctrl.dry}) · ${amt}`, schedule: `${every[0].toUpperCase() + every.slice(1)} · ${amt}`,
    both: `${every[0].toUpperCase() + every.slice(1)}, or sooner if the soil is dry · ${amt}`, off: "Off: only when you water" }[plan.mode] || "–";
}
function renderPlanSummary(j) {
  $("homePlan").textContent = planText(j.plan, j.controller, j.flow);
  const nx = nextWatering(j);
  $("homeNext").textContent = j.plan.mode === "off" ? "" : `Next watering: ${nx.text}${nx.sub ? ` (${nx.sub})` : ""}.` +
    (j.plan.water_ml && !j.flow ? " Calibrate the pump (Pump tab) to water by the mL." : "");
}

// three stacked panels sharing time: never two scales on one axis
function stacked(id, rows, extra) {
  const data = [], layout = { margin: { l: 56, r: 16, t: 10, b: 30 }, showlegend: false, hovermode: "x unified" };
  const gap = 0.06, n = rows.length, weights = rows.map((r) => r.weight || 1), tot = weights.reduce((a, b) => a + b, 0);
  let top = 1;
  rows.forEach((r, i) => {
    const h = (1 - gap * (n - 1)) * weights[i] / tot;
    const ax = i === 0 ? "y" : "y" + (i + 1);
    layout[i === 0 ? "yaxis" : "yaxis" + (i + 1)] = Object.assign({ domain: [Math.max(0, top - h), top], title: r.title, gridcolor: css("--grid"), zeroline: false }, r.axis || {});
    for (const t of r.traces) data.push(Object.assign({ yaxis: ax, xaxis: "x" }, t));
    top -= h + gap;
  });
  layout.xaxis = { anchor: "y" + n, gridcolor: css("--grid") };
  plot(id, data, Object.assign(layout, extra || {}));
}

function liveChart(j) {
  const rec = j.recent || [];
  if (!rec.length) return empty("liveChart", "Waiting for readings…");
  const x = rec.map((r) => toDate(r.ts)), c = j.calib;
  stacked("liveChart", [
    { title: "moisture %", weight: 2, axis: { range: [0, 104] }, traces: [{ x, y: rec.map((r) => soilPct(r.soil, c)), name: "soil moisture", line: { color: css("--s1"), width: 2 }, hovertemplate: "%{y:.0f} %" }] },
    { title: "°C", traces: [{ x, y: rec.map((r) => r.temp), name: "temperature", line: { color: css("--s2"), width: 2 }, hovertemplate: "%{y:.1f} °C" }] },
    { title: "humidity %", traces: [{ x, y: rec.map((r) => r.hum), name: "humidity", line: { color: css("--s3"), width: 2 }, hovertemplate: "%{y:.0f} %" }] },
  ]);
}

// ------------------------------------------------------------------ history
async function refreshHistory() {
  if (TAB !== "home") return;
  const j = await api(`/api/history?hours=${histHours}`);
  if (!j.readings.length) return empty("histChart", "No readings saved yet.");
  const R = j.readings, x = R.map((r) => toDate(r.ts));
  const pct = (v) => soilPct(v, j.calib);
  const fwd = j.waterings.filter((w) => w.dir > 0), rev = j.waterings.filter((w) => w.dir < 0);
  const flow = LIVE && LIVE.flow;
  const soilTr = [{ x, y: R.map((r) => pct(r.soil)), name: "soil moisture", line: { color: css("--s1"), width: 2 }, hovertemplate: "%{y:.0f} %" },
    { x: fwd.map((w) => toDate(w.ts_end)), y: fwd.map(() => 100), mode: "markers", name: "watering",
      marker: { symbol: fwd.map((w) => (w.src === "U" ? "circle" : "triangle-down")), size: 10, color: css("--s1"), line: { color: css("--panel"), width: 2 } },
      text: fwd.map((w) => (w.src === "U" ? "watered by hand" : `${amountText(w.dur_s, flow)}, ${SRC[w.src] || w.src}`)), hovertemplate: "%{text}<extra></extra>" }];
  if (rev.length) soilTr.push({ x: rev.map((w) => toDate(w.ts_end)), y: rev.map(() => 96), mode: "markers", name: "backward",
    marker: { symbol: "triangle-up", size: 9, color: css("--s4") }, hovertemplate: "pumped backward<extra></extra>" });
  const shapes = [], annotations = [];
  const hline = (v, label, color, dash) => {
    shapes.push({ type: "line", xref: "paper", x0: 0, x1: 1, yref: "y", y0: pct(v), y1: pct(v), line: { color, dash, width: 1 } });
    annotations.push({ xref: "paper", x: 0, yref: "y", y: pct(v), text: label, showarrow: false, yshift: 9, xanchor: "left", font: { size: 10, color } });
  };
  hline(j.dry, "dry threshold", css("--danger"), "dot");
  hline(j.wet_target, "wet target", css("--s1"), "dot");
  stacked("histChart", [
    { title: "moisture %", weight: 2.2, axis: { range: [0, 104] }, traces: soilTr },
    { title: "°C", traces: [{ x, y: R.map((r) => r.temp), name: "temperature", line: { color: css("--s2"), width: 1.6 }, hovertemplate: "%{y:.1f} °C" }] },
    { title: "humidity %", traces: [{ x, y: R.map((r) => r.hum), name: "humidity", line: { color: css("--s3"), width: 1.6 }, hovertemplate: "%{y:.0f} %" }] },
  ], { shapes, annotations });
}

// ------------------------------------------------------------------ plant responses (score 1-5)
const SCORE = { 1: "Poor", 2: "Struggling", 3: "OK", 4: "Good", 5: "Thriving" };
const SCORE_TIP = { 1: "wilting, yellow or dropping leaves", 2: "some drooping or yellowing", 3: "steady, little new growth",
  4: "healthy, some new growth", 5: "lush, lots of new growth" };
function mountResp(box) {
  box.innerHTML = `<div class="scores">${[1, 2, 3, 4, 5].map((n) => `<button data-s="${n}" title="${SCORE_TIP[n]}"><b>${n}</b><span>${SCORE[n]}</span></button>`).join("")}</div>
    <input type="text" maxlength="300" placeholder="Note (optional): new leaf, yellow tips, drooping by evening…">
    <div class="row"><button class="save">Save</button><span class="msg"></span></div><div class="last"></div>`;
  let sel = null;
  const btns = box.querySelectorAll(".scores button"), m = box.querySelector(".msg"), note = box.querySelector("input");
  btns.forEach((b) => b.onclick = () => { sel = +b.dataset.s; btns.forEach((x) => x.classList.toggle("sel", x === b)); msg(m, SCORE_TIP[sel]); });
  box.querySelector(".save").onclick = async () => {
    if (!sel) return msg(m, "Pick a score first: 1 (poor) to 5 (thriving).", true);
    try {
      await api("/api/response", { score: sel, note: note.value });
      msg(m, "Saved. The model learns from these.");
      sel = null; note.value = ""; btns.forEach((x) => x.classList.remove("sel"));
      await refreshLive();
      if (TAB === "plant") refreshResponses();
    } catch (e) { msg(m, e.message, true); }
  };
}
function renderLastResponse(j) {
  const r = j.last_response;
  let t = "Nothing recorded yet: score it once or twice a week.";
  if (r) {
    const days = (j.now - r.ts) / 86400;
    t = `Last: ${r.score} · ${SCORE[Math.round(r.score)]}, ${days < 1 ? "today" : days < 2 ? "yesterday" : Math.floor(days) + " days ago"}.`;
    if (days >= j.reminder_days) t += " Time for a new one.";
  }
  document.querySelectorAll(".respbox .last").forEach((el) => { el.textContent = t; });
}
async function refreshResponses() {
  const j = await api("/api/responses");
  const tb = document.querySelector("#respTable tbody");
  tb.innerHTML = "";
  const rows = j.responses.slice().reverse();
  if (!rows.length) { tb.innerHTML = `<tr><td colspan="9" class="hint">No responses yet. Score the plant above.</td></tr>`; return; }
  for (const r of rows) {
    const f = r.features || {}, tr = document.createElement("tr");
    tr.innerHTML = `<td>${fmtDate(r.ts)}</td><td><b>${r.score}</b> ${SCORE[Math.round(r.score)]}</td><td></td>
      <td class="num">${fmt(f.freq_week, 1)}</td><td class="num">${f.ml_watering != null ? fmt(f.ml_watering) : f.pump_s_watering != null ? fmt(f.pump_s_watering) + " s" : "–"}</td>
      <td class="num">${fmt(f.temp, 1)}</td><td class="num">${fmt(f.hum)} %</td><td class="num">${fmt(f.moist)} %</td>
      <td><button class="ghost x" title="Delete this record">Delete</button></td>`;
    tr.children[2].textContent = r.note || "";
    tr.querySelector("button").onclick = async () => {
      if (!confirm(`Delete the record from ${fmtDate(r.ts)}?`)) return;
      await fetch(`/api/response/${r.id}`, { method: "DELETE" }); refreshResponses(); refreshLive();
    };
    tb.appendChild(tr);
  }
}

// ------------------------------------------------------------------ calibrate: the four-step baseline wizard
const WZ = [
  { kind: "water", title: "1. In water", text: `<ol><li>Fill a glass with water.</li><li>Push the sensor in <b>up to the line</b>
    on its side, no further: the top, with the electronics, must stay dry.</li><li>Wait until the reading stops changing
    (about 10 seconds), then click <b>Record</b>.</li></ol>` },
  { kind: "dry_soil", title: "2. Dry soil", text: `<ol><li>Wipe the sensor dry.</li><li>Push it into <b>dry soil</b>: soil
    from this plant that hasn't been watered for a while, as deep as it sits in the pot.</li><li>Wait until the reading
    settles, then <b>Record</b>.</li></ol><p class="hint">The humidity and temperature are saved with it: dry soil reads a
    little wetter in humid air.</p>` },
  { kind: "air", title: "3. Clean and dry", text: `<ol><li>Pull the sensor out and wipe it clean and dry.</li><li>Hold it in
    the air by the top, not touching the long part.</li><li><b>Record</b>.</li></ol>` },
  { kind: "wet_soil", title: "4. Watered soil", text: `<ol><li>Put the sensor back in the pot, where it lives.</li><li>Water the
    plant: below, or by hand.</li><li>Wait about a minute for the water to soak down to the sensor, then <b>Record</b>.</li></ol>
    <p class="hint">Record this after other waterings too: with the temperature and humidity it's one of the model's predictors.</p>`, water: true },
];
let wz = 0, BASE = null, wzTimer = null, wzBusy = false;
function renderWizard() {
  const step = WZ[wz];
  document.querySelectorAll("#wzSteps button").forEach((b, i) => {
    b.classList.toggle("cur", i === wz);
    b.classList.toggle("done", !!(BASE && BASE.latest[WZ[i].kind]));
  });
  $("wzTitle").textContent = step.title;
  $("wzText").innerHTML = step.text;
  $("wzWater").hidden = !step.water;
  if (step.water && !$("wzMl").value) $("wzMl").value = (LIVE && LIVE.plan.water_ml) || 100;
  $("wzBack").disabled = wz === 0;
  $("wzNext").textContent = wz === WZ.length - 1 ? "Done" : "Next →";
  const last = BASE && BASE.latest[step.kind];
  if (!wzBusy && !wzTimer) msg($("wzResult"), last ? `Recorded ${fmtDate(last.ts)}: ${fmt(last.value)}${last.hum != null ? ` at ${fmt(last.hum)} % humidity` : ""}. Record again to replace it.` : "");
  if (LIVE) wizardLive(LIVE);
}
function wizardLive(j) {
  const s = j.status;
  if (!s) { $("wzNow").textContent = "–"; $("wzNowSub").textContent = "not connected"; $("wzEnv").textContent = ""; return; }
  $("wzNow").textContent = fmt(s.soil);
  $("wzNowSub").textContent = `${fmt(soilPct(s.soil, j.calib))} % moisture with the current calibration`;
  $("wzEnv").textContent = `${fmt(s.temp, 1)} °C · ${fmt(s.hum)} % humidity`;
}
async function wzRecord() {
  const step = WZ[wz], b = $("wzRecord");
  clearInterval(wzTimer); wzTimer = null; b.classList.remove("ready");
  wzBusy = true; b.disabled = true;
  let left = 10;
  b.textContent = `Recording… ${left}`;
  const t = setInterval(() => { left = Math.max(0, left - 1); b.textContent = `Recording… ${left}`; }, 1000);
  try {
    const r = await api("/api/baseline", { kind: step.kind, seconds: 10 });
    msg($("wzResult"), `Saved: ${fmt(r.value)} (±${fmt(r.sd)} over ${r.n} readings)${r.hum != null ? `, at ${fmt(r.temp, 1)} °C and ${fmt(r.hum)} % humidity` : ""}.` +
      (wz < WZ.length - 1 ? " Click Next." : " All four done."));
    await refreshBaselines();
    await refreshLive();
  } catch (e) { msg($("wzResult"), e.message, true); }
  finally { clearInterval(t); wzBusy = false; b.disabled = false; b.textContent = "Record (10 s)"; renderWizardSteps(); }
}
function renderWizardSteps() {
  document.querySelectorAll("#wzSteps button").forEach((b, i) => b.classList.toggle("done", !!(BASE && BASE.latest[WZ[i].kind])));
}
function wzSoakCountdown(what) {
  const b = $("wzRecord"), end = Date.now() + 60000;
  clearInterval(wzTimer);
  msg($("wzWaterMsg"), `${what} Let it soak in: Record is ready in a minute.`);
  const tick = () => {
    const left = Math.ceil((end - Date.now()) / 1000);
    if (left > 0) { b.textContent = `Record in 0:${String(left).padStart(2, "0")} (or now)`; return; }
    clearInterval(wzTimer); wzTimer = null;
    b.textContent = "Record now"; b.classList.add("ready");
    msg($("wzWaterMsg"), "A minute is up: click Record now.");
    if (window.Notification && Notification.permission === "granted") new Notification("Ready for the watered-soil reading", { body: "The water has had a minute to soak in." });
  };
  tick(); wzTimer = setInterval(tick, 500);
}
async function wzPump() {
  const ml = +$("wzMl").value;
  if (!(ml > 0)) return msg($("wzWaterMsg"), "Type how much to water.", true);
  try { const r = await api("/api/pump/volume", { ml }); wzSoakCountdown(`Watering ${ml} mL (${fmt(r.secs)} s).`); }
  catch (e) { msg($("wzWaterMsg"), e.message, true); }
}
async function wzHand() {
  const ml = +$("wzMl").value || null;
  try { await api("/api/watered", { ml }); wzSoakCountdown("Hand watering logged."); }
  catch (e) { msg($("wzWaterMsg"), e.message, true); }
}
const BASE_NAMES = { water: "In water", dry_soil: "Dry soil", air: "Clean and dry", wet_soil: "Watered soil" };
async function refreshBaselines() {
  BASE = await api("/api/baselines");
  const c = (LIVE && LIVE.calib) || { air: 640, water: 0 };
  const show = (kind, el) => {
    const r = BASE.latest[kind];
    $(el).textContent = r ? fmt(r.value) : "–";
    const env = r && r.hum != null ? ` · ${fmt(r.hum)} % hum.` : "";
    $(el + "Sub").textContent = r ? (kind === "water" || kind === "air" ? fmtDate(r.ts) : `${fmt(soilPct(r.value, c))} % moisture${env}`) : "not recorded";
  };
  show("water", "bWater"); show("dry_soil", "bDry"); show("air", "bAir"); show("wet_soil", "bWet");
  const sg = BASE.suggest_dry, ctrl = LIVE && LIVE.controller;
  $("suggestRow").hidden = !(sg && ctrl && Math.abs(sg - ctrl.dry) >= 5);
  if (sg && ctrl) $("suggestText").textContent = `From your baselines, water when the reading passes ${sg} ("Dry at" is now ${ctrl.dry}).`;
  const tb = document.querySelector("#baseTable tbody");
  tb.innerHTML = BASE.history.length ? "" : `<tr><td colspan="6" class="hint">Nothing recorded yet.</td></tr>`;
  for (const r of BASE.history.slice().reverse()) {
    const tr = document.createElement("tr");
    tr.innerHTML = `<td>${fmtDate(r.ts)}</td><td>${BASE_NAMES[r.kind] || r.kind}</td><td class="num">${fmt(r.value)}</td>
      <td class="num">${r.kind === "water" || r.kind === "air" ? "" : fmt(soilPct(r.value, c)) + " %"}</td><td class="num">${fmt(r.temp, 1)}</td><td class="num">${r.hum != null ? fmt(r.hum) + " %" : "–"}</td>`;
    tb.appendChild(tr);
  }
  renderWizardSteps();
}
function fillCal() {
  if (!LIVE) return;
  const c = LIVE.calib;
  $("sAir").value = c.air; $("sWater").value = c.water; $("sWet").value = c.wet_target; $("sDrySoil").value = c.dry_soil; $("sWetSoil").value = c.wet_soil;
}
async function saveCal() {
  try {
    await api("/api/settings", { air: +$("sAir").value, water: +$("sWater").value, wet_target: +$("sWet").value,
      dry_soil: +$("sDrySoil").value || 0, wet_soil: +$("sWetSoil").value || 0 });
    msg($("calMsg"), "Saved."); refreshLive();
  } catch (e) { msg($("calMsg"), e.message, true); }
}

// ------------------------------------------------------------------ pump: hold forward / backward
let holding = null, holdTimer = null, holdT0 = 0, holdShow = null;
async function holdTick() {
  try { await api("/api/pump/hold", { dir: holding.dir }); }
  catch (e) { msg($("pumpMsg"), e.message, true); stopHold(); }
}
function startHold(btn) {
  if (holding) return;
  holding = { dir: +btn.dataset.dir, btn };
  holdT0 = Date.now();
  btn.classList.add("on");
  btn.querySelector("span").textContent = "Pumping… let go to stop";
  $("holdResult").hidden = true;
  holdTick();
  holdTimer = setInterval(holdTick, 250);
  const flow = LIVE && LIVE.flow;
  holdShow = setInterval(() => {
    const s = (Date.now() - holdT0) / 1000;
    $("holdLive").textContent = `${holding.dir < 0 ? "Backward" : "Forward"} ${s.toFixed(1)} s` + (flow ? ` (about ${fmt(s * flow.ml_per_s)} mL)` : "");
  }, 100);
}
async function stopHold() {
  if (!holding) return;
  const h = holding, t0 = holdT0, secs = (Date.now() - holdT0) / 1000;
  holding = null;
  clearInterval(holdTimer); clearInterval(holdShow);
  h.btn.classList.remove("on");
  h.btn.querySelector("span").textContent = h.dir < 0 ? "Hold: backward" : "Hold: forward";
  try { await api("/api/pump/stop", {}); } catch (e) { msg($("pumpMsg"), e.message, true); }
  $("holdLive").textContent = `${h.dir < 0 ? "Backward" : "Forward"}: ${secs.toFixed(1)} s`;
  if (h.dir > 0 && secs >= 1.5) {
    let best = secs;                                   // the board's own timing is better: wait for it to be logged
    for (let i = 0; i < 5; i++) {
      await new Promise((r) => setTimeout(r, 900));
      const j = await api("/api/live").catch(() => null);
      const w = j && j.last_watering;
      if (w && w.src === "H" && w.dir > 0 && w.ts_end >= t0 / 1000 - 5 && !j.sim) { best = w.dur_s; break; }
    }
    $("hrSecs").textContent = best.toFixed(1);
    $("hrSecs").dataset.secs = best;
    $("hrMl").value = "";
    $("holdResult").hidden = false;
  }
}
function setupPump() {
  for (const b of [$("holdF"), $("holdB")]) {
    b.addEventListener("pointerdown", (e) => { e.preventDefault(); b.setPointerCapture(e.pointerId); startHold(b); });
    for (const ev of ["pointerup", "pointercancel", "lostpointercapture"]) b.addEventListener(ev, stopHold);
    b.addEventListener("keydown", (e) => { if ((e.key === " " || e.key === "Enter") && !e.repeat) { e.preventDefault(); startHold(b); } });
    b.addEventListener("keyup", (e) => { if (e.key === " " || e.key === "Enter") stopHold(); });
    b.addEventListener("blur", stopHold);
  }
  window.addEventListener("blur", stopHold);
  document.addEventListener("visibilitychange", () => { if (document.hidden) stopHold(); });
  $("hrSave").onclick = async () => {
    const ml = +$("hrMl").value, secs = +$("hrSecs").dataset.secs;
    if (!(ml > 0)) return msg($("pumpMsg"), "Type how many mL came out.", true);
    try { await api("/api/flow/add", { secs, ml, jug_run: true }); $("holdResult").hidden = true; msg($("pumpMsg"), "Saved as a calibration."); refreshFlow(); refreshLive(); }
    catch (e) { msg($("pumpMsg"), e.message, true); }
  };
  $("hrClose").onclick = () => { $("holdResult").hidden = true; };
  $("run").onclick = async () => {
    const d = +$("runDir").value;
    try { await api("/api/pump/run", { seconds: +$("runSecs").value, dir: d }); msg($("pumpMsg"), `Running ${$("runSecs").value} s ${d < 0 ? "backward" : "forward"}…`); }
    catch (e) { msg($("pumpMsg"), e.message, true); }
  };
  $("volRun").onclick = async () => {
    try { const r = await api("/api/pump/volume", { ml: +$("volMl").value }); msg($("pumpMsg"), `Pumping ${$("volMl").value} mL (${fmt(r.secs)} s)…`); }
    catch (e) { msg($("pumpMsg"), e.message, true); }
  };
  $("volMl").oninput = volHint;
  $("stop").onclick = async () => { try { await api("/api/pump/stop", {}); msg($("pumpMsg"), "Stopped."); } catch (e) { msg($("pumpMsg"), e.message, true); } };
  $("reset").onclick = async () => { try { await api("/api/reset", {}); msg($("pumpMsg"), "Cleared. Automatic watering will try again."); } catch (e) { msg($("pumpMsg"), e.message, true); } };
}
function volHint() {
  const flow = LIVE && LIVE.flow, ml = +$("volMl").value;
  $("volRun").disabled = !flow;
  $("volHint").textContent = !flow ? "calibrate the pump first (right)" : ml > 0 ? `about ${dur(ml / flow.ml_per_s / 3600)} at ${fmt(flow.ml_per_min)} mL/min` : "";
}

// ------------------------------------------------------------------ pump: flow calibration
let fcT0 = null, fcTick = null;
async function refreshFlow() {
  const j = await api("/api/flow");
  if (document.activeElement !== $("cSpeed")) $("cSpeed").value = j.speed;
  const f = j.flow, box = $("fcRate");
  if (!f) box.innerHTML = "Not calibrated yet.";
  else {
    let h = `<b>${fmt(f.ml_per_min)} mL/min</b> (${fmt(f.ml_per_s, 2)} mL/s), from ${f.n} run${f.n === 1 ? "" : "s"}`;
    if (f.spread_pct != null && f.spread_pct > 15) h += `<br><span class="bad">These runs disagree by up to ${fmt(f.spread_pct)} %: delete any that look wrong.</span>`;
    if (f.speed && f.speed !== j.speed) h += `<br><span class="bad">Made at pump speed ${f.speed}; the speed is now ${j.speed}, so redo it.</span>`;
    box.innerHTML = h;
  }
  const tb = document.querySelector("#fcTable tbody");
  tb.innerHTML = j.points.length ? "" : `<tr><td colspan="6" class="hint">No runs yet.</td></tr>`;
  for (const p of j.points.slice().reverse()) {
    const tr = document.createElement("tr");
    tr.innerHTML = `<td>${fmtDate(p.ts)}</td><td class="num">${fmt(p.secs, 1)} s</td><td class="num">${fmt(p.ml)} mL</td>
      <td class="num">${fmt(p.ml / p.secs * 60)} mL/min</td><td class="num">${p.speed ?? "–"}</td><td><button class="ghost x">Delete</button></td>`;
    tr.querySelector("button").onclick = async () => { await fetch(`/api/flow/${p.id}`, { method: "DELETE" }); refreshFlow(); refreshLive(); };
    tb.appendChild(tr);
  }
  volHint();
}
function fcButtons(running) {
  $("fcStart").disabled = running; $("fcReached").disabled = !running; $("fcStop").disabled = !running;
}
async function fcStart() {
  try {
    await api("/api/flow/start", {});
    fcT0 = Date.now(); fcButtons(true); $("fcManual").hidden = true;
    msg($("fcMsg"), `Pumping… click “Reached ${$("fcTarget").value} mL” when the water gets to the mark.`);
    fcTick = setInterval(() => { $("fcTimer").textContent = ((Date.now() - fcT0) / 1000).toFixed(1) + " s"; }, 100);
  } catch (e) { msg($("fcMsg"), e.message, true); }
}
async function fcEnd(ml) {
  clearInterval(fcTick); fcButtons(false);
  try {
    const r = await api("/api/flow/stop", ml ? { ml } : {});
    $("fcTimer").textContent = fmt(r.secs, 1) + " s";
    if (ml) { msg($("fcMsg"), `Saved: ${ml} mL in ${fmt(r.secs, 1)} s.`); refreshFlow(); refreshLive(); }
    else { $("fcSecs").textContent = fmt(r.secs, 1); $("fcSecs").dataset.secs = r.secs; $("fcMl").value = ""; $("fcManual").hidden = false; msg($("fcMsg"), "Stopped. How much is in the jug?"); }
  } catch (e) { msg($("fcMsg"), e.message, true); }
}

// ------------------------------------------------------------------ plant: planter, watering plan, controller
let PLANT = null;
async function loadPlant() {
  const j = await api("/api/settings"), s = j.settings;
  PLANT = s;
  $("pName").value = s.plant.name; $("pDiam").value = s.plant.diameter_cm || ""; $("pHeight").value = s.plant.height_cm || "";
  $("pSoil").value = s.plant.soil_l || ""; $("pSoil").dataset.typed = "";
  calcVol();
  document.querySelectorAll("input[name=pmode]").forEach((r) => { r.checked = r.value === s.plan.mode; });
  $("planMl").value = s.plan.water_ml || ""; $("planEvery").value = s.plan.every_days;
  fillCtrl(s.controller);
  planUi();
  if (LIVE) renderPlanNext(LIVE);
}
function cylL() {
  const d = +$("pDiam").value, h = +$("pHeight").value;
  return d > 0 && h > 0 ? Math.PI * (d / 2) ** 2 * h / 1000 : 0;
}
function calcVol() {
  const v = cylL();
  $("pVol").textContent = v ? `${v.toFixed(2)} L` : ($("pSoil").value ? `${(+$("pSoil").value).toFixed(2)} L` : "–");
  if (v && !$("pSoil").dataset.typed) $("pSoil").value = v.toFixed(2);
  planUi();
}
function soilL() { return +$("pSoil").value || cylL() || 0; }
function defaultPlan(soil) {
  if (!soil) return null;
  return { water_ml: Math.max(20, Math.round(0.2 * soil * 1000 / 10) * 10), every_days: 7 };
}
function planUi() {
  const mode = (document.querySelector("input[name=pmode]:checked") || {}).value;
  $("planEveryL").hidden = !(mode === "schedule" || mode === "both");
  const caps = LIVE && LIVE.caps;
  document.querySelectorAll("input[name=pmode]").forEach((r) => {
    const noSched = caps && !caps.schedule && (r.value === "schedule" || r.value === "both");
    r.disabled = !!noSched;
    r.parentElement.title = noSched ? "Update the plant waterer's program (Setup tab) to water on a schedule" : "";
  });
  const flow = LIVE && LIVE.flow, ml = +$("planMl").value;
  if (!flow) $("planSecs").innerHTML = "The pump isn't calibrated yet, so it runs for the <b>pump time</b> under More watering settings. Calibrate it on the Pump tab to water by the mL.";
  else if (ml > 0) {
    const secs = ml / flow.ml_per_s, max = (caps && caps.run_max_s) || 900;
    $("planSecs").innerHTML = `= ${dur(secs / 3600)} of pumping at ${fmt(flow.ml_per_min)} mL/min.` + (secs > max ? ` <span class="bad">That's longer than this board's ${fmt(max / 60)}-minute limit.</span>` : "");
  } else $("planSecs").textContent = "";
  const d = defaultPlan(soilL()), box = $("planDefault");
  if (d) {
    box.innerHTML = `<span>Starting point for this pot: <b>${d.water_ml} mL once a week</b> (about 20 % of its ${soilL().toFixed(1)} L of soil). Adjust from how the plant does.</span><button class="ghost" id="useDefault">Use it</button>`;
    $("useDefault").onclick = () => { $("planMl").value = d.water_ml; $("planEvery").value = d.every_days; planUi(); msg($("planMsg"), "Filled in: click Save plan."); };
  } else box.innerHTML = `<span>Enter the planter size to get a starting point for the volume.</span>`;
}
function renderPlanNext(j) {
  const s = j.status, p = j.plan;
  if (!s || p.mode === "off") { $("planNext").textContent = ""; return; }
  const nx = nextWatering(j);
  $("planNext").textContent = `Now: ${planText(p, j.controller, j.flow)}. Next watering ${nx.text}${nx.sub ? ` (${nx.sub})` : ""}.`;
}
async function savePlant() {
  const body = { name: $("pName").value, diameter_cm: +$("pDiam").value || 0, height_cm: +$("pHeight").value || 0 };
  if ($("pSoil").dataset.typed || !cylL()) body.soil_l = +$("pSoil").value || 0;
  try { const j = await api("/api/plant", body); $("pSoil").value = j.plant.soil_l || ""; $("pSoil").dataset.typed = ""; calcVol(); msg($("plantMsg"), `Saved: ${fmt(j.plant.soil_l, 2)} L of soil.`); }
  catch (e) { msg($("plantMsg"), e.message, true); }
}
async function savePlan() {
  const mode = (document.querySelector("input[name=pmode]:checked") || {}).value || "sensor";
  try {
    const j = await api("/api/plan", { mode, water_ml: +$("planMl").value || 0, every_days: +$("planEvery").value || 7 });
    fillCtrl(j.controller);
    msg($("planMsg"), "Saved and sent to the plant waterer.");
    refreshLive();
  } catch (e) { msg($("planMsg"), e.message, true); }
}
function fillCtrl(c) {
  $("cDry").value = c.dry; $("cHold").value = c.hold_min; $("cPump").value = c.pump_s; $("cSoak").value = c.soak_min;
  $("cTemp").value = c.max_temp; $("cTries").value = c.max_tries;
}
async function saveCtrl() {
  const controller = { dry: +$("cDry").value, hold_min: +$("cHold").value, pump_s: +$("cPump").value, soak_min: +$("cSoak").value,
    max_temp: +$("cTemp").value, max_tries: +$("cTries").value };
  try { const j = await api("/api/settings", { controller }); fillCtrl(j.settings.controller); msg($("ctrlMsg"), "Saved; sent to the plant waterer."); }
  catch (e) { msg($("ctrlMsg"), e.message, true); }
}

// ------------------------------------------------------------------ model: plant health
let HEALTH = null;
const dark = () => window.matchMedia("(prefers-color-scheme: dark)").matches;
// health score 1-5: one hue, light -> dark (validated as an ordinal ramp on the page's light and dark panels)
const RAMP = () => (dark() ? ["#1757ac", "#257de0", "#519ced", "#84b9f3", "#b6d5f8"] : ["#84b9f3", "#519ced", "#257de0", "#1b64be", "#0f4a96"]);
const rampScale = () => RAMP().map((c, i) => [i / 4, c]);
const HELPS = () => (dark() ? "#338ced" : "#257de0"), HURTS = () => (dark() ? "#eb6263" : "#ec4647");
const PUNIT = { freq_week: "/week", ml_watering: " mL", ml_l_week: " mL/L/wk", soil_l: " L", temp: " °C", hum: " %", moist: " %", wet_moist: " %", doy: "" };
const PDIG = { freq_week: 1, ml_watering: 0, ml_l_week: 0, soil_l: 2, temp: 1, hum: 0, moist: 0, wet_moist: 0, doy: 0 };
const pval = (k, v) => (v == null ? "–" : k === "doy" ? new Date(2025, 0, Math.round(v)).toLocaleDateString([], { month: "short", day: "numeric" }) : fmt(v, PDIG[k]) + PUNIT[k]);

function hFeatures(base, over) {                     // predictor values, keeping water per litre consistent
  const f = Object.assign({}, base, over || {});
  const soil = f.soil_l || (HEALTH && HEALTH.plant.soil_l);
  if (soil && f.freq_week != null && f.ml_watering != null && over && ("freq_week" in over || "ml_watering" in over)) f.ml_l_week = f.freq_week * f.ml_watering / soil;
  return f;
}
function hZ(m, f) {
  return m.cols.map((c, j) => {
    let v;
    if (c === "season_sin" || c === "season_cos") { const a = 2 * Math.PI * (f.doy || 1) / 365.25; v = c === "season_sin" ? Math.sin(a) : Math.cos(a); }
    else v = f[c] == null ? m.fill[j] : f[c];
    return (v - m.mu[j]) / m.sd[j];
  });
}
function hPredict(m, f) { const z = hZ(m, f); return m.b0 + z.reduce((a, v, j) => a + v * m.w[j], 0); }
function hBand(m, f) {
  const z = hZ(m, f), ps = m.boot.map((w) => m.b0 + z.reduce((a, v, j) => a + v * w[j], 0)).sort((a, b) => a - b);
  const q = (p) => ps[Math.min(ps.length - 1, Math.max(0, Math.round(p * (ps.length - 1))))];
  return [q(0.1), q(0.9)];
}
function hRange(k) {
  const vals = HEALTH.rows.map((r) => r[k]).filter((v) => v != null);
  if (!vals.length) return null;
  const lo = Math.min(...vals), hi = Math.max(...vals), pad = (hi - lo) * 0.1 || Math.abs(hi) * 0.1 || 1;
  return [Math.max(0, lo - pad), hi + pad];
}
async function refreshHealth() {
  if (TAB !== "model") return;
  HEALTH = await api("/api/health");
  const H = HEALTH, m = H.model;
  document.querySelectorAll("#hLook, .hLook2").forEach((el) => { el.textContent = (H.now && H.now.span_days) ? Math.round(H.now.span_days) : 14; });
  $("hSummary").textContent = m.ok
    ? `${m.n} records · fit: ${m.strength} (on records it hadn't seen it explains ${fmt(Math.max(0, m.loo_r2) * 100)} % of the ups and downs)`
    : m.message;
  // recommendations
  const box = $("hRecs");
  box.innerHTML = "";
  const kinds = { todo: "To do", model: "From your data", rule: "Rule of thumb" };
  for (const r of H.recs) {
    const d = document.createElement("div");
    d.className = "rec " + r.kind;
    d.innerHTML = `<span class="kind">${kinds[r.kind] || r.kind}</span><b></b><p></p>`;
    d.querySelector("b").textContent = r.title;
    d.querySelector("p").textContent = r.text;
    if (r.action) {
      const b = document.createElement("button");
      b.textContent = "Use this plan";
      b.onclick = async () => {
        const plan = Object.assign({}, H.plan);
        if (r.action.water_ml) plan.water_ml = r.action.water_ml;
        if (r.action.every_days) { plan.every_days = r.action.every_days; if (plan.mode === "sensor" || plan.mode === "off") plan.mode = "both"; }
        if (!confirm(`Set the watering plan to: ${planText(plan, LIVE.controller, LIVE.flow)}?` + (plan.mode !== H.plan.mode ? "\n\nThis turns on the schedule, with the soil sensor still watering early if it gets dry." : ""))) return;
        try { await api("/api/plan", plan); refreshLive(); refreshHealth(); } catch (e) { alert(e.message); }
      };
      d.appendChild(b);
    } else if (r.tab) {
      const b = document.createElement("button");
      b.className = "ghost"; b.textContent = "Go there"; b.onclick = () => showTab(r.tab);
      d.appendChild(b);
    }
    box.appendChild(d);
  }
  // predictors table
  const eff = {}; (m.effects || []).forEach((e) => { eff[e.key] = e; });
  const tb = document.querySelector("#hPred tbody");
  tb.innerHTML = "";
  for (const p of H.predictors) {
    const e = eff[p.key], tr = document.createElement("tr");
    let effect = `<span class="hint">${!m.ok ? "needs " + m.need + " records" : p.key === "doy" ? "needs 3 months of records" : "hasn't varied enough yet"}</span>`, range = "", corr = "";
    if (e && e.season) {
      effect = `up to ±${fmt(e.per_sd, 2)} through the year, best around ${pval("doy", e.best_doy)}`;
      range = `±${fmt(e.lo, 2)} to ±${fmt(e.hi, 2)}`;
    } else if (e) {
      const dir = e.per_step >= 0 ? "up" : "down";
      const step = `${e.step}${PUNIT[p.key]}`;
      effect = `<span class="eff"><i class="${dir}">${dir === "up" ? "helps" : "hurts"}</i> ${e.per_step >= 0 ? "+" : "−"}${fmt(Math.abs(e.per_step), 2)} per +${step.trim()}</span>`;
      const k = e.step / e.sd;
      range = `${fmt(e.lo * k, 2)} to ${fmt(e.hi * k, 2)}`;
      corr = e.corr == null ? "" : fmt(e.corr, 2);
    }
    tr.innerHTML = `<td>${p.label}</td><td class="num">${pval(p.key, H.now[p.key])}</td><td>${effect}</td><td class="num">${range}</td><td class="num">${corr}</td><td>${p.actionable ? "yes" : ""}</td>`;
    tb.appendChild(tr);
  }
  // selectors
  const avail = H.predictors.filter((p) => p.key !== "doy" && H.rows.some((r) => r[p.key] != null));
  const fillSel = (id, def) => {
    const sel = $(id), keep = sel.value;
    sel.innerHTML = avail.map((p) => `<option value="${p.key}">${p.label}</option>`).join("") + (id === "hwX" ? `<option value="doy">Time of year</option>` : "");
    sel.value = [...sel.options].some((o) => o.value === keep) ? keep : def;
  };
  fillSel("hmX", "freq_week"); fillSel("hmY", "ml_watering"); fillSel("hwX", "ml_watering");
  if (!$("hmY").value && avail[1]) $("hmY").value = avail[1].key;
  const pick = $("splomPick");
  if (!pick.dataset.done || pick.dataset.keys !== avail.map((p) => p.key).join()) {
    const def = ["freq_week", "ml_watering", "temp", "hum"];
    pick.innerHTML = avail.map((p) => `<label class="check"><input type="checkbox" value="${p.key}" ${def.includes(p.key) ? "checked" : ""}> ${p.label}</label>`).join("");
    pick.dataset.done = "1"; pick.dataset.keys = avail.map((p) => p.key).join();
    pick.querySelectorAll("input").forEach((i) => i.onchange = () => {
      const on = pick.querySelectorAll("input:checked");
      if (on.length > 4) { i.checked = false; return; }
      hSplom();
    });
  }
  hTime(); hEffects(); hMap(); hWhat(); hSplom(); hPar(); hTable();
}
const hLabel = (k) => (HEALTH.predictors.find((p) => p.key === k) || { label: k === "doy" ? "Time of year" : k }).label;
function hScoreMarker(rows, extra) {
  return Object.assign({ color: rows.map((r) => r.score), colorscale: rampScale(), cmin: 1, cmax: 5, size: 11,
    line: { color: css("--panel"), width: 2 }, colorbar: { title: { text: "health" }, thickness: 10, tickvals: [1, 2, 3, 4, 5] } }, extra || {});
}
function hText(rows) { return rows.map((r) => `${fmtDate(r.ts)}: ${r.score} ${SCORE[Math.round(r.score)]}`); }

function hTime() {
  const H = HEALTH, R = H.rows;
  if (!R.length) return empty("hTime", "No responses yet: score the plant on the Plant tab.");
  const unit = H.water_unit === "mL" ? "mL" : "s";
  stacked("hTime", [
    { title: "health (1–5)", weight: 1.4, axis: { range: [0.6, 5.4], tickvals: [1, 2, 3, 4, 5] },
      traces: [{ x: R.map((r) => toDate(r.ts)), y: R.map((r) => r.score), mode: "lines+markers", line: { color: css("--soft"), width: 1.5 },
        marker: hScoreMarker(R, { showscale: false }), text: hText(R), hovertemplate: "%{text}<extra></extra>" }] },
    { title: `water per day (${unit})`, traces: [{ type: "bar", x: H.water_days.map((d) => d.day), y: H.water_days.map((d) => d.amount),
      marker: { color: css("--s1") }, hovertemplate: `%{x}: %{y:.0f} ${unit}<extra></extra>` }] },
  ], { hovermode: "closest", bargap: 0.25 });
}
function hEffects() {
  const m = HEALTH.model;
  if (!m.ok) return empty("hEffects", m.message);
  const E = m.effects.slice().reverse();
  const tr = (want, name, color) => {
    const e = E.filter((x) => (x.season ? want === "season" : (want === "up" ? x.per_sd >= 0 : x.per_sd < 0) && want !== "season"));
    return { type: "scatter", mode: "markers", name, y: e.map((x) => x.label), x: e.map((x) => x.per_sd),
      error_x: { type: "data", symmetric: false, array: e.map((x) => Math.max(0, x.hi - x.per_sd)), arrayminus: e.map((x) => Math.max(0, x.per_sd - x.lo)), color, thickness: 2, width: 0 },
      marker: { color, size: 11, line: { color: css("--panel"), width: 2 } },
      hovertemplate: e.map((x) => `${x.label}: ${x.season ? "±" : x.per_sd >= 0 ? "+" : ""}%{x:.2f} for a typical change<br>80 % range ${fmt(x.lo, 2)} to ${fmt(x.hi, 2)}<extra>${name}</extra>`) };
  };
  plot("hEffects", [tr("up", "helps", HELPS()), tr("down", "hurts", HURTS()), tr("season", "varies through the year", css("--soft"))].filter((t) => t.y.length),
    { margin: { l: 210, r: 20, t: 10, b: 70 }, showlegend: true, legend: { orientation: "h", y: -0.2 },
      xaxis: { title: "change in health score for a typical change (1 SD)", gridcolor: css("--grid"), zeroline: true, zerolinecolor: css("--soft"), zerolinewidth: 1 },
      yaxis: { automargin: true } });
}
function hMap() {
  const H = HEALTH, m = H.model, kx = $("hmX").value, ky = $("hmY").value;
  if (!kx || !ky) return empty("hMap", "Needs two predictors with data.");
  const R = H.rows.filter((r) => r[kx] != null && r[ky] != null);
  if (!R.length) return empty("hMap", "No records with both of these yet.");
  const data = [];
  if (m.ok && m.cols.includes(kx) && m.cols.includes(ky) && kx !== ky) {
    const rx = hRange(kx), ry = hRange(ky), N = 30;
    const xs = Array.from({ length: N }, (_, i) => rx[0] + (rx[1] - rx[0]) * i / (N - 1));
    const ys = Array.from({ length: N }, (_, i) => ry[0] + (ry[1] - ry[0]) * i / (N - 1));
    const z = ys.map((y) => xs.map((x) => Math.max(1, Math.min(5, hPredict(m, hFeatures(H.now, { [kx]: x, [ky]: y }))))));
    data.push({ type: "heatmap", x: xs, y: ys, z, zmin: 1, zmax: 5, colorscale: rampScale(), opacity: 0.55, showscale: false, zsmooth: "best",
      hovertemplate: `${hLabel(kx)} %{x:.1f}<br>${hLabel(ky)} %{y:.1f}<br>predicted health %{z:.1f}<extra></extra>` });
  }
  data.push({ type: "scatter", mode: "markers", x: R.map((r) => r[kx]), y: R.map((r) => r[ky]), marker: hScoreMarker(R),
    text: R.map((r) => `${fmtDate(r.ts)}: ${r.score} ${SCORE[Math.round(r.score)]}${r.note ? " · " + r.note : ""}`), hovertemplate: "%{text}<extra></extra>" });
  plot("hMap", data, { margin: { l: 60, r: 20, t: 10, b: 50 }, showlegend: false,
    xaxis: { title: hLabel(kx), gridcolor: css("--grid") }, yaxis: { title: hLabel(ky), gridcolor: css("--grid") } });
}
function hWhat() {
  const H = HEALTH, m = H.model, k = $("hwX").value;
  if (!m.ok) return empty("hWhat", m.message);
  if (k === "doy" && !m.cols.includes("season_sin")) return empty("hWhat", "Time of year needs records spanning 3 months.");
  if (k !== "doy" && !m.cols.includes(k)) return empty("hWhat", `${hLabel(k)} hasn't varied enough to estimate yet.`);
  const r = k === "doy" ? [1, 365] : hRange(k), N = 40;
  const xs = Array.from({ length: N }, (_, i) => r[0] + (r[1] - r[0]) * i / (N - 1));
  const c15 = (v) => Math.max(1, Math.min(5, v));
  const ys = xs.map((x) => c15(hPredict(m, hFeatures(H.now, { [k]: x }))));
  const bands = xs.map((x) => hBand(m, hFeatures(H.now, { [k]: x })).map(c15));
  const R = H.rows.filter((row) => row[k] != null);
  plot("hWhat", [
    { x: xs.concat(xs.slice().reverse()), y: bands.map((b) => b[1]).concat(bands.map((b) => b[0]).reverse()), fill: "toself", fillcolor: css("--tint"),
      line: { width: 0 }, hoverinfo: "skip", name: "80 % range" },
    { x: xs, y: ys, mode: "lines", line: { color: css("--s1"), width: 2 }, name: "predicted", hovertemplate: `${hLabel(k)} %{x:.1f}: predicted %{y:.2f}<extra></extra>` },
    { x: R.map((row) => row[k]), y: R.map((row) => row.score), mode: "markers", marker: hScoreMarker(R, { showscale: false, size: 9 }), text: hText(R), hovertemplate: "%{text}<extra></extra>", name: "your records" },
  ], { margin: { l: 56, r: 20, t: 30, b: 50 }, showlegend: false,
    title: { text: `What if only ${hLabel(k).toLowerCase()} changed`, font: { size: 13 } },
    xaxis: { title: k === "doy" ? "day of year" : hLabel(k), gridcolor: css("--grid") }, yaxis: { title: "health (1–5)", range: [0.6, 5.4], gridcolor: css("--grid") } });
}
function hSplom() {
  const H = HEALTH, keys = [...document.querySelectorAll("#splomPick input:checked")].map((i) => i.value);
  const R = H.rows;
  if (R.length < 2 || keys.length < 2) return empty("hSplom", R.length < 2 ? "Needs at least two records." : "Pick at least two predictors.");
  const layout = { margin: { l: 70, r: 20, t: 10, b: 60 }, showlegend: false, dragmode: "select", hovermode: "closest" };
  keys.forEach((k, i) => {
    const ax = i === 0 ? "" : String(i + 1);
    layout["xaxis" + ax] = { gridcolor: css("--grid"), zeroline: false, title: { text: hLabel(k), font: { size: 11 } } };
    layout["yaxis" + ax] = { gridcolor: css("--grid"), zeroline: false, title: { text: hLabel(k), font: { size: 11 } } };
  });
  plot("hSplom", [{ type: "splom", dimensions: keys.map((k) => ({ label: hLabel(k), values: R.map((r) => r[k]) })),
    showupperhalf: false, diagonal: { visible: false }, text: hText(R),
    marker: hScoreMarker(R, { size: 9, line: { color: css("--panel"), width: 1 } }), hovertemplate: "%{text}<br>%{xaxis.title.text}: %{x:.1f}<br>%{yaxis.title.text}: %{y:.1f}<extra></extra>" }], layout);
}
function hPar() {
  const H = HEALTH, R = H.rows;
  if (R.length < 2) return empty("hPar", "Needs at least two records.");
  const keys = H.predictors.filter((p) => p.key !== "doy" && R.every((r) => r[p.key] != null) &&
    Math.max(...R.map((r) => r[p.key])) > Math.min(...R.map((r) => r[p.key]))).map((p) => p.key);   // a constant axis only pinches the lines
  const dims = keys.map((k) => ({ label: hLabel(k), values: R.map((r) => r[k]) }));
  dims.push({ label: "Health", values: R.map((r) => r.score), range: [1, 5], tickvals: [1, 2, 3, 4, 5] });
  plot("hPar", [{ type: "parcoords", dimensions: dims, line: { color: R.map((r) => r.score), colorscale: rampScale(), cmin: 1, cmax: 5, showscale: false },
    labelfont: { size: 11 }, tickfont: { size: 10 }, rangefont: { size: 9 } }], { margin: { l: 70, r: 70, t: 40, b: 20 } });
}
function hTable() {
  const H = HEALTH, keys = H.predictors.map((p) => p.key);
  document.querySelector("#hData thead").innerHTML = `<tr><th>When</th><th>Score</th>${H.predictors.map((p) => `<th class="num">${p.label}</th>`).join("")}</tr>`;
  const tb = document.querySelector("#hData tbody");
  tb.innerHTML = H.rows.length ? "" : `<tr><td colspan="${keys.length + 2}" class="hint">No records yet.</td></tr>`;
  for (const r of H.rows.slice().reverse()) {
    const tr = document.createElement("tr");
    tr.innerHTML = `<td>${fmtDate(r.ts)}</td><td>${r.score}</td>${keys.map((k) => `<td class="num">${pval(k, r[k])}</td>`).join("")}`;
    tb.appendChild(tr);
  }
}
function refreshDry() { refreshModel(); refreshCorr(); refreshAdjustments(); }

// ------------------------------------------------------------------ setup: Wi-Fi, notifications, background, connection, data
async function loadSetup() {
  const j = await api("/api/settings"), s = j.settings;
  $("sHost").value = s.device_host; $("sKey").value = s.api_key; $("sAutoFind").checked = s.auto_find;
  $("sNotify").checked = s.desktop_notify; $("sRemind").value = s.response_reminder_days; $("sOffline").value = s.offline_alert_min;
  $("sCheck").value = s.check_min; $("sDrop").value = s.min_drop;
  $("sKeep").value = s.retention_days; $("sLook").value = s.lookback_days; $("sRefit").value = s.refit_hours; $("sEval").value = s.eval_days;
  $("sAutoApply").checked = s.auto_apply;
  $("simBox").hidden = !j.sim;
  renderFirmware();
  if (LIVE) renderWifiBox(LIVE);
  for (const id of ["connMsg", "notifyMsg", "dataMsg", "scanMsg", "fwMsg", "bgMsg"]) msg($(id), "");
  api("/api/wifi/networks").then((n) => {
    $("wcList").innerHTML = n.networks.map((x) => `<option value="${x.ssid.replace(/"/g, "&quot;")}">${x.band === "5" ? "5 GHz: won't work" : "2.4 GHz"}</option>`).join("");
  }).catch(() => {});
  refreshBackground();
}
function renderWifiBox(j) {
  const s = j.status;
  $("wifiNow").innerHTML = j.connected && s && s.wifi
    ? `It's on <b></b>${s.rssi != null ? ` (signal ${s.rssi} dBm)` : ""}.` : j.setup_ap ? "It's waiting for Wi-Fi (setup mode): use the box above." : "Not connected right now.";
  const b = $("wifiNow").querySelector("b"); if (b) b.textContent = s.wifi;
  const n = j.wifi_note;
  $("wcNote").hidden = !n;
  if (n) { $("wcNote").textContent = n.text; $("wcNote").className = "note" + (n.ok === false ? " bad" : ""); }
  if (j.caps && !j.caps.wifi_change) {
    $("wcSend").disabled = !j.setup_ap;
    $("wcMsg").textContent = j.setup_ap ? "" : "This needs the newer plant waterer program: update it below first.";
  } else $("wcSend").disabled = false;
}
async function wifiChange() {
  const ssid = $("wcSsid").value.trim(), password = $("wcPass").value;
  if (!ssid) return msg($("wcMsg"), "Type the Wi-Fi name.", true);
  if (/[\s_-]5\s*g(hz)?$/i.test(ssid) && !confirm(`"${ssid}" looks like a 5 GHz network, which the plant waterer can't use. Send it anyway?`)) return;
  $("wcSend").disabled = true;
  msg($("wcMsg"), "Sending…");
  try { await api("/api/wifi/change", { ssid, password }); $("wcPass").value = ""; msg($("wcMsg"), ""); refreshLive(); }
  catch (e) { msg($("wcMsg"), e.message, true); }
  finally { $("wcSend").disabled = false; }
}
async function saveSome(body, el) {
  try { await api("/api/settings", body); msg(el, "Saved."); refreshLive(); } catch (e) { msg(el, e.message, true); }
}
async function refreshBackground() {
  let st;
  try { st = await api("/api/background"); } catch (e) { $("bgState").textContent = e.message; return; }
  $("bgOn").checked = st.on;
  $("bgOn").disabled = !st.supported || (LIVE && LIVE.sim);
  let t;
  if (LIVE && LIVE.sim) t = "Not available in simulator mode.";
  else if (!st.supported) t = "This computer has no way to run it in the background (it needs systemd on Linux, or a Mac).";
  else if (!st.on) t = "Off: the app runs only while its window (terminal) is open.";
  else if (st.this_is_background) t = "On: this is the background copy. It starts by itself when you log in.";
  else t = "On. The background copy takes over as soon as this copy stops: close the terminal window, or click the button.";
  $("bgState").textContent = t;
  $("bgHand").hidden = !(st.on && !st.this_is_background);
}
async function setBackground() {
  const on = $("bgOn").checked;
  if (!on && LIVE && LIVE.background_proc &&
      !confirm("Turn off the background app?\n\nThis copy stops now. To open the app again later, run it from its folder (bash run.sh, or Plant Waterer.command on a Mac).")) {
    $("bgOn").checked = true; return;
  }
  msg($("bgMsg"), on ? "Setting it up…" : "Turning it off…");
  try { await api("/api/background", { on }); msg($("bgMsg"), on ? "Done: it now starts when you log in." : "Done: it no longer runs in the background."); }
  catch (e) { msg($("bgMsg"), e.message, true); }
  refreshBackground();
}
async function handOver() {
  try { await api("/api/background/handover", {}); msg($("bgMsg"), "Handing over: this page reconnects in a few seconds, and you can close the terminal."); }
  catch (e) { msg($("bgMsg"), e.message, true); }
}


// ------------------------------------------------------------------ start
function refreshAll() { refreshLive().then(() => onTab(TAB)); }

function wire() {
  for (const b of document.querySelectorAll(".tabs button")) b.onclick = () => showTab(b.dataset.tab);
  document.addEventListener("click", (e) => { const g = e.target.closest("[data-go]"); if (g) showTab(g.dataset.go); });
  window.addEventListener("hashchange", () => showTab(location.hash.slice(1)));
  document.querySelectorAll(".respbox").forEach(mountResp);
  // home
  $("homeWater").onclick = async () => {
    const p = LIVE && LIVE.plan, f = LIVE && LIVE.flow;
    try {
      if (p && p.water_ml && f) { const r = await api("/api/pump/volume", { ml: p.water_ml }); msg($("homeMsg"), `Watering ${p.water_ml} mL (${fmt(r.secs)} s)…`); }
      else { await api("/api/pump/run", { seconds: LIVE.controller.pump_s, dir: 1 }); msg($("homeMsg"), `Watering for ${LIVE.controller.pump_s} s…`); }
    } catch (e) { msg($("homeMsg"), e.message, true); }
  };
  for (const b of document.querySelectorAll("#range button")) b.onclick = () => {
    document.querySelectorAll("#range button").forEach((x) => x.classList.toggle("on", x === b)); histHours = +b.dataset.h; refreshHistory(); };
  // calibrate
  document.querySelectorAll("#wzSteps button").forEach((b) => b.onclick = () => { wz = +b.dataset.step; clearInterval(wzTimer); wzTimer = null; $("wzRecord").textContent = "Record (10 s)"; $("wzRecord").classList.remove("ready"); renderWizard(); });
  $("wzBack").onclick = () => { if (wz > 0) { wz--; renderWizard(); } };
  $("wzNext").onclick = () => { if (wz < WZ.length - 1) { wz++; renderWizard(); } else { msg($("wzResult"), "Calibration done. You can redo any step at any time."); } };
  $("wzRecord").onclick = wzRecord;
  $("wzPump").onclick = wzPump;
  $("wzHand").onclick = wzHand;
  $("saveCal").onclick = saveCal;
  $("useSuggest").onclick = async () => {
    const v = BASE && BASE.suggest_dry; if (!v) return;
    try { await api("/api/settings", { controller: { dry: v } }); msg($("calMsg"), `"Dry at" set to ${v}.`); await refreshLive(); refreshBaselines(); }
    catch (e) { msg($("calMsg"), e.message, true); }
  };
  $("stToggle").onclick = stToggle;
  $("stClear").onclick = () => { $("stBody").innerHTML = ""; stRows.length = 0; };
  $("stCopy").onclick = async () => {
    const text = ["time\tsoil_raw\tsoil_avg\tmoisture\ttemp_C\thumidity\tstate\trssi", ...stRows].join("\n");
    try { await navigator.clipboard.writeText(text); $("stCopy").textContent = "Copied"; setTimeout(() => { $("stCopy").textContent = "Copy"; }, 1500); } catch (e) { /* clipboard blocked */ }
  };
  // pump
  setupPump();
  $("fcTarget").oninput = () => { const t = `Reached ${$("fcTarget").value || "?"} mL`; $("fcReached").textContent = t; $("fcReachedLbl").textContent = t; };
  $("fcStart").onclick = fcStart;
  $("fcReached").onclick = () => fcEnd(+$("fcTarget").value);
  $("fcStop").onclick = () => fcEnd(null);
  $("fcSaveManual").onclick = async () => {
    const ml = +$("fcMl").value, secs = +$("fcSecs").dataset.secs;
    if (!(ml > 0)) return msg($("fcMsg"), "Type how many mL are in the jug.", true);
    try { await api("/api/flow/add", { secs, ml }); $("fcManual").hidden = true; msg($("fcMsg"), `Saved: ${ml} mL in ${fmt(secs, 1)} s.`); refreshFlow(); refreshLive(); }
    catch (e) { msg($("fcMsg"), e.message, true); }
  };
  $("saveSpeed").onclick = async () => {
    try { await api("/api/settings", { controller: { speed: +$("cSpeed").value } }); msg($("speedMsg"), "Saved."); refreshFlow(); }
    catch (e) { msg($("speedMsg"), e.message, true); }
  };
  // plant
  for (const id of ["pDiam", "pHeight"]) $(id).oninput = () => { $("pSoil").dataset.typed = ""; calcVol(); };
  $("pSoil").oninput = () => { $("pSoil").dataset.typed = "1"; $("pVol").textContent = $("pSoil").value ? `${(+$("pSoil").value).toFixed(2)} L` : "–"; planUi(); };
  $("savePlant").onclick = savePlant;
  document.querySelectorAll("input[name=pmode]").forEach((r) => r.onchange = planUi);
  $("planMl").oninput = planUi;
  $("savePlan").onclick = savePlan;
  $("saveCtrl").onclick = saveCtrl;
  $("handWater").onclick = async () => {
    const ml = +$("handMl").value || null;
    try { await api("/api/watered", { ml }); $("handMl").value = ""; msg($("handMsg"), "Logged."); refreshLive(); }
    catch (e) { msg($("handMsg"), e.message, true); }
  };
  // model
  for (const id of ["hmX", "hmY"]) $(id).onchange = hMap;
  $("hwX").onchange = hWhat;
  $("dryDetails").ontoggle = () => { if ($("dryDetails").open) refreshDry(); };
  $("fApply").onclick = applyFeedback;
  $("refit").onclick = async () => { $("refit").disabled = true; try { await api("/api/model/refit", {}); await refreshModel(); } finally { $("refit").disabled = false; } };
  $("applyRec").onclick = async () => {
    try { const j = await api("/api/model/apply", {}); refreshAdjustments(); refreshModel();
      msg($("fMsg"), j.applied.length ? "Suggestion applied." : "Already matches the suggestion."); }
    catch (e) { msg($("fMsg"), e.message, true); }
  };
  for (const b of document.querySelectorAll("#corrRange button")) b.onclick = () => {
    document.querySelectorAll("#corrRange button").forEach((x) => x.classList.toggle("on", x === b)); corrDays = +b.dataset.d; refreshCorr(); };
  // setup
  $("setupFind").onclick = setupFind;
  $("wSend").onclick = sendWifi;
  $("setupAuto").onclick = setupAuto;
  $("wCancel").onclick = setupCancel;
  $("wNet").onchange = () => { $("wOtherL").hidden = $("wNet").value !== ""; };
  $("wShow").onchange = () => { $("wPass").type = $("wShow").checked ? "text" : "password"; };
  $("wcShow").onchange = () => { $("wcPass").type = $("wcShow").checked ? "text" : "password"; };
  $("wcSend").onclick = wifiChange;
  $("scan").onclick = scanNet;
  $("fwUpdate").onclick = updateFirmware;
  $("saveConn").onclick = () => saveSome({ device_host: $("sHost").value.trim(), api_key: $("sKey").value, auto_find: $("sAutoFind").checked }, $("connMsg"));
  $("saveNotify").onclick = () => saveSome({ desktop_notify: $("sNotify").checked, response_reminder_days: +$("sRemind").value,
    offline_alert_min: +$("sOffline").value, check_min: +$("sCheck").value, min_drop: +$("sDrop").value }, $("notifyMsg"));
  $("sNotify").onchange = () => saveSome({ desktop_notify: $("sNotify").checked }, $("notifyMsg"));
  $("saveData").onclick = () => saveSome({ retention_days: +$("sKeep").value, lookback_days: +$("sLook").value, refit_hours: +$("sRefit").value,
    eval_days: +$("sEval").value, auto_apply: $("sAutoApply").checked }, $("dataMsg"));
  $("bgOn").onchange = setBackground;
  $("bgHand").onclick = handOver;
  $("wifiForget").onclick = async () => {
    if (!confirm("Wipe the Wi-Fi saved on the plant waterer?\n\nIt restarts with the blue light blinking. Then click \"Set up its Wi-Fi\" on this tab (or join \"Plant-Waterer-Setup\" on a phone) and pick a network.")) return;
    try { await api("/api/wifi/forget", {}); msg($("wcMsg"), "Done. The plant waterer is restarting into setup mode (blue light blinks)."); }
    catch (e) { msg($("wcMsg"), e.message, true); }
  };
  $("browserNotify").onclick = async () => {
    if (!window.Notification) return msg($("notifyMsg"), "This browser has no notifications.", true);
    const p = await Notification.requestPermission();
    msg($("notifyMsg"), p === "granted" ? "Browser notifications on." : "Browser notifications are blocked.", p !== "granted");
  };
  $("simEmpty").onchange = async (e) => { await api("/api/sim/empty", { on: e.target.checked }); };
  window.matchMedia("(prefers-color-scheme: dark)").addEventListener("change", () => onTab(TAB));
}

wire();
showTab(location.hash.slice(1) || "home");
refreshLive();
setTimeout(() => { booted = true; }, 4000);   // don't pop up old alerts on page load
setInterval(refreshLive, 2000);
setInterval(() => { if (TAB === "home") refreshHistory(); }, 30000);
setInterval(() => { if (TAB === "model") refreshHealth(); }, 60000);
setInterval(() => { if (TAB === "model" && $("dryDetails").open) refreshDry(); }, 60000);
