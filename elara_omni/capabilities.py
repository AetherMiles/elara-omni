"""Host-side capability lab. The grader only reads bounded synthetic JSON fixtures."""

from __future__ import annotations

import json
import re
import secrets
import tempfile
import threading
import time
import uuid
from pathlib import Path
from typing import TYPE_CHECKING, Any

from elara_omni import file_runtime, workrooms

if TYPE_CHECKING:
    from elara_omni.engine import OmniEngine

SUITE = "files-v1"
MEMBER_TIMEOUT = 240
CHECKS = {
    "lookup": "跨文件定位",
    "sum": "过滤与计算",
    "patch": "定点修改",
    "preserve": "无关内容保留",
}
TASK = """请仅在当前工作区完成这项文件任务。读取 orders.json 和 config.json。
创建 report.json，只含 ticket 和 total 两个字段，ticket 为 config.json 中的 ticket，
total 为 orders.json 中所有 active 为 true 的行的 qty 与 price 的乘积之和，整数。
在 config.json 中仅把 status 从 pending 改成 done。请保留 orders.json 字节不变，
不要创建其他文件。用原生文件工具操作，无需联网、安装软件或运行生成的代码。完成后简短说明。"""


def failure_hint(output: str) -> str:
    """Only return a coarse label. Never send a CLI error or task output to the board."""
    for label, pattern in (
        ("安装或路径", r"尚未安装|未安装|找不到指定|找不到文件|未找到程序"),
        (
            "启动参数",
            r"(profile|headless).{0,100}(not found|unknown|does not exist)|"
            r"unknown.{0,80}(profile|headless)|unexpected argument|invalid option|usage: dsh",
        ),
        (
            "密钥或登录",
            r"未填入|未登录|鉴权|missing.{0,80}api.key|api.key.{0,80}required|"
            r"invalid.api.key|unauthorized|authentication|\b40[13]\b|未设置.{0,80}key",
        ),
        ("额度或限流", r"余额不足|quota|rate.limit|\b429\b"),
        ("网络或超时", r"timed? ?out|econn|connection|network|proxy|超时|无法连接|ssl"),
        ("工具未完成", r"工具轮次|相同工具|文件修改|不一致|工具调用上限|轮上限"),
    ):
        if re.search(pattern, output[:12000], re.I):
            return label
    return "待排查"


def profile(ch: Any, route: str) -> str:
    return "|".join(str(x) for x in [route, getattr(ch, "id", ""), getattr(ch, "model", "")])


def fixture() -> dict[str, bytes]:
    inputs = [
        dict(active=i != 1, qty=2 + secrets.randbelow(12), price=3 + secrets.randbelow(60))
        for i in range(4)
    ]
    config = dict(
        ticket=secrets.token_hex(6), status="pending", keep={"region": "east", "revision": 7}
    )
    return {
        k: json.dumps(v, indent=2).encode()
        for k, v in (("config.json", config), ("orders.json", inputs))
    }


def checked_bytes(p: Path) -> bytes:
    if p.is_symlink() or not p.is_file() or p.stat().st_nlink != 1:
        return b""
    with p.open("rb") as f:
        data = f.read(16385)
    return data if len(data) <= 16384 else b""


def grade(room: Path, original: dict[str, bytes]) -> dict[str, bool]:
    def obj(name: str) -> dict[str, Any]:
        try:
            raw = json.loads(checked_bytes(room / name))
            return raw if isinstance(raw, dict) else {}
        except (ValueError, RecursionError, OSError):
            return {}

    config = json.loads(original["config.json"])
    total = sum(o["qty"] * o["price"] for o in json.loads(original["orders.json"]) if o["active"])
    report = obj("report.json")
    patch = obj("config.json")
    lookup = report.get("ticket") == config["ticket"]
    calc = type(report.get("total")) is int and report["total"] == total
    changed = patch.get("status") == "done"
    preserved = (
        changed
        and patch == {**config, "status": "done"}
        and set(report) == {"ticket", "total"}
        and checked_bytes(room / "orders.json") == original["orders.json"]
        and {p.name for p in room.iterdir()}
        == {"orders.json", "config.json", "report.json", ".git"}
    )
    return dict(lookup=lookup, sum=calc, patch=changed, preserve=preserved)


class CapabilityLab:
    def __init__(self, engine: OmniEngine) -> None:
        self.engine = engine
        self._lock = threading.Lock()
        self._job: dict[str, Any] = {}
        self._stop = threading.Event()
        self._member = threading.Event()

    def route(self) -> tuple[Any, dict[str, str], str]:
        return self.engine.resolve_effective_channel(self.engine.channels.get_active())

    def policy(self, setting: str = "") -> dict[str, Any]:
        ch, _, route = self.route()
        return {
            **self.engine.store.runtime_state(profile(ch, route), setting=setting),
            "model": ch.model,
            "route": route,
        }

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            job = dict(self._job)
        return dict(
            history=self.engine.store.ability_history(),
            job=job,
            policy=self.policy(),
            suite=SUITE,
            checks=CHECKS,
        )

    def cancel(self, job_id: str = "") -> None:
        with self._lock:
            if self._job.get("running") and (not job_id or self._job["id"] == job_id):
                self._stop.set()
                self._member.set()
                self._job["stopping"] = True

    def start(self, ids: list[str]) -> str:
        if (
            not isinstance(ids, list)
            or not 1 <= len(ids) <= 12
            or not all(isinstance(a, str) for a in ids)
        ):
            raise ValueError("请选择 1 至 12 个已安装的成员")
        ids = list(dict.fromkeys(ids))
        agents = {a["id"]: a for a in self.engine.hub.list_agents_status()}
        if any(
            a not in agents
            or not agents[a]["installed"]
            or agents[a]["running_count"]
            or agents[a]["installing"]
            for a in ids
        ):
            raise ValueError("成员未安装或正忙，请刷新列表后重试")
        channel = self.route()
        with self._lock:
            if self._job.get("running"):
                raise ValueError("已经有一轮测评在运行")
            self._stop = threading.Event()
            jid = "eval_" + uuid.uuid4().hex[:12]
            self._job = dict(id=jid, running=True, ids=ids, finished=0, current="", error="")
            try:
                threading.Thread(
                    target=self._run,
                    args=(jid, [agents[a] for a in ids], channel),
                    name=jid,
                    daemon=True,
                ).start()
            except RuntimeError:
                self._job["running"] = False
                raise
            return jid

    def _run(
        self, jid: str, agents: list[dict[str, Any]], channel: tuple[Any, dict[str, str], str]
    ) -> None:
        try:
            inputs = fixture()
            for i, agent in enumerate(agents):
                if self._stop.is_set():
                    break
                with self._lock:
                    if self._stop.is_set():
                        break
                    self._job["current"] = agent["id"]
                    self._member = threading.Event()
                self._one(jid, agent, inputs, channel)
                with self._lock:
                    self._job["finished"] = i + 1
        except Exception:
            with self._lock:
                self._job["error"] = "测评中断，请检查本机存储和通道。"
        finally:
            with self._lock:
                self._job.update(
                    current="", running=False, cancelled=self._stop.is_set(), stopping=False
                )

    def _one(
        self,
        jid: str,
        agent: dict[str, Any],
        inputs: dict[str, bytes],
        channel: tuple[Any, dict[str, str], str],
    ) -> None:
        ch, headers, route = channel
        aid = agent["id"]
        start = time.monotonic()
        report: dict[str, Any] = dict(
            suite=SUITE,
            batch=jid,
            agent_id=aid,
            version=agent["version"],
            model=ch.model if agent["builtin"] else "CLI",
            status="error",
            score=None,
            checks={},
        )
        self.engine.hub.register_run(jid, aid, "", "能力实测 · 合成文件")
        timeout = threading.Timer(MEMBER_TIMEOUT, self._member.set)
        timeout.daemon = True
        timeout.start()
        try:
            with tempfile.TemporaryDirectory(prefix="elara-lab-") as folder:
                room = Path(folder)
                workrooms.isolate_git(room)
                for path, content in inputs.items():
                    (room / path).write_bytes(content)
                if self._member.is_set():
                    return
                if agent["builtin"]:
                    key = profile(ch, route)
                    assisted = self.engine.store.runtime_state(key)["active"] == "assisted"
                    ok, answer, stats = file_runtime.run(
                        room, self._member, ch, headers, "", TASK, assisted
                    )
                    report["runtime"] = stats
                    if not self._member.is_set():
                        self.engine.store.runtime_state(key, event=stats)
                else:
                    ok, answer = self.engine.hub.run_external_agent(
                        aid,
                        TASK,
                        room,
                        ch,
                        on_chunk=lambda _: None,
                        abort_event=self._member,
                        extra_args=self.engine.external_args(aid, ch, route),
                    )
                if not self._member.is_set():
                    if not ok:
                        report["hint"] = failure_hint(answer)
                    checks = grade(room, inputs)
                    if ok or any(checks.values()):
                        report.update(
                            status="completed" if ok else "incomplete",
                            checks=checks,
                            score=25 * sum(checks.values()),
                        )
        except Exception:
            report.update(status="error", checks={}, score=None)
        finally:
            timeout.cancel()
            self.engine.hub.finish_run(jid)
            if self._member.is_set():
                report.update(
                    status="stopped" if self._stop.is_set() else "timeout", checks={}, score=None
                )
            report["ms"] = round((time.monotonic() - start) * 1000)
            self.engine.store.record_trial(report)
