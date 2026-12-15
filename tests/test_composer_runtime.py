"""Runs the composer's real script (with its embedded data) in Deno or Node against a stub DOM:
every layout / cell option must draw without errors, and the preview's main panel must equal
the Python composite of the same preview data."""
import base64
import gzip
import json
import re
import subprocess

import numpy as np
import pytest

from quattropak.compose import build_composer
from quattropak.geometry import View
from quattropak.render import cells_in_region, composite, legend_info
from quattropak.cells import Mask, load_tables
from quattropak.spec import normalize
from test_layout import _js_runtime

STUB = r"""
const DATA = __DATA__;
function recCtx(canvas) {
  const calls = { text: [], images: 0 };
  canvas._calls = calls;
  return new Proxy({}, {
    get(t, k) {
      if (k === "createImageData") return (w, h) => ({ width: w, height: h, data: new Uint8ClampedArray(w * h * 4) });
      if (k === "putImageData") return (im) => { canvas._image = im; };
      if (k === "fillText") return (s) => calls.text.push(String(s));
      if (k === "measureText") return (s) => ({ width: String(s).length * 0.6 });
      if (k === "drawImage") return () => { calls.images++; };
      if (k in t) return t[k];
      return () => {};
    },
    set(t, k, v) { t[k] = v; return true; },
  });
}
function stub(name) {
  const props = {};
  const p = new Proxy(function () {}, {
    get(t, k) {
      if (k in props) return props[k];
      if (typeof k === "symbol") return k === Symbol.toPrimitive ? () => "" : undefined;
      if (k === "value") return "";
      if (k === "then") return undefined;
      if (k === "classList") return (props[k] = { toggle() {}, add() {}, remove() {}, contains() { return false; } });
      if (k === "style" || k === "dataset") return (props[k] = {});
      if (k === "querySelectorAll") return () => [];
      if (k === "querySelector") return (s) => stub(name + " " + s);
      if (k === "clientWidth") return 1200;
      if (k === "getBoundingClientRect") return () => ({ left: 0, top: 0, width: 1200, height: 800 });
      if (k === "getContext") return () => (props._ctx || (props._ctx = recCtx(p)));
      if (k === "contains") return () => false;
      if (k === "textContent" && DATA[name] !== undefined) return DATA[name];
      return (props[k] = stub(name + "." + String(k)));
    },
    set(t, k, v) { props[k] = v; return true; },
    apply() { return stub(name + "()"); },
  });
  return p;
}
const els = {};
globalThis.document = {
  getElementById: (id) => els[id] || (els[id] = stub(id)),
  createElement: (tag) => stub("<" + tag + ">"),
  querySelectorAll: () => [],
  body: stub("body"),
};
globalThis.window = globalThis;
if (!globalThis.addEventListener) globalThis.addEventListener = () => {};   // Node has none (Deno does)
globalThis.requestAnimationFrame = (cb) => setTimeout(cb, 0);
globalThis.ResizeObserver = class { observe() {} };
globalThis.alert = () => {}; globalThis.confirm = () => true;
try { globalThis.localStorage.getItem("x"); } catch (e) { globalThis.localStorage = { getItem() { return null; }, setItem() {} }; }
"""

TEST = r"""
const rec = [];
const _tc = toCanvas;
toCanvas = (rgb, w, h) => { rec.push({ w, h, rgb }); return _tc(rgb, w, h); };
for (let i = 0; i < 300 && !lastLay; i++) await new Promise((r) => setTimeout(r, 20));
if (!lastLay) throw new Error("composer did not start");
await new Promise((r) => setTimeout(r, 50));
const out = { errors: [] };
// 1. main panel pixels, rotated and mirrored, cells off
spec.view.rotate = 90; spec.view.flip = true; spec.cells = null;
rec.length = 0; await drawAll();
out.main = { w: rec[0].w, h: rec[0].h, rgb: Array.from(rec[0].rgb) };
out.spec1 = cleanSpec();
// 2. many option combinations
const scen = [
  ["singles right", (s) => { s.panels.singles = "right"; }],
  ["singles below 2 cols, grey", (s) => { s.panels.singles = "below"; s.panels.singles_columns = 2; s.panels.singles_color = "gray"; }],
  ["labels left, black page", (s) => { s.labels.position = "left"; s.style.background = "black"; s.style.side_fill = "none"; }],
  ["labels overlay, outline", (s) => { s.labels.position = "overlay"; s.region.outline = true; }],
  ["names bottom right, bold, singles below", (s) => { s.labels.position = "bottom-right"; s.labels.bold = true; s.panels.singles = "below"; }],
  ["names top right without block", (s) => { s.labels.position = "top-right"; s.labels.box = false; s.panels.singles = "right"; }],
  ["inset side 180", (s) => { s.view.rotate = 180; s.inset.placement = "side"; }],
  ["inset corner 270 redrawn", (s) => { s.view.rotate = 270; s.inset.placement = "bottom-left"; s.inset.bbox_px = [40, 50, 90, 140]; }],
  ["no inset, no scalebar text", (s) => { s.inset = null; s.scalebar.text = false; s.scalebar.singles = true; s.panels.singles = "right"; }],
  ["cells outline", (s) => { s.cells.color_by = "none"; s.cells.style = "outline"; }],
  ["cells cluster fill", (s) => { s.cells.color_by = "cluster"; s.cells.column = "cluster"; s.cells.style = "fill"; s.cells.boundaries = true; s.cells.palette = { other: "" }; }],
  ["cells marker separate", (s) => { s.cells.color_by = "marker"; s.cells.column = "CD3:cell:mean"; s.cells.style = "outline"; s.cells.panel = "separate"; s.cells.show_image = false; s.cells.cmap = "magma"; }],
  ["cells dots", (s) => { s.cells.color_by = "cluster"; s.cells.column = "cluster"; s.cells.style = "dots"; s.view.flip = true; }],
  ["no channels, cells only", (s) => { s.channels = []; s.cells.show_image = false; s.cells.color_by = "none"; }],
  ["region not blanked", (s) => { s.region.blank_outside = false; s.cells.color_by = "cluster"; s.cells.column = "cluster"; }],
  ["arrows, grey extra, singles of the inset", (s) => {
    s.extra_channels = [{ name: "Ki67", label: "Ki67", min: 0, max: 50000, gamma: 1 }];
    s.panels.singles = "below"; s.panels.singles_view = "inset"; s.scalebar.singles = "first"; s.view.rotate = 90;
    s.arrows = merge(M.defaults.arrows_defaults, { items: [{ x: 120, y: 130, group: 1, angle: 135 }, { x: 10, y: 10, group: 0, angle: 0 }],
      groups: [{ label: "", color: "#ffffff" }, { label: "T cells", color: "#ff0000" }], shape: "arrow" }); }],
  ["single panels only, of the inset, with arrows", (s) => {
    s.panels.main = false; s.panels.singles_view = "inset"; s.panels.singles_color = "gray";
    s.extra_channels = [{ name: "Ki67", label: "Ki67", min: 0, max: 50000, gamma: 1 }];
    s.arrows = merge(M.defaults.arrows_defaults, { items: [{ x: 120, y: 130, group: 0, angle: 135 }], groups: [{ label: "T", color: "#ff0000" }] }); }],
  ["single panels only, whole image, cells set", (s) => { s.panels.main = false; s.inset = null; s.labels.position = "left"; s.cells.color_by = "cluster"; s.cells.column = "cluster"; }],
  ["arrows on the whole image, no inset, singles right", (s) => {
    s.inset = null; s.panels.singles = "right"; s.panels.singles_merged = false;
    s.extra_channels = [{ name: "Ki67", label: "Ki67", min: 0, max: 50000, gamma: 1 }];
    s.arrows = merge(M.defaults.arrows_defaults, { items: [{ x: 200, y: 150, group: 0, angle: 45 }] }); }],
];
for (const [name, f] of scen) {
  try {
    spec = clone(BASE);
    if (!spec.cells) spec.cells = merge(M.defaults.cells_defaults, M.cells_init);
    f(spec);
    await drawAll();
    if (!lastLay) throw new Error("no layout");
  } catch (e) { out.errors.push(name + ": " + (e.stack || e)); }
}
// 3. column preparation in the UI: palette and marker range
// cells start switched off; "show cells" turns them on with the files given to compose
out.cellsStart = BASE.cells; spec = clone(BASE); cellsStash = cellsInit();
$("cellsOn").onchange({ target: { checked: true } });
out.cellsOn = clone(spec.cells);
spec.cells.color_by = "cluster"; spec.cells.column = "cluster"; prepareColumn();
await new Promise((r) => setTimeout(r, 100));
out.palette = spec.cells.palette;
spec.cells.palette.other = ""; spec.cells.legend = true;
out.legendCluster = legendInfo();
spec.cells.color_by = "marker"; spec.cells.column = "CD3:cell:mean"; prepareColumn();
await new Promise((r) => setTimeout(r, 100));
out.vrange = [spec.cells.vmin, spec.cells.vmax];
spec.cells.vmin = null; spec.cells.vmax = null;
out.legendMarker = legendInfo();
// 4. arrows: a click on a single panel of the inset lands at the same image point; shift-click removes it
spec = clone(BASE); spec.cells = null; spec.panels.singles = "below"; spec.panels.singles_view = "inset";
spec.extra_channels = [{ name: "Ki67", label: "Ki67", min: 0, max: 50000, gamma: 1 }];
await drawAll();
out.nSingles = lastLay.singles.length;
const r0 = lastLay.singles[2], centre = [r0[0] + r0[2] / 2, r0[1] + r0[3] / 2];
const hit = figToImage(centre);
addArrow(hit.p, null);
await drawAll();
out.arrow = clone(spec.arrows.items);
out.removed = removeArrowNear(centre) && spec.arrows.items.length === 0;
// moving a channel between the coloured image and the grey panels
spec.extra_channels = []; $("addTo").value = "extra";
setAdvanced(false); addChannel("Ki67"); out.basicAdd = [spec.channels.length, spec.extra_channels.length];  // basic: into the colour image
spec.channels.pop(); setAdvanced(true); addChannel("Ki67");
out.extraNames = spec.extra_channels.map((c) => c.name);
// 5. single panels only: no main panel, a scale bar on the first panel; drawing an inset shows the main image again
spec = clone(BASE); spec.cells = null; spec.panels.main = false; spec.scalebar.singles = false;
await drawAll();
out.facets = { main: lastLay.main, n: lastLay.singles.length, W: lastLay.W, right: Math.max(...lastLay.singles.map(r => r[0] + r[2])) };
setDrawing(true); await drawAll(); out.drawingMain = !!lastLay.main; setDrawing(false); await drawAll();
out.afterDrawing = lastLay.main;
out.infoSingles = $("sizeinfo").innerHTML;
// 6. the note in basic mode names advanced settings in use
setAdvanced(false); spec.arrows = merge(M.defaults.arrows_defaults, { items: [{ x: 1, y: 1 }] }); out.inUse = advancedInUse(spec);
// 7. the controls: every kind of input sets the spec value it stands for
spec = clone(BASE);
const ctl = (k, props) => applyControl(Object.assign({ dataset: { k }, tagName: "INPUT", type: "text", value: "" }, props));
ctl("panels.singles_names", { type: "checkbox", checked: false });
ctl("scalebar.show", { type: "checkbox", checked: false });
ctl("scalebar.singles", { tagName: "SELECT", dataset: { k: "scalebar.singles", json: "1" }, value: "false" });
ctl("panels.main", { tagName: "SELECT", dataset: { k: "panels.main", json: "1" }, value: "false" });
ctl("view.rotate", { tagName: "SELECT", dataset: { k: "view.rotate", num: "1" }, value: "90" });
ctl("style.gap_mm", { type: "number", value: "2.5" });
ctl("output.width_mm", { type: "number", value: "" });   // emptied while typing: unchanged
ctl("style.font", { value: "Helvetica" });
ctl("labels.position", { tagName: "SELECT", value: "left" });
out.controls = { names: spec.panels.singles_names, show: spec.scalebar.show, sbSingles: spec.scalebar.singles, main: spec.panels.main,
  rotate: spec.view.rotate, gap: spec.style.gap_mm, width: spec.output.width_mm, font: spec.style.font, labels: spec.labels.position };
ctl("panels.singles_names", { type: "checkbox", checked: true }); out.namesBack = spec.panels.singles_names;
// 8. colour set buttons
spec = clone(BASE); $("bCYM").onclick(); out.cym = spec.channels.map((c) => c.color);
$("bRGB").onclick(); out.rgb = spec.channels.map((c) => c.color);
// 9. "add all as greyscale" (all channels on the board, as filtered); switching a card's marker in place
spec = clone(BASE); spec.cells = null; setAdvanced(false);
$("filter").value = "zzz"; out.noneToAdd = otherNames().length;
$("filter").value = "ki"; addAllGrey();
out.allGrey = { extras: spec.extra_channels.map((c) => c.name), range: [spec.extra_channels[0].min, spec.extra_channels[0].max],
  singles: spec.panels.singles, advanced, left: otherNames().length };
await drawAll(); out.allGreySingles = lastLay.singles.length;
$("filter").value = "";
spec = clone(BASE); spec.cells = null; spec.channels[1].gamma = 2; spec.channels[1].label = "CD3 T cells";
const colBefore = spec.channels[1].color;
out.cardOptions = channelCard(spec.channels[0], 0, spec.channels, false).innerHTML.match(/<option[^>]*>[^<]*/g);
switchMarker(spec.channels[1], "Ki67"); switchMarker(spec.channels[1], "no such marker"); switchMarker(spec.channels[1], "DAPI");
const sw = spec.channels[1];
out.switched = { names: spec.channels.map((c) => c.name), label: sw.label, colour: sw.color === colBefore, range: [sw.min, sw.max], gamma: sw.gamma };
await drawAll(); out.switchedSingles = lastLay.singles ? lastLay.singles.length : 0;
// 10. bold channel names; a scale bar without its length, which the information line gives
spec = clone(BASE); spec.cells = null; spec.labels.bold = true; spec.scalebar.text = false; spec.scalebar.length_um = 50;
const calls = $("fig")._calls; calls.text.length = 0;
await drawAll();
out.noBarText = calls.text.filter((t) => t.includes("µm"));
out.info = $("sizeinfo").innerHTML;
console.log(JSON.stringify(out));
"""


def _chunks(html):
    out = {}
    for key, b64 in re.findall(r'<script type="application/octet-stream" id="d:([^"]+)">([^<]*)</script>', html):
        out[key] = gzip.decompress(base64.b64decode(b64))
    return out


@pytest.mark.skipif(_js_runtime() is None, reason="needs deno or node")
def test_composer_runs(data, tmp_path):
    out = build_composer("img.ome.tif", "c.html", region_geojson="regions.geojson", region_name="R1",
                         inset_geojson="regions.geojson", inset_name="zoom", mask_path="labels.tif",
                         tables=["cells.csv"], channels=["DAPI", "CD3"], preview_px=120)
    html = out.read_text()
    man = json.loads(re.search(r"const M = (\{.*?\});\n", html, re.S).group(1))
    script = re.search(r'<script>\n("use strict";.*)</script>', html, re.S).group(1)
    data_map = {f"d:{k}": v for k, v in re.findall(r'id="d:([^"]+)">([^<]*)</script>', html)}
    js = STUB.replace("__DATA__", json.dumps(data_map)) + script.replace('"use strict";', "", 1) + TEST
    f = tmp_path / "run.mjs"
    f.write_text(js)
    res = subprocess.run([*_js_runtime(), str(f)], capture_output=True, text=True, timeout=120)
    assert res.returncode == 0, res.stderr[-3000:]
    r = json.loads(res.stdout.strip().splitlines()[-1])
    assert r["errors"] == [], "\n".join(r["errors"])
    assert r["cym"] == ["#00ffff", "#ffff00"] and r["rgb"] == ["#ff0000", "#00ff00"]  # two channels shown
    # cells start switched off; "show cells" switches them on with the mask and table given to compose
    assert r["cellsStart"] is None and man["spec"].get("cells") is None
    assert r["cellsOn"]["mask"]["path"] == "labels.tif" and r["cellsOn"]["tables"] == ["cells.csv"]
    assert r["cellsOn"]["style"] == man["defaults"]["cells_defaults"]["style"]
    assert "__LOGO_SVG__" not in html and "Quattropak</title>" in html
    # a click in the middle of a single panel of the inset adds an arrow at the inset's centre
    assert r["nSingles"] == 3  # DAPI, CD3 and the grey Ki67
    a = r["arrow"]
    assert len(a) == 1 and a[0]["group"] == 0 and a[0]["angle"] == 135
    assert abs(a[0]["x"] - 140) < 0.11 and abs(a[0]["y"] - 130) < 0.11
    assert r["removed"] and r["extraNames"] == ["Ki67"] and r["basicAdd"] == [3, 0]
    f = r["facets"]
    assert f["main"] is None and f["n"] == 2 and f["right"] == pytest.approx(f["W"])
    assert r["drawingMain"] and r["afterDrawing"] is None
    assert "single panels only, no main image" in r["inUse"] and "1 arrow" in r["inUse"]
    # controls: checkboxes switch off and on, true/false lists give booleans, hiding the main image
    # puts the scale bar on the first panel
    assert r["controls"] == {"names": False, "show": False, "sbSingles": "first", "main": False, "rotate": 90, "gap": 2.5,
                             "width": 180, "font": "Helvetica", "labels": "left"} and r["namesBack"] is True
    # "add all as greyscale" adds what the board lists (here filtered to Ki67) as grey panels, with the
    # auto range, shows single panels and the advanced settings where grey panels are edited
    ki_auto = man["auto"]["Ki67"]
    assert r["noneToAdd"] == 0
    assert r["allGrey"] == {"extras": ["Ki67"], "range": ki_auto, "singles": "below", "advanced": True, "left": 0}
    assert r["allGreySingles"] == 3
    # a card's marker list: its own marker (selected) and the unused ones, not the other card's
    assert r["cardOptions"] == ["<option selected>DAPI", "<option>Ki67"]
    # switching keeps place and colour, takes the new marker's name and auto range; unknown markers and
    # markers already in the figure are ignored
    # without the length on the bar, the information line gives it (main image and inset; single panels only)
    assert r["noBarText"] == []
    assert re.search(r"Scale bar: <b>50 µm</b>; inset: <b>\d+ µm</b>\.$", r["info"])
    assert re.search(r"Scale bar on the single-channel panels: <b>\d+ µm</b>\.$", r["infoSingles"])
    assert r["switched"] == {"names": ["DAPI", "Ki67"], "label": "Ki67", "colour": True, "range": ki_auto, "gamma": 1}

    # main panel = Python composite of the same preview data, rotated 90 and mirrored
    ch = _chunks(html)
    pw, ph = man["preview"]["w"], man["preview"]["h"]
    spec = normalize(r["spec1"])
    planes = [np.frombuffer(ch[f"ch:{man['image']['channels'].index(c['name'])}"], np.uint16).reshape(ph, pw).astype(np.float32)
              for c in spec["channels"]]
    pm = np.frombuffer(ch["pmask"], np.uint8).reshape(ph, pw).astype(bool)
    planes = [np.where(pm, a, 0) for a in planes]
    want = View(pw, ph, 90, True).array(composite(planes, spec["channels"]))
    got = np.asarray(r["main"]["rgb"], np.float32).reshape(r["main"]["h"], r["main"]["w"], 3)
    assert np.allclose(got, want, atol=1e-5)

    # palette, marker range and legends agree with the renderer
    df = load_tables(["cells.csv"])
    assert set(r["palette"]) == set(df["cluster"].unique())
    s = json.loads(json.dumps(man["spec"]))
    s["cells"] = dict(man["cells_init"])
    s["cells"].update({"color_by": "cluster", "column": "cluster", "palette": {**r["palette"], "other": ""}, "legend": True})
    s = normalize(s)
    mask = Mask("labels.tif", (300, 400))
    geom = s["region"]["geometry"]
    bbox = tuple(s["region"]["bbox_px"])
    reg = cells_in_region(s, df, mask, bbox, geom)
    py = legend_info(s, reg)
    assert py["entries"] == r["legendCluster"]["entries"] and py["colors"] == r["legendCluster"]["colors"]
    s["cells"].update({"color_by": "marker", "column": "CD3:cell:mean", "vmin": None, "vmax": None})
    py = legend_info(s, reg)
    assert py["ticks"] == r["legendMarker"]["ticks"]
    assert np.allclose(r["vrange"], py["range"], rtol=1e-3)


BATCH_TEST = r"""
const rec = [];
const _tc = toCanvas;
toCanvas = (rgb, w, h) => { rec.push({ w, h, rgb }); return _tc(rgb, w, h); };
for (let i = 0; i < 300 && !lastLay; i++) await new Promise((r) => setTimeout(r, 20));
if (!lastLay) throw new Error("composer did not start");
await new Promise((r) => setTimeout(r, 50));
const out = { errors: [] };
out.first = { item: batchItem, image: M.image.name, region: spec.region.name, inset: spec.inset && spec.inset.placement,
  W: lastLay.W, channels: chanList(), cells: !!spec.cells };
// the look is changed while the first figure is shown ...
spec.channels[1].max = 12345; spec.labels.position = "left"; spec.region.outline = true;
// ... and stays when the next figure is shown, with that figure's own image, region and inset
await selectItem(1);
rec.length = 0; await drawAll();
out.second = { item: batchItem, image: M.image.name, region: spec.region.type, outline: spec.region.outline, inset: spec.inset,
  max: spec.channels[1].max, dapiMax: spec.channels[0].max, labels: spec.labels.position, W: lastLay.W, ratio: batchRatio, cells: spec.cells,
  main: { w: rec[0].w, h: rec[0].h, rgb: Array.from(rec[0].rgb) }, header: $("hmeta").textContent };
$("bPrev").onclick(); await new Promise((r) => setTimeout(r, 100)); await drawAll();
out.back = { item: batchItem, region: spec.region.name, inset: spec.inset && spec.inset.bbox_px, cells: !!spec.cells };
out.saved = cleanSpec();
out.drawDisabled = $("bDraw").disabled && $("bArrow").disabled;
console.log(JSON.stringify(out));
"""


@pytest.mark.skipif(_js_runtime() is None, reason="needs deno or node")
def test_batch_preview_runs(data, tmp_path):
    """quattropak batch --preview: one composer for every figure of a batch."""
    from conftest import base_spec, make_image
    from quattropak.batch import build_batch_preview
    from quattropak.spec import save_spec

    make_image(data["dir"] / "other.ome.tif", h=200, w=250, px=0.25, seed=3)
    tpl = base_spec(inset={"bbox_px": [10, 10, 60, 60], "placement": "top-right"},
                    cells={"mask": {"path": "labels.tif"}, "tables": ["cells.csv"], "style": "outline"},
                    output={"basename": "fig", "width_mm": 100, "dpi": 100, "formats": ["png"]})
    save_spec(tpl, "figure.json")
    (data["dir"] / "items.csv").write_text("image,region,inset,DAPI.max\n"
                                           "img.ome.tif,regions.geojson#R1,regions.geojson#zoom,\n"
                                           "other.ome.tif,full,,22222\n")
    out = build_batch_preview("figure.json", "items.csv", preview_px=120)
    assert out.name == "fig_preview.html"
    html = out.read_text()
    man = json.loads(re.search(r"const M = (\{.*?\});\n", html, re.S).group(1))
    ch = _chunks(html)
    assert "b0:ch:0" in ch and "b1:ch:1" in ch and "b0:ch:2" not in ch   # only the template's channels (not Ki67)
    assert "b0:in:0" in ch and "b1:in:0" not in ch and "b0:lab" in ch
    items = man["batch"]["items"]
    assert [i["name"] for i in items] == ["img_R1", "other"] and man["batch"]["channels"] == ["DAPI", "CD3"]
    script = re.search(r'<script>\n("use strict";.*)</script>', html, re.S).group(1)
    data_map = {f"d:{k}": v for k, v in re.findall(r'id="d:([^"]+)">([^<]*)</script>', html)}
    js = STUB.replace("__DATA__", json.dumps(data_map)) + script.replace('"use strict";', "", 1) + BATCH_TEST
    f = tmp_path / "run.mjs"
    f.write_text(js)
    res = subprocess.run([*_js_runtime(), str(f)], capture_output=True, text=True, timeout=120)
    assert res.returncode == 0, res.stderr[-3000:]
    r = json.loads(res.stdout.strip().splitlines()[-1])
    assert r["first"] == {"item": 0, "image": "img.ome.tif", "region": "R1", "inset": "top-right",
                          "W": pytest.approx(100), "channels": ["DAPI", "CD3"], "cells": True}
    s2 = r["second"]
    assert s2["item"] == 1 and s2["image"] == "other.ome.tif" and s2["region"] == "full" and s2["inset"] is None
    assert s2["max"] == 12345 and s2["labels"] == "left" and s2["outline"] is True   # the look carries over
    assert s2["cells"] is None                     # this image has no cell files
    assert s2["dapiMax"] == 22222 and items[1]["limits"] == [[0, 0, 22222]]   # its own DAPI range
    assert s2["ratio"] == pytest.approx(items[1]["width_ratio"]) and s2["ratio"] < 1   # same scale as the render
    assert s2["W"] == pytest.approx(100 * s2["ratio"]) and "2 of 2, other" in s2["header"]
    # the second figure's main panel is the composite of its own preview data
    pw, ph = items[1]["preview"]["w"], items[1]["preview"]["h"]
    chans = [dict(c, max=12345) if c["name"] == "CD3" else dict(c, max=22222) for c in normalize(tpl)["channels"]]
    planes = [np.frombuffer(ch[f"b1:ch:{i}"], np.uint16).reshape(ph, pw).astype(np.float32) for i in (0, 1)]
    got = np.asarray(s2["main"]["rgb"], np.float32).reshape(s2["main"]["h"], s2["main"]["w"], 3)
    assert np.allclose(got, composite(planes, chans), atol=1e-5)
    assert r["back"] == {"item": 0, "region": "R1", "inset": [100, 100, 180, 160], "cells": True}
    # saving gives the template again, with the new look: it renders the batch as before
    saved = normalize(r["saved"])
    assert saved["image"]["path"] == "img.ome.tif" and saved["region"]["type"] == "full"
    assert saved["region"]["outline"] is True and saved["inset"]["bbox_px"] == [10, 10, 60, 60]
    assert saved["cells"]["mask"]["path"] == "labels.tif" and saved["cells"]["style"] == "outline"
    assert saved["channels"][1]["max"] == 12345 and saved["output"]["basename"] == "fig"
    assert r["drawDisabled"] is True


RENAME_TEST = r"""
for (let i = 0; i < 300 && !lastLay; i++) await new Promise((r) => setTimeout(r, 20));
if (!lastLay) throw new Error("composer did not start");
const out = {};
out.first = spec.channels.map((c) => c.name);
await selectItem(1); await drawAll();
out.second = spec.channels.map((c) => [c.name, c.label]); out.list = chanList();
out.saved = cleanSpec().channels.map((c) => c.name);
await selectItem(0); await drawAll();
out.back = spec.channels.map((c) => c.name);
console.log(JSON.stringify(out));
"""


@pytest.mark.skipif(_js_runtime() is None, reason="needs deno or node")
def test_batch_preview_renamed_channel(data, tmp_path):
    """A channel named differently in one image (--rename CD3e=CD3) is shown from that image's data."""
    import tifffile
    from conftest import base_spec
    from quattropak.batch import build_batch_preview
    from quattropak.spec import save_spec

    tifffile.imwrite("renamed.ome.tif", tifffile.imread("img.ome.tif"), photometric="minisblack", ome=True,
                     metadata={"axes": "CYX", "Channel": {"Name": ["DAPI", "CD3e", "Ki67"]},
                               "PhysicalSizeX": 0.5, "PhysicalSizeY": 0.5})
    save_spec(base_spec(output={"basename": "fig", "width_mm": 100, "dpi": 100, "formats": ["png"]}), "figure.json")
    out = build_batch_preview("figure.json", [{"image": "img.ome.tif"}, {"image": "renamed.ome.tif"}],
                              preview_px=100, rename={"CD3e": "CD3"})
    html = out.read_text()
    script = re.search(r'<script>\n("use strict";.*)</script>', html, re.S).group(1)
    data_map = {f"d:{k}": v for k, v in re.findall(r'id="d:([^"]+)">([^<]*)</script>', html)}
    f = tmp_path / "run.mjs"
    f.write_text(STUB.replace("__DATA__", json.dumps(data_map)) + script.replace('"use strict";', "", 1) + RENAME_TEST)
    res = subprocess.run([*_js_runtime(), str(f)], capture_output=True, text=True, timeout=120)
    assert res.returncode == 0, res.stderr[-3000:]
    r = json.loads(res.stdout.strip().splitlines()[-1])
    assert r["first"] == ["DAPI", "CD3"] and r["back"] == ["DAPI", "CD3"]
    assert r["second"] == [["DAPI", "DAPI"], ["CD3e", "CD3"]] and r["list"] == ["DAPI", "CD3e"]
    assert r["saved"] == ["DAPI", "CD3"]          # the template keeps its own channel names
