"""SMS launch: failures are visible, stages are respected, and STOP always works."""
import json
import sys
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from api.main import app
from floodsight.notifications import africastalking
from floodsight.notifications.africastalking import SmsRefused, refusals
from floodsight.notifications.messages import LANGUAGES, compose, is_gsm7
from scripts import dispatch_result

DB = "floodsight.db.supabase_client."
KOSOFE = {"lat": 6.602, "lon": 3.4}
AUTH = {"Authorization": "Bearer s"}


def answer(*codes, message="Sent to 1/1"):
    return {"SMSMessageData": {"Message": message, "Recipients": [
        {"statusCode": code, "status": status, "messageId": "ATX"} for code, status in codes]}}


@pytest.fixture
def provider(monkeypatch):
    """The real sender with a stand-in for the Africa's Talking library."""
    box = SimpleNamespace(reply=answer((101, "Success")), sent=[])
    sms = SimpleNamespace(send=lambda message, recipients, sender_id=None: box.sent.append((message, recipients)) or box.reply)
    monkeypatch.setitem(sys.modules, "africastalking", SimpleNamespace(initialize=lambda *a: None, SMS=sms))
    monkeypatch.setenv("AT_USERNAME", "sandbox")
    monkeypatch.setenv("AT_API_KEY", "test-only")
    return box


# --- a refusal is a failure ---------------------------------------------------

def test_refusals_are_read_from_the_answer():
    assert refusals(answer((100, "Processed"), (101, "Success"), (102, "Queued"))) == []
    assert refusals(answer((405, "InsufficientBalance"))) == ["InsufficientBalance"]
    assert refusals(answer(message="InvalidSenderId")) == ["InvalidSenderId"]
    assert refusals({}) == refusals(None) == []


def test_refused_message_is_an_error_but_part_of_a_batch_is_not(provider):
    provider.reply = answer((409, "DoNotDisturbRejection"))
    with pytest.raises(SmsRefused, match="DoNotDisturbRejection"):
        africastalking.send_sms("hello", ["+2341"])
    provider.reply = answer((101, "Success"), (406, "UserInBlacklist"))
    assert africastalking.send_sms("hello", ["+2341", "+2342"]) == provider.reply
    provider.reply = answer(message="InvalidSenderId")
    with pytest.raises(SmsRefused, match="InvalidSenderId"):
        africastalking.send_sms("hello", ["+2341", "+2342"])


# --- dispatch -----------------------------------------------------------------

@pytest.fixture
def dispatch(monkeypatch, provider):
    from api.data_provider import get_grid
    monkeypatch.setenv("DISPATCH_SECRET", "s")
    monkeypatch.setenv("ALERT_DISPATCH_ENABLED", "true")
    for name in ("ALERT_AUDIENCE", "APPROVED_TEST_PHONES", "SMS_LANGUAGES", "FLOODSIGHT_ENV"):
        monkeypatch.delenv(name, raising=False)
    levels = ["Watch"] * len(get_grid()[0])
    monkeypatch.setattr("api.routers.forecast.get_grid_alerts", lambda *a: {"alert_levels": levels, "coastal": None, "dam": None})
    monkeypatch.setattr("floodsight.forecast.rainfall_grid.fetch_rainfall_grid", lambda: {})
    people = [{"id": n, "phone": f"+234801234567{n}", "area_name": "home", **KOSOFE} for n in range(3)]
    released = []
    for name, value in {"get_active_subscribers": people, "already_alerted": False, "claim_alert": True,
                        "log_alert_sent": None, "log_dispatch_cells": 0, "get_recent_alert_levels": []}.items():
        monkeypatch.setattr(DB + name, lambda *a, value=value, **kw: value)
    monkeypatch.setattr(DB + "release_claim", lambda *a: released.append(a))

    def run():
        return TestClient(app).post("/alerts/dispatch", headers=AUTH).json()
    return SimpleNamespace(run=run, levels=levels, released=released, provider=provider)


def test_refused_alerts_are_counted_explained_and_retried(dispatch, monkeypatch):
    monkeypatch.setenv("FLOODSIGHT_ENV", "production")
    dispatch.provider.reply = answer((405, "InsufficientBalance"))
    result = dispatch.run()
    assert (result["dispatched"], result["errors"], result["failures"]) == (0, 3, {"InsufficientBalance": 3})
    assert len(dispatch.released) == 3
    assert "+234" not in json.dumps(result)


def test_unclear_failures_are_not_retried(dispatch, monkeypatch):
    """After a timeout the message may already be on its way."""
    monkeypatch.setenv("FLOODSIGHT_ENV", "production")
    monkeypatch.setattr("floodsight.notifications.africastalking.send_sms",
                        lambda **kw: (_ for _ in ()).throw(RuntimeError("timeout for +2348012345670")))
    result = dispatch.run()
    assert result["failures"] == {"RuntimeError": 3} and not dispatch.released
    assert "+234" not in json.dumps(result)


@pytest.mark.parametrize("audience,expected", [(None, 3), ("everyone", 3), ("Everyone ", 3), ("pilot", 1), ("pilots", 1), ("every one", 1)])
def test_pilot_stage_messages_only_pilot_phones(dispatch, monkeypatch, audience, expected):
    if audience is not None:
        monkeypatch.setenv("ALERT_AUDIENCE", audience)
    monkeypatch.setenv("APPROVED_TEST_PHONES", "0801 234 5671, not-a-number")
    result = dispatch.run()
    assert result["dispatched"] == expected == len(dispatch.provider.sent)
    assert result["skipped_not_in_pilot"] == 3 - expected
    if expected == 1:
        assert dispatch.provider.sent[0][1] == ["+2348012345671"] and result["audience"] == "pilot"


def test_pilot_with_no_phones_messages_nobody(dispatch, monkeypatch):
    monkeypatch.setenv("ALERT_AUDIENCE", "pilot")
    result = dispatch.run()
    assert result["dispatched"] == 0 and result["skipped_not_in_pilot"] == 3 and not dispatch.provider.sent


# --- the GitHub run goes red --------------------------------------------------

@pytest.mark.parametrize("sent,failed,code", [(0, 0, 0), (20, 0, 0), (19, 1, 0), (9, 1, 0), (8, 1, 1), (0, 1, 1), (0, 3, 1)])
def test_run_fails_when_people_are_not_reached(sent, failed, code):
    assert dispatch_result.review({"dispatched": sent, "errors": failed})[0] == code


def test_run_log_explains_without_personal_details(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(tmp_path / "summary"))
    answer_file = tmp_path / "answer.json"
    answer_file.write_text(json.dumps({"errors": 2, "failures": {"InsufficientBalance": 1, "bad +2348012345678": 1},
                                       "subscriber_detail": [{"area": "12 Private Street"}]}))
    assert dispatch_result.main(str(answer_file)) == 1
    shown = capsys.readouterr().out + (tmp_path / "summary").read_text()
    assert "Top up" in shown and "::error::" in shown
    assert "2348012345678" not in shown and "Private" not in shown
    assert dispatch_result.main(str(tmp_path / "missing.json")) == 1


def test_workflow_uses_the_check():
    from pathlib import Path
    text = (Path(__file__).parent.parent / ".github/workflows/alert_dispatch.yml").read_text()
    assert "scripts/dispatch_result.py /tmp/dispatch.json" in text


# --- STOP and START -----------------------------------------------------------

@pytest.fixture
def texting(monkeypatch, provider):
    monkeypatch.setenv("AT_WEBHOOK_TOKEN", "hook")
    monkeypatch.setenv("SMS_LANGUAGES", "en,pcm,yo")
    person = {"id": 1, "phone": "+2348012345678", "active": True, "language": "yo", **KOSOFE}
    monkeypatch.setattr(DB + "get_subscriber_by_phone", lambda p: dict(person) if p == person["phone"] else None)

    def switch(value):
        return lambda p: p == person["phone"] and (person.update(active=value) or True)
    monkeypatch.setattr(DB + "deactivate_subscriber", switch(False))
    monkeypatch.setattr(DB + "reactivate_subscriber", switch(True))

    def send(text, phone="08012345678"):
        return TestClient(app).post("/at/incoming?token=hook", data={"from": phone, "text": text, "id": "1"}).json()
    return SimpleNamespace(send=send, person=person, provider=provider)


def test_stop_ends_alerts_and_says_so_once(texting):
    assert texting.send("STOP") == {"status": "unsubscribed", "action": "stop", "confirmed": True}
    assert texting.person["active"] is False
    assert texting.provider.sent == [(compose("Stopped", None, "yo"), ["+2348012345678"])]
    assert texting.send("stop")["confirmed"] is False and len(texting.provider.sent) == 1
    assert texting.send("START")["confirmed"] is True and texting.person["active"] is True
    assert "Kosofe" in texting.provider.sent[1][0]
    assert texting.send("START")["confirmed"] is False


def test_stop_works_even_if_the_reply_or_lookup_fails(texting, monkeypatch):
    texting.provider.reply = answer((406, "UserInBlacklist"))
    assert texting.send("STOP")["status"] == "unsubscribed" and texting.person["active"] is False
    texting.person["active"] = True
    monkeypatch.setattr(DB + "get_subscriber_by_phone", lambda p: (_ for _ in ()).throw(ValueError("lookup")))
    assert texting.send("STOP")["status"] == "unsubscribed" and texting.person["active"] is False


def test_strangers_get_no_reply(texting):
    assert texting.send("STOP", "08099999999") == {"status": "not_found", "action": "stop", "confirmed": False}
    assert not texting.provider.sent


@pytest.mark.parametrize("text,kind", [
    ("Stop please", "stop"), ("STOP ALERTS", "stop"), ("Please stop", "stop"), ("Reply STOP to stop am", "stop"),
    ("Fi STOP ranse", "stop"), ("FloodSight STOP", "stop"), ("stop!!", "stop"), ('"STOP"', "stop"),
    ("rain don stop", "unknown"), ("the water has stopped", "unknown"), ("Water dey, e no gree stop", "unknown"),
    ("nonstop", "unknown"), ("flood", "flood"), ("start", "start"),
])
def test_requests_to_leave_are_recognised(text, kind):
    from api.routers.incoming import parse_inbound
    assert parse_inbound(text)[0] == kind


def test_goodbye_fits_one_sms_and_says_how_to_return(monkeypatch):
    monkeypatch.setenv("SMS_LANGUAGES", "en,pcm,yo")
    for language in LANGUAGES:
        text = compose("Stopped", None, language)
        assert len(text) <= 160 and is_gsm7(text) and "START" in text and "STOP " not in text


# --- sign-up limits -----------------------------------------------------------

def request(headers=None, host="10.0.0.1"):
    return SimpleNamespace(client=SimpleNamespace(host=host), headers=headers or {})


def test_limits_count_visitors_and_cannot_be_dodged(monkeypatch):
    from api.security import client_address
    monkeypatch.setenv("RENDER", "true")
    assert client_address(request({"cf-connecting-ip": "102.89.1.2", "x-forwarded-for": "1.1.1.1"})) == "102.89.1.2"
    assert client_address(request({"x-forwarded-for": "1.1.1.1"})) == "10.0.0.1"
    same = {client_address(request({"cf-connecting-ip": f"2001:db8:1:2::{n}"})) for n in range(1, 5)}
    assert same == {"2001:db8:1:2::/64"}
    monkeypatch.delenv("RENDER")
    assert client_address(request({"cf-connecting-ip": "102.89.1.2"})) == "10.0.0.1"


PERSON = {"phone": "08012345678", **KOSOFE, "consent": True}


def test_hourly_limit_protects_the_sms_bill(monkeypatch, provider):
    from api.routers import subscribe
    monkeypatch.setattr(subscribe, "_rate_check", lambda *a: None)
    monkeypatch.setattr(subscribe, "create_pending_subscription", lambda **kw: None)
    subscribe._signups.clear()
    monkeypatch.setenv("REQUIRE_OTP", "true")
    monkeypatch.setenv("SIGNUPS_PER_HOUR", "2")
    status = [TestClient(app).post("/subscribe", json=PERSON).status_code for _ in range(3)]
    subscribe._signups.clear()
    assert status == [200, 200, 503] and len(provider.sent) == 2


def test_do_not_disturb_is_explained(monkeypatch, provider):
    from api.routers import subscribe
    monkeypatch.setattr(subscribe, "_rate_check", lambda *a: None)
    monkeypatch.setattr(subscribe, "create_pending_subscription", lambda **kw: None)
    monkeypatch.setenv("REQUIRE_OTP", "true")
    provider.reply = answer((409, "DoNotDisturbRejection"))
    result = TestClient(app).post("/subscribe", json=PERSON)
    assert result.status_code == 422 and "ALLOW to 2442" in result.json()["detail"]
    provider.reply = answer((405, "InsufficientBalance"))
    result = TestClient(app).post("/subscribe", json=PERSON)
    assert result.status_code == 502 and "Balance" not in result.json()["detail"]


# --- the team briefing is not for residents -----------------------------------

def briefing(monkeypatch, team, subscribers):
    from scripts import send_morning_briefing as script
    for name, value in {"BRIEFING_DISPATCH_ENABLED": "true", "SUPABASE_URL": "https://invalid.test",
                        "SUPABASE_KEY": "test-only", "AT_RECIPIENTS": team}.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setattr("sys.argv", ["briefing"])
    sent = []
    for name, value in {"briefing_sent_today": False, "get_active_subscribers": subscribers, "claim_alert": True,
                        "log_briefing_sent": None, "today_lagos": "2026-12-26"}.items():
        monkeypatch.setattr(DB + name, lambda *a, value=value, **kw: value)
    monkeypatch.setattr(script, "fetch_summary", lambda *a: {
        "forecast": {"rain_24h_mm": 0, "rain_72h_mm": 0}, "alert_counts": {}, "highest_alert": "No Alert"})
    monkeypatch.setattr("floodsight.notifications.africastalking.send_sms", lambda message, people: sent.extend(people))
    script.main()
    return sent


def test_daily_briefing_goes_to_the_team_only(monkeypatch):
    people = [{"id": n, "phone": f"+234801234567{n}", "consent_at": "2026-12-01"} for n in range(3)]
    assert briefing(monkeypatch, "0801 234 5671,+2348099999999", people) == ["+2348012345671"]
    with pytest.raises(SystemExit) as stopped:
        briefing(monkeypatch, "", people)
    assert stopped.value.code == 1


# --- figures for operators ----------------------------------------------------

class FakeDatabase:
    """Enough of the Supabase client to page through rows, 1,000 at most per read."""
    def __init__(self, rows): self.rows = rows
    def table(self, *a): return self
    select = eq = gte = in_ = order = table
    def range(self, first, last):
        return SimpleNamespace(execute=lambda: SimpleNamespace(data=self.rows[first:min(last + 1, first + 1000)]))


def test_everyone_is_read_past_the_1000_row_limit(monkeypatch):
    from floodsight.db import supabase_client as db
    rows = [{"id": n, "consent_at": None if n == 5 else "x", "active": True, "subscriber_id": n} for n in range(2300)]
    monkeypatch.setattr(db, "_get_client", lambda: FakeDatabase(rows))
    assert len(db.get_active_subscribers()) == 2299
    assert len(db.get_recent_alert_levels(["2026-12-26"])) == 2300
    assert db.get_subscriber_stats()["active"] == 2300


def test_delivery_figures_are_measured_not_assumed(monkeypatch):
    from floodsight.db import supabase_client as db
    row = lambda day, status, at=None: {"event_date": day, "alert_level": "Watch", "at_status": status, "delivered_at": at}
    rows = [row("2026-12-02", "Success", "t"), row("2026-12-02", "Failed"), row("2026-12-02", "Sent"), row("2026-12-01", "Success")]
    monkeypatch.setattr(db, "_get_client", lambda: FakeDatabase(rows))
    first, second = db.get_alert_history()["dispatches"]
    assert (first["recipients"], first["delivered"], first["delivery_rate"]) == (3, 1, 0.3333)
    assert (second["recipients"], second["delivered"], second["delivery_rate"]) == (1, 0, None)


# --- test messages and the launch page ----------------------------------------

def test_real_wording_can_be_tried_on_one_phone(monkeypatch, provider):
    monkeypatch.setenv("DISPATCH_SECRET", "s")
    monkeypatch.setenv("FLOODSIGHT_ENV", "production")
    monkeypatch.setenv("APPROVED_TEST_PHONES", "08012345678")
    monkeypatch.setenv("SMS_LANGUAGES", "en,yo")
    post = lambda **kw: TestClient(app).post("/alerts/test-sms", params={"phone": "+2348012345678", **kw}, headers=AUTH)
    result = post(level="Warning", language="yo", area="Epe").json()
    assert result["message"] == provider.sent[0][0] == compose("Warning", "Epe", "yo", "night")
    assert post(language="pcm").status_code == 422
    assert post(phone="08099999999").status_code == 403


def test_launch_page_shows_steps_but_no_secrets(monkeypatch, texting):
    from api import launch
    from api.routers.incoming import last_seen
    last_seen.clear()
    launch._database = None
    working = {"subscribers.id", "alert_log.delivered_at"}

    class Client:
        def table(self, name): self.name = name; return self
        def select(self, column): self.column = column; return self
        def limit(self, n): return self
        def execute(self):
            if f"{self.name}.{self.column}" not in working:
                raise RuntimeError("missing")
    monkeypatch.setattr(DB + "_get_client", Client)
    monkeypatch.setenv("ALERT_AUDIENCE", "pilot")
    monkeypatch.setenv("APPROVED_TEST_PHONES", "08012345678")
    monkeypatch.setenv("RENDER", "true")
    page = TestClient(app).get("/launch-check", headers={"cf-connecting-ip": "102.89.1.2"}).text
    assert "[done]  Database update 06" in page and "[to do] Database update 08" in page
    assert "[done]  Alerts go to the pilot phones only" in page and "[done]  Sign-up limits" in page
    assert "[to do] SMS replies such as STOP reach FloodSight: none since" in page
    for private in ("hook", "test-only", "8012345678", "102.89"):
        assert private not in page
    texting.send("STOP")
    assert "[done]  SMS replies such as STOP reach FloodSight: last one" in TestClient(app).get("/launch-check").text
    launch._database = None
    last_seen.clear()


def test_quiet_day_sends_nothing(dispatch):
    dispatch.levels[:] = ["No Alert"] * len(dispatch.levels)
    result = dispatch.run()
    assert (result["dispatched"], result["errors"], result["skipped_no_alert"]) == (0, 0, 3)
