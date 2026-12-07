"""Layout arithmetic, and agreement between the Python renderer and the composer's JavaScript
(run with Deno or Node when one is installed)."""
import json
import re
import shutil
import subprocess
from importlib import resources

import numpy as np
import pytest

from quattropak.cells import boundaries, draw_cells
from quattropak.geometry import View
from quattropak.layout import arrow_points, block_rect, fmt, layout, name_block, nice_length, scalebar_geom
from quattropak.render import composite
from quattropak.spec import normalize

BASE = {"image": {"path": "x.ome.tif"}, "channels": [{"name": "A", "color": "#ff0000", "min": 0, "max": 1}]}


def spec(**over):
    s = json.loads(json.dumps(BASE))
    for k, v in over.items():
        s[k] = v
    return normalize(s)


CASES = [
    (spec(), {"aspect": 0.8, "labels": ["DAPI", "CD3"], "singles": 2}),
    (spec(panels={"singles": "right"}), {"aspect": 1.2, "labels": ["DAPI", "CD3", "CD20", "Ki67"], "singles": 4}),
    (spec(panels={"singles": "below", "singles_columns": 3}, labels={"position": "left"}),
     {"aspect": 0.5, "labels": ["a", "bbbbbb", "c", "d", "e"], "singles": 5}),
    (spec(inset={"bbox_px": [0, 0, 10, 20]}, labels={"position": "overlay"}),
     {"aspect": 0.7, "inset_aspect": 2.0, "labels": ["x"], "singles": 1}),
    (spec(inset={"bbox_px": [0, 0, 10, 20], "placement": "bottom-left", "size": 0.5},
          cells={"mask": {"path": "m.tif"}, "panel": "separate"}),
     {"aspect": 1.0, "inset_aspect": 0.4, "labels": ["x", "y"], "singles": 2,
      "legend": {"kind": "cluster", "title": "population", "entries": ["T cells", "B cells", "Macrophages"]}}),
    (spec(labels={"position": "none"}, style={"gap_mm": 2, "font_size_pt": 9}),
     {"aspect": 1.4, "labels": ["x"], "singles": 1,
      "legend": {"kind": "marker", "title": "CD3:cell:mean", "ticks": ["20227", "0"]}}),
    (spec(inset={"bbox_px": [0, 0, 10, 20]}, panels={"singles": "right", "singles_view": "inset"}),
     {"aspect": 0.8, "inset_aspect": 2.0, "singles_aspect": 2.0, "labels": ["x", "y"], "singles": 5,
      "arrow_legend": ["ILC2", "a much longer arrow label"]}),
    (spec(inset={"bbox_px": [0, 0, 10, 20]}, panels={"singles": "below", "singles_view": "inset", "singles_columns": 4},
          labels={"position": "none"}),
     {"aspect": 1.3, "inset_aspect": 0.5, "singles_aspect": 0.5, "labels": ["x"], "singles": 7,
      "legend": {"kind": "cluster", "title": "population", "entries": ["T", "B"]}, "arrow_legend": ["ILC3"]}),
]
CASES += [
    (spec(labels={"position": "bottom-right", "bold": True}, inset={"bbox_px": [0, 0, 10, 20], "placement": "top-right"}),
     {"aspect": 0.9, "inset_aspect": 1.5, "labels": ["DAPI", "CD45RO", "x"], "singles": 0}),
    (spec(labels={"position": "top-right", "box": False}, panels={"singles": "below"}),
     {"aspect": 1.1, "labels": ["a", "bbbb"], "singles": 2, "arrow_legend": ["T"]}),
    (spec(labels={"position": "bottom-left"}), {"aspect": 0.6, "labels": ["DAPI"], "singles": 0}),
    (spec(panels={"main": False, "singles_view": "inset"}, inset={"bbox_px": [0, 0, 10, 20]}),
     {"aspect": 0.8, "inset_aspect": 2.0, "singles_aspect": 2.0, "labels": ["x"], "singles": 4}),
    (spec(panels={"main": False, "singles_columns": 3}, labels={"position": "left"}),
     {"aspect": 0.6, "labels": ["x"], "singles": 7, "arrow_legend": ["T cells", "B"]}),
    (spec(panels={"main": False}, style={"gap_mm": 0.5}),
     {"aspect": 1.1, "labels": ["x", "y"], "singles": 2, "arrow_legend": ["a"],
      "legend": {"kind": "cluster", "title": "p", "entries": ["T"]}}),
    (spec(labels={"position": "right", "bold": True}), {"aspect": 0.8, "labels": ["DAPI", "CD3 T cells"], "singles": 0}),
]


def test_bold_names_widen_the_name_column():
    info = {"aspect": 0.8, "labels": ["DAPI", "CD3 T cells"], "singles": 0}
    plain, bold = layout(spec(labels={"position": "right"}), info), layout(spec(labels={"position": "right", "bold": True}), info)
    assert bold["side"][2] > plain["side"][2]


def test_names_on_the_image():
    """Default: names on the main image, top left, on a black block flush in the corner; right
    corners align the text right; old specs with "overlay" mean top left."""
    info = {"aspect": 0.8, "labels": ["DAPI", "CD3"], "singles": 0}
    lay = layout(spec(), info)
    mx, my, mw, mh = lay["main"]
    assert lay["side"] is None and lay["labels_align"] == "left"
    bx, by, bw, bh = lay["label_box"]
    assert (bx, by) == (mx, my) and lay["labels"][0][0] > bx and lay["labels"][1][1] > lay["labels"][0][1]
    br = layout(spec(labels={"position": "bottom-right"}), info)
    x, y, w, h = br["label_box"]
    assert br["labels_align"] == "right" and x + w == pytest.approx(mx + mw) and y + h == pytest.approx(my + mh)
    assert br["labels"][0][0] == pytest.approx(x + w - 0.45 * br["font_mm"])
    plain = layout(spec(labels={"box": False}), info)
    assert plain["label_box"] is None and plain["labels"][0] == pytest.approx([mx + 0.8 * plain["font_mm"]] * 2)
    assert normalize({**BASE, "labels": {"position": "overlay"}})["labels"]["position"] == "top-left"
    assert block_rect([10, 5, 8, 3], 4.0, "right", 2.0) == pytest.approx([18 - 4 - 1.8, 5, 5.8, 3])
BLOCKS = [[[1.0, 2.0, 30.0, 20.0], ["DAPI", "CD3"], "top-left", True, 2.47, False],
          [[5.0, 0.0, 12.0, 40.0], ["Ki67"], "bottom-right", False, 2.0, True],
          [[0.0, 3.0, 50.0, 30.0], ["a", "bbb", "cc"], "top-right", True, 1.5, True]]
ARROWS = [[(3.0, 4.0), 135, 2.1, "head"], [(0.0, 0.0), 0, 5.0, "arrow"], [(10.5, 2.25), 287, 1.7, "head"]]


def test_layout_fills_width():
    for s, info in CASES:
        lay = layout(s, info)
        right = max(r[0] + r[2] for r in [lay["main"], lay["inset"], lay["cells"], lay["side"], *lay["singles"]] if r)
        assert right == pytest.approx(s["output"]["width_mm"], abs=1e-6)
        assert lay["H"] >= (lay["main"] or lay["singles"][0])[3]
        if not s["panels"]["main"]:   # only the grid (and the arrow legend): no names, no cell legend
            assert lay["labels"] == [] and lay["legend"] is None and min(r[0] for r in lay["singles"] + [lay["side"] or [9e9]]) == 0


def test_helpers():
    assert nice_length(663) == 100 and nice_length(65) == 10 and nice_length(9) == 2
    assert fmt(20227.4) == "20227" and fmt(12.0) == "12" and fmt(0.0123) == "0.012" and fmt(3.25) == "3.3"
    bar, txt = scalebar_geom([0, 0, 100, 50], 200.0, 50.0, {"thickness_pt": 2, "position": "bottom-right", "text": True}, 2.5)
    assert bar[2] == pytest.approx(25.0)


def _js_runtime():
    for exe, args in (("deno", ["run", "--quiet"]), ("node", [])):
        p = shutil.which(exe)
        if p:
            return [p, *args]
    return None


@pytest.mark.skipif(_js_runtime() is None, reason="needs deno or node")
def test_javascript_matches_python(tmp_path):
    html = resources.files("quattropak").joinpath("composer/composer.html").read_text(encoding="utf-8")
    script = re.search(r'<script>\n"use strict";(.*)</script>', html, re.S).group(1)
    shared = script[script.index("// ------------------------------------------------------------------ helpers shared"):
                    script.index("// ------------------------------------------------------------------ cells")]
    rng = np.random.default_rng(1)
    a = (rng.random((5, 7)) * 120).astype(np.float32)
    b = (rng.random((5, 7)) * 120).astype(np.float32)
    chans = [{"color": "#ff8800", "min": 10, "max": 90, "gamma": 0.7}, {"color": "#3d6bff", "min": 0, "max": 100, "gamma": 1}]
    lab = np.zeros((9, 11), np.uint32)
    lab[1:5, 1:5] = 1
    lab[1:5, 5:9] = 2
    lab[6:8, 2:10] = 3
    lut = np.zeros((4, 4), np.float32)
    lut[1] = [1, 0, 0, 1]
    lut[2] = [0, 1, 0, 1]
    cases = [{"spec": s, "info": i} for s, i in CASES]
    payload = {"cases": cases, "arrows": ARROWS, "a": a.ravel().tolist(), "b": b.ravel().tolist(), "chans": chans,
               "lab": lab.ravel().tolist(), "lut": lut.ravel().tolist(),
               "blocks": BLOCKS, "fmt": [0, 0.0123, 3.25, 12.0, 99.95, 150.4, -2.5, 1234567.0], "nice": [663, 65, 9, 0.7, 12000]}
    consts = re.search(r"^const PT_MM = .*$", script, re.M).group(0)
    harness = ("const P = " + json.dumps(payload) + ";\n" + consts + "\n" + shared + r"""
const out = {layouts: P.cases.map(c => layout(c.spec, c.info))};
out.arrows = P.arrows.map(a => arrowPoints(...a));
out.blocks = P.blocks.map(b => nameBlock(...b));
out.fmt = P.fmt.map(fmt); out.nice = P.nice.map(v => niceLength(v));
out.comp = Array.from(composite([Float32Array.from(P.a), Float32Array.from(P.b)], P.chans, 35, null));
const views = [];
for (const r of [0, 90, 180, 270]) for (const f of [false, true]) {
  const v = viewArray(Float32Array.from(P.a), 7, 5, 1, r, f), vw = new View(7, 5, r, f);
  views.push({a: Array.from(v.a), w: v.w, h: v.h, p: vw.point(1.25, 3.5), inv: vw.inverse(...vw.point(1.25, 3.5))});
}
out.views = views;
const cellsOut = [];
for (const style of ["fill", "outline"]) for (const by of ["none", "cluster"]) {
  const rgb = new Float32Array(99 * 3).fill(0.2);
  drawCells(rgb, Uint32Array.from(P.lab), 11, 9, Float32Array.from(P.lut),
            {style, color_by: by, alpha: 0.6, outline_width_pt: 1, outline_color: "#ffffff", boundaries: true}, 2.0);
  cellsOut.push(Array.from(rgb));
}
out.cells = cellsOut;
console.log(JSON.stringify(out));
""")
    f = tmp_path / "harness.js"
    f.write_text(harness)
    res = subprocess.run([*_js_runtime(), str(f)], capture_output=True, text=True, timeout=60)
    assert res.returncode == 0, res.stderr
    js = json.loads(res.stdout)

    for (s, info), jl in zip(CASES, js["layouts"]):
        pl = layout(s, info)
        assert pl["labels_align"] == jl["labels_align"]
        for k in ("W", "H", "main", "inset", "cells", "side", "singles", "labels", "label_box"):
            assert np.allclose(np.asarray(pl[k] if pl[k] is not None else [], float),
                               np.asarray(jl[k] if jl[k] is not None else [], float), atol=1e-9), k
        assert json.dumps(pl["legend"] is None) == json.dumps(jl["legend"] is None)
        if pl["legend"]:
            assert np.allclose(pl["legend"]["title"], jl["legend"]["title"])
        assert len(pl["arrow_legend"]) == len(jl["arrow_legend"])
        for pe, je in zip(pl["arrow_legend"], jl["arrow_legend"]):
            assert np.allclose(pe["glyph"] + pe["text"], je["glyph"] + je["text"], atol=1e-9)
    for args, jb in zip(BLOCKS, js["blocks"]):
        anchors, align, box = name_block(*args)
        assert align == jb[1] and np.allclose(anchors, jb[0], atol=1e-12)
        assert np.allclose(box or [], jb[2] or [], atol=1e-12)
    for args, ja in zip(ARROWS, js["arrows"]):
        assert np.allclose(arrow_points(*args), ja, atol=1e-12)
    assert js["fmt"] == [fmt(v) for v in payload["fmt"]]
    assert js["nice"] == pytest.approx([nice_length(v) for v in payload["nice"]])
    pc = composite([a, b], chans)
    assert np.allclose(np.asarray(js["comp"]).reshape(5, 7, 3), pc, atol=1e-5)
    k = 0
    for r in (0, 90, 180, 270):
        for fl in (False, True):
            v = View(7, 5, r, fl)
            jv = js["views"][k]
            k += 1
            assert np.allclose(np.asarray(jv["a"]).reshape(jv["h"], jv["w"]), v.array(a))
            assert np.allclose(jv["p"], v.point(1.25, 3.5)) and np.allclose(jv["inv"], [1.25, 3.5])
    k = 0
    for style in ("fill", "outline"):
        for by in ("none", "cluster"):
            base = np.full((9, 11, 3), 0.2, np.float32)
            c = {"style": style, "color_by": by, "alpha": 0.6, "outline_width_pt": 1, "outline_color": "#ffffff", "boundaries": True}
            lt = lut.copy()
            if by == "none":
                lt[1:, :3] = 1
                lt[1:, 3] = 1
                lt3 = lt
            else:
                lt3 = lut
            pyr = draw_cells(base, lab, lt3 if by == "cluster" else lt3, c, 2.0)
            jr = np.asarray(js["cells"][k]).reshape(9, 11, 3)
            k += 1
            if by == "none":  # the browser builds this LUT itself; compare the outline pixels only
                b_, _ = boundaries(lab, 2.0)
                if style == "outline":
                    assert np.allclose(jr[b_], 1.0)
                continue
            assert np.allclose(jr, pyr, atol=1e-5), (style, by)


@pytest.mark.skipif(_js_runtime() is None, reason="needs deno or node")
def test_composer_script_parses(tmp_path):
    html = resources.files("quattropak").joinpath("composer/composer.html").read_text(encoding="utf-8")
    script = re.search(r'<script>\n("use strict";.*)</script>', html, re.S).group(1)
    f = tmp_path / "parse.js"
    f.write_text("new Function(" + json.dumps(script) + "); console.log('ok');")
    res = subprocess.run([*_js_runtime(), str(f)], capture_output=True, text=True, timeout=60)
    assert res.returncode == 0 and "ok" in res.stdout, res.stderr
