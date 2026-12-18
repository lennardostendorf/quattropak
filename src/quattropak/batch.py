"""Batch rendering: one figure spec (the *template*, saved from the composer) applied to many
images and/or regions.

Everything that defines the look comes from the template: channels with colours, display ranges
and gamma, panels, channel names, scale bar, style and output settings. Per item only what belongs
to one image changes: the image, the region, the inset, the cell files and the file name. Each
item becomes a complete, normal spec, rendered with `render()` and written next to its figure (so
one figure of a batch can be opened in the composer and changed on its own).

Items come from a CSV / TSV (one row per figure), a JSON list, a batch JSON
{"template": "figure.json", "items": [...]}, every polygon of a GeoJSON (`regions_items`) or the
samples of a vollmilch output folder (`vollmilch_items`).

    from quattropak import render_batch
    results = render_batch("figure.json", "items.csv")
"""
from __future__ import annotations

import copy
import csv
import json
import logging
import re
from dataclasses import dataclass, field
from pathlib import Path

from .spec import DEFAULTS, figure_base, load_spec, normalize, resolve_path, store_path

log = logging.getLogger("quattropak")

ITEM_KEYS = ("name", "image", "series", "region", "inset", "mask", "mask_offset", "cells", "sample", "arrows")
CSV_KEYS = tuple(k for k in ITEM_KEYS if k != "arrows")
REGION_STYLE = ("blank_outside", "outline", "outline_color", "outline_width_pt")


@dataclass
class BatchItem:
    name: str                 # file-safe, unique in the batch
    spec: dict                # complete, normalized spec
    where: str                # "row 3" of a CSV, "item 2" of a JSON list
    notes: list = field(default_factory=list)
    batch: str = ""           # the template's output.basename: figures are <batch>_<name>
    key: tuple = ()           # (image path, series): the image, while the batch is expanded
    limits_given: dict = field(default_factory=dict)   # {channel: {"min": v, "max": v}} from the item
    limits: list = field(default_factory=list)          # [(label, min, max, how)] per channel, as rendered
    contrast_note: str = ""   # for the legend file, when display ranges were set per image or batch


@dataclass
class BatchResult:
    name: str
    status: str               # rendered, failed, checked (dry run)
    image: str
    region: str
    width_mm: float
    files: list = field(default_factory=list)
    notes: list = field(default_factory=list)
    error: str | None = None
    limits: str = ""


class BatchError(ValueError):
    """Problems found while checking a batch, all of them, each with its row."""

    def __init__(self, problems: list[str]):
        self.problems = list(problems)
        n = len(self.problems)
        super().__init__(f"{n} problem{'s' if n > 1 else ''} in the batch, nothing was rendered:\n  "
                         + "\n  ".join(self.problems))


def _safe(s: str) -> str:
    return re.sub(r"[^\w.+-]+", "_", str(s)).strip("_.")


# ---------------------------------------------------------------------------------------- reading items
def read_items(path) -> tuple[list[dict], list[str], str | None]:
    """(items, where each item is, template named in the file or None) from a CSV / TSV or JSON file."""
    p = Path(path)
    if p.suffix.lower() == ".json":
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
        except json.JSONDecodeError as e:
            raise ValueError(f"{p}: not valid JSON ({e})") from None
        template = None
        if isinstance(data, dict):
            if "items" not in data:
                raise ValueError(f"{p}: a batch JSON is a list of items, or {{\"template\": ..., \"items\": [...]}}")
            template, data = data.get("template"), data["items"]
        if not isinstance(data, list) or not all(isinstance(i, dict) for i in data):
            raise ValueError(f"{p}: items must be a list of objects")
        return [dict(i) for i in data], [f"item {k + 1}" for k in range(len(data))], template
    sep = "\t" if p.suffix.lower() in (".tsv", ".tab", ".txt") else ","
    with open(p, newline="", encoding="utf-8-sig") as fh:
        rows = list(csv.reader(fh, delimiter=sep))
    rows = [r for r in rows if any(c.strip() for c in r)]
    if not rows:
        raise ValueError(f"{p}: empty")
    head = [c.strip().lower() if c.strip().lower() in CSV_KEYS else _limit_key(c.strip()) or c.strip()
            for c in rows[0]]
    bad = [c for c in head if c not in CSV_KEYS and not _limit_key(c)]
    if bad:
        raise ValueError(f"{p}: unknown column{'s' if len(bad) > 1 else ''} {', '.join(map(repr, bad))}; "
                         f"columns: {', '.join(CSV_KEYS)}, and <channel>.min / <channel>.max")
    if "image" not in head:
        raise ValueError(f"{p}: needs an image column")
    items, where = [], []
    for k, r in enumerate(rows[1:], start=2):
        if len(r) > len(head):
            raise ValueError(f"{p} row {k}: {len(r)} values for {len(head)} columns "
                             f"(put a box such as \"x0,y0,x1,y1\" in quotes)")
        items.append({h: v.strip() for h, v in zip(head, r) if v.strip()})
        where.append(f"row {k}")
    return items, where, None


LIMIT_RE = re.compile(r"^(.+)\.(min|max)$", re.I)


def _limit_key(k: str) -> str | None:
    """'CD3.max' (any case of min/max) -> 'CD3.max'; None for other keys."""
    m = LIMIT_RE.match(str(k))
    return f"{m.group(1)}.{m.group(2).lower()}" if m else None


def regions_items(spec: dict, geojson, names=None, spec_path=None, root=None, images=None, on=None) -> list[dict]:
    """One item per polygon of one or several GeoJSONs (or the polygons named), on the template's image,
    on each of `images`, or on each item of `on` (e.g. vollmilch samples from `vollmilch_items`, whose
    image, mask and cell tables each region then uses). "{stem}" in a GeoJSON path stands for each
    image's name (regions/{stem}.geojson: one GeoJSON per image, as QuPath exports them).

    Several GeoJSONs (or several items of `on`) name each figure after its file (and sample):
    <sample>_<file>, or <sample>_<file>_<polygon> for files with more than one polygon."""
    from .geometry import read_geojson
    from .image import image_stem

    files = [geojson] if isinstance(geojson, (str, Path)) else list(geojson)
    if not files:
        raise ValueError("--regions needs a GeoJSON")
    if images and on:
        raise ValueError("give --images or the samples of --vollmilch, not both")
    if on:
        bases = [{k: v for k, v in b.items() if k not in ("region", "name")} for b in on]
        prefixes = [b.get("sample") or b.get("name") or "" for b in on]
    elif images:
        bases = [{"image": str(resolve_path(str(i), None, root)), "series": 0} for i in images]
        prefixes = [image_stem(b["image"], 0) for b in bases]
    else:
        bases = [{"image": str(resolve_path(spec["image"]["path"], spec_path, root)),
                  "series": spec["image"].get("series", 0)}]
        prefixes = [None]
    if any("{stem}" in str(f) for f in files) and not (images or on):
        raise ValueError("{stem} in --regions needs --images (or --vollmilch)")
    named = len(files) > 1 or bool(on) and len(bases) > 1
    out, found = [], set()
    for base, pre in zip(bases, prefixes):
        for f in files:
            gj = resolve_path(str(f).replace("{stem}", image_stem(base["image"], int(base.get("series") or 0))), None, root)
            polys = read_geojson(gj)
            have = [n for n, _ in polys]
            if names:
                if len(files) == 1:
                    miss = [n for n in names if n not in have]
                    if miss:
                        raise KeyError(f"{gj}: no annotation named {', '.join(map(repr, miss))}. Names: {', '.join(have)}")
                found.update(n for n in names if n in have)
                polys = [(n, g) for n, g in polys if n in names]
            for n, g in polys:
                it = {**base, "region": {"type": "polygon", "name": n, "source": f"{gj.name}#{n}", "geometry": g}}
                if named:
                    parts = [pre if len(bases) > 1 else None, Path(gj.name).stem if len(files) > 1 else None,
                             n if len(files) == 1 or len(polys) > 1 else None]
                    it["name"] = "_".join(p for p in parts if p)
                out.append(it)
    if names and len(files) > 1:
        miss = [n for n in names if n not in found]
        if miss:
            raise KeyError(f"no annotation named {', '.join(map(repr, miss))} in {', '.join(str(f) for f in files)}")
    if not out:
        raise ValueError("--regions: no polygons to render")
    return out


def images_items(images) -> list[dict]:
    """One item per image, each showing the whole image."""
    return [{"image": str(i)} for i in images]


def vollmilch_items(out_dir, samples=None) -> list[dict]:
    """One item per sample of a vollmilch output folder (all samples, or those named): its image,
    region, cell mask and cell tables."""
    from .vollmilch import list_samples, vollmilch_dir, vollmilch_sample

    have = list_samples(out_dir)
    if not have:
        raise FileNotFoundError(f"no samples (samples/*/meta.json) in {vollmilch_dir(out_dir)}")
    if samples:
        miss = [s for s in samples if s not in have]
        if miss:
            raise KeyError(f"no sample {', '.join(map(repr, miss))} in {vollmilch_dir(out_dir)}; samples: {', '.join(have)}")
    items = []
    for s in samples or have:
        v = vollmilch_sample(out_dir, s)
        items.append({"name": s, "image": v["image"], "series": v["series"], "region": v["region"], "mask": v["mask"],
                      "cells": v["tables"], "sample": s, "_auto": True})
    return items


# ---------------------------------------------------------------------------------------- one item
def _box(v, what: str) -> list[int]:
    parts = [x for x in re.split(r"[,;\s]+", v.strip()) if x] if isinstance(v, str) else list(v)
    try:
        b = [int(round(float(x))) for x in parts]
    except (TypeError, ValueError):
        b = []
    if len(b) != 4:
        raise ValueError(f"{what} {v!r}: give x0,y0,x1,y1 in image pixels or file.geojson#Name")
    if b[2] <= b[0] or b[3] <= b[1]:
        raise ValueError(f"{what} {v!r}: x1 must be larger than x0 and y1 larger than y0")
    return b


def _offset(v):
    if v in (None, ""):
        return None
    parts = [x for x in re.split(r"[,;\s]+", v.strip()) if x] if isinstance(v, str) else list(v)
    try:
        return [int(round(float(x))) for x in parts] if len(parts) == 2 else _bad_offset(v)
    except (TypeError, ValueError):
        return _bad_offset(v)


def _bad_offset(v):
    raise ValueError(f"mask_offset {v!r}: give X0,Y0, the image position of the mask's top-left pixel")


def _is_geojson_ref(v) -> bool:
    return isinstance(v, str) and ("#" in v or v.lower().endswith((".geojson", ".json")))


def _geojson_ref(v: str, base, root):
    f, _, name = v.partition("#")
    return resolve_path(f, base, root), (name or None)


def _expand_regions(items, where, base, root):
    """Items whose region is a whole GeoJSON (file.geojson or file.geojson#*) become one item per polygon."""
    from .geometry import read_geojson

    out_i, out_w = [], []
    for it, w in zip(items, where):
        r = it.get("region")
        if _is_geojson_ref(r) and (r.endswith("#*") or "#" not in r):
            f, _ = _geojson_ref(r, base, root)
            for n, g in read_geojson(f):
                out_i.append({**it, "region": {"type": "polygon", "name": n, "source": f"{f.name}#{n}", "geometry": g}})
                out_w.append(f"{w} ({n})")
        else:
            out_i.append(it)
            out_w.append(w)
    return out_i, out_w


def _region(v, base, root, img=None, crop_um=None) -> dict:
    """A region from an item's value; "x,y" with crop_um = (w, h): a box of that size centred there."""
    from .geometry import pick_geojson

    if v in (None, "", "full"):
        return {"type": "full"}
    if isinstance(v, dict):
        return copy.deepcopy(v)
    if _is_geojson_ref(v):
        f, name = _geojson_ref(v, base, root)
        n, g = pick_geojson(f, name)
        return {"type": "polygon", "name": n, "source": f"{f.name}#{n}", "geometry": g}
    parts = [x for x in re.split(r"[,;\s]+", v.strip()) if x] if isinstance(v, str) else list(v)
    if len(parts) == 2:
        if not crop_um:
            raise ValueError(f"region {v!r}: a point (x,y) needs a crop size (--crop-size W,H in µm)")
        try:
            x, y = (float(p) for p in parts)
        except ValueError:
            raise ValueError(f"region {v!r}: x and y must be numbers") from None
        w, h = (float(c) / img.pixel_size_um for c in crop_um)
        x0, y0 = int(round(x - w / 2)), int(round(y - h / 2))
        return {"type": "bbox", "name": f"x{int(round(x))}_y{int(round(y))}",
                "bbox_px": [x0, y0, x0 + int(round(w)), y0 + int(round(h))]}
    return {"type": "bbox", "bbox_px": _box(v, "region")}


def _inset_box(v, img, base, root) -> tuple[list[int], str]:
    from .geometry import geometry_bbox, pick_geojson

    if isinstance(v, dict):
        return _box(v.get("bbox_px"), "inset"), v.get("source", "item")
    if _is_geojson_ref(v):
        f, name = _geojson_ref(v, base, root)
        n, g = pick_geojson(f, name)
        return geometry_bbox(g, img.width, img.height), f"{f.name}#{n}"
    return _box(v, "inset"), "box"


def _check_box(b, img, what: str, notes: list):
    x0, y0, x1, y1 = b
    if min(x1, img.width) <= max(x0, 0) or min(y1, img.height) <= max(y0, 0):
        raise ValueError(f"{what} {b} lies outside the image ({img.width} x {img.height} px)")
    if x0 < 0 or y0 < 0 or x1 > img.width or y1 > img.height:
        notes.append(f"{what} cut to the image ({img.width} x {img.height} px)")


def _with_template_tables(tables: list[str], tpl_tables: list[str], notes: list) -> list[str]:
    """A vollmilch sample's tables plus the template's other tables (e.g. cell types from Seurat added with
    `compose --cells`), before the embeddings. Only tables with a `sample` or `cell_id` column are kept:
    their rows can be matched to each sample; plain object ids would put one sample's values on every sample."""
    from .cells import table_columns
    from .vollmilch import is_vollmilch_table

    have = {str(Path(t).resolve()) for t in tables}
    extra = []
    for t in tpl_tables:
        p = Path(t)
        if str(p.resolve()) in have or is_vollmilch_table(p):
            continue
        if not p.exists():
            notes.append(f"template cell table {p.name} not found, left out")
            continue
        try:
            cols = table_columns(p)
        except Exception as e:   # unreadable: say so rather than fail the figure
            notes.append(f"template cell table {p.name} left out: {e}")
            continue
        if "sample" not in cols and "cell_id" not in cols:
            notes.append(f"template cell table {p.name} left out: no sample or cell_id column to match its rows to each sample")
            continue
        extra.append(store_path(p))
        have.add(str(p.resolve()))
    if not extra:
        return tables
    at = next((i for i, t in enumerate(tables) if Path(t).parent.name == "embeddings"), len(tables))
    return tables[:at] + extra + tables[at:]


def _item_spec(tpl: dict, tpl_key, item: dict, base, root, images: dict, rename=None, crop_um=None):
    """(spec, notes, default name) of one item."""
    from .image import image_stem, open_image
    from .render import region_bbox

    notes = []
    bad = [k for k in item if k not in ITEM_KEYS and not k.startswith("_") and not _limit_key(k)]
    if bad:
        raise ValueError(f"unknown key{'s' if len(bad) > 1 else ''} {', '.join(map(repr, bad))} (allowed: {', '.join(ITEM_KEYS)})")
    if not item.get("image"):
        raise ValueError("no image")
    try:
        series = int(item.get("series") or 0)
    except (TypeError, ValueError):
        raise ValueError(f"series {item.get('series')!r} is not a whole number") from None
    ipath = resolve_path(str(item["image"]), base, root)
    key = (str(ipath.resolve()), series)
    same = key == tpl_key
    override = tpl["image"].get("pixel_size_um_override") if same else None
    if key not in images:
        images[key] = open_image(ipath, override, series)
    img = images[key]
    want = [c["name"] for c in tpl["channels"] + tpl["extra_channels"]]
    use = {}   # template channel -> this image's name for it
    for n in want:
        if n in img.channel_names:
            use[n] = n
        else:
            alias = [a for a, t in (rename or {}).items() if t == n and a in img.channel_names]
            if alias:
                use[n] = alias[0]
    miss = [n for n in want if n not in use]
    if miss:
        raise ValueError(f"{ipath.name}: no channel {', '.join(map(repr, miss))} (it has {', '.join(img.channel_names)})"
                         + ("" if rename else "; --rename OTHER=NAME uses another name"))
    if not img.pixel_size_um:
        raise ValueError(f"{ipath.name}: the image has no pixel size")

    s = copy.deepcopy(tpl)
    s["image"] = {"path": store_path(ipath), "channels": list(img.channel_names),
                  "shape": [int(img.n_channels), int(img.height), int(img.width)], "pixel_size_um": img.pixel_size_um}
    if series:
        s["image"]["series"] = series
    if override:
        s["image"]["pixel_size_um_override"] = override

    for c in s["channels"] + s["extra_channels"]:
        if use[c["name"]] != c["name"]:
            c["label"] = c.get("label") or c["name"]
            c["name"] = use[c["name"]]
    reg = _region(item.get("region"), base, root, img, crop_um)
    s["region"] = {**{k: tpl["region"][k] for k in REGION_STYLE if k in tpl["region"]}, **reg}
    if reg["type"] == "bbox":
        _check_box(reg["bbox_px"], img, "region", notes)
    region_bbox(normalize(s), img)   # a polygon outside the image raises here

    if item.get("inset"):
        b, src = _inset_box(item["inset"], img, base, root)
        _check_box(b, img, "inset", notes)
        s["inset"] = {**(tpl["inset"] or DEFAULTS["inset_defaults"]), "bbox_px": b, "source": src}
    else:
        s["inset"] = None

    if "arrows" in item:
        if not isinstance(item["arrows"], list):
            raise ValueError("arrows must be a list of {x, y, group, angle}")
        s["arrows"] = {**copy.deepcopy(tpl["arrows"] or DEFAULTS["arrows_defaults"]), "items": item["arrows"]}
    elif not same:
        s["arrows"] = None   # arrows are positions in the template's image

    given = any(item.get(k) for k in ("mask", "cells"))
    if tpl["cells"] is None:
        if given and not item.get("_auto"):
            notes.append("cell files left out: the template draws no cells")
    elif given:
        c = s["cells"]
        c["mask"] = None
        if item.get("mask"):
            off = item.get("mask_offset")
            c["mask"] = {"path": store_path(resolve_path(str(item["mask"]), base, root)), "offset_px": _offset(off)}
        cells = item.get("cells") or []
        cells = [x.strip() for x in cells.split(";") if x.strip()] if isinstance(cells, str) else list(cells)
        c["tables"] = [store_path(resolve_path(str(t), base, root)) for t in cells]
        if item.get("_auto"):   # vollmilch samples: keep the tables the template added (compose --cells)
            c["tables"] = _with_template_tables(c["tables"], tpl["cells"].get("tables") or [], notes)
        c["sample"] = item.get("sample") or None
    elif same:
        if item.get("sample"):
            s["cells"]["sample"] = item["sample"]
    else:
        s["cells"] = None
        notes.append("no cells: the template draws cells, but this item has no mask or cell table")

    stem = image_stem(ipath, series)
    rn = reg.get("name")
    if rn:
        default = f"{stem}_{rn}"
    elif reg["type"] == "bbox":
        default = f"{stem}_x{reg['bbox_px'][0]}_y{reg['bbox_px'][1]}"
    else:
        default = stem
    return normalize(s), notes, default, key


def _template(template, root):
    """(normalized template with its file paths resolved, its path or None)."""
    if isinstance(template, dict):
        tpl, tpath = normalize(template), None
    else:
        tpath = Path(template)
        tpl = load_spec(tpath)
    c = tpl["cells"]
    if c:  # the template's own cell files, for items on the template's image
        try:
            if c.get("mask"):
                c["mask"]["path"] = store_path(resolve_path(c["mask"]["path"], tpath, root))
            c["tables"] = [store_path(resolve_path(t, tpath, root)) for t in c.get("tables") or []]
        except FileNotFoundError as e:
            log.debug("template cell files not found: %s", e)
    return tpl, tpath


def _template_key(tpl, tpath, root):
    try:
        return str(resolve_path(tpl["image"]["path"], tpath, root).resolve()), int(tpl["image"].get("series", 0))
    except FileNotFoundError:
        return None


def _inputs(template, items, root):
    """Template and items from the arguments of expand_batch / render_batch."""
    base = None
    tpl_ref = template
    if items is None and not isinstance(template, dict):
        data = json.loads(Path(template).read_text(encoding="utf-8"))
        if not (isinstance(data, dict) and "items" in data and "template" in data):
            raise ValueError(f"{template}: give the items (a CSV, JSON, --regions or --vollmilch) or a batch JSON "
                             f"with template and items")
        items = template
    if isinstance(items, (str, Path)):
        base = Path(items)
        items, where, named = read_items(items)
        if named and (tpl_ref is None or Path(tpl_ref) == base):
            tpl_ref = resolve_path(named, base, root)
    else:
        items = [dict(i) for i in items]
        where = [f"item {k + 1}" for k in range(len(items))]
    return tpl_ref, items, where, base


# ---------------------------------------------------------------------------------------- the batch
def _shared_palette(out: list, root) -> list[str]:
    """Colouring by a category (cell types, clusters): one palette for the whole batch, so a level has
    the same colour in every figure. The template's colours stay; levels it lacks (e.g. cell types of
    other samples) get NA grey or palette colours it does not use yet."""
    from .cells import categories, fill_palette, load_tables, sort_levels

    cs = [b.spec["cells"] for b in out if b.spec.get("cells")]
    if not cs or any(c["color_by"] != "cluster" or not c.get("column") for c in cs):
        return []
    col, levels, seen, problems = cs[0]["column"], set(), set(), []
    for b in out:
        c = b.spec.get("cells")
        if not c or not c.get("tables"):
            continue
        key = (tuple(c["tables"]), c.get("sample"))
        if key in seen:
            continue
        seen.add(key)
        try:
            df = load_tables([resolve_path(t, None, root) for t in c["tables"]], c.get("id_column"), c.get("sample"))
        except (ValueError, KeyError, FileNotFoundError, OSError) as e:
            problems.append(f"{b.where}: cell tables: {e.args[0] if isinstance(e, KeyError) and e.args else e}")
            continue
        if col in df.columns:
            levels.update(categories(df[col]))
    if problems or not levels:
        return problems
    pal = fill_palette(cs[0].get("palette"), sort_levels(levels))
    for c in cs:
        c["palette"] = dict(pal)
    return []


def expand_batch(template, items=None, root=None, same_scale=True, width_mm=None, dpi=None, contrast="fixed",
                 contrast_channels=None, check_contrast=True, rename=None, crop_um=None) -> list[BatchItem]:
    """One complete spec per item, checked; nothing is rendered.

    template: a figure spec (dict or path) or a batch JSON {"template", "items"} (then items=None);
    items: a CSV / TSV / JSON path or a list of dicts with the keys of ITEM_KEYS.
    same_scale: all figures at the same µm per mm (smaller regions get narrower figures);
    False: every figure as wide as the template says.
    contrast: how the display ranges are set (CONTRAST): fixed (the template's, default), auto (for
    each image from its region, as the composer's auto button), shared (one range from the pooled
    pixels of all items) or matched (each image at the percentiles the template's range has in the
    template's region); contrast_channels: the channels that mode applies to (default all; the rest
    stay fixed). Items can set single values with "<channel>.min" / "<channel>.max".
    check_contrast: note channels that are largely saturated or almost black in an item.
    rename: {name in an image: name in the template}, for images that call a channel differently.
    crop_um: (w, h) in µm, for regions given as a point "x,y": a box of that size centred there.
    Raises BatchError listing every problem found."""
    if contrast not in CONTRAST:
        raise ValueError(f"contrast must be one of {', '.join(CONTRAST)}")
    tpl_ref, items, where, base = _inputs(template, items, root)
    tpl, tpath = _template(tpl_ref, root)
    if width_mm:
        tpl["output"]["width_mm"] = float(width_mm)
    if dpi:
        tpl["output"]["dpi"] = int(dpi)
    keep = [(i, w) for i, w in zip(items, where) if any(v not in (None, "") for v in i.values())]
    if not keep:
        raise BatchError(["the batch has no items"])
    items, where = _expand_regions([i for i, _ in keep], [w for _, w in keep], base, root)
    tkey = _template_key(tpl, tpath, root)
    images, out, problems, defaults = {}, [], [], []
    try:
        for it, w in zip(items, where):
            try:
                spec, notes, default, key = _item_spec(tpl, tkey, it, base, root, images, rename, crop_um)
                given = _limits_given(it, tpl)
            except (ValueError, KeyError, FileNotFoundError, OSError) as e:
                problems.append(f"{w}: {e.args[0] if isinstance(e, KeyError) and e.args else e}")
                continue
            out.append(BatchItem(it.get("name") or "", spec, w, notes, key=key, limits_given=given))
            defaults.append(default)
        if not problems:
            problems += _contrast(out, tpl, tpath, tkey, images, root, contrast, contrast_channels, check_contrast)
        if not problems:
            problems += _shared_palette(out, root)
    finally:
        for img in images.values():
            img.close()
    if problems:
        raise BatchError(problems)

    # names: given, or <image>_<region>; without the image part when every item shows the same image
    stems = {Path(b.spec["image"]["path"]).name + str(b.spec["image"].get("series", 0)) for b in out}
    seen = {}
    for b, d in zip(out, defaults):
        if not b.name and len(stems) == 1 and b.spec["region"].get("name"):
            d = b.spec["region"]["name"]
        n = _safe(b.name or d) or "figure"
        seen[n] = seen.get(n, 0) + 1
        b.name = n if seen[n] == 1 else f"{n}_{seen[n]}"
    batch = _safe(tpl["output"]["basename"]) or "batch"
    for b in out:
        b.batch = batch
        b.spec["output"]["basename"] = f"{batch}_{b.name}"
    if tpl["inset"] and any(b.spec["inset"] is None for b in out):
        log.info("the template's inset is left out for items without an inset of their own")
    if same_scale and len(out) > 1:
        _same_scale(out, root)
    return out


# ---------------------------------------------------------------------------------------- display ranges
CONTRAST = ("fixed", "auto", "shared", "matched")
CONTRAST_TEXT = {
    "auto": "set for each image from its own region (1st to 99.5th percentile; for mostly-zero, background-"
            "subtracted channels 0 to the 95th percentile of the positive pixels)",
    "shared": "one range for all figures of the batch, from the pooled pixels of all its regions (1st to 99.5th "
              "percentile; for mostly-zero channels 0 to the 95th percentile of the positive pixels)",
    "matched": "set for each image at the percentiles that the chosen range has in the reference region",
}
SAMPLE_PX = 1000        # long side of the region read for the statistics
SAMPLE_N = 250_000      # values kept per channel and item


def _limits_given(item: dict, tpl: dict) -> dict:
    """{channel: {"min": v, "max": v}} from an item's "<channel>.min" / "<channel>.max"."""
    names = {c["name"] for c in tpl["channels"] + tpl["extra_channels"]}
    out = {}
    for k, v in item.items():
        lk = _limit_key(k)
        if not lk or v in (None, ""):
            continue
        name, which = lk.rsplit(".", 1)
        if name not in names:
            raise ValueError(f"{k}: the spec shows no channel {name!r}")
        try:
            out.setdefault(name, {})[which] = float(v)
        except (TypeError, ValueError):
            raise ValueError(f"{k} {v!r} is not a number") from None
    return out


def region_values(spec: dict, img, names, px=SAMPLE_PX, n=SAMPLE_N) -> dict:
    """{channel: 1-d float32 values} of the region (inside its polygon when blanked), read at most
    px on the long side from a pyramid level, thinned to about n values."""
    import numpy as np

    from .compose import preview_shape
    from .geometry import polygon_mask
    from .render import region_bbox

    bbox, geom = region_bbox(spec, img)
    shape = preview_shape(bbox[2] - bbox[0], bbox[3] - bbox[1], px)
    m = polygon_mask(geom, bbox, shape) if geom is not None and spec["region"]["blank_outside"] else None
    out = {}
    for name in names:
        a = img.read(name, bbox, shape).astype(np.float32)
        v = a[m] if m is not None else a.ravel()
        out[name] = v[:: v.size // n + 1] if v.size > n else v
    return out


def _contrast(items, tpl, tpath, tkey, images, root, mode, only, check) -> list[str]:
    """Set every item's display ranges (see expand_batch); returns problems."""
    import numpy as np

    from .image import auto_range, channel_stats, open_image
    from .layout import fmt

    tch = tpl["channels"] + tpl["extra_channels"]
    if only:
        miss = [c for c in only if c not in [t["name"] for t in tch]]
        if miss:
            return [f"--contrast-channels: the spec shows no channel {', '.join(map(repr, miss))}"]
    comp = [k for k, t in enumerate(tch) if mode != "fixed" and (not only or t["name"] in only)]
    if not comp and not check and not any(b.limits_given for b in items):
        return []
    vals = []    # per item: per channel position, its values
    for b in items:
        ch = b.spec["channels"] + b.spec["extra_channels"]
        v = region_values(b.spec, images[b.key], [c["name"] for c in ch])
        vals.append([v[c["name"]] for c in ch])
    ref = {}
    if mode == "shared":
        for k in comp:
            ref[k] = auto_range(channel_stats(np.concatenate([v[k] for v in vals])))
    elif mode == "matched" and comp:
        if tkey is None:
            return ["--contrast matched: the spec's own image is needed (its region is the reference), "
                    "and it was not found"]
        if tkey not in images:
            images[tkey] = open_image(tkey[0], tpl["image"].get("pixel_size_um_override"), tkey[1])
        tv = region_values(tpl, images[tkey], [tch[k]["name"] for k in comp])
        for k in comp:
            v = tv[tch[k]["name"]]
            ref[k] = (100.0 * float(np.mean(v < float(tch[k]["min"]))), 100.0 * float(np.mean(v <= float(tch[k]["max"]))))
    problems = []
    for b, iv in zip(items, vals):
        ch = b.spec["channels"] + b.spec["extra_channels"]
        b.limits = []
        for k, c in enumerate(ch):
            how = "fixed"
            if k in comp:
                if mode == "auto":
                    lo, hi = auto_range(channel_stats(iv[k]))
                elif mode == "shared":
                    lo, hi = ref[k]
                else:
                    pl, ph = ref[k]
                    lo, hi = (float(np.percentile(iv[k], pl)), float(np.percentile(iv[k], ph))) if iv[k].size else (0.0, 1.0)
                if hi <= lo:
                    hi = lo + max(1.0, abs(lo) * 0.01)
                c["min"], c["max"] = round(float(lo), 3), round(float(hi), 3)
                how = mode
            g = b.limits_given.get(tch[k]["name"], {})
            if g:
                c.update({w: v for w, v in g.items()})
                how = "given"
            if float(c["max"]) <= float(c["min"]):
                problems.append(f"{b.where}: {c['name']}: max must be larger than min")
            b.limits.append((c["label"], float(c["min"]), float(c["max"]), how))
            if check and iv[k].size:
                lo, hi = float(c["min"]), float(c["max"])
                sat = float(np.mean(iv[k] >= hi))
                if sat > 0.05:
                    b.notes.append(f"{c['label']}: {sat:.0%} of the region at or above the white point ({fmt(hi)})")
                p999 = float(np.percentile(iv[k], 99.9))
                if p999 <= lo + 0.02 * (hi - lo):
                    b.notes.append(f"{c['label']}: almost black (99.9th percentile {fmt(p999)}, "
                                   f"display range {fmt(lo)}-{fmt(hi)})")
        if comp:
            names = ", ".join(tch[k]["label"] for k in comp)
            extra = ""
            if mode == "matched":
                extra = " (" + "; ".join(f"{tch[k]['label']}: {fmt(ref[k][0])}th-{fmt(ref[k][1])}th" for k in comp) + ")"
            b.contrast_note = f"Display ranges of {names}: {CONTRAST_TEXT[mode]}{extra}, for the batch {tpl['output']['basename']}."
    return problems


def _limits_text(b) -> str:
    from .layout import fmt

    return "; ".join(f"{lab} {fmt(lo)}-{fmt(hi)}" + (f" ({how})" if how != "fixed" else "") for lab, lo, hi, how in b.limits)


def _ref_panel(p, lay) -> tuple[float, float]:
    """(printed width in mm, shown width in µm) of the panel that sets the scale: the main image,
    or the first single-channel panel when there is no main image."""
    um = p.img.pixel_size_um
    if lay["main"] is not None:
        return float(lay["main"][2]), p.view.vw * um
    v = p.inset_view if p.singles_inset else p.view
    return float(lay["singles"][0][2]), v.vw * um


def _same_scale(items: list[BatchItem], root=None) -> float:
    """Set every item's output.width_mm so all figures have the same µm per mm: the region that
    needs the most µm per mm at the template's width keeps that width, the others get narrower.
    An automatic scale bar length becomes one length for all. Returns µm per mm."""
    from .layout import layout, nice_length
    from .render import prepare

    meas = []
    for b in items:
        p = prepare(b.spec, None, root)
        try:
            W0 = float(p.spec["output"]["width_mm"])
            w0, um = _ref_panel(p, p.lay)
            w1, W1 = None, None
            for f in (0.5, 0.8, 0.95):   # the panel width is linear in the figure width
                s2 = copy.deepcopy(p.spec)
                s2["output"]["width_mm"] = W0 * f
                try:
                    w1, _ = _ref_panel(p, layout(s2, p.info))
                    W1 = W0 * f
                    break
                except ValueError:
                    continue
        finally:
            p.img.close()
        meas.append((W0, w0, W1, w1, um))
    scale = max(um / w0 for _, w0, _, _, um in meas)
    for b, (W0, w0, W1, w1, um) in zip(items, meas):
        target = um / scale
        if W1 is not None and w0 > w1 and target < w0 * 0.9999:
            W = W0 - (w0 - target) * (W0 - W1) / (w0 - w1)
            b.spec["output"]["width_mm"] = round(W, 2)
    sb = items[0].spec["scalebar"]
    if sb["show"] and not float(sb["length_um"] or 0):
        L = nice_length(min(m[4] for m in meas))
        for b in items:
            b.spec["scalebar"]["length_um"] = L
    log.info("same scale for all figures: %.4g µm per mm", scale)
    return scale


def _region_text(spec) -> str:
    r = spec["region"]
    return r.get("name") or (",".join(str(v) for v in r["bbox_px"]) if r["type"] == "bbox" else r["type"])


def render_batch(template, items=None, out_dir=None, root=None, formats=None, dpi=None, width_mm=None,
                 same_scale=True, only=None, stop_on_error=False, dry_run=False, assemble=False,
                 page_width_mm=None, contrast="fixed", contrast_channels=None, rename=None, crop_um=None,
                 jobs=1, skip_existing=False) -> list[BatchResult]:
    """Render one figure per item with the template's settings.

    Output: out_dir (default figures/<basename>/ next to the template) gets <basename>_<item>.<format>
    for every item, suppl/ with each figure's legend text and spec, and <basename>_batch.csv listing
    every item with its status. Every item is checked before anything is rendered; then a failing
    item is logged and the others are still rendered, unless stop_on_error. `only`: names of the
    items to render (the scale is still that of the whole batch).
    assemble: also write <basename>_layout.json next to the template, all figures of the batch in rows
    at their printed size (see assemble_batch), and its assembler page.
    jobs: figures rendered at the same time, in worker processes. skip_existing: leave out figures
    whose files (every format asked for) are there already."""
    from .render import render

    tpl_ref, _, _, _ = _inputs(template, items, root)
    bitems = expand_batch(template, items, root=root, same_scale=same_scale, width_mm=width_mm, dpi=dpi,
                          contrast=contrast, contrast_channels=contrast_channels, rename=rename, crop_um=crop_um)
    every = list(bitems)
    if only:
        names = {b.name for b in bitems}
        miss = [n for n in only if n not in names]
        if miss:
            raise BatchError([f"--only: no item named {', '.join(map(repr, miss))} (items: {', '.join(sorted(names))})"])
        bitems = [b for b in bitems if b.name in only]
    batch = bitems[0].batch
    tpath = None if isinstance(tpl_ref, dict) else tpl_ref
    out_dir = Path(out_dir) if out_dir else figure_base(batch, tpath)
    results = []
    todo = []
    fm = lambda b: formats or b.spec["output"]["formats"]  # noqa: E731
    for b in bitems:
        r = BatchResult(b.name, "checked", Path(b.spec["image"]["path"]).name, _region_text(b.spec),
                        b.spec["output"]["width_mm"], notes=list(b.notes), limits=_limits_text(b))
        results.append(r)
        for n in b.notes:
            log.info("%s: %s", b.name, n)
        if dry_run:
            continue
        base = out_dir / b.spec["output"]["basename"]
        have = [base.with_name(f"{base.name}.{f}") for f in fm(b)]
        if skip_existing and all(f.exists() for f in have):
            r.status, r.files = "skipped", [str(f) for f in have]
            continue
        todo.append((b, r, base))
    if todo:
        out_dir.mkdir(parents=True, exist_ok=True)

    def done(b, r, files=None, err=None):
        if err is None:
            r.files, r.status = [str(f) for f in files], "rendered"
            leg = next((Path(f) for f in r.files if f.endswith("_legend.txt")), None)
            if leg and b.contrast_note:
                leg.write_text(leg.read_text(encoding="utf-8") + b.contrast_note + "\n", encoding="utf-8")
        else:
            r.status, r.error = "failed", (err.args[0] if isinstance(err, KeyError) and err.args else str(err)) \
                or type(err).__name__
            log.error("%s (%s) failed: %s", b.name, b.where, r.error)

    if jobs and jobs > 1 and len(todo) > 1:
        import multiprocessing
        from concurrent.futures import ProcessPoolExecutor, as_completed

        # spawn, not fork: forking a process with threads (zarr, BLAS) can deadlock
        with ProcessPoolExecutor(max_workers=min(jobs, len(todo)), mp_context=multiprocessing.get_context("spawn")) as ex:
            futs = {ex.submit(_render_one, b.spec, str(base), root, formats): (b, r) for b, r, base in todo}
            for k, f in enumerate(as_completed(futs), 1):
                b, r = futs[f]
                try:
                    done(b, r, f.result())
                    log.info("[%d/%d] %s", k, len(todo), b.name)
                except Exception as e:  # one bad item does not stop the others
                    if stop_on_error:
                        for g in futs:
                            g.cancel()
                        raise
                    done(b, r, err=e)
    else:
        for k, (b, r, base) in enumerate(todo, 1):
            log.info("[%d/%d] %s", k, len(todo), b.name)
            try:
                done(b, r, render(b.spec, out_base=base, root=root, formats=formats))
            except Exception as e:  # one bad item does not stop the others
                if stop_on_error:
                    raise
                done(b, r, err=e)
    if not dry_run:
        write_summary(results, out_dir / f"{batch}_batch.csv")
        nf = sum(r.status == "failed" for r in results)
        log.info("%d rendered, %d failed: %s", len(results) - nf, nf, out_dir)
        if assemble:
            d = Path(tpath).resolve().parent if tpath else Path.cwd()
            assemble_batch(every, out_dir, d / f"{batch}_layout.json", page_width_mm, formats=formats)
    return results


def _render_one(spec, out_base, root, formats):
    """One figure, in a worker process of render_batch(jobs=...)."""
    from .render import render

    return render(spec, out_base=Path(out_base), root=root, formats=formats)


PANEL_FORMATS = ("pdf", "png", "tiff")   # what the assembler takes, best first (PDF stays vector)


def assemble_batch(items: list[BatchItem], out_dir, layout_path, page_width_mm=None, formats=None,
                   preview_px=1000) -> Path | None:
    """Write an assembly layout (and its assembler page) with every rendered figure of the batch, in
    batch order and rows, each at its printed size, so the batch's common scale is kept. A layout
    already at layout_path with the same figures is kept as it is (it may have been arranged by
    hand); otherwise it is replaced. Each figure's file: the first of PDF, PNG, TIFF among the formats
    rendered (formats, else the spec's)."""
    from .assemble import build_assembler, load_layout, scale_grid
    from .spec import save_spec

    out_dir, layout_path = Path(out_dir), Path(layout_path)
    paths, missing = [], []
    for b in items:
        base = out_dir / b.spec["output"]["basename"]
        fm = formats or b.spec["output"]["formats"]
        f = next((base.with_name(f"{base.name}.{x}") for x in PANEL_FORMATS
                  if x in fm and base.with_name(f"{base.name}.{x}").exists()), None)
        (paths if f else missing).append(f or b.name)
    if missing:
        log.warning("not in the assembly (no PDF, PNG or TIFF rendered): %s", ", ".join(missing))
    if not paths:
        log.warning("nothing to assemble")
        return None
    batch = items[0].batch
    new = scale_grid(paths, basename=batch, width_mm=page_width_mm)
    keep = False
    if layout_path.exists():
        try:
            old = load_layout(layout_path)
            keep = [resolve_path(p["path"], layout_path).resolve() for p in old["panels"]] == \
                   [resolve_path(p["path"], layout_path).resolve() for p in new["panels"]]
        except (ValueError, OSError, KeyError):
            keep = False
        if keep:
            log.info("%s has the same figures: kept as arranged", layout_path)
            new = old
        else:
            log.info("%s replaced: the batch's figures changed", layout_path)
    if not keep:
        save_spec(new, layout_path)
    html = build_assembler(spec=new, spec_path=layout_path, out_path=layout_path.with_suffix(".html"),
                           preview_px=preview_px)
    log.info("assembly of %d figures: %s (arrange it in %s, then quattropak render %s)", len(paths), layout_path,
             html.name, layout_path.name)
    return layout_path


def write_summary(results: list[BatchResult], path) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["name", "status", "image", "region", "width_mm", "display_ranges", "files", "notes", "error"])
        for r in results:
            w.writerow([r.name, r.status, r.image, r.region, r.width_mm, r.limits, ";".join(r.files),
                        "; ".join(r.notes), r.error or ""])
    return path


BOUND = ("image", "region", "inset", "arrows")   # the parts of a spec that belong to one image


def build_batch_preview(template, items=None, out_path=None, root=None, preview_px=600, same_scale=True,
                        width_mm=None, dpi=None, contrast="fixed", contrast_channels=None, rename=None,
                        crop_um=None) -> Path:
    """One composer page for a whole batch: the template's settings, with every item's image and
    region to step through, to check display ranges, names and layout on each before rendering.
    Only the channels the template shows are embedded. Changes made there apply to all items;
    "Save figure.json" saves the template again (its own image, region, inset and arrows)."""
    import hashlib
    import time

    from .compose import build_composer, write_composer

    t0 = time.time()
    tpl_ref, _, _, _ = _inputs(template, items, root)
    tpl, tpath = _template(tpl_ref, root)
    bitems = expand_batch(template, items, root=root, same_scale=same_scale, width_mm=width_mm, dpi=dpi,
                          contrast=contrast, contrast_channels=contrast_channels, rename=rename, crop_um=crop_um)
    scripts, entries, first = [], [], None
    for i, b in enumerate(bitems):
        own = [c["name"] for c in b.spec["channels"] + b.spec["extra_channels"]]
        m, sc = build_composer(spec=b.spec, preview_px=preview_px, root=root, key_prefix=f"b{i}:", embed=set(own),
                               parts=True)
        scripts += sc
        first = first or m
        e = {k: m[k] for k in ("image", "bbox", "preview", "rings", "stats", "auto", "chunks", "detail", "cells",
                               "prefix")}
        e.update({"name": b.name, "where": b.where, "notes": b.notes,
                  "width_ratio": float(b.spec["output"]["width_mm"]) / float(tpl["output"]["width_mm"]),
                  "limits": [[k, lo, hi] for k, (_, lo, hi, how) in enumerate(b.limits) if how != "fixed"],
                  "names": own,
                  "spec": {k: b.spec[k] for k in (*BOUND, "cells", "output")}})
        entries.append(e)
        log.info("[%d/%d] %s embedded", i + 1, len(bitems), b.name)
    batch = bitems[0].batch
    manifest = dict(first)
    manifest["spec"] = {**first["spec"], "output": copy.deepcopy(tpl["output"])}
    manifest["id"] = hashlib.sha1(("batch|" + "|".join(f"{e['image']['name']}{e['bbox']}" for e in entries))
                                  .encode()).hexdigest()[:12]
    names = [c["name"] for c in tpl["channels"] + tpl["extra_channels"]]
    manifest["batch"] = {"name": batch, "items": entries, "channels": names,
                         "template": {k: tpl[k] for k in (*BOUND, "cells")}}
    d = Path(tpath).resolve().parent if tpath else Path.cwd()
    out_path = Path(out_path) if out_path else d / f"{batch}_preview.html"
    write_composer(manifest, scripts, f"quattropak · batch {batch} ({len(entries)} figures)", out_path)
    log.info("batch preview written: %s (%d figures, %.1f MB, %.0f s). Open it in a browser.", out_path, len(entries),
             out_path.stat().st_size / 1e6, time.time() - t0)
    return out_path
