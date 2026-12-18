<p align="center"><img src="docs/quattropak_banner.png" alt="Quattropak" width="520"></p>

# Quattropak

Publication-ready figures from multiplex histology images, made reproducible. A sister project of [vollmilch](https://github.com/lennardostendorf/vollmilch).

![Quattropak workflow](docs/quattropak_workflow.png)

1. `quattropak compose` writes a **composer**: one HTML file, opened in any browser, with no server and no internet connection needed. In it you choose channels, colours and display ranges, an inset, single-channel panels, channel names, a scale bar and how cells are shown. The preview shows the figure at its printed proportions.
2. **Save figure.json** downloads every choice as a small JSON file, the *figure spec*.
3. `quattropak render figure.json` builds the figure from the full-resolution image as PDF, SVG, PNG or TIFF. The same spec always gives the same figure: keep it with the figure, put it in the paper's repository, or change one value and render again.
4. `quattropak batch figure.json ...` renders the same figure for many regions or images (see [Batch](#batch-one-spec-for-many-images-or-regions)).
5. Optionally, `quattropak assemble` arranges finished panels (these figures, plots from R or Python, any PNG, TIFF, JPG or PDF) into one whole figure, in the same way: an HTML page to arrange them, a saved layout, and `quattropak render` (see [Assembling a whole figure](#assembling-a-whole-figure)).

**Status: beta (0.7.0b1).** Please report problems and suggestions as GitHub issues.

## Install

Use **Python 3.11 or 3.12** (tested with 3.12). Install into a fresh environment, e.g. with conda/mamba:

```bash
mamba create -n quattropak python=3.12 -y && mamba activate quattropak
pip install "quattropak @ git+https://github.com/lennardostendorf/quattropak"
quattropak --version
```

**Using vollmilch already?** Install quattropak into the same environment; you do not need a second one:

```bash
mamba activate vollmilch
pip install "quattropak @ git+https://github.com/lennardostendorf/quattropak"
```

Both packages build on the same libraries (numpy, tifffile, zarr, shapely, pandas, OpenCV, …), so pip only adds what is missing. `vollmilch` and `quattropak` are then available side by side, and `quattropak compose --vollmilch vollmilch_out` reads vollmilch's results directly.

## Quick start

```bash
quattropak inspect data/slide.ome.tif --geojson data/regions.geojson   # channels, size, pixel size, region names

quattropak compose data/slide.ome.tif \
    --region data/regions.geojson --region-name Biopsy_1 \
    --inset data/regions.geojson --inset-name zoom \
    --channels DAPI,CD3,CD20,CD68 -o fig2_composer.html
# open fig2_composer.html, set everything up, click "Save figure.json"

quattropak render figure.json                            # -> figures/<file name>.pdf, notes in figures/suppl/
quattropak compose figure.json                           # open a saved spec again
```

**Images:** OME-TIFF (as written by vollmilch, QuPath or bfconvert), Akoya/PerkinElmer `.qptiff` (marker names from the page descriptions) and OME-Zarr: OME-NGFF 0.4 and 0.5, read with zarr-python ≥ 3 (no `ome-zarr` package needed), including bioformats2raw output (`slide.ome.zarr` opens series 0, `slide.ome.zarr/1` another series). Files with several images (OME-TIFF ROIs or scenes, bioformats2raw series): `quattropak inspect` lists them, `--series N` picks one (stored as `image.series` in the spec; with `--vollmilch` the sample's series is used). Pyramid levels are used for previews and downsampled panels.

Run the commands from your project folder: image paths are written into the spec relative to the folder you run `compose` in. `render` looks for them relative to that folder, then next to the spec, then under `--root`. It checks that the image it finds has the channels and size recorded in the spec.

**With vollmilch:** `quattropak compose --vollmilch vollmilch_out --sample Biopsy_1` takes the image, the region outline, the cell mask (`cell_labels.tif`) and the cell tables (`cells.parquet`, plus the Leiden clusters of every embedding) of that sample. Add gated populations with `--cells vollmilch_out/export/<gates>/classes.csv`. Cell types from vollmilch's `cell_labels` (e.g. annotated in Seurat) come along too: vollmilch writes them to `vollmilch_out/cell_labels.parquet`, and each label column is a category to colour by. If the labels CSV changed after vollmilch last wrote that file, quattropak warns; run `vollmilch report` (or `inspect`) again to update it.

## What a figure can contain

```
┌────────────┬────────┬────────────┬───────┬──────┬──────┐
│            │        │            │ DAPI  │      │      │
│ composite  │ inset  │ cells      │ CD3   │single│single│
│            │        │ (separate) │ CD20  ├──────┼──────┤
│      ─100µm│   ─10µm│            │ ■ T   │single│single│
└────────────┴────────┴────────────┴───────┴──────┴──────┘
  main panel  optional optional     names   single channels
                                    legend  (right or below)
```

- **Region**: the whole image, or one polygon of a QuPath GeoJSON (*File ▸ Export objects as GeoJSON*). The figure shows the polygon's bounding box. Pixels outside the polygon are blanked (on by default, as in vollmilch), and the outline can be drawn.
- **Channels**: any number, each with a display range from low to high (raw intensities; low shows as black, high as the full channel colour), a gamma (shown value = scaled value^gamma, so gamma < 1 brightens faint signal) and the name printed in the figure. Colours are mixed additively on black. Every panel uses the same display range for a channel. *Auto* sets low 0 and high = 95th percentile of the positive pixels for background-subtracted channels (mostly exact zeros, such as MELC). Other channels get the 1st and 99.5th percentile.
- **Inset**: drag a box on the main image in the composer, or give `--inset`. Shown beside the image (with connecting lines) or in a corner of it. Its pixels are the image's own: enlarged without smoothing, so the resolution is honest.
- **Single channels**: one panel per channel, in its colour or in grey, right of the image or below it, with its name. They show the whole image or the inset (zoomed-in single channels, as in an ROI row of a multiplex figure).
- **Single panels only**: leave out the main image for a figure that is just the grid of single-channel panels (for example all markers in grey, of the inset), across the full width. The first panel gets the scale bar unless you choose otherwise; the arrow legend, if any, sits beside the grid. The inset, cells panel and channel-name column belong to the main image and are left out with it.
- **Grey-only channels**: further channels shown only as grey single panels, not mixed into the coloured image, each with its own display range. Use them to show many markers of the same cells while keeping the merge readable.
- **Arrows** pointing at cells: placed by clicking on any image panel in the composer and stored in image coordinates, so each arrow appears at the same spot in the inset and in every single panel (and on the whole image, if wanted). Arrows come in groups, each with a colour and an optional legend label (e.g. one colour per cell type); the legend sits in the name column. Slim arrowheads (or arrows with a shaft) of a fixed printed size, with a thin dark edge so they stay visible on bright signal.
- **Channel names** in their colours: by default on the image in a corner of your choice (top left unless changed), on a black block that keeps them readable on any signal; or in a column beside the image (black, white or page colour). Optionally in bold. The names on the single panels sit in the same corner, on the same block.
- **Scale bar** on the main image, the inset (its own length) and optionally on the single channels (the first panel only, or every panel). 0 µm picks a round length of about a quarter of the panel. The length can be written on the bar or left off; the composer's information line below the preview and the legend file of every render give it either way.
- **Rotation** by 90° steps and mirroring.
- **Cells** (cellular mode), from a cell mask and/or cell tables. They start switched off even when a mask or tables are given; tick *show cells* (advanced settings) to draw them:
  - outlines of every cell,
  - cells coloured by a **cluster / category** column (Leiden, gated population, cell type, …). Every category has a colour and can be hidden. Cells without a value (e.g. not in the cell types file) form the category `NA`, grey by default, listed last; switch it off to hide those cells. A legend lists the shown categories. In a batch, every figure uses the same colours: categories the template does not know get colours it does not use yet.
  - cells coloured by a **marker intensity** or any numeric column, with a colour map (viridis, magma, …), a range and a colour bar,
  - drawn as filled cells (optionally outlined), outlines or dots (dots need only x/y columns, no mask),
  - on the main image (over the composite or on black) or as a separate panel beside it.

Each `render` also writes, into `suppl/` beside the figure, `<name>_legend.txt` (pixel size, region, channels with colours and display ranges, scale bar lengths, inset size and magnification: the facts a figure legend or methods section needs) and `<name>.spec.json`, the complete spec that was used. PNG and PDF also carry the spec in their metadata.

## Cell masks and tables

- **Mask**: a TIFF with one integer per cell (0 = background), such as Cellpose, Mesmer or vollmilch output. If it covers only part of the image, give the position of its top-left pixel with `--mask-offset X0,Y0`. vollmilch's `meta.json` next to the mask is read automatically.
- **Tables** (`--cells`, repeatable): CSV, TSV or Parquet, one row per cell, joined on the cell id: `object_id`, `label`, `cell_id` (vollmilch's `<sample>:<id>` is understood), or `--id-column`. Text columns become categories, numeric columns markers. When a column name appears in several tables, the later ones get the file name appended, e.g. `leiden (immune)`. `--sample` keeps one sample's rows of a multi-sample table.
- Dots without a mask use `x_px`/`y_px`, `x`/`y`, `X_centroid`/`Y_centroid` or `Centroid X px`/`Centroid Y px`, in image pixels.

## Output

```bash
quattropak render figure.json                            # formats from the spec, into figures/ next to the spec
quattropak render figure.json -o out/fig2.png            # one format, from the extension; notes in out/suppl/
quattropak render figure.json --format pdf,svg,png,tiff --dpi 600 --width-mm 180
quattropak render figure.json --panels                   # also every panel as a PNG, e.g. to rearrange in Illustrator
```

```
project/
├── figure.json
└── figures/
    ├── fig2.pdf                 only the figure files: pdf (the default), svg, png, tiff as chosen
    └── suppl/
        ├── fig2_legend.txt      methods text
        ├── fig2.spec.json       the spec that was used
        └── fig2_panels/         every panel as a PNG (with --panels)
```

- Formats: PDF only, unless the spec (the composer's *formats* boxes) or `--format` asks for more.
- A spec that already lies in `figures/` or `figures/suppl/`, such as a `.spec.json` written by a render, renders into that same `figures/` folder.

- Width in mm (85 / 120 / 180 are common journal column widths); the height follows from the layout.
- Images are read at the resolution the output needs (dpi × printed size), from a pyramid level when the file has one. A large region is therefore not loaded at full resolution. The resolution is never more than the image has.
- In PDF and SVG, text stays text (TrueType, editable) and lines and scale bars are vectors. The default font is Arial (falls back to Helvetica, Liberation Sans, DejaVu Sans), 7 pt.

## Batch: one spec for many images or regions

Set up one figure in the composer and save it; `quattropak batch` then renders the same figure, with the same channels, colours, display ranges and layout, for many regions or images:

```bash
quattropak batch figure.json --regions regions.geojson            # one figure per polygon, on the spec's image
quattropak batch figure.json --regions regions.geojson --region-names A1,B2
quattropak batch figure.json --regions regions/*.geojson         # several GeoJSONs: figures named after each file
quattropak batch figure.json --vollmilch vollmilch_out            # one figure per sample (--samples S1,S2 for some)
quattropak batch figure.json --vollmilch vollmilch_out --samples S1 --regions regions/*.geojson   # regions of S1, with its cells
# (a spec saved in vollmilch_out/ finds the folder itself: --samples S1 without --vollmilch)
# (tables the spec added with compose --cells, e.g. cell types, go to every sample: they need a cell_id or sample column)
quattropak batch figure.json --images a.ome.tif b.ome.tif         # one figure per image, of the whole image
quattropak batch figure.json --images *.ome.tif --regions "regions/{stem}.geojson"   # each image's own regions
quattropak batch figure.json items.csv                            # anything else: one row per figure
quattropak batch figure.json items.csv --dry-run                  # check every row and list the figures
quattropak batch figure.json items.csv --preview                  # look at every figure in one composer first
```

`items.csv` (or `.tsv`) has one row per figure; only `image` is needed:

```csv
name,image,series,region,inset,mask,mask_offset,cells,sample
core_A1,data/tma.ome.tif,,regions.geojson#A1,,masks/A1.tif,,tables/A1.parquet,
core_A2,data/tma.ome.tif,,regions.geojson#A2,"2400,1800,2600,2000",,,,
p7,data/p7.ome.tif,,full,,,,,
```

- `region`: `full` (or empty), a box `"x0,y0,x1,y1"` in image pixels (in quotes, because of the commas), `file.geojson#Name`, `file.geojson` for one figure per polygon, or a point `"x,y"`: a box of `--crop-size W,H` (in µm) centred there, so every crop shows the same area. Blanking and outline come from the spec.
- `inset`: a box or `file.geojson#Name`. A row without one has no inset, even if the spec has one.
- `mask`, `mask_offset`, `cells` (several tables separated by `;`), `sample`: the cell files of that image. On the spec's own image, the spec's cell files are used when the row gives none. Arrows stay only on the spec's own image.
- `name`: the file name; by default `<image>_<region>`, or just the region name when every row shows the same image.
- Every channel of the spec must be in each image (by name). `--rename CD3e=CD3,PanCK=panCK` uses another name where an image has one: the figure shows the image's CD3e as CD3.
- `<channel>.min`, `<channel>.max` (e.g. a column `CD3.max`): that channel's display range for this row only.
- A JSON list of objects with the same keys works too, and can give arrows per item (`"arrows": [{"x": .., "y": ..}]`); so does one file `{"template": "figure.json", "items": [...]}`, rendered with `quattropak batch batch.json`.

**Display ranges** are the spec's, the same for every figure, unless `--contrast` says otherwise:

| `--contrast` | display range of each figure | for |
|---|---|---|
| `fixed` (default) | the spec's | images of one run (CODEX, MELC): intensities can be compared |
| `auto` | from its own region, by the composer's *auto* rule | images whose intensities cannot be compared |
| `shared` | one range for all figures, by the *auto* rule on the pixels of all regions together | a common range without setting it by hand |
| `matched` | each image at the percentiles the spec's range has in the spec's own region | the look chosen in the composer, on images with other intensity scales |

`--contrast-channels DAPI` applies the mode to those channels only (e.g. a nuclear stain that varies between runs); the others stay fixed. The statistics come from each region read at up to 1000 px on its long side. Every row is also checked for channels that are largely saturated (more than 5 % of the region at or above the white point) or almost black, and those notes are listed with the row, in `fig3_batch.csv` (which also gives every figure's display ranges) and in the preview. A range set per image is described in that figure's legend file.

**Check first:** `quattropak batch figure.json items.csv --preview` renders nothing and writes `fig3_preview.html` next to the spec: the composer with the spec's settings and every figure of the batch, chosen in the list at the top (◀ ▶ step through them). Each figure shows its own image, region, inset and cells, at the width it will be rendered at; notes for a figure (for example, a cut region) appear below the preview. Changes to channels, display ranges, names and layout apply to every figure. *Save figure.json* then saves the spec again (with its own image and region), ready for `quattropak batch`. Only the spec's channels are embedded (`--preview-px`, default 600, sets the preview size), and *Draw inset* and *Place arrows* are switched off, since insets and arrows come from each row of the batch.

All figures of a batch are printed at the same scale (µm per mm), so they can be compared: the region that needs the most room gets the spec's width (or `--width-mm`), smaller regions get narrower figures, and an automatic scale bar gets one length for all. `--same-width` makes every figure as wide as the spec says instead.

```
figures/fig3/                    <spec basename>/ next to the spec, or -o DIR
├── fig3_core_A1.pdf
├── fig3_core_A2.pdf
├── fig3_batch.csv               every figure: status, image, region, width, files, notes, error
└── suppl/
    ├── fig3_core_A1_legend.txt
    └── fig3_core_A1.spec.json   a complete spec: render or open it in the composer on its own
```

With `--assemble`, the batch also writes `fig3_layout.json` and `fig3_layout.html` next to the spec: every figure of the batch in rows, in batch order, each at its printed size, so they keep their common scale (on a 180 mm page, or wider if a figure needs it; `--page-width-mm` sets the width, and then all figures are reduced by the same factor if needed). Arrange it in the assembler like any layout, then run `quattropak render fig3_layout.json`. Running the batch again keeps a layout you arranged, as long as it contains the same figures.

Every row is checked (files, channels, regions inside the image) before anything is rendered, and all problems are listed with their row. `--jobs 4` renders four figures at a time; `--skip-existing` leaves out figures whose files are there already. A figure that fails while rendering is noted in `fig3_batch.csv` and the others are still rendered (`--stop-on-error` stops instead); `--only core_A2` renders the named ones again. From Python:

```python
from quattropak import render_batch, expand_batch
results = render_batch("figure.json", "items.csv", assemble=True)   # [BatchResult(name, status, files, error, ...)]
specs = expand_batch("figure.json", [{"image": "slide.ome.tif", "region": "regions.geojson#A1"}])
```

## Assembling a whole figure

```bash
quattropak assemble figures/fig2a.pdf figures/fig2b.pdf plots/fig2c.pdf plots/fig2d.png -o fig2_assembly.html
# open fig2_assembly.html, arrange the panels, set the file name to fig2, click "Save layout.json"
quattropak render fig2_layout.json                       # -> figures/fig2.pdf next to the layout, notes in figures/suppl/
quattropak assemble fig2_layout.json                     # open a saved layout again
```

- Panels: PNG, JPG, TIFF (RGB, as rendered or exported, not raw multichannel images) and PDF (the first page). Give them in figure order: they are lettered A, B, C … in that order.
- At the start the panels are placed in rows, in that order, each row filling the page width with even gaps (`--width-mm`, default 180; `--gap-mm`, default 3). Rows aim at the row height under *Spacing* (default 60 mm); *Auto layout* arranges them again after a change, e.g. of the page width.
- Drag a panel to move it and the square at its corner to resize it; the proportions stay fixed. A moved panel snaps to the page edges and centre and to the other panels: aligned edges and centres, exactly one gap apart, the same height or width. A resized panel also snaps to its own size (100 %). Hold Alt to place freely; arrow keys nudge the selected panel. Dashed lines show what it snapped to. *Undo* (Ctrl+Z) steps back; *Reset* returns to the layout the page was made with (panel order, places, letters and settings) after asking, and *Undo* brings the changes back.
- The panel list shows each panel's printed size, its scale and, for pixel images, the resulting resolution (orange below 300 ppi). The letters can be edited, set by position (top left to bottom right) or in list order, styled `A`, `a`, `A.`, `(a)` …, in any font, size and colour. By default each letter sits above its panel and hangs a little to the left of the panel's edge (0.6 em), as most journals set them; *Auto layout* and snapping keep that much room at the left page edge. They can also go flush above the panel or onto it, and an x/y offset moves them further.
- Output: PDF panels stay vectors in the PDF, with their text, so a plot from R or matplotlib stays sharp and editable. In PNG, TIFF and SVG output they are drawn at the output resolution. Pixel images are placed with their own pixels (reduced to the output resolution when they have more). Each render also writes `suppl/<name>_legend.txt` with every panel's size and resolution, and the methods text of panels made by `quattropak render` (found in the `suppl/` folder beside each panel).
- The layout is a small JSON file (`kind: "assembly"`): page size, gap, letter style, and for every panel its file and its position and width in mm. A panel that was changed and re-rendered keeps its place, as long as its proportions do not change.

## The figure spec

A JSON file; see [`examples/figure.json`](examples/figure.json) for a complete one. You can edit it by hand: unset values take the defaults below, and `render` checks every value.

| key | content |
|---|---|
| `image` | `path`, plus `channels`, `shape`, `pixel_size_um` as recorded at compose time (checked at render time) |
| `region` | `type`: `full`, `bbox` (`bbox_px` = `[x0, y0, x1, y1]`) or `polygon` (`geometry` = GeoJSON, stored in the spec); `blank_outside`, `outline`, `outline_color`, `outline_width_pt` |
| `view` | `rotate` 0/90/180/270 (clockwise), `flip` |
| `channels` | list of `{name, label, color, min, max, gamma}`, in figure order |
| `extra_channels` | list of `{name, label, min, max, gamma}`: shown only as grey single panels, after the coloured channels' panels |
| `panels` | `main` (`false`: single-channel panels only); `singles`: `none`/`right`/`below`; `singles_view`: `main`/`inset`; `singles_merged` (panels for the coloured channels too); `singles_columns` (0 = auto); `singles_color`: `channel`/`gray`; `singles_names` |
| `labels` | `position`: a corner of the image (`top-left` (default), `top-right`, `bottom-left`, `bottom-right`), `right`/`left` (column beside the image) or `none`; older specs' `overlay` means `top-left`; `box` (default `true`: black block behind names on images, main and single panels); `bold` (channel names in bold) |
| `scalebar` | `show`, `length_um` (0 = auto), `position` (corner), `color`, `thickness_pt`, `text` (length written on the bar), `singles`: `false`/`"first"`/`true` |
| `inset` | `null` or `{bbox_px, placement: side or a corner, size, box_color, box_width_pt, connectors, scalebar_um}` |
| `arrows` | `null` or `{items: [{x, y, group, angle}], groups: [{label, color}], shape: head/arrow, size_pt, angle, outline_color, outline_pt, main, singles, legend}`. `x`, `y`: the tip, in full-resolution image pixels. `angle`: the direction the arrow points on the page, in degrees clockwise from "right" (135 = down-left); `arrows.angle` is the default for new arrows. Arrows are drawn on the inset and the single panels; on the whole image (and a separate cells panel) when there is no inset or `main` is true. Groups with a label and at least one arrow get a legend entry. |
| `cells` | `null` or `{mask: {path, offset_px}, tables, id_column, sample, color_by: none/cluster/marker, column, style: fill/outline/dots, palette, cmap, vmin, vmax, alpha, outline_color, outline_width_pt, boundaries, dot_size_pt, show_image, panel: overlay/separate, legend}` |
| `style` | `background` (page and gaps: `white`/`black`), `side_fill` (name column: `black`/`white`/`none`), `font`, `font_size_pt`, `gap_mm` |
| `output` | `basename`, `width_mm`, `dpi`, `formats` |

Paths in `image` and `cells` are file paths; everything else is in the spec itself, including the region outline, so a spec needs only the image (and cell files) to render.

## The composer

- Preview: every channel of the region, embedded in the HTML. By default its size follows a budget of 100 million pixels for all channels together (`--preview-budget`): a small region is embedded at full resolution, so an inset drawn in the composer is as sharp as the rendered figure; a larger one is reduced to fit, to at least 1000 px on the long side (and at most 6 million pixels per channel, to keep the composer quick). `--preview-px N` sets the long side instead, `--preview-px full` always embeds full resolution. Larger previews give a bigger file: about 2 bytes × pixels × channels before compression, much less for background-subtracted data.
- Display ranges: drag on a channel's histogram (left handle low, right handle high), use the sliders (square-root scale, for fine control of faint signal), or type values.
- An inset given with `--inset`, or present in a re-opened spec, is embedded at full resolution. One drawn in the composer is previewed from the embedded preview (full resolution for small regions, see above) until you save the spec and run `quattropak compose figure.json`.
- *Advanced settings* (at the top of the right-hand settings column) switches between the basic controls (channels and colours, single panels in channel colour, channel names, inset, scale bar, output) and all of them. Advanced settings stay in effect while hidden; a note lists the ones in use. The choice is remembered in the browser.
- With the main image hidden, *Draw inset* shows it again until the inset is drawn.
- Arrows: *Place arrows*, then click on a cell in any image panel. Drag away from the cell before releasing to aim the arrow (5° steps); a plain click uses the chosen direction. Shift-click an arrow to remove it, *Undo* removes the last one. The radio button in front of a group chooses the group new arrows go into.
- Channels: *Click to add to* puts a channel into the coloured image or into the grey panels; *→ grey* and *→ colour* move a channel between the two. *Add all as greyscale* adds every channel still on the list (only those matching the filter, if one is typed) as grey panels, switches the single panels on (below the image) and shows the advanced settings. The marker name at the top of each channel is a list: choosing another marker shows it in the same place and colour, with its own auto range (name and gamma reset as for a newly added channel).
- Settings are kept in the browser between visits (per image and region). *Reset* returns to the starting settings, *Load spec…* applies a saved spec to the same image.
- The preview places panels, text and lines with the same arithmetic as the renderer, and the same colour mixing (tests compare the two). Text widths are estimated, so the exact position of long labels may differ slightly.

## Development

```bash
git clone https://github.com/lennardostendorf/quattropak && cd quattropak
mamba env create -f environment.yml && mamba activate quattropak    # or, in the vollmilch env: pip install -e ".[test]"
pytest            # with deno or node installed, the composer's JavaScript is tested against the Python renderer
```

The logo and banner in `docs/` are drawn by `docs/make_logo.py`, the workflow diagram by `docs/make_workflow.py` (run them in `docs/`); `src/quattropak/assets/logo.svg` is the copy used in the composer.

## License

MIT
