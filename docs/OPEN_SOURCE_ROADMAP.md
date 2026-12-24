# ELARA Omni 开源精华融合路线图（不重复造轮子）

本项目以 **模块化单体 + 插件热加载 + ACP 多引擎调度** 为底座，按阶段依次吸收经过验证的头部开源项目，不手搓低质量替代品：

| 阶段 | 开源项目 | 融合方式与落地点 | 当前状态 |
|---|---|---|---|
| **Stage 0** | `marked` + `DOMPurify` + `highlight.js` + `dsh-go` / Linear / Radix 设计规范 | 本地离线打包至 `elara_omni/web/vendor/`；晨雾蓝/深海石板双主题 + 零闪烁 rAF 流式引擎 + 全局 Radix 悬浮下拉 + Sonner 轻提示 + 右侧 Inspector 遥测 | ✅ 已上线 (`v0.8.0`) |
| **Stage 1（优先）** | **`deepseek-ai/deepseek-harness`（官方 DSH）** | `elara_omni/deepseek_account.py` + `elara_omni/dsh_bridge.py`：官方浏览器 OAuth PKCE 登录、真实余额与实时模型目录、自动同步 `~/.dsh/.credentials.yaml` + `--patch` 免 Key 实跑 `dsh --profile headless`、官方 `dsh web` 守护进程、DSH 定时自动化与 DeepSeek 历史导入；`v0.9.0` 新增官方账号/API Key/本地 Ollama 三模式计费切换 | ✅ 已上线 (`v0.9.0`) |
| **Stage 2** | **`browser-use/browser-use` + Playwright** | `plugins/browser_use_bridge.py`：快速 DOM 链接与正文提取（免截图盲点）；后续可装 `pip install browser-use` 升级完整自动填表/多步网页 Agent | 🟡 基础桥接已就绪，待装完整包 |
| **Stage 3** | **`mem0ai/mem0`** | `plugins/mem0_bridge.py`：自动去重写入与语义检索结构化事实记忆（`memory_remember` / `memory_recall`）；后续可接入本地嵌入向量或 `pip install mem0ai` | 🟡 基础桥接已就绪，待接向量库 |
| **Stage 4** | **`bytedance/UI-TARS-desktop` / `Qwen2.5-VL` / `microsoft/OmniParser`** | `plugins/gui_grounding_bridge.py`：三级精准坐标定位管线（Tier 1 `OMNIPARSER_URL`/`UI_TARS_URL` HTTP → Tier 2 Windows 原生 UIA 精准匹配 → Tier 3 本地 Ollama 视觉模型 `qwen2.5vl`/`ui-tars` 无控件视觉定位），附 `gui_ground_status` 状态检查 | ✅ 3 级管线已上线 (`v0.9.1`) |
| **Stage 5** | **Capacitor 6 + GitHub Actions OTA** | `mobile_app/` + `.github/workflows/build-android-apk.yml`：推送 tag 自动云端编译 `ELARA-Omni-v*.apk` 并发布 `latest.json` 实现应用内一键推送更新 | ✅ 已发布 `v0.9.1` APK |

## 快速启用可选增强包
- 官方 DSH CLI：`Agent → DSH → 安装/重装`（或 `npm install -g --force @deepseek-ai/dsh`）
- 本地视觉定位模型（推荐，免部署独立服务）：`ollama pull qwen2.5vl:7b`
- Browser-Use 增强：`pip install browser-use playwright`
- Mem0 增强：`pip install mem0ai`
