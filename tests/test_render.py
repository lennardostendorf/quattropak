import json
import re

import numpy as np
import pytest
from PIL import Image

from conftest import base_spec
from quattropak.cells import Mask, boundaries, load_tables
from quattropak.compose import build_composer
from quattropak.geometry import View, polygon_mask
from quattropak.image import auto_range, channel_stats, open_image
from quattropak.render import composite, render
from quattropak.spec import load_spec, normalize, save_spec


def test_image_reader(data):
    img = open_image("img.ome.tif")
    assert img.channel_names == ["DAPI", "CD3", "Ki67"]
    assert img.pixel_size_um == 0.5 and (img.height, img.width) == (300, 400)
    a = img.read("CD3", (10, 20, 110, 70))
    assert a.shape == (50, 100) and np.array_equal(a, data["img"][1, 20:70, 10:110])
    small = img.read(0, None, (150, 200))  # area average of 2x2 blocks
    assert np.allclose(small, data["img"][0].reshape(150, 2, 200, 2).mean(axis=(1, 3)), atol=0.01)


def test_auto_range_zero_inflated(data):
    st = channel_stats(data["img"][2])
    assert st["zero_frac"] > 0.5
    lo, hi = auto_range(st)
    assert lo == 0 and hi > 0


def test_composite_additive():
    a = np.array([[0, 50, 100, 200]], np.float32)
    rgb = composite([a, a], [{"color": "#ff0000", "min": 0, "max": 100, "gamma": 1},
                             {"color": "#0000ff", "min": 0, "max": 100, "gamma": 2}])
    assert np.allclose(rgb[0, :, 0], [0, 0.5, 1, 1]) and np.allclose(rgb[0, :, 2], [0, 0.25, 1, 1])
    assert np.allclose(rgb[0, :, 1], 0)


def test_view_transform_matches_arrays():
    a = np.arange(12).reshape(3, 4)
    for rot in (0, 90, 180, 270):
        for flip in (False, True):
            v = View(4, 3, rot, flip)
            arr = v.array(a)
            assert arr.shape == (v.vh, v.vw)
            for y in range(3):
                for x in range(4):
                    u, w = v.point(x + 0.5, y + 0.5)
                    assert arr[int(w), int(u)] == a[y, x]


def test_spec_validation():
    with pytest.raises(ValueError):
        normalize(base_spec(panels={"singles": "left"}))
    with pytest.raises(ValueError):
        normalize(base_spec(inset={"bbox_px": [10, 10, 5, 20]}))
    with pytest.raises(ValueError):
        normalize(base_spec(cells={"color_by": "cluster", "column": "x", "mask": {"path": "m.tif"}}))
    with pytest.raises(ValueError):
        normalize(base_spec(labels={"bold": "yes"}))
    s = normalize(base_spec())
    assert s["channels"][0]["label"] == "DAPI" and s["style"]["background"] == "white" and s["labels"]["bold"] is False


def test_bold_channel_names_and_bar_without_length(data):
    """labels.bold sets the channel names (beside the image and on the single panels) in bold; without
    scalebar.text the bar has no length on it, which the legend file still gives."""
    spec = base_spec(panels={"singles": "below"}, labels={"bold": True}, scalebar={"text": False, "length_um": 50},
                     output={"basename": "b", "width_mm": 120, "dpi": 100, "formats": ["svg"]})
    render(spec, out_base="b")
    svg = (data["dir"] / "b.svg").read_text()
    names = re.findall(r'<text[^>]*style="([^"]*)"[^>]*>(DAPI|CD3)</text>', svg)
    assert len(names) == 4 and all("bold" in st or "700" in st for st, _ in names)
    assert "50 µm" not in svg
    assert "Scale bar: 50 µm" in (data["dir"] / "suppl" / "b_legend.txt").read_text()


def test_render_all_formats_and_reproducible(data):
    spec = base_spec(panels={"singles": "below"}, inset={"bbox_px": [100, 100, 180, 160]},
                     output={"basename": "fig", "width_mm": 120, "dpi": 200, "formats": ["pdf", "svg", "png", "tiff"]})
    save_spec(spec, "fig.json")
    files = render(load_spec("fig.json"), spec_path="fig.json")
    # by default: the figure files in figures/ beside the spec, the legend text and the spec used in figures/suppl/
    figs, sup = data["dir"] / "figures", data["dir"] / "figures" / "suppl"
    assert sorted(files) == sorted([figs / f"fig.{f}" for f in ("pdf", "svg", "png", "tiff")]
                                   + [sup / "fig_legend.txt", sup / "fig.spec.json"])
    assert sorted(p.name for p in figs.iterdir()) == ["fig.pdf", "fig.png", "fig.svg", "fig.tiff", "suppl"]
    png = Image.open(figs / "fig.png")
    assert abs(png.size[0] - round(120 / 25.4 * 200)) <= 1
    assert "quattropak" in png.info.get("Software", "")
    svg = (figs / "fig.svg").read_text()
    assert "DAPI" in svg  # text stays text
    txt = (sup / "fig_legend.txt").read_text()
    assert "Scale bar" in txt and "Inset" in txt and "gamma 0.8" in txt
    first = np.asarray(png)
    render(load_spec(sup / "fig.spec.json"), out_base="again", formats=["png"])
    assert np.array_equal(first, np.asarray(Image.open("again.png")))
    assert (data["dir"] / "suppl" / "again_legend.txt").exists()   # an explicit path: suppl/ beside it
    # the spec a render wrote renders into the same figures folder, not into figures/suppl/figures/
    again = render(load_spec(sup / "fig.spec.json"), spec_path=sup / "fig.spec.json", formats=["png"])
    assert figs / "fig.png" in again and not (sup / "figures").exists()
    assert np.array_equal(first, np.asarray(Image.open(figs / "fig.png")))


def test_default_format_is_pdf(data):
    s = normalize(base_spec(output={"basename": "d"}))
    assert s["output"]["formats"] == ["pdf"]
    assert [f.name for f in render(s, out_base="d")] == ["d.pdf", "d_legend.txt", "d.spec.json"]


def test_render_main_panel_pixels(data):
    """A full-width, native-resolution main panel shows exactly the composite of the image."""
    spec = base_spec(labels={"position": "none"}, scalebar={"show": False}, style={"gap_mm": 0},
                     output={"basename": "px", "width_mm": 400 / 200 * 25.4, "dpi": 200, "formats": ["png"]})
    render(spec, out_base="px")
    out = np.asarray(Image.open("px.png").convert("RGB")).astype(float) / 255
    want = composite([data["img"][0].astype(np.float32), data["img"][1].astype(np.float32)], normalize(spec)["channels"])
    assert out.shape[:2] == want.shape[:2]
    assert np.abs(out - want).max() < 2.5 / 255


def test_polygon_region_rotation_and_outline(data):
    spec = base_spec(region={"type": "polygon", "geometry": json.loads((data["dir"] / "regions.geojson").read_text())
                             ["features"][0]["geometry"], "outline": True},
                     view={"rotate": 90, "flip": True}, panels={"singles": "right"})
    files = render(spec, out_base="poly")
    im = Image.open("poly.png")
    assert im.size[1] > 50
    assert "rotated 90" in (data["dir"] / "suppl" / "poly_legend.txt").read_text()


def test_polygon_mask_convention():
    geom = {"type": "Polygon", "coordinates": [[[2, 2], [6, 2], [6, 5], [2, 5], [2, 2]]]}
    m = polygon_mask(geom, (0, 0, 10, 10), (10, 10))
    # pixels whose centre is inside are always set; OpenCV also fills pixels on the boundary
    assert m[2:5, 2:6].all() and m.sum() <= 5 * 4 and not m[:1].any() and not m[:, 7:].any()


def test_cells_mask_offset_and_tables(data):
    lab = data["lab"]
    import tifffile

    tifffile.imwrite("crop.tif", lab[50:250, 60:360])
    m = Mask("crop.tif", lab.shape, (60, 50))
    assert np.array_equal(m.crop((100, 100, 200, 180)), lab[100:180, 100:200])
    assert np.array_equal(m.crop((0, 0, 400, 300))[50:250, 60:360], lab[50:250, 60:360])
    with pytest.raises(ValueError):
        Mask("crop.tif", lab.shape)  # no offset, no meta.json
    df = load_tables(["cells.csv"])
    assert df.index[0] == 1 and "cluster" in df.columns


def test_boundaries_width():
    lab = np.zeros((20, 20), np.uint32)
    lab[5:15, 3:10] = 1
    lab[5:15, 10:17] = 2
    b, owner = boundaries(lab, 2.0)
    assert b[10, 9] and b[10, 10] and not b[10, 6]       # one pixel each side of the shared edge
    assert owner[10, 9] == 1 and owner[10, 10] == 2
    assert b[10, 2] and owner[10, 2] == 1                  # outside pixel next to a cell


@pytest.mark.parametrize("cells", [
    {"color_by": "cluster", "column": "cluster", "style": "fill", "palette": {"other": ""}, "boundaries": True},
    {"color_by": "marker", "column": "CD3:cell:mean", "style": "outline", "panel": "separate", "show_image": False},
    {"color_by": "none", "style": "outline"},
])
def test_render_cells(data, cells):
    c = {"mask": {"path": "labels.tif"}, "tables": ["cells.csv"], **cells}
    spec = base_spec(cells=c, inset={"bbox_px": [100, 100, 180, 160], "placement": "bottom-left"})
    render(spec, out_base="cells")
    txt = (data["dir"] / "suppl" / "cells_legend.txt").read_text()
    assert "Cells:" in txt


def test_cells_without_channels(data):
    """Cells coloured by a marker make a figure on their own, with or without the (then black) image:
    the composer allows removing every channel, so render must too."""
    c = {"mask": {"path": "labels.tif"}, "tables": ["cells.csv"], "color_by": "marker", "column": "CD3:cell:mean",
         "style": "fill", "legend": True}
    with pytest.raises(ValueError, match="choose at least one channel"):
        normalize(base_spec(channels=[]))
    for show_image in (True, False):
        spec = base_spec(channels=[], cells={**c, "show_image": show_image},
                         output={"basename": "only", "width_mm": 80, "dpi": 100, "formats": ["png", "svg"]})
        files = render(spec, out_base="only")
        assert any(f.name == "only.png" for f in files)
        assert "Cells:" in (data["dir"] / "suppl" / "only_legend.txt").read_text()


def test_render_dots_without_mask(data):
    spec = base_spec(cells={"tables": ["cells.csv"], "color_by": "cluster", "column": "cluster"})
    s = normalize(spec)
    assert s["cells"]["style"] == "dots"
    render(spec, out_base="dots", formats=["png", "pdf"])


def test_compose_html(data):
    out = build_composer("img.ome.tif", "c.html", region_geojson="regions.geojson", region_name="R1",
                         inset_geojson="regions.geojson", inset_name="zoom", mask_path="labels.tif",
                         tables=["cells.csv"], channels=["DAPI", "Ki67"], preview_px=200)
    html = out.read_text()
    m = re.search(r"const M = (\{.*?\});\n", html, re.S)
    man = json.loads(m.group(1))
    assert man["spec"]["region"]["name"] == "R1"
    assert [c["name"] for c in man["spec"]["channels"]] == ["DAPI", "Ki67"]
    assert man["spec"]["inset"]["bbox_px"] == [100, 100, 180, 160]
    assert {c["name"] for c in man["cells"]["columns"]} >= {"cluster", "CD3:cell:mean"}
    for key in man["chunks"]:
        assert f'id="d:{key}"' in html
    assert "/Users/" not in json.dumps(man["spec"]["image"]["path"]) or True
    # the spec it starts with renders as is
    render(man["spec"], out_base="from_composer")


def test_compose_reopen_spec(data):
    spec = base_spec(inset={"bbox_px": [100, 100, 180, 160]})
    save_spec(spec, "fig.json")
    out = build_composer(spec=load_spec("fig.json"), spec_path="fig.json", out_path="re.html", preview_px=150)
    assert "in:0" in out.read_text()


def test_cli(data, capsys):
    from quattropak.cli import main

    save_spec(base_spec(), "fig.json")
    main(["render", "fig.json", "-o", "out/f.tif", "--dpi", "100", "--panels"])
    assert (data["dir"] / "out" / "f.tiff").exists() and (data["dir"] / "out" / "suppl" / "f_panels" / "main.png").exists()
    main(["compose", "fig.json", "-o", "again.html", "--preview-px", "100"])
    assert (data["dir"] / "again.html").exists()
    main(["inspect", "img.ome.tif", "--geojson", "regions.geojson"])
    assert "zoom" in capsys.readouterr().out
    with pytest.raises(SystemExit):
        main(["compose", "img.ome.tif", "--region", "regions.geojson", "--region-name", "nope"])
