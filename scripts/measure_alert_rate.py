"""
How often would the alert rule fire on ordinary days?

    python scripts/download_daily_rainfall.py
    python scripts/measure_alert_rate.py

The past-flood test only looks at days when it flooded, so it cannot show false
alarms: a rule that alerts every day would score 18 out of 18. This runs the
live rule for a High-risk square on every day in the rainfall record.

Limits: it uses recorded rainfall, while the live service uses forecasts; it
leaves out tide and dam upgrades; and a day with no documented flood is not
proof that nothing flooded.
"""
from __future__ import annotations

import argparse
import itertools
import json
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

CENTRE = "6.55_3.4"
WET_MONTHS = range(4, 11)  # April to October


def rain_windows(daily: pd.DataFrame) -> pd.DataFrame:
    """24 h and 72 h rain (wettest point) and the previous 30 days (centre),
    defined exactly as in api/routers/validate.py."""
    return pd.DataFrame({
        "r24": daily.max(axis=1),
        "r72": daily.rolling(3).sum().max(axis=1),
        "r30": daily[CENTRE].shift(1).rolling(30).sum(),
    }).dropna()


def live_levels(rain: pd.DataFrame) -> pd.Series:
    from floodsight.alerts.engine import compute_alert_level
    return pd.Series([compute_alert_level("High", r.r24, r.r72, antecedent_30d_mm=r.r30)
                      for r in rain.itertuples()], index=rain.index)


def near_events(index: pd.DatetimeIndex, dates, days: int = 1) -> pd.Series:
    """True within `days` of a documented flood."""
    near = pd.Series(False, index=index)
    for date in pd.to_datetime(list(dates)):
        near |= abs((index - date).days) <= days
    return near


def score(alert: pd.Series, events: list[str]) -> dict:
    index = alert.index
    wet = index.month.isin(WET_MONTHS)
    quiet = ~near_events(index, events)
    known = [d for d in pd.to_datetime(events) if d in index]
    return {
        "floods_flagged": int(sum(alert[d] for d in known)), "floods": len(known),
        "alert_days_per_year": round(float(alert.sum() / (len(index) / 365.25)), 1),
        "share_of_wet_season_days": round(float(alert[wet].mean()), 3),
        "share_of_wet_days_without_documented_flood": round(float(alert[wet & quiet].mean()), 3),
    }


def compare_options(rain: pd.DataFrame, events: list[str]) -> list[dict]:
    from floodsight.config import RAIN_ANTECEDENT_SAT_30D_MM
    wet_ground = rain.r30 >= RAIN_ANTECEDENT_SAT_30D_MM
    rows = []
    for day, three, factor in itertools.product((20, 30, 40, 50), (30, 45, 60, 80), (0.6, 0.8, 1.0)):
        scale = wet_ground.map({True: factor, False: 1.0})
        alert = (rain.r24 >= day * scale) | (rain.r72 >= three * scale)
        rows.append({"watch_24h": day, "watch_72h": three, "wet_ground_factor": factor, **score(alert, events)})
    return rows


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--rain", type=Path, default=ROOT / "data/validation/daily_rainfall.csv")
    parser.add_argument("--out", type=Path, default=ROOT / "reports/alert_rate.json")
    args = parser.parse_args()

    from api.routers.validate import FLOOD_EVENTS
    events = [e["peak_date"] for e in FLOOD_EVENTS]
    rain = rain_windows(pd.read_csv(args.rain, index_col="date", parse_dates=True))
    levels = live_levels(rain)

    # The rainfall must match what the past-flood test used, or nothing below counts.
    saved = json.loads((ROOT / "data/validation/backtest_inputs.json").read_text(encoding="utf-8"))["events"]
    mismatched = [e["id"] for e in FLOOD_EVENTS if pd.Timestamp(e["peak_date"]) in rain.index and
                  abs(rain.r72[e["peak_date"]] - saved[e["id"]]["rain_72h_mm"]) > 1]

    report = {
        "days": len(rain), "from": str(rain.index[0].date()), "to": str(rain.index[-1].date()),
        "events_whose_rain_differs_from_past_flood_test": mismatched,
        "live_rule_watch_or_warning": score(levels != "No Alert", events),
        "live_rule_warning": score(levels == "Warning", events),
        "options": compare_options(rain, events),
    }
    args.out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({k: v for k, v in report.items() if k != "options"}, indent=2))
    table = pd.DataFrame(report["options"]).sort_values(["floods_flagged", "alert_days_per_year"], ascending=[False, True])
    print(table.groupby("floods_flagged", sort=False).head(1).to_string(index=False))


if __name__ == "__main__":
    main()
