"""Command line interface:

    quattropak inspect image.ome.tif [--geojson regions.geojson]   # also .qptiff, .ome.zarr
    quattropak compose image.ome.tif [--region r.geojson] [--inset i.geojson] [--mask m.tif] [--cells t.csv] -o figure.html
    quattropak compose figure.json                      # re-open a saved spec
    quattropak compose --vollmilch vollmilch_out --sample S
    quattropak render figure.json [-o figures/fig2] [--format pdf,png]   # -> figures/, figures/suppl/
    quattropak assemble fig2a.pdf fig2b.png fig2c.pdf [--width-mm 180]   # arrange finished panels
    quattropak render figure_layout.json                                  # the whole figure
"""
from __future__ import annotations

import argparse
import json
import logging
import sys
from pathlib import Path

from . import __version__

log = logging.getLogger("quattropak")


def _setup_logging(verbose=False):
    lg = logging.getLogger("quattropak")
    lg.setLevel(logging.DEBUG if verbose else logging.INFO)
    if not lg.handlers:
        h = logging.StreamHandler()
        h.setFormatter(logging.Formatter("%(asctime)s %(message)s", "%H:%M:%S"))
        lg.addHandler(h)


def cmd_inspect(a):
    from .geometry import read_geojson
    from .image import open_image

    img = open_image(a.image, series=a.series)
    d = img.describe()
    ser = img.series_list()
    print(f"{a.image}" + (f"  (series {a.series} of {len(ser)})" if len(ser) > 1 else ""))
    print(f"  {d['shape'][2]} x {d['shape'][1]} px, {d['shape'][0]} channels, {d['dtype']}, "
          f"pixel size {d['pixel_size_um'] or '?'} µm, pyramid levels: {len(img.levels)}")
    if d["pixel_size_um"]:
        print(f"  {d['shape'][2] * d['pixel_size_um']:.0f} x {d['shape'][1] * d['pixel_size_um']:.0f} µm")
    print("  channels: " + ", ".join(d["channels"]))
    if len(ser) > 1:
        print("  series (pick one with --series N):")
        for s in ser:
            desc = " ".join(x for x in (s["name"], " x ".join(f"{a}{n}" for a, n in zip(s["axes"], s["shape"]))) if x)
            print(f"    {s['index']}{'*' if s['index'] == a.series else ' '} {desc}")
    if a.geojson:
        for name, g in read_geojson(a.geojson):
            print(f"  region {name!r} ({g['type']})")
    img.close()


def _vollmilch(a):
    out = Path(a.vollmilch)
    if (out / "vollmilch_out").is_dir():
        out = out / "vollmilch_out"
    if not a.sample:
        samples = sorted(p.name for p in (out / "samples").iterdir() if (p / "meta.json").exists()) if (out / "samples").is_dir() else []
        sys.exit(f"--vollmilch needs --sample; samples in {out}: {', '.join(samples) or 'none'}")
    sd = out / "samples" / a.sample
    meta_p = sd / "meta.json"
    if not meta_p.exists():
        sys.exit(f"{meta_p} not found")
    meta = json.loads(meta_p.read_text())
    image = a.input or meta.get("image_path")
    if a.series is None and not a.input:
        a.series = int(meta.get("image_series") or 0)
    if not image or not Path(image).exists():
        sys.exit(f"image {image!r} from {meta_p} not found; give the image path as the first argument")
    if meta.get("geometry"):
        region = {"type": "polygon", "name": meta.get("name") or a.sample, "source": f"vollmilch:{a.sample}",
                  "geometry": meta["geometry"]}
    else:
        y0, y1, x0, x1 = meta["bbox"]
        region = {"type": "bbox", "name": meta.get("name") or a.sample, "bbox_px": [x0, y0, x1, y1]}
    mask = a.mask or (str(sd / "cell_labels.tif") if (sd / "cell_labels.tif").exists() else None)
    tables = list(a.cells or [])
    if (sd / "cells.parquet").exists():
        tables.insert(0, str(sd / "cells.parquet"))
    emb = out / "embeddings"
    if emb.is_dir():
        tables += [str(p) for p in sorted(emb.glob("*.parquet"))]
    return image, region, mask, tables


def cmd_compose(a):
    from .compose import build_composer
    from .image import image_stem
    from .spec import load_spec

    kw = dict(preview_px=a.preview_px, root=a.root)
    if a.input and a.input.lower().endswith(".json"):
        spec = load_spec(a.input)
        out = a.output or str(Path(a.input).with_suffix(".html"))
        build_composer(spec=spec, spec_path=a.input, out_path=out, **kw)
        return
    region = None
    if a.vollmilch:
        image, region, mask, tables = _vollmilch(a)
    else:
        if not a.input:
            sys.exit("give an image (.ome.tif, .qptiff, .ome.zarr), a saved figure.json, or --vollmilch")
        image, mask, tables = a.input, a.mask, list(a.cells or [])
    offset = tuple(int(v) for v in a.mask_offset.split(",")) if a.mask_offset else None
    chans = [c.strip() for c in a.channels.split(",")] if a.channels else None
    series = a.series or 0
    stem = image_stem(image, series)
    out = a.output or f"{stem}_composer.html"
    build_composer(image_path=image, out_path=out, region=region, region_geojson=a.region, region_name=a.region_name,
                   inset_geojson=a.inset, inset_name=a.inset_name, mask_path=mask, mask_offset=offset,
                   tables=tables, id_column=a.id_column, sample=a.sample, channels=chans, series=series, **kw)


def _fmt(f: str) -> str:
    f = f.strip().lower().lstrip(".")
    return "tiff" if f == "tif" else f


def _is_assembly(path) -> bool:
    try:
        return json.loads(Path(path).read_text(encoding="utf-8")).get("kind") == "assembly"
    except (OSError, ValueError, AttributeError):
        return False


def cmd_assemble(a):
    from .assemble import build_assembler, load_layout

    files = list(a.panels)
    if len(files) == 1 and files[0].lower().endswith(".json"):
        if not _is_assembly(files[0]):
            raise ValueError(f"{files[0]} is a figure spec, not an assembly layout: open it with `quattropak compose`")
        out = a.output or str(Path(files[0]).with_suffix(".html"))
        build_assembler(spec=load_layout(files[0]), spec_path=files[0], root=a.root, out_path=out, preview_px=a.preview_px)
        return
    bad = [f for f in files if f.lower().endswith(".json")]
    if bad:
        raise ValueError(f"give the rendered files of a figure spec (PDF / PNG), not the spec: {', '.join(bad)}")
    build_assembler(paths=files, out_path=a.output or "assembly.html", width_mm=a.width_mm, gap_mm=a.gap_mm,
                    preview_px=a.preview_px)


def cmd_render(a):
    from .render import render
    from .spec import figure_base, load_spec, suppl_path

    if _is_assembly(a.spec):
        return _render_assembly(a)
    spec = load_spec(a.spec)
    if a.dpi:
        spec["output"]["dpi"] = a.dpi
    if a.width_mm:
        spec["output"]["width_mm"] = a.width_mm
    fmts = [_fmt(f) for f in a.format.split(",")] if a.format else None
    out = a.output
    if out:
        o = Path(out)
        if o.suffix.lower() in (".pdf", ".svg", ".png", ".tif", ".tiff"):
            fmts = fmts or [_fmt(o.suffix)]
            out = str(o.with_suffix(""))
    out = Path(out) if out else figure_base(spec["output"]["basename"], a.spec)
    panels = suppl_path(out, "_panels") if a.panels else None
    files = render(spec, out_base=out, spec_path=a.spec, root=a.root, formats=fmts, panels_dir=panels)
    for f in files:
        print(f)


def _render_assembly(a):
    from .assemble import load_layout, render_assembly

    if a.panels:
        raise ValueError("--panels is for figure specs, not assembly layouts")
    spec = load_layout(a.spec)
    if a.dpi:
        spec["output"]["dpi"] = a.dpi
    if a.width_mm:
        raise ValueError("--width-mm does not apply to an assembly layout: change the page width in the assembler")
    fmts = [_fmt(f) for f in a.format.split(",")] if a.format else None
    out = a.output
    if out and Path(out).suffix.lower() in (".pdf", ".svg", ".png", ".tif", ".tiff"):
        fmts = fmts or [_fmt(Path(out).suffix)]
        out = str(Path(out).with_suffix(""))
    for f in render_assembly(spec, out_base=out, spec_path=a.spec, root=a.root, formats=fmts):
        print(f)


def main(argv=None):
    ap = argparse.ArgumentParser(prog="quattropak", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--version", action="version", version=f"quattropak {__version__}")
    ap.add_argument("-v", "--verbose", action="store_true")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("inspect", help="channels, size and pixel size of an image (and region names of a GeoJSON)")
    p.add_argument("image")
    p.add_argument("--series", type=int, default=0, help="image of a multi-image file (OME-TIFF ROIs/scenes, bioformats2raw series)")
    p.add_argument("--geojson")
    p.set_defaults(func=cmd_inspect)

    p = sub.add_parser("compose", help="write the interactive composer (HTML) for an image or a saved spec")
    p.add_argument("input", nargs="?", help="image (.ome.tif, .qptiff, .ome.zarr) or a saved figure spec (.json)")
    p.add_argument("-o", "--output", help="HTML file to write (default: <image>_composer.html)")
    p.add_argument("--series", type=int, default=None,
                   help="image of a multi-image file (OME-TIFF ROIs/scenes, bioformats2raw series); default 0, "
                        "with --vollmilch the sample's series")
    p.add_argument("--region", help="GeoJSON (QuPath annotations): the region to show")
    p.add_argument("--region-name", help="which annotation of --region (default: the first)")
    p.add_argument("--inset", help="GeoJSON: region for the zoomed-in inset (it can also be drawn in the composer)")
    p.add_argument("--inset-name", help="which annotation of --inset (default: the first)")
    p.add_argument("--mask", help="cell label image (TIFF, one integer per cell)")
    p.add_argument("--mask-offset", help="X0,Y0: image position of the mask's top-left pixel, if it covers only part of the image")
    p.add_argument("--cells", action="append", help="cell table (CSV, TSV, Parquet) with clusters / marker intensities; repeatable")
    p.add_argument("--id-column", help="cell id column of the tables (default: object_id, label, cell_id, ...)")
    p.add_argument("--sample", help="keep only this sample's rows (tables with a sample column; --vollmilch sample)")
    p.add_argument("--channels", help="comma-separated channels to start with (default: nuclear stain + 2)")
    p.add_argument("--vollmilch", metavar="OUT_DIR", help="vollmilch output folder: image, region, mask and cell tables of --sample")
    p.add_argument("--preview-px", type=int, default=1000, help="long side of the preview in the composer (default 1000)")
    p.add_argument("--root", help="folder to find relative paths of a spec in")
    p.set_defaults(func=cmd_compose)

    p = sub.add_parser("assemble", help="write the assembler (HTML) that arranges finished panels into one figure")
    p.add_argument("panels", nargs="+", help="panel files in figure order (PNG, JPG, TIFF, PDF), or a saved layout (.json)")
    p.add_argument("-o", "--output", help="HTML file to write (default: assembly.html, or <layout>.html)")
    p.add_argument("--width-mm", type=float, help="page width (default 180)")
    p.add_argument("--gap-mm", type=float, help="space between panels (default 3)")
    p.add_argument("--preview-px", type=int, default=1000, help="long side of each panel's preview (default 1000)")
    p.add_argument("--root", help="folder to find relative paths of a layout in")
    p.set_defaults(func=cmd_assemble)

    p = sub.add_parser("render", help="render a figure spec or an assembly layout to PDF / SVG / PNG / TIFF")
    p.add_argument("spec")
    p.add_argument("-o", "--output", help="output path without extension (default: figures/<basename> next to the spec); "
                                          "the legend text and the spec used go into suppl/ beside the figure")
    p.add_argument("--format", help="comma-separated: pdf,svg,png,tiff (default: from the spec, pdf when not set)")
    p.add_argument("--dpi", type=int)
    p.add_argument("--width-mm", type=float)
    p.add_argument("--panels", action="store_true", help="also save every panel as a PNG at its rendered resolution (in suppl/)")
    p.add_argument("--root", help="folder to find relative paths of the spec in")
    p.set_defaults(func=cmd_render)

    a = ap.parse_args(argv)
    _setup_logging(a.verbose)
    try:
        a.func(a)
    except (FileNotFoundError, KeyError, ValueError) as e:
        if a.verbose:
            raise
        msg = e.args[0] if isinstance(e, KeyError) and e.args else e
        sys.exit(f"quattropak: {msg}")


if __name__ == "__main__":
    main()
