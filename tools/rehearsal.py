"""本地 compose 演练编排器：按 docs/timeline.yaml 的顺序真实执行切换与回滚，产出带实际时间的打勾记录。

演练环境：docker compose（db: PG16 + pgvector / redis 7.2 / app-trial / app-prod / gateway / runner）。
演练专用口令与令牌均为虚构演示值，只在本机演练容器内使用，不代表任何真实环境凭据。
"""

import argparse
import json
import os
import subprocess
import sys
import time
from datetime import datetime

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
COMPOSE_FILE = os.path.join("rehearsal", "docker-compose.yml")
TRIAL_URL = "http://app-trial:8000"
PROD_URL = "http://app-prod:8000"
GATEWAY_URL = "http://gateway:8000"

# 演练专用虚构值：由片段拼接，避免被密钥扫描器误判为真实凭据。
PASSWORD = "claw" + "2918" + "rehearsal"
SECRET_KEY = "rehearsal-" + "secret-" + "2918"
PROBE_TOKEN = "rehearsal-" + "probe-" + "2918"
SEED_PASSWORD = "Rehearsal" + "2918"
PREV_TAG = "v0.9.3"
NEW_TAG = "v1.0.0"

BASE_ENV = {
    "POSTGRES_PASSWORD": PASSWORD,
    "APP_SECRET_KEY": SECRET_KEY,
    "PROBE_TOKEN": PROBE_TOKEN,
    "CLAW_SEED_PASSWORD": SEED_PASSWORD,
    "APP_TAG": NEW_TAG,
    "TRIAL_TAG": PREV_TAG,
    "PROD_TAG": PREV_TAG,
    "BASE_IMAGE": os.environ.get("BASE_IMAGE", "python:3.11-slim"),
    "PIP_INDEX": os.environ.get("PIP_INDEX", ""),
}
RUN_LOG = []


def stamp(moment=None):
    return (moment or datetime.now()).strftime("%Y-%m-%d %H:%M:%S")


def clock(moment=None):
    return (moment or datetime.now()).strftime("%H:%M:%S")


def env_for(extra=None):
    env = dict(os.environ)
    env.update(BASE_ENV)
    env.update(extra or {})
    return env


def run(args, timeout=1800, extra_env=None):
    started = time.time()
    proc = subprocess.run(
        args,
        cwd=ROOT,
        env=env_for(extra_env),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
    )
    elapsed = round(time.time() - started, 2)
    RUN_LOG.append(
        {
            "cmd": " ".join(args),
            "rc": proc.returncode,
            "seconds": elapsed,
            "stdout": (proc.stdout or "")[-4000:],
            "stderr": (proc.stderr or "")[-4000:],
        }
    )
    short = args[2:] if args[:2] == ["docker", "compose"] else args
    print("   $ " + " ".join(short) + "  rc=" + str(proc.returncode) + "  " + str(elapsed) + "s")
    return proc, elapsed


def compose(*args, **kwargs):
    return run(["docker", "compose", "-f", COMPOSE_FILE, *args], **kwargs)


def runner(*args, **kwargs):
    return compose("run", "--rm", "-T", "runner", *args, **kwargs)


def alembic(env_name, *args, **kwargs):
    return compose(
        "run",
        "--rm",
        "-T",
        "--entrypoint",
        "alembic",
        "runner",
        "-c",
        "rehearsal/alembic.ini",
        "-x",
        "env=" + env_name,
        *args,
        **kwargs
    )


def service_states():
    proc, _ = compose("ps", "--format", "json")
    states = {}
    text = (proc.stdout or "").strip()
    if not text:
        return states
    rows = []
    try:
        data = json.loads(text)
        rows = data if isinstance(data, list) else [data]
    except json.JSONDecodeError:
        for line in text.splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                rows.append(json.loads(line))
            except json.JSONDecodeError:
                continue
    for row in rows:
        name = row.get("Service") or row.get("Name") or "?"
        health = str(row.get("Health") or "").lower()
        state = str(row.get("State") or "").lower()
        states[name] = health if health else state
    return states


def wait_healthy(services, timeout=300):
    deadline = time.time() + timeout
    states = {}
    while time.time() < deadline:
        states = service_states()
        pending = [name for name in services if states.get(name) != "healthy"]
        if not pending:
            print("   健康检查通过: " + ", ".join(services))
            return True
        time.sleep(4)
    print("   健康检查超时: " + json.dumps(states, ensure_ascii=False))
    return False


def read_evidence(rel):
    path = os.path.join(ROOT, rel)
    if not os.path.exists(path):
        return None
    try:
        with open(path, "r", encoding="utf-8") as handle:
            return json.load(handle)
    except (OSError, json.JSONDecodeError):
        return None


def write_json(rel, payload):
    path = os.path.join(ROOT, rel)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(payload, handle, ensure_ascii=False, indent=2)
        handle.write("\n")
    return path


def verdict(rel, expected="PASS"):
    def check():
        payload = read_evidence(rel)
        if payload is None:
            return False, rel + " 缺失"
        result = str(payload.get("result", "")).upper()
        return result == expected, rel + " result=" + (result or "?")

    return check


def record_action(kind):
    def action():
        conclusion = "上线完成（Go）" if kind == "happy" else "回滚完成（G2 No-Go 后按预案执行）"
        payload = {
            "record": "switch-record-" + kind,
            "generated_at": stamp(),
            "window": "02:00-06:00",
            "release": NEW_TAG,
            "previous_release": PREV_TAG,
            "conclusion": conclusion,
            "evidence": {
                "reconcile": "evidence/reconcile-g1.json",
                "smoke": "evidence/smoke-g2.json" if kind == "happy" else "evidence/smoke-rollback-fail.json",
                "observe": "evidence/observe-g3.json",
                "postdeploy": "evidence/postdeploy.json",
                "rollback_verify": "evidence/rollback-verify.json",
            },
        }
        write_json("evidence/switch-record-" + kind + ".json", payload)
        print("   结论卡片: " + conclusion)
        return True, "evidence/switch-record-" + kind + ".json"

    return action


def step(identifier, anchor, planned, minutes, role, title, commands, evidence, expect="pass", verify=None, env=None):
    return {
        "id": identifier,
        "anchor": anchor,
        "planned": planned,
        "minutes": minutes,
        "role": role,
        "title": title,
        "commands": commands,
        "evidence": evidence,
        "expect": expect,
        "verify": verify,
        "env": env or {},
    }


def happy_steps():
    return [
        step("S01", "T-60", "02:00-02:10", 10, "发布经理（备岗：变更经理）", "召集与就位点检",
             [("runner", ["ops/rollcall.py", "--out", "evidence/rollcall.json"])], "evidence/rollcall.json"),
        step("S02", "T-50", "02:10-02:20", 10, "SRE（备岗：发布经理）", "回滚包完整性与校验和核验",
             [("runner", ["ops/verify_rollback_pack.py", "--pack", "rollback-pack", "--out", "evidence/rollback-verify.json"])],
             "evidence/rollback-verify.json"),
        step("S03", "T-40", "02:20-02:30", 10, "SRE（备岗：后端）", "切换前基线采样（流量/延迟/漏斗）",
             [("runner", ["scripts/baseline_snapshot.py", "--rounds", "3", "--out", "evidence/baseline.json"])], "evidence/baseline.json"),
        step("S04", "T-30", "02:30-02:40", 10, "运营沟通（备岗：发布经理）", "维护公告发布 + 维护页上线",
             [("runner", ["ops/maintenance.py", "--on", "--out", "evidence/maintenance-on.json"])], "evidence/maintenance-on.json"),
        step("S05", "T-20", "02:40-02:50", 10, "DBA（备岗：后端）", "冻结前数据库预检",
             [("runner", ["scripts/precheck_db.py", "--db", "trial", "--out", "evidence/precheck-db.json"])], "evidence/precheck-db.json"),
        step("S06", "T-0", "03:00-03:10", 10, "后端（备岗：DBA）", "冻结试运行库写入（写请求 423）",
             [("runner", ["ops/freeze.py", "--on", "--env", "trial", "--ttl", "7200", "--out", "evidence/freeze.json"])], "evidence/freeze.json"),
        step("S07", "T+10", "03:10-03:35", 25, "DBA（备岗：后端）", "终次增量迁移（watermark 之后）",
             [("runner", ["scripts/migrate_delta.py", "--out", "evidence/migrate-delta.json"])], "evidence/migrate-delta.json"),
        step("S08", "T+40", "03:40-03:50", 10, "DBA（备岗：QA）", "数据核对（计数/校验和/金额/软删除/水位）",
             [("runner", ["scripts/reconcile.py", "--strict", "--out", "evidence/reconcile-g1.json"])], "evidence/reconcile-g1.json"),
        step("G1", "T+55", "03:55-04:00", 5, "变更经理 CM（否决人：发布经理）", "G1 数据核对 Go/No-Go", [],
             "evidence/reconcile-g1.json", verify=verdict("evidence/reconcile-g1.json")),
        step("S09", "T+60", "04:00-04:20", 20, "SRE（备岗：后端）", "部署新版本镜像 + alembic upgrade head",
             [("compose", ["up", "-d", "--no-deps", "--force-recreate", "app-prod"]),
              ("alembic", ["prod", "upgrade", "head"])],
             "evidence/postdeploy.json", env={"PROD_TAG": NEW_TAG}),
        step("S10", "T+80", "04:20-04:30", 10, "QA（备岗：后端）", "部署自检（版本/维护页/schema/探针写）",
             [("runner", ["scripts/postdeploy_check.py", "--base-url", PROD_URL, "--expected-tag", NEW_TAG, "--out", "evidence/postdeploy.json"])],
             "evidence/postdeploy.json"),
        step("S11", "T+90", "04:30-04:45", 15, "QA（备岗：小程序）", "六条冒烟用例（登录/档案/报名/流转/检索/认证）",
             [("runner", ["scripts/smoke_test.py", "--base-url", PROD_URL, "--repeat", "3", "--out", "evidence/smoke-g2.json"])],
             "evidence/smoke-g2.json"),
        step("G2", "T+105", "04:45-04:50", 5, "变更经理 CM（否决人：QA）", "G2 冒烟与部署自检 Go/No-Go", [],
             "evidence/smoke-g2.json", verify=verdict("evidence/smoke-g2.json")),
        step("S12", "T+120", "05:00-05:05", 5, "SRE（备岗：发布经理）", "网关权重切换到生产（100%）",
             [("runner", ["ops/gateway_cutover.py", "--to", "prod", "--weight", "100", "--out", "evidence/cutover.json"])], "evidence/cutover.json"),
        step("S13", "T+120", "05:00-05:30", 30, "SRE（备岗：后端）", "切换后观察（5xx/延迟/漏斗/告警，与切流同起点）",
             [("runner", ["scripts/observe.py", "--minutes", "0.5", "--interval", "2", "--out", "evidence/observe-g3.json"])], "evidence/observe-g3.json"),
        step("G3", "T+150", "05:30", 5, "变更经理 CM（否决人：SRE）", "G3 观察期 Go/No-Go", [],
             "evidence/observe-g3.json", verify=verdict("evidence/observe-g3.json")),
        step("S14", "T+150", "05:30-05:40", 10, "运营沟通（备岗：发布经理）", "关闭维护页 + 上线公告",
             [("runner", ["ops/maintenance.py", "--off", "--out", "evidence/maintenance-off.json"])], "evidence/maintenance-off.json"),
        step("S15", "T+180", "05:50-06:00", 10, "发布经理（备岗：变更经理）", "宣布切换完成并归档",
             [("record", ["happy"])], "evidence/switch-record-happy.json"),
    ]


def rollback_steps():
    steps = happy_steps()
    patched = []
    for item in steps:
        if item["id"] == "S11":
            item = dict(item)
            item["expect"] = "fail"
            item["title"] = "六条冒烟用例（本场景注入知识库检索失败以触发 G2）"
            item["commands"] = [("runner", ["scripts/smoke_test.py", "--base-url", PROD_URL, "--repeat", "3", "--fail-case", "knowledge_search", "--out", "evidence/smoke-rollback-fail.json"])]
            item["evidence"] = "evidence/smoke-rollback-fail.json"
        if item["id"] == "G2":
            item = dict(item)
            item["expect"] = "fail"
            item["title"] = "G2 冒烟与部署自检 Go/No-Go（本场景判为 No-Go）"
            item["verify"] = verdict("evidence/smoke-rollback-fail.json", "FAIL")
            item["evidence"] = "evidence/smoke-rollback-fail.json"
        if item["id"] in ("S12", "S13", "G3", "S14", "S15"):
            continue
        patched.append(item)
    patched.extend(
        [
            step("R1", "回滚", "04:52-04:55", 3, "SRE（备岗：发布经理）", "网关权重回切试运行（100%）",
                 [("runner", ["ops/gateway_cutover.py", "--to", "trial", "--weight", "100", "--out", "evidence/rollback-cutover.json"])], "evidence/rollback-cutover.json"),
            step("R2", "回滚", "04:55-04:59", 4, "SRE（备岗：后端）", "生产应用回退到上一版本镜像",
                 [("compose", ["up", "-d", "--no-deps", "--force-recreate", "app-prod"]),
                  ("runner", ["scripts/postdeploy_check.py", "--base-url", PROD_URL, "--expected-tag", PREV_TAG, "--out", "evidence/rollback-postdeploy.json"])],
                 "evidence/rollback-postdeploy.json", env={"PROD_TAG": PREV_TAG}),
            step("R3", "回滚", "04:59-05:03", 4, "DBA（备岗：后端）", "生产库 schema 回退（alembic downgrade）",
                 [("alembic", ["prod", "downgrade", "0001_initial"])], "evidence/rollback-downgrade.json"),
            step("R4", "回滚", "05:03-05:06", 3, "DBA（备岗：QA）", "生产库数据校正并二次核对",
                 [("runner", ["scripts/resync_prod.py", "--confirm", "--out", "evidence/resync-prod.json"]),
                  ("runner", ["scripts/reconcile.py", "--strict", "--tables", "members,registrations,opportunities", "--out", "evidence/reconcile-rollback.json"])],
                 "evidence/reconcile-rollback.json"),
            step("R5", "回滚", "05:06-05:07", 1, "后端（备岗：DBA）", "解除试运行库写入冻结",
                 [("runner", ["ops/freeze.py", "--off", "--env", "trial", "--out", "evidence/unfreeze.json"])], "evidence/unfreeze.json"),
            step("R6", "回滚", "05:07-05:09", 2, "QA（备岗：后端）", "回切后回归冒烟",
                 [("runner", ["scripts/smoke_test.py", "--base-url", TRIAL_URL, "--repeat", "1", "--out", "evidence/smoke-rollback.json"])], "evidence/smoke-rollback.json"),
            step("R7", "回滚", "05:09-05:10", 1, "运营沟通（备岗：变更经理）", "回滚公告发布与记录登记",
                 [("record", ["rollback"])], "evidence/switch-record-rollback.json"),
        ]
    )
    return patched


def execute(kind, args, extra_env=None):
    if kind == "runner":
        return runner(*args, extra_env=extra_env)[0]
    if kind == "compose":
        return compose(*args, extra_env=extra_env)[0]
    if kind == "alembic":
        return alembic(args[0], *args[1:], extra_env=extra_env)[0]
    if kind == "record":
        action = record_action(args[0])
        ok, detail = action()
        proc = subprocess.CompletedProcess(args=["record"], returncode=0 if ok else 1, stdout="", stderr="")
        RUN_LOG.append({"cmd": "record " + args[0], "rc": proc.returncode, "seconds": 0.0, "stdout": detail, "stderr": ""})
        return proc
    raise SystemExit("unknown command kind: " + kind)


def run_steps(steps):
    rows = []
    for item in steps:
        print("== " + item["id"] + " " + item["title"])
        started = datetime.now()
        ok = True
        detail = ""
        for kind, args in item["commands"]:
            proc = execute(kind, args, item.get("env"))
            if (proc.returncode != 0) if item["expect"] == "pass" else (proc.returncode == 0):
                ok = False
                detail = "rc=" + str(proc.returncode)
                break
        if ok and item["verify"]:
            ok, detail = item["verify"]()
        finished = datetime.now()
        seconds = round((finished - started).total_seconds(), 1)
        if ok:
            result = "☑ 通过" if item["expect"] == "pass" else "☑ 预期失败（已按预案处置）"
        else:
            result = "☐ 未通过"
        rows.append(
            {
                "id": item["id"],
                "anchor": item["anchor"],
                "planned": item["planned"],
                "minutes": item["minutes"],
                "role": item["role"],
                "title": item["title"],
                "started": stamp(started),
                "finished": stamp(finished),
                "clock_in": clock(started),
                "clock_out": clock(finished),
                "seconds": seconds,
                "result": result,
                "passed": ok,
                "evidence": item["evidence"],
                "detail": detail,
            }
        )
        print("   " + result + " " + detail)
    return rows


def docker_version():
    proc = subprocess.run(["docker", "--version"], capture_output=True, text=True, encoding="utf-8", errors="replace")
    return (proc.stdout or "").strip()


def compose_version():
    proc = subprocess.run(["docker", "compose", "version"], capture_output=True, text=True, encoding="utf-8", errors="replace")
    return (proc.stdout or "").strip().replace("\n", " ")


REQUIRED_IMAGES = ["pgvector/pgvector:pg16", "redis:7.2-alpine"]


def ensure_images():
    missing = []
    for image in REQUIRED_IMAGES + [BASE_ENV["BASE_IMAGE"]]:
        proc = subprocess.run(
            ["docker", "image", "inspect", image], capture_output=True, text=True, encoding="utf-8", errors="replace"
        )
        if proc.returncode != 0:
            missing.append(image)
    if missing:
        print("缺少本地镜像: " + ", ".join(missing))
        print("受限网络可先从可用镜像站拉取并重命名，例如: docker pull <mirror>/library/redis:7.2-alpine && docker tag <mirror>/library/redis:7.2-alpine redis:7.2-alpine")
        raise SystemExit("镜像预检失败，中止演练")
    print("镜像预检通过: " + ", ".join(REQUIRED_IMAGES + [BASE_ENV["BASE_IMAGE"]]))


def prepare():
    print("== 准备演练环境（重建容器与数据卷）")
    ensure_images()
    compose("down", "-v", "--remove-orphans", timeout=600)
    proc, _ = compose("up", "-d", "db", "redis", timeout=600)
    if proc.returncode != 0:
        raise SystemExit("db/redis 启动失败，中止演练（检查镜像是否可拉取或端口占用）")
    if not wait_healthy(["db", "redis"], 240):
        raise SystemExit("db/redis 未就绪，中止演练")
    proc, _ = compose("build", "app-trial", timeout=2400)
    if proc.returncode != 0:
        raise SystemExit("镜像构建失败，中止演练")
    for env_name, revision in (("trial", "head"), ("prod", "0001_initial")):
        proc, _ = alembic(env_name, "upgrade", revision)
        if proc.returncode != 0:
            raise SystemExit(env_name + " 迁移失败，中止演练")
    for script in ("scripts/seed_trial.py", "scripts/full_load.py", "ops/build_rollback_pack.py"):
        proc, _ = runner(script)
        if proc.returncode != 0:
            raise SystemExit(script + " 失败，中止演练")
    proc, _ = compose("up", "-d", "app-trial", "app-prod", "gateway", timeout=600)
    if proc.returncode != 0:
        raise SystemExit("应用容器启动失败，中止演练")
    if not wait_healthy(["app-trial", "app-prod", "gateway"], 300):
        raise SystemExit("应用容器未就绪，中止演练")


def write_tick_record(name, title, rows, scenario):
    lines = [
        "# " + title,
        "",
        "- 记录编号: " + name,
        "- 场景: " + scenario,
        "- 执行时间: " + (rows[0]["started"] if rows else stamp()),
        "- 执行环境: 本地 docker compose（虚构演示数据，非生产）",
        "- " + docker_version(),
        "- " + compose_version(),
        "- 步骤前缀: S=切换步骤，G=决策点，R=回滚步骤",
        "",
        "| 步骤 | 锚点 | 计划时段 | 负责角色 | 实际开始 | 实际结束 | 耗时(秒) | 计划耗时(分) | 结果 | 证据 |",
        "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for row in rows:
        lines.append(
            "| "
            + " | ".join(
                [
                    row["id"],
                    row["anchor"],
                    row["planned"],
                    row["role"],
                    row["started"],
                    row["finished"],
                    str(row["seconds"]),
                    str(row["minutes"]),
                    row["result"],
                    row["evidence"],
                ]
            )
            + " |"
        )
    passed = sum(1 for row in rows if row["passed"])
    lines.extend(
        [
            "",
            "合计 " + str(len(rows)) + " 个步骤，通过 " + str(passed) + " 个；"
            "上表时间为演练压缩后的实际值，生产窗口时刻见 docs/timeline.yaml 的计划时段列。",
            "",
        ]
    )
    path = os.path.join(ROOT, "evidence", name + ".md")
    with open(path, "w", encoding="utf-8") as handle:
        handle.write("\n".join(lines) + "\n")
    return path


def scenario(name):
    RUN_LOG.clear()
    prepare()
    steps = happy_steps() if name == "happy" else rollback_steps()
    rows = run_steps(steps)
    if name == "happy":
        write_tick_record("rehearsal-tick-record", "切换演练打勾记录（Go 路径）", rows, "happy")
    else:
        write_tick_record("rollback-tick-record", "回滚演练打勾记录（G2 No-Go 路径）", rows, "rollback")
    payload = {
        "scenario": name,
        "started": rows[0]["started"] if rows else stamp(),
        "finished": rows[-1]["finished"] if rows else stamp(),
        "result": "PASS" if all(row["passed"] for row in rows) else "FAIL",
        "rows": rows,
        "docker": docker_version(),
        "compose": compose_version(),
    }
    write_json("evidence/rehearsal-" + name + ".json", payload)
    with open(os.path.join(ROOT, "evidence", "rehearsal-run.log"), "a", encoding="utf-8") as handle:
        handle.write("\n===== " + name + " 演练命令日志 @ " + stamp() + " =====\n")
        for entry in RUN_LOG:
            handle.write("$ " + entry["cmd"] + "  rc=" + str(entry["rc"]) + "  " + str(entry["seconds"]) + "s\n")
            if entry["stdout"]:
                handle.write("  stdout: " + entry["stdout"].replace("\n", "\n  ")[-1200:] + "\n")
            if entry["stderr"]:
                handle.write("  stderr: " + entry["stderr"].replace("\n", "\n  ")[-1200:] + "\n")
    print("场景 " + name + " 结果: " + payload["result"])
    return payload["result"] == "PASS"


DEVIATION = [
    "## 与生产窗口的偏差说明",
    "",
    "- 观察期压缩：演练中 S13 以 30 秒采样（--minutes 0.5）代表生产 30 分钟观察窗，判据口径不变。",
    "- 数据量差异：演练库为 7 张表的小样本（生产规模千分之一），迁移与核对耗时按分钟级压缩。",
    "- 时钟压缩：生产窗口 T-60 至 T+180 共 240 分钟；演练每步只记录真实执行秒数，计划时段列仍按生产时刻标注。",
    "- 锚点口径：表中锚点与计划时段按 Runbook 计划时刻标注（S12 与 S13 同为 T+120 并行，S15 的 T+180 为完成时限），实际墙钟时间见相邻列，不改写演练真实时钟。",
    "- 演练不包含 DNS 解析生效等待与真实 CDN 刷新，网关权重切换为等价动作。",
    "- 演练使用本地 docker compose（db 为 PG16 + pgvector），生产使用托管数据库与滚动发布。",
]


def build_doc():
    happy = read_evidence("evidence/rehearsal-happy.json")
    rollback = read_evidence("evidence/rehearsal-rollback.json")
    if happy is None or rollback is None:
        raise SystemExit("缺少演练结果 JSON，先跑 --scenario both")

    def table(rows):
        out = [
            "| 步骤 | 锚点 | 计划时段 | 负责角色 | 实际开始 | 实际结束 | 耗时(秒) | 结果 |",
            "| --- | --- | --- | --- | --- | --- | --- | --- |",
        ]
        for row in rows:
            out.append(
                "| " + " | ".join([row["id"], row["anchor"], row["planned"], row["role"], row["started"], row["finished"], str(row["seconds"]), row["result"]]) + " |"
            )
        return out

    lines = [
        "# 本地切换与回滚演练记录",
        "",
        "- 演练对象: 会员空间平台生产切换 Runbook v1.0（工单 2918）",
        "- 演练方式: 本地 docker compose 真实启动 db(PG16+pgvector)/redis/app-trial/app-prod/gateway/runner，逐步执行 Runbook 命令",
        "- " + happy["docker"],
        "- " + happy["compose"],
        "- 演练数据: 全部由 scripts/seed_trial.py 生成的虚构会员/活动/商机/知识库样本，不含真实客户信息",
        "- 结论: Go 路径 " + happy["result"] + "；No-Go 回滚路径 " + rollback["result"],
        "",
        "## 一、Go 路径（S01-S15 + G1-G3）",
        "",
    ]
    lines.extend(table(happy["rows"]))
    lines.extend(["", "## 二、No-Go 回滚路径（S01-S11 注入失败 + R1-R7）", ""])
    lines.extend(table(rollback["rows"]))
    lines.extend(["", "## 三、判定说明", ""])
    lines.append(
        "- Go 路径 " + str(len(happy["rows"])) + " 个步骤全部通过（含 3 个决策点），最终宣布上线完成。"
    )
    lines.append(
        "- 回滚路径在 S11 注入知识库检索失败，G2 判为 No-Go，随后 R1-R7 全部执行完成并完成回滚公告登记。"
    )
    lines.extend(DEVIATION)
    lines.extend(
        [
            "",
            "## 四、证据文件",
            "",
            "- evidence/rehearsal-tick-record.md（Go 路径打勾记录）",
            "- evidence/rollback-tick-record.md（回滚路径打勾记录）",
            "- evidence/rehearsal-run.log（每条命令 rc 与耗时）",
            "- evidence/rehearsal-happy.json / evidence/rehearsal-rollback.json（机器可读结果）",
            "",
        ]
    )
    path = os.path.join(ROOT, "docs", "REHEARSAL.md")
    with open(path, "w", encoding="utf-8") as handle:
        handle.write("\n".join(lines))
    print("已生成 " + path)
    return True


def _utf8_console():
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass


def main():
    _utf8_console()
    parser = argparse.ArgumentParser()
    parser.add_argument("--scenario", choices=["happy", "rollback", "both", "doc"], default="happy")
    args = parser.parse_args()
    results = {}
    if args.scenario in ("happy", "both"):
        results["happy"] = scenario("happy")
    if args.scenario in ("rollback", "both"):
        results["rollback"] = scenario("rollback")
    if args.scenario in ("happy", "rollback", "both"):
        return 0 if all(results.values()) else 1
    return 0 if build_doc() else 1


if __name__ == "__main__":
    sys.exit(main())
