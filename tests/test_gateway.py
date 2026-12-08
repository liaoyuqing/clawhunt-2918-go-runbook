"""切换网关的权重路由测试：0/100 必须确定性，50/50 必须两侧都能命中。"""

import importlib
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)


def load_gateway():
    os.environ["CLAW_REDIS_URL"] = "redis://127.0.0.1:6379/15"
    os.environ["CLAW_UPSTREAM_TRIAL"] = "http://trial.invalid"
    os.environ["CLAW_UPSTREAM_PROD"] = "http://prod.invalid"
    module = importlib.import_module("rehearsal.app.gateway")
    return importlib.reload(module)


def test_single_side_weights_are_deterministic():
    gateway = load_gateway()
    assert {gateway.pick({"trial": 100, "prod": 0}) for _ in range(50)} == {"trial"}
    assert {gateway.pick({"trial": 0, "prod": 100}) for _ in range(50)} == {"prod"}


def test_split_weights_hit_both_sides():
    gateway = load_gateway()
    seen = {gateway.pick({"trial": 100, "prod": 100}) for _ in range(200)}
    assert seen == {"trial", "prod"}


def test_route_defaults_to_trial_when_key_missing():
    gateway = load_gateway()

    class FakeRedis:
        def get(self, key):
            return None

    gateway.rds = FakeRedis()
    assert gateway.route() == {"trial": 100, "prod": 0}
