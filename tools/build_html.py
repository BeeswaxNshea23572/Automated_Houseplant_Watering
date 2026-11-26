#!/usr/bin/env python3
"""Build a standalone, offline-friendly HTML viewer for each deck.

Usage:  python3 tools/build_html.py
Output: dist/<deck-name>.html  (open in any browser; arrow keys / click to move)

Each deck folder holds deck.json (title, slide order, fonts), deck.css (shared
styles) and slides/<id>.html (one <section> per slide).
"""
import json
import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parent.parent
DECKS = ROOT / "decks"
DIST = ROOT / "dist"

# Minimal stand-ins for the slide app's custom elements so pages look right
# in a plain browser.
SHIM_CSS = """
html, body { margin: 0; height: 100%; background: #0b1416; overflow: hidden; }
#stage { position: absolute; left: 0; top: 0; width: 1920px; height: 1080px; transform-origin: 0 0; }
#stage > section { position: absolute; inset: 0; width: 1920px; height: 1080px; display: none; }
#stage > section.on { display: flex; }
section aside { display: none; }
x-icon { display: inline-block; background: currentColor; border-radius: 50%; opacity: .85; }
x-shape { display: block; }
x-shape[kind=arrow-right] { clip-path: polygon(0 30%, 60% 30%, 60% 0, 100% 50%, 60% 100%, 60% 70%, 0 70%); }
#hud { position: fixed; right: 16px; bottom: 12px; font: 14px system-ui, sans-serif; color: #bfd8d5; }
@media print {
  html, body { overflow: visible; background: none; }
  #stage { position: static; transform: none !important; }
  #stage > section { position: relative; display: flex !important; page-break-after: always; }
  #hud { display: none; }
}
"""

VIEWER_JS = """
const slides = [...document.querySelectorAll('#stage > section')];
const hud = document.getElementById('hud');
let i = Math.max(0, Math.min(slides.length - 1, (parseInt(location.hash.replace('#slide-', '')) || 1) - 1));
function show(n) {
  i = Math.max(0, Math.min(slides.length - 1, n));
  slides.forEach((s, k) => s.classList.toggle('on', k === i));
  hud.textContent = (i + 1) + ' / ' + slides.length + '  ·  ← → to move';
  history.replaceState(null, '', '#slide-' + (i + 1));
}
function fit() {
  const s = Math.min(innerWidth / 1920, innerHeight / 1080);
  const st = document.getElementById('stage');
  st.style.transform = 'scale(' + s + ')';
  st.style.left = (innerWidth - 1920 * s) / 2 + 'px';
  st.style.top = (innerHeight - 1080 * s) / 2 + 'px';
}
addEventListener('keydown', e => {
  if (['ArrowRight', 'PageDown', ' '].includes(e.key)) show(i + 1);
  if (['ArrowLeft', 'PageUp'].includes(e.key)) show(i - 1);
  if (e.key === 'Home') show(0);
  if (e.key === 'End') show(slides.length - 1);
});
addEventListener('click', e => show(e.clientX > innerWidth / 2 ? i + 1 : i - 1));
addEventListener('resize', fit);
fit(); show(i);
"""


def build(deck_dir: pathlib.Path) -> pathlib.Path:
    meta = json.loads((deck_dir / "deck.json").read_text(encoding="utf-8"))
    css = (deck_dir / "deck.css").read_text(encoding="utf-8")
    fonts = "\n".join(
        f'<link rel="stylesheet" href="{f["href"]}">'
        for f in meta.get("faces", {}).values() if "href" in f
    )
    sections = []
    for sid in meta["order"]:
        html = (deck_dir / "slides" / f"{sid}.html").read_text(encoding="utf-8")
        if not re.search(rf'<section\s+id="{re.escape(sid)}"', html):
            raise SystemExit(f"{deck_dir.name}/{sid}.html: section id mismatch")
        sections.append(html.strip())
    page = f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{meta['title']}</title>
{fonts}
<style>
{css}
{SHIM_CSS}
</style>
</head>
<body>
<div id="stage">
{chr(10).join(sections)}
</div>
<div id="hud"></div>
<script>{VIEWER_JS}</script>
</body>
</html>
"""
    DIST.mkdir(exist_ok=True)
    out = DIST / f"{deck_dir.name}.html"
    out.write_text(page, encoding="utf-8")
    return out


if __name__ == "__main__":
    for d in sorted(p for p in DECKS.iterdir() if (p / "deck.json").exists()):
        print("built", build(d).relative_to(ROOT))
