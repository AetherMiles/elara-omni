"""Per-task directories, with explicit opt-in to import a limited project snapshot."""

from __future__ import annotations

import hashlib
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

from elara_omni.config import DATA_DIR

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
