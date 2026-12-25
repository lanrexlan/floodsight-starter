# Map coverage, December 2026

The map now covers all 20 Lagos LGAs with 50,983 squares (was 10 LGAs, 24,933).

Added: Ajeromi-Ifelodun, Amuwo-Odofin, Apapa, Eti-Osa (Victoria Island, Ikoyi, Lekki,
Ajah), Ifako-Ijaiye, Oshodi-Isolo and Shomolu with 200 m squares; Badagry, Epe and
Ibeju-Lekki with 400 m squares, because they are mostly rural and twice the size of the
rest together.

![Before and after](reports/coverage_20_lgas.png)

## Why five of them were missing

The configuration listed 15 LGAs and the documents said 15, but the map held 10. Names
were matched loosely against the boundary file, and five are spelt differently there
("Eti-Osa" / "Eti Osa"). They were dropped with no error. As a result:

- nobody in those areas could look up their risk or subscribe
- the tide rule for Eti-Osa and Amuwo-Odofin, and the Oyan dam rule for Ifako-Ijaiye,
  applied to nothing
- two of the five health treatment LGAs, Ajeromi-Ifelodun and Oshodi-Isolo, could never
  trigger a health alert

Names are now matched exactly, a missing one is an error, and tests check that every LGA
named in a rule is on the map. **Statements that FloodSight covered 15 LGAs before this
release are wrong and need correcting.**

## Existing areas did not change

Scores are measured against a fixed scale taken from the original ten LGAs
(`data/processed/score_scale.json`). All 24,933 existing squares keep the same
identifier, shape, score and class. New areas are held to the same standard, so they are
not forced into equal quarters: about 59% of squares are now High or Very High.

## Other faults fixed

- **Streets.** About 50,000 of the 67,668 coloured streets were outside the map, some in
  Ogun State. Each took its class from the nearest square, however distant. The layer now
  has 36,095 streets, all on the map.
- **Area search.** Choosing Ajeromi-Ifelodun, Ifako-Ijaiye, Lagos Mainland or
  Oshodi-Isolo led to a point in a neighbouring LGA. People who subscribed that way may
  be registered in the wrong place and should be asked to choose again.
- **LGA labels.** 278 squares on LGA borders carried a neighbour's name.

## How far to trust the city areas

Checked against the July 2021 and July 2024 radar flood maps, as in
`SUSCEPTIBILITY_CHECK.md`:

- **As areas, the high rating is supported.** 22% of new squares flooded in July 2024,
  against 7% of the original ones.
- **Within them, the map cannot say which places flood first.** The score is 0.50 in 2021
  and 0.49 in 2024, no better than chance (original areas: 0.71 and 0.69). In Eti-Osa and
  Apapa almost every square is High, because the land is low, flat and near water. Drains
  and small differences in level decide where water collects, and the data does not show
  them. The map legend now says this.

When heavy rain is forecast, nearly all of Eti-Osa, Apapa and Amuwo-Odofin will be on
alert at once.

## Badagry, Epe and Ibeju-Lekki

| | Squares | High or Very High | On land only |
|---|---:|---:|---:|
| Badagry | 2,916 | 55% | 49% |
| Epe | 8,582 | 50% | 33% |
| Ibeju-Lekki | 2,830 | 58% | 52% |

A quarter of Epe's squares are lagoon, which always scores Very High.

- **Not checked against any flood.** The radar flood maps stop at 3.67 degrees east and
  begin at 3.25, so none of these three can be tested yet.
- **Possibly too low inland.** OpenStreetMap maps few streams there.
- **400 m squares are coarse.** They show which part of an LGA is at risk, not which street.
- Five rainfall forecast points were added (Badagry, the Ibeju-Lekki coast, Epe), and the
  tide rule now includes all three. Tide levels are read at Victoria Island and Badagry
  only.
- The health layer allows for the larger squares.

Sources: Copernicus DEM tiles E002 and E004, ESA WorldCover N06E000 (fetched in part by
`scripts/download_badagry_landcover.py`), and the same OpenStreetMap, WorldPop and
boundary files as the city. Water flow was worked out with an equivalent D8 routine, not
`pysheds`, which could not be installed at the time. On the existing map it gives the same
class for 99.7% of squares.

To add or refine an area, follow the steps at the top of `scripts/02c_extend_grid.py`.
