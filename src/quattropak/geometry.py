"""Regions from QuPath GeoJSON, polygon masks, and the view transform (rotation by quarter
turns, then an optional left-right flip) applied to every panel of a figure.

Coordinates are full-resolution image pixels with QuPath's convention: pixel (i, j) covers
[j, j+1) x [i, i+1), so a pixel's centre is at (j + 0.5, i + 0.5).
"""
from __future__ import annotations

import json
from pathlib import Path

import cv2
import numpy as np


def _feature_name(props: dict, i: int) -> str:
    props = props or {}
    if props.get("name"):
        return str(props["name"])
    cls = props.get("classification")
    if isinstance(cls, dict) and cls.get("name"):
        return str(cls["name"])
    if isinstance(cls, str) and cls:
        return cls
    return f"region_{i + 1}"


def read_geojson(path) -> list[tuple[str, dict]]:
    """[(name, GeoJSON geometry)] for every polygon annotation in the file."""
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    feats = data["features"] if isinstance(data, dict) and "features" in data else data if isinstance(data, list) else [data]
    out = []
    for i, f in enumerate(feats):
        g = f.get("geometry") if isinstance(f, dict) and f.get("type") == "Feature" else f
        if not g or g.get("type") not in ("Polygon", "MultiPolygon"):
            continue
        out.append((_feature_name(f.get("properties"), i), g))
    if not out:
        raise ValueError(f"{path}: no polygon annotations found")
    return out


def pick_geojson(path, name: str | None) -> tuple[str, dict]:
    items = read_geojson(path)
    if name is None:
        return items[0]
    for n, g in items:
        if n == name:
            return n, g
    raise KeyError(f"{path}: no annotation named {name!r}. Names: {', '.join(n for n, _ in items)}")


def geometry_bbox(geom: dict, width: int, height: int) -> list[int]:
    from shapely.geometry import shape

    minx, miny, maxx, maxy = shape(geom).bounds
    x0, y0 = max(0, int(np.floor(minx))), max(0, int(np.floor(miny)))
    x1, y1 = min(width, int(np.ceil(maxx))), min(height, int(np.ceil(maxy)))
    if x1 <= x0 or y1 <= y0:
        raise ValueError("the annotation lies outside the image")
    return [x0, y0, x1, y1]


def polygon_mask(geom: dict, bbox, out_shape) -> np.ndarray:
    """Boolean mask of geom over bbox (x0, y0, x1, y1), sampled on an out_shape grid."""
    from shapely.geometry import shape

    x0, y0, x1, y1 = bbox
    h, w = out_shape
    sx, sy = w / (x1 - x0), h / (y1 - y0)
    g = shape(geom)
    polys = list(g.geoms) if g.geom_type == "MultiPolygon" else [g]
    m = np.zeros((h, w), np.uint8)
    for p in polys:
        rings = [p.exterior, *p.interiors]
        pts = []
        for r in rings:
            xy = np.asarray(r.coords)[:, :2]
            px = ((xy - (x0, y0)) * (sx, sy) - 0.5) * 16
            pts.append(np.round(px).astype(np.int32))
        cv2.fillPoly(m, pts[:1], 1, lineType=cv2.LINE_8, shift=4)
        if len(pts) > 1:
            cv2.fillPoly(m, pts[1:], 0, lineType=cv2.LINE_8, shift=4)
    return m.astype(bool)


def polygon_rings(geom: dict) -> list[np.ndarray]:
    from shapely.geometry import shape

    g = shape(geom)
    polys = list(g.geoms) if g.geom_type == "MultiPolygon" else [g]
    out = []
    for p in polys:
        out.append(np.asarray(p.exterior.coords)[:, :2])
        out.extend(np.asarray(r.coords)[:, :2] for r in p.interiors)
    return out


# ------------------------------------------------------------------ view transform
class View:
    """Maps region coordinates (x, y in [0, w] x [0, h], relative to the region's top-left
    corner, in any pixel unit) to view coordinates: rotate clockwise by `rotate` degrees
    (0, 90, 180, 270), then mirror left-right if `flip`."""

    def __init__(self, w: float, h: float, rotate: int = 0, flip: bool = False):
        rotate = int(rotate) % 360
        if rotate not in (0, 90, 180, 270):
            raise ValueError("rotate must be 0, 90, 180 or 270")
        self.w, self.h, self.rotate, self.flip = float(w), float(h), rotate, bool(flip)
        self.vw, self.vh = (self.h, self.w) if rotate in (90, 270) else (self.w, self.h)

    def point(self, x, y):
        w, h = self.w, self.h
        if self.rotate == 0:
            u, v = x, y
        elif self.rotate == 90:
            u, v = h - y, x
        elif self.rotate == 180:
            u, v = w - x, h - y
        else:
            u, v = y, w - x
        if self.flip:
            u = self.vw - u
        return u, v

    def rect(self, x0, y0, x1, y1):
        a = self.point(x0, y0)
        b = self.point(x1, y1)
        return min(a[0], b[0]), min(a[1], b[1]), max(a[0], b[0]), max(a[1], b[1])

    def array(self, a: np.ndarray) -> np.ndarray:
        """Apply the transform to an image array (H, W[, C])."""
        k = {0: 0, 90: 1, 180: 2, 270: 3}[self.rotate]
        out = np.rot90(a, k=-k, axes=(0, 1)) if k else a
        if self.flip:
            out = out[:, ::-1]
        return np.ascontiguousarray(out)
