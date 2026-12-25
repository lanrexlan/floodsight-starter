"""The lab website must be able to read the API and embed the public map."""
import pytest
from fastapi.testclient import TestClient

from api.main import app
from api.routers import validate

SITE = "https://www.rankineinnovationlab.com"


@pytest.fixture
def client():
    return TestClient(app)


@pytest.mark.parametrize("origin", [SITE, "https://rankineinnovationlab.com"])
def test_website_origin_is_allowed(client, origin):
    result = client.get("/health", headers={"Origin": origin})
    assert result.headers["access-control-allow-origin"] == origin


def test_other_origins_are_not_allowed(client):
    result = client.get("/health", headers={"Origin": "https://example.com"})
    assert "access-control-allow-origin" not in result.headers


def test_only_public_map_can_be_embedded(client):
    def policy(path):
        return client.get(path).headers["content-security-policy"].split("frame-ancestors")[1]
    assert SITE in policy("/dashboard/")
    assert SITE not in policy("/dashboard/health/")
    assert SITE not in policy("/health")


def test_track_record_needs_no_network(client, monkeypatch):
    def forbidden(*args, **kwargs):
        raise AssertionError("Packaged inputs must be used")
    monkeypatch.setattr(validate, "_cached_results", None)
    monkeypatch.setattr(validate, "_fetch_inputs", forbidden)
    body = client.get("/validate/events").json()
    assert {e["id"] for e in body["events"]} == {e["id"] for e in validate.FLOOD_EVENTS}
    # 11, not the earlier 14: the test now replays the rule people receive (ALERT_THRESHOLDS.md).
    assert (body["summary"]["total_events"], body["summary"]["correct"], body["summary"]["detected"]) == (18, 4, 11)


@pytest.mark.parametrize("path", ["/subscribers/stats", "/alerts/history"])
def test_operator_figures_need_the_operator_secret(client, monkeypatch, path):
    reads = []
    for name in ("get_subscriber_stats", "get_alert_history"):
        monkeypatch.setattr(f"api.routers.subscribe.{name}", lambda **kw: reads.append(1) or {"ok": True})
    monkeypatch.setenv("DISPATCH_SECRET", "dispatch-secret-value")

    def status(token=None):
        return client.get(path, headers={"Authorization": f"Bearer {token}"} if token else {}).status_code

    monkeypatch.delenv("OPERATOR_SECRET", raising=False)
    assert status("dispatch-secret-value") == 503
    monkeypatch.setenv("OPERATOR_SECRET", "short")
    assert status("short") == 503
    monkeypatch.setenv("OPERATOR_SECRET", "a-long-operator-secret")
    assert [status(), status("wrong"), status("dispatch-secret-value")] == [401, 401, 401]
    assert not reads
    assert status("a-long-operator-secret") == 200


def test_operator_secret_cannot_send_alerts(client, monkeypatch):
    monkeypatch.setenv("DISPATCH_SECRET", "dispatch-secret-value")
    monkeypatch.setenv("OPERATOR_SECRET", "a-long-operator-secret")
    result = client.post("/alerts/dispatch", headers={"Authorization": "Bearer a-long-operator-secret"})
    assert result.status_code == 401
