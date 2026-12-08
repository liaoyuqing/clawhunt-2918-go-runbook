"""观察期采样：按间隔通过网关打只读流量，统计 5xx 率、P95/P99、漏斗成功率并与基线比较。"""

import argparse
import json
import os
import sys
import time

import httpx
import redis

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from scripts._common import env, iso, p95, p99, probe_headers, read_json, write_json  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base-url", default=os.environ.get("CLAW_GATEWAY_URL"))
    parser.add_argument("--minutes", type=float, default=2.0)
    parser.add_argument("--interval", type=float, default=5.0)
    parser.add_argument("--baseline", default="evidence/baseline.json")
    parser.add_argument("--out", default="evidence/observe-g3.json")
    args = parser.parse_args()
    if not args.base_url:
        raise SystemExit("missing --base-url or CLAW_GATEWAY_URL")

    base = args.base_url.rstrip("/")
    password = env("CLAW_SEED_PASSWORD")
    redis_client = redis.Redis.from_url(env("CLAW_REDIS_URL", "redis://redis:6379/0"), decode_responses=True)
    baseline = read_json(args.baseline) if os.path.exists(args.baseline) else {"p95_threshold_ms": 800, "funnel": {}}
    baseline_funnel = baseline.get("funnel", {})

    counters_before = {key: int(redis_client.get(key) or 0) for key in ("claw:gw:req", "claw:gw:5xx")}
    deadline = time.time() + max(0.1, args.minutes) * 60
    latencies, codes = [], []
    funnel = {"login": 0, "member": 0, "search": 0, "stats": 0}
    attempts = {"login": 0, "member": 0, "search": 0, "stats": 0}
    samples = 0
    fixtures = None
    token = None
    started_at = iso(__import__("datetime").datetime.now().astimezone())

    with httpx.Client(timeout=15.0) as client:
        while time.time() < deadline:
            samples += 1
            if fixtures is None:
                fixtures = client.get(f"{base}/api/v1/internal/fixtures", headers=probe_headers()).json()
            if token is None:
                attempts["login"] += 1
                response = client.post(f"{base}/api/v1/auth/login", json={"login_name": "smoke.qa", "password": password},
                                       headers=probe_headers())
                codes.append(response.status_code)
                if response.status_code == 200:
                    token = response.json()["token"]
                    funnel["login"] += 1
            for method, path, key in (
                ("GET", f"/api/v1/members/{fixtures['member_id']}", "member"),
                ("GET", "/api/v1/knowledge/search?q=%E4%BC%9A%E5%91%98&limit=5", "search"),
            ):
                attempts[key] += 1
                began = time.perf_counter()
                headers = {**probe_headers(), "Authorization": f"Bearer {token}"} if token else probe_headers()
                response = client.request(method, f"{base}{path}", headers=headers)
                latencies.append(round((time.perf_counter() - began) * 1000, 1))
                codes.append(response.status_code)
                if response.status_code == 200:
                    funnel[key] += 1
            attempts["stats"] += 1
            began = time.perf_counter()
            response = client.get(f"{base}/api/v1/internal/stats", headers=probe_headers())
            latencies.append(round((time.perf_counter() - began) * 1000, 1))
            codes.append(response.status_code)
            if response.status_code == 200:
                funnel["stats"] += 1
            time.sleep(max(0.5, args.interval))

    counters_after = {key: int(redis_client.get(key) or 0) for key in ("claw:gw:req", "claw:gw:5xx")}
    gateway_requests = counters_after["claw:gw:req"] - counters_before["claw:gw:req"]
    gateway_5xx = counters_after["claw:gw:5xx"] - counters_before["claw:gw:5xx"]
    probe_5xx = sum(1 for code in codes if code >= 500)
    five_xx = max(gateway_5xx, probe_5xx)
    five_xx_rate = round(five_xx / max(1, samples * 3), 6)
    funnel_rates = {key: round(value / attempts[key], 4) for key, value in funnel.items() if attempts[key]}
    baseline_rates = {key: float(value.get("rate", 0)) for key, value in baseline_funnel.items()}
    funnel_floor = {key: round(rate * 0.8, 4) for key, rate in baseline_rates.items() if rate > 0}
    funnel_ok = bool(funnel_floor) and all(funnel_rates.get(key, 0) >= floor for key, floor in funnel_floor.items())

    checks = [
        {"id": "5xx_rate", "value": five_xx_rate, "threshold": 0.001, "ok": five_xx_rate <= 0.001},
        {"id": "p95_ms", "value": p95(latencies), "threshold": 800, "ok": p95(latencies) <= 800},
        {"id": "p99_ms", "value": p99(latencies), "threshold": 1500, "ok": p99(latencies) <= 1500},
        {"id": "funnel_vs_baseline", "value": funnel_rates, "threshold": funnel_floor,
         "ok": funnel_ok},
        {"id": "samples", "value": samples, "threshold": 3, "ok": samples >= 3},
    ]
    payload = {
        "base_url": base,
        "started_at": started_at,
        "finished_at": iso(__import__("datetime").datetime.now().astimezone()),
        "minutes": args.minutes,
        "interval_seconds": args.interval,
        "samples": samples,
        "requests": samples * 3,
        "gateway_requests": gateway_requests,
        "gateway_5xx": gateway_5xx,
        "probe_5xx": probe_5xx,
        "five_xx_rate": five_xx_rate,
        "p95_ms": p95(latencies),
        "p99_ms": p99(latencies),
        "funnel": funnel_rates,
        "funnel_floor": funnel_floor,
        "http_codes": sorted(set(codes)),
        "checks": checks,
        "result": "PASS" if all(c["ok"] for c in checks) else "FAIL",
    }
    write_json(args.out, payload)
    print(json.dumps({k: payload[k] for k in ("samples", "p95_ms", "p99_ms", "five_xx_rate", "result")}, ensure_ascii=False))
    return 0 if payload["result"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
