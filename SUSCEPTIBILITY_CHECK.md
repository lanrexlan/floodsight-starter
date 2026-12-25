# Checking the risk map against radar floods, December 2026

Two Sentinel-1 flood maps (July 2021 and July 2024) cover about two thirds of the
grid. They let us ask whether squares that flooded score higher than squares that did
not. A square counts as flooded if at least 10% of it was; open water is left out.
The score is the AUC: 0.5 is chance, 1.0 is perfect.

| Map | July 2021 (148 flooded) | July 2024 (1,067 flooded) |
|---|---:|---:|
| Original, faulty water layer | 0.60 | 0.63 |
| Corrected water layer (live on 25 December 2026) | 0.64 | 0.65 |
| Corrected, with streams added from elevation | 0.64 | 0.63 |
| **Corrected, with a 2 km limit (this change)** | **0.71** | **0.69** |

Rerun with `python scripts/check_map_against_radar.py`.

## Change made: distance to water stops counting beyond 2 km

Scores are scaled between the nearest and farthest square. The farthest is 10.3 km from
water, so the first 2 km, where distance matters, used only a fifth of the scale.
`WATER_DISTANCE_LIMIT_M = 2000` in `floodsight/config.py` fixes that. True distances
stay in the data.

- The gain over the live map is +0.02 to +0.12 in 2021 and +0.02 to +0.05 in 2024
  (95% range).
- Every limit from 1.5 to 4 km beat the live map on both floods, so the result does not
  hinge on the exact number.
- It still holds without squares within 300 m of water, where radar can mistake shoreline
  for flooding. There the 2024 gain is clear (+0.015 to +0.060) and the 2021 gain is not
  (-0.01 to +0.11).

5,402 squares (21.7%) change class and 1,992 (8.0%) cross the Moderate/High line, 996
each way. Ikeja goes from 10% to 19% of squares in High or above, Kosofe from 81% to 88%
and Mushin from 52% to 59%. Ikorodu falls from 35% to 32%. High-risk streets on the map
rise from 55,979 to 67,668 segments. New class breaks: 0.471, 0.583, 0.672.

![Before and after](reports/risk_map_live_vs_proposed.png)

## Tested and rejected: adding streams from elevation

OpenStreetMap has few streams in northern Ikorodu, so low-lying squares there looked
under-rated. Elevation does find real streams: on ground above 8 m it recovers 68% of
mapped rivers and streams within 150 m, against 11% by chance. But adding them did not
improve the map in 2021 and made it worse in 2024.

The radar also does not support the original worry. Of 1,077 low-lying squares more than
4 km from mapped water, 1 flooded in 2021 (0.1%, map average 1.0%) and 6 in 2024 (0.6%,
map average 6.9%).

**This does not prove the area is safe.** 75% of those squares are under trees, where this
radar cannot see water. Residents or a site visit would settle it.

## Limits

- Two floods is a small test, and the 2 km limit was chosen with the same two floods.
- The radar misses floods under trees, between buildings, and between satellite passes.
- About 0.7 is moderate. Distance to water alone scores 0.81 and 0.74, higher than the
  full map, so the other factors or their weights are adding noise. Review them next,
  with more flood maps, so the weights are not fitted to these two.

## Alert frequency: waiting for rainfall

`scripts/measure_alert_rate.py` runs the live alert rule on every day from 2011 to 2025
and compares other thresholds. It needs `data/validation/daily_rainfall.csv` from
`scripts/download_daily_rainfall.py`. No alert threshold has been changed.
