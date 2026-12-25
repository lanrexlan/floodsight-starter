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
    # Matches the live service on 25 December 2026.
    assert (body["summary"]["total_events"], body["summary"]["correct"], body["summary"]["detected"]) == (18, 3, 14)
