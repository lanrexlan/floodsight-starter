# Resident flood reports

People can tell FloodSight whether a place is flooded. The answers show which alerts were
right, which were false alarms and which floods were missed. That is the evidence the map
and thresholds have lacked.

## How people report

- **On the map:** tap a place, choose "Report flooding" or "Report no flooding", then the
  depth (ankle, knee, waist or deeper, not sure).
- **By SMS:** a subscriber texts `FLOOD`, `FLOOD KNEE`, `DRY` or `NO FLOOD`. Common Pidgin
  and Yoruba wording works too ("Water dey", "Flood no dey", "Ikun omi", "Ko si ikun omi").
  A fluent speaker should check the list in `floodsight/reports.py`.
- The all-clear SMS can ask "Did it flood near you? Reply FLOOD or DRY". It asks after the
  alert, when both answers are known, and the reply is filed under the day of the alert.

Unclear messages are dropped, not guessed.

## Safeguards

- Reports are unchecked. They do not appear on the map, change an alert or train a model.
  They sit in their own table, apart from trusted partner checks in `verifications`.
- No name, phone number, message text, IP address or exact position is stored: only the
  200 m square, date, answer, depth and a one-way code that stops one person counting twice.
- Six reports per person per day; 1,000 map reports an hour in total.
- Reports are deleted after 24 months. Deleting a subscriber deletes their SMS reports,
  unless `DISPATCH_SECRET` was changed in between, because the code depends on it.

## Reading the results

`GET /reports?days=30` with the operator sign-in returns the reports and this comparison,
with one verdict per map square per day:

| | People say flooded | People say dry |
|---|---|---|
| Alert active | `alert_and_flood` | `alert_no_flood` (false alarm) |
| No alert | `flood_no_alert` (missed) | `no_alert_no_flood` |

`people_disagree` and `alert_unknown` are kept out of the four boxes. People report floods
more readily than dry ground, so do not read these counts as a false-alarm rate until
"dry" answers are collected as steadily as "flooded" ones.

## Switching it on

Merging changes nothing for users until step 2.

1. Back up the database, then run `scripts/sql/08_flood_reports.sql` in the Supabase SQL
   editor. It adds one table and one function, and extends the daily clean-up.
2. In Render, set `FLOOD_REPORTS_ENABLED=true`. The question appears on the map and SMS
   reports go to the new table.
3. Only if the sending number can receive SMS, set `SMS_REPLIES_ENABLED=true`.

**Check step 3 with Africa's Talking first.** A name such as "FloodSight" as sender ID
cannot receive replies; a short code or two-way number can. If the current sender is a
name, replying STOP does not reach us either, although every alert promises that it will.
To test: reply STOP from a subscribed phone and see whether the subscription ends.
