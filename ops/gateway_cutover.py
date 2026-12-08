"""网关切换：把路由权重整体指向目标环境，并用实测上游响应确认切换生效。"""

import argparse
import json
import os
import sys

import httpx
import redis

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from scripts._common import env, iso, now_local, probe_headers, write_json  # noqa: E402
from ops.audit_util import write_audit  # noqa: E402

KEY = "claw:route"
UPSTREAM_HEADER = "x-gateway-upstream"


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--to", required=True, choices=["trial", "prod"])
    parser.add_argument("--weight", type=int, default=100)
    parser.add_argument("--samples", type=int, default=6)
    parser.add_argument("--actor", default="sre.ops")
    parser.add_argument("--gateway-url", default=os.environ.get("CLAW_GATEWAY_URL"))
    parser.add_argument("--out", default="evidence/cutover.json")
    args = parser.parse_args()

    other = "trial" if args.to == "prod" else "prod"
    route = {args.to: args.weight, other: 100 - args.weight}
    client = redis.Redis.from_url(env("CLAW_REDIS_URL", "redis://redis:6379/0"), decode_responses=True)
    client.set(KEY, json.dumps(route))

    observed = {args.to: 0, other: 0}
    codes = []
    gateway = args.gateway_url.rstrip("/")
    with httpx.Client(timeout=10.0) as http:
        for _ in range(max(1, args.samples)):
            response = http.get(f"{gateway}/api/v1/internal/stats", headers=probe_headers())
            codes.append(response.status_code)
            upstream = response.headers.get(UPSTREAM_HEADER, "")
            if upstream in observed:
                observed[upstream] += 1

    expected = round(args.samples * args.weight / 100)
    ok = codes and all(code == 200 for code in codes) and observed[args.to] == expected and observed[other] == args.samples - expected
    write_audit(env("CLAW_PROD_DB_URL"), args.actor, f"cutover_to_{args.to}", {"route": route, "observed": observed})

    payload = {"action": f"cutover_to_{args.to}", "route": route, "observed": observed,
               "samples": args.samples, "http_codes": codes, "at": iso(now_local()),
               "result": "PASS" if ok else "FAIL"}
    write_json(args.out, payload)
    print(f"route={route} observed={observed} codes={sorted(set(codes))} result={payload['result']}")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
