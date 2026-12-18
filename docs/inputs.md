# Inputs: images, cells and vollmilch

Quattropak reads the image itself, and optionally a cell mask and cell tables, or all of these at once from a vollmilch output folder.

## Images

OME-TIFF (as written by vollmilch, QuPath or bfconvert), Akoya/PerkinElmer `.qptiff` (marker names from the page descriptions) and OME-Zarr: OME-NGFF 0.4 and 0.5, read with zarr-python ≥ 3 (no `ome-zarr` package needed), including bioformats2raw output (`slide.ome.zarr` opens series 0, `slide.ome.zarr/1` another series). Files with several images (OME-TIFF ROIs or scenes, bioformats2raw series): `quattropak inspect` lists them, `--series N` picks one (stored as `image.series` in the spec; with `--vollmilch` the sample's series is used). Pyramid levels are used for previews and downsampled panels.

## Paths

Run the commands from your project folder: image paths are written into the spec relative to the folder you run `compose` in. `render` looks for them relative to that folder, then next to the spec, then under `--root`. It checks that the image it finds has the channels and size recorded in the spec.

## Cell masks and tables

- **Mask**: a TIFF with one integer per cell (0 = background), such as Cellpose, Mesmer or vollmilch output. If it covers only part of the image, give the position of its top-left pixel with `--mask-offset X0,Y0`. vollmilch's `meta.json` next to the mask is read automatically.
- **Tables** (`--cells`, repeatable): CSV, TSV or Parquet, one row per cell, joined on the cell id: `object_id`, `label`, `cell_id` (vollmilch's `<sample>:<id>` is understood), or `--id-column`. Text columns become categories, numeric columns markers. When a column name appears in several tables, the later ones get the file name appended, e.g. `leiden (immune)`. `--sample` keeps one sample's rows of a multi-sample table.
- Dots without a mask use `x_px`/`y_px`, `x`/`y`, `X_centroid`/`Y_centroid` or `Centroid X px`/`Centroid Y px`, in image pixels.

## With vollmilch

`quattropak compose --vollmilch vollmilch_out --sample Biopsy_1` takes the image, the region outline, the cell mask (`cell_labels.tif`) and the cell tables (`cells.parquet`, plus the Leiden clusters of every embedding) of that sample. Add gated populations with `--cells vollmilch_out/export/<gates>/classes.csv`. Cell types from vollmilch's `cell_labels` (e.g. annotated in Seurat) come along too: vollmilch writes them to `vollmilch_out/cell_labels.parquet`, and each label column is a category to colour by. If the labels CSV changed after vollmilch last wrote that file, quattropak warns; run `vollmilch report` (or `inspect`) again to update it.

---

Next: [What a figure can contain](figure.md) · [All pages](index.md)
