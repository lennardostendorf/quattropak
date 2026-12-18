# The figure spec

A JSON file; see [`examples/figure.json`](../examples/figure.json) for a complete one. You can edit it by hand: unset values take the defaults below, and `render` checks every value.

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

---

Previous: [Assembling a whole figure](assembly.md) · Next: [Command reference](commands.md) · [All pages](index.md)
