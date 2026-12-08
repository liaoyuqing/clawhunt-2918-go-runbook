"""脚本公共工具：环境变量、数据库连接、行拷贝、HTTP 探针、证据落盘。

约定：一切地址与口令只从环境变量读取；日志与证据里不打印口令。
"""

import json
import os
import re
from contextlib import contextmanager
from datetime import datetime

import httpx
from sqlalchemy import create_engine, text

TABLES = ["users", "members", "events", "registrations", "opportunities", "kb_documents", "miniapp_sessions"]
MONEY_COLUMNS = {"events": ["fee_cents"], "registrations": ["fee_cents"], "opportunities": ["amount_cents"]}
VECTOR_COLUMNS = {"kb_documents": ["embedding"]}


def env(name: str, default: str | None = None) -> str:
    value = os.environ.get(name, default)
    if value is None:
        raise SystemExit(f"missing environment variable: {name}")
    return value


def mask_url(url: str) -> str:
    return re.sub(r"//([^:/@]+):([^@]+)@", r"//\1:***@", url)


def now_local() -> datetime:
    return datetime.now().astimezone()


def iso(dt: datetime) -> str:
    return dt.isoformat(timespec="seconds")


def probe_headers() -> dict:
    return {"X-Internal-Probe": env("CLAW_PROBE_TOKEN", "")}


def http_request(method: str, url: str, *, json_body=None, headers=None, timeout=15.0) -> httpx.Response:
    with httpx.Client(timeout=timeout) as client:
        return client.request(method, url, json=json_body, headers=headers or {})


def write_json(path: str, payload: dict) -> str:
    directory = os.path.dirname(os.path.abspath(path))
    if directory:
        os.makedirs(directory, exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(payload, handle, ensure_ascii=False, indent=2, default=str)
    return path


def read_json(path: str) -> dict:
    with open(path, "r", encoding="utf-8") as handle:
        return json.load(handle)


def p95(values: list[float]) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    index = max(0, min(len(ordered) - 1, int(round(0.95 * (len(ordered) - 1)))))
    return round(ordered[index], 1)


def p99(values: list[float]) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    index = max(0, min(len(ordered) - 1, int(round(0.99 * (len(ordered) - 1)))))
    return round(ordered[index], 1)


FK_EDGES = [
    ("registrations", "event_id", "events"),
    ("registrations", "member_id", "members"),
    ("opportunities", "member_id", "members"),
]


@contextmanager
def fk_deferred(conn):
    """装载期间临时关闭外键触发器（等价于 pg_restore 的约束延后），装载完成后必须校验孤儿行。"""
    conn.execute(text("set session_replication_role = replica"))
    try:
        yield
    finally:
        conn.execute(text("set session_replication_role = default"))
        conn.commit()


def orphan_counts(conn) -> dict:
    """返回各外键边的孤儿行数，全部为 0 才算数据一致。"""
    counts = {}
    for child, column, parent in FK_EDGES:
        value = conn.execute(
            text(f"select count(*) from {child} c left join {parent} p on p.id = c.{column} where p.id is null")
        ).scalar()
        counts[f"{child}.{column}->{parent}"] = int(value or 0)
    return counts


@contextmanager
def db(url: str):
    engine = create_engine(url, pool_pre_ping=True, future=True)
    try:
        with engine.connect() as conn:
            yield conn
    finally:
        engine.dispose()


def table_columns(conn, table: str) -> list[str]:
    rows = conn.execute(
        text(
            "select column_name from information_schema.columns "
            "where table_schema = 'public' and table_name = :t order by ordinal_position"
        ),
        {"t": table},
    ).all()
    return [row[0] for row in rows]


def copy_rows(src, dst, table: str, where: str = "", params: dict | None = None, batch: int = 500) -> dict:
    """按主键幂等 upsert：插入计 inserted，覆盖计 updated；向量列按文本传输后转回 vector。"""
    src_cols = table_columns(src, table)
    dst_cols = table_columns(dst, table)
    cols = [c for c in src_cols if c in dst_cols]
    if not cols:
        raise SystemExit(f"table {table} not found on both sides")
    vector_cols = set(VECTOR_COLUMNS.get(table, []))
    select_list = ", ".join(f"{c}::text as {c}" if c in vector_cols else c for c in cols)
    rows = src.execute(text(f"select {select_list} from {table} {where}"), params or {}).mappings().all()

    inserted = updated = 0
    for start in range(0, len(rows), batch):
        for row in rows[start : start + batch]:
            placeholders = []
            values = {}
            for col in cols:
                if col in vector_cols:
                    placeholders.append(f"cast(:{col} as vector)")
                else:
                    placeholders.append(f":{col}")
                values[col] = row[col]
            updates = ", ".join(f"{col} = excluded.{col}" for col in cols if col != "id")
            sql = (
                f"insert into {table} ({', '.join(cols)}) values ({', '.join(placeholders)}) "
                f"on conflict (id) do update set {updates} returning (xmax = 0) as inserted"
            )
            is_insert = dst.execute(text(sql), values).scalar()
            if is_insert:
                inserted += 1
            else:
                updated += 1
    dst.commit()
    return {"table": table, "rows": len(rows), "inserted": inserted, "updated": updated, "skipped": 0}
