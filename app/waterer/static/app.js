// Plant Waterer app (ESP32): one page, six tabs
"use strict";

const $ = (id) => document.getElementById(id);
const css = (name) => getComputedStyle(document.documentElement).getPropertyValue(name).trim();
let LIVE = null;           // last /api/live answer
let histHours = 168;
let yScale = localStorage.getItem("yscale") || "full";
const seenAlerts = new Set();

async function api(path, body) {
  const opt = body === undefined ? {} : { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) };
  const r = await fetch(path, opt);
  const j = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(j.error || j.detail || r.statusText);
  return j;
}

const msgTimers = new Map();
function msg(el, text, err) {
  clearTimeout(msgTimers.get(el));
  if (text && el && el.id === "reconnectMsg") { lastMsgAt = Date.now(); msgTimers.set(el, setTimeout(() => { el.textContent = ""; }, 30000)); }
  el.textContent = text || ""; el.classList.toggle("err", !!err);
}
const fmt = (v, d = 0) => (v === null || v === undefined || Number.isNaN(v)) ? "–" : Number(v).toFixed(d);
const fmtTime = (ts) => new Date(ts * 1000).toLocaleString([], { weekday: "short", hour: "2-digit", minute: "2-digit" });
const esc = (t) => String(t).replace(/[&<>"]/g, (ch) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", "\"": "&quot;" })[ch]);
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
function updatePlant(s, c, ctrl, alerts, stale) {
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
  if (stale) { mood = "No news: not connected"; face = "meh"; warn = true; }
  else if (s.pumping && s.pump_dir > 0) { mood = "Drinking…"; face = "open"; }
  else if (s.pumping) { mood = "Pulling water back"; face = "meh"; }
  else if (s.state === "lockout") { mood = "Still dry after watering: see Status"; face = "sad"; sad = true; }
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

// ------------------------------------------------------------------ Status (Home): every problem, as "do this" then "why"
const LIGHT = { off: "off", slow: "blinking slowly (once a second)", fast: "flashing fast (about 3 times a second)" };
function sxItem(level, title, doText, why, buttons) {
  const div = document.createElement("div");
  div.className = "sx " + level;
  div.innerHTML = `<span class="sxicon" aria-hidden="true"></span><div class="sxbody"><b></b><p class="do"></p>${why ? '<p class="why"><b>Why:</b> <span></span></p>' : ""}<div class="row tight"></div></div>`;
  div.querySelector("b").textContent = title;
  div.querySelector(".do").textContent = doText;
  if (why) div.querySelector(".why span").textContent = why;
  const row = div.querySelector(".row");
  for (const [label, fn, ghost] of buttons || []) {
    const btn = document.createElement("button");
    btn.textContent = label;
    if (ghost) btn.className = "ghost";
    btn.onclick = async () => { btn.disabled = true; try { await fn(btn); } finally { btn.disabled = false; } };
    row.appendChild(btn);
  }
  if (!row.children.length) row.remove();
  return div;
}
function splitWhy(text) {
  const i = text.indexOf("\nWhy: ");
  return i < 0 ? [text, ""] : [text.slice(0, i), text.slice(i + 6)];
}
const ago = (secs) => secs == null ? "never" : secs < 90 ? `${Math.round(secs)} s ago` : secs < 5400 ? `${Math.round(secs / 60)} min ago` : secs < 172800 ? `${Math.round(secs / 3600)} h ago` : `${Math.round(secs / 86400)} days ago`;
function isStale(j) { return !j.sim && (!j.connected || (j.last_ok_s != null && j.last_ok_s > 20)); }

async function resumeWatering() {
  try { await api("/api/reset", {}); msg($("reconnectMsg"), "Resumed: it checks the soil again now, and waters if it's dry."); refreshLive(); }
  catch (e) { msg($("reconnectMsg"), e.message, true); }
}
// the Connect box: Wi-Fi name, password, one button. The server finds it, gives it the Wi-Fi (setup mode) or moves it
// to another one, or says the one most likely problem (never a list). Once handed over, the password leaves the page:
// the app keeps it safely on this computer (keychain, keyring or a private file) once it's seen working.
const savedPw = (name) => !!(LIVE && (LIVE.wifi_saved || []).includes((name || "").trim()));
function pwHint() { $("wPass").placeholder = savedPw($("wName").value) ? "saved: leave empty to use it" : ""; }
async function connect() {
  const el = $("wcheckMsg"), b = $("connectBtn"), name = $("wName");
  if (b.disabled) return;
  const ssid = name.value.trim(), password = $("wPass").value;
  if (is5g(ssid) && b.dataset.warned !== ssid) {          // a second click sends it anyway
    b.dataset.warned = ssid;
    const t = twin24(ssid, [...$("wNames").options].map((o) => ({ ssid: o.value })));
    if (t) { name.value = t; name.dataset.touched = "1"; }
    return msg(el, `“${ssid}” is a 5 GHz name: the plant waterer can only join 2.4 GHz. ` +
      (t ? `I changed it to “${t}”: click Connect.` : "Type the 2.4 GHz name (often ending in 2G), or click Connect again to use it anyway."), true);
  }
  if (password && !ssid) return msg(el, "Type the Wi-Fi name too.", true);
  $("wifiResults").replaceChildren();
  b.disabled = true;
  msg(el, ssid && (password || savedPw(ssid)) ? "Connecting (up to a minute; if it's waiting for Wi-Fi, this computer's internet pauses for about 20 s)…"
    : "Looking for it (up to 30 s)…");
  try {
    const r = await api("/api/connect", { ssid, password });
    if (r.problem) { msg(el, ""); $("wifiResults").replaceChildren(sxItem("bad", r.problem.title, r.problem.do, r.problem.why)); }
    else {
      msg(el, r.text || "", !r.ok && !r.need);
      if (r.need) (ssid ? $("wPass") : name).focus();
      if (r.sent || r.moving) {                 // handed over: off the page (kept safely once it works)
        $("wPass").value = ""; $("wShow").checked = false; $("wPass").type = "password";
      }
    }
  } catch (e) { msg(el, e.message, true); }
  finally { b.disabled = false; refreshLive(); }
}
function goConnect() { showTab("setup"); $("wifiCard").scrollIntoView({ block: "start" }); connect(); }
function goPlan() { showTab("pump"); $("planCard").scrollIntoView({ block: "start" }); }
function goToday() { showTab("home"); $("todayCard").scrollIntoView({ block: "center" }); }

let lastStatusKey = null, lastMsgAt = 0;
function renderStatus(j) {
  const box = $("sxItems"), conn = $("sxConn"), items = [];
  const s = j.status, stale = isStale(j), alerts = j.alerts || [];
  const board = "ESP32";
  // the connection line
  if (j.sim) conn.innerHTML = `<b class="good">Simulator running</b>: pretend readings, nothing real is pumped.`;
  else if (!stale) conn.innerHTML = `<b class="good">Connected</b> to the ${board} at <span class="mono"></span> · last reading ${ago(j.last_ok_s)}` +
    (s && s.rssi != null ? ` · Wi-Fi ${s.rssi > -60 ? "strong" : s.rssi > -70 ? "good" : s.rssi > -80 ? "weak" : "poor"}` : "");
  else conn.innerHTML = `<b class="bad">Not connected</b>${j.host ? ` (address <span class="mono"></span>)` : ""} · last reading ${ago(j.last_ok_s)}` +
    (j.finding ? " · looking for it…" : "");
  const m = conn.querySelector(".mono"); if (m) m.textContent = j.host || "";
  conn.className = "sxconn " + (stale ? "bad" : "ok");

  // 0. replacing a program with the Wi-Fi password built in (once, by itself)
  if (j.unbaking) items.push(sxItem("info", "Removing your Wi-Fi password from its program",
    "Nothing to do: it restarts and shows up again within a minute or two.",
    "Its program was put on by USB with your Wi-Fi password built into it, where no wipe can reach. The app is putting its own copy on instead (no password inside), once."));
  // 1. connection problems first: nothing else can be fixed from here until it's back
  if (stale && !j.unbaking) {
    if (j.wifi_sent) items.push(sxItem("info", `Joining “${j.wifi_sent.ssid}”`,
      "Nothing to do: it shows up here within a minute.",
      "It just got your Wi-Fi details and is restarting to join."));
    else if (j.setup_ap) items.push(sxItem("bad", "It's waiting for Wi-Fi",
      "On the Setup tab, type your Wi-Fi name and password, then click Connect.",
      "Its blue light blinks slowly when it can't join a Wi-Fi it knows: new router, changed password, or wiped.",
      [["Open Setup", () => showTab("setup")]]));
    else if (!j.configured) items.push(sxItem("bad", "Not connected yet",
      "Plug in its power, wait one minute, then click Connect.",
      "The app hasn't found a plant waterer on this network yet. A new one needs your Wi-Fi details once: Connect asks for them.",
      [["Connect", goConnect]]));
    else items.push(sxItem("bad", "Can't reach the plant waterer",
      "Check it has power (12 V adapter, or USB while testing), then click Connect.",
      `No answer for ${ago(j.last_ok_s).replace(" ago", "")}${j.error ? ` (${j.error})` : ""}. It keeps watering on its own meanwhile; the readings on the Dashboard are greyed because they're from before it dropped off.`,
      [["Connect", goConnect]]));
  }
  // 2. what the board is doing that needs a person
  const shown = new Set();
  if (!stale && s && s.state === "lockout") {
    shown.add("lockout");
    const tries = j.controller.max_tries;
    items.push(sxItem("bad", "Watering paused: the soil stayed dry",
      "Check the water container has water and its black stopper is in, the tube's end is in the pot and the soil sensor is in the soil. Then click Resume watering.",
      `It watered ${tries} time${tries === 1 ? "" : "s"} in a row and the soil sensor still read dry, so it paused instead of pumping more; ` +
      `that's why its blue light is ${LIGHT.fast}. Testing with the sensor out of the soil? Click Set the plan to Off instead: then it can't pause, or water by itself.`,
      [["Resume watering", resumeWatering], ["Set the plan to Off", async () => { await api("/api/settings", { plan: { mode: "off" } }); await resumeWatering(); }, true]]));
  }
  // 3. the app's own alerts (each message is "do this\nWhy: …")
  for (const a of alerts) {
    if (shown.has(a.kind) || (a.kind === "lockout" && !stale && s && s.state !== "lockout")) continue;
    if (a.kind === "offline" && stale) continue;            // already said above
    const [doText, why] = splitWhy(a.message);
    const dismiss = ["Dismiss", async () => { await api("/api/alerts/ack", { id: a.id }); refreshLive(); }, true];
    const extra = a.kind === "lockout" ? [["Resume watering", resumeWatering]] : a.kind === "offline" ? [["Connect", goConnect]] :
      a.kind === "reminder" ? [["Score it now", goToday]] : a.kind === "no_wetting" ? [["Open Pump", () => showTab("pump")]] : [];
    const it = sxItem(a.kind === "reminder" ? "info" : "warn", a.title, doText, why, [...extra, dismiss]);
    const n = a.count || 1;
    it.querySelector(".sxbody").insertAdjacentHTML("beforeend", `<span class="when">First seen ${fmtDate(a.ts)}`
      + (n > 1 && a.last_ts ? ` · ${n} times, last ${fmtDate(a.last_ts)}` : "") + "</span>");
    items.push(it);
    if (!seenAlerts.has(a.id)) {
      seenAlerts.add(a.id);
      if (window.Notification && Notification.permission === "granted" && booted) new Notification(a.title, { body: doText });
    }
  }
  // 4. things worth knowing, not problems
  if (!stale && j.controller && !j.controller.auto && j.plan.mode !== "off") items.push(sxItem("info", "Automatic watering is off",
    "Turn it on: choose a plan under Watering plan, on 3 Pump, and click Save plan.", "It waters only when you press a button until then.", [["Go to the plan", goPlan, true]]));
  if (!stale && j.caps && !j.caps.schedule && j.fw_update) items.push(sxItem("info", "A newer plant waterer program is ready",
    "Click Update on the Setup tab (about a minute, over Wi-Fi).", "It adds schedules and Wi-Fi changes from the app.", [["Open Setup", () => showTab("setup"), true]]));
  if (!items.length) items.push(sxItem("good", "All good",
    s && s.state === "soak" ? "Nothing to do: it just watered and is letting it soak in." : "Nothing to do.",
    `Its blue light should be ${LIGHT.off}. ` + (j.plan && j.plan.mode === "off" ? "The watering plan is Off, so it waters only when you tell it." : "It waters by itself following your plan.")));
  const key = items.map((it) => it.querySelector("b").textContent).join("|");
  if (key !== lastStatusKey && lastStatusKey !== null && Date.now() - lastMsgAt > 3000) msg($("reconnectMsg"), "");
  lastStatusKey = key;
  box.replaceChildren(...items);
  $("statusCard").classList.toggle("bad", items.some((it) => it.classList.contains("bad")));
}
let booted = false;

// ------------------------------------------------------------------ first-time Wi-Fi setup
const SRC = { A: "automatic", S: "schedule", H: "hold button", M: "timed run", U: "by hand" };
// 5 GHz names, and the 2.4 GHz twin of a network ("Home_5G" here → "Home_2G" or "Home" in the list)
const is5g = (n) => /(^|[\s_-])5\s*g(hz)?$/i.test(n || "");
const wifiBase = (n) => (n || "").toLowerCase().replace(/[\s_-]*(2\.4|2|5)\s*g(hz)?$/, "").trim();
const twin24 = (name, nets) => { if (!name) return null; const t = nets.find((n) => wifiBase(n.ssid) === wifiBase(name) && !is5g(n.ssid)); return t ? t.ssid : null; };
let HOSTNETS = [], HOSTCUR = null, hostNetsAt = 0, wipedAt = 0;
async function fetchHostNets(rescan) {     // the 2.4 GHz networks this computer hears (Linux), and the one it's on
  if (Date.now() - hostNetsAt < (rescan ? 10000 : 20000)) return;
  hostNetsAt = Date.now();
  try { const n = await api(`/api/wifi/networks${rescan ? "?rescan=1" : ""}`); HOSTNETS = n.networks.filter((x) => x.band === "2.4"); HOSTCUR = n.current; }
  catch { return; }
  if (LIVE) renderSetup(LIVE);
}
function renderSetup(j) {
  const ok = j.sim || j.connected, s = j.status || {}, aw = j.auto_wifi || {};
  $("connOk").hidden = !ok;
  $("setupSteps").hidden = ok;
  if (ok) $("wifiResults").replaceChildren();
  $("wCancel").hidden = !aw.active;
  const sent = j.wifi_sent, st = $("setupStatus");
  st.textContent = !ok && sent ? `Sent: it's joining “${sent.ssid}” and shows up here within a minute.` :
    !ok && j.setup_fail ? j.setup_fail : !ok && j.finding ? "Looking for it on your network…" : "";
  st.hidden = !st.textContent;
  // the list under the name: what this computer hears (its own router's 2.4 GHz name first), what the plant
  // waterer heard (setup mode), and what it's on while connected
  fetchHostNets();
  const heard = HOSTNETS.map((n) => n.ssid), mine = twin24(HOSTCUR, HOSTNETS);
  const names = [...new Set([mine, ok ? s.wifi : null, ...heard, ...((j.setup_ap || {}).networks || []).map((n) => n.ssid)]
    .filter((n) => n && !is5g(n)))];
  const dl = $("wNames"), want = names.join("\n");
  if (dl.dataset.list !== want) {
    dl.replaceChildren(...names.map((n) => new Option(n, n)));
    dl.dataset.list = want;
  }
  // the name shows the network it's on while connected; otherwise it's empty until they pick or type one
  const name = $("wName");
  if (!name.dataset.touched) {
    const now = ok && !j.sim && s.wifi && Date.now() - wipedAt > 120000 ? s.wifi : "";
    if (name.value !== now) name.value = now;
  }
  pwHint();
}
async function setupCancel() {
  msg($("wcheckMsg"), "Putting this computer back on its Wi-Fi…");
  try { await api("/api/setup/leave", {}); msg($("wcheckMsg"), ""); refreshLive(); }
  catch (e) { msg($("wcheckMsg"), e.message, true); }
}
// ------------------------------------------------------------------ sensor test (serial-monitor style)
let stTimer = null, stSoil = [];
const stRows = [];
function checkSensors(st, c) {
  const out = [];
  const raw = st.soil_raw;
  stSoil.push(raw); if (stSoil.length > 10) stSoil.shift();
  const spread = stSoil.length >= 5 ? Math.max(...stSoil) - Math.min(...stSoil) : 0;
  const soilPin = "D34", dhtPin = "D4";
  if (raw == null) out.push(["bad", "Soil sensor", `No reading from ${soilPin}.`]);
  else if (raw <= 5) out.push(["warn", "Soil sensor", `Reads ${raw}. In water that's normal for this sensor. Out of water, the yellow signal wire to ${soilPin} is loose, or the sensor has no power (red on +, black on −).`]);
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
      "<code>bash upload-sketch.sh</code> (build deck Step 13). After that, updates work from here.";
    b.disabled = true;
  } else {
    $("fwText").innerHTML = `On the board: <b>${fwName(f.board)}</b>. Comes with this app: <b>${fwName(f.bundled)}</b>` +
      (f.newer ? ": a newer version." : ": already up to date.");
    b.disabled = false;
    b.textContent = f.newer ? "Update the plant waterer" : f.baked ? "Reinstall it" : "Send it again";
    if (f.baked && !f.newer) $("fwText").innerHTML += " It was installed by USB with your Wi-Fi details built in: reinstall it from here to remove them.";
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

// ------------------------------------------------------------------ tabs
const TABS = ["home", "setup", "calibrate", "pump", "model"];   // "home" is the Dashboard (it took in the old Data tab)
const START_HASH = location.hash.slice(1);   // a tab named in the address wins over opening Setup
let TAB = null;
function showTab(t) {
  if (!TABS.includes(t)) t = "home";              // old #data links land on the Dashboard too
  const changed = t !== TAB;
  TAB = t;
  for (const b of document.querySelectorAll(".tabs button")) b.setAttribute("aria-selected", String(b.dataset.tab === t));
  for (const s of document.querySelectorAll("section.tab")) s.hidden = s.id !== "tab-" + t;
  if (location.hash !== "#" + t) history.replaceState(null, "", "#" + t);
  if (window.setClimate) window.setClimate(t);          // each page has its own climate (climates.js)
  if (changed) { onTab(t); window.scrollTo({ top: 0 }); }
}
function onTab(t) {
  if (t === "home") refreshHistory();
  if (t === "calibrate") { refreshBaselines(); fillCal(); renderWizard(); loadPlant(); refreshFlow(); }
  if (t === "pump") loadPlant();
  if (t === "model") { refreshHealth(); mpLoad(); }
  if (t === "setup") { loadSetup(); appVersion(false); }
}

// ------------------------------------------------------------------ live
async function refreshLive() {
  let j;
  try { j = await api("/api/live"); } catch (e) { if (!QUIT) appDown(); return; }
  if (QUIT) { QUIT = false; $("quitDone").hidden = true; }           // opened again
  const first = !LIVE;
  if (LIVE && LIVE.app_version && j.app_version && j.app_version !== LIVE.app_version) { location.reload(); return; }   // updated: load the new page
  LIVE = j;
  renderSetup(j);
  renderCalibCopy(j);
  $("bgBadge").hidden = !j.background_proc;
  const conn = $("conn");
  conn.textContent = j.connected ? (j.sim ? "Simulator running" : "ESP32 connected") : (j.error || "not connected");
  conn.className = "pill " + (j.connected ? "ok" : "bad");
  conn.title = j.error || "";
  const offline = isStale(j);
  if (!j.sim && !j.connected) { conn.textContent = j.setup_ap ? "waiting for Wi-Fi" : "not connected"; }
  else if (offline) { conn.textContent = "no news for " + ago(j.last_ok_s).replace(" ago", ""); conn.className = "pill bad"; }
  const sb = document.querySelector('.tabs button[data-tab="setup"]');
  sb.innerHTML = '<span class="num">1</span> Setup' + (offline ? '<span class="dot" title="not connected"></span>' : "");
  document.querySelector(".hero").classList.toggle("stale", offline);
  if (first && offline && !START_HASH) showTab("setup");
  else if (first) onTab(TAB);            // the open tab's fields that need this first reading

  const s = j.status, c = j.calib, ctrl = j.controller;
  if (s) {
    $("tSoil").textContent = fmt(soilPct(s.soil, c)) + " %";
    $("tSoilSub").textContent = `reading ${fmt(s.soil)} · dry at ${ctrl.dry}`;
    updatePlant(s, c, ctrl, j.alerts || [], offline);
    const q = s.rssi == null ? null : s.rssi > -60 ? "strong" : s.rssi > -70 ? "good" : s.rssi > -80 ? "weak" : "poor";
    $("tSig").textContent = q ? q[0].toUpperCase() + q.slice(1) : "–";
    $("tSigSub").textContent = s.rssi == null ? "" : `${s.rssi} dBm`;
    $("tTemp").textContent = fmt(s.temp, 1) + " °C";
    $("tHum").textContent = fmt(s.hum, 0) + " %";
    const names = { wet: "Moist", dry_wait: "Dry, waiting", watering: "Watering", soak: "Soaking in", lockout: "Paused" };
    $("tState").textContent = s.pumping ? (s.pump_dir < 0 ? "Pumping back" : "Pumping") : (names[s.state] || s.state);
    $("tStateSub").textContent = offline ? `as of ${ago(j.last_ok_s)}` : s.state === "lockout" ? "soil stayed dry: see Status" :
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
  renderStatus(j);
  renderLastResponse(j);
  renderSetupList(j);
  if (TAB === "calibrate") wizardLive(j);
  if (TAB === "setup") renderWifiBox(j);
  if (TAB === "pump") renderPlanNext(j);
}

function appDown() {
  $("conn").textContent = "app not responding"; $("conn").className = "pill bad";
  $("sxConn").innerHTML = '<b class="bad">This page lost the app</b>';
  $("sxConn").className = "sxconn bad";
  $("statusCard").classList.add("bad");
  $("sxItems").replaceChildren(sxItem("bad", "The app isn't running",
    "Start it again: double-click the Plant Waterer icon (or in its folder run bash run.sh). This page reconnects by itself.",
    "This page is drawn by the app on this computer; it stopped, or the terminal window running it was closed. The plant waterer keeps watering meanwhile."));
  document.querySelector(".hero").classList.add("stale");
}
function amountText(secs, flow) {
  return flow ? `${fmt(secs * flow.ml_per_s)} mL (${fmt(secs)} s)` : `${fmt(secs)} s`;
}
const mlFor = (secs) => { const f = LIVE && LIVE.flow; return f && secs > 0 ? `≈ ${fmt(secs * f.ml_per_s)} mL` : ""; };
const minSec = (secs) => { const t = Math.round(secs), m = Math.floor(t / 60), s = t % 60; return m ? `${m} min${s ? ` ${s} s` : ""}` : `${s} s`; };
function perLitre(f) { return minSec(1000 / f.ml_per_s); }
function secHints() {
  $("cPumpMl").textContent = mlFor(+$("cPump").value);
  const ml = +$("fcTypeMl").value, secs = +$("fcTypeSecs").value;
  $("fcTypeHint").textContent = ml > 0 && secs > 0 ? `= ${(ml / secs * 60).toFixed(1)} mL/min; 1 L in ${minSec(1000 / (ml / secs))}` : "";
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

// ------------------------------------------------------------------ history
// ------------------------------------------------------------------ data: CSV download
const localInput = (t) => { const d = new Date(t * 1000); d.setMinutes(d.getMinutes() - d.getTimezoneOffset()); return d.toISOString().slice(0, 16); };
const fromInput = (v) => (v ? new Date(v).getTime() / 1000 : NaN);   // read as this computer's local time
let exFirst = null;
function exWhat() { return "readings,waterings,scores"; }   // always everything; the Record column tells them apart
function exRange() { return { start: fromInput($("exFrom").value), end: fromInput($("exTo").value) + 59.999 }; }
async function exCount() {
  const { start, end } = exRange(), what = exWhat();
  if (!what) return msg($("exMsg"), "Tick at least one thing to include.", true);
  if (!(end > start)) return msg($("exMsg"), "The end must be after the start.", true);
  try { const r = await api(`/api/export/count?start=${start}&end=${end}&what=${what}`); exFirst = r.first;
    $("exMsg").className = "msg"; $("exMsg").textContent = r.rows ? `${r.rows.toLocaleString()} rows in this range.` : "Nothing saved in this range."; }
  catch (e) { msg($("exMsg"), e.message, true); }
}
function exQuick(h) {
  const now = (LIVE && LIVE.now) || Date.now() / 1000;
  const start = h ? now - h * 3600 : (exFirst || now - 90 * 86400);
  $("exFrom").value = localInput(start); $("exTo").value = localInput(now);
  document.querySelectorAll("#exQuick button").forEach((b) => b.classList.toggle("on", +b.dataset.h === h));
  exCount();
}
async function setupExport() {
  try { const r = await api("/api/export/count?start=0&end=1"); exFirst = r.first; } catch (e) { /* shown on click */ }
  document.querySelectorAll("#exQuick button").forEach((b) => b.onclick = () => exQuick(+b.dataset.h));
  ["exFrom", "exTo"].forEach((id) => $(id).addEventListener("change", () => {
    document.querySelectorAll("#exQuick button").forEach((b) => b.classList.remove("on")); exCount(); }));
  exQuick(168);
  $("exGo").onclick = async () => {
    const { start, end } = exRange(), what = exWhat();
    if (!what) return msg($("exMsg"), "Tick at least one thing to include.", true);
    if (!(end > start)) return msg($("exMsg"), "The end must be after the start.", true);
    const a = document.createElement("a");
    a.href = `/api/export.csv?start=${start}&end=${end}&what=${what}`; a.download = "";
    document.body.appendChild(a); a.click(); a.remove();
    msg($("exMsg"), "Downloading: look in your Downloads folder.");
  };
}

// stretches with no readings: longer than 15 minutes, or 3 times the usual spacing (long views are thinned out)
function findGaps(R, now) {
  if (R.length < 2) return [];
  const steps = [];
  for (let i = 1; i < R.length; i++) steps.push(R[i].ts - R[i - 1].ts);
  const thr = Math.max(15 * 60, 3 * steps.slice().sort((a, b) => a - b)[steps.length >> 1]);
  const gaps = [];
  for (let i = 1; i < R.length; i++) if (R[i].ts - R[i - 1].ts > thr) gaps.push({ a: R[i - 1].ts, b: R[i].ts });
  if (now && now - R[R.length - 1].ts > thr) gaps.push({ a: R[R.length - 1].ts, b: now, open: true });
  return gaps;
}
// an empty point in each gap, so the lines stop there instead of drawing a straight line across it
function withBreaks(R, gaps) {
  const out = [];
  let g = 0;
  for (const r of R) {
    while (g < gaps.length && !gaps[g].open && r.ts >= gaps[g].b) {
      out.push({ ts: (gaps[g].a + gaps[g].b) / 2, soil: null, temp: null, hum: null });
      g++;
    }
    out.push(r);
  }
  return out;
}
const whenShort = (ts) => toDate(ts).toLocaleString([], { weekday: "short", hour: "numeric", minute: "2-digit" });
function gapMarks(gaps, span, shapes, annotations) {
  const keeps = LIVE && LIVE.status && "rd_seq" in LIVE.status;     // its program keeps readings (esp32-2.0)
  for (const g of gaps) {
    shapes.push({ type: "rect", xref: "x", yref: "paper", x0: toDate(g.a), x1: toDate(g.b), y0: 0, y1: 1,
      fillcolor: css("--grid"), opacity: 0.6, line: { width: 0 }, layer: "below" });
    if ((g.b - g.a) / span < 0.06) continue;                       // too narrow to label: the shading says it
    const why = g.open
      ? `No readings since ${whenShort(g.a)}:<br>the plant waterer isn't answering (see Status).`
      : `No readings from ${whenShort(g.a)} to ${whenShort(g.b)}.<br>This app wasn't recording (laptop asleep, logged out<br>or app closed), ` +
        (keeps ? "and the plant waterer had none kept<br>for then (it was off or had restarted)."
               : "and this plant waterer's program<br>keeps none. Update it (1 Setup → Plant waterer<br>program) and it keeps 4 days to fill gaps.");
    annotations.push({ xref: "x", x: toDate((g.a + g.b) / 2), yref: "paper", y: 1, yanchor: "top", showarrow: false,
      text: "no readings ⓘ", font: { size: 10, color: css("--soft") }, hovertext: why,
      hoverlabel: { bgcolor: css("--panel"), bordercolor: css("--line"), font: { color: css("--ink"), size: 12 } } });
  }
}

async function refreshHistory() {
  if (TAB !== "home") return;
  const j = await api(`/api/history?hours=${histHours}`);
  if (!j.readings.length) return empty("histChart", "No readings saved yet.");
  const gaps = findGaps(j.readings, LIVE && LIVE.now);
  const R = withBreaks(j.readings, gaps), x = R.map((r) => toDate(r.ts));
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
  let range = [0, 104];
  if (yScale === "fit") {
    const v = R.map((r) => pct(r.soil)).filter((y) => y != null);
    if (v.length) {
      const lo = Math.min(...v), hi = Math.max(...v), pad = Math.max(1, (hi - lo) * 0.12);
      range = [Math.max(0, lo - pad), Math.min(100, hi + pad) + pad * 0.6];
    }
  }
  const top = range[1] - (range[1] - range[0]) * 0.04;
  soilTr[1].y = fwd.map(() => top);
  if (soilTr[2]) soilTr[2].y = rev.map(() => top - (range[1] - range[0]) * 0.06);
  const inRange = (v) => { const y = pct(v); return y != null && y >= range[0] && y <= range[1]; };
  if (inRange(j.dry)) hline(j.dry, "dry threshold", css("--danger"), "dot");
  if (inRange(j.wet_target)) hline(j.wet_target, "wet target", css("--s1"), "dot");
  const first = j.readings[0].ts, last = gaps.length && gaps[gaps.length - 1].open ? LIVE.now : j.readings[j.readings.length - 1].ts;
  gapMarks(gaps, Math.max(1, last - first), shapes, annotations);
  stacked("histChart", [
    { title: yScale === "fit" ? "moisture % (scaled)" : "moisture %", weight: 2.2, axis: { range }, traces: soilTr },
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
    <div class="row"><button class="save">Save</button><span class="msg"></span></div>`;
  let sel = null;
  const btns = box.querySelectorAll(".scores button"), m = box.querySelector(".msg"), note = box.querySelector("input");
  btns.forEach((b) => b.onclick = () => { sel = +b.dataset.s; btns.forEach((x) => x.classList.toggle("sel", x === b)); msg(m, SCORE_TIP[sel]); });
  box.querySelector(".save").onclick = async () => {
    if (!sel) return msg(m, "Pick a score first: 1 (poor) to 5 (thriving).", true);
    const last = LIVE && LIVE.last_response, since = last ? (LIVE.now - last.ts) / 86400 : null;
    if (since != null && since < 2 && !confirm(`The last score was ${since < 1 ? "today" : "yesterday"}. Save another only if something has clearly changed.\n\nSave this score?`)) return;
    try {
      await api("/api/response", { score: sel, note: note.value });
      msg(m, "Saved. Thank you: the model learns from these.");
      sel = null; note.value = ""; btns.forEach((x) => x.classList.remove("sel"));
      await refreshLive();
    } catch (e) { msg(m, e.message, true); }
  };
}
function renderSetupList(j) {
  const c = j.calib || {}, p = j.plant || {};
  const done = { wifi: j.sim || j.configured && (j.connected || j.last_ok_s != null), sensor: !!(c.dry_soil && c.wet_soil), pump: !!j.flow,
    plan: !!(p.soil_l && (j.plan.water_ml || j.plan.mode === "off")) };
  let n = 0;
  document.querySelectorAll("#setupList li").forEach((li) => { const d = !!done[li.dataset.k]; li.classList.toggle("done", d); n += d; });
  $("setupCount").textContent = n === 4 ? "· all done" : `· ${n} of 4 done`;
}
function renderLastResponse(j) {
  const r = j.last_response, el = $("nextScore");
  const day = (ts) => new Date(ts * 1000).toLocaleDateString([], { weekday: "short", day: "numeric", month: "short" });
  if (!r) { el.innerHTML = "<b>No scores yet.</b> Score it now: How does the plant look today?"; el.className = "nextscore due"; return; }
  const days = (j.now - r.ts) / 86400, when = days < 1 ? "today" : days < 2 ? "yesterday" : `${Math.floor(days)} days ago`;
  const lastTxt = `Last score: <b>${r.score} · ${SCORE[Math.round(r.score)]}</b>, ${when}.`;
  if (days < 2) { el.innerHTML = `${lastTxt} Next: from <b>${day(r.ts + 2 * 86400)}</b>, or sooner if something clearly changes.`; el.className = "nextscore soon"; }
  else if (days < 14) { el.innerHTML = `${lastTxt} Next: <b>any time</b> you see a change, and by <b>${day(r.ts + 14 * 86400)}</b>.`; el.className = "nextscore"; }
  else { el.innerHTML = `${lastTxt} <b>Time for a new score</b>: it's been over 2 weeks.`; el.className = "nextscore due"; }
}
// ------------------------------------------------------------------ calibrate: the four-step baseline wizard
const WZ = [
  { kind: "water", title: "1. In water", text: `<ol><li>Push the sensor into a glass of water <b>up to the line</b> on its side;
    keep the top dry.</li><li>When the reading stops changing, click <b>Record</b>.</li></ol>` },
  { kind: "dry_soil", title: "2. Dry soil", text: `<ol><li>Wipe the sensor dry.</li><li>Push it into <b>dry soil</b> from this
    plant, as deep as it sits in the pot.</li><li>When the reading settles, <b>Record</b>.</li></ol>` },
  { kind: "air", title: "3. Clean and dry", text: `<ol><li>Wipe the sensor clean and dry.</li><li>Hold it in the air by the
    top.</li><li><b>Record</b>.</li></ol>` },
  { kind: "wet_soil", title: "4. Watered soil", text: `<ol><li>Put the sensor back in the pot.</li><li>Water the plant (on the
    left, or by hand).</li><li>Wait about a minute, then <b>Record</b>.</li></ol>
    <p class="hint">Worth recording after other waterings too: the model learns from it.</p>`, water: true },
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
// ---- Model tab -> Model plugin: update it from GitHub, go back, share it, install one someone sent
function mpShow(p) {
  if (!p) return;
  $("mpName").textContent = `${p.name} · version ${p.version}`;
  const from = p.builtin ? "built into the app" : p.origin === "downloaded" ? "downloaded from GitHub" : "installed from a file";
  $("mpText").textContent = `In use: ${p.name}, version ${p.version}, by ${p.author} (${from}). ${p.summary}`;
  $("mpBack").hidden = !p.previous;
  if (p.previous) $("mpBack").textContent = `Go back to ${p.previous.name} ${p.previous.version}`;
}
async function mpLoad() { try { mpShow(await api("/api/model/plugin")); } catch (e) { msg($("mpMsg"), e.message, true); } }
async function mpCheck() {
  msg($("mpMsg"), "Checking GitHub…");
  const r = await api("/api/model/plugin/check", {}).catch((e) => ({ error: e.message }));
  $("mpUpdate").hidden = !r.newer;
  if (r.newer) $("mpUpdate").textContent = `Update the model to ${r.latest}`;
  msg($("mpMsg"), r.error || (r.newer ? `${r.name} ${r.latest} is ready.` : "You have the newest model."), !!r.error);
}
async function mpAfter(p, text) { mpShow(p); msg($("mpMsg"), text); $("mpUpdate").hidden = true; await refreshHealth(); }
async function mpUpdate() {
  msg($("mpMsg"), "Downloading, checking and testing the new model…");
  try { const p = await api("/api/model/plugin/update", {}); await mpAfter(p, `Now using ${p.name} ${p.version}. It learned from your scores again.`); }
  catch (e) { msg($("mpMsg"), e.message, true); }
}
async function mpBack() {
  try { const p = await api("/api/model/plugin/back", {}); await mpAfter(p, `Back to ${p.name} ${p.version}.`); }
  catch (e) { msg($("mpMsg"), e.message, true); }
}
async function mpPropose() {
  let r;
  try { r = await api("/api/model/plugin/propose"); } catch (e) { return msg($("mpMsg2"), e.message, true); }
  let copied = false;
  try { await navigator.clipboard.writeText(r.source); copied = true; } catch (e) { /* not allowed: fall back to Save */ }
  window.open(r.url, "_blank", "noopener");
  msg($("mpMsg2"), r.prefilled ? "GitHub opened with the model filled in: sign in, then Propose new file → Create pull request."
    : copied ? "GitHub opened, and the model's code is copied: paste it into the big box (Ctrl+V or ⌘V), then Propose new file → Create pull request."
    : "GitHub opened, but the code couldn't be copied: click Save the model file, open it, copy everything and paste it into GitHub's big box.", !r.prefilled && !copied);
}
async function mpInstall(file) {
  if (!file) return;
  if (file.size > 200000) return msg($("mpMsg2"), "That file is too big for a model plugin.", true);
  msg($("mpMsg2"), `Checking and testing ${file.name}…`);
  try {
    const p = await api("/api/model/plugin/install", { source: await file.text() });
    msg($("mpMsg2"), "");
    await mpAfter(p, `Now using ${p.name} ${p.version} (from ${file.name}). Go back any time.`);
  } catch (e) { msg($("mpMsg2"), e.message, true); }
  $("mpFile").value = "";
}

// ---- Setup -> This app: check for and install a newer version of the app itself
let APPV = null;
async function appVersion(fresh) {
  try { APPV = await api("/api/app/version" + (fresh ? "?fresh=1" : "")); } catch (e) { if (fresh) msg($("appMsg"), e.message, true); return; }
  const v = APPV;
  $("autoUpd").checked = !!v.auto_update;
  const L = v.auto_last;
  $("autoUpdText").textContent = v.sim ? "Not in the simulator." : !v.auto_update ? "Off: updates only when you click Check for updates."
    : L ? `Last automatic check: ${fmtDate(L.ts)}. ${L.app ? `Updated the app ${L.app}. ` : ""}${L.model ? `Updated the model ${L.model}. ` : ""}${L.error || (!L.app && !L.model ? "Nothing new." : "")}`
    : "On: the first check is about 2 minutes after the app starts.";
  let t = `You have version ${v.current}.`;
  if (v.newer) t += ` Version ${v.latest} is ready.`;
  else if (v.latest) t += " That's the newest.";
  $("appText").textContent = t;
  $("appUpdate").hidden = !v.newer;
  $("appUpdate").textContent = v.newer ? `Update the app to ${v.latest}` : "Update the app";
  const tab = document.querySelector('.tabs button[data-tab="setup"]');
  if (tab) tab.classList.toggle("dot", !!v.newer);
  if (fresh) msg($("appMsg"), v.error || (v.newer ? "" : "No update needed."), !!v.error);
}
async function appUpdate() {
  const b = $("appUpdate"); b.disabled = true; $("appCheck").disabled = true;
  msg($("appMsg"), "Saving a copy of your data, then downloading… (up to a few minutes)");
  let r;
  try { r = await api("/api/app/update", {}); }
  catch (e) { msg($("appMsg"), e.message, true); b.disabled = false; $("appCheck").disabled = false; return; }
  msg($("appMsg"), `Updated to ${r.to}. Your data is untouched. Restarting…`);
  try { await api("/api/app/restart", {}); } catch (e) { /* it may go away before it answers */ }
  const t0 = Date.now();
  await new Promise((res) => setTimeout(res, 3000));
  while (Date.now() - t0 < 120000) {
    try { const j = await fetch("/api/app/version", { cache: "no-store" }).then((x) => x.json()); if (j.current === r.to) { location.reload(); return; } } catch (e) { /* still starting */ }
    await new Promise((res) => setTimeout(res, 1500));
  }
  msg($("appMsg"), "The app hasn't come back by itself. Close it and start it again (bash run.sh): it's already updated.", true);
}

// Sanity checks on the four calibration numbers: the sensor must read clearly lower (wetter) in watered soil than in air.
function calChecks() {
  const L = BASE.latest, v = (k) => (L[k] ? L[k].value : null);
  const air = v("air"), water = v("water"), dry = v("dry_soil"), wet = v("wet_soil"), out = [];
  const span = air != null && water != null ? air - water : null;
  if (span != null && span < 100)
    out.push(["In water and in air read almost the same (" + fmt(water) + " and " + fmt(air) + ")",
      "Check the sensor's wires: red to the + strip (3V3), both blacks to the − strip, yellow to D34 (through the teal jumper). Then record both again.",
      "A working sensor reads several hundred lower in water than in air."]);
  if (air != null && wet != null && (air - wet) < Math.max(40, 0.15 * (span || 0)))
    out.push(["Watered soil reads almost the same as air (" + fmt(wet) + " and " + fmt(air) + ")",
      "Push the sensor in up to the line on its side, press the soil firmly around it, water close to it and wait 5 minutes. Then record Watered soil again.",
      "The sensor only sees water touching its long flat part. Air pockets, or water that hasn't soaked down to it yet, read as dry."]);
  else if (dry != null && wet != null && dry - wet < 20)
    out.push([(wet >= dry ? "Watered soil reads drier than Dry soil (" + fmt(wet) + ", higher than " + fmt(dry) + ")"
                          : "Dry soil and watered soil read almost the same (" + fmt(dry) + " and " + fmt(wet) + ")"),
      "Record Watered soil again 5 minutes after a good watering, with the sensor at the same depth." +
        (wet >= dry ? " If it still reads higher, record Dry soil again once the soil has really dried out." : ""),
      "Wetter soil reads lower. The app sets “Dry at” between the two, so they need a clear gap."]);
  $("calWarn").hidden = !out.length;
  $("calWarn").innerHTML = out.map(([t, d, w]) => `<b>${t}</b><p class="do">${d}</p><p class="why"><b>Why:</b> ${w}</p>`).join("");
}
// where the calibration is kept: this computer, and a copy on the plant waterer (board program 1.7 and later)
function renderCalibCopy(j) {
  const c = j.calib_copy;
  if (!c) return;
  let ok = false, h;
  if (c.note) h = `${c.note.text} It was calibrated ${fmtDate(c.note.ts)}. <span class="soft">Why: the plant waterer keeps a copy, so a new computer doesn't need calibrating again.</span>`;
  if (c.error) h = `<span class="bad">Couldn't copy the calibration to the plant waterer (${esc(c.error)}). The app tries again every minute.</span>`;
  else if (c.on_board === false)
    h = `Saved on this computer only. To keep a copy on the plant waterer too, update its program on <b>1 Setup</b>. <span class="soft">Why: then a new computer, or whoever you give it to, gets this calibration without redoing it.</span>`;
  else if (c.on_board === null)
    h = c.local_ts ? `Saved on this computer. A copy goes onto the plant waterer when it's connected.` : "";
  else if (!c.local_ts && !c.board_ts) h = `When you calibrate, it's saved on this computer and a copy on the plant waterer.`;
  else if (!c.same) h = `Saving a copy on the plant waterer…`;
  else if (!c.note) { ok = true; h = `Saved on this computer and on the plant waterer. <span class="soft">Why: another computer loads it from the board.</span>`; }
  const short = (h || "").replace(/ ?<span class="soft">.*?<\/span>/, "");   // the pump rate's line: the why is already above it, on Your calibration
  for (const [id, t] of [["calCopy", h], ["flowCopy", short]]) { $(id).innerHTML = t || ""; $(id).classList.toggle("ok", ok); $(id).hidden = !t; }
}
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
  calChecks();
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
const holdLive = (btn) => btn.closest(".sl, .card").querySelector(".holdlive");
async function holdTick() {
  try { await api("/api/pump/hold", { dir: holding.dir }); }
  catch (e) { msg(holdLive(holding.btn), e.message, true); stopHold(); }
}
function startHold(btn) {
  if (holding) return;
  holding = { dir: +btn.dataset.dir, btn };
  holdT0 = Date.now();
  btn.classList.add("on");
  btn.querySelector("span").textContent = "Pumping… let go to stop";
  holdTick();
  holdTimer = setInterval(holdTick, 250);
  const flow = LIVE && LIVE.flow, live = holdLive(btn);
  live.classList.remove("bad");
  holdShow = setInterval(() => {
    const s = (Date.now() - holdT0) / 1000;
    live.textContent = `${holding.dir < 0 ? "Backward" : "Forward"} ${s.toFixed(1)} s` + (flow ? ` (about ${fmt(s * flow.ml_per_s)} mL)` : "");
  }, 100);
}
async function stopHold() {
  if (!holding) return;
  const h = holding, secs = (Date.now() - holdT0) / 1000;
  holding = null;
  clearInterval(holdTimer); clearInterval(holdShow);
  h.btn.classList.remove("on");
  h.btn.querySelector("span").textContent = h.btn.dataset.label;
  try { await api("/api/pump/stop", {}); } catch (e) { msg(holdLive(h.btn), e.message, true); return; }
  const flow = LIVE && LIVE.flow;
  holdLive(h.btn).textContent = `${h.dir < 0 ? "Backward" : "Forward"}: ${secs.toFixed(1)} s` + (flow ? ` (about ${fmt(secs * flow.ml_per_s)} mL)` : "");
}
function setupPump() {
  for (const b of document.querySelectorAll("button.hold")) {
    b.addEventListener("pointerdown", (e) => { e.preventDefault(); b.setPointerCapture(e.pointerId); startHold(b); });
    for (const ev of ["pointerup", "pointercancel", "lostpointercapture"]) b.addEventListener(ev, stopHold);
    b.addEventListener("keydown", (e) => { if ((e.key === " " || e.key === "Enter") && !e.repeat) { e.preventDefault(); startHold(b); } });
    b.addEventListener("keyup", (e) => { if (e.key === " " || e.key === "Enter") stopHold(); });
    b.addEventListener("blur", stopHold);
  }
  window.addEventListener("blur", stopHold);
  document.addEventListener("visibilitychange", () => { if (document.hidden) stopHold(); });
  $("stop").onclick = async () => { try { await api("/api/pump/stop", {}); msg($("homeMsg"), "The pump is off."); } catch (e) { msg($("homeMsg"), e.message, true); } };
}

// ------------------------------------------------------------------ pump: flow calibration
let fcT0 = null, fcTick = null;
async function refreshFlow() {
  const j = await api("/api/flow");
  if (document.activeElement !== $("cSpeed")) $("cSpeed").value = j.speed;
  const f = j.flow, box = $("fcRate");
  if (!f) box.innerHTML = "Not calibrated yet.";
  else {
    let h = `<b>${f.ml_per_min.toFixed(1)} mL/min</b> = ${f.ml_per_s.toFixed(2)} mL a second; <b>1 L takes ${perLitre(f)}</b>.<br>` +
      (f.kit ? `This kit's pump: ${fmt(f.kit_ml)} mL in ${fmt(f.kit_secs)} s at full speed.`
             : `From your ${f.n} measurement${f.n === 1 ? "" : "s"}.`);
    if (f.spread_pct != null && f.spread_pct > 15) h += `<br><span class="bad">They disagree by up to ${fmt(f.spread_pct)} %: delete any that look wrong under <b>Your measurements</b>.</span>`;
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
  secHints();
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
  $("planMl").value = s.plan.water_ml || 0; $("planEvery").value = s.plan.every_days;
  fillCtrl(s.controller);
  $("planSuggest").open = !(s.plan.water_ml > 0);   // first time: show the suggestions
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
const PLANT_TYPES = [   // same as health.py PLANT_TYPES: share of the soil volume per watering, and how often
  { name: "Succulents and cacti", share: 0.15, every_days: 14, tip: "let the soil dry out completely between waterings" },
  { name: "Snake plant, ZZ plant", share: 0.15, every_days: 10, tip: "let the top half of the soil dry out" },
  { name: "Most leafy houseplants (pothos, philodendron, monstera, spider plant)", share: 0.20, every_days: 7, tip: "let the top few cm dry out" },
  { name: "Moisture lovers (ferns, peace lily, calathea)", share: 0.10, every_days: 3, tip: "keep it evenly moist, never soggy" },
  { name: "Herbs (basil, mint, parsley)", share: 0.12, every_days: 3, tip: "moist but not wet; more often in summer" },
];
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
  if (!flow) $("planSecs").innerHTML = "No pump rate yet: it runs for the <b>pump time</b> under More watering settings. Set the rate on 2 Calibrate to water by the mL.";
  else if (ml > 0) {
    const secs = ml / flow.ml_per_s, max = (caps && caps.run_max_s) || 900;
    $("planSecs").innerHTML = `= ${dur(secs / 3600)} of pumping at ${fmt(flow.ml_per_min)} mL/min.` + (secs > max ? ` <span class="bad">That's longer than this board's ${fmt(max / 60)}-minute limit.</span>` : "");
  } else $("planSecs").textContent = "";
  const soil = soilL(), box = $("planDefault");
  if (!soil) { box.innerHTML = `<span>Measure the planter on <button class="linkbtn" data-go="calibrate">2 Calibrate</button> to see how much and how often to water different kinds of plant.</span>`; return; }
  const rows = PLANT_TYPES.map((t, i) => {
    const ml = Math.max(10, Math.round(t.share * soil * 1000 / 10) * 10);
    return `<tr><td><b>${t.name}</b><span class="sub">${t.tip}</span></td><td class="num">${ml} mL</td><td class="num">every ${t.every_days} days</td>` +
      `<td><button class="ghost" data-i="${i}" data-ml="${ml}">Use it</button></td></tr>`;
  }).join("");
  box.innerHTML = `<p class="do">For this pot's ${soil.toFixed(1)} L of soil: click <b>Use it</b> on your kind of plant, then <b>Save plan</b>.</p>
    <p class="why"><b>Why:</b> rules of thumb for a pot with a drainage hole; adjust from how the plant does.</p>
    <div class="tablewrap"><table class="ptypes"><thead><tr><th>Kind of plant</th><th class="num">Per watering</th><th class="num">How often</th><th></th></tr></thead><tbody>${rows}</tbody></table></div>`;
  box.querySelectorAll("button[data-i]").forEach((btn) => btn.onclick = () => {
    const t = PLANT_TYPES[+btn.dataset.i];
    $("planMl").value = btn.dataset.ml; $("planEvery").value = t.every_days;
    const cur = (document.querySelector("input[name=pmode]:checked") || {}).value;
    if (!cur || cur === "off") document.querySelector('input[name=pmode][value=schedule]').checked = true;
    planUi();
    msg($("planMsg"), `Filled in for ${t.name.split(" (")[0].toLowerCase()}: check it, then click Save plan.`);
  });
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
  secHints();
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
    if (r.why) d.querySelector("p").insertAdjacentHTML("afterend", '<p class="why"><b>Why:</b> <span></span></p>'), d.querySelector(".why span").textContent = r.why;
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
      b.className = "ghost"; b.textContent = "Go there"; b.onclick = () => (r.tab === "score" ? goToday() : showTab(r.tab));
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
  if (!R.length) return empty("hTime", "No scores yet: score the plant on the Dashboard.");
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
  document.querySelector("#hData thead").innerHTML = `<tr><th>When</th><th>Score</th><th>Note</th>${H.predictors.map((p) => `<th class="num">${p.label}</th>`).join("")}<th></th></tr>`;
  const tb = document.querySelector("#hData tbody");
  tb.innerHTML = H.rows.length ? "" : `<tr><td colspan="${keys.length + 4}" class="hint">No records yet: score the plant on the Dashboard.</td></tr>`;
  for (const r of H.rows.slice().reverse()) {
    const tr = document.createElement("tr");
    tr.innerHTML = `<td>${fmtDate(r.ts)}</td><td><b>${r.score}</b> ${SCORE[Math.round(r.score)]}</td><td></td>${keys.map((k) => `<td class="num">${pval(k, r[k])}</td>`).join("")}` +
      `<td>${r.id != null ? '<button class="ghost x" title="Delete this record">Delete</button>' : ""}</td>`;
    tr.children[2].textContent = r.note || "";
    const del = tr.querySelector("button");
    if (del) del.onclick = async () => {
      if (!confirm(`Delete the record from ${fmtDate(r.ts)}?`)) return;
      await fetch(`/api/response/${r.id}`, { method: "DELETE" }); refreshHealth(); refreshLive();
    };
    tb.appendChild(tr);
  }
}

// ------------------------------------------------------------------ setup: Wi-Fi, notifications, background, connection, data
async function loadSetup() {
  const j = await api("/api/settings"), s = j.settings;
  $("sHost").value = s.device_host; $("sKey").value = s.api_key; $("sAutoFind").checked = s.auto_find;
  $("sNotify").checked = s.desktop_notify; $("sRemind").value = s.response_reminder_days; $("sOffline").value = s.offline_alert_min;
  $("sCheck").value = s.check_min; $("sDrop").value = s.min_drop;
  $("sKeep").value = s.retention_days; $("sLook").value = s.lookback_days;
  $("simBox").hidden = !j.sim;
  renderFirmware();
  if (LIVE) renderWifiBox(LIVE);
  for (const id of ["connMsg", "notifyMsg", "dataMsg", "fwMsg", "bgMsg", "scMsg", "keyMsg"]) msg($(id), "");
  refreshBackground();
  refreshShortcut();
}
function renderWifiBox(j) {
  const s = j.status, stale = isStale(j), el = $("wifiNow");
  if (j.sim) el.innerHTML = '<b class="good">Simulator</b>: no Wi-Fi involved.';
  else if (!stale) el.innerHTML = `<b class="good">Connected</b>: it's on <b class="net"></b>${j.host ? ` at <span class="mono"></span>` : ""}${s && s.rssi != null ? `, signal ${s.rssi} dBm` : ""}.`;
  else el.innerHTML = j.setup_ap ? '<b class="bad">Waiting for Wi-Fi</b>: type your Wi-Fi name and password below, then Connect.' :
    `<b class="bad">Not connected</b> · last reading ${ago(j.last_ok_s)}${j.host ? ` at <span class="mono"></span>` : ""}.`;
  const b = el.querySelector(".net"); if (b) b.textContent = (s && s.wifi) || "your Wi-Fi";
  const m = el.querySelector(".mono"); if (m) m.textContent = j.host || "";
  el.className = "sxconn " + (stale ? "bad" : "ok");
  const n = j.wifi_note;
  $("wcNote").hidden = !n;
  if (n) { $("wcNote").textContent = n.text; $("wcNote").className = "note" + (n.ok === false ? " bad" : ""); }
  // before wiping: what this program's wipe would leave behind, and what to do first
  const c = !stale && j.caps, fix = " first (<b>Plant waterer program</b>, below), then wipe it.";
  const old = !c ? "" : !c.wipe_all ? "Its program only wipes the Wi-Fi. Update it" + fix
    : c.baked ? "Its program was installed by USB with your Wi-Fi details built in, and a wipe can't remove those. Reinstall it" + fix
    : !c.wipe_spare ? "Its program leaves the previous program in place, which may have your Wi-Fi details built in. Update it" + fix : "";
  $("wipeOld").hidden = !old;
  if (old) $("wipeOld").innerHTML = old;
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
  else if (!st.on) t = "Off: the app runs only until you quit it, log out or turn off the computer.";
  else if (st.this_is_background) t = `On: this is the background copy, at http://localhost:${st.this_port}${st.started ? `, running since ${fmtDate(st.started)}` : ""}. ` +
    (st.after_logout ? "It starts by itself when the computer starts, and keeps going after you log out." : "It starts when you log in and stops when you log out.");
  else t = "On. The background copy takes over as soon as this copy stops: close the terminal window, or click the button.";
  $("bgState").textContent = t;
  const u = st.unexpected;
  $("bgStop").hidden = !(st.on && u);
  if (u) $("bgStop").textContent = `Last time, the background copy stopped unexpectedly at ${fmtDate(u.last_seen)}, and started again `
    + (u.restarted - u.last_seen < 300 ? "by itself straight away. " : `at ${fmtDate(u.restarted)}. `)
    + (u.reason ? `Why: ${u.reason}.` : "Why: not recorded. The computer may have lost power, or the app crashed; the details are in ~/.giga-waterer/app.log.");
  $("bgHand").hidden = !(st.on && !st.this_is_background);
  $("bgLinger").hidden = !(st.on && st.kind === "systemd" && st.after_logout === false && !(LIVE && LIVE.sim));
}
async function refreshShortcut() {
  let st;
  try { st = await api("/api/shortcut"); } catch (e) { $("scState").textContent = e.message; return; }
  const sim = LIVE && LIVE.sim;
  $("scAdd").textContent = st.installed && !st.this_folder ? "Point the icon at this app" : "Add the icon";
  $("scAdd").hidden = st.installed && st.this_folder;
  $("scRemove").hidden = !st.installed;
  $("scAdd").disabled = !!sim;
  $("scState").textContent = sim ? "Not in the simulator: start the real app to add its icon."
    : st.installed ? `The icon is ${st.where.join(" and ")}.${st.this_folder ? "" : " It opens another copy of the app folder."}`
    + (st.mac ? "" : " If the Desktop icon asks, right-click it and choose Allow Launching. If your desktop shows no icons, press the Super key, type Plant, and pin it to the dock.")
    : `It goes ${st.will_go.join(" and ")}.`;
}
async function setShortcut(on) {
  msg($("scMsg"), on ? "Adding it…" : "Removing it…");
  try { await api("/api/shortcut", { on }); msg($("scMsg"), on ? "Done." : "Removed."); }
  catch (e) { msg($("scMsg"), e.message, true); }
  refreshShortcut();
}
let QUIT = false;
const keepsReadings = () => !!(LIVE && LIVE.status && "rd_seq" in LIVE.status);   // board program esp32-2.0
async function quitApp() {
  if (!confirm("Quit the app?\n\nIt stops now" + (LIVE && LIVE.background_proc ? ", including the background copy" : "") +
    ". To open it again, double-click the Plant Waterer icon." + (LIVE && LIVE.background_proc ? " It also starts again by itself after the computer restarts." : "") +
    "\n\nThe plant waterer keeps watering" + (keepsReadings() ? ", and keeps its readings (up to 4 days) for when the app is back." : " by itself."))) return;
  try { await api("/api/app/quit", {}); }
  catch (e) { alert(e.message); return; }
  QUIT = true;
  $("quitKeeps").hidden = !keepsReadings();
  $("quitDone").hidden = false;
  $("conn").textContent = "stopped"; $("conn").className = "pill";
}
async function setBackground() {
  const on = $("bgOn").checked;
  if (!on && LIVE && LIVE.background_proc &&
      !confirm("Turn off the background app?\n\nThis copy stops now. To open the app again later, run it from its folder (bash run.sh, or Plant Waterer.command on a Mac).")) {
    $("bgOn").checked = true; return;
  }
  msg($("bgMsg"), on ? "Setting it up…" : "Turning it off…");
  try {
    const st = await api("/api/background", { on });
    msg($("bgMsg"), !on ? "Done: it no longer runs in the background." : st.after_logout ? "Done: it now runs from when the computer starts, even while you're logged out."
      : st.kind === "systemd" ? `Done: it now starts when you log in. To keep it going after you log out too, run this once in a Terminal: ${st.after_logout_cmd}` : "Done: it now starts when you log in.");
  }
  catch (e) { msg($("bgMsg"), e.message, true); }
  refreshBackground();
}
async function handOver() {
  try { await api("/api/background/handover", {}); msg($("bgMsg"), "Handing over: this page reconnects in a few seconds, and you can close the terminal."); }
  catch (e) { msg($("bgMsg"), e.message, true); return; }
  if (location.port !== "8765") {          // the background copy always uses 8765: follow it there
    for (let i = 0; i < 40; i++) {
      await new Promise((r) => setTimeout(r, 1500));
      try { await fetch("http://localhost:8765/api/ping", { mode: "no-cors", cache: "no-store" }); location.href = "http://localhost:8765/#setup"; return; }
      catch (e) { /* not yet */ }
    }
  }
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
    const ml = +$("nowMl").value, f = LIVE && LIVE.flow;
    if (!(ml > 0)) return msg($("homeMsg"), "Type how many mL first.", true);
    if (!f) return msg($("homeMsg"), "Set the pump rate on 2 Calibrate first, so it knows how long to run.", true);
    try { const r = await api("/api/pump/volume", { ml }); $("nowMl").value = ""; msg($("homeMsg"), `Watering ${ml} mL (${fmt(r.secs)} s)…`); }
    catch (e) { msg($("homeMsg"), e.message, true); }
  };
  for (const b of document.querySelectorAll("#range button")) b.onclick = () => {
    document.querySelectorAll("#range button").forEach((x) => x.classList.toggle("on", x === b)); histHours = +b.dataset.h; refreshHistory(); };
  setupExport();
  document.querySelectorAll("#yscale button").forEach((b) => {
    b.classList.toggle("on", b.dataset.y === yScale);
    b.onclick = () => { yScale = b.dataset.y; localStorage.setItem("yscale", yScale);
      document.querySelectorAll("#yscale button").forEach((x) => x.classList.toggle("on", x === b)); refreshHistory(); };
  });
  ["cPump", "fcTypeMl", "fcTypeSecs"].forEach((id) => $(id).addEventListener("input", secHints));
  $("fcTypeSave").onclick = async () => {
    const ml = +$("fcTypeMl").value, secs = +$("fcTypeSecs").value;
    if (!(ml > 0 && secs > 0)) return msg($("fcTypeMsg"), "Type both: the mL it pumped and the seconds it took.", true);
    try { await api("/api/flow/add", { secs, ml }); msg($("fcTypeMsg"), `Saved: ${fmt(ml)} mL in ${fmt(secs, 1)} s = ${(ml / secs * 60).toFixed(1)} mL/min.`);
      $("fcTypeMl").value = ""; $("fcTypeSecs").value = ""; refreshFlow(); refreshLive(); }
    catch (e) { msg($("fcTypeMsg"), e.message, true); }
  };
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
    const ml = +$("nowMl").value || null;
    try { await api("/api/watered", { ml }); $("nowMl").value = ""; msg($("homeMsg"), ml ? `Logged: ${ml} mL by hand.` : "Logged (no amount)."); refreshLive(); }
    catch (e) { msg($("homeMsg"), e.message, true); }
  };
  // model
  for (const id of ["hmX", "hmY"]) $(id).onchange = hMap;
  $("hwX").onchange = hWhat;
  // setup
  $("wCancel").onclick = setupCancel;
  $("wShow").onchange = () => { $("wPass").type = $("wShow").checked ? "text" : "password"; };
  $("wName").oninput = () => { $("wName").dataset.touched = "1"; pwHint(); };
  $("wName").onfocus = () => fetchHostNets(true);      // look again for nearby networks when they go to pick one
  for (const id of ["wName", "wPass"]) $(id).onkeydown = (e) => { if (e.key === "Enter") connect(); };
  $("connectBtn").onclick = connect;
  $("goPlanBtn").onclick = goPlan;
  $("mpCheck").onclick = mpCheck;
  $("mpUpdate").onclick = mpUpdate;
  $("mpBack").onclick = mpBack;
  $("mpPropose").onclick = mpPropose;
  $("mpPick").onclick = () => $("mpFile").click();
  $("mpFile").onchange = (e) => mpInstall(e.target.files[0]);
  $("autoUpd").onchange = async (e) => {
    try { await api("/api/settings", { auto_update: e.target.checked }); await appVersion(false); }
    catch (err) { msg($("appMsg"), err.message, true); }
  };
  $("appCheck").addEventListener("click", () => appVersion(true));
  $("appUpdate").addEventListener("click", appUpdate);
  setTimeout(() => appVersion(false), 4000);
  $("fwUpdate").onclick = updateFirmware;
  $("saveConn").onclick = () => saveSome({ device_host: $("sHost").value.trim(), api_key: $("sKey").value, auto_find: $("sAutoFind").checked }, $("connMsg"));
  $("saveNotify").onclick = () => saveSome({ desktop_notify: $("sNotify").checked, response_reminder_days: +$("sRemind").value,
    offline_alert_min: +$("sOffline").value, check_min: +$("sCheck").value, min_drop: +$("sDrop").value }, $("notifyMsg"));
  $("sNotify").onchange = () => saveSome({ desktop_notify: $("sNotify").checked }, $("notifyMsg"));
  $("saveData").onclick = () => saveSome({ retention_days: +$("sKeep").value, lookback_days: +$("sLook").value }, $("dataMsg"));
  $("bgOn").onchange = setBackground;
  $("bgLinger").onclick = async () => {
    msg($("bgMsg"), "Setting it up…");
    try { await api("/api/background/linger", {}); msg($("bgMsg"), "Done: it keeps going after you log out."); }
    catch (e) { msg($("bgMsg"), e.message, true); }
    refreshBackground();
  };
  $("bgHand").onclick = handOver;
  $("scAdd").onclick = () => setShortcut(true);
  $("scRemove").onclick = () => setShortcut(false);
  $("quitBtn").onclick = quitApp;
  $("wifiForget").onclick = async () => {
    const c = (LIVE && LIVE.caps) || {}, all = !LIVE || !LIVE.caps || c.wipe_all;
    if (c.baked && !confirm("Its program has your Wi-Fi details built in (it was installed by USB), and a wipe can't remove those.\n\n" +
      "Cancel, click Reinstall it under Plant waterer program, then wipe.\n\nWipe anyway?")) return;
    if (!confirm(all
      ? "Wipe the plant waterer?\n\nIt erases your Wi-Fi, its key, watering plan and settings, and when it last watered" +
        (c.wipe_spare ? ", and the previous program it kept from its last update" : "") +
        ". The soil sensor and pump calibration stay on it. Nothing on this computer is deleted.\n\nIt restarts with the blue light blinking slowly, ready for the next person."
      : "Wipe the Wi-Fi saved on the plant waterer?\n\nIts program is older, so only the Wi-Fi is erased. Update the program first to erase the rest too.")) return;
    try {
      await api("/api/wifi/forget", {});
      // fresh for the next person: no Wi-Fi name or password left on the page, and a new look for nearby networks
      wipedAt = Date.now();
      $("wName").value = ""; delete $("wName").dataset.touched; $("wPass").value = "";
      $("wifiResults").replaceChildren(); msg($("wcheckMsg"), "");
      hostNetsAt = 0; fetchHostNets(true);
      msg($("wipeMsg"), all ? "Done. The plant waterer is erased (except the calibration) and restarting into setup mode (blue light blinks slowly)." : "Done. The plant waterer is restarting into setup mode (blue light blinks)."); }
    catch (e) { msg($("wipeMsg"), e.message, true); }
  };
  $("keySend").onclick = async () => {
    const nk = $("newKey").value.trim();
    if (!nk) return msg($("keyMsg"), "Type the new key first.", true);
    $("keySend").disabled = true;
    msg($("keyMsg"), "Changing it…");
    try {
      const r = await api("/api/key", { new: nk });
      msg($("keyMsg"), r.text);
      $("newKey").value = "";
      $("sKey").value = (await api("/api/settings")).settings.api_key;     // show the app's copy, now the new key
    } catch (e) { msg($("keyMsg"), e.message, true); }
    finally { $("keySend").disabled = false; refreshLive(); }
  };
  $("newKey").onkeydown = (e) => { if (e.key === "Enter") $("keySend").click(); };
  $("clearLocal").onclick = async () => {
    if (!confirm("Clear this computer's data?\n\nIt deletes every reading, watering, plant score, alert and setting this app keeps here, and the Wi-Fi passwords it saved. " +
      "The watering plan goes back to Off (on the plant waterer too). It keeps how to reach the plant waterer.\n\n" +
      "The calibration and pump rate come back from the plant waterer when it connects.\n\n" +
      "This can't be undone: to keep a copy, use Download your data (Dashboard) first.")) return;
    try {
      await api("/api/clear_local", {});
      msg($("clearMsg"), "Done: this computer's data is cleared. Reloading…");
      setTimeout(() => location.reload(), 1500);       // every box starts again from the empty data
    } catch (e) { msg($("clearMsg"), e.message, true); }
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
setInterval(() => { if (TAB === "home" && histHours > 1) refreshHistory(); }, 30000);
setInterval(() => { if (TAB === "home" && histHours <= 1) refreshHistory(); }, 6000);   // the 1 h view moves along
setInterval(() => { if (TAB === "model") refreshHealth(); }, 60000);

// ------------------------------------------------------------------ the leaf panels (decoration only)
// A vine across the panel. Every 11 s a gust runs along it from left to right and each leaf rustles in turn;
// moving the pointer over the leaves brushes the ones it touches. Still if the system asks for less motion.
// The slim panel above the footer takes the leaf shape of each page's climate (data-shape, set by climates.js).
const LEAF_SHAPES = {
  blade: (L, w, p) => `M${p} 0C${p + (L - p) * 0.25} ${-w} ${p + (L - p) * 0.72} ${-w * 0.85} ${L} 0C${p + (L - p) * 0.72} ${w * 0.85} ${p + (L - p) * 0.25} ${w} ${p} 0Z`,
  narrow: (L, w, p) => LEAF_SHAPES.blade(L * 1.1, w * 0.45, p),
  round: (L, w, p) => `M${p} 0C${p + L * 0.05} ${-w * 1.5} ${L * 0.92} ${-w * 1.25} ${L * 0.95} 0C${L * 0.92} ${w * 1.25} ${p + L * 0.05} ${w * 1.5} ${p} 0Z`,
  oval: (L, w, p) => `M${p} 0C${p + L * 0.1} ${-w * 1.35} ${L * 0.85} ${-w * 1.3} ${L} 0C${L * 0.85} ${w * 1.3} ${p + L * 0.1} ${w * 1.35} ${p} 0Z`,
  heart: (L, w, p) => `M${p + L * 0.08} 0C${p - L * 0.12} ${-w * 1.5} ${p + L * 0.5} ${-w * 1.45} ${L * 1.05} 0C${p + L * 0.5} ${w * 1.45} ${p - L * 0.12} ${w * 1.5} ${p + L * 0.08} 0Z`,
};
function drawVine(el) {
  const bi = [...document.querySelectorAll(".leafband:not(.scene)")].indexOf(el);
  const big = el.classList.contains("big"), W = 1000, H = big ? 132 : 84, n = +el.dataset.leaves || 24;
  const shape = LEAF_SHAPES[el.dataset.shape] || LEAF_SHAPES.blade;
  let seed = 11 + bi * 97;
  const rnd = () => (seed = (seed * 16807) % 2147483647) / 2147483647;
  const mid = H * 0.52, A = H * (big ? 0.17 : 0.15), lam = big ? 340 : 270, ph = bi * 1.7;
  const vy = (x) => mid + A * Math.sin((x / lam) * 2 * Math.PI + ph);
  const slope = (x) => A * (2 * Math.PI / lam) * Math.cos((x / lam) * 2 * Math.PI + ph);
  const f = (v) => v.toFixed(1);
  let d = "";
  for (let x = -10; x <= W + 10; x += 8) d += (x < 0 ? "M" : "L") + f(x) + " " + f(vy(x));
  let leaves = "", extras = "";
  for (let i = 0; i < n; i++) {
    const x = 18 + (i + 0.2 + rnd() * 0.6) * (W - 36) / n, y = vy(x);
    const up = i % 2 === 0;
    const ang = Math.atan(slope(x)) * 180 / Math.PI + (up ? -1 : 1) * (38 + rnd() * 38);
    const L = (big ? 34 : 24) * (0.7 + rnd() * 0.6), w = L * (0.28 + rnd() * 0.12), p = L * 0.16;
    const amp = (up ? -1 : 1) * (9 + rnd() * 9), delay = (x / W) * 1.6;
    const blade = shape(L, w, p).replace(/-?\d+\.\d{2,}/g, (v) => (+v).toFixed(1));
    leaves += `<g transform="translate(${f(x)} ${f(y)}) rotate(${f(ang)})"><g class="sway" style="--amp:${f(amp)}deg;--d:${delay.toFixed(2)}s">` +
      `<g class="lf"><path class="tendril" d="M0 0L${f(p)} 0"/><path class="c${Math.floor(rnd() * 3)}" d="${blade}"/>` +
      `<path class="rib" d="M${f(p)} 0L${f(L * 0.9)} 0"/></g></g></g>`;
    const rad = ang * Math.PI / 180, tipX = x + Math.cos(rad) * L, tipY = y + Math.sin(rad) * L;
    if (!up && i % 7 === 3 && tipY < H - 16)     // a dew drop that falls from the tip as the gust passes
      extras += `<circle class="dew" cx="${f(tipX)}" cy="${f(tipY + 2)}" r="${big ? 3 : 2.4}" style="--d:${(delay + 0.35).toFixed(2)}s"/>`;
    if (i % 5 === 2) {                          // a curl, or a bud
      const sx = x + 14, sy = vy(sx), s = up ? 1 : -1;
      extras += rnd() < 0.5
        ? `<path class="tendril" d="M${f(sx)} ${f(sy)}q5 ${-10 * s} 12 ${-7 * s}q4 ${2 * s} 1 ${6 * s}q-3 ${2 * s} -4 ${-1 * s}"/>`
        : `<circle class="bud" cx="${f(sx)}" cy="${f(sy - 3 * s)}" r="${big ? 3.2 : 2.6}"/>`;
    }
  }
  el.innerHTML = `<svg viewBox="0 0 ${W} ${H}" preserveAspectRatio="xMidYMid slice" focusable="false"><path class="vine" d="${d}"/>${leaves}${extras}</svg>`;
}
// The pointer brushes the leaves and plants it passes (once per panel, whatever is drawn in it later).
function brushable(el) {
  if (el.dataset.brush) return;
  el.dataset.brush = "1";
  el.addEventListener("pointermove", (e) => {
    if (matchMedia("(prefers-reduced-motion: reduce)").matches) return;
    for (const g of el.querySelectorAll(".lf:not(.brush), .pl:not(.brush)")) {
      const r = g.getBoundingClientRect();
      if (Math.abs(r.left + r.width / 2 - e.clientX) < 34 && Math.abs(r.top + r.height / 2 - e.clientY) < 46) g.classList.add("brush");
    }
  });
  el.addEventListener("animationend", (e) => { if (e.animationName === "brush") e.target.classList.remove("brush"); });
}
function leafBands() {
  document.querySelectorAll(".leafband:not(.scene)").forEach((el) => { drawVine(el); brushable(el); });
}
leafBands();
