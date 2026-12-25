"""Guards against the December 2026 water-layer fault coming back.

The old layer counted every natural=* feature in OpenStreetMap (trees, scrub,
woods, wetland) as water and contained no rivers or drains, so 4,503 dry
squares sat at 0 m from water and 1,708 open-water squares did not.
"""
import hashlib
import json
import sqlite3

import geopandas as gpd
import numpy as np
import pytest
from shapely.geometry import LineString, Point

from floodsight.config import PROCESSED_DIR, RISK_CLASS_BREAKS

GRID = PROCESSED_DIR / "scored_grid.gpkg"
OPEN_WATER, TREE, BUILT = 80, 10, 50


@pytest.fixture(scope="module")
def grid():
    return gpd.read_file(GRID, ignore_geometry=True)


def test_every_open_water_square_is_at_zero(grid):
    water = grid[grid.landcover_class == OPEN_WATER]
    assert len(water) > 1_000
    assert (water.dist_to_water_m == 0).all()


def test_dry_square_at_zero_must_sit_on_a_mapped_water_feature(grid):
    """No tree or built square at 0 m unless OSM maps water across it."""
    dry = grid[(grid.dist_to_water_m == 0) & grid.landcover_class.isin([TREE, BUILT])]
    assert (dry.water_source == "osm").all()
    # The faulty layer had 3,686 of these; the corrected one has 25.
    assert len(dry) < 100


def test_distances_are_complete_and_plausible(grid):
    assert grid.dist_to_water_m.notna().all()
    assert (grid.dist_to_water_m >= 0).all()
    assert set(grid.water_source) <= {"osm", "worldcover"}


@pytest.mark.parametrize("tags", [
    {"natural": "water"}, {"waterway": "river"}, {"waterway": "stream"},
    {"waterway": "canal"}, {"waterway": "drain"}, {"landuse": "reservoir"},
])
def test_filter_accepts_water(tags):
    from floodsight.download.osm import is_water_feature
    assert is_water_feature(tags)


@pytest.mark.parametrize("tags", [
    {"natural": "tree"}, {"natural": "scrub"}, {"natural": "wood"}, {"natural": "grassland"},
    {"natural": "sand"}, {"natural": "wetland"}, {"waterway": "dam"}, {"landuse": "forest"}, {},
])
def test_filter_rejects_everything_else(tags):
    from floodsight.download.osm import is_water_feature
    assert not is_water_feature(tags)


def test_nearest_of_osm_and_worldcover_wins(tmp_path):
    rasterio = pytest.importorskip("rasterio")
    pytest.importorskip("scipy")
    from floodsight.processing.features import compute_water_distance

    cover = np.full((100, 100), TREE, dtype="uint8")
    cover[:, :10] = OPEN_WATER  # lagoon down the western edge, 100 m wide
    path = tmp_path / "cover.tif"
    with rasterio.open(path, "w", driver="GTiff", height=100, width=100, count=1, dtype="uint8",
                       crs="EPSG:32631", transform=rasterio.transform.from_origin(0, 1000, 10, 10)) as dst:
        dst.write(cover, 1)
    river = gpd.GeoDataFrame(geometry=[LineString([(900, 0), (900, 1000)])], crs="EPSG:32631")
    points = gpd.GeoDataFrame(geometry=[Point(55, 505), Point(305, 505), Point(850, 505)], crs="EPSG:32631")

    dist, source = compute_water_distance(points, river, path)

    assert dist[0] == 0 and source[0] == "worldcover"
    assert dist[1] == pytest.approx(210, abs=11) and source[1] == "worldcover"
    assert dist[2] == pytest.approx(50) and source[2] == "osm"


@pytest.mark.parametrize("name", ["scored_grid", "streets_risk"])
def test_packaged_maps_hold_exactly_one_layer(name):
    """Readers open the first layer, so a second one would hide new scores."""
    with sqlite3.connect(PROCESSED_DIR / f"{name}.gpkg") as db:
        layers = [row[0] for row in db.execute("SELECT table_name FROM gpkg_contents")]
    assert layers == [name]


def test_class_breaks_match_the_packaged_grid(grid):
    """Breaks, stored classes and the dashboard legend must move together."""
    from floodsight.config import SCORE_SCALE_PATH
    quartiles = [round(edge, 3) for edge in json.loads(SCORE_SCALE_PATH.read_text())["class_edges"]]
    assert [RISK_CLASS_BREAKS[c][1] for c in ("Low", "Moderate", "High")] == pytest.approx(quartiles)
    legend = (PROCESSED_DIR.parents[1] / "dashboard" / "index.html").read_text(encoding="utf-8")
    assert all(f"{q:.3f}" in legend for q in quartiles)


def test_stored_classes_follow_the_fixed_scale(grid):
    from floodsight.config import SCORE_SCALE_PATH
    low, middle, high = json.loads(SCORE_SCALE_PATH.read_text())["class_edges"]
    expected = np.select([grid.hazard_score <= low, grid.hazard_score <= middle, grid.hazard_score <= high],
                         ["Low", "Moderate", "High"], "Very High")
    assert (grid.risk_class == expected).all()


def test_lga_index_belongs_to_the_packaged_grid():
    index = json.loads((PROCESSED_DIR / "lga_index.json").read_text(encoding="utf-8"))
    assert index["source_sha256"] == hashlib.sha256(GRID.read_bytes()).hexdigest()


def test_distance_beyond_the_limit_does_not_change_the_score():
    """One remote square must not squeeze the scale for everyone else."""
    import pandas as pd
    from floodsight.config import WATER_DISTANCE_LIMIT_M
    from floodsight.processing.susceptibility import compute_flood_score

    def water_risk(farthest):
        frame = pd.DataFrame({"dist_to_water_m": [0, 500, WATER_DISTANCE_LIMIT_M, farthest], "elevation_m": [1, 2, 3, 4],
                              "slope_deg": [1, 2, 3, 4], "flow_accum": [1, 2, 3, 4], "landcover_class": [50] * 4,
                              "population_density": [1, 2, 3, 4]})
        return compute_flood_score(frame).risk_waterdist.tolist()

    assert water_risk(2_500) == water_risk(10_000) == [1.0, 0.75, 0.0, 0.0]
