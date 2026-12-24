"""Draw the ESP32 breadboard wiring maps for Steps 7-9 of the ESP32 deck.

The ESP32 bridges two half-size breadboards: its D23..3V3 pins sit in board 1's
row j, its EN..VIN pins in board 2's row a. The boards are numbered 30 at the
antenna end down to 1 at the USB end: D23 and EN in row 22, 3V3 and VIN in
row 8 (Step 6). Board 1's kept power strip has + outside and - inside.
Each step shows its own wires bright and the earlier steps' wires faded.

    python3 tools/esp32_breadboard.py   # rewrites the three slides' diagrams
"""
import pathlib, re

P = 22
BX = 260                      # x of row 1
def X(r): return BX + (r - 1) * P
def N(r): return 31 - r       # the number printed on the board: row 30 is at the antenna end

RAIL_P, RAIL_M = 86, 108      # board 1 outer power strip: + outside, - inside
A1 = 154                      # board 1 row a
def Y1(l): return A1 + "abcde".index(l) * P if l in "abcde" else 274 + "fghij".index(l) * P
J1 = Y1("j")                  # 362
A2 = J1 + 9 * P               # board 2 row a: 560
def Y2(l): return A2 + "abcde".index(l) * P

TOP = ["D23", "D22", "TX0", "RX0", "D21", "D19", "D18", "D5", "TX2", "RX2", "D4", "D2", "D15", "GND", "3V3"]
BOT = ["EN", "VP", "VN", "D34", "D35", "D32", "D33", "D25", "D26", "D27", "D14", "D12", "D13", "GND", "VIN"]
FIRST = 9                     # D23 and EN sit in row 9

HOLE = "#5A6466"
BLACK, RED, YEL, TEAL, GREEN, ORANGE, AMBER = "#222829", "#D64545", "#E2B007", "#00979D", "#3E9A55", "#F08A3C", "#D9A400"

def t(x, y, s, size=14, w=400, fill="#14272A", a="start", extra=""):
    return f'<text x="{x}" y="{y}" font-size="{size}" font-weight="{w}" fill="{fill}" text-anchor="{a}" {extra}>{s}</text>'

def sq(x, y, s=9, fill=HOLE):
    return f'<rect x="{x - s / 2}" y="{y - s / 2}" width="{s}" height="{s}" rx="2" fill="{fill}"/>'

def boards():
    o = []
    # board 1 (outer power strip kept, facing strip removed)
    o.append(f'<rect x="{BX - 32}" y="64" width="{29 * P + 64}" height="{J1 + 16 - 64}" rx="10" fill="#FFFFFF" stroke="#C9C3B4" stroke-width="2"/>')
    # board 2: only its a-e half matters here
    o.append(f'<rect x="{BX - 32}" y="{A2 - 16}" width="{29 * P + 64}" height="{676 - A2 + 16}" rx="10" fill="#FFFFFF" stroke="#C9C3B4" stroke-width="2"/>')
    o.append(f'<rect x="{BX - 32}" y="250" width="{29 * P + 64}" height="16" fill="#ECE8DC"/>')
    o.append(f'<line x1="{BX - 14}" y1="75" x2="{X(29) + 14}" y2="75" stroke="#D64545" stroke-width="3"/>')
    o.append(f'<line x1="{BX - 14}" y1="119" x2="{X(29) + 14}" y2="119" stroke="#3B6FD6" stroke-width="3"/>')
    o.append(t(BX - 22, 91, "+", 16, 700, "#D64545", "middle") + t(BX - 22, 113, "−", 16, 700, "#3B6FD6", "middle"))
    for c in range(29):
        if c % 6 != 5:
            o.append(sq(X(c + 1), RAIL_M) + sq(X(c + 1), RAIL_P))
    for r in range(1, 31):
        for l in "abcdefghij":
            o.append(sq(X(r), Y1(l)))
        for l in "abcde":
            o.append(sq(X(r), Y2(l)))
        if N(r) in (30, 25, 20, 15, 10, 5, 1):
            o.append(t(X(r), 138, N(r), 12, 700, "#8A8F8F", "middle"))
        if N(r) in (30, 25, 20, 15, 10):
            o.append(t(X(r), 669, N(r), 12, 700, "#8A8F8F", "middle"))
    for l in "abcdefghij":
        o.append(t(BX - 20, Y1(l) + 4, l, 12, 400, "#8A8F8F", "middle"))
    for l in "abcde":
        o.append(t(BX - 20, Y2(l) + 4, l, 12, 400, "#8A8F8F", "middle"))
    o.append(t(212, 220, "BOARD 1", 13, 700, "#8A8F8F", "middle", 'transform="rotate(-90 212 220)" letter-spacing="2"'))
    o.append(t(212, 612, "BOARD 2", 13, 700, "#8A8F8F", "middle", 'transform="rotate(-90 212 612)" letter-spacing="2"'))
    return o

def esp32(used):
    o = []
    x0, x1 = X(FIRST) - 56, X(FIRST + 14) + 24
    o.append(f'<rect x="{x0}" y="{J1 - 18}" width="{x1 - x0}" height="{A2 - J1 + 36}" rx="10" fill="#26292A"/>')
    o.append(f'<rect x="{x0 + 6}" y="{J1 + 30}" width="34" height="{A2 - J1 - 60}" rx="4" fill="#3A3F40"/>')
    o.append(t(x0 + 23, (J1 + A2) / 2, "antenna", 11, 400, "#BFD8D5", "middle", f'transform="rotate(-90 {x0 + 23} {(J1 + A2) / 2})"'))
    o.append(f'<rect x="{x1 - 4}" y="{(J1 + A2) / 2 - 20}" width="30" height="40" rx="5" fill="#C3CCCE"/>')
    o.append(t(x1 + 30, (J1 + A2) / 2 + 4, "USB", 11, 700, "#6A7678"))
    o.append(t((X(FIRST) + X(FIRST + 14)) / 2, (J1 + A2) / 2 + 9, "ESP32", 26, 700, "#EAF2F0", "middle"))
    for i, (tp, bt) in enumerate(zip(TOP, BOT)):
        x = X(FIRST + i)
        for y, n, ty, anc in ((J1, tp, J1 + 16, "end"), (A2, bt, A2 - 16, "start")):
            u = n in used
            o.append(sq(x, y, 11, "#F2D27A" if u else "#9E8A4A"))
            o.append(t(x + 4, ty, n, 12 if u else 10, 700 if u else 400, "#FFFFFF" if u else "#8E9799", anc,
                       f'transform="rotate(-90 {x + 4} {ty})"'))
    return o

def soil():
    o = ['<path d="M70 300 V33 H170" fill="none" stroke="#26292A" stroke-width="12" stroke-linejoin="round"/>',
         '<rect x="166" y="8" width="36" height="50" rx="7" fill="#26292A"/>',
         '<rect x="40" y="296" width="60" height="44" rx="8" fill="#3A3F40"/>',
         '<path d="M44 340 H96 V600 L70 650 L44 600 Z" fill="#1F2A2C"/>',
         t(70, 676, "soil sensor", 16, 700, "#14272A", "middle"),
         t(108, 330, "SEN0308", 12, 700, "#6A7678"),
         t(108, 348, "cable from", 12, 400, "#6A7678"), t(108, 364, "the top", 12, 400, "#6A7678"),
         t(108, 392, "ends in plugs:", 12, 700, "#6A7678"), t(108, 408, "male-to-male", 12, 400, "#6A7678"),
         t(108, 424, "jumpers from", 12, 400, "#6A7678"), t(108, 440, "each one", 12, 400, "#6A7678")]
    for y in (18, 28, 38, 48):
        o.append(f'<rect x="202" y="{y - 4.5}" width="18" height="9" rx="2" fill="#111"/>')
    return o

def dht():
    return ['<rect x="980" y="80" width="150" height="100" rx="8" fill="#1C1F20"/>',
            '<rect x="1030" y="88" width="94" height="84" rx="8" fill="#F3F0E8"/>',
            '<path d="M1044 108 H1110 M1044 122 H1110 M1044 136 H1110 M1044 150 H1110" stroke="#C9CED0" stroke-width="5" stroke-dasharray="6 5"/>',
            t(1055, 200, "DHT22", 16, 700, "#14272A", "middle"),
            t(1055, 217, "pin order varies: go by", 11, 400, "#6A7678", "middle"),
            t(1055, 231, "the labels on yours", 11, 400, "#6A7678", "middle"),
            t(992, 105, "+", 15, 700, "#FFFFFF"), t(988, 134, "out", 12, 700, "#FFFFFF"),
            t(992, 165, "−", 15, 700, "#FFFFFF")]

SCREW = {"12V": 528, "GND": 558, "5V": 588}
HDR = {"ENA": 620, "IN1": 644, "IN2": 668, "IN3": 692, "IN4": 716, "ENB": 740}

def l298n():
    o = ['<rect x="990" y="500" width="215" height="262" rx="10" fill="#C8372D"/>',
         '<rect x="1112" y="590" width="84" height="112" rx="6" fill="#26292A"/>',
         '<path d="M1124 596 V696 M1138 596 V696 M1152 596 V696 M1166 596 V696 M1180 596 V696" stroke="#3A3F40" stroke-width="5"/>',
         t(1154, 738, "L298N", 20, 700, "#FFFFFF", "middle"),
         '<rect x="984" y="512" width="30" height="92" rx="4" fill="#2C6FB7"/>',
         '<rect x="1100" y="494" width="92" height="26" rx="4" fill="#2C6FB7"/>']
    for n, y in SCREW.items():
        o.append(f'<circle cx="999" cy="{y}" r="9" fill="#D9DEE0" stroke="#5B6A70" stroke-width="2"/>')
        o.append(t(1022, y + 5, n, 14, 700, "#FFFFFF"))
    for x, n in ((1124, "OUT1"), (1168, "OUT2")):
        o.append(f'<circle cx="{x}" cy="507" r="9" fill="#D9DEE0" stroke="#5B6A70" stroke-width="2"/>')
        o.append(t(x, 538, n, 12, 700, "#FFFFFF", "middle"))
    o.append('<rect x="988" y="608" width="16" height="144" rx="3" fill="#1C1F20"/>')
    for n, y in HDR.items():
        o.append(sq(996, y, 8, "#F2D27A"))
        o.append(t(1012, y + 5, n, 13, 700, "#FFFFFF"))
        if n in ("ENA", "ENB"):
            o.append(f'<rect x="988" y="{y - 9}" width="16" height="18" rx="3" fill="#111"/>')
    o.append(t(1050, 624, "← cap on", 11, 400, "#FFE3E0"))
    o.append(t(1050, 744, "← cap on", 11, 400, "#FFE3E0"))
    o.append('<rect x="1066" y="546" width="24" height="14" rx="3" fill="#111"/>')
    o.append(t(1078, 578, "5V-EN", 11, 700, "#FFE3E0", "middle"))
    o.append(t(1078, 592, "cap on", 11, 400, "#FFE3E0", "middle"))
    return o

def pump():
    return ['<rect x="1096" y="384" width="104" height="80" rx="10" fill="#5B6669"/>',
            '<circle cx="1148" cy="424" r="24" fill="#D5DCDE"/>', t(1148, 431, "M", 20, 700, "#26292A", "middle"),
            t(1148, 376, "pump", 15, 700, "#14272A", "middle"),
            f'<circle cx="1108" cy="456" r="5" fill="{RED}"/>']

def jack():
    return ['<rect x="1006" y="396" width="60" height="54" rx="8" fill="#3A3F40"/>',
            '<circle cx="1036" cy="418" r="12" fill="#1C1F20" stroke="#C3CCCE" stroke-width="3"/>',
            t(1036, 388, "DC jack", 14, 700, "#14272A", "middle"),
            t(1078, 444, "+", 13, 700, RED) , t(994, 444, "−", 14, 700, "#14272A", "end")]

def parked():
    """Step 9: where the red VIN wire parks (an empty strip) whenever USB is in."""
    x, y = X(28), Y2('e')
    return [f'<line x1="{x}" y1="629" x2="{x}" y2="{y - 9}" stroke="{RED}" stroke-width="2.5"/>',
            f'<circle cx="{x}" cy="{y}" r="9" fill="#FFFFFF" stroke="{RED}" stroke-width="3" stroke-dasharray="4 3"/>',
            f'<rect x="796" y="568" width="128" height="61" rx="8" fill="#FFFFFF" stroke="{RED}" stroke-width="2"/>',
            t(860, 586, "before USB:", 13, 700, RED, "middle"),
            t(860, 602, "adapter out, then", 13, 400, "#14272A", "middle"),
            t(860, 618, "red wire to 3e", 13, 700, "#14272A", "middle")]

# (step, colour, path, [(x, y, tag, tag_dx, tag_dy)])
WIRES = [
    (7, RED, f"M{X(23)} {Y1('f')} V{RAIL_P}", [(X(23), Y1('f'), "8f", 10, 18), (X(23), RAIL_P, None)]),
    (7, BLACK, f"M{X(22)} {Y1('f')} V{RAIL_M}", [(X(22), Y1('f'), "9f", -46, 18), (X(22), RAIL_M, None)]),
    (7, YEL, f"M220 18 H{X(4)} V{Y1('a')}", [(X(4), Y1('a'), "27a", 10, -6)]),
    (7, RED, f"M220 28 H{X(3)} V{RAIL_P}", [(X(3), RAIL_P, None)]),
    (7, BLACK, f"M220 38 H{X(2)} V{RAIL_M}", [(X(2), RAIL_M, None)]),
    (7, BLACK, f"M220 48 H{X(1)} V{RAIL_M}", [(X(1), RAIL_M, None)]),
    (7, TEAL, f"M{X(4)} {Y1('e')} V744 H{X(12)} V{Y2('e')}", [(X(4), Y1('e'), "27e", 10, 18), (X(12), Y2('e'), "19e", 10, -8)]),
    (7, BLACK, f"M980 160 H{X(27)} V{RAIL_M}", [(X(27), RAIL_M, None)]),
    (7, RED, f"M980 100 H{X(29)} V{RAIL_P}", [(X(29), RAIL_P, None)]),
    (7, GREEN, f"M980 130 H860 V40 H{X(19)} V{Y1('f')}", [(X(19), Y1('f'), "12f", -46, 18)]),
    (8, ORANGE, f"M{X(16)} {Y2('e')} V724 H972 V{HDR['IN1']} H996", [(X(16), Y2('e'), "15e", -46, -8), (996, HDR['IN1'], None)]),
    (8, AMBER, f"M{X(17)} {Y2('e')} V708 H960 V{HDR['IN2']} H996", [(X(17), Y2('e'), "14e", 10, -8), (996, HDR['IN2'], None)]),
    (8, RED, "M1108 464 V490 H1124 V507", [(1124, 507, None)]),
    (8, BLACK, "M1168 464 V507", [(1168, 507, None)]),
    (8, RED, "M1066 432 H1080 V470 H980 V524 H999", [(999, 524, None)]),
    (8, BLACK, "M1006 432 H968 V554 H999", [(999, 554, None)]),
    (9, BLACK, f"M{X(22)} {Y2('e')} V694 H944 V562 H999", [(X(22), Y2('e'), "9e", -46, -8), (999, 562, None)]),
    (9, RED, f"M{X(23)} {Y2('e')} V684 H932 V{SCREW['5V']} H999", [(X(23), Y2('e'), "8e", 10, -8), (999, SCREW['5V'], None)]),
]

def wire_svg(step):
    o, dots, tags = [], [], []
    for s, col, d, ends in WIRES:
        if s > step:
            continue
        op = "1" if s == step else "0.22"
        o.append(f'<g opacity="{op}"><path d="{d}" fill="none" stroke="#F6F4EE" stroke-width="12" stroke-linejoin="round"/>'
                 f'<path d="{d}" fill="none" stroke="{col}" stroke-width="6" stroke-linejoin="round"/></g>')
        for e in ends:
            x, y = e[0], e[1]
            dots.append(f'<circle cx="{x}" cy="{y}" r="7" fill="{col}" stroke="#F6F4EE" stroke-width="2.5" opacity="{op}"/>')
            if s == step and len(e) > 2 and e[2]:
                tx, ty = x + e[3], y + e[4]
                tags.append(f'<rect x="{tx}" y="{ty - 13}" width="38" height="18" rx="5" fill="#14272A"/>'
                            + t(tx + 19, ty, e[2], 12, 700, "#FFFFFF", "middle"))
    return o + dots + tags

USED = {7: {"3V3", "GND", "D4", "D34"}, 8: {"3V3", "GND", "D4", "D34", "D25", "D26"},
        9: {"3V3", "GND", "D4", "D34", "D25", "D26", "VIN"}}
ARIA = {
    7: "Breadboard map for Step 7. Two half-size breadboards with the ESP32 bridging them in rows 22 to 8. Red jumper from hole 8f (3V3) to board 1's plus power strip, black from 9f (GND) to the minus strip. The soil sensor's cable comes in from the top left: red into the plus strip, both black wires into the minus strip, yellow into hole 27a; a teal jumper runs from 27e to hole 19e on board 2 (D34). The DHT22 sits to the right with its pins in the order plus, out, minus: plus to the plus strip, minus to the minus strip, out to hole 12f (D4).",
    8: "Breadboard map for Step 8. Orange jumper from hole 15e on board 2 (D25) to the L298N's IN1 pin, amber from 14e (D26) to IN2. Pump plus (red dot) to OUT1, pump minus to OUT2. DC jack plus to the 12V screw, minus to the GND screw. Caps stay on ENA and 5V-EN.",
    9: "Breadboard map for Step 9. Black wire from hole 9e on board 2 (the GND next to VIN) to the L298N's GND screw. Red wire from hole 8e (VIN) to the L298N's 5V screw. A dashed circle marks hole 3e, an empty strip where the red wire is parked, with the adapter unplugged, whenever USB is plugged in.",
}

def svg(step):
    parts = []
    b = boards()
    parts += b
    parts += esp32(USED[step])
    parts += soil() + dht()
    if step >= 8:
        parts += l298n() + pump() + jack()
    parts += wire_svg(step)
    if step >= 9:
        parts += parked()
    return (f'<svg width="1150" height="723" viewBox="0 0 1240 780" font-family="Nunito Sans, sans-serif" aria-label="{ARIA[step]}">'
            + "".join(parts) + "</svg>")

if __name__ == "__main__":
    root = pathlib.Path(__file__).resolve().parent.parent / "decks/esp32-watering/slides"
    for step, name in ((7, "wireSensors"), (8, "wireDriver"), (9, "power")):
        p = root / f"{name}.html"
        s = p.read_text()
        new = f'<div class="host" style="width:1150px;height:723px">\n{svg(step)}\n</div>\n'
        s, n = re.subn(r'<div class="host"[\s\S]*?</svg>\n(?:<p class="lab[^\n]*\n)*</div>\n', lambda m: new, s, count=1)
        assert n == 1, name
        p.write_text(s)
        print("wrote", p.name)
