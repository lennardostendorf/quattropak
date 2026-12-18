# Command reference

Every command and option, generated from `quattropak --help` by `docs/make_commands.py`. `quattropak <command> --help` shows the same in the terminal. `quattropak -v <command>` (before the command) logs debug messages and shows the full error.

[`inspect`](#inspect) · [`compose`](#compose) · [`assemble`](#assemble) · [`render`](#render) · [`batch`](#batch)

## inspect

Channels, size and pixel size of an image (and region names of a GeoJSON).

More: [Inputs](inputs.md)

```
quattropak inspect image [--series SERIES] [--geojson GEOJSON]
```

| argument | what |
|---|---|
| `image` | image (.ome.tif, .qptiff, .ome.zarr) |
| `--series` | image of a multi-image file (OME-TIFF ROIs/scenes, bioformats2raw series); default 0 |
| `--geojson` | GeoJSON (QuPath annotations): list its region names |

## compose

Write the interactive composer (HTML) for an image or a saved spec.

More: [The composer](composer.md)

```
quattropak compose [input] [--output OUTPUT] [--series SERIES] [--region REGION] [--region-name REGION_NAME] [--inset INSET] [--inset-name INSET_NAME] [--mask MASK] [--mask-offset MASK_OFFSET] [--cells CELLS] [--id-column ID_COLUMN] [--sample SAMPLE] [--channels CHANNELS] [--vollmilch OUT_DIR] [--preview-px PREVIEW_PX] [--preview-budget MPX] [--root ROOT]
```

| argument | what |
|---|---|
| `input` | image (.ome.tif, .qptiff, .ome.zarr) or a saved figure spec (.json) |
| `-o, --output` | HTML file to write (default: &lt;image&gt;_composer.html) |
| `--series` | image of a multi-image file (OME-TIFF ROIs/scenes, bioformats2raw series); default 0, with --vollmilch the sample's series |
| `--region` | GeoJSON (QuPath annotations): the region to show (with --vollmilch: instead of the sample's own region) |
| `--region-name` | which annotation of --region (default: the first) |
| `--inset` | GeoJSON: region for the zoomed-in inset (it can also be drawn in the composer) |
| `--inset-name` | which annotation of --inset (default: the first) |
| `--mask` | cell label image (TIFF, one integer per cell) |
| `--mask-offset` | X0,Y0: image position of the mask's top-left pixel, if it covers only part of the image |
| `--cells` | cell table (CSV, TSV, Parquet) with clusters / marker intensities; repeatable |
| `--id-column` | cell id column of the tables (default: object_id, label, cell_id, ...) |
| `--sample` | keep only this sample's rows (tables with a sample column; --vollmilch sample) |
| `--channels` | comma-separated channels to start with (default: nuclear stain + 2) |
| `--vollmilch` | vollmilch output folder: image, region, mask and cell tables of --sample |
| `--preview-px` | long side of the preview in the composer, or 'full' for full resolution (default: from --preview-budget) |
| `--preview-budget` | without --preview-px: million pixels of all channels of the preview together (default 100). A region that fits is embedded at full resolution, a larger one reduced to fit (at least 1000 px on the long side) |
| `--root` | folder to find relative paths of a spec in |

## assemble

Write the assembler (HTML) that arranges finished panels into one figure.

More: [Assembling a whole figure](assembly.md)

```
quattropak assemble panels ... [--output OUTPUT] [--width-mm WIDTH_MM] [--gap-mm GAP_MM] [--preview-px PREVIEW_PX] [--root ROOT]
```

| argument | what |
|---|---|
| `panels` | panel files in figure order (PNG, JPG, TIFF, PDF), or a saved layout (.json) |
| `-o, --output` | HTML file to write (default: assembly.html, or &lt;layout&gt;.html) |
| `--width-mm` | page width (default 180) |
| `--gap-mm` | space between panels (default 3) |
| `--preview-px` | long side of each panel's preview (default 1000) |
| `--root` | folder to find relative paths of a layout in |

## render

Render a figure spec or an assembly layout to PDF / SVG / PNG / TIFF.

More: [Rendering and output](output.md)

```
quattropak render spec [--output OUTPUT] [--format FORMAT] [--dpi DPI] [--width-mm WIDTH_MM] [--panels] [--root ROOT]
```

| argument | what |
|---|---|
| `spec` | figure spec (figure.json) or assembly layout (layout.json) |
| `-o, --output` | output path without extension (default: figures/&lt;basename&gt; next to the spec); the legend text and the spec used go into suppl/ beside the figure |
| `--format` | comma-separated: pdf,svg,png,tiff (default: from the spec, pdf when not set) |
| `--dpi` | resolution of PNG / TIFF and of the images in PDF / SVG (default: from the spec) |
| `--width-mm` | figure width (default: from the spec) |
| `--panels` | also save every panel as a PNG at its rendered resolution (in suppl/) |
| `--root` | folder to find relative paths of the spec in |

## batch

Render one figure spec for many images and/or regions.

More: [Batch](batch.md)

```
quattropak batch spec [items] [--images IMAGE] [--regions GEOJSON] [--region-names REGION_NAMES] [--vollmilch OUT_DIR] [--samples SAMPLES] [--output OUTPUT] [--format FORMAT] [--dpi DPI] [--width-mm WIDTH_MM] [--contrast fixed|auto|shared|matched] [--contrast-channels CONTRAST_CHANNELS] [--rename IMAGE=SPEC,...] [--crop-size W,H] [--jobs JOBS] [--skip-existing] [--same-width] [--only ONLY] [--dry-run] [--stop-on-error] [--assemble] [--preview] [--preview-px PREVIEW_PX] [--page-width-mm PAGE_WIDTH_MM] [--root ROOT]
```

| argument | what |
|---|---|
| `spec` | figure spec saved in the composer (the template), or a batch JSON with template and items |
| `items` | CSV / TSV / JSON, one figure per row: name, image, series, region, inset, mask, mask_offset, cells, sample, &lt;channel&gt;.min, &lt;channel&gt;.max |
| `--images` | one figure per image, of the whole image (with --regions: of each polygon on each image) |
| `--regions` | one figure per polygon of these GeoJSONs (one or several files), on the template's image, on each of --images or on each sample of --vollmilch; {stem} in the path is each image's name |
| `--region-names` | comma-separated: only these polygons of --regions |
| `--vollmilch` | one figure per sample of this vollmilch output folder (with --regions: one per region of each sample) |
| `--samples` | comma-separated samples of --vollmilch (default: all); without --vollmilch, of the vollmilch output folder the spec is saved in (or next to) |
| `-o, --output` | folder for the figures (default: figures/&lt;basename&gt;/ next to the spec) |
| `--format` | comma-separated: pdf,svg,png,tiff (default: from the spec) |
| `--dpi` | resolution (default: from the spec) |
| `--width-mm` | width of the widest figure (default: from the spec) |
| `--contrast` | display ranges: fixed (the spec's, default), auto (per image, from its region), shared (one range from all regions together), matched (per image, at the percentiles the spec's range has in its own region) |
| `--contrast-channels` | comma-separated: the channels --contrast applies to (default all) |
| `--rename` | channels named differently in some images, e.g. CD3e=CD3 (comma-separated pairs) |
| `--crop-size` | size in µm of the box around regions given as a point x,y |
| `--jobs` | figures rendered at the same time (default 1) |
| `--skip-existing` | leave out figures whose files are there already |
| `--same-width` | every figure as wide as the spec says (default: the same scale, µm per mm, for all figures) |
| `--only` | comma-separated item names: render only these (e.g. the failed ones) |
| `--dry-run` | check every item and list the figures, render nothing |
| `--stop-on-error` | stop at the first figure that fails |
| `--assemble` | also write &lt;basename&gt;_layout.json and its assembler page: every figure in rows at its printed size, to arrange and render as one figure |
| `--preview` | render nothing; write &lt;basename&gt;_preview.html, a composer that steps through every figure of the batch with the spec's settings, to check and adjust them |
| `--preview-px` | long side of each figure's preview (default 600) |
| `--page-width-mm` | page width of --assemble (default 180, or wider if a figure needs it) |
| `--root` | folder to find relative paths in |

---

Previous: [The figure spec](spec.md) · Next: [Development](development.md) · [All pages](index.md)
