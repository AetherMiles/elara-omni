"""Offline snapshot, verify, restore & prune CLI for ELARA Omni user data.

Usage:
    python scripts/backup_omni.py create --output backups/omni_20270102
    python scripts/backup_omni.py verify --backup backups/omni_20270102
    python scripts/backup_omni.py restore --backup backups/omni_20270102 --output restored_data
    python scripts/backup_omni.py prune --backup-root backups --keep-last 5
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from elara_omni.backup_service import (  # noqa: E402
    CONTROLLED_ASSET_DIRS,
    CONTROLLED_TOP_FILES,
    FORMAT_VERSION,
    OPTIONAL_SECRET_FILES,
    PRODUCT_ID,
    create_omni_backup,
    list_omni_backups,
    next_backup_destination,
    prune_omni_backups,
    restore_omni_backup,
    validate_omni_backup,
)
from elara_omni.config import DATA_DIR  # noqa: E402

__all__ = [
    "CONTROLLED_ASSET_DIRS",
    "CONTROLLED_TOP_FILES",
    "FORMAT_VERSION",
    "OPTIONAL_SECRET_FILES",
    "PRODUCT_ID",
    "create_omni_backup",
    "list_omni_backups",
    "next_backup_destination",
    "prune_omni_backups",
    "restore_omni_backup",
    "validate_omni_backup",
]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_create = sub.add_parser("create", help="Create a verified ELARA Omni backup snapshot")
    p_create.add_argument("--data-dir", type=Path, default=DATA_DIR)
    p_create.add_argument("--output", type=Path, required=True)
    p_create.add_argument("--include-secrets", action="store_true")

    p_verify = sub.add_parser("verify", help="Verify an existing ELARA Omni backup snapshot")
    p_verify.add_argument("--backup", type=Path, required=True)

    p_restore = sub.add_parser("restore", help="Restore a verified snapshot to a new directory")
    p_restore.add_argument("--backup", type=Path, required=True)
    p_restore.add_argument("--output", type=Path, required=True)

    p_prune = sub.add_parser("prune", help="Remove old backups beyond --keep-last")
    p_prune.add_argument("--backup-root", type=Path, required=True)
    p_prune.add_argument("--keep-last", type=int, default=5)

    args = parser.parse_args()
    if args.cmd == "create":
        res = create_omni_backup(args.data_dir, args.output, include_secrets=args.include_secrets)
        print(
            json.dumps(
                {
                    "ok": True,
                    "action": "create",
                    "output": str(args.output),
                    "file_count": len(res["files"]),
                    "include_secrets": res["include_secrets"],
                },
                ensure_ascii=False,
            )
        )
        return 0
    if args.cmd == "verify":
        res = validate_omni_backup(args.backup)
        print(
            json.dumps(
                {
                    "ok": True,
                    "action": "verify",
                    "backup": str(args.backup),
                    "file_count": len(res["files"]),
                },
                ensure_ascii=False,
            )
        )
        return 0
    if args.cmd == "restore":
        res = restore_omni_backup(args.backup, args.output)
        print(
            json.dumps(
                {
                    "ok": True,
                    "action": "restore",
                    "output": str(args.output),
                    "file_count": len(res["files"]),
                },
                ensure_ascii=False,
            )
        )
        return 0
    if args.cmd == "prune":
        out = prune_omni_backups(args.backup_root, keep_last=args.keep_last)
        print(json.dumps({"ok": True, "action": "prune", **out}, ensure_ascii=False))
        return 0
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
