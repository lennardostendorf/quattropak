import json

import numpy as np
import pandas as pd
import pytest
import tifffile


def make_image(path, h=300, w=400, px=0.5, seed=0):
    """Three channels of blobs (nuclei, a membrane-like ring marker, a sparse marker), mostly
    exact zeros like background-subtracted MELC data, plus the matching label mask."""
    rng = np.random.default_rng(seed)
    yy, xx = np.mgrid[0:h, 0:w]
    lab = np.zeros((h, w), np.uint32)
    img = np.zeros((3, h, w), np.float32)
    centres = []
    k = 0
    for _ in range(60):
        cy, cx = rng.integers(12, h - 12), rng.integers(12, w - 12)
        if any((cy - a) ** 2 + (cx - b) ** 2 < 18 ** 2 for a, b in centres):
            continue
        centres.append((cy, cx))
        k += 1
        d2 = (yy - cy) ** 2 + (xx - cx) ** 2
        lab[d2 < 9 ** 2] = k
        img[0][d2 < 6 ** 2] += 20000
        if k % 3 == 0:
            img[1][(d2 < 9 ** 2) & (d2 >= 6 ** 2)] += 30000
        if k % 5 == 0:
            img[2][d2 < 8 ** 2] += 50000
    img = np.clip(img, 0, 65535).astype(np.uint16)
    tifffile.imwrite(path, img, photometric="minisblack", ome=True,
                     metadata={"axes": "CYX", "Channel": {"Name": ["DAPI", "CD3", "Ki67"]},
                               "PhysicalSizeX": px, "PhysicalSizeY": px,
                               "PhysicalSizeXUnit": "µm", "PhysicalSizeYUnit": "µm"})
    return img, lab, centres


@pytest.fixture
def data(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("MPLCONFIGDIR", str(tmp_path / "mpl"))
    img, lab, centres = make_image(tmp_path / "img.ome.tif")
    tifffile.imwrite(tmp_path / "labels.tif", lab)
    ids = np.arange(1, len(centres) + 1)
    cy = np.array([c[0] for c in centres]) + 0.5
    cx = np.array([c[1] for c in centres]) + 0.5
    df = pd.DataFrame({"object_id": ids, "x_px": cx, "y_px": cy,
                       "CD3:cell:mean": [img[1][lab == i].mean() for i in ids],
                       "cluster": np.where(ids % 3 == 0, "T cell", np.where(ids % 5 == 0, "Ki67+", "other"))})
    df.to_csv(tmp_path / "cells.csv", index=False)
    (tmp_path / "regions.geojson").write_text(json.dumps({"type": "FeatureCollection", "features": [
        {"type": "Feature", "properties": {"name": "R1"},
         "geometry": {"type": "Polygon", "coordinates": [[[20, 20], [380, 30], [370, 280], [30, 260], [20, 20]]]}},
        {"type": "Feature", "properties": {"name": "zoom"},
         "geometry": {"type": "Polygon", "coordinates": [[[100, 100], [180, 100], [180, 160], [100, 160], [100, 100]]]}}]}))
    return {"dir": tmp_path, "img": img, "lab": lab, "df": df}


def base_spec(**over):
    s = {"image": {"path": "img.ome.tif"},
         "channels": [{"name": "DAPI", "color": "#3d6bff", "min": 0, "max": 20000},
                      {"name": "CD3", "color": "#00ff00", "min": 0, "max": 30000, "gamma": 0.8}],
         "output": {"basename": "fig", "width_mm": 120, "dpi": 200, "formats": ["png"]}}
    s.update(over)
    return s
