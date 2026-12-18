"""quattropak batch: one template spec rendered for many images and regions."""
import csv
import json

import numpy as np
import pytest
import tifffile

from conftest import base_spec, make_image
from quattropak.batch import BatchError, _ref_panel, expand_batch, read_items, regions_items, render_batch
from quattropak.spec import normalize
from quattropak.cli import main
from quattropak.render import prepare
from quattropak.spec import save_spec


def template(**over):
    s = base_spec(output={"basename": "fig", "width_mm": 80, "dpi": 100, "formats": ["png"]}, **over)
    save_spec(s, "figure.json")
    return s


def um_per_mm(spec):
    p = prepare(spec)
    try:
        w, um = _ref_panel(p, p.lay)
    finally:
        p.img.close()
    return um / w


def summary(path):
    with open(path, newline="") as fh:
        return list(csv.DictReader(fh))


def test_csv_batch_regions_boxes_and_insets(data):
    template(inset={"bbox_px": [10, 10, 50, 50]}, arrows={"items": [{"x": 150, "y": 120}]})
    make_image(data["dir"] / "other.ome.tif", h=200, w=250, px=0.25, seed=3)
    (data["dir"] / "items.csv").write_text(
        "name,image,region,inset\n"
        ",img.ome.tif,regions.geojson#R1,\n"
        "box,img.ome.tif,\"100,100,200,180\",regions.geojson#zoom\n"
        "\n"
        "other,other.ome.tif,full,\"20,20,60,60\"\n")
    res = render_batch("figure.json", "items.csv")
    assert [r.name for r in res] == ["img_R1", "box", "other"] and all(r.status == "rendered" for r in res)
    out = data["dir"] / "figures" / "fig"
    for n in ("img_R1", "box", "other"):
        assert (out / f"fig_{n}.png").exists() and (out / "suppl" / f"fig_{n}_legend.txt").exists()
    specs = {n: json.loads((out / "suppl" / f"fig_{n}.spec.json").read_text()) for n in ("img_R1", "box", "other")}
    # the look comes from the template, the image-bound parts from the item
    assert all(s["channels"][1]["max"] == 30000 and s["channels"][1]["gamma"] == 0.8 for s in specs.values())
    assert specs["img_R1"]["region"]["name"] == "R1" and specs["img_R1"]["inset"] is None
    assert specs["box"]["region"]["bbox_px"] == [100, 100, 200, 180]
    assert specs["box"]["inset"]["bbox_px"] == [100, 100, 180, 160] and specs["box"]["inset"]["placement"] == "side"
    assert specs["other"]["image"]["shape"] == [3, 200, 250] and specs["other"]["image"]["pixel_size_um"] == 0.25
    assert specs["img_R1"]["arrows"]["items"] and specs["other"]["arrows"] is None   # arrows only on their own image
    # same scale: the widest region (R1, 180 µm) keeps the template's width, the others are narrower
    widths = {n: s["output"]["width_mm"] for n, s in specs.items()}
    assert widths["img_R1"] == 80 and widths["box"] < 80 and widths["other"] < 80
    scales = [um_per_mm(s) for s in specs.values()]
    assert max(scales) / min(scales) < 1.001
    L = {s["scalebar"]["length_um"] for s in specs.values()}
    assert len(L) == 1 and L.pop() > 0          # one scale bar length for the whole batch
    rows = summary(out / "fig_batch.csv")
    assert [r["status"] for r in rows] == ["rendered"] * 3 and rows[1]["region"] == "100,100,200,180"
    # a rendered item's spec is a normal spec
    main(["render", str(out / "suppl" / "fig_box.spec.json"), "-o", "again/box.png"])
    assert (data["dir"] / "again" / "box.png").exists()


def test_same_width(data):
    template()
    items = [{"image": "img.ome.tif", "region": "regions.geojson#R1"},
             {"image": "img.ome.tif", "region": "regions.geojson#zoom"}]
    assert [b.spec["output"]["width_mm"] for b in expand_batch("figure.json", items, same_scale=False)] == [80, 80]
    b = expand_batch("figure.json", items, width_mm=100)
    assert b[0].spec["output"]["width_mm"] == 100 and b[1].spec["output"]["width_mm"] < 50


def test_regions_cli_keeps_template_cells(data, capsys):
    template(cells={"mask": {"path": "labels.tif"}, "tables": ["cells.csv"], "color_by": "cluster",
                    "column": "cluster", "style": "outline"})
    main(["batch", "figure.json", "--regions", "regions.geojson", "--dry-run"])
    out = capsys.readouterr().out
    assert "R1" in out and "zoom" in out and "2 figures checked" in out
    assert not (data["dir"] / "figures").exists()
    main(["batch", "figure.json", "--regions", "regions.geojson", "--region-names", "zoom", "--format", "pdf"])
    s = json.loads((data["dir"] / "figures" / "fig" / "suppl" / "fig_zoom.spec.json").read_text())
    assert s["cells"]["mask"]["path"] == "labels.tif" and s["cells"]["tables"] == ["cells.csv"]
    assert (data["dir"] / "figures" / "fig" / "fig_zoom.pdf").exists()
    assert "Cells: cells coloured by cluster" in (data["dir"] / "figures" / "fig" / "suppl" / "fig_zoom_legend.txt").read_text()


def test_all_problems_reported_before_rendering(data):
    template()
    tifffile.imwrite("nochan.ome.tif", np.zeros((1, 50, 50), np.uint16), ome=True,
                     metadata={"axes": "CYX", "Channel": {"Name": ["DAPI"]}, "PhysicalSizeX": 0.5, "PhysicalSizeY": 0.5})
    (data["dir"] / "items.csv").write_text(
        "image,region\n"
        "img.ome.tif,regions.geojson#R1\n"
        "nochan.ome.tif,full\n"
        "img.ome.tif,\"500,500,600,600\"\n"
        "missing.ome.tif,full\n"
        "img.ome.tif,regions.geojson#nope\n")
    with pytest.raises(BatchError) as e:
        render_batch("figure.json", "items.csv")
    p = e.value.problems
    assert len(p) == 4
    assert p[0].startswith("row 3:") and "'CD3'" in p[0]
    assert p[1].startswith("row 4:") and "outside the image" in p[1]
    assert p[2].startswith("row 5:") and "missing.ome.tif not found" in p[2]
    assert p[3].startswith("row 6:") and "nope" in p[3]
    assert not (data["dir"] / "figures").exists()
    with pytest.raises(SystemExit, match="5 problems|4 problems"):
        main(["batch", "figure.json", "items.csv"])


def test_bad_tables(data):
    (data["dir"] / "a.csv").write_text("image,regoin\nimg.ome.tif,full\n")
    with pytest.raises(ValueError, match="unknown column 'regoin'"):
        read_items("a.csv")
    (data["dir"] / "b.csv").write_text("image,region\nimg.ome.tif,10,10,50,50\n")
    with pytest.raises(ValueError, match="in quotes"):
        read_items("b.csv")
    (data["dir"] / "c.tsv").write_text("name\timage\tregion\nx\timg.ome.tif\t10,10,50,50\n")
    items, where, _ = read_items("c.tsv")
    assert items == [{"name": "x", "image": "img.ome.tif", "region": "10,10,50,50"}] and where == ["row 2"]


def test_failed_item_does_not_stop_the_batch(data, monkeypatch):
    import quattropak.render as R

    template()
    real = R.render

    def flaky(spec, out_base=None, **kw):
        if spec["region"].get("name") == "zoom":
            raise RuntimeError("disk full")
        return real(spec, out_base=out_base, **kw)

    monkeypatch.setattr(R, "render", flaky)
    with pytest.raises(SystemExit, match="1 of 2 figures failed: zoom"):
        main(["batch", "figure.json", "--regions", "regions.geojson"])
    rows = summary(data["dir"] / "figures" / "fig" / "fig_batch.csv")
    assert [(r["name"], r["status"], r["error"]) for r in rows] == [("R1", "rendered", ""), ("zoom", "failed", "disk full")]
    with pytest.raises(RuntimeError):
        render_batch("figure.json", [{"image": "img.ome.tif", "region": "regions.geojson#zoom"}], stop_on_error=True)
    monkeypatch.setattr(R, "render", real)
    main(["batch", "figure.json", "--regions", "regions.geojson", "--only", "zoom"])
    assert (data["dir"] / "figures" / "fig" / "fig_zoom.png").exists()
    with pytest.raises(SystemExit, match="no item named 'zom'"):
        main(["batch", "figure.json", "--regions", "regions.geojson", "--only", "zom"])


def test_vollmilch_samples(data):
    template(cells={"color_by": "none", "style": "outline", "mask": {"path": "labels.tif"}})
    make_image(data["dir"] / "roi2.ome.tif", h=120, w=160, seed=5)
    for s, img, bbox in (("S1", "img.ome.tif", [20, 280, 30, 370]), ("S2", "roi2.ome.tif", [0, 120, 0, 160])):
        sd = data["dir"] / "vollmilch_out" / "samples" / s
        sd.mkdir(parents=True)
        (sd / "meta.json").write_text(json.dumps({"sample": s, "name": s, "bbox": bbox,
                                                  "image_path": str(data["dir"] / img)}))
        y0, y1, x0, x1 = bbox
        tifffile.imwrite(sd / "cell_labels.tif", data["lab"][y0:y1, x0:x1])
    main(["batch", "figure.json", "--vollmilch", ".", "--samples", "all"])
    out = data["dir"] / "figures" / "fig"
    assert (out / "fig_S1.png").exists() and (out / "fig_S2.png").exists()
    s2 = json.loads((out / "suppl" / "fig_S2.spec.json").read_text())
    assert s2["region"]["bbox_px"] == [0, 0, 160, 120] and s2["cells"]["mask"]["path"].endswith("S2/cell_labels.tif")
    with pytest.raises(SystemExit, match="no sample 'S3'"):
        main(["batch", "figure.json", "--vollmilch", ".", "--samples", "S1,S3"])


def test_batch_json_and_python_api(data):
    template(arrows={"groups": [{"label": "T cell", "color": "#ff0000"}]})
    (data["dir"] / "batch.json").write_text(json.dumps({"template": "figure.json", "items": [
        {"name": "a", "image": "img.ome.tif", "region": [0, 0, 200, 150], "arrows": [{"x": 50, "y": 50}]},
        {"name": "a", "image": "img.ome.tif", "region": "regions.geojson"}]}))
    from quattropak import render_batch as rb

    res = rb("batch.json", dry_run=True)
    assert [r.name for r in res] == ["a", "a_2", "a_3"] and all(r.status == "checked" for r in res)
    b = expand_batch("batch.json")
    assert b[0].spec["arrows"]["items"][0]["x"] == 50 and b[0].spec["arrows"]["groups"][0]["label"] == "T cell"
    assert [x.spec["region"].get("name") for x in b] == [None, "R1", "zoom"]
    assert [x.where for x in b] == ["item 1", "item 2 (R1)", "item 2 (zoom)"]
    with pytest.raises(SystemExit, match="give the items"):
        main(["batch", "figure.json"])


def test_assemble_keeps_the_common_scale(data):
    from quattropak.assemble import scale_grid

    template()
    main(["batch", "figure.json", "--regions", "regions.geojson", "--format", "pdf,png", "--assemble"])
    lay = json.loads((data["dir"] / "fig_layout.json").read_text())
    assert (data["dir"] / "fig_layout.html").exists()
    assert lay["kind"] == "assembly" and lay["page"]["width_mm"] == 180 and lay["output"]["basename"] == "fig"
    assert [p["path"] for p in lay["panels"]] == ["figures/fig/fig_R1.pdf", "figures/fig/fig_zoom.pdf"]
    assert [p["label"] for p in lay["panels"]] == ["A", "B"]
    specs = [json.loads((data["dir"] / "figures" / "fig" / "suppl" / f"fig_{n}.spec.json").read_text())
             for n in ("R1", "zoom")]
    for p, s in zip(lay["panels"], specs):      # every figure at its printed size: the scale stays common
        assert abs(p["w_mm"] - s["output"]["width_mm"]) < 0.05
    a, b = lay["panels"]
    assert b["y_mm"] == a["y_mm"] and b["x_mm"] > a["x_mm"] + a["w_mm"]   # both fit in one row of 180 mm
    main(["render", "fig_layout.json"])
    assert (data["dir"] / "figures" / "fig.pdf").exists()
    # a layout arranged by hand is kept when the batch is rendered again with the same figures ...
    lay["panels"][1]["y_mm"] = 70.0
    (data["dir"] / "fig_layout.json").write_text(json.dumps(lay))
    main(["batch", "figure.json", "--regions", "regions.geojson", "--format", "pdf", "--assemble"])
    assert json.loads((data["dir"] / "fig_layout.json").read_text())["panels"][1]["y_mm"] == 70.0
    # ... and replaced when the figures change
    main(["batch", "figure.json", "--regions", "regions.geojson", "--region-names", "zoom", "--assemble"])
    assert [p["path"] for p in json.loads((data["dir"] / "fig_layout.json").read_text())["panels"]] == \
        ["figures/fig/fig_zoom.png"]
    # a narrow page reduces every panel by the same factor
    g = scale_grid(["figures/fig/fig_R1.pdf", "figures/fig/fig_zoom.pdf"], width_mm=40)
    p, q = g["panels"]
    assert p["x_mm"] + p["w_mm"] <= 40 + 1e-6 and q["y_mm"] > p["y_mm"]
    assert abs(p["w_mm"] / q["w_mm"] - a["w_mm"] / b["w_mm"]) < 0.01
    with pytest.raises(SystemExit, match="--page-width-mm goes with --assemble"):
        main(["batch", "figure.json", "--regions", "regions.geojson", "--page-width-mm", "100"])


def test_preview_cli(data):
    template()
    main(["batch", "figure.json", "--regions", "regions.geojson", "--preview", "--preview-px", "100"])
    html = (data["dir"] / "fig_preview.html").read_text()
    assert '"batch": {"name": "fig"' in html and 'id="d:b1:ch:0"' in html
    assert not (data["dir"] / "figures").exists()          # nothing rendered
    with pytest.raises(SystemExit, match="renders nothing"):
        main(["batch", "figure.json", "--regions", "regions.geojson", "--preview", "--assemble"])


def _scaled(path, f, seed=3):
    """img.ome.tif's pixels times f (another acquisition with brighter or darker staining)."""
    img = tifffile.imread("img.ome.tif").astype(np.float64) * f
    tifffile.imwrite(path, np.clip(img, 0, 65535).astype(np.uint16), photometric="minisblack", ome=True,
                     metadata={"axes": "CYX", "Channel": {"Name": ["DAPI", "CD3", "Ki67"]},
                               "PhysicalSizeX": 0.5, "PhysicalSizeY": 0.5})


def test_contrast_modes(data):
    from quattropak.image import auto_range, channel_stats

    template()
    _scaled("bright.ome.tif", 2.0)
    items = [{"name": "a", "image": "img.ome.tif"}, {"name": "b", "image": "bright.ome.tif"}]
    lim = lambda bs: [[(c["min"], c["max"]) for c in b.spec["channels"]] for b in bs]  # noqa: E731
    fixed = expand_batch("figure.json", items)
    assert lim(fixed) == [[(0, 20000), (0, 30000)]] * 2
    assert fixed[1].notes == [] and fixed[1].limits[1] == ("CD3", 0, 30000, "fixed")
    tifffile.imwrite("flat.ome.tif", np.full((3, 50, 60), 400, np.uint16), photometric="minisblack", ome=True,
                     metadata={"axes": "CYX", "Channel": {"Name": ["DAPI", "CD3", "Ki67"]},
                               "PhysicalSizeX": 0.5, "PhysicalSizeY": 0.5})
    flat = expand_batch("figure.json", [{"image": "flat.ome.tif", "DAPI.max": "300"}])[0]
    assert "DAPI: 100% of the region at or above the white point (300)" in flat.notes
    assert any(n.startswith("CD3: almost black") for n in flat.notes)
    auto = expand_batch("figure.json", items, contrast="auto")
    a, b = lim(auto)
    assert b[0][1] == pytest.approx(2 * a[0][1], rel=0.01) and b[1][1] == pytest.approx(2 * a[1][1], rel=0.01)
    st = channel_stats(tifffile.imread("img.ome.tif")[1])
    assert a[1] == pytest.approx(auto_range(st), rel=0.02)      # the composer's auto rule
    assert [x[3] for x in auto[0].limits] == ["auto", "auto"]
    shared = expand_batch("figure.json", items, contrast="shared")
    assert lim(shared)[0] == lim(shared)[1] and lim(shared)[0][1][1] > a[1][1]
    # matched: the template's white point sits at some percentile of its own image; the bright image
    # gets the value at that percentile, here twice the template's (CD3 30000 -> 60000)
    matched = expand_batch("figure.json", items, contrast="matched")
    m = lim(matched)
    assert m[0] == [(0, 20000), (0, 30000)]          # the template's own image keeps its range
    assert m[1][1][1] == pytest.approx(2 * m[0][1][1], rel=0.02)
    # only some channels; one value given per item
    part = expand_batch("figure.json", [items[0], {**items[1], "CD3.max": "45000"}], contrast="auto",
                        contrast_channels=["DAPI"])
    assert part[1].spec["channels"][1]["max"] == 45000 and part[1].limits[1][3] == "given"
    assert part[0].spec["channels"][1]["max"] == 30000 and part[0].limits[0][3] == "auto"
    with pytest.raises(BatchError, match="no channel 'Ki67'"):
        expand_batch("figure.json", items, contrast="auto", contrast_channels=["Ki67"])
    with pytest.raises(BatchError, match="CD3.min 'x' is not a number"):
        expand_batch("figure.json", [{**items[0], "CD3.min": "x"}])
    with pytest.raises(BatchError, match="max must be larger"):
        expand_batch("figure.json", [{**items[0], "CD3.max": "-5"}])


def test_contrast_cli_csv_legend_and_summary(data):
    template()
    _scaled("dim.ome.tif", 0.004)
    (data["dir"] / "items.csv").write_text("name,image,CD3.max,dapi.MIN\n"
                                           "a,img.ome.tif,25000,\nb,dim.ome.tif,,\n")
    main(["batch", "figure.json", "items.csv"])
    out = data["dir"] / "figures" / "fig"
    rows = summary(out / "fig_batch.csv")
    assert rows[0]["display_ranges"] == "DAPI 0-20000; CD3 0-25000 (given)"
    assert "CD3: almost black" in rows[1]["notes"] and "DAPI: almost black" in rows[1]["notes"]
    main(["batch", "figure.json", "items.csv", "--contrast", "auto", "--contrast-channels", "DAPI"])
    leg = (out / "suppl" / "fig_b_legend.txt").read_text()
    assert "Display ranges of DAPI: set for each image from its own region" in leg
    assert "(auto)" in summary(out / "fig_batch.csv")[1]["display_ranges"]
    (data["dir"] / "bad.csv").write_text("image,CD8.max\nimg.ome.tif,3\n")
    with pytest.raises(SystemExit, match="no channel 'CD8'"):
        main(["batch", "figure.json", "bad.csv"])
    (data["dir"] / "bad2.csv").write_text("image,CD3.mean\nimg.ome.tif,3\n")
    with pytest.raises(SystemExit, match="unknown column 'CD3.mean'"):
        main(["batch", "figure.json", "bad2.csv"])


def _renamed(path, names=("DAPI", "CD3e", "Ki67")):
    tifffile.imwrite(path, tifffile.imread("img.ome.tif"), photometric="minisblack", ome=True,
                     metadata={"axes": "CYX", "Channel": {"Name": list(names)}, "PhysicalSizeX": 0.5, "PhysicalSizeY": 0.5})


def test_images_and_regions_per_image(data):
    template()
    make_image(data["dir"] / "other.ome.tif", h=200, w=250, seed=3)
    main(["batch", "figure.json", "--images", "img.ome.tif", "other.ome.tif", "--dry-run"])
    main(["batch", "figure.json", "--images", "img.ome.tif", "other.ome.tif", "--format", "png"])
    out = data["dir"] / "figures" / "fig"
    assert (out / "fig_img.png").exists() and (out / "fig_other.png").exists()
    (data["dir"] / "regions").mkdir()
    (data["dir"] / "regions" / "img.geojson").write_text((data["dir"] / "regions.geojson").read_text())
    (data["dir"] / "regions" / "other.geojson").write_text(json.dumps({"type": "FeatureCollection", "features": [
        {"type": "Feature", "properties": {"name": "zoom"},
         "geometry": {"type": "Polygon", "coordinates": [[[10, 10], [90, 10], [90, 70], [10, 70], [10, 10]]]}}]}))
    b = expand_batch("figure.json", regions_items(normalize(base_spec()), "regions/{stem}.geojson", ["zoom"],
                                                  images=["img.ome.tif", "other.ome.tif"]))
    assert [x.name for x in b] == ["img_zoom", "other_zoom"]
    assert b[1].spec["region"]["source"] == "other.geojson#zoom"
    with pytest.raises(SystemExit, match="needs --images"):
        main(["batch", "figure.json", "--regions", "regions/{stem}.geojson"])
    with pytest.raises(SystemExit, match="one way"):
        main(["batch", "figure.json", "items.csv", "--images", "img.ome.tif"])


def test_rename_and_crop_size(data):
    template()
    _renamed("renamed.ome.tif")
    (data["dir"] / "items.csv").write_text("image,region\nrenamed.ome.tif,\"150,120\"\n")
    with pytest.raises(SystemExit, match="no channel 'CD3'.*--rename"):
        main(["batch", "figure.json", "items.csv", "--crop-size", "40,30"])
    with pytest.raises(SystemExit, match="needs a crop size"):
        main(["batch", "figure.json", "items.csv", "--rename", "CD3e=CD3"])
    with pytest.raises(SystemExit, match="NAME_IN_IMAGE=NAME_IN_SPEC"):
        main(["batch", "figure.json", "items.csv", "--rename", "CD3e"])
    main(["batch", "figure.json", "items.csv", "--rename", "CD3e=CD3", "--crop-size", "40,30"])
    s = json.loads((data["dir"] / "figures" / "fig" / "suppl" / "fig_x150_y120.spec.json").read_text())
    assert s["region"]["bbox_px"] == [110, 90, 190, 150]          # 40 x 30 µm at 0.5 µm/px
    assert [(c["name"], c["label"]) for c in s["channels"]] == [("DAPI", "DAPI"), ("CD3e", "CD3")]
    assert "CD3 (CD3e)" in (data["dir"] / "figures" / "fig" / "suppl" / "fig_x150_y120_legend.txt").read_text()


def test_jobs_and_skip_existing(data):
    template()
    main(["batch", "figure.json", "--regions", "regions.geojson", "--jobs", "2"])
    out = data["dir"] / "figures" / "fig"
    rows = summary(out / "fig_batch.csv")
    assert [r["status"] for r in rows] == ["rendered", "rendered"]
    assert (out / "fig_R1.png").exists() and (out / "suppl" / "fig_zoom_legend.txt").exists()
    (out / "fig_zoom.png").unlink()
    main(["batch", "figure.json", "--regions", "regions.geojson", "--skip-existing"])
    assert [r["status"] for r in summary(out / "fig_batch.csv")] == ["skipped", "rendered"]
    assert (out / "fig_zoom.png").exists()


def _poly_file(path, polys):
    path.write_text(json.dumps({"type": "FeatureCollection", "features": [
        {"type": "Feature", "properties": {"classification": {"name": n}},
         "geometry": {"type": "Polygon", "coordinates": [[[x0, y0], [x1, y0], [x1, y1], [x0, y1], [x0, y0]]]}}
        for n, (x0, y0, x1, y1) in polys]}))


def test_regions_from_several_geojsons(data, capsys):
    """--regions takes several files (a shell glob): one batch, figures named after each file."""
    template(cells={"mask": {"path": "labels.tif"}, "tables": ["cells.csv"], "color_by": "cluster",
                    "column": "cluster", "style": "outline"})
    rd = data["dir"] / "regions"
    rd.mkdir()
    _poly_file(rd / "perivasc_3.geojson", [("Perivascular", (50, 50, 150, 120))])
    _poly_file(rd / "perivasc_4.geojson", [("Perivascular", (200, 100, 300, 180))])
    _poly_file(rd / "two.geojson", [("a", (40, 40, 120, 100)), ("b", (150, 150, 250, 230))])
    files = [str(rd / f) for f in ("perivasc_3.geojson", "perivasc_4.geojson", "two.geojson")]
    main(["batch", "figure.json", "--regions", *files, "--dry-run"])
    assert "4 figures checked" in capsys.readouterr().out
    main(["batch", "figure.json", "--regions", *files, "--format", "png"])
    out = data["dir"] / "figures" / "fig"
    for n in ("perivasc_3", "perivasc_4", "two_a", "two_b"):
        assert (out / f"fig_{n}.png").exists()
    s = json.loads((out / "suppl" / "fig_perivasc_4.spec.json").read_text())
    assert s["region"]["source"] == "perivasc_4.geojson#Perivascular"
    assert s["cells"]["mask"]["path"] == "labels.tif" and s["cells"]["tables"] == ["cells.csv"]
    # --region-names: a name found in any of the files
    b = expand_batch("figure.json", regions_items(normalize(base_spec()), files, ["b"]))
    assert [x.name for x in b] == ["two"]
    with pytest.raises(SystemExit, match="no annotation named 'nope'"):
        main(["batch", "figure.json", "--regions", *files, "--region-names", "nope"])


def test_regions_of_one_vollmilch_sample(data, capsys):
    """--vollmilch OUT --samples S --regions *.geojson: every region on that sample's image, with its cells."""
    template(cells={"color_by": "none", "style": "outline", "mask": {"path": "labels.tif"}})
    sd = data["dir"] / "vollmilch_out" / "samples" / "region_1"
    sd.mkdir(parents=True)
    y0, y1, x0, x1 = 20, 280, 30, 370
    (sd / "meta.json").write_text(json.dumps({"sample": "region_1", "name": "region_1", "bbox": [y0, y1, x0, x1],
                                              "image_path": str(data["dir"] / "img.ome.tif")}))
    tifffile.imwrite(sd / "cell_labels.tif", data["lab"][y0:y1, x0:x1])
    rd = data["dir"] / "regions"
    rd.mkdir()
    _poly_file(rd / "perivasc_3.geojson", [("Perivascular", (50, 50, 150, 120))])
    _poly_file(rd / "perivasc_4.geojson", [("Perivascular", (200, 100, 300, 180))])
    files = [str(rd / "perivasc_3.geojson"), str(rd / "perivasc_4.geojson")]
    main(["batch", "figure.json", "--vollmilch", ".", "--samples", "region_1", "--regions", *files])
    out = data["dir"] / "figures" / "fig"
    assert sorted(p.name for p in out.glob("*.png")) == ["fig_perivasc_3.png", "fig_perivasc_4.png"]
    s = json.loads((out / "suppl" / "fig_perivasc_3.spec.json").read_text())
    assert s["region"]["source"] == "perivasc_3.geojson#Perivascular"
    assert s["cells"]["mask"]["path"].endswith("region_1/cell_labels.tif") and s["cells"]["sample"] == "region_1"
    # the spec saved in the vollmilch output folder: --samples finds the folder without --vollmilch
    save_spec(json.loads((data["dir"] / "figure.json").read_text()), data["dir"] / "vollmilch_out" / "figure2.json")
    main(["batch", "vollmilch_out/figure2.json", "--regions", *files, "--samples", "region_1", "--dry-run"])
    out_txt = capsys.readouterr().out
    assert "perivasc_3" in out_txt and "perivasc_4" in out_txt and "2 figures checked" in out_txt
    with pytest.raises(SystemExit, match="--samples goes with --vollmilch"):
        main(["batch", "figure.json", "--images", "img.ome.tif", "--samples", "region_1"])


def test_vollmilch_samples_keep_template_tables(data):
    """Tables the template added (compose --vollmilch --cells celltypes.csv) go to every sample of the batch,
    filtered to that sample by cell_id; tables without sample or cell_id are left out with a note."""
    import pandas as pd

    lab = data["lab"]
    ids = np.unique(lab)[1:]
    for s, bbox in (("S1", [0, 150, 0, 200]), ("S2", [150, 300, 200, 400])):
        sd = data["dir"] / "vollmilch_out" / "samples" / s
        sd.mkdir(parents=True)
        (sd / "meta.json").write_text(json.dumps({"sample": s, "name": s, "bbox": bbox,
                                                  "image_path": str(data["dir"] / "img.ome.tif")}))
        y0, y1, x0, x1 = bbox
        tifffile.imwrite(sd / "cell_labels.tif", lab[y0:y1, x0:x1])
        pd.DataFrame({"sample": s, "object_id": ids, "cell_id": [f"{s}:{i}" for i in ids]}).to_parquet(sd / "cells.parquet")
    emb = data["dir"] / "vollmilch_out" / "embeddings"
    emb.mkdir()
    pd.DataFrame({"cell_id": [f"{s}:{i}" for s in ("S1", "S2") for i in ids], "leiden_0.5": 1}).to_parquet(emb / "umap.parquet")
    pd.DataFrame({"cell_id": [f"{s}:{i}" for s in ("S1", "S2") for i in ids],
                  "celltype": [f"{s} type {i % 2}" for s in ("S1", "S2") for i in ids]}).to_csv("celltypes.csv", index=False)
    pd.DataFrame({"object_id": ids, "score": 1.0}).to_csv("plain.csv", index=False)
    template(cells={"color_by": "cluster", "column": "celltype", "style": "fill",
                    "mask": {"path": "vollmilch_out/samples/S1/cell_labels.tif", "offset_px": [0, 0]},
                    "tables": ["vollmilch_out/samples/S1/cells.parquet", "celltypes.csv", "plain.csv",
                               "vollmilch_out/embeddings/umap.parquet"], "sample": "S1"})
    from quattropak.batch import vollmilch_items

    b = expand_batch("figure.json", vollmilch_items("."))
    t = {x.name: x.spec["cells"]["tables"] for x in b}
    assert t["S2"] == ["vollmilch_out/samples/S2/cells.parquet", "celltypes.csv", "vollmilch_out/embeddings/umap.parquet"]
    assert t["S1"][1] == "celltypes.csv" and len(t["S1"]) == 3
    assert any("plain.csv left out" in n for n in b[1].notes)
    p = prepare(b[1].spec)
    try:
        assert set(p.cells_df["celltype"].dropna()) <= {"S2 type 0", "S2 type 1"} and p.cells_df["celltype"].notna().any()
    finally:
        p.img.close()
    res = render_batch("figure.json", vollmilch_items("."))
    assert all(r.status == "rendered" for r in res)
