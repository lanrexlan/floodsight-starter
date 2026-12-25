"""
Does the risk map rank squares that really flooded above squares that did not?

    python scripts/check_map_against_radar.py [other_scored_grid.gpkg ...]

Compares scored grids with two Sentinel-1 flood maps (data/raw/sentinel1, kept
out of the repository because of size). A square counts as flooded if at least
10% of it was. Open water is left out. The score is the AUC: 0.5 is chance, 1.0
is perfect. The range comes from resampling 2 km blocks, because neighbouring
squares are not independent. See SUSCEPTIBILITY_CHECK.md for limits.
"""
from __future__ import annotations

import sys
from pathlib import Path

import geopandas as gpd
import numpy as np
import rasterio
from rasterio.features import rasterize
from scipy.stats import rankdata

ROOT = Path(__file__).resolve().parent.parent
SCENES = {"July 2021": "flood_extent_20210710.tif", "July 2024": "flood_extent_20240704.tif"}
FLOODED_SHARE = 0.10


def flooded_share(grid, path):
    with rasterio.open(path) as src:
        flood = src.read(1) == 1
        zones = rasterize(((geom, i + 1) for i, geom in enumerate(grid.to_crs(src.crs).geometry)),
                          flood.shape, transform=src.transform, fill=0, dtype="int32")
    pixels = np.bincount(zones.ravel(), minlength=len(grid) + 1)[1:]
    wet = np.bincount(zones.ravel(), weights=flood.ravel(), minlength=len(grid) + 1)[1:]
    return np.where(pixels > 0, wet / np.maximum(pixels, 1), np.nan)


def auc(score, flooded):
    ranks, hit = rankdata(score), flooded.sum()
    return (ranks[flooded].sum() - hit * (hit + 1) / 2) / (hit * (len(flooded) - hit))


def main(paths):
    grids = {Path(p).name: gpd.read_file(p) for p in paths}
    first = next(iter(grids.values()))
    centre = first.to_crs(32631).centroid
    block = (centre.x // 2000).astype(int).astype(str) + "_" + (centre.y // 2000).astype(int).astype(str)
    for scene, name in SCENES.items():
        share = flooded_share(first, ROOT / "data/raw/sentinel1" / name)
        use = ~np.isnan(share) & (first.landcover_class != 80).to_numpy()
        flooded = share[use] >= FLOODED_SHARE
        blocks = block.to_numpy()[use]
        members = [np.flatnonzero(blocks == b) for b in np.unique(blocks)]
        rng = np.random.default_rng(0)
        draws = [np.concatenate([members[i] for i in rng.integers(len(members), size=len(members))]) for _ in range(200)]
        print(f"{scene}: {use.sum():,} squares, {flooded.sum():,} flooded")
        for label, grid in grids.items():
            score = grid.hazard_score.to_numpy()[use]
            high = grid.risk_class.astype(str).isin(["High", "Very High"]).to_numpy()[use]
            low, up = np.percentile([auc(score[d], flooded[d]) for d in draws], [2.5, 97.5])
            print(f"  {label:32s} AUC {auc(score, flooded):.3f} ({low:.2f} to {up:.2f}); "
                  f"High+ holds {high[flooded].mean():.0%} of flooded squares and {high.mean():.0%} of all")


if __name__ == "__main__":
    main(sys.argv[1:] or [ROOT / "data/processed/scored_grid.gpkg"])
