"""
How often would the alert rule fire on ordinary days?

    python scripts/download_daily_rainfall.py
    python scripts/measure_alert_rate.py

The past-flood test only looks at days when it flooded, so it cannot show false
alarms: a rule that alerts every day would score 18 out of 18. This runs the
live rule for a High-risk square on every day in the rainfall record.

Two yardsticks: the 18 documented floods, and days when news reported flooding in
three or more places inside the map (data/validation/reported_flood_days.csv, counts
derived from Groundsource v1, Google Research, CC BY 4.0). August and September 2025
are left out because they are reserved for final testing.

Limits: it uses recorded rainfall, while the live service uses forecasts; it
leaves out tide and dam upgrades; and a day with no documented flood is not
proof that nothing flooded.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

RESERVED_MONTHS = ("2025-08", "2025-09")
BIG_DAY_PLACES = 3

# (24 h, 72 h) for a High-risk square: dry season, rainy season, Warning
OPTIONS = {
    "before December 2026": ((20, 30), (20, 30), (80, 100)),
    "past-flood test before December 2026": ((20, 30), (12, 18), (80, 100)),
    "fewest alerts": ((30, 80), (18, 48), (50, 75)),
    "balanced (chosen)": ((30, 60), (18, 36), (50, 75)),
}


def rain_windows(daily: pd.DataFrame) -> pd.DataFrame:
    """24 h and 72 h rain at the wettest point, as in api/routers/validate.py."""
    return pd.DataFrame({"r24": daily.max(axis=1), "r72": daily.rolling(3).sum().max(axis=1)}).dropna()


def live_levels(rain: pd.DataFrame) -> pd.Series:
    from floodsight.alerts.engine import compute_alert_level
    return pd.Series([compute_alert_level("High", r.r24, r.r72, month=r.Index.month)
                      for r in rain.itertuples()], index=rain.index)


def option_levels(rain: pd.DataFrame, dry, rainy, warning) -> pd.Series:
    from floodsight.config import RAINY_SEASON_MONTHS
    season = rain.index.month.isin(RAINY_SEASON_MONTHS)
    over = lambda limit: (rain.r24 >= limit[0]) | (rain.r72 >= limit[1])
    levels = pd.Series("No Alert", index=rain.index)
    levels[over(rainy).where(season, over(dry))] = "Watch"
    levels[over(warning)] = "Warning"
    return levels


def score(alert: pd.Series, events, reported: pd.Series) -> dict:
    """reported: number of places with a news-reported flood, by date."""
    index = alert.index
    season = index.month.isin(range(4, 11))
    any_report = pd.Series(index.isin(reported.index), index=index)
    big = index.isin(reported.index[reported >= BIG_DAY_PLACES])
    known = [day for day in pd.to_datetime(list(events)) if day in index]
    same_or_next = any_report | any_report.shift(-1, fill_value=False)
    share = lambda part: round(float(part.mean()), 3) if len(part) else None
    return {
        "days_per_year": round(float(alert.sum() / (len(index) / 365.25)), 1),
        "share_of_april_to_october": share(alert[season]),
        "documented_floods": f"{int(sum(alert[day] for day in known))} of {len(known)}",
        "share_of_big_reported_flood_days": share(alert[big]),
        "share_of_alert_days_with_a_report_that_day_or_next": share(same_or_next[alert]),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--rain", type=Path, default=ROOT / "data/validation/daily_rainfall.csv")
    parser.add_argument("--out", type=Path, default=ROOT / "reports/alert_rate.json")
    args = parser.parse_args()

    from api.routers.validate import FLOOD_EVENTS
    events = [event["peak_date"] for event in FLOOD_EVENTS]
    reported = pd.read_csv(ROOT / "data/validation/reported_flood_days.csv", index_col="date", parse_dates=True)["places"]
    rain = rain_windows(pd.read_csv(args.rain, index_col="date", parse_dates=True))

    # The rainfall must match what the past-flood test used, or nothing below counts.
    saved = json.loads((ROOT / "data/validation/backtest_inputs.json").read_text(encoding="utf-8"))["events"]
    mismatched = [e["id"] for e in FLOOD_EVENTS if e["peak_date"] in rain.index
                  and abs(rain.r72[e["peak_date"]] - saved[e["id"]]["rain_72h_mm"]) > 1]
    if mismatched:
        sys.exit(f"Rainfall differs from the past-flood test for: {mismatched}")

    rain = rain[~rain.index.strftime("%Y-%m").isin(RESERVED_MONTHS)]
    measure = lambda levels: {"watch_or_warning": score(levels != "No Alert", events, reported),
                              "warning": score(levels == "Warning", events, reported)}
    report = {"days": len(rain), "from": str(rain.index[0].date()), "to": str(rain.index[-1].date()),
              "big_reported_flood_days": int((reported >= BIG_DAY_PLACES).sum()),
              "live_rule": measure(live_levels(rain)),
              "options": {name: measure(option_levels(rain, *limits)) for name, limits in OPTIONS.items()}}
    args.out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
