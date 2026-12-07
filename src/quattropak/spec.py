"""The figure spec: one JSON file that holds every choice made in the composer, so that
`quattropak render figure.json` rebuilds the identical figure.

File paths in a spec are stored as given to `quattropak compose` (relative to the folder it was
run from). `render` looks for them relative to the spec file, then to the current folder, then
to --root, and checks that the image found has the recorded channels and size.
"""
from __future__ import annotations

import copy
import json
import logging
from pathlib import Path

from . import __version__

log = logging.getLogger("quattropak")

SPEC_VERSION = 1

DEFAULTS = {
    "region": {"type": "full", "blank_outside": True, "outline": False, "outline_color": "#ffffff", "outline_width_pt": 0.75},
    "view": {"rotate": 0, "flip": False},
    "panels": {"main": True, "singles": "none", "singles_columns": 0, "singles_color": "channel", "singles_names": True,
               "singles_view": "main", "singles_merged": True},
    "labels": {"position": "top-left", "bold": False, "box": True},
    "scalebar": {"show": True, "length_um": 0, "position": "bottom-right", "color": "#ffffff", "thickness_pt": 2.0,
                 "text": True, "singles": False},
    "inset": None,
    "inset_defaults": {"placement": "side", "size": 0.38, "box_color": "#ffffff", "box_width_pt": 1.0,
                       "connectors": True, "scalebar_um": 0},
    "arrows": None,
    "arrows_defaults": {"items": [], "groups": [{"label": "", "color": "#ffffff"}], "shape": "head", "size_pt": 6.0,
                        "angle": 135, "outline_color": "#000000", "outline_pt": 0.5, "main": False, "singles": True,
                        "legend": True},
    "cells": None,
    "cells_defaults": {"color_by": "none", "column": None, "style": "outline", "palette": {}, "cmap": "viridis",
                       "vmin": None, "vmax": None, "outline_color": "#ffffff", "outline_width_pt": 0.35,
                       "boundaries": False, "alpha": 1.0, "dot_size_pt": 2.0, "show_image": True,
                       "panel": "overlay", "legend": True, "id_column": None, "x_column": None, "y_column": None,
                       "sample": None, "mask": None, "tables": []},
    "style": {"background": "white", "side_fill": "black", "font": "Arial", "font_size_pt": 7.0, "gap_mm": 1.0},
    "output": {"basename": "figure", "width_mm": 180.0, "dpi": 600, "formats": ["pdf"]},
}

SINGLES = ("none", "right", "below")
SINGLES_VIEW = ("main", "inset")
ARROW_SHAPES = ("head", "arrow")
ARROW_COLORS = ("#ffffff", "#ffb000", "#56b4e9", "#ff6ec7", "#00e0a0", "#ff5a36")
CORNERS = ("top-left", "top-right", "bottom-left", "bottom-right")
LABELS = (*CORNERS, "right", "left", "none")   # a corner of the image, a side column, none
COLOR_BY = ("none", "cluster", "marker")
STYLES = ("fill", "outline", "dots")
CMAPS = ("viridis", "magma", "inferno", "plasma", "cividis", "turbo", "gray")


def _merge(base, over):
    if not isinstance(base, dict) or not isinstance(over, dict):
        return copy.deepcopy(over)
    out = copy.deepcopy(base)
    for k, v in over.items():
        out[k] = _merge(out[k], v) if k in out and isinstance(out[k], dict) and isinstance(v, dict) else copy.deepcopy(v)
    return out


def normalize(spec: dict) -> dict:
    """Fill in defaults and check values; raises ValueError with a readable message."""
    s = copy.deepcopy(spec)
    if int(s.get("spec_version", SPEC_VERSION)) > SPEC_VERSION:
        raise ValueError(f"spec_version {s['spec_version']} is newer than this quattropak ({__version__}); please update")
    if not s.get("image", {}).get("path"):
        raise ValueError("spec.image.path is missing")
    ser = s["image"].get("series", 0)
    if not isinstance(ser, int) or isinstance(ser, bool) or ser < 0:
        raise ValueError(f"spec.image.series must be a whole number >= 0 (is {ser!r})")
    for k in ("region", "view", "panels", "labels", "scalebar", "style", "output"):
        s[k] = _merge(DEFAULTS[k], s.get(k) or {})
    if s.get("inset"):
        s["inset"] = _merge(DEFAULTS["inset_defaults"], s["inset"])
        b = s["inset"].get("bbox_px")
        if not (isinstance(b, list) and len(b) == 4 and b[2] > b[0] and b[3] > b[1]):
            raise ValueError("inset.bbox_px must be [x0, y0, x1, y1] with x1 > x0 and y1 > y0")
        if s["inset"]["placement"] not in ("side", *CORNERS):
            raise ValueError(f"inset.placement must be side or one of {CORNERS}")
    else:
        s["inset"] = None
    if s.get("cells"):
        s["cells"] = _merge(DEFAULTS["cells_defaults"], s["cells"])
        c = s["cells"]
        if c["color_by"] not in COLOR_BY:
            raise ValueError(f"cells.color_by must be one of {COLOR_BY}")
        if c["style"] not in STYLES:
            raise ValueError(f"cells.style must be one of {STYLES}")
        if c["panel"] not in ("overlay", "separate"):
            raise ValueError("cells.panel must be overlay or separate")
        if c["cmap"] not in CMAPS:
            raise ValueError(f"cells.cmap must be one of {CMAPS}")
        if c["color_by"] != "none" and not c.get("column"):
            raise ValueError("cells.column is needed to colour cells by cluster or marker")
        if c["color_by"] != "none" and not c.get("tables"):
            raise ValueError("cells: colouring by cluster or marker needs a cell table (cells.tables)")
        if not c.get("mask") and not c.get("tables"):
            raise ValueError("cells: give a mask (cells.mask) and/or cell tables (cells.tables)")
        if not c.get("mask") and c["style"] != "dots":
            c["style"] = "dots"
        if c["style"] == "dots" and not c.get("tables"):
            raise ValueError("cells: dots need a cell table with x/y columns")
    else:
        s["cells"] = None
    if s.get("arrows"):
        s["arrows"] = _merge(DEFAULTS["arrows_defaults"], s["arrows"])
        a = s["arrows"]
        if a["shape"] not in ARROW_SHAPES:
            raise ValueError(f"arrows.shape must be one of {ARROW_SHAPES}")
        if not a["groups"]:
            raise ValueError("arrows.groups needs at least one group")
        for i, g in enumerate(a["groups"]):
            g.setdefault("label", "")
            g.setdefault("color", ARROW_COLORS[i % len(ARROW_COLORS)])
        for it in a["items"]:
            if not all(isinstance(it.get(k), (int, float)) for k in ("x", "y")):
                raise ValueError("every arrow needs x and y (image pixels)")
            it.setdefault("group", 0)
            it.setdefault("angle", a["angle"])
            if not 0 <= int(it["group"]) < len(a["groups"]):
                raise ValueError(f"arrow group {it['group']} does not exist (arrows.groups has {len(a['groups'])})")
    else:
        s["arrows"] = None
    if s["panels"]["singles_view"] not in SINGLES_VIEW:
        raise ValueError(f"panels.singles_view must be one of {SINGLES_VIEW}")
    if s["scalebar"]["singles"] not in (True, False, "first"):
        raise ValueError("scalebar.singles must be true, false or \"first\"")
    if s["panels"]["singles"] not in SINGLES:
        raise ValueError(f"panels.singles must be one of {SINGLES}")
    if s["labels"]["position"] == "overlay":   # before 0.7.0b2: names on the image, top left
        s["labels"]["position"] = "top-left"
    if s["labels"]["position"] not in LABELS:
        raise ValueError(f"labels.position must be one of {LABELS}")
    for k in ("bold", "box"):
        if not isinstance(s["labels"][k], bool):
            raise ValueError(f"labels.{k} must be true or false")
    if s["scalebar"]["position"] not in CORNERS:
        raise ValueError(f"scalebar.position must be one of {CORNERS}")
    if s["style"]["background"] not in ("black", "white"):
        raise ValueError("style.background must be black or white")
    if s["style"]["side_fill"] not in ("black", "white", "none"):
        raise ValueError("style.side_fill must be black, white or none")
    chans = s["channels"] = s.get("channels") or []
    s["extra_channels"] = s.get("extra_channels") or []
    if not isinstance(s["panels"]["main"], bool):
        raise ValueError("panels.main must be true or false")
    if not s["panels"]["main"]:
        if not singles_list(s):
            raise ValueError("panels.main is false, but there are no single-channel panels to show")
    elif not chans and not s["cells"]:   # cells alone make a figure (on black where no channel is shown)
        raise ValueError("spec.channels is empty: choose at least one channel, or show cells")
    for ch in chans + s["extra_channels"]:
        ch.setdefault("label", ch["name"])
        ch.setdefault("gamma", 1.0)
        if float(ch["max"]) <= float(ch["min"]):
            raise ValueError(f"channel {ch['name']}: max must be larger than min")
    fm = s["output"]["formats"]
    if isinstance(fm, str):
        s["output"]["formats"] = [fm]
    bad = [f for f in s["output"]["formats"] if f not in ("pdf", "svg", "png", "tiff")]
    if bad:
        raise ValueError(f"unknown output formats {bad} (pdf, svg, png, tiff)")
    s["spec_version"] = SPEC_VERSION
    return s


def singles_list(spec: dict) -> list[tuple[dict, bool]]:
    """The single-channel panels in order, as (channel, grey): the merged channels (unless
    panels.singles_merged is false), then the grey-only extra channels."""
    gray = spec["panels"]["singles_color"] == "gray"
    out = [(c, gray) for c in spec["channels"]] if spec["panels"]["singles_merged"] else []
    return out + [(c, True) for c in spec.get("extra_channels") or []]


def arrow_legend(spec: dict) -> list[tuple[str, str]]:
    """(label, colour) of the arrow groups shown in the legend: labelled groups with arrows."""
    a = spec.get("arrows")
    if not a or not a["legend"]:
        return []
    used = {int(it["group"]) for it in a["items"]}
    return [(g["label"], g["color"]) for i, g in enumerate(a["groups"]) if i in used and str(g["label"]).strip()]


def load_spec(path) -> dict:
    p = Path(path)
    try:
        s = json.loads(p.read_text(encoding="utf-8"))
    except json.JSONDecodeError as e:
        raise ValueError(f"{p}: not valid JSON ({e})") from None
    return normalize(s)


def save_spec(spec: dict, path) -> Path:
    p = Path(path)
    out = copy.deepcopy(spec)
    out["quattropak"] = __version__
    p.write_text(json.dumps(out, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    return p


FIGURES_DIR = "figures"   # rendered figures, by default in this folder next to the spec
SUPPL_DIR = "suppl"       # their supplementary files (legend text, the spec used, panels), in this folder beside them


def figure_base(basename: str, spec_path=None) -> Path:
    """Default output path (without extension): <spec folder>/figures/<basename>. A spec that already lies in
    a figures folder, or in its suppl folder (as the spec a render writes), renders into that figures folder."""
    d = Path(spec_path).resolve().parent if spec_path else Path.cwd()
    if d.name == SUPPL_DIR and d.parent.name == FIGURES_DIR:
        d = d.parent
    elif d.name != FIGURES_DIR:
        d = d / FIGURES_DIR
    return d / basename


def suppl_path(out_base, suffix: str) -> Path:
    """A supplementary file of the figure at out_base: in the suppl folder beside its image files."""
    out_base = Path(out_base)
    return out_base.parent / SUPPL_DIR / (out_base.name + suffix)


def resolve_path(rel: str, spec_path=None, root=None) -> Path:
    """Find a file named in a spec: absolute, next to the spec, in the current folder, or under root."""
    p = Path(rel).expanduser()
    tried = []
    cands = [p] if p.is_absolute() else []
    if not p.is_absolute():
        if root:
            cands.append(Path(root) / p)
        if spec_path:
            cands.append(Path(spec_path).resolve().parent / p)
        cands.append(Path.cwd() / p)
    for c in cands:
        tried.append(str(c))
        if c.exists():
            return c
    raise FileNotFoundError(f"{rel} not found. Tried: {'; '.join(tried)}. Run from the folder where you ran "
                            f"`quattropak compose`, or pass --root.")


def store_path(path) -> str:
    """Path to write into a spec: relative to the current folder when below it, else absolute."""
    p = Path(path).resolve()
    try:
        return str(p.relative_to(Path.cwd().resolve()))
    except ValueError:
        return str(p)
