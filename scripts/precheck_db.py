"""冻结前数据库预检：长事务、连接使用率、复制延迟、活动会话与关键表规模。"""

import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from scripts._common import db, env, iso, mask_url, write_json  # noqa: E402
from sqlalchemy import text  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--db", default="trial", choices=["trial", "prod", "admin"])
    parser.add_argument("--long-tx-seconds", type=int, default=60)
    parser.add_argument("--out", default="evidence/precheck-db.json")
    args = parser.parse_args()
    url = env({"trial": "CLAW_TRIAL_DB_URL", "prod": "CLAW_PROD_DB_URL", "admin": "CLAW_ADMIN_DB_URL"}[args.db])

    checks = []
    with db(url) as conn:
        long_tx = conn.execute(text(
            "select count(*) from pg_stat_activity where state <> 'idle' and now() - xact_start > make_interval(secs => :s)"
        ), {"s": args.long_tx_seconds}).scalar()
        checks.append({"id": "long_transactions", "value": int(long_tx), "threshold": 0, "ok": int(long_tx) == 0})

        active = conn.execute(text("select count(*) from pg_stat_activity where state = 'active'")).scalar()
        total = conn.execute(text("select count(*) from pg_stat_activity where datname is not null")).scalar()
        max_conn = conn.execute(text("select setting::int from pg_settings where name = 'max_connections'")).scalar()
        ratio = round(total / max_conn, 4)
        checks.append({"id": "connection_ratio", "value": ratio, "threshold": 0.7, "ok": ratio < 0.7,
                       "detail": f"active={active} total={total} max={max_conn}"})

        replica = conn.execute(text("select count(*) from pg_stat_replication")).scalar()
        lag = conn.execute(text(
            "select coalesce(max(extract(epoch from replay_lag)), 0) from pg_stat_replication"
        )).scalar()
        checks.append({"id": "replication_lag_seconds", "value": float(lag or 0), "threshold": 5, "ok": float(lag or 0) <= 5,
                       "detail": f"replicas={replica}"})

        waiting = conn.execute(text("select count(*) from pg_stat_activity where wait_event_type = 'Lock'")).scalar()
        checks.append({"id": "lock_waits", "value": int(waiting), "threshold": 0, "ok": int(waiting) == 0})

        sizes = {}
        for table in ("members", "registrations", "opportunities"):
            sizes[table] = int(conn.execute(text(f"select count(*) from {table}")).scalar())
        checks.append({"id": "table_counts", "value": sizes, "threshold": 0, "ok": all(v > 0 for v in sizes.values())})

        version = conn.execute(text("show server_version")).scalar()

    payload = {
        "database": mask_url(url),
        "server_version": version,
        "checked_at": iso(__import__("datetime").datetime.now().astimezone()),
        "checks": checks,
        "result": "PASS" if all(c["ok"] for c in checks) else "FAIL",
    }
    write_json(args.out, payload)
    for check in checks:
        print(f"[{'PASS' if check['ok'] else 'FAIL'}] {check['id']}: {check['value']} (threshold {check['threshold']})")
    print(f"result={payload['result']} server={version}")
    return 0 if payload["result"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
