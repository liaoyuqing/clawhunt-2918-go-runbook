"""时间线与 Runbook 一致性测试：复用 tools/selfcheck.py 的检查函数，确保文档改动不会破坏契约。"""

import os

import yaml

from tools.selfcheck import check_runbook, check_timeline

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def load_timeline():
    with open(os.path.join(ROOT, "docs", "timeline.yaml"), encoding="utf-8") as handle:
        return yaml.safe_load(handle)


def test_timeline_contract():
    doc = load_timeline()
    failed = [item for item in check_timeline(doc) if not item["ok"]]
    assert failed == [], failed


def test_window_within_four_hours():
    doc = load_timeline()
    assert doc["window"]["minutes"] == 240
    assert doc["window"]["minutes"] <= doc["window"]["max_minutes"]
    assert doc["buffer"]["minutes"] >= 60
    assert doc["rollback"]["estimate_minutes"] == 18


def test_runbook_matches_timeline():
    doc = load_timeline()
    with open(os.path.join(ROOT, "docs", "RUNBOOK.md"), encoding="utf-8") as handle:
        text = handle.read()
    failed = [item for item in check_runbook(text, doc) if not item["ok"]]
    assert failed == [], failed


def test_every_criterion_has_unit():
    doc = load_timeline()
    for decision in doc["decisions"]:
        assert len(decision["criteria"]) >= 4, decision["id"]
        for criterion in decision["criteria"]:
            assert any(char.isdigit() for char in criterion), criterion
