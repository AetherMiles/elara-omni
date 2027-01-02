"""Offline snapshot, verify, restore & prune tool for ELARA Omni user data.

Safely snapshots `data/elara_omni.sqlite3` (via SQLite online backup API normalized to
DELETE journal), user avatars/rig2d projects, bots, cortex memory, settings, skills,
calibrated Mobile Pilot key profiles, and user plugins — while strictly excluding large
rebuildable caches (`apk_cache/`, `tts_cache/`, `models/`, `mobile_pilot/recordings/`,
`workrooms/`) and (by default) auth secrets unless `--include-secrets` is passed.

Usage:
    python scripts/backup_omni.py create --output backups/omni_20270102
    python scripts/backup_omni.py verify --backup backups/omni_20270102
    python scripts/backup_omni.py restore --backup backups/omni_20270102 --output restored_data
    python scripts/backup_omni.py prune --backup-root backups --keep-last 5
"""

from __future__ import annotations

import argparse
import contextlib
import hashlib
import json
import shutil
import sqlite3
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from elara_omni import VERSION  # noqa: E402
from elara_omni.config import DATA_DIR  # noqa: E402

FORMAT_VERSION = 1
PRODUCT_ID = "elara-omni"

CONTROLLED_TOP_FILES: tuple[str, ...] = (
    "active_avatar.json",
    "bots.json",
    "cortex_facts.json",
    "cortex_profile.json",
    "lessons.json",
    "mcp_servers.json",
    "memory.md",
    "model_channels.json",
    "phone_control.json",
    "self_evolve_proposals.json",
    "settings.json",
    "skills.json",
    "structured_facts.json",
    "traces.jsonl",
)

OPTIONAL_SECRET_FILES: tuple[str, ...] = (
    "agent_credentials.json",
    "deepseek_account.json",
    "dsh_account_patch.yml",
)

CONTROLLED_ASSET_DIRS: tuple[str, ...] = (
    "avatars",
    "feature_plugins",
    "plugins",
    "mobile_pilot/profiles",
)


def _checksum(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _regular_files(root: Path) -> list[Path]:
    if root.is_symlink():
        raise ValueError(f"Symlink directory rejected: {root}")
    out: list[Path] = []
    if not root.exists():
        return out
    for item in sorted(root.rglob("*")):
        if item.is_symlink():
            raise ValueError(f"Symlink rejected in backup tree: {item}")
        if item.is_file():
            out.append(item)
        elif not item.is_dir():
            raise ValueError(f"Special file rejected in backup tree: {item}")
    return out


def _ensure_new_dir(path: Path) -> None:
    if path.exists() or path.is_symlink():
        raise FileExistsError(f"Destination already exists: {path}")
    if not path.parent.is_dir() or path.parent.is_symlink():
        raise ValueError(f"Destination parent must be an existing directory: {path.parent}")


def _verify_sqlite(db_path: Path) -> None:
    with contextlib.closing(
        sqlite3.connect(db_path.resolve().as_uri() + "?mode=ro", uri=True)
    ) as conn:
        if conn.execute("PRAGMA integrity_check").fetchone() != ("ok",):
            raise ValueError("SQLite PRAGMA integrity_check failed")
        if conn.execute("PRAGMA foreign_key_check").fetchall():
            raise ValueError("SQLite PRAGMA foreign_key_check failed")


def _is_allowed_key(key: str, *, include_secrets: bool) -> bool:
    if not key or key.startswith("/") or "\\" in key or ".." in key.split("/"):
        return False
    if key == "elara_omni.sqlite3" or key in CONTROLLED_TOP_FILES:
        return True
    if include_secrets and key in OPTIONAL_SECRET_FILES:
        return True
    return any(key.startswith(f"{d}/") for d in CONTROLLED_ASSET_DIRS)


def create_omni_backup(
    data_dir: Path,
    destination: Path,
    *,
    include_secrets: bool = False,
) -> dict[str, Any]:
    """Create a verified offline snapshot of ELARA Omni user data."""
    if data_dir.is_symlink() or not data_dir.is_dir():
        raise ValueError(f"Invalid data_dir: {data_dir}")
    data_dir = data_dir.resolve()
    destination = destination.absolute()
    _ensure_new_dir(destination)
    if destination.resolve().is_relative_to(data_dir):
        raise ValueError("Backup destination must be outside live data_dir")

    source_db = data_dir / "elara_omni.sqlite3"
    if not source_db.is_file() or source_db.is_symlink():
        raise ValueError(f"Expected elara_omni.sqlite3 in {data_dir}")

    destination.mkdir(parents=False)
    target_db = destination / "elara_omni.sqlite3"
    with (
        contextlib.closing(sqlite3.connect(str(source_db), timeout=15.0)) as src_conn,
        contextlib.closing(sqlite3.connect(str(target_db))) as dst_conn,
    ):
        src_conn.backup(dst_conn)
        dst_conn.execute("PRAGMA journal_mode=DELETE")
    _verify_sqlite(target_db)

    top_files = list(CONTROLLED_TOP_FILES)
    if include_secrets:
        top_files.extend(OPTIONAL_SECRET_FILES)
    for fname in top_files:
        src = data_dir / fname
        if src.is_symlink():
            raise ValueError(f"Symlink file rejected: {fname}")
        if src.is_file():
            shutil.copyfile(src, destination / fname)

    for rel_dir in CONTROLLED_ASSET_DIRS:
        src_dir = data_dir / rel_dir
        if src_dir.is_symlink():
            raise ValueError(f"Symlink asset directory rejected: {rel_dir}")
        if not src_dir.is_dir():
            continue
        for src_file in _regular_files(src_dir):
            rel = src_file.relative_to(data_dir)
            dst_file = destination / rel
            dst_file.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src_file, dst_file)

    manifest = {
        "format_version": FORMAT_VERSION,
        "product": PRODUCT_ID,
        "application_version": VERSION,
        "created_at": datetime.now(UTC).isoformat(),
        "include_secrets": bool(include_secrets),
        "files": [
            {
                "path": item.relative_to(destination).as_posix(),
                "size": item.stat().st_size,
                "sha256": _checksum(item),
            }
            for item in _regular_files(destination)
        ],
    }
    (destination / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return manifest


def validate_omni_backup(source: Path) -> dict[str, Any]:
    """Verify manifest integrity, SHA-256 checksums, path allowlist, and SQLite health."""
    paths = _regular_files(source)
    manifest_path = source / "manifest.json"
    if not manifest_path.is_file():
        raise ValueError("Missing manifest.json")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if not isinstance(manifest, dict) or manifest.get("product") != PRODUCT_ID:
        raise ValueError("Not a valid ELARA Omni backup manifest")
    if manifest.get("format_version") != FORMAT_VERSION:
        raise ValueError("Unsupported backup format_version")
    include_secrets = bool(manifest.get("include_secrets", False))
    files = manifest.get("files")
    if not isinstance(files, list):
        raise ValueError("Invalid manifest files list")

    expected: set[str] = set()
    root_resolved = source.resolve()
    for rec in files:
        if not isinstance(rec, dict):
            raise ValueError("Invalid file record")
        key = str(rec.get("path") or "")
        size = rec.get("size")
        digest = str(rec.get("sha256") or "")
        if not _is_allowed_key(key, include_secrets=include_secrets):
            raise ValueError(f"Disallowed backup path: {key!r}")
        if key in expected:
            raise ValueError(f"Duplicate manifest path: {key!r}")
        target = (root_resolved / key).resolve()
        if not target.is_relative_to(root_resolved) or not target.is_file():
            raise ValueError(f"Missing or escaped backup file: {key!r}")
        if type(size) is not int or target.stat().st_size != size or _checksum(target) != digest:
            raise ValueError(f"Checksum mismatch for {key!r}")
        expected.add(key)

    actual = {p.relative_to(source).as_posix() for p in paths} - {"manifest.json"}
    if expected != actual or "elara_omni.sqlite3" not in expected:
        raise ValueError("Manifest file list does not match directory contents")
    _verify_sqlite(source / "elara_omni.sqlite3")
    return manifest


def restore_omni_backup(source: Path, destination: Path) -> dict[str, Any]:
    """Validate and restore an ELARA Omni snapshot into a brand-new directory."""
    _ensure_new_dir(destination)
    if destination.resolve().is_relative_to(source.resolve()):
        raise ValueError("Restore destination must be outside backup source")
    manifest = validate_omni_backup(source)
    destination.mkdir(parents=False)
    for rec in manifest["files"]:
        key = str(rec["path"])
        target = destination / key
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source / key, target)
    _verify_sqlite(destination / "elara_omni.sqlite3")
    return manifest


def prune_omni_backups(backup_root: Path, keep_last: int = 5) -> dict[str, Any]:
    """Prune old verified ELARA Omni backup directories beyond `keep_last`."""
    if keep_last < 1:
        raise ValueError("keep_last must be >= 1")
    if backup_root.is_symlink() or not backup_root.is_dir():
        raise ValueError(f"Invalid backup_root: {backup_root}")
    candidates: list[tuple[str, Path]] = []
    for child in sorted(backup_root.resolve().iterdir()):
        if child.is_symlink() or not child.is_dir():
            continue
        mf = child / "manifest.json"
        if not mf.is_file() or mf.is_symlink():
            continue
        try:
            raw = json.loads(mf.read_text(encoding="utf-8"))
            if raw.get("product") == PRODUCT_ID and raw.get("format_version") == FORMAT_VERSION:
                candidates.append((str(raw.get("created_at") or ""), child))
        except (OSError, ValueError):
            continue
    candidates.sort(key=lambda item: (item[0], item[1].name), reverse=True)
    kept = [p.name for _, p in candidates[:keep_last]]
    removed: list[str] = []
    for _, old_dir in candidates[keep_last:]:
        shutil.rmtree(old_dir)
        removed.append(old_dir.name)
    return {"kept": kept, "removed": removed}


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
                    "files": len(res["files"]),
                    "include_secrets": res["include_secrets"],
                    "output": str(args.output.resolve()),
                },
                ensure_ascii=False,
            )
        )
    elif args.cmd == "verify":
        res = validate_omni_backup(args.backup)
        print(json.dumps({"ok": True, "files": len(res["files"])}, ensure_ascii=False))
    elif args.cmd == "restore":
        res = restore_omni_backup(args.backup, args.output)
        print(
            json.dumps(
                {"ok": True, "files": len(res["files"]), "output": str(args.output.resolve())},
                ensure_ascii=False,
            )
        )
    elif args.cmd == "prune":
        res = prune_omni_backups(args.backup_root, keep_last=args.keep_last)
        print(json.dumps({"ok": True, **res}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
