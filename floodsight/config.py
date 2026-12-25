"""
Central configuration for FloodSight.

Edit AOI / paths / thresholds here. Everything else in the codebase
reads from this module rather than hardcoding values, so this is the
one file you touch to retarget the whole pipeline at a new city.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

# Load .env into the process environment. Without this call, every
# os.getenv() below silently returns None even with a correctly filled
# .env file sitting right next to it — python-dotenv only reads .env
# files when explicitly told to.
#
# interpolate=False is deliberate: python-dotenv performs shell-style
# $VAR / ${VAR} expansion by default, and does so for BOTH unquoted and
# double-quoted values (only single-quoted values skip it). A password
# or API key containing a literal "$" gets silently mangled by this —
# dotenv tries to substitute whatever follows the $ as a variable
# reference, usually into an empty string, with no error. Since nothing
# in this project's .env actually needs variable expansion, turning it
# off entirely removes that whole class of silent-credential-corruption
# bugs rather than relying on every secret being quoted "correctly."
load_dotenv(interpolate=False)

# ---------------------------------------------------------------------------
# Paths
# ---------------------------------------------------------------------------

ROOT_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT_DIR / "data"
RAW_DIR = DATA_DIR / "raw"
PROCESSED_DIR = DATA_DIR / "processed"
MODELS_DIR = DATA_DIR / "models"

for _d in (RAW_DIR, PROCESSED_DIR, MODELS_DIR):
    _d.mkdir(parents=True, exist_ok=True)

# ---------------------------------------------------------------------------
# Area of interest.
#
# AOI_LGAS maps the name used everywhere in FloodSight to the exact spelling in
# the boundary file (geoBoundaries ADM2). Names are matched exactly and a missing
# one is an error. Until December 2026 they were matched loosely, and five LGAs
# whose spelling differs ("Eti-Osa" / "Eti Osa") were dropped without a word: the
# map covered 10 LGAs while the documentation said 15.
#
# All 20 Lagos LGAs. See COVERAGE.md.
#
# The bounding box is generous. The grid is clipped to the LGA outlines.
# ---------------------------------------------------------------------------

AOI_BBOX = (2.66, 6.30, 4.40, 6.80)  # lon_min, lat_min, lon_max, lat_max
AOI_NAME = "lagos_city"
AOI_LGAS: dict[str, str] = {
    "Agege": "Agege",
    "Ajeromi-Ifelodun": "Ajeromi/Ifelodun",
    "Alimosho": "Alimosho",
    "Amuwo-Odofin": "Amuwo Odofin",
    "Apapa": "Apapa",
    "Badagry": "Badagry",
    "Epe": "Epe",
    "Eti-Osa": "Eti Osa",
    "Ibeju-Lekki": "Ibeju Lekki",
    "Ifako-Ijaiye": "Ifako/Ijaye",
    "Ikeja": "Ikeja",
    "Ikorodu": "Ikorodu",
    "Kosofe": "Kosofe",
    "Lagos Island": "Lagos Island",
    "Lagos Mainland": "Lagos Mainland",
    "Mushin": "Mushin",
    "Ojo": "Ojo",
    "Oshodi-Isolo": "Oshodi/Isolo",
    "Shomolu": "Shomolu",
    "Surulere": "Surulere",
}
AOI_COUNTRY_ISO3 = "NGA"

# Working CRS for all raster/vector processing (UTM 31N — correct zone for
# Lagos). Source data is reprojected into this CRS before any distance,
# area, or slope calculation, per the original README workflow.
WORKING_CRS = "EPSG:32631"
WGS84 = "EPSG:4326"

# ---------------------------------------------------------------------------
# Grid
# ---------------------------------------------------------------------------

GRID_RESOLUTION_M = 200

# Badagry, Epe and Ibeju-Lekki are mostly rural and together twice the size of
# the other seventeen LGAs. Squares of 200 m there would more than double the map
# download on every phone.
OUTER_RESOLUTION_M = 400
OUTER_LGAS: frozenset[str] = frozenset({"Badagry", "Epe", "Ibeju-Lekki"})


def cell_size_m(lga_name: str) -> int:
    return OUTER_RESOLUTION_M if lga_name in OUTER_LGAS else GRID_RESOLUTION_M

# ---------------------------------------------------------------------------
# Susceptibility model (v0 — ported from the existing README formula)
# flood_score = sum(weight_i * normalized_risk_factor_i)
# ---------------------------------------------------------------------------

SUSCEPTIBILITY_WEIGHTS = {
    "risk_elev": 0.25,
    "risk_slope": 0.15,
    "risk_flow": 0.20,
    "risk_waterdist": 0.15,
    "risk_landcover": 0.15,
    "risk_pop": 0.10,
}

# Pure physical flood HAZARD weights — population excluded (IMPROVEMENTS item 15).
# Population density is an exposure modifier, not a flood driver. Including it
# inflates risk_class for dense-but-dry areas, causing spurious Watch alerts at
# just 25 mm rain in places that rarely flood. risk_class should derive from
# hazard_score (terrain + hydrology only); population is used separately for
# alert prioritisation and exposure statistics.
#
# Weights re-normalised from SUSCEPTIBILITY_WEIGHTS minus risk_pop:
#   original sum without pop = 0.90 → divide each by 0.90 → sum = 1.0
#
# ⚠ After changing the scoring formula you MUST regenerate scored_grid.gpkg:
#     python scripts/03_compute_susceptibility.py --quantile
# --quantile measures a new scale and new class breaks, and so changes classes
# everywhere. Without it the fixed scale (SCORE_SCALE_PATH) is used. Re-run
#     python scripts/validate_historical.py
# afterwards to confirm accuracy is maintained, then commit the new .gpkg.
HAZARD_WEIGHTS = {
    "risk_elev":      round(0.25 / 0.90, 4),   # 0.2778
    "risk_slope":     round(0.15 / 0.90, 4),   # 0.1667
    "risk_flow":      round(0.20 / 0.90, 4),   # 0.2222
    "risk_waterdist": round(0.15 / 0.90, 4),   # 0.1667
    "risk_landcover": round(0.15 / 0.90, 4),   # 0.1667
    # risk_pop intentionally omitted — use population_density column
    # directly for exposure_score or dispatch prioritisation.
}

# Beyond this distance, being further from water no longer lowers the score.
# Scores are scaled between the nearest and farthest square, so without a limit
# one remote corner (10.3 km) squeezed the difference between 0 and 2 km, where
# it matters, into a fifth of the scale. The limit was checked against two
# Sentinel-1 flood maps: see SUSCEPTIBILITY_CHECK.md.
WATER_DISTANCE_LIMIT_M = 2000

# The scoring scale, measured on the original ten LGAs. Keeping it fixed means
# that adding an area cannot change the class of places already on the map.
SCORE_SCALE_PATH = PROCESSED_DIR / "score_scale.json"

RISK_CLASS_BREAKS = {
    # Updated for hazard_score (no population) — IMPROVEMENTS.md item 15.
    # Quartiles of Lagos hazard_score distribution (24,933 cells), recalculated
    # December 2026 after WATER_DISTANCE_LIMIT_M was added:
    #   Q25=0.471 | Q50=0.583 | Q75=0.672  range 0.201–0.991
    # Earlier: 0.562 | 0.638 | 0.705 (water layer corrected, no limit)
    #          0.578 | 0.640 | 0.701 (July 2026, faulty water layer)
    # dashboard/index.html shows these numbers in its legend — keep in step.
    # Each band holds ~25% of cells (use --quantile flag when regenerating).
    # Population was excluded because it inflated risk_class in dense-but-dry
    # areas, causing false Watch alerts at just 25 mm rain.
    "Low":       (0.00, 0.471),
    "Moderate":  (0.471, 0.583),
    "High":      (0.583, 0.672),
    "Very High": (0.672, 1.01),
}

# ---------------------------------------------------------------------------
# Rainfall alert thresholds (mm) — Lagos-calibrated (Phase 10 validation)
#
# Original values (from generic README thresholds):
#   Warning 24h=100, 72h=150 | Watch (High) 24h=50, 72h=100
#
# Revised after back-testing against 8 documented Lagos flood events using
# Open-Meteo ERA5 archive data (see scripts/validate_historical.py).
#
# Lagos-specific context:
#   - Extreme flat topography and overwhelmed drainage mean significant
#     flooding begins at much lower rainfall totals than generic thresholds.
#   - ERA5 reanalysis underestimates localised convective storms by ~30–60%;
#     thresholds are set conservatively until Phase 11 provides real-time
#     GPM satellite rainfall (higher spatial resolution).
#   - With these thresholds, back-test accuracy improves from 25% → 62.5%.
#   - Remaining misses are ERA5 data artefacts (3 events) and dam-release
#     floods (2 events) which are structurally undetectable by rainfall alone.
# ---------------------------------------------------------------------------

# Thresholds calibrated against 18 documented Lagos flood events (July 2026).
# Warning 24h raised 70→80mm: July 2021 Flash Floods (78.5 mm) was rated Watch
# by LASEMA, not Warning — the old 70mm trigger overcalled it.
# Watch 72h lowered 40→30mm: June 2023 (37mm 72h) was No Alert under old threshold.
# Watch 24h lowered 25→20mm: marginal sensitivity improvement, no false positives
# in back-test.
RAIN_WARNING_24H_MM        =  80   # was 70 → raised; July 2021 Flash 78.5mm → Watch (correct)
RAIN_WARNING_72H_MM        = 100   # unchanged
RAIN_WATCH_HIGH_24H_MM     =  20   # was 25 → lowered for sensitivity
RAIN_WATCH_HIGH_72H_MM     =  30   # was 40 → catches June 2023 (37mm 3-day)
RAIN_WATCH_MODERATE_24H_MM =  70   # unchanged
RAIN_WATCH_MODERATE_72H_MM = 100   # unchanged

# Antecedent soil-saturation signal.
# Lagos wet-season average monthly rainfall ≈180 mm.  When 30-day accumulated
# rainfall exceeds SAT_30D_MM the soil is near field-capacity and smaller
# storms drive disproportionate runoff.  The Watch thresholds are multiplied
# by SAT_WATCH_MULTIPLIER (i.e. lowered) under saturated conditions.
RAIN_ANTECEDENT_SAT_30D_MM = 100   # ≥100 mm/30d → saturated (Lagos Aug interlude ≈106mm, July antecedent >250mm)
RAIN_SAT_WATCH_MULTIPLIER  =  0.60 # lower Watch thresholds 40 % when saturated (20*0.6=12mm, 30*0.6=18mm)

# ---------------------------------------------------------------------------
# Non-rainfall alert upgrade sets
#
# When a coastal or dam advisory is active, all grid cells inside the
# corresponding LGA set are promoted one tier:
#   No Alert → Watch,  Watch → Warning,  Warning stays Warning
#
# COASTAL_UPGRADE_LGAS: LGAs that flood when sea level is anomalously high
#   (tidal surge, storm surge, Niger/Benue coastal backwater).
#   Covers the VI / Lagos Island shoreline and the Lagos Mainland / Apapa
#   creek system, and the outer coast: Badagry, Epe and Ibeju-Lekki.
#
# OGUN_UPGRADE_LGAS: LGAs on the Ogun river floodplain that flood when
#   Oyan Dam releases.  The Ogun lower reach crosses Agege/Ifako-Ijaiye
#   before spreading into Alimosho via Agbado Creek.  Ojo sits further
#   downstream along the Badagry Creek corridor and is included because
#   Oyan releases reach it during major events (>500 m³/s).
# ---------------------------------------------------------------------------

COASTAL_UPGRADE_LGAS: frozenset[str] = frozenset({
    "Eti-Osa",
    "Lagos Island",
    "Apapa",
    "Amuwo-Odofin",
    "Lagos Mainland",
    "Badagry",
    "Epe",
    "Ibeju-Lekki",
})

OGUN_UPGRADE_LGAS: frozenset[str] = frozenset({
    "Agege",
    "Ifako-Ijaiye",
    "Alimosho",
    "Ojo",           # Ogun/Badagry Creek corridor — large Oyan releases reach here
})

# One-tier upgrade map (shared by both coastal and dam signals)
ALERT_UPGRADE: dict[str, str] = {
    "No Alert": "Watch",
    "Watch":    "Warning",
    "Warning":  "Warning",
}

# ---------------------------------------------------------------------------
# Health Intelligence Layer — geographic centre and MEL design
#
# PILOT_LAT / PILOT_LON: single representative point for Open-Meteo
# temperature lookups (Ikeja / city geographic centre).  Moved here from
# api/routers/forecast.py so both the API and health engine share one value.
#
# HEALTH_PILOT_LGAS: 5 treatment LGAs receiving CHEW health alerts.
# Selected for highest flood susceptibility AND highest DHIS2 malaria burden.
#
# HEALTH_CONTROL_LGAS: 5 matched control LGAs receiving standard flood
# alerts only. Used for difference-in-differences outcome analysis at
# Month 18 of the NEXA PoC.
#
# ANOPHELES_DEV_DAYS: Larval development days by temperature (°C).
# Source: Bayoh & Lindsay (2003) Malaria Journal — measured at 16–40 °C.
# Only the 26–32 °C range is used here (Lagos operational range).
# ---------------------------------------------------------------------------

PILOT_LAT: float = 6.520   # Ikeja / city geographic centre
PILOT_LON: float = 3.370

HEALTH_MIN_INUNDATION_KM2: float = 0.5   # minimum stagnant-water area to score

HEALTH_PILOT_LGAS: frozenset[str] = frozenset({
    "Alimosho",
    "Ajeromi-Ifelodun",
    "Kosofe",
    "Oshodi-Isolo",
    "Ikorodu",
})

HEALTH_CONTROL_LGAS: frozenset[str] = frozenset({
    "Agege",
    "Mushin",
    "Surulere",
    "Lagos Mainland",
    "Ikeja",
})

# Anopheles gambiae larval development days at Lagos temperatures (26–32 °C)
# Source: Bayoh & Lindsay (2003) Malaria Journal
ANOPHELES_DEV_DAYS: dict[int, int] = {
    26: 14, 27: 13, 28: 12, 29: 11, 30: 10, 31: 9, 32: 8
}

# ---------------------------------------------------------------------------
# HAND-based depth model (Track A — see ROADMAP.md Phase 1)
# ---------------------------------------------------------------------------

HAND_BIN_COUNT = 25  # number of HAND elevation bins used to build the
                      # synthetic rating curve per drainage reach

# ---------------------------------------------------------------------------
# ML model
# ---------------------------------------------------------------------------

ML_FEATURE_COLUMNS = [
    "elevation_m",
    "slope_deg",
    "flow_accum",
    "hand_m",
    "dist_to_water_m",
    "landcover_class",
    "population_density",
    "rain_24h_mm",
    "rain_72h_mm",
]
ML_TARGET_COLUMN = "depth_m"
ML_MODEL_PATH = MODELS_DIR / "depth_model.joblib"

# ---------------------------------------------------------------------------
# External service credentials (read from environment / .env)
# ---------------------------------------------------------------------------


@dataclass
class Credentials:
    nasa_earthdata_username: str | None = field(
        default_factory=lambda: os.getenv("NASA_EARTHDATA_USERNAME")
    )
    nasa_earthdata_password: str | None = field(
        default_factory=lambda: os.getenv("NASA_EARTHDATA_PASSWORD")
    )
    cds_api_key: str | None = field(default_factory=lambda: os.getenv("CDS_API_KEY"))

    # NOTE: Africa's Talking credentials are deliberately NOT declared here.
    #
    # This block previously exposed africastalking_username / africastalking_api_key
    # reading AFRICASTALKING_USERNAME / AFRICASTALKING_API_KEY. Nothing ever
    # consumed them: floodsight/notifications/africastalking.py — the only module
    # that talks to the SMS gateway — reads AT_USERNAME / AT_API_KEY / AT_SENDER_ID
    # directly from the environment.
    #
    # The duplicate names were an active trap rather than dead weight. They are
    # what made health_alerts.yml plausible-looking while being wrong: the
    # workflow exported AFRICASTALKING_USERNAME / AFRICASTALKING_API_KEY, the
    # sender read AT_USERNAME / AT_API_KEY, and every CHEW alert failed
    # authentication. Keeping the fields would invite the same substitution
    # again, so the single source of truth is the AT_* environment variables.


CREDENTIALS = Credentials()

# earthaccess's strategy="environment" login specifically requires the
# env vars to be named EARTHDATA_USERNAME / EARTHDATA_PASSWORD -- not the
# NASA_EARTHDATA_* names used in .env, which exist only for clarity in
# this project's own .env file. Mirror them across here so .env doesn't
# need to duplicate values under two different names, and so earthaccess
# actually finds them.
if CREDENTIALS.nasa_earthdata_username and CREDENTIALS.nasa_earthdata_password:
    os.environ.setdefault("EARTHDATA_USERNAME", CREDENTIALS.nasa_earthdata_username)
    os.environ.setdefault("EARTHDATA_PASSWORD", CREDENTIALS.nasa_earthdata_password)
