"""The map must cover the LGAs it says it covers.

Until December 2026 five of the fifteen configured LGAs were missing because
their spelling differed from the boundary file, and nothing said so.
"""
import importlib.util
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd
import pytest
from shapely.geometry import box

from floodsight.config import (
    AOI_LGAS, COASTAL_UPGRADE_LGAS, HEALTH_CONTROL_LGAS, HEALTH_PILOT_LGAS, OGUN_UPGRADE_LGAS, PROCESSED_DIR)

ROOT = Path(__file__).resolve().parent.parent


def script(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def grid():
    return gpd.read_file(PROCESSED_DIR / "scored_grid.gpkg")


def test_every_configured_lga_is_on_the_map(grid):
    assert set(grid.lga_name) == set(AOI_LGAS)
    assert grid.lga_name.value_counts().min() > 100


@pytest.mark.parametrize("group", [COASTAL_UPGRADE_LGAS, OGUN_UPGRADE_LGAS, HEALTH_PILOT_LGAS, HEALTH_CONTROL_LGAS])
def test_rules_only_name_places_on_the_map(group):
    """A rule for a name that is not in the grid silently does nothing."""
    assert group <= set(AOI_LGAS)


def test_search_and_buttons_lead_to_the_named_lga():
    """People can subscribe from a search result, so the point must be right."""
    import re

    from api.data_provider import nearest_cell
    from api.routers.places import PLACES
    page = (ROOT / "dashboard" / "index.html").read_text(encoding="utf-8")
    buttons = {name: (float(lat), float(lon)) for lat, lon, name in
               re.findall(r'data-lat="([\d.]+)" data-lon="([\d.]+)" data-zoom="\d+">([^<]+)<', page)}
    assert {name for name, *_ in PLACES} == set(buttons) == set(AOI_LGAS)
    for name, lat, lon in PLACES:
        assert nearest_cell(lat, lon).lga_name == name
        assert nearest_cell(*buttons[name]).lga_name == name


def test_streets_lie_on_the_map(grid):
    streets = gpd.read_file(PROCESSED_DIR / "streets_risk.gpkg").to_crs(grid.crs)
    points = gpd.GeoDataFrame(geometry=streets.representative_point(), crs=grid.crs)
    near = points.sjoin_nearest(grid[["geometry"]], max_distance=250, how="inner")
    assert near.index.nunique() == len(streets)


def write_boundaries(path, names):
    gpd.GeoDataFrame({"shapeName": names}, geometry=[box(3.1 + i / 100, 6.5, 3.105 + i / 100, 6.51) for i in range(len(names))],
                     crs="EPSG:4326").to_file(path, driver="GeoJSON")


def test_a_missing_or_misspelt_lga_is_an_error(tmp_path):
    from floodsight.download.boundaries import filter_pilot_lgas
    names = list(AOI_LGAS.values())
    write_boundaries(tmp_path / "ok.geojson", names + ["Elsewhere"])
    assert set(filter_pilot_lgas(tmp_path / "ok.geojson").lga_name) == set(AOI_LGAS)
    write_boundaries(tmp_path / "bad.geojson", ["Eti-Osa" if n == "Eti Osa" else n for n in names])
    with pytest.raises(ValueError, match="Eti-Osa"):
        filter_pilot_lgas(tmp_path / "bad.geojson")


def test_adding_an_area_cannot_change_existing_scores(grid):
    from floodsight.config import SCORE_SCALE_PATH
    from floodsight.processing.susceptibility import compute_flood_score, load_scale
    scale = load_scale(SCORE_SCALE_PATH)
    few = grid.drop(columns="geometry").iloc[:50]
    extreme = few.iloc[:1].assign(elevation_m=900.0, slope_deg=80.0, flow_accum=1e9, population_density=1e6)
    alone = compute_flood_score(few, scale=scale)
    together = compute_flood_score(pd.concat([few, extreme], ignore_index=True), scale=scale)
    assert np.allclose(alone.hazard_score, together.hazard_score.iloc[:50])
    assert list(alone.risk_class) == list(few.risk_class)
    assert together.hazard_score.between(0, 1).all()


def test_new_squares_share_the_lattice_and_have_lasting_names():
    make = script("02c_extend_grid").new_cells
    cells = make(box(1050, 1050, 1450, 1200), "Ibeju-Lekki", (0.0, 0.0), 200)
    assert list(cells.cell_id) == ["ibeju-lekki-5-5", "ibeju-lekki-6-5", "ibeju-lekki-7-5"]
    assert cells.area.tolist() == [150 * 150, 200 * 150, 50 * 150]
    assert make(box(1050, 1050, 1201, 1200), "Epe", (0.0, 0.0), 200).cell_id.tolist() == ["epe-5-5"]  # sliver dropped
