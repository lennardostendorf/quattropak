"""Reading images: OME-TIFF (as written by vollmilch, QuPath, bfconvert, ...), Akoya/PerkinElmer
.qptiff and OME-Zarr (OME-NGFF 0.4 / 0.5, incl. bioformats2raw output): channel names, pixel size,
and one channel of one bounding box at a time, from a pyramid level when the image has one.
Downsampling averages blocks of pixels (area), as image viewers do."""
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
        log.warning("zarr access to the TIFF unavailable (%s); reading whole pages (quattropak needs zarr >= 3.3)", e)
        return None


def _qptiff_channel_names(pages, n) -> list[str] | None:
    """Marker names of an Akoya/PerkinElmer .qptiff: <Biomarker> (else <Name>) of each page."""
    names = []
    for p in pages[:n]:
        d = getattr(p, "description", "") or ""
        m = re.search(r"<Biomarker>(.*?)</Biomarker>", d, re.S)
        if not (m and m.group(1).strip()):
            m = re.search(r"<Name>(.*?)</Name>", d, re.S)
        if not m:
            return None
        names.append(m.group(1).strip())
    return names


class _Image:
    """One multichannel 2-D image. bbox = (x0, y0, x1, y1) in full-resolution pixels. Backends set
    path, channel_names, pixel_size_um, n_channels, height, width, dtype and levels
    [(downsample factor, level index)], and implement _read_level and close."""

    def channel_index(self, name) -> int:
        if isinstance(name, int):
            return name
        if name in self.channel_names:
            return self.channel_names.index(name)
        low = [c.lower() for c in self.channel_names]
        if str(name).lower() in low:
            return low.index(str(name).lower())
        raise KeyError(f"channel {name!r} not in the image. Channels: {', '.join(self.channel_names)}")

    def _read_level(self, c: int, level: int, box):  # pragma: no cover - abstract
        raise NotImplementedError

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
        pass

    def describe(self) -> dict:
        d = {"channels": list(self.channel_names), "shape": [int(self.n_channels), int(self.height), int(self.width)],
             "pixel_size_um": self.pixel_size_um, "dtype": str(self.dtype)}
        if getattr(self, "series_index", 0):
            d["series"] = int(self.series_index)
        return d

    def series_list(self) -> list[dict]:
        """Every image of a multi-image file: index, name, axes and shape (for `inspect`)."""
        return []


class TiffImage(_Image):
    """OME-TIFF (vollmilch, QuPath, bfconvert, ...), Akoya/PerkinElmer .qptiff, or a plain TIFF.
    `series` picks an image of a multi-image file (OME <Image>s: ROIs, scenes); default the first."""

    def __init__(self, path, pixel_size_um: float | None = None, series: int = 0):
        self.path = str(path)
        self.tf = tifffile.TiffFile(self.path)
        self.n_series = len(self.tf.series)
        if not 0 <= series < self.n_series:
            self.tf.close()
            raise ValueError(f"{path}: series {series} does not exist (the file has {self.n_series}: 0-{self.n_series - 1})")
        self.series_index = series
        s = self.tf.series[series]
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
        if ome:  # names and pixel size of this series' own <Image>, not of the whole OME-XML
            block = _ome_image_block(ome, self.tf, series)
            if block:
                names, px = _ome_block_channels(block), _ome_block_pixel_size(block)
        elif self.caxis == "C":
            names = _qptiff_channel_names(s.pages, self.n_channels)
        if not names or len(names) != self.n_channels:
            names = [f"ch{i}" for i in range(self.n_channels)]
        self.channel_names = _dedupe(names)
        self.pixel_size_um = float(pixel_size_um or px or _tiff_pixel_size(s.pages[0]) or 0) or None
        # pyramid levels: (downsample factor, level index)
        self.levels = []
        for i, lv in enumerate(s.levels):
            lshp = dict(zip(lv.axes.upper(), lv.shape))
            f = self.width / lshp["X"]
            self.levels.append((f, i))
        self._z = {}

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

    def close(self):
        self.tf.close()

    def series_list(self) -> list[dict]:
        return [{"index": i, "name": s.name or "", "axes": s.axes, "shape": list(s.shape)} for i, s in enumerate(self.tf.series)]


OmeImage = TiffImage  # former name


# ---------------------------------------------------------------------------- OME-Zarr
_UNIT_UM = {"micrometer": 1.0, "micron": 1.0, "µm": 1.0, "μm": 1.0, "um": 1.0, "nanometer": 1e-3, "nm": 1e-3,
            "millimeter": 1e3, "mm": 1e3, "centimeter": 1e4, "cm": 1e4, "meter": 1e6, "m": 1e6, "angstrom": 1e-4,
            "å": 1e-4}


def _ngff_attrs(group) -> dict:
    """OME-NGFF metadata: under "ome" in 0.5 (Zarr v3 format), top level in 0.4 (Zarr v2 format)."""
    a = dict(group.attrs)
    return a["ome"] if isinstance(a.get("ome"), dict) else a


def _ngff_scale(transforms):
    s = None
    for t in transforms or []:
        if isinstance(t, dict) and t.get("type") == "scale" and t.get("scale") is not None:
            v = np.asarray(t["scale"], float)
            s = v if s is None else s * v
    return s


def _ome_image_blocks(xml: str) -> list[str]:
    return re.findall(r"<(?:\w+:)?Image\b.*?</(?:\w+:)?Image>", xml, re.S)


def _ome_block_channels(block: str) -> list[str] | None:
    return re.findall(r"<(?:\w+:)?Channel\b[^>]*?\bName=\"([^\"]*)\"", block) or None


def _ome_block_pixel_size(block: str) -> float | None:
    m = re.search(r"<(?:\w+:)?Pixels\b[^>]*>", block)
    v = re.search(r"\bPhysicalSizeX=\"([0-9.eE+-]+)\"", m.group(0)) if m else None
    if not v:
        return None
    u = re.search(r"\bPhysicalSizeXUnit=\"([^\"]+)\"", m.group(0))
    f = _UNIT_UM.get(u.group(1).lower()) if u else 1.0  # OME default unit: µm
    if f is None:
        log.warning("unknown PhysicalSizeXUnit %r", u.group(1))
        return None
    return float(v.group(1)) * f


def _ome_image_block(xml: str, tf, index: int) -> str | None:
    """The OME <Image> of tifffile series `index`: tifffile lists them in document order; if the
    counts differ (e.g. images stored in other files), match the series name."""
    blocks = _ome_image_blocks(xml)
    if len(blocks) == len(tf.series):
        return blocks[index]
    name = tf.series[index].name
    if name:
        hits = [b for b in blocks if re.match(rf"<(?:\w+:)?Image\b[^>]*\bName=\"{re.escape(name)}\"", b)]
        if len(hits) == 1:
            return hits[0]
    return blocks[index] if index < len(blocks) else None


def _ome_xml_channel_names(xml: str, series: int) -> list[str] | None:
    blocks = _ome_image_blocks(xml)
    return _ome_block_channels(blocks[series]) if series < len(blocks) else None


def _is_bioformats2raw(group) -> bool:
    a = dict(group.attrs)
    return "bioformats2raw.layout" in a or "bioformats2raw.layout" in _ngff_attrs(group)


class ZarrImage(_Image):
    """OME-Zarr (OME-NGFF 0.4 or 0.5, read with zarr-python >= 3). Every multiscale level is a
    pyramid level. A bioformats2raw collection opens its series 0; give <collection>/<n> for
    another series."""

    def __init__(self, path, pixel_size_um: float | None = None, series: int = 0):
        import zarr

        p = Path(path)
        g = zarr.open_group(str(p), mode="r")
        self.n_series, self.series_index = 1, 0
        if _is_bioformats2raw(g):
            ser = sorted((d.name for d in p.iterdir() if d.name.isdigit()), key=int)
            self.n_series = len(ser)
            if str(series) not in ser:
                raise ValueError(f"{path}: series {series} does not exist (series: {', '.join(ser)})")
            self.series_index = series
            self._series_names = ser
            p = p / str(series)
            g = zarr.open_group(str(p), mode="r")
        elif series:
            raise ValueError(f"{path}: one image, no series {series}")
        self.path = str(p)
        meta = _ngff_attrs(g)
        ms = meta.get("multiscales")
        if not ms:
            raise ValueError(f"{path}: no OME-NGFF multiscales metadata")
        m = ms[0]
        self._arrays = [g[d["path"]] for d in m["datasets"]]
        a0 = self._arrays[0]
        axes = m.get("axes") or ["t", "c", "z", "y", "x"][-a0.ndim:]
        self.axis_names = [str(a["name"] if isinstance(a, dict) else a).lower() for a in axes]
        if len(self.axis_names) != a0.ndim or "x" not in self.axis_names or "y" not in self.axis_names:
            raise ValueError(f"{path}: axes {self.axis_names} do not fit the array of shape {a0.shape}")
        types = [a.get("type") if isinstance(a, dict) else None for a in axes]
        self.caxis = next((i for i, (n, t) in enumerate(zip(self.axis_names, types)) if t == "channel" or n == "c"), None)
        for i, (n, k) in enumerate(zip(self.axis_names, a0.shape)):
            if n not in ("x", "y") and i != self.caxis and k != 1:
                raise ValueError(f"{path}: axis {n} has size {k}; only 2-D multichannel images are supported")
        shape = dict(zip(self.axis_names, a0.shape))
        self.height, self.width = shape["y"], shape["x"]
        self.n_channels = a0.shape[self.caxis] if self.caxis is not None else 1
        self.dtype = a0.dtype
        xi = self.axis_names.index("x")
        self.levels = [(self.width / a.shape[xi], i) for i, a in enumerate(self._arrays)]
        # pixel size: scale of the full-resolution level (times a multiscale-wide scale) on x
        s0, sg = _ngff_scale(m["datasets"][0].get("coordinateTransformations")), _ngff_scale(m.get("coordinateTransformations"))
        sx = (s0[xi] if s0 is not None else 1.0) * (sg[xi] if sg is not None else 1.0)
        unit = axes[xi].get("unit") if isinstance(axes[xi], dict) else None
        px = None
        if unit:
            f = _UNIT_UM.get(str(unit).lower())
            if f is None:
                log.warning("%s: unknown unit %r of axis x", path, unit)
            else:
                px = float(sx) * f
        elif sx != 1.0:
            log.info("%s: axis x has no unit; reading its scale %g as µm", path, sx)
            px = float(sx)
        self.pixel_size_um = float(pixel_size_um or px or 0) or None
        # channel names: omero labels, else the OME-XML of a bioformats2raw collection
        names = None
        om = meta.get("omero") or {}
        labels = [c.get("label") for c in om.get("channels") or [] if isinstance(c, dict)]
        if labels and len(labels) == self.n_channels and all(labels):
            names = [str(x) for x in labels]
        else:
            xml = p.parent / "OME" / "METADATA.ome.xml"
            if p.name.isdigit() and xml.exists():
                names = _ome_xml_channel_names(xml.read_text(encoding="utf-8", errors="replace"), int(p.name))
        if not names or len(names) != self.n_channels:
            names = [f"ch{i}" for i in range(self.n_channels)]
        self.channel_names = _dedupe(names)

    def series_list(self) -> list[dict]:
        return [{"index": int(n), "name": "", "axes": "", "shape": []} for n in getattr(self, "_series_names", [])]

    def _read_level(self, c: int, level: int, box):
        x0, y0, x1, y1 = box
        idx = tuple(slice(y0, y1) if n == "y" else slice(x0, x1) if n == "x" else c if i == self.caxis else 0
                    for i, n in enumerate(self.axis_names))
        return np.asarray(self._arrays[level][idx])


def is_zarr_path(path) -> bool:
    p = Path(path)
    return p.is_dir() or any(part.lower().endswith(".zarr") for part in p.parts)


def image_label(path, series: int = 0) -> str:
    """Display name of an image: the file name, with "(series n)" for a later image of a multi-image
    TIFF; slide.ome.zarr for an OME-Zarr image or a bioformats2raw collection; slide.ome.zarr/1 for
    one of its series."""
    p = Path(path)
    if p.name.isdigit() and is_zarr_path(p.parent) and (p.parent / "OME").is_dir():
        return f"{p.parent.name}/{p.name}"
    if series:
        return f"{p.name}/{series}" if p.is_dir() else f"{p.name} (series {series})"
    return p.name


def image_stem(path, series: int = 0) -> str:
    """File-name stem for outputs: slide for slide.ome.tif / slide.ome.zarr, slide_s1 for series 1."""
    p = Path(path)
    if p.name.isdigit() and is_zarr_path(p.parent) and (p.parent / "OME").is_dir():
        p, series = p.parent, int(p.name)
    stem = re.sub(r"\.(ome\.)?zarr$", "", p.name, flags=re.I) if p.is_dir() else p.name.split(".")[0]
    return stem + (f"_s{series}" if series else "")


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


def open_image(path, pixel_size_um=None, series: int = 0) -> _Image:
    """TIFF (OME-TIFF, .qptiff) or OME-Zarr (a folder: an image, a bioformats2raw collection or
    one of its series). `series`: image of a multi-image TIFF or of a bioformats2raw collection."""
    p = Path(path)
    if not p.exists():
        raise FileNotFoundError(path)
    if p.is_dir():
        return ZarrImage(p, pixel_size_um, int(series or 0))
    return TiffImage(p, pixel_size_um, int(series or 0))
