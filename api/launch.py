"""
A plain-language page showing what is ready for SMS launch and what is not.

Open /launch-check in a browser. It shows only whether each step is done, never a
secret, a phone number or a count of people. Steps are explained in SMS_LAUNCH.md.
"""

from __future__ import annotations

import os
import time
from datetime import datetime, timezone

STARTED = datetime.now(timezone.utc)
_database: tuple[float, list[tuple[bool, str]]] | None = None  # checked at most once a minute


def _on(name: str) -> bool:
    return os.getenv(name, "").strip().lower() == "true"


def _clock(moment: datetime) -> str:
    from floodsight.db.supabase_client import LAGOS_TZ
    return moment.astimezone(LAGOS_TZ).strftime("%d %b %H:%M")


def _database_checks() -> list[tuple[bool, str]]:
    global _database
    if _database and time.monotonic() - _database[0] < 60:
        return _database[1]
    from floodsight.db.supabase_client import _get_client

    def works(read) -> bool:
        try:
            read(_get_client())
            return True
        except Exception:
            return False

    def column(table: str, name: str):
        return lambda client: client.table(table).select(name).limit(1).execute()

    checks = [
        (works(column("subscribers", "id")), "Database can be reached"),
        (works(column("alert_log", "delivered_at")), "Database update 06 (delivery reports)"),
        (works(column("alert_claims", "event_date")), "Database update 07 (no double messages)"),
        (works(column("flood_reports", "id")), "Database update 08 (flood reports)"),
        (works(column("subscribers", "language")), "Database update 09 (languages)"),
    ]
    _database = (time.monotonic(), checks)
    return checks


def report(request) -> str:
    from api.diagnostics import config_report
    from api.otp import otp_required
    from api.routers.dispatch import pilot_only, pilot_phones
    from api.routers.incoming import last_seen
    from api.runtime import production
    from floodsight.notifications.messages import LANGUAGES, approved_languages

    missing = [item["name"] for item in config_report()["missing_required"]]
    languages = [LANGUAGES[code] for code in approved_languages()]
    since = f"none since this server started, {_clock(STARTED)}"

    def seen(kind: str) -> str:
        return f"last one {_clock(last_seen[kind])}" if kind in last_seen else since

    if not pilot_only():
        audience = (True, "Alerts go to EVERYONE who signed up")
    else:
        audience = (bool(pilot_phones()), "Alerts go to the pilot phones only (APPROVED_TEST_PHONES)")

    checks = [
        (not missing, "Required settings" + (f": missing {', '.join(missing)}" if missing else "")),
        *_database_checks(),
        (otp_required(), "New sign-ups must enter a code sent to their phone (REQUIRE_OTP)"),
        (len(languages) == len(LANGUAGES), f"Languages switched on: {', '.join(languages)} (SMS_LANGUAGES)"),
        (_on("FLOOD_REPORTS_ENABLED"), "Flood reports from residents (FLOOD_REPORTS_ENABLED)"),
        (bool(os.getenv("RENDER")) and "cf-connecting-ip" in request.headers, "Sign-up limits count each visitor separately"),
        ("reply" in last_seen, f"SMS replies such as STOP reach FloodSight: {seen('reply')}"),
        ("delivery" in last_seen, f"Delivery reports reach FloodSight: {seen('delivery')}"),
        audience,
        (_on("ALERT_DISPATCH_ENABLED"), "Alerts switched on in Render (ALERT_DISPATCH_ENABLED). GitHub has its own switch"),
    ]
    lines = [
        f"FloodSight launch check, {_clock(datetime.now(timezone.utc))} Lagos time",
        f"Version running: {os.getenv('RENDER_GIT_COMMIT', 'unknown')[:7]}, {'production' if production() else 'development'} mode",
        "",
        *(f"{'[done] ' if done else '[to do]'} {text}" for done, text in checks),
        "",
        "Steps: SMS_LAUNCH.md in the FloodSight repository.",
    ]
    return "\n".join(lines) + "\n"
