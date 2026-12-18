# Quattropak documentation

Installation and a quick start are in the [README](../README.md). These pages follow the order in which you use quattropak, from the image to the assembled figure.

| Page | What it covers |
|---|---|
| [Inputs](inputs.md) | image formats and series, paths in the spec, cell masks and tables, vollmilch output |
| [What a figure can contain](figure.md) | region, channels, inset, single panels, arrows, names, scale bar, cells |
| [The composer](composer.md) | the HTML page to set up a figure: preview size, display ranges, arrows, channels |
| [Rendering and output](output.md) | `quattropak render`: formats, width and dpi, the output folder, legend text |
| [Batch](batch.md) | one spec for many regions, images or vollmilch samples: items file, display ranges, preview |
| [Assembling a whole figure](assembly.md) | arranging finished panels into one figure with lettering |
| [The figure spec](spec.md) | every key of `figure.json` |
| [Command reference](commands.md) | every command and option |
| [Development](development.md) | setup, tests, the logo and workflow scripts |

## Writing these pages

All Milchprodukte packages (vollmilch, quattropak, burrata) keep their documentation in the same shape:

- **README**: banner, one sentence on what the package does, the workflow figure, Install, Quick start, a Documentation table with one row per page, Milchprodukte, License. Details belong on a page, not in the README.
- **One page per step**, in the order of use. Each starts with `# <Step>`, then one or two sentences on what the step does and the command that runs it, then its settings or options and the files it writes. The last line links to the previous and next page and to this index.
- A new page goes into the table above and the README's Documentation table, in its place in the order.
- Links are relative (`[Batch](batch.md)`, `[Install](../README.md#install)`); images and the scripts that draw them live in `docs/images/`.
- `commands.md` is written by `docs/make_commands.py` from the command-line parser; run it after changing a command or option.
- `tests/test_docs.py` fails on a link or `#anchor` that points nowhere, a page missing from either table, or an out-of-date `commands.md`.
