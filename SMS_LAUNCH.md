# Launching SMS alerts

Three stages: your phone, then about ten people, then everyone. At any point, open
<https://floodsight-starter.onrender.com/launch-check> to see what is done and what is not.

Never put phone numbers or secrets in this repository. It is public.

## Before you merge this branch

The daily briefing now goes only to the team, because residents signed up for flood alerts and
not a daily message. In GitHub, open Settings > Secrets and variables > Actions, and check that
`AT_RECIPIENTS` holds the team's numbers, separated by commas. If it is empty, the briefing
stops and its run turns red.

## 1. Deploy

Merge, wait for Render, then open `/launch-check`. If the page is not found, Render has not
deployed: choose Manual Deploy > Deploy latest commit.

## 2. Update the database

Back up first. Then, in the Supabase SQL editor, run these one at a time, in order:

1. `scripts/sql/08_flood_reports.sql`
2. `scripts/sql/09_subscriber_language.sql`
3. `scripts/sql/10_daily_cleanup.sql`. Its first night deletes people who left more than 30 days
   ago, as the privacy policy promises.

## 3. Connect Africa's Talking

In the Africa's Talking dashboard, under SMS callbacks, set these. The token is
`AT_WEBHOOK_TOKEN` in Render.

- Incoming messages: `https://floodsight-starter.onrender.com/at/incoming?token=TOKEN`
- Delivery reports: `https://floodsight-starter.onrender.com/at/delivery?token=TOKEN`

Check the balance. Each sign-up costs two messages: the code and the welcome.

## 4. Settings in Render

| Setting | Value |
|---|---|
| `REQUIRE_OTP` | `true` |
| `SMS_LANGUAGES` | `en,pcm,yo` (only after step 2) |
| `FLOOD_REPORTS_ENABLED` | `true` (only after step 2) |
| `ALERT_AUDIENCE` | `pilot` |
| `APPROVED_TEST_PHONES` | your number, for example `08012345678` |

## 5. The STOP test

Do this before anyone else signs up. The law requires that people can leave.

1. Sign up with your own phone at
   <https://floodsight-starter.onrender.com/floodsight.html#subscribe>.
2. Reply **STOP** to the welcome message.
3. You should get "your flood alerts have stopped", and `/launch-check` should show when your
   reply arrived. Text **START** to come back.
4. Then set `SMS_REPLIES_ENABLED` to `true` in Render, so that the all-clear message asks people
   whether it flooded.

**If nothing happens in step 3, stop here.** The number cannot receive replies, so "Reply STOP" would be
a false promise. The choices are:

- **A two-way short code** from Africa's Talking. They say a shared one takes 24 to 48 hours,
  and a dedicated one three to six months.
- **A "stop my alerts" page** on the website, with a code sent to the phone. This works with any
  sender. The wording of every message would change to match.

## 6. Stage one: your phone

1. Send yourself the real wording from Command Prompt:

   ```
   curl -X POST "https://floodsight-starter.onrender.com/alerts/test-sms?phone=2348012345678&level=Warning&language=yo&area=Epe" -H "Authorization: Bearer YOUR_DISPATCH_SECRET"
   ```

   `level` can be Watch, Warning, Welcome, Stopped or All%20Clear. `language` can be en, pcm or yo.
2. Set `ALERT_DISPATCH_ENABLED` to `true` in Render and in the GitHub secrets. Both are needed.
3. In GitHub Actions, run **FloodSight Alert Dispatch** with dry run `false`. The log should say
   `Audience: pilot`.

From now on, a run turns red and GitHub emails you if more than one message in ten fails. The log
gives the reason, for example `InsufficientBalance`.

## 7. Stage two: about ten people

Pick people on MTN, Airtel, Glo and 9mobile, in different areas, and get their consent. Add their
numbers to `APPROVED_TEST_PHONES` and ask them to sign up themselves. Heavy rain is rare from
December to March, so do not wait for a real alert: send each of them a test message, and ask what
they understood. Check delivery on the operator page of the website.

Go on only when everyone on every network got the message, and someone has left with STOP.

## 8. Stage three: everyone

1. Set `ALERT_AUDIENCE` to `everyone`.
2. Merge the website branch that opens the sign-up form.

Messages go out one after another, and this has not been tried with a large list. Ask for faster
sending before you reach 300 people.

**To pause everything**, set `ALERT_DISPATCH_ENABLED` to `false` in Render.

## Do Not Disturb, and alerts at night

People with Do Not Disturb (DND) on may never get an alert. Africa's Talking says it can reach
them only through a sender ID that the networks have approved for transactional messages, which
takes about two to four weeks. It asks for the certificate of incorporation, an ID, a contact
form and a signed letter to each network. Other SMS companies say that ordinary (promotional)
messages are also blocked at night, from 8 pm to 8 am. That matters here: floods come at night.

A sender ID is a name, and nobody can reply to a name. So approval solves DND but breaks STOP,
unless there is also a short code or a "stop my alerts" page.

Ask Africa's Talking (info@africastalking.com):

> We run FloodSight, a free flood warning service for Lagos by Rankine Innovation Lab. People sign
> up themselves and confirm with a code. Please tell us:
>
> 1. Can the number our messages come from receive replies such as STOP? If not, what would a
>    shared two-way short code cost?
> 2. Are our messages sent on the promotional or the transactional route? Do they reach people
>    with DND on, and between 8 pm and 8 am, on MTN, Airtel, Glo and 9mobile?
> 3. What do you need from us to approve flood warnings for the transactional route?

Until then, the sign-up form tells people whose code does not arrive to text ALLOW to 2442, the
Nigerian Communications Commission's number for turning DND off.

## What changed in the code

- A message that Africa's Talking refuses now counts as failed. Before, it was recorded as sent.
- Refused messages are tried again at the next run. Unclear failures, such as a timeout, are not,
  because the message may have gone out.
- "Stop please" and "FloodSight STOP" now work, not only STOP on its own.
- Sign-up limits count each visitor. Before, they probably counted all visitors together, so one
  busy minute could have blocked everyone. A limit of 300 sign-ups an hour protects the bill
  (`SIGNUPS_PER_HOUR`).
- Alerts reach everyone past the first 1,000 subscribers, where Supabase stops a single read.
- The operator page showed an assumed 91% delivery rate. It now shows what the networks report.
