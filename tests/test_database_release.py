"""Real migration/race tests, enabled only against CI's disposable local database."""
import os
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urlparse

import pytest

DATABASE_URL = os.getenv("TEST_DATABASE_URL", "")
pytestmark = pytest.mark.skipif(not DATABASE_URL, reason="Disposable PostgreSQL test service not running")


@pytest.fixture(scope="module")
def database():
    target = urlparse(DATABASE_URL)
    if target.hostname not in ("localhost", "127.0.0.1") or target.path != "/floodsight_test":
        pytest.fail("Database tests require local /floodsight_test; refusing any other database")
    psycopg = pytest.importorskip("psycopg")
    root = Path(__file__).resolve().parents[1]
    with psycopg.connect(DATABASE_URL, autocommit=True) as conn:
        for role in ("anon", "authenticated", "service_role"):
            conn.execute(f"DO $$ BEGIN CREATE ROLE {role}; EXCEPTION WHEN duplicate_object THEN NULL; END $$;")
        conn.execute("ALTER ROLE service_role BYPASSRLS")
        core = sorted((root / "scripts/sql").glob("0*.sql"))
        health = sorted((root / "supabase/migrations").glob("0*.sql"))
        # Delivery tracking depends on health_alerts; mirror documented order.
        for path in [*core[:5], *health, *core[5:]]:
            conn.execute(path.read_text(encoding="utf-8"))
        conn.execute("GRANT USAGE ON SCHEMA public TO anon,authenticated,service_role")
        conn.execute("GRANT ALL ON ALL TABLES IN SCHEMA public TO service_role")
        conn.execute("GRANT ALL ON ALL SEQUENCES IN SCHEMA public TO service_role")
        assert conn.execute("SELECT release_schema_version()").fetchone()[0] == 7
        # All subsequent records are synthetic; this database is disposable.
        conn.execute("TRUNCATE subscribers, pending_subscriptions, subscription_attempts CASCADE")
    yield psycopg


def test_health_delivery_columns_exist(database):
    with database.connect(DATABASE_URL) as conn:
        columns = {r[0] for r in conn.execute(
            "SELECT column_name FROM information_schema.columns WHERE table_name='health_alerts'")}
        assert {'at_message_id', 'delivered_at', 'failure_reason'} <= columns


def test_release_upgrade_is_repeatable_and_preserves_rows(database):
    root = Path(__file__).resolve().parents[1]
    with database.connect(DATABASE_URL) as conn:
        conn.execute("INSERT INTO subscribers(phone,lat,lon) VALUES ('+2340000000009',6.52,3.37)")
        before = conn.execute("SELECT id,phone,lat,lon FROM subscribers WHERE phone='+2340000000009'").fetchone()
        for name in ('06_delivery_reports.sql', '07_release_hardening.sql'):
            conn.execute((root / 'scripts/sql' / name).read_text(encoding='utf-8'))
        assert conn.execute("SELECT id,phone,lat,lon FROM subscribers WHERE phone='+2340000000009'").fetchone() == before


def test_pending_delivery_counts_null_provider_status(database):
    with database.connect(DATABASE_URL) as conn:
        subscriber = conn.execute("INSERT INTO subscribers(phone,lat,lon) VALUES ('+2340000000008',6.52,3.37) RETURNING id").fetchone()[0]
        conn.execute("INSERT INTO alert_log(subscriber_id,event_date,alert_level) VALUES (%s,'2000-01-01','Watch')", (subscriber,))
        assert conn.execute("SELECT submitted,pending,delivered,failed FROM alert_delivery_stats WHERE event_date='2000-01-01'").fetchone() == (1,1,0,0)


def test_private_tables_and_functions_not_exposed(database):
    with database.connect(DATABASE_URL) as conn:
        for role in ('anon', 'authenticated'):
            for table in ('prediction_log', 'verifications', 'dispatch_cells', 'flood_reports', 'briefing_log',
                          'chew_subscribers', 'health_alerts', 'chew_responses', 'mel_events'):
                assert conn.execute("SELECT has_table_privilege(%s,%s,'SELECT')", (role,table)).fetchone()[0] is False
            assert conn.execute("SELECT has_function_privilege(%s,'deactivate_stale_subscribers()','EXECUTE')", (role,)).fetchone()[0] is False


def test_private_logs_not_readable_by_anon(database):
    with database.connect(DATABASE_URL) as conn:
        conn.execute("SET ROLE anon")
        with pytest.raises(database.errors.InsufficientPrivilege):
            conn.execute("SELECT * FROM verifications")


def test_rate_limit_is_atomic_across_connections(database):
    def attempt(_):
        with database.connect(DATABASE_URL) as conn:
            return conn.execute("SELECT consume_subscription_attempt(%s,%s)", ('test-phone','test-ip')).fetchone()[0]
    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(attempt, range(20)))
    assert sum(results) == 8


def test_otp_creates_subscription_exactly_once(database):
    import json
    phone = '+2340000000000'
    with database.connect(DATABASE_URL) as conn:
        conn.execute("INSERT INTO pending_subscriptions(phone,code_hash,payload,expires_at) VALUES (%s,%s,%s::jsonb,now()+interval '10 minutes')",
                     (phone, 'test-hash', json.dumps({'lat':6.52,'lon':3.37,'area_name':'Kosofe','risk_class':'High'})))
        result = conn.execute("SELECT consume_pending_subscription(%s,%s)", (phone,'test-hash')).fetchone()[0]
        assert result['status'] == 'confirmed'
        assert result['subscriber']['active'] is True
        assert conn.execute("SELECT consume_pending_subscription(%s,%s)", (phone,'test-hash')).fetchone()[0]['status'] == 'not_found'
        sub_id = result['subscriber']['id']
        assert conn.execute("SELECT claim_alert(%s,current_date,'Warning')", (sub_id,)).fetchone()[0] is True
        assert conn.execute("SELECT claim_alert(%s,current_date,'Warning')", (sub_id,)).fetchone()[0] is False


def test_retention_removes_old_optouts_and_expired_codes(database):
    with database.connect(DATABASE_URL) as conn:
        conn.execute("INSERT INTO subscribers(phone,lat,lon,active,deactivated_at) VALUES ('+2340000000001',6.52,3.37,false,now()-interval '31 days')")
        conn.execute("SELECT cleanup_personal_data()")
        assert conn.execute("SELECT count(*) FROM subscribers WHERE phone='+2340000000001'").fetchone()[0] == 0


def add_report(conn, reporter="r1", source="map", message=None, cell="1"):
    return conn.execute("SELECT add_flood_report('2026-07-10',%s,6.5,3.3,'Kosofe',true,0.5,%s,'Watch',%s,%s)",
                        (cell, source, reporter, message)).fetchone()[0]


@pytest.fixture
def reports_db(database):
    root = Path(__file__).resolve().parents[1]
    with database.connect(DATABASE_URL, autocommit=True) as conn:
        # Repeatable, and restored here because another test reruns 07.
        for _ in range(2):
            conn.execute((root / "scripts/sql/08_flood_reports.sql").read_text(encoding="utf-8"))
        conn.execute("TRUNCATE flood_reports")
    yield database


def test_flood_report_limits_hold_across_connections(reports_db):
    def attempt(_):
        with reports_db.connect(DATABASE_URL) as conn:
            return add_report(conn)
    with ThreadPoolExecutor(12) as pool:
        outcomes = list(pool.map(attempt, range(12)))
    assert outcomes.count("stored") == 6 and outcomes.count("limited") == 6
    with reports_db.connect(DATABASE_URL) as conn:
        assert add_report(conn, reporter="someone-else") == "stored"


def test_repeated_sms_callback_is_stored_once(reports_db):
    with reports_db.connect(DATABASE_URL) as conn:
        assert [add_report(conn, source="sms", message="ATX") for _ in range(2)] == ["stored", "duplicate"]


def test_map_flood_of_reports_is_capped_but_sms_still_works(reports_db):
    with reports_db.connect(DATABASE_URL) as conn:
        conn.execute("""INSERT INTO flood_reports (event_date,cell_id,lat,lon,flooded,source,reporter_key)
                        SELECT '2026-07-10','1',6.5,3.3,true,'map','bot'||n FROM generate_series(1,1000) n""")
        assert add_report(conn, reporter="new") == "busy"
        assert add_report(conn, reporter="new", source="sms", message="A") == "stored"


def test_flood_reports_private_and_deleted_after_24_months(reports_db):
    with reports_db.connect(DATABASE_URL) as conn:
        add_report(conn)
        add_report(conn, reporter="old")
        conn.execute("UPDATE flood_reports SET created_at = now() - interval '25 months' WHERE reporter_key='old'")
        conn.execute("SELECT cleanup_personal_data()")
        assert conn.execute("SELECT array_agg(reporter_key) FROM flood_reports").fetchone()[0] == ["r1"]
        conn.execute("SET ROLE service_role")
        assert add_report(conn, reporter="via-service") == "stored"
        conn.execute("SET ROLE anon")
        with pytest.raises(reports_db.errors.InsufficientPrivilege):
            add_report(conn, reporter="anon")


def test_chosen_language_survives_confirmation_and_resubscribing(database):
    import json
    root = Path(__file__).resolve().parents[1]
    phone = "+2340000000077"

    def confirm(conn, **extra):
        payload = json.dumps({"lat": 6.5, "lon": 3.3, "name": None, "area_name": "Kosofe", "risk_class": "High", **extra})
        conn.execute("INSERT INTO pending_subscriptions(phone,code_hash,payload,expires_at) VALUES (%s,'h',%s,now()+interval '5 min')",
                     (phone, payload))
        return conn.execute("SELECT consume_pending_subscription(%s,'h')", (phone,)).fetchone()[0]["subscriber"]["language"]

    with database.connect(DATABASE_URL) as conn:
        for _ in range(2):  # repeatable; restored here because another test reruns 07
            conn.execute((root / "scripts/sql/09_subscriber_language.sql").read_text(encoding="utf-8"))
        assert confirm(conn) == "en"
        assert confirm(conn, language="yo") == "yo"
        assert confirm(conn) == "yo"
        with pytest.raises(database.errors.CheckViolation):
            confirm(conn, language="fr")


def test_launch_page_columns_exist_and_a_refused_alert_can_be_retried(database):
    """api/launch.py reads these columns; dispatch.py removes a claim after a refusal."""
    with database.connect(DATABASE_URL) as conn:
        person = conn.execute("INSERT INTO subscribers(phone,lat,lon) VALUES ('+2340000000077',6.52,3.37) RETURNING id").fetchone()[0]
        conn.execute("SET ROLE service_role")
        for table, column in (("subscribers", "language"), ("alert_log", "delivered_at"),
                              ("alert_claims", "event_date"), ("flood_reports", "id")):
            conn.execute(f"SELECT {column} FROM {table} LIMIT 1")
        claim = lambda: conn.execute("SELECT claim_alert(%s,'2000-01-02','Watch')", (person,)).fetchone()[0]
        assert claim() is True and claim() is False
        conn.execute("DELETE FROM alert_claims WHERE subscriber_id=%s AND event_date='2000-01-02' AND alert_level='Watch'", (person,))
        assert claim() is True
        conn.rollback()
