"""
Africa's Talking notification sender — Phase 8.

Supports SMS (Phase 8). WhatsApp can be added in Phase 8.5 using
the same AT SDK's Airtime/Application service.

Required environment variables
--------------------------------
AT_USERNAME   Your Africa's Talking username (use 'sandbox' for testing)
AT_API_KEY    Your Africa's Talking API key
AT_SENDER_ID  Registered sender/short-code (optional; omit to use AT shared pool)
AT_RECIPIENTS Comma-separated E.164 phone numbers: +2348012345678,+2349012345678

Install dependency:
    pip install africastalking
"""

from __future__ import annotations

import logging
import os

log = logging.getLogger(__name__)


class SmsRefused(RuntimeError):
    """The provider answered but will not deliver, so trying again later is safe."""


def refusals(response: dict | None) -> list[str]:
    """Reasons the provider gave for each number it will not deliver to.

    Africa's Talking answers normally even when it refuses a number, for example
    "InsufficientBalance" or "DoNotDisturbRejection". Refusals have status codes
    from 400 up. If it refuses the whole request there are no recipients, only a
    message such as "InvalidSenderId".
    """
    data = (response or {}).get("SMSMessageData")
    if data is None:
        return []
    people = data.get("Recipients") or []
    if not people:
        return [str(data.get("Message") or "NoRecipientAccepted")]
    return [str(p.get("status") or p["statusCode"]) for p in people if int(p.get("statusCode") or 0) >= 400]


def send_sms(
    message: str,
    recipients: list[str],
    dry_run: bool = False,
) -> dict:
    """
    Send an SMS to one or more phone numbers via Africa's Talking.

    Parameters
    ----------
    message    : SMS body (keep ≤ 160 chars to stay in a single SMS segment).
    recipients : List of E.164 numbers, e.g. ["+2348012345678"].
    dry_run    : If True, prints the message and returns without calling AT.

    Returns the AT SDK response dict on success.
    Raises ValueError if env vars are missing.
    Raises RuntimeError if the AT API call fails, or SmsRefused if every number
    was refused.
    """
    username  = os.environ.get("AT_USERNAME", "").strip()
    api_key   = os.environ.get("AT_API_KEY",  "").strip()
    sender_id = os.environ.get("AT_SENDER_ID", "").strip() or None

    if not username:
        raise ValueError("AT_USERNAME environment variable is not set.")
    if not api_key:
        raise ValueError("AT_API_KEY environment variable is not set.")
    if not recipients:
        raise ValueError("No recipients provided.")

    if dry_run:
        log.info("[DRY RUN] Would send to %s:", recipients)
        log.info("[DRY RUN] Message (%d chars): %s", len(message), message)
        return {"status": "dry_run", "recipients": recipients, "message": message}

    try:
        import africastalking  # pip install africastalking
    except ImportError as exc:
        raise RuntimeError(
            "africastalking package is not installed. "
            "Run: pip install africastalking"
        ) from exc

    africastalking.initialize(username, api_key)
    sms = africastalking.SMS

    try:
        response = sms.send(message, recipients, sender_id=sender_id)
    except Exception as exc:
        raise RuntimeError(f"Africa's Talking API error: {exc}") from exc

    refused = refusals(response)
    if refused and (len(refused) >= len(recipients) or not response["SMSMessageData"].get("Recipients")):
        raise SmsRefused(", ".join(sorted(set(refused))))
    if refused:
        log.error("Africa's Talking refused %d of %d recipients: %s",
                  len(refused), len(recipients), ", ".join(sorted(set(refused))))
    log.info("AT SMS gateway accepted a batch for %d recipients", len(recipients) - len(refused))
    return response
