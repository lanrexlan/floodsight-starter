"""
Recompute only dist_to_water_m on the existing feature grid.

Use this after changing what counts as water, instead of rebuilding the whole
grid and its terrain layers. Then rescore:

    python scripts/02b_recompute_water_distance.py --extract
    python scripts/03_compute_susceptibility.py --quantile

--extract rebuilds data/raw/osm/clipped/water.gpkg from the OSM download first.
"""

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
logging.basicConfig(level=logging.INFO)
log = logging.getLogger(__name__)


def main(extract: bool = False) -> None:
    import geopandas as gpd

    from floodsight.config import PROCESSED_DIR, RAW_DIR
    from floodsight.processing.features import compute_water_distance

    water_path = RAW_DIR / "osm" / "clipped" / "water.gpkg"
    if extract:
        from floodsight.download.osm import extract_water

        water = extract_water(RAW_DIR / "osm" / "nigeria-latest.osm.pbf")
        water_path.parent.mkdir(parents=True, exist_ok=True)
        water_path.unlink(missing_ok=True)
        water.to_file(water_path, driver="GPKG")
        log.info("Saved %d water features to %s", len(water), water_path)

    grid_path = PROCESSED_DIR / "feature_grid.gpkg"
    grid = gpd.read_file(grid_path)
    centroids = gpd.GeoDataFrame(geometry=grid.geometry.centroid, crs=grid.crs)
    grid["dist_to_water_m"], grid["water_source"] = compute_water_distance(
        centroids, gpd.read_file(water_path), PROCESSED_DIR / "landcover_mosaic.tif"
    )
    grid_path.unlink()  # replace, never add a second layer
    grid.to_file(grid_path, layer="feature_grid", driver="GPKG")
    log.info("Updated %s\n%s\n%s", grid_path, grid["dist_to_water_m"].describe(),
             grid["water_source"].value_counts())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--extract", action="store_true", help="rebuild the OSM water layer first")
    main(parser.parse_args().extract)
