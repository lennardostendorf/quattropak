"""Arrows (placed in image coordinates, repeated on every panel that shows them), grey-only
extra channels and single-channel panels of the inset."""
import numpy as np
import pytest
from PIL import Image

from conftest import base_spec
from quattropak.layout import PT_MM, arrow_points
from quattropak.render import prepare, render
from quattropak.spec import arrow_legend, normalize, singles_list

RED, CYAN = "#ff0000", "#00ffff"


def test_spec_arrows_and_extras():
    s = normalize(base_spec(arrows={"items": [{"x": 1, "y": 2}]}, extra_channels=[{"name": "Ki67", "min": 0, "max": 9}]))
    a = s["arrows"]
    assert a["items"][0] == {"x": 1, "y": 2, "group": 0, "angle": 135} and a["shape"] == "head"
    assert s["extra_channels"][0]["label"] == "Ki67" and s["panels"]["singles_view"] == "main"
    assert [(c["name"], g) for c, g in singles_list(s)] == [("DAPI", False), ("CD3", False), ("Ki67", True)]
    s["panels"]["singles_merged"] = False
    assert [c["name"] for c, _ in singles_list(s)] == ["Ki67"]
    assert arrow_legend(s) == []  # unlabelled group
    s["arrows"]["groups"] = [{"label": "T cells", "color": RED}, {"label": "B cells", "color": CYAN}]
    assert arrow_legend(s) == [("T cells", RED)]  # only groups with arrows
    for bad in ({"items": [{"x": 1}]}, {"items": [{"x": 1, "y": 1, "group": 2}]}, {"shape": "star"}, {"groups": []}):
        with pytest.raises(ValueError):
            normalize(base_spec(arrows=bad))
    with pytest.raises(ValueError):
        normalize(base_spec(panels={"singles_view": "cells"}))
    with pytest.raises(ValueError):
        normalize(base_spec(scalebar={"singles": "last"}))
    with pytest.raises(ValueError):
        normalize(base_spec(extra_channels=[{"name": "Ki67", "min": 5, "max": 5}]))


def test_arrow_points():
    pts = np.asarray(arrow_points((10, 20), 0, 4, "head"))
    assert pts[0].tolist() == [10, 20]                       # the tip
    assert pts[:, 0].max() == 10 and pts[:, 0].min() == 6    # pointing right, 4 mm long
    down = np.asarray(arrow_points((0, 0), 90, 4, "arrow"))
    assert np.allclose(down[0], 0) and down[:, 1].min() == pytest.approx(-4)  # pointing down: body above the tip


def _px(mm, dpi):
    return int(round(mm / 25.4 * dpi))


@pytest.mark.parametrize("rotate,flip", [(0, False), (90, True)])
def test_arrows_on_inset_and_every_single(data, rotate, flip):
    """Each arrow is drawn on the inset and on every single panel (grey extras included) at
    the same image position, not on the overview; switching arrows off changes nothing else."""
    dpi = 300
    items = [{"x": 121.5, "y": 131.5, "group": 0, "angle": 135}, {"x": 160, "y": 115, "group": 1, "angle": 30}]
    common = dict(inset={"bbox_px": [100, 100, 180, 160], "placement": "side"}, view={"rotate": rotate, "flip": flip},
                  panels={"singles": "below", "singles_view": "inset", "singles_columns": 3},
                  extra_channels=[{"name": "Ki67", "min": 0, "max": 50000}], scalebar={"show": False},
                  style={"background": "white"}, labels={"position": "right"},   # same layout with and without legend
                  output={"basename": "a", "width_mm": 120, "dpi": dpi, "formats": ["png"]})
    spec = base_spec(**common, arrows={"items": items, "size_pt": 9, "outline_pt": 0,
                                       "groups": [{"label": "T", "color": RED}, {"label": "B", "color": CYAN}]})
    render(spec, out_base="with")
    render(base_spec(**common), out_base="without")
    w = np.asarray(Image.open("with.png").convert("RGB")).astype(int)
    wo = np.asarray(Image.open("without.png").convert("RGB")).astype(int)

    p = prepare(spec)
    lay = p.lay
    assert len(lay["singles"]) == 3 and p.singles[2][1] is True  # DAPI, CD3, then grey Ki67
    panels = [lay["inset"], *lay["singles"]]
    for rect in panels:
        for it, col in zip(items, (RED, CYAN)):
            u, v = p.inset_view.point(it["x"] - 100, it["y"] - 100)
            tip = (rect[0] + u / p.inset_view.vw * rect[2], rect[1] + v / p.inset_view.vh * rect[3])
            inner = np.asarray(arrow_points(tip, it["angle"], 9 * PT_MM, "head"))
            x, y = 0.6 * inner[0] + 0.2 * inner[1] + 0.2 * inner[3]  # well inside the head
            got = w[_px(y, dpi), _px(x, dpi)]
            want = [int(col[i:i + 2], 16) for i in (1, 3, 5)]
            assert np.abs(got - want).max() <= 3, (rect, it, got)
    # the overview has no arrows (there is an inset and arrows.main is off)
    mx, my, mw, mh = lay["main"]
    sl = np.s_[_px(my, dpi) + 2:_px(my + mh, dpi) - 2, _px(mx, dpi) + 2:_px(mx + mw, dpi) - 2]
    assert np.array_equal(w[sl], wo[sl])
    # the legend lists both groups
    assert [e["text"] for e in lay["arrow_legend"]] and len(lay["arrow_legend"]) == 2
    txt = open("suppl/with_legend.txt").read()
    assert "Arrows mark 2 positions" in txt and "Ki67 0-50000" in txt


def test_arrows_on_main_without_inset(data):
    items = [{"x": 200, "y": 150, "group": 0, "angle": 0}]
    spec = base_spec(arrows={"items": items, "size_pt": 12, "outline_pt": 0, "groups": [{"color": RED}]},
                     labels={"position": "none"}, scalebar={"show": False}, style={"gap_mm": 0},
                     output={"basename": "m", "width_mm": 400 / 200 * 25.4, "dpi": 200, "formats": ["png"]})
    render(spec, out_base="m")
    out = np.asarray(Image.open("m.png").convert("RGB")).astype(int)
    # native pixels: tip at x 200; the head extends 12 pt to the left of it
    y, x = 150, 200 - _px(0.4 * 12 * PT_MM, 200)
    assert out[y, x].tolist() == [255, 0, 0]
    assert arrow_legend(normalize(spec)) == []  # no label, no legend entry


def test_singles_of_inset_use_inset_scale(data):
    spec = base_spec(inset={"bbox_px": [100, 100, 180, 140]}, panels={"singles": "right", "singles_view": "inset"},
                     scalebar={"singles": "first"})
    p = prepare(spec)
    r = p.lay["singles"][0]
    assert r[3] / r[2] == pytest.approx(40 / 80)  # the inset's aspect, not the region's 300/400
    render(spec, out_base="s")


def test_single_panels_only(data):
    """panels.main false: the figure is only the grid of single-channel panels, at full width,
    with a scale bar on the first panel even though none was asked for on the singles."""
    with pytest.raises(ValueError):
        normalize(base_spec(panels={"main": False, "singles_merged": False}))
    spec = base_spec(panels={"main": False, "singles_color": "gray", "singles_view": "inset"},
                     inset={"bbox_px": [100, 100, 180, 160]}, extra_channels=[{"name": "Ki67", "min": 0, "max": 50000}],
                     style={"background": "white", "gap_mm": 1},
                     output={"basename": "f", "width_mm": 120, "dpi": 300, "formats": ["png"]})
    p = prepare(spec)
    lay = p.lay
    assert lay["main"] is None and lay["inset"] is None and lay["side"] is None and len(lay["singles"]) == 3
    assert lay["singles"][-1][0] + lay["singles"][-1][2] == pytest.approx(120)
    assert lay["singles"][0][3] / lay["singles"][0][2] == pytest.approx(60 / 80)   # the inset's proportions
    render(spec, out_base="f")
    im = np.asarray(Image.open("f.png").convert("RGB")).astype(int)
    assert abs(im.shape[0] - _px(lay["H"], 300)) <= 1
    txt = open("suppl/f_legend.txt").read()
    assert "Only single-channel panels are shown (of the inset)" in txt and "Scale bar on the single-channel panels" in txt
    # the scale bar (white) sits in the bottom-right corner of the first panel only
    def corner(rect):
        x, y, w, h = rect
        return im[_px(y + 0.8 * h, 300):_px(y + h, 300) - 2, _px(x + 0.6 * w, 300):_px(x + w, 300) - 2]
    assert (corner(lay["singles"][0]) == 255).all(axis=-1).sum() > 20
    assert (corner(lay["singles"][1]) == 255).all(axis=-1).sum() == 0
