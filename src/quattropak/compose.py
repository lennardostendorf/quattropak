"""Builds the composer: one self-contained HTML file (no server, no internet) with a downsampled
copy of every channel of the region, in which channels, colours, display ranges, inset, panels,
labels, scale bar and cell display are chosen. "Save figure.json" downloads the spec that
`quattropak render` turns into the figure."""
from __future__ import annotations

import base64
import gzip
import hashlib
import json
import logging
import time
from importlib import resources
from pathlib import Path

import numpy as np

from . import __version__
from .cells import (Mask, cmap_lut, column_kinds, load_tables, resize_labels, xy_columns)
from .geometry import geometry_bbox, pick_geojson, polygon_mask, polygon_rings
from .image import area_resize, auto_range, channel_stats, default_color, image_label, image_stem, open_image
from .spec import ARROW_COLORS, CMAPS, DEFAULTS, normalize, store_path

log = logging.getLogger("quattropak")


def _chunk(arr: np.ndarray) -> tuple[dict, str]:
    arr = np.ascontiguousarray(arr)
    raw = gzip.compress(arr.tobytes(), compresslevel=6, mtime=0)
    return {"dtype": arr.dtype.name, "length": int(arr.size)}, base64.b64encode(raw).decode("ascii")


def _preview_dtype(a: np.ndarray, src_dtype) -> np.ndarray:
    if np.issubdtype(src_dtype, np.integer) and a.max(initial=0) <= 65535 and a.min(initial=0) >= 0:
        return np.round(a).astype(np.uint16)
    return a.astype(np.float32)


def preview_shape(w: int, h: int, max_px: int):
    f = max(1.0, max(w, h) / max_px)
    return max(1, int(round(h / f))), max(1, int(round(w / f)))


PREVIEW_BUDGET_MPX = 100   # all embedded channels together, in million pixels
PREVIEW_PLANE_MPX = 6      # one channel at most, so the composer stays quick to redraw


def auto_preview_px(w: int, h: int, n_channels: int, budget_mpx: float = PREVIEW_BUDGET_MPX, min_px: int = 1000) -> int:
    """Long side of the preview: full resolution when every channel of the region fits into the
    budget (a small region), else as large as the budget allows, but at least min_px."""
    per_plane = min(budget_mpx * 1e6 / max(1, n_channels), PREVIEW_PLANE_MPX * 1e6)
    if w * h <= per_plane:
        return max(w, h)
    return max(min_px, int(max(w, h) * (per_plane / (w * h)) ** 0.5))


def initial_spec(img, image_path, region, channels=None, inset=None, cells=None, stats=None) -> dict:
    names = channels or []
    if not names:  # nuclear stain plus the next two channels
        nuc = [c for c in img.channel_names if c.lower() in ("dapi", "hoechst", "dna", "dna1", "nuclei")]
        rest = [c for c in img.channel_names if c not in nuc]
        names = nuc[:1] + rest[: 3 - len(nuc[:1])]
    chans = []
    for i, n in enumerate(names):
        n = img.channel_names[img.channel_index(n)]
        lo, hi = auto_range(stats[n])
        chans.append({"name": n, "label": n, "color": default_color(n, i), "min": lo, "max": hi, "gamma": 1.0})
    spec = {"spec_version": 1, "quattropak": __version__,
            "image": {"path": store_path(image_path), "channels": list(img.channel_names),
                      "shape": [img.n_channels, img.height, img.width], "pixel_size_um": img.pixel_size_um},
            "region": region, "channels": chans}
    if getattr(img, "series_index", 0):
        spec["image"]["series"] = int(img.series_index)  # image of a multi-image file
    if inset:
        spec["inset"] = inset
    if cells:
        spec["cells"] = cells
    return spec


def build_composer(image_path=None, out_path=None, region_geojson=None, region_name=None, inset_geojson=None,
                   inset_name=None, mask_path=None, mask_offset=None, tables=(), id_column=None, sample=None,
                   channels=None, spec=None, spec_path=None, preview_px=None, root=None, region=None,
                   series=0, key_prefix="", embed=None, parts=False, preview_budget=PREVIEW_BUDGET_MPX):
    """Write the composer for an image (and region, inset, cells) or a saved spec; returns its path.
    For `quattropak batch --preview`: parts=True returns (manifest, data scripts) instead of writing,
    key_prefix keeps the data of several items apart, embed (channel names) embeds only those.
    preview_px: long side of the preview; None picks it from preview_budget (million pixels of all
    embedded channels together): full resolution for small regions; "full" always full resolution."""
    t0 = time.time()
    from .spec import resolve_path

    if spec is not None:  # re-open a saved spec
        spec = normalize(spec)
        image_path = resolve_path(spec["image"]["path"], spec_path, root)
        series = spec["image"].get("series", 0)
    img = open_image(image_path, series=series)
    if not img.pixel_size_um:
        raise ValueError(f"{image_path}: no pixel size in the file")
    W, H = img.width, img.height

    # region
    if spec is not None:
        region = spec["region"]
    elif region is not None:  # e.g. from vollmilch's meta.json
        region = dict(region)
    elif region_geojson:
        name, geom = pick_geojson(region_geojson, region_name)
        region = {"type": "polygon", "name": name, "source": f"{Path(region_geojson).name}#{name}",
                  "geometry": geom, "bbox_px": geometry_bbox(geom, W, H)}
    else:
        region = {"type": "full"}
    region = {**DEFAULTS["region"], **region}
    if region["type"] == "polygon":
        bbox = geometry_bbox(region["geometry"], W, H)
        region["bbox_px"] = bbox
        geom = region["geometry"]
    elif region["type"] == "bbox":
        bbox = [int(v) for v in region["bbox_px"]]
        geom = None
    else:
        bbox, geom = [0, 0, W, H], None
    x0, y0, x1, y1 = bbox
    rw, rh = x1 - x0, y1 - y0
    keep = [ci for ci, n in enumerate(img.channel_names) if embed is None or n in embed]
    if preview_px is None:
        preview_px = auto_preview_px(rw, rh, len(keep), preview_budget)
    elif preview_px == "full":
        preview_px = max(rw, rh)
    preview_px = int(preview_px)
    ph, pw = preview_shape(rw, rh, preview_px)
    log.info("region %s (%s) %d x %d px -> preview %d x %d px%s, %d channels", region.get("name") or "whole image",
             region["type"], rw, rh, pw, ph, " (full resolution)" if (pw, ph) == (rw, rh) else "", len(keep))

    pmask = polygon_mask(geom, bbox, (ph, pw)) if geom is not None else None
    scripts = []
    chunks = {}

    def add(key, arr):
        meta, b64 = _chunk(arr)
        chunks[key] = meta
        scripts.append(f'<script type="application/octet-stream" id="d:{key_prefix}{key}">{b64}</script>')

    stats, autos = {}, {}
    big = rw * rh > 25_000_000  # very large regions: statistics from a 4x preview, not every pixel
    sshape = preview_shape(rw, rh, 4 * preview_px) if big else None
    for ci in keep:
        name = img.channel_names[ci]
        a = img.read(ci, bbox, sshape)
        st = channel_stats(a[polygon_mask(geom, bbox, a.shape)] if geom is not None else a)
        stats[name] = st
        autos[name] = auto_range(st)
        add(f"ch:{ci}", _preview_dtype(area_resize(a, (ph, pw)), img.dtype))
    if pmask is not None:
        add("pmask", pmask.astype(np.uint8))

    # inset given at compose time: embed it at (up to) full resolution
    inset = spec["inset"] if spec is not None else None
    if inset_geojson:
        iname, igeom = pick_geojson(inset_geojson, inset_name)
        inset = {"bbox_px": geometry_bbox(igeom, W, H), "source": f"{Path(inset_geojson).name}#{iname}"}
    detail = None
    if inset:
        ib = [max(0, int(inset["bbox_px"][0])), max(0, int(inset["bbox_px"][1])),
              min(W, int(inset["bbox_px"][2])), min(H, int(inset["bbox_px"][3]))]
        dh, dw = preview_shape(ib[2] - ib[0], ib[3] - ib[1], max(preview_px, 800))
        for ci in keep:
            add(f"in:{ci}", _preview_dtype(img.read(ci, ib, (dh, dw)), img.dtype))
        if geom is not None:
            add("in:pmask", polygon_mask(geom, ib, (dh, dw)).astype(np.uint8))
        detail = {"bbox": ib, "w": dw, "h": dh}

    # cells
    cells_meta = None
    cells_spec = spec["cells"] if spec is not None else None
    if spec is not None and cells_spec:
        mask_path = resolve_path(cells_spec["mask"]["path"], spec_path, root) if cells_spec.get("mask") else None
        mask_offset = cells_spec["mask"].get("offset_px") if cells_spec.get("mask") else None
        tables = [resolve_path(t, spec_path, root) for t in cells_spec.get("tables") or []]
        id_column, sample = cells_spec.get("id_column"), cells_spec.get("sample")
    if mask_path or tables:
        mask = Mask(mask_path, (H, W), mask_offset) if mask_path else None
        df = load_tables(list(tables), id_column, sample) if tables else None
        cells_meta = {"has_mask": mask is not None, "has_table": df is not None}
        if mask is not None:
            lab = mask.crop(bbox)
            mx = int(lab.max())
            plab = resize_labels(lab, (ph, pw))
            add("lab", plab.astype(np.uint16 if mx < 65536 else np.uint32))
            in_bbox = np.unique(lab)
            in_bbox = in_bbox[in_bbox > 0]
            inside = in_bbox
            if geom is not None:
                inside = np.unique(np.where(polygon_mask(geom, bbox, lab.shape), lab, 0))
                inside = inside[inside > 0]
            cells_meta["max_label"] = int(mask.lab.max())
            if detail:
                ib = detail["bbox"]
                add("in:lab", resize_labels(mask.crop(ib), (detail["h"], detail["w"])).astype(np.uint32))
        if df is not None:
            xc, yc = xy_columns(df, cells_spec.get("x_column") if cells_spec else None,
                                cells_spec.get("y_column") if cells_spec else None)
            if mask is not None:
                sel = df.index.isin(in_bbox)
                flag = np.isin(df.index[sel], inside)
            elif xc is not None:
                x, y = df[xc].to_numpy(float), df[yc].to_numpy(float)
                sel = (x >= x0) & (x < x1) & (y >= y0) & (y < y1)
                flag = np.ones(int(sel.sum()), bool)
                if geom is not None:
                    from shapely import contains_xy
                    from shapely.geometry import shape

                    flag = contains_xy(shape(geom), x[sel], y[sel])
            else:
                raise ValueError("the cell table has no x/y columns and there is no mask: nothing to draw")
            d = df[sel]
            add("cells:id", d.index.to_numpy(np.int64).astype(np.uint32))
            add("cells:inside", flag.astype(np.uint8))
            if xc is not None:
                add("cells:x", (d[xc].to_numpy(np.float32) - x0))
                add("cells:y", (d[yc].to_numpy(np.float32) - y0))
                cells_meta["xy"] = [xc, yc]
            cols = []
            kinds = column_kinds(d)
            skip = {xc, yc, "object_id", "label", "cell_id", "sample", "image"}
            for k, kind in kinds.items():
                if k in skip:
                    continue
                if kind == "cluster":
                    v = d[k].astype(str).where(d[k].notna(), None)
                    levels = sorted(set(x for x in v if x is not None),
                                    key=lambda s: (0, float(s), s) if _isnum(s) else (1, 0.0, s.lower()))
                    lut = {lv: i for i, lv in enumerate(levels)}
                    codes = np.array([lut[x] if x is not None else 65535 for x in v], np.uint16)
                    key = f"cells:c:{len(cols)}"
                    add(key, codes)
                    cols.append({"name": str(k), "kind": "cluster", "levels": levels, "key": key})
                else:
                    key = f"cells:n:{len(cols)}"
                    add(key, d[k].to_numpy(np.float32))
                    cols.append({"name": str(k), "kind": "marker", "key": key})
            cells_meta["columns"] = cols
            cells_meta["n"] = int(len(d))
            log.info("cells: %d in the region, %d columns", len(d), len(cols))
        if cells_spec is None:
            cells_spec = {"mask": {"path": store_path(mask_path), **({"offset_px": list(mask.offset)} if mask is not None else {})}
                          if mask_path else None,
                          "tables": [store_path(t) for t in tables], "id_column": id_column, "sample": sample}
            if mask is None:
                cells_spec["style"] = "dots"

    # cells start switched off: the composer's "show cells" switch turns them on with these files
    cells_init = cells_spec if cells_spec is not None and not (spec or {}).get("cells") else None
    if spec is None:
        spec = initial_spec(img, image_path, region, channels, inset, None, stats)

    rings = []
    if geom is not None:
        rings = [(r - (x0, y0)).round(2).tolist() for r in polygon_rings(geom)]
    cmaps = {n: np.round(cmap_lut(n) * 255).astype(int).ravel().tolist() for n in CMAPS}
    rid = hashlib.sha1(f"{image_label(image_path, series)}|{bbox}|{img.channel_names}".encode()).hexdigest()[:12]
    manifest = {
        "version": __version__, "created": time.strftime("%Y-%m-%d %H:%M"), "id": rid,
        "image": {"name": image_label(image_path, series), **img.describe()},
        "bbox": bbox, "preview": {"w": pw, "h": ph}, "rings": rings,
        "stats": stats, "auto": autos, "chunks": chunks, "detail": detail, "cells": cells_meta, "cells_init": cells_init,
        "cmaps": cmaps, "defaults": DEFAULTS, "arrow_colors": list(ARROW_COLORS), "spec": spec, "prefix": key_prefix,
    }
    img.close()
    if parts:
        return manifest, scripts
    title = f"quattropak · {image_label(image_path, series)}" + (f" · {region.get('name')}" if region.get("name") else "")
    out_path = Path(out_path) if out_path else Path(f"{image_stem(image_path, series)}_composer.html")
    write_composer(manifest, scripts, title, out_path)
    log.info("composer written: %s (%.1f MB, %.0f s). Open it in a browser.", out_path, out_path.stat().st_size / 1e6,
             time.time() - t0)
    return out_path


def write_composer(manifest: dict, scripts: list, title: str, out_path) -> Path:
    """The composer page: its template with the manifest and the data scripts filled in."""
    tpl = resources.files("quattropak").joinpath("composer/composer.html").read_text(encoding="utf-8")
    html = (tpl.replace("__TITLE__", title.replace("<", "&lt;"))
               .replace("/*__MANIFEST__*/null", json.dumps(manifest, allow_nan=False).replace("</", "<\\/"))
               .replace("<!--__DATA__-->", "\n".join(scripts)))
    logo = resources.files("quattropak").joinpath("assets/logo.svg").read_text(encoding="utf-8")
    html = (html.replace("__LOGO_SVG__", logo)
                .replace("__FAVICON__", "data:image/svg+xml;base64," + base64.b64encode(logo.encode()).decode()))
    out_path = Path(out_path)
    out_path.write_text(html, encoding="utf-8")
    return out_path


def _isnum(s: str) -> bool:
    try:
        float(s)
        return True
    except ValueError:
        return False
