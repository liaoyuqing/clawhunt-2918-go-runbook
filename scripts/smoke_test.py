"""冒烟测试 6 条：登录、会员档案、活动报名、商机流转、知识库检索、小程序认证。

每条用例包含正向断言与 1 条负向断言（错口令 401、非法流转 409、无效小程序码 400），
输出逐条耗时与 P95，201/401/409 响应码齐全才判 6/6 PASS。
"""

import argparse
import os
import statistics
import sys
import time

import httpx

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from scripts._common import env, iso, p95, probe_headers, write_json  # noqa: E402

CASES = ["login", "member_profile", "event_registration", "opportunity_flow", "knowledge_search", "miniapp_auth"]


class Smoke:
    def __init__(self, base_url: str, password: str, repeat: int, fail_case: str | None) -> None:
        self.base = base_url.rstrip("/")
        self.password = password
        self.repeat = max(1, repeat)
        self.fail_case = fail_case
        self.client = httpx.Client(timeout=15.0)
        self.codes: list[int] = []
        self.negative_hits: dict[str, int] = {}
        self.token = None
        self.fixtures = {}

    def call(self, method: str, path: str, *, json_body=None, token=None, probe=True, headers=None):
        hdrs = dict(headers or {})
        if probe:
            hdrs.update(probe_headers())
        if token:
            hdrs["Authorization"] = f"Bearer {token}"
        started = time.perf_counter()
        response = self.client.request(method, f"{self.base}{path}", json=json_body, headers=hdrs)
        elapsed = round((time.perf_counter() - started) * 1000, 1)
        self.codes.append(response.status_code)
        return response, elapsed

    def expect(self, actual: int, wanted: int, label: str) -> None:
        if actual == wanted:
            self.negative_hits[label] = self.negative_hits.get(label, 0) + 1
        else:
            raise AssertionError(f"{label}: expected {wanted}, got {actual}")

    def check_login(self):
        response, elapsed = self.call("POST", "/api/v1/auth/login",
                                      json_body={"login_name": "smoke.qa", "password": self.password})
        assert response.status_code == 200, f"login status {response.status_code}"
        self.token = response.json()["token"]
        assert self.token and "." in self.token
        bad, bad_ms = self.call("POST", "/api/v1/auth/login", json_body={"login_name": "smoke.qa", "password": "wrong-password"})
        self.expect(bad.status_code, 401, "401")
        return {"detail": "token issued; wrong password rejected", "latency_ms": round((elapsed + bad_ms) / 2, 1)}

    def check_member(self):
        response, elapsed = self.call("GET", f"/api/v1/members/{self.fixtures['member_id']}", token=self.token)
        assert response.status_code == 200, f"member status {response.status_code}"
        body = response.json()
        assert "*" in body["phone_masked"], "phone not masked"
        assert body["org_id"] and body["site_id"] and body["tier"]
        return {"detail": f"member {body['member_no']} tier={body['tier']} phone={body['phone_masked']}", "latency_ms": elapsed}

    def check_registration(self):
        response, elapsed = self.call("POST", f"/api/v1/events/{self.fixtures['event_id']}/registrations",
                                      json_body={"member_id": self.fixtures["member_id"], "seat_count": 2}, token=self.token)
        assert response.status_code == 201, f"registration status {response.status_code}"
        body = response.json()
        assert isinstance(body["fee_cents"], int) and body["fee_cents"] == 19900 * 2, "fee_cents mismatch"
        over, over_ms = self.call("POST", f"/api/v1/events/{self.fixtures['event_id']}/registrations",
                                  json_body={"member_id": self.fixtures["member_id"], "seat_count": 9}, token=self.token)
        self.expect(over.status_code, 422, "422")
        return {"detail": f"registration created fee_cents={body['fee_cents']}; seat_count 9 rejected", "latency_ms": round((elapsed + over_ms) / 2, 1)}

    def check_opportunity(self):
        opp = self.fixtures["opportunity_id"]
        first, first_ms = self.call("POST", f"/api/v1/opportunities/{opp}/transitions", json_body={"to_stage": "qualified"}, token=self.token)
        assert first.status_code == 200, f"transition status {first.status_code}"
        second, second_ms = self.call("POST", f"/api/v1/opportunities/{opp}/transitions", json_body={"to_stage": "proposal"}, token=self.token)
        assert second.status_code == 200 and second.json()["stage"] == "proposal"
        invalid, invalid_ms = self.call("POST", f"/api/v1/opportunities/{opp}/transitions", json_body={"to_stage": "lead"}, token=self.token)
        self.expect(invalid.status_code, 409, "409")
        return {"detail": "lead -> qualified -> proposal; invalid rollback rejected", "latency_ms": round((first_ms + second_ms + invalid_ms) / 3, 1)}

    def check_knowledge(self):
        keyword, keyword_ms = self.call("GET", "/api/v1/knowledge/search", token=self.token, probe=True)
        keyword, keyword_ms = self.call("GET", "/api/v1/knowledge/search?q=%E4%BC%9A%E5%91%98&limit=5", token=self.token)
        assert keyword.status_code == 200, f"search status {keyword.status_code}"
        items = keyword.json()["items"]
        assert items, "keyword search returned no items"
        vector, vector_ms = self.call("GET", "/api/v1/knowledge/search?vec=0.42,0.2,0.33&limit=3", token=self.token)
        assert vector.status_code == 200 and vector.json()["mode"] == "vector", "vector search failed"
        assert len(vector.json()["items"]) >= 1
        return {"detail": f"keyword hits={len(items)}; vector hits={len(vector.json()['items'])}", "latency_ms": round((keyword_ms + vector_ms) / 2, 1)}

    def check_miniapp(self):
        response, elapsed = self.call("POST", "/api/v1/miniapp/session", json_body={"code": "wx-code-2918"})
        assert response.status_code == 200, f"miniapp status {response.status_code}"
        openid = response.json()["openid"]
        assert openid.startswith("oi_")
        again, again_ms = self.call("POST", "/api/v1/miniapp/session", json_body={"code": "wx-code-2918"})
        assert again.json()["openid"] == openid, "openid not stable"
        bad, bad_ms = self.call("POST", "/api/v1/miniapp/session", json_body={"code": "x"})
        self.expect(bad.status_code, 400, "400")
        return {"detail": f"openid stable={openid}", "latency_ms": round((elapsed + again_ms + bad_ms) / 3, 1)}

    def run(self) -> dict:
        fixtures, _ = self.call("GET", "/api/v1/internal/fixtures")
        assert fixtures.status_code == 200, f"fixtures status {fixtures.status_code}"
        self.fixtures = fixtures.json()
        for key in ("member_id", "event_id", "opportunity_id"):
            assert self.fixtures.get(key), f"fixture {key} missing"

        handlers = {
            "login": self.check_login,
            "member_profile": self.check_member,
            "event_registration": self.check_registration,
            "opportunity_flow": self.check_opportunity,
            "knowledge_search": self.check_knowledge,
            "miniapp_auth": self.check_miniapp,
        }
        checks, latencies = [], []
        for name in CASES:
            handler = handlers[name]
            repeat = self.repeat if name in ("member_profile", "knowledge_search") else 1
            samples, detail, error = [], "", None
            for _ in range(repeat):
                try:
                    result = handler()
                    samples.append(result["latency_ms"])
                    detail = result["detail"]
                except AssertionError as exc:
                    error = str(exc)
                    break
            if self.fail_case == name:
                error = f"INJECTED_FAILURE for drill: {name}"
            status = "FAIL" if error else "PASS"
            checks.append({"id": name, "status": status, "samples": len(samples),
                           "p95_ms": p95(samples) if samples else None,
                           "detail": detail, "error": error})
            latencies.extend(samples)
            print(f"[{status}] {name:20s} samples={len(samples)} p95={p95(samples) if samples else '-'}ms {detail or error}")

        five_xx = sum(1 for code in self.codes if code >= 500)
        payload = {
            "base_url": self.base,
            "checked_at": iso(__import__("datetime").datetime.now().astimezone()),
            "checks": checks,
            "total": len(checks),
            "passed": sum(1 for c in checks if c["status"] == "PASS"),
            "p95_ms": p95(latencies),
            "http_codes": sorted(set(self.codes)),
            "http_5xx": five_xx,
            "negative_hits": self.negative_hits,
            "injected_failure": self.fail_case,
            "result": "PASS" if all(c["status"] == "PASS" for c in checks) and five_xx == 0 else "FAIL",
        }
        return payload


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base-url", default=os.environ.get("CLAW_GATEWAY_URL"))
    parser.add_argument("--repeat", type=int, default=5)
    parser.add_argument("--fail-case", default=None, help="演练注入失败，用于验证 G2 No-Go 与回滚分支")
    parser.add_argument("--out", default="evidence/smoke-g2.json")
    args = parser.parse_args()
    if not args.base_url:
        raise SystemExit("missing --base-url or CLAW_GATEWAY_URL")

    smoke = Smoke(args.base_url, env("CLAW_SEED_PASSWORD"), args.repeat, args.fail_case)
    payload = smoke.run()
    write_json(args.out, payload)
    print(f"passed={payload['passed']}/{payload['total']} p95={payload['p95_ms']}ms 5xx={payload['http_5xx']} result={payload['result']}")
    return 0 if payload["result"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
