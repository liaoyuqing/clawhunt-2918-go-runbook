"""回滚包核验：清单内每个文件存在、大小与 SHA-256 一致，任一不符即失败（差异必须为 0）。"""

import argparse
import hashlib
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from scripts._common import iso, read_json, write_json  # noqa: E402


def sha256_of(path: str) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--manifest", default="evidence/rollback-manifest.json")
    parser.add_argument("--pack", default="rollback-pack")
    parser.add_argument("--out", default="evidence/rollback-verify.json")
    args = parser.parse_args()

    manifest = read_json(args.manifest)
    rows = []
    for entry in manifest["files"]:
        path = os.path.join(args.pack, os.path.basename(entry["path"]))
        ok = os.path.exists(path) and os.path.getsize(path) == entry["bytes"] and sha256_of(path) == entry["sha256"]
        rows.append({"path": path, "ok": ok, "expected": entry["sha256"][:16],
                     "actual": sha256_of(path)[:16] if os.path.exists(path) else None})
    for entry in manifest["scripts"]:
        ok = os.path.exists(entry["path"]) and sha256_of(entry["path"]) == entry["sha256"]
        rows.append({"path": entry["path"], "ok": ok, "expected": entry["sha256"][:16],
                     "actual": sha256_of(entry["path"])[:16] if os.path.exists(entry["path"]) else None})

    for row in rows:
        print(f"[{'OK' if row['ok'] else 'MISMATCH'}] {row['path']} expected={row['expected']} actual={row['actual']}")
    failed = sum(1 for row in rows if not row["ok"])
    payload = {"checked_at": iso(__import__("datetime").datetime.now().astimezone()),
               "manifest": args.manifest, "rows": rows, "failed": failed,
               "result": "PASS" if failed == 0 else "FAIL"}
    write_json(args.out, payload)
    print(f"failed={failed} result={payload['result']}")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
