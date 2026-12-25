"""
Rainfall alert rule, used by the live map, SMS, the health layer and the
past-flood test. Thresholds and the evidence for them: floodsight/config.py and
ALERT_THRESHOLDS.md.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from floodsight.config import (
    RAIN_WARNING_24H_MM,
    RAIN_WARNING_72H_MM,
    RAIN_WATCH_DRY_24H_MM,
    RAIN_WATCH_DRY_72H_MM,
    RAIN_WATCH_MODERATE_24H_MM,
    RAIN_WATCH_MODERATE_72H_MM,
    RAIN_WATCH_RAINY_24H_MM,
    RAIN_WATCH_RAINY_72H_MM,
    RAINY_SEASON_MONTHS,
)

HIGH_RISK_CLASSES = {"High", "Very High"}
_LAGOS = timezone(timedelta(hours=1))  # UTC+1 all year


def watch_thresholds(month: int | None = None) -> tuple[int, int]:
    """(24 h, 72 h) rainfall in mm that puts a High-risk cell on Watch.

    month defaults to the current month in Lagos, so a live caller cannot forget
    it and end up on a different rule from everyone else.
    """
    if month is None:
        month = datetime.now(_LAGOS).month
    if month in RAINY_SEASON_MONTHS:
        return RAIN_WATCH_RAINY_24H_MM, RAIN_WATCH_RAINY_72H_MM
    return RAIN_WATCH_DRY_24H_MM, RAIN_WATCH_DRY_72H_MM


def compute_alert_level(
    risk_class: str,
    rain_24h_mm: float,
    rain_72h_mm: float,
    predicted_depth_m: float | None = None,
    month: int | None = None,
) -> str:
    """
    Alert level for one grid cell: "Warning", "Watch" or "No Alert".

    High/Very High cells: Warning, then Watch, on either the 24 h or 72 h total.
    Moderate cells: Watch only, on much heavier rain. Low cells: never on rain.

    predicted_depth_m : optional modelled depth. At 0.5 m or more the alert becomes
        Warning; at 0.3 m or more, at least Watch. Starting points, not validated.
    month : 1 to 12. Pass the event's month when replaying the past; leave out for
        live use (see watch_thresholds).
    """
    if risk_class in HIGH_RISK_CLASSES:
        watch_24h, watch_72h = watch_thresholds(month)
        if rain_24h_mm >= RAIN_WARNING_24H_MM or rain_72h_mm >= RAIN_WARNING_72H_MM:
            level = "Warning"
        elif rain_24h_mm >= watch_24h or rain_72h_mm >= watch_72h:
            level = "Watch"
        else:
            level = "No Alert"
    elif risk_class == "Moderate" and (
        rain_24h_mm >= RAIN_WATCH_MODERATE_24H_MM or rain_72h_mm >= RAIN_WATCH_MODERATE_72H_MM
    ):
        level = "Watch"
    else:
        level = "No Alert"

    # -- Depth override ------------------------------------------------------
    if predicted_depth_m is not None:
        if predicted_depth_m >= 0.5 and level != "Warning":
            level = "Warning"
        elif predicted_depth_m >= 0.3 and level == "No Alert":
            level = "Watch"

    return level
