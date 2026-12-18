"""Cell types from vollmilch (its config's cell_labels, written to vollmilch_out/cell_labels.parquet):
picked up by --vollmilch, cells without a label drawn as a grey NA category that can be switched off,
one palette for every figure of a batch, a warning when the labels CSV changed since."""
import json
import logging
import os
import re
import subprocess

import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
import pytest
import tifffile

from conftest import base_spec
from quattropak.batch import expand_batch, vollmilch_items
from quattropak.cells import NA_COLOR, PALETTE, categories, cell_colors, fill_palette, load_tables
from quattropak.compose import build_composer
from quattropak.render import prepare
from quattropak.spec import save_spec
from quattropak import vollmilch as V
from test_layout import _js_runtime

TYPES = {"S1": ["T cell", "B cell"], "S2": ["T cell", "Macrophage"]}


def _vollmilch(data, csv_mtime=None):
    """Two samples on img.ome.tif, every cell in cells.parquet, cell types for all but every 4th cell
    (as vollmilch writes them: cell_id, celltype; source CSV and its date in the metadata)."""
    lab, d = data["lab"], data["dir"]
    ids = np.unique(lab)[1:]
    rows = []
    for s, bbox in (("S1", [0, 150, 0, 200]), ("S2", [150, 300, 200, 400])):
        sd = d / "vollmilch_out" / "samples" / s
        sd.mkdir(parents=True)
        (sd / "meta.json").write_text(json.dumps({"sample": s, "name": s, "bbox": bbox, "image_path": str(d / "img.ome.tif")}))
        y0, y1, x0, x1 = bbox
        tifffile.imwrite(sd / "cell_labels.tif", lab[y0:y1, x0:x1])
        pd.DataFrame({"cell_id": [f"{s}:{i}" for i in ids], "sample": s, "object_id": ids}).to_parquet(sd / "cells.parquet")
        rows += [(f"{s}:{i}", TYPES[s][i % 2]) for i in ids if i % 4]
    src = d / "celltypes.csv"
    pd.DataFrame(rows, columns=["cell_id", "celltype"]).to_csv(src, index=False)
    if csv_mtime is not None:
        os.utime(src, (csv_mtime, csv_mtime))
    t = pa.Table.from_pandas(pd.DataFrame(rows, columns=["cell_id", "celltype"]), preserve_index=False)
    meta = {"sources": [{"path": str(src.resolve()), "mtime": src.stat().st_mtime}]}
    t = t.replace_schema_metadata({b"vollmilch.cell_labels": json.dumps(meta).encode()})
    pq.write_table(t, d / "vollmilch_out" / "cell_labels.parquet")
    V._warned.clear()
    return ids


def test_vollmilch_sample_reads_cell_labels(data):
    ids = _vollmilch(data)
    v = V.vollmilch_sample(".", "S2")
    assert [os.path.basename(t) for t in v["tables"]] == ["cells.parquet", "cell_labels.parquet"]
    df = load_tables(v["tables"], sample="S2")
    assert len(df) == len(ids) and set(df["celltype"].dropna()) == {"T cell", "Macrophage"}
    assert df["celltype"].isna().sum() == sum(1 for i in ids if i % 4 == 0)
    assert categories(df["celltype"]) == ["Macrophage", "T cell", "NA"]   # NA last
    # given again with --cells: not joined twice
    v = V.vollmilch_sample(".", "S2", ["vollmilch_out/cell_labels.parquet"])
    assert len(v["tables"]) == 2


def test_stale_labels_warning(data, caplog):
    _vollmilch(data)
    src = data["dir"] / "celltypes.csv"
    with caplog.at_level(logging.WARNING, logger="quattropak"):
        V.vollmilch_sample(".", "S1")
    assert "changed after vollmilch wrote" not in caplog.text
    os.utime(src, (src.stat().st_mtime + 60,) * 2)
    V._warned.clear()
    with caplog.at_level(logging.WARNING, logger="quattropak"):
        V.vollmilch_sample(".", "S1")
        V.vollmilch_sample(".", "S2")
    assert caplog.text.count("celltypes.csv changed after vollmilch wrote") == 1


def test_text_column_named_label_is_not_the_id(data):
    pd.DataFrame({"cell_id": ["S1:1", "S1:2"], "label": ["T cell", "B cell"]}).to_csv("l.csv", index=False)
    df = load_tables(["l.csv"])
    assert df.index.tolist() == [1, 2] and df["label"].tolist() == ["T cell", "B cell"]


def test_na_cells_grey_and_switchable(data):
    _vollmilch(data)
    v = V.vollmilch_sample(".", "S1")
    cells = {"mask": {"path": v["mask"]}, "tables": v["tables"], "sample": "S1", "color_by": "cluster",
             "column": "celltype", "style": "fill", "legend": True}
    p = prepare(base_spec(region=v["region"], cells=cells))
    try:
        assert p.legend["entries"][-1] == "NA" and p.legend["colors"][-1] == NA_COLOR
        ids, rgb, ok = cell_colors(p.cells_df, p.spec["cells"])
        na = p.cells_df["celltype"].isna().to_numpy()
        assert na.any() and ok[na].all() and np.allclose(rgb[na], [0xbd / 255] * 3)
    finally:
        p.img.close()
    p = prepare(base_spec(region=v["region"], cells={**cells, "palette": {"NA": ""}}))
    try:
        assert "NA" not in p.legend["entries"]
        ids, rgb, ok = cell_colors(p.cells_df, p.spec["cells"])
        assert not ok[p.cells_df["celltype"].isna().to_numpy()].any()
    finally:
        p.img.close()


def test_fill_palette_never_reuses_a_colour():
    pal = fill_palette({"T cell": PALETTE[0], "B cell": PALETTE[1], "Off": ""}, ["B cell", "Macrophage", "Off", "T cell", "NA"])
    assert pal == {"T cell": PALETTE[0], "B cell": PALETTE[1], "Off": "", "Macrophage": PALETTE[2], "NA": NA_COLOR}
    assert fill_palette(None, ["a", "b"]) == {"a": PALETTE[0], "b": PALETTE[1]}


def test_batch_one_palette_for_all_samples(data):
    """The template knows S1's cell types; S2's Macrophage gets a colour the template does not use,
    the same in every figure."""
    _vollmilch(data)
    v = V.vollmilch_sample(".", "S1")
    save_spec(base_spec(region=v["region"], cells={
        "mask": {"path": v["mask"]}, "tables": v["tables"], "sample": "S1", "color_by": "cluster", "column": "celltype",
        "style": "fill", "palette": {"B cell": PALETTE[0], "T cell": PALETTE[2]}},
        output={"basename": "fig", "width_mm": 80, "dpi": 100, "formats": ["png"]}), "figure.json")
    b = expand_batch("figure.json", vollmilch_items("."))
    pals = [x.spec["cells"]["palette"] for x in b]
    assert pals[0] == pals[1] == {"B cell": PALETTE[0], "T cell": PALETTE[2], "Macrophage": PALETTE[1], "NA": NA_COLOR}


@pytest.mark.skipif(_js_runtime() is None, reason="needs deno or node")
def test_composer_na_level_and_colours_match_python(data, tmp_path):
    from test_composer_runtime import STUB

    _vollmilch(data)
    v = V.vollmilch_sample(".", "S1")
    out = build_composer(v["image"], "c.html", mask_path=v["mask"], tables=v["tables"], sample="S1", preview_px=120)
    html = out.read_text()
    man = json.loads(re.search(r"const M = (\{.*?\});\n", html, re.S).group(1))
    col = next(c for c in man["cells"]["columns"] if c["name"] == "celltype")
    assert col["levels"] == ["B cell", "T cell", "NA"]
    script = re.search(r'<script>\n("use strict";.*)</script>', html, re.S).group(1)
    data_map = {f"d:{k}": v for k, v in re.findall(r'id="d:([^"]+)">([^<]*)</script>', html)}
    partial = {"T cell": PALETTE[0], "Off": ""}
    levels = ["B cell", "Macrophage", "Off", "T cell", "NA"]
    test = ("for (let i = 0; i < 300 && !lastLay; i++) await new Promise((r) => setTimeout(r, 20));\n"
            f"console.log(JSON.stringify({{a: levelColors({json.dumps(levels)}, {json.dumps(partial)}), "
            f"b: levelColors({json.dumps(levels)}, {{}})}}));\n")
    js = STUB.replace("__DATA__", json.dumps(data_map)) + script.replace('"use strict";', "", 1) + test
    f = tmp_path / "run.mjs"
    f.write_text(js)
    res = subprocess.run([*_js_runtime(), str(f)], capture_output=True, text=True, timeout=120)
    assert res.returncode == 0, res.stderr[-3000:]
    r = json.loads(res.stdout.strip().splitlines()[-1])
    assert r["a"] == [fill_palette(partial, levels)[lv] for lv in levels]
    assert r["b"] == [fill_palette({}, levels)[lv] for lv in levels]
