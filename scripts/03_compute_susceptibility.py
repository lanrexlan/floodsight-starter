"""
Run the susceptibility scoring (flood_score, risk_class) on the feature
grid produced by scripts/02_build_grid_and_features.py, and save the
result as data/processed/scored_grid.gpkg — what api/data_provider.py
serves to the dashboard.

Usage:
    python scripts/03_compute_susceptibility.py              # fixed scale: existing areas keep their class
    python scripts/03_compute_susceptibility.py --quantile   # measure a new scale: classes change everywhere
"""

from __future__ import annotations

import json
import logging
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

logging.basicConfig(level=logging.INFO)
log = logging.getLogger(__name__)


def main(use_quantile_breaks: bool = False):
    import geopandas as gpd

    from floodsight.config import PROCESSED_DIR, SCORE_SCALE_PATH
    from floodsight.processing.susceptibility import compute_flood_score, load_scale, measure_scale

    in_path = PROCESSED_DIR / "feature_grid.gpkg"
    if not in_path.exists():
        raise FileNotFoundError(
            f"{in_path} not found — run scripts/02_build_grid_and_features.py first."
        )

    grid = gpd.read_file(in_path)
    scale = None if use_quantile_breaks else load_scale(SCORE_SCALE_PATH)
    scored = compute_flood_score(grid, use_quantile_breaks=use_quantile_breaks, scale=scale)
    if use_quantile_breaks:
        scale = measure_scale(scored, scored["hazard_score"])
        SCORE_SCALE_PATH.write_text(json.dumps(scale, indent=2) + "\n", encoding="utf-8")
        log.info("New scoring scale saved. Update RISK_CLASS_BREAKS and the dashboard legend to %s",
                 [round(edge, 3) for edge in scale["class_edges"]])

    out_path = PROCESSED_DIR / "scored_grid.gpkg"
    # Replace the file, never add to it. GeoPackage files can hold several
    # layers and readers open the first one, so writing a differently named
    # layer into an existing file leaves the OLD scores being served.
    out_path.unlink(missing_ok=True)
    scored.to_file(out_path, layer="scored_grid", driver="GPKG")
    log.info("Saved scored grid to %s", out_path)
    log.info(
        "Histogram check — if Low/Very High are nearly empty like the "
        "original repo's table, see ROADMAP.md Phase 0 known-defects note:\n%s",
        scored["flood_score"].describe(),
    )


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--quantile", action="store_true",
        help="Measure a new scoring scale and set classes by quartile. This "
             "changes classes everywhere, so do not use it to add an area.",
    )
    args = parser.parse_args()
    main(use_quantile_breaks=args.quantile)
