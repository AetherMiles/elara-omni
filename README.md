# ELARA Omni

独立跨端、可不断进化的全能 AI 助手与多 Agent ACP 枢纽（借鉴 DSH Go + Claude Code + Skydive）。

## 核心特性
- **去项目束缚的全能大脑**：日常问答、联网搜索、电脑视觉操控、软件安装与编程开发同等流畅。
- **DSH Go 风格多 Agent ACP 中心与蜂巢**：统一模型渠道（Key 只填一次，所有 Agent 共用），一键检测与安装 `ELARA Omni`、`DSH`、`Claude Agent`、`Codex`、`OpenCode`、`Gemini CLI`、`Qwen Code` 及自定义 ACP Agent，支持蜂巢多 Agent 并行协作。
- **桌面 + 手机远程联动**：Windows 主机运行 `elara_omni.server`（默认 `0.0.0.0:8765`），手机端通过局域网配对链接或后续打包的 Android APK 随时远程对话、审批命令、查看产物与 ComfyUI 队列。

## 快速启动
```powershell
python -m elara_omni.server --host 0.0.0.0 --port 8765
```
打开 `http://127.0.0.1:8765` 即可使用；手机在同 Wi-Fi 下打开设置页显示的配对链接即可直连本机引擎。
