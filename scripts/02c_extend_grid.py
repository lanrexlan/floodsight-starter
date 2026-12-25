"""
Add LGAs to the existing grid without changing the squares already there.

    python scripts/02c_extend_grid.py [--rasters FOLDER] [--lga NAME ...]
    python scripts/03_compute_susceptibility.py      (never --quantile here)
    python scripts/05_tag_street_risk.py
    python scripts/prepare_release_assets.py

Adds the LGAs in AOI_LGAS that scored_grid.gpkg does not have yet, on the same
lattice (400 m squares in outer Lagos, 200 m elsewhere). Existing rows keep their
order, identifiers and values. Stops if a source raster does not cover a new
square. --rasters names a folder with its own dem_mosaic, landcover_mosaic,
slope_deg, flow_accum and hand_m, for areas outside the main tiles.
"""

from __future__ import annotations

import logging
import re
import sys
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd
from shapely.geometry import box

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
logging.basicConfig(level=logging.INFO)
log = logging.getLogger(__name__)

MIN_PIECE_M2 = 400  # skip slivers left where a square only just touches an LGA


def new_cells(outline, lga: str, origin: tuple[float, float], size: int) -> gpd.GeoDataFrame:
    """Squares of the shared lattice, cut to one LGA. The identifier names the LGA
    and lattice position, so it never depends on what else is in the grid."""
    minx, miny, maxx, maxy = outline.bounds
    first_col, last_col = (int(np.floor((x - origin[0]) / size)) for x in (minx, maxx))
    first_row, last_row = (int(np.floor((y - origin[1]) / size)) for y in (miny, maxy))
    slug = re.sub(r"[^a-z]+", "-", lga.lower()) + ("" if size == 200 else f"-{size}m")
    places = [(col, row) for col in range(first_col, last_col + 1) for row in range(first_row, last_row + 1)]
    squares = gpd.GeoSeries([box(origin[0] + c * size, origin[1] + r * size,
                                 origin[0] + (c + 1) * size, origin[1] + (r + 1) * size) for c, r in places])
    pieces = squares.intersection(outline)
    keep = (pieces.area >= MIN_PIECE_M2).to_numpy()
    # The centre of the full square, as in the original grid.
    return gpd.GeoDataFrame({
        "cell_id": [f"{slug}-{c}-{r}" for (c, r), k in zip(places, keep) if k],
        "centroid_x": squares[keep].centroid.x.to_numpy(), "centroid_y": squares[keep].centroid.y.to_numpy(),
        "lga_name": lga}, geometry=pieces[keep].to_numpy())


def main(rasters: Path | None = None, only: list[str] | None = None) -> None:
    import json

    from floodsight.config import AOI_LGAS, GRID_RESOLUTION_M, PROCESSED_DIR, RAW_DIR, WORKING_CRS, cell_size_m
    from floodsight.download.boundaries import filter_pilot_lgas
    from floodsight.processing.features import build_feature_table

    grid = gpd.read_file(PROCESSED_DIR / "scored_grid.gpkg")
    lgas = filter_pilot_lgas(RAW_DIR / "boundaries" / "NGA_ADM2.geojson").to_crs(WORKING_CRS)
    if "lga_name" not in grid:
        # Each piece was cut from exactly one LGA, so an inside point names it.
        inside = gpd.GeoDataFrame(geometry=grid.representative_point(), crs=grid.crs)
        joined = inside.sjoin(lgas[["lga_name", "geometry"]], how="left", predicate="within")
        grid["lga_name"] = joined[~joined.index.duplicated()]["lga_name"]
        if grid["lga_name"].isna().any():
            raise SystemExit("Some existing squares lie outside every LGA outline.")

    wanted = [name for name in only or AOI_LGAS if name not in set(grid["lga_name"])]
    if not wanted:
        raise SystemExit("Every LGA in AOI_LGAS is already in the grid.")
    full = grid[grid.area > GRID_RESOLUTION_M**2 - 1].bounds.iloc[0]
    origin = (full.minx % GRID_RESOLUTION_M, full.miny % GRID_RESOLUTION_M)
    outlines = lgas.set_index("lga_name").geometry
    pieces = pd.concat([new_cells(outlines[name], name, origin, cell_size_m(name)) for name in wanted], ignore_index=True)
    pieces = gpd.GeoDataFrame(pieces, geometry="geometry", crs=WORKING_CRS)

    base = rasters or PROCESSED_DIR
    terrain = rasters or PROCESSED_DIR / "terrain"
    added = build_feature_table(
        pieces, base / "dem_mosaic.tif", terrain / "slope_deg.tif", terrain / "flow_accum.tif",
        terrain / "hand_m.tif", base / "landcover_mosaic.tif", PROCESSED_DIR / "population_mosaic.tif",
        gpd.read_file(RAW_DIR / "osm" / "clipped" / "water.gpkg"))
    uncovered = added[["elevation_m", "slope_deg", "flow_accum", "landcover_class"]].isna().any(axis=1)
    if uncovered.any():
        raise SystemExit(f"Source rasters do not cover {added[uncovered].lga_name.value_counts().to_dict()}")

    scores = [c for c in grid if c.startswith("risk_") or c in ("flood_score", "hazard_score")]
    combined = pd.concat([grid.drop(columns=scores), added], ignore_index=True)
    out = PROCESSED_DIR / "feature_grid.gpkg"
    out.unlink(missing_ok=True)
    gpd.GeoDataFrame(combined, geometry="geometry", crs=WORKING_CRS).to_file(out, layer="feature_grid", driver="GPKG")
    print(json.dumps({"existing": len(grid), "added": added["lga_name"].value_counts().to_dict(), "total": len(combined)}, indent=1))


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--rasters", type=Path)
    parser.add_argument("--lga", action="append")
    args = parser.parse_args()
    main(args.rasters, args.lga)
