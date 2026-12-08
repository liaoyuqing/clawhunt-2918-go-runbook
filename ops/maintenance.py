"""维护页开关：写 Redis 旗标并落审计，随后用匿名与探针两种身份实测隔离是否生效。"""

import argparse
import json
import os
import sys

import httpx
import redis

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from scripts._common import env, iso, now_local, probe_headers, write_json  # noqa: E402
from ops.audit_util import write_audit  # noqa: E402

KEY = "claw:maintenance"


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--on", action="store_true")
    parser.add_argument("--off", action="store_true")
    parser.add_argument("--reason", default="版本切换窗口维护")
    parser.add_argument("--actor", default="release.mgr")
    parser.add_argument("--base-url", default=os.environ.get("CLAW_GATEWAY_URL"))
    parser.add_argument("--out", default="evidence/maintenance.json")
    args = parser.parse_args()
    if args.on == args.off:
        raise SystemExit("use exactly one of --on / --off")

    client = redis.Redis.from_url(env("CLAW_REDIS_URL", "redis://redis:6379/0"), decode_responses=True)
    action = "maintenance_on" if args.on else "maintenance_off"
    if args.on:
        client.set(KEY, json.dumps({"reason": args.reason, "actor": args.actor, "at": iso(now_local())}, ensure_ascii=False))
    else:
        client.delete(KEY)

    write_audit(env("CLAW_TRIAL_DB_URL"), args.actor, action, {"reason": args.reason, "key": KEY})

    checks = []
    base = args.base_url.rstrip("/")
    with httpx.Client(timeout=10.0) as http:
        page = http.get(f"{base}/")
        checks.append({"check": "anonymous_page", "code": page.status_code,
                       "ok": (page.status_code == 503 and "维护" in page.text) if args.on else page.status_code == 200})
        probe = http.get(f"{base}/api/v1/internal/stats", headers=probe_headers())
        checks.append({"check": "probe_api", "code": probe.status_code, "ok": probe.status_code == 200})

    payload = {"action": action, "reason": args.reason, "actor": args.actor,
               "at": iso(now_local()), "checks": checks,
               "result": "PASS" if all(c["ok"] for c in checks) else "FAIL"}
    write_json(args.out, payload)
    for check in checks:
        print(f"[{'PASS' if check['ok'] else 'FAIL'}] {check['check']} code={check['code']}")
    print(f"action={action} result={payload['result']}")
    return 0 if payload["result"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
