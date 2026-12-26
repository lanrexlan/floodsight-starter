-- =============================================================================
-- FloodSight: the language each subscriber wants (English, Pidgin, Yoruba).
-- Run after 08_flood_reports.sql, BEFORE adding pcm or yo to SMS_LANGUAGES.
-- Safe to run again. If 07 is ever rerun, rerun 08 and 09 afterwards.
-- =============================================================================
ALTER TABLE subscribers ADD COLUMN IF NOT EXISTS language TEXT NOT NULL DEFAULT 'en';
ALTER TABLE subscribers DROP CONSTRAINT IF EXISTS subscribers_language_check;
ALTER TABLE subscribers ADD CONSTRAINT subscribers_language_check CHECK (language IN ('en', 'pcm', 'yo'));

-- Same one-step code check as 07, and it now keeps the chosen language.
CREATE OR REPLACE FUNCTION consume_pending_subscription(p_phone TEXT, p_hash TEXT)
RETURNS JSONB LANGUAGE plpgsql SECURITY DEFINER SET search_path=public AS $$
DECLARE p pending_subscriptions; saved subscribers;
BEGIN
    SELECT * INTO p FROM pending_subscriptions WHERE phone=p_phone FOR UPDATE;
    IF NOT FOUND THEN RETURN jsonb_build_object('status','not_found'); END IF;
    IF p.expires_at < now() THEN
        DELETE FROM pending_subscriptions WHERE phone=p_phone;
        RETURN jsonb_build_object('status','expired');
    END IF;
    IF p.attempts >= 5 THEN RETURN jsonb_build_object('status','limited'); END IF;
    IF p.code_hash <> p_hash THEN
        UPDATE pending_subscriptions SET attempts=attempts+1 WHERE phone=p_phone;
        RETURN jsonb_build_object('status','wrong');
    END IF;
    INSERT INTO subscribers(phone,lat,lon,name,area_name,risk_class,consent_at,active,language)
    VALUES(p_phone, (p.payload->>'lat')::double precision, (p.payload->>'lon')::double precision,
           p.payload->>'name', p.payload->>'area_name', p.payload->>'risk_class', now(), true,
           coalesce(p.payload->>'language', 'en'))
    ON CONFLICT(phone) DO UPDATE SET lat=excluded.lat,lon=excluded.lon,name=excluded.name,
       area_name=excluded.area_name,risk_class=excluded.risk_class,consent_at=excluded.consent_at,active=true,
       language=coalesce(p.payload->>'language', subscribers.language)
    RETURNING * INTO saved;
    DELETE FROM pending_subscriptions WHERE phone=p_phone;
    RETURN jsonb_build_object('status','confirmed','subscriber',row_to_json(saved));
END; $$;
REVOKE EXECUTE ON FUNCTION consume_pending_subscription(TEXT,TEXT) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION consume_pending_subscription(TEXT,TEXT) TO service_role;
