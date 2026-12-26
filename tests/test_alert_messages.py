"""Every resident SMS says where, when and one thing to do, in one message."""
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from api.main import app
from floodsight.config import AOI_LGAS
from floodsight.forecast.openmeteo import rain_peak
from floodsight.notifications import messages
from floodsight.notifications.messages import LANGUAGES, compose, is_gsm7, when_words

LAGOS = timezone(timedelta(hours=1))
STOP = {"en": "Reply STOP to opt out", "pcm": "Reply STOP to stop am", "yo": "Fi STOP ranse lati jade"}


@pytest.fixture
def all_languages(monkeypatch):
    monkeypatch.setenv("SMS_LANGUAGES", "en,pcm,yo")


@pytest.mark.parametrize("language", LANGUAGES)
def test_every_combination_fits_one_sms_and_keeps_its_parts(all_languages, monkeypatch, language):
    text = messages._TEXT[language]
    for asking in ("false", "true"):
        monkeypatch.setenv("SMS_REPLIES_ENABLED", asking)
        for lga in AOI_LGAS:
            for level in ("Watch", "Warning"):
                for cause in ("rain", "fallen", "sea", "river"):
                    for when in (None, *messages._WHEN[language]):
                        sms = compose(level, lga, language, when, cause)
                        assert len(sms) <= 160 and is_gsm7(sms), sms
                        assert lga in sms and text[f"do {level}"] in sms and sms.endswith(STOP[language])
                        assert "{" not in sms and "  " not in sms and " ." not in sms
                        if cause == "rain" and when:
                            assert messages._WHEN[language][when] in sms
            for level in ("All Clear", "Welcome"):
                sms = compose(level, lga, language)
                assert len(sms) <= 160 and is_gsm7(sms) and lga in sms and sms.endswith(STOP[language])


def test_translations_are_complete():
    for language in LANGUAGES:
        assert messages._TEXT[language].keys() == messages._TEXT["en"].keys()
        assert messages._WHEN[language].keys() == messages._WHEN["en"].keys()


def test_unapproved_languages_fall_back_to_english(monkeypatch):
    monkeypatch.delenv("SMS_LANGUAGES", raising=False)
    assert compose("Watch", "Ojo", "yo", "night") == compose("Watch", "Ojo", "en", "night")
    monkeypatch.setenv("SMS_LANGUAGES", "yo, fr")
    assert messages.approved_languages() == ["en", "yo"]
    assert "ikun omi" in compose("Watch", "Ojo", "yo", "night")


def test_warning_gives_the_emergency_number_when_it_fits():
    assert "112" in compose("Warning", "Kosofe", "en", "night")


@pytest.mark.parametrize("now,start,expected", [
    ("26T08:00", "26T08:30", "now"), ("26T08:00", "26T07:00", "now"),
    ("26T06:00", "26T10:00", "morning"), ("26T08:00", "26T15:00", "afternoon"),
    ("26T08:00", "26T19:00", "evening"), ("26T08:00", "26T23:00", "night"),
    ("26T20:00", "27T02:00", "night"), ("27T01:00", "27T04:00", "night"),       # after midnight is still tonight
    ("26T20:00", "27T08:00", "tomorrow morning"), ("27T01:00", "27T09:00", "tomorrow morning"),
    ("26T08:00", "28T02:00", "tomorrow night"), ("26T08:00", "28T08:00", None),  # too far ahead to name
])
def test_time_is_named_as_people_say_it(now, start, expected):
    at = lambda s: datetime.fromisoformat(f"2026-07-{s}:00").replace(tzinfo=LAGOS)
    assert when_words(at(start), at(now)) == expected
    assert when_words(at(start).astimezone(timezone.utc), at(now).astimezone(timezone.utc)) == expected


def test_rain_peak_finds_the_next_heavy_spell():
    dry = [0.0] * 24
    assert rain_peak(dry + [0.0] * 48, 24) is None
    assert rain_peak(dry + [0.5] * 48, 24) is None                       # drizzle has no clear start
    evening = [0.0] * 11 + [0.2, 6.0, 8.0, 4.0] + [0.0] * 33
    assert rain_peak(dry + evening, 24) == (12, 18.2)
    # Two similar storms: name the nearer one. A much bigger second one wins.
    assert rain_peak(dry + [0.0] * 5 + [17.0] + [0.0] * 24 + [18.0] + [0.0] * 17, 24)[0] == 5
    assert rain_peak(dry + [0.0] * 5 + [6.0] + [0.0] * 24 + [40.0] + [0.0] * 17, 24)[0] == 30
    assert rain_peak([50.0] * 24 + [0.0] * 48, 24) is None                # rain already down is not a forecast


def point(**kw):
    return {"observed_24h_mm": 0, "forecast_24h_mm": 0, "forecast_48h_mm": 0, "rain_starts_at": None, **kw}


@pytest.mark.parametrize("level,lga,coastal,dam,expected", [
    ("Watch", "Eti-Osa", {"advisory": True}, None, "sea"),
    ("Watch", "Ikeja", {"advisory": True}, None, "rain"),
    ("Watch", "Ojo", None, {"advisory": True}, "river"),
    ("Watch", "Eti-Osa", {"high_tide": True, "advisory": False}, None, "rain"),
    ("Warning", "Eti-Osa", {"advisory": True}, None, "rain"),  # rain alone was already a Watch
])
def test_message_names_the_real_cause(level, lga, coastal, dam, expected):
    from api.routers.dispatch import alert_details
    soon = (datetime.now(timezone.utc) + timedelta(hours=3)).isoformat()
    rainfall = {(6.45, 3.4): point(forecast_24h_mm=40, forecast_48h_mm=40, rain_starts_at=soon)}
    when, cause = alert_details(level, lga, 6.45, 3.4, {"coastal": coastal, "dam": dam}, rainfall)
    assert cause == expected and (when is not None) == (expected == "rain")


def test_rain_already_down_is_not_called_a_forecast():
    from api.routers.dispatch import alert_details
    soon = (datetime.now(timezone.utc) + timedelta(hours=3)).isoformat()
    fallen = {(6.5, 3.3): point(observed_24h_mm=40, forecast_24h_mm=6, forecast_48h_mm=8, rain_starts_at=soon)}
    both = {(6.5, 3.3): point(observed_24h_mm=60, forecast_24h_mm=45, forecast_48h_mm=50, rain_starts_at=soon)}
    assert alert_details("Watch", "Ikeja", 6.5, 3.3, {}, fallen) == (None, "fallen")
    assert alert_details("Watch", "Ikeja", 6.5, 3.3, {}, both)[1] == "rain"
    assert alert_details("Watch", "Ikeja", 6.5, 3.3, {}, {}) == (None, "rain")


def test_each_person_gets_the_forecast_nearest_to_them():
    from floodsight.forecast.rainfall_grid import nearest_forecast
    grid = {(6.45, 2.80): "Badagry", (6.60, 4.00): "Epe", (6.55, 3.40): "Ikeja"}
    assert nearest_forecast(grid, 6.58, 3.98) == "Epe" and nearest_forecast(grid, 6.42, 2.89) == "Badagry"


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr("api.routers.subscribe._rate_check", lambda *a: None)
    monkeypatch.delenv("REQUIRE_OTP", raising=False)
    return TestClient(app)


PERSON = {"phone": "08012345678", "lat": 6.584, "lon": 3.983, "area_name": "6.5840°N, 3.9830°E", "consent": True}


def test_sign_up_in_yoruba_welcomes_in_yoruba(client, monkeypatch, all_languages):
    saved, sent = {}, []
    monkeypatch.setattr("api.routers.subscribe.add_subscriber", lambda **kw: saved.update(kw) or kw)
    monkeypatch.setattr("floodsight.notifications.africastalking.send_sms", lambda message, recipients: sent.append(message))
    assert client.post("/subscribe", json={**PERSON, "language": "yo"}).status_code == 200
    assert saved["language"] == "yo"
    assert "Epe" in sent[0] and "ikun omi" in sent[0]  # the LGA, not raw coordinates


def test_language_is_refused_or_ignored_until_switched_on(client, monkeypatch):
    saved = {}
    monkeypatch.delenv("SMS_LANGUAGES", raising=False)
    monkeypatch.setattr("api.routers.subscribe.add_subscriber", lambda **kw: saved.update(kw) or kw)
    monkeypatch.setattr("floodsight.notifications.africastalking.send_sms", lambda **kw: None)
    assert client.post("/subscribe", json={**PERSON, "language": "yo"}).status_code == 422
    assert client.post("/subscribe", json={**PERSON, "language": "en"}).status_code == 200
    assert saved["language"] is None  # the column may not exist yet
    assert client.get("/product-status").json()["sms_languages"] == {"en": "English"}


def test_language_can_be_changed_by_text(monkeypatch, all_languages):
    monkeypatch.setenv("AT_WEBHOOK_TOKEN", "hook")
    changed = []
    monkeypatch.setattr("floodsight.db.supabase_client.set_subscriber_language", lambda *a: changed.append(a) or True)
    send = lambda text: TestClient(app).post("/at/incoming?token=hook", data={"from": "08012345678", "text": text, "id": "1"}).json()
    assert send("Yoruba.")["status"] == "language_set" and changed == [("+2348012345678", "yo")]
    monkeypatch.setenv("SMS_LANGUAGES", "en")
    assert send("PIDGIN")["reason"] == "language_not_available" and len(changed) == 1


@pytest.mark.parametrize("mode", ["development", "production"])
def test_dispatch_sends_each_person_their_place_time_and_language(monkeypatch, all_languages, mode):
    """Also guards against October 2026, when a missing import made every send fail."""
    from api.data_provider import get_grid, nearest_cell
    from floodsight.forecast.rainfall_grid import GRID_POINTS
    monkeypatch.setenv("DISPATCH_SECRET", "s")
    monkeypatch.setenv("ALERT_DISPATCH_ENABLED", "true")
    monkeypatch.setenv("FLOODSIGHT_ENV", mode)
    grid, _ = get_grid()
    levels = ["Watch"] * len(grid)
    levels[list(grid.cell_id).index(nearest_cell(6.602, 3.4).cell_id)] = "Warning"
    monkeypatch.setattr("api.routers.forecast.get_grid_alerts", lambda *a: {"alert_levels": levels, "coastal": None, "dam": None})
    soon = (datetime.now(timezone.utc) + timedelta(minutes=5)).isoformat()
    monkeypatch.setattr("floodsight.forecast.rainfall_grid.fetch_rainfall_grid",
                        lambda: {p: point(forecast_24h_mm=60, forecast_48h_mm=60, rain_starts_at=soon) for p in GRID_POINTS})
    db = "floodsight.db.supabase_client."
    people = [{"id": 1, "phone": "+2341", "lat": 6.602, "lon": 3.4, "area_name": "home", "language": "pcm"},
              {"id": 2, "phone": "+2342", "lat": 6.584, "lon": 3.983, "area_name": None}]
    for name, value in {"get_active_subscribers": people, "already_alerted": False, "claim_alert": True, "log_alert_sent": None,
                        "log_dispatch_cells": 0, "get_recent_alert_levels": []}.items():
        monkeypatch.setattr(db + name, lambda *a, value=value, **kw: value)
    sent = []
    monkeypatch.setattr("floodsight.notifications.africastalking.send_sms", lambda message, recipients: sent.append(message) or {})
    result = TestClient(app).post("/alerts/dispatch", headers={"Authorization": "Bearer s"}).json()
    assert result["dispatched"] == 2 and result["errors"] == 0
    assert sent == [compose("Warning", "Kosofe", "pcm", "now"), compose("Watch", "Epe", "en", "now")]


def test_all_clear_reaches_people_in_their_language(monkeypatch, all_languages):
    from api.data_provider import get_grid
    from floodsight.db.supabase_client import today_lagos
    monkeypatch.setenv("DISPATCH_SECRET", "s")
    monkeypatch.setenv("ALERT_DISPATCH_ENABLED", "true")
    monkeypatch.delenv("SMS_REPLIES_ENABLED", raising=False)
    quiet = ["No Alert"] * len(get_grid()[0])
    monkeypatch.setattr("api.routers.forecast.get_grid_alerts", lambda *a: {"alert_levels": quiet, "coastal": None, "dam": None})
    monkeypatch.setattr("floodsight.forecast.rainfall_grid.fetch_rainfall_grid", lambda: {})
    person = {"id": 1, "phone": "+2341", "lat": 6.602, "lon": 3.4, "area_name": "home", "language": "yo"}
    recent = [{"subscriber_id": 1, "alert_level": "Watch", "event_date": today_lagos()}]
    for name, value in {"get_active_subscribers": [person], "log_alert_sent": None, "get_recent_alert_levels": recent}.items():
        monkeypatch.setattr("floodsight.db.supabase_client." + name, lambda *a, value=value, **kw: value)
    sent = []
    monkeypatch.setattr("floodsight.notifications.africastalking.send_sms", lambda message, recipients: sent.append(message) or {})
    result = TestClient(app).post("/alerts/dispatch", headers={"Authorization": "Bearer s"}).json()
    assert result["all_clear_sent"] == 1 and sent == [compose("All Clear", "Kosofe", "yo")]
