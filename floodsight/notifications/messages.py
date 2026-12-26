"""
The words in every resident SMS: where, when, and one thing to do.

Languages: en (English), pcm (Nigerian Pidgin), yo (Yoruba). Only languages
listed in SMS_LANGUAGES are used (default "en"), so a translation is never sent
before a fluent speaker has approved it. See ALERT_MESSAGES.md.

Yoruba is written without tone marks or under-dots. Those letters are outside the
standard SMS alphabet and would turn one billed message into two or three.

Every message must fit one 160-character SMS for every Lagos LGA, always say what
to do, and always end with how to stop. The one exception is the reply to STOP
itself, which says how to start again. Tests check every combination.
"""

from __future__ import annotations

import os
from datetime import datetime, timedelta, timezone

MAX_CHARS = 160
LANGUAGES = {"en": "English", "pcm": "Pidgin", "yo": "Yoruba"}
_LAGOS = timezone(timedelta(hours=1))  # UTC+1 all year

# Basic GSM-7 alphabet (plus extension characters we allow). Anything outside it
# forces UCS-2 encoding for the WHOLE message -> 70-character segments.
_GSM7 = set(
    "@£$¥èéùìòÇ\nØø\rÅå"
    "Δ_ΦΓΛΩΠΨΣΘΞ"
    "ÆæßÉ !\"#¤%&'()*+,-./0123456789:;<=>?"
    "¡ABCDEFGHIJKLMNOPQRSTUVWXYZÄÖÑÜ§"
    "¿abcdefghijklmnopqrstuvwxyzäöñüà"
    "^{}\\[~]|€"
)

# When the rain is likely. Parts of the day, not clock times: the forecast is not
# accurate enough to promise an hour.
_WHEN = {
    "en": {"now": "from now", "morning": "this morning", "afternoon": "this afternoon", "evening": "this evening",
           "night": "tonight", "tomorrow morning": "tomorrow morning", "tomorrow afternoon": "tomorrow afternoon",
           "tomorrow evening": "tomorrow evening", "tomorrow night": "tomorrow night"},
    "pcm": {"now": "from now", "morning": "this morning", "afternoon": "this afternoon", "evening": "this evening",
            "night": "this night", "tomorrow morning": "tomorrow morning", "tomorrow afternoon": "tomorrow afternoon",
            "tomorrow evening": "tomorrow evening", "tomorrow night": "tomorrow night"},
    "yo": {"now": "lati isinsinyi", "morning": "laaro yi", "afternoon": "losan yi", "evening": "nirole yi",
           "night": "lale yi", "tomorrow morning": "laaro ola", "tomorrow afternoon": "losan ola",
           "tomorrow evening": "nirole ola", "tomorrow night": "lale ola"},
}

_TEXT = {
    "en": {
        "here": "your area", "stop": " Reply STOP to opt out",
        "Watch": "FloodSight: Flood Watch for {area}.", "Warning": "FloodSight FLOOD WARNING: {area}.",
        "rain": " Heavy rain likely {when}.", "rain Warning": " Very heavy rain likely {when}.",
        "fallen": " Heavy rain has fallen.", "sea": " The sea is very high.", "river": " The Ogun River is very high.",
        "do Watch": " Move cars and valuables off low ground.",
        "do Warning": " Stay out of flood water. If it rises, go higher.",
        "All Clear": "FloodSight: Flood alert over for {area}.",
        "do All Clear": " Some roads may still be flooded, so take care.",
        "ask": " Did it flood near you? Reply FLOOD or DRY.",
        "welcome": "FloodSight: you will get flood alerts for {area} by SMS.",
        "stopped": "FloodSight: your flood alerts have stopped. Text START to get them again.",
    },
    "pcm": {
        "here": "your area", "stop": " Reply STOP to stop am",
        "Watch": "FloodSight: Flood Watch for {area}.", "Warning": "FloodSight FLOOD WARNING: {area}.",
        "rain": " Heavy rain fit fall {when}.", "rain Warning": " Very heavy rain fit fall {when}.",
        "fallen": " Heavy rain don fall.", "sea": " Sea water don high well well.", "river": " Ogun River don full.",
        "do Watch": " Comot motor and property from low ground.",
        "do Warning": " No enter flood water. If e rise, go high ground.",
        "All Clear": "FloodSight: Flood alert don finish for {area}.",
        "do All Clear": " Water fit still dey some road, so take care.",
        "ask": " Flood happen for your side? Reply FLOOD or DRY.",
        "welcome": "FloodSight: we go send you flood alert for {area} by SMS.",
        "stopped": "FloodSight: we don stop your flood alert. Text START if you want am again.",
    },
    "yo": {
        "here": "adugbo yin", "stop": " Fi STOP ranse lati jade",
        "Watch": "FloodSight: E sora fun ikun omi ni {area}.", "Warning": "FloodSight IKILO IKUN OMI ni {area}.",
        "rain": " Ojo nla le ro {when}.", "rain Warning": " Ojo to lagbara le ro {when}.",
        "fallen": " Ojo nla ti ro.", "sea": " Omi okun ti ga pupo.", "river": " Odo Ogun ti kun.",
        "do Watch": " E gbe oko ati eru yin lo sibi giga.",
        "do Warning": " E ma se wo inu omi. Bi o ba n ga, e lo sibi giga.",
        "All Clear": "FloodSight: Ikilo ikun omi ti pari ni {area}.",
        "do All Clear": " Omi le wa loju ona sibe, e sora.",
        "ask": " Se ikun omi sele nitosi yin? Fi FLOOD tabi DRY ranse.",
        "welcome": "FloodSight: a o maa fi ikilo ikun omi fun {area} ranse si yin.",
        "stopped": "FloodSight: a ti da ikilo ikun omi yin duro. Fi START ranse ti e ba tun fe e.",
    },
}
_EMERGENCY = {"en": " Help: 112.", "pcm": " Help: 112.", "yo": " Pajawiri: 112."}


def approved_languages() -> list[str]:
    """Languages a fluent speaker has approved. English is always available."""
    listed = [code.strip().lower() for code in os.getenv("SMS_LANGUAGES", "en").split(",")]
    return ["en", *(code for code in LANGUAGES if code != "en" and code in listed)]


def is_gsm7(text: str) -> bool:
    """True if every character fits the GSM-7 alphabet (single-segment safe)."""
    return all(ch in _GSM7 for ch in text)


def when_words(starts_at: datetime | None, now: datetime | None = None) -> str | None:
    """Which part of today or tomorrow a time falls in, or None if it is later.

    A night runs to 5 am, so 2 am belongs to the night before it.
    """
    if starts_at is None:
        return None
    now = (now or datetime.now(timezone.utc)).astimezone(_LAGOS)
    start = starts_at.astimezone(_LAGOS)
    if start <= now + timedelta(hours=1):
        return "now"
    night = timedelta(hours=5)
    days = ((start - night).date() - (now - night).date()).days
    if days > 1:
        return None
    hour = start.hour
    part = ("night" if hour < 5 or hour >= 21 else "morning" if hour < 12 else "afternoon" if hour < 17 else "evening")
    return ("tomorrow " if days else "") + part


def compose(level: str, area: str | None, language: str = "en", when: str | None = None, cause: str = "rain") -> str:
    """
    level : "Watch", "Warning", "All Clear", "Welcome" or "Stopped"
    when  : a key from when_words(), or None if there is no clear time
    cause : "rain" (coming), "fallen" (rain already down), "sea" or "river"
    """
    if language not in approved_languages():
        language = "en"
    words = _TEXT[language]
    if level == "Stopped":
        return words["stopped"]
    area = "".join(ch for ch in (area or "").strip() if ch in _GSM7 and ch != "\n") or words["here"]
    stop = words["stop"]

    if level == "Welcome":
        parts, extras = [words["welcome"]], []
    elif level == "All Clear":
        asking = os.getenv("SMS_REPLIES_ENABLED", "false").strip().lower() == "true"
        parts, extras = [words["All Clear"], words["ask"] if asking else words["do All Clear"]], []
    else:
        if cause != "rain":
            reason = words[cause]
        else:
            reason = words["rain Warning" if level == "Warning" else "rain"]
            time = _WHEN[language].get(when or "", "")
            reason = reason.format(when=time).replace(" .", ".")
        parts = [words[level], reason, words[f"do {level}"]]
        extras = [_EMERGENCY[language]] if level == "Warning" else []

    message = "".join(parts)
    # A very long area name is the only thing allowed to shrink.
    room = MAX_CHARS - len(stop) - len(message.replace("{area}", ""))
    if len(area) > room:
        area = area[:room].rsplit(" ", 1)[0].rstrip(" ,-") or words["here"]
    message = message.replace("{area}", area)
    for extra in extras:
        if len(message + extra + stop) <= MAX_CHARS:
            message += extra
    return message + stop
