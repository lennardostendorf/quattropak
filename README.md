<p align="center"><img src="docs/images/quattropak_banner.png" alt="Quattropak" width="520"></p>

# Quattropak

Publication-ready figures from multiplex histology images, made reproducible. A sister project of [vollmilch](https://github.com/lennardostendorf/vollmilch).

![Quattropak workflow](docs/images/quattropak_workflow.png)

1. `quattropak compose` writes a **composer**: one HTML file, opened in any browser, with no server and no internet connection needed. In it you choose channels, colours and display ranges, an inset, single-channel panels, channel names, a scale bar and how cells are shown. The preview shows the figure at its printed proportions.
2. **Save figure.json** downloads every choice as a small JSON file, the *figure spec*.
3. `quattropak render figure.json` builds the figure from the full-resolution image as PDF, SVG, PNG or TIFF. The same spec always gives the same figure: keep it with the figure, put it in the paper's repository, or change one value and render again.
4. `quattropak batch figure.json ...` renders the same figure for many regions or images (see [Batch](docs/batch.md)).
5. Optionally, `quattropak assemble` arranges finished panels (these figures, plots from R or Python, any PNG, TIFF, JPG or PDF) into one whole figure, in the same way: an HTML page to arrange them, a saved layout, and `quattropak render` (see [Assembling a whole figure](docs/assembly.md)).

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

Run the commands from your project folder: image paths are written into the spec relative to the folder you run `compose` in. `render` looks for them relative to that folder, then next to the spec, then under `--root`. It checks that the image it finds has the channels and size recorded in the spec.

Images can be OME-TIFF, `.qptiff` or OME-Zarr, also files with several images (`--series`); see [Inputs](docs/inputs.md). **With vollmilch:** `quattropak compose --vollmilch vollmilch_out --sample Biopsy_1` takes the image, region, cell mask and cell tables of that sample ([details](docs/inputs.md#with-vollmilch)).

## Documentation

Each part has its own page in [docs/](docs/index.md), in the order you use them:

| Page | What it covers |
|---|---|
| [Inputs](docs/inputs.md) | image formats and series, paths in the spec, cell masks and tables, vollmilch output |
| [What a figure can contain](docs/figure.md) | region, channels, inset, single panels, arrows, names, scale bar, cells |
| [The composer](docs/composer.md) | the HTML page to set up a figure: preview size, display ranges, arrows, channels |
| [Rendering and output](docs/output.md) | `quattropak render`: formats, width and dpi, the output folder, legend text |
| [Batch](docs/batch.md) | one spec for many regions, images or vollmilch samples: items file, display ranges, preview |
| [Assembling a whole figure](docs/assembly.md) | arranging finished panels into one figure with lettering |
| [The figure spec](docs/spec.md) | every key of `figure.json` |
| [Command reference](docs/commands.md) | every command and option |
| [Development](docs/development.md) | setup, tests, the logo and workflow scripts |

## Milchprodukte

Quattropak is part of the Milchprodukte family of multiplex histology software, with [vollmilch](https://github.com/lennardostendorf/vollmilch) (segmentation, gating and exports, the main tool) and burrata (neighbourhood analysis).

## License

MIT
