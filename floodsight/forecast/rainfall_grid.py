"""
Phase 14: Spatial rainfall grid — per-cell observed + forecast rainfall.

Instead of applying a single city-centre forecast to every grid cell,
this module fetches GFS data at a 3×3 grid of points across the Lagos AOI
and optionally layers IMERG satellite observed rainfall on top.

Architecture
------------
             ┌──────────────────────┐   ┌───────────────────────┐
observed_24h │  GPM IMERG  (0.1°)   │ or│  GFS analysis (0.25°) │  ← fallback
             └──────────────────────┘   └───────────────────────┘
                                │
forecast_24/72h   GFS (0.25°, 14 points across Lagos)
                                │
                                ▼
              nearest-neighbour interpolation → each cell centroid
                                │
                                ▼
              per-cell { rain_24h_mm, rain_72h_mm }

Why nearest-neighbour
---------------------
GFS cells are ~28 km wide — larger than most Lagos LGAs.  Smooth
interpolation (IDW, kriging) would imply sub-model-resolution accuracy
that the source data does not support.  Nearest-neighbour is fast,
deterministic, and matches the native Voronoi structure of GFS tiles.

Caching
-------
Each GRID_POINT result is cached independently inside openmeteo.py for
30 minutes.  All points are fetched in parallel so wall-time on a cold
cache is ~1 s rather than ~14 s.
"""

from __future__ import annotations

import logging
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import TYPE_CHECKING

import numpy as np

if TYPE_CHECKING:
    import geopandas as gpd
    import pandas as pd

log = logging.getLogger(__name__)

# A 3×3 block over the city, then five points for outer Lagos.
# (lon 3.00–3.80 E, lat 6.30–6.80 N, spacing ≈ 0.30°)
# Row order: south → north; column order: west → east.
GRID_POINTS: list[tuple[float, float]] = [
    (6.35, 3.10), (6.35, 3.40), (6.35, 3.70),   # south: Amuwo-Odofin / Lagos Island / Eti-Osa
    (6.55, 3.10), (6.55, 3.40), (6.55, 3.70),   # middle: Alimosho / Ikeja / Kosofe
    (6.75, 3.10), (6.75, 3.40), (6.75, 3.70),   # north: Ifako-Ijaiye / Agege / Ikorodu
    (6.45, 2.80),                               # Badagry
    (6.40, 4.00), (6.40, 4.30),                 # Ibeju-Lekki coast
    (6.60, 4.00), (6.60, 4.30),                 # Epe
]

# Centre point used as the city-level summary for the status card
_CENTRE_POINT = (6.55, 3.40)


# ---------------------------------------------------------------------------
# Fetch
# ---------------------------------------------------------------------------

def fetch_rainfall_grid() -> dict[tuple[float, float], dict]:
    """
    Fetch GFS observed + forecast at all GRID_POINTS in parallel.

    Returns
    -------
    dict mapping (lat, lon) → forecast dict (same shape as
    openmeteo.fetch_forecast output).  Partial results are returned on
    individual point failures.  Raises RuntimeError only if every point fails.
    """
    from floodsight.forecast.openmeteo import fetch_forecast

    results: dict[tuple[float, float], dict] = {}
    errors: list[str] = []

    with ThreadPoolExecutor(max_workers=len(GRID_POINTS)) as pool:
        future_to_key = {
            pool.submit(fetch_forecast, lat, lon): (lat, lon)
            for lat, lon in GRID_POINTS
        }
        for future in as_completed(future_to_key):
            key = future_to_key[future]
            try:
                results[key] = future.result()
            except Exception as exc:
                errors.append(f"{key}: {exc}")
                log.warning("Rainfall grid point %s failed: %s", key, exc)

    if not results:
        raise RuntimeError(
            f"All {len(GRID_POINTS)} rainfall grid points failed: {'; '.join(errors)}"
        )
    if errors:
        log.warning(
            "Rainfall grid: %d/%d points OK, %d failed",
            len(results), len(GRID_POINTS), len(errors),
        )
    return results


def _try_imerg_observed() -> tuple[dict[tuple[float, float], float] | None, str | None]:
    """
    Attempt to fetch IMERG observed rainfall (Early Run first, Late Run fallback).

    Returns
    -------
    (data, source_label) where:
      data         — {(lat, lon): mm/day} at 0.1° resolution, or None on failure
      source_label — "IMERG_early", "IMERG_late", or None when unavailable

    Failures are always silent — callers fall back to GFS observed data.
    """
    try:
        from floodsight.forecast.imerg import fetch_imerg_daily, get_imerg_product_used
        data = fetch_imerg_daily()
        if data is None:
            return None, None
        # get_imerg_product_used reads from the in-process cache set by fetch_imerg_daily
        source = get_imerg_product_used()   # "IMERG_early" | "IMERG_late" | "unavailable"
        if source == "unavailable":
            source = "IMERG_late"           # shouldn't happen; data was just returned
        return data, source
    except Exception as exc:
        log.debug("IMERG overlay skipped: %s", exc)
        return None, None


# ---------------------------------------------------------------------------
# Interpolation
# ---------------------------------------------------------------------------

def interpolate_to_cells(
    gdf: "gpd.GeoDataFrame",
    rainfall_grid: dict[tuple[float, float], dict] | None = None,
    imerg_observed: dict[tuple[float, float], float] | None = None,
    observed_source: str | None = None,
) -> "pd.DataFrame":
    """
    Nearest-neighbour interpolation from rainfall grid points to every
    grid cell centroid.

    Parameters
    ----------
    gdf :
        Scored grid GeoDataFrame (any CRS — re-projected to WGS84 internally).
    rainfall_grid :
        Output of fetch_rainfall_grid(). Fetched automatically if None.
    imerg_observed :
        Optional IMERG observed rainfall at 0.1° from _try_imerg_observed().
        When present, replaces the GFS-derived observed_24h_mm for each cell,
        giving higher-accuracy combined 72h risk.
    observed_source :
        Label identifying which observed data source is active.
        Typically "IMERG_early", "IMERG_late", or "GFS" (default when no IMERG).
        Stored in each output row for API observability.

    Returns
    -------
    pd.DataFrame with one row per gdf cell:
        rain_24h_mm, rain_72h_mm, observed_24h_mm,
        forecast_24h_mm, forecast_48h_mm, source_lat, source_lon,
        observed_source
    """
    from scipy.spatial import cKDTree
    import pandas as pd
    from floodsight.config import WGS84

    if rainfall_grid is None:
        rainfall_grid = fetch_rainfall_grid()

    # Project cells to WGS84 and extract centroids (lat, lon)
    gdf_wgs = gdf.to_crs(WGS84)
    centroids = gdf_wgs.geometry.centroid
    cell_lats = centroids.y.values
    cell_lons = centroids.x.values
    cell_coords = np.column_stack([cell_lats, cell_lons])

    # --- GFS nearest-neighbour (forecast + fallback observed) ---
    gfs_keys = list(rainfall_grid.keys())
    gfs_arr  = np.array(gfs_keys)            # shape (N, 2): [[lat, lon], ...]
    gfs_tree = cKDTree(gfs_arr)
    _, gfs_idx = gfs_tree.query(cell_coords, k=1)

    # --- IMERG nearest-neighbour (observed only, optional) ---
    imerg_nn = None
    imerg_vals = None
    if imerg_observed:
        imerg_keys = list(imerg_observed.keys())
        imerg_arr  = np.array(imerg_keys)
        imerg_tree = cKDTree(imerg_arr)
        _, imerg_idx = imerg_tree.query(cell_coords, k=1)
        imerg_vals_arr = np.array([imerg_observed[k] for k in imerg_keys])
        imerg_nn   = imerg_idx
        imerg_vals = imerg_vals_arr

    rows = []
    for i in range(len(gdf)):
        gfs_key = gfs_keys[gfs_idx[i]]
        fc = rainfall_grid[gfs_key]

        gfs_obs = fc.get("observed_24h_mm", 0.0)
        fc24    = fc.get("forecast_24h_mm", fc["rain_24h_mm"])
        fc48    = fc.get("forecast_48h_mm", 0.0)

        # IMERG observed replaces GFS observed when available
        obs24 = (
            float(imerg_vals[imerg_nn[i]])
            if imerg_nn is not None and imerg_vals is not None
            else gfs_obs
        )

        # Determine per-call observed_source label
        _obs_src = observed_source if (imerg_nn is not None and observed_source) else "GFS"

        rows.append({
            "rain_24h_mm":      round(fc24, 1),          # what's COMING (alert signal)
            "rain_72h_mm":      round(obs24 + fc48, 1),  # combined 72h risk window
            "observed_24h_mm":  round(obs24, 1),
            "forecast_24h_mm":  round(fc24, 1),
            "forecast_48h_mm":  round(fc48, 1),
            "source_lat":       gfs_key[0],
            "source_lon":       gfs_key[1],
            "observed_source":  _obs_src,
        })

    df = pd.DataFrame(rows, index=gdf.index)
    # observed_source is the same for all cells — read from first row
    _obs_label = df["observed_source"].iloc[0] if len(df) else "GFS"
    log.info(
        "Spatial rainfall (%s obs): %d cells | r24 %.1f–%.1f mm | r72 %.1f–%.1f mm",
        _obs_label, len(df),
        df["rain_24h_mm"].min(), df["rain_24h_mm"].max(),
        df["rain_72h_mm"].min(), df["rain_72h_mm"].max(),
    )
    return df


def nearest_forecast(rainfall_grid: dict[tuple[float, float], dict], lat: float, lon: float) -> dict:
    """The forecast that applies to a place: the nearest point's."""
    return rainfall_grid[min(rainfall_grid, key=lambda p: (p[0] - lat) ** 2 + (p[1] - lon) ** 2)]


def get_centre_forecast(
    rainfall_grid: dict[tuple[float, float], dict],
) -> dict:
    """
    Return the city-centre (Ikeja-area) point forecast for the status card.
    Falls back to any available point if the centre point failed.
    """
    return rainfall_grid.get(_CENTRE_POINT) or next(iter(rainfall_grid.values()))
