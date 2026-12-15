"""Image readers besides OME-TIFF: Akoya .qptiff (marker names from the page descriptions) and
OME-Zarr (OME-NGFF 0.4 and 0.5, bioformats2raw collections), with their pyramid levels; the
composer, renderer and --vollmilch work with them."""
import json
import re

import numpy as np
import pytest
import tifffile
from PIL import Image

from conftest import base_spec, write_bf2raw, write_multi_ometiff, write_ngff, write_qptiff
from quattropak.cli import main
from quattropak.compose import build_composer
from quattropak.image import TiffImage, ZarrImage, image_label, image_stem, open_image
from quattropak.render import render

NAMES = ["DAPI", "CD3", "Ki67"]


def test_qptiff_names_and_levels(data):
    write_qptiff("slide.qptiff", data["img"], NAMES)
    img = open_image("slide.qptiff")
    assert isinstance(img, TiffImage) and img.channel_names == NAMES
    assert img.pixel_size_um == pytest.approx(0.4977) and (img.height, img.width) == (300, 400)
    assert [f for f, _ in img.levels] == [1.0, 2.0]
    assert np.array_equal(img.read("Ki67", (10, 20, 110, 70)), data["img"][2, 20:70, 10:110])
    small = img.read("DAPI", None, (150, 200))  # from the reduced-resolution level
    assert np.array_equal(small, data["img"][0, ::2, ::2].astype(np.float32))
    img.close()


@pytest.mark.parametrize("version", ["0.4", "0.5"])
def test_ome_zarr_reads_like_ome_tiff(data, version):
    write_ngff("img.ome.zarr", data["img"], NAMES, version=version)
    z, t = open_image("img.ome.zarr"), open_image("img.ome.tif")
    assert isinstance(z, ZarrImage)
    assert z.describe() == t.describe()
    assert [f for f, _ in z.levels] == [1.0, 2.0]
    box = (10, 20, 110, 70)
    assert np.array_equal(z.read("CD3", box), t.read("CD3", box))
    small = z.read(0, None, (150, 200))  # level 1 (every 2nd pixel), not area averaging of level 0
    assert np.array_equal(small, data["img"][0, ::2, ::2].astype(np.float32))
    assert np.allclose(small.mean(), t.read(0, None, (150, 200)).mean(), rtol=0.05)
    assert image_label("img.ome.zarr") == "img.ome.zarr" and image_stem("img.ome.zarr") == "img"


def test_bioformats2raw(data):
    label = np.zeros((3, 40, 60), np.uint8)
    write_bf2raw("slide.ome.zarr", [(data["img"], NAMES), (label, ["R", "G", "B"])], version="0.4")
    img = open_image("slide.ome.zarr")  # the collection: series 0
    assert img.channel_names == NAMES and img.pixel_size_um == 0.5 and img.width == 400
    s1 = open_image("slide.ome.zarr/1")
    assert s1.channel_names == ["R", "G", "B"] and s1.width == 60
    assert image_label("slide.ome.zarr/1") == "slide.ome.zarr/1" and image_stem("slide.ome.zarr/1") == "slide_s1"
    assert image_stem("slide.ome.zarr/0") == "slide" and image_label("slide.ome.zarr") == "slide.ome.zarr"
    with pytest.raises(FileNotFoundError):
        open_image("missing.ome.zarr")


def test_compose_and_render_ome_zarr(data):
    write_ngff("img.ome.zarr", data["img"], NAMES)
    out = build_composer("img.ome.zarr", None, region_geojson="regions.geojson", region_name="R1", preview_px=200)
    assert out.name == "img_composer.html"
    man = json.loads(re.search(r"const M = (\{.*?\});\n", out.read_text(), re.S).group(1))
    assert man["image"]["name"] == "img.ome.zarr" and man["image"]["channels"] == NAMES
    # the same figure from the OME-TIFF and from the OME-Zarr
    figs = {}
    for name in ("img.ome.tif", "img.ome.zarr"):
        spec = base_spec(image={"path": name}, output={"basename": name.split(".")[0] + name[-4:], "width_mm": 60,
                                                         "dpi": 150, "formats": ["png"]})
        render(spec, out_base=spec["output"]["basename"])
        figs[name] = np.asarray(Image.open(spec["output"]["basename"] + ".png"))
    assert np.array_equal(figs["img.ome.tif"], figs["img.ome.zarr"])
    legend = (data["dir"] / "suppl" / "imgzarr_legend.txt").read_text()
    assert "from img.ome.zarr" in legend


def test_vollmilch_sample_with_zarr_image(data):
    write_bf2raw("slide.ome.zarr", [(data["img"], NAMES)])
    sd = data["dir"] / "vollmilch_out" / "samples" / "S1"
    sd.mkdir(parents=True)
    (sd / "meta.json").write_text(json.dumps({"sample": "S1", "image": "slide", "name": "S1", "complete": True,
                                              "bbox": [20, 280, 30, 370], "image_path": str(data["dir"] / "slide.ome.zarr" / "0")}))
    tifffile.imwrite(sd / "cell_labels.tif", data["lab"][20:280, 30:370])
    main(["compose", "--vollmilch", str(data["dir"]), "--sample", "S1", "--preview-px", "200"])
    html = (data["dir"] / "slide_composer.html").read_text()
    man = json.loads(re.search(r"const M = (\{.*?\});\n", html, re.S).group(1))
    assert man["image"]["name"] == "slide.ome.zarr/0" and man["image"]["channels"] == NAMES


# ---------------------------------------------------------------------------- multi-image OME-TIFF
def test_multi_image_ome_tiff(data, capsys):
    write_multi_ometiff("multi.ome.tif", data["img"], NAMES)
    a = open_image("multi.ome.tif")  # series 0: its own channel names, not all <Channel>s of the file
    assert a.channel_names == NAMES and a.pixel_size_um == 0.5 and a.n_series == 3
    assert np.array_equal(a.read("CD3"), data["img"][1])
    b = open_image("multi.ome.tif", series=2)
    assert b.channel_names == NAMES[::-1] and b.describe()["series"] == 2
    assert np.array_equal(b.read("CD3"), data["img"][1, ::-1, ::-1])  # by name, whatever its position
    assert open_image("multi.ome.tif", series=1).channel_names == ["ch0", "ch1", "ch2"]  # the RGB macro
    with pytest.raises(ValueError, match="series 3 does not exist"):
        open_image("multi.ome.tif", series=3)
    assert image_label("multi.ome.tif", 2) == "multi.ome.tif (series 2)" and image_stem("multi.ome.tif", 2) == "multi_s2"
    main(["inspect", "multi.ome.tif", "--series", "2"])
    out = capsys.readouterr().out
    assert "(series 2 of 3)" in out and "ROI_B" in out and "macro" in out and "channels: Ki67, CD3, DAPI" in out


def test_compose_and_render_series(data):
    write_multi_ometiff("multi.ome.tif", data["img"], NAMES)
    main(["compose", "multi.ome.tif", "--series", "2", "--preview-px", "200"])
    html = (data["dir"] / "multi_s2_composer.html").read_text()
    man = json.loads(re.search(r"const M = (\{.*?\});\n", html, re.S).group(1))
    assert man["spec"]["image"]["series"] == 2 and man["image"]["name"] == "multi.ome.tif (series 2)"
    assert man["spec"]["image"]["channels"] == NAMES[::-1]
    # rendering the series gives the same figure as the same pixels in a file of their own
    tifffile.imwrite("roi_b.ome.tif", data["img"][::-1, ::-1, ::-1].copy(), photometric="minisblack", ome=True,
                     metadata={"axes": "CYX", "Channel": {"Name": NAMES[::-1]}, "PhysicalSizeX": 0.5, "PhysicalSizeY": 0.5})
    out = {}
    for name, extra in (("series", {"path": "multi.ome.tif", "series": 2}), ("single", {"path": "roi_b.ome.tif"})):
        spec = base_spec(image=extra, output={"basename": name, "width_mm": 60, "dpi": 150, "formats": ["png"]})
        render(spec, out_base=name)
        out[name] = np.asarray(Image.open(f"{name}.png"))
    assert np.array_equal(out["series"], out["single"])
    assert "multi.ome.tif (series 2)" in (data["dir"] / "suppl" / "series_legend.txt").read_text()
    with pytest.raises(ValueError, match="series must be"):
        render(base_spec(image={"path": "multi.ome.tif", "series": -1}), out_base="bad")


def test_vollmilch_sample_series(data):
    write_multi_ometiff("multi.ome.tif", data["img"], NAMES)
    sd = data["dir"] / "vollmilch_out" / "samples" / "multi_ROI_B"
    sd.mkdir(parents=True)
    (sd / "meta.json").write_text(json.dumps({"sample": "multi_ROI_B", "image": "multi_ROI_B", "name": "multi_ROI_B",
                                              "bbox": [0, 300, 0, 400], "image_path": str(data["dir"] / "multi.ome.tif"),
                                              "image_series": 2}))
    main(["compose", "--vollmilch", str(data["dir"]), "--sample", "multi_ROI_B", "--preview-px", "200"])
    man = json.loads(re.search(r"const M = (\{.*?\});\n", (data["dir"] / "multi_s2_composer.html").read_text(), re.S).group(1))
    assert man["spec"]["image"]["series"] == 2 and man["image"]["channels"] == NAMES[::-1]


def test_vollmilch_sample_with_region(data):
    """--region with --vollmilch shows that region, not the sample's whole region."""
    sd = data["dir"] / "vollmilch_out" / "samples" / "S1"
    sd.mkdir(parents=True)
    (sd / "meta.json").write_text(json.dumps({
        "sample": "S1", "image": "img", "name": "S1", "complete": True, "bbox": [20, 280, 30, 370],
        "image_path": str(data["dir"] / "img.ome.tif"),
        "geometry": {"type": "Polygon", "coordinates": [[[30, 20], [370, 20], [370, 280], [30, 280], [30, 20]]]}}))
    tifffile.imwrite(sd / "cell_labels.tif", data["lab"][20:280, 30:370])
    main(["compose", "--vollmilch", str(data["dir"]), "--sample", "S1", "--region", "regions.geojson",
          "--region-name", "zoom", "--preview-px", "200"])
    man = json.loads(re.search(r"const M = (\{.*?\});\n", (data["dir"] / "img_composer.html").read_text(), re.S).group(1))
    assert man["spec"]["region"]["name"] == "zoom" and man["spec"]["region"]["bbox_px"] == [100, 100, 180, 160]
    main(["compose", "--vollmilch", str(data["dir"]), "--sample", "S1", "--preview-px", "200"])
    man = json.loads(re.search(r"const M = (\{.*?\});\n", (data["dir"] / "img_composer.html").read_text(), re.S).group(1))
    assert man["spec"]["region"]["name"] == "S1" and man["spec"]["region"]["bbox_px"] == [30, 20, 370, 280]


def test_preview_size_from_budget(data):
    from quattropak.compose import auto_preview_px

    assert auto_preview_px(1200, 1000, 50) == 1200                 # small region: full resolution
    assert 1400 < auto_preview_px(1880, 1695, 50) < 1880           # 2 Mpx per channel
    assert auto_preview_px(13642, 3197, 50) == 2921                # long thin region: 2 Mpx per channel
    assert auto_preview_px(40000, 30000, 200) == 1000              # never below 1000 px
    assert auto_preview_px(8000, 8000, 3) == int(8000 * (6e6 / 64e6) ** 0.5)  # at most 6 Mpx per channel

    def preview(*args):
        main(["compose", "img.ome.tif", *args])
        man = json.loads(re.search(r"const M = (\{.*?\});\n", (data["dir"] / "img_composer.html").read_text(), re.S).group(1))
        return man["preview"]["w"], man["preview"]["h"]

    assert preview() == (400, 300)                                 # 3 x 0.12 Mpx fits: full resolution
    assert preview("--preview-budget", "0.09") == (400, 300)       # over budget, but never below 1000 px
    assert preview("--preview-px", "100") == (100, 75)
    assert preview("--region", "regions.geojson", "--region-name", "zoom", "--preview-px", "full") == (80, 60)
