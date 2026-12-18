# Batch: one spec for many images or regions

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

## The items file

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

## Display ranges

Display ranges are the spec's, the same for every figure, unless `--contrast` says otherwise:

| `--contrast` | display range of each figure | for |
|---|---|---|
| `fixed` (default) | the spec's | images of one run (CODEX, MELC): intensities can be compared |
| `auto` | from its own region, by the composer's *auto* rule | images whose intensities cannot be compared |
| `shared` | one range for all figures, by the *auto* rule on the pixels of all regions together | a common range without setting it by hand |
| `matched` | each image at the percentiles the spec's range has in the spec's own region | the look chosen in the composer, on images with other intensity scales |

`--contrast-channels DAPI` applies the mode to those channels only (e.g. a nuclear stain that varies between runs); the others stay fixed. The statistics come from each region read at up to 1000 px on its long side. Every row is also checked for channels that are largely saturated (more than 5 % of the region at or above the white point) or almost black, and those notes are listed with the row, in `fig3_batch.csv` (which also gives every figure's display ranges) and in the preview. A range set per image is described in that figure's legend file.

## Check first: `--preview`

`quattropak batch figure.json items.csv --preview` renders nothing and writes `fig3_preview.html` next to the spec: the composer with the spec's settings and every figure of the batch, chosen in the list at the top (◀ ▶ step through them). Each figure shows its own image, region, inset and cells, at the width it will be rendered at; notes for a figure (for example, a cut region) appear below the preview. Changes to channels, display ranges, names and layout apply to every figure. *Save figure.json* then saves the spec again (with its own image and region), ready for `quattropak batch`. Only the spec's channels are embedded (`--preview-px`, default 600, sets the preview size), and *Draw inset* and *Place arrows* are switched off, since insets and arrows come from each row of the batch.

## Same scale

All figures of a batch are printed at the same scale (µm per mm), so they can be compared: the region that needs the most room gets the spec's width (or `--width-mm`), smaller regions get narrower figures, and an automatic scale bar gets one length for all. `--same-width` makes every figure as wide as the spec says instead.

## Output folder

```
figures/fig3/                    <spec basename>/ next to the spec, or -o DIR
├── fig3_core_A1.pdf
├── fig3_core_A2.pdf
├── fig3_batch.csv               every figure: status, image, region, width, files, notes, error
└── suppl/
    ├── fig3_core_A1_legend.txt
    └── fig3_core_A1.spec.json   a complete spec: render or open it in the composer on its own
```

## Assembling a batch

With `--assemble`, the batch also writes `fig3_layout.json` and `fig3_layout.html` next to the spec: every figure of the batch in rows, in batch order, each at its printed size, so they keep their common scale (on a 180 mm page, or wider if a figure needs it; `--page-width-mm` sets the width, and then all figures are reduced by the same factor if needed). Arrange it in the [assembler](assembly.md) like any layout, then run `quattropak render fig3_layout.json`. Running the batch again keeps a layout you arranged, as long as it contains the same figures.

## Checks and errors

Every row is checked (files, channels, regions inside the image) before anything is rendered, and all problems are listed with their row. `--jobs 4` renders four figures at a time; `--skip-existing` leaves out figures whose files are there already. A figure that fails while rendering is noted in `fig3_batch.csv` and the others are still rendered (`--stop-on-error` stops instead); `--only core_A2` renders the named ones again.

## From Python

```python
from quattropak import render_batch, expand_batch
results = render_batch("figure.json", "items.csv", assemble=True)   # [BatchResult(name, status, files, error, ...)]
specs = expand_batch("figure.json", [{"image": "slide.ome.tif", "region": "regions.geojson#A1"}])
```

---

Previous: [Rendering and output](output.md) · Next: [Assembling a whole figure](assembly.md) · [All pages](index.md)
