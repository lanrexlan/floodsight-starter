"""
POST /at/incoming — Africa's Talking inbound SMS webhook.

Closes two P2 gaps in one endpoint:

  * STOP handling actually exists now (the outbound templates have promised
    "Reply STOP to opt out" since Phase 16, but nothing was listening).
  * Field verification by SMS: partners and residents can report ground
    truth by texting instead of calling POST /verify with a bearer token.

Supported keywords (case-insensitive, leading/trailing noise tolerated):

    STOP | END | QUIT | UNSUBSCRIBE   -> stop alerts, and confirm by SMS. "STOP PLEASE",
                                         "FLOODSIGHT STOP" and similar count too.
    START | RESUME | SUBSCRIBE        -> start alerts again, and confirm by SMS
    ENGLISH | PIDGIN | YORUBA         -> change the language of alerts
    FLOOD [depth]                     -> flooded where they registered. Depth
                                         optional: "FLOOD 0.5", "FLOOD 50CM",
                                         "FLOOD KNEE". Pidgin and Yoruba too:
                                         "WATER DEY", "IKUN OMI".
    DRY | NO FLOOD | FLOOD NO DEY     -> not flooded. Also "KO SI IKUN OMI".

Wording and limits: floodsight/reports.py. With FLOOD_REPORTS_ENABLED=true the
report goes to flood_reports without the phone number; otherwise it is filed as
a verification, as before. Unknown senders can still STOP (no-op) but cannot
report, because we do not know where they are.

Replies only arrive on a number that can receive SMS. A name such as
"FloodSight" as sender ID cannot be replied to, so STOP would not work either.

Setup
-----
1. Set AT_WEBHOOK_TOKEN in Render (any random string).
2. Africa's Talking dashboard -> SMS -> Callbacks -> Incoming messages:
       https://<your-app>.onrender.com/at/incoming?token=<AT_WEBHOOK_TOKEN>
   AT posts application/x-www-form-urlencoded with fields:
   from, to, text, date, id, linkId.

AT does not sign callbacks, so the token query parameter is the auth.
"""

from __future__ import annotations

import hmac
import logging
import os
import re
from datetime import datetime, timezone

from fastapi import APIRouter, Form, HTTPException, Query

log = logging.getLogger(__name__)

router = APIRouter(tags=["inbound"])

_STOP_WORDS  = {"STOP", "END", "QUIT", "UNSUBSCRIBE", "CANCEL", "OPTOUT", "OPT-OUT"}
_START_WORDS = {"START", "RESUME", "SUBSCRIBE", "UNSTOP"}
_LANGUAGE_WORDS = {"ENGLISH": "en", "PIDGIN": "pcm", "YORUBA": "yo"}
# "Rain don stop" is about the weather, not a request to leave.
_ABOUT_WATER = {"FLOOD", "FLOODS", "FLOODED", "FLOODING", "WATER", "RAIN", "RAINING", "OMI", "OJO", "IKUN", "DRY"}

# When the last text and delivery report reached this server (since it started).
# /launch-check shows these times, so a STOP test can be checked in a browser.
last_seen: dict[str, datetime] = {}


def _wants_to_stop(text: str) -> bool:
    """People do not always send STOP alone, and missing a request to leave is the
    worse mistake: someone who left by accident is told how to come back."""
    words = re.findall(r"[A-Z]+", (text or "").upper())
    return bool(words) and (words[0] == "STOP" or ("STOP" in words and len(words) <= 6 and not _ABOUT_WATER & set(words)))


def parse_inbound(text: str) -> tuple[str, float | None]:
    """
    Classify an inbound SMS body.

    Returns (kind, depth_m) where kind is one of:
    'stop', 'start', 'language', 'flood', 'dry', 'unknown'.
    depth_m is only non-None for 'flood' with a parseable depth.
    """
    word = re.sub(r"[.!,;:]+$", "", (text or "").strip().upper()).strip()
    if word in _STOP_WORDS or _wants_to_stop(text):
        return "stop", None
    if word in _START_WORDS:
        return "start", None
    if word in _LANGUAGE_WORDS:
        return "language", None

    from floodsight.reports import parse_report
    report = parse_report(text)
    if report is None:
        return "unknown", None
    flooded, depth_m = report
    return ("flood" if flooded else "dry"), depth_m


def _report_date(subscriber_id: str) -> str:
    """The day an SMS reply is about: today, unless we sent the all-clear today
    for an alert that was yesterday's."""
    from datetime import datetime, timedelta

    from floodsight.db.supabase_client import LAGOS_TZ, get_recent_alert_levels, today_lagos

    today = today_lagos()
    yesterday = (datetime.now(LAGOS_TZ) - timedelta(days=1)).strftime("%Y-%m-%d")
    try:
        sent = {(str(r["event_date"]), r["alert_level"]) for r in get_recent_alert_levels([today, yesterday])
                if str(r["subscriber_id"]) == subscriber_id}
    except Exception as exc:
        log.warning("Alert history unavailable for a report date (%s)", type(exc).__name__)
        return today
    alerted = {day for day, level in sent if level in ("Watch", "Warning")}
    return yesterday if (today, "All Clear") in sent and today not in alerted and yesterday in alerted else today


def _confirm(sub: dict | None, level: str) -> bool:
    """Text back what changed. A failure here never undoes the change itself."""
    if not sub:
        return False
    try:
        from api.data_provider import nearest_cell
        from floodsight.notifications.sms import send_sms

        lga = nearest_cell(sub["lat"], sub["lon"]).get("lga_name") if level == "Welcome" else None
        send_sms(sub["phone"], level, lga if isinstance(lga, str) else None, sub.get("language") or "en")
        return True
    except Exception as exc:
        log.warning("Could not confirm %s by SMS (%s)", level, type(exc).__name__)
        return False


def _check_token(token: str) -> None:
    expected = os.getenv("AT_WEBHOOK_TOKEN", "").strip()
    if not expected:
        raise HTTPException(status_code=503, detail="AT_WEBHOOK_TOKEN not set.")
    if not hmac.compare_digest(token.encode(), expected.encode()):
        raise HTTPException(status_code=401, detail="Unauthorized.")


@router.post("/at/incoming")
def at_incoming(
    token: str = Query(""),
    from_: str = Form("", alias="from"),
    text: str = Form(""),
    date: str = Form(""),
    id: str = Form(""),
):
    """Handle one inbound SMS from Africa's Talking."""
    _check_token(token)
    last_seen["reply"] = datetime.now(timezone.utc)

    from floodsight.db.supabase_client import (
        deactivate_subscriber,
        get_subscriber_by_phone,
        normalize_phone,
        reactivate_subscriber,
        today_lagos,
    )

    try:
        phone = normalize_phone(from_)
    except ValueError:
        log.warning("Inbound SMS from unparseable number %r — ignored", from_)
        return {"status": "ignored", "reason": "bad_number"}

    kind, depth_m = parse_inbound(text)
    log.info("Inbound SMS %s -> %s (depth=%s)", id, kind, depth_m)

    try:
        if kind == "stop":
            # Stop first. Confirm once, and only to someone who was getting alerts.
            try:
                before = get_subscriber_by_phone(phone)
            except Exception:
                before = None
            found = deactivate_subscriber(phone)
            confirmed = _confirm(before if before and before.get("active") else None, "Stopped")
            return {"status": "unsubscribed" if found else "not_found", "action": "stop", "confirmed": confirmed}

        if kind == "start":
            before = get_subscriber_by_phone(phone)
            found = reactivate_subscriber(phone)
            confirmed = _confirm(before if before and not before.get("active") else None, "Welcome")
            return {"status": "resubscribed" if found else "not_found", "action": "start", "confirmed": confirmed}

        if kind == "language":
            from floodsight.db.supabase_client import set_subscriber_language
            from floodsight.notifications.messages import approved_languages

            language = _LANGUAGE_WORDS[re.sub(r"[^A-Z]", "", text.upper())]
            if len(approved_languages()) < 2 or language not in approved_languages():
                return {"status": "ignored", "reason": "language_not_available"}
            found = set_subscriber_language(phone, language)
            return {"status": "language_set" if found else "not_found", "language": language}

        if kind in ("flood", "dry"):
            sub = get_subscriber_by_phone(phone)
            if not sub:
                return {"status": "ignored", "reason": "unknown_sender"}

            from floodsight import reports
            if reports.enabled():
                from api.routers.reports import store_report

                outcome = store_report(sub["lat"], sub["lon"], kind == "flood", depth_m, "sms", phone,
                                       event_date=_report_date(str(sub["id"])), message_id=id)
                return {"status": "report_" + outcome, "observed_flooded": kind == "flood"}

            # Reports not switched on yet: keep the earlier behaviour.
            from api.routers.verify import store_verification

            entry = store_verification(
                lat=sub["lat"],
                lon=sub["lon"],
                event_date=today_lagos(),
                observed_flooded=(kind == "flood"),
                observed_depth_m=depth_m,
                reporter=f"sms:{phone}",
                notes=f"Inbound SMS report: {text!r}",
            )
            return {
                "status": "verification_recorded",
                "verification_id": entry["verification_id"],
                "observed_flooded": kind == "flood",
            }

    except RuntimeError as exc:
        # Supabase not configured
        raise HTTPException(status_code=503, detail=str(exc)) from exc

    return {"status": "ignored", "reason": "unrecognised_keyword"}


# ---------------------------------------------------------------------------
# POST /at/delivery  —  Africa's Talking delivery report webhook
# ---------------------------------------------------------------------------

# Terminal AT statuses. Anything else (Sent, Submitted, Buffered) is a
# transient hop and does not yet tell us whether the handset received it.
_TERMINAL_STATUSES = {"Success", "Failed", "Rejected"}


@router.post("/at/delivery")
def at_delivery_report(
    token: str = Query(""),
    id: str = Form(""),
    status: str = Form(""),
    phoneNumber: str = Form(""),
    failureReason: str = Form(""),
):
    """
    Record an Africa's Talking delivery report.

    Setup
    -----
    Africa's Talking dashboard -> SMS -> Callbacks -> Delivery reports:

        https://<your-app>.onrender.com/at/delivery?token=<AT_WEBHOOK_TOKEN>

    AT POSTs application/x-www-form-urlencoded with: id (the messageId
    returned at submission), status, phoneNumber, networkCode, failureReason,
    retryCount.

    Why this endpoint exists
    ------------------------
    Submission and delivery are different events. Until this existed,
    alert_log recorded only that a message had been handed to the gateway, so
    the operator dashboard could describe "SMS sent" but never "SMS received"
    — and the delivery percentages it displayed came from synthetic fallback
    data. On Nigerian networks the gap is real: handsets off, out of coverage,
    recycled numbers. For a life-safety service, and for a UNICEF PoC that has
    to report reach, that number has to be measured rather than assumed.

    Always returns HTTP 200 for an authenticated, well-formed callback, even
    when no matching row is found. Delivery reports arrive for every message
    including welcome and OTP texts, which are not alerts and are therefore
    not logged; returning an error for those would make AT retry callbacks
    that can never succeed.
    """
    _check_token(token)
    last_seen["delivery"] = datetime.now(timezone.utc)

    if not id:
        # Nothing to correlate on — accept and drop, do not make AT retry.
        log.warning("Delivery report with no messageId — ignored")
        return {"status": "ignored", "reason": "no_message_id"}

    log.info(
        "Delivery report: id=%s status=%s reason=%s",
        id, status, failureReason or "-",
    )

    if status not in _TERMINAL_STATUSES:
        # Transient hop; record nothing so a later terminal report is not
        # overwritten by an earlier intermediate one.
        return {"status": "ignored", "reason": "non_terminal", "at_status": status}

    try:
        from floodsight.db.supabase_client import record_delivery_report

        matched = record_delivery_report(
            at_message_id  = id,
            status         = status,
            failure_reason = failureReason or None,
        )
    except RuntimeError as exc:
        # Supabase not configured — 503 is correct here: AT will retry, and
        # once configuration is fixed the report still lands.
        raise HTTPException(status_code=503, detail=str(exc)) from exc

    return {"status": "recorded", "matched": matched, "at_status": status}
