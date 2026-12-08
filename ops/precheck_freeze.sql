-- 冻结前预检（S05）：在试运行库执行，任一结果非 0 即暂停窗口并判 No-Go。
-- 执行：psql "$CLAW_TRIAL_DB_URL" -v ON_ERROR_STOP=1 -f ops/precheck_freeze.sql

\echo '== 1. 超过 60 秒的长事务（期望 0）'
select count(*) as long_transactions
from pg_stat_activity
where state <> 'idle' and now() - xact_start > interval '60 seconds';

\echo '== 2. 连接使用率（期望 < 70%）'
select round(count(*) * 100.0 / current_setting('max_connections')::int, 2) as connection_percent
from pg_stat_activity where datname is not null;

\echo '== 3. 锁等待会话（期望 0）'
select count(*) as lock_waiters from pg_stat_activity where wait_event_type = 'Lock';

\echo '== 4. 关键表行数（应与基线一致）'
select 'members' as table_name, count(*) from members
union all select 'registrations', count(*) from registrations
union all select 'opportunities', count(*) from opportunities
union all select 'kb_documents', count(*) from kb_documents;

\echo '== 5. 增量窗口内待迁移行数（应与迁移日志 rows 一致）'
select 'members' as table_name, count(*) from members where updated_at > '2026-12-08T03:00:00+08:00'
union all select 'registrations', count(*) from registrations where updated_at > '2026-12-08T03:00:00+08:00'
union all select 'opportunities', count(*) from opportunities where updated_at > '2026-12-08T03:00:00+08:00';
