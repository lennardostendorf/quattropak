"""Figure layout in millimetres. The composer (composer.html, function `layout`) runs the same
arithmetic in the browser, so its preview places panels and text where the renderer will;
tests/test_layout.py checks that both agree.

Without the main image (panels.main false) the figure is only the grid of single-channel
panels across the full width, with the arrow legend (if any) in a column beside it.

Top row, left to right: [side column if left] main [inset if beside] [cells panel if separate]
[side column if right] [single-channel grid if right]. All panels in the top row share one
height, chosen so the row fills the figure width. Single-channel panels "below" form a grid
under the top row across the full width. The side column holds the channel names and the
cell legend (categories or colour bar), then the arrow legend. Single-channel panels show the
main view or the inset (`info["singles_aspect"]`).
"""
from __future__ import annotations

import math

PT_MM = 25.4 / 72.0
CHAR_W = 0.58   # average glyph width in em; the same estimate is used in the browser
LINE = 1.3      # line height in em
BOLD_W = 1.08   # bold text is about this much wider


def text_w(s: str, font_mm: float) -> float:
    return len(str(s)) * CHAR_W * font_mm


def fmt(v: float) -> str:
    """Tick label for colour bars (same rule in the browser)."""
    if v == 0 or not math.isfinite(v):
        return "0"
    a = abs(v)
    if a >= 100:
        return str(int(round(v)))
    if a >= 1:  # half up, as Math.round in the browser
        s = f"{math.floor(v * 10 + 0.5) / 10:.1f}"
        return s[:-2] if s.endswith(".0") else s
    return f"{v:.2g}"


def nice_length(width_um: float, frac: float = 0.25) -> float:
    """Largest 1, 2 or 5 x 10^k that is at most frac of the panel width."""
    target = max(width_um * frac, 1e-9)
    k = math.floor(math.log10(target))
    best = 10.0 ** k
    for m in (1, 2, 5, 10):
        v = m * 10.0 ** k
        if v <= target * 1.000001:
            best = v
    return best


def singles_grid(n: int, where: str, cols: int = 0):
    if n <= 0:
        return 0, 0
    if cols and cols > 0:
        c = min(int(cols), n)
    elif where == "right":
        c = math.ceil(n / 3)
    else:
        c = n if n <= 6 else math.ceil(n / 2)
    return c, math.ceil(n / c)


def layout(spec: dict, info: dict) -> dict:
    """info: aspect (h/w of the main view), inset_aspect, labels (texts of the shown channels),
    singles (number of single-channel panels), singles_aspect (h/w of their view, default
    aspect), legend: None or {kind: cluster|marker, title, entries: [text], ticks: [text, text]},
    arrow_legend: [text] (labels of the arrow groups)."""
    st = spec["style"]
    W = float(spec["output"]["width_mm"])
    g = float(st["gap_mm"])
    fmm = float(st["font_size_pt"]) * PT_MM
    lh = LINE * fmm
    a = float(info["aspect"])
    pad = 0.6 * fmm
    labels_pos = spec["labels"]["position"]
    labels = list(info.get("labels") or [])
    legend = info.get("legend")
    inset = spec.get("inset")
    side_inset = bool(inset) and inset["placement"] == "side"
    ai = float(info.get("inset_aspect") or 1.0)
    cells = spec.get("cells")
    cells_sep = bool(cells) and cells["panel"] == "separate"
    singles_where = spec["panels"]["singles"]
    n_s = int(info.get("singles") or 0) if singles_where != "none" else 0
    a_s = float(info.get("singles_aspect") or a)
    arrows = list(info.get("arrow_legend") or [])
    ga = 0.9 * fmm  # arrow legend glyph

    # side column width
    side_lines = labels if labels_pos in ("left", "right") else []
    bw = BOLD_W if spec["labels"].get("bold") else 1.0
    cw = max([bw * text_w(t, fmm) for t in side_lines] + [0.0])
    sw_ = 0.8 * fmm  # legend swatch
    if legend:
        cw = max(cw, text_w(legend.get("title", ""), fmm))
        if legend["kind"] == "cluster":
            cw = max([cw] + [sw_ + 0.5 * fmm + text_w(e, fmm) for e in legend["entries"]])
        else:
            cw = max([cw] + [1.0 * fmm + 0.5 * fmm + text_w(t, fmm) for t in legend["ticks"]])
    if arrows:
        cw = max([cw] + [ga + 0.5 * fmm + text_w(t, fmm) for t in arrows])
    has_side = cw > 0
    side_where = labels_pos if labels_pos in ("left", "right") else "right"
    S = cw + 2 * pad if has_side else 0.0

    # top row: solve the shared height Hm
    k = 1.0 / a
    const = S
    n_items = 1 + (1 if has_side else 0)
    if side_inset:
        k += 1.0 / ai
        n_items += 1
    if cells_sep:
        k += 1.0 / a
        n_items += 1
    c_s, r_s = singles_grid(n_s, singles_where, spec["panels"].get("singles_columns", 0))
    if n_s and singles_where == "right":
        k += c_s / (a_s * r_s)
        const += (c_s - 1) * g - c_s * (r_s - 1) * g / (a_s * r_s)
        n_items += 1
    const += (n_items - 1) * g
    Hm = (W - const) / k
    if Hm <= 1:
        raise ValueError(f"output.width_mm = {W:g} is too small for this layout")

    out = {"W": W, "font_mm": fmm, "line_mm": lh, "gap": g, "main": None, "inset": None, "cells": None,
           "side": None, "singles": [], "labels": [], "legend": None, "arrow_legend": []}
    if not spec["panels"].get("main", True):
        return _facets(spec, info, out, a_s, arrows, ga, pad)
    x = 0.0

    def put(w):
        nonlocal x
        r = [x, 0.0, w, Hm]
        x += w + g
        return r

    if has_side and side_where == "left":
        out["side"] = put(S)
    out["main"] = put(Hm / a)
    if side_inset:
        out["inset"] = put(Hm / ai)
    if cells_sep:
        out["cells"] = put(Hm / a)
    if has_side and side_where == "right":
        out["side"] = put(S)
    H = Hm
    if n_s and singles_where == "right":
        ch = (Hm - (r_s - 1) * g) / r_s
        cwid = ch / a_s
        for i in range(n_s):
            r, c = divmod(i, c_s)
            out["singles"].append([x + c * (cwid + g), r * (ch + g), cwid, ch])
    elif n_s:
        cwid = (W - (c_s - 1) * g) / c_s
        ch = cwid * a_s
        for i in range(n_s):
            r, c = divmod(i, c_s)
            out["singles"].append([c * (cwid + g), Hm + g + r * (ch + g), cwid, ch])
        H = Hm + g + r_s * ch + (r_s - 1) * g

    # overlay inset in a corner of the main panel
    m = 0.8 * fmm
    mx, my, mw, mh = out["main"]
    if inset and not side_inset:
        iw = float(inset["size"]) * mw
        ih = iw * ai
        if ih > 0.9 * mh:
            ih = 0.9 * mh
            iw = ih / ai
        pos = inset["placement"]
        ix = mx + m if pos.endswith("left") else mx + mw - m - iw
        iy = my + m if pos.startswith("top") else my + mh - m - ih
        out["inset"] = [ix, iy, iw, ih]

    # text: channel names (side column or overlay), then the legend
    if labels_pos == "overlay":
        for i, t in enumerate(labels):
            out["labels"].append([mx + m, my + m + i * lh])
    y = pad
    if has_side:
        sx = out["side"][0] + pad
        for i, t in enumerate(side_lines):
            out["labels"].append([sx, y + i * lh])
        y += len(side_lines) * lh + (lh if side_lines else 0)
        if legend:
            lg = {"title": [sx, y], "items": []}
            y += lh
            if legend["kind"] == "cluster":
                for i, e in enumerate(legend["entries"]):
                    yy = y + i * lh
                    lg["items"].append({"swatch": [sx, yy + 0.1 * fmm, sw_, sw_], "text": [sx + sw_ + 0.5 * fmm, yy]})
                y += len(legend["entries"]) * lh
            else:
                bh = max(3 * lh, min(0.45 * Hm, 10 * lh))
                lg["bar"] = [sx, y + 0.5 * fmm, 1.0 * fmm, bh]
                lg["ticks"] = [[sx + 1.5 * fmm, y], [sx + 1.5 * fmm, y + bh]]
                y += bh + fmm
            out["legend"] = lg
        if arrows:
            if legend:
                y += 0.5 * lh
            for i, t in enumerate(arrows):
                yy = y + i * lh
                out["arrow_legend"].append({"glyph": [sx, yy + 0.05 * fmm, ga, ga], "text": [sx + ga + 0.5 * fmm, yy]})
            y += len(arrows) * lh
        out["side"][3] = max(Hm, y + pad - (lh if side_lines and not legend and not arrows else 0))
        H = max(H, out["side"][3])
    out["H"] = H
    return out


def _facets(spec, info, out, a_s, arrows, ga, pad):
    """Only the single-channel panels: a grid across the width, the arrow legend beside it."""
    W, g, fmm, lh = out["W"], out["gap"], out["font_mm"], out["line_mm"]
    n = int(info.get("singles") or 0)
    if n <= 0:
        raise ValueError("there are no single-channel panels to show")
    c, r = singles_grid(n, "below", spec["panels"].get("singles_columns", 0))
    cw = max([ga + 0.5 * fmm + text_w(t, fmm) for t in arrows] + [0.0])
    S = cw + 2 * pad if arrows else 0.0
    left = bool(arrows) and spec["labels"]["position"] == "left"
    gx = S + g if left else 0.0
    cwid = (W - (S + g if arrows else 0.0) - (c - 1) * g) / c
    if cwid <= 1:
        raise ValueError(f"output.width_mm = {W:g} is too small for this layout")
    ch = cwid * a_s
    for i in range(n):
        rr, cc = divmod(i, c)
        out["singles"].append([gx + cc * (cwid + g), rr * (ch + g), cwid, ch])
    Hg = r * ch + (r - 1) * g
    H = Hg
    if arrows:
        sx0 = 0.0 if left else gx + c * cwid + (c - 1) * g + g
        sx, y = sx0 + pad, pad
        for i, t in enumerate(arrows):
            yy = y + i * lh
            out["arrow_legend"].append({"glyph": [sx, yy + 0.05 * fmm, ga, ga], "text": [sx + ga + 0.5 * fmm, yy]})
        y += len(arrows) * lh
        out["side"] = [sx0, 0.0, S, max(Hg, y + pad)]
        H = max(H, out["side"][3])
    out["H"] = H
    return out


def scalebar_geom(panel, view_w_um: float, length_um: float, sb: dict, font_mm: float):
    """Bar rectangle and text anchor (centre, top) in mm for a panel [x, y, w, h]."""
    x, y, w, h = panel
    bl = w * length_um / view_w_um
    th = float(sb["thickness_pt"]) * PT_MM
    m = 0.8 * font_mm
    pos = sb["position"]
    bx = x + m if pos.endswith("left") else x + w - m - bl
    by = y + h - m - th if pos.startswith("bottom") else y + m + (font_mm * 1.15 if sb.get("text") else 0)
    text = [bx + bl / 2, by - 0.15 * font_mm - font_mm] if sb.get("text") else None
    return [bx, by, bl, th], text


def arrow_points(tip, angle_deg: float, size_mm: float, shape: str = "head") -> list[list[float]]:
    """Outline of an arrow in mm whose tip is at `tip` and which points along angle_deg
    (on the page: 0 = right, 90 = down, 135 = down-left). size_mm is its whole length.
    "head" is a slim notched arrowhead; "arrow" adds a short shaft."""
    t = math.radians(float(angle_deg))
    dx, dy = math.cos(t), math.sin(t)
    L = float(size_mm)

    def P(back, side):
        return [tip[0] - back * dx - side * dy, tip[1] - back * dy + side * dx]

    if shape == "arrow":
        h, w, sh = 0.45 * L, 0.26 * L, 0.07 * L
        return [P(0, 0), P(h, w), P(0.8 * h, sh), P(L, sh), P(L, -sh), P(0.8 * h, -sh), P(h, -w)]
    return [P(0, 0), P(L, 0.36 * L), P(0.72 * L, 0), P(L, -0.36 * L)]


def um_text(v: float) -> str:
    if v >= 1000 and v % 1000 == 0:
        return f"{int(v // 1000)} mm"
    return (f"{int(v)}" if float(v).is_integer() else f"{v:g}") + " µm"
