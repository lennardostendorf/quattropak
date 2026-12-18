"""Reading a vollmilch output folder: for a sample, its image, region outline, cell mask and cell
tables, as `quattropak compose --vollmilch` and `quattropak batch --vollmilch` use them."""
from __future__ import annotations

import json
import logging
from pathlib import Path

log = logging.getLogger("quattropak")
LABELS_FILE = "cell_labels.parquet"   # vollmilch's config cell_labels (e.g. Seurat cell types), merged
_warned: set = set()


def labels_table(out: Path) -> Path | None:
    """vollmilch_out/cell_labels.parquet if vollmilch wrote one; warns (once) when a labels CSV it came
    from changed since, as vollmilch rewrites the file only when it loads the cells again."""
    f = out / LABELS_FILE
    if not f.exists():
        return None
    key = str(f.resolve())
    if key not in _warned:
        _warned.add(key)
        try:
            import pyarrow.parquet as pq

            meta = json.loads((pq.read_schema(f).metadata or {}).get(b"vollmilch.cell_labels", b"{}"))
        except (OSError, ValueError) as e:
            log.debug("cell labels metadata of %s: %s", f, e)
            meta = {}
        newer = [s["path"] for s in meta.get("sources", [])
                 if Path(s["path"]).exists() and Path(s["path"]).stat().st_mtime > float(s.get("mtime", 0)) + 1]
        if newer:
            log.warning("cell labels: %s changed after vollmilch wrote %s; run `vollmilch report` (or inspect) "
                        "to update the cell types", ", ".join(Path(x).name for x in newer), f)
    return f


def vollmilch_dir(path) -> Path:
    """The vollmilch output folder: the folder given, or its vollmilch_out subfolder."""
    out = Path(path)
    return out / "vollmilch_out" if (out / "vollmilch_out").is_dir() else out


def list_samples(path) -> list[str]:
    """Names of the samples in a vollmilch output folder (those with a meta.json), sorted."""
    sd = vollmilch_dir(path) / "samples"
    return sorted(p.name for p in sd.iterdir() if (p / "meta.json").exists()) if sd.is_dir() else []


def is_vollmilch_table(path) -> bool:
    """True for the cell tables vollmilch writes per sample or for all samples (samples/<s>/cells.parquet,
    embeddings/*.parquet): `--vollmilch` adds those of each sample itself."""
    p = Path(path)
    if p.name == "cells.parquet" and p.parent.parent.name == "samples" and (p.parent / "meta.json").exists():
        return True
    return p.parent.name == "embeddings" and (p.parent.parent / "samples").is_dir()


def vollmilch_sample(path, sample: str, extra_tables=(), image=None, series=None) -> dict:
    """{image, series, region, mask, tables, sample} of one sample. `image`/`series` replace the
    sample's image; `extra_tables` come after the sample's cells.parquet and vollmilch's cell labels,
    before the embeddings."""
    out = vollmilch_dir(path)
    sd = out / "samples" / sample
    meta_p = sd / "meta.json"
    if not meta_p.exists():
        raise FileNotFoundError(f"{meta_p} not found; samples in {out}: {', '.join(list_samples(out)) or 'none'}")
    meta = json.loads(meta_p.read_text())
    img = image or meta.get("image_path")
    if series is None:
        series = 0 if image else int(meta.get("image_series") or 0)
    if not img or not Path(img).exists():
        raise FileNotFoundError(f"image {img!r} from {meta_p} not found; give the image path as the first argument")
    if meta.get("geometry"):
        region = {"type": "polygon", "name": meta.get("name") or sample, "source": f"vollmilch:{sample}",
                  "geometry": meta["geometry"]}
    else:
        y0, y1, x0, x1 = meta["bbox"]
        region = {"type": "bbox", "name": meta.get("name") or sample, "bbox_px": [x0, y0, x1, y1]}
    mask = str(sd / "cell_labels.tif") if (sd / "cell_labels.tif").exists() else None
    lab = labels_table(out)
    tables = [t for t in extra_tables if lab is None or Path(t).resolve() != lab.resolve()]
    if lab is not None:
        tables.insert(0, str(lab))
    if (sd / "cells.parquet").exists():
        tables.insert(0, str(sd / "cells.parquet"))
    emb = out / "embeddings"
    if emb.is_dir():
        tables += [str(p) for p in sorted(emb.glob("*.parquet"))]
    return {"image": str(img), "series": int(series), "region": region, "mask": mask, "tables": tables,
            "sample": sample}
