"""The false-alarm measurement must describe the live rule, on honest data."""
import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pandas as pd
import pytest

from scripts import download_daily_rainfall as download
from scripts.measure_alert_rate import live_levels, near_events, rain_windows, score


def test_points_match_the_past_flood_test():
    from api.routers.validate import VALIDATION_POINTS
    assert download.POINTS == VALIDATION_POINTS


def test_download_leaves_missing_readings_blank(tmp_path):
    class Fake(BaseHTTPRequestHandler):
        def do_GET(self):
            body = json.dumps({"properties": {"parameter": {"PRECTOTCORR": {
                "20110101": 4.5, "20110102": -999.0}}}}).encode()
            self.send_response(200)
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Fake)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    out = tmp_path / "rain.csv"
    download.main(api=f"http://127.0.0.1:{server.server_port}", out=out)
    server.shutdown()

    daily = pd.read_csv(out, index_col="date", parse_dates=True)
    assert daily.loc["2011-01-01"].eq(4.5).all()
    assert daily.loc["2011-01-02"].isna().all()
    assert "6.55_3.4" in daily.columns


@pytest.fixture
def daily():
    days = pd.date_range("2020-01-01", periods=120)
    frame = pd.DataFrame(0.0, index=days, columns=[f"{a}_{b}" for a, b in download.POINTS])
    frame.iloc[40:80] = 9.0       # steady drizzle: 27 mm every three days
    frame.iloc[100, 0] = 90.0     # one violent storm at one point
    return frame


def test_windows_match_the_past_flood_definitions(daily):
    rain = rain_windows(daily)
    assert rain.r24.iloc[-20] == 90 and rain.r72.iloc[-18] == 90
    assert rain.r30[daily.index[41]] == 9  # excludes the day itself


def test_live_rule_fires_on_steady_drizzle_and_warns_on_a_storm(daily):
    levels = live_levels(rain_windows(daily))
    assert levels[daily.index[70]] == "Watch"
    assert levels[daily.index[100]] == "Warning"
    assert levels[daily.index[35]] == "No Alert"


def test_score_counts_quiet_days_separately(daily):
    alert = live_levels(rain_windows(daily)) != "No Alert"
    result = score(alert, [str(daily.index[100].date())])
    assert result["floods_flagged"] == result["floods"] == 1
    assert near_events(daily.index, [daily.index[100]]).sum() == 3
