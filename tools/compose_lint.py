"""compose 静态检查：服务集合、镜像、健康检查、端口唯一、口令来自环境变量、无明文密钥。"""

import os
import re
import sys

import yaml

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REQUIRED = {"db", "redis", "app-trial", "app-prod", "gateway", "runner"}
DOLLAR = chr(36)
SECRET_PATTERNS = [re.compile(r"password\s*:\s*[^" + DOLLAR + r"\s?\-]", re.I),
                   re.compile(r"token\s*:\s*[^" + DOLLAR + r"\s?\-]", re.I)]


def main() -> int:
    path = os.path.join(ROOT, "rehearsal", "docker-compose.yml")
    with open(path, encoding="utf-8") as handle:
        raw = handle.read()
    doc = yaml.safe_load(raw)
    services = doc.get("services", {})
    results = []

    def check(cid, ok, detail):
        results.append((cid, bool(ok), detail))
        print("[%s] %s: %s" % ("OK" if ok else "FAIL", cid, detail))

    check("services.required", REQUIRED <= set(services), "services=%s" % sorted(services))
    check("db.image", "pg16" in services.get("db", {}).get("image", ""), services.get("db", {}).get("image"))
    check("db.healthcheck", "healthcheck" in services.get("db", {}), "pg_isready")
    check("redis.healthcheck", "healthcheck" in services.get("redis", {}), "redis-cli ping")
    for name in ("app-trial", "app-prod", "gateway"):
        check("%s.healthcheck" % name, "healthcheck" in services.get(name, {}), "python urllib /healthz")
    check("app.build", "build" in services.get("app-trial", {}), "build context + Dockerfile")

    ports = []
    for name, service in services.items():
        ports.extend(service.get("ports", []))
    check("ports.unique", len(ports) == len(set(ports)), "ports=%s" % ports)
    check("secrets.via_env",
          DOLLAR + "{POSTGRES_PASSWORD" in raw and DOLLAR + "{PROBE_TOKEN" in raw and DOLLAR + "{APP_SECRET_KEY" in raw,
          "all secrets interpolated from environment")
    check("secrets.no_literal", not any(pattern.search(raw) for pattern in SECRET_PATTERNS),
          "no hard-coded password/token")
    check("runner.mount", any("/work" in str(item) for item in services.get("runner", {}).get("volumes", [])),
          "source mounted at /work")
    check("initdb.mount", any("initdb" in str(item) for item in services.get("db", {}).get("volumes", [])),
          "initdb bootstrap mounted")

    failed = [item for item in results if not item[1]]
    print("checks=%d failed=%d" % (len(results), len(failed)))
    return 0 if not failed else 1


if __name__ == "__main__":
    raise SystemExit(main())
