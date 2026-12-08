"""T 锚点一致性校验：timeline.yaml anchor 与 clock 换算，并核对 RUNBOOK.md / gantt.mmd 标签。"""

import argparse
import io
import os
import re

import yaml

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ANCHOR_RE = re.compile(r"^T([+-])(\d+)$")
OUTPUT = []
FAILURES = []


def parse_hm(text):
    hour, minute = text.split(":")[:2]
    return int(hour) * 60 + int(minute)


def check(condition, message):
    OUTPUT.append(("OK   " if condition else "FAIL ") + message)
    if not condition:
        FAILURES.append(message)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--log", default=os.path.join(ROOT, "evidence", "t-anchor-check.log"))
    args = parser.parse_args()
    with io.open(os.path.join(ROOT, "docs", "timeline.yaml"), encoding="utf-8") as handle:
        doc = yaml.safe_load(handle)
    window = doc["window"]
    t_zero = parse_hm(window["t_zero"])
    steps = {step["id"]: step for step in doc["steps"]}
    OUTPUT.append("t_zero=%s window=%s-%s steps=%d" % (window["t_zero"], window["start"], window["end"], len(steps)))

    for step in doc["steps"]:
        match = ANCHOR_RE.match(str(step["anchor"]).strip())
        ref = step.get("anchor_ref", "start")
        expected = parse_hm(step[ref]) - t_zero
        sign, number = match.group(1), int(match.group(2))
        offset = number if sign == "+" else -number
        check(offset == expected,
              "%s anchor=%s ref=%s clock=%s -> offset=%+d expected=%+d"
              % (step["id"], step["anchor"], ref, step[ref], offset, expected))

    for step in doc["steps"]:
        for other in step.get("parallel_with") or []:
            check(step["start"] == steps[other]["start"] and step["anchor"] == steps[other]["anchor"],
                  "%s parallel_with %s same start/anchor (%s/%s)" % (step["id"], other, step["start"], step["anchor"]))

    with io.open(os.path.join(ROOT, "docs", "RUNBOOK.md"), encoding="utf-8") as handle:
        runbook = handle.read()
    row_re = re.compile(r"^\|\s*(S\d{2})\s*\|\s*(T[+-]\d+)\s*\|\s*(\d{2}:\d{2})[–-](\d{2}:\d{2})\s*\|", re.M)
    seen = set()
    for match in row_re.finditer(runbook):
        sid, anchor, start, end = match.groups()
        step = steps[sid]
        seen.add(sid)
        check(anchor == step["anchor"] and start == step["start"] and end == step["end"],
              "RUNBOOK %s anchor=%s %s-%s vs yaml %s %s-%s"
              % (sid, anchor, start, end, step["anchor"], step["start"], step["end"]))
    check(seen == set(steps), "RUNBOOK step rows cover S01-S15 (found=%d)" % len(seen))

    milestone_re = re.compile(r"^\|\s*(T[+-]\d+)\s*\|.*?\|\s*(S\d{2}(?:、S\d{2})*)\s*\|\s*(\d{2}:\d{2})[–-](\d{2}:\d{2})", re.M)
    for match in milestone_re.finditer(runbook):
        anchor, ids, start, end = match.groups()
        first, last = ids.split("、")[0], ids.split("、")[-1]
        check(anchor == steps[first]["anchor"] and start == steps[first]["start"] and end == steps[last]["end"],
              "RUNBOOK milestone %s %s %s-%s vs yaml %s %s-%s"
              % (anchor, ids, start, end, steps[first]["anchor"], steps[first]["start"], steps[last]["end"]))

    with io.open(os.path.join(ROOT, "docs", "gantt.mmd"), encoding="utf-8") as handle:
        mmd = handle.read()
    gantt_re = re.compile(r"\b([sS]\d{2})\b[^\n]*?:(?:[a-z0-9]+, )?(\d{2}:\d{2}), (\d+)m")
    count = 0
    for match in gantt_re.finditer(mmd):
        sid, start, minutes = match.group(1).upper(), match.group(2), int(match.group(3))
        if sid not in steps:
            continue
        count += 1
        step = steps[sid]
        check(start == step["start"] and minutes == step["minutes"],
              "gantt %s start=%s minutes=%s vs yaml %s/%s"
              % (sid, start, minutes, step["start"], step["minutes"]))
    check(count == len(steps), "gantt.mmd covers S01-S15 (found=%d)" % count)
    buffer = doc["buffer"]
    check((":buf, %s, %dm" % (buffer["start"], buffer["minutes"])) in mmd,
          "gantt buffer %s %dmin" % (buffer["start"], buffer["minutes"]))

    summary = "checks=%d failed=%d" % (len(OUTPUT), len(FAILURES))
    OUTPUT.append(summary)
    text = "\n".join(OUTPUT) + "\n"
    print(text, end="")
    with io.open(args.log, "w", encoding="utf-8") as handle:
        handle.write(text)
    return 0 if not FAILURES else 1


if __name__ == "__main__":
    raise SystemExit(main())
