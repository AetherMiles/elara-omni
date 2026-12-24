# ELARA Omni 开源精华融合路线图（不重复造轮子）

本项目以 **模块化单体 + 插件热加载 + ACP 多引擎调度** 为底座，按阶段依次吸收经过验证的头部开源项目，不手搓低质量替代品：

| 阶段 | 开源项目 | 融合方式与落地点 | 当前状态 |
|---|---|---|---|
| **Stage 0** | `marked` + `DOMPurify` + `highlight.js` + `dsh-go` 设计规范 | 本地离线打包至 `elara_omni/web/vendor/`；雾蓝玻璃配色 + 零闪烁 rAF 流式引擎 + 右侧 Inspector 遥测 | ✅ 已上线 (`v0.4.1`) |
| **Stage 1（优先）** | **`deepseek-ai/deepseek-harness`（官方 DSH）** | `elara_omni/deepseek_account.py` + `elara_omni/dsh_bridge.py`：官方浏览器 OAuth PKCE 登录、真实余额与实时模型目录、官方 `dsh web` 守护进程一键启停、DSH 同款定时自动化（Schedules）与 DeepSeek 历史导出导入（JSON/ZIP） | ✅ 已上线 (`v0.5.0`) |
| **Stage 2** | **`browser-use/browser-use` + Playwright** | `plugins/browser_use_bridge.py`：快速 DOM 链接与正文提取（免截图盲点）；后续可装 `pip install browser-use` 升级完整自动填表/多步网页 Agent | 🟡 基础桥接已就绪，待装完整包 |
| **Stage 3** | **`mem0ai/mem0`** | `plugins/mem0_bridge.py`：自动去重写入与语义检索结构化事实记忆（`memory_remember` / `memory_recall`）；后续可接入本地嵌入向量或 `pip install mem0ai` | 🟡 基础桥接已就绪，待接向量库 |
| **Stage 4** | **`bytedance/UI-TARS-desktop` / `microsoft/OmniParser`** | `plugins/gui_grounding_bridge.py`：提供 `gui_ground_element` 精准坐标定位（支持环境变量 `OMNIPARSER_URL` / `UI_TARS_URL` 直连本地视觉定位服务，离线回退至 HiDPI + Windows UIA 模糊匹配） | ✅ 桥接插件已上线 (`v0.6.0`) |

## 快速启用可选增强包
- 官方 DSH CLI：`Agent → DSH → 安装/重装`（或在终端运行 `npm install -g --force @deepseek-ai/dsh`）
- Browser-Use 增强：`pip install browser-use playwright`
- Mem0 增强：`pip install mem0ai`
