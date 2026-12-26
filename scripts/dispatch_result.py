"""Read the answer from /alerts/dispatch, and fail the run if people were not reached.

Until this existed, a dispatch where every message failed still showed a green
tick: the failures were counted in the answer and nobody read it. A failed run
makes GitHub email the repository owner.

Prints totals and reasons only. Never prints areas, people or phone numbers: the
logs of a public repository are public.
"""
from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path

ALLOWED_FAILURES = 0.10  # one switched-off or blocked phone in a crowd is normal

ADVICE = {
    "InsufficientBalance": "Top up the Africa's Talking account.",
    "InvalidSenderId": "Check AT_SENDER_ID in Render, or remove it.",
    "DoNotDisturbRejection": "These people have Do Not Disturb on. See SMS_LAUNCH.md.",
    "UserInBlacklist": "These people opted out with Africa's Talking itself.",
    "OutsideTheMap": "These subscribers registered a place outside the map.",
}


def review(result: dict) -> tuple[int, list[str]]:
    """(exit code, lines to print)"""
    sent = int(result.get("dispatched", 0)) + int(result.get("all_clear_sent", 0))
    failed = int(result.get("errors", 0))
    lines = [
        f"Highest alert: {result.get('highest_alert', 'unknown')}",
        f"Audience: {result.get('audience', 'unknown')}",
        f"Subscribers considered: {result.get('subscribers', 0)}",
        f"Messages sent: {sent}",
        f"Messages failed: {failed}",
    ]
    for reason, count in sorted((result.get("failures") or {}).items(), key=lambda item: -item[1]):
        # Reasons come from the provider, so strip anything that could be a number.
        name = re.sub(r"\+?\d{6,}", "(number)", str(reason))[:80]
        lines.append(f"  {count} x {name}. {ADVICE.get(name, '')}".rstrip())
    too_many = failed > ALLOWED_FAILURES * (sent + failed)
    return int(too_many), lines


def main(path: str) -> int:
    try:
        result = json.loads(Path(path).read_text(encoding="utf-8"))
        code, lines = review(result)
    except Exception as exc:
        print(f"::error::Could not read the dispatch answer ({type(exc).__name__}). Check the Render logs.")
        return 1
    print("\n".join(lines))
    summary = os.getenv("GITHUB_STEP_SUMMARY")
    if summary:
        with Path(summary).open("a", encoding="utf-8") as stream:
            stream.write("### FloodSight dispatch\n\n" + "\n".join(f"- {line.strip()}" for line in lines) + "\n")
    if code:
        print("::error::More than 1 in 10 messages failed. People may not have been warned.")
    elif int(result.get("errors", 0)):
        print("::warning::Some messages failed. See the reasons above.")
    return code


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1]))
