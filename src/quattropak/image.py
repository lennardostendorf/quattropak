"""Reading OME-TIFF images (as written by vollmilch, QuPath, bfconvert, ...): channel names,
pixel size, and one channel of one bounding box at a time, from a pyramid level when the file
has one. Downsampling averages blocks of pixels (area), as image viewers do."""
from __future__ import annotations

import logging
import re
from pathlib import Path

import cv2
import numpy as np
import tifffile

log = logging.getLogger("quattropak")

NUCLEAR = {"dapi", "hoechst", "dna", "dna1", "dna2", "nuclei", "nucleus", "sytox", "draq5"}


def _dedupe(names):
    seen, out = {}, []
    for n in names:
        n = (n or "").strip() or "channel"
        if n in seen:
            seen[n] += 1
            out.append(f"{n}_{seen[n]}")
        else:
            seen[n] = 1
            out.append(n)
    return out


def _zarr_level(series, level):
    try:
        import zarr

        z = zarr.open(series.aszarr(level=level), mode="r")
        return z if hasattr(z, "shape") else z["0"]
    except Exception as e:  # pragma: no cover - depends on the installed zarr
        log.debug("zarr access unavailable (%s)", e)
        return None


class OmeImage:
    """One multichannel 2-D image. bbox = (x0, y0, x1, y1) in full-resolution pixels."""

    def __init__(self, path, pixel_size_um: float | None = None):
        self.path = str(path)
        self.tf = tifffile.TiffFile(self.path)
        s = self.tf.series[0]
        self.series = s
        axes = s.axes.upper()
        for ax, n in zip(axes, s.shape):
            if ax not in "CYXS" and n != 1:
                raise ValueError(f"{path}: axis {ax} has size {n}; only 2-D multichannel images are supported")
        shp = dict(zip(axes, s.shape))
        self.axes = axes
        self.caxis = "C" if "C" in axes else ("S" if "S" in axes else None)
        self.n_channels = shp.get(self.caxis, 1) if self.caxis else 1
        self.height, self.width = shp["Y"], shp["X"]
        self.dtype = s.dtype
        names, px = None, None
        ome = self.tf.ome_metadata
        if ome:
            names = re.findall(r"<Channel\b[^>]*?\bName=\"([^\"]*)\"", ome)
            m = re.search(r"PhysicalSizeX=\"([0-9.eE+-]+)\"", ome)
            if m:
                px = float(m.group(1))
                mu = re.search(r"PhysicalSizeXUnit=\"([^\"]+)\"", ome)
                if mu and mu.group(1) == "nm":
                    px /= 1000.0
                elif mu and mu.group(1) == "mm":
                    px *= 1000.0
        if not names or len(names) != self.n_channels:
            names = [f"ch{i}" for i in range(self.n_channels)]
        self.channel_names = _dedupe(names)
        self.pixel_size_um = float(pixel_size_um or px or _tiff_pixel_size(s.pages[0]) or 0) or None
        # pyramid levels: (downsample factor, zarr array or None, level index)
        self.levels = []
        for i, lv in enumerate(s.levels):
            lshp = dict(zip(lv.axes.upper(), lv.shape))
            f = self.width / lshp["X"]
            self.levels.append((f, i))
        self._z = {}

    def channel_index(self, name) -> int:
        if isinstance(name, int):
            return name
        if name in self.channel_names:
            return self.channel_names.index(name)
        low = [c.lower() for c in self.channel_names]
        if str(name).lower() in low:
            return low.index(str(name).lower())
        raise KeyError(f"channel {name!r} not in the image. Channels: {', '.join(self.channel_names)}")

    def _read_level(self, c: int, level: int, box):
        """box = (x0, y0, x1, y1) in this level's pixels."""
        x0, y0, x1, y1 = box
        if level not in self._z:
            self._z[level] = _zarr_level(self.series, level)
        z = self._z[level]
        if z is not None:
            idx = []
            for ax in self.axes:
                idx.append(slice(y0, y1) if ax == "Y" else slice(x0, x1) if ax == "X" else c if ax == self.caxis else 0)
            return np.asarray(z[tuple(idx)])
        lv = self.series.levels[level]
        if self.caxis == "C" and len(lv.pages) == self.n_channels:
            return lv.pages[c].asarray()[y0:y1, x0:x1]
        a = lv.asarray()
        idx = [slice(y0, y1) if ax == "Y" else slice(x0, x1) if ax == "X" else c if ax == self.caxis else 0 for ax in self.axes]
        return a[tuple(idx)]

    def read(self, channel, bbox=None, out_shape=None) -> np.ndarray:
        """One channel of bbox. With out_shape=(h, w) the crop is downsampled by area
        averaging (float32), reading the coarsest pyramid level that still has enough pixels."""
        c = self.channel_index(channel)
        x0, y0, x1, y1 = bbox if bbox is not None else (0, 0, self.width, self.height)
        if out_shape is None or (out_shape[0] >= y1 - y0 and out_shape[1] >= x1 - x0):
            return self._read_level(c, 0, (x0, y0, x1, y1))
        need = (x1 - x0) / out_shape[1]
        f, lvl = 1.0, 0
        for lf, li in self.levels:
            if lf <= need * 1.001 and lf > f:
                f, lvl = lf, li
        b = (int(np.floor(x0 / f)), int(np.floor(y0 / f)), int(np.ceil(x1 / f)), int(np.ceil(y1 / f)))
        a = self._read_level(c, lvl, b)
        return area_resize(a, out_shape)

    def close(self):
        self.tf.close()

    def describe(self) -> dict:
        return {"channels": list(self.channel_names), "shape": [int(self.n_channels), int(self.height), int(self.width)],
                "pixel_size_um": self.pixel_size_um, "dtype": str(self.dtype)}


def area_resize(a: np.ndarray, out_shape) -> np.ndarray:
    h, w = int(out_shape[0]), int(out_shape[1])
    a = np.asarray(a, np.float32)
    if a.shape == (h, w):
        return a
    interp = cv2.INTER_AREA if (h <= a.shape[0] and w <= a.shape[1]) else cv2.INTER_NEAREST
    return cv2.resize(a, (w, h), interpolation=interp)


def _tiff_pixel_size(page) -> float | None:
    try:
        xr = page.tags["XResolution"].value
        unit = int(page.tags["ResolutionUnit"].value)
        ppu = xr[0] / xr[1] if isinstance(xr, tuple) else float(xr)
        if ppu > 0 and unit == 3:
            return 1e4 / ppu
        if ppu > 0 and unit == 2:
            return 25400.0 / ppu
    except Exception:
        return None
    return None


def default_color(name: str, i: int) -> str:
    if name.lower() in NUCLEAR:
        return "#3d6bff"
    return ["#00e05a", "#ff3df2", "#ffd500", "#ff3b3b", "#00d5ff", "#ff8c00", "#ffffff", "#9b7bff"][i % 8]


def channel_stats(a: np.ndarray) -> dict:
    """Percentiles over all pixels and over positive pixels; the composer's auto-contrast
    uses the positive ones for background-subtracted images (mostly exact zeros)."""
    v = np.asarray(a, np.float64).ravel()
    v = v[np.isfinite(v)]
    if v.size > 4_000_000:
        v = v[:: v.size // 4_000_000 + 1]
    qs = [0.1, 1, 50, 95, 99, 99.5, 99.9]
    out = {"zero_frac": float((v == 0).mean()) if v.size else 1.0,
           "min": float(v.min()) if v.size else 0.0, "max": float(v.max()) if v.size else 1.0}
    out["p"] = dict(zip(map(str, qs), map(float, np.percentile(v, qs)))) if v.size else {}
    pos = v[v > 0]
    out["p_pos"] = dict(zip(map(str, qs), map(float, np.percentile(pos, qs)))) if pos.size else {}
    return out


def auto_range(st: dict) -> tuple[float, float]:
    """Black and white point. Background-subtracted channels (> 50 % exact zeros, e.g. MELC):
    0 and the 95th percentile of the positive pixels, so stained cells are bright (MELC rescales
    every channel to the full range, and often > 1 % of its positive pixels are saturated).
    Other channels: the 1st and 99.5th percentile."""
    if not st.get("p"):
        return 0.0, 1.0
    if st["zero_frac"] > 0.5 and st.get("p_pos"):
        lo, hi = 0.0, st["p_pos"]["95"]
    else:
        lo, hi = st["p"]["1"], st["p"]["99.5"]
    if hi <= lo:
        hi = max(st["max"], lo + 1)
    return float(lo), float(hi)


def open_image(path, pixel_size_um=None) -> OmeImage:
    p = Path(path)
    if not p.exists():
        raise FileNotFoundError(path)
    return OmeImage(p, pixel_size_um)
