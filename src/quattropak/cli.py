"""Command line interface:

    quattropak inspect image.ome.tif [--geojson regions.geojson]   # also .qptiff, .ome.zarr
    quattropak compose image.ome.tif [--region r.geojson] [--inset i.geojson] [--mask m.tif] [--cells t.csv] -o figure.html
    quattropak compose figure.json                      # re-open a saved spec
    quattropak compose --vollmilch vollmilch_out --sample S
    quattropak render figure.json [-o figures/fig2] [--format pdf,png]   # -> figures/, figures/suppl/
    quattropak assemble fig2a.pdf fig2b.png fig2c.pdf [--width-mm 180]   # arrange finished panels
    quattropak render figure_layout.json                                  # the whole figure
    quattropak batch figure.json items.csv               # one figure per row: image, region, inset, cells
    quattropak batch figure.json --regions regions.geojson               # every region of the template's image
    quattropak batch figure.json --regions regions/*.geojson             # several GeoJSONs in one batch
    quattropak batch figure.json --vollmilch vollmilch_out               # every vollmilch sample
    quattropak batch figure.json --vollmilch vollmilch_out --samples S --regions regions/*.geojson  # regions of S
    quattropak batch figure.json items.csv --preview     # check every figure in one composer first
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
    from .vollmilch import list_samples, vollmilch_dir, vollmilch_sample

    if not a.sample:
        sys.exit(f"--vollmilch needs --sample; samples in {vollmilch_dir(a.vollmilch)}: "
                 f"{', '.join(list_samples(a.vollmilch)) or 'none'}")
    try:
        v = vollmilch_sample(a.vollmilch, a.sample, a.cells or (), image=a.input, series=a.series)
    except FileNotFoundError as e:
        sys.exit(str(e))
    a.series = v["series"]
    return v["image"], v["region"], a.mask or v["mask"], v["tables"]


def _preview_px(v: str):
    if v.strip().lower() == "full":
        return "full"
    n = int(v)
    if n < 1:
        raise argparse.ArgumentTypeError("--preview-px must be a positive number or 'full'")
    return n


def cmd_compose(a):
    from .compose import build_composer
    from .image import image_stem
    from .spec import load_spec

    kw = dict(preview_px=a.preview_px, preview_budget=a.preview_budget, root=a.root)
    if a.input and a.input.lower().endswith(".json"):
        spec = load_spec(a.input)
        out = a.output or str(Path(a.input).with_suffix(".html"))
        build_composer(spec=spec, spec_path=a.input, out_path=out, **kw)
        return
    region = None
    if a.vollmilch:
        image, region, mask, tables = _vollmilch(a)
        if a.region:  # --region wins over the sample's own region (its outline from meta.json)
            log.info("region from %s instead of sample %s's own region", Path(a.region).name, a.sample)
            region = None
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


def cmd_batch(a):
    from .batch import build_batch_preview, images_items, regions_items, render_batch, vollmilch_items
    from .spec import load_spec

    if a.items and (a.regions or a.images or a.vollmilch) or a.images and a.vollmilch:
        raise ValueError("give the items in one way: a CSV / JSON file, --images and/or --regions, or --vollmilch "
                         "(with --regions: those regions on each sample)")
    if a.samples and not a.vollmilch and not a.items and not a.images:
        from .vollmilch import list_samples
        here = Path(a.spec).resolve().parent   # a spec saved in (or next to) the vollmilch output folder
        if list_samples(here):
            a.vollmilch = str(here)
    if a.samples and not a.vollmilch:
        raise ValueError("--samples goes with --vollmilch OUT_DIR, e.g. --vollmilch vollmilch_out --samples region_1 "
                         "(--regions alone puts the regions on the template's image, with the template's cells)")
    if a.region_names and not a.regions:
        raise ValueError("--region-names goes with --regions")
    names = lambda v: [x.strip() for x in v.split(",") if x.strip()] if v else None  # noqa: E731
    items = a.items
    samples = None
    if a.vollmilch:
        smp = names(a.samples)
        samples = vollmilch_items(a.vollmilch, None if smp in (None, ["all"]) else smp)
    if a.regions:
        items = regions_items(load_spec(a.spec), a.regions, names(a.region_names), a.spec, a.root, images=a.images,
                              on=samples)
    elif a.images:
        items = images_items(a.images)
    elif samples:
        items = samples
    if a.page_width_mm and not a.assemble:
        raise ValueError("--page-width-mm goes with --assemble")
    rename = {}
    for pair in names(a.rename) or []:
        old, sep, new = pair.partition("=")
        if not sep or not old.strip() or not new.strip():
            raise ValueError(f"--rename {pair!r}: give NAME_IN_IMAGE=NAME_IN_SPEC, e.g. CD3e=CD3")
        rename[old.strip()] = new.strip()
    crop = None
    if a.crop_size:
        try:
            crop = tuple(float(v) for v in a.crop_size.replace("x", ",").split(","))
        except ValueError:
            crop = ()
        if len(crop) != 2 or min(crop) <= 0:
            raise ValueError(f"--crop-size {a.crop_size!r}: give W,H in µm, e.g. 200,150")
    extra = dict(rename=rename or None, crop_um=crop)
    if a.preview:
        if a.assemble or a.only or a.dry_run or a.skip_existing:
            raise ValueError("--preview renders nothing: leave out --assemble, --only, --skip-existing and --dry-run")
        build_batch_preview(a.spec, items, root=a.root, preview_px=a.preview_px, same_scale=not a.same_width,
                            width_mm=a.width_mm, dpi=a.dpi, contrast=a.contrast,
                            contrast_channels=names(a.contrast_channels), **extra)
        return
    fmts = [_fmt(f) for f in a.format.split(",")] if a.format else None
    res = render_batch(a.spec, items, out_dir=a.output, root=a.root, formats=fmts, dpi=a.dpi, width_mm=a.width_mm,
                       same_scale=not a.same_width, only=names(a.only), stop_on_error=a.stop_on_error,
                       dry_run=a.dry_run, assemble=a.assemble, page_width_mm=a.page_width_mm,
                       contrast=a.contrast, contrast_channels=names(a.contrast_channels), jobs=a.jobs,
                       skip_existing=a.skip_existing, **extra)
    if a.dry_run:
        w = max(len(r.name) for r in res)
        for r in res:
            print(f"{r.name:<{w}}  {r.image}  {r.region}  {r.width_mm:g} mm  {r.limits}"
                  + "".join(f"\n    {n}" for n in r.notes))
        print(f"{len(res)} figures checked, nothing rendered")
        return
    failed = [r for r in res if r.status == "failed"]
    if failed:
        sys.exit(f"quattropak: {len(failed)} of {len(res)} figures failed: {', '.join(r.name for r in failed)} "
                 f"(re-run them with --only)")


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


def build_parser():
    """The command-line parser (docs/make_commands.py writes docs/commands.md from it)."""
    ap = argparse.ArgumentParser(prog="quattropak", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--version", action="version", version=f"quattropak {__version__}")
    ap.add_argument("-v", "--verbose", action="store_true", help="debug log; show the full error")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("inspect", help="channels, size and pixel size of an image (and region names of a GeoJSON)")
    p.add_argument("image", help="image (.ome.tif, .qptiff, .ome.zarr)")
    p.add_argument("--series", type=int, default=0, help="image of a multi-image file (OME-TIFF ROIs/scenes, bioformats2raw series)")
    p.add_argument("--geojson", help="GeoJSON (QuPath annotations): list its region names")
    p.set_defaults(func=cmd_inspect)

    p = sub.add_parser("compose", help="write the interactive composer (HTML) for an image or a saved spec")
    p.add_argument("input", nargs="?", help="image (.ome.tif, .qptiff, .ome.zarr) or a saved figure spec (.json)")
    p.add_argument("-o", "--output", help="HTML file to write (default: <image>_composer.html)")
    p.add_argument("--series", type=int, default=None,
                   help="image of a multi-image file (OME-TIFF ROIs/scenes, bioformats2raw series); default 0, "
                        "with --vollmilch the sample's series")
    p.add_argument("--region", help="GeoJSON (QuPath annotations): the region to show (with --vollmilch: instead of "
                   "the sample's own region)")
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
    p.add_argument("--preview-px", type=_preview_px, help="long side of the preview in the composer, or 'full' for full "
                   "resolution (default: from --preview-budget)")
    p.add_argument("--preview-budget", type=float, default=100, metavar="MPX",
                   help="without --preview-px: million pixels of all channels of the preview together (default 100). "
                        "A region that fits is embedded at full resolution, a larger one reduced to fit (at least "
                        "1000 px on the long side)")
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
    p.add_argument("spec", help="figure spec (figure.json) or assembly layout (layout.json)")
    p.add_argument("-o", "--output", help="output path without extension (default: figures/<basename> next to the spec); "
                                          "the legend text and the spec used go into suppl/ beside the figure")
    p.add_argument("--format", help="comma-separated: pdf,svg,png,tiff (default: from the spec, pdf when not set)")
    p.add_argument("--dpi", type=int, help="resolution of PNG / TIFF and of the images in PDF / SVG (default: from the spec)")
    p.add_argument("--width-mm", type=float, help="figure width (default: from the spec)")
    p.add_argument("--panels", action="store_true", help="also save every panel as a PNG at its rendered resolution (in suppl/)")
    p.add_argument("--root", help="folder to find relative paths of the spec in")
    p.set_defaults(func=cmd_render)

    p = sub.add_parser("batch", help="render one figure spec for many images and/or regions")
    p.add_argument("spec", help="figure spec saved in the composer (the template), or a batch JSON with template and items")
    p.add_argument("items", nargs="?", help="CSV / TSV / JSON, one figure per row: name, image, series, region, inset, "
                                            "mask, mask_offset, cells, sample, <channel>.min, <channel>.max")
    p.add_argument("--images", nargs="+", metavar="IMAGE", help="one figure per image, of the whole image (with --regions: "
                                                                "of each polygon on each image)")
    p.add_argument("--regions", nargs="+", metavar="GEOJSON",
                   help="one figure per polygon of these GeoJSONs (one or several files), on the template's image, "
                        "on each of --images or on each sample of --vollmilch; {stem} in the path is each image's name")
    p.add_argument("--region-names", help="comma-separated: only these polygons of --regions")
    p.add_argument("--vollmilch", metavar="OUT_DIR", help="one figure per sample of this vollmilch output folder "
                                                         "(with --regions: one per region of each sample)")
    p.add_argument("--samples", help="comma-separated samples of --vollmilch (default: all); without --vollmilch, of the "
                                           "vollmilch output folder the spec is saved in (or next to)")
    p.add_argument("-o", "--output", help="folder for the figures (default: figures/<basename>/ next to the spec)")
    p.add_argument("--format", help="comma-separated: pdf,svg,png,tiff (default: from the spec)")
    p.add_argument("--dpi", type=int, help="resolution (default: from the spec)")
    p.add_argument("--width-mm", type=float, help="width of the widest figure (default: from the spec)")
    p.add_argument("--contrast", choices=("fixed", "auto", "shared", "matched"), default="fixed",
                   help="display ranges: fixed (the spec's, default), auto (per image, from its region), shared "
                        "(one range from all regions together), matched (per image, at the percentiles the spec's "
                        "range has in its own region)")
    p.add_argument("--contrast-channels", help="comma-separated: the channels --contrast applies to (default all)")
    p.add_argument("--rename", metavar="IMAGE=SPEC,...",
                   help="channels named differently in some images, e.g. CD3e=CD3 (comma-separated pairs)")
    p.add_argument("--crop-size", metavar="W,H", help="size in µm of the box around regions given as a point x,y")
    p.add_argument("--jobs", type=int, default=1, help="figures rendered at the same time (default 1)")
    p.add_argument("--skip-existing", action="store_true", help="leave out figures whose files are there already")
    p.add_argument("--same-width", action="store_true",
                   help="every figure as wide as the spec says (default: the same scale, µm per mm, for all figures)")
    p.add_argument("--only", help="comma-separated item names: render only these (e.g. the failed ones)")
    p.add_argument("--dry-run", action="store_true", help="check every item and list the figures, render nothing")
    p.add_argument("--stop-on-error", action="store_true", help="stop at the first figure that fails")
    p.add_argument("--assemble", action="store_true",
                   help="also write <basename>_layout.json and its assembler page: every figure in rows at its "
                        "printed size, to arrange and render as one figure")
    p.add_argument("--preview", action="store_true",
                   help="render nothing; write <basename>_preview.html, a composer that steps through every figure "
                        "of the batch with the spec's settings, to check and adjust them")
    p.add_argument("--preview-px", type=int, default=600, help="long side of each figure's preview (default 600)")
    p.add_argument("--page-width-mm", type=float,
                   help="page width of --assemble (default 180, or wider if a figure needs it)")
    p.add_argument("--root", help="folder to find relative paths in")
    p.set_defaults(func=cmd_batch)
    return ap


def main(argv=None):
    a = build_parser().parse_args(argv)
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
