# ELARA Omni (v0.3.0)

独立跨端、可不断进化的全能 AI 助手、多 Agent ACP 枢纽、Skydive 实时语音看屏操控与 Android 移动伴侣。

## 四大核心能力
1. **去项目束缚的全能大脑 + 统一模型渠道**：Key 只填一次，所有 Agent 自动共用（DeepSeek Flash 视觉+全能 / Claude / OpenAI 中转 / Ollama）。
2. **DSH Go 风格多 Agent ACP 中心与蜂巢（Hive）**：统一调度与一键安装 `ELARA Omni`、`DSH`、`Claude Agent`、`Codex`、`OpenCode`、`Gemini CLI`、`Qwen Code` 及自定义 ACP Agent。
3. **Skydive 全双工语音 + 实时看屏操控 + 3 层自主进化**：实时桌面同步预览（隐私窗口自动遮蔽）、全双工语音打断、`Esc+Esc` 物理急停、晓伊/晓晓自然语音播报、一键「🧬 进化成技能」与「👎 纠偏记经验」及长期记忆 `memory.md`。
4. **手机扫码直连 + Android APK 云端构建与 OTA 推送更新**：
   - 本地零依赖生成离线配对二维码，同 Wi-Fi 或 Tailscale 手机扫码秒连；
   - `mobile_app/` 为标准 Capacitor 6 Android 工程；推送到 GitHub 并打 tag（如 `git tag v0.3.0 && git push --tags`）后，`.github/workflows/build-android-apk.yml` 自动云端编译 `ELARA-Omni-v0.3.0.apk` 并发布 `latest.json` 实现应用内 `有新版本` 推送更新。

## 快速启动
```powershell
python -m elara_omni.server --host 0.0.0.0 --port 8765
```
或直接双击 `run_host.bat`，打开 `http://127.0.0.1:8765`。
