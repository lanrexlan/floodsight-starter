"""
SMS alert sender for FloodSight — Africa's Talking.

Africa's Talking has direct connections to MTN, Airtel, Glo, and 9mobile
and is ~10x cheaper than Twilio for Nigerian SMS delivery.

Environment variables required (set in Render dashboard):
    AT_USERNAME   — your Africa's Talking username (use 'sandbox' for testing)
    AT_API_KEY    — your Africa's Talking API key
    AT_SENDER_ID  — registered sender ID or short-code (optional; omit to use
                    the AT shared pool, e.g. "FloodSight")

If any required env var is missing, send_sms() raises RuntimeError.
All other exceptions (AT API errors) are propagated so dispatch.py can log
them and count failed sends.

The wording lives in floodsight/notifications/messages.py.
"""

from __future__ import annotations

import logging

from floodsight.notifications.messages import compose, is_gsm7  # noqa: F401 (is_gsm7 is used by callers)

log = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Africa's Talking sender
# ---------------------------------------------------------------------------

def send_otp(to_number: str, code: str) -> None:
    """
    Send a subscription confirmation code (REQUIRE_OTP flow).

    Kept intentionally terse: single GSM-7 segment, no links (links in an
    unexpected first-contact SMS look like phishing).
    """
    from floodsight.notifications.africastalking import send_sms as _at_send

    body = (
        f"FloodSight code: {code}. "
        "Enter it to confirm your flood alert subscription. "
        "Not you? Ignore this message."
    )
    _at_send(message=body, recipients=[to_number])
    log.info("OTP sent to %s", to_number)


def send_sms(
    to_number: str, alert_level: str, area_name: str | None = None,
    language: str = "en", when: str | None = None, cause: str = "rain",
) -> dict:
    """
    Send a flood alert SMS via Africa's Talking.

    Parameters
    ----------
    to_number   : E.164 recipient number, e.g. +2348012345678
    alert_level : "Watch", "Warning", or "All Clear"
    area_name   : human-readable location name (optional but recommended)
    language, when, cause : see messages.compose

    Returns
    -------
    dict
        The recipient record from the Africa's Talking response::

            {"statusCode": 101, "number": "+234...", "status": "Success",
             "cost": "NGN 2.2000", "messageId": "ATXid_..."}

        Returns ``{}`` if AT returns no recipient entry.

        This previously returned None, which meant the ``messageId`` was
        discarded at the call site. Without it there is no correlation key to
        match an inbound Africa's Talking delivery report back to the
        alert_log row, so delivery could never be confirmed — the dashboard
        could only ever report "submitted to gateway" as though it were
        "received by resident".

    Raises
    ------
    RuntimeError : missing environment variables or AT API error
    """
    from floodsight.notifications.africastalking import send_sms as _at_send

    body = compose(alert_level, area_name, language, when, cause)
    log.debug("SMS -> %s | %s | %d chars", to_number, alert_level, len(body))

    result = _at_send(message=body, recipients=[to_number])

    # AT response shape: {"SMSMessageData": {"Recipients": [{...}]}}
    recipient = (
        (result or {}).get("SMSMessageData", {}).get("Recipients") or [{}]
    )[0]

    log.info(
        "SMS sent via AT to=%s level=%s area=%s status=%s id=%s",
        to_number, alert_level, area_name,
        recipient.get("status"), recipient.get("messageId"),
    )
    return recipient
