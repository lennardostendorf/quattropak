# The composer

`quattropak compose` writes the composer, one HTML file in which a figure is set up; *Save figure.json* downloads the [spec](spec.md). What a figure can hold is on [What a figure can contain](figure.md).

- Preview: every channel of the region, embedded in the HTML. By default its size follows a budget of 100 million pixels for all channels together (`--preview-budget`): a small region is embedded at full resolution, so an inset drawn in the composer is as sharp as the rendered figure; a larger one is reduced to fit, to at least 1000 px on the long side (and at most 6 million pixels per channel, to keep the composer quick). `--preview-px N` sets the long side instead, `--preview-px full` always embeds full resolution. Larger previews give a bigger file: about 2 bytes × pixels × channels before compression, much less for background-subtracted data.
- Display ranges: drag on a channel's histogram (left handle low, right handle high), use the sliders (square-root scale, for fine control of faint signal), or type values.
- An inset given with `--inset`, or present in a re-opened spec, is embedded at full resolution. One drawn in the composer is previewed from the embedded preview (full resolution for small regions, see above) until you save the spec and run `quattropak compose figure.json`.
- *Advanced settings* (at the top of the right-hand settings column) switches between the basic controls (channels and colours, single panels in channel colour, channel names, inset, scale bar, output) and all of them. Advanced settings stay in effect while hidden; a note lists the ones in use. The choice is remembered in the browser.
- With the main image hidden, *Draw inset* shows it again until the inset is drawn.
- Arrows: *Place arrows*, then click on a cell in any image panel. Drag away from the cell before releasing to aim the arrow (5° steps); a plain click uses the chosen direction. Shift-click an arrow to remove it, *Undo* removes the last one. The radio button in front of a group chooses the group new arrows go into.
- Channels: *Click to add to* puts a channel into the coloured image or into the grey panels; *→ grey* and *→ colour* move a channel between the two. *Add all as greyscale* adds every channel still on the list (only those matching the filter, if one is typed) as grey panels, switches the single panels on (below the image) and shows the advanced settings. The marker name at the top of each channel is a list: choosing another marker shows it in the same place and colour, with its own auto range (name and gamma reset as for a newly added channel).
- Settings are kept in the browser between visits (per image and region). *Reset* returns to the starting settings, *Load spec…* applies a saved spec to the same image.
- The preview places panels, text and lines with the same arithmetic as the renderer, and the same colour mixing (tests compare the two). Text widths are estimated, so the exact position of long labels may differ slightly.

---

Previous: [What a figure can contain](figure.md) · Next: [Rendering and output](output.md) · [All pages](index.md)
