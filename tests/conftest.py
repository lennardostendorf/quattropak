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


def write_ngff(path, stack, names=("DAPI", "CD3", "Ki67"), px=0.5, version="0.5", omero=True, levels=2):
    """Minimal OME-NGFF image (axes c, y, x): 0.5 = Zarr v3 format, attributes under "ome";
    0.4 = Zarr v2 format, attributes at the top level. Each level halves y and x."""
    import zarr

    g = zarr.open_group(str(path), mode="w", zarr_format=3 if version == "0.5" else 2)
    datasets = []
    for lv in range(levels):
        f = 2 ** lv
        a = np.ascontiguousarray(stack[:, ::f, ::f])
        g.create_array(str(lv), data=a, chunks=(1, min(64, a.shape[1]), min(64, a.shape[2])))
        datasets.append({"path": str(lv), "coordinateTransformations": [{"type": "scale", "scale": [1.0, px * f, px * f]}]})
    axes = [{"name": "c", "type": "channel"}, {"name": "y", "type": "space", "unit": "micrometer"},
            {"name": "x", "type": "space", "unit": "micrometer"}]
    meta = {"multiscales": [{"axes": axes, "datasets": datasets}]}
    if version == "0.4":
        meta["multiscales"][0]["version"] = "0.4"
    if omero:
        meta["omero"] = {"channels": [{"label": n} for n in names]}
    if version == "0.5":
        g.attrs["ome"] = {"version": "0.5", **meta}
    else:
        g.attrs.update(meta)


def write_bf2raw(root, series, version="0.5"):
    """bioformats2raw collection: series = [(stack, names)], names only in OME/METADATA.ome.xml."""
    import zarr
    from pathlib import Path

    root = Path(root)
    g = zarr.open_group(str(root), mode="w", zarr_format=3 if version == "0.5" else 2)
    if version == "0.5":
        g.attrs["ome"] = {"version": "0.5", "bioformats2raw.layout": 3}
    else:
        g.attrs["bioformats2raw.layout"] = 3
    xml = []
    for i, (st, names) in enumerate(series):
        write_ngff(root / str(i), st, names, version=version, omero=False)
        xml.append(f'<Image ID="Image:{i}" Name="s{i}"><Pixels ID="Pixels:{i}">'
                   + "".join(f'<Channel ID="Channel:{i}:{k}" Name="{c}"/>' for k, c in enumerate(names)) + "</Pixels></Image>")
    (root / "OME").mkdir()
    (root / "OME" / "METADATA.ome.xml").write_text(
        '<?xml version="1.0"?><OME xmlns="http://www.openmicroscopy.org/Schemas/OME/2016-06">' + "".join(xml) + "</OME>")


def write_qptiff(path, stack, names, px=0.4977):
    """Akoya/PerkinElmer-style .qptiff: one page per channel with <Biomarker> in the description,
    a thumbnail, and one reduced-resolution level."""
    def desc(kind, n=""):
        return (f"<PerkinElmer-QPI-ImageDescription><ImageType>{kind}</ImageType><Name>{n}</Name>"
                f"<Biomarker>{n}</Biomarker></PerkinElmer-QPI-ImageDescription>")
    with tifffile.TiffWriter(path) as tw:
        for a, n in zip(stack, names):
            tw.write(a, tile=(64, 64), description=desc("FullResolution", n), software="PerkinElmer-QPI", metadata=None,
                     resolution=(1e4 / px, 1), resolutionunit="CENTIMETER")
        th = (stack[0, ::8, ::8] // 256).astype(np.uint8)
        tw.write(np.stack([th] * 3, -1), description=desc("Thumbnail"), software="PerkinElmer-QPI", metadata=None)
        for a, n in zip(stack, names):
            tw.write(a[::2, ::2], tile=(64, 64), description=desc("ReducedResolution", n), software="PerkinElmer-QPI",
                     metadata=None)


def write_multi_ometiff(path, img, names=("DAPI", "CD3", "Ki67"), px=0.5):
    """OME-TIFF with three <Image>s, as from MCD Viewer or bfconvert: ROI_A (img), a macro RGB
    image, ROI_B (img flipped, channels in another order)."""
    md = {"axes": "CYX", "PhysicalSizeX": px, "PhysicalSizeY": px, "PhysicalSizeXUnit": "µm", "PhysicalSizeYUnit": "µm"}
    with tifffile.TiffWriter(path, ome=True) as tw:
        tw.write(img, photometric="minisblack", metadata={**md, "Name": "ROI_A", "Channel": {"Name": list(names)}})
        tw.write(np.zeros((40, 50, 3), np.uint8), photometric="rgb", metadata={"axes": "YXS", "Name": "macro"})
        tw.write(img[::-1, ::-1, ::-1].copy(), photometric="minisblack",
                 metadata={**md, "Name": "ROI_B", "Channel": {"Name": list(names)[::-1]}})
