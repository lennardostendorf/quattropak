"""Assembling finished subfigures (PNG / TIFF / JPG / PDF) into one figure.

`quattropak assemble a.pdf b.png ...` writes the assembler: an HTML page (no server) in which
the panels are laid out on the page in rows with even gaps, and can be moved and resized
with snapping to each other's edges and to the gap. "Save layout.json" stores the layout;
`quattropak render layout.json` builds the figure.

PDF panels keep their vectors in the PDF output (merged with pypdf); in PNG / SVG / TIFF
output they are drawn as images at the output resolution (pypdfium2). Raster panels are
placed at their own pixels, reduced to the output resolution when they have more.
"""
from __future__ import annotations

import base64
import copy
import hashlib
import io
import json
import logging
import time
from dataclasses import dataclass
from importlib import resources
from pathlib import Path

import numpy as np

from . import __version__
from .layout import PT_MM
from .spec import SUPPL_DIR, figure_base, resolve_path, store_path, suppl_path

log = logging.getLogger("quattropak")

RASTER = (".png", ".jpg", ".jpeg", ".tif", ".tiff")
DEFAULT_PPI = 300.0  # natural size of a raster panel that stores no resolution
SPEC_VERSION = 1

DEFAULTS = {
    "page": {"width_mm": 180.0, "height_mm": None, "margin_mm": 0.0, "background": "#ffffff"},
    "gap_mm": 3.0,
    "row_height_mm": 60.0,
    "labels": {"show": True, "style": "A", "font": "Arial", "size_pt": 10.0, "bold": True, "color": "#000000",
               "position": "corner", "offset_mm": [0.0, 0.0]},
    "output": {"basename": "figure", "dpi": 600, "formats": ["pdf"]},
}
LABEL_STYLES = ("A", "a", "A.", "a.", "(A)", "(a)")
LABEL_LINE = 1.15  # label box height in em
LABEL_HANG = 0.6   # "corner" letters start this far (in em) left of the panel's left edge
LABEL_POSITIONS = ("corner", "above", "inside")


# ------------------------------------------------------------------ panels
@dataclass
class Source:
    path: Path
    kind: str                 # raster | pdf
    width_px: int | None      # raster
    height_px: int | None
    natural_mm: tuple         # (w, h) at 100 %: PDF page size, or pixels at the stored (or 300) ppi
    ppi_stored: float | None
    pages: int = 1

    @property
    def aspect(self) -> float:   # h / w
        return self.natural_mm[1] / self.natural_mm[0]


def read_source(path) -> Source:
    p = Path(path)
    if not p.exists():
        raise FileNotFoundError(path)
    suf = p.suffix.lower()
    if suf == ".pdf":
        from pypdf import PdfReader

        r = PdfReader(str(p))
        page = r.pages[0]
        box = page.cropbox
        w, h = float(box.width), float(box.height)
        if int(page.get("/Rotate", 0) or 0) % 180 == 90:
            w, h = h, w
        if len(r.pages) > 1:
            log.warning("%s has %d pages; using the first", p.name, len(r.pages))
        return Source(p, "pdf", None, None, (w * 25.4 / 72, h * 25.4 / 72), None, len(r.pages))
    if suf in RASTER:
        from PIL import Image

        with Image.open(p) as im:
            if getattr(im, "n_frames", 1) > 1 or im.mode in ("I;16", "I;16B", "I", "F"):
                raise ValueError(f"{p.name} is not an RGB picture (several pages or 16/32-bit values): use a "
                                 f"rendered figure (PNG / TIFF from `quattropak render`), not a raw image")
            w, h = im.size
            dpi = im.info.get("dpi")
        ppi = float(dpi[0]) if dpi and dpi[0] and float(dpi[0]) >= 50 else None
        f = 25.4 / (ppi or DEFAULT_PPI)
        return Source(p, "raster", w, h, (w * f, h * f), ppi)
    raise ValueError(f"{p.name}: panels can be PNG, JPG, TIFF or PDF")


def load_raster(src: Source):
    from PIL import Image

    with Image.open(src.path) as im:
        im = im.convert("RGBA") if im.mode in ("RGBA", "LA", "P", "PA") else im.convert("RGB")
        return im.copy()


def render_pdf_page(src: Source, width_px: int):
    """PIL image of the PDF panel, width_px wide."""
    import pypdfium2 as pdfium

    doc = pdfium.PdfDocument(str(src.path))
    try:
        page = doc[0]
        w_pt = page.get_width()
        bm = page.render(scale=max(width_px, 1) / w_pt, draw_annots=True, may_draw_forms=True)
        im = bm.to_pil()
        page.close()
    finally:
        doc.close()
    return im.convert("RGBA") if im.mode == "RGBA" else im.convert("RGB")


def preview_data_url(src: Source, max_px: int = 1000) -> str:
    from PIL import Image

    if src.kind == "pdf":
        w = max_px if src.aspect <= 1 else int(round(max_px / src.aspect))
        im = render_pdf_page(src, w)
    else:
        im = load_raster(src)
        im.thumbnail((max_px, max_px), Image.LANCZOS)
    bio = io.BytesIO()
    im.save(bio, "PNG", optimize=True)
    mime = "image/png"
    if bio.tell() > 1_500_000:  # photo-like content: JPEG is much smaller
        bio = io.BytesIO()
        im.convert("RGB").save(bio, "JPEG", quality=90)
        mime = "image/jpeg"
    return f"data:{mime};base64," + base64.b64encode(bio.getvalue()).decode("ascii")


# ------------------------------------------------------------------ spec
def _merge(base, over):
    out = copy.deepcopy(base)
    for k, v in (over or {}).items():
        out[k] = _merge(out[k], v) if isinstance(out.get(k), dict) and isinstance(v, dict) else copy.deepcopy(v)
    return out


def normalize(spec: dict) -> dict:
    s = copy.deepcopy(spec)
    if s.get("kind") != "assembly":
        raise ValueError("not an assembly layout (kind must be 'assembly')")
    if int(s.get("spec_version", SPEC_VERSION)) > SPEC_VERSION:
        raise ValueError("this layout is from a newer quattropak; please update")
    for k in ("page", "labels", "output"):
        s[k] = _merge(DEFAULTS[k], s.get(k))
    for k in ("gap_mm", "row_height_mm"):
        s.setdefault(k, DEFAULTS[k])
    if s["labels"]["style"] not in LABEL_STYLES:
        raise ValueError(f"labels.style must be one of {LABEL_STYLES}")
    if s["labels"]["position"] not in LABEL_POSITIONS:
        raise ValueError(f"labels.position must be one of {LABEL_POSITIONS}")
    if not s.get("panels"):
        raise ValueError("the layout has no panels")
    for p in s["panels"]:
        if not p.get("path"):
            raise ValueError("every panel needs a path")
        for k in ("x_mm", "y_mm", "w_mm"):
            if p.get(k) is None:
                raise ValueError(f"panel {p['path']}: {k} is missing (save the layout from the assembler)")
        if float(p["w_mm"]) <= 0:
            raise ValueError(f"panel {p['path']}: w_mm must be positive")
        p.setdefault("label", "")
    fm = s["output"]["formats"]
    s["output"]["formats"] = [fm] if isinstance(fm, str) else fm
    bad = [f for f in s["output"]["formats"] if f not in ("pdf", "svg", "png", "tiff")]
    if bad:
        raise ValueError(f"unknown output formats {bad} (pdf, svg, png, tiff)")
    s["spec_version"] = SPEC_VERSION
    return s


def label_text(i: int, style: str) -> str:
    """Panel label number i (0 = first) in a style: A, a, A., a., (A), (a); after Z: AA, AB, ..."""
    n, letters = i, ""
    while True:
        letters = chr(65 + n % 26) + letters
        n = n // 26 - 1
        if n < 0:
            break
    if "a" in style:
        letters = letters.lower()
    return {"A": "{}", "a": "{}", "A.": "{}.", "a.": "{}.", "(A)": "({})", "(a)": "({})"}[style].format(letters)


def label_box(p: dict, lab: dict):
    """Top-left corner of a panel label, in mm (same rule in the assembler). "corner": above the
    panel and hanging a little to the left of it; "above": above, flush with the left edge;
    "inside": in the panel's top-left corner. offset_mm moves it further."""
    size_mm = float(lab["size_pt"]) * PT_MM
    dx, dy = (lab.get("offset_mm") or [0, 0])[:2]
    pos = lab["position"]
    y = float(p["y_mm"]) + float(dy) - (size_mm * LABEL_LINE if pos in ("above", "corner") else 0.0)
    x = float(p["x_mm"]) + float(dx) - (size_mm * LABEL_HANG if pos == "corner" else 0.0)
    return x, y


def page_height(s: dict, rects) -> float:
    if s["page"].get("height_mm"):
        return float(s["page"]["height_mm"])
    bottom = max([y + h for _, y, _, h in rects] + [1.0])
    return bottom + float(s["page"]["margin_mm"])


def scale_grid(paths, basename="figure", width_mm=None, gap_mm=None) -> dict:
    """An assembly layout with the panels in rows, in the given order, each at its own printed size
    (100 %), so panels made at one scale (`quattropak batch`) keep it. The page is 180 mm wide, or as
    wide as the widest panel needs; with width_mm, all panels are reduced by the same factor when the
    widest does not fit."""
    srcs = [read_source(p) for p in paths]
    if not srcs:
        raise ValueError("no panels to assemble")
    s = {"kind": "assembly", "spec_version": SPEC_VERSION, **copy.deepcopy(DEFAULTS)}
    s["output"]["basename"] = basename
    if gap_mm is not None:
        s["gap_mm"] = float(gap_mm)
    lab, g, m = s["labels"], float(s["gap_mm"]), float(s["page"]["margin_mm"])
    size = float(lab["size_pt"]) * PT_MM
    above = size * LABEL_LINE if lab["show"] and lab["position"] in ("above", "corner") else 0.0
    hang = size * LABEL_HANG if lab["show"] and lab["position"] == "corner" else 0.0
    widest = max(x.natural_mm[0] for x in srcs)
    W = float(width_mm) if width_mm else max(DEFAULTS["page"]["width_mm"], widest + hang + 2 * m)
    f = min(1.0, (W - 2 * m - hang) / widest)
    if f <= 0:
        raise ValueError(f"a page width of {W:g} mm is too small")
    if f < 1:
        log.info("panels reduced to %.0f %% to fit the page width of %g mm", 100 * f, W)
    s["page"]["width_mm"] = round(W, 3)
    panels, x, y, row_h = [], m + hang, m + above, 0.0
    for i, src in enumerate(srcs):
        w, h = src.natural_mm[0] * f, src.natural_mm[1] * f
        if panels and x + w > W - m + 1e-6:
            x, y, row_h = m + hang, y + row_h + g + above, 0.0
        panels.append({"path": store_path(src.path), "label": label_text(i, lab["style"]), "x_mm": round(x, 3),
                       "y_mm": round(y, 3), "w_mm": round(w, 3), "h_mm": round(h, 3)})
        x += w + g
        row_h = max(row_h, h)
    s["panels"] = panels
    return normalize(s)


# ------------------------------------------------------------------ composer page
def build_assembler(paths=None, out_path=None, spec=None, spec_path=None, root=None, width_mm=None, gap_mm=None,
                    preview_px=1000) -> Path:
    t0 = time.time()
    if spec is not None:
        spec = normalize(spec)
        srcs = [read_source(resolve_path(p["path"], spec_path, root)) for p in spec["panels"]]
    else:
        if not paths:
            raise ValueError("give the panel files (PNG, JPG, TIFF, PDF) in figure order")
        srcs = [read_source(p) for p in paths]
        spec = {"kind": "assembly", "spec_version": SPEC_VERSION, **copy.deepcopy(DEFAULTS),
                "panels": [{"path": store_path(s.path), "label": label_text(i, "A")} for i, s in enumerate(srcs)]}
        if width_mm:
            spec["page"]["width_mm"] = float(width_mm)
        if gap_mm is not None:
            spec["gap_mm"] = float(gap_mm)
    panels = []
    for s, p in zip(srcs, spec["panels"]):
        panels.append({"name": s.path.name, "kind": s.kind, "natural_mm": [round(v, 4) for v in s.natural_mm],
                       "px": [s.width_px, s.height_px] if s.kind == "raster" else None, "ppi": s.ppi_stored,
                       "pages": s.pages, "src": preview_data_url(s, preview_px)})
        log.info("panel %s: %s, %.1f x %.1f mm at 100 %%", s.path.name, s.kind, *s.natural_mm)
    rid = hashlib.sha1("|".join(p["path"] for p in spec["panels"]).encode()).hexdigest()[:12]
    manifest = {"version": __version__, "id": rid, "defaults": DEFAULTS, "spec": spec, "panels": panels,
                "label_styles": LABEL_STYLES, "default_ppi": DEFAULT_PPI}
    tpl = resources.files("quattropak").joinpath("composer/assembler.html").read_text(encoding="utf-8")
    logo = resources.files("quattropak").joinpath("assets/logo.svg").read_text(encoding="utf-8")
    html = (tpl.replace("/*__MANIFEST__*/null", json.dumps(manifest, allow_nan=False).replace("</", "<\\/"))
               .replace("__LOGO_SVG__", logo)
               .replace("__FAVICON__", "data:image/svg+xml;base64," + base64.b64encode(logo.encode()).decode()))
    out_path = Path(out_path) if out_path else Path("assembly.html")
    out_path.write_text(html, encoding="utf-8")
    log.info("assembler written: %s (%.1f MB, %.0f s). Open it in a browser.", out_path,
             out_path.stat().st_size / 1e6, time.time() - t0)
    return out_path


# ------------------------------------------------------------------ rendering
def _rects(s, srcs):
    rects = []
    for p, src in zip(s["panels"], srcs):
        w = float(p["w_mm"])
        h = w * src.aspect
        if p.get("h_mm") and abs(float(p["h_mm"]) - h) > 0.01 * h + 0.05:
            log.warning("%s: its proportions changed since the layout was saved; height %.1f -> %.1f mm",
                        src.path.name, float(p["h_mm"]), h)
        rects.append((float(p["x_mm"]), float(p["y_mm"]), w, h))
    return rects


def _figure(s, W, H, rects, srcs, dpi, pdf_panels: str, labels: bool, background=True):
    """pdf_panels: 'raster' (draw as images) or 'skip' (merged later as vectors)."""
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from PIL import Image

    lab = s["labels"]
    matplotlib.rcParams.update({"pdf.fonttype": 42, "ps.fonttype": 42, "svg.fonttype": "none",
                                "font.family": "sans-serif",
                                "font.sans-serif": [lab["font"], "Arial", "Helvetica", "Liberation Sans", "DejaVu Sans"]})
    fig = plt.figure(figsize=(W / 25.4, H / 25.4), dpi=dpi)
    fig.patch.set_facecolor(s["page"]["background"] if background else "none")
    if not background:
        fig.patch.set_alpha(0)
    for (x, y, w, h), src in zip(rects, srcs):
        if src.kind == "pdf" and pdf_panels == "skip":
            continue
        need = max(1, int(round(w / 25.4 * dpi)))
        if src.kind == "pdf":
            im = render_pdf_page(src, need)
        else:
            im = load_raster(src)
            if im.width > need:  # never more pixels than the output can show
                im = im.resize((need, max(1, int(round(need * im.height / im.width)))), Image.LANCZOS)
        ax = fig.add_axes([x / W, 1 - (y + h) / H, w / W, h / H])
        ax.set_axis_off()
        ax.imshow(np.asarray(im), extent=(0, 1, 1, 0), interpolation="none", aspect="auto", resample=False)
        ax.set_xlim(0, 1)
        ax.set_ylim(1, 0)
    if labels and lab["show"]:
        for p in s["panels"]:
            if not p.get("label"):
                continue
            lx, ly = label_box(p, lab)
            fig.text(lx / W, 1 - ly / H, p["label"], ha="left", va="top", fontsize=float(lab["size_pt"]),
                     fontweight="bold" if lab["bold"] else "normal", color=lab["color"])
    return fig


def render_assembly(spec: dict, out_base=None, spec_path=None, root=None, formats=None) -> list[Path]:
    import matplotlib.pyplot as plt

    logging.getLogger("matplotlib.font_manager").setLevel(logging.ERROR)
    t0 = time.time()
    s = normalize(spec)
    srcs = [read_source(resolve_path(p["path"], spec_path, root)) for p in s["panels"]]
    rects = _rects(s, srcs)
    W = float(s["page"]["width_mm"])
    H = page_height(s, rects)
    for (x, y, w, h), src in zip(rects, srcs):
        if x < -0.01 or y < -0.01 or x + w > W + 0.01 or y + h > H + 0.01:
            log.warning("%s extends beyond the page", src.path.name)
    dpi = float(s["output"]["dpi"])
    fmts = formats or s["output"]["formats"]
    out_base = Path(out_base) if out_base is not None else figure_base(s["output"]["basename"], spec_path)
    out_base.parent.mkdir(parents=True, exist_ok=True)
    suppl_path(out_base, "").parent.mkdir(exist_ok=True)
    desc = json.dumps(s, ensure_ascii=False)
    written = []
    for f in fmts:
        path = out_base.with_name(out_base.name + "." + f)
        if f == "pdf":
            _write_pdf(s, W, H, rects, srcs, dpi, path, desc)
        else:
            fig = _figure(s, W, H, rects, srcs, dpi, "raster", True)
            kw = {"dpi": dpi, "facecolor": s["page"]["background"]}
            if f == "png":
                kw["metadata"] = {"Software": f"quattropak {__version__}", "Description": desc}
            elif f == "svg":
                kw["metadata"] = {"Creator": f"quattropak {__version__}", "Description": desc}
            elif f == "tiff":
                kw["pil_kwargs"] = {"compression": "tiff_lzw"}
            fig.savefig(path, format=f, **kw)
            plt.close(fig)
        written.append(path)
    tp = suppl_path(out_base, "_legend.txt")
    tp.write_text(legend_text(s, srcs, rects, W, H), encoding="utf-8")
    written.append(tp)
    used = suppl_path(out_base, ".spec.json")
    if spec_path is None or used.resolve() != Path(spec_path).resolve():
        rec = dict(s)
        rec["quattropak"] = __version__
        rec["rendered"] = {"date": time.strftime("%Y-%m-%d %H:%M"), "size_mm": [round(W, 2), round(H, 2)]}
        used.write_text(json.dumps(rec, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
        written.append(used)
    log.info("figure %.1f x %.1f mm written in %.1f s: %s", W, H, time.time() - t0, ", ".join(str(w) for w in written))
    return written


def _write_pdf(s, W, H, rects, srcs, dpi, path, desc):
    """Background and raster panels, then the PDF panels as vectors, then the letters on top."""
    import matplotlib.pyplot as plt
    from pypdf import PdfReader, PdfWriter, Transformation

    def fig_pdf(fig, **kw):
        bio = io.BytesIO()
        fig.savefig(bio, format="pdf", dpi=dpi, **kw)
        plt.close(fig)
        bio.seek(0)
        return PdfReader(bio).pages[0]

    wr = PdfWriter()
    base = wr.add_page(fig_pdf(_figure(s, W, H, rects, srcs, dpi, "skip", False), facecolor=s["page"]["background"]))
    pt = 72 / 25.4
    for (x, y, w, h), src in zip(rects, srcs):
        if src.kind != "pdf":
            continue
        page = PdfWriter(clone_from=str(src.path)).pages[0]
        if int(page.get("/Rotate", 0) or 0) % 360:
            page.transfer_rotation_to_content()
        box = page.cropbox
        f = (w * pt) / float(box.width)
        tx = x * pt - float(box.left) * f
        ty = (H - y - h) * pt - float(box.bottom) * f
        base.merge_transformed_page(page, Transformation().scale(f, f).translate(tx, ty))
    if s["labels"]["show"] and any(p.get("label") for p in s["panels"]):
        base.merge_page(fig_pdf(_figure(s, W, H, [], [], dpi, "skip", True, background=False), transparent=True))
    wr.add_metadata({"/Creator": f"quattropak {__version__}", "/Subject": desc})
    with open(path, "wb") as fh:
        wr.write(fh)


def legend_text(s, srcs, rects, W, H) -> str:
    lines = [f"Figure assembled with quattropak {__version__}: {W:.0f} x {H:.1f} mm, {len(srcs)} panels."]
    for p, src, (x, y, w, h) in zip(s["panels"], srcs, rects):
        pct = 100 * w / src.natural_mm[0]
        extra = ""
        if src.kind == "raster":
            ppi = src.width_px / (w / 25.4)
            extra = f", {ppi:.0f} pixels per inch"
        else:
            extra = ", vector (PDF)"
        lines.append(f"{p.get('label') or '-'}: {src.path.name}, {w:.1f} x {h:.1f} mm, {pct:.0f} % of its own size{extra}.")
        # a panel rendered by quattropak: its methods text, in suppl/ beside it (or next to it, before 0.6)
        for leg in (src.path.parent / SUPPL_DIR / (src.path.stem + "_legend.txt"), src.path.with_name(src.path.stem + "_legend.txt")):
            if leg.exists():
                lines.append("   " + leg.read_text(encoding="utf-8").strip().replace("\n", "\n   "))
                break
    return "\n".join(lines) + "\n"


def load_layout(path) -> dict:
    s = json.loads(Path(path).read_text(encoding="utf-8"))
    return normalize(s)
