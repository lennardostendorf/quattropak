# What a figure can contain

Everything below is set in the [composer](composer.md) and stored in the [figure spec](spec.md).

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

---

Previous: [Inputs](inputs.md) · Next: [The composer](composer.md) · [All pages](index.md)
