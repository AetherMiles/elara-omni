"""Per-task directories, upstream file inheritance, diff previews & conflict-checked merge."""

from __future__ import annotations

import difflib
import hashlib
import json
import os
import shutil
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Any

from elara_omni.config import DATA_DIR

BASELINE_FILE = ".baseline_manifest.json"
MERGE_BACKUPS_DIR = ".merge_backups"
MAX_DIFF_FILE_BYTES = 256 * 1024

SKIP = {
    "node_modules",
    "vendor",
    "dist",
    "build",
    "target",
    "data",
    "__pycache__",
    "venv",
    "credentials",
    "secrets",
    "appdata",
    "windows",
    "programdata",
    "program files",
}
EXT = set(
    "txt md rst py js ts jsx tsx html css scss vue svelte go java kt rs c cpp h hpp "
    "cs rb php sh sql xml gradle toml csv json yaml yml svg png jpg webp".split()
)


class MergeConflictError(ValueError):
    """Raised when target source files drifted from the mission baseline before merge."""

    def __init__(self, message: str, conflicts: list[dict[str, Any]]) -> None:
        super().__init__(message)
        self.conflicts = conflicts


def project(raw: str) -> Path:
    p = Path(raw.strip()).expanduser()
    if not p.is_absolute() or str(p).startswith(("\\\\", "//")) or not p.is_dir():
        raise ValueError("请填写本机项目文件夹的绝对路径")
    p = p.resolve()
    home = Path.home().resolve()
    tmp = Path(tempfile.gettempdir()).resolve()
    parts = p.relative_to(tmp).parts if p.is_relative_to(tmp) else p.parts[1:]
    if (
        p == p.parent
        or p == tmp
        or home.is_relative_to(p)
        or p.is_relative_to(DATA_DIR.resolve())
        or any(s.startswith(".") or s.lower() in SKIP for s in parts)
    ):
        raise ValueError("请选择具体项目，不能导入磁盘、用户根目录或私有数据目录")
    return p


def _safe_rel_path(base: Path, rel: str) -> Path:
    parts = rel.replace("\\", "/").split("/")
    if (
        not rel
        or len(rel) > 250
        or any(
            not seg
            or seg.startswith(".")
            or ":" in seg
            or seg != seg.strip(" .")
            or seg.lower() in SKIP
            or Path(seg).is_reserved()
            for seg in parts
        )
    ):
        raise ValueError(f"非法相对路径：{rel}")
    resolved_base = base.resolve()
    target = resolved_base.joinpath(*parts)
    if not target.resolve().is_relative_to(resolved_base) or target.is_symlink():
        raise ValueError(f"路径越界或包含符号链接：{rel}")
    return target


def manifest(folder: Path) -> dict[str, str]:
    result: dict[str, str] = {}
    total = 0
    for parent, dirs, files in os.walk(folder):
        base = Path(parent)
        dirs[:] = [
            d
            for d in dirs
            if not d.startswith(".")
            and d.lower() not in SKIP
            and not (base / d).is_symlink()
            and not (base / d).is_junction()
        ]
        for filename in files:
            item = base / filename
            name = filename.lower()
            if (
                name.startswith(".")
                or item.suffix.lower()[1:] not in EXT
                or any(
                    s in name
                    for s in (
                        "secret",
                        "token",
                        "password",
                        "credential",
                        "key.",
                        "id_rsa",
                        "auth.json",
                        "local.settings",
                        "keystore",
                    )
                )
                or item.is_symlink()
                or not item.is_file()
                or item.stat().st_nlink > 1
            ):
                continue
            total += item.stat().st_size
            if total > 64 * 1024 * 1024 or len(result) >= 2500:
                raise ValueError("项目超过 64 MB 或 2500 个文件，请选择更小的子目录")
            result[item.relative_to(folder).as_posix()] = hashlib.sha256(
                item.read_bytes()
            ).hexdigest()
    return result


def save_baseline(root: Path, before: dict[str, str]) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    path = root / BASELINE_FILE
    path.write_text(json.dumps(before, ensure_ascii=False), encoding="utf8")
    return path


def load_baseline(root: Path) -> dict[str, str] | None:
    path = root / BASELINE_FILE
    if not path.is_file():
        return None
    try:
        raw = json.loads(path.read_text(encoding="utf8"))
        if isinstance(raw, dict):
            return {str(k): str(v) for k, v in raw.items()}
    except (OSError, ValueError):
        pass
    return None


def prepare(room: Path, source: Path | None, before: dict[str, str]) -> None:
    room.mkdir(parents=True, exist_ok=False)
    if source is None:
        return
    for path, digest in before.items():
        src = source / path
        dst = room / path
        if not src.resolve().is_relative_to(source) or src.is_symlink():
            raise ValueError("复制时发现外部链接")
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, dst)
        if hashlib.sha256(dst.read_bytes()).hexdigest() != digest:
            raise ValueError("复制期间源文件发生变化，请重新派活")


def changes(room: Path, before: dict[str, str]) -> list[str]:
    after = manifest(room)
    return [
        ("新增 " if p not in before else "删除 " if p not in after else "修改 ") + p
        for p in sorted(set(before) | set(after))
        if before.get(p) != after.get(p)
    ]


def _read_text_safe(path: Path) -> str | None:
    if not path.exists() or path.is_symlink() or not path.is_file():
        return None
    try:
        with path.open("rb") as f:
            raw = f.read(MAX_DIFF_FILE_BYTES + 1)
    except OSError:
        return None
    if len(raw) > MAX_DIFF_FILE_BYTES or b"\x00" in raw:
        return None
    return raw.decode("utf8", errors="replace")


def _file_sha(path: Path) -> str | None:
    if not path.exists() or path.is_symlink() or not path.is_file():
        return None
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest()
    except OSError:
        return None


def _build_unified_chunk(
    rel: str, op: str, before_txt: str | None, after_txt: str | None
) -> str:
    if before_txt is not None and after_txt is not None:
        lines = list(
            difflib.unified_diff(
                before_txt.splitlines(keepends=True),
                after_txt.splitlines(keepends=True),
                fromfile=f"a/{rel}",
                tofile=f"b/{rel}",
                n=2,
            )
        )
        if lines:
            return "".join(lines)
    return f"--- a/{rel}\n+++ b/{rel}\n@@ ({op}) @@\n"


def diff_files(
    room: Path,
    before: dict[str, str],
    *,
    source: Path | None = None,
    max_chars: int = 10000,
) -> tuple[list[dict[str, Any]], str]:
    """Return structured file change list and bounded unified diff against baseline."""
    after = manifest(room)
    items: list[dict[str, Any]] = []
    chunks: list[str] = []
    total_chars = 0
    for rel in sorted(set(before) | set(after)):
        b_sha = before.get(rel)
        a_sha = after.get(rel)
        if b_sha == a_sha:
            continue
        op = "added" if b_sha is None else "deleted" if a_sha is None else "modified"
        items.append({"path": rel, "op": op, "before_sha": b_sha or "", "after_sha": a_sha or ""})
        if total_chars >= max_chars:
            continue
        before_txt: str | None = "" if op == "added" else None
        if op != "added" and source is not None:
            src_file = source / rel
            if _file_sha(src_file) == b_sha:
                before_txt = _read_text_safe(src_file)
        after_txt: str | None = "" if op == "deleted" else _read_text_safe(room / rel)
        block = _build_unified_chunk(rel, op, before_txt, after_txt)
        if total_chars + len(block) > max_chars:
            remain = max(0, max_chars - total_chars)
            if remain > 64:
                chunks.append(block[:remain] + "\n... (diff truncated)")
            total_chars = max_chars
        else:
            chunks.append(block)
            total_chars += len(block)
    return items, "".join(chunks).strip()


def inherit_changes(
    room: Path,
    parent_rooms: list[tuple[int, Path]],
    before: dict[str, str],
) -> dict[str, Any]:
    """Apply non-conflicting upstream workroom changes into a downstream task workroom."""
    owners: dict[str, tuple[int, str, str]] = {}
    applied: list[dict[str, Any]] = []
    conflicts: list[dict[str, Any]] = []
    resolved_room = room.resolve()

    for task_num, parent_room in parent_rooms:
        if not parent_room.is_dir():
            continue
        resolved_parent = parent_room.resolve()
        p_after = manifest(resolved_parent)
        for rel in sorted(set(before) | set(p_after)):
            b_sha = before.get(rel)
            a_sha = p_after.get(rel)
            if b_sha == a_sha:
                continue
            op = "added" if b_sha is None else "deleted" if a_sha is None else "modified"
            sha_val = a_sha or ""
            if rel in owners:
                prev_task, prev_op, prev_sha = owners[rel]
                if prev_op == op and prev_sha == sha_val:
                    continue
                conflicts.append(
                    {
                        "path": rel,
                        "from_tasks": [prev_task, task_num],
                        "kept_task": prev_task,
                    }
                )
                continue

            dst = _safe_rel_path(resolved_room, rel)
            if op == "deleted":
                if dst.exists() and dst.is_file() and not dst.is_symlink():
                    dst.unlink()
            else:
                src_p = _safe_rel_path(resolved_parent, rel)
                if not src_p.is_file() or src_p.is_symlink():
                    continue
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(src_p, dst)

            owners[rel] = (task_num, op, sha_val)
            applied.append({"path": rel, "op": op, "from_task": task_num})

    return {"applied": applied, "conflicts": conflicts}


def preview_merge(
    room: Path,
    source: Path,
    before: dict[str, str],
    *,
    files: list[str] | None = None,
    max_chars: int = 24000,
) -> dict[str, Any]:
    """Build a read-only diff preview and baseline SHA-256 conflict report before merging."""
    src = project(str(source))
    resolved_room = room.resolve()
    if not resolved_room.is_dir():
        raise ValueError("工位目录不存在，无法预览差异")

    room_after = manifest(resolved_room)
    src_now = manifest(src)
    all_changed = [
        p for p in sorted(set(before) | set(room_after)) if before.get(p) != room_after.get(p)
    ]
    if files is not None:
        if not isinstance(files, list) or not all(isinstance(x, str) for x in files):
            raise ValueError("待合入文件列表格式无效")
        allowed = set(all_changed)
        requested = [x.strip() for x in files if x.strip()]
        invalid = [x for x in requested if x not in allowed]
        if invalid:
            raise ValueError(f"包含未变更或非法文件：{invalid[0]}")
        selected = [p for p in all_changed if p in set(requested)]
    else:
        selected = all_changed

    items: list[dict[str, Any]] = []
    conflicts: list[dict[str, Any]] = []
    chunks: list[str] = []
    total_chars = 0

    for rel in selected:
        b_sha = before.get(rel)
        a_sha = room_after.get(rel)
        s_sha = src_now.get(rel)
        op = "added" if b_sha is None else "deleted" if a_sha is None else "modified"
        already_synced = s_sha == a_sha
        is_conflict = (not already_synced) and (s_sha != b_sha)
        reason = ""
        if is_conflict:
            if op == "added" and s_sha is not None:
                reason = "原项目在派活后已新建同名文件"
            elif s_sha is None:
                reason = "原项目中的基线文件已被删除"
            else:
                reason = "原项目文件在派活后已被修改"
            conflicts.append({"path": rel, "op": op, "reason": reason})

        items.append(
            {
                "path": rel,
                "op": op,
                "already_synced": already_synced,
                "conflict": is_conflict,
                "conflict_reason": reason,
            }
        )

        if total_chars < max_chars and not already_synced:
            before_txt = "" if s_sha is None else _read_text_safe(src / rel)
            after_txt = "" if op == "deleted" else _read_text_safe(resolved_room / rel)
            block = _build_unified_chunk(rel, op, before_txt, after_txt)
            if total_chars + len(block) > max_chars:
                remain = max(0, max_chars - total_chars)
                if remain > 64:
                    chunks.append(block[:remain] + "\n... (diff truncated)")
                total_chars = max_chars
            else:
                chunks.append(block)
                total_chars += len(block)

    pending_count = sum(1 for it in items if not it["already_synced"])
    return {
        "ok": len(conflicts) == 0 and len(items) > 0,
        "source": str(src),
        "room": str(resolved_room),
        "items": items,
        "conflicts": conflicts,
        "pending_count": pending_count,
        "diff": "".join(chunks).strip(),
    }


def apply_merge(
    room: Path,
    source: Path,
    before: dict[str, str],
    *,
    files: list[str] | None = None,
    backup_root: Path | None = None,
) -> dict[str, Any]:
    """Atomically merge verified workroom edits back into source with pre-merge undo backup."""
    preview = preview_merge(room, source, before, files=files)
    if preview["conflicts"]:
        paths = "、".join(c["path"] for c in preview["conflicts"][:4])
        raise MergeConflictError(
            f"原项目存在冲突，已中止合入（未改动任何文件）：{paths}",
            preview["conflicts"],
        )
    if not preview["items"]:
        raise ValueError("没有可合入的文件变更")

    src = Path(preview["source"])
    resolved_room = Path(preview["room"])
    applied: list[dict[str, Any]] = []

    backup_id = ""
    backup_dir: Path | None = None
    backup_entries: list[dict[str, Any]] = []
    if backup_root is not None and preview["pending_count"] > 0:
        room_tag = hashlib.sha1(str(resolved_room).encode()).hexdigest()[:6]
        backup_id = f"mb_{int(time.time())}_{os.getpid()}_{room_tag}"
        backup_dir = backup_root / MERGE_BACKUPS_DIR / backup_id
        (backup_dir / "orig").mkdir(parents=True, exist_ok=True)

    for item in preview["items"]:
        rel = str(item["path"])
        op = str(item["op"])
        if item["already_synced"]:
            applied.append({"path": rel, "op": op, "skipped": True})
            continue

        dst = _safe_rel_path(src, rel)
        current_sha = _file_sha(dst)
        if current_sha != before.get(rel):
            raise MergeConflictError(
                f"合入期间原项目文件发生变化：{rel}",
                [{"path": rel, "op": op, "reason": "合入期间文件被外部修改"}],
            )

        if backup_dir is not None and op in ("modified", "deleted") and dst.is_file():
            orig_dst = _safe_rel_path(backup_dir / "orig", rel)
            orig_dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(dst, orig_dst)

        if op == "deleted":
            if dst.exists() and dst.is_file() and not dst.is_symlink():
                dst.unlink()
            applied.append({"path": rel, "op": "deleted", "skipped": False})
            if backup_dir is not None:
                backup_entries.append({"path": rel, "op": "deleted", "post_sha": ""})
        else:
            room_file = _safe_rel_path(resolved_room, rel)
            if not room_file.is_file() or room_file.is_symlink():
                raise ValueError(f"工位源文件缺失：{rel}")
            data = room_file.read_bytes()
            post_sha = hashlib.sha256(data).hexdigest()
            dst.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(dir=dst.parent, delete=False) as f:
                tmp = Path(f.name)
            try:
                tmp.write_bytes(data)
                if dst.exists():
                    tmp.chmod(dst.stat().st_mode)
                os.replace(tmp, dst)
            finally:
                tmp.unlink(missing_ok=True)
            applied.append({"path": rel, "op": op, "skipped": False})
            if backup_dir is not None:
                backup_entries.append({"path": rel, "op": op, "post_sha": post_sha})

    if backup_dir is not None and backup_entries:
        (backup_dir / "backup_manifest.json").write_text(
            json.dumps(
                {
                    "backup_id": backup_id,
                    "source": str(src),
                    "created_at": time.time(),
                    "items": backup_entries,
                },
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf8",
        )

    return {
        "ok": True,
        "source": str(src),
        "applied": applied,
        "count": sum(1 for a in applied if not a.get("skipped")),
        "backup_id": backup_id if backup_entries else "",
    }


def undo_merge(backup_root: Path, backup_id: str, source: Path) -> dict[str, Any]:
    """Safely roll back a previous apply_merge after verifying post-merge SHA-256 unchanged."""
    if not backup_id or "/" in backup_id or "\\" in backup_id or ".." in backup_id:
        raise ValueError("无效的合入备份编号")
    src = project(str(source))
    bdir = (backup_root / MERGE_BACKUPS_DIR / backup_id).resolve()
    if not bdir.is_relative_to((backup_root / MERGE_BACKUPS_DIR).resolve()) or not bdir.is_dir():
        raise ValueError("未找到对应的合入备份，无法撤回")
    manifest_file = bdir / "backup_manifest.json"
    if not manifest_file.is_file():
        raise ValueError("合入备份清单损坏，无法撤回")
    meta = json.loads(manifest_file.read_text(encoding="utf8"))
    if Path(str(meta.get("source") or "")).resolve() != src:
        raise ValueError("合入备份与当前源项目路径不匹配")

    items = list(meta.get("items") or [])
    if not items:
        raise ValueError("备份清单为空，无需撤回")

    conflicts: list[dict[str, Any]] = []
    for it in items:
        rel = str(it.get("path") or "")
        op = str(it.get("op") or "")
        expected_post = str(it.get("post_sha") or "")
        dst = _safe_rel_path(src, rel)
        cur_sha = _file_sha(dst) or ""
        if cur_sha != expected_post:
            conflicts.append(
                {
                    "path": rel,
                    "op": op,
                    "reason": "合入后该文件在原项目又被修改，已拒绝盲目覆盖",
                }
            )
    if conflicts:
        paths = "、".join(c["path"] for c in conflicts[:4])
        raise MergeConflictError(f"撤回前检测到冲突（未改动任何文件）：{paths}", conflicts)

    restored: list[dict[str, Any]] = []
    for it in items:
        rel = str(it["path"])
        op = str(it["op"])
        dst = _safe_rel_path(src, rel)
        if op == "added":
            if dst.exists() and dst.is_file() and not dst.is_symlink():
                dst.unlink()
            restored.append({"path": rel, "action": "removed_added"})
        else:
            orig_file = _safe_rel_path(bdir / "orig", rel)
            if not orig_file.is_file():
                raise ValueError(f"缺少备份原件：{rel}")
            data = orig_file.read_bytes()
            dst.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(dir=dst.parent, delete=False) as f:
                tmp = Path(f.name)
            try:
                tmp.write_bytes(data)
                if dst.exists():
                    tmp.chmod(dst.stat().st_mode)
                os.replace(tmp, dst)
            finally:
                tmp.unlink(missing_ok=True)
            restored.append({"path": rel, "action": "restored_original"})

    return {"ok": True, "source": str(src), "restored": restored, "count": len(restored)}


def _dir_size_bytes(folder: Path) -> int:
    total = 0
    for root, _, files in os.walk(folder):
        base = Path(root)
        for fn in files:
            p = base / fn
            try:
                if not p.is_symlink():
                    total += p.stat().st_size
            except OSError:
                pass
    return total


def workroom_storage_stats(
    active_ids: set[str], *, keep_recent: int = 3
) -> dict[str, Any]:
    """Report disk footprint of data/workrooms and how many stale dirs can be safely cleaned."""
    base = (DATA_DIR / "workrooms").resolve()
    if not base.is_dir():
        return {
            "total_dirs": 0,
            "total_bytes": 0,
            "cleanable_dirs": 0,
            "cleanable_bytes": 0,
            "keep_recent": keep_recent,
        }
    entries: list[tuple[float, Path, int]] = []
    for child in base.iterdir():
        if not child.is_dir() or child.is_symlink():
            continue
        try:
            mtime = child.stat().st_mtime
        except OSError:
            mtime = 0.0
        entries.append((mtime, child, _dir_size_bytes(child)))
    entries.sort(key=lambda x: x[0], reverse=True)
    inactive = [e for e in entries if e[1].name not in active_ids]
    cleanable = inactive[max(0, keep_recent) :]
    return {
        "total_dirs": len(entries),
        "total_bytes": sum(e[2] for e in entries),
        "cleanable_dirs": len(cleanable),
        "cleanable_bytes": sum(e[2] for e in cleanable),
        "keep_recent": keep_recent,
    }


def cleanup_workrooms(
    active_ids: set[str], *, keep_recent: int = 3
) -> dict[str, Any]:
    """Remove stale completed workroom folders strictly inside DATA_DIR/workrooms."""
    base = (DATA_DIR / "workrooms").resolve()
    if not base.is_dir():
        return {"ok": True, "removed": 0, "kept": 0, "freed_bytes": 0}
    entries: list[tuple[float, Path, int]] = []
    for child in base.iterdir():
        if not child.is_dir() or child.is_symlink():
            continue
        try:
            mtime = child.stat().st_mtime
        except OSError:
            mtime = 0.0
        entries.append((mtime, child, _dir_size_bytes(child)))
    entries.sort(key=lambda x: x[0], reverse=True)
    inactive = [e for e in entries if e[1].name not in active_ids]
    targets = inactive[max(0, keep_recent) :]
    removed = 0
    freed = 0
    for _, folder, sz in targets:
        resolved = folder.resolve()
        if not resolved.is_relative_to(base) or resolved == base:
            continue
        shutil.rmtree(resolved, ignore_errors=True)
        if not resolved.exists():
            removed += 1
            freed += sz
    return {
        "ok": True,
        "removed": removed,
        "kept": len(entries) - removed,
        "freed_bytes": freed,
    }


def isolate_git(room: Path) -> None:
    """Keep CLI project detection inside the copied directory, away from the host repository."""
    binary = shutil.which("git")
    if not binary:
        if any((p / ".git").exists() for p in room.parents):
            raise ValueError("无法隔离外层 Git 仓库")
        return
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    subprocess.run(
        [binary, "init", "--quiet"],
        cwd=room,
        env=env,
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        timeout=10,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
