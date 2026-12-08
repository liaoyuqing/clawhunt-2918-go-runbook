"""部署自检：健康检查、版本标签、维护页隔离、探针写接口、Alembic 版本与库存量。"""

import argparse
import os
import sys

import httpx
from sqlalchemy import text

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from scripts._common import db, env, iso, probe_headers, write_json  # noqa: E402

EXPECTED_HEAD = "0003_switch_events"


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base-url", default=os.environ.get("CLAW_GATEWAY_URL"))
    parser.add_argument("--expected-tag", default="v1.0.0")
    parser.add_argument("--allow-frozen", action="store_true")
    parser.add_argument("--out", default="evidence/postdeploy.json")
    args = parser.parse_args()
    if not args.base_url:
        raise SystemExit("missing --base-url or CLAW_GATEWAY_URL")

    base = args.base_url.rstrip("/")
    checks = []

    def record(name, ok, detail, code=None):
        checks.append({"check": name, "status": "PASS" if ok else "FAIL", "http_code": code, "detail": detail})
        print(f"[{'PASS' if ok else 'FAIL'}] {name}: {detail}")

    with httpx.Client(timeout=15.0) as client:
        health = client.get(f"{base}/healthz")
        body = health.json() if health.headers.get("content-type", "").startswith("application/json") else {}
        record("healthz", health.status_code == 200 and body.get("status") == "ok",
               f"status={health.status_code} body={body}", health.status_code)
        record("build_tag", body.get("tag") == args.expected_tag,
               f"tag={body.get('tag')} expected={args.expected_tag} role={body.get('role')}")

        anonymous = client.get(f"{base}/")
        record("maintenance_page", anonymous.status_code == 503 and "维护" in anonymous.text,
               f"status={anonymous.status_code} body={anonymous.text[:40]!r}", anonymous.status_code)

        anonymous_write = client.post(f"{base}/api/v1/events/x/registrations", json={"seat_count": 1})
        record("maintenance_api_isolated", anonymous_write.status_code in (503, 401, 403),
               f"status={anonymous_write.status_code}", anonymous_write.status_code)

        fixtures = client.get(f"{base}/api/v1/internal/fixtures", headers=probe_headers())
        fixture_body = fixtures.json() if fixtures.status_code == 200 else {}
        record("fixtures", fixtures.status_code == 200 and bool(fixture_body.get("member_id")),
               f"status={fixtures.status_code} member={fixture_body.get('member_id')}", fixtures.status_code)

        probe_write = client.post(f"{base}/api/v1/internal/probe-write", json={}, headers=probe_headers())
        wanted = (201, 423) if args.allow_frozen else (201,)
        record("probe_write", probe_write.status_code in wanted,
               f"status={probe_write.status_code} wanted={wanted}", probe_write.status_code)

        stats = client.get(f"{base}/api/v1/internal/stats", headers=probe_headers())
        stats_body = stats.json() if stats.status_code == 200 else {}
        counts = stats_body.get("counts", {})
        record("counts", stats.status_code == 200 and counts.get("members", 0) > 0,
               f"status={stats.status_code} members={counts.get('members')}", stats.status_code)

    with db(env("CLAW_PROD_DB_URL")) as conn:
        revision = conn.execute(text("select version_num from alembic_version")).scalar()
        record("alembic_revision", revision is not None and revision.startswith("0003"),
               f"revision={revision} head={EXPECTED_HEAD}")
        tables = conn.execute(text(
            "select count(*) from information_schema.tables where table_schema='public' and table_name in "
            "('feature_flags','switch_events')")).scalar()
        record("schema_objects", int(tables) == 2, f"new_tables_present={tables}")

    payload = {
        "base_url": base,
        "checked_at": iso(__import__("datetime").datetime.now().astimezone()),
        "expected_tag": args.expected_tag,
        "checks": checks,
        "result": "PASS" if all(c["status"] == "PASS" for c in checks) else "FAIL",
    }
    write_json(args.out, payload)
    print(f"result={payload['result']} passed={sum(1 for c in checks if c['status']=='PASS')}/{len(checks)}")
    return 0 if payload["result"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
