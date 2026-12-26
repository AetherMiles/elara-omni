# ELARA Omni (v0.11.0)

独立跨端、可不断进化的全能 AI 助手、多 Agent ACP 枢纽、Skydive 实时语音看屏操控与 Android 移动伴侣（与 [Developer Hub](https://github.com/AetherMiles/developer-hub) 双向联动）。

进入 [蜂巢总部](docs/HIVE_HANDOFF.md) 查看派活流程、子任务、故障恢复和维护说明。

## 主机端新增能力评估与蜂巢文件接力合入

- **多题型能力实测与策略对照（Agent 中心 → 能力评估）**：支持 `files-v1`（合成文件定位改写）、`bugfix-v1`（Bug 修复与独立单测验收）、`crossfile-v1`（跨文件多模块协同）与 `addtests-v1`（测试补齐与真实变异检验）四套固定题集；支持勾选同题对照 ELARA「标准执行 vs 辅助复读」记录通过率、耗时、Token 与估算费用；实测分数自动为蜂巢派活提供候选推荐与理由（仍由用户最终确认人选）。
- **蜂巢子任务文件接力、确认合入、一键撤回与工位清理**：带项目目录的蜂巢协作支持可视化文件夹浏览与常用项目快捷填入，按 `after` 依赖自动将上游工位改动文件继承至下游独立工位并注入变更清单、代码差异与测试报告；完成工位支持「预览差异并合入原项目」（基线 SHA-256 冲突校验，`409` 中止），合入前自动存备份支持「撤回合入」（含合入后防误覆盖冲突校验），并支持「清理工位」释放过期 `data/workrooms/` 磁盘占用。
- **首屏秒开与端到端质量门禁**：首屏直出工作台且合并展示 Developer Hub 待审 `APR-xxx` 入口；CLI 版本探测并发+缓存、账号余额非阻塞后台预热（`/api/bootstrap` < 100ms）；前端拆分为 `app.js`/`hive.js`/`command.js`/`lab.js`/`skydive.js`/`features.js`，并配套零依赖真浏览器 E2E 烟雾脚本 `scripts/browser_smoke.cjs`。详见[交接与验证说明](docs/HIVE_HANDOFF.md)。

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
   - `mobile_app/` 为标准 Capacitor 6 Android 工程，已通过 GitHub Actions 云端发布 [`ELARA-Omni-v0.11.0.apk`](https://github.com/AetherMiles/elara-omni/releases/tag/v0.11.0) 与 `latest.json` 应用内 OTA 更新清单。

## 快速启动
```powershell
python -m elara_omni.server --host 0.0.0.0 --port 8765
```
或直接双击 `run_host.bat`，打开 `http://127.0.0.1:8765`。
