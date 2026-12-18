# Assembling a whole figure

`quattropak assemble` arranges finished panels (quattropak figures, plots from R or Python, any PNG, TIFF, JPG or PDF) into one figure, in the same way as a single figure: an HTML page to arrange them, a saved layout, and `quattropak render`.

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

---

Previous: [Batch](batch.md) · Next: [The figure spec](spec.md) · [All pages](index.md)
