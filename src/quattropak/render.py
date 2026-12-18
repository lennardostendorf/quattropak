"""Render a figure spec to PDF / SVG / PNG / TIFF.

Image panels are read at the resolution the output needs (output.dpi over the panel's printed
size), never more than the image has: zoomed insets keep their pixels visible instead of being
smoothed. Text stays text in PDF and SVG (TrueType fonts), so labels can be edited later.
"""
from __future__ import annotations

import json
import logging
import math
import time
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from . import __version__
from .cells import (Mask, categories, cell_colors, cmap_lut, default_palette, draw_cells, fill_palette, hex_rgb, load_tables,
                    lut_for, marker_range, resize_labels, xy_columns)
from .geometry import View, polygon_mask, polygon_rings
from .image import image_label, open_image
from .layout import (PT_MM, arrow_points, block_rect, fmt, label_corner, layout, name_block, nice_length, scalebar_geom,
                     um_text)
from .spec import arrow_legend, figure_base, normalize, resolve_path, singles_list, suppl_path

log = logging.getLogger("quattropak")


# ------------------------------------------------------------------ pixel maths (same in the browser)
def map_channel(a: np.ndarray, ch: dict) -> np.ndarray:
    lo, hi = float(ch["min"]), float(ch["max"])
    t = np.clip((np.asarray(a, np.float32) - lo) / (hi - lo), 0, 1)
    g = float(ch.get("gamma", 1.0))
    if g != 1.0:
        t = t ** g
    return t


def composite(planes: list[np.ndarray], chans: list[dict]) -> np.ndarray:
    """Additive colour mixing of the mapped channels, clipped to [0, 1]."""
    h, w = planes[0].shape
    rgb = np.zeros((h, w, 3), np.float32)
    for a, ch in zip(planes, chans):
        t = map_channel(a, ch)
        r, g, b = hex_rgb(ch["color"])
        rgb[..., 0] += t * r
        rgb[..., 1] += t * g
        rgb[..., 2] += t * b
    return np.clip(rgb, 0, 1)


def single(a: np.ndarray, ch: dict, gray: bool) -> np.ndarray:
    t = map_channel(a, ch)
    col = (1.0, 1.0, 1.0) if gray else hex_rgb(ch["color"])
    return np.clip(t[..., None] * np.asarray(col, np.float32), 0, 1)


# ------------------------------------------------------------------ figure data
@dataclass
class Prepared:
    spec: dict
    img: object
    bbox: tuple            # region (x0, y0, x1, y1), full-resolution px
    geom: dict | None      # region polygon (blanking / outline)
    view: View
    inset_bbox: tuple | None
    inset_view: View | None
    lay: dict
    singles: list = field(default_factory=list)   # [(channel, grey)]
    singles_inset: bool = False
    cells_df: object = None
    mask: object = None
    legend: dict | None = None
    notes: list = field(default_factory=list)
    info: dict = field(default_factory=dict)   # what layout() was given (aspects, labels, legend, ...)


def region_bbox(spec, img):
    r = spec["region"]
    W, H = img.width, img.height
    if r["type"] == "full":
        return (0, 0, W, H), None
    if r["type"] == "bbox":
        x0, y0, x1, y1 = r["bbox_px"]
        return (max(0, int(x0)), max(0, int(y0)), min(W, int(x1)), min(H, int(y1))), None
    if r["type"] == "polygon":
        from .geometry import geometry_bbox

        return tuple(geometry_bbox(r["geometry"], W, H)), r["geometry"]
    raise ValueError(f"unknown region.type {r['type']!r} (full, bbox, polygon)")


def check_image(spec, img, path):
    want = spec["image"]
    if want.get("channels") and list(want["channels"]) != list(img.channel_names):
        raise ValueError(f"{path}: channels differ from the spec (was the image replaced?)")
    if want.get("shape") and list(want["shape"]) != [img.n_channels, img.height, img.width]:
        raise ValueError(f"{path}: size {img.width} x {img.height} differs from the spec {want['shape'][2]} x {want['shape'][1]}")
    names = [c["name"] for c in spec["channels"] + spec["extra_channels"]]
    for n in names:
        img.channel_index(n)


def load_cells(spec, img, bbox, spec_path, root):
    c = spec["cells"]
    mask = None
    if c.get("mask"):
        m = c["mask"]
        mask = Mask(resolve_path(m["path"], spec_path, root), (img.height, img.width), m.get("offset_px"))
    df = None
    if c.get("tables"):
        df = load_tables([resolve_path(p, spec_path, root) for p in c["tables"]], c.get("id_column"), c.get("sample"))
    return mask, df


def cells_in_region(spec, df, mask, bbox, geom):
    """The rows of df for cells that are drawn in the region."""
    if df is None:
        return None
    c = spec["cells"]
    if mask is not None:
        lab = mask.crop(bbox)
        if geom is not None and spec["region"]["blank_outside"]:
            lab = np.where(polygon_mask(geom, bbox, lab.shape), lab, 0)
        ids = np.unique(lab)
        ids = ids[ids > 0]
        return df[df.index.isin(ids)]
    xc, yc = xy_columns(df, c.get("x_column"), c.get("y_column"))
    if xc is None:
        raise KeyError("cell table has no x/y columns (x_px/y_px, x/y, X_centroid/Y_centroid); set cells.x_column/y_column")
    x, y = df[xc].to_numpy(float), df[yc].to_numpy(float)
    ins = (x >= bbox[0]) & (x < bbox[2]) & (y >= bbox[1]) & (y < bbox[3])
    if geom is not None and spec["region"]["blank_outside"]:
        from shapely import contains_xy
        from shapely.geometry import shape

        ins &= contains_xy(shape(geom), x, y)
    return df[ins]


def legend_info(spec, df_reg):
    c = spec["cells"]
    if not c or not c["legend"] or c["color_by"] == "none" or df_reg is None:
        return None
    col = c["column"]
    if c["color_by"] == "cluster":
        pal = default_palette(categories(df_reg[col])) | (c.get("palette") or {})
        cats = [k for k in categories(df_reg[col]) if pal.get(k)]
        return {"kind": "cluster", "title": col, "entries": cats, "colors": [pal[k] for k in cats]}
    lo, hi = marker_range(df_reg[col].to_numpy(float), c)
    return {"kind": "marker", "title": col, "ticks": [fmt(hi), fmt(lo)], "range": [lo, hi]}


def prepare(spec: dict, spec_path=None, root=None) -> Prepared:
    spec = normalize(spec)
    ipath = resolve_path(spec["image"]["path"], spec_path, root)
    img = open_image(ipath, spec["image"].get("pixel_size_um_override"), spec["image"].get("series", 0))
    check_image(spec, img, ipath)
    if not img.pixel_size_um:
        raise ValueError("the image has no pixel size; set image.pixel_size_um_override in the spec")
    bbox, geom = region_bbox(spec, img)
    v = spec["view"]
    view = View(bbox[2] - bbox[0], bbox[3] - bbox[1], v["rotate"], v["flip"])
    ib, iview = None, None
    if spec["inset"]:
        x0, y0, x1, y1 = spec["inset"]["bbox_px"]
        ib = (max(int(x0), 0), max(int(y0), 0), min(int(x1), img.width), min(int(y1), img.height))
        iview = View(ib[2] - ib[0], ib[3] - ib[1], v["rotate"], v["flip"])
    df, mask, legend = None, None, None
    if spec["cells"] and spec["panels"]["main"]:   # cells are drawn on the main image or beside it
        mask, df_all = load_cells(spec, img, bbox, spec_path, root)
        c = spec["cells"]
        if df_all is not None and c["color_by"] == "cluster" and c.get("column") in df_all.columns:
            # colours from all the table's levels, not only the region's, as the composer does
            c["palette"] = fill_palette(c.get("palette"), categories(df_all[c["column"]]))
        df = cells_in_region(spec, df_all, mask, bbox, geom)
        legend = legend_info(spec, df)
    chans = spec["channels"]
    singles = singles_list(spec)
    s_inset = bool(iview) and spec["panels"]["singles_view"] == "inset"
    sv = iview if s_inset else view
    info = {"aspect": view.vh / view.vw, "inset_aspect": (iview.vh / iview.vw) if iview else None,
            "labels": [c["label"] for c in chans] if chans else [], "singles": len(singles),
            "singles_aspect": sv.vh / sv.vw, "legend": legend,
            "arrow_legend": [t for t, _ in arrow_legend(spec)]}
    lay = layout(spec, info)
    return Prepared(spec, img, bbox, geom, view, ib, iview, lay, singles, s_inset, df, mask, legend, info=info)


def _read(p: Prepared, bbox, view: View, panel_w_mm: float, geom=None, chans=None):
    """Raw channel planes of bbox at the resolution the panel needs; region orientation."""
    dpi = float(p.spec["output"]["dpi"])
    need_w = panel_w_mm / 25.4 * dpi          # view-width pixels needed
    vw_native = view.vw
    f = max(1.0, vw_native / need_w)
    rw, rh = bbox[2] - bbox[0], bbox[3] - bbox[1]
    shape = (max(1, int(round(rh / f))), max(1, int(round(rw / f))))
    chans = p.spec["channels"] if chans is None else chans
    planes = [p.img.read(ch["name"], bbox, shape).astype(np.float32) for ch in chans]
    m = None
    if geom is not None and p.spec["region"]["blank_outside"]:
        m = polygon_mask(geom, bbox, shape)
        planes = [np.where(m, a, 0) for a in planes]
    return planes, shape, m


# ------------------------------------------------------------------ drawing
def render(spec: dict, out_base=None, spec_path=None, root=None, formats=None, panels_dir=None) -> list[Path]:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.lines import Line2D
    from matplotlib.patches import Rectangle

    logging.getLogger("matplotlib.font_manager").setLevel(logging.ERROR)
    t0 = time.time()
    p = prepare(spec, spec_path, root)
    s, lay = p.spec, p.lay
    st = s["style"]
    W, H = lay["W"], lay["H"]
    fpt = float(st["font_size_pt"])
    fmm = lay["font_mm"]
    bg = "#000000" if st["background"] == "black" else "#ffffff"
    side_bg = {"black": "#000000", "white": "#ffffff", "none": bg}[st["side_fill"]]
    fg = "#000000" if side_bg == "#ffffff" else "#ffffff"   # legend text
    vector = True
    matplotlib.rcParams.update({"pdf.fonttype": 42, "ps.fonttype": 42, "svg.fonttype": "none",
                                "font.family": "sans-serif",
                                "font.sans-serif": [st["font"], "Arial", "Helvetica", "Liberation Sans", "DejaVu Sans"]})
    fig = plt.figure(figsize=(W / 25.4, H / 25.4), dpi=float(s["output"]["dpi"]), facecolor=bg)

    def fx(x):
        return x / W

    def fy(y):
        return 1 - y / H

    def mm_rect(x, y, w, h, **kw):
        fig.add_artist(Rectangle((fx(x), fy(y + h)), w / W, h / H, transform=fig.transFigure, **kw))

    def mm_text(x, y, txt, color, ha="left", va="top", size=None, bold=False):
        return fig.text(fx(x), fy(y), txt, color=color, ha=ha, va=va, fontsize=size or fpt,
                        fontweight="bold" if bold else "normal")

    name_bold = bool(s["labels"].get("bold"))   # channel names
    name_box = bool(s["labels"].get("box", True))
    name_corner = label_corner(s) or "top-left"   # singles: the corner of the names on the image, else top left

    def names(anchors, align, box, texts, colors):
        """Channel names at the anchors of name_block, on a black block fitted to the measured text."""
        ts = [mm_text(x, y, t, col, ha=align, bold=name_bold) for (x, y), t, col in zip(anchors, texts, colors)]
        if box and ts:
            r = fig.canvas.get_renderer()
            w = max(t.get_window_extent(r).width for t in ts) / fig.dpi * 25.4
            mm_rect(*block_rect(box, w, align, fmm), facecolor="#000000", edgecolor="none", linewidth=0, zorder=1)

    def mm_line(xs, ys, color, lw):
        fig.add_artist(Line2D([fx(x) for x in xs], [fy(y) for y in ys], transform=fig.transFigure, color=color,
                              linewidth=lw, solid_capstyle="butt", solid_joinstyle="miter"))

    def panel(rect, rgb, view: View, name=None):
        x, y, w, h = rect
        ax = fig.add_axes([fx(x), fy(y + h), w / W, h / H])
        ax.set_axis_off()
        ax.imshow(rgb, extent=(0, view.vw, view.vh, 0), interpolation="none" if vector else "nearest",
                  aspect="auto", resample=False)
        ax.set_xlim(0, view.vw)
        ax.set_ylim(view.vh, 0)
        if panels_dir is not None and name:
            from PIL import Image

            Path(panels_dir).mkdir(parents=True, exist_ok=True)
            Image.fromarray(np.round(rgb * 255).astype(np.uint8)).save(Path(panels_dir) / f"{name}.png")
        return ax

    def to_mm(rect, view: View, u, v):
        x, y, w, h = rect
        return x + u / view.vw * w, y + v / view.vh * h

    def scalebar(rect, view: View, length_um=None):
        sb = s["scalebar"]
        if not sb["show"]:
            return None
        width_um = view.vw * p.img.pixel_size_um
        L = float(length_um or 0) or nice_length(width_um)
        bar, txt = scalebar_geom(rect, width_um, L, sb, fmm)
        mm_rect(*bar, facecolor=sb["color"], edgecolor="none", linewidth=0)
        if txt:
            mm_text(txt[0], txt[1], um_text(L), sb["color"], ha="center")
        return L

    arr = s["arrows"]

    def arrows(rect, bbox, view: View):
        """The arrows whose tips lie in bbox, drawn on the panel rect (clipped to it)."""
        if not arr or not arr["items"]:
            return
        from matplotlib.patches import Polygon

        clip = Rectangle((fx(rect[0]), fy(rect[1] + rect[3])), rect[2] / W, rect[3] / H, transform=fig.transFigure,
                         facecolor="none", edgecolor="none")
        f = view.w / (bbox[2] - bbox[0])
        for it in arr["items"]:
            x, y = float(it["x"]), float(it["y"])
            if not (bbox[0] <= x <= bbox[2] and bbox[1] <= y <= bbox[3]):
                continue
            u, v = view.point((x - bbox[0]) * f, (y - bbox[1]) * f)
            tip = to_mm(rect, view, u, v)
            pts = arrow_points(tip, it["angle"], float(arr["size_pt"]) * PT_MM, arr["shape"])
            g = arr["groups"][int(it["group"])]
            lw = float(arr["outline_pt"])
            poly = Polygon([(fx(a), fy(b)) for a, b in pts], closed=True, transform=fig.transFigure,
                           facecolor=g["color"], edgecolor=arr["outline_color"] if lw > 0 else "none",
                           linewidth=lw, joinstyle="round")
            fig.add_artist(poly)
            poly.set_clip_path(clip)

    arrows_on_main = bool(arr) and (arr["main"] or not p.inset_bbox)
    chans = s["channels"]
    main = lay["main"]
    show_main = main is not None
    sb_main = sb_inset = None
    c = s["cells"]
    if show_main:
        main_planes, rshape, rmask = _read(p, p.bbox, p.view, main[2], p.geom)
        comp = composite(main_planes, chans) if chans else np.zeros((*rshape, 3), np.float32)

        # cells
        c = s["cells"]
        cells_rgb = None
        lut = None
        if c and p.mask is not None:
            if p.cells_df is not None:
                ids, rgb, ok = cell_colors(p.cells_df, c)
            else:
                ids, rgb, ok = np.zeros(0, np.int64), np.zeros((0, 3), np.float32), np.zeros(0, bool)
            mx = int(p.mask.lab.max())
            if c["color_by"] == "none" or p.cells_df is None:
                lut = np.zeros((mx + 1, 4), np.float32)
                lut[1:, :3] = hex_rgb(c["outline_color"])
                lut[1:, 3] = 1
            else:
                lut = lut_for(ids, rgb, ok, mx)

        def cell_layer(base, bbox, shape, view: View, rect, geom=None):
            lab = resize_labels(p.mask.crop(bbox), shape)
            if geom is not None and s["region"]["blank_outside"]:
                lab = np.where(polygon_mask(geom, bbox, shape), lab, 0)
            vlab = view.array(lab)
            px_per_pt = vlab.shape[1] / (rect[2] / PT_MM)
            return draw_cells(base, vlab, lut, c, px_per_pt)

        def dots(ax, bbox, view: View, geom=None):
            df = p.cells_df
            xc, yc = xy_columns(df, c.get("x_column"), c.get("y_column"))
            x, y = df[xc].to_numpy(float), df[yc].to_numpy(float)
            ins = (x >= bbox[0]) & (x < bbox[2]) & (y >= bbox[1]) & (y < bbox[3])
            ids, rgb, ok = cell_colors(df, c)
            sel = ins & ok
            f = view.w / (bbox[2] - bbox[0])
            u, v = view.point((x[sel] - bbox[0]) * f, (y[sel] - bbox[1]) * f)
            ax.scatter(u, v, s=float(c["dot_size_pt"]) ** 2, c=rgb[sel], linewidths=0, alpha=float(c["alpha"]))

        cells_on_main = bool(c) and c["panel"] == "overlay"
        base_main = comp if (not c or c["show_image"] or not cells_on_main) else np.zeros_like(comp)
        main_rgb = p.view.array(base_main)
        if cells_on_main and c["style"] != "dots":
            main_rgb = cell_layer(main_rgb, p.bbox, rshape, p.view, main, p.geom)
        ax_main = panel(main, main_rgb, p.view, "main")
        if cells_on_main and c["style"] == "dots":
            dots(ax_main, p.bbox, p.view, p.geom)
        sb_main = scalebar(main, p.view, s["scalebar"]["length_um"])
        if arrows_on_main:
            arrows(main, p.bbox, p.view)

        if lay["cells"]:
            base = p.view.array(comp) if c["show_image"] else np.zeros_like(p.view.array(comp))
            if c["style"] != "dots":
                base = cell_layer(base, p.bbox, rshape, p.view, lay["cells"], p.geom)
            axc = panel(lay["cells"], base, p.view, "cells")
            if c["style"] == "dots":
                dots(axc, p.bbox, p.view, p.geom)
            scalebar(lay["cells"], p.view, sb_main)
            if arrows_on_main:
                arrows(lay["cells"], p.bbox, p.view)

        # region outline
        if p.geom is not None and s["region"]["outline"]:
            for ring in polygon_rings(p.geom):
                u, v = p.view.point(ring[:, 0] - p.bbox[0], ring[:, 1] - p.bbox[1])
                xs, ys = to_mm(main, p.view, np.asarray(u), np.asarray(v))
                mm_line(xs, ys, s["region"]["outline_color"], float(s["region"]["outline_width_pt"]))

        # inset
        sb_inset = None
        if p.inset_bbox:
            ins = s["inset"]
            ib = p.inset_bbox
            rect = lay["inset"]
            planes, ishape, _ = _read(p, ib, p.inset_view, rect[2], p.geom)
            irgb = p.inset_view.array(composite(planes, chans) if chans else np.zeros((*ishape, 3), np.float32))
            if cells_on_main and not c["show_image"]:
                irgb = np.zeros_like(irgb)
            if cells_on_main and c["style"] != "dots":
                irgb = cell_layer(irgb, ib, ishape, p.inset_view, rect, p.geom)
            axi = panel(rect, irgb, p.inset_view, "inset")
            if cells_on_main and c["style"] == "dots":
                dots(axi, ib, p.inset_view, p.geom)
            sb_inset = scalebar(rect, p.inset_view, ins["scalebar_um"])
            if arr:
                arrows(rect, ib, p.inset_view)
            # box on the main panel
            bx0, by0, bx1, by1 = p.view.rect(ib[0] - p.bbox[0], ib[1] - p.bbox[1], ib[2] - p.bbox[0], ib[3] - p.bbox[1])
            X0, Y0 = to_mm(main, p.view, bx0, by0)
            X1, Y1 = to_mm(main, p.view, bx1, by1)
            lw = float(ins["box_width_pt"])
            col = ins["box_color"]
            mm_line([X0, X1, X1, X0, X0], [Y0, Y0, Y1, Y1, Y0], col, lw)
            ix, iy, iw, ih = rect
            mm_line([ix, ix + iw, ix + iw, ix, ix], [iy, iy, iy + ih, iy + ih, iy], col, lw)
            if ins["connectors"] and ins["placement"] == "side":
                mm_line([X1, ix], [Y0, iy], col, lw * 0.75)
                mm_line([X1, ix], [Y1, iy + ih], col, lw * 0.75)

    # single-channel panels: the main view or the inset, merged channels then grey-only ones
    if lay["singles"]:
        if p.singles_inset:
            s_bbox, s_view = p.inset_bbox, p.inset_view
            s_len = sb_inset if show_main else s["inset"]["scalebar_um"]
            s_planes, _, _ = _read(p, s_bbox, s_view, lay["singles"][0][2], p.geom, [c for c, _ in p.singles])
        elif show_main:
            s_bbox, s_view, s_len = p.bbox, p.view, sb_main
            extra = [c for c, _ in p.singles[len(chans) if s["panels"]["singles_merged"] else 0:]]
            more, _, _ = _read(p, p.bbox, p.view, main[2], p.geom, extra) if extra else ([], None, None)
            s_planes = (main_planes if s["panels"]["singles_merged"] else []) + more
        else:
            s_bbox, s_view, s_len = p.bbox, p.view, s["scalebar"]["length_um"]
            s_planes, _, _ = _read(p, p.bbox, p.view, lay["singles"][0][2], p.geom, [c for c, _ in p.singles])
        sb_where = s["scalebar"]["singles"]
        if not show_main and sb_where is False:
            sb_where = "first"   # without the main image, the panels carry the scale bar
        for i, rect in enumerate(lay["singles"]):
            ch, gray = p.singles[i]
            rgb = s_view.array(single(s_planes[i], ch, gray))
            panel(rect, rgb, s_view, f"single_{i + 1:02d}_{_safe(ch['label'])}")
            if s["panels"]["singles_names"]:
                names(*name_block(rect, [ch["label"]], name_corner, name_box, fmm, name_bold), [ch["label"]],
                      ["#ffffff" if gray else ch["color"]])
            if sb_where is True or (sb_where == "first" and i == 0):
                L = scalebar(rect, s_view, s_len)
                if not show_main and i == 0:
                    sb_main, sb_inset = (None, L) if p.singles_inset else (L, None)
            if arr and arr["singles"]:
                arrows(rect, s_bbox, s_view)

    # channel names and legend
    if lay["side"] and st["side_fill"] != "none":
        mm_rect(*lay["side"], facecolor=side_bg, edgecolor="none", linewidth=0, zorder=-10)
    names(lay["labels"], lay["labels_align"], lay["label_box"], [ch["label"] for ch in chans], [ch["color"] for ch in chans])
    lg = lay["legend"]
    if lg:
        L = p.legend
        mm_text(lg["title"][0], lg["title"][1], L["title"], fg)
        if L["kind"] == "cluster":
            for it, name, colr in zip(lg["items"], L["entries"], L["colors"]):
                mm_rect(*it["swatch"], facecolor=colr, edgecolor="none", linewidth=0)
                mm_text(it["text"][0], it["text"][1], name, fg)
        else:
            x, y, w, h = lg["bar"]
            axb = fig.add_axes([fx(x), fy(y + h), w / W, h / H])
            axb.set_axis_off()
            axb.imshow(cmap_lut(c["cmap"])[::-1, None, :], aspect="auto", extent=(0, 1, 0, 1), interpolation="bilinear")
            (tx0, ty0), (tx1, ty1) = lg["ticks"]
            mm_text(tx0, ty0, L["ticks"][0], fg)
            mm_text(tx1, ty1, L["ticks"][1], fg, va="bottom")
    for it, (label, colr) in zip(lay["arrow_legend"], arrow_legend(s)):
        gx, gy, gw, gh = it["glyph"]
        ang = math.radians(float(arr["angle"]))
        tip = (gx + gw / 2 + 0.5 * gw * math.cos(ang), gy + gh / 2 + 0.5 * gh * math.sin(ang))
        from matplotlib.patches import Polygon

        fig.add_artist(Polygon([(fx(a), fy(b)) for a, b in arrow_points(tip, arr["angle"], gw, arr["shape"])], closed=True,
                               transform=fig.transFigure, facecolor=colr, edgecolor="none"))
        mm_text(it["text"][0], it["text"][1], label, fg)

    # save
    fmts = formats or s["output"]["formats"]
    out_base = Path(out_base) if out_base is not None else figure_base(s["output"]["basename"], spec_path)
    out_base.parent.mkdir(parents=True, exist_ok=True)
    suppl_path(out_base, "").parent.mkdir(exist_ok=True)
    desc = json.dumps(s, ensure_ascii=False)
    written = []
    for f in fmts:
        path = out_base.with_name(out_base.name + "." + f)
        kw = {"facecolor": bg, "dpi": float(s["output"]["dpi"])}
        if f == "png":
            kw["metadata"] = {"Software": f"quattropak {__version__}", "Description": desc}
        elif f == "pdf":
            kw["metadata"] = {"Creator": f"quattropak {__version__}", "Subject": desc}
        elif f == "svg":
            kw["metadata"] = {"Creator": f"quattropak {__version__}", "Description": desc}
        elif f == "tiff":
            kw["pil_kwargs"] = {"compression": "tiff_lzw"}
        fig.savefig(path, format=f, **kw)
        written.append(path)
    plt.close(fig)

    # methods text and the spec that was used
    txt = methods_text(p, sb_main, sb_inset)
    tp = suppl_path(out_base, "_legend.txt")
    tp.write_text(txt, encoding="utf-8")
    written.append(tp)
    used = suppl_path(out_base, ".spec.json")
    if spec_path is None or used.resolve() != Path(spec_path).resolve():
        rec = dict(s)
        rec["quattropak"] = __version__
        rec["rendered"] = {"date": time.strftime("%Y-%m-%d %H:%M"), "size_mm": [round(W, 2), round(H, 2)]}
        used.write_text(json.dumps(rec, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
        written.append(used)
    log.info("figure %.1f x %.1f mm written in %.1f s: %s", W, H, time.time() - t0, ", ".join(str(w) for w in written))
    p.img.close()
    return written


def _safe(s: str) -> str:
    import re

    return re.sub(r"[^\w.+-]+", "_", s).strip("_") or "channel"


def methods_text(p: Prepared, sb_main, sb_inset) -> str:
    s = p.spec
    px = p.img.pixel_size_um
    x0, y0, x1, y1 = p.bbox
    lines = [f"Figure rendered with quattropak {__version__} from {image_label(s['image']['path'], s['image'].get('series', 0))} "
             f"({px:g} µm/pixel).",
             f"Region: {s['region'].get('name') or s['region']['type']}, {(x1 - x0) * px:.0f} x {(y1 - y0) * px:.0f} µm "
             f"(pixels x {x0}-{x1}, y {y0}-{y1})" + (f", rotated {s['view']['rotate']}°" if s['view']['rotate'] else "")
             + (", mirrored" if s["view"]["flip"] else "") + "."]
    if s["channels"]:
        lines.append("Channels (colour, display range low-high, gamma): " + "; ".join(
            f"{c['label']}{' (' + c['name'] + ')' if c['label'] != c['name'] else ''} {c['color']}, "
            f"{fmt(float(c['min']))}-{fmt(float(c['max']))}" + (f", gamma {float(c['gamma']):g}" if float(c['gamma']) != 1 else "")
            for c in s["channels"]) + ". Colours are mixed additively; the same display range is used in every panel.")
    if not s["panels"]["main"]:
        lines.append("Only single-channel panels are shown"
                     + (" (of the inset)." if p.singles_inset else " (of the whole region)."))
        if s["scalebar"]["show"] and (sb_main or sb_inset):
            lines.append(f"Scale bar on the single-channel panels: {um_text(sb_main or sb_inset)}.")
    elif s["scalebar"]["show"] and sb_main:
        lines.append(f"Scale bar: {um_text(sb_main)}" + (f"; inset: {um_text(sb_inset)}" if sb_inset else "") + ".")
    if p.inset_bbox:
        a, b, c_, d = p.inset_bbox
        lines.append(f"Inset: {(c_ - a) * px:.0f} x {(d - b) * px:.0f} µm (pixels x {a}-{c_}, y {b}-{d}), "
                     f"{(x1 - x0) / (c_ - a):.1f}x enlarged relative to the full region.")
    c = s["cells"] if s["panels"]["main"] else None
    if c:
        if c["color_by"] == "none":
            what = "cell outlines"
        elif c["color_by"] == "cluster":
            what = f"cells coloured by {c['column']}"
        else:
            rng = p.legend["range"] if p.legend else marker_range(p.cells_df[c["column"]].to_numpy(float), c)
            what = f"cells coloured by {c['column']} ({c['cmap']}, {fmt(rng[0])}-{fmt(rng[1])})"
        n = len(p.cells_df) if p.cells_df is not None else (len(np.unique(p.mask.crop(p.bbox))) - 1)
        lines.append(f"Cells: {what}, drawn as {c['style']} ({n} cells in the region).")
    if s["extra_channels"]:
        lines.append("Shown only as single grey panels (display range, gamma): " + "; ".join(
            f"{c['label']}{' (' + c['name'] + ')' if c['label'] != c['name'] else ''} "
            f"{fmt(float(c['min']))}-{fmt(float(c['max']))}" + (f", gamma {float(c['gamma']):g}" if float(c['gamma']) != 1 else "")
            for c in s["extra_channels"]) + ".")
    a = s["arrows"]
    if a and a["items"]:
        n_by = [sum(1 for it in a["items"] if int(it["group"]) == i) for i in range(len(a["groups"]))]
        parts = [f"{g['label'] or 'arrows'} ({g['color']}): {n}" for g, n in zip(a["groups"], n_by) if n]
        lines.append(f"Arrows mark {len(a['items'])} positions, at the same image coordinates in every panel showing them ("
                     + "; ".join(parts) + ").")
    return "\n".join(lines) + "\n"
