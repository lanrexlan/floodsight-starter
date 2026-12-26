-- =============================================================================
-- FloodSight: delete old personal data every night, as the privacy policy promises.
-- Run after 07, 08 and 09. Safe to run again.
--
-- The FIRST RUN deletes subscribers who left more than 30 days ago, and logs older
-- than their limits (07 and 08 list them). Back up the database first.
-- =============================================================================
CREATE EXTENSION IF NOT EXISTS pg_cron;

-- An older optional job switched people off after a year without a flood alert. A
-- quiet year is not a request to leave, so remove that job if it was ever added.
SELECT cron.unschedule(jobid) FROM cron.job WHERE command ILIKE '%deactivate_stale_subscribers%';

SELECT cron.schedule('floodsight-retention', '0 2 * * *', $$SELECT cleanup_personal_data();$$);

-- Should show one row: floodsight-retention | 0 2 * * * | true
SELECT jobname, schedule, active FROM cron.job;
