# ELARA Omni 主机与蜂巢交接说明

2026-12-27 · [本机工作台](http://127.0.0.1:8765) · [Android 发布页 v0.24.0](https://github.com/AetherMiles/elara-omni/releases/tag/v0.24.0)

## v0.24.0 根治离线语音 PyAV 崩溃 + 开源 Live2D Cubism 4 引擎融合（眼动/实时口型/ZIP 上传）+ 高质感双栏上传工坊 · 2026-12-27

- **彻底修复离线语音 `metadata_errors` 崩溃（`server.py`）**：新增 `_decode_audio_to_f32_16k`（WAV 走 `wave` ~1ms 解码，WebM/Opus/MP3/M4A 走 `ffmpeg` 16kHz f32le 管道解码）绕过 PyAV 19.x 移除参数问题，加入简体中文提示词与无 VAD 兜底重试，真实中文语音实测 **0.41–0.44s** 离线转写成功。
- **融合开源 Live2D Cubism 4（`vendor/live2d/`、`stage_live2d.js`、`avatars.py`、`call_stage.js`）**：本地集成 PixiJS 6.5 + Cubism 4 Core + `pixi-live2d-display` + 官方全身模型 `Hiyori`（仅 2.43 MB），支持鼠标眼动追踪、点击互动、实时 TTS 音频口型同步（`ParamMouthOpenY`）与自定义 Live2D `.zip` 安全上传解压（`GET /api/avatars/<id>/live2d/<subpath>`）。
- **高质感数字人舞台与双栏上传工坊（`index.html`、`avatars_ui.js`、`call.css`、`station.css`、`vendor/posters/`）**：3 位内置数字人换装独立定制 720×960 全身立绘海报；舞台支持 `Live2D 全身 | 3D 骨骼 | 全身立绘` 三模切换 + 右侧 3 格规格面板；新建区升级为左侧 3:4 预览 + 三区拖拽上传槽位 + 右侧结构化表单，3D 舞台支持免 Shift 直接 360° 拖拽。

## v0.23.0 手机后台常驻保活控机 + 极简语音栏与离线秒转写 + 通用 API 一键拉模 + 全身 3D/9:16 数字人舞台 + ELARA Cortex 4 层全局记忆压缩 · 2026-12-26

- **Android 无障碍后台常驻桥接与原生媒体切歌（`ElaraAccessibilityService.java` / `MainActivity.java` / `phone_bridge.py` / `tools.py`）**：无障碍服务持久化电脑配对地址与 Token 并运行 Java 后台守护循环（`runNativeBridgeLoop`），ELARA App 切后台或锁屏期间仍保持心跳与指令执行；新增 `phone_media_control` 工具与 Skydive `后台保活在线 ✓` 状态。
- **离线秒开语音识别 + 极简克制底部语音条（`server.py` / `voice.css` / `station.css` / `skydive.js`）**：`_transcribe_audio_offline` 优先离线加载本地缓存 `faster-whisper-base`（`local_files_only=True`，约 `0.85s` 无网络阻塞），自动回退云端 Whisper/SenseVoice，Android 增加「系统语音」兜底；移除遮挡屏幕的巨型蓝球与浮夸渐变，改为紧凑底部毛玻璃语音条。
- **根治 `dsh / deepseek-flash HTTP_404` + 通用 API 中心（`providers.py` / `config.py` / `engine.py` / `features.js` / `mobile_local_backend.js`）**：API Key 路由自动将 `deepseek-flash` 纠正为 `deepseek-chat`（并关闭不兼容视觉位），手机操控指令自动路由至 `elara`；支持 11 套通用预设与 `POST /api/channels/fetch-models` 一键拉取任意厂商/中转站模型列表并全局共用。
- **双模式拟人全身 3D & 9:16 数字人舞台（`stage3d.js` / `avatars.py` / `avatars_ui.js` / `call_stage.js` / `call.css`）**：接入零依赖 WebGL2 41 骨骼全身 3D 渲染舞台（支持上传 `.glb`/`.vrm`、`全身/半身/特写` 机位、`挥手/开心/思考/旋转` 动作、360° 拖拽与语音通话全身 3D 伴随）及 9:16 全身立绘模式，双向同步 Developer Hub `/studio/avatars/`。
- **ELARA Cortex 4 层全局记忆压缩与 Hub 联邦记忆（`cortex_memory.py` / `plugins/devhub_bridge.py` / `server.py` / `app.js` / `mobile_local_backend.js`）**：L1 核心个人理解画像 + L2 结构化时序事实（中文 2-gram 重合冲突替代 + 敏感密钥拦截）+ L3 每 12 轮自动静默提取压缩 & 手动一键全局压缩 + L4 实时注入 Developer Hub 已审批正式记忆并支持将画像回推 DevHub 审批。

## v0.22.0 全模态上传 + 全屏实时语音/视频通话 + 双端数字人资产库与 Developer Hub 同步 · 2026-12-26

- **全模态文件/文档/图片/视频/语音上传（`media_ingest.py` / `engine.py` / `server.py` / `app.js` / `mobile_local_backend.js`）**：新增 `POST /api/attachments/ingest`（零依赖 MarkItDown 风格离线解析 Word/Excel/PPT/PDF/CSV/Markdown/代码 + 音频转写 + 32 MB 上限）；前端支持拖拽/粘贴/多选文档、图片、语音与视频自动抽取 3 帧关键帧，文档/语音支持一键交接至 Developer Hub 审批队列。
- **全屏实时语音通话与实时视频通话（`call_stage.js` / `call.css`）**：对话顶栏与数字人页一键发起语音或视频通话（支持前/后摄与桌面共享屏幕、每轮说话自动抓帧送视觉模型、人声光环脉动、实时字幕、点头像打断播报与通话中切换数字人）。
- **数字人资产库 + Developer Hub 双向同步（`avatars.py` / `avatars_ui.js` + Developer Hub `/studio/avatars/`）**：新增 `/api/avatars*` 全套接口与侧栏「数字人资产」页，自动发现并加载本机 Developer Hub `/studio/avatars/` 私有资产，支持自建/试听/切换并全局联动聊天、人设提示词与实时通话。

## v0.21.0 伴侣与规划高质感重构 + 晨雾工作台协调重塑 + 遥测命中精准修复与下拉零偏移 · 2026-12-26

- **伴侣与规划全面大改版（`planner.js` / `planner.css` / `index.html` / `tools.py` / `server.py` / `mobile_local_backend.js`）**：融合 Super Productivity（番茄专注计时 + 8h 负荷预算）、Open-Sunsama（左任务流 + 右 24h 时间轴 + `.ics` 导出）、Zero Calendar（自动时间冲突检测）、Vikunja（任务详情抽屉：子任务清单/时长/重复周期自动顺延）与 Graphiti（结构化长期记忆卡片）；接入本机 Developer Hub 项目/待审同步条，并新增 `plan_list`/`plan_add`/`plan_update` 对话直控日程工具与 `GET /api/plans/export.ics`。
- **工作台协调重塑与真实统计（`station.css` / `command.js`）**：深蓝横幅改为与全局一致的晨雾毛玻璃光晕卡（暗黑主题同步适配），去掉丑陋拉伸角，首页补齐今日规划卡、精准显示「已认证 / 已安装」成员数与技能配方总数。
- **根治 Token 命中率 `1086%` 异常与下拉二次点击偏移（`providers.py` / `engine.py` / `ui_popovers.js`）**：修正 Anthropic/DeepSeek 官方账号 `cache_read_input_tokens` 统计口径、拆分当前上下文与累计消耗，从 `app.js` 抽离 `ui_popovers.js` 并以 `offsetWidth`/`offsetHeight` 计算零偏移弹层定位。

## v0.20.0 稳定流畅、多模态识图、Mem0 自动记忆与工程解耦三大升级包 · 2026-12-26

- **原生逐字 SSE 流式 + 异步分片存储 + 锁屏精准提醒（`mobile_app/native_templates/` / `mobile_local_backend.js`）**：`MainActivity.java` 新增 `ElaraNet.httpPostStreamAsync` / `cancelStream`、`ElaraStorage`（原子分片 JSON 存储，突破 `localStorage` 5MB 限制）与 `ElaraReminder` + `ElaraReminderReceiver.java`（提前 10 分钟 + 准点两档 Doze 友好锁屏通知）；原 2,902 行 `patch_android.py` 解耦为 ~215 行模板装配器。
- **双端对话发图识图 + Mem0 自动记忆候选与冲突替换（`engine.py` / `providers.py` / `evolution.py` / `server.py` / `app.js`）**：聊天框新增「＋ 发图」（前端 Canvas 压缩 ≤1280px JPEG，支持拍照/相册/粘贴，双端支持 OpenAI/DeepSeek Flash/Anthropic/Ollama 视觉输入）；回复内置「📅 存为规划」与 Mem0 轻量记忆候选胶囊（自动识别新偏好或替换旧记忆，阻断密钥/密码泄露）。
- **免提连续语音通话 + 可打勾深色桌面小组件 + 静默跨端同步 + 前端单测 CI 门禁**：语音云球新增「🎙 连续对话」与点球打断，`ElaraPlanWidgetProvider.java` 支持桌面直接点 `○` 勾选完成与暗黑极夜主题同步，拆出 `voice.css` / `planner.css`，新增 `tests/test_frontend_logic.mjs`（`node --test`）并纳入 CI 与 Linux 无头浏览器烟雾门禁。

## v0.19.0 类 ChatGPT 语音声效与动态云球 + Dot/Muse 伴侣与自然语言智能规划 + 手机桌面规划小组件 · 2026-12-26

- **类 ChatGPT 语音声效反馈 + 动态天空云球（`skydive.js` / `styles.css` / `index.html`）**：WebAudio 零外部音频合成按下/发送/取消/勾选清脆谐波声效与触感微震，叠加随人声 RMS 动态脉动的流云球（`#voice-sky-orb`）。
- **Dot/Muse 个人伴侣 + 中文自然语言智能规划（`planner.js` / `store.py` / `server.py` / `engine.py` / `mobile_local_backend.js`）**：上线收件箱实时中文时间解析（支持全半角冒号 `18：40`、今晚/明天/下周/点半/分钟后、`#标签`、`!重要`）、今日/今晚时间分组、一键设手机闹钟、🌙 每日收尾顺延复盘、Muse 六领域目标与点子收集、Dot/Muse 伴侣取名与个性记忆自动注入。
- **原生 Android 手机桌面今日规划小组件（`ElaraPlanWidgetProvider.java` / `ElaraWidget`）**：支持应用内一键固定到桌面并实时显示今日/今晚带时间待办，点按直达规划页；跨端大脑同步同步合入规划/目标/点子，自主进化雷达新增 `mem0`/`letta`/`graphiti`/`super-productivity`/`DeyWeaver`。

## v0.18.0 固定签名免卸载覆盖升级 + 手机独立直登 DeepSeek 官方账号 + 手机打开直进聊天 + 单排排版精修与 Win32 乱码清理 · 2026-12-26

- **永久固定 APK 签名（`mobile_app/elara-debug.p12` / `patch_android.py` / `build-android-apk.yml`）**：消除每次 CI 重新生成随机 `debug.keystore` 导致的签名冲突（兼容 `ELARA_KEYSTORE_B64` 覆写），自 `v0.18.0` 起未来版本全部支持原地覆盖升级、保留全部本地数据。
- **手机独立直登 DeepSeek 官方账号（`MainActivity.java` `ElaraAuth` / `mobile_local_backend.js` / `app.js`）**：内置临时 `127.0.0.1:<port>/oauth/callback` 回调服务与 PKCE S256 完整流程，手机不连电脑也能直接登录官方账号、同步余额赠金与实时模型目录并用 `x-dsh-auth-token` 对话，与电脑端拥有完全一致的账号与能力权限。
- **手机打开直进聊天 + 单排清爽按钮排版（`config.py` / `styles.css` / `index.html` / `app.js`）**：新增 `start_page`（默认 `auto`：手机/窄屏直进聊天、电脑进工作台）；`.effort-row` 改为单排弹性等宽，`额度与路由模式` 与 `最大执行步数`（5 档）全部一行清爽排齐不再折行。
- **修复 Win32 窗口标题乱码与重复幽灵窗（`desktop_cua.py`）**：过滤 `WS_EX_TOOLWINDOW` 与 `DWMWA_CLOAKED` 窗口、识别解码并剔除 UTF-16LE 错位乱码（如 `桓睩呪獡䵫獡k` / `ShiwjTaskMask`）并去重同名窗口。

## v0.17.0 豆包/Apple 级光晕无弹窗实时语音 + 自定义执行步数 + 零卡顿全异步提速 + 100% 独立手机全功能包 · 2026-12-26

- **无弹窗原生实时语音 + 豆包风格光晕交互**（`patch_android.py` / `skydive.js` / `styles.css` / `index.html`）：`MainActivity.java` 改用无弹窗 `SpeechRecognizer`（实时推 `onRmsChanged` 音量与 `onPartialResults` 流式字幕）并给 `AudioRecord` 补齐实时 PCM 分贝推流；前端上线底部渐起柔光光晕、24 根纯 GPU 声浪条与按住说话/上滑取消手势，彻底消除老旧白底系统语音框。
- **可配置最大执行步数与防死循环**（`config.py` / `engine.py` / `mobile_local_backend.js` / `app.js`）：`HostSettings.max_tool_steps` 默认 `24`（范围 `4..200`），支持在设置、顶栏模型弹窗、右侧会话面板及上限卡片「⚡ 调高步数并继续」随时调整；内置 3 次重复调用拦截与近上限收尾提醒。
- **彻底消除首页切对话卡顿**（`patch_android.py` / `styles.css` / `app.js` / `mobile_local_backend.js`）：`ElaraNet` 与 `discoverLanHosts` 全部迁移至后台线程池异步回调（0 ms 阻塞主线程）；移除 `background-attachment: fixed`，引入消息 Markdown 缓存与 `content-visibility: auto`，手机独立态停用无用远端轮询。
- **完整自洽的独立手机端功能包（零电脑依赖）**：修复独立端 `/send`、SSE `conv_id`、`/hive/run`、`/evolution/*`、`/stt` 等路由；新增 `ElaraDevice` 原生设备控制桥（系统闹钟/倒计时、媒体键切歌/暂停/音量、电量与存储体检、剪贴板、原生通知、控制中心录屏面板与本地 JS 计算沙箱，共 16 项手机独立工具）。

## v0.16.0 手机 100% 独立全功能运行 + 无 CORS 云端推送更新 + 跨端互传与大脑同步 · 2026-12-26

- **Android 原生 `ElaraNet` + `ElaraFiles` 补齐手机 100% 独立闭环（`patch_android.py` / `mobile_local_backend.js`）**：
  - 手机独立运行（无需局域网与电脑）现完整具备：原生免 CORS 联网搜索（`web_search` / `fetch_url`）、手机沙箱文件读写与文件浏览器（`list_dir` / `read_file` / `write_file` / `/api/files`）、本地定时自动化调度器、3 层进化反思与 `memory.md` 自动注入、实时 GitHub 自主进化检索、3 模式蜂巢协作、无障碍手机自控与原生语音播报。
  - OTA 更新检测改走原生 `ElaraNet.httpGetJson` 彻底规避 WebView CORS 拦截（依次尝试已配对电脑局域网高速中继 → GitHub 官方 → 镜像加速），手机独立运行即可接收版本推送并用原生 `FileProvider` 进度条原地安装。
- **可选扫码联动：手机 ↔ 电脑跨端互传文件与大脑记忆同步（`transfer_hub.py` / `server.py` / `features.js`）**：
  - 新增 `GET /api/transfer/list`、`POST /api/transfer/upload`、`GET /api/transfer/download/<id>`、`DELETE /api/transfer/<id>` 与 `POST /api/transfer/sync-brain`，手机端即使保持独立运行模式也可随时向已配对电脑互传文件/照片/文本、走原生 `ElaraFiles.downloadToPhone` 保存并打开电脑发来的文件，以及一键无损双向合并双端记忆、技能与经验。

## v0.15.1 极简免输长 Token 配对（一键请求放行 + 6 位数字短码） · 2026-12-26

- **一键向电脑请求放行 + 6 位轮换数字短码**（`server.py`、`index.html`、`app.js`、`styles.css`）：新增 `POST /api/pair/request` + `GET /api/pair/poll`（一次性核销）+ 电脑端 `GET /api/pair/pending` & `POST /api/pair/decide` 顶部放行条，以及 `POST /api/pair/exchange-pin`（6 位数字短码每 10 分钟轮换、单 IP 60s 内最多 5 次输错限流 `429`、`secrets.compare_digest` 恒定时间比对）；同步将首页标头版本号改为动态读取当前运行版本。

## v0.15.0 手机完整全功能不阉割版 + 原生应用内 APK 安装 + 全通语音 + 零图标扫码 · 2026-12-26

- **手机独立版 = 100% 完整工作台（`mobile_local_backend.js` / `patch_android.py`）**：`patch_android.py` 直接将整套 `elara_omni/web/` 完整前端与 `jsQR.js` 打包入 Android APK；独立运行时由 `mobile_local_backend.js` 拦截 `/api/*` 与 `/api/stream` 在手机本地提供完整流式对话、手机无障碍 ReAct 工具循环、多角色蜂巢协作、Skydive 手机自控、API 渠道管理、自主进化与进化记忆，界面与功能与完整版完全一致；内嵌 `#host-link-sheet` 支持随时扫码/局域网自动发现切换至电脑主机或切回手机独立版。
- **原生应用内下载与调起安装 APK（`MainActivity.java` / `apk_relay.py`）**：新增 `REQUEST_INSTALL_PACKAGES`、`file_paths.xml` 共享 `FileProvider`、`WebView.setDownloadListener` 与 `ElaraSystemBars.downloadAndInstallApk(url)`，点击「立即更新」或下载页按钮实时展示百分比进度并直接调起 Android 安装器。
- **三层全通语音系统（`MainActivity.java` / `server.py` / `skydive.js`）**：新增 Android 原生 `ElaraVoice`（`RecognizerIntent` + `AudioRecord` 16kHz WAV 录音 + 原生中文 `TextToSpeech`）与主机端离线 `POST /api/stt`（本地 `faster-whisper`），同时支持浏览器 `MediaRecorder` 录音转文字，彻底告别国产 ROM 缺少 Google 语音服务导致语音不可用。
- **彻底修复扫码相机灰底播放图标**：`setMediaPlaybackRequiresUserGesture(false)` + 透明 `<video>` poster + `onRequestPermissionsResult` 权限就绪后再启动 `getUserMedia`。

## v0.14.0 手机端独立 App 双模运行、浏览器扫码高速下包与主机一键更新 · 2026-12-26

- **手机端正式独立 App + 无缝联动电脑双模架构（`mobile_app/www/index.html`）**：
  - 新增原生底部三标签（`💬 独立助手` / `💻 电脑联动` / `⚙ 设置`）：不连电脑也可独立配置 DeepSeek/OpenAI/自定义 API Key 进行对话、语音输入与原生无障碍手机操控（内置本地 ReAct 工具循环、权限开关与敏感操作拦截），同时随时一键扫码或局域网自动发现进入电脑端完整多 Agent 工作台。
- **浏览器扫码局域网高速下载 APK + 主机终端一键自更新（`apk_relay.py` / `server.py` / `index.html` / `app.js`）**：
  - 新增 `GET /download/app`（手机浏览器落地页）、`GET /download/latest.apk`（局域网直下免代理）、`GET /api/apk-qr.svg`、`GET /api/apk/status`、`POST /api/apk/sync`（自动走电脑代理拉取并校验缓存最新 Release APK），在电脑端设置页提供独立「手机浏览器扫码下载/更新 App」二维码；
  - 新增 `GET /api/host/update-check`、`POST /api/host/self-update`（强制 `confirmed=true` + 未提交改动保护 + `git pull --ff-only`）与 `POST /api/host/restart`（确认重启主机）。

## v0.13.0 手机本机自主操控、局域网自动发现与全机型离线扫码 · 2026-12-26

- **Android 手机本机无障碍自主操控（`ElaraAccessibilityService.java` / `phone_bridge.py` / `tools.py` / `skydive.js`）**：
  - 原生注册无障碍服务 `ELARA Omni 手机操控` 与 `ElaraPhone` 桥，无需 Root 支持读取当前手机界面 UI 节点树（精准坐标）、Android 11+ 无障碍截屏、点击/长按/滑动手势、输入框文本填入、返回/主页/多任务按键与本机全部已安装应用模糊搜索启动；
  - 服务端新增 `elara_omni/phone_bridge.py`（`/api/phone/*` 双向命令通道 + 5 项细粒度权限 + 敏感支付/密码/恢复出厂高危护栏 + 急停）与 5 个 Agent 工具（`phone_status`、`phone_screen`、`phone_tap_swipe`、`phone_input_key`、`phone_apps`）；
  - Skydive 顶部上线 **「💻 操控电脑 | 📱 操控手机」** 双目标切换，设置页新增 **「能力 → 手机操控」** 入口。
- **全机型离线扫码 + 局域网免输自动发现重连**：
  - `mobile_app/package.json` 引入 MIT 纯 JS `jsqr`，`patch_android.py` 自动打包至 `www/jsQR.js` 并支持运行时动态请求相机权限，彻底解决国产 ROM（澎湃 OS / 鸿蒙等）无 GMS 导致 `BarcodeDetector` 不可用的问题；
  - 电脑主机启动 UDP `:8769` 局域网无密发现信标（不广播配对码），手机 App 自动扫描同 Wi-Fi 主机并沿用已保存 Token 一键直连；Web 设置页新增「📷 扫码切换主机」直达按钮。

## v0.12.1 真全屏 Edge-to-Edge 与沉浸模式 · 2026-12-26

- **Android 原生 Edge-to-Edge 全面屏**（`mobile_app/scripts/patch_android.py`）：`MainActivity.java` 启用 `WindowCompat.setDecorFitsSystemWindows(window, false)`、透明状态栏与导航栏、`LAYOUT_IN_DISPLAY_CUTOUT_MODE_SHORT_EDGES` 与 `setNavigationBarContrastEnforced(false)`，彻底消除顶部深色状态条与底部白色导航条；通过 `ElaraSystemBars` JS 桥同步精确安全区 `--native-inset-top/bottom`、IME 键盘避让、随晨雾蓝/深海石板自动反转状态栏图标色，并在「设置 → 外观与体验」及 `Ctrl+K` 提供 **「纯沉浸全屏模式」** 一键开关（手机端可完全隐藏状态栏，桌面端支持浏览器全屏）；同步升级 PWA `manifest.json` 为 `"display": "fullscreen"`。

## v0.12.0 核心升级总览 · 2026-12-26

1. **多引擎切换认证探测与 DSH Go 同款登录引导（`acp_hub.py` / `engine.py` / `server.py` / `app.js`）**：
   - 新增只读 `probe_agent_auth()` 检测本机 CLI 凭据（`~/.claude`、`~/.codex`、`~/.gemini`、`~/.qwen`、`~/.dsh`、`~/.local/share/opencode`）、环境变量与渠道 Key（绝不泄露密钥明文）；
   - 未登录引擎点击切换时弹出 DSH Go 风格 **「登录 \<Agent\>」** 面板：支持官方账号、直接保存该引擎专属中转/API Key（`POST /api/agents/auth-key`）、一键在 Windows/Linux 主机弹可见终端登录（`POST /api/agents/auth-terminal`）或「仍然使用」；
   - 修复外部 CLI 调用缺少 `stdin=subprocess.DEVNULL` 导致的 3 秒阻塞警告，并在 `Not logged in` 报错卡片增加「去登录 / 配置认证」直达按钮。
2. **开源自主代码进化引擎（`self_evolve.py` / `evolve.js`）**：
   - 新增侧栏 **「自主进化」** 视图与 `/api/self-evolve/*` 接口：内置热门前端/Agent 开源雷达（`sonner`、`shadcn/ui`、`floating-ui`、`playwright`、`claude-code`、`codex`、`pipecat`、`browser-use`）并支持任意 GitHub 仓库或关键词检索；
   - 拉取仓库元数据/README/Release 自动提炼**代码级升级提案**，在隔离副本工位调用 `file_runtime.run` 记录测试基线→改码→实测验证，审阅 Diff 后带 `confirmed=true` 确认合入并自动备份支持一键撤回。
3. **手机端实时相机扫码直连 + DSH Go 风格 OTA 更新弹窗（`mobile_app/www/index.html`）**：
   - 新增实时摄像头扫码取景框（`getUserMedia` + `BarcodeDetector`）、相册扫码截图识别、剪贴板识别与已保存主机删除/IP 变更引导；
   - `.github/workflows/build-android-apk.yml` 自动写入 `android.permission.CAMERA` 权限，APK 内与 Web 设置页均支持毛玻璃「发现新版本」OTA 更新卡片。
4. **双向实时跟手弹簧侧滑抽屉 + 高质感微交互（`app.js` / `styles.css`）**：
   - 手机/窄屏支持双向实时跟手侧滑（右滑拉出左侧栏、对话页左滑拉出右侧详情、反向轻滑弹性关闭），基于 120Hz `translate3d`、惯性速度阈值与水平滚动容器防误触；
   - 对标 Emil Kowalski / Taste-Skill / DSH Go 升级弹簧曲线、勾选态蓝色开关与弹窗层次。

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

- Android APK 随 `v0.16.0` tag 由 `.github/workflows/build-android-apk.yml` 自动打包发布（`versionCode 16000`，含 100% 独立全功能运行、原生 `ElaraNet`/`ElaraFiles`、无 CORS 推送更新安装、跨端文件互传与大脑同步、无障碍手机自控与真全屏）。
- 切勿提交 `data/` 运行时数据库、工位副本与账号凭据。
