"use strict";
// A different climate on each page (decoration only). Home keeps its greenhouse vine.
//   Data         Andean desert: San Pedro cactus. It starts to bloom on the 3rd of every month and is in full bloom on the 4th.
//   1 Setup      Colorado: aspens, wildflowers and steaming pools around Conundrum Hot Springs.
//   2 Calibrate  Mediterranean coast: olive, lavender, rosemary and a lemon tree in a terracotta pot.
//   3 Pump       Costa Rica rainforest: monstera, heliconia, bromeliads, tree ferns, palms and lianas.
//   Model        Pacific Northwest rainforest: cedars, sword ferns, moss and trillium in the fog.
// Every scene is drawn here as SVG (no pictures to download). As on Home, a gust crosses each panel from left to
// right every 11 s, and the pointer brushes the plants it passes. Everything holds still if the system asks for
// less motion. The bloom follows this computer's date; add ?day=3 or ?day=4 to the page's address to preview it.

(() => {
  const W = 1000, H = 150;
  const F = (v) => String(Math.round(v * 10) / 10);
  const gust = (x, extra = 0) => (Math.min(Math.max(x, 0), W) / W * 1.6 + extra).toFixed(2) + "s";
  const seeded = (s) => () => (s = (s * 16807) % 2147483647) / 2147483647;
  const RAD = Math.PI / 180;
  const turn = (x, y, a) => [x * Math.cos(a * RAD) - y * Math.sin(a * RAD), x * Math.sin(a * RAD) + y * Math.cos(a * RAD)];
  const lerp = (p, q, t) => [p[0] + (q[0] - p[0]) * t, p[1] + (q[1] - p[1]) * t];
  const pts = (list) => list.map((p) => F(p[0]) + " " + F(p[1])).join("L");

  // A plant at (x, y) that sways from its base (0 0 in `inner`) when the gust reaches it.
  function sway(x, y, amp, inner, rot = 0, extra = 0, cls = "sway") {
    return `<g transform="translate(${F(x)} ${F(y)})${rot ? ` rotate(${F(rot)})` : ""}">` +
      `<g class="${cls}" style="--amp:${F(amp)}deg;--d:${gust(x, extra)}"><g class="pl">${inner}</g></g></g>`;
  }
  // Ground from a height function, closed along the bottom of the panel.
  function ground(fn, fill, step = 10) {
    let d = "";
    for (let x = -20; x <= W + 20; x += step) d += (d ? "L" : "M") + F(x) + " " + F(fn(x));
    return `<path fill="${fill}" d="${d}L${W + 20} ${H + 5}L-20 ${H + 5}Z"/>`;
  }
  // A jagged range through the given summits, with snow on those above `snowline`.
  function range(r, summits, base, fill, snowline = 0, snow = "#FBFCFD", deep = 0.3) {
    const p = [[-30, base]], tops = [];
    summits.forEach(([x, y], i) => {
      const prev = p[p.length - 1];
      p.push([prev[0] + (x - prev[0]) * 0.55, prev[1] + (y - prev[1]) * 0.6 + (r() - 0.5) * 6]);
      tops.push(p.length); p.push([x, y]);
      const next = summits[i + 1] || [W + 30, base];
      const sx = x + (next[0] - x) * (0.4 + r() * 0.2), sy = Math.min(base, Math.max(y, next[1]) + 10 + r() * 18);
      p.push([x + (sx - x) * 0.5, y + (sy - y) * 0.45 + (r() - 0.5) * 6]);
      p.push([sx, sy]);
    });
    p.push([W + 30, base]);
    let s = `<path fill="${fill}" d="M${pts(p)}L${W + 30} ${H + 5}L-30 ${H + 5}Z"/>`;
    for (const k of tops) {
      const top = p[k];
      if (top[1] > snowline) continue;
      const depth = deep + r() * 0.2, L = lerp(top, p[k - 1], depth), R = lerp(top, p[k + 1], depth * 0.9);
      const edge = [R];
      for (let j = 1; j < 4; j++) { const q = lerp(R, L, j / 4); edge.push([q[0], q[1] + (j % 2 ? 4 + r() * 5 : -1)]); }
      edge.push(L);
      s += `<path fill="${snow}" d="M${pts([top, ...edge])}Z"/>`;
    }
    return s;
  }
  const stars = (r, n, maxY) => {
    let s = "";
    for (let i = 0; i < n; i++)
      s += `<circle class="star" cx="${F(r() * W)}" cy="${F(r() * maxY)}" r="${F(0.4 + r() * 0.8)}" style="--d:${F(r() * 5)}s"/>`;
    return s;
  };
  const sky = (id, top, bottom) =>
    `<linearGradient id="${id}" x1="0" y1="0" x2="0" y2="1"><stop offset="0" class="${top}"/><stop offset="1" class="${bottom}"/></linearGradient>`;
  // A pointed leaf or petal along -y, base at 0 0.
  const PETAL = (L, w) => `M0 0C${F(w)} ${F(-L * 0.25)} ${F(w * 0.9)} ${F(-L * 0.75)} 0 ${F(-L)}C${F(-w * 0.9)} ${F(-L * 0.75)} ${F(-w)} ${F(-L * 0.25)} 0 0Z`;
  // A tuft of grass blades (one stroked path).
  function tuft(r, n, len, fan = 70) {
    let d = "";
    for (let i = 0; i < n; i++) {
      const a = (i / Math.max(n - 1, 1) - 0.5) * fan + (r() - 0.5) * 12, L = len * (0.55 + r() * 0.5);
      const ex = Math.sin(a * RAD) * L, ey = -Math.cos(a * RAD) * L;
      d += `M0 0Q${F(ex * 0.25)} ${F(ey * 0.6)} ${F(ex)} ${F(ey)}`;
    }
    return d;
  }
  // A pinnate frond (fern or palm) from 0 0 curving along `bend`, leaflets getting smaller toward the tip.
  function frond(L, bend, pairs, leaf, colour, droop = 0) {
    const sp = [];
    for (let i = 0; i <= pairs; i++) {
      const t = i / pairs, a = bend * t * t;
      sp.push([Math.sin(a * RAD) * L * t, -Math.cos(a * RAD) * L * t + droop * t * t * L]);
    }
    let s = `<path fill="none" stroke="${colour}" stroke-width="1.2" stroke-linecap="round" d="M${pts(sp)}"/>`;
    for (let i = 1; i < pairs; i++) {
      const t = i / pairs, [x, y] = sp[i], [nx, ny] = sp[i + 1];
      const dir = Math.atan2(ny - y, nx - x) / RAD + 90, size = leaf * (1 - t * 0.7);
      for (const side of [-1, 1])
        s += `<path fill="${colour}" transform="translate(${F(x)} ${F(y)}) rotate(${F(dir + side * 62)})" d="${PETAL(size, size * 0.28)}"/>`;
    }
    return s;
  }

  // ================================================================ Data: the Andean desert and its San Pedro
  function bloomDay() {
    const q = new URLSearchParams(location.search).get("day");
    return q && +q >= 1 && +q <= 31 ? +q : new Date().getDate();
  }
  const bloomState = () => ({ 3: "opening", 4: "full" })[bloomDay()] || "none";
  const BLOOM_TEXT = {
    none: "Andean desert · San Pedro cactus. It starts to bloom on the 3rd of every month and is in full bloom on the 4th.",
    opening: "Andean desert · the San Pedro is starting to bloom today (the 3rd). Full bloom tomorrow.",
    full: "Andean desert · the San Pedro is in full bloom today (the 4th).",
  };

  function spColumn(r, h, w) {
    const hw = w / 2, top = -h + hw;
    let s = `<path fill="url(#dsp)" d="M${F(-hw)} 3L${F(-hw)} ${F(top)}A${F(hw)} ${F(hw)} 0 0 1 ${F(hw)} ${F(top)}L${F(hw)} 3Z"/>`;
    let grooves = "", ridges = "", areoles = "", spines = "";
    for (const k of [-0.68, -0.23, 0.23, 0.68]) {
      const x = k * hw;
      grooves += `M${F(x)} 2L${F(x)} ${F(top)}Q${F(x)} ${F(-h + hw * 0.2)} ${F(x * 0.25)} ${F(-h + 0.8)}`;
    }
    for (const k of [-0.46, 0, 0.46]) {
      const x = k * hw;
      ridges += `M${F(x - 0.4)} 1L${F(x - 0.4)} ${F(top + 1)}`;
      for (let y = -h + hw * 0.55 + r() * 4; y < -3; y += 8.5 + r() * 2.5) {
        areoles += `M${F(x)} ${F(y)}h.01`;
        spines += `M${F(x)} ${F(y)}l-1.7 -1.1M${F(x)} ${F(y)}l1.7 -1.1M${F(x)} ${F(y)}l0 -1.9`;
      }
    }
    s += `<path fill="none" stroke="#3E6A56" stroke-width="1.2" opacity=".5" d="${grooves}"/>`;
    s += `<path fill="none" stroke="#C3E0CF" stroke-width=".8" opacity=".45" d="${ridges}"/>`;
    s += `<path fill="none" stroke="#6B5236" stroke-width=".55" d="${spines}"/>`;
    s += `<path fill="none" stroke="#F1E8D2" stroke-width="2.1" stroke-linecap="round" d="${areoles}"/>`;
    s += `<ellipse cx="0" cy="${F(-h + 1.6)}" rx="${F(hw * 0.42)}" ry="1.8" fill="#EDE3C9" opacity=".8"/>`;
    return s;
  }
  // A San Pedro flower along -y from the areole at 0 0: "bud", "half" (opening) or "full".
  function spFlower(kind) {
    const tube = kind === "bud" ? 10 : 14;
    let hairs = "";
    for (let y = -2; y > -tube; y -= 2.3) {
      const k = 1.7 + (-y / tube) * 1.2;
      hairs += `M${F(-k)} ${F(y)}l-1.7 -.7M${F(k)} ${F(y)}l1.7 -.7`;
    }
    let s = `<path fill="#6F7F4C" d="M-1.7 0C-1.9 ${F(-tube * 0.5)} -2.6 ${F(-tube * 0.8)} -3 ${F(-tube)}L3 ${F(-tube)}C2.6 ${F(-tube * 0.8)} 1.9 ${F(-tube * 0.5)} 1.7 0Z"/>` +
      `<path fill="none" stroke="#3B2D1F" stroke-width=".6" d="${hairs}"/>`;
    if (kind === "bud") {
      return s + `<path fill="#94875A" d="M-3 ${-tube}C-5.2 ${-tube - 4} -3.4 ${-tube - 10} 0 ${-tube - 12}C3.4 ${-tube - 10} 5.2 ${-tube - 4} 3 ${-tube}Z"/>` +
        `<path fill="none" stroke="#4A3A28" stroke-width=".5" d="M-3.6 ${-tube - 3}l-1.4 -.8M3.6 ${-tube - 3}l1.4 -.8M-3.2 ${-tube - 6}l-1.3 -1M3.2 ${-tube - 6}l1.3 -1"/>` +
        `<path fill="#FFFDF6" stroke="#E8DCCB" stroke-width=".4" d="M-2.2 ${-tube - 8}C-1.6 ${-tube - 12.5} 1.6 ${-tube - 12.5} 2.2 ${-tube - 8}C1 ${-tube - 9} -1 ${-tube - 9} -2.2 ${-tube - 8}Z"/>`;
    }
    const half = kind === "half", n = half ? 5 : 9, spread = half ? 24 : 76, L = half ? 10 : 13.5;
    for (let i = 0; i < n; i++) {
      const a = -spread + (2 * spread * i) / (n - 1);
      s += `<path fill="#EAD2C2" stroke="#C99F8B" stroke-width=".4" transform="translate(0 ${-tube}) rotate(${F(a)})" d="${PETAL(L * 1.05, 3.3)}"/>`;
    }
    for (let i = 0; i < n - 1; i++) {
      const a = -spread * 0.8 + (2 * spread * 0.8 * i) / (n - 2);
      s += `<path fill="#FFFEFA" stroke="#E6DED0" stroke-width=".4" transform="translate(0 ${F(-tube - 0.6)}) rotate(${F(a)})" d="${PETAL(L * 0.93, 3.7)}"/>`;
    }
    if (!half) {
      s += `<ellipse cx="0" cy="${F(-tube - 3.2)}" rx="5" ry="2.3" fill="#F4EAC0"/>` +
        `<path fill="none" stroke="#E2C04E" stroke-width="1.5" stroke-linecap="round" d="M-3.2 ${F(-tube - 3.5)}h.01M-1.6 ${F(-tube - 4.4)}h.01M0 ${F(-tube - 3)}h.01M1.6 ${F(-tube - 4.4)}h.01M3.2 ${F(-tube - 3.5)}h.01"/>` +
        `<path fill="none" stroke="#F8F3DE" stroke-width="1.1" stroke-linecap="round" d="M0 ${F(-tube - 3)}v-4.5"/>`;
    }
    return s;
  }
  function desert(state) {
    const r = seeded(31);
    const gy = (x) => 130 + 3.5 * Math.sin(x / 130 + 0.6) + 2 * Math.sin(x / 41);
    let s = `<defs>${sky("dsky", "sk0", "sk1")}
      <linearGradient id="dsp" x1="0" x2="1"><stop offset="0" stop-color="#A6CBB4"/><stop offset=".4" stop-color="#7AA992"/><stop offset="1" stop-color="#4B7965"/></linearGradient>
      <radialGradient id="dsun"><stop offset="0" stop-color="#FFE2A0" stop-opacity=".95"/><stop offset="1" stop-color="#FFE2A0" stop-opacity="0"/></radialGradient></defs>
      <rect width="${W}" height="${H}" fill="url(#dsky)"/>
      <g class="day"><circle cx="860" cy="32" r="42" fill="url(#dsun)"/><circle cx="860" cy="32" r="13" fill="#FFF2D2"/></g>
      <g class="night">${stars(r, 70, 85)}<circle cx="860" cy="30" r="9" class="moon"/></g><g class="land">`;
    s += range(r, [[60, 56], [175, 36], [290, 50], [410, 26], [545, 46], [655, 34], [780, 52], [930, 40]], 86, "#CDB9C4", 38, "#FBF4EE");
    s += ground((x) => 101 + 7 * Math.sin(x / 95 + 2) + 4 * Math.sin(x / 31), "#DDBA90");
    s += ground(gy, "#EACD9E");
    for (let i = 0; i < 26; i++) {
      const x = r() * W, y = gy(x) + 4 + r() * 13;
      s += `<path fill="none" stroke="#D6B482" stroke-width="1" d="M${F(x)} ${F(y)}q${F(8 + r() * 10)} -2 ${F(18 + r() * 16)} 0"/>`;
    }
    for (let i = 0; i < 18; i++) {
      const x = r() * W, y = gy(x) + 4 + r() * 13, rx = 2 + r() * 4;
      s += `<ellipse cx="${F(x)}" cy="${F(y)}" rx="${F(rx)}" ry="${F(rx * 0.55)}" fill="${r() < 0.5 ? "#C8A27A" : "#B48E68"}"/>`;
    }
    // prickly pears, little globe cacti, and tufts of ichu grass that move in the gust
    for (const [x, sc] of [[330, 1], [705, 0.8], [980, 0.9]]) {
      const y = gy(x) + 2;
      let o = "";
      const pad = (cx, cy, a, rx, ry) => {
        o += `<ellipse transform="translate(${F(cx)} ${F(cy)}) rotate(${F(a)})" rx="${F(rx)}" ry="${F(ry)}" fill="#8DAE6D" stroke="#6C8C50" stroke-width=".8"/>`;
        for (let k = 0; k < 6; k++) { const [dx, dy] = turn((r() - 0.5) * rx * 1.3, (r() - 0.5) * ry * 1.4, a); o += `<circle cx="${F(cx + dx)}" cy="${F(cy + dy)}" r=".7" fill="#F2EAD0"/>`; }
      };
      pad(0, -11, -6, 8, 12); pad(-9, -27, -28, 6, 9); pad(8, -28, 24, 6.5, 9.5);
      o += `<ellipse cx="-12" cy="-36" rx="2" ry="2.6" fill="#B8325A"/><ellipse cx="11" cy="-38" rx="2" ry="2.6" fill="#B8325A"/>`;
      s += `<g transform="translate(${F(x)} ${F(y)}) scale(${sc})">${o}</g>`;
    }
    for (const x of [255, 440, 620, 900]) {
      const y = gy(x) + 2, rx = 6 + r() * 3;
      s += `<g transform="translate(${F(x)} ${F(y)})"><ellipse cy="${F(-rx * 0.75)}" rx="${F(rx)}" ry="${F(rx * 0.8)}" fill="#86A98C"/>` +
        `<path fill="none" stroke="#5F8668" stroke-width=".8" d="M${F(-rx * 0.5)} -1Q${F(-rx * 0.6)} ${F(-rx * 1.2)} 0 ${F(-rx * 1.55)}Q${F(rx * 0.6)} ${F(-rx * 1.2)} ${F(rx * 0.5)} -1M0 0V${F(-rx * 1.55)}"/></g>`;
    }
    for (let i = 0; i < 22; i++) {
      const x = 10 + r() * (W - 20), y = gy(x) + 2 + r() * 8;
      s += sway(x, y, 7 + r() * 6, `<path fill="none" stroke="${r() < 0.5 ? "#BBA25A" : "#CDB46D"}" stroke-width="1.1" stroke-linecap="round" d="${tuft(r, 9, 13 + r() * 9)}"/>`);
    }
    // the San Pedro clumps: columns from one base, the tallest near the middle
    let flowers = "";
    const clumps = [[150, [94, 72, 58, 44]], [520, [110, 88, 68, 50]], [835, [86, 68, 52]]];
    for (const [cx, hs] of clumps) {
      const by = gy(cx) + 3, n = hs.length;
      const offs = hs.map((_, i) => (i - (n - 1) / 2) * 15).sort((a, b) => Math.abs(a) - Math.abs(b));
      const cols = hs.map((h, i) => ({ h, off: offs[i], w: 16 + r() * 4, lean: offs[i] * 0.32 + (r() - 0.5) * 3 }));
      s += `<ellipse cx="${F(cx + 6)}" cy="${F(by + 1)}" rx="${F(n * 11)}" ry="4" fill="#9C7650" opacity=".25"/>`;
      for (const c of cols) {
        const bx = cx + c.off;
        s += `<g transform="translate(${F(bx)} ${F(by)}) rotate(${F(c.lean)})">${spColumn(r, c.h, c.w)}</g>`;
        if (state === "none") continue;
        const count = c.h > 60 ? 2 : 1;
        for (let k = 0; k < count; k++) {
          const side = (k + (c.off > 0 ? 1 : 0)) % 2 ? 1 : -1;
          const lx = side * c.w * 0.4, ly = -c.h + 9 + k * 13 + r() * 6;
          const [dx, dy] = turn(lx, ly, c.lean);
          const kind = state === "full" ? "full" : r() < 0.6 ? "bud" : "half";
          flowers += sway(bx + dx, by + dy, 3 + r() * 3, spFlower(kind), c.lean + side * (32 + r() * 18), 0.1);
        }
      }
      s += `<ellipse cx="${F(cx)}" cy="${F(by + 2)}" rx="${F(n * 9)}" ry="3.4" fill="#E4C391"/>`;
    }
    return s + `</g><g class="bloom">${flowers}</g>`;
  }

  // ================================================================ 1 Setup: Colorado, around Conundrum Hot Springs
  const spire = (h, w) => `M0 ${F(-h)}L${F(w * 0.34)} ${F(-h * 0.7)}L${F(w * 0.17)} ${F(-h * 0.7)}L${F(w * 0.62)} ${F(-h * 0.4)}L${F(w * 0.34)} ${F(-h * 0.4)}` +
    `L${F(w)} ${F(-h * 0.1)}L${F(w * 0.12)} ${F(-h * 0.1)}L${F(w * 0.12)} 0L${F(-w * 0.12)} 0L${F(-w * 0.12)} ${F(-h * 0.1)}L${F(-w)} ${F(-h * 0.1)}` +
    `L${F(-w * 0.34)} ${F(-h * 0.4)}L${F(-w * 0.62)} ${F(-h * 0.4)}L${F(-w * 0.17)} ${F(-h * 0.7)}L${F(-w * 0.34)} ${F(-h * 0.7)}Z`;
  const ASPEN_LEAF = "M0 2.4C3.7 2.8 5.5 6.4 4.1 9.4C3.1 11.3 .9 12.1 0 12.8C-.9 12.1 -3.1 11.3 -4.1 9.4C-5.5 6.4 -3.7 2.8 0 2.4Z";
  const ASPEN_COLS = ["#86B54A", "#9CC457", "#76A743", "#B5CF5E", "#E8BE3A", "#F2CF50"];
  function aspen(r, x, yb, w, out) {
    const bend = (r() - 0.5) * 10, ytop = -8, hgt = yb - ytop;
    const cx = (y) => { const t = (yb - y) / hgt; return x + bend * t * (2 - t); };
    let s = `<path fill="url(#cbark)" d="M${F(x - w / 2)} ${F(yb)}Q${F(x - w / 2 + bend)} ${F((yb + ytop) / 2)} ${F(x - w * 0.38 + bend)} ${F(ytop)}` +
      `L${F(x + w * 0.38 + bend)} ${F(ytop)}Q${F(x + w / 2 + bend)} ${F((yb + ytop) / 2)} ${F(x + w / 2)} ${F(yb)}Z"/>`;
    s += `<path fill="#8E897C" opacity=".45" d="M${F(x - w / 2)} ${F(yb)}L${F(cx(yb - 12) - w / 2)} ${F(yb - 12)}L${F(cx(yb - 12) + w / 2)} ${F(yb - 12)}L${F(x + w / 2)} ${F(yb)}Z"/>`;
    let eyes = "", dash = "", br = "";
    for (let k = 0; k < 6; k++) {
      const y = ytop + 10 + r() * (hgt - 24), c = cx(y);
      if (r() < 0.45) eyes += `M${F(c - w * 0.46)} ${F(y)}Q${F(c)} ${F(y - 3)} ${F(c + w * 0.46)} ${F(y)}`;
      else dash += `M${F(c - w * 0.25)} ${F(y)}h${F(w * 0.32)}`;
    }
    const crowns = [];
    for (let k = 0; k < 3; k++) {
      const y = ytop + 6 + k * 16 + r() * 8, c = cx(y), side = k % 2 ? 1 : -1, L = 14 + r() * 10;
      const ex = c + side * L, ey = y - L * 0.55;
      br += `M${F(c)} ${F(y)}Q${F(c + side * L * 0.5)} ${F(y - 2)} ${F(ex)} ${F(ey)}`;
      crowns.push([ex, ey]);
    }
    crowns.push([cx(ytop + 2), ytop + 6]);
    for (const [px, py] of crowns)
      s += `<ellipse cx="${F(px)}" cy="${F(py)}" rx="${F(13 + r() * 6)}" ry="${F(9 + r() * 4)}" fill="${r() < 0.75 ? "#8DBA50" : "#D9B94A"}" opacity=".55"/>`;
    s += `<path fill="none" stroke="#2F2C28" stroke-width="1.3" stroke-linecap="round" d="${eyes}"/>` +
      `<path fill="none" stroke="#7E796E" stroke-width="1" d="${dash}"/>` +
      `<path fill="none" stroke="#5B544A" stroke-width="1.1" stroke-linecap="round" d="${br}"/>`;
    for (const [px, py] of crowns) {
      // a few leaves on each branch quake in the gust; the rest hold still (fewer moving parts for the computer)
      const n = 5 + Math.floor(r() * 2);
      for (let k = 0; k < n; k++) {
        const lx = px + (r() - 0.5) * 26, ly = py + (r() - 0.5) * 18, sc = 0.85 + r() * 0.35;
        const leaf = `<path fill="none" stroke="#6E6A3C" stroke-width=".7" d="M0 0V2.6"/><path fill="${ASPEN_COLS[Math.floor(r() * ASPEN_COLS.length)]}" d="${ASPEN_LEAF}"/>`;
        out.push(`<g transform="translate(${F(lx)} ${F(ly)}) rotate(${F((r() - 0.5) * 70)}) scale(${F(sc)})">` + (k < 2
          ? `<g class="quake" style="--amp:${F((r() < 0.5 ? -1 : 1) * (10 + r() * 14))}deg;--d:${gust(lx, r() * 0.3)}"><g class="pl">${leaf}</g></g></g>`
          : `${leaf}</g>`));
      }
    }
    return s;
  }
  const FLOWERS = {
    columbine(r) {
      const h = 12 + r() * 8;
      let s = `<path fill="none" stroke="#5E8A3E" stroke-width="1" d="M0 0Q${F((r() - 0.5) * 4)} ${F(-h * 0.5)} 0 ${F(-h)}"/>` +
        `<path fill="#6E9A48" d="M0 -3C-4 -4 -7 -7 -6 -9C-3 -8 -1 -6 0 -3ZM0 -4C4 -6 6 -9 5 -11C2 -9 0 -7 0 -4Z"/>`;
      let f = `<path fill="none" stroke="#6F7FD2" stroke-width="1" stroke-linecap="round" d="M-2 -1q-3 -4 -1 -7M0 -1.5q0 -5 2 -7M2 -1q3 -4 2 -6.5"/>`;
      for (let i = 0; i < 5; i++) f += `<path fill="#8193E4" transform="rotate(${36 + i * 72})" d="${PETAL(6.8, 2.6)}"/>`;
      for (let i = 0; i < 5; i++) f += `<path fill="#FFFFFF" stroke="#D7DCF3" stroke-width=".4" transform="rotate(${i * 72})" d="${PETAL(3.8, 1.9)}"/>`;
      f += `<circle r="1.4" fill="#F2C94C"/>`;
      return s + `<g transform="translate(0 ${F(-h)}) scale(1 .82)">${f}</g>`;
    },
    paintbrush(r) {
      const h = 13 + r() * 7;
      let s = `<path fill="none" stroke="#5E8A3E" stroke-width="1.1" d="M0 0L0 ${F(-h)}"/><path fill="#6E9A48" d="M0 -4L-4 -9L0 -7ZM0 -6L4 -11L0 -9Z"/>`;
      for (let i = 0; i < 9; i++) {
        const y = -h + 1 - i * 1.3, x = (i % 2 ? 1 : -1) * (1.5 - i * 0.08);
        s += `<ellipse cx="${F(x)}" cy="${F(y)}" rx="1.7" ry="2.5" transform="rotate(${F(x * 12)} ${F(x)} ${F(y)})" fill="${i > 5 ? "#F28A3E" : i % 2 ? "#E24A2E" : "#D8392A"}"/>`;
      }
      return s;
    },
    lupine(r) {
      const h = 16 + r() * 8;
      let s = `<path fill="none" stroke="#5E8A3E" stroke-width="1.1" d="M0 0L0 ${F(-h)}"/>`;
      for (let i = 0; i < 5; i++) s += `<path fill="#6E9A48" transform="translate(0 -3) rotate(${-70 + i * 35})" d="${PETAL(5, 1.2)}"/>`;
      for (let i = 0; i < 10; i++) {
        const y = -h * 0.45 - i * (h * 0.06), wv = 2.6 - i * 0.2;
        s += `<ellipse cx="${F(-wv * 0.6)}" cy="${F(y)}" rx="1.6" ry="1.2" fill="${i > 6 ? "#A99AE6" : "#6E5BC6"}"/><ellipse cx="${F(wv * 0.6)}" cy="${F(y - 0.6)}" rx="1.6" ry="1.2" fill="${i > 6 ? "#B7A9EE" : "#7D69D2"}"/>`;
      }
      return s;
    },
    fireweed(r) {
      const h = 26 + r() * 10;
      let s = `<path fill="none" stroke="#7A5A48" stroke-width="1.1" d="M0 0L0 ${F(-h)}"/>`;
      for (let i = 0; i < 4; i++) s += `<path fill="#5F8A42" transform="translate(0 ${F(-4 - i * 4)}) rotate(${i % 2 ? 58 : -58})" d="${PETAL(7, 1.3)}"/>`;
      for (let i = 0; i < 8; i++) {
        const y = -h * 0.55 - i * h * 0.06, x = (i % 2 ? 1 : -1) * 2.2;
        s += i < 5 ? `<g transform="translate(${F(x)} ${F(y)})"><circle r="1.6" cx="-1" fill="#D9479A"/><circle r="1.6" cx="1" fill="#E262A8"/><circle r="1.5" cy="-1.2" fill="#C83E8C"/></g>`
          : `<ellipse cx="${F(x * 0.5)}" cy="${F(y)}" rx="1" ry="1.7" fill="#9C3570"/>`;
      }
      return s;
    },
    elephant(r) {
      const h = 13 + r() * 6;
      let s = `<path fill="none" stroke="#6B5A48" stroke-width="1" d="M0 0L0 ${F(-h)}"/><path fill="#6E9A48" d="M0 -2C-3 -5 -5 -9 -4 -12C-2 -9 -1 -6 0 -2Z"/>`;
      for (let i = 0; i < 7; i++) {
        const y = -h * 0.45 - i * 1.7, x = (i % 2 ? 1 : -1) * 1.5;
        s += `<circle cx="${F(x)}" cy="${F(y)}" r="1.5" fill="#E37BAE"/><path fill="none" stroke="#E79BC0" stroke-width=".7" d="M${F(x + Math.sign(x) * 1.2)} ${F(y)}q${F(Math.sign(x) * 2)} 1 ${F(Math.sign(x) * 1.2)} 2.5"/>`;
      }
      return s;
    },
    sunflower(r) {
      const h = 8 + r() * 5;
      let f = "";
      for (let i = 0; i < 12; i++) f += `<path fill="#F3C83A" transform="rotate(${i * 30})" d="${PETAL(5, 1.6)}"/>`;
      return `<path fill="none" stroke="#5E8A3E" stroke-width="1.2" d="M0 0L0 ${F(-h)}"/><path fill="#7EA35A" d="M0 -1C-4 -2 -6 -5 -5 -6C-2 -5 -1 -3 0 -1ZM0 -1C4 -2 6 -5 5 -6C2 -5 1 -3 0 -1Z"/>` +
        `<g transform="translate(0 ${F(-h)}) scale(1 .7)">${f}<circle r="2.6" fill="#C98A2B"/></g>`;
    },
  };
  function colorado() {
    const r = seeded(53);
    const gy = (x) => 126 + 4.5 * Math.sin(x / 170 + 1.2) + 2.5 * Math.sin(x / 57);
    const slope = (x) => 92 + 8 * Math.sin(x / 85 + 0.4) + 5 * Math.sin(x / 29);
    let s = `<defs>${sky("csky", "sk0", "sk1")}
      <linearGradient id="cbark" x1="0" x2="1"><stop offset="0" stop-color="#FAF9F4"/><stop offset=".55" stop-color="#ECE9E0"/><stop offset="1" stop-color="#C4BFB2"/></linearGradient>
      <linearGradient id="cwat" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#86D8D6"/><stop offset="1" stop-color="#3A9CAD"/></linearGradient></defs>
      <rect width="${W}" height="${H}" fill="url(#csky)"/>
      <g class="day drift"><g fill="#FFFFFF" opacity=".85"><ellipse cx="300" cy="22" rx="34" ry="7"/><ellipse cx="322" cy="17" rx="18" ry="8"/><ellipse cx="282" cy="19" rx="14" ry="6"/>
        <ellipse cx="700" cy="30" rx="26" ry="5"/><ellipse cx="716" cy="26" rx="13" ry="6"/></g></g>
      <g class="night">${stars(r, 80, 70)}</g><g class="land">`;
    s += range(r, [[40, 48], [150, 32], [255, 42], [350, 24], [462, 12], [560, 30], [648, 16], [760, 36], [880, 26], [985, 42]], 92, "#9AABBF", 50, "#FBFCFD", 0.5);
    s += range(r, [[90, 66], [230, 58], [380, 70], [610, 62], [820, 56], [950, 66]], 98, "#7C8EA3");
    s += ground(slope, "#577F5C");
    for (let i = 0; i < 64; i++) {
      const x = r() * W, y = slope(x) + 1 + r() * 10, h = 8 + r() * 9 + (y - 90) * 0.25;
      s += `<path fill="${r() < 0.5 ? "#2C5443" : "#356049"}" transform="translate(${F(x)} ${F(y)})" d="${spire(h, h * 0.3)}"/>`;
    }
    s += ground((x) => 111 + 4 * Math.sin(x / 110) + 2 * Math.sin(x / 37 + 1), "#8BAF62");
    s += ground(gy, "#74A04C");
    // Conundrum Creek, the pools in their ring of rocks, and willows along the water
    s += `<path fill="none" stroke="#5FB7C4" stroke-width="3" stroke-linecap="round" d="M612 128C640 132 650 140 690 141S760 146 790 155"/>`;
    for (const [x, y, rx] of [[650, 124, 16], [700, 131, 13], [395, 122, 14], [355, 127, 11]])
      s += `<ellipse cx="${x}" cy="${y}" rx="${rx}" ry="${F(rx * 0.55)}" fill="#5E8C4C"/><ellipse cx="${x - 3}" cy="${y - 3}" rx="${F(rx * 0.6)}" ry="${F(rx * 0.35)}" fill="#76A35C"/>`;
    let rocks = "";
    for (let i = 0; i < 26; i++) {
      const a = (i / 26) * 2 * Math.PI, x = 515 + Math.cos(a) * 74, y = 122 + Math.sin(a) * 12.5, rx = 5 + r() * 5;
      rocks += `<ellipse cx="${F(x)}" cy="${F(y)}" rx="${F(rx)}" ry="${F(rx * 0.55)}" fill="${["#A39E93", "#8C877C", "#B5B0A4"][i % 3]}"/>`;
    }
    s += rocks + `<ellipse cx="515" cy="122" rx="68" ry="9.5" fill="url(#cwat)"/>` +
      `<path fill="none" stroke="#E6FBFA" stroke-width="1" opacity=".7" d="M470 120h22M520 124h30M488 126h14"/>` +
      `<ellipse cx="598" cy="131" rx="16" ry="4" fill="url(#cwat)"/>`;
    let steam = "";
    for (let i = 0; i < 7; i++) {
      const x = 465 + i * 17 + r() * 6;
      steam += `<path class="steam" style="--d:${F(i * 0.9 + r())}s" d="M${F(x)} 118c-5 -6 5 -10 0 -16c-5 -6 5 -10 0 -16"/>`;
    }
    // the aspen groves frame the panel; their leaves quake when the gust comes
    const leaves = [];
    let trunks = "";
    for (const x of [70, 104, 142, 184, 228, 778, 818, 858, 896, 934]) trunks += aspen(r, x + (r() - 0.5) * 8, gy(x) + 2, 5.5 + r() * 3, leaves);
    // wildflowers across the meadow, thinning out by the pools
    const kinds = ["columbine", "columbine", "columbine", "paintbrush", "paintbrush", "lupine", "lupine", "fireweed", "elephant", "sunflower", "sunflower"];
    let flowers = "";
    for (let i = 0; i < 56; i++) {
      const x = 6 + r() * (W - 12);
      if (x > 440 && x < 590 && r() < 0.8) continue;
      const y = gy(x) + 4 + r() * 14, kind = kinds[Math.floor(r() * kinds.length)];
      if (r() < 0.35) flowers += `<path fill="none" stroke="#5E9442" stroke-width="1" stroke-linecap="round" transform="translate(${F(x + 4)} ${F(y)})" d="${tuft(r, 6, 9)}"/>`;
      flowers += sway(x, y, (r() < 0.5 ? -1 : 1) * (5 + r() * 5), FLOWERS[kind](r));
    }
    return s + trunks + `</g><g class="leaves">${leaves.join("")}</g><g class="land">${flowers}</g>${steam}`;
  }

  // ================================================================ 2 Calibrate: the Mediterranean coast
  function mediterranean() {
    const r = seeded(71);
    const gy = (x) => 128 + 3 * Math.sin(x / 150 + 2) + 2 * Math.sin(x / 45);
    let s = `<defs>${sky("msky", "sk0", "sk1")}
      <linearGradient id="msea" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#6FB3D6"/><stop offset="1" stop-color="#2F7FAE"/></linearGradient>
      <linearGradient id="mpot" x1="0" x2="1"><stop offset="0" stop-color="#DE8A50"/><stop offset=".6" stop-color="#C9703A"/><stop offset="1" stop-color="#9C4F24"/></linearGradient></defs>
      <rect width="${W}" height="${H}" fill="url(#msky)"/>
      <g class="day"><circle cx="150" cy="28" r="11" fill="#FFF3D6"/><circle cx="150" cy="28" r="26" fill="#FFF0C8" opacity=".35"/></g>
      <g class="night">${stars(r, 60, 60)}<circle cx="150" cy="26" r="8" class="moon"/></g><g class="land">`;
    s += `<rect y="66" width="${W}" height="40" fill="url(#msea)"/>`;
    let glints = "";
    for (let i = 0; i < 26; i++) glints += `<path class="glint" style="--d:${F(r() * 4)}s" d="M${F(r() * W)} ${F(70 + r() * 18)}h${F(4 + r() * 8)}"/>`;
    s += `<g fill="none" stroke="#FFFFFF" stroke-width="1" stroke-linecap="round">${glints}</g>`;
    s += `<path fill="#A9AE8A" d="M-20 70C40 58 110 52 170 58S270 76 330 96L330 ${H + 5}L-20 ${H + 5}Z"/>`;
    s += `<path fill="#9FA67E" d="M600 98C650 74 740 58 820 56S960 64 1020 60L1020 ${H + 5}L600 ${H + 5}Z"/>`;
    s += ground((x) => 100 + 9 * Math.sin(x / 120 + 1) + 5 * Math.sin(x / 40), "#CDBF8C");
    for (const [x, h] of [[255, 52], [278, 40], [640, 46], [700, 58], [726, 44], [960, 50]]) {
      const y = 100 + 9 * Math.sin(x / 120 + 1) + 5 * Math.sin(x / 40) + 3;
      s += sway(x, y, 1.6, `<path fill="#2E4A33" d="M0 0C-5 -${F(h * 0.3)} -4.5 -${F(h * 0.75)} 0 -${h}C4.5 -${F(h * 0.75)} 5 -${F(h * 0.3)} 0 0Z"/><path fill="#3D5C40" d="M0 -2C2.5 -${F(h * 0.3)} 2.4 -${F(h * 0.7)} 0 -${F(h * 0.95)}C1 -${F(h * 0.6)} 1 -${F(h * 0.3)} 0 -2Z"/>`);
    }
    for (let i = 0; i < 14; i++) {
      const x = r() * W, y = 104 + 9 * Math.sin(x / 120 + 1) + 5 * Math.sin(x / 40) + r() * 6;
      s += `<ellipse cx="${F(x)}" cy="${F(y)}" rx="${F(6 + r() * 6)}" ry="${F(3 + r() * 2)}" fill="${r() < 0.5 ? "#7F8F5B" : "#8E9A66"}"/>`;
    }
    // a dry-stone wall, then the field
    let wall = "";
    for (let x = -10; x < W + 10; ) {
      const w = 12 + r() * 10, y = 112 + 2 * Math.sin(x / 90);
      wall += `<rect x="${F(x)}" y="${F(y - 5 - r() * 3)}" width="${F(w)}" height="${F(7 + r() * 2)}" rx="3" fill="${["#DCCFB6", "#CFC0A3", "#E4D9C3"][Math.floor(r() * 3)]}" stroke="#B5A486" stroke-width=".6"/>`;
      x += w + 1;
    }
    s += wall + ground(gy, "#D9C79A");
    // the olive tree: a twisted trunk and silver-green leaves that flash as the gust turns them
    s += `<path fill="#7A6A56" d="M196 132C200 118 186 106 194 92C198 84 210 82 214 74L222 76C218 86 210 92 212 100C214 108 226 112 224 132Z"/>` +
      `<path fill="none" stroke="#6A5B48" stroke-width="3" stroke-linecap="round" d="M206 96C190 86 176 80 160 78M212 88C226 76 244 72 262 70M214 80C210 66 204 58 196 50M218 78C232 62 236 52 238 44"/>` +
      `<path fill="none" stroke="#5C4E3D" stroke-width="1" d="M202 130C206 118 196 108 202 96M214 128C216 116 208 110 210 100"/>`;
    for (const [x, y, rx, ry] of [[162, 70, 30, 16], [205, 46, 34, 18], [252, 60, 34, 17], [228, 36, 24, 13], [180, 54, 26, 14]])
      s += `<ellipse cx="${x}" cy="${y}" rx="${rx}" ry="${ry}" fill="#8F9C70" opacity=".9"/><ellipse cx="${x - 4}" cy="${y - 4}" rx="${F(rx * 0.7)}" ry="${F(ry * 0.6)}" fill="#A3AF84" opacity=".85"/>`;
    let olives = "";
    for (let i = 0; i < 46; i++) {
      const a = r() * 2 * Math.PI, cx = 208 + Math.cos(a) * (40 + r() * 48), cy = 56 + Math.sin(a) * (16 + r() * 18);
      olives += sway(cx, cy, (r() < 0.5 ? -1 : 1) * (12 + r() * 12), `<path fill="${["#9AA57A", "#B5BE94", "#D1D6BF", "#87956A"][Math.floor(r() * 4)]}" d="${PETAL(9, 1.7)}"/>`, (r() - 0.5) * 160, 0, "flip");
      if (i % 6 === 0) olives += `<ellipse cx="${F(cx + 2)}" cy="${F(cy + 3)}" rx="1.7" ry="2.2" fill="${r() < 0.5 ? "#4A3A52" : "#7F8E45"}"/>`;
    }
    s += olives;
    // rosemary at the left edge
    for (const x of [30, 62, 96]) {
      let o = "";
      for (let k = 0; k < 6; k++) {
        const a = -30 + k * 12 + (r() - 0.5) * 8, L = 18 + r() * 10;
        o += `<path fill="none" stroke="#4E6C48" stroke-width="1.1" d="M0 0L${F(Math.sin(a * RAD) * L)} ${F(-Math.cos(a * RAD) * L)}"/>`;
        for (let t = 0.25; t < 1; t += 0.12) {
          const px = Math.sin(a * RAD) * L * t, py = -Math.cos(a * RAD) * L * t;
          o += `<path fill="#3F5F3D" transform="translate(${F(px)} ${F(py)}) rotate(${F(a - 55)})" d="${PETAL(3.4, 0.6)}"/><path fill="#3F5F3D" transform="translate(${F(px)} ${F(py)}) rotate(${F(a + 55)})" d="${PETAL(3.4, 0.6)}"/>`;
          if (r() < 0.2) o += `<circle cx="${F(px + 1.5)}" cy="${F(py)}" r="1.1" fill="#A9BEEA"/>`;
        }
      }
      s += sway(x, gy(x) + 4, 4 + r() * 3, o);
    }
    // the lavender field: grey-green mounds and purple spikes
    let lav = "";
    for (let row = 0; row < 3; row++) {
      for (let x = 330 + row * 14; x < 820; x += 36 + r() * 8) {
        const y = gy(x) + 2 + row * 7;
        lav += `<ellipse cx="${F(x)}" cy="${F(y - 2)}" rx="13" ry="5" fill="${row % 2 ? "#8C9C80" : "#9AAA8C"}"/>`;
        let clump = "";                           // the clump's spikes sway together
        for (let k = 0; k < 7; k++) {
          const a = -36 + k * 12 + (r() - 0.5) * 6, L = 14 + r() * 6;
          let sp = `<path fill="none" stroke="#7D8C70" stroke-width=".9" d="M0 0L0 ${F(-L)}"/>`;
          for (let t = 0; t < 5; t++) sp += `<ellipse cx="0" cy="${F(-L + t * 1.6)}" rx="${F(1.3 + t * 0.12)}" ry="1.2" fill="${t < 2 ? "#A68BD8" : "#8565BE"}"/>`;
          clump += `<g transform="translate(${F((k - 3) * 2.4)} 0) rotate(${F(a * 0.6)})">${sp}</g>`;
        }
        lav += sway(x, y - 3, (r() < 0.5 ? -1 : 1) * (6 + r() * 4), clump);
      }
    }
    s += lav;
    // a lemon tree in a terracotta pot, like the one this app waters
    let crown = `<path fill="none" stroke="#6B5640" stroke-width="2.4" d="M0 0V-26M0 -18L-8 -28M0 -20L9 -30"/>`;
    for (const [x, y, rx] of [[0, -38, 17], [-12, -32, 11], [12, -33, 12], [0, -48, 11]]) crown += `<ellipse cx="${x}" cy="${y}" rx="${rx}" ry="${F(rx * 0.85)}" fill="#4F8A3E"/>`;
    for (const [x, y] of [[-12, -30], [-4, -42], [8, -36], [14, -28], [3, -50], [-9, -45]]) crown += `<ellipse cx="${x}" cy="${y}" rx="2.9" ry="2.3" fill="#F3D33C" stroke="#D9B522" stroke-width=".4"/>`;
    s += sway(862, gy(862) - 22, 2.5, crown) +
      `<path fill="url(#mpot)" d="M844 ${F(gy(862) - 24)}H880L876 ${F(gy(862) + 2)}H848Z"/><rect x="841" y="${F(gy(862) - 27)}" width="42" height="6" rx="1.5" fill="#D8804A"/>`;
    return s + `</g>`;
  }

  // ================================================================ 3 Pump: the Costa Rica rainforest
  const MON = "M0 0C-8 4 -26 6 -30 -10C-34 -26 -22 -50 0 -60C22 -50 34 -26 30 -10C26 6 8 4 0 0Z";
  function monsteraMask() {
    // the cuts and holes of a monstera leaf, in the leaf's own coordinates
    const bez = (a, b, c, d, t) => a * (1 - t) ** 3 + 3 * b * t * (1 - t) ** 2 + 3 * c * t * t * (1 - t) + d * t ** 3;
    const edge = (seg, t, side) => {
      const P = seg === 1 ? [[0, 0], [-8, 4], [-26, 6], [-30, -10]] : [[-30, -10], [-34, -26], [-22, -50], [0, -60]];
      return [side * bez(P[0][0], P[1][0], P[2][0], P[3][0], t), bez(P[0][1], P[1][1], P[2][1], P[3][1], t)];
    };
    let cuts = "", holes = "";
    for (const side of [-1, 1]) {
      for (const [seg, t] of [[1, 0.7], [2, 0.08], [2, 0.3], [2, 0.5], [2, 0.68]]) {
        const [ex, ey] = edge(seg, t, side), ix = ex * 0.38, iy = ey * 0.88 - 5;
        cuts += `M${F(ex * 1.1)} ${F(ey)}L${F(ix)} ${F(iy)}`;
        holes += `<ellipse cx="${F(ex * 0.22)}" cy="${F(ey * 0.85 + 2)}" rx="1.6" ry="2.6" fill="#000"/>`;
      }
    }
    return `<mask id="jmon" maskUnits="userSpaceOnUse" x="-40" y="-70" width="80" height="80"><path fill="#fff" d="${MON}"/>` +
      `<path fill="none" stroke="#000" stroke-width="3.4" stroke-linecap="round" d="${cuts}"/>${holes}</mask>`;
  }
  function heliconia(r, n, dir) {
    // alternating red bracts with yellow lips on a zigzag stem; dir -1 grows up, 1 hangs down
    let s = "", y = 0;
    const node = [];
    for (let i = 0; i < n; i++) { y += dir * (8 - i * 0.4); node.push([(i % 2 ? 1 : -1) * 2.2, y]); }
    s += `<path fill="none" stroke="#C2402F" stroke-width="1.6" d="M0 0L${pts(node)}"/>`;
    node.forEach(([x, ny], i) => {
      const side = i % 2 ? 1 : -1, L = 15 - i * 1.1, a = dir < 0 ? side * 62 : 180 - side * 62;
      s += `<g transform="translate(${F(x)} ${F(ny)}) rotate(${F(a)})"><path fill="#D8352B" d="M0 0C${F(L * 0.25)} -4 ${F(L * 0.7)} -5 ${F(L)} -7C${F(L * 0.75)} -1 ${F(L * 0.4)} 2.5 0 2Z"/>` +
        `<path fill="none" stroke="#F4C443" stroke-width="1.3" stroke-linecap="round" d="M${F(L * 0.15)} -2.4C${F(L * 0.45)} -4.2 ${F(L * 0.75)} -5.2 ${F(L)} -7"/>` +
        `<path fill="none" stroke="#5E9C42" stroke-width=".9" d="M${F(L * 0.82)} -5.6L${F(L)} -7"/></g>`;
    });
    return s;
  }
  function bromeliad(r, size) {
    let s = "";
    for (let i = 0; i < 12; i++) {
      const a = -80 + (i / 11) * 160 + (r() - 0.5) * 8, L = size * (0.75 + r() * 0.4);
      s += `<path fill="${i % 2 ? "#4C9548" : "#3E8240"}" transform="rotate(${F(a)})" d="M-1.6 0C-2.4 ${F(-L * 0.4)} -1.4 ${F(-L * 0.8)} ${F(a > 0 ? 3 : -3)} ${F(-L)}C1.6 ${F(-L * 0.75)} 2.2 ${F(-L * 0.4)} 1.6 0Z"/>`;
    }
    for (let i = 0; i < 7; i++) s += `<path fill="${i % 2 ? "#E0423E" : "#C8303A"}" transform="translate(0 -3) rotate(${-48 + i * 16})" d="${PETAL(size * 0.55, 2.4)}"/>`;
    return s;
  }
  const EAR = "M0 0C-12 6 -24 -8 -18 -24C-14 -34 -4 -42 0 -52C4 -42 14 -34 18 -24C24 -8 12 6 0 0Z";
  const HEART = "M0 0C3 -1 6 -4 5 -7C4 -9 1 -8 0 -6C-1 -8 -4 -9 -5 -7C-6 -4 -3 -1 0 0Z";
  function jungle() {
    const r = seeded(97);
    let s = `<defs>${sky("jsky", "sk0", "sk1")}${monsteraMask()}
      <linearGradient id="jmonf" x1="0" y1="1" x2="0" y2="0"><stop offset="0" stop-color="#1F5E33"/><stop offset="1" stop-color="#2F8448"/></linearGradient>
      <linearGradient id="jear" x1="0" y1="1" x2="0" y2="0"><stop offset="0" stop-color="#2D7040"/><stop offset="1" stop-color="#4C9A55"/></linearGradient>
      <linearGradient id="jmist" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#FFFFFF" stop-opacity="0"/><stop offset=".5" stop-color="#FFFFFF" stop-opacity=".55"/><stop offset="1" stop-color="#FFFFFF" stop-opacity="0"/></linearGradient>
      <linearGradient id="jray" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#FFFBE0" stop-opacity=".55"/><stop offset="1" stop-color="#FFFBE0" stop-opacity="0"/></linearGradient>
      <g id="jmonleaf"><g mask="url(#jmon)"><path fill="url(#jmonf)" d="${MON}"/><path fill="none" stroke="#5FA36E" stroke-width="1" opacity=".8" d="M0 0V-57"/></g></g>
      <g id="jearleaf"><path fill="url(#jear)" d="${EAR}"/><path fill="none" stroke="#8CC48A" stroke-width=".9" opacity=".7" d="M0 -2V-48M0 -14L-12 -22M0 -22L-12 -32M0 -14L12 -22M0 -22L12 -32"/></g></defs>
      <rect width="${W}" height="${H}" fill="url(#jsky)"/><g class="land">`;
    // far cloud forest in the mist, then the middle storey
    let far = "";
    for (let x = -10; x < W + 20; x += 16 + r() * 10) far += `<circle cx="${F(x)}" cy="${F(50 + r() * 14)}" r="${F(15 + r() * 10)}"/>`;
    s += `<g fill="#AACDA6">${far}</g><rect y="44" width="${W}" height="40" fill="#AACDA6"/>`;
    s += `<rect class="mist" x="-60" y="36" width="${W + 120}" height="34" fill="url(#jmist)"/>`;
    let mid = "";
    for (let x = -10; x < W + 20; x += 18 + r() * 12) mid += `<circle cx="${F(x)}" cy="${F(76 + r() * 12)}" r="${F(17 + r() * 12)}"/>`;
    s += `<g fill="#80B47F">${mid}</g><rect y="84" width="${W}" height="70" fill="#80B47F"/>`;
    for (const x of [170, 560, 760]) s += `<path fill="#617050" opacity=".5" d="M${x - 4} ${H}L${x - 3} 64L${x + 3} 64L${x + 4} ${H}Z"/>`;
    // sun shafts through the canopy
    s += `<g class="day">${[[250, 40], [520, 30], [720, 46]].map(([x, w]) => `<path fill="url(#jray)" d="M${x} 0H${x + w}L${x + w + 70} ${H}H${x + 40}Z"/>`).join("")}</g>`;
    // a darker understorey of big leaves
    let under = "";
    for (let i = 0; i < 26; i++) {
      const x = i * 40 + r() * 20, y = 112 + r() * 16, a = (r() - 0.5) * 90, sc = 0.55 + r() * 0.35;
      under += `<path fill="${r() < 0.5 ? "#5E9F62" : "#6AAA6A"}" transform="translate(${F(x)} ${F(y)}) rotate(${F(a)}) scale(${F(sc)})" d="${r() < 0.5 ? EAR : PETAL(46, 14)}"/>`;
    }
    s += under;
    // tree ferns and a palm in the middle storey
    for (const [x, h] of [[262, 78], [690, 70]]) {
      const top = H - h;
      s += `<path fill="none" stroke="#5A4836" stroke-width="3.2" d="M${x} ${H}Q${x - 4} ${F(top + h * 0.5)} ${x} ${top}"/>`;
      for (let k = 0; k < 9; k++) {
        const a = -140 + k * 35 + (r() - 0.5) * 10;
        s += sway(x, top, (r() < 0.5 ? -1 : 1) * 4, frond(32 + r() * 8, a < 0 ? -50 : 50, 12, 6, k % 2 ? "#5CA557" : "#4E9A4C", 0.3), a, 0.05 * k);
      }
    }
    {
      const x = 842, top = 40;
      s += `<path fill="none" stroke="#7B7154" stroke-width="3.6" d="M${x + 12} ${H}Q${x + 10} 96 ${x} ${top}"/>`;
      for (let k = 0; k < 8; k++) {
        const a = -105 + k * 30;
        s += sway(x, top, 4, frond(42 + r() * 8, a < 0 ? -55 : 55, 16, 7, k % 2 ? "#4D9A4E" : "#5FAE5C", 0.25), a);
      }
      s += `<g fill="#C8A23A">${[[-4, 4], [2, 6], [7, 3]].map(([dx, dy]) => `<circle cx="${x + dx}" cy="${top + dy}" r="2.2"/>`).join("")}</g>`;
    }
    // a mossy trunk with a branch of bromeliads and a philodendron climbing it
    s += `<path fill="#5B4A35" d="M368 ${H}C372 110 366 60 372 -4H384C380 60 386 110 384 ${H}Z"/>` +
      `<path fill="#6F9B46" d="M368 120q6 -8 14 -2q3 6 -2 10q-8 2 -12 -8ZM370 70q5 -6 12 -1q2 5 -3 8q-6 1 -9 -7Z"/>` +
      `<path fill="#5B4A35" d="M382 92C420 86 470 88 520 92L518 98C470 95 420 95 382 100Z"/><path fill="#6F9B46" d="M392 90q30 -6 60 -2q30 -2 60 2q-30 3 -120 2Z"/>`;
    for (let k = 0; k < 7; k++) {
      const y = 140 - k * 18, side = k % 2 ? 1 : -1;
      s += sway(376 + side * 4, y, 4, `<path fill="#2F7E45" transform="rotate(${side * 70}) scale(1.6)" d="${HEART}"/>`);
    }
    s += sway(440, 90, 3, bromeliad(r, 16)) + sway(494, 93, 3, bromeliad(r, 11));
    // lianas hanging from the canopy, with little heart leaves and a few orchids
    for (const x of [60, 200, 452, 610, 925]) {
      const len = 50 + r() * 40;
      let o = `<path fill="none" stroke="#6E5A3C" stroke-width="1.4" d="M0 -2C6 ${F(len * 0.3)} -6 ${F(len * 0.6)} 2 ${F(len)}"/>`;
      for (let t = 0.15; t < 1; t += 0.14) {
        const px = Math.sin(t * 9) * 3, py = len * t, side = Math.round(t * 10) % 2 ? 1 : -1;
        o += `<path fill="#3F8E45" transform="translate(${F(px)} ${F(py)}) rotate(${side * 120})" d="${HEART}"/>`;
        if (r() < 0.25) o += `<g transform="translate(${F(px - side * 4)} ${F(py + 2)})"><circle r="1.8" fill="#F3B7D6"/><circle r=".8" fill="#B3367C"/></g>`;
      }
      s += sway(x, 0, (r() < 0.5 ? -1 : 1) * 4, o);
    }
    // heliconias: two hanging lobster claws, one upright among paddle leaves
    for (const [x, a, L] of [[588, -14, 72], [632, 12, 66], [566, -34, 56], [654, 30, 50]]) {
      s += sway(x, H + 4, 3, `<path fill="none" stroke="#3D7A3A" stroke-width="2" d="M0 0V-24"/><path fill="#3F8E45" d="M0 -22C14 -34 14 -${L - 14} 0 -${L}C-14 -${L - 14} -14 -34 0 -22Z"/>` +
        `<path fill="none" stroke="#7DBB72" stroke-width=".9" d="M0 -22V-${L - 2}"/><path fill="none" stroke="#2F7036" stroke-width=".6" d="M0 -30l9 -4M0 -38l10 -4M0 -46l9 -4M0 -30l-9 -4M0 -38l-10 -4M0 -46l-9 -4"/>`, a);
    }
    s += sway(612, 112, 3, heliconia(r, 6, -1));
    s += sway(960, 6, 3, `<path fill="none" stroke="#5E6E3C" stroke-width="1.4" d="M0 0V10"/><g transform="translate(0 10)">${heliconia(r, 7, 1)}</g>`, 0, 0.2);
    s += sway(318, 0, 3, `<path fill="none" stroke="#5E6E3C" stroke-width="1.4" d="M0 0V16"/><g transform="translate(0 16)">${heliconia(r, 6, 1)}</g>`, 0, 0.2);
    // the foreground: monsteras, elephant ears, a ground bromeliad and ferns
    for (const [x, y, a, sc] of [[108, H + 8, -26, 1.15], [168, H + 6, 16, 1.0], [232, H + 12, -4, 0.85], [748, H + 8, 24, 1.05], [900, H + 8, -18, 1.1], [962, H + 10, 20, 0.9]])
      s += sway(x, y, (a < 0 ? -1 : 1) * 4, `<path fill="none" stroke="#2F6E3B" stroke-width="2" d="M0 0Q2 -20 0 -${F(28 * sc)}"/><g transform="translate(0 -${F(28 * sc)}) scale(${sc})"><use href="#jmonleaf"/></g>`, a);
    for (const [x, a, sc] of [[300, -20, 0.9], [330, 14, 1.05], [520, -10, 0.95], [806, -24, 0.85]])
      s += sway(x, H + 6, (a < 0 ? -1 : 1) * 4, `<path fill="none" stroke="#3A7A44" stroke-width="2" d="M0 0Q-2 -16 0 -${F(30 * sc)}"/><g transform="translate(0 -${F(30 * sc)}) scale(${sc})"><use href="#jearleaf"/></g>`, a);
    s += sway(452, H + 2, 3, bromeliad(r, 22));
    let ferns = "";
    for (const [x, n] of [[400, 7], [560, 6], [700, 7], [40, 6], [860, 6]])
      for (let k = 0; k < n; k++) {
        const a = -70 + (k / (n - 1)) * 140;
        ferns += sway(x, H + 2, (a < 0 ? -1 : 1) * 5, frond(28 + r() * 12, a * 0.7, 13, 5.5, k % 2 ? "#4E9C4A" : "#5DAF57"), a * 0.6);
      }
    s += ferns;
    s += `<path fill="#2E5A33" d="M-20 ${H}Q100 141 220 146T480 144T760 145T1020 143V${H + 5}H-20Z"/>`;
    // drips fall from leaf tips as the gust shakes them
    let drips = "";
    for (const [x, y] of [[84, 72], [182, 84], [232, 100], [760, 80], [884, 76], [600, 62], [436, 76], [520, 104]])
      drips += `<circle class="dew" cx="${x}" cy="${y}" r="2.4" style="--d:${gust(x, 0.35)}"/>`;
    return s + `</g>${drips}`;
  }

  // ================================================================ Model: the Pacific Northwest rainforest
  function northwest() {
    const r = seeded(113);
    const gy = (x) => 132 + 3 * Math.sin(x / 140 + 0.5) + 2 * Math.sin(x / 47);
    let s = `<defs>${sky("nsky", "sk0", "sk1")}
      <linearGradient id="nbark" x1="0" x2="1"><stop offset="0" stop-color="#7A5C46"/><stop offset=".5" stop-color="#6A4C38"/><stop offset="1" stop-color="#4A3426"/></linearGradient>
      <linearGradient id="nfog" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#F4F7F6" stop-opacity="0"/><stop offset=".55" stop-color="#F4F7F6" stop-opacity=".7"/><stop offset="1" stop-color="#F4F7F6" stop-opacity="0"/></linearGradient></defs>
      <rect width="${W}" height="${H}" fill="url(#nsky)"/><g class="land">`;
    // three rows of conifers fading into the fog
    for (const [fill, n, w0, alpha] of [["#B7C6C8", 22, 8, 0.9], ["#93A8AA", 16, 12, 0.95]]) {
      let row = "";
      for (let i = 0; i < n; i++) {
        const x = (i + r() * 0.8) * (W / n), w = w0 * (0.7 + r() * 0.6), top = 4 + r() * 20;
        row += `<path d="M${F(x - w * 0.18)} ${H}L${F(x - w * 0.12)} ${F(top + 8)}L${F(x)} ${F(top)}L${F(x + w * 0.12)} ${F(top + 8)}L${F(x + w * 0.18)} ${H}Z"/>`;
        for (let k = 0; k < 4; k++) { const y = top + 14 + k * 16; row += `<path d="M${F(x)} ${F(y - 10)}L${F(x + w * (1 + k * 0.25))} ${F(y + 4)}L${F(x - w * (1 + k * 0.25))} ${F(y + 4)}Z"/>`; }
      }
      s += `<g fill="${fill}" opacity="${alpha}">${row}</g><rect class="mist" x="-60" y="${F(40 + r() * 40)}" width="${W + 120}" height="40" fill="url(#nfog)"/>`;
    }
    s += ground((x) => 120 + 4 * Math.sin(x / 90) + 2 * Math.sin(x / 30), "#6F8E62");
    // two big trunks: a cedar and a Douglas fir, with moss and hanging lichen
    for (const [x, w, flare] of [[150, 30, 14], [848, 26, 10]]) {
      const yb = gy(x) + 4;
      s += `<path fill="url(#nbark)" d="M${x - w / 2 - flare} ${F(yb)}Q${x - w / 2} ${F(yb - 14)} ${x - w / 2} ${F(yb - 30)}L${x - w / 2 + 2} -5L${x + w / 2 - 2} -5L${x + w / 2} ${F(yb - 30)}Q${x + w / 2} ${F(yb - 14)} ${x + w / 2 + flare} ${F(yb)}Z"/>`;
      let bark = "";
      for (let k = 0; k < 7; k++) { const bx = x - w / 2 + 3 + k * (w - 6) / 6 + (r() - 0.5) * 2; bark += `M${F(bx)} -5C${F(bx + 1)} 40 ${F(bx - 1)} 80 ${F(bx + (bx - x) * 0.3)} ${F(yb - 4)}`; }
      s += `<path fill="none" stroke="#3E2C20" stroke-width="1" opacity=".55" d="${bark}"/>`;
      for (const [my, mw] of [[30, 0.7], [62, 0.5], [yb - 16, 1.1]])
        s += `<path fill="#86A944" d="M${F(x - w * 0.5 * mw - 2)} ${F(my)}q${F(w * 0.25 * mw)} -6 ${F(w * 0.5 * mw)} -2q${F(w * 0.3 * mw)} -6 ${F(w * 0.5 * mw + 4)} 1q-2 5 ${F(-w * mw)} 3Z"/>`;
      let lichen = "";
      for (let k = 0; k < 5; k++) { const lx = k * 4 - 8, ll = 10 + r() * 12; lichen += `M${F(lx)} 2q-2 ${F(ll / 2)} 1 ${F(ll)}`; }
      s += `<path fill="none" stroke="#5A4232" stroke-width="2" d="M${x - w / 2} 22L${x - w / 2 - 24} 16"/>` +
        sway(x - w / 2 - 6, 18, 5, `<path fill="none" stroke="#C9D1A0" stroke-width="1.1" stroke-linecap="round" d="${lichen}"/>`);
    }
    s += ground(gy, "#56784A");
    // a nurse log with moss, seedlings and mushrooms
    s += `<path fill="#6E5440" d="M420 132C420 122 440 118 460 118H690C700 118 708 124 708 132C708 140 700 144 690 144H460C440 144 420 142 420 132Z"/>` +
      `<ellipse cx="694" cy="131" rx="12" ry="13" fill="#B9946C"/><ellipse cx="694" cy="131" rx="7" ry="8" fill="none" stroke="#8E6C4A" stroke-width="1"/><ellipse cx="694" cy="131" rx="3" ry="3.5" fill="none" stroke="#8E6C4A" stroke-width="1"/>` +
      `<path fill="#7FA344" d="M440 122C470 112 520 116 560 114S650 116 682 120C660 124 520 124 440 126Z"/>`;
    for (const x of [520, 590]) s += sway(x, 116, 5, `<path fill="none" stroke="#5B7A3A" stroke-width="1" d="M0 0V-12"/><path fill="#4E8A3E" d="M0 -12L-5 -6H5Z"/><path fill="#5A9A46" d="M0 -16L-3.6 -10H3.6Z"/>`);
    for (const [x, c] of [[470, "#D9762E"], [478, "#E28A3C"], [650, "#C9682A"]])
      s += `<path fill="#EFE3C8" d="M${x - 0.8} 124V117H${x + 0.8}V124Z"/><path fill="${c}" d="M${x - 4.5} 117.5C${x - 4} 113 ${x + 4} 113 ${x + 4.5} 117.5Z"/>`;
    // sword ferns, foxglove, trillium and a skunk cabbage by the wet ground
    for (const [x, n, L] of [[96, 9, 40], [262, 8, 36], [352, 7, 30], [760, 9, 42], [920, 8, 34]])
      for (let k = 0; k < n; k++) {
        const a = -72 + (k / (n - 1)) * 144;
        s += sway(x, gy(x) + 6, (a < 0 ? -1 : 1) * 5, frond(L * (0.8 + r() * 0.3), a * 0.75, 15, 5, k % 2 ? "#3E7A3C" : "#4A8A44"), a * 0.55);
      }
    for (const x of [300, 740]) {
      let o = `<path fill="none" stroke="#4E7A3A" stroke-width="1.2" d="M0 0V-46"/>`;
      for (let k = 0; k < 9; k++) {
        const y = -16 - k * 3.4, side = k % 2 ? 1 : -1;
        o += `<path fill="${k > 6 ? "#B04A87" : "#C962A0"}" transform="translate(${side * 1.6} ${F(y)}) rotate(${side * 70})" d="M0 0C1.4 -1 4 -1.2 5.6 -.4C4.6 1.2 3 2 0 1.6Z"/>`;
      }
      o += `<path fill="#5A8C46" d="M0 -2C-8 -4 -12 -10 -10 -12C-5 -10 -2 -6 0 -2ZM0 -3C8 -5 12 -11 10 -13C5 -11 2 -7 0 -3Z"/>`;
      s += sway(x, gy(x) + 6, 4, o);
    }
    for (const x of [190, 560, 820, 905]) {
      let o = `<path fill="none" stroke="#4A7A3A" stroke-width="1" d="M0 0V-10"/>`;
      for (let k = 0; k < 3; k++) o += `<path fill="#4F8A3E" transform="translate(0 -9) rotate(${60 + k * 120})" d="${PETAL(8, 3.6)}"/>`;
      for (let k = 0; k < 3; k++) o += `<path fill="#FFFFFF" stroke="#E2E6DE" stroke-width=".5" transform="translate(0 -11) rotate(${k * 120})" d="${PETAL(6, 2.8)}"/>`;
      s += sway(x, gy(x) + 8, 4, o + `<circle cx="0" cy="-11" r="1" fill="#E9D46A"/>`);
    }
    s += sway(398, gy(398) + 8, 3, `<path fill="#5E9A44" d="M0 0C-10 -6 -12 -22 -4 -30C0 -20 2 -10 0 0Z"/><path fill="#6AA84C" d="M0 0C10 -6 12 -20 6 -28C2 -18 0 -10 0 0Z"/><path fill="#F0D23C" d="M-1 -2C-5 -10 -3 -18 1 -22C4 -16 3 -8 1 -2Z"/>`);
    let drips = "";
    for (const [x, y] of [[112, 112], [268, 116], [784, 108], [930, 116]]) drips += `<circle class="dew" cx="${x}" cy="${y}" r="2.2" style="--d:${gust(x, 0.35)}"/>`;
    return s + `</g>${drips}`;
  }

  // ================================================================ faint big plants at the sides of each page
  const SIDE = {
    data: [
      `<g transform="translate(30 30) scale(1.6)"><ellipse cx="60" cy="140" rx="34" ry="48"/><ellipse transform="rotate(-24 34 76)" cx="34" cy="76" rx="24" ry="34"/><ellipse transform="rotate(22 92 70)" cx="92" cy="70" rx="26" ry="36"/><ellipse transform="rotate(-10 70 22)" cx="70" cy="22" rx="18" ry="24"/></g>`,
      `<g transform="translate(40 0)"><path d="M90 400V120a26 26 0 0 1 52 0V400Z"/><path d="M150 400V60a26 26 0 0 1 52 0V400Z"/><path d="M210 400V160a24 24 0 0 1 48 0V400Z"/><path d="M40 400V200a22 22 0 0 1 44 0V400Z"/></g>`,
    ],
    setup: [
      `<g transform="translate(150 150)">${[0, 72, 144, 216, 288].map((a) => `<path transform="rotate(${a + 36})" d="${PETAL(120, 42)}"/>`).join("")}<path d="M-30 -20q-40 -80 -10 -130M30 -20q40 -80 10 -130M0 -30q0 -90 0 -130" fill="none" stroke="currentColor" stroke-width="14" stroke-linecap="round"/></g>`,
      `<g><path d="M120 400L128 0H150L156 400Z"/><path d="M210 400L216 30H236L242 400Z"/>${Array.from({ length: 22 }, (_, i) => `<path transform="translate(${80 + (i * 53) % 200} ${30 + (i * 37) % 200}) rotate(${(i * 47) % 90 - 45}) scale(3.4)" d="${ASPEN_LEAF}"/>`).join("")}</g>`,
    ],
    calibrate: [
      `<g transform="translate(120 330) rotate(-35)"><path d="M0 0V-300" fill="none" stroke="currentColor" stroke-width="8"/>${Array.from({ length: 9 }, (_, i) => `<path transform="translate(0 ${-60 - i * 26}) rotate(${i % 2 ? 50 : -50})" d="${PETAL(90 - i * 6, 14)}"/>`).join("")}</g>`,
      `<g transform="translate(200 390)">${[-20, -8, 4, 16].map((a, i) => `<g transform="rotate(${a})"><path d="M0 0V-${300 - i * 30}" fill="none" stroke="currentColor" stroke-width="6"/>${Array.from({ length: 9 }, (_, k) => `<ellipse cy="-${300 - i * 30 - k * 14}" rx="${10 + k}" ry="9"/>`).join("")}</g>`).join("")}</g>`,
    ],
    pump: [
      `<g transform="translate(150 20) rotate(160)">${frond(300, 30, 16, 60, "currentColor")}</g>`,
      `<g transform="translate(200 380) scale(5.6)"><g><path fill-rule="evenodd" d="${MON}M-12 -30a3 4.5 0 1 0 .1 0ZM12 -30a3 4.5 0 1 0 .1 0ZM-10 -45a2.4 3.6 0 1 0 .1 0ZM10 -45a2.4 3.6 0 1 0 .1 0Z"/></g></g>`,
    ],
    model: [
      `<g transform="translate(60 0)"><path d="M90 0V400H130V0Z"/>${Array.from({ length: 7 }, (_, i) => `<path transform="translate(110 ${40 + i * 50}) rotate(${i % 2 ? 70 : -70})" d="${PETAL(140 - i * 8, 18)}"/>`).join("")}</g>`,
      `<g transform="translate(220 400)">${[-60, -36, -12, 12, 36].map((a) => `<g transform="rotate(${a})">${frond(330, a * 0.4, 18, 40, "currentColor")}</g>`).join("")}</g>`,
    ],
  };

  // ================================================================ putting it on the page
  const SCENES = {
    data: () => desert(bloomState()), setup: colorado, calibrate: mediterranean, pump: jungle, model: northwest,
  };
  const CAPTION = {
    data: () => BLOOM_TEXT[bloomState()],
    setup: () => "Colorado · aspens, columbines, paintbrush and lupine around Conundrum Hot Springs",
    calibrate: () => "Mediterranean coast · olive, cypress, lavender, rosemary and a lemon tree in a pot",
    pump: () => "Costa Rica rainforest · monstera, heliconia, bromeliads, tree ferns and lianas",
    model: () => "Pacific Northwest rainforest · cedars, sword ferns, moss and trillium in the fog",
  };
  // the slim panel above the footer: the vine's leaves take the shape of each climate's plants
  const FOOT = { home: "blade", data: "narrow", setup: "round", calibrate: "narrow", pump: "heart", model: "oval" };

  function draw(tab) {
    const el = document.querySelector(`#tab-${tab} .scene`);
    if (!el) return;
    el.dataset.state = tab === "data" ? bloomState() : "";
    el.innerHTML = `<svg viewBox="0 0 ${W} ${H}" preserveAspectRatio="xMidYMax slice" focusable="false">${SCENES[tab]()}</svg>`;
    if (el.nextElementSibling?.classList.contains("scap")) el.nextElementSibling.textContent = CAPTION[tab]();
  }
  function side(tab) {
    const art = document.getElementById("climateArt");
    if (!art) return;
    const pair = SIDE[tab];
    art.innerHTML = pair ? `<svg class="tl" viewBox="0 0 300 300" focusable="false">${pair[0]}</svg><svg class="br" viewBox="0 0 300 400" focusable="false">${pair[1]}</svg>` : "";
  }
  let shown = null, bloom = bloomState();
  window.setClimate = (tab) => {
    if (tab === shown) return;
    shown = tab;
    document.body.dataset.climate = tab;
    side(tab);
    const foot = document.querySelector(".leafband.foot");
    if (foot && window.drawVine) { foot.dataset.shape = FOOT[tab] || "blade"; window.drawVine(foot); }
  };
  for (const tab of Object.keys(SCENES)) {
    const sec = document.getElementById("tab-" + tab);
    if (!sec || sec.querySelector(".scene")) continue;
    const el = document.createElement("div");
    el.className = "leafband big scene";
    el.dataset.scene = tab;
    el.setAttribute("aria-hidden", "true");
    const cap = document.createElement("div");
    cap.className = "scap";
    sec.prepend(el, cap);
    draw(tab);
    if (window.brushable) window.brushable(el);
  }
  // the bloom follows the date: check each minute, so it opens at midnight on the 3rd even with the page left open
  setInterval(() => { const b = bloomState(); if (b !== bloom) { bloom = b; draw("data"); } }, 60000);
  if (typeof TAB === "string") window.setClimate(TAB);
})();
