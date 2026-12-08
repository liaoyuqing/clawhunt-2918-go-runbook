"""切换前基线快照：记录 P95、5xx、队列积压、连接使用率、漏斗成功率，作为 G2/G3 阈值对照。"""

import argparse
import json
import os
import sys
import time

import httpx

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from scripts._common import db, env, iso, p95, probe_headers, write_json  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base-url", default=os.environ.get("CLAW_GATEWAY_URL"))
    parser.add_argument("--rounds", type=int, default=5)
    parser.add_argument("--out", default="evidence/baseline.json")
    args = parser.parse_args()
    if not args.base_url:
        raise SystemExit("missing --base-url or CLAW_GATEWAY_URL")

    import redis

    base = args.base_url.rstrip("/")
    password = env("CLAW_SEED_PASSWORD")
    redis_client = redis.Redis.from_url(env("CLAW_REDIS_URL", "redis://redis:6379/0"), decode_responses=True)
    answers = {"login": 0, "member": 0, "search": 0, "stats": 0}
    latencies, codes = [], []
    fixtures = None

    with httpx.Client(timeout=15.0) as client, db(env("CLAW_TRIAL_DB_URL")) as conn:
        from sqlalchemy import text

        token = None
        for _ in range(max(1, args.rounds)):
            started = time.perf_counter()
            response = client.post(f"{base}/api/v1/auth/login",
                                   json={"login_name": "smoke.qa", "password": password},
                                   headers=probe_headers())
            latencies.append(round((time.perf_counter() - started) * 1000, 1))
            codes.append(response.status_code)
            if response.status_code == 200:
                token = response.json()["token"]
                answers["login"] += 1
            if fixtures is None:
                fixtures = client.get(f"{base}/api/v1/internal/fixtures", headers=probe_headers()).json()

            started = time.perf_counter()
            response = client.get(f"{base}/api/v1/members/{fixtures['member_id']}",
                                  headers={**probe_headers(), "Authorization": f"Bearer {token}"})
            latencies.append(round((time.perf_counter() - started) * 1000, 1))
            codes.append(response.status_code)
            answers["member"] += 1 if response.status_code == 200 else 0

            started = time.perf_counter()
            response = client.get(f"{base}/api/v1/knowledge/search?q=%E4%BC%9A%E5%91%98&limit=5",
                                  headers={**probe_headers(), "Authorization": f"Bearer {token}"})
            latencies.append(round((time.perf_counter() - started) * 1000, 1))
            codes.append(response.status_code)
            answers["search"] += 1 if response.status_code == 200 else 0

            started = time.perf_counter()
            response = client.get(f"{base}/api/v1/internal/stats", headers=probe_headers())
            latencies.append(round((time.perf_counter() - started) * 1000, 1))
            codes.append(response.status_code)
            answers["stats"] += 1 if response.status_code == 200 else 0

        connections = conn.execute(text("select count(*) from pg_stat_activity where datname = current_database()")).scalar()
        settings = {row[0]: row[1] for row in conn.execute(text("select name, setting from pg_settings where name in ('max_connections', 'shared_buffers')")).all()}

    rounds = max(1, args.rounds)
    total = rounds * 4
    five_xx = sum(1 for code in codes if code >= 500)
    payload = {
        "base_url": base,
        "captured_at": iso(__import__("datetime").datetime.now().astimezone()),
        "rounds": rounds,
        "requests": total,
        "p95_ms": p95(latencies),
        "http_5xx": five_xx,
        "p95_threshold_ms": 800,
        "queue_backlog": int(redis_client.llen("claw:queue:backlog")),
        "queue_backlog_threshold": 500,
        "db_connections": int(connections),
        "db_max_connections": int(settings.get("max_connections", 100)),
        "db_connection_ratio": round(connections / int(settings.get("max_connections", 100)), 4),
        "funnel": {key: {"success": value, "rate": round(value / rounds, 4)} for key, value in answers.items()},
        "http_codes": sorted(set(codes)),
    }
    write_json(args.out, payload)
    print(json.dumps({k: payload[k] for k in ("requests", "p95_ms", "http_5xx", "queue_backlog", "db_connection_ratio")}, ensure_ascii=False))
    return 0 if five_xx == 0 and payload["p95_ms"] <= 800 else 5


if __name__ == "__main__":
    raise SystemExit(main())
