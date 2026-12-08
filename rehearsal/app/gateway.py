"""切换网关：按 Redis 中的权重把请求转发到 trial / prod，并统计请求数、5xx 与延迟。

对应生产环境中的网关权重或 DNS 切换；本脚本只用于本地演练，无外部依赖。
"""

import json
import random
import time

import httpx
import redis
from fastapi import FastAPI, Request, Response
from fastapi.responses import JSONResponse

import os

REDIS_URL = os.environ["CLAW_REDIS_URL"]
UPSTREAMS = {
    "trial": os.environ["CLAW_UPSTREAM_TRIAL"],
    "prod": os.environ["CLAW_UPSTREAM_PROD"],
}
ROUTE_KEY = "claw:route"
REQ_KEY = "claw:gw:req"
ERR_KEY = "claw:gw:5xx"
LAT_KEY = "claw:gw:lat"
CODE_KEY = "claw:gw:code"

app = FastAPI(title="switch-gateway")
rds = redis.Redis.from_url(REDIS_URL, decode_responses=True)


def route() -> dict:
    raw = rds.get(ROUTE_KEY)
    if not raw:
        return {"trial": 100, "prod": 0}
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        return {"trial": 100, "prod": 0}
    return {"trial": int(data.get("trial", 100)), "prod": int(data.get("prod", 0))}


def pick(weights: dict) -> str:
    total = max(1, weights["trial"] + weights["prod"])
    hit = random.randint(1, total)
    return "prod" if hit <= weights["prod"] else "trial"


def record(status: int, ms: float) -> None:
    pipe = rds.pipeline()
    pipe.incr(REQ_KEY)
    pipe.incr(f"{CODE_KEY}:{status}")
    if status >= 500:
        pipe.incr(ERR_KEY)
    pipe.lpush(LAT_KEY, f"{ms:.1f}")
    pipe.ltrim(LAT_KEY, 0, 4999)
    pipe.execute()


@app.get("/healthz")
async def healthz():
    weights = route()
    upstream = pick(weights)
    try:
        async with httpx.AsyncClient(timeout=5.0) as client:
            resp = await client.get(f"{UPSTREAMS[upstream]}/healthz")
        body = resp.json()
    except Exception as exc:  # pragma: no cover - 演练环境网关异常路径
        return JSONResponse({"gateway": "error", "detail": str(exc)}, status_code=502)
    return {"gateway": "ok", "upstream": upstream, "weights": weights, "app": body}


@app.api_route("/{path:path}", methods=["GET", "POST", "PUT", "PATCH", "DELETE"])
async def proxy(path: str, request: Request):
    weights = route()
    upstream = pick(weights)
    started = time.perf_counter()
    body = await request.body()
    headers = {k: v for k, v in request.headers.items() if k.lower() not in {"host", "content-length"}}
    try:
        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.request(
                request.method,
                f"{UPSTREAMS[upstream]}/{path}",
                params=dict(request.query_params),
                content=body,
                headers=headers,
            )
    except Exception as exc:  # pragma: no cover
        record(502, (time.perf_counter() - started) * 1000)
        return JSONResponse({"gateway": "upstream_error", "detail": str(exc)}, status_code=502)
    record(resp.status_code, (time.perf_counter() - started) * 1000)
    excluded = {"content-length", "transfer-encoding", "connection", "content-encoding"}
    out_headers = {k: v for k, v in resp.headers.items() if k.lower() not in excluded}
    out_headers["x-gateway-upstream"] = upstream
    return Response(content=resp.content, status_code=resp.status_code, headers=out_headers)


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="0.0.0.0", port=8000)
