-- 0002_retention_helper.sql
-- Helper SQL function for scheduled 30-day run_events cleanup (e.g., via pg_cron or cron script).

create or replace function prune_expired_run_events(retention_days integer default 30)
returns integer
language plpgsql
as $$
declare
    deleted_count integer;
begin
    delete from run_events
    where created_at < now() - (retention_days * interval '1 day');
    get diagnostics deleted_count = row_count;
    return deleted_count;
end;
$$;
