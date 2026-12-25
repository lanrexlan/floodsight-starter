# Distance-to-water correction, December 2026

> Later change: a 2 km limit was added and the map rescored. Class breaks and counts below
> describe the version before that. See `SUSCEPTIBILITY_CHECK.md`, which also tests the
> northern Ikorodu concern.

`dist_to_water_m` carries 16.67% of `hazard_score`, which sets `risk_class`. It was
wrong for many of the 24,933 squares. This note records the cause, the fix, what
changed and what is still open.

## Cause

`floodsight/download/osm.py` built the water layer with `osm.get_natural()`, which
returns every `natural=*` feature. Of 1,501 features only 126 were water. The rest
were mostly trees (485), scrub (478), woods (155) and wetland (124). Rivers, streams,
canals and drains were missing, because OpenStreetMap tags those `waterway=*`.

Two further faults were found on the way:

- `03_compute_susceptibility.py` added a new layer to `scored_grid.gpkg` instead of
  replacing it. Readers open the first layer, so a rescore left the old map in use.
- `pyrosm` cuts outlines at the bounding box before assembling them. Lagos Lagoon
  came out at 123 ha instead of about 36,000 ha. Water now uses `osmium`.

## Decision: wetland is not water

Wetland already scores 0.95 through land cover, so counting it here would double its
weight. OpenStreetMap maps it unevenly across Lagos, and swamp forest would put
tree-covered squares back at 0 m. Counting it would change the class of 2.3% of
squares and move 0.9% across the Moderate/High line.

## Result

| Check | Before | After |
|---|---:|---:|
| Open-water squares not at 0 m | 1,708 | 0 |
| Dry squares at 0 m (not open water, wetland or mangrove) | 4,503 | 46 |
| Of those, tree cover | 2,411 | 18 |
| Of those, built up | 1,275 | 7 |
| Median distance to water | 282 m | 757 m |

All 46 remaining dry squares have their centre inside a water body mapped in
OpenStreetMap. New class breaks: 0.562, 0.638, 0.705 (were 0.578, 0.640, 0.701).

6,358 squares (25.5%) change class. 1,942 (7.8%) cross the Moderate/High line, 971 in
each direction. The counts match because classes are quartiles.

Maps side by side: `reports/water_layer_old_vs_new.png`.

| LGA | Squares | Changed class | Higher | Lower | Into High+ | Out of High+ |
|---|---:|---:|---:|---:|---:|---:|
| Ikorodu | 10,605 | 2,971 (28.0%) | 393 | 2,578 | 50 | 783 |
| Alimosho | 4,792 | 1,539 (32.1%) | 1,314 | 225 | 399 | 101 |
| Ojo | 4,580 | 1,033 (22.6%) | 793 | 240 | 413 | 72 |
| Ikeja | 1,210 | 288 (23.8%) | 278 | 10 | 9 | 2 |
| Surulere | 649 | 155 (23.9%) | 147 | 8 | 5 | 0 |
| Kosofe | 1,644 | 150 (9.1%) | 116 | 34 | 33 | 9 |
| Mushin | 464 | 109 (23.5%) | 106 | 3 | 58 | 2 |
| Lagos Mainland | 529 | 54 (10.2%) | 24 | 30 | 2 | 0 |
| Agege | 300 | 39 (13.0%) | 37 | 2 | 1 | 2 |
| Lagos Island | 160 | 20 (12.5%) | 10 | 10 | 1 | 0 |

The street layer grows from 49,914 to 55,979 segments, because residential streets are
only drawn in High and Very High squares.

## Past floods

> Later correction: the live service flagged 11 of 18, not 14. See `ALERT_THRESHOLDS.md`.

Unchanged: 14 of 18 flagged, 3 of 18 at the same severity, on both the old and the
corrected map. **This test cannot show that the new map is better.** Classes are
quartiles, so half of all squares are always High or Very High, and the alert level
for these events depends on rainfall. Judging the map needs flood locations.

`outputs/validation_results.json` previously said 14 correct (78%) because an earlier
version counted any alert as correct. It now holds the current exact-severity result.

## Other files that used the old layer

| File | Status |
|---|---|
| `streets_risk.gpkg`, `lga_index.json` | Rebuilt. LGA tags are unchanged. |
| `real_training_dataset.csv` | Not affected. Its water distances come from satellite radar. |
| `swmm_summary.json` | Not affected. SWMM takes elevation and land cover from the grid, not water distance. |
| `flood_depth_ml.geojson` | **Out of date.** Predictions and embedded risk classes used the old grid. Experimental and disabled in production; not regenerated. |
| `outputs/swmm_validation.json`, paper figures, NHESS susceptibility results | **Out of date** wherever they use risk class. |

## Limits

- OpenStreetMap has few streams mapped in northern Ikorodu. 3,131 squares are more
  than 4 km from any mapped water, so risk there may be understated.
  Of these, 1,357 are low-lying (under 5 m above the nearest drainage line) and 191 of
  them dropped out of High. Local knowledge or terrain-derived streams should check them.
- Scores are scaled between the smallest and largest distance. The largest is now
  10.3 km (was 3.9 km), so differences close to water count for less. Capping
  distance at 4 km would change the class of 13.1% of squares; at 2 km, 21.7%. That is
  a scoring decision and has not been made here.

## Rebuild

```text
python scripts/02b_recompute_water_distance.py --extract
python scripts/03_compute_susceptibility.py --quantile
python scripts/05_tag_street_risk.py
python scripts/prepare_release_assets.py
pytest tests/test_water_layer.py
```

Then update `RISK_CLASS_BREAKS` in `floodsight/config.py` and the legend in
`dashboard/index.html` if the quartiles moved. The tests fail if they disagree.
