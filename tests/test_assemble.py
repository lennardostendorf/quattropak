"""quattropak assemble: panels -> assembler HTML -> layout.json -> figure."""
import json
import re
import subprocess
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from quattropak.assemble import (DEFAULTS, build_assembler, label_box, label_text, load_layout, normalize,
                                 read_source, render_assembly)
from quattropak.cli import main
from test_layout import _js_runtime


@pytest.fixture
def panels(tmp_path, monkeypatch):
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    monkeypatch.chdir(tmp_path)
    fig, ax = plt.subplots(figsize=(3, 2.4))
    ax.plot([1, 2, 3], [2, 1, 3], "o-")
    ax.set_title("vectorplot")
    fig.savefig("b_plot.pdf")
    plt.close(fig)
    rng = np.random.default_rng(0)
    Image.fromarray((rng.random((400, 600, 3)) * 255).astype(np.uint8)).save("a_image.png", dpi=(600, 600))
    Image.fromarray(np.full((300, 300, 3), [200, 30, 90], np.uint8)).save("c_square.tif")
    return ["a_image.png", "b_plot.pdf", "c_square.tif"]


def test_sources(panels):
    a, b, c = (read_source(p) for p in panels)
    assert a.kind == "raster" and a.ppi_stored == pytest.approx(600, abs=1)
    assert a.natural_mm == pytest.approx((600 / 600 * 25.4, 400 / 600 * 25.4), abs=0.01)
    assert b.kind == "pdf" and b.natural_mm == pytest.approx((3 * 25.4, 2.4 * 25.4), abs=0.01)
    assert c.ppi_stored is None and c.natural_mm[0] == pytest.approx(300 / 300 * 25.4)  # 300 ppi when none stored
    with pytest.raises(ValueError):
        Image.fromarray(np.zeros((5, 5), np.uint16)).save("raw.tif")
        read_source("raw.tif")


def test_labels_and_validation():
    assert [label_text(i, "A") for i in (0, 1, 25, 26, 27)] == ["A", "B", "Z", "AA", "AB"]
    assert label_text(2, "(a)") == "(c)" and label_text(0, "a.") == "a." and label_text(3, "A.") == "D."
    s = {"kind": "assembly", "panels": [{"path": "x.png", "x_mm": 1, "y_mm": 2, "w_mm": 30, "label": "A"}]}
    n = normalize(s)
    assert n["page"]["width_mm"] == DEFAULTS["page"]["width_mm"] and n["labels"]["style"] == "A"
    em = 10 * 25.4 / 72
    x, y = label_box(n["panels"][0], n["labels"])  # default: above and a little left of the panel
    assert x == pytest.approx(1 - 0.6 * em) and y == pytest.approx(2 - 1.15 * em)
    x, y = label_box(n["panels"][0], {**n["labels"], "position": "above"})
    assert x == 1 and y == pytest.approx(2 - 1.15 * em)
    x, y = label_box(n["panels"][0], {**n["labels"], "position": "inside", "offset_mm": [0.5, 0.25]})
    assert (x, y) == (1.5, 2.25)
    for bad in ({"kind": "figure"}, {**s, "panels": []}, {**s, "panels": [{"path": "x.png", "x_mm": 0, "y_mm": 0}]},
                {**s, "output": {"formats": ["jpg"]}}, {**s, "labels": {"position": "left"}}):
        with pytest.raises(ValueError):
            normalize(bad)


def _layout(panels):
    return {"kind": "assembly", "page": {"width_mm": 180}, "gap_mm": 3,
            "panels": [{"path": "a_image.png", "label": "A", "x_mm": 0, "y_mm": 4, "w_mm": 60},
                       {"path": "b_plot.pdf", "label": "B", "x_mm": 63, "y_mm": 4, "w_mm": 70},
                       {"path": "c_square.tif", "label": "C", "x_mm": 136, "y_mm": 4, "w_mm": 40}]}


def test_render_keeps_pdf_vectors(panels):
    from pypdf import PdfReader

    Path("suppl").mkdir()   # c_square.tif as if rendered by quattropak: its methods text in suppl/ beside it
    Path("suppl/c_square_legend.txt").write_text("Figure rendered with quattropak (square).\n")
    files = render_assembly(_layout(panels), out_base="fig", formats=["pdf", "png"])
    assert {f.name for f in files} == {"fig.pdf", "fig.png", "fig_legend.txt", "fig.spec.json"}
    page = PdfReader("fig.pdf").pages[0]
    h = 4 + 70 * read_source("b_plot.pdf").aspect          # tallest panel decides the height
    assert float(page.mediabox.width) == pytest.approx(180 / 25.4 * 72, abs=0.1)
    assert float(page.mediabox.height) == pytest.approx(h / 25.4 * 72, abs=0.1)
    text = page.extract_text()
    assert "vectorplot" in text                             # the plot's text is still text
    assert all(c in text for c in "ABC")                    # panel letters too
    im = Image.open("fig.png")
    assert abs(im.size[0] - 180 / 25.4 * 600) < 1
    px = np.asarray(im.convert("RGB"))
    y, x = int((4 + 20) / 25.4 * 600), int((136 + 20) / 25.4 * 600)
    assert tuple(px[y, x]) == (200, 30, 90)                 # the square panel where it belongs
    leg = open("suppl/fig_legend.txt").read()
    assert "b_plot.pdf" in leg and "vector (PDF)" in leg and "c_square.tif" in leg
    assert "   Figure rendered with quattropak (square)." in leg


def test_cli(panels):
    main(["assemble", *panels, "-o", "a.html", "--width-mm", "120"])
    html = open("a.html").read()
    m = json.loads(re.search(r"const M = (\{.*?\});\n", html, re.S).group(1))
    assert m["spec"]["page"]["width_mm"] == 120 and [p["label"] for p in m["spec"]["panels"]] == ["A", "B", "C"]
    assert "__LOGO_SVG__" not in html and all(p["src"].startswith("data:image/") for p in m["panels"])
    json.dump(_layout(panels), open("layout.json", "w"))
    main(["render", "layout.json", "-o", "out/fig.pdf"])
    assert (panels and __import__("pathlib").Path("out/fig.pdf").exists())
    main(["assemble", "layout.json"])                       # re-open a saved layout
    assert __import__("pathlib").Path("layout.html").exists()
    with pytest.raises(SystemExit):
        main(["assemble", "layout.json", "a_image.png"])     # a spec among panel files


STUB = r"""
const els = {}, handlers = {};
function stub(name) {
  const props = {};
  const p = new Proxy(function () {}, {
    get(t, k) {
      if (k in props) return props[k];
      if (typeof k === "symbol") return k === Symbol.toPrimitive ? () => "" : undefined;
      if (k === "value") return "";
      if (k === "then") return undefined;
      if (k === "classList") return (props[k] = { toggle() {}, add(c) { props._cls = c; }, remove() {}, contains(c) { return props._cls === c; } });
      if (k === "style" || k === "dataset") return (props[k] = {});
      if (k === "querySelectorAll") return () => [];
      if (k === "querySelector") return (s) => (props["q" + s] || (props["q" + s] = stub(name + " " + s)));
      if (k === "children") return [];
      if (k === "clientWidth") return 1040;
      if (k === "getBoundingClientRect") return () => ({ left: 0, top: 0, width: 1040, height: 800 });
      if (k === "appendChild") return () => {};
      return (props[k] = stub(name + "." + String(k)));
    },
    set(t, k, v) { props[k] = v; return true; },
    apply() { return stub(name + "()"); },
  });
  return p;
}
globalThis.document = { getElementById: (id) => els[id] || (els[id] = stub(id)), createElement: (tag) => stub("<" + tag + ">"),
  querySelectorAll: () => [], body: stub("body"), activeElement: null };
globalThis.window = globalThis;
globalThis.addEventListener = (type, f) => { handlers[type] = f; };
globalThis.ResizeObserver = class { observe() {} };
globalThis.alert = () => {};
globalThis.localStorage = { getItem() { return null; }, setItem() {} };
"""

TEST = r"""
const out = {};
const R = () => rectsOf().map(r => [r.x, r.y, r.w, r.h]);
// 1. start: rows fill the page width with exact gaps
out.start = R(); out.lab = labelSpace(spec); out.hang = labelHang(spec);
out.boxes = ["corner", "above", "inside"].map(pos => labelBox(spec.panels[1], Object.assign(clone(spec.labels), { position: pos, offset_mm: [0.3, -0.2] })));
out.boxPanel = clone(spec.panels[1]); out.labels = clone(spec.labels);
// 2. drag panel 2 so its left edge lands 1 mm right of "one gap after panel 0": snaps to the gap
spec.panels.forEach((p, i) => Object.assign(p, { x_mm: [0, 130, 0][i], y_mm: [10, 10, 80][i] }));
const r0 = rectsOf()[0], k0 = k; out.start_A_w = r0.w;
startDrag({ preventDefault() {}, stopPropagation() {}, clientX: 5 * k0, clientY: 85 * k0 }, 2, false);
const target = r0.x + r0.w + spec.gap_mm + 1, dy = 10 - 80 + 0.4;
handlers.pointermove({ clientX: (5 + target) * k0, clientY: (85 + dy) * k0, altKey: false });
out.snapped = R()[2]; out.guides = guides.slice(); handlers.pointerup();
// 3. the same with Alt: no snapping
startDrag({ preventDefault() {}, stopPropagation() {}, clientX: 0, clientY: 0 }, 2, false);
handlers.pointermove({ clientX: 1.3 * k0, clientY: 0.7 * k0, altKey: true });
out.free = R()[2]; handlers.pointerup();
// 4. resize panel 1 towards the height of panel 0: snaps to equal height
const h0 = rectsOf()[0].h, a1 = rectsOf()[1].h / rectsOf()[1].w, x1 = rectsOf()[1].x, y1 = rectsOf()[1].y;
startDrag({ preventDefault() {}, stopPropagation() {}, clientX: 0, clientY: 0 }, 1, true);
handlers.pointermove({ clientX: (x1 + (h0 + 0.5) / a1) * k0, clientY: 0, altKey: false });
out.resized = R()[1]; out.h0 = h0; handlers.pointerup();
// 5. undo twice returns the snapped position
undo(); undo(); out.undone = R()[2];
// 6. letters by position after moving C to the top left
spec.panels[2].x_mm = 0; spec.panels[2].y_mm = 0; spec.panels[0].y_mm = 50; spec.panels[1].y_mm = 50;
$("bRelPos").onclick(); out.letters = spec.panels.map(p => p.label);
spec.labels.style = "(a)"; relabel(null, true); out.styled = spec.panels.map(p => p.label);
out.labelText = [0, 1, 25, 26, 27, 701, 702].map(i => labelText(i, "A"));
// 7. auto layout with page width 120 and the saved layout
spec.page.width_mm = 120; autoLayout(); out.auto120 = R(); out.saved = cleanSpec();
// 8. Reset (after confirming) brings back the starting layout, panel order and letters; Undo returns to the changes
remember(); spec.panels.reverse(); P.reverse(); spec.gap_mm = 9;
const changedNames = P.map(p => p.name);
globalThis.confirm = () => false; $("bReset").onclick(); out.declined = P.map(p => p.name).join() === changedNames.join();
globalThis.confirm = () => true; $("bReset").onclick();
out.reset = { rects: R(), names: P.map(p => p.name), labels: spec.panels.map(p => p.label), width: spec.page.width_mm, gap: spec.gap_mm, style: spec.labels.style };
out.startNames = M.panels.map(p => p.name);
undo(); out.undoReset = { names: P.map(p => p.name), gap: spec.gap_mm, width: spec.page.width_mm };
out.changedNames = changedNames;
console.log(JSON.stringify(out));
"""


@pytest.mark.skipif(_js_runtime() is None, reason="needs deno or node")
def test_assembler_runs(panels, tmp_path):
    build_assembler(panels, "a.html", gap_mm=4)
    html = open("a.html").read()
    script = re.search(r'<script>\n("use strict";.*)</script>', html, re.S).group(1)
    f = tmp_path / "run.mjs"
    f.write_text(STUB + script.replace('"use strict";', "", 1) + TEST)
    res = subprocess.run([*_js_runtime(), str(f)], capture_output=True, text=True, timeout=120)
    assert res.returncode == 0, res.stderr[-3000:]
    r = json.loads(res.stdout.strip().splitlines()[-1])
    asp = [read_source(p).aspect for p in panels]

    # start: proportions kept; rows (not taller than the 60 mm target) span the page width
    # (180 mm, no margin) with 4 mm gaps; room is left for the letters above the first row
    # and left of the first panel of every row (they hang out to the top left)
    rows = {}
    for (x, y, w, h), a in zip(r["start"], asp):
        assert h == pytest.approx(w * a)
        rows.setdefault(round(y, 6), []).append((x, w, h))
    assert min(rows) == pytest.approx(r["lab"]) and r["lab"] > 0
    assert r["hang"] == pytest.approx(0.6 * 10 * 25.4 / 72)
    for pos, box in zip(("corner", "above", "inside"), r["boxes"]):
        assert box == pytest.approx(list(label_box(r["boxPanel"], {**r["labels"], "position": pos, "offset_mm": [0.3, -0.2]})))
    for row in rows.values():
        row.sort()
        assert row[0][0] == pytest.approx(r["hang"])
        if row[0][2] < 60 - 1e-6:
            assert row[-1][0] + row[-1][1] == pytest.approx(180)
        for (xa, wa, _), (xb, _, _) in zip(row, row[1:]):
            assert xb - (xa + wa) == pytest.approx(4)

    # moving: left edge snapped to exactly one gap after panel A, top to A's top; Alt moves freely
    sx, sy = r["snapped"][:2]
    assert sx == pytest.approx(r["undone"][0]) and r["guides"]
    assert sx == pytest.approx(0 + r["start_A_w"] + 4) and sy == pytest.approx(10)
    assert r["free"][0] == pytest.approx(sx + 1.3) and r["free"][1] == pytest.approx(sy + 0.7)
    assert r["resized"][3] == pytest.approx(r["h0"])
    assert r["letters"] == ["B", "C", "A"] and r["styled"] == ["(b)", "(c)", "(a)"]
    assert r["labelText"] == [label_text(i, "A") for i in (0, 1, 25, 26, 27, 701, 702)]

    # the saved layout renders, and the panel sizes agree with Python's
    saved = r["saved"]
    for p, a_ in zip(saved["panels"], asp):
        assert p["h_mm"] == pytest.approx(p["w_mm"] * a_, abs=2e-3)
    assert max(p["x_mm"] + p["w_mm"] for p in saved["panels"]) == pytest.approx(120, abs=1e-2)
    json.dump(saved, open("layout.json", "w"))
    files = render_assembly(load_layout("layout.json"), out_base="whole", formats=["png"])
    assert abs(Image.open(files[0]).size[0] - 120 / 25.4 * 600) < 1

    # Reset: nothing happens unless confirmed; then the starting layout, order, letters and settings
    # are back, and Undo returns to the changed state
    assert r["declined"]
    rs = r["reset"]
    assert sum(rs["rects"], []) == pytest.approx(sum(r["start"], [])) and rs["names"] == r["startNames"]
    assert rs["labels"] == ["A", "B", "C"] and rs["width"] == 180 and rs["gap"] == 4 and rs["style"] == "A"
    assert r["undoReset"] == {"names": r["changedNames"], "gap": 9, "width": 120}
