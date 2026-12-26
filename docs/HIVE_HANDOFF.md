# ELARA Omni 主机与蜂巢交接说明

2026-12-26 · [本机工作台](http://127.0.0.1:8765) · [Android 发布页 v0.11.0](https://github.com/AetherMiles/elara-omni/releases/tag/v0.11.0)

## v0.11.0 核心升级总览 · 2026-12-26

1. **部署版本可见 & 首屏秒开（~60–100 ms）**：
   - `GET /api/health`、`GET /api/bootstrap` 与左下角状态栏/设置页实时显示运行中的 Git commit 与启动时间；
   - 默认首屏直出「工作台」且默认隐藏对话右侧栏，消除冷启动白屏与版面跳动；CLI 版本探测改并发 + `(path, mtime_ns)` 缓存，账号/余额改非阻塞后台预热（启动耗时降约 40 倍）；
   - 工作台「待我审批」卡片同时汇总展示 Omni 本地确认与 Developer Hub `pending_approvals`，点击可直达对应审阅页。
2. **蜂巢 → Developer Hub `APR-xxx` 审批编号实时回显**：
   - 蜂巢「送入 DevHub 待审」生成的交接票据持久化在任务快照中，`/api/hive/dashboard` 通过只读 `plugins/devhub_bridge.py` 实时回查审批单号与状态（`APR-xxx · 待审阅 / 已批准 / 已写入正式库 / 已拒绝 ↗`）。
3. **独立工位实测验证改码（`file_runtime.py`）**：
   - 授权 ELARA 读写工位副本后，自动记录项目既有测试基线（白名单支持 `unittest` / `pytest` / `node --test` / `node --check`，无 shell、30s 超时）、改码后自动复测、失败时携带输出最多自动修复重试 2 轮，并在成员卡片展示测试报告与 `difflib` 统一代码差异。
4. **4 题型能力实测、标准 vs 辅助策略对照与推荐派活（`capabilities.py` / `lab.js`）**：
   - 题集扩展为 `files-v1`（合成文件）、`bugfix-v1`（Bug 修复单测）、`crossfile-v1`（跨文件协同）、`addtests-v1`（测试补齐 + 真实变异检验）；
   - 统计真实 Token 与路由估算费用（本地 Ollama 记 `¥0 本地`），支持勾选「同题对照标准 vs 辅助策略（ELARA）」输出通过率/均分/均耗时/费用对比卡（不污染线上自动策略样本）；
   - 新增 `recommend_members()` 在蜂巢派活弹窗展示推荐人选、评分理由与「采用推荐」一键预选（最终仍由用户确认启动）。
5. **上下游子任务文件接力、确认合入、一键撤回与工位清理（`workrooms.py` / `hive.py`）**：
   - 派活弹窗新增 **「📁 浏览目录」** 可视化文件夹选择与常用项目快捷胶囊；
   - 带项目目录的任务自动保存 `.baseline_manifest.json` 基线清单，按 `after` 依赖将上游改动文件继承至下游工位（并行改同一文件时显式告警），并注入上游变更清单、Diff 与测试报告；
   - 任意完成工位均支持点击 **「预览差异并合入原项目」**（`GET /api/hive/merge-preview` + `POST /api/hive/merge` 强制 `confirmed=true` + 原项目基线 SHA-256 冲突拦截返回 `409`）；
   - 合入前自动备份原件至 `.merge_backups/`，支持 **「撤回合入」**（`POST /api/hive/merge/undo`，同样执行合入后防误覆盖冲突校验）；蜂巢工具栏新增 **「清理工位」** 安全回收过期 `data/workrooms/` 空间。
6. **前端模块化与真浏览器烟雾验收**：
   - 将原 `app.js` 按域拆分为 `app.js`、`hive.js`、`command.js`、`lab.js`、`skydive.js`、`features.js`；
   - `.github/workflows/ci.yml` 覆盖 `ubuntu-latest` + `windows-latest` 双矩阵，逐文件执行 `node --check`、`ruff`、`unittest`；本机另提供零依赖真浏览器 CDP 烟雾验收脚本 `node scripts/browser_smoke.cjs`。

## 使用与维护命令

```powershell
# 逐文件检查前端语法
Get-ChildItem elara_omni\web\*.js | ForEach-Object { node --check $_.FullName }

# 静态检查、类型检查与单元测试
ruff check elara_omni plugins tests
mypy --explicit-package-bases elara_omni plugins tests
python -m unittest discover -s tests -v

# 真浏览器端到端烟雾验收（先确保 8765 已启动）
node scripts/browser_smoke.cjs --url http://127.0.0.1:8765
```

- Android APK 随 `v0.11.0` tag 由 `.github/workflows/build-android-apk.yml` 自动打包发布（`versionCode 11000`，含 `ELARA-Omni-v0.11.0.apk`、`latest.json` 与 `SHA256SUMS`）。
- 切勿提交 `data/` 运行时数据库、工位副本与账号凭据。
