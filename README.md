# ELARA Omni (v0.10.0)

独立跨端、可不断进化的全能 AI 助手、多 Agent ACP 枢纽、Skydive 实时语音看屏操控与 Android 移动伴侣（与 [Developer Hub](https://github.com/AetherMiles/developer-hub) 双向联动）。

进入 [蜂巢总部](docs/HIVE_HANDOFF.md) 查看派活流程、子任务、故障恢复和维护说明。

## 主机端新增能力评估

在「Agent 中心 → 能力评估」展开任一成员，查看执行完成记录、历史失败分类和合成文件实测。可勾选多个成员进行同批对照。ELARA 支持副本内文件工具、修改前冲突检查、写后验证和按模型自动调整的辅助复读。真实实测可能消耗账号或 API 额度，启动前需要确认。详见[交接与验证说明](docs/HIVE_HANDOFF.md)。

## 五大核心能力
1. **三模式计费与模型路由 + 统一 API 中心**：
   - **DeepSeek 官方账号额度（免 API Key）**：官方浏览器 OAuth PKCE 登录，自动同步至 `~/.dsh/.credentials.yaml`，免填 Key、优先消耗赠金并实时展示余额与官方模型目录；
   - **自定义 API Key / 中转**：Key 只填一次，自动镜像同步给 ELARA Omni、官方 DSH、桌面 3D 艾拉拉及所有外部 Agent；
   - **本地 Ollama 免费模式（¥0 离线）**：一键切回本机显卡模型，零消耗、断网可用。
2. **DSH Go 风格多 Agent ACP 中心、蜂巢（Hive）与官方 DSH 深度桥接**：统一调度与一键安装 `ELARA Omni`、`DSH`（支持无 Key OAuth 跑 `dsh --profile headless` 与独立 `dsh web` 守护进程）、`Claude Agent`、`Codex`、`OpenCode`、`Gemini CLI`、`Qwen Code` 及自定义 ACP Agent；支持 DSH 定时自动化（Schedules）与 DeepSeek 历史对话导出导入（JSON/ZIP）。
3. **Skydive v2 全双工流式语音 + HiDPI 看屏指点 + 三级 GUI 精准定位**：
   - 250ms 级全屏 HiDPI 实时看屏、点击画面任意坐标直接远程点击或指派 AI 操作、实时切换前台窗口、自适应帧率与全屏灯箱；
   - Pipecat 风格逐句流式自然音色播报 + 说话自动打断 + `Esc×2` 物理急停；
   - `plugins/gui_grounding_bridge.py` 三级定位管线（OmniParser/UI-TARS HTTP → Windows 原生 UIA → 本地 Ollama 视觉模型 `qwen2.5vl`/`ui-tars`）。
4. **3 层自主进化引擎 + 顶流零闪烁交互**：轨迹记忆、避坑反思经验、一键技能结晶（Lv/XP）、`memory.md` + `mem0` 结构化事实记忆；晨雾蓝 / 深海石板双主题（与桌面工作台双向换肤同步）、零闪烁 rAF 流式排版、全站 Radix 悬浮下拉菜单、Sonner 轻提示与 `Ctrl+K` / `Ctrl+N` / `Ctrl+/` 快捷键。
5. **手机扫码直连 + Android APK 自动构建与 OTA 推送更新**：
   - 本地零依赖生成离线配对二维码，同 Wi-Fi 或 Tailscale 手机扫码秒连；
   - `mobile_app/` 为标准 Capacitor 6 Android 工程，已通过 GitHub Actions 云端发布 [`ELARA-Omni-v0.10.0.apk`](https://github.com/AetherMiles/elara-omni/releases/tag/v0.10.0) 与 `latest.json` 应用内 OTA 更新清单。

## 快速启动
```powershell
python -m elara_omni.server --host 0.0.0.0 --port 8765
```
或直接双击 `run_host.bat`，打开 `http://127.0.0.1:8765`。
