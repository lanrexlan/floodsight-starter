"""
Flood reports from residents: reading an SMS reply, hiding who sent it, and
comparing reports with the alerts that were active.

Reports are unchecked. They are for measuring FloodSight, not for display, and
they never change an alert.
"""

from __future__ import annotations

import hashlib
import hmac
import os
import re
import unicodedata
from collections import defaultdict

_DEPTH_WORDS = {"ANKLE": 0.1, "KNEE": 0.5, "WAIST": 1.0, "CHEST": 1.3, "NECK": 1.5}

# Short, whole-message answers in English, Pidgin and Yoruba.
_DRY = re.compile(
    r"^(NO|DRY|E DRY|ALL DRY|NOFLOOD|RARA"
    r"|(THERE IS |THERE'?S |IT IS |E )?(NO|NOT) (FLOOD|FLOODED|FLOODING|WATER)( (HERE|O|AT ALL|FOR HERE))?"
    r"|(FLOOD|WATER) (NO|NOR) DEY( (HERE|O|AT ALL|FOR HERE))?"
    r"|E (NO|NOR) (DON )?FLOOD"
    r"|KO SI (IKUN )?OMI( NIBI)?)$"
)
_FLOOD = re.compile(
    r"^(YES|BEENI"
    r"|(YES |E DON |E |IT IS |IT'?S |THERE IS |WE ARE |MY AREA IS |HERE IS )?(FLOOD|FLOODED|FLOODING)\b.*"
    r"|WATER (DEY|DON|FULL|PLENTY)\b.*"
    r"|(IKUN OMI|OMI TI KUN)\b.*)$"
)
_NEGATED = re.compile(r"\b(NO|NOT|NOR|NEVER|KO)\b")


def enabled() -> bool:
    return os.getenv("FLOOD_REPORTS_ENABLED", "false").strip().lower() == "true"


def parse_report(text: str) -> tuple[bool, float | None] | None:
    """(flooded, depth in metres or None), or None if the meaning is unclear.

    An unclear message is dropped rather than guessed: a wrong answer in the
    ground truth does more harm than a missing one.
    """
    plain = unicodedata.normalize("NFKD", text or "").encode("ascii", "ignore").decode().upper()
    if "?" in plain:
        return None
    plain = re.sub(r"\s+", " ", re.sub(r"[!,;:]+|\.(?!\d)", " ", plain)).strip()
    if _DRY.match(plain):
        return False, None
    if not _FLOOD.match(plain) or _NEGATED.search(plain):
        return None

    depth = next((metres for word, metres in _DEPTH_WORDS.items() if re.search(rf"\b{word}\b", plain)), None)
    # A bare number counts only when it is all that follows FLOOD ("FLOOD 0.5"),
    # so "flooded 3 days now" is not read as 3 metres.
    number = (re.search(r"(?<![\d.])(\d+(?:\.\d+)?) ?(CM|M|METRES?|METERS?)\b", plain)
              or re.match(r"^FLOOD(?:ED)? (\d+(?:\.\d+)?)()$", plain))
    if depth is None and number:
        value = float(number.group(1)) / (100 if number.group(2) == "CM" else 1)
        depth = round(value, 3) if 0 < value <= 5 else None
    return True, depth


def reporter_key(kind: str, identifier: str) -> str:
    """One-way code for a phone number or browser, keyed so that nobody can
    recover a phone number by trying them all."""
    secret = os.getenv("DISPATCH_SECRET", "").strip()
    if not secret:
        raise RuntimeError("DISPATCH_SECRET is required to protect reporters.")
    return hmac.new(secret.encode(), f"flood-report:{kind}:{identifier}".encode(), hashlib.sha256).hexdigest()


def score(reports: list[dict], dispatched: list[dict]) -> dict:
    """Compare reports with alerts, one verdict per map square per day.

    Each person counts once per square per day. Having reported water at any time
    that day, they count as flooded. If people disagree, the majority decides and
    a tie is left out.
    """
    rank = {"No Alert": 0, "Watch": 1, "Warning": 2}
    people: dict[tuple, dict[str, bool]] = defaultdict(dict)
    alert: dict[tuple, int] = {}
    for row in reports:
        place = (str(row["event_date"]), str(row["cell_id"]))
        who = row["reporter_key"]
        people[place][who] = people[place].get(who, False) or bool(row["flooded"])
        if row.get("alert_level") in rank:
            alert[place] = max(alert.get(place, 0), rank[row["alert_level"]])
    for row in dispatched:
        place = (str(row["event_date"]), str(row["cell_id"]))
        if place in people:
            alert[place] = max(alert.get(place, 0), rank[row["alert_level"]])

    result = dict.fromkeys(("alert_and_flood", "alert_no_flood", "flood_no_alert",
                            "no_alert_no_flood", "people_disagree", "alert_unknown"), 0)
    for place, answers in people.items():
        wet = sum(answers.values())
        dry = len(answers) - wet
        if wet == dry:
            result["people_disagree"] += 1
        elif place not in alert:
            result["alert_unknown"] += 1
        elif alert[place]:
            result["alert_and_flood" if wet > dry else "alert_no_flood"] += 1
        else:
            result["flood_no_alert" if wet > dry else "no_alert_no_flood"] += 1
    return {"places": len(people), **result}
