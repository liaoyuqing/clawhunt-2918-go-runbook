"""交付自检：时间线一致性、Runbook 章节与逐步字段、3 个决策点量化判据、回滚覆盖、产物完整性。"""

import argparse
import json
import os
import re
import sys

import yaml

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

UNIT_RE = re.compile(r"(\d+(\.\d+)?)\s*(分钟|分|秒|毫秒|ms|次|条|个|%|行|张|块|小时)")
CLOCK_RE = re.compile(r"\b(\d{2}):(\d{2}):(\d{2})\b")
REQUIRED_HEADINGS = [
    "文档信息", "适用范围", "角色分工", "切换窗口与时间线", "逐步操作",
    "Go / No-Go 决策点", "回滚预案", "沟通模板", "打勾记录表模板", "演练结论",
]


def path(*parts: str) -> str:
    return os.path.join(ROOT, *parts)


def parse_hm(text: str) -> int:
    hour, minute = text.split(":")[:2]
    return int(hour) * 60 + int(minute)


def collect(results: list, cid: str, ok: bool, detail: str) -> None:
    results.append({"id": cid, "ok": bool(ok), "detail": detail})


def check_timeline(doc: dict) -> list:
    results = []
    window = doc["window"]
    start, end = parse_hm(window["start"]), parse_hm(window["end"])
    collect(results, "window.span", end - start == window["minutes"], f"{window['start']}-{window['end']} span={end - start} declared={window['minutes']}")
    collect(results, "window.limit", window["minutes"] <= window.get("max_minutes", 240), f"minutes={window['minutes']} max={window.get('max_minutes', 240)}")
    collect(results, "window.t_zero", start < parse_hm(window["t_zero"]) < end, f"t_zero={window['t_zero']}")

    steps = doc["steps"]
    collect(results, "steps.count", len(steps) >= 13, f"count={len(steps)}")
    phase_ids = {p["id"] for p in doc.get("phases", [])}
    previous_end = start
    previous_id = None
    for step in steps:
        sid = step["id"]
        s_start, s_end = parse_hm(step["start"]), parse_hm(step["end"])
        collect(results, f"{sid}.duration", s_end - s_start == step["minutes"], f"{step['start']}-{step['end']} = {s_end - s_start}min declared={step['minutes']}")
        collect(results, f"{sid}.fields", all(str(step.get(k, "")).strip() for k in ("role", "command", "success", "failure")),
                "role/command/success/failure all present")
        collect(results, f"{sid}.inside_window", start <= s_start < s_end <= end, f"{step['start']}-{step['end']}")
        parallel = set(step.get("parallel_with") or [])
        ordered = s_start >= previous_end or (previous_id is not None and previous_id in parallel)
        collect(results, f"{sid}.order", ordered, f"start={step['start']} previous_end={previous_end} parallel_with={sorted(parallel)}")
        collect(results, f"{sid}.phase", step.get("phase") in phase_ids, f"phase={step.get('phase')}")
        previous_end = s_end
        previous_id = sid

    decisions = doc["decisions"]
    collect(results, "decisions.count", len(decisions) == 3 and [d["id"] for d in decisions] == ["G1", "G2", "G3"],
            f"ids={[d['id'] for d in decisions]}")
    for decision in decisions:
        did = decision["id"]
        collect(results, f"{did}.roles", all(decision.get(k) for k in ("owner", "approver", "veto")),
                f"owner={decision.get('owner')} approver={decision.get('approver')} veto={decision.get('veto')}")
        collect(results, f"{did}.criteria", len(decision.get("criteria", [])) >= 4, f"count={len(decision.get('criteria', []))}")
        collect(results, f"{did}.quantified", all(UNIT_RE.search(c) for c in decision.get("criteria", [])),
                "every criterion contains a number + unit")
        collect(results, f"{did}.window", parse_hm(window["start"]) <= parse_hm(decision["at"]) <= parse_hm(window["end"]),
                f"at={decision['at']}")

    rollback = doc["rollback"]
    total = sum(step["minutes"] for step in rollback["steps"])
    collect(results, "rollback.steps", len(rollback["steps"]) >= 7, f"count={len(rollback['steps'])}")
    collect(results, "rollback.total", total == rollback["estimate_minutes"], f"sum={total} declared={rollback['estimate_minutes']}")
    collect(results, "rollback.fits_buffer", total <= doc["buffer"]["minutes"], f"rollback={total} buffer={doc['buffer']['minutes']}")
    for step in rollback["steps"]:
        collect(results, f"{step['id']}.fields", all(str(step.get(k, "")).strip() for k in ("role", "command", "success", "failure")),
                f"{step['title']}")

    buffer = doc["buffer"]
    b_start, b_end = parse_hm(buffer["start"]), parse_hm(buffer["end"])
    collect(results, "buffer.minutes", buffer["minutes"] >= 60 and b_end - b_start >= 60, f"{buffer['start']}-{buffer['end']} = {b_end - b_start}min declared={buffer['minutes']}")
    collect(results, "buffer.after_window", b_start == end and b_end - b_start == buffer["minutes"] and buffer["minutes"] >= 60,
            f"buffer={buffer['start']}-{buffer['end']} window_end={window['end']} placement={buffer.get('placement')}")
    return results


def parse_step_rows(text: str) -> list:
    rows = []
    for line in text.splitlines():
        stripped = line.strip()
        if re.match(r"^\|\s*S\d{2}\s*\|", stripped):
            rows.append([cell.strip() for cell in stripped.strip("|").split("|")])
    return rows


def check_runbook(text: str, doc: dict) -> list:
    results = []
    for heading in REQUIRED_HEADINGS:
        collect(results, f"runbook.section.{heading}", heading in text, f"heading {heading}")

    rows = parse_step_rows(text)
    ids = [row[0] for row in rows]
    timeline = {step["id"]: step for step in doc["steps"]}
    collect(results, "runbook.steps.count", len(rows) >= len(timeline), f"rows={len(rows)} timeline={len(timeline)}")
    collect(results, "runbook.steps.ids", set(ids) == set(timeline), f"ids={ids}")
    for row in rows:
        sid = row[0]
        if sid not in timeline:
            collect(results, f"{sid}.unknown", False, "row not in timeline.yaml")
            continue
        collect(results, f"{sid}.columns", len(row) == 10, f"cells={len(row)}")
        if len(row) != 10:
            continue
        collect(results, f"{sid}.duration", row[3].isdigit() and int(row[3]) == timeline[sid]["minutes"], f"declared={row[3]} yaml={timeline[sid]['minutes']}")
        for index, name in ((4, "role"), (5, "command"), (6, "success"), (7, "failure")):
            collect(results, f"{sid}.{name}", bool(row[index]) and row[index] not in ("-", "待填"), row[index][:40])
        collect(results, f"{sid}.tick", row[8] in ("☐", "☑"), f"tick={row[8]}")
        collect(results, f"{sid}.actual_time", bool(row[9]), f"actual={row[9]}")

    for index, decision in enumerate(doc["decisions"], start=1):
        did = decision["id"]
        marker = f"### 5.{index} {did}"
        start_at = text.find(marker)
        collect(results, f"runbook.{did}.section", start_at >= 0, marker)
        if start_at < 0:
            continue
        rest = text[start_at + len(marker):]
        next_at = rest.find("\n### ")
        section = rest[:next_at] if next_at >= 0 else rest
        collect(results, f"runbook.{did}.roles", "否决" in section and ("判定角色" in section or "决策角色" in section),
                "veto + decision role stated")
        criteria_rows = [line for line in section.splitlines() if line.strip().startswith("|") and UNIT_RE.search(line)]
        collect(results, f"runbook.{did}.criteria", len(criteria_rows) >= 4, f"quantified rows={len(criteria_rows)}")

    collect(results, "runbook.rollback.ids", all(f"R{i}" in text for i in range(1, 8)), "R1-R7 present")
    collect(results, "runbook.rollback.total", "18 分钟" in text, "rollback total 18 minutes stated")
    collect(results, "runbook.templates", all(f"模板 {name}" in text for name in "ABCD"), "templates A-D")
    return results


def check_artifacts() -> list:
    results = []
    png = path("docs", "gantt.png")
    collect(results, "artifact.gantt.png", os.path.exists(png) and os.path.getsize(png) > 20000,
            f"exists={os.path.exists(png)} bytes={os.path.getsize(png) if os.path.exists(png) else 0}")
    pdf = path("docs", "RUNBOOK.pdf")
    pages, pdf_text, pdf_ok = 0, "", False
    if os.path.exists(pdf):
        try:
            import fitz

            document = fitz.open(pdf)
            pages = document.page_count
            pdf_text = "".join(page.get_text() for page in document)
            pdf_ok = True
        except Exception as exc:  # pragma: no cover
            pdf_text = f"unreadable: {exc}"
    collect(results, "artifact.pdf", pdf_ok and pages >= 5 and "回滚" in pdf_text and "Go" in pdf_text,
            f"pages={pages} contains_rollback={'回滚' in pdf_text} contains_go={'Go' in pdf_text}")
    csv_path = path("docs", "CHECKLIST-TEMPLATE.csv")
    rows = 0
    if os.path.exists(csv_path):
        with open(csv_path, encoding="utf-8") as handle:
            rows = len([line for line in handle.read().splitlines() if line.strip()])
    collect(results, "artifact.checklist", rows == 20, f"lines={rows} expected=20 (header + 19)")
    rehearsal = path("docs", "REHEARSAL.md")
    text = open(rehearsal, encoding="utf-8").read() if os.path.exists(rehearsal) else ""
    ticks = text.count("☑")
    clocks = len(CLOCK_RE.findall(text))
    collect(results, "artifact.rehearsal", os.path.exists(rehearsal) and ticks >= 15 and clocks >= 15,
            f"ticks={ticks} actual_times={clocks}")
    return results


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--skip-artifacts", action="store_true")
    parser.add_argument("--out", default="evidence/selfcheck.json")
    args = parser.parse_args()

    with open(path("docs", "timeline.yaml"), encoding="utf-8") as handle:
        doc = yaml.safe_load(handle)
    runbook = open(path("docs", "RUNBOOK.md"), encoding="utf-8").read()

    results = check_timeline(doc) + check_runbook(runbook, doc)
    if not args.skip_artifacts:
        results += check_artifacts()

    failed = [item for item in results if not item["ok"]]
    for item in results:
        print(f"[{'OK' if item['ok'] else 'FAIL'}] {item['id']:40s} {item['detail']}")
    payload = {"total": len(results), "passed": len(results) - len(failed), "failed": len(failed),
               "results": results, "result": "PASS" if not failed else "FAIL"}
    out = args.out if os.path.isabs(args.out) else path(args.out)
    os.makedirs(os.path.dirname(out), exist_ok=True)
    with open(out, "w", encoding="utf-8") as handle:
        json.dump(payload, handle, ensure_ascii=False, indent=2)
    if args.json:
        print(json.dumps({k: payload[k] for k in ("total", "passed", "failed", "result")}, ensure_ascii=False))
    print(f"total={payload['total']} passed={payload['passed']} failed={payload['failed']} result={payload['result']}")
    return 0 if not failed else 1


if __name__ == "__main__":
    raise SystemExit(main())
