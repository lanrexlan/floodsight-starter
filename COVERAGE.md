# Map coverage, December 2026

The map now covers 17 of the 20 Lagos LGAs with 36,655 squares (was 10 LGAs, 24,933).

Added: Ajeromi-Ifelodun, Amuwo-Odofin, Apapa, Eti-Osa (Victoria Island, Ikoyi, Lekki,
Ajah), Ifako-Ijaiye, Oshodi-Isolo and Shomolu.

![Before and after](reports/coverage_17_lgas.png)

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
not forced into equal quarters: about 62% of squares are now High or Very High.

## Other faults fixed

- **Streets.** About 50,000 of the 67,668 coloured streets were outside the map, some in
  Ogun State. Each took its class from the nearest square, however distant. The layer now
  has 31,451 streets, all on the map.
- **Area search.** Choosing Ajeromi-Ifelodun, Ifako-Ijaiye, Lagos Mainland or
  Oshodi-Isolo led to a point in a neighbouring LGA. People who subscribed that way may
  be registered in the wrong place and should be asked to choose again.
- **LGA labels.** 278 squares on LGA borders carried a neighbour's name.

## How far to trust the new areas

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

They run past the elevation tile in use (3 to 4 degrees east). To add them:

1. Run `scripts/download_outer_lagos.py` (three files, elevation and land cover).
2. Rebuild the rasters, roads and water over the wider area.
3. Add them to `AOI_LGAS`, widen `AOI_BBOX`, and add rainfall points: the present nine
   stop at 3.10 and 3.70 degrees east.
4. Run the steps at the top of `scripts/02c_extend_grid.py`.

Together they are about 2,170 km2, twice the present map. At 200 m they would add some
54,000 squares and slow the map on phones, so use larger squares there.
