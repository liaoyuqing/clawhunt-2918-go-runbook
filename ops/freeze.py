"""冻结写入开关：对指定环境置冻结旗标（带 TTL），并实测探针写接口返回 423。"""

import argparse
import json
import os
import sys

import httpx
import redis

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from scripts._common import env, iso, now_local, probe_headers, write_json  # noqa: E402
from ops.audit_util import write_audit  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--on", action="store_true")
    parser.add_argument("--off", action="store_true")
    parser.add_argument("--env", default="trial", choices=["trial", "prod"])
    parser.add_argument("--ttl", type=int, default=3600)
    parser.add_argument("--actor", default="dba.ops")
    parser.add_argument("--base-url", default=None)
    parser.add_argument("--out", default="evidence/freeze.json")
    args = parser.parse_args()
    if args.on == args.off:
        raise SystemExit("use exactly one of --on / --off")

    base = args.base_url or (env("CLAW_TRIAL_URL") if args.env == "trial" else env("CLAW_PROD_URL"))
    db_url = env("CLAW_TRIAL_DB_URL" if args.env == "trial" else "CLAW_PROD_DB_URL")
    key = f"claw:freeze:{args.env}"
    client = redis.Redis.from_url(env("CLAW_REDIS_URL", "redis://redis:6379/0"), decode_responses=True)
    action = f"freeze_on_{args.env}" if args.on else f"freeze_off_{args.env}"
    if args.on:
        client.set(key, json.dumps({"actor": args.actor, "at": iso(now_local())}, ensure_ascii=False), ex=args.ttl)
    else:
        client.delete(key)
    write_audit(db_url, args.actor, action, {"env": args.env, "ttl": args.ttl, "key": key})

    base = base.rstrip("/")
    with httpx.Client(timeout=10.0) as http:
        write_response = http.post(f"{base}/api/v1/internal/probe-write", json={}, headers=probe_headers())
        health = http.get(f"{base}/healthz")

    wanted = 423 if args.on else 201
    payload = {
        "action": action, "env": args.env, "ttl": args.ttl, "key": key,
        "write_status": write_response.status_code, "wanted_status": wanted,
        "health_status": health.status_code, "health_ok": health.status_code == 200,
        "at": iso(now_local()),
        "result": "PASS" if write_response.status_code == wanted and health.status_code == 200 else "FAIL",
    }
    write_json(args.out, payload)
    print(f"write_status={write_response.status_code} wanted={wanted} health={health.status_code} result={payload['result']}")
    return 0 if payload["result"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
