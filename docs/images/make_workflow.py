"""Quattropak workflow diagram (SVG), in the style of vollmilch's. python make_workflow.py docs/images/

The PNG is a 2x screenshot of the SVG, e.g.
google-chrome --headless --hide-scrollbars --force-device-scale-factor=2 --window-size=1240,400 \
    --screenshot=quattropak_workflow.png quattropak_workflow.svg
"""
import html
import re
import sys
from pathlib import Path

OUT = Path(sys.argv[1] if len(sys.argv) > 1 else ".")
LOGO = (OUT / "quattropak_logo.svg").read_text() if (OUT / "quattropak_logo.svg").exists() else ""

W, H = 1240, 400
INK, MUTED, LINE = "#1f2a3a", "#5c6b80", "#4a5a70"
FONT = "font-family=\"Inter, 'Helvetica Neue', Helvetica, Arial, sans-serif\""
MONO = "font-family=\"'JetBrains Mono', Menlo, Consolas, monospace\""

COMPOSE = dict(num="1", title="Compose", cmd="quattropak compose", color="#2f8f83", tint="#ecf7f5",
               lines=["Composer in the browser", "Channels", "Inset · arrows", "Scale bar"])
RENDER = dict(num="2", title="Render", cmd="quattropak render · batch", color="#3d7fb0", tint="#edf4fa",
              lines=["One figure, full resolution", "Batch generation"])
ASSEMBLE = dict(num="3", title="Assemble", cmd="quattropak assemble", color="#c2832b", tint="#fbf4ea",
                lines=["Multiple panels on one page"])

M, GAP = 36, 96
NCOL = 3
CW = (W - 2 * M - GAP * (NCOL - 1)) / NCOL
TOP, HEAD, BOX_H = 130, 58, 220

parts = []
a = parts.append


def text(x, y, s, size=13, weight=400, fill=INK, anchor="start", font=FONT, extra=""):
    a(f'<text x="{x:.1f}" y="{y:.1f}" font-size="{size}" font-weight="{weight}" fill="{fill}" '
      f'text-anchor="{anchor}" {font} {extra}>{html.escape(s)}</text>')


def card(st, x, y, w, h):
    a(f'<g filter="url(#sh)"><rect x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h:.1f}" rx="12" '
      f'fill="{st["tint"]}" stroke="{st["color"]}" stroke-width="1.5"/></g>')
    a(f'<path d="M{x:.1f},{y + 12:.1f} a12,12 0 0 1 12,-12 h{w - 24:.1f} a12,12 0 0 1 12,12 v{HEAD - 12} '
      f'h{-w:.1f} z" fill="{st["color"]}"/>')
    text(x + 16, y + 25, f"{st['num']}  {st['title']}", 17, 700, "#ffffff")
    text(x + 16, y + 45, st["cmd"], 12.5, 500, "#ffffff", font=MONO, extra='opacity="0.92"')
    lh = 28  # body lines, vertically centred
    y0 = y + HEAD + (h - HEAD) / 2 - (len(st["lines"]) - 1) * lh / 2 + 6
    for k, ln in enumerate(st["lines"]):
        text(x + w / 2, y0 + k * lh, ln, 16, 500, INK, "middle")


def arrow(x1, x2, y, label):
    a(f'<line x1="{x1:.1f}" y1="{y:.1f}" x2="{x2:.1f}" y2="{y:.1f}" stroke="{LINE}" stroke-width="2.4" '
      f'marker-end="url(#arr)"/>')
    text((x1 + x2) / 2, y - 10, label, 10, 500, MUTED, "middle", MONO)


a(f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" width="{W}" height="{H}">')
a("""<defs>
<marker id="arr" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto"><path d="M0,0 L10,5 L0,10 z" fill="#4a5a70"/></marker>
<filter id="sh" x="-5%" y="-5%" width="110%" height="120%"><feDropShadow dx="0" dy="2" stdDeviation="3" flood-color="#1f2a3a" flood-opacity="0.10"/></filter>
</defs>""")
a(f'<rect width="{W}" height="{H}" fill="#ffffff"/>')

if LOGO:
    inner = re.sub(r"^<svg[^>]*>|</svg>$", "", LOGO.strip())
    inner = re.sub(r"<title>.*?</title>", "", inner)
    a(f'<g transform="translate({M},26) scale(2)" shape-rendering="crispEdges">{inner}</g>')
text(M + 80, 62, "Quattropak workflow", 28, 700)
text(M + 80, 90, "multiplex image → composer → figure.json → publication figures, reproducible", 15, 400, MUTED)

xs = [M + i * (CW + GAP) for i in range(NCOL)]
mid = TOP + HEAD + (BOX_H - HEAD) / 2
for st, x in zip([COMPOSE, RENDER, ASSEMBLE], xs):
    card(st, x, TOP, CW, BOX_H)
arrow(xs[0] + CW + 4, xs[1] - 4, mid, "figure.json")
arrow(xs[1] + CW + 4, xs[2] - 4, mid, "PDF · PNG")
a("</svg>")
(OUT / "quattropak_workflow.svg").write_text("\n".join(parts), encoding="utf-8")
print("written", OUT / "quattropak_workflow.svg")
