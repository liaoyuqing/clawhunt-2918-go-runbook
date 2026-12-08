"""回滚后数据校正：把生产库 7 张表按试运行库重新对齐（丢弃切换窗口内的探针写入）。"""

import argparse
import os
import sys

from sqlalchemy import text

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from scripts._common import TABLES, copy_rows, db, env, fk_deferred, mask_url, orphan_counts, write_json  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--confirm", action="store_true", help="必须显式确认：会删除生产库中试运行库不存在的行")
    parser.add_argument("--out", default="evidence/resync-prod.json")
    args = parser.parse_args()
    if not args.confirm:
        raise SystemExit("refusing to run without --confirm")

    src_url, dst_url = env("CLAW_TRIAL_DB_URL"), env("CLAW_PROD_DB_URL")
    deleted, copied = {}, []
    with db(src_url) as src, db(dst_url) as dst:
        with fk_deferred(dst):
            # 先删生产库中源库不存在的行，再按主键全量回拷（父表先于子表）
            for table in TABLES:
                src_ids = {row[0] for row in src.execute(text(f"select id from {table}")).all()}
                existing = [row[0] for row in dst.execute(text(f"select id from {table}")).all()]
                extra = [identifier for identifier in existing if identifier not in src_ids]
                for identifier in extra:
                    dst.execute(text(f"delete from {table} where id = :id"), {"id": identifier})
                copied.append(copy_rows(src, dst, table, "", {}))
                deleted[table] = len(extra)
        orphans = orphan_counts(dst)

    payload = {
        "source": mask_url(src_url),
        "target": mask_url(dst_url),
        "deleted_extra_rows": deleted,
        "copied": copied,
        "fk_orphans": orphans,
        "result": "PASS" if not any(orphans.values()) else "FAIL",
    }
    write_json(args.out, payload)
    print("deleted_extra_rows=%s" % deleted)
    for row in copied:
        print("%-20s rows=%4d inserted=%4d updated=%4d" % (row["table"], row["rows"], row["inserted"], row["updated"]))
    print("fk_orphans=%s" % orphans)
    return 0 if not any(orphans.values()) else 4


if __name__ == "__main__":
    raise SystemExit(main())
