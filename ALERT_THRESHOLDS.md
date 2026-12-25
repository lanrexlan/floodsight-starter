# Alert thresholds, reset December 2026

## Why

The past-flood test only looks at days when it flooded. A rule that alerted every day
would score 18 out of 18. So the rule was run on every day from January 2011 to December
2025, using the same NASA POWER rainfall as the past-flood test.

**A mismatch came to light.** The past-flood test lowered the Watch level when the
previous 30 days were wet. The live map and SMS never did, because no live caller passed
that rainfall in. The published "14 of 18 floods flagged" described a rule nobody
received. The live rule flagged **11 of 18**. The map, SMS, health layer and past-flood
test now all use one rule, and tests check that they stay together.

## The rule (High and Very High squares)

| Level | Season | Rain in 24 h | Rain in 72 h | Before |
|---|---|---:|---:|---:|
| Watch | April to November | 18 mm | 36 mm | 20 or 30 mm |
| Watch | December to March | 30 mm | 60 mm | 20 or 30 mm |
| Warning | All year | 50 mm | 75 mm | 80 or 100 mm |

Either total is enough. Moderate squares are unchanged: Watch at 70 or 100 mm.

The rainy season stands in for wet ground. It gives the same answer as measuring 30 days
of rain on 99.4% of days, without another lookup that could fail during a storm.

## What it does

| | Alert days a year | Share of April to October | Past floods flagged | Big reported flood days caught | Alert days with a flood reported that day or next |
|---|---:|---:|---:|---:|---:|
| Live rule until now | 59 | 25% | 11 of 18 | 47% | 23% |
| Rule in the old past-flood test | 106 | 45% | 14 of 18 | 69% | 21% |
| **New rule** | **44** | **19%** | **11 of 18** | **43%** | **26%** |
| Fewest-alerts option (not chosen) | 30 | 13% | 10 of 18 | 39% | 30% |
| Warning until now | 2 | 1% | 1 of 18 | 5% | 55% |
| **New Warning** | **6** | **3%** | **5 of 18** | **14%** | **47%** |

"Big reported flood days" are the 147 days when news reported flooding in three or more
places inside the map. The counts come from Groundsource v1 (Google Research, CC BY 4.0,
https://zenodo.org/records/18647054). August and September 2025 are left out of every
figure because they are reserved for final testing.

The new rule trades about 15 fewer alert days a year for missing about 4 in 100 more big
reported flood days. Habeeb Adegoke chose this balance on 25 December 2026.

At the exact reported severity it now matches 4 of 18 (was 3). Of the 14 floods reported
as Warning, 3 reach Warning (was 0).

## What this does not fix

- **More than half of big reported flood days still pass without an alert.** In the 7
  past floods it misses, the record shows under 30 mm in three days, and alerting at that
  level means alerting on at least a quarter of rainy-season days. Better
  rainfall, plus tide, dam and drainage information, will do more than moving the numbers.
- **The rainfall is coarse.** The five test points fall in only two separate rainfall areas,
  so a local storm can be missed or smoothed out.
- **Live alerts use forecasts**, taking the higher of two models. Expect somewhat more
  alert days than shown here. The pilot SMS log would measure this.
- A day with no news report is not proof of no flood, so the last column is a lower limit.
- News reports are unreviewed and were extracted by AI.

## Rerun

```text
python scripts/download_daily_rainfall.py
python scripts/measure_alert_rate.py
```

Results: `reports/alert_rate.json`. Thresholds: `floodsight/config.py`.
