"""终次增量迁移：把水位线之后的行从试运行库幂等写入生产库，并输出可核对的迁移日志。"""

import argparse
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from scripts._common import TABLES, copy_rows, db, env, fk_deferred, mask_url, orphan_counts, write_json  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--source", default="trial")
    parser.add_argument("--target", default="prod")
    parser.add_argument("--watermark", default="evidence/watermark.txt")
    parser.add_argument("--batch", type=int, default=500)
    parser.add_argument("--out", default="evidence/migrate-delta.json")
    args = parser.parse_args()

    with open(args.watermark, "r", encoding="utf-8") as handle:
        watermark = handle.read().strip()

    src_url, dst_url = env("CLAW_TRIAL_DB_URL"), env("CLAW_PROD_DB_URL")
    started = time.perf_counter()
    results, errors = [], []
    with db(src_url) as src, db(dst_url) as dst:
        with fk_deferred(dst):
            for table in TABLES:
                try:
                    results.append(copy_rows(src, dst, table, "where updated_at > :wm", {"wm": watermark}, batch=args.batch))
                except Exception as exc:  # 单表失败记录后继续，便于判定 No-Go
                    errors.append({"table": table, "error": str(exc)})
        orphans = orphan_counts(dst) if not errors else {}
    elapsed = round(time.perf_counter() - started, 2)

    for row in results:
        print(f"{row['table']:20s} rows={row['rows']:4d} inserted={row['inserted']:4d} updated={row['updated']:3d}")

    payload = {
        "source": mask_url(src_url),
        "target": mask_url(dst_url),
        "watermark": watermark,
        "batch": args.batch,
        "tables": results,
        "errors": errors,
        "elapsed_seconds": elapsed,
        "skip": 0,
        "retry": 0,
        "fk_orphans": orphans,
    }
    write_json(args.out, payload)
    print(f"elapsed_seconds={elapsed} errors={len(errors)} fk_orphans={orphans}")
    return 0 if not errors and not any(orphans.values()) else 3


if __name__ == "__main__":
    raise SystemExit(main())
