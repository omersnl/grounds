"""Download the raw map layers Grounds is built from.

Source: Overture Maps Foundation, read straight from its public S3 bucket.
Overture publishes Parquet files sorted by location, so the bounding-box filter
below only downloads the row groups that touch Charlottesville, not the planet.

    python pipeline/fetch_overture.py            # writes data/raw/*.parquet
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pyarrow.compute as pc
import pyarrow.dataset as ds
import pyarrow.fs as fs
import pyarrow.parquet as pq

RELEASE = "2026-12-16.0"
WEST, SOUTH, EAST, NORTH = -78.535, 38.018, -78.485, 38.060
LAYERS = [
    ("transportation", "segment"),
    ("transportation", "connector"),
    ("buildings", "building"),
    ("places", "place"),
    ("base", "water"),
    ("base", "land_use"),
    ("base", "infrastructure"),
]
RAW = Path(__file__).resolve().parents[1] / "data" / "raw"


def fetch(layer: tuple[str, str]) -> None:
    theme, kind = layer
    s3 = fs.S3FileSystem(anonymous=True, region="us-west-2")
    path = f"overturemaps-us-west-2/release/{RELEASE}/theme={theme}/type={kind}/"
    in_box = (
        (pc.field("bbox", "xmin") < EAST) & (pc.field("bbox", "xmax") > WEST)
        & (pc.field("bbox", "ymin") < NORTH) & (pc.field("bbox", "ymax") > SOUTH)
    )
    table = ds.dataset(path, filesystem=s3, format="parquet").to_table(filter=in_box)
    pq.write_table(table, RAW / f"{kind}.parquet")
    print(f"{kind}: {len(table):,} rows")


if __name__ == "__main__":
    RAW.mkdir(parents=True, exist_ok=True)
    with ThreadPoolExecutor(3) as pool:
        list(pool.map(fetch, LAYERS))
