"""初始全量：把水位线之前的行从试运行库装入生产库（切换前 24 小时执行一次）。"""

import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from scripts._common import TABLES, copy_rows, db, env, fk_deferred, mask_url, orphan_counts, write_json  # noqa: E402

WATERMARK = "2026-12-08T03:00:00+08:00"


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--watermark", default=WATERMARK)
    parser.add_argument("--out", default="evidence/full-load.json")
    args = parser.parse_args()

    src_url, dst_url = env("CLAW_TRIAL_DB_URL"), env("CLAW_PROD_DB_URL")
    results = []
    with db(src_url) as src, db(dst_url) as dst:
        with fk_deferred(dst):
            for table in TABLES:
                results.append(copy_rows(src, dst, table, "where updated_at <= :wm", {"wm": args.watermark}))
        orphans = orphan_counts(dst)
    for row in results:
        print(f"{row['table']:20s} rows={row['rows']:4d} inserted={row['inserted']:4d} updated={row['updated']:3d}")

    with open("evidence/watermark.txt", "w", encoding="utf-8") as handle:
        handle.write(args.watermark + "\n")

    payload = {
        "source": mask_url(src_url),
        "target": mask_url(dst_url),
        "watermark": args.watermark,
        "tables": results,
        "total_rows": sum(r["rows"] for r in results),
        "fk_orphans": orphans,
    }
    write_json(args.out, payload)
    print(json.dumps({"total_rows": payload["total_rows"], "fk_orphans": orphans}, ensure_ascii=False))
    return 0 if not any(orphans.values()) else 4


if __name__ == "__main__":
    raise SystemExit(main())
