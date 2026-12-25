"""
Download OpenStreetMap roads, buildings, and water bodies for Nigeria,
then clip to the AOI.

Source: Geofabrik regional extracts (updated daily, no account needed).
  https://download.geofabrik.de/africa/nigeria.html
  Full-country .osm.pbf, ~650MB+ — clip locally rather than re-downloading
  per-LGA.

After download, use `pyrosm` (pure Python, no GDAL OSM driver needed) to
extract roads/buildings/water directly from the .pbf clipped to the AOI
bounding box, which avoids loading the whole country into memory. Roads and
buildings use pyrosm; water uses `osmium`, for the reason in extract_water().

Usage:
    python -m floodsight.download.osm
"""

from __future__ import annotations

import logging
from pathlib import Path

import requests

from floodsight.config import AOI_BBOX, RAW_DIR

logging.basicConfig(level=logging.INFO)
log = logging.getLogger(__name__)

OSM_OUT_DIR = RAW_DIR / "osm"
GEOFABRIK_URL = "https://download.geofabrik.de/africa/nigeria-latest.osm.pbf"

# What counts as water in OpenStreetMap.
#
# Until December 2026 this layer was built with osm.get_natural(), which
# returns EVERY natural=* feature. Of 1,501 features only 126 were water; the
# rest were single trees, scrub, woods, grassland and sand. Rivers, streams,
# canals and drains were missing altogether, because OSM tags those with
# waterway=*, not natural=*.
#
# DECISION: wetland (natural=wetland) is NOT water here. It already scores 0.95
# through the land-cover factor, so counting it again would double its weight;
# OSM maps it unevenly across Lagos; and swamp-forest polygons would put
# tree-covered squares back at 0 m from water.
#
# The lagoon and the sea are often mapped only as coastline, so they come from
# WorldCover open water in processing/features.py, not from OSM.
WATER_TAGS: dict[str, list[str]] = {
    "natural": ["water"],
    "waterway": ["river", "stream", "canal", "drain", "riverbank"],
    "landuse": ["reservoir"],
}

# Look a little past the AOI so squares at its edge see water just outside it.
WATER_BBOX_BUFFER_DEG = 0.05


def download_osm_pbf(out_dir: Path = OSM_OUT_DIR) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / "nigeria-latest.osm.pbf"
    if out_path.exists():
        log.info("Already have %s, skipping", out_path.name)
        return out_path

    log.info("Downloading %s (this is a large file, several hundred MB)", GEOFABRIK_URL)
    resp = requests.get(GEOFABRIK_URL, stream=True, timeout=300)
    resp.raise_for_status()
    with open(out_path, "wb") as f:
        for chunk in resp.iter_content(chunk_size=1 << 20):
            f.write(chunk)
    log.info("Saved %s", out_path)
    return out_path


def is_water_feature(tags: dict) -> bool:
    """True if an OSM feature's tags describe open water or a watercourse."""
    return any(tags.get(key) in values for key, values in WATER_TAGS.items())


def _cut_water_pbf(pbf_path: Path, out_path: Path) -> None:
    """Write a small .pbf holding only water features, with every outline
    segment and coordinate they need. Keeps memory low (the national file has
    ~100M nodes) and, unlike a bounding-box read, leaves large outlines whole.
    """
    import tempfile

    import osmium
    from osmium.filter import IdFilter, TagFilter
    from osmium.osm import NODE, RELATION, WAY

    wanted = TagFilter(*[(key, value) for key, values in WATER_TAGS.items() for value in values])
    way_ids: set[int] = set()
    member_ids: set[int] = set()
    node_ids: set[int] = set()
    with tempfile.TemporaryDirectory() as tmp:
        parts = [str(Path(tmp) / f"{n}.osm.pbf") for n in ("features", "members", "nodes")]

        with osmium.SimpleWriter(parts[0]) as out:
            for obj in osmium.FileProcessor(str(pbf_path), WAY | RELATION).with_filter(wanted):
                if obj.is_way():
                    way_ids.add(obj.id)
                    node_ids.update(n.ref for n in obj.nodes)
                else:
                    member_ids.update(m.ref for m in obj.members if m.type == "w")
                out.add(obj)
        with osmium.SimpleWriter(parts[1]) as out:
            for obj in osmium.FileProcessor(str(pbf_path), WAY).with_filter(IdFilter(member_ids - way_ids)):
                node_ids.update(n.ref for n in obj.nodes)
                out.add(obj)
        with osmium.SimpleWriter(parts[2]) as out:
            for obj in osmium.FileProcessor(str(pbf_path), NODE).with_filter(IdFilter(node_ids)):
                out.add(obj)

        merged = osmium.MergeInputReader()
        for part in parts:
            merged.add_file(part)
        out_path.unlink(missing_ok=True)
        with osmium.SimpleWriter(str(out_path)) as out:
            merged.apply(out)


def extract_water(
    pbf_path: Path, bbox: tuple[float, float, float, float] = AOI_BBOX
) -> "geopandas.GeoDataFrame":  # noqa: F821
    """Extract water bodies and watercourses touching bbox (plus a buffer).

    Uses osmium rather than pyrosm on purpose. pyrosm clips to the bounding box
    BEFORE assembling multipolygons, which corrupted the two largest outlines
    here: Lagos Lagoon came out at 123 ha instead of about 36,000 ha.
    """
    import geopandas as gpd
    import osmium
    from shapely import from_wkb
    from shapely.geometry import box

    small = pbf_path.with_name("water-only.osm.pbf")
    _cut_water_pbf(pbf_path, small)

    wkb = osmium.geom.WKBFactory()
    rows = []
    for obj in osmium.FileProcessor(str(small)).with_locations().with_areas():
        tags = dict(obj.tags)
        if not is_water_feature(tags):
            continue
        try:
            if obj.is_area():
                geometry = from_wkb(bytes.fromhex(wkb.create_multipolygon(obj)))
                osm_type = "way" if obj.from_way() else "relation"
                osm_id = obj.orig_id()
            elif obj.is_way() and "waterway" in tags and not obj.is_closed():
                geometry = from_wkb(bytes.fromhex(wkb.create_linestring(obj)))
                osm_type, osm_id = "way", obj.id
            else:
                continue  # points, relations (handled as areas) and closed outlines
        except RuntimeError as exc:  # broken geometry in the source data
            log.warning("Skipping %s: %s", obj, exc)
            continue
        rows.append({"id": osm_id, "osm_type": osm_type, "name": tags.get("name"),
                     **{key: tags.get(key) for key in WATER_TAGS}, "geometry": geometry})
    if not rows:
        raise RuntimeError(f"No water features found in {pbf_path}")

    water = gpd.GeoDataFrame(rows, crs="EPSG:4326")
    b = WATER_BBOX_BUFFER_DEG
    near = box(bbox[0] - b, bbox[1] - b, bbox[2] + b, bbox[3] + b)
    return water[water.intersects(near)].reset_index(drop=True)


def extract_layers_for_aoi(
    pbf_path: Path, bbox: tuple[float, float, float, float] = AOI_BBOX
) -> dict[str, "geopandas.GeoDataFrame"]:  # noqa: F821
    """Extract roads, buildings, and water polygons clipped to bbox using
    pyrosm. Requires: pip install pyrosm"""
    from pyrosm import OSM

    osm = OSM(str(pbf_path), bounding_box=list(bbox))
    layers = {
        "roads": osm.get_network(network_type="driving"),
        "buildings": osm.get_buildings(),
        "water": extract_water(pbf_path, bbox),
    }
    out_dir = OSM_OUT_DIR / "clipped"
    out_dir.mkdir(parents=True, exist_ok=True)
    for name, gdf in layers.items():
        if gdf is not None and len(gdf):
            gdf.to_file(out_dir / f"{name}.gpkg", driver="GPKG")
            log.info("Saved %d %s features", len(gdf), name)
    return layers


if __name__ == "__main__":
    pbf = download_osm_pbf()
    extract_layers_for_aoi(pbf)
