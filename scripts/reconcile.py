"""数据核对：逐表比对计数、行校验和、金额合计、软删除计数与最大更新时间，差异必须为 0。"""

import argparse
import hashlib
import json
import os
import sys
import uuid
from datetime import datetime

from sqlalchemy import text

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from scripts._common import (  # noqa: E402
    MONEY_COLUMNS,
    TABLES,
    VECTOR_COLUMNS,
    db,
    env,
    iso,
    mask_url,
    orphan_counts,
    table_columns,
    write_json,
)


def normalize(value):
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, uuid.UUID):
        return str(value)
    return value


def snapshot(conn, table: str) -> dict:
    cols = table_columns(conn, table)
    vector_cols = set(VECTOR_COLUMNS.get(table, []))
    money_cols = MONEY_COLUMNS.get(table, [])
    select_list = ", ".join(f"{c}::text as {c}" if c in vector_cols else c for c in cols)
    rows = conn.execute(text(f"select {select_list} from {table} order by id")).mappings().all()

    digest = hashlib.sha256()
    deleted = 0
    money = {col: 0 for col in money_cols}
    max_updated = None
    for row in rows:
        parts = []
        for col in cols:
            value = row[col]
            if col == "deleted_at" and value is not None:
                deleted += 1
            if col in money and value is not None:
                money[col] += int(value)
            parts.append(f"{col}={normalize(value)}")
        digest.update("|".join(parts).encode("utf-8"))
        if row.get("updated_at") and (max_updated is None or row["updated_at"] > max_updated):
            max_updated = row["updated_at"]
    return {
        "count": len(rows),
        "deleted": deleted,
        "checksum": digest.hexdigest(),
        "money": money,
        "max_updated_at": iso(max_updated) if isinstance(max_updated, datetime) else None,
    }


def compare(table: str, src: dict, dst: dict) -> dict:
    diffs = []
    for field in ("count", "deleted"):
        if src[field] != dst[field]:
            diffs.append({"field": field, "source": src[field], "target": dst[field], "delta": dst[field] - src[field]})
    if src["checksum"] != dst["checksum"]:
        diffs.append({"field": "checksum", "source": src["checksum"][:16], "target": dst["checksum"][:16], "delta": 1})
    for col, value in src["money"].items():
        if dst["money"].get(col, 0) != value:
            diffs.append({"field": f"money.{col}", "source": value, "target": dst["money"].get(col, 0),
                          "delta": dst["money"].get(col, 0) - value})
    if src["max_updated_at"] and dst["max_updated_at"]:
        if datetime.fromisoformat(dst["max_updated_at"]) < datetime.fromisoformat(src["max_updated_at"]):
            diffs.append({"field": "max_updated_at", "source": src["max_updated_at"], "target": dst["max_updated_at"], "delta": 1})
    elif src["max_updated_at"] != dst["max_updated_at"]:
        diffs.append({"field": "max_updated_at", "source": src["max_updated_at"], "target": dst["max_updated_at"], "delta": 1})
    return {"table": table, "source": src, "target": dst, "diffs": diffs, "ok": not diffs}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--strict", action="store_true")
    parser.add_argument("--tables", default=",".join(TABLES))
    parser.add_argument("--out", default="evidence/reconcile-g1.json")
    parser.add_argument("--inject-diff", default=None, help="负向演练：对指定表注入一条计数差异，用于证明判据会变红")
    args = parser.parse_args()
    tables = [t.strip() for t in args.tables.split(",") if t.strip()]

    src_url, dst_url = env("CLAW_TRIAL_DB_URL"), env("CLAW_PROD_DB_URL")
    results = []
    with db(src_url) as src, db(dst_url) as dst:
        for table in tables:
            results.append(compare(table, snapshot(src, table), snapshot(dst, table)))
        orphans = orphan_counts(dst)

    injected = None
    if args.inject_diff:
        for item in results:
            if item["table"] == args.inject_diff:
                item["diffs"].append({"field": "count", "source": item["source"]["count"],
                                      "target": item["source"]["count"] - 1, "delta": -1})
                item["ok"] = False
                injected = args.inject_diff

    total_diff = sum(len(item["diffs"]) for item in results) + sum(1 for value in orphans.values() if value)
    for item in results:
        status = "OK" if item["ok"] else "DIFF"
        print(f"{item['table']:20s} count={item['source']['count']:4d}/{item['target']['count']:4d} "
              f"checksum={'same' if item['source']['checksum'] == item['target']['checksum'] else 'DIFF'} "
              f"deleted={item['source']['deleted']}/{item['target']['deleted']} "
              f"max_updated={item['source']['max_updated_at']} status={status}")
        for diff in item["diffs"]:
            print(f"  - {diff['field']}: source={diff['source']} target={diff['target']}")

    payload = {
        "source": mask_url(src_url),
        "target": mask_url(dst_url),
        "strict": args.strict,
        "tables": results,
        "total_diff": total_diff,
        "fk_orphans": orphans,
        "injected_diff": injected,
        "checked_at": iso(datetime.now().astimezone()),
        "result": "PASS" if total_diff == 0 else "FAIL",
    }
    write_json(args.out, payload)
    print(f"fk_orphans={orphans}")
    print(f"total_diff={total_diff} injected={injected} result={payload['result']}")
    return 0 if total_diff == 0 else 4


if __name__ == "__main__":
    raise SystemExit(main())
