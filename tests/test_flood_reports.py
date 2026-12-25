"""Resident flood reports: reading replies, privacy, limits and scoring."""
import pytest
from fastapi.testclient import TestClient

from api.main import app
from floodsight import reports

PLACE = {"lat": 6.52, "lon": 3.37}
CODE = "a1b2c3d4e5f60718"


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setenv("FLOOD_REPORTS_ENABLED", "true")
    monkeypatch.setenv("DISPATCH_SECRET", "test-dispatch-secret")
    monkeypatch.setenv("AT_WEBHOOK_TOKEN", "hook")
    return TestClient(app)


@pytest.fixture
def saved(monkeypatch):
    rows = []
    monkeypatch.setattr("floodsight.db.supabase_client.add_flood_report",
                        lambda row: rows.append(row) or "stored")
    return rows


@pytest.mark.parametrize("text,expected", [
    ("FLOOD", (True, None)), ("Yes", (True, None)), ("flooded o", (True, None)),
    ("E don flood", (True, None)), ("Water dey everywhere", (True, None)), ("water don enter house", (True, None)),
    ("ìkún omi", (True, None)), ("Omi ti kún", (True, None)), ("There is flooding here", (True, None)),
    ("FLOOD knee", (True, 0.5)), ("flooded to my waist", (True, 1.0)), ("FLOOD 0.5", (True, 0.5)),
    ("flooded, about 50 cm", (True, 0.5)), ("FLOODED 3 days now", (True, None)), ("FLOOD 12", (True, None)),
    ("DRY", (False, None)), ("No", (False, None)), ("no flood here", (False, None)), ("Not flooded.", (False, None)),
    ("Flood no dey", (False, None)), ("water no dey o", (False, None)), ("E no flood", (False, None)),
    ("Kò sí ìkún omi", (False, None)),
])
def test_reads_clear_answers(text, expected):
    assert reports.parse_report(text) == expected


@pytest.mark.parametrize("text", [
    "", "hello", "Is there flood?", "flood?", "no wahala", "Flood no reach us but water plenty",
    "flooded but not my street", "no light since the flood", "NOW", "what is this",
])
def test_unclear_answers_are_dropped_not_guessed(text):
    assert reports.parse_report(text) is None


def test_map_report_keeps_the_square_not_the_exact_place(client, saved):
    body = {**PLACE, "flooded": True, "depth": "knee", "browser_code": CODE}
    assert client.post("/reports", json=body).status_code == 201
    row = saved[0]
    assert (row["p_flooded"], row["p_depth_m"], row["p_source"]) == (True, 0.5, "map")
    assert (row["p_lat"], row["p_lon"]) != (PLACE["lat"], PLACE["lon"])
    assert abs(row["p_lat"] - PLACE["lat"]) < 0.002 and abs(row["p_lon"] - PLACE["lon"]) < 0.002
    assert row["p_lga_name"] and CODE not in str(row)


@pytest.mark.parametrize("change", [
    {"lat": 9.0}, {"flooded": None}, {"depth": "deep"}, {"browser_code": "x"}, {"note": "extra"},
])
def test_bad_reports_are_refused(client, saved, change):
    body = {**PLACE, "flooded": True, "browser_code": CODE, **change}
    assert client.post("/reports", json=body).status_code == 422
    assert not saved


@pytest.mark.parametrize("outcome,status", [("limited", 429), ("busy", 503), ("failed", 503)])
def test_only_a_stored_report_is_called_saved(client, monkeypatch, outcome, status):
    monkeypatch.setattr("floodsight.db.supabase_client.add_flood_report", lambda row: outcome)
    response = client.post("/reports", json={**PLACE, "flooded": False, "browser_code": CODE})
    assert response.status_code == status


def test_closed_until_switched_on(client, saved, monkeypatch):
    monkeypatch.delenv("FLOOD_REPORTS_ENABLED")
    assert client.post("/reports", json={**PLACE, "flooded": True, "browser_code": CODE}).status_code == 503
    assert client.get("/product-status").json()["flood_reports_enabled"] is False
    assert not saved


@pytest.fixture
def subscriber(monkeypatch):
    phone = "+2348012345678"
    monkeypatch.setattr("floodsight.db.supabase_client.get_subscriber_by_phone",
                        lambda p: {"id": "s1", "phone": phone, **PLACE} if p == phone else None)
    monkeypatch.setattr("floodsight.db.supabase_client.get_recent_alert_levels", lambda dates: [])
    monkeypatch.setattr("floodsight.db.supabase_client.today_lagos", lambda: "2026-07-10")
    return phone


def text_in(client, phone, text):
    return client.post("/at/incoming?token=hook", data={"from": phone, "text": text, "id": "ATX1"}).json()


def test_sms_report_never_stores_the_phone_number_or_message(client, saved, subscriber):
    assert text_in(client, subscriber, "flood knee")["status"] == "report_stored"
    row = saved[0]
    assert (row["p_flooded"], row["p_depth_m"], row["p_source"], row["p_message_id"]) == (True, 0.5, "sms", "ATX1")
    assert "8012345678" not in str(row) and "knee" not in str(row)
    assert row["p_reporter_key"] == reports.reporter_key("sms", subscriber)


def test_unknown_senders_and_unclear_texts_store_nothing(client, saved, subscriber):
    assert text_in(client, "+2348099999999", "FLOOD")["reason"] == "unknown_sender"
    assert text_in(client, subscriber, "is there flood?")["status"] == "ignored"
    assert not saved


@pytest.mark.parametrize("history,expected", [
    ([], "2026-07-10"),
    ([("2026-07-10", "Watch")], "2026-07-10"),
    ([("2026-07-10", "All Clear"), ("YESTERDAY", "Watch")], "YESTERDAY"),
    ([("2026-07-10", "All Clear"), ("2026-07-10", "Warning"), ("YESTERDAY", "Watch")], "2026-07-10"),
    ([("YESTERDAY", "Watch")], "2026-07-10"),
])
def test_reply_to_the_all_clear_is_about_the_alert_day(monkeypatch, history, expected):
    from datetime import datetime, timedelta
    from api.routers.incoming import _report_date
    from floodsight.db.supabase_client import LAGOS_TZ
    today = datetime.now(LAGOS_TZ).strftime("%Y-%m-%d")
    yesterday = (datetime.now(LAGOS_TZ) - timedelta(days=1)).strftime("%Y-%m-%d")
    real = {"2026-07-10": today, "YESTERDAY": yesterday}
    monkeypatch.setattr("floodsight.db.supabase_client.get_recent_alert_levels", lambda dates: [
        {"subscriber_id": "s1", "event_date": real[d], "alert_level": level} for d, level in history])
    assert _report_date("s1") == real[expected]


def test_reporter_code_needs_the_secret_and_differs_by_channel(monkeypatch):
    monkeypatch.setenv("DISPATCH_SECRET", "one")
    first = reports.reporter_key("sms", "+2348012345678")
    assert first != reports.reporter_key("map", "+2348012345678")
    monkeypatch.setenv("DISPATCH_SECRET", "two")
    assert first != reports.reporter_key("sms", "+2348012345678")
    monkeypatch.delenv("DISPATCH_SECRET")
    with pytest.raises(RuntimeError):
        reports.reporter_key("sms", "+2348012345678")


def report(who, cell, flooded, alert=None, day="2026-07-10"):
    return {"event_date": day, "cell_id": cell, "reporter_key": who, "flooded": flooded, "alert_level": alert}


def test_score_counts_each_place_once_a_day():
    rows = [
        report("a", "1", True), report("a", "1", False), report("b", "1", True),   # flooded; dispatched Watch
        report("a", "2", False, "Watch"),                                          # false alarm
        report("a", "3", True, "No Alert"),                                        # missed flood
        report("a", "4", False, "No Alert"),                                       # rightly quiet
        report("a", "5", True, "Watch"), report("b", "5", False, "Watch"),         # people disagree
        report("a", "6", True),                                                    # alert not known
        report("a", "1", True, "No Alert", day="2026-07-11"),                      # another day, missed
    ]
    dispatched = [{"event_date": "2026-07-10", "cell_id": "1", "alert_level": "Watch"}]
    assert reports.score(rows, dispatched) == {
        "places": 7, "alert_and_flood": 1, "alert_no_flood": 1, "flood_no_alert": 2,
        "no_alert_no_flood": 1, "people_disagree": 1, "alert_unknown": 1}


def test_operator_list_needs_sign_in_and_hides_reporter_codes(client, monkeypatch):
    rows = [{**report("secret-code", "1", True, "Watch"), "created_at": "x", "lga_name": "Kosofe",
             "lat": 6.5, "lon": 3.3, "depth_m": None, "source": "map"}]
    monkeypatch.setattr("floodsight.db.supabase_client.get_flood_reports", lambda since: rows)
    monkeypatch.setattr("floodsight.db.supabase_client.get_dispatch_for_cells", lambda since, cells: [])
    monkeypatch.setenv("OPERATOR_SECRET", "a-long-operator-secret")
    assert client.get("/reports").status_code == 401
    response = client.get("/reports", headers={"Authorization": "Bearer a-long-operator-secret"})
    assert response.json()["compared_with_alerts"]["alert_and_flood"] == 1
    assert "secret-code" not in response.text


def test_report_notes_the_alert_on_show_without_a_new_forecast():
    from api.routers import forecast
    forecast._remember_levels(["7"], ["Watch"])
    assert forecast.recent_level("7") == "Watch"
    assert forecast.recent_level("7", max_age_s=-1) is None and forecast.recent_level("8") is None


def test_all_clear_asks_only_when_replies_can_arrive(monkeypatch):
    from floodsight.notifications.sms import _build_message, is_gsm7
    monkeypatch.delenv("SMS_REPLIES_ENABLED", raising=False)
    assert "FLOOD or DRY" not in _build_message("All Clear", "Kosofe")
    monkeypatch.setenv("SMS_REPLIES_ENABLED", "true")
    for area in ("Kosofe", "Lagos Mainland", "Amuwo-Odofin"):
        message = _build_message("All Clear", area)
        assert "Reply FLOOD or DRY" in message and message.endswith("Reply STOP to opt out")
        assert len(message) <= 160 and is_gsm7(message)
    assert "FLOOD or DRY" not in _build_message("Warning", "Kosofe")


def test_erasure_reaches_sms_reports(monkeypatch):
    from floodsight.db import supabase_client as db
    monkeypatch.setenv("FLOOD_REPORTS_ENABLED", "true")
    monkeypatch.setenv("DISPATCH_SECRET", "s")
    calls = []

    class Table:
        def __init__(self, name): self.name = name
        def delete(self): return self
        def eq(self, column, value): calls.append((self.name, column, value)); return self
        def in_(self, column, value): calls.append((self.name, column, value)); return self
        def execute(self): return self

    monkeypatch.setattr(db, "_get_client", lambda: type("C", (), {"table": staticmethod(Table)}))
    phone = "+2348012345678"
    db.erase_subscriber(phone)
    assert ("verifications", "reporter", [phone, f"sms:{phone}"]) in calls
    assert ("flood_reports", "reporter_key", reports.reporter_key("sms", phone)) in calls
