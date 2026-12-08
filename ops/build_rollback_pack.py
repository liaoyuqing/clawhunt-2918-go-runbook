"""构建回滚包：固化上一版本标签、上一 Alembic 版本、数据快照指纹与回滚脚本清单。"""

import argparse
import hashlib
import json
import os
import sys

from sqlalchemy import text

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from scripts._common import db, env, iso, mask_url, write_json  # noqa: E402

SCRIPTS = [
    "ops/gateway_cutover.py",
    "ops/freeze.py",
    "ops/maintenance.py",
    "ops/verify_rollback_pack.py",
    "scripts/migrate_delta.py",
    "scripts/reconcile.py",
    "scripts/precheck_db.py",
    "scripts/smoke_test.py",
]


def sha256_of(path: str) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--pack", default="rollback-pack")
    parser.add_argument("--manifest", default="evidence/rollback-manifest.json")
    parser.add_argument("--prev-image", default=os.environ.get("PREV_IMAGE_TAG", "v0.9.3"))
    parser.add_argument("--prev-revision", default="0001_initial")
    args = parser.parse_args()

    os.makedirs(args.pack, exist_ok=True)
    with db(env("CLAW_PROD_DB_URL")) as conn:
        revision = conn.execute(text("select version_num from alembic_version")).scalar()
        snapshot = {
            "captured_at": iso(__import__("datetime").datetime.now().astimezone()),
            "database": mask_url(env("CLAW_PROD_DB_URL")),
            "alembic_revision": revision,
            "tables": {},
        }
        for table in ("members", "events", "registrations", "opportunities", "kb_documents", "miniapp_sessions"):
            snapshot["tables"][table] = int(conn.execute(text(f"select count(*) from {table}")).scalar())

    files = {
        "prev_image.txt": args.prev_image + "\n",
        "prev_revision.txt": (revision or args.prev_revision) + "\n",
        "db_snapshot.json": json.dumps(snapshot, ensure_ascii=False, indent=2) + "\n",
    }
    entries = []
    for name, body in files.items():
        path = os.path.join(args.pack, name)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(body)
        entries.append({"path": path.replace("\\", "/"), "sha256": sha256_of(path), "bytes": os.path.getsize(path)})

    script_entries = [{"path": path.replace("\\", "/"), "sha256": sha256_of(path)} for path in SCRIPTS]

    manifest = {
        "built_at": snapshot["captured_at"],
        "pack_dir": args.pack,
        "prev_image": args.prev_image,
        "prev_revision": revision or args.prev_revision,
        "files": entries,
        "scripts": script_entries,
        "rollback_steps": ["R1 gateway_cutover --to trial", "R2 回退应用镜像", "R3 alembic downgrade",
                           "R4 数据一致性复核", "R5 解冻", "R6 冒烟回归", "R7 公告与登记"],
    }
    write_json(args.manifest, manifest)
    print(f"pack built: {args.pack} files={len(entries)} scripts={len(script_entries)} manifest={args.manifest}")
    for entry in entries:
        print(f"  {entry['path']} {entry['bytes']}B {entry['sha256'][:16]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
