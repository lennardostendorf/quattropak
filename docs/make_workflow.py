"""Quattropak workflow diagram (SVG), in the style of vollmilch's. python make_workflow.py docs/

The PNG is a 2x screenshot of the SVG, e.g.
google-chrome --headless --hide-scrollbars --force-device-scale-factor=2 --window-size=1840,600 \
    --screenshot=quattropak_workflow.png quattropak_workflow.svg
"""
import html
import re
import sys
from pathlib import Path

OUT = Path(sys.argv[1] if len(sys.argv) > 1 else ".")
LOGO = (OUT / "quattropak_logo.svg").read_text() if (OUT / "quattropak_logo.svg").exists() else ""

W, H = 1840, 600
INK, MUTED, LINE = "#1f2a3a", "#5c6b80", "#4a5a70"
FONT = "font-family=\"Inter, 'Helvetica Neue', Helvetica, Arial, sans-serif\""
MONO = "font-family=\"'JetBrains Mono', Menlo, Consolas, monospace\""

# lines: plain = main point, "(...)" = detail of the line above
INSPECT = dict(num="1", title="Inspect", cmd="quattropak inspect", color="#5b7ba3", tint="#eef3f9",
               lines=["Multiplex image", "(OME-TIFF, qptiff, OME-Zarr)", "Channels · pixel size",
                      "Series · region names", "(QuPath GeoJSON)"])
COMPOSE = dict(num="2", title="Compose", cmd="quattropak compose", color="#2f8f83", tint="#ecf7f5",
               lines=["Composer in the browser", "(one HTML file, no server)", "Channels · colours · low / high",
                      "Inset · arrows · single channels", "Scale bar · cells, clusters", "Save figure.json"])
RENDER = dict(num="3", title="Render", cmd="quattropak render", color="#3d7fb0", tint="#edf4fa",
              lines=["One figure, full resolution", "(PDF · SVG · PNG · TIFF + legend text)"])
BATCH = dict(num="4", title="Batch", cmd="quattropak batch", color="#7a5ea8", tint="#f3effa",
             lines=["Same spec, many regions or images", "(--regions · --vollmilch --samples · items.csv)",
                    "Same scale across the batch"])
ASSEMBLE = dict(num="5", title="Assemble", cmd="quattropak assemble", color="#c2832b", tint="#fbf4ea",
                lines=["Panels on one page", "(these figures + plots from R / Python)", "Snapping · panel letters",
                       "layout.json → render", "(PDF panels stay vectors)"])

M, GAP = 36, 112
NCOL = 4
CW = (W - 2 * M - GAP * (NCOL - 1)) / NCOL
TOP, HEAD, BOX_H, VGAP = 160, 58, 300, 20
HALF = (BOX_H - VGAP) / 2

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
    steps = [20 if ln.startswith("(") else 26 for ln in st["lines"][1:]]
    yy = y + HEAD + (h - HEAD) / 2 - sum(steps) / 2 + 6
    for k, ln in enumerate(st["lines"]):
        if k:
            yy += steps[k - 1]
        sub = ln.startswith("(")
        text(x + w / 2, yy, ln, 13 if sub else 15.5, 400 if sub else 500, MUTED if sub else INK, "middle")


def arrow(x1, y1, x2, y2, label=None, ly=None, bend=0.5):
    if y1 == y2:
        d = f"M{x1:.1f},{y1:.1f} H{x2:.1f}"
    else:  # elbow: out, bend at the middle of the gap, in
        xm = x1 + bend * (x2 - x1)
        r = 10 if y2 > y1 else -10
        d = (f"M{x1:.1f},{y1:.1f} H{xm - 10:.1f} q10,0 10,{r} V{y2 - r:.1f} q0,{r} 10,{r} H{x2:.1f}")
    a(f'<path d="{d}" fill="none" stroke="{LINE}" stroke-width="2.4" marker-end="url(#arr)"/>')
    if label:  # over the straight part that touches the main row
        lx = (x1 + x2) / 2 if y1 == y2 else ((x1 + xm - 10) / 2 if bend > 0.5 else (xm + 10 + x2) / 2)
        text(lx, ly, label, 10, 500, MUTED, "middle", MONO)


def chip(x, y, w, h, cmd, desc, color):
    a(f'<rect x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h}" rx="{h / 2}" fill="#ffffff" '
      f'stroke="{color}" stroke-width="1.4"/>')
    a(f'<circle cx="{x + 18:.1f}" cy="{y + h / 2:.1f}" r="5" fill="{color}"/>')
    text(x + 32, y + h / 2 + 4.5, cmd, 13, 600, INK, font=MONO)
    text(x + 32 + 7.9 * len(cmd) + 12, y + h / 2 + 4.5, desc, 14, 400, MUTED)


a(f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" width="{W}" height="{H}">')
a("""<defs>
<marker id="arr" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto"><path d="M0,0 L10,5 L0,10 z" fill="#4a5a70"/></marker>
<marker id="arrg" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto"><path d="M0,0 L10,5 L0,10 z" fill="#2f8f83"/></marker>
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
card(INSPECT, xs[0], TOP, CW, BOX_H)
card(COMPOSE, xs[1], TOP, CW, BOX_H)
card(RENDER, xs[2], TOP, CW, HALF)
card(BATCH, xs[2], TOP + HALF + VGAP, CW, HALF)
card(ASSEMBLE, xs[3], TOP, CW, BOX_H)

y_r = TOP + HEAD + (HALF - HEAD) / 2
y_b = TOP + HALF + VGAP + HEAD + (HALF - HEAD) / 2
arrow(xs[0] + CW + 4, mid, xs[1] - 4, mid, "channels", mid - 10)
arrow(xs[1] + CW + 4, mid, xs[2] - 4, y_r, "figure.json", mid - 10, bend=0.75)
arrow(xs[1] + CW + 4, mid, xs[2] - 4, y_b, bend=0.75)
arrow(xs[2] + CW + 4, y_r, xs[3] - 4, mid, "PDF · PNG", mid - 10, bend=0.25)
arrow(xs[2] + CW + 4, y_b, xs[3] - 4, mid, bend=0.25)

# reopen loop: render -> compose, over the top
x2, x3 = xs[1] + CW * 0.62, xs[2] + CW * 0.38
a(f'<path d="M{x3:.1f},{TOP - 4} C{x3:.1f},{TOP - 36} {x2:.1f},{TOP - 36} {x2:.1f},{TOP - 6}" fill="none" '
  f'stroke="#2f8f83" stroke-width="1.8" stroke-dasharray="5 4" marker-end="url(#arrg)"/>')
text((x2 + x3) / 2, TOP - 32, "compose figure.json: change one value, render again", 11.5, 500, "#2f8f83",
     "middle")

# every render writes suppl/
text(W / 2, TOP + BOX_H + 34,
     "every render also writes suppl/: the legend text (pixel size, channels, display ranges, scale bars) "
     "and the spec that was used", 13, 400, MUTED, "middle")

# vollmilch link
cy, ch = H - 62, 36
chips = [("compose --vollmilch vollmilch_out", "image, region, cell mask, Leiden clusters, gated populations",
          "#5b7ba3"),
         ("batch --vollmilch --samples", "one figure per sample or region", "#7a5ea8")]
widths = [7.9 * len(c) + 7.1 * len(d) + 56 for c, d, _ in chips]
gap = 28
cx = (W - sum(widths) - gap * (len(chips) - 1)) / 2
text(cx - 14, cy + ch / 2 + 5, "with vollmilch:", 14, 600, MUTED, "end")
for (c, d, col), w in zip(chips, widths):
    chip(cx, cy, w, ch, c, d, col)
    cx += w + gap
a("</svg>")
(OUT / "quattropak_workflow.svg").write_text("\n".join(parts), encoding="utf-8")
print("written", OUT / "quattropak_workflow.svg")
