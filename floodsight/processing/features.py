"""
Sample all raster/vector layers onto the modelling grid's cell centroids,
matching README workflow steps 7-9 ("Extract OSM features", "Create
distance-to-water raster", "Add raster and vector values to each grid
cell").

Requires: pip install geopandas rasterio shapely
"""

from __future__ import annotations

import logging

import geopandas as gpd
import numpy as np
import rasterio
from shapely.geometry import Point

logging.basicConfig(level=logging.INFO)
log = logging.getLogger(__name__)


def sample_raster_at_points(raster_path, points_gdf: gpd.GeoDataFrame, band: int = 1) -> np.ndarray:
    """Sample a single-band raster at each point in points_gdf (must be in
    the raster's CRS already — reproject points_gdf.to_crs(raster_crs)
    before calling if needed)."""
    with rasterio.open(raster_path) as src:
        if points_gdf.crs != src.crs:
            points_gdf = points_gdf.to_crs(src.crs)
        coords = [(geom.x, geom.y) for geom in points_gdf.geometry]
        values = np.array([v[band - 1] for v in src.sample(coords)], dtype=float)
        nodata = src.nodata
        if nodata is not None:
            values = np.where(values == nodata, np.nan, values)
    return values


def compute_distance_to_water(
    grid_centroids: gpd.GeoDataFrame, water_gdf: gpd.GeoDataFrame
) -> np.ndarray:
    """Euclidean distance (meters) from each grid centroid to the nearest
    water feature, in the working metric CRS. For large datasets, build a
    spatial index first (GeoPandas does this automatically via STRtree on
    .distance() in recent versions, but for big AOIs consider sjoin_nearest
    instead of a full distance matrix).

    If water_gdf is empty (e.g. you haven't run the OSM download yet),
    this returns NaN for every cell rather than crashing — NaN is a
    clearer "not computed" signal than a fabricated distance, and
    susceptibility.py's normalization will need real values here before
    risk_waterdist means anything. Run floodsight/download/osm.py and
    rerun this step once you have it."""
    if water_gdf.empty:
        log.warning(
            "water_gdf is empty — dist_to_water_m will be NaN for every "
            "cell. Run `python -m floodsight.download.osm` (or the helper "
            "in scripts/01_download_all.py) for a real water layer, then "
            "rerun feature building."
        )
        return np.full(len(grid_centroids), np.nan)

    if water_gdf.crs != grid_centroids.crs:
        water_gdf = water_gdf.to_crs(grid_centroids.crs)
    water_index = water_gdf.sindex
    _, distances = water_index.nearest(
        grid_centroids.geometry.to_numpy(), return_all=False, return_distance=True
    )
    return distances


# ESA WorldCover "Permanent water bodies"
WORLDCOVER_OPEN_WATER = 80


def distance_to_open_water(
    landcover_path, points_gdf: gpd.GeoDataFrame, search_m: float = 10_000
) -> np.ndarray:
    """Distance (metres) from each point to the nearest WorldCover open-water
    pixel; 0 where the point itself falls on open water.

    This is what brings in the lagoon and the sea, which OSM often maps only as
    coastline. Points further than search_m from the raster edge may be
    slightly over-estimated; water beyond the window is not seen.
    """
    from rasterio.windows import Window, from_bounds
    from scipy.ndimage import distance_transform_edt

    with rasterio.open(landcover_path) as src:
        if not src.crs.is_projected:
            raise ValueError("landcover raster must be in a metric CRS")
        pts = points_gdf.to_crs(src.crs) if points_gdf.crs != src.crs else points_gdf
        minx, miny, maxx, maxy = pts.total_bounds
        window = from_bounds(minx - search_m, miny - search_m, maxx + search_m, maxy + search_m,
                             src.transform).round_offsets().round_lengths()
        window = window.intersection(Window(0, 0, src.width, src.height))
        land = src.read(1, window=window) != WORLDCOVER_OPEN_WATER
        transform = src.window_transform(window)
        pixel = (abs(src.transform.e), abs(src.transform.a))
    if land.all():
        log.warning("No WorldCover open water within the search window")
        return np.full(len(pts), np.nan)
    dist = distance_transform_edt(land, sampling=pixel).astype("float32")
    rows, cols = rasterio.transform.rowcol(transform, pts.geometry.x.to_numpy(), pts.geometry.y.to_numpy())
    rows, cols = np.asarray(rows, dtype=int), np.asarray(cols, dtype=int)
    inside = (rows >= 0) & (rows < dist.shape[0]) & (cols >= 0) & (cols < dist.shape[1])
    out = np.full(len(pts), np.nan)
    out[inside] = dist[rows[inside], cols[inside]]
    return out


def compute_water_distance(
    grid_centroids: gpd.GeoDataFrame, water_gdf: gpd.GeoDataFrame, landcover_path=None
) -> tuple[np.ndarray, np.ndarray]:
    """Distance to the nearest water from either source, and which source it was.

    Returns (dist_to_water_m, water_source) with water_source "worldcover",
    "osm" or "none". The source is stored so a 0 m value on dry land cover can
    always be traced to a mapped water feature.
    """
    osm = compute_distance_to_water(grid_centroids, water_gdf)
    wc = (distance_to_open_water(landcover_path, grid_centroids)
          if landcover_path is not None else np.full(len(grid_centroids), np.nan))
    dist = np.fmin(osm, wc)
    source = np.where(np.isnan(dist), "none", np.where(np.isnan(osm) | (wc <= osm), "worldcover", "osm"))
    return dist, source


def build_feature_table(
    grid: gpd.GeoDataFrame,
    dem_path,
    slope_path,
    flow_accum_path,
    hand_path,
    landcover_path,
    population_path,
    water_gdf: gpd.GeoDataFrame,
) -> gpd.GeoDataFrame:
    """Join every static layer onto the grid centroids and return an
    enriched copy of `grid` ready for processing/susceptibility.py."""
    centroids = grid.copy()
    centroids["geometry"] = centroids.geometry.centroid

    df = grid.copy()
    df["elevation_m"] = sample_raster_at_points(dem_path, centroids)
    df["slope_deg"] = sample_raster_at_points(slope_path, centroids)
    df["flow_accum"] = sample_raster_at_points(flow_accum_path, centroids)
    df["hand_m"] = sample_raster_at_points(hand_path, centroids)
    df["landcover_class"] = sample_raster_at_points(landcover_path, centroids)
    df["population_density"] = sample_raster_at_points(population_path, centroids)
    # WorldPop's nodata is mostly open water (lagoon/creek/sea) — "zero
    # people live in the water" is a real, correct value, not a gap the
    # way a missing DEM/HAND cell is. Filling with 0 here (rather than
    # leaving NaN, which would make the cell drop out of scoring
    # entirely) is a deliberate semantic choice, not a generic NaN patch
    # — don't copy this pattern onto elevation_m/slope_deg/flow_accum/
    # hand_m, where NaN genuinely does mean "unknown."
    df["population_density"] = df["population_density"].fillna(0)
    df["dist_to_water_m"], df["water_source"] = compute_water_distance(
        centroids, water_gdf, landcover_path
    )

    n_missing = df[["elevation_m", "slope_deg", "flow_accum", "hand_m"]].isna().any(axis=1).sum()
    if n_missing:
        log.warning(
            "%d of %d grid cells have at least one missing raster value "
            "(likely outside raster coverage) — drop or fill these before "
            "scoring.",
            n_missing,
            len(df),
        )

    return df
