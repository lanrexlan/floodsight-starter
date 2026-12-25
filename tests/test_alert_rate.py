"""The false-alarm measurement must describe the live rule, on honest data."""
import json
import re
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pandas as pd
import pytest

from scripts import download_daily_rainfall as download
from scripts.measure_alert_rate import OPTIONS, live_levels, option_levels, rain_windows, score

ROOT = Path(__file__).resolve().parent.parent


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
def rain():
    days = pd.date_range("2020-05-01", periods=60)
    frame = pd.DataFrame(0.0, index=days, columns=[f"{a}_{b}" for a, b in download.POINTS])
    frame.iloc[10:20] = 9.0      # steady rain: 27 mm every three days
    frame.iloc[30] = 13.0        # 39 mm over three days
    frame.iloc[31:33] = 13.0
    frame.iloc[50, 0] = 90.0     # one violent storm at one point
    return rain_windows(frame)


def test_steady_rain_no_longer_alerts_but_heavier_rain_does(rain):
    levels = live_levels(rain)
    assert levels["2020-05-15"] == "No Alert"
    assert levels["2020-06-02"] == "Watch"
    assert levels["2020-06-20"] == "Warning"


def test_reported_option_is_the_live_rule(rain):
    """The figures published for the chosen option must describe what runs."""
    real = rain_windows(pd.read_csv(ROOT / "data/validation/daily_rainfall.csv", index_col="date", parse_dates=True))
    assert (live_levels(real) == option_levels(real, *OPTIONS["balanced (chosen)"])).all()


def test_score_counts_floods_and_reports(rain):
    alert = live_levels(rain) != "No Alert"
    result = score(alert, ["2020-06-20"], pd.Series([5, 1], index=pd.to_datetime(["2020-06-20", "2020-05-15"])))
    assert result["documented_floods"] == "1 of 1"
    assert result["share_of_big_reported_flood_days"] == 1.0


def test_every_live_caller_shares_the_past_flood_rule():
    """The past-flood test once used an input no live caller passed."""
    for name in ("forecast", "alerts", "health"):
        source = (ROOT / "api" / "routers" / f"{name}.py").read_text(encoding="utf-8")
        assert "compute_alert_level" in source and "month=" not in source  # live = current month
    replay = (ROOT / "api" / "routers" / "validate.py").read_text(encoding="utf-8")
    call = replay[replay.index("level = compute_alert_level("):][:200]
    assert "month=" in call and "antecedent" not in call


def test_dashboard_starts_on_the_rainy_season_rule():
    from floodsight import config
    script = (ROOT / "dashboard" / "app.js").read_text(encoding="utf-8")
    for name, value in {"WARNING_24H": config.RAIN_WARNING_24H_MM, "WARNING_72H": config.RAIN_WARNING_72H_MM,
                        "WATCH_HIGH_24H": config.RAIN_WATCH_RAINY_24H_MM, "WATCH_HIGH_72H": config.RAIN_WATCH_RAINY_72H_MM}.items():
        assert re.search(rf"{name}:\s+{value},", script)
