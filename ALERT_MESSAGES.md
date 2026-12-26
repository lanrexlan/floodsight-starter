# Alert messages

Every resident SMS says which area, when, and one thing to do. The words are in
`floodsight/notifications/messages.py`.

## What changed

- **When.** "Heavy rain likely tonight", from the hourly forecast. It names a part of the
  day, not an hour, because the forecast is not accurate enough to promise one. If two
  heavy spells are coming, it names the nearer one unless the later is clearly bigger.
- **Why.** If the alert comes from the sea or the Ogun River, the message says so. Before,
  every alert blamed heavy rain. If most of the rain is already down, it says that too.
- **Where.** The local government area, never raw coordinates.
- **One action**, plus 112 on a Warning when there is room.
- **Language.** English, Pidgin or Yoruba, chosen at sign-up or by texting ENGLISH, PIDGIN
  or YORUBA.

Each message fits one 160-character SMS. Tests check every LGA, time, cause and language.

## The messages

Habeeb Adegoke approved the Pidgin and Yoruba wording on 26 December 2026, except the last row,
"After STOP", which was written later. **Merging this change approves it.** Yoruba is written
without tone marks and under-dots: those letters would turn one billed SMS into two or three.

| | English | Pidgin | Yoruba |
|---|---|---|---|
| Watch | FloodSight: Flood Watch for Kosofe. Heavy rain likely tonight. Move cars and valuables off low ground. Reply STOP to opt out | FloodSight: Flood Watch for Kosofe. Heavy rain fit fall this night. Comot motor and property from low ground. Reply STOP to stop am | FloodSight: E sora fun ikun omi ni Kosofe. Ojo nla le ro lale yi. E gbe oko ati eru yin lo sibi giga. Fi STOP ranse lati jade |
| Warning | FloodSight FLOOD WARNING: Kosofe. Very heavy rain likely tomorrow morning. Stay out of flood water. If it rises, go higher. Help: 112. Reply STOP to opt out | FloodSight FLOOD WARNING: Kosofe. Very heavy rain fit fall tomorrow morning. No enter flood water. If e rise, go high ground. Help: 112. Reply STOP to stop am | FloodSight IKILO IKUN OMI ni Kosofe. Ojo to lagbara le ro laaro ola. E ma se wo inu omi. Bi o ba n ga, e lo sibi giga. Pajawiri: 112. Fi STOP ranse lati jade |
| Alert over | FloodSight: Flood alert over for Kosofe. Some roads may still be flooded, so take care. Reply STOP to opt out | FloodSight: Flood alert don finish for Kosofe. Water fit still dey some road, so take care. Reply STOP to stop am | FloodSight: Ikilo ikun omi ti pari ni Kosofe. Omi le wa loju ona sibe, e sora. Fi STOP ranse lati jade |
| Welcome | FloodSight: you will get flood alerts for Kosofe by SMS. Reply STOP to opt out | FloodSight: we go send you flood alert for Kosofe by SMS. Reply STOP to stop am | FloodSight: a o maa fi ikilo ikun omi fun Kosofe ranse si yin. Fi STOP ranse lati jade |
| After STOP | FloodSight: your flood alerts have stopped. Text START to get them again. | FloodSight: we don stop your flood alert. Text START if you want am again. | FloodSight: a ti da ikilo ikun omi yin duro. Fi START ranse ti e ba tun fe e. |

### Parts that change

| | English | Pidgin | Yoruba |
|---|---|---|---|
| Rain already down | Heavy rain has fallen. | Heavy rain don fall. | Ojo nla ti ro. |
| Sea | The sea is very high. | Sea water don high well well. | Omi okun ti ga pupo. |
| Ogun River | The Ogun River is very high. | Ogun River don full. | Odo Ogun ti kun. |
| Asking for a report | Did it flood near you? Reply FLOOD or DRY. | Flood happen for your side? Reply FLOOD or DRY. | Se ikun omi sele nitosi yin? Fi FLOOD tabi DRY ranse. |
| No area known | your area | your area | adugbo yin |

### Times

| | English | Pidgin | Yoruba |
|---|---|---|---|
| now | from now | from now | lati isinsinyi |
| morning | this morning | this morning | laaro yi |
| afternoon | this afternoon | this afternoon | losan yi |
| evening | this evening | this evening | nirole yi |
| night | tonight | this night | lale yi |
| tomorrow morning | tomorrow morning | tomorrow morning | laaro ola |
| tomorrow afternoon | tomorrow afternoon | tomorrow afternoon | losan ola |
| tomorrow evening | tomorrow evening | tomorrow evening | nirole ola |
| tomorrow night | tomorrow night | tomorrow night | lale ola |

## Switching on Pidgin and Yoruba

Follow `SMS_LAUNCH.md`. In short:

1. Back up the database, then run `scripts/sql/09_subscriber_language.sql` in Supabase.
2. In Render, set `SMS_LANGUAGES=en,pcm,yo` (or `en,yo` for one). The language choice then
   appears on the sign-up forms.

English alerts use the new wording as soon as this is deployed. No database change is
needed for that.

## Fault fixed at the same time

From 4 October 2026, `/alerts/dispatch` used `production()` without importing it. Every
resident alert failed, and the error was only counted in the response. Public dispatch
was off by default, so whether anyone missed an alert depends on whether it had been
switched on. A test now sends a full dispatch in both modes.

## Limits

- The time is as good as the forecast. Storms in Lagos can arrive hours early or late.
- An alert is sent once a day per level, so a later change in timing is not re-sent.
- The sign-up code SMS and the morning briefing for responders are still in English.
- Voice calls are not built. They need a paid Africa's Talking voice number.
