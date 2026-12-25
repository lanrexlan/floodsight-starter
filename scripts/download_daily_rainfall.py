"""
Download daily rainfall for Lagos, 2011 to 2025, from NASA POWER.

    python download_daily_rainfall.py

Needs only Python: no packages, account or key. It asks for the same five
points and the same rainfall measure as the past-flood test, and writes
daily_rainfall.csv. Used by scripts/measure_alert_rate.py.
"""
import csv
import json
import sys
import time
import urllib.request
from pathlib import Path

# Keep in step with VALIDATION_POINTS in api/routers/validate.py
POINTS = [(6.35, 3.40), (6.35, 3.70), (6.55, 3.40), (6.55, 3.70), (6.55, 3.10)]
START, END = "20110101", "20251231"
API = "https://power.larc.nasa.gov/api/temporal/daily/point"


def fetch(lat, lon, api=API):
    url = (f"{api}?parameters=PRECTOTCORR&community=RE&longitude={lon}&latitude={lat}"
           f"&start={START}&end={END}&format=JSON")
    request = urllib.request.Request(url, headers={"User-Agent": "FloodSight/1.0"})
    for attempt in range(4):
        try:
            with urllib.request.urlopen(request, timeout=180) as response:
                return json.load(response)["properties"]["parameter"]["PRECTOTCORR"]
        except Exception as error:
            if attempt == 3:
                raise
            print(f"  problem ({error}); trying again")
            time.sleep(10 * (attempt + 1))


def main(api=API, out=None):
    here = Path(__file__).resolve().parent
    repo = here.parent / "data" / "validation"
    out = Path(out) if out else (repo if repo.is_dir() else here) / "daily_rainfall.csv"
    columns = {}
    for number, (lat, lon) in enumerate(POINTS, 1):
        print(f"Point {number} of {len(POINTS)}: {lat}, {lon}")
        columns[f"{lat}_{lon}"] = fetch(lat, lon, api)
    days = sorted(set().union(*columns.values()))
    with open(out, "w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(["date", *columns])
        for day in days:
            # -999 means no reading. Leave it blank: it is not a dry day.
            values = [column.get(day, -999) for column in columns.values()]
            writer.writerow([f"{day[:4]}-{day[4:6]}-{day[6:]}", *("" if v == -999 else v for v in values)])
    print(f"Saved {len(days):,} days to {out}")


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        sys.exit(f"Download failed: {error}")
