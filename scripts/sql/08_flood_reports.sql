-- =============================================================================
-- FloodSight: flood reports from residents (map button and SMS reply).
-- Run after 07_release_hardening.sql, BEFORE setting FLOOD_REPORTS_ENABLED=true.
-- Safe to run again. If 07 is ever rerun, rerun this file afterwards.
--
-- Kept apart from `verifications` on purpose: those come from trusted partners
-- and feed recalibration. These are unchecked.
-- No name, phone number, IP address or exact position is stored. reporter_key is
-- a one-way keyed code; lat/lon is the centre of the 200 m map square.
-- =============================================================================
CREATE TABLE IF NOT EXISTS flood_reports (
    id           BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    created_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    event_date   DATE NOT NULL,
    cell_id      TEXT NOT NULL,
    lat          DOUBLE PRECISION NOT NULL,
    lon          DOUBLE PRECISION NOT NULL,
    lga_name     TEXT,
    flooded      BOOLEAN NOT NULL,
    depth_m      DOUBLE PRECISION CHECK (depth_m BETWEEN 0 AND 5),
    source       TEXT NOT NULL CHECK (source IN ('map', 'sms')),
    alert_level  TEXT CHECK (alert_level IN ('No Alert', 'Watch', 'Warning')),
    reporter_key TEXT NOT NULL,
    message_id   TEXT UNIQUE   -- SMS provider's id, so a repeated callback is stored once
);
CREATE INDEX IF NOT EXISTS flood_reports_event_date_idx ON flood_reports (event_date);
CREATE INDEX IF NOT EXISTS flood_reports_reporter_idx ON flood_reports (reporter_key, created_at);
ALTER TABLE flood_reports ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON flood_reports FROM PUBLIC, anon, authenticated;
GRANT ALL ON flood_reports TO service_role;

-- Check the limits and store in one step, so simultaneous requests cannot slip past.
CREATE OR REPLACE FUNCTION add_flood_report(
    p_event_date DATE, p_cell_id TEXT, p_lat DOUBLE PRECISION, p_lon DOUBLE PRECISION,
    p_lga_name TEXT, p_flooded BOOLEAN, p_depth_m DOUBLE PRECISION, p_source TEXT,
    p_alert_level TEXT, p_reporter_key TEXT, p_message_id TEXT
) RETURNS TEXT LANGUAGE plpgsql SECURITY DEFINER SET search_path = public AS $$
DECLARE inserted_rows INTEGER;
BEGIN
    PERFORM pg_advisory_xact_lock(72419832);
    IF p_message_id IS NOT NULL AND EXISTS (SELECT 1 FROM flood_reports WHERE message_id = p_message_id) THEN
        RETURN 'duplicate';
    END IF;
    IF (SELECT count(*) FROM flood_reports
        WHERE reporter_key = p_reporter_key AND created_at > now() - interval '1 day') >= 6 THEN
        RETURN 'limited';
    END IF;
    -- The browser code can be reset, so also cap the total.
    IF p_source = 'map' AND (SELECT count(*) FROM flood_reports
        WHERE source = 'map' AND created_at > now() - interval '1 hour') >= 1000 THEN
        RETURN 'busy';
    END IF;
    INSERT INTO flood_reports (event_date, cell_id, lat, lon, lga_name, flooded, depth_m,
                               source, alert_level, reporter_key, message_id)
    VALUES (p_event_date, p_cell_id, p_lat, p_lon, p_lga_name, p_flooded, p_depth_m,
            p_source, p_alert_level, p_reporter_key, p_message_id);
    GET DIAGNOSTICS inserted_rows = ROW_COUNT;
    RETURN CASE WHEN inserted_rows = 1 THEN 'stored' ELSE 'failed' END;
END; $$;
REVOKE EXECUTE ON FUNCTION add_flood_report(DATE,TEXT,DOUBLE PRECISION,DOUBLE PRECISION,TEXT,BOOLEAN,DOUBLE PRECISION,TEXT,TEXT,TEXT,TEXT)
    FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION add_flood_report(DATE,TEXT,DOUBLE PRECISION,DOUBLE PRECISION,TEXT,BOOLEAN,DOUBLE PRECISION,TEXT,TEXT,TEXT,TEXT)
    TO service_role;

-- Same daily clean-up as 07, plus flood reports.
CREATE OR REPLACE FUNCTION cleanup_personal_data() RETURNS VOID
LANGUAGE plpgsql SECURITY DEFINER SET search_path=public AS $$
BEGIN
    DELETE FROM pending_subscriptions WHERE expires_at < now();
    DELETE FROM subscription_attempts WHERE starts_at < now() - interval '1 day';
    DELETE FROM subscribers WHERE NOT active AND deactivated_at < now() - interval '30 days';
    DELETE FROM prediction_log WHERE ts < now() - interval '90 days';
    DELETE FROM verifications WHERE ts < now() - interval '24 months';
    DELETE FROM flood_reports WHERE created_at < now() - interval '24 months';
    DELETE FROM alert_log WHERE sent_at < now() - interval '24 months';
    DELETE FROM dispatch_cells WHERE created_at < now() - interval '24 months';
    DELETE FROM alert_claims WHERE reserved_at < now() - interval '24 months';
END; $$;
REVOKE EXECUTE ON FUNCTION cleanup_personal_data() FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION cleanup_personal_data() TO service_role;
