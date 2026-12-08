"""T-60 召集：逐角色检查就位条件（服务、发布物、回滚包、探针令牌、公告模板、验收口径）。"""

import argparse
import json
import os
import sys

import httpx

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from scripts._common import env, probe_headers, write_json  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base-url", default=os.environ.get("CLAW_PROD_URL"))
    parser.add_argument("--gateway-url", default=os.environ.get("CLAW_GATEWAY_URL"))
    parser.add_argument("--out", default="evidence/rollcall.json")
    args = parser.parse_args()
    password = env("CLAW_SEED_PASSWORD")
    rows = []

    def add(role, item, ok, detail):
        rows.append({"role": role, "item": item, "status": "READY" if ok else "NOT_READY", "detail": detail})
        print(f"[{'READY' if ok else 'NOT_READY'}] {role:8s} {item:24s} {detail}")

    with httpx.Client(timeout=10.0) as client:
        health = client.get(f"{args.base_url.rstrip('/')}/healthz")
        add("CM", "变更单与时间线", os.path.exists("docs/timeline.yaml"), "docs/timeline.yaml")
        add("RM", "生产镜像标签", health.status_code == 200,
            f"healthz={health.status_code} tag={health.json().get('tag') if health.status_code == 200 else '-'}")
        gw = client.get(f"{args.gateway_url.rstrip('/')}/healthz", headers=probe_headers())
        add("SRE", "网关与路由表", gw.status_code == 200, f"gateway healthz={gw.status_code}")
        add("DBA", "数据库预检脚本", os.path.exists("scripts/precheck_db.py"), "scripts/precheck_db.py")
        add("BE", "回滚包构建脚本", os.path.exists("ops/build_rollback_pack.py"), "ops/build_rollback_pack.py")
        trial = client.get(f"{env('CLAW_TRIAL_URL').rstrip('/')}/healthz").json()
        add("FE", "试运行环境版本", trial.get("status") == "ok", f"trial tag={trial.get('tag')}")
        stats = client.get(f"{args.base_url.rstrip('/')}/api/v1/internal/stats", headers=probe_headers())
        add("MP", "小程序会话服务（探针只读）", stats.status_code == 200, f"stats={stats.status_code}")
        add("QA", "冒烟脚本与判据", os.path.exists("scripts/smoke_test.py") and os.path.exists("docs/GO-NOGO.md"),
            "scripts/smoke_test.py + docs/GO-NOGO.md")
        comms = open("docs/COMMUNICATION.md", encoding="utf-8").read()
        add("COMMS", "公告与维护页文案", "维护" in comms and "上线" in comms, "docs/COMMUNICATION.md")
        biz = open("docs/GO-NOGO.md", encoding="utf-8").read()
        add("BIZ", "业务验收口径", "漏斗" in biz, "docs/GO-NOGO.md 漏斗门槛")

    ready = sum(1 for row in rows if row["status"] == "READY")
    payload = {"base_url": args.base_url, "rows": rows, "ready": ready, "total": len(rows),
               "result": "PASS" if ready == len(rows) else "FAIL"}
    write_json(args.out, payload)
    print(f"ready={ready}/{len(rows)}")
    return 0 if ready == len(rows) else 1


if __name__ == "__main__":
    raise SystemExit(main())
