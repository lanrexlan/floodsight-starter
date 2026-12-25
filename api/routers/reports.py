"""
Flood reports from residents.

    POST /reports   anyone, from the public map: "flooded" or "not flooded"
    GET  /reports   operator sign-in: recent reports and how alerts compare

Off until FLOOD_REPORTS_ENABLED=true (after scripts/sql/08_flood_reports.sql).
SMS replies arrive through api/routers/incoming.py and use store_report too.
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import Field

from api.auth import require_operator_secret
from api.schemas import LocatedInput
from floodsight import reports

router = APIRouter(prefix="/reports", tags=["reports"])
log = logging.getLogger(__name__)

DEPTHS = {"ankle": 0.1, "knee": 0.5, "waist": 1.0}


class FloodReport(LocatedInput):
    flooded: bool
    depth: Literal["ankle", "knee", "waist"] | None = None
    # Random code made by the browser, used only to count one person once.
    browser_code: str = Field(min_length=16, max_length=64, pattern=r"^[A-Za-z0-9-]+$")


def store_report(lat: float, lon: float, flooded: bool, depth_m: float | None, source: str,
                 identifier: str, event_date: str | None = None, message_id: str | None = None) -> str:
    """Save one report against its map square. Returns the database's answer:
    stored, duplicate, limited or busy."""
    import geopandas as gpd
    from api.data_provider import get_grid, nearest_cell
    from api.routers.forecast import recent_level
    from floodsight.db.supabase_client import add_flood_report, today_lagos

    today = today_lagos()
    cell = nearest_cell(lat, lon)
    centre = gpd.GeoSeries([cell["geometry"].centroid], crs=get_grid()[0].crs).to_crs("EPSG:4326").iloc[0]
    lga = cell.get("lga_name")
    return add_flood_report({
        "p_event_date": event_date or today,
        "p_cell_id": str(cell["cell_id"]),
        "p_lat": round(centre.y, 5),
        "p_lon": round(centre.x, 5),
        "p_lga_name": lga if isinstance(lga, str) else None,
        "p_flooded": flooded,
        "p_depth_m": depth_m if flooded else None,
        "p_source": source,
        # Only today's report can be matched with the alert that is active now.
        "p_alert_level": recent_level(str(cell["cell_id"])) if event_date in (None, today) else None,
        "p_reporter_key": reports.reporter_key(source, identifier),
        "p_message_id": message_id or None,
    })


@router.post("", status_code=201)
def report_flood(report: FloodReport):
    if not reports.enabled():
        raise HTTPException(503, "Flood reports are not open yet.")
    try:
        outcome = store_report(report.lat, report.lon, report.flooded, DEPTHS.get(report.depth), "map",
                               report.browser_code)
    except HTTPException:
        raise
    except Exception as exc:
        log.error("Flood report not saved (%s)", type(exc).__name__)
        raise HTTPException(503, "We could not save your report. Please try again.") from exc
    if outcome == "limited":
        raise HTTPException(429, "You have reached today's limit of 6 reports. Thank you.")
    if outcome != "stored":
        raise HTTPException(503, "We are receiving many reports. Please try again shortly.")
    return {"status": "stored"}


@router.get("", dependencies=[Depends(require_operator_secret)])
def list_reports(days: int = Query(30, ge=1, le=365)):
    from floodsight.db.supabase_client import LAGOS_TZ, get_dispatch_for_cells, get_flood_reports
    since = (datetime.now(LAGOS_TZ) - timedelta(days=days)).strftime("%Y-%m-%d")
    try:
        rows = get_flood_reports(since)
        dispatched = get_dispatch_for_cells(since, sorted({r["cell_id"] for r in rows}))
    except Exception as exc:
        log.error("Flood reports not readable (%s)", type(exc).__name__)
        raise HTTPException(503, "Reports are unavailable.") from exc
    shown = ("created_at", "event_date", "lga_name", "cell_id", "lat", "lon", "flooded", "depth_m", "source", "alert_level")
    return {
        "since": since, "total": len(rows), "people": len({r["reporter_key"] for r in rows}),
        "compared_with_alerts": reports.score(rows, dispatched),
        "note": "Unchecked reports from the public. People are more likely to report floods than dry ground.",
        "reports": [{key: row.get(key) for key in shown} for row in rows],
    }
