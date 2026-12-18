# Rendering and output

`quattropak render figure.json` builds the figure from the full-resolution image.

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

---

Previous: [The composer](composer.md) · Next: [Batch](batch.md) · [All pages](index.md)
