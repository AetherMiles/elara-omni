# ELARA Omni (v0.24.0)

独立跨端、可不断进化的全能 AI 助手、多 Agent ACP 枢纽、Skydive 实时语音看屏操控与 Android 移动伴侣（与 [Developer Hub](https://github.com/AetherMiles/developer-hub) 双向联动）。

进入 [蜂巢总部](docs/HIVE_HANDOFF.md) 查看派活流程、子任务、故障恢复和维护说明。

## v0.24.0 根治离线语音 PyAV 崩溃 + 深度融合开源 Live2D Cubism 4 引擎（眼动/口型同步/自定义 ZIP）+ 高质感双栏上传工坊与定制全身立绘

- **根治离线语音 `metadata_errors` 报错（`server.py`）**：
  - 针对 `PyAV 19.x` 移除 `av.open(..., metadata_errors="ignore")` 导致的 `faster-whisper` 崩溃，新增 `_decode_audio_to_f32_16k`（WAV 走纯 Python `wave` ~1ms 解码，WebM/Opus/M4A/MP3/OGG 走本机 `ffmpeg` 16kHz f32le 管道解码）并注入简体中文 `initial_prompt` 与无 VAD 兜底重试；真实语音端到端实测 MP3/WebM/WAV 均在 **0.41–0.44 秒** 内精准离线转写为简体中文。
- **深度融合开源 Live2D Cubism 4 引擎（借鉴 `Open-LLM-VTuber` / `Project AIRI` / `guansss/pixi-live2d-display`）**：
  - 本地离线内置 `PixiJS 6.5` + `Live2D Cubism 4 Core` + `pixi-live2d-display` 与官方全身拟人模型 `Hiyori`（优化纹理后全套仅 2.43 MB，双端离线秒开）；
  - 新增 [stage_live2d.js](elara_omni/web/stage_live2d.js)：支持鼠标/触摸实时眼动与头部追踪、点击触发身体互动动作、拖拽平移与滚轮缩放、`全身/半身/特写` 机位切换、以及 **60fps 实时 WebAudio 语音口型同步（`ParamMouthOpenY`）**，在「试听音色」与「实时语音通话」中角色嘴型随语音实时开合；
  - 后端 [avatars.py](elara_omni/avatars.py) / [server.py](elara_omni/server.py) 新增 **自定义 Live2D `.zip` 模型包上传**（64 MB 上限、严格 zip-slip 与扩展名白名单校验、自动定位 `.model3.json` 并由 `GET /api/avatars/<id>/live2d/<subpath>` 下发）；同步将 `Open-LLM-VTuber`、`moeru-ai/airi`、`guansss/pixi-live2d-display` 收录至自主进化雷达。
- **精致高级的数字人展示与双栏拖拽上传工坊（ELARA Omni + Developer Hub）**：
  - 3 位内置数字人（`艾拉拉`、`小慕 · 成长教练`、`星穹 · 研发架构师`）全面升级差异化 720×960 全身拟人立绘海报（彻底告别重复圆头 Q 版图标）；
  - 英雄舞台重构为 **三模切换（Live2D 全身 | 3D 骨骼 | 全身立绘）+ 右侧 3 格规格卡与人设面板**；创建/上传面板升级为 **左侧 3:4 实时预览 + 立绘/Live2D `.zip`/3D `.glb` 三区拖拽上传槽位 + 右侧分组表单与字数计数**；同步修复 3D 舞台支持左键/单指直接 360° 旋转（免按 Shift）与工作台首屏输入框满宽比例。

## v0.23.0 手机后台常驻保活控机 + 极简高质感语音栏与离线秒转写 + 通用 API 中心（根治 404）+ 双模式拟人全身 3D/9:16 数字人舞台 + ELARA Cortex 4 层全局记忆压缩

- **Android 无障碍后台常驻桥接（App 切后台/锁屏仍可控手机 & 原生切歌）**：
  - `ElaraAccessibilityService.java` 持久化保存已配对电脑地址与配对码并内置 Java 后台常驻守护线程（`runNativeBridgeLoop`），即便 ELARA Omni 切到后台或锁屏仍持续向电脑发心跳与轮询执行点击/滑动/应用启动/媒体键切歌（`AudioManager.dispatchMediaKeyEvent`）；新增 `phone_media_control` 工具与 Skydive `后台保活在线 ✓` 状态标识。
- **离线秒开语音识别 + 极简克制底部语音栏（去浮夸遮屏大球）**：
  - `server.py` 优先加载本地缓存的 `faster-whisper-base`（`local_files_only=True`，实测离线 **0.85 秒** 秒开无网络阻塞），并自动回退云端 SenseVoice / Whisper；Android 补齐 `ElaraVoice.launchSystemVoiceIntent()` 兼容国产 ROM；
  - `voice.css` / `index.html` / `station.css` 彻底移除屏幕中央遮挡消息的巨大蓝球与喧宾夺主的双层渐变横幅，重塑为轻量底部毛玻璃语音条（消息区全程清晰可见）。
- **根治 `dsh / deepseek-flash HTTP_404` + 通用 API 中心一键拉取模型**：
  - `providers.py` / `config.py` / `engine.py` / `mobile_local_backend.js` 走 API Key 时自动将 OAuth 专属 `deepseek-flash` 纠正为 `deepseek-chat` 并关闭不兼容视觉位，同时将明确的手机操控请求自动路由给拥有手机工具的 `ELARA Omni`；
  - 扩充 11 套通用预设（任意 OpenAI 兼容中转站 / DeepSeek / 硅基流动 / OpenRouter / 通义千问 / Kimi / 智谱 / Claude / Ollama），新增 `POST /api/channels/fetch-models` 与渠道卡片/编辑框 **「自动拉取模型」** 按钮一键拉取全部可用模型并共享给所有引擎。
- **双模式拟人全身数字人舞台（WebGL2 41 骨骼全身 3D + 9:16 全身立绘）**：
  - 复用零依赖严格 CSP WebGL2 骨骼引擎 `stage3d.js`（与 Developer Hub `/studio/avatars/` 同源），在数字人页与语音通话中提供 **全身 / 半身 / 特写** 机位、`挥手 / 开心 / 思考 / 旋转` 动作、360° 拖拽预览与自定义 `.glb` / `.vrm` 3D 模型上传（48 MB 限额 + `glTF` 魔数校验），并支持 9:16 拟人全身立绘双模式自由切换。
- **ELARA Cortex 4 层全局记忆压缩与 Developer Hub 联邦记忆（融合 Letta / Mem0 / Graphiti）**：
  - 新增 `cortex_memory.py` 与 `/api/cortex/*`（PC 与手机独立端同步支持）：L1 核心个人理解画像 + L2 结构化时序事实（中文 2-gram 重合冲突替代 + 密钥/密码红线拦截）+ L3 每 12 轮自动静默提取压缩 & 手动 **「✦ 一键全局压缩提取」** + L4 实时读取 Developer Hub 已审批正式记忆并支持将画像一键推送到 DevHub 审批队列。

## v0.22.0 类 ChatGPT 全模态上传 + 全屏实时语音与视频通话 + 双端数字人资产库与 Developer Hub 联动

- **类 ChatGPT 全模态附件上传（`media_ingest.py` / `app.js` / `mobile_local_backend.js`）**：
  - 聊天输入框全面支持点击、粘贴与**拖拽上传** **文档与代码**（零依赖解析 `.docx` / `.xlsx` / `.pptx` / `.pdf` / `.csv` / `.md` / `.json` / 代码）、**图片**、**视频**（前端 Canvas 自动按时间轴抽取 3 张关键帧送视觉模型连续理解）与 **语音音频文件**（`.wav` / `.mp3` / `.m4a` / `.ogg` 自动转写），单文件上限 `32 MB`；
  - 已发送的文档与语音气泡自带 **「↗ DevHub」** 一键交接按钮，可将摘要直推 Developer Hub 审批与知识队列。
- **类 ChatGPT 全屏实时语音通话 & 实时视频通话（`call_stage.js` / `call.css`）**：
  - 对话顶栏与数字人卡片均可一键发起 **📞 语音通话** 或 **🎥 视频通话**；
  - **语音通话**：全屏氛围舞台呈现当前数字人形象与随实时人声分贝脉动的呼吸光环、动态实时字幕、静音/打字插话、**点击头像瞬间打断播报（Barge-in）** 与全双工连续对话循环；
  - **视频通话**：支持手机前/后置摄像头实时画面与桌面端 **共享屏幕**，右上角悬浮数字人小窗，每说完一句自动抓取高清画面帧与语音一并送入视觉模型，实现真正「边看边聊」；通话中可随时无缝切换数字人或升降级语音/视频模式。
- **双端数字人资产库 + Developer Hub 双向同步（`avatars.py` / `avatars_ui.js` / Developer Hub `/studio/avatars/`）**：
  - 侧栏新增 **「数字人资产」** 一级页面，内置 `艾拉拉 / 小慕 / 星穹` 预设，支持上传照片/头像自建专属数字人（自定义人设提示词、音色试听、`Live 2D` / `3D VRM` / `LiveTalking` 驱动模式与外部实时口型接口）；
  - 自动发现并同步本机 **Developer Hub 数字人资产工坊（`/studio/avatars/`）** 中由 AI 快速生图一键创建的数字人资产；切换当前数字人后全局实时更新聊天头像、系统人设提示词、实时语音/视频通话形象与专属音色。

## v0.21.0 伴侣与规划高质感全面重构 + 晨雾工作台协调重塑 + 遥测精准修复与下拉零偏移

- **伴侣与规划高质感大改版（融合 Super Productivity / Open-Sunsama / Zero Calendar / Vikunja / QwenPaw 精华）**：
  - 清除杂乱彩色 Emoji，全线切换 1.75px 纤细 Lucide 线性矢量图标；上线 **伴侣主动晨间/晚间简报条 + 环形今日完成度进度 + 8h 负荷预算条 + 7 天互动周条**；
  - 桌面端升级 **左侧任务流 + 右侧 24h 时间轴（Time-Blocking）与番茄专注计时器** 双栏工作台（手机端自动折叠自适应，零溢出）；
  - 点击任意任务打开 **Vikunja 风格详情抽屉**（编辑日期时间、预计时长 `15–120m`、重复周期 `每天/工作日/每周`、子任务清单 Checklist 与备注），支持重复日程完成后自动生成下一次、时间冲突红标高亮、标准 `.ics` 日历离线导出、**Graphiti 风格结构化长期记忆卡片** 与本机 **Developer Hub 项目/待审同步条**；
  - 新增聊天 Agent 原生规划工具（`plan_list` / `plan_add` / `plan_update`，双端同步），在对话中一句话即可增改日程并实时刷新页面、手机桌面小组件与锁屏提醒。
- **工作台首屏协调重塑（`station.css` / `command.js` / `index.html`）**：告别生硬深蓝横幅与错位拉伸角，升级为与整体晨雾蓝玻璃一致的 **Mist-Aurora 光晕英雄卡**（暗黑极夜主题自动切换深海曜石玻璃），首页新增 **今日规划** 卡片并精准统计「已认证 / 已安装」成员数与「技能 + 配方」总数。
- **根治 Token 缓存命中率 `1086%` 虚高与下拉菜单二次点击偏移**：
  - [providers.py](elara_omni/providers.py) 修复 Anthropic / DeepSeek 官方账号协议中 `input_tokens` 未计入 `cache_read_input_tokens` 导致的超 100% 命中率与分母偏小问题，并区分「当前上下文窗口占用」与「会话累计消耗 tokens」（兼容自动修正历史旧会话）；
  - [ui_popovers.js](elara_omni/web/ui_popovers.js)（自 `app.js` 拆出独立模块）改用未变换布局尺寸 `offsetWidth`/`offsetHeight` 计算定位并支持点击同一触发器平滑收起，彻底消除下拉菜单点两次发生位置偏移。

## v0.20.0 稳定流畅与自主进化三大升级包（原生逐字流式 + 异步分片存储 + 锁屏提醒 + 发图识图 + Mem0 自动记忆 + 免提语音通话 + 交互式桌面小组件）

- **包 1 · 稳定、极速与多模态日常体验**：
  - **手机原生逐字 SSE 流式输出（`MainActivity.java` `httpPostStreamAsync` / `mobile_local_backend.js`）**：DeepSeek 官方账号（`x-dsh-auth-token`）与无 CORS 自定义中转通道全面支持原生逐行 SSE 流式打字与中途取消，首字延迟显著降低；
  - **异步分片存储告别 5MB 上限与掉帧（`ElaraStorage` + IndexedDB 自动迁移）**：对话消息按会话独立分片原子写入 `filesDir/elara_db/chat_<cid>.json`，自动将历史 `localStorage` 数据无感迁出；
  - **锁屏系统日程提醒（`ElaraReminderReceiver.java` / `ElaraReminder`）**：自然语言规划中带时间的待办自动设置提前 10 分钟与准点两档 `AlarmManager.setAndAllowWhileIdle` 锁屏提醒，完成或删除自动取消；
  - **对话发图识图 + 一键转规划（`index.html` / `app.js` / `engine.py` / `providers.py` / `mobile_local_backend.js`）**：聊天框新增 **「＋ 发图」**（支持拍照/相册/剪贴板粘贴，前端自动压缩至 ≤ 1280px JPEG，双端透传视觉模型），含时间日期的回复底部一键 **「📅 存为规划」**。
- **包 2 · 工程解耦、自动化前端单测与 CI 质量门禁**：
  - 将原 2,902 行 `patch_android.py` 中的全部 Java/XML 拆分为 `mobile_app/native_templates/` 真实源码文件（`patch_android.py` 瘦身至 ~215 行）；
  - 从 `styles.css` 拆分独立 `voice.css` 与 `planner.css`（并同步注册到 `server.py` 静态白名单）；
  - 新增 `tests/test_frontend_logic.mjs`（`node --test` 覆盖 20+ 中文 NLP 边界、SSE 拼包、Mem0 冲突检测、分片存储与提醒调度），并纳入 `.github/workflows/ci.yml` 与 Linux 无头浏览器 E2E 门禁。
- **包 3 · Mem0 自动记忆、免提连续语音通话、可打勾桌面小组件与无感跨端同步**：
  - **Mem0 自动记忆候选与冲突替换（`evolution.py` / `server.py` / `mobile_local_backend.js` / `app.js`）**：每轮对话自动抽取非涉密偏好与习惯，自动识别与旧 `memory.md` 条目的冲突，在回复下方弹出轻量 **「✨ 发现新记忆 · ✓ 记住 / ✓ 替换 / 忽略」**（人工点选后写入 +15 XP）；
  - **免提连续语音对话（`skydive.js` / `voice.css` / `MainActivity.java`）**：语音浮层新增 **「🎙 连续对话」** 开关，播完回复自动重新聆听，轻点天空云球可随时打断插话；
  - **交互式桌面规划小组件 + 深色主题适配（`ElaraPlanWidgetProvider.java`）**：手机桌面小组件每条待办左侧可直接点 `○` 原地打勾完成并回传同步到 App，自动匹配浅色/暗黑极夜主题；
  - **手机 ↔ 电脑无感静默大脑同步**：已配对主机在线时后台静默同步记忆、技能、避坑与规划，离线零报错零打扰。

## v0.19.0 类 ChatGPT 语音声效与动态云球 + Dot/Muse 个人伴侣与中文自然语言智能规划 + 手机桌面今日规划小组件 + 热门开源精华融入

- **类 ChatGPT 语音声效反馈与动态云球（`skydive.js` / `styles.css` / `index.html`）**：内置零依赖 WebAudio 谐波玻璃音效与微震触感反馈（按下说话、发送、取消与勾选待办均带清脆高级声效），语音界面中央升级为随实时人声分贝呼吸形变的蓝白流云球（`#voice-sky-orb`），设置页可随时开关。
- **Dot / Muse 风格个人伴侣 + 中文自然语言智能规划（`planner.js` / `store.py` / `server.py` / `engine.py`）**：
  - 侧栏新增 **「伴侣与规划」** 一级视图，集齐 **📥 规划 / 🎯 目标 / 💡 点子 / ✨ 伴侣** 四大标签；
  - 规划收件箱输入任意中文自然语言（如「今天晚上张老师的现代分析技术上课时间提前20分钟，晚上18：40上课 记得带笔和纸」），实时离线解析出 `今天 18:40 · 周六` 与 `🌙 今晚` 可移除标签并自动归类到 **收件箱 / 今天 / 今晚 / 即将到来**，有具体时间的事项支持一键 **⏰ 设手机系统闹钟** 与右下角 **🌙 每日收尾**（顺延未完成 + 沉淀每日小结到记忆）；
  - 支持给专属智能体自定义取名（艾拉拉 / 小慕 / Dot / Phoenix / 自定义）、选择陪伴风格与追踪六大生活领域目标，伴侣个性与今日日程自动注入系统记忆上下文。
- **原生 Android 手机桌面今日规划小组件（`ElaraPlanWidgetProvider.java` / `ElaraWidget`）**：每次新增或完成任务自动刷新手机桌面小组件，在「伴侣与规划」右上角点 **「📌 放到手机桌面」** 一键固定到澎湃 OS / Android 桌面，随时看今晚 `18:40` 安排并点按直达规划页。
- **热门开源精华融入（`self_evolve.py` / `transfer_hub.py`）**：汲取 `mem0ai/mem0`、`letta-ai/letta`、`getzep/graphiti`、`pipecat-ai/pipecat`、`johannesjo/super-productivity`、`Deyweaver/DeyWeaver` 架构精髓并全部纳入自主进化雷达；同步支持手机 ↔ 电脑一键无损合并规划、目标与点子。

## v0.18.0 固定签名免卸载覆盖升级 + 手机独立直登 DeepSeek 官方账号 + 手机打开直进聊天 + 单排排版精修与 Win32 乱码清理

- **永久固定 APK 签名（告别每次卸载重装，`mobile_app/elara-debug.p12` + `patch_android.py` + `build-android-apk.yml`）**：Gradle 构建全面接入固定调试签名证书（并支持 `ELARA_KEYSTORE_B64` 覆盖），从 `v0.18.0` 起后续所有 OTA 更新均可**直接原地覆盖升级**，100% 保留聊天记录、账号登录、记忆与技能。
- **手机端与电脑端权限完全一致：不连电脑直接登录 DeepSeek 官方账号（`ElaraAuth` + `mobile_local_backend.js`）**：`MainActivity.java` 新增本机临时 OAuth 回调服务 `ElaraAuth.startLoopbackCallback()`；手机独立运行也能一键拉起系统浏览器完成 DeepSeek 官方 PKCE 授权、查看实时余额与赠金、拉取实时官方模型目录并直接消耗官方账号额度对话（免 API Key、无需连电脑）。
- **手机端打开直进聊天 + 单排清爽按钮排版（`config.py` / `styles.css` / `index.html` / `app.js`）**：手机端与窄屏默认启动直达对话页（打开即聊即说，可在「设置 → 外观与体验 → 启动默认进入」自由切换自动/直接聊天/工作台）；将模型弹窗的「额度与路由模式」「最大执行步数」与全部胶囊按钮改为自适应单排不折行布局。
- **修复 Skydive 窗口列表乱码 `桓睩呪獡䵫獡k`（`desktop_cua.py`）**：自动识别并过滤 `WS_EX_TOOLWINDOW` 浮层工具窗、`DWMWA_CLOAKED` 休眠幽灵窗及第三方软件 UTF-16LE 字节错位乱码标题（如 `ShiwjTaskMask`），并自动去重同名窗口。

## v0.17.0 豆包/Apple 级光晕无弹窗实时语音 + 可自定义执行步数 + 零卡顿全异步提速 + 100% 独立手机全功能包

- **告别丑陋系统弹窗：豆包 / Apple 级光晕无弹窗实时语音输入（`patch_android.py` / `skydive.js` / `styles.css`）**：
  - Android 底层改用无弹窗 `SpeechRecognizer` + `RecognitionListener`（并同步为 16kHz 录音推实时分贝 RMS），彻底消除老旧白底灰条系统语音弹窗；
  - 上线底部渐起柔光光晕面板、顶部彩色声浪胶囊、24 根纯 GPU 声浪共振条与实时流式字幕预览，支持 **点一下说话** 与 **按住说话 / 上滑红晕取消**，电脑端浏览器同步支持 WebAudio 实时声浪。
- **单次最大执行步数全端自由配置 + 死循环防护（`config.py` / `engine.py` / `mobile_local_backend.js` / `app.js`）**：
  - 默认执行步数由 `12` 升级为 `24`，在 **设置 → AI → 最大执行步数**、**顶栏模型弹窗**、**右侧会话面板** 均可一键调节（`12 / 24 / 48 / 80 / 200` 及自定义数值）；
  - 新增连续 3 次重复工具调用拦截器、倒数第 2 步自动收尾提示，以及触达上限时的 **「⚡ 调高步数并继续」** 一键续跑。
- **彻底解决首页切对话卡顿与操作掉帧（`MainActivity.java` / `styles.css` / `app.js`）**：
  - `ElaraNet` 与局域网扫描全面改用后台线程池异步回调（`httpGetAsync` / `httpPostAsync` / `discoverLanHostsAsync`），彻底消除启动后主线程同步网络阻塞；
  - 移除拖垮 Android WebView 硬件渲染的 `background-attachment: fixed`，为消息列表引入渲染缓存与 `content-visibility: auto`，首页切入对话瞬开不掉帧。
- **真正完整自洽的独立手机端功能包（不依赖电脑）**：
  - 修复手机独立端对话 `/send`、SSE `conv_id`、蜂巢 `/hive/run`、技能结晶/反思、云端 Whisper 独立语音转文字等全部路由；
  - 新增 Android 原生 `ElaraDevice` 设备控制桥与 **16 项手机独立工具**：直接设系统闹钟/倒计时、直接音乐切歌/暂停/调音量、查询电池与存储、读写剪贴板、推送原生系统通知、拉起快捷控制中心（录屏/Wi-Fi/蓝牙）与本地 JS 计算沙箱。

## v0.16.0 手机 100% 独立离线/5G 全功能运行 + 无 CORS 云端推送更新 + 手机↔电脑跨端互传与大脑同步

- **手机端 100% 独立运行全部功能（无需连电脑，`ElaraNet` + `ElaraFiles` + `mobile_local_backend.js`）**：
  - 在 `MainActivity.java` 新增原生无 CORS 网络桥 `ElaraNet` 与沙箱工作区文件桥 `ElaraFiles`；
  - 手机独立版（不连电脑 / 出门 5G）完整运行 **联网搜索 `web_search` / 网页抓取 `fetch_url`、本机文件读写与浏览器、全套手机无障碍操控、流式对话 + Claude/DeepSeek/OpenAI 中转、3 模式蜂巢协作、定时自动化调度器、3 层自主进化（技能/避坑反思/`memory.md`）、自主进化 GitHub 真实检索**，零阉割、零死按钮。
- **独立手机端直接云端推送更新与原生进度条安装**：通过原生 `ElaraNet` 彻底绕过 GitHub Releases `302` 重定向 CORS 限制（并支持局域网高速中继 + 镜像兜底），手机端不连电脑也能自动检测最新打包 APK，弹窗显示更新日志并走原生 `FileProvider` 进度条直接安装覆盖升级。
- **可选扫码联动电脑：双向互传文件 + 大脑记忆技能同步 + 远程互控（`transfer_hub.py` / `features.js`）**：新增 **「📡 跨端互传与同步」**（支持在手机独立版中直接连接已配对电脑，高速互传照片/视频/文档/文本、一键保存并调起手机系统打开，一键无损合并同步双端 `memory.md` / 进化技能 / 避坑经验，随时可切换全功能电脑控制）。

## v0.15.0 手机端 100% 完整同款全功能界面（不阉割）+ 原生应用内下载安装 + 离线语音全通 + 扫码零播放图标

- **手机独立版 = 100% 完整工作台（不再阉割，`mobile_local_backend.js` + `patch_android.py`）**：Android APK 直接打包整套 `elara_omni/web/` 完整前端与内置虚拟引擎，离线/5G 不连电脑照样拥有一模一样的 **工作台、对话（流式 Markdown + 手机无障碍自控工具循环）、蜂巢多角色协作、Skydive 手机操控、API 与模型、自主进化、全部功能、设置、双向跟手侧滑与双主题**；随时点左下角卡片或「电脑联动」一键扫码/自动发现接入电脑工作台。
- **原生应用内进度条下载并调起系统安装 APK（彻底解决点更新没反应）**：`MainActivity.java` 注册 `WebView.setDownloadListener`、多跳转 `HttpURLConnection` 下载器、`FileProvider` 与 `REQUEST_INSTALL_PACKAGES`，点击「立即更新」或下载页按钮实时展示下载进度并在完成后自动弹出 Android 系统安装器。
- **全机型可用语音系统（解决国产 ROM 语音完全用不了）**：新增原生 Android `ElaraVoice`（系统语音识别 Intent + 原生 16kHz WAV 录音 + 离线中文 `TextToSpeech` 播报）与电脑主机离线 `faster-whisper` 端点 `POST /api/stt`，支持手机 App 与桌面浏览器零 Google 依赖精准中文语音识别与播报。
- **极简免输长 Token 配对（`v0.15.1`）**：彻底告别手输 32 位长 Token！手机端验证弹窗新增 **「✨ 一键向电脑请求放行」**（电脑端弹出放行条点击「允许」后手机 0.5 秒自动登录）与 **6 位数字轮换短码**（防爆破限流、输满 6 位自动提交），并保留扫码直连。

## v0.14.0 独立手机端 AI App 双模运行 + 浏览器扫码局域网高速下包与主机一键更新

- **手机端双模运行（独立 App ↔ 电脑联动，`mobile_app/www/index.html`）**：
  - **独立助手模式（无需电脑开机）**：手机 App 内置独立 ReAct Agent 工具循环与本地会话存储，在「⚙ 设置」填入 DeepSeek / 硅基流动 / OpenAI / 自定义中转 Key 后，出门用 5G 也能直接对话、语音输入并调用原生无障碍服务操控自己的手机（打开应用、读屏、点击滑动与输入，受本地权限与敏感支付护栏保护）；
  - **无缝联动电脑模式**：切换「💻 电脑联动」一键扫码或同 Wi-Fi 自动发现主机，接入电脑端多 Agent 蜂巢、Skydive 双控、DevHub 审批与本地免费 Ollama，随时可切回手机独立模式。
- **手机浏览器扫码局域网高速下载 APK + 本机主机终端一键更新（`apk_relay.py` / `server.py`）**：
  - 电脑端通过主机代理将最新 `ELARA-Omni-vX.Y.Z.apk` 缓存至 `data/apk_cache/`，并在「设置 → 手机直连」提供专用 **「📱 手机浏览器扫码下载 / 更新 App」** 二维码（指向 `http://<lan_ip>:8765/download/app` → `/download/latest.apk`），手机免代理满速局域网直接覆盖升级；
  - 设置页新增 **「更新本机主机终端（Git Pull）」**（检查远端提交 + 脏工作区防护 + 确认快进拉取并自动重启服务）。

## v0.13.0 手机本机无障碍自主操控、局域网自动发现重连与全机型离线扫码

- **手机本机自主操控（`ElaraAccessibilityService.java` / `phone_bridge.py` / `tools.py` / `skydive.js`）**：不再局限于手机遥控电脑！Android APK 内置原生无障碍操控服务（无需 Root），支持读取手机界面控件树、Android 11+ 无弹窗真机截屏、点击/长按/滑动手势、输入框文本填入、返回/主页/多任务系统键以及搜索启动本机全部已安装应用（微信/B站/高德/设置等）；ELARA 新增 5 个手机操控工具并在 Skydive 提供 **「💻 操控电脑 | 📱 操控手机」** 双目标切换、五项细粒度权限开关、敏感支付/卸载高危护栏与一键急停。
- **零摩擦扫码配对 + 局域网自动发现重连**：手机端内置 MIT 纯 JS 离线扫码引擎 `jsQR` + `BarcodeDetector` 双引擎兜底（无需 Google 服务，完整兼容澎湃 OS / 鸿蒙 / 全机型实时相机与相册截图识别）；电脑主机新增 UDP `:8769` 无密发现信标，手机同 Wi-Fi 下电脑换 IP 后自动搜到主机并沿用已存配对码一键直连，告别反复手输。

## v0.12.0 引擎认证引导、双向跟手侧滑、手机实时扫码与开源自主进化

- **DSH Go 同款多引擎登录/认证引导（`acp_hub.py` / `app.js`）**：切换 `Claude Agent`、`Codex`、`DSH`、`Gemini CLI`、`Qwen Code`、`OpenCode` 时自动探测本机 CLI 凭据与渠道 Key；未认证时主动弹出毛玻璃 **「登录 \<Agent\>」** 面板（官方账号登录 / 自定义渠道 API Key / 在主机终端一键打开登录 / 仍然使用），同时修复外部 CLI `stdin` 阻塞导致的 3 秒警告与报错卡片直达登录。
- **自主进化 · 开源精华引擎（`self_evolve.py` / `evolve.js`）**：内置前沿前端与 Agent 开源雷达并支持任意 GitHub 仓库/关键词检索；抓取 README/Release 提炼**代码级升级提案**，一键在隔离工位副本修改代码并运行自动化测试（最多自动修复 2 轮），经你审阅统一 Diff 与测试报告后再确认合入，并支持原子**一键撤回**。
- **双向实时跟手弹簧侧滑抽屉 + 高质感微动效**：对标 Emil Kowalski / Taste-Skill / DSH Go 手感，手机端任意位置右滑跟手拉出左侧导航、对话页左滑拉出右侧详情、反向轻滑弹性回弹关闭（120Hz `translate3d` + 渐进遮罩 + 滑动容器防误触），并升级 DSH Go 同款带勾选态蓝色开关与卡片光影层级。
- **Android 手机端真全屏 Edge-to-Edge + 实时相机扫码 + OTA 更新弹窗（`mobile_app/`）**：`mobile_app/scripts/patch_android.py` 为 Android APK 注入真全面屏 Edge-to-Edge（透明状态栏/导航栏 + 刘海/挖孔 `SHORT_EDGES` + 随深浅主题切换状态栏图标反色 + 可选纯沉浸隐藏系统栏），消除顶部黑条与底部白条；内置实时取景框扫码（`getUserMedia` + `BarcodeDetector`）、相册二维码截图识别、自动注入 `CAMERA` 权限及毛玻璃 **「发现新版本」** OTA 弹窗。

## 主机端能力评估与蜂巢文件接力合入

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
   - `mobile_app/` 为标准 Capacitor 6 Android 工程，已通过 GitHub Actions 云端发布 [`ELARA-Omni-v0.16.0.apk`](https://github.com/AetherMiles/elara-omni/releases/tag/v0.16.0) 与 `latest.json` 应用内 OTA 更新清单（手机 100% 独立全功能运行 + 免 CORS 推送更新原生安装 + 跨端互传与大脑同步 + 无障碍手机自控 + 真全屏）。

## 快速启动
```powershell
python -m elara_omni.server --host 0.0.0.0 --port 8765
```
或直接双击 `run_host.bat`，打开 `http://127.0.0.1:8765`。
