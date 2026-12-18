"""Cellular mode: a label mask (one integer per cell) and/or cell tables (clusters, per-cell
marker intensities, centroids), drawn as outlines, filled cells or dots.

Masks may cover the whole image or only a region: vollmilch writes
`vollmilch_out/samples/<sample>/cell_labels.tif` for the region's bounding box, with the box in
`meta.json` next to it, which is picked up automatically. Tables (Parquet, CSV, TSV) are joined
on the cell id: `object_id` or `label` (= the mask value), or `cell_id` of the form
`<sample>:<id>` as vollmilch writes it.
"""
from __future__ import annotations

import json
import logging
import re
from pathlib import Path

import cv2
import numpy as np
import pandas as pd
import tifffile

log = logging.getLogger("quattropak")

PALETTE = ["#1f77b4", "#ff7f0e", "#2ca02c", "#d62728", "#9467bd", "#8c564b", "#e377c2", "#bcbd22", "#17becf",
           "#aec7e8", "#ffbb78", "#98df8a", "#ff9896", "#c5b0d5", "#c49c94", "#f7b6d2", "#dbdb8d", "#9edae5",
           "#7f7f7f", "#393b79", "#637939", "#8c6d31", "#843c39", "#7b4173"]
ID_COLUMNS = ("object_id", "label", "Label", "cell_id", "CellID", "cell", "id")
XY_COLUMNS = (("x_px", "y_px"), ("x", "y"), ("X_centroid", "Y_centroid"), ("centroid_x", "centroid_y"),
              ("Centroid X px", "Centroid Y px"))
NA_LEVEL = "NA"          # cells without a value in a category column (e.g. not in a cell types file)
NA_COLOR = "#bdbdbd"     # drawn grey by default; switch it off like any category to hide those cells
CLUSTERISH = re.compile(r"leiden|louvain|cluster|population|phenotype|class|type|gate|label", re.I)


def read_table(path) -> pd.DataFrame:
    p = Path(path)
    if p.suffix.lower() in (".parquet", ".pq"):
        return pd.read_parquet(p)
    if p.suffix.lower() in (".tsv", ".txt"):
        return pd.read_csv(p, sep="\t")
    if p.suffix.lower() == ".gz" and ".tsv" in p.name.lower():
        return pd.read_csv(p, sep="\t")
    return pd.read_csv(p, sep=None, engine="python")


def table_columns(path) -> list[str]:
    """Column names of a cell table, without reading its rows."""
    p = Path(path)
    if p.suffix.lower() in (".parquet", ".pq"):
        import pyarrow.parquet as pq

        return list(pq.read_schema(p).names)
    sep = "\t" if p.suffix.lower() in (".tsv", ".txt") or (p.suffix.lower() == ".gz" and ".tsv" in p.name.lower()) else None
    return list(pd.read_csv(p, sep=sep, engine="python", nrows=0).columns)


def _int_ids(s: pd.Series) -> pd.Series:
    if pd.api.types.is_integer_dtype(s):
        return s.astype("int64")
    if pd.api.types.is_float_dtype(s):
        return s.round().astype("int64")
    t = s.astype(str).str.extract(r"(\d+)\s*$")[0]
    if t.isna().any():
        raise ValueError(f"cell ids like {s.iloc[int(t.isna().to_numpy().argmax())]!r} have no trailing number")
    return t.astype("int64")


def _id_like(s: pd.Series) -> bool:
    """Numbers, or text ending in a number (`<sample>:<id>`): not a text annotation such as a column
    "label" holding cell types."""
    if pd.api.types.is_numeric_dtype(s) and not pd.api.types.is_bool_dtype(s):
        return True
    v = s.dropna().astype(str).head(1000)
    return bool(len(v)) and bool(v.str.contains(r"\d\s*$").all())


def _id_column(df: pd.DataFrame, want: str | None) -> str:
    if want:
        if want not in df.columns:
            raise KeyError(f"id column {want!r} not in the cell table. Columns: {', '.join(map(str, df.columns[:30]))}")
        return want
    for c in ID_COLUMNS:
        if c in df.columns and _id_like(df[c]):
            return c
    raise KeyError(f"no cell id column ({', '.join(ID_COLUMNS)}) in the cell table; set cells.id_column")


def load_tables(paths, id_column=None, sample=None) -> pd.DataFrame:
    """Join the tables on the integer cell id (left join on the first table); returns a frame
    indexed by that id. A column name that is already taken gets the file name appended."""
    out = None
    for p in paths:
        df = read_table(p)
        if sample is not None and "sample" in df.columns:
            df = df[df["sample"].astype(str) == str(sample)]
            if df.empty:
                raise ValueError(f"{p}: no rows for sample {sample!r}")
        elif sample is not None and "cell_id" in df.columns:  # e.g. vollmilch embeddings: cell_id = <sample>:<id>
            df = df[df["cell_id"].astype(str).str.startswith(f"{sample}:")]
        elif "sample" in df.columns and df["sample"].nunique() > 1:
            raise ValueError(f"{p} has several samples ({', '.join(map(str, df['sample'].unique()[:5]))}, ...): "
                             f"choose one with --sample")
        idc = _id_column(df, id_column)
        df = df.copy()
        df.index = _int_ids(df[idc]).to_numpy()
        df.index.name = "_id"
        if df.index.duplicated().any():
            raise ValueError(f"{p}: duplicate cell ids in column {idc!r}")
        if out is None:
            out = df
        else:
            # columns already present get the file name appended: "leiden (immune)"
            df = df.drop(columns=[idc]).rename(columns={c: f"{c} ({Path(p).stem})" for c in df.columns if c in out.columns})
            out = out.join(df, how="left")
    if out is None:
        return pd.DataFrame()
    return out


def xy_columns(df: pd.DataFrame, x=None, y=None):
    if x and y:
        return x, y
    for a, b in XY_COLUMNS:
        if a in df.columns and b in df.columns:
            return a, b
    return None, None


def column_kinds(df: pd.DataFrame) -> dict:
    """'cluster' (categories) or 'marker' (numbers) for every usable column."""
    kinds = {}
    for c in df.columns:
        s = df[c]
        if pd.api.types.is_bool_dtype(s) or not pd.api.types.is_numeric_dtype(s):  # text, categorical, bool
            if s.nunique(dropna=True) <= 200:
                kinds[c] = "cluster"
        elif pd.api.types.is_integer_dtype(s) and (CLUSTERISH.search(str(c)) and s.nunique() <= 200):
            kinds[c] = "cluster"
        elif pd.api.types.is_numeric_dtype(s):
            kinds[c] = "marker"
    return kinds


def natural_key(v):
    s = str(v)
    try:
        return (0, float(s), s)
    except ValueError:
        return (1, 0.0, s.lower())


def cluster_values(s: pd.Series) -> pd.Series:
    """A category column as text; cells without a value are NA_LEVEL."""
    return s.astype(str).where(s.notna(), NA_LEVEL)


def sort_levels(levels) -> list[str]:
    """Natural order, NA last."""
    vals = set(levels)
    return sorted(vals - {NA_LEVEL}, key=natural_key) + ([NA_LEVEL] if NA_LEVEL in vals else [])


def categories(s: pd.Series) -> list[str]:
    """The levels of a category column, in natural order, NA last."""
    return sort_levels(cluster_values(s).unique().tolist())


def default_color(level: str, i: int) -> str:
    return NA_COLOR if level == NA_LEVEL else PALETTE[i % len(PALETTE)]


def default_palette(cats) -> dict:
    return {c: default_color(c, i) for i, c in enumerate(cats)}


def fill_palette(palette: dict | None, levels) -> dict:
    """The palette plus a colour for every level it lacks: NA grey, the others the first palette
    colours not used yet (so a level a template did not know never takes another level's colour).
    Levels set to "" (switched off) stay off."""
    out = dict(palette or {})
    used = {str(v).lower() for v in out.values() if v}
    free = [c for c in PALETTE if c.lower() not in used]
    for i, lv in enumerate(levels):
        if lv in out:
            continue
        if lv == NA_LEVEL:
            out[lv] = NA_COLOR
        else:
            out[lv] = free.pop(0) if free else PALETTE[i % len(PALETTE)]
    return out


# ------------------------------------------------------------------ masks
class Mask:
    """A label image placed at offset (x0, y0) in full-resolution image pixels."""

    def __init__(self, path, image_shape, offset=None):
        self.path = str(path)
        lab = tifffile.imread(self.path)
        if lab.ndim == 3:
            lab = lab.max(axis=0) if lab.shape[0] < lab.shape[-1] else lab.max(axis=2)
        self.lab = lab
        H, W = image_shape
        if offset is None:
            if lab.shape == (H, W):
                offset = (0, 0)
            else:
                meta = Path(self.path).parent / "meta.json"
                if meta.exists():  # vollmilch: bbox = [y0, y1, x0, x1]
                    b = json.loads(meta.read_text())["bbox"]
                    offset = (int(b[2]), int(b[0]))
                    if (b[1] - b[0], b[3] - b[2]) != lab.shape:
                        raise ValueError(f"{path}: shape {lab.shape} does not match the bbox in {meta}")
                else:
                    raise ValueError(f"{path}: mask is {lab.shape[1]} x {lab.shape[0]} px but the image is {W} x {H}; "
                                     f"give its position with --mask-offset X0,Y0")
        self.offset = (int(offset[0]), int(offset[1]))

    def crop(self, bbox) -> np.ndarray:
        """Labels for bbox (x0, y0, x1, y1) in image pixels; 0 where the mask has no data."""
        x0, y0, x1, y1 = bbox
        ox, oy = self.offset
        out = np.zeros((y1 - y0, x1 - x0), self.lab.dtype)
        sx0, sy0 = max(x0 - ox, 0), max(y0 - oy, 0)
        sx1, sy1 = min(x1 - ox, self.lab.shape[1]), min(y1 - oy, self.lab.shape[0])
        if sx1 > sx0 and sy1 > sy0:
            out[sy0 + oy - y0: sy1 + oy - y0, sx0 + ox - x0: sx1 + ox - x0] = self.lab[sy0:sy1, sx0:sx1]
        return out


def resize_labels(lab: np.ndarray, out_shape) -> np.ndarray:
    h, w = out_shape
    if lab.shape == (h, w):
        return lab
    # nearest neighbour; cv2 cannot resize uint32 directly
    yi = np.minimum(((np.arange(h) + 0.5) * lab.shape[0] / h).astype(np.int64), lab.shape[0] - 1)
    xi = np.minimum(((np.arange(w) + 0.5) * lab.shape[1] / w).astype(np.int64), lab.shape[1] - 1)
    return lab[yi][:, xi]


def _minmax(lab: np.ndarray, r: int):
    """Minimum and maximum label in a (2r+1) square window (separable, exact for ids < 2^24)."""
    k = np.ones((2 * r + 1, 2 * r + 1), np.uint8)
    f = lab.astype(np.float32)
    return cv2.erode(f, k, borderType=cv2.BORDER_REPLICATE), cv2.dilate(f, k, borderType=cv2.BORDER_REPLICATE)


def boundaries(lab: np.ndarray, width_px: float):
    """Boundary pixels and the cell each belongs to. Lines are about width_px wide: half inside
    each cell, and half outside cells that touch the background."""
    r = max(1, int(np.floor(width_px / 2 + 0.5)))  # = Math.round in the browser
    mn, mx = _minmax(lab, r)
    b = mn != mx
    owner = np.where(lab > 0, lab, mx.astype(lab.dtype))
    return b, owner


# ------------------------------------------------------------------ colours
def hex_rgb(h: str) -> tuple[float, float, float]:
    h = h.lstrip("#")
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    return tuple(int(h[i:i + 2], 16) / 255.0 for i in (0, 2, 4))


def cmap_lut(name: str) -> np.ndarray:
    import matplotlib

    return matplotlib.colormaps[name](np.linspace(0, 1, 256))[:, :3].astype(np.float32)


def cell_colors(df: pd.DataFrame, c: dict):
    """(ids, rgb (N, 3) float, ok (N,) bool) for the spec's colouring; ok=False = not drawn."""
    ids = df.index.to_numpy(np.int64)
    n = len(ids)
    rgb = np.zeros((n, 3), np.float32)
    ok = np.ones(n, bool)
    if c["color_by"] == "none":
        rgb[:] = hex_rgb(c["outline_color"])
    elif c["color_by"] == "cluster":
        col = c["column"]
        if col not in df.columns:
            raise KeyError(f"cells.column {col!r} not in the cell table")
        vals = cluster_values(df[col]).to_numpy(object)
        pal = c.get("palette") or {}
        auto = default_palette(categories(df[col]))
        for i, v in enumerate(vals):
            colr = pal.get(v, auto.get(v))
            if not colr:
                ok[i] = False
            else:
                rgb[i] = hex_rgb(colr)
    else:
        col = c["column"]
        if col not in df.columns:
            raise KeyError(f"cells.column {col!r} not in the cell table")
        v = pd.to_numeric(df[col], errors="coerce").to_numpy(np.float64)
        vmin, vmax = marker_range(v, c)
        t = np.clip((v - vmin) / (vmax - vmin), 0, 1)
        ok = np.isfinite(v)
        lut = cmap_lut(c["cmap"])
        rgb[ok] = lut[np.round(t[ok] * 255).astype(int)]
    return ids, rgb, ok


def marker_range(v: np.ndarray, c: dict):
    v = v[np.isfinite(v)]
    lo = c.get("vmin")
    hi = c.get("vmax")
    if lo is None:
        lo = float(np.percentile(v, 1)) if v.size else 0.0
    if hi is None:
        hi = float(np.percentile(v, 99)) if v.size else 1.0
    if hi <= lo:
        hi = lo + 1e-6
    return float(lo), float(hi)


def lut_for(ids, rgb, ok, max_label: int):
    """RGBA lookup table indexed by label (alpha 0 = not drawn)."""
    lut = np.zeros((int(max_label) + 1, 4), np.float32)
    sel = ok & (ids > 0) & (ids <= max_label)
    lut[ids[sel], :3] = rgb[sel]
    lut[ids[sel], 3] = 1.0
    return lut


def draw_cells(base: np.ndarray, lab: np.ndarray, lut: np.ndarray, c: dict, px_per_pt: float) -> np.ndarray:
    """Draw the mask-based cell layer over base (H, W, 3 float); returns a new array."""
    out = base.copy()
    lab = np.where(lab <= lut.shape[0] - 1, lab, 0)
    col = lut[lab]
    width_px = max(1.0, float(c["outline_width_pt"]) * px_per_pt)
    if c["style"] == "fill":
        a = col[..., 3:4] * float(c["alpha"])
        out = out * (1 - a) + col[..., :3] * a
        if c.get("boundaries"):  # outlines of the drawn (not hidden) cells
            b, owner = boundaries(lab, width_px)
            b &= lut[np.where(owner <= lut.shape[0] - 1, owner, 0)][..., 3] > 0
            out[b] = hex_rgb(c["outline_color"])
    else:  # outline
        b, owner = boundaries(lab, width_px)
        if c["color_by"] == "none":
            out[b] = hex_rgb(c["outline_color"])
        else:
            oc = lut[np.where(owner <= lut.shape[0] - 1, owner, 0)]
            sel = b & (oc[..., 3] > 0)
            a = float(c["alpha"])
            out[sel] = out[sel] * (1 - a) + oc[sel, :3] * a
    return np.clip(out, 0, 1)
