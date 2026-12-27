"""Autonomous Open-Source Scouting & Workroom-Verified Code Self-Evolution Engine.

Scouts trending GitHub repositories (or user-specified owner/repo), distills concrete
architectural & UX patterns, drafts code-level upgrade proposals mapped to this repo,
executes edits inside an isolated workroom with automated test verification, and lets
the user review unified diffs + test reports before atomic merge (with 1-click undo).
"""

from __future__ import annotations

import base64
import json
import re
import threading
import time
import urllib.parse
import urllib.request
import uuid
from pathlib import Path
from typing import TYPE_CHECKING, Any

from elara_omni import file_runtime, workrooms
from elara_omni.config import DATA_DIR, PROJECT_ROOT, resolve_devhub_root
from elara_omni.providers import build_opener, call_channel

if TYPE_CHECKING:
    from elara_omni.engine import OmniEngine

PROPOSALS_FILE = DATA_DIR / "self_evolve_proposals.json"
_REPO_SLUG_RE = re.compile(r"^[A-Za-z0-9_.-]{1,80}/[A-Za-z0-9_.-]{1,100}$")

CURATED_REPOS: list[dict[str, str]] = [
    {
        "repo": "emilkowalski/sonner",
        "category": "前端质感",
        "summary": "丝滑弹簧轻提示、堆叠交互与微动效时长曲线",
    },
    {
        "repo": "shadcn-ui/ui",
        "category": "前端质感",
        "summary": "高一致性无框架锁死组件、卡片层级与键盘无障碍规范",
    },
    {
        "repo": "floating-ui/floating-ui",
        "category": "前端质感",
        "summary": "悬浮弹层/下拉菜单视口碰撞防溢出定位引擎",
    },
    {
        "repo": "microsoft/playwright",
        "category": "质量门禁",
        "summary": "端到端浏览器自动化验收、状态快照与视觉回归门禁",
    },
    {
        "repo": "anthropics/claude-code",
        "category": "Agent 架构",
        "summary": "有界工具循环、精准 diff 编辑、测试验证闭环与上下文压缩",
    },
    {
        "repo": "openai/codex",
        "category": "Agent 架构",
        "summary": "隔离工作区执行、沙箱边界与人工确认合并补丁工作流",
    },
    {
        "repo": "Open-LLM-VTuber/Open-LLM-VTuber",
        "category": "Live2D 伴侣",
        "summary": "开源全离线 Live2D 实时语音交互伴侣，支持打断、表情动作与音频口型同步",
    },
    {
        "repo": "moeru-ai/airi",
        "category": "Live2D / VRM",
        "summary": "自托管全能虚拟伴侣生态（Live2D + VRM + 语音 + 跨端桌面伴侣）",
    },
    {
        "repo": "guansss/pixi-live2d-display",
        "category": "Live2D 引擎",
        "summary": "工业级 PixiJS Live2D Cubism WebGL 渲染引擎、眼动追踪与触摸命中系统",
    },
    {
        "repo": "Misakago/langcore-live2d-studio",
        "category": "单图自制 Live2D",
        "summary": "零 SDK WebGL2 2.5D 角色动画工坊（4×4 Bézier FFD + FK 骨骼 + 摆锤物理）",
    },
    {
        "repo": "pengx17/live2d-forge",
        "category": "单图拆层绑骨",
        "summary": "单张立绘自动语义拆层、遮挡补全与骨骼自动绑定流水线（layer_ir + WebGPU/WebGL）",
    },
    {
        "repo": "zeikar/iki",
        "category": "开源 Live2D 替代",
        "summary": "轻量开源 WebGL2 2D 虚拟形象与自动拆件绑骨替代方案，兼容 AI Agent 口型驱动",
    },
    {
        "repo": "shitagaki-lab/see-through",
        "category": "二次元自动拆层",
        "summary": "SIGGRAPH 单张二次元插画自动深度语义拆层算法，输出可绑骨分层素材",
    },
    {
        "repo": "pipecat-ai/pipecat",
        "category": "实时语音",
        "summary": "全双工流式语音管线、即时打断（barge-in）与低延迟播报",
    },
    {
        "repo": "browser-use/browser-use",
        "category": "电脑操控",
        "summary": "视觉标注 + 结构化 DOM 混合定位与可靠步骤恢复",
    },
    {
        "repo": "mem0ai/mem0",
        "category": "主动记忆",
        "summary": "跨会话自动抽取偏好与事实的多层级个人记忆架构（LongMemEval SOTA）",
    },
    {
        "repo": "letta-ai/letta",
        "category": "状态化伴侣",
        "summary": "仿操作系统分层核心记忆与归档记忆，支持伴侣主动自演化",
    },
    {
        "repo": "getzep/graphiti",
        "category": "时序图谱",
        "summary": "随时间演进的实体关系与习惯偏好时序知识图谱",
    },
    {
        "repo": "johannesjo/super-productivity",
        "category": "智能规划",
        "summary": "本地优先的收件箱、今日时间块与每日收尾复盘工作流",
    },
    {
        "repo": "Deyweaver/DeyWeaver",
        "category": "自然语言日程",
        "summary": "用自然语言描述目标自动拆解排程与动态调整节奏",
    },
]


def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S")


def normalize_repo_slug(raw: str) -> str:
    txt = raw.strip().rstrip("/")
    txt = re.sub(r"^https?://(www\.)?github\.com/", "", txt, flags=re.I)
    txt = txt.removesuffix(".git")
    parts = txt.split("/")
    if len(parts) >= 2:
        txt = f"{parts[0]}/{parts[1]}"
    if not _REPO_SLUG_RE.fullmatch(txt):
        raise ValueError("请输入合法的 GitHub 仓库（如 emilkowalski/sonner 或完整链接）")
    return txt


def fetch_repo_digest(repo_slug: str, *, proxy_url: str = "") -> dict[str, Any]:
    """Fetch public GitHub metadata, README excerpt & latest release notes cleanly."""
    slug = normalize_repo_slug(repo_slug)
    curated = next((c for c in CURATED_REPOS if c["repo"].lower() == slug.lower()), None)
    opener = build_opener("https://api.github.com", proxy_url=proxy_url)
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": "ELARA-Omni-SelfEvolve/0.12",
    }

    meta: dict[str, Any] = {
        "repo": slug,
        "url": f"https://github.com/{slug}",
        "stars": 0,
        "language": "",
        "description": curated["summary"] if curated else "",
        "topics": [],
        "readme_excerpt": "",
        "release_notes": "",
        "fetched_live": False,
    }

    def _get_json(url: str) -> dict[str, Any] | None:
        try:
            req = urllib.request.Request(url, headers=headers)
            with opener.open(req, timeout=8.0) as resp:
                obj = json.loads(resp.read(128 * 1024).decode("utf-8", errors="replace"))
            return obj if isinstance(obj, dict) else None
        except Exception:  # noqa: BLE001
            return None

    info = _get_json(f"https://api.github.com/repos/{slug}")
    if info:
        meta["fetched_live"] = True
        meta["stars"] = int(info.get("stargazers_count") or 0)
        meta["language"] = str(info.get("language") or "")
        meta["description"] = str(info.get("description") or meta["description"])[:400]
        meta["topics"] = [str(t) for t in (info.get("topics") or [])[:10]]

    readme = _get_json(f"https://api.github.com/repos/{slug}/readme")
    if readme and isinstance(readme.get("content"), str):
        try:
            decoded = base64.b64decode(readme["content"]).decode("utf-8", errors="replace")
            meta["readme_excerpt"] = decoded[:5000]
        except ValueError:
            pass

    rel = _get_json(f"https://api.github.com/repos/{slug}/releases/latest")
    if rel:
        tag = str(rel.get("tag_name") or "")
        body = str(rel.get("body") or "")[:1200]
        if tag or body:
            meta["release_notes"] = f"{tag}\n{body}".strip()

    return meta


def search_trending_repos(
    query: str, *, proxy_url: str = "", limit: int = 8
) -> list[dict[str, Any]]:
    """Search GitHub top repositories by keyword sorted by stars, with curated fallback."""
    q = query.strip()
    if not q:
        return [
            {
                "repo": c["repo"],
                "stars": 0,
                "language": "",
                "category": c["category"],
                "description": c["summary"],
                "url": f"https://github.com/{c['repo']}",
            }
            for c in CURATED_REPOS
        ]
    opener = build_opener("https://api.github.com", proxy_url=proxy_url)
    qs = urllib.parse.urlencode({"q": q, "sort": "stars", "order": "desc", "per_page": limit})
    req = urllib.request.Request(
        f"https://api.github.com/search/repositories?{qs}",
        headers={
            "Accept": "application/vnd.github+json",
            "User-Agent": "ELARA-Omni-SelfEvolve/0.12",
        },
    )
    try:
        with opener.open(req, timeout=8.0) as resp:
            data = json.loads(resp.read(128 * 1024).decode("utf-8", errors="replace"))
        items = data.get("items") if isinstance(data, dict) else []
        out: list[dict[str, Any]] = []
        for it in items if isinstance(items, list) else []:
            if not isinstance(it, dict):
                continue
            out.append(
                {
                    "repo": str(it.get("full_name") or ""),
                    "stars": int(it.get("stargazers_count") or 0),
                    "language": str(it.get("language") or ""),
                    "category": "GitHub 热门",
                    "description": str(it.get("description") or "")[:240],
                    "url": str(it.get("html_url") or ""),
                }
            )
        if out:
            return out
    except Exception:  # noqa: BLE001
        pass
    low = q.lower()
    matched = [
        {
            "repo": c["repo"],
            "stars": 0,
            "language": "",
            "category": c["category"],
            "description": c["summary"],
            "url": f"https://github.com/{c['repo']}",
        }
        for c in CURATED_REPOS
        if low in (c["repo"] + " " + c["summary"] + " " + c["category"]).lower()
    ]
    return matched or [
        {
            "repo": c["repo"],
            "stars": 0,
            "language": "",
            "category": c["category"],
            "description": c["summary"],
            "url": f"https://github.com/{c['repo']}",
        }
        for c in CURATED_REPOS[:5]
    ]


def _target_root(target: str) -> Path:
    if target == "developer-hub":
        return workrooms.project(str(resolve_devhub_root()))
    return workrooms.project(str(PROJECT_ROOT))


class SelfEvolutionLab:
    """Manages open-source scouting, code upgrade proposals, isolated trial runs & merge/undo."""

    def __init__(self, engine: OmniEngine) -> None:
        self.engine = engine
        self._lock = threading.Lock()
        self._running: dict[str, threading.Event] = {}

    def _load(self) -> list[dict[str, Any]]:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        if not PROPOSALS_FILE.is_file():
            return []
        try:
            raw = json.loads(PROPOSALS_FILE.read_text(encoding="utf-8"))
            return raw if isinstance(raw, list) else []
        except (OSError, ValueError):
            return []

    def _save(self, items: list[dict[str, Any]]) -> None:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        PROPOSALS_FILE.write_text(
            json.dumps(items[:40], ensure_ascii=False, indent=2), encoding="utf-8"
        )

    def list_proposals(self) -> list[dict[str, Any]]:
        with self._lock:
            return self._load()

    def get_proposal(self, pid: str) -> dict[str, Any] | None:
        with self._lock:
            return next((p for p in self._load() if p.get("id") == pid), None)

    def _update(self, pid: str, **patch: Any) -> dict[str, Any] | None:
        with self._lock:
            items = self._load()
            for it in items:
                if it.get("id") == pid:
                    it.update(patch)
                    it["updated_at"] = _now()
                    self._save(items)
                    return it
        return None

    def delete_proposal(self, pid: str) -> None:
        with self._lock:
            items = [p for p in self._load() if p.get("id") != pid]
            self._save(items)

    def scout_and_propose(
        self, repo_slug: str, *, target: str = "elara-omni", focus: str = ""
    ) -> dict[str, Any]:
        """Fetch an open-source repo and distill a concrete code-level evolution proposal."""
        if target not in ("elara-omni", "developer-hub"):
            target = "elara-omni"
        src = _target_root(target)
        digest = fetch_repo_digest(repo_slug)
        inventory = sorted(workrooms.manifest(src))[:90]

        ch, headers, _ = self.engine.resolve_effective_channel(self.engine.channels.get_active())
        sys_prompt = (
            "你是 ELARA 自主进化架构师。你的任务不是改几句提示词，而是把目标开源项目最值得借鉴的"
            "工程/交互/安全设计精华，转化为可直接落盘到本项目的代码级增量升级方案。\n"
            '仅返回 JSON 对象：{"title":"简短升级标题(<=40字)",'
            '"essence":"吸收的核心精华(<=300字)",'
            '"target_files":["本项目待改动相对路径"],'
            '"implementation_plan":"分步骤具体代码修改方案(<=900字)",'
            '"verify_goal":"必须通过的自动化测试与验收点(<=240字)",'
            '"risk":"low|medium"}。\n'
            "原则：最小改动、不破坏现有功能、不新增重依赖、严禁绕过鉴权与安全边界。"
        )
        user_payload = {
            "source_repo": digest,
            "target_project": target,
            "user_focus": focus.strip()[:300],
            "target_files_sample": inventory,
        }
        resp = call_channel(
            ch,
            sys_prompt,
            [{"role": "user", "content": json.dumps(user_payload, ensure_ascii=False)}],
            [],
            extra_headers=headers,
        )

        parsed: dict[str, Any] = {}
        if not resp.error and resp.text.strip():
            body = resp.text.strip()
            if body.startswith("```"):
                body = body.partition("\n")[2].removesuffix("```").strip()
            try:
                obj = json.loads(body)
                if isinstance(obj, dict):
                    parsed = obj
            except ValueError:
                pass

        pid = f"evo_{uuid.uuid4().hex[:10]}"
        title = str(parsed.get("title") or f"吸收 {digest['repo']} 精华升级 {target}")[:60]
        essence = str(
            parsed.get("essence")
            or digest["description"]
            or f"借鉴 {digest['repo']} 的核心工程模式与交互细节。"
        )[:400]
        fallback_plan = resp.text.strip()[:1200] or "基于仓库核心设计做最小增量代码升级与单测补齐。"
        plan_txt = str(parsed.get("implementation_plan") or fallback_plan)[:1600]
        target_files = [
            str(f) for f in (parsed.get("target_files") or []) if isinstance(f, str)
        ][:10]
        verify_goal = str(
            parsed.get("verify_goal") or "通过工位自动化测试（unittest / node --check）且无回归。"
        )[:300]
        risk = str(parsed.get("risk") or "low")
        if risk not in ("low", "medium", "high"):
            risk = "medium"

        proposal: dict[str, Any] = {
            "id": pid,
            "repo": digest["repo"],
            "repo_url": digest["url"],
            "stars": digest["stars"],
            "fetched_live": digest["fetched_live"],
            "target": target,
            "source": str(src),
            "title": title,
            "essence": essence,
            "target_files": target_files,
            "implementation_plan": plan_txt,
            "verify_goal": verify_goal,
            "risk": risk,
            "status": "proposed",
            "room": "",
            "changes": [],
            "diff_preview": "",
            "tests": None,
            "output": "",
            "merged": None,
            "created_at": _now(),
            "updated_at": _now(),
        }
        with self._lock:
            items = self._load()
            items.insert(0, proposal)
            self._save(items)
        return proposal

    def start_workroom_trial(self, pid: str) -> dict[str, Any]:
        """Run the code evolution proposal in an isolated workroom with automated test checks."""
        prop = self.get_proposal(pid)
        if not prop:
            raise ValueError("进化提案不存在")
        with self._lock:
            if pid in self._running:
                raise ValueError("该进化提案正在隔离工位试改中")
            stop = threading.Event()
            self._running[pid] = stop

        self._update(pid, status="running", output="正在创建隔离工位并记录测试基线…")

        def _worker() -> None:
            try:
                src = workrooms.project(str(prop["source"]))
                before = workrooms.manifest(src)
                root = workrooms.DATA_DIR / "evolve_rooms" / pid
                if root.exists():
                    import shutil

                    shutil.rmtree(root, ignore_errors=True)
                workrooms.save_baseline(root, before)
                room = root / "trial"
                workrooms.prepare(room, src, before)
                self._update(pid, room=str(room))

                ch, headers, route = self.engine.resolve_effective_channel(
                    self.engine.channels.get_active()
                )
                assisted = (
                    self.engine.store.runtime_state(
                        f"{route}|{getattr(ch, 'id', '')}|{getattr(ch, 'model', '')}"
                    )["active"]
                    == "assisted"
                )
                sys_prompt = (
                    "你正在隔离副本工位执行受控代码进化升级。只能修改工位内文件，修改后必须运行 "
                    "run_tests 验证项目测试通过。严禁破坏现有接口、"
                    "严禁引入外部重依赖、严禁修改凭据/密钥。"
                )
                focus_files = ", ".join(prop.get("target_files") or []) or "请先 list_dir 定位"
                task = (
                    f"进化目标：{prop['title']}\n"
                    f"来源开源项目：{prop['repo']}（{prop['essence']}）\n"
                    f"优先关注文件：{focus_files}\n"
                    f"具体实施方案：\n{prop['implementation_plan']}\n"
                    f"验收要求：{prop['verify_goal']}\n"
                    "请先读取目标文件，做最小、高质量的代码改动，并确保测试全部通过。"
                )
                def _on_status(st: dict[str, Any]) -> None:
                    self._update(pid, tests=st.get("tests"))

                ok, answer, stats = file_runtime.run(
                    room,
                    stop,
                    ch,
                    headers,
                    sys_prompt,
                    task,
                    assisted,
                    _on_status,
                )
                changed = workrooms.changes(room, before)
                _, diff_txt = workrooms.diff_files(room, before, source=src, max_chars=12000)
                tests_info = stats.get("tests")
                tests_passed = bool(
                    isinstance(tests_info, dict)
                    and isinstance(tests_info.get("final"), dict)
                    and tests_info["final"].get("ok")
                )
                status = (
                    "verified"
                    if (ok and changed and (tests_passed or not tests_info))
                    else ("needs_review" if changed else "failed")
                )
                self._update(
                    pid,
                    status=status,
                    changes=changed[:100],
                    diff_preview=diff_txt,
                    tests=tests_info,
                    output=answer[:6000] or "试改结束。",
                )
            except Exception as exc:  # noqa: BLE001
                err_msg = f"隔离试改失败：{type(exc).__name__} · {exc}"
                self._update(pid, status="failed", output=err_msg)
            finally:
                with self._lock:
                    self._running.pop(pid, None)

        threading.Thread(target=_worker, name=f"evolve-{pid}", daemon=True).start()
        return self.get_proposal(pid) or prop

    def preview_merge(self, pid: str) -> dict[str, Any]:
        prop = self.get_proposal(pid)
        if not prop or not prop.get("room") or not prop.get("source"):
            raise ValueError("该提案尚未完成隔离工位试改")
        root = workrooms.DATA_DIR / "evolve_rooms" / pid
        before = workrooms.load_baseline(root)
        if before is None:
            raise ValueError("缺少进化基线清单，无法校验合入")
        preview = workrooms.preview_merge(Path(prop["room"]), Path(prop["source"]), before)
        preview["proposal"] = {
            "id": pid,
            "title": prop["title"],
            "repo": prop["repo"],
            "status": prop["status"],
            "tests": prop.get("tests"),
        }
        return preview

    def apply_merge(
        self, pid: str, *, confirmed: bool = False, files: list[str] | None = None
    ) -> dict[str, Any]:
        if not confirmed:
            raise ValueError("合入进化升级前必须显式确认差异（confirmed=true）")
        prop = self.get_proposal(pid)
        if not prop or not prop.get("room") or not prop.get("source"):
            raise ValueError("该提案尚未完成隔离工位试改")
        root = workrooms.DATA_DIR / "evolve_rooms" / pid
        before = workrooms.load_baseline(root)
        if before is None:
            raise ValueError("缺少进化基线清单")
        res = workrooms.apply_merge(
            Path(prop["room"]),
            Path(prop["source"]),
            before,
            files=files,
            backup_root=root,
        )
        self._update(
            pid,
            status="merged",
            merged={
                "at": _now(),
                "count": res["count"],
                "backup_id": res.get("backup_id", ""),
                "undone_at": "",
            },
        )
        return res

    def undo_merge(self, pid: str, *, confirmed: bool = False) -> dict[str, Any]:
        if not confirmed:
            raise ValueError("撤回进化升级前必须显式确认（confirmed=true）")
        prop = self.get_proposal(pid)
        if not prop or not prop.get("source"):
            raise ValueError("进化提案不存在")
        merged = prop.get("merged") or {}
        backup_id = str(merged.get("backup_id") or "")
        if not backup_id or merged.get("undone_at"):
            raise ValueError("该次进化升级无可用备份或已撤回")
        root = workrooms.DATA_DIR / "evolve_rooms" / pid
        res = workrooms.undo_merge(root, backup_id, Path(prop["source"]))
        merged["undone_at"] = _now()
        self._update(pid, status="verified", merged=merged)
        return res
