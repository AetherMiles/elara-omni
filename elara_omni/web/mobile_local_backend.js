// 100% Full-Feature Standalone In-App Backend for ELARA Omni Android APK.
// Activates ONLY when running standalone inside Capacitor (localhost + ElaraSystemBars)
// so the phone runs EVERY view & capability independently without needing a PC,
// while also supporting optional QR/LAN linkage for bidirectional file transfer & brain sync!
(function () {
  const IS_STANDALONE =
    Boolean(globalThis.__ELARA_FORCE_STANDALONE__) ||
    ((location.hostname === "localhost" || location.hostname === "127.0.0.1") &&
      !location.port &&
      Boolean(window.ElaraSystemBars));

  window.__ELARA_STANDALONE__ = IS_STANDALONE;
  if (!IS_STANDALONE) return;

  const APP_VER = "0.36.0";
  const FALLBACK_OTA = "https://github.com/AetherMiles/elara-omni/releases/latest/download/latest.json";
  const OTA_MIRRORS = [
    "https://gh-proxy.com/",
    "https://hk.gh-proxy.com/",
    "https://v6.gh-proxy.com/",
  ];
  const DS_PLATFORM = "https://platform.deepseek.com";
  const DS_API = "https://api.deepseek.com";
  const DS_CLIENT_HDRS = { "x-client-platform": "desktop-linux", "x-client-version": "0.3.0" };
  const DEFAULT_DS_MODELS = [
    { id: "deepseek-flash", name: "V4.1 Flash", raw_name: "DeepSeek Flash", context_window: 1048576, supports_vision: true, supports_thinking: true, badge: "视觉 · 极速" },
    { id: "deepseek-chat", name: "V3 Chat", raw_name: "DeepSeek Chat", context_window: 131072, supports_vision: false, supports_thinking: false, badge: "通用对话" },
    { id: "deepseek-reasoner", name: "R1 Reasoner", raw_name: "DeepSeek Reasoner", context_window: 131072, supports_vision: false, supports_thinking: true, badge: "深度推理" },
  ];
  const RISK_WORDS = ["支付密码", "确认付款", "立即支付", "转账确认", "银行卡密码", "恢复出厂", "格式化手机", "确认卸载"];
  const realFetch = window.fetch.bind(window);
  const RealEventSource = window.EventSource;

  const load = (k, def) => {
    try { return JSON.parse(localStorage.getItem(`elara_sa_${k}`) || "null") ?? def; }
    catch { return def; }
  };
  const save = (k, v) => {
    try { localStorage.setItem(`elara_sa_${k}`, JSON.stringify(v)); }
    catch {}
  };
  const nowIso = () => new Date().toISOString().slice(0, 19);
  const uid = (p) => `${p}_${Math.random().toString(36).slice(2, 10)}`;

  // ── Sharded Off-localStorage Async Storage (Native ElaraStorage -> IndexedDB -> RAM) ──
  const pendingStore = new Map();
  window.__elaraStorageCb = (reqId, ok, data) => {
    const entry = pendingStore.get(reqId);
    if (!entry) return;
    pendingStore.delete(reqId);
    clearTimeout(entry.timer);
    entry.resolve({ ok: Boolean(ok), data: String(data || "") });
  };

  let idbPromise = null;
  function openIdb() {
    if (idbPromise) return idbPromise;
    if (typeof indexedDB === "undefined") return Promise.resolve(null);
    idbPromise = new Promise((resolve) => {
      try {
        const req = indexedDB.open("elara_omni_shards_v1", 1);
        req.onupgradeneeded = () => {
          const db = req.result;
          if (!db.objectStoreNames.contains("kv")) db.createObjectStore("kv");
        };
        req.onsuccess = () => resolve(req.result);
        req.onerror = () => resolve(null);
      } catch { resolve(null); }
    });
    return idbPromise;
  }

  async function shardReadJson(key, fallback = null) {
    if (window.ElaraStorage?.readJsonAsync) {
      const res = await new Promise((resolve) => {
        const reqId = uid("sr");
        const timer = setTimeout(() => { pendingStore.delete(reqId); resolve({ ok: false, data: "" }); }, 6000);
        pendingStore.set(reqId, { resolve, timer });
        try { window.ElaraStorage.readJsonAsync(reqId, key); }
        catch { clearTimeout(timer); pendingStore.delete(reqId); resolve({ ok: false, data: "" }); }
      });
      if (res.ok && res.data) {
        try { return JSON.parse(res.data); } catch {}
      }
      return fallback;
    }
    const db = await openIdb();
    if (!db) return fallback;
    return new Promise((resolve) => {
      try {
        const tx = db.transaction("kv", "readonly");
        const r = tx.objectStore("kv").get(key);
        r.onsuccess = () => resolve(r.result ?? fallback);
        r.onerror = () => resolve(fallback);
      } catch { resolve(fallback); }
    });
  }

  async function shardWriteJson(key, value) {
    const serialized = JSON.stringify(value);
    if (window.ElaraStorage?.writeJsonAsync) {
      return new Promise((resolve) => {
        const reqId = uid("sw");
        const timer = setTimeout(() => { pendingStore.delete(reqId); resolve(false); }, 6000);
        pendingStore.set(reqId, { resolve: (r) => resolve(Boolean(r.ok)), timer });
        try { window.ElaraStorage.writeJsonAsync(reqId, key, serialized); }
        catch { clearTimeout(timer); pendingStore.delete(reqId); resolve(false); }
      });
    }
    const db = await openIdb();
    if (!db) return false;
    return new Promise((resolve) => {
      try {
        const tx = db.transaction("kv", "readwrite");
        tx.objectStore("kv").put(value, key);
        tx.oncomplete = () => resolve(true);
        tx.onerror = () => resolve(false);
      } catch { resolve(false); }
    });
  }

  async function shardDelete(key) {
    if (window.ElaraStorage?.deleteFileAsync) {
      return new Promise((resolve) => {
        const reqId = uid("sd");
        const timer = setTimeout(() => { pendingStore.delete(reqId); resolve(false); }, 5000);
        pendingStore.set(reqId, { resolve: (r) => resolve(Boolean(r.ok)), timer });
        try { window.ElaraStorage.deleteFileAsync(reqId, key); }
        catch { clearTimeout(timer); pendingStore.delete(reqId); resolve(false); }
      });
    }
    const db = await openIdb();
    if (!db) return false;
    return new Promise((resolve) => {
      try {
        const tx = db.transaction("kv", "readwrite");
        tx.objectStore("kv").delete(key);
        tx.oncomplete = () => resolve(true);
        tx.onerror = () => resolve(false);
      } catch { resolve(false); }
    });
  }

  // ── 100% Non-Blocking CORS-Free Native HTTP & Line-by-Line SSE Stream Helpers ──
  const pendingNet = new Map();
  const activeNativeStreams = new Map();
  window.__elaraNetCb = (reqId, rawJson) => {
    const entry = pendingNet.get(reqId);
    if (!entry) return;
    pendingNet.delete(reqId);
    clearTimeout(entry.timer);
    try { entry.resolve(JSON.parse(rawJson || "{}")); }
    catch { entry.resolve({ ok: false, status: 0, error: "JSON parse failed" }); }
  };
  window.__elaraNetChunk = (reqId, line) => {
    const st = activeNativeStreams.get(reqId);
    if (!st) return;
    try { st.onLine?.(String(line || "")); } catch {}
  };
  window.__elaraNetStreamEnd = (reqId, ok, status, errMsg) => {
    const st = activeNativeStreams.get(reqId);
    if (!st) return;
    activeNativeStreams.delete(reqId);
    clearTimeout(st.timer);
    st.resolve({ ok: Boolean(ok), status: Number(status || 0), error: String(errMsg || "") });
  };

  function nativePostStreamAsync(url, headers = {}, bodyText = "", { signal, onLine } = {}) {
    if (!window.ElaraNet?.httpPostStreamAsync) return Promise.resolve(null);
    return new Promise((resolve) => {
      const reqId = uid("ns");
      const timer = setTimeout(() => {
        activeNativeStreams.delete(reqId);
        try { window.ElaraNet.cancelStream?.(reqId); } catch {}
        resolve({ ok: false, status: 0, error: "stream timeout" });
      }, 90000);
      const onAbort = () => {
        if (!activeNativeStreams.has(reqId)) return;
        activeNativeStreams.delete(reqId);
        clearTimeout(timer);
        try { window.ElaraNet.cancelStream?.(reqId); } catch {}
        resolve({ ok: false, status: 0, error: "aborted", aborted: true });
      };
      if (signal) {
        if (signal.aborted) { clearTimeout(timer); resolve({ ok: false, status: 0, error: "aborted", aborted: true }); return; }
        signal.addEventListener("abort", onAbort, { once: true });
      }
      activeNativeStreams.set(reqId, {
        onLine,
        timer,
        resolve: (res) => {
          signal?.removeEventListener?.("abort", onAbort);
          resolve(res);
        },
      });
      try { window.ElaraNet.httpPostStreamAsync(reqId, url, JSON.stringify(headers), bodyText); }
      catch (e) {
        activeNativeStreams.delete(reqId);
        clearTimeout(timer);
        signal?.removeEventListener?.("abort", onAbort);
        resolve({ ok: false, status: 0, error: String(e) });
      }
    });
  }

  function parseSseDeltaLine(line, tcMap, { onText, onReason } = {}) {
    const s = String(line || "").trim();
    if (!s.startsWith("data:")) return "";
    const payload = s.slice(5).trim();
    if (!payload || payload === "[DONE]") return "";
    try {
      const chunk = JSON.parse(payload);
      const delta = chunk.choices?.[0]?.delta || {};
      if (delta.reasoning_content && onReason) onReason(delta.reasoning_content);
      let added = "";
      if (delta.content) {
        added = delta.content;
        if (onText) onText(delta.content);
      }
      for (const tc of (delta.tool_calls || [])) {
        const idx = tc.index ?? 0;
        if (!tcMap.has(idx)) tcMap.set(idx, { id: tc.id || uid("tc"), type: "function", function: { name: "", arguments: "" } });
        const cur = tcMap.get(idx);
        if (tc.id) cur.id = tc.id;
        if (tc.function?.name) cur.function.name += tc.function.name;
        if (tc.function?.arguments) cur.function.arguments += tc.function.arguments;
      }
      return added;
    } catch { return ""; }
  }

  function nativeGetAsync(url, headers = {}) {
    if (window.ElaraNet?.httpGetAsync) {
      return new Promise((resolve) => {
        const reqId = uid("ng");
        const timer = setTimeout(() => {
          pendingNet.delete(reqId);
          resolve({ ok: false, status: 0, error: "timeout" });
        }, 22000);
        pendingNet.set(reqId, { resolve, timer });
        try { window.ElaraNet.httpGetAsync(reqId, url, JSON.stringify(headers)); }
        catch (e) { clearTimeout(timer); pendingNet.delete(reqId); resolve({ ok: false, status: 0, error: String(e) }); }
      });
    }
    if (window.ElaraNet?.httpGetJson) {
      try { return Promise.resolve(JSON.parse(window.ElaraNet.httpGetJson(url, JSON.stringify(headers)))); }
      catch {}
    }
    return Promise.resolve(null);
  }

  function nativePostAsync(url, headers = {}, bodyText = "") {
    if (window.ElaraNet?.httpPostAsync) {
      return new Promise((resolve) => {
        const reqId = uid("np");
        const timer = setTimeout(() => {
          pendingNet.delete(reqId);
          resolve({ ok: false, status: 0, error: "timeout" });
        }, 45000);
        pendingNet.set(reqId, { resolve, timer });
        try { window.ElaraNet.httpPostAsync(reqId, url, JSON.stringify(headers), bodyText); }
        catch (e) { clearTimeout(timer); pendingNet.delete(reqId); resolve({ ok: false, status: 0, error: String(e) }); }
      });
    }
    if (window.ElaraNet?.httpPostJson) {
      try { return Promise.resolve(JSON.parse(window.ElaraNet.httpPostJson(url, JSON.stringify(headers), bodyText))); }
      catch {}
    }
    return Promise.resolve(null);
  }

  async function universalGetText(url, headers = {}) {
    const nat = await nativeGetAsync(url, headers);
    if (nat) return nat;
    try {
      const r = await realFetch(url, { headers, cache: "no-store" });
      return { ok: r.ok, status: r.status, body: await r.text() };
    } catch (e) {
      return { ok: false, status: 0, error: String(e) };
    }
  }

  // ── Persistent On-Phone State ──
  const CHANNEL_PRESETS = {
    universal_openai: { name: "通用 OpenAI 兼容 / 中转站", kind: "openai_compat", base_url: "https://api.openai.com/v1", model: "gpt-4o-mini" },
    deepseek_api_chat: { name: "DeepSeek 官方 API · V3 Chat", kind: "openai_compat", base_url: "https://api.deepseek.com/v1", model: "deepseek-chat" },
    deepseek_reasoner: { name: "DeepSeek 官方 API · R1 Reasoner", kind: "openai_compat", base_url: "https://api.deepseek.com/v1", model: "deepseek-reasoner" },
    deepseek_flash: { name: "DeepSeek 官方账号 · Flash 视觉", kind: "openai_compat", base_url: "https://api.deepseek.com/v1", model: "deepseek-flash" },
    siliconflow: { name: "硅基流动（国内直连）", kind: "openai_compat", base_url: "https://api.siliconflow.cn/v1", model: "Qwen/Qwen2.5-72B-Instruct" },
    openrouter: { name: "OpenRouter 聚合 API", kind: "openai_compat", base_url: "https://openrouter.ai/api/v1", model: "anthropic/claude-sonnet-4" },
    dashscope_qwen: { name: "阿里百炼 · 通义千问", kind: "openai_compat", base_url: "https://dashscope.aliyuncs.com/compatible-mode/v1", model: "qwen-max" },
    moonshot_kimi: { name: "月之暗面 · Kimi", kind: "openai_compat", base_url: "https://api.moonshot.cn/v1", model: "moonshot-v1-auto" },
    zhipu_glm: { name: "智谱清言 · GLM-4", kind: "openai_compat", base_url: "https://open.bigmodel.cn/api/paas/v4", model: "glm-4-plus" },
    tencent_hunyuan: { name: "腾讯混元 · Hunyuan", kind: "openai_compat", base_url: "https://api.hunyuan.cloud.tencent.com/v1", model: "hunyuan-turbos-latest" },
    anthropic_claude: { name: "Claude 官方 API", kind: "anthropic", base_url: "https://api.anthropic.com", model: "claude-sonnet-4-20250514" },
  };

  function normalizeModelForApiKey(baseUrl, model) {
    const bu = String(baseUrl || "").toLowerCase();
    const md = String(model || "").trim();
    if (bu.includes("deepseek.com") && md.toLowerCase() === "deepseek-flash") {
      return "deepseek-chat";
    }
    return md || "deepseek-chat";
  }

  let channels = load("channels", [
    {
      id: "deepseek_flash", name: "DeepSeek 官方", kind: "openai_compat",
      base_url: "https://api.deepseek.com/v1", model: "deepseek-flash",
      api_key: "", proxy_url: "", supports_vision: true,
    },
    {
      id: "siliconflow", name: "硅基流动（国内直连）", kind: "openai_compat",
      base_url: "https://api.siliconflow.cn/v1", model: "Qwen/Qwen2.5-72B-Instruct",
      api_key: "", proxy_url: "", supports_vision: false,
    },
  ]);
  let activeChId = load("active_ch", channels[0]?.id || "deepseek_flash");
  let dsAccount = Object.assign({
    device_id: uid("dev"), token: "", profile: null, balance: null, models: DEFAULT_DS_MODELS,
  }, load("ds_account", {}));
  let pendingOauth = null;
  let settings = Object.assign({
    theme: "mist_blue",
    start_page: "auto",
    voice_sound_feedback: true,
    companion_name: "艾拉拉",
    user_callname: "",
    companion_style: "dot_warm",
    thinking_effort: "medium",
    plan_mode: false,
    permission_mode: "confirm_writes",
    agent_preset: "standard",
    default_agent: "elara",
    default_workspace: "Android 沙箱工作区",
    computer_control_enabled: false,
    web_search_enabled: true,
    collapse_process_on_done: true,
    billing_route: dsAccount.token ? "deepseek_account" : "deepseek_account",
    ota_manifest_url: FALLBACK_OTA,
    idle_reclaim_minutes: 15,
    max_concurrent_agents: 2,
    max_tool_steps: 24,
    pairing_token: "standalone",
  }, load("settings", {}));

  // ── Standalone Digital Human Asset Hub (Built-in + Custom, synced in localStorage) ──
  const BUILTIN_AVATARS = [
    {
      id: "builtin_elara", name: "艾拉拉", role: "全能个人伴侣",
      persona_prompt: "你是用户的专属全能个人智能体「艾拉拉」，温暖灵动、记性极好，擅长日常陪伴、日程规划、手机与电脑操控、多模态识图看视频和工程开发。",
      voice_id: "xiaoyi", voice_label: "晓伊 · 灵动女声", voice_rate: "+0%",
      driver_mode: "live_2d", model_3d_ref: "elara.glb", has_live2d: true,
      live2d_model_url: "/vendor/live2d/hiyori/Hiyori.model3.json", live_endpoint: "",
      source: "builtin", tags: ["默认", "Live2D", "全身"], portrait_url: "/vendor/posters/elara.jpg", icon_url: "/vendor/posters/elara_head.jpg?v=2",
    },
    {
      id: "builtin_muse", name: "小慕 · 成长教练", role: "目标与学习伴侣",
      persona_prompt: "你是温暖而有条理的个人成长教练「小慕」，擅长把目标拆解为可执行时间块、启发思考并陪伴每日收尾复盘。",
      voice_id: "xiaoxiao", voice_label: "晓晓 · 温暖女声", voice_rate: "+0%",
      driver_mode: "live_2d", model_3d_ref: "", has_live2d: true,
      live2d_model_url: "/vendor/live2d/hiyori/Hiyori.model3.json", live_endpoint: "",
      source: "builtin", tags: ["规划", "学习", "温柔"], portrait_url: "/vendor/posters/muse.jpg", icon_url: "/vendor/posters/muse_head.jpg?v=2",
    },
    {
      id: "builtin_architect", name: "星穹 · 研发架构师", role: "全栈与 AI 工程专家",
      persona_prompt: "你是严谨高效的系统架构师「星穹」，回答直击根因、优先基于代码与测试给出可验证方案。",
      voice_id: "yunxi", voice_label: "云希 · 清爽男声", voice_rate: "+5%",
      driver_mode: "live_2d", model_3d_ref: "", has_live2d: false,
      live2d_model_url: "", live_endpoint: "",
      source: "builtin", tags: ["编程", "架构", "高效"], portrait_url: "/vendor/posters/architect.jpg", icon_url: "/vendor/posters/architect_head.jpg?v=2",
    },
  ];
  const VOICE_LABELS_SA = {
    xiaoyi: "晓伊 · 灵动女声", xiaoxiao: "晓晓 · 温暖女声",
    yunxi: "云希 · 清爽男声", yunyang: "云扬 · 沉稳男声", yunjian: "云健 · 活力男声",
  };
  let customAvatars = load("avatars_custom", []);
  let activeAvatarId = load("active_avatar_id", "builtin_elara");

  function listAvatarsLocal() {
    const merged = [...customAvatars, ...BUILTIN_AVATARS].map((a) => Object.assign({}, a, { active: false }));
    let hit = merged.find((a) => a.id === activeAvatarId);
    if (!hit && merged.length) hit = merged[0];
    if (hit) hit.active = true;
    return merged;
  }
  function getActiveAvatarLocal() {
    const all = listAvatarsLocal();
    return all.find((a) => a.active) || all[0];
  }
  function createAvatarLocal(body) {
    const name = String(body.name || "").trim();
    if (!name || name.length > 60) throw new Error("请填写数字人名称（1–60 字）。");
    const vid = VOICE_LABELS_SA[body.voice_id] ? body.voice_id : "xiaoyi";
    const dm = ["live_2d", "vrm_3d", "livetalking"].includes(body.driver_mode) ? body.driver_mode : "live_2d";
    let pUrl = "/vendor/posters/elara.jpg";
    const pb64 = String(body.portrait_b64 || "").trim();
    if (pb64) {
      pUrl = pb64.startsWith("data:image/") ? pb64 : `data:image/jpeg;base64,${pb64}`;
    }
    let iUrl = "/vendor/posters/elara_head.jpg?v=2";
    const ib64 = String(body.icon_b64 || "").trim();
    if (ib64) {
      iUrl = ib64.startsWith("data:image/") ? ib64 : `data:image/jpeg;base64,${ib64}`;
    } else if (pb64) {
      iUrl = pUrl;
    }
    const item = {
      id: uid("av"),
      name,
      role: String(body.role || "全能个人伴侣").trim().slice(0, 60) || "全能个人伴侣",
      persona_prompt: String(body.persona_prompt || "").trim().slice(0, 800),
      voice_id: vid,
      voice_label: VOICE_LABELS_SA[vid],
      voice_rate: "+0%",
      driver_mode: dm,
      model_3d_ref: String(body.model_3d_ref || "").trim().slice(0, 120),
      live_endpoint: String(body.live_endpoint || "").trim().slice(0, 240),
      source: "omni",
      tags: Array.isArray(body.tags) ? body.tags.map((t) => String(t).trim()).filter(Boolean).slice(0, 6) : [],
      portrait_url: pUrl,
      icon_url: iUrl,
      updated_at: nowIso(),
    };
    customAvatars.unshift(item);
    if (body.make_active !== false) activeAvatarId = item.id;
    save("avatars_custom", customAvatars);
    save("active_avatar_id", activeAvatarId);
    return listAvatarsLocal().find((a) => a.id === item.id) || item;
  }
  function setActiveAvatarLocal(id) {
    const all = listAvatarsLocal();
    const hit = all.find((a) => a.id === id);
    if (!hit) throw new Error("未找到指定数字人资产。");
    activeAvatarId = id;
    save("active_avatar_id", activeAvatarId);
    return getActiveAvatarLocal();
  }
  function deleteAvatarLocal(id) {
    if (!customAvatars.some((a) => a.id === id)) throw new Error("内置数字人不可删除。");
    customAvatars = customAvatars.filter((a) => a.id !== id);
    if (activeAvatarId === id) activeAvatarId = "builtin_elara";
    save("avatars_custom", customAvatars);
    save("active_avatar_id", activeAvatarId);
  }

  async function ingestAttachmentLocal(body) {
    const filename = String(body.filename || "attachment.txt").replace(/.*[\\/]/, "").slice(0, 120) || "file.bin";
    const mime = String(body.mime || "").toLowerCase();
    let b64 = String(body.content_b64 || "").trim();
    if (b64.startsWith("data:") && b64.includes(",")) b64 = b64.split(",", 2)[1].trim();
    const ext = (filename.includes(".") ? filename.slice(filename.lastIndexOf(".")).toLowerCase() : "");
    // Prefer paired PC MarkItDown parser for Office/PDF/Audio when connected over LAN!
    const pc = savedPcHost();
    if (pc?.origin && [".pdf", ".docx", ".xlsx", ".pptx", ".wav", ".mp3", ".m4a", ".ogg", ".webm"].includes(ext)) {
      try {
        const hdrs = { "Content-Type": "application/json" };
        if (pc.token) hdrs["X-Elara-Token"] = pc.token;
        const pr = await realFetch(`${pc.origin}/api/attachments/ingest`, {
          method: "POST", headers: hdrs, body: JSON.stringify(body),
        });
        if (pr.ok) return await pr.json();
      } catch {}
    }
    if (!b64) throw new Error("附件内容为空。");
    let binStr = "";
    try { binStr = atob(b64); } catch { throw new Error("附件 Base64 数据无效。"); }
    const bytes = new Uint8Array(binStr.length);
    for (let i = 0; i < binStr.length; i++) bytes[i] = binStr.charCodeAt(i);
    if (bytes.length > 32 * 1024 * 1024) throw new Error("单个附件不能超过 32 MB。");

    const isAudio = mime.startsWith("audio/") || [".wav", ".mp3", ".m4a", ".ogg", ".opus", ".flac", ".aac", ".webm"].includes(ext);
    const isVideo = mime.startsWith("video/") || [".mp4", ".mov", ".mkv", ".avi", ".m4v"].includes(ext);
    const isImage = mime.startsWith("image/") || [".png", ".jpg", ".jpeg", ".webp", ".gif"].includes(ext);
    let kind = isImage ? "image" : (isVideo ? "video" : (isAudio ? "audio" : "document"));
    let text = "";

    if (isAudio) {
      const sttCh = channels.find((c) => c.api_key && /(siliconflow|openai|groq)/i.test(c.base_url || ""));
      if (sttCh) {
        try {
          const fd = new FormData();
          fd.append("file", new Blob([bytes], { type: mime || "audio/wav" }), filename);
          fd.append("model", /siliconflow/i.test(sttCh.base_url) ? "FunAudioLLM/SenseVoiceSmall" : "whisper-1");
          fd.append("language", "zh");
          const r = await realFetch(`${sttCh.base_url.replace(/\/+$/, "")}/audio/transcriptions`, {
            method: "POST", headers: { Authorization: `Bearer ${sttCh.api_key.trim()}` }, body: fd,
          });
          if (r.ok) { const d = await r.json(); if (d.text) text = String(d.text).trim(); }
        } catch {}
      }
      if (!text) text = `（语音文件已上传：${filename}；在模型中心配置硅基流动/OpenAI Key 或联动电脑可自动转写语音内容）`;
    } else if (kind === "document") {
      const decoded = new TextDecoder("utf-8", { fatal: false }).decode(bytes);
      const hasNull = decoded.slice(0, 512).includes("\u0000");
      if (!hasNull) {
        text = decoded.slice(0, 14000);
      } else {
        // Fallback: extract printable ASCII/UTF-8 runs for binary/PDF docs on standalone phone
        const readable = decoded.replace(/[^\u4e00-\u9fff\x20-\x7e\r\n\t]+/g, " ").replace(/\s{2,}/g, " ").trim();
        text = readable.length > 40
          ? readable.slice(0, 8000)
          : `（已上传二进制文档 ${filename}，${Math.round(bytes.length / 1024)} KB；联动电脑主机可完整解析 Word/Excel/PPT/PDF 全文）`;
      }
    }
    return {
      ok: true, id: uid("att"), filename, kind, size_bytes: bytes.length,
      text, preview: (text || `${filename} (${(bytes.length / 1024).toFixed(1)} KB)`).slice(0, 220).replace(/\n/g, " "),
      chars: text.length,
    };
  }

  // ── Direct On-Phone DeepSeek Official Account OAuth PKCE + Balance + Live Models ──
  function randB64Url(len = 32) {
    const arr = new Uint8Array(len);
    (window.crypto || { getRandomValues: (a) => { for (let i = 0; i < a.length; i++) a[i] = Math.floor(Math.random() * 256); } }).getRandomValues(arr);
    let bin = "";
    for (let i = 0; i < arr.length; i++) bin += String.fromCharCode(arr[i]);
    return btoa(bin).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
  }

  async function sha256B64Url(str) {
    const buf = new TextEncoder().encode(str);
    const dig = await crypto.subtle.digest("SHA-256", buf);
    const arr = new Uint8Array(dig);
    let bin = "";
    for (let i = 0; i < arr.length; i++) bin += String.fromCharCode(arr[i]);
    return btoa(bin).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
  }

  function unwrapPlatformJson(bodyText) {
    const obj = JSON.parse(bodyText || "{}");
    if (!obj || obj.code !== 0) throw new Error(obj?.msg || `平台错误 code=${obj?.code}`);
    const data = obj.data || {};
    if (Number(data.biz_code ?? -1) !== 0) throw new Error(`业务错误 code=${data.biz_code}`);
    return data.biz_data || {};
  }

  function getDsApiKey() {
    const found = channels.find((c) => /deepseek/i.test(`${c.base_url} ${c.model}`) && String(c.api_key || "").trim());
    return found ? String(found.api_key).trim() : "";
  }

  function accountSnapshotObj() {
    const tok = String(dsAccount.token || "").trim();
    const key = getDsApiKey();
    return {
      signed_in: Boolean(tok),
      auth_mode: tok ? "oauth" : (key ? "api_key" : "none"),
      profile: dsAccount.profile || null,
      balance: dsAccount.balance || { status: tok || key ? "unknown" : "no_key", available: false },
      models: Array.isArray(dsAccount.models) && dsAccount.models.length ? dsAccount.models : DEFAULT_DS_MODELS,
      refreshing: false,
      links: { top_up_url: `${DS_PLATFORM}/top_up`, usage_url: `${DS_PLATFORM}/usage` },
    };
  }

  async function refreshDsAccountRemote() {
    const tok = String(dsAccount.token || "").trim();
    const key = getDsApiKey();
    if (tok) {
      const hdrs = Object.assign({ "x-dsh-auth-token": tok, Accept: "application/json" }, DS_CLIENT_HDRS);
      const [pRes, bRes, mRes] = await Promise.all([
        universalGetText(`${DS_PLATFORM}/auth-api/v0/users/current`, hdrs),
        universalGetText(`${DS_PLATFORM}/api/v0/users/get_user_summary`, hdrs),
        universalGetText(`${DS_API}/models`, hdrs),
      ]);
      if (pRes.status === 401) {
        dsAccount.token = ""; dsAccount.profile = null; dsAccount.balance = null;
        save("ds_account", dsAccount);
        return accountSnapshotObj();
      }
      if (pRes.ok && pRes.body) {
        try {
          const biz = unwrapPlatformJson(pRes.body);
          const idp = biz.id_profile || {};
          dsAccount.profile = {
            id: String(biz.id || ""),
            name: String(idp.name || biz.mobile || biz.email || "DeepSeek 用户").trim(),
            contact: String(biz.mobile || biz.mobile_number || biz.email || ""),
            avatar_url: String(idp.picture || "").trim(),
          };
        } catch {}
      }
      if (bRes.ok && bRes.body) {
        try {
          const biz = unwrapPlatformJson(bRes.body);
          const normal = biz.normal_wallets || [];
          const bonus = biz.bonus_wallets || [];
          const allW = [...normal, ...bonus];
          if (allW.length) {
            const cur = allW.some((w) => w.currency === "CNY") ? "CNY" : (allW[0].currency || "CNY");
            const topped = normal.filter((w) => w.currency === cur).reduce((a, w) => a + Number(w.balance || 0), 0);
            const granted = bonus.filter((w) => w.currency === cur).reduce((a, w) => a + Number(w.balance || 0), 0);
            dsAccount.balance = {
              status: "ok", source: "deepseek_account", currency: cur,
              symbol: cur === "USD" ? "$" : "¥",
              total: Math.round((topped + granted) * 100) / 100,
              topped_up: Math.round(topped * 100) / 100,
              granted: Math.round(granted * 100) / 100,
              available: (topped + granted) > 0,
            };
          }
        } catch {}
      }
      if (mRes.ok && mRes.body) {
        try {
          const rawList = JSON.parse(mRes.body).data || [];
          if (rawList.length) {
            dsAccount.models = rawList.filter((x) => x?.id).map((x) => {
              const id = String(x.id);
              const low = id.toLowerCase();
              const vis = (x.input_modalities || []).includes("image") || low.includes("flash");
              const thk = low.includes("reasoner") || low.includes("flash") || low.includes("r1");
              return {
                id, name: id === "deepseek-flash" ? "V4.1 Flash" : (x.name || id),
                context_window: Number(x.context_window || (low.includes("flash") ? 1048576 : 131072)),
                supports_vision: vis, supports_thinking: thk,
                badge: vis && thk ? "视觉 · 思考" : (thk ? "深度思考" : "通用"),
              };
            });
          }
        } catch {}
      }
      save("ds_account", dsAccount);
      return accountSnapshotObj();
    }
    if (key) {
      const bRes = await universalGetText(`${DS_API}/user/balance`, { Authorization: `Bearer ${key}`, Accept: "application/json" });
      if (bRes.ok && bRes.body) {
        try {
          const obj = JSON.parse(bRes.body);
          const infos = obj.balance_infos || [];
          const chosen = infos.find((i) => i.currency === "CNY") || infos[0];
          if (chosen) {
            const cur = chosen.currency || "CNY";
            dsAccount.balance = {
              status: "ok", source: "api_key", currency: cur,
              symbol: cur === "USD" ? "$" : "¥",
              total: Number(chosen.total_balance || 0),
              topped_up: Number(chosen.topped_up_balance || 0),
              granted: Number(chosen.granted_balance || 0),
              available: Boolean(obj.is_available ?? true),
            };
            save("ds_account", dsAccount);
          }
        } catch {}
      }
    }
    return accountSnapshotObj();
  }

  window.__elaraOAuthCallback = async (code, st) => {
    if (!pendingOauth || !code || st !== pendingOauth.state) return;
    const pend = pendingOauth;
    pendingOauth = null;
    try {
      const payload = {
        code, code_verifier: pend.verifier, redirect_uri: pend.redirect_uri,
        device_id: dsAccount.device_id || uid("dev"),
        device_model: "android-mobile", os_version: "Android",
      };
      const nr = await nativePostAsync(
        `${DS_PLATFORM}/auth-api/v0/dsh/auth_exchange`,
        DS_CLIENT_HDRS,
        JSON.stringify(payload)
      );
      if (!nr || !nr.ok) throw new Error(nr?.error || `HTTP ${nr?.status}`);
      const biz = unwrapPlatformJson(nr.body);
      if (!biz.token) throw new Error("未返回登录令牌");
      dsAccount.token = String(biz.token).trim();
      if (biz.user && typeof biz.user === "object") {
        const idp = biz.user.id_profile || {};
        dsAccount.profile = {
          id: String(biz.user.id || ""),
          name: String(idp.name || biz.user.mobile || biz.user.email || "DeepSeek 用户").trim(),
          contact: String(biz.user.mobile || biz.user.email || ""),
          avatar_url: String(idp.picture || "").trim(),
        };
      }
      settings.billing_route = "deepseek_account";
      save("settings", settings);
      save("ds_account", dsAccount);
      await refreshDsAccountRemote();
    } catch {}
  };

  async function startStandaloneDsSignIn() {
    if (!window.ElaraAuth?.startLoopbackCallback) {
      return { ok: false, error: "请更新至 ELARA Omni v0.18.0+ APK 以使用手机直接登录 DeepSeek 官方账号。" };
    }
    const cbOrigin = window.ElaraAuth.startLoopbackCallback();
    if (!cbOrigin) return { ok: false, error: "启动本机授权回调端口失败" };
    const verifier = randB64Url(32);
    const st = randB64Url(32);
    const challenge = await sha256B64Url(verifier);
    const redirectUri = `${cbOrigin}/oauth/callback`;
    const payload = {
      code_challenge: challenge, code_challenge_method: "S256",
      state: st, redirect_uri: redirectUri, locale: "zh_CN", login_source: "web",
    };
    const nr = await nativePostAsync(
      `${DS_PLATFORM}/auth-api/v0/dsh/auth_init`,
      DS_CLIENT_HDRS,
      JSON.stringify(payload)
    );
    if (!nr || !nr.ok) {
      window.ElaraAuth.stopLoopbackCallback();
      return { ok: false, error: `发起 DeepSeek 登录失败：${nr?.error || `HTTP ${nr?.status}`}` };
    }
    try {
      const biz = unwrapPlatformJson(nr.body);
      const authUrl = String(biz.authorize_url || "");
      if (!authUrl.startsWith(DS_PLATFORM)) throw new Error("授权地址异常");
      pendingOauth = { verifier, state: st, redirect_uri: redirectUri, expires_at: Date.now() + 300000 };
      window.ElaraSystemBars?.openExternalUrl?.(authUrl);
      return { ok: true, authorize_url: authUrl, expires_in: biz.expires_in || 300 };
    } catch (e) {
      window.ElaraAuth.stopLoopbackCallback();
      return { ok: false, error: `解析授权响应失败：${e.message || e}` };
    }
  }

  let conversations = load("convs", []);
  let botsList = load("bots", []);
  let messagesByConv = load("msgs", {});
  const hydratedConvs = new Set(Object.keys(messagesByConv));

  // Auto-migrate bloated legacy localStorage msgs into per-conversation off-localStorage shards!
  (async function migrateShards() {
    if (!window.ElaraStorage && typeof indexedDB === "undefined") return;
    const legacy = localStorage.getItem("elara_sa_msgs");
    if (legacy) {
      try {
        const parsed = JSON.parse(legacy);
        if (parsed && typeof parsed === "object") {
          let allOk = true;
          for (const [cid, arr] of Object.entries(parsed)) {
            if (Array.isArray(arr)) {
              const ok = await shardWriteJson(`chat_${cid}`, arr);
              if (!ok) allOk = false;
            }
          }
          if (allOk) localStorage.removeItem("elara_sa_msgs");
        }
      } catch {}
    }
  })();

  async function ensureConvMessages(cid) {
    if (hydratedConvs.has(cid)) return messagesByConv[cid] || [];
    hydratedConvs.add(cid);
    const loaded = await shardReadJson(`chat_${cid}`, null);
    if (Array.isArray(loaded)) messagesByConv[cid] = loaded;
    else if (!messagesByConv[cid]) messagesByConv[cid] = [];
    return messagesByConv[cid];
  }

  function persistConvMessages(cid) {
    const arr = messagesByConv[cid] || [];
    hydratedConvs.add(cid);
    if (window.ElaraStorage || typeof indexedDB !== "undefined") {
      shardWriteJson(`chat_${cid}`, arr).catch(() => {});
    } else {
      save("msgs", messagesByConv);
    }
  }

  // ── Lock-Screen System Schedule Reminders via Native ElaraReminder ──
  function schedulePlanReminders(plan) {
    if (!window.ElaraReminder?.scheduleReminderJson || !plan?.id) return;
    if (plan.status === "done") { cancelPlanReminders(plan.id); return; }
    let meta = {};
    try { if (String(plan.notes || "").startsWith("{")) meta = JSON.parse(plan.notes); } catch {}
    if ((meta.kind || "task") !== "task" || !meta.due_date || !meta.due_time) return;
    const [y, mo, d] = String(meta.due_date).split("-").map(Number);
    const [hh, mm] = String(meta.due_time).split(":").map(Number);
    if (!y || !mo || !d || Number.isNaN(hh) || Number.isNaN(mm)) return;
    const dueMs = new Date(y, mo - 1, d, hh, mm, 0, 0).getTime();
    const now = Date.now();
    const preMs = dueMs - 10 * 60000;
    try {
      if (preMs > now + 15000) {
        window.ElaraReminder.scheduleReminderJson(`${plan.id}_pre`, preMs, `⏰ 10分钟后 (${meta.due_time})`, plan.title || "即将开始");
      }
      if (dueMs > now + 15000) {
        window.ElaraReminder.scheduleReminderJson(`${plan.id}_due`, dueMs, `✦ 规划提醒 (${meta.due_time})`, plan.title || "时间到了");
      }
    } catch {}
  }

  function cancelPlanReminders(planId) {
    if (!window.ElaraReminder?.cancelReminder || !planId) return;
    try {
      window.ElaraReminder.cancelReminder(`${planId}_pre`);
      window.ElaraReminder.cancelReminder(`${planId}_due`);
    } catch {}
  }

  // ── Mem0-Style Automatic Memory Candidate Extractor + Conflict Detection ──
  function extractMemKeywords(txt) {
    const m = String(txt || "").match(/[A-Za-z0-9_.-]{2,}|[\u4e00-\u9fff]{2,4}/g) || [];
    const seen = [];
    for (const t of m) {
      const low = t.toLowerCase();
      if (!seen.includes(low)) seen.push(low);
      if (seen.length >= 8) break;
    }
    return seen;
  }

  function extractMemoryCandidates(userText, existingMem) {
    const raw = String(userText || "").trim();
    if (raw.length < 6 || raw.length > 500) return [];
    const low = raw.toLowerCase();
    if (["sk-", "password", "密码", "token", "密钥", "验证码", "银行卡"].some((w) => low.includes(w))) return [];
    const pats = [
      /(?:请记住|记住一下|记住|帮我记住)[：:，,\s]*(.{4,90})/g,
      /(?:以后|今后|下次)[^\n。！？]{0,12}(?:请|帮我|都|默认|优先)(.{4,80})/g,
      /我(?:平时|一般|比较|通常)?(?:习惯|喜欢|偏好|常用|更喜欢|希望你叫我|叫)(.{3,70})/g,
      /(?:别再|不要再|不要给我)(.{4,70})/g,
    ];
    const facts = [];
    for (const pat of pats) {
      let m;
      while ((m = pat.exec(raw)) !== null) {
        const clause = m[0].replace(/^[：:，,\s]+|[ 。，,;；!！?？]+$/g, "").split(/[。！？\n]/)[0].trim();
        if (clause.length >= 6 && clause.length <= 96 && !facts.some((prev) => clause.includes(prev) || prev.includes(clause))) {
          facts.push(clause);
        }
        if (facts.length >= 2) break;
      }
      if (facts.length >= 2) break;
    }
    if (!facts.length) return [];
    const exLines = String(existingMem || "").split(/\r?\n/).map((l) => l.replace(/^[-•*\s]+/, "").trim()).filter((l) => l && !l.startsWith("#"));
    const out = [];
    for (const fact of facts) {
      const fl = fact.toLowerCase();
      if (exLines.some((ex) => fl.includes(ex.toLowerCase()) || ex.toLowerCase().includes(fl))) continue;
      const fkws = new Set(extractMemKeywords(fact));
      let conflict = "";
      let bestOv = 0;
      for (const ex of exLines) {
        const ov = extractMemKeywords(ex).filter((k) => fkws.has(k)).length;
        if (ov >= 2 && ov > bestOv) { bestOv = ov; conflict = ex; }
      }
      out.push({ fact, mode: conflict ? "replace" : "add", replaces: conflict });
    }
    return out;
  }

  function applyMemoryCandidateLocal(fact, mode = "add", replaces = "") {
    const clean = String(fact || "").trim().replace(/^[-•*\s]+/, "");
    if (!clean) return memoryText;
    const lines = memoryText ? memoryText.split(/\r?\n/) : ["# ELARA 长期记忆（可随时编辑，所有会话自动共享）"];
    let replaced = false;
    if (mode === "replace" && replaces) {
      for (let i = 0; i < lines.length; i++) {
        if (lines[i].replace(/^[-•*\s]+/, "").trim() === replaces.trim()) {
          lines[i] = `- ${clean}`;
          replaced = true;
          break;
        }
      }
    }
    if (!replaced && !lines.some((l) => l.replace(/^[-•*\s]+/, "").trim() === clean)) {
      lines.push(`- ${clean}`);
    }
    memoryText = lines.join("\n").slice(-8000);
    save("memory", memoryText);
    return memoryText;
  }
  let plans = load("plans", []);
  let schedules = load("schedules", []);
  let skills = load("skills", [
    { id: "sk_phone_open", name: "快速操控手机应用", description: "打开手机本机应用并读取当前屏幕操作", prompt_template: "帮我打开手机上的 ", level: 1 },
    { id: "sk_web_brief", name: "全网热点速报", description: "联网搜索今日核心科技/AI 进展并结构化总结", prompt_template: "请联网搜索今天最重要的 AI 开源动态，整理成 5 条要点。", level: 1 },
  ]);
  let lessons = load("lessons", []);
  let memoryText = load("memory", "");
  let evoXp = load("xp", 20);
  // ── ELARA Cortex 4-Layer Global Memory (Standalone On-Phone Engine) ──
  const SECRET_GUARD = ["sk-", "password", "密码", "token", "secret", "密钥", "验证码", "银行卡"];
  let cortexProfile = Object.assign({
    identity: "",
    preferences: "",
    active_projects: "",
    tech_stack: "",
    communication_style: "简洁直接、先给结论、审美克制高级",
    boundaries: "不泄露密钥或隐私、重要改动先确认",
    summary: "",
    auto_compress: true,
    compress_every_turns: 12,
    turns_since_compress: 0,
    version: 1,
    last_compressed_at: "",
    last_stats: { before_chars: 0, after_chars: 0, ratio_pct: 0, added: 0, superseded: 0, source_convs: 0 },
  }, load("cortex_profile", {}));
  let cortexFacts = load("cortex_facts", []);

  function cortexHasSecret(txt) {
    const low = String(txt || "").toLowerCase();
    return SECRET_GUARD.some((w) => low.includes(w));
  }
  function cortexUpsertFact(content, category = "preference", source = "manual") {
    const clean = String(content || "").trim().replace(/^[-•*\s]+/, "").slice(0, 220);
    if (clean.length < 4 || cortexHasSecret(clean)) return { fact: null, status: "skipped" };
    const low = clean.toLowerCase();
    const dup = cortexFacts.find((f) => f.status !== "superseded" && (
      f.content.toLowerCase() === low || (f.content.length >= 8 && (low.includes(f.content.toLowerCase()) || f.content.toLowerCase().includes(low)))
    ));
    if (dup) { dup.updated_at = nowIso(); save("cortex_facts", cortexFacts); return { fact: dup, status: "duplicate" }; }
    const kws = new Set(extractMemKeywords(clean));
    let supersededId = "";
    for (const f of cortexFacts) {
      if (f.status === "superseded" || f.category !== category) continue;
      const ov = extractMemKeywords(f.content).filter((k) => kws.has(k)).length;
      if (ov >= 3) { f.status = "superseded"; f.updated_at = nowIso(); supersededId = f.id; break; }
    }
    const rec = {
      id: uid("cf"), category, content: clean, status: "active", supersedes: supersededId,
      source, confidence: 0.9, created_at: nowIso(), updated_at: nowIso(),
    };
    cortexFacts.unshift(rec);
    cortexFacts = cortexFacts.slice(0, 120);
    save("cortex_facts", cortexFacts);
    return { fact: rec, status: supersededId ? "superseded" : "added" };
  }
  function cortexBuildPromptContext() {
    const lines = [];
    const map = [
      ["identity", "身份背景"], ["active_projects", "当前重点项目"], ["tech_stack", "技术栈与设备"],
      ["preferences", "偏好与审美"], ["communication_style", "沟通风格"], ["boundaries", "明确忌讳"], ["summary", "综合理解"],
    ];
    for (const [k, lbl] of map) {
      const v = String(cortexProfile[k] || "").trim();
      if (v) lines.push(`- ${lbl}：${v}`);
    }
    const act = cortexFacts.filter((f) => f.status !== "superseded").slice(0, 8);
    if (act.length) {
      lines.push("已沉淀结构化记忆：");
      act.forEach((f) => lines.push(`  · [${f.category}] ${f.content}`));
    }
    return lines.length ? `\n[ELARA Cortex 全局深度理解画像]\n${lines.join("\n").slice(0, 1400)}` : "";
  }
  function cortexSnapshot() {
    const act = cortexFacts.filter((f) => f.status !== "superseded");
    const sup = cortexFacts.filter((f) => f.status === "superseded");
    return {
      profile: cortexProfile,
      facts: act,
      active_count: act.length,
      superseded_count: sup.length,
      devhub_memories: [],
      prompt_preview: cortexBuildPromptContext(),
    };
  }
  async function cortexCompressLocal(trigger = "manual") {
    let beforeChars = memoryText.length;
    const rawUserLines = [];
    let srcConvs = 0;
    for (const c of conversations.slice(0, 10)) {
      const msgs = await ensureConvMessages(c.id);
      if (!msgs.length) continue;
      srcConvs++;
      for (const m of msgs.slice(-12)) {
        const txt = String(m.content || "").trim();
        beforeChars += txt.length;
        if (m.role === "user" && txt.length >= 6) rawUserLines.push(txt.slice(0, 160));
      }
    }
    const memLines = memoryText.split(/\r?\n/).map((l) => l.replace(/^[-•*\s]+/, "").trim()).filter((l) => l && !l.startsWith("#"));
    let added = 0; let superseded = 0;
    const candidates = [...memLines, ...rawUserLines].filter((l) => l.length >= 6 && l.length <= 140 && !cortexHasSecret(l));
    for (const ln of candidates) {
      let cat = "";
      if (/(喜欢|偏好|习惯|风格|简洁|极简)/.test(ln)) cat = "preference";
      else if (/(不要|禁止|别再)/.test(ln)) cat = "boundary";
      else if (/(项目|仓库|Developer Hub|ELARA|Android|数字人)/.test(ln)) cat = "project";
      else if (/(每天|每周|晚上|提醒|上课)/.test(ln)) cat = "routine";
      else if (memLines.includes(ln)) cat = "preference";
      if (!cat) continue;
      const r = cortexUpsertFact(ln, cat, `compress:${trigger}`);
      if (r.status === "added") added++;
      else if (r.status === "superseded") { added++; superseded++; }
      if (added >= 12) break;
    }
    const afterChars = cortexBuildPromptContext().length;
    const ratio = beforeChars > 0 ? Math.max(0, Math.min(99, Math.round((1 - afterChars / beforeChars) * 100))) : 0;
    cortexProfile.turns_since_compress = 0;
    cortexProfile.last_compressed_at = nowIso();
    cortexProfile.last_stats = { before_chars: beforeChars, after_chars: afterChars, ratio_pct: ratio, added, superseded, source_convs: srcConvs };
    save("cortex_profile", cortexProfile);
    return { ok: true, used_llm: false, stats: cortexProfile.last_stats, snapshot: cortexSnapshot() };
  }
  let hiveMissions = load("hives", []);
  let hiveRecipes = load("hive_recipes", []);
  let evoProposals = load("evo_props", []);
  let phoneCfg = Object.assign({
    enabled: true,
    permissions: { tap: true, swipe: true, text: true, apps: true, screenshot: true },
  }, load("phone_cfg", {}));
  let lastPhoneJpegB64 = "";
  let phoneStopUntil = 0;

  const runningAborts = new Map();
  const sseListeners = new Map();

  function emitSse(convId, obj) {
    const set = sseListeners.get(convId);
    if (!set) return;
    const raw = JSON.stringify(obj);
    for (const fn of set) {
      try { fn({ data: raw }); } catch {}
    }
  }

  window.EventSource = function (url) {
    const u = String(url || "");
    if (!u.startsWith("/api/stream")) return new RealEventSource(url);
    const parsed = new URL(u, location.origin);
    const cid = parsed.searchParams.get("conv_id") || "__global__";
    const es = {
      url: u, readyState: 1, onmessage: null, onerror: null,
      close() { this.readyState = 2; sseListeners.get(cid)?.delete(dispatch); },
    };
    const dispatch = (ev) => { if (typeof es.onmessage === "function") es.onmessage(ev); };
    if (!sseListeners.has(cid)) sseListeners.set(cid, new Set());
    sseListeners.get(cid).add(dispatch);
    return es;
  };

  function pubChannel(c) {
    const k = String(c.api_key || "").trim();
    return {
      id: c.id, name: c.name, kind: c.kind || "openai_compat",
      base_url: c.base_url || "", model: c.model || "",
      proxy_url: c.proxy_url || "", supports_vision: Boolean(c.supports_vision),
      has_key: Boolean(k), api_key: "",
      api_key_masked: k.length > 8 ? `${k.slice(0, 4)}...${k.slice(-4)}` : (k ? "****" : ""),
    };
  }

  function activeChannel() {
    return channels.find((c) => c.id === activeChId) || channels[0];
  }

  function savedPcHost() {
    try {
      const hs = JSON.parse(localStorage.getItem("elara_hosts") || "[]");
      return hs[0] || null;
    } catch { return null; }
  }

  function phoneStatusObj() {
    let raw = {
      is_native: false, accessibility_enabled: false,
      screen_w: 1080, screen_h: 2400, android_sdk: 34,
      device_name: "Android 手机", foreground_package: "",
    };
    try {
      if (window.ElaraPhone?.getStatusJson) {
        raw = Object.assign(raw, JSON.parse(window.ElaraPhone.getStatusJson()));
      }
    } catch {}
    return {
      connected: Boolean(window.ElaraPhone),
      enabled: Boolean(phoneCfg.enabled),
      accessibility_enabled: Boolean(raw.accessibility_enabled),
      device_name: raw.device_name || "Android 手机",
      screen_w: raw.screen_w || 1080,
      screen_h: raw.screen_h || 2400,
      android_sdk: raw.android_sdk || 34,
      foreground_package: raw.foreground_package || "",
      permissions: Object.assign({}, phoneCfg.permissions),
      has_screen: Boolean(lastPhoneJpegB64),
      nodes_count: 0,
    };
  }

  function execPhoneLocal(action, params = {}) {
    if (Date.now() < phoneStopUntil) return { ok: false, message: "刚刚触发了手机操控急停，请稍后再试。" };
    if (!window.ElaraPhone?.executeActionJson) return { ok: false, message: "当前环境缺少原生 Android 手机操控桥。" };
    if (!phoneCfg.enabled && action !== "list_apps") return { ok: false, message: "请在 Skydive「📱 操控手机」打开总开关。" };
    const permMap = {
      tap: "tap", long_press: "tap", global_key: "tap",
      swipe: "swipe", input_text: "text",
      list_apps: "apps", launch_app: "apps", screenshot: "screenshot",
    };
    const pk = permMap[action] || (action === "ui_tree" && params.with_screenshot ? "screenshot" : "");
    if (pk && !phoneCfg.permissions[pk]) return { ok: false, message: `已关闭「${pk}」手机操控权限。` };
    const riskTxt = `${params.text || ""} ${params.reason || ""}`;
    for (const kw of RISK_WORDS) {
      if (riskTxt.includes(kw)) return { ok: false, message: `安全护栏拦截敏感操作（${kw}），请本人手动完成。` };
    }
    try {
      const res = JSON.parse(window.ElaraPhone.executeActionJson(JSON.stringify(Object.assign({}, params, { action }))));
      if (res.jpeg_b64) lastPhoneJpegB64 = res.jpeg_b64;
      return res;
    } catch (e) {
      return { ok: false, message: `手机操控执行失败：${e.message || e}` };
    }
  }

  function buildAgentsList() {
    const hasOauth = Boolean(String(dsAccount.token || "").trim());
    const hasKey = channels.some((c) => String(c.api_key || "").trim());
    const authedElara = hasOauth || hasKey;
    const hasAnth = channels.some((c) => (c.kind === "anthropic" || c.base_url.includes("anthropic")) && c.api_key.trim());
    const checkedAt = nowIso();
    return [
      {
        id: "elara", name: "ELARA Omni", group: "primary", builtin: true,
        installed: true, version: APP_VER, running_count: 0, running_hive_count: 0, checked_at: checkedAt,
        subtitle: "手机独立全能大脑 · 账号直登 · 联网 · 控机 · 进化",
        auth: {
          authenticated: authedElara, expired: false,
          method: hasOauth ? "oauth" : (hasKey ? "api_key" : "none"),
          label: hasOauth ? "DeepSeek 官方账号已登录" : (hasKey ? "API Key 已就绪" : "登录官方账号或填 Key"),
          account_label: "用 DeepSeek 官方账号一键登录（免 API Key）",
          account_sub: "在手机浏览器完成官方授权，直接使用账号额度与赠金余额",
          key_kind: "openai_compat", default_url: "https://api.deepseek.com/v1",
          default_model: "deepseek-flash", login_cmd: "",
          credentials: { has_pat: false, region: "global", transport: "cli" },
        },
      },
      {
        id: "claude", name: "Claude Agent", group: "primary", builtin: false, installed: true,
        version: "mobile-api", running_count: 0, running_hive_count: 0, checked_at: checkedAt,
        subtitle: "在手机端直接通过 Anthropic API / 中转运行（免装电脑 CLI）",
        auth: {
          authenticated: hasAnth, expired: false, method: hasAnth ? "api_key" : "none",
          label: hasAnth ? "已配 Claude Key" : "配置 Claude Key 即可独立用",
          account_label: "配置 Claude API Key / 中转",
          account_sub: "手机端填好 Key 即可直接调用 Claude 4",
          key_kind: "anthropic", default_url: "https://api.anthropic.com",
          default_model: "claude-sonnet-4-20250514", login_cmd: "",
          credentials: { has_pat: false, region: "global", transport: "cli" },
        },
      },
      {
        id: "dsh", name: "DSH", group: "primary", builtin: false, installed: false,
        version: "", running_count: 0, running_hive_count: 0, checked_at: checkedAt,
        transport: "cli_headless", transport_label: "CLI 无头 · 联动电脑",
        subtitle: "电脑端 CLI 引擎（扫码联动电脑主机后可用）",
        auth: { authenticated: false, expired: false, method: "none", label: "可选联动电脑", credentials: { has_pat: false, region: "global", transport: "cli" } },
      },
      {
        id: "workbuddy", name: "WorkBuddy", group: "primary", builtin: false, installed: false,
        version: "", running_count: 0, running_hive_count: 0, checked_at: checkedAt,
        transport: "cli_headless+acp", transport_label: "CLI 无头 · 支持 ACP",
        subtitle: "腾讯 WorkBuddy / CodeBuddy CLI（联动电脑后支持官方账号 / API Key / ACP）",
        auth: { authenticated: false, expired: false, method: "none", label: "联动电脑后可用", credentials: { has_pat: false, region: "internal", transport: "cli" } },
      },
      {
        id: "qoder", name: "Qoder", group: "primary", builtin: false, installed: false,
        version: "", running_count: 0, running_hive_count: 0, checked_at: checkedAt,
        transport: "cli_headless+acp", transport_label: "CLI 无头 · 支持 ACP",
        subtitle: "阿里 Qoder CLI（联动电脑后支持官方账号 / PAT / ACP）",
        auth: { authenticated: false, expired: false, method: "none", label: "联动电脑后可用", credentials: { has_pat: false, region: "global", transport: "cli" } },
      },
    ];
  }

  function evoStats() {
    const lvl = Math.max(1, Math.floor(evoXp / 100) + 1);
    const ranks = ["初启", "探索者", "协作者", "架构师", "进化体"];
    return {
      level: lvl, xp: evoXp, rank: ranks[Math.min(ranks.length - 1, lvl - 1)],
      skill_count: skills.length, lesson_count: lessons.length, trace_count: conversations.length,
    };
  }

  // ── Full Standalone Mobile Toolset (Web + Files + Phone CUA + Memory!) ──
  const FULL_MOBILE_TOOLS = [
    {
      type: "function",
      function: {
        name: "web_search",
        description: "实时联网搜索新闻、技术文档、开源项目与百科信息（手机独立直连，无需电脑）。",
        parameters: { type: "object", properties: { query: { type: "string" } }, required: ["query"] },
      },
    },
    {
      type: "function",
      function: {
        name: "fetch_url",
        description: "抓取指定网页或 API URL 的正文内容（支持中文网页与 GitHub）。",
        parameters: { type: "object", properties: { url: { type: "string" } }, required: ["url"] },
      },
    },
    {
      type: "function",
      function: {
        name: "list_dir",
        description: "列出手机本地 ELARA 沙箱工作区内的文件与文件夹。",
        parameters: { type: "object", properties: { path: { type: "string" } } },
      },
    },
    {
      type: "function",
      function: {
        name: "read_file",
        description: "读取手机工作区中的文本或代码文件。",
        parameters: { type: "object", properties: { path: { type: "string" } }, required: ["path"] },
      },
    },
    {
      type: "function",
      function: {
        name: "write_file",
        description: "在手机工作区创建或写入文本、笔记、Markdown 或代码文件。",
        parameters: {
          type: "object",
          properties: { path: { type: "string" }, content: { type: "string" } },
          required: ["path", "content"],
        },
      },
    },
    {
      type: "function",
      function: {
        name: "phone_apps",
        description: "搜索手机已安装应用(list)或按中文名/包名启动手机应用(launch，如微信/B站/高德/设置)。",
        parameters: {
          type: "object",
          properties: { action: { type: "string", enum: ["list", "launch"] }, query: { type: "string" }, target: { type: "string" } },
          required: ["action"],
        },
      },
    },
    {
      type: "function",
      function: {
        name: "phone_screen",
        description: "读取手机当前界面控件树与精确坐标(cx, cy)。",
        parameters: { type: "object", properties: { max_nodes: { type: "integer" } } },
      },
    },
    {
      type: "function",
      function: {
        name: "phone_tap_swipe",
        description: "操控手机执行点击(tap)、长按(long_press)或滑动(swipe)。",
        parameters: {
          type: "object",
          properties: {
            action: { type: "string", enum: ["tap", "long_press", "swipe"] },
            x: { type: "integer" }, y: { type: "integer" },
            x1: { type: "integer" }, y1: { type: "integer" },
            x2: { type: "integer" }, y2: { type: "integer" },
            reason: { type: "string" },
          },
          required: ["action"],
        },
      },
    },
    {
      type: "function",
      function: {
        name: "phone_input_key",
        description: "在手机输入框填入文本(input_text)或触发系统键(global_key: back/home/recents/notifications)。",
        parameters: {
          type: "object",
          properties: { action: { type: "string", enum: ["input_text", "global_key"] }, text: { type: "string" }, key: { type: "string" } },
          required: ["action"],
        },
      },
    },
    {
      type: "function",
      function: {
        name: "phone_alarm_timer",
        description: "直接在手机系统时钟设置闹钟(set_alarm: hour 0-23, minute 0-59)或倒计时(set_timer: seconds)。",
        parameters: {
          type: "object",
          properties: {
            action: { type: "string", enum: ["set_alarm", "set_timer"] },
            hour: { type: "integer" }, minute: { type: "integer" },
            seconds: { type: "integer" }, message: { type: "string" },
          },
          required: ["action"],
        },
      },
    },
    {
      type: "function",
      function: {
        name: "phone_media_control",
        description: "直接向手机当前音乐/媒体播放器发送媒体控制指令（下一首 next / 上一首 previous / 播放暂停 play_pause / 调音量 volume_up/volume_down）。",
        parameters: {
          type: "object",
          properties: {
            command: { type: "string", enum: ["next", "previous", "play_pause", "play", "pause", "volume_up", "volume_down"] },
          },
          required: ["command"],
        },
      },
    },
    {
      type: "function",
      function: {
        name: "phone_device_status",
        description: "获取手机实时电量、充电状态、剩余存储空间、媒体音量与系统版本。",
        parameters: { type: "object", properties: {} },
      },
    },
    {
      type: "function",
      function: {
        name: "phone_clipboard",
        description: "读取(get)或写入(set)手机系统剪贴板文本。",
        parameters: {
          type: "object",
          properties: { action: { type: "string", enum: ["get", "set"] }, text: { type: "string" } },
          required: ["action"],
        },
      },
    },
    {
      type: "function",
      function: {
        name: "phone_notify",
        description: "发送一条手机系统通知提醒用户。",
        parameters: {
          type: "object",
          properties: { title: { type: "string" }, body: { type: "string" } },
          required: ["body"],
        },
      },
    },
    {
      type: "function",
      function: {
        name: "phone_system_panel",
        description: "打开手机系统控制面板（quick_settings / screen_record 下拉控制中心点录屏 / wifi / bluetooth / volume / display / alarm / accessibility）。",
        parameters: {
          type: "object",
          properties: { panel: { type: "string" } },
          required: ["panel"],
        },
      },
    },
    {
      type: "function",
      function: {
        name: "run_js_sandbox",
        description: "在手机本地安全沙箱中运行简短 JavaScript 计算表达式/数据处理/日期排程并立即返回结果。",
        parameters: {
          type: "object",
          properties: { code: { type: "string" } },
          required: ["code"],
        },
      },
    },
    {
      type: "function",
      function: {
        name: "plan_list",
        description: "查看手机本地「伴侣与规划」中的今日/今晚/即将到来日程与待办。",
        parameters: { type: "object", properties: { include_done: { type: "boolean" } } },
      },
    },
    {
      type: "function",
      function: {
        name: "plan_add",
        description: "向「伴侣与规划」直接添加日程或待办（自动设置锁屏提醒并刷新桌面小组件）。",
        parameters: {
          type: "object",
          properties: {
            title: { type: "string" }, due_date: { type: "string" }, due_time: { type: "string" },
            duration_min: { type: "integer" }, repeat: { type: "string", enum: ["none", "daily", "weekdays", "weekly"] },
            priority: { type: "string", enum: ["normal", "high"] },
            tags: { type: "array", items: { type: "string" } },
          },
          required: ["title"],
        },
      },
    },
    {
      type: "function",
      function: {
        name: "plan_update",
        description: "修改已有日程的时间/标题或标记完成（按 ID 或标题关键词）。",
        parameters: {
          type: "object",
          properties: {
            id_or_title: { type: "string" }, status: { type: "string", enum: ["todo", "done"] },
            title: { type: "string" }, due_date: { type: "string" }, due_time: { type: "string" },
            duration_min: { type: "integer" },
          },
          required: ["id_or_title"],
        },
      },
    },
    {
      type: "function",
      function: {
        name: "memory_remember",
        description: "保存用户偏好或重要结论到手机本地长期记忆 memory.md。",
        parameters: { type: "object", properties: { fact: { type: "string" } }, required: ["fact"] },
      },
    },
  ];

  function stripHtml(html) {
    return String(html || "")
      .replace(/<script[\s\S]*?<\/script>/gi, " ")
      .replace(/<style[\s\S]*?<\/style>/gi, " ")
      .replace(/<[^>]+>/g, " ")
      .replace(/&nbsp;/g, " ")
      .replace(/&amp;/g, "&")
      .replace(/&lt;/g, "<")
      .replace(/&gt;/g, ">")
      .replace(/\s+/g, " ")
      .trim();
  }

  async function runStandaloneTool(name, args) {
    if (name === "web_search") {
      if (!settings.web_search_enabled) return "设置中已关闭联网搜索。";
      const q = String(args.query || "").trim();
      if (!q) return "缺少搜索词";
      const urls = [
        `https://cn.bing.com/search?q=${encodeURIComponent(q)}`,
        `https://html.duckduckgo.com/html/?q=${encodeURIComponent(q)}`,
      ];
      for (const u of urls) {
        const res = await universalGetText(u, { "Accept-Language": "zh-CN,zh;q=0.9" });
        if (res.ok && res.body) {
          const clean = stripHtml(res.body).slice(0, 3200);
          if (clean.length > 80) return `联网搜索「${q}」结果摘要：\n${clean}`;
        }
      }
      return `搜索「${q}」暂不可达，请检查手机网络连接。`;
    }
    if (name === "fetch_url") {
      const u = String(args.url || "").trim();
      if (!/^https?:\/\//i.test(u)) return "URL 必须以 http:// 或 https:// 开头";
      const res = await universalGetText(u);
      if (!res.ok) return `抓取失败 (HTTP ${res.status}): ${res.error || ""}`;
      return stripHtml(res.body).slice(0, 4000) || "(空页面)";
    }
    if (name === "list_dir") {
      if (!window.ElaraFiles?.listDirJson) return "手机工作区不可用";
      const r = JSON.parse(window.ElaraFiles.listDirJson(String(args.path || "")));
      if (!r.ok) return r.error || "列目录失败";
      return (r.entries || []).map((e) => `${e.is_dir ? "[目录]" : "[文件]"} ${e.path} (${e.size} B)`).join("\n") || "(工作区为空)";
    }
    if (name === "read_file") {
      if (!window.ElaraFiles?.listDirJson) return "手机工作区不可用";
      const r = JSON.parse(window.ElaraFiles.listDirJson(String(args.path || "")));
      return r.ok ? (r.content || "(空文件)") : (r.error || "读取失败");
    }
    if (name === "write_file") {
      if (!window.ElaraFiles?.writeFileJson) return "手机工作区不可用";
      const r = JSON.parse(window.ElaraFiles.writeFileJson(String(args.path || ""), String(args.content || "")));
      return r.ok ? `已写入手机工作区文件：${r.path} (${r.size} B)` : (r.error || "写入失败");
    }
    if (name === "plan_list") {
      const inc = Boolean(args.include_done);
      const rows = plans.filter((p) => inc || p.status !== "done").slice(0, 25).map((p) => {
        let m = {}; try { if (String(p.notes || "").startsWith("{")) m = JSON.parse(p.notes); } catch {}
        return `- [${p.id}] (${p.status}) ${m.due_date || ""} ${m.due_time || m.bucket || "inbox"} | ${p.title}`;
      });
      return rows.length ? `当前规划：\n${rows.join("\n")}` : "当前暂无待办规划。";
    }
    if (name === "plan_add") {
      const title = String(args.title || "").trim();
      if (!title) return "缺少规划标题";
      const todayS = new Date().toISOString().slice(0, 10);
      const dd = String(args.due_date || (args.due_time ? todayS : "")).trim();
      const dt = String(args.due_time || "").trim();
      const dur = Math.max(10, Math.min(480, Number(args.duration_min || 45)));
      const hr = dt.includes(":") ? parseInt(dt.split(":")[0], 10) : 10;
      const bucket = dd === todayS ? (hr >= 18 ? "evening" : "today") : (dd ? "upcoming" : "inbox");
      const np = {
        id: uid("p"), title, status: "todo",
        notes: JSON.stringify({ kind: "task", bucket, due_date: dd, due_time: dt, duration_min: dur, repeat: args.repeat || "none", priority: args.priority || "normal", tags: args.tags || [], subtasks: [] }),
        created_at: nowIso(), updated_at: nowIso(),
      };
      plans.unshift(np); save("plans", plans);
      schedulePlanReminders(np); silentAutoSyncToPc();
      try { window.__elaraPlansSynced?.(plans); } catch {}
      return `已添加规划 [${np.id}]：${title}（${dd || bucket} ${dt} · ${dur}m）`;
    }
    if (name === "plan_update") {
      const q = String(args.id_or_title || "").trim().toLowerCase();
      const found = plans.find((p) => p.id.toLowerCase() === q || String(p.title || "").toLowerCase().includes(q));
      if (!found) return `未找到匹配「${args.id_or_title}」的规划`;
      let m = {}; try { if (String(found.notes || "").startsWith("{")) m = JSON.parse(found.notes); } catch {}
      if (args.title) found.title = String(args.title);
      if (args.status) found.status = String(args.status);
      if (args.due_date) m.due_date = String(args.due_date);
      if (args.due_time) m.due_time = String(args.due_time);
      if (args.duration_min) m.duration_min = Number(args.duration_min);
      found.notes = JSON.stringify(m); found.updated_at = nowIso();
      save("plans", plans);
      if (found.status === "done") cancelPlanReminders(found.id); else schedulePlanReminders(found);
      silentAutoSyncToPc();
      try { window.__elaraPlansSynced?.(plans); } catch {}
      return `已更新规划 [${found.id}]：${found.title}`;
    }
    if (name === "memory_remember") {
      const f = String(args.fact || "").trim();
      if (f) { memoryText = (memoryText ? `${memoryText}\n- ${f}` : `- ${f}`).slice(-8000); save("memory", memoryText); }
      return `已记住：${f}`;
    }
    if (name === "phone_apps") {
      if (args.action === "launch") return execPhoneLocal("launch_app", { target: args.target || args.query || "" }).message || "已执行";
      const r = execPhoneLocal("list_apps", { query: args.query || "" });
      if (!r.ok) return r.message || "读取失败";
      return (r.apps || []).slice(0, 35).map((a) => `${a.name} (${a.package})`).join("\n") || "无匹配应用";
    }
    if (name === "phone_screen") {
      const r = execPhoneLocal("ui_tree", { max_nodes: args.max_nodes || 65, with_screenshot: false });
      if (!r.ok) return r.message || "读取失败";
      const head = `手机屏幕 ${r.screen_w}×${r.screen_h} · 前台 ${r.package || ""}`;
      const rows = (r.nodes || []).slice(0, 45).map((n) => `[${n.index}] ${n.cls || ""} '${n.text || n.desc || ""}' @ (${n.cx},${n.cy})`);
      return `${head}\n${rows.join("\n")}`;
    }
    if (name === "phone_tap_swipe") return execPhoneLocal(args.action || "tap", args).message || "已执行";
    if (name === "phone_input_key") return execPhoneLocal(args.action || "global_key", args).message || "已执行";
    if (name === "phone_alarm_timer") {
      if (!window.ElaraDevice) return "当前环境缺少原生设备控制桥。";
      const raw = args.action === "set_timer"
        ? window.ElaraDevice.setTimerJson(Number(args.seconds || 60), String(args.message || "ELARA 倒计时"))
        : window.ElaraDevice.setAlarmJson(Number(args.hour ?? 8), Number(args.minute ?? 0), String(args.message || "ELARA 提醒"));
      try { return JSON.parse(raw).message || raw; } catch { return raw; }
    }
    if (name === "phone_media_control") {
      if (!window.ElaraDevice?.mediaControlJson) return "当前环境缺少原生媒体控制桥。";
      try { return JSON.parse(window.ElaraDevice.mediaControlJson(String(args.command || "next"))).message || "已执行"; } catch { return "已执行"; }
    }
    if (name === "phone_device_status") {
      if (!window.ElaraDevice?.getDeviceStatusJson) return JSON.stringify(phoneStatusObj(), null, 2);
      return window.ElaraDevice.getDeviceStatusJson();
    }
    if (name === "phone_clipboard") {
      if (!window.ElaraDevice?.clipboardJson) return "当前环境缺少剪贴板桥。";
      return window.ElaraDevice.clipboardJson(String(args.action || "get"), String(args.text || ""));
    }
    if (name === "phone_notify") {
      if (!window.ElaraDevice?.sendNotificationJson) return "当前环境缺少通知桥。";
      try { return JSON.parse(window.ElaraDevice.sendNotificationJson(String(args.title || "ELARA Omni"), String(args.body || ""))).message || "已发送"; } catch { return "已发送"; }
    }
    if (name === "phone_system_panel") {
      if (!window.ElaraDevice?.openSystemPanelJson) return "当前环境缺少系统面板桥。";
      try { return JSON.parse(window.ElaraDevice.openSystemPanelJson(String(args.panel || "settings"))).message || "已打开"; } catch { return "已打开"; }
    }
    if (name === "run_js_sandbox") {
      try {
        const fn = new Function("Math", "Date", "JSON", `"use strict";\n${String(args.code || "")}`);
        const val = fn(Math, Date, JSON);
        return typeof val === "string" ? val : JSON.stringify(val ?? "undefined", null, 2);
      } catch (e) {
        return `计算执行失败：${e.message || e}`;
      }
    }
    return `未知工具：${name}`;
  }

  function buildWireWithImages(msgs, isAnthropic = false) {
    return msgs.map((m) => {
      const imgs = Array.isArray(m.images) ? m.images.filter(Boolean).slice(0, 4) : [];
      if (m.role !== "user" || !imgs.length) return m;
      const txt = String(m.content || "");
      if (isAnthropic) {
        return {
          role: "user",
          content: [
            { type: "text", text: txt },
            ...imgs.map((b64) => ({ type: "image", source: { type: "base64", media_type: "image/jpeg", data: b64 } })),
          ],
        };
      }
      return {
        role: "user",
        content: [
          { type: "text", text: txt },
          ...imgs.map((b64) => ({ type: "image_url", image_url: { url: `data:image/jpeg;base64,${b64}`, detail: "high" } })),
        ],
      };
    });
  }

  async function callLlmOnce(ch, msgs, { tools, signal, onText, onReason } = {}) {
    const route = settings.billing_route || "deepseek_account";
    const accTok = String(dsAccount.token || "").trim();
    const useOauth = route === "deepseek_account" && Boolean(accTok) && ch.kind !== "anthropic";
    const key = String(ch.api_key || "").trim();
    if (!useOauth && !key) {
      throw new Error(
        route === "deepseek_account"
          ? "尚未登录 DeepSeek 官方账号。请点击「模型中心」或「设置 → DeepSeek 账号 → 一键登录」，也可切到 API Key 渠道填入密钥。"
          : "尚未配置 API Key。请前往「模型中心」填入密钥，或切换到「官方账号」一键登录使用账号额度。"
      );
    }
    if (useOauth) {
      const url = `${DS_API}/v1/chat/completions`;
      const hasImgs = msgs.some((m) => Array.isArray(m.images) && m.images.length);
      const modelId = hasImgs ? "deepseek-flash" : (/deepseek/i.test(ch.model || "") ? ch.model : "deepseek-flash");
      const wireMsgs = buildWireWithImages(msgs, false);
      const hdrs = Object.assign({ "x-dsh-auth-token": accTok }, DS_CLIENT_HDRS);
      if (onText && window.ElaraNet?.httpPostStreamAsync) {
        const body = { model: modelId, messages: wireMsgs, temperature: 0.45, stream: true };
        if (tools && tools.length) body.tools = tools;
        let fullText = "";
        const tcMap = new Map();
        const sr = await nativePostStreamAsync(url, hdrs, JSON.stringify(body), {
          signal,
          onLine: (ln) => { fullText += parseSseDeltaLine(ln, tcMap, { onText, onReason }); },
        });
        if (sr?.aborted) throw new Error("aborted");
        if (sr && sr.ok) return { content: fullText, tool_calls: Array.from(tcMap.values()) };
        if (sr?.status === 401) {
          dsAccount.token = ""; save("ds_account", dsAccount);
          throw new Error("DeepSeek 账号登录已过期，请在设置中重新一键登录。");
        }
        if (sr && !sr.ok && sr.status >= 400) {
          let em = sr.error || `HTTP ${sr.status}`;
          try { const d = JSON.parse(sr.error || "{}"); em = d.error?.message || em; } catch {}
          throw new Error(em);
        }
      }
      const body = { model: modelId, messages: wireMsgs, temperature: 0.45, stream: false };
      if (tools && tools.length) body.tools = tools;
      const nr = await nativePostAsync(url, hdrs, JSON.stringify(body));
      if (!nr) throw new Error("原生网络桥不可用，请更新至最新 Android APK");
      let d = {};
      try { d = JSON.parse(nr.body || "{}"); } catch {}
      if (!nr.ok || d.error) {
        if (nr.status === 401) {
          dsAccount.token = ""; save("ds_account", dsAccount);
          throw new Error("DeepSeek 账号登录已过期，请在设置中重新一键登录。");
        }
        throw new Error(d.error?.message || nr.error || `HTTP ${nr.status}`);
      }
      const m = d.choices?.[0]?.message || {};
      if (m.reasoning_content && onReason) onReason(m.reasoning_content);
      if (m.content && onText) onText(m.content);
      return { content: m.content || "", tool_calls: m.tool_calls || [] };
    }
    if (ch.kind === "anthropic") {
      const url = `${(ch.base_url || "https://api.anthropic.com").replace(/\/+$/, "")}/v1/messages`;
      const sys = msgs.find((m) => m.role === "system")?.content || "";
      const rest = buildWireWithImages(msgs.filter((m) => m.role !== "system"), true).map((m) => ({
        role: m.role === "assistant" ? "assistant" : "user",
        content: Array.isArray(m.content) ? m.content : String(m.content || ""),
      }));
      const hdrs = { "x-api-key": key, "anthropic-version": "2023-06-01" };
      const bodyStr = JSON.stringify({ model: ch.model || "claude-sonnet-4-20250514", max_tokens: 2048, system: sys, messages: rest });
      let d;
      const nr = await nativePostAsync(url, hdrs, bodyStr);
      if (nr) {
        d = JSON.parse(nr.body || "{}");
        if (!nr.ok || d.error) throw new Error(d.error?.message || nr.error || `HTTP ${nr.status}`);
      } else {
        const r = await realFetch(url, { method: "POST", signal, headers: Object.assign({ "Content-Type": "application/json" }, hdrs), body: bodyStr });
        d = await r.json();
        if (!r.ok || d.error) throw new Error(d.error?.message || `HTTP ${r.status}`);
      }
      const txt = (d.content || []).map((b) => b.text || "").join("");
      if (txt && onText) onText(txt);
      return { content: txt, tool_calls: [] };
    }
    const url = `${(ch.base_url || "https://api.deepseek.com/v1").replace(/\/+$/, "")}/chat/completions`;
    const wireMsgs = buildWireWithImages(msgs, false);
    const effModel = normalizeModelForApiKey(ch.base_url, ch.model);
    const body = { model: effModel, messages: wireMsgs, temperature: 0.45, stream: Boolean(onText) };
    if (tools && tools.length) body.tools = tools;
    try {
      const resp = await realFetch(url, {
        method: "POST", signal,
        headers: { "Content-Type": "application/json", Authorization: `Bearer ${key}` },
        body: JSON.stringify(body),
      });
      if (!resp.ok) {
        let errMsg = `HTTP ${resp.status}`;
        try { const j = await resp.json(); errMsg = j.error?.message || errMsg; } catch {}
        throw new Error(errMsg);
      }
      if (!body.stream || !resp.body) {
        const d = await resp.json();
        const m = d.choices?.[0]?.message || {};
        if (m.content && onText) onText(m.content);
        return { content: m.content || "", tool_calls: m.tool_calls || [] };
      }
      const reader = resp.body.getReader();
      const dec = new TextDecoder();
      let buf = "";
      let fullText = "";
      const tcMap = new Map();
      while (true) {
        const { value, done } = await reader.read();
        if (done) break;
        buf += dec.decode(value, { stream: true });
        const lines = buf.split("\n");
        buf = lines.pop() || "";
        for (const ln of lines) fullText += parseSseDeltaLine(ln, tcMap, { onText, onReason });
      }
      return { content: fullText, tool_calls: Array.from(tcMap.values()) };
    } catch (fetchErr) {
      // Automatic non-blocking CORS-free STREAMING fallback via Android native ElaraNet!
      if (signal?.aborted) throw fetchErr;
      if (onText && window.ElaraNet?.httpPostStreamAsync) {
        let fullText = "";
        const tcMap = new Map();
        const sr = await nativePostStreamAsync(url, { Authorization: `Bearer ${key}` }, JSON.stringify(body), {
          signal,
          onLine: (ln) => { fullText += parseSseDeltaLine(ln, tcMap, { onText, onReason }); },
        });
        if (sr?.aborted) throw fetchErr;
        if (sr && sr.ok) return { content: fullText, tool_calls: Array.from(tcMap.values()) };
      }
      body.stream = false;
      const nr = await nativePostAsync(url, { Authorization: `Bearer ${key}` }, JSON.stringify(body));
      if (!nr) throw fetchErr;
      let d = {};
      try { d = JSON.parse(nr.body || "{}"); } catch {}
      if (!nr.ok || d.error) throw new Error(d.error?.message || nr.error || fetchErr.message || `HTTP ${nr.status}`);
      const m = d.choices?.[0]?.message || {};
      if (m.content && onText) onText(m.content);
      return { content: m.content || "", tool_calls: m.tool_calls || [] };
    }
  }

  async function runStandaloneChat(convId, userText, rawImages = [], rawAttachments = [], isCall = false) {
    const conv = conversations.find((c) => c.id === convId);
    if (!conv) return;
    const cleanImgs = (Array.isArray(rawImages) ? rawImages : [])
      .slice(0, 4)
      .map((s) => String(s || "").replace(/^data:image\/[^;]+;base64,/i, "").trim())
      .filter((s) => s.length >= 64);
    const cleanAtts = (Array.isArray(rawAttachments) ? rawAttachments : [])
      .slice(0, 6)
      .filter((a) => a && typeof a === "object")
      .map((a) => ({
        id: String(a.id || ""),
        filename: String(a.filename || "附件").slice(0, 120),
        kind: String(a.kind || "document").slice(0, 24),
        text: String(a.text || "").slice(0, 10000),
        preview: String(a.preview || "").slice(0, 220),
        chars: String(a.text || "").length,
      }));
    const effectiveText = String(userText || "").trim() || (
      cleanAtts.length ? "请阅读并分析我上传的文件/音视频内容，提炼核心要点。" : (cleanImgs.length ? "请查看并分析我发送的图片/视频画面。" : "")
    );
    if (conv.title === "新对话" && effectiveText) conv.title = effectiveText.slice(0, 26);
    conv.status = "running";
    conv.updated_at = nowIso();
    const list = await ensureConvMessages(convId);
    const uMeta = {};
    if (cleanImgs.length) uMeta.image_count = cleanImgs.length;
    if (cleanAtts.length) {
      uMeta.attachments = cleanAtts.map((a) => ({ id: a.id, filename: a.filename, kind: a.kind, preview: a.preview, chars: a.chars }));
    }
    if (isCall) uMeta.is_call = true;
    list.push({
      id: uid("m"), role: "user", content: effectiveText, steps: [],
      meta: uMeta,
      created_at: nowIso(),
    });
    save("convs", conversations); persistConvMessages(convId);

    const ctrl = new AbortController();
    runningAborts.set(convId, ctrl);
    const ch = (conv.agent_id === "claude"
      ? channels.find((c) => (c.kind === "anthropic" || c.base_url.includes("anthropic")) && c.api_key.trim())
      : null) || activeChannel();
    const steps = [];
    const t0 = Date.now();
    const activeAv = getActiveAvatarLocal();
    const activeBot = botsList.find((b) => b.conv_id === convId) || null;
    const lessonNote = lessons.length ? `\n历史避坑经验：\n${lessons.slice(0, 8).map((l) => `- ${l.lesson}`).join("\n")}` : "";
    const memNote = memoryText ? `\n用户长期记忆：\n${memoryText}` : "";
    const cortexNote = cortexBuildPromptContext();
    const planNote = settings.plan_mode ? "\n当前为计划模式：先输出结构化分步方案再执行。" : "";
    const cname = activeBot?.name || activeAv?.name || settings.companion_name || "艾拉拉";
    const avPersona = activeBot?.persona_prompt
      ? `\n[当前专属 Bot 人设 · ${activeBot.role || ""}]\n${activeBot.persona_prompt}`
      : (activeAv?.persona_prompt ? `\n[当前数字人人设 · ${activeAv.role || ""}]\n${activeAv.persona_prompt}` : "");
    const callNote = isCall
      ? "\n[实时语音/视频通话中] 请用自然口语化中文直接回复（2–4 句，生动简洁，不要输出长表格或大段代码；如果附带实时画面，请结合看到的细节自然互动）。"
      : "";
    const ucall = settings.user_callname ? `，用户希望你称呼 TA 为「${settings.user_callname}」` : "";
    const activePl = plans.filter((p) => p.status !== "done").slice(0, 6).map((p) => `- ${p.title}`).join("\n");
    const planCtx = activePl ? `\n用户当前规划与待办：\n${activePl}` : "";
    const attSuffix = cleanAtts.filter((a) => a.text).map((a) => `[上传附件：${a.filename} (${a.kind})]\n${a.text}`).join("\n\n");
    const historySlice = list.slice(-14).map((m, idx, arr) => ({
      role: m.role,
      content: (idx === arr.length - 1 && m.role === "user" && attSuffix) ? `${m.content}\n\n${attSuffix}` : m.content,
      images: (idx === arr.length - 1 && m.role === "user" && cleanImgs.length) ? cleanImgs : undefined,
    }));
    const wire = [
      {
        role: "system",
        content: `你是运行在 Android 手机上的完整独立版 ELARA Omni 个人智能体（专属名字「${cname}」${ucall}，不依赖任何电脑）。当前本地时间：${new Date().toLocaleString("zh-CN")}。\n可用原生能力：多模态文档/图片/视频关键帧/语音理解、实时语音与视频通话、联网搜索(web_search/fetch_url)、手机工作区文件(list_dir/read_file/write_file)、本地 JS 计算沙箱(run_js_sandbox)、直接设系统闹钟与倒计时(phone_alarm_timer)、直接控制音乐切歌/暂停/音量(phone_media_control)、查询手机电量存储状态(phone_device_status)、剪贴板(phone_clipboard)、发系统通知(phone_notify)、打开快捷控制中心/录屏/设置面板(phone_system_panel)、无障碍操控任意 App(phone_apps/phone_screen/phone_tap_swipe/phone_input_key)、维护长期记忆(memory_remember)。\n如果用户问在哪设置执行步数/轮次上限，直接告知可在「设置 → AI → 最大执行步数」或「顶栏模型胶囊弹窗」调整（默认 24 步，最高 200 步）。日常问答流畅温暖简洁作答。${avPersona}${callNote}${planNote}${planCtx}${cortexNote}${lessonNote}${memNote}`,
      },
      ...historySlice,
    ];

    const maxTurns = Math.max(4, Math.min(200, Number(settings.max_tool_steps || 24)));
    const recentSigs = [];
    let finalContent = "";
    let hitCap = true;
    try {
      for (let round = 0; round < maxTurns; round++) {
        let roundText = "";
        const res = await callLlmOnce(ch, wire, {
          tools: FULL_MOBILE_TOOLS,
          signal: ctrl.signal,
          onText: (d) => { roundText += d; emitSse(convId, { type: "text_delta", conv_id: convId, delta: d }); },
          onReason: (d) => emitSse(convId, { type: "reasoning_delta", conv_id: convId, delta: d }),
        });
        if (!res.tool_calls || !res.tool_calls.length) {
          finalContent = res.content || roundText || "已完成。";
          hitCap = false;
          break;
        }
        wire.push({ role: "assistant", content: res.content || "", tool_calls: res.tool_calls });
        for (const tc of res.tool_calls) {
          const fname = tc.function?.name || "";
          let fargs = {};
          try { fargs = JSON.parse(tc.function?.arguments || "{}"); } catch {}
          const sig = `${fname}:${JSON.stringify(fargs)}`;
          recentSigs.push(sig);
          emitSse(convId, { type: "step_start", conv_id: convId, badge: fname });
          let out;
          if (recentSigs.length >= 3 && recentSigs[recentSigs.length - 1] === recentSigs[recentSigs.length - 2] && recentSigs[recentSigs.length - 2] === recentSigs[recentSigs.length - 3]) {
            out = "检测到重复调用相同工具与参数，请立即换一种方式或直接总结回答。";
          } else {
            out = await runStandaloneTool(fname, fargs);
          }
          if (maxTurns >= 4 && round === maxTurns - 2) {
            out = `${out}\n\n[系统提示：即将到达本轮最大执行步数（${maxTurns} 步），下一步请停止调用工具并直接向用户总结已完成结果。]`;
          }
          const st = { tool: fname, badge: fname, ok: !String(out).includes("失败") && !String(out).includes("未开启"), output: String(out).slice(0, 360) };
          steps.push(st);
          emitSse(convId, { type: "step_done", conv_id: convId, step: st });
          wire.push({ role: "tool", tool_call_id: tc.id, content: String(out).slice(0, 4200) });
        }
      }
      if (hitCap && !finalContent) {
        finalContent = `❌ 已达当前执行步数上限（${maxTurns} 步），请核对已完成步骤；可在「设置 → 最大执行步数」或点击下方「⚡ 调高步数并继续」。`;
      }
      evoXp += 10; save("xp", evoXp);
      if (!finalContent.startsWith("❌")) {
        cortexProfile.turns_since_compress = Number(cortexProfile.turns_since_compress || 0) + 1;
        save("cortex_profile", cortexProfile);
        if (cortexProfile.auto_compress && cortexProfile.turns_since_compress >= Number(cortexProfile.compress_every_turns || 12)) {
          cortexCompressLocal("auto").catch(() => {});
        }
      }
      const memCands = !finalContent.startsWith("❌") ? extractMemoryCandidates(effectiveText, memoryText) : [];
      const msg = {
        id: uid("m"), role: "assistant", content: finalContent, steps,
        meta: { elapsed_ms: Date.now() - t0, goal: effectiveText.slice(0, 200), memory_candidates: memCands }, created_at: nowIso(),
      };
      list.push(msg);
      conv.status = "idle"; conv.updated_at = nowIso();
      save("convs", conversations); persistConvMessages(convId);
      emitSse(convId, { type: "done", conv_id: convId, message: msg });
    } catch (err) {
      const errTxt = ctrl.signal.aborted ? "已中止本次对话。" : `❌ ${err.message || err}`;
      const msg = { id: uid("m"), role: "assistant", content: errTxt, steps, meta: { goal: effectiveText.slice(0, 200) }, created_at: nowIso() };
      list.push(msg);
      conv.status = "idle"; conv.updated_at = nowIso();
      save("convs", conversations); persistConvMessages(convId);
      emitSse(convId, { type: "error", conv_id: convId, message: msg });
    } finally {
      runningAborts.delete(convId);
    }
  }

  async function runStandaloneHive(body) {
    const goal = String(body.goal || "").trim();
    if (!goal) return { error: "请先填写任务目标" };
    const mode = body.mode || "divide";
    const id = uid("hv");
    const ch = activeChannel();
    const roles = mode === "parallel"
      ? [{ role: "方案 A · 工程实现", prompt: `请从工程落地角度完成：${goal}` }, { role: "方案 B · 体验与风控", prompt: `请从用户体验与风险边界角度完成：${goal}` }]
      : mode === "command"
        ? [{ role: "总指挥拆解", prompt: `请拆解任务目标与关键里程碑：${goal}` }, { role: "执行交付", prompt: `请针对该目标输出可执行交付成果：${goal}` }, { role: "验收复核", prompt: `请审核该目标的风险与验收清单：${goal}` }]
        : [{ role: "拆解与方案", prompt: `请作为主架构师拆解并执行：${goal}` }, { role: "核验与补充", prompt: `请审视该目标的关键盲点与执行细节：${goal}` }];
    const mission = {
      id, title: goal.slice(0, 28), goal, mode, status: "running",
      created_at: nowIso(), updated_at: nowIso(), revision: 1,
      members: roles.map((r, i) => ({ index: i, agent_id: "elara", role: r.role, status: "running", output: "" })),
      synthesis: "", devhub_handoffs: [],
    };
    hiveMissions.unshift(mission);
    save("hives", hiveMissions.slice(0, 20));
    (async () => {
      try {
        await Promise.all(roles.map(async (r, i) => {
          const out = await callLlmOnce(ch, [{ role: "system", content: "你是 ELARA 蜂巢协作专家。" }, { role: "user", content: r.prompt }]);
          mission.members[i].output = out.content || "";
          mission.members[i].status = "done";
          mission.revision += 1;
          save("hives", hiveMissions.slice(0, 20));
        }));
        const merged = await callLlmOnce(ch, [
          { role: "system", content: "汇总全部蜂巢成员的结论，输出清晰最终交付。" },
          { role: "user", content: mission.members.map((m) => `【${m.role}】\n${m.output}`).join("\n\n") },
        ]);
        mission.synthesis = merged.content || "";
        mission.status = "done";
        evoXp += 20; save("xp", evoXp);
      } catch (e) {
        mission.synthesis = `蜂巢执行失败：${e.message || e}`;
        mission.status = "failed";
      }
      mission.updated_at = nowIso();
      mission.revision += 1;
      save("hives", hiveMissions.slice(0, 20));
    })();
    return { ok: true, id, mission };
  }

  // ── Standalone Local Schedules Runner (ticks every 45s while app active) ──
  function triggerSchedule(sc) {
    const conv = { id: uid("c"), title: `⏰ ${sc.name || "定时任务"}`, agent_id: "elara", status: "idle", unread: 1, workspace: "Android 本机", created_at: nowIso(), updated_at: nowIso() };
    conversations.unshift(conv);
    messagesByConv[conv.id] = [];
    sc.run_count = (sc.run_count || 0) + 1;
    sc.last_run_at = nowIso();
    sc._last_ts = Date.now();
    save("convs", conversations); persistConvMessages(conv.id); save("schedules", schedules);
    try { window.ElaraDevice?.sendNotificationJson?.(`⏰ ${sc.name || "定时任务已触发"}`, String(sc.prompt || "").slice(0, 80)); } catch {}
    runStandaloneChat(conv.id, sc.prompt);
  }
  if (!globalThis.__ELARA_FORCE_STANDALONE__) {
    setInterval(() => {
      const now = new Date();
      const hhmm = `${String(now.getHours()).padStart(2, "0")}:${String(now.getMinutes()).padStart(2, "0")}`;
      const today = now.toISOString().slice(0, 10);
      for (const sc of schedules) {
        if (!sc.enabled || !sc.prompt) continue;
        if (sc.kind === "daily") {
          if (sc.time_hhmm === hhmm && sc._last_day !== today) {
            sc._last_day = today;
            triggerSchedule(sc);
          }
        } else {
          const iv = Math.max(1, Number(sc.interval_minutes || 60)) * 60000;
          if (Date.now() - Number(sc._last_ts || 0) >= iv) triggerSchedule(sc);
        }
      }
    }, 45000);
  }

  function jsonResp(obj, status = 200) {
    return new Response(JSON.stringify(obj), { status, headers: { "Content-Type": "application/json; charset=utf-8" } });
  }
  function b64ToBlob(b64, mime) {
    const bin = atob(b64);
    const arr = new Uint8Array(bin.length);
    for (let i = 0; i < bin.length; i++) arr[i] = bin.charCodeAt(i);
    return new Blob([arr], { type: mime });
  }
  function verGreater(a, b) {
    const pa = String(a || "0").split(".").map((n) => parseInt(n, 10) || 0);
    const pb = String(b || "0").split(".").map((n) => parseInt(n, 10) || 0);
    for (let i = 0; i < 3; i++) {
      if ((pa[i] || 0) !== (pb[i] || 0)) return (pa[i] || 0) > (pb[i] || 0);
    }
    return false;
  }

  // ── CORS-Free Standalone OTA Checker (PC LAN Fast Cache -> Domestic Fast Mirrors -> GitHub!) ──
  async function checkStandaloneVersion() {
    const pc = savedPcHost();
    if (pc?.origin) {
      const hdrs = pc.token ? { "X-Elara-Token": pc.token } : {};
      const pcPromise = universalGetText(`${pc.origin}/api/version/check`, hdrs);
      const r = await Promise.race([
        pcPromise,
        new Promise((res) => setTimeout(() => res({ ok: false }), 2600)),
      ]);
      if (r && r.ok && r.body) {
        try {
          const d = JSON.parse(r.body);
          const latest = d.latest_version || APP_VER;
          return {
            current_version: APP_VER, latest_version: latest,
            has_update: verGreater(latest, APP_VER),
            apk_url: d.lan_apk_url || d.apk_url || "",
            lan_apk_url: d.lan_apk_url || "",
            notes: d.notes || "",
          };
        } catch {}
      }
    }
    const baseManifest = settings.ota_manifest_url || FALLBACK_OTA;
    const candidates = [
      ...OTA_MIRRORS.map((m) => ({ url: `${m}${FALLBACK_OTA}`, mirror: m })),
      { url: baseManifest, mirror: "" },
      { url: FALLBACK_OTA, mirror: "" },
    ];
    const seen = new Set();
    for (const item of candidates) {
      if (!item.url || seen.has(item.url)) continue;
      seen.add(item.url);
      const r = await Promise.race([
        universalGetText(item.url),
        new Promise((res) => setTimeout(() => res({ ok: false }), 6500)),
      ]);
      if (r && r.ok && r.body) {
        try {
          const d = JSON.parse(r.body);
          if (!d.version) continue;
          const latest = d.version || APP_VER;
          let apkUrl = d.apk_url || "";
          if (item.mirror && apkUrl.startsWith("https://github.com/")) {
            apkUrl = `${item.mirror}${apkUrl}`;
          }
          return {
            current_version: APP_VER, latest_version: latest,
            has_update: verGreater(latest, APP_VER),
            apk_url: apkUrl, notes: d.notes || "",
          };
        } catch {}
      }
    }
    return { current_version: APP_VER, latest_version: APP_VER, has_update: false, apk_url: "", notes: "" };
  }

  const CURATED_EVO = [
    { repo: "Misakago/langcore-live2d-studio", category: "单图自制 Live2D", description: "零 SDK WebGL2 2.5D 网格变形、FK 骨骼与发丝摆锤物理工坊", url: "https://github.com/Misakago/langcore-live2d-studio" },
    { repo: "pengx17/live2d-forge", category: "单图拆层绑骨", description: "单张立绘自动语义拆层与骨骼绑定流水线", url: "https://github.com/pengx17/live2d-forge" },
    { repo: "zeikar/iki", category: "开源 Live2D", description: "开源 WebGL2 2D 虚拟形象与自动拆件绑骨替代方案", url: "https://github.com/zeikar/iki" },
    { repo: "Open-LLM-VTuber/Open-LLM-VTuber", category: "Live2D 伴侣", description: "开源全离线 Live2D 实时语音交互伴侣，支持打断、动作与口型同步", url: "https://github.com/Open-LLM-VTuber/Open-LLM-VTuber" },
    { repo: "moeru-ai/airi", category: "Live2D / VRM", description: "自托管全能虚拟伴侣生态（Live2D + VRM + 语音交互）", url: "https://github.com/moeru-ai/airi" },
    { repo: "guansss/pixi-live2d-display", category: "Live2D 引擎", description: "工业级 PixiJS Live2D Cubism WebGL 渲染引擎与眼动追踪", url: "https://github.com/guansss/pixi-live2d-display" },
    { repo: "emilkowalski/sonner", category: "前端质感", description: "丝滑弹簧轻提示、堆叠交互与微动效时长曲线", url: "https://github.com/emilkowalski/sonner" },
    { repo: "shadcn-ui/ui", category: "前端质感", description: "高一致性组件层级与无障碍规范", url: "https://github.com/shadcn-ui/ui" },
    { repo: "floating-ui/floating-ui", category: "前端质感", description: "悬浮弹层防溢出定位引擎", url: "https://github.com/floating-ui/floating-ui" },
    { repo: "anthropics/claude-code", category: "Agent 架构", description: "有界工具循环、精准 diff 编辑与测试验证闭环", url: "https://github.com/anthropics/claude-code" },
    { repo: "openai/codex", category: "Agent 架构", description: "隔离工作区执行与人工确认合并工作流", url: "https://github.com/openai/codex" },
    { repo: "browser-use/browser-use", category: "手机与屏幕操控", description: "视觉标注与结构化节点树混合定位", url: "https://github.com/browser-use/browser-use" },
    { repo: "mem0ai/mem0", category: "主动记忆", description: "跨会话自动抽取偏好与事实的多层级个人记忆架构", url: "https://github.com/mem0ai/mem0" },
    { repo: "letta-ai/letta", category: "状态化伴侣", description: "分层核心记忆与归档记忆，支持个人智能体长期自演化", url: "https://github.com/letta-ai/letta" },
    { repo: "getzep/graphiti", category: "时序图谱", description: "随时间演进的偏好与实体关系知识图谱", url: "https://github.com/getzep/graphiti" },
    { repo: "johannesjo/super-productivity", category: "智能规划", description: "本地优先的收件箱、今日时间块与每日收尾工作流", url: "https://github.com/johannesjo/super-productivity" },
    { repo: "Deyweaver/DeyWeaver", category: "自然语言日程", description: "用自然语言自动拆解排程与动态调整节奏", url: "https://github.com/Deyweaver/DeyWeaver" },
  ];

  async function tryAutoHealPcHost(pc) {
    if (!window.ElaraSystemBars?.discoverLanHostsAsync) return null;
    const hosts = await new Promise((resolve) => {
      const reqId = uid("lanh");
      const timer = setTimeout(() => resolve([]), 3200);
      const prev = window.__elaraLanCb;
      window.__elaraLanCb = (id, raw) => {
        if (id === reqId) {
          clearTimeout(timer);
          window.__elaraLanCb = prev;
          try { resolve(JSON.parse(raw || "[]")); } catch { resolve([]); }
        } else if (prev) prev(id, raw);
      };
      try { window.ElaraSystemBars.discoverLanHostsAsync(reqId); }
      catch { clearTimeout(timer); window.__elaraLanCb = prev; resolve([]); }
    });
    for (const h of hosts) {
      const candOrigin = String(h?.lan_url || "").replace(/\/+$/, "");
      if (!candOrigin || candOrigin === pc.origin) continue;
      try {
        const hdrs = pc.token ? { "X-Elara-Token": pc.token } : {};
        const check = await realFetch(`${candOrigin}/api/phone/status`, { headers: hdrs });
        if (check.ok) {
          const list = JSON.parse(localStorage.getItem("elara_saved_hosts") || "[]");
          const nextUrl = pc.token ? `${candOrigin}/?token=${encodeURIComponent(pc.token)}` : candOrigin;
          const updated = [{ url: nextUrl, label: h.host || candOrigin, ts: Date.now() }, ...list.filter((x) => x.url !== nextUrl)].slice(0, 6);
          localStorage.setItem("elara_saved_hosts", JSON.stringify(updated));
          try { window.ElaraPhone?.configurePcBridge?.(candOrigin, pc.token || ""); } catch {}
          return { origin: candOrigin, token: pc.token || "" };
        }
      } catch {}
    }
    return null;
  }

  // ── Relay Transfer & Brain Sync to Paired PC Host (from Standalone Mode!) ──
  async function proxyToPairedPc(path, method, bodyObj) {
    let pc = savedPcHost();
    if (!pc?.origin) {
      return jsonResp({ ok: false, error: "尚未配对电脑主机。请点左下角「手机独立版」扫码或搜局域网完成一次配对。" }, 400);
    }
    const callOnce = async (target) => {
      const hdrs = { "Content-Type": "application/json" };
      if (target.token) hdrs["X-Elara-Token"] = target.token;
      const resp = await realFetch(`${target.origin}${path}`, {
        method, headers: hdrs,
        body: (method === "POST" || method === "PUT") ? JSON.stringify(bodyObj || {}) : undefined,
      });
      const data = await resp.json();
      if (path === "/api/transfer/sync-brain" && resp.ok && data.ok) {
        if (typeof data.memory === "string") { memoryText = data.memory; save("memory", memoryText); }
        if (Array.isArray(data.skills)) { skills = data.skills; save("skills", skills); }
        if (Array.isArray(data.lessons)) { lessons = data.lessons; save("lessons", lessons); }
        if (Array.isArray(data.plans)) { plans = data.plans; save("plans", plans); }
      }
      return jsonResp(data, resp.status);
    };
    try {
      return await callOnce(pc);
    } catch {
      const healed = await tryAutoHealPcHost(pc);
      if (healed) {
        try { return await callOnce(healed); } catch {}
      }
      return jsonResp({ ok: false, error: `无法连接已配对电脑 (${pc.origin})，已自动扫描热点子网仍未找到主机，请确认电脑端已启动。` }, 502);
    }
  }

  window.fetch = async function (input, init = {}) {
    const rawUrl = typeof input === "string" ? input : (input?.url || "");
    if (!rawUrl.startsWith("/api/") && !rawUrl.startsWith("/download/")) {
      return realFetch(input, init);
    }
    const u = new URL(rawUrl, location.origin);
    const path = u.pathname;
    const method = String(init.method || "GET").toUpperCase();
    let body = {};
    if (init.body && typeof init.body === "string") {
      try { body = JSON.parse(init.body); } catch {}
    }

    if (path.startsWith("/api/transfer/")) {
      if (path === "/api/transfer/sync-brain" && method === "POST") {
        return proxyToPairedPc(path, "POST", { memory: memoryText, skills, lessons, plans });
      }
      return proxyToPairedPc(path, method, body);
    }
    if (path === "/api/health") {
      return jsonResp({ ok: true, version: APP_VER, commit: "独立版", dirty: false, standalone: true });
    }
    if (path === "/api/bootstrap") {
      return jsonResp({
        version: APP_VER, channel: "mobile-standalone", commit: "独立全功能版", dirty: false, started_at: nowIso(),
        host: {
          standalone: true, lan_ip: "localhost", port: 0,
          lan_url: "手机独立运行（全功能可用 · 可选联动电脑）", pair_url: "", pairing_token: "",
          platform: "android", shell_name: "Android 沙箱",
        },
        settings,
        channels: channels.map(pubChannel),
        active_channel_id: activeChId,
        channel_presets: CHANNEL_PRESETS,
        api_sync: [
          { name: "ELARA 手机独立全能引擎", ok: channels.some((c) => c.api_key), detail: channels.some((c) => c.api_key) ? "全功能就绪" : "请填写 API Key" },
          { name: "Android 联网搜索与文件工作区", ok: Boolean(window.ElaraNet && window.ElaraFiles), detail: "原生免代理直连 + 本机沙箱" },
        ],
        agents: buildAgentsList(),
        running_hive_count: 0,
        checked_at: nowIso(),
        conversations,
        evolution: evoStats(),
        skills, lessons, traces: [], memory: memoryText,
        skydive: { watching: false, screen_w: 1080, screen_h: 2400, open_windows: [] },
        phone: phoneStatusObj(),
        plans, tasks: [], plugins: ["android_accessibility", "native_voice", "native_net", "native_files"],
        plugins_overview: [
          { name: "Android 无障碍手机操控", desc: "读屏、点击滑动、输入文字与启动本机应用", enabled: phoneStatusObj().accessibility_enabled },
          { name: "手机独立联网搜索与抓取", desc: "无 CORS 限制实时搜网页、读 GitHub 与检更新", enabled: Boolean(window.ElaraNet) },
          { name: "手机沙箱文件工作区", desc: "读写本机文档代码并接收电脑互传文件", enabled: Boolean(window.ElaraFiles) },
          { name: "原生语音识别与离线播报", desc: "系统语音识别 + 离线中文朗读", enabled: Boolean(window.ElaraVoice) },
        ],
        devhub: { available: false, active_projects: 0, active_memories: 0, knowledge_topics: 0, studio_runs: 0, pending_approvals: 0 },
        account: accountSnapshotObj(),
        dsh_bridge: { daemon_running: false, installed: false },
        schedules, tool_count: FULL_MOBILE_TOOLS.length, mcp_servers: [], pending_approvals: [],
        avatars: listAvatarsLocal(),
        active_avatar: getActiveAvatarLocal(),
        bots: botsList,
        cortex: cortexSnapshot(),
      });
    }
    if (path === "/api/bots" && method === "GET") {
      return jsonResp({ bots: botsList });
    }
    if (path === "/api/bots" && method === "POST") {
      const bName = String(body.name || "").trim() || "专属 Bot";
      const goalTxt = String(body.custom_goal || body.goal_category || "全能协作").trim();
      const conv = { id: uid("c"), title: bName, agent_id: body.agent_id || "elara", workspace: body.workspace || "", status: "idle", unread: 0, created_at: nowIso(), updated_at: nowIso() };
      conversations.unshift(conv);
      const bot = {
        id: uid("bot"), name: bName, goal_category: body.goal_category || "chat",
        goal_summary: goalTxt, role: body.role || "专属智能体",
        persona_prompt: body.persona_prompt || `你是用户的专属「${bName}」，专注完成：${goalTxt}。`,
        avatar_id: body.avatar_id || "builtin_elara", icon_url: body.icon_url || "/vendor/posters/elara_head.jpg?v=2",
        agent_id: body.agent_id || "elara", workspace: body.workspace || "", conv_id: conv.id,
        created_at: nowIso(), updated_at: nowIso(),
      };
      botsList.unshift(bot);
      messagesByConv[conv.id] = [{
        id: uid("m"), role: "assistant",
        content: `Hi！我是你的专属 **${bot.name}**。现在直接告诉我你的第一项任务吧！`,
        steps: [], meta: { bot_id: bot.id }, created_at: nowIso(),
      }];
      hydratedConvs.add(conv.id);
      save("bots", botsList); save("convs", conversations); persistConvMessages(conv.id);
      return jsonResp({ ok: true, bot, bots: botsList, conversation: conv });
    }
    if (path.startsWith("/api/bots/") && method === "DELETE") {
      const bid = path.split("/")[3];
      botsList = botsList.filter((x) => x.id !== bid);
      save("bots", botsList);
      return jsonResp({ ok: true, bots: botsList });
    }
    if (path === "/api/cortex/memory" && method === "GET") {
      return jsonResp(cortexSnapshot());
    }
    if (path === "/api/cortex/compress" && method === "POST") {
      return jsonResp(await cortexCompressLocal("manual"));
    }
    if (path === "/api/cortex/profile" && method === "POST") {
      for (const k of ["identity", "preferences", "active_projects", "tech_stack", "communication_style", "boundaries", "summary"]) {
        if (k in body && !cortexHasSecret(body[k])) cortexProfile[k] = String(body[k] || "").trim().slice(0, 400);
      }
      if ("auto_compress" in body) cortexProfile.auto_compress = Boolean(body.auto_compress);
      if ("compress_every_turns" in body) cortexProfile.compress_every_turns = Math.max(4, Math.min(60, Number(body.compress_every_turns || 12)));
      cortexProfile.version = Number(cortexProfile.version || 1) + 1;
      save("cortex_profile", cortexProfile);
      return jsonResp({ ok: true, profile: cortexProfile });
    }
    if (path === "/api/cortex/facts" && method === "POST") {
      const r = cortexUpsertFact(body.content, body.category || "preference", "manual");
      if (!r.fact) return jsonResp({ ok: false, error: "内容过短或包含敏感密钥，已拦截" }, 400);
      return jsonResp({ ok: true, status: r.status, fact: r.fact, facts: cortexFacts.filter((f) => f.status !== "superseded") });
    }
    if (path.startsWith("/api/cortex/facts/") && method === "DELETE") {
      const fid = path.split("/")[4];
      cortexFacts = cortexFacts.filter((f) => f.id !== fid);
      save("cortex_facts", cortexFacts);
      return jsonResp({ ok: true, facts: cortexFacts.filter((f) => f.status !== "superseded") });
    }
    if (path === "/api/attachments/ingest" && method === "POST") {
      try { return jsonResp(await ingestAttachmentLocal(body)); }
      catch (e) { return jsonResp({ ok: false, error: e.message || String(e) }, 400); }
    }
    if (path === "/api/avatars" && method === "GET") {
      return jsonResp({ avatars: listAvatarsLocal(), active_avatar: getActiveAvatarLocal() });
    }
    if (path === "/api/avatars" && method === "POST") {
      try {
        const av = createAvatarLocal(body);
        return jsonResp({ ok: true, avatar: av, avatars: listAvatarsLocal(), active_avatar: getActiveAvatarLocal() });
      } catch (e) {
        return jsonResp({ ok: false, error: e.message || String(e) }, 400);
      }
    }
    if (path === "/api/avatars/activate" && method === "POST") {
      try {
        const av = setActiveAvatarLocal(String(body.id || ""));
        return jsonResp({ ok: true, active_avatar: av, avatars: listAvatarsLocal() });
      } catch (e) {
        return jsonResp({ ok: false, error: e.message || String(e) }, 404);
      }
    }
    if (path.startsWith("/api/avatars/") && path.endsWith("/icon") && method === "POST") {
      const aid = path.split("/")[3];
      const rawB64 = String(body.icon_b64 || "").trim();
      if (!rawB64) return jsonResp({ ok: false, error: "请选择一张 Q 版头像图片" }, 400);
      const url = rawB64.startsWith("data:image/") ? rawB64 : `data:image/jpeg;base64,${rawB64}`;
      const hitCustom = customAvatars.find((a) => a.id === aid);
      if (hitCustom) {
        hitCustom.icon_url = url;
        save("avatars_custom", customAvatars);
      } else {
        const hitBuiltin = BUILTIN_AVATARS.find((a) => a.id === aid);
        if (hitBuiltin) hitBuiltin.icon_url = url;
      }
      return jsonResp({ ok: true, avatars: listAvatarsLocal(), active_avatar: getActiveAvatarLocal() });
    }
    if (path.startsWith("/api/avatars/") && method === "DELETE") {
      try {
        deleteAvatarLocal(path.split("/")[3]);
        return jsonResp({ ok: true, avatars: listAvatarsLocal(), active_avatar: getActiveAvatarLocal() });
      } catch (e) {
        return jsonResp({ ok: false, error: e.message || String(e) }, 400);
      }
    }
    if (path === "/api/conversations" && method === "GET") {
      const q = (u.searchParams.get("q") || "").trim().toLowerCase();
      return jsonResp({ conversations: conversations.filter((c) => !q || (c.title || "").toLowerCase().includes(q)) });
    }
    if (path === "/api/conversations" && method === "POST") {
      const conv = { id: uid("c"), title: body.title || "新对话", agent_id: body.agent_id || "elara", status: "idle", unread: 0, workspace: "Android 沙箱", created_at: nowIso(), updated_at: nowIso() };
      conversations.unshift(conv); messagesByConv[conv.id] = [];
      save("convs", conversations); persistConvMessages(conv.id);
      return jsonResp({ conversation: conv });
    }
    if (path.startsWith("/api/conversations/") && method === "DELETE") {
      const cid = path.split("/")[3];
      conversations = conversations.filter((c) => c.id !== cid);
      delete messagesByConv[cid]; hydratedConvs.delete(cid);
      save("convs", conversations); shardDelete(`chat_${cid}`).catch(() => {});
      return jsonResp({ ok: true });
    }
    if (path.startsWith("/api/conversations/") && path.endsWith("/messages") && method === "GET") {
      const cid = path.split("/")[3];
      const conv = conversations.find((c) => c.id === cid) || null;
      const msgs = await ensureConvMessages(cid);
      return jsonResp({
        conversation: conv, messages: msgs, artifacts: [], pending_approvals: [],
        telemetry: { rounds: Math.floor(msgs.length / 2), elapsed_s: 0, steps: 0, modified_files: 0, tokens_per_sec: 0, context_used: 0, context_max: 128000, context_pct: 1, total_tokens: 0, cache_hit_pct: 0 },
      });
    }
    if (path.startsWith("/api/conversations/") && (path.endsWith("/send") || path.endsWith("/messages")) && method === "POST") {
      const imgs = Array.isArray(body.images) ? body.images : [];
      const atts = Array.isArray(body.attachments) ? body.attachments : [];
      setTimeout(() => runStandaloneChat(path.split("/")[3], String(body.content || ""), imgs, atts, Boolean(body.is_call)), 10);
      return jsonResp({ ok: true });
    }
    if (path.startsWith("/api/conversations/") && path.endsWith("/stop")) {
      runningAborts.get(path.split("/")[3])?.abort();
      return jsonResp({ ok: true });
    }
    if (path.startsWith("/api/conversations/") && path.endsWith("/rename")) {
      const conv = conversations.find((c) => c.id === path.split("/")[3]);
      if (conv && body.title) { conv.title = String(body.title); save("convs", conversations); }
      return jsonResp({ ok: true, conversation: conv });
    }
    if (path.startsWith("/api/conversations/") && path.endsWith("/export.zip")) {
      const cid = path.split("/")[3];
      const dump = JSON.stringify({ conversation: conversations.find((c) => c.id === cid), messages: messagesByConv[cid] || [] }, null, 2);
      if (window.ElaraFiles?.writeFileJson) {
        window.ElaraFiles.writeFileJson(`exports/chat_${cid}.json`, dump);
      }
      return new Response(dump, { headers: { "Content-Type": "application/json; charset=utf-8", "Content-Disposition": `attachment; filename="chat_${cid}.json"` } });
    }
    if (path === "/api/files") {
      const reqPath = u.searchParams.get("path") || "";
      if (window.ElaraFiles?.listDirJson) {
        const clean = reqPath === "Android 沙箱工作区" ? "" : reqPath;
        return jsonResp(JSON.parse(window.ElaraFiles.listDirJson(clean)));
      }
      return jsonResp({ kind: "dir", path: "Android 沙箱工作区", parent: "", entries: [] });
    }
    if (path === "/api/terminal/exec" && method === "POST") {
      const cmd = String(body.command || "").trim();
      const low = cmd.toLowerCase();
      if (low === "help") return jsonResp({ exit_code: 0, output: "手机本地诊断命令：\n  status  查看手机与无障碍状态\n  ls      查看手机工作区文件\n  apps    列出手机已安装应用\n  memory  查看长期记忆摘要" });
      if (low === "status") return jsonResp({ exit_code: 0, output: JSON.stringify(phoneStatusObj(), null, 2) });
      if (low === "ls" || low === "dir") return jsonResp({ exit_code: 0, output: await runStandaloneTool("list_dir", {}) });
      if (low === "apps") return jsonResp({ exit_code: 0, output: await runStandaloneTool("phone_apps", { action: "list" }) });
      if (low === "memory") return jsonResp({ exit_code: 0, output: memoryText || "(暂无长期记忆)" });
      return jsonResp({ exit_code: 0, output: `手机端沙箱支持内置命令：status / ls / apps / memory / help（输入 "${cmd}" 如需运行 Windows PowerShell，可联动电脑主机）。` });
    }
    if (path === "/api/channels" && method === "POST") {
      const id = body.id || uid("ch");
      const idx = channels.findIndex((c) => c.id === id);
      const prev = idx >= 0 ? channels[idx] : {};
      const next = {
        id, name: body.name || prev.name || "自定义渠道",
        kind: body.kind || prev.kind || "openai_compat",
        base_url: body.base_url || prev.base_url || "https://api.deepseek.com/v1",
        model: body.model || prev.model || "deepseek-chat",
        api_key: body.api_key ? String(body.api_key).trim() : (prev.api_key || ""),
        proxy_url: body.proxy_url || "", supports_vision: Boolean(body.supports_vision),
      };
      if (idx >= 0) channels[idx] = next; else channels.push(next);
      if (body.make_active) activeChId = id;
      save("channels", channels); save("active_ch", activeChId);
      return jsonResp({ ok: true, channel: pubChannel(next), channels: channels.map(pubChannel) });
    }
    if (path.startsWith("/api/channels/") && method === "DELETE") {
      const cid = path.split("/")[3];
      channels = channels.filter((c) => c.id !== cid);
      save("channels", channels);
      return jsonResp({ channels: channels.map(pubChannel) });
    }
    if (path === "/api/channels/sync" && method === "POST") {
      return jsonResp({
        ok: true,
        api_sync: [
          { name: "ELARA 手机独立全能引擎", ok: channels.some((c) => c.api_key), detail: channels.some((c) => c.api_key) ? "全功能就绪" : "请填写 API Key" },
          { name: "Android 原生设备 / 网络 / 文件桥", ok: Boolean(window.ElaraNet && window.ElaraFiles), detail: "16 项手机工具独立运行" },
        ],
      });
    }
    if (path === "/api/models/select" && method === "POST") {
      const target = channels.find((c) => c.id === body.channel_id) || activeChannel();
      if (target && body.model) {
        target.model = String(body.model).trim();
        activeChId = target.id;
        save("channels", channels); save("active_ch", activeChId);
      }
      return jsonResp({ ok: true, channels: channels.map(pubChannel), active_channel_id: activeChId });
    }
    if (path === "/api/channels/activate" && method === "POST") {
      activeChId = body.id || activeChId; save("active_ch", activeChId);
      return jsonResp({ ok: true, active_channel_id: activeChId });
    }
    if (path === "/api/channels/fetch-models" && method === "POST") {
      const ch = (body.id ? channels.find((c) => c.id === body.id) : null) || {};
      const bu = String(body.base_url || ch.base_url || "").trim().replace(/\/+$/, "");
      const k = String(body.api_key || ch.api_key || "").trim();
      const kind = String(body.kind || ch.kind || "openai_compat");
      if (kind === "anthropic") {
        return jsonResp({ ok: true, models: ["claude-sonnet-4-20250514", "claude-opus-4-20250514", "claude-3-7-sonnet-latest"], message: "已列出 3 个 Claude 模型" });
      }
      if (!bu) return jsonResp({ ok: false, models: [], message: "请先填写 Base URL" }, 400);
      const url = bu.endsWith("/models") ? bu : `${bu}/models`;
      const hdrs = k ? { Authorization: `Bearer ${k}` } : {};
      const res = await universalGetText(url, hdrs);
      if (!res.ok) return jsonResp({ ok: false, models: [], message: `拉取失败 (HTTP ${res.status})` }, 400);
      try {
        const d = JSON.parse(res.body || "{}");
        const ids = (Array.isArray(d.data) ? d.data : []).map((it) => String(it.id || "").trim()).filter(Boolean).slice(0, 60);
        return jsonResp({ ok: Boolean(ids.length), models: ids, message: ids.length ? `已自动发现 ${ids.length} 个模型` : "未返回模型列表" });
      } catch {
        return jsonResp({ ok: false, models: [], message: "返回格式非 JSON" }, 400);
      }
    }
    if (path === "/api/channels/test" && method === "POST") {
      const ch = channels.find((c) => c.id === body.id) || activeChannel();
      try {
        const t0 = Date.now();
        await callLlmOnce(ch, [{ role: "user", content: "Reply OK" }]);
        return jsonResp({ ok: true, message: `连通成功 (${Date.now() - t0} ms)` });
      } catch (e) {
        return jsonResp({ ok: false, message: `测速失败：${e.message || e}` });
      }
    }
    if (path === "/api/agents") return jsonResp({ agents: buildAgentsList(), active_runs: [], running_hive_count: 0, checked_at: nowIso() });
    if (path === "/api/agents/verify-auth" && method === "POST") {
      const aid = String(body.agent_id || "elara");
      const found = buildAgentsList().find((x) => x.id === aid);
      const ok = Boolean(found?.auth?.authenticated);
      return jsonResp({
        ok,
        message: ok ? `${found.name} 手机独立模式认证有效 ✓` : "手机独立模式尚未配置该引擎凭据，请先登录或粘贴 API Key。",
        agents: buildAgentsList(),
      });
    }
    if (path === "/api/agents/credentials" && method === "POST") {
      return jsonResp({ ok: true, credentials: { has_pat: false, region: body.region || "global", transport: body.transport || "cli", model: body.model || "" }, agents: buildAgentsList() });
    }
    if (path === "/api/agents/auth-key" && method === "POST") {
      const id = `agent_${body.agent_id || "elara"}`;
      const next = {
        id, name: `${body.agent_id || "ELARA"} 渠道`,
        kind: body.kind || "openai_compat",
        base_url: body.base_url || "https://api.deepseek.com/v1",
        model: body.model || "deepseek-chat",
        api_key: String(body.api_key || "").trim(), supports_vision: false,
      };
      const idx = channels.findIndex((c) => c.id === id);
      if (idx >= 0) channels[idx] = next; else channels.push(next);
      activeChId = id; save("channels", channels); save("active_ch", activeChId);
      return jsonResp({ ok: true, channel: pubChannel(next), channels: channels.map(pubChannel), agents: buildAgentsList() });
    }
    if (path === "/api/agents/capabilities") {
      if (method === "POST") {
        const ch = activeChannel();
        const t0 = Date.now();
        try {
          const out = await callLlmOnce(ch, [{ role: "user", content: "请只回复数字 42，用于验证手机端推理连通与速度。" }]);
          const ok = String(out.content || "").includes("42");
          return jsonResp({ ok: true, result: { passed: ok, score: ok ? 100 : 40, elapsed_ms: Date.now() - t0, summary: ok ? "手机端独立引擎实测通过" : "响应不匹配" } });
        } catch (e) {
          return jsonResp({ ok: false, error: e.message || String(e) });
        }
      }
      return jsonResp({ suites: { "files-v1": { title: "手机独立速测", desc: "不连电脑直接在手机验证当前模型推理速度与准确率" } }, members: [], policy_comparison: [], recommendations: [] });
    }
    if (path === "/api/settings" && method === "POST") {
      if ("max_tool_steps" in body) {
        body.max_tool_steps = Math.max(4, Math.min(200, parseInt(body.max_tool_steps, 10) || 24));
      }
      Object.assign(settings, body); save("settings", settings);
      return jsonResp({ settings });
    }
    if (path === "/api/phone/status" || path === "/api/phone/heartbeat") return jsonResp(phoneStatusObj());
    if (path === "/api/phone/poll") return jsonResp({ command: null });
    if (path === "/api/phone/config" && method === "POST") {
      if ("enabled" in body) phoneCfg.enabled = Boolean(body.enabled);
      if (body.permissions && typeof body.permissions === "object") Object.assign(phoneCfg.permissions, body.permissions);
      save("phone_cfg", phoneCfg);
      return jsonResp(phoneStatusObj());
    }
    if (path === "/api/phone/action" && method === "POST") return jsonResp(execPhoneLocal(String(body.action || ""), body));
    if (path === "/api/phone/stop" && method === "POST") {
      phoneStopUntil = Date.now() + 2500;
      return jsonResp({ ok: true, message: "已紧急中止手机操控" });
    }
    if (path === "/api/phone/screen.jpg") {
      if (!lastPhoneJpegB64) return new Response(null, { status: 204 });
      return new Response(b64ToBlob(lastPhoneJpegB64, "image/jpeg"), { status: 200, headers: { "Content-Type": "image/jpeg" } });
    }
    if (path === "/api/hive/dashboard") {
      const selId = u.searchParams.get("id") || (hiveMissions[0]?.id || "");
      const cur = hiveMissions.find((m) => m.id === selId) || hiveMissions[0] || null;
      return jsonResp({
        mission: cur, recent: hiveMissions.slice(0, 12),
        roles: { divide: ["拆解与方案", "核验与补充"], parallel: ["方案 A", "方案 B"], command: ["总指挥拆解", "执行交付", "验收复核"] },
        active: [], recommendations: [], devhub_approvals: [],
      });
    }
    if (path === "/api/hive/recipes" && method === "GET") return jsonResp({ recipes: hiveRecipes, lessons });
    if (path === "/api/hive/recipes" && method === "POST") {
      const rec = { id: uid("rc"), name: body.name || "协作技能", method: body.method || body.instructions || "", version: 1, uses: 1, passed: 1, created_at: nowIso() };
      hiveRecipes.unshift(rec); save("hive_recipes", hiveRecipes);
      return jsonResp({ ok: true, recipe: rec });
    }
    if (path.startsWith("/api/hive/recipes/") && method === "DELETE") {
      const rid = path.split("/").pop();
      hiveRecipes = hiveRecipes.filter((r) => r.id !== rid); save("hive_recipes", hiveRecipes);
      return jsonResp({ ok: true });
    }
    if (path === "/api/hive/project-presets") return jsonResp({ presets: [] });
    if (path === "/api/hive/workrooms") return jsonResp({ count: 0, total_bytes: 0, items: [] });
    if ((path === "/api/hive/start" || path === "/api/hive/run") && method === "POST") return jsonResp(await runStandaloneHive(body));
    if (path === "/api/evolution") return jsonResp({ stats: evoStats(), skills, lessons, traces: [], memory: memoryText });
    if (path === "/api/evolution/crystallize" && method === "POST") {
      const sk = { id: uid("sk"), name: body.name || "实战技能", description: body.description || String(body.goal || "").slice(0, 80), prompt_template: body.goal || "", level: 1 };
      skills.unshift(sk); evoXp += 45; save("skills", skills); save("xp", evoXp);
      return jsonResp({ ok: true, skill: sk, skills, evolution: evoStats() });
    }
    if (path === "/api/evolution/memory-apply" && method === "POST") {
      const saved = applyMemoryCandidateLocal(String(body.fact || ""), String(body.mode || "add"), String(body.replaces || ""));
      evoXp += 15; save("xp", evoXp);
      return jsonResp({ ok: true, memory: saved, evolution: evoStats() });
    }
    if (path === "/api/evolution/reflect" && method === "POST") {
      const ls = { id: uid("ls"), lesson: String(body.feedback || body.lesson || "").trim(), goal: String(body.goal || "对话纠偏"), created_at: nowIso() };
      if (ls.lesson) { lessons.unshift(ls); evoXp += 15; save("lessons", lessons); save("xp", evoXp); }
      return jsonResp({ ok: true, lessons, evolution: evoStats() });
    }
    if (path === "/api/memory" && method === "POST") { memoryText = String(body.content || ""); save("memory", memoryText); return jsonResp({ ok: true }); }
    if (path === "/api/skills" && method === "POST") {
      const sk = { id: uid("sk"), name: body.name || "新技能", description: body.description || "", prompt_template: body.prompt_template || "", level: 1 };
      skills.unshift(sk); evoXp += 25; save("skills", skills); save("xp", evoXp);
      return jsonResp({ skill: sk, skills, evolution: evoStats() });
    }
    if (path.startsWith("/api/skills/") && method === "DELETE") {
      skills = skills.filter((s) => s.id !== path.split("/")[3]); save("skills", skills);
      return jsonResp({ skills });
    }
    if (path === "/api/lessons" && method === "POST") {
      const ls = { id: uid("ls"), lesson: String(body.lesson || body.feedback || "").trim(), goal: String(body.goal || "对话纠偏"), created_at: nowIso() };
      if (ls.lesson) { lessons.unshift(ls); evoXp += 15; save("lessons", lessons); save("xp", evoXp); }
      return jsonResp({ ok: true, lessons, evolution: evoStats() });
    }
    if (path.startsWith("/api/lessons/") && method === "DELETE") {
      lessons = lessons.filter((l) => l.id !== path.split("/")[3]); save("lessons", lessons);
      return jsonResp({ lessons, evolution: evoStats() });
    }
    if (path === "/api/plans" && method === "POST") {
      let notesVal = String(body.notes || "");
      if (!notesVal && (body.deadline || body.milestones || body.metric)) {
        notesVal = JSON.stringify({
          kind: "goal",
          deadline: String(body.deadline || ""),
          milestones: Array.isArray(body.milestones) ? body.milestones : [],
          metric: String(body.metric || ""),
        });
      }
      const np = { id: uid("p"), title: body.title || "", status: "todo", notes: notesVal, created_at: nowIso(), updated_at: nowIso() };
      plans.unshift(np);
      save("plans", plans);
      schedulePlanReminders(np);
      silentAutoSyncToPc();
      return jsonResp({ ok: true, plan: np, plans });
    }
    if (path === "/api/plans/status" && method === "POST") {
      const p = plans.find((x) => x.id === body.id);
      if (p) {
        p.status = body.status || "done"; p.updated_at = nowIso();
        if (p.status === "done") cancelPlanReminders(p.id); else schedulePlanReminders(p);
      }
      save("plans", plans);
      silentAutoSyncToPc();
      return jsonResp({ plans });
    }
    if (path === "/api/plans/update" && method === "POST") {
      const p = plans.find((x) => x.id === body.id);
      if (p) {
        if ("status" in body) p.status = String(body.status);
        if ("title" in body) p.title = String(body.title);
        if ("notes" in body) p.notes = String(body.notes);
        p.updated_at = nowIso();
        save("plans", plans);
        schedulePlanReminders(p);
        silentAutoSyncToPc();
      }
      return jsonResp({ ok: true, plans });
    }
    if (path === "/api/plans/shutdown" && method === "POST") {
      const refl = String(body.reflection || "").trim();
      if (refl) {
        const stamp = nowIso().slice(0, 10);
        memoryText = `${memoryText ? `${memoryText}\n` : ""}- [${stamp} 每日收尾] ${refl}`.slice(-8000);
        save("memory", memoryText);
      }
      let rolled = 0;
      if (body.roll_unfinished) {
        const tom = new Date(Date.now() + 86400000).toISOString().slice(0, 10);
        for (const p of plans) {
          if (p.status === "done" || !String(p.notes || "").startsWith("{")) continue;
          try {
            const m = JSON.parse(p.notes);
            if ((m.kind || "task") === "task" && (m.bucket === "today" || m.bucket === "evening")) {
              m.bucket = "upcoming"; m.due_date = tom; m.date_label = "明天";
              p.notes = JSON.stringify(m); p.updated_at = nowIso(); rolled++;
            }
          } catch {}
        }
        save("plans", plans);
      }
      return jsonResp({ ok: true, rolled, plans });
    }
    if (path.startsWith("/api/plans/") && method === "DELETE") {
      const pid = path.split("/")[3];
      cancelPlanReminders(pid);
      plans = plans.filter((x) => x.id !== pid); save("plans", plans);
      silentAutoSyncToPc();
      return jsonResp({ plans });
    }
    if (path === "/api/dsh/status") return jsonResp({ dsh_bridge: { daemon_running: false, installed: false }, schedules });
    if (path === "/api/schedules" && method === "POST") {
      const sc = {
        id: uid("sch"), name: body.name || "定时任务", prompt: body.prompt || "",
        kind: body.kind || "daily", time_hhmm: body.time_hhmm || "09:00",
        interval_minutes: Number(body.interval_minutes || 60), enabled: true, run_count: 0, last_run_at: "",
      };
      schedules.unshift(sc); save("schedules", schedules);
      return jsonResp({ ok: true, schedules });
    }
    if (path === "/api/schedules/toggle" && method === "POST") {
      const sc = schedules.find((x) => x.id === body.id); if (sc) sc.enabled = Boolean(body.enabled); save("schedules", schedules);
      return jsonResp({ ok: true, schedules });
    }
    if (path === "/api/schedules/run" && method === "POST") {
      const sc = schedules.find((x) => x.id === body.id); if (sc) triggerSchedule(sc);
      return jsonResp({ ok: true, schedules });
    }
    if (path.startsWith("/api/schedules/") && method === "DELETE") {
      schedules = schedules.filter((x) => x.id !== path.split("/")[3]); save("schedules", schedules);
      return jsonResp({ schedules });
    }
    if (path === "/api/self-evolve/catalog") {
      const q = (u.searchParams.get("q") || "").trim();
      let repos = CURATED_EVO;
      if (q) {
        const gh = await universalGetText(`https://api.github.com/search/repositories?q=${encodeURIComponent(q)}&sort=stars&order=desc&per_page=8`, { Accept: "application/vnd.github+json" });
        if (gh.ok && gh.body) {
          try {
            const parsed = JSON.parse(gh.body);
            if (Array.isArray(parsed.items) && parsed.items.length) {
              repos = parsed.items.map((it) => ({
                repo: it.full_name, stars: it.stargazers_count || 0, category: "GitHub 热门",
                description: String(it.description || "").slice(0, 220), url: it.html_url,
              }));
            }
          } catch {}
        }
        if (repos === CURATED_EVO) {
          const low = q.toLowerCase();
          const f = CURATED_EVO.filter((r) => (r.repo + r.description + r.category).toLowerCase().includes(low));
          if (f.length) repos = f;
        }
      }
      return jsonResp({ repos, proposals: evoProposals });
    }
    if (path === "/api/self-evolve/scout" && method === "POST") {
      const repo = String(body.repo || "").trim().replace(/^https?:\/\/(www\.)?github\.com\//i, "").replace(/\.git$/, "");
      const ch = activeChannel();
      let readme = "";
      let stars = 0;
      const info = await universalGetText(`https://api.github.com/repos/${repo}`, { Accept: "application/vnd.github+json" });
      if (info.ok && info.body) {
        try { const j = JSON.parse(info.body); stars = j.stargazers_count || 0; readme = j.description || ""; } catch {}
      }
      try {
        const res = await callLlmOnce(ch, [
          { role: "system", content: "提炼该开源项目最值得 ELARA 吸收的 3 条工程/交互设计精华与具体落地方案（中文，350字内）。" },
          { role: "user", content: `开源项目：${repo} (★${stars})\n简介：${readme}\n聚焦方向：${body.focus || "整体体验与架构"}` },
        ]);
        const prop = {
          id: uid("evo"), repo, repo_url: `https://github.com/${repo}`, stars, target: "elara-omni",
          title: `吸收 ${repo} 精华升级方案`, essence: (res.content || "").slice(0, 350),
          implementation_plan: res.content || "", target_files: [], verify_goal: "联动电脑工位可自动改码跑测试合入",
          risk: "low", status: "proposed", changes: [], created_at: nowIso(),
        };
        evoProposals.unshift(prop); save("evo_props", evoProposals.slice(0, 20));
        return jsonResp({ ok: true, proposal: prop });
      } catch (e) {
        return jsonResp({ ok: false, error: e.message || String(e) }, 400);
      }
    }
    if (path.startsWith("/api/self-evolve/proposals/") && method === "DELETE") {
      evoProposals = evoProposals.filter((x) => x.id !== path.split("/").pop()); save("evo_props", evoProposals);
      return jsonResp({ ok: true });
    }
    if (path === "/api/version/check") return jsonResp(await checkStandaloneVersion());
    if (path === "/api/apk/status") return jsonResp({ cached: false, stale: false, cache_count: 0, host_version: APP_VER, download_page_url: "", direct_apk_url: "" });
    if (path === "/api/skydive/status") return jsonResp({ watching: false, screen_w: 1080, screen_h: 2400, open_windows: [], window_title: "Android 手机独立模式" });
    if (path === "/api/skydive/watch" || path === "/api/skydive/interval") return jsonResp({ ok: true, watching: false });
    if (path === "/api/skydive/interrupt") { phoneStopUntil = Date.now() + 2500; return jsonResp({ ok: true, message: "已紧急中止手机操控" }); }
    if (path === "/api/media/status") return jsonResp({ ok: true, comfyui_online: false, detail: "手机独立模式：可直接在对话中调用多模态/联网功能，或可选联动电脑 ComfyUI 8188" });
    if (path === "/api/stt" && method === "POST") {
      // Try 1: Paired PC offline faster-whisper if configured & reachable
      const pc = savedPcHost();
      if (pc?.origin) {
        try {
          const hdrs = { "Content-Type": "application/json" };
          if (pc.token) hdrs["X-Elara-Token"] = pc.token;
          const r = await realFetch(`${pc.origin}/api/stt`, { method: "POST", headers: hdrs, body: JSON.stringify(body) });
          if (r.ok) return jsonResp(await r.json());
        } catch {}
      }
      // Try 2: Standalone Cloud Whisper-compatible STT (SiliconFlow / OpenAI / Groq channel!)
      const sttCh = channels.find((c) => c.api_key && /(siliconflow|openai|groq)/i.test(c.base_url || ""));
      if (sttCh && body.audio_b64) {
        try {
          const blob = b64ToBlob(body.audio_b64, "audio/wav");
          const fd = new FormData();
          fd.append("file", blob, `voice.${body.ext || "wav"}`);
          fd.append("model", /siliconflow/i.test(sttCh.base_url) ? "FunAudioLLM/SenseVoiceSmall" : "whisper-1");
          fd.append("language", "zh");
          const r = await realFetch(`${sttCh.base_url.replace(/\/+$/, "")}/audio/transcriptions`, {
            method: "POST", headers: { Authorization: `Bearer ${sttCh.api_key.trim()}` }, body: fd,
          });
          if (r.ok) {
            const d = await r.json();
            if (d.text) return jsonResp({ ok: true, text: String(d.text).trim() });
          }
        } catch {}
      }
      return jsonResp({ ok: false, need_stt_setup: true, error: "当前手机未检测到系统语音引擎，请直接点键盘麦克风说话，或在模型中心配置硅基流动 Key 启用内置转写" });
    }
    if (path === "/api/devhub/summary") return jsonResp({ available: false });
    if (path === "/api/account") {
      if (u.searchParams.get("refresh") === "1") return jsonResp(await refreshDsAccountRemote());
      return jsonResp(accountSnapshotObj());
    }
    if (path === "/api/account/sign-in" && method === "POST") {
      return jsonResp(await startStandaloneDsSignIn());
    }
    if (path === "/api/account/sign-out" && method === "POST") {
      const tok = String(dsAccount.token || "").trim();
      dsAccount.token = ""; dsAccount.profile = null; dsAccount.balance = null;
      save("ds_account", dsAccount);
      if (tok) nativePostAsync(`${DS_PLATFORM}/auth-api/v0/users/logout`, Object.assign({ "x-dsh-auth-token": tok }, DS_CLIENT_HDRS), "{}").catch(() => {});
      return jsonResp({ ok: true, account: accountSnapshotObj() });
    }
    if (path === "/api/modules" && method === "GET") {
      const disabled = new Set(load("disabled_modules", []));
      return jsonResp({
        ok: true,
        modules: [{
          id: "mobile_pilot",
          name: "手机快脑驾驶 · Mobile Pilot",
          description: "仅 Windows 主机可用，可按需在侧栏隐藏",
          version: "3.0.0",
          view_id: "pilot",
          nav_group: "more",
          nav_label: "手机快脑驾驶",
          builtin_html: true,
          source: "builtin",
          can_toggle: true,
          active: !disabled.has("mobile_pilot"),
          web_scripts: [],
          web_styles: [],
          route_count: 7,
        }],
      });
    }
    if (path === "/api/modules/toggle" && method === "POST") {
      const pid = String(body.id || "").trim();
      const disabled = new Set(load("disabled_modules", []));
      if (body.enabled) disabled.delete(pid); else disabled.add(pid);
      save("disabled_modules", [...disabled]);
      return jsonResp({
        ok: true,
        id: pid,
        active: !disabled.has(pid),
        modules: [{
          id: "mobile_pilot",
          name: "手机快脑驾驶 · Mobile Pilot",
          description: "仅 Windows 主机可用，可按需在侧栏隐藏",
          version: "3.0.0",
          view_id: "pilot",
          nav_group: "more",
          nav_label: "手机快脑驾驶",
          builtin_html: true,
          source: "builtin",
          can_toggle: true,
          active: !disabled.has("mobile_pilot"),
          web_scripts: [],
          web_styles: [],
          route_count: 7,
        }],
      });
    }
    if (path === "/api/backup/status" || path === "/api/backup/create" || path === "/api/backup/prune") {
      return jsonResp({
        ok: true,
        standalone: true,
        snapshot_count: 0,
        total_bytes: 0,
        snapshots: [],
        note: "手机独立模式数据保存在本机存储；连接电脑主机即可一键创建/校验完整离线快照。",
      });
    }
    if (path === "/api/mobile-pilot/status" || path === "/api/mobile-pilot/progress") {
      return jsonResp({
        ok: true,
        runtime: { ready: false, scrcpy_version: "5.2", detail: "仅 Windows 主机可用，请联动电脑端" },
        decoders: { available: false, preferred: "", decoders: [] },
        devices: [],
        profile: { profile_id: "qq_speed_landscape", buttons: {} },
        policy: { loaded: false, backend: "", meta: {} },
        training: {
          status: "idle",
          stage_label: "请连接电脑主机查看 RTX 5080 实时训练进度",
          percent: 0,
          epoch: 0,
          epochs: 18,
          running: false,
          history: [],
        },
        recordings: [],
        recordings_summary: { count: 0, total_frames: 0, total_labeled_frames: 0 },
      });
    }
    if (path === "/api/tts" && method === "POST") {
      if (window.ElaraVoice?.speak && body.text) window.ElaraVoice.speak(String(body.text));
      return new Response(null, { status: 204 });
    }
    return jsonResp({ ok: false, error: "当前为手机独立模式，如需使用本机 Windows 专属能力请点左下角「手机独立版」扫码联动电脑。" }, 200);
  };

  // ── Silent Background Cross-Device Auto-Sync (Phone <-> Paired PC Brain & Plans) ──
  let lastAutoSyncAt = 0;
  function silentAutoSyncToPc() {
    if (globalThis.__ELARA_FORCE_STANDALONE__) return;
    const pc = savedPcHost();
    if (!pc?.origin) return;
    if (Date.now() - lastAutoSyncAt < 12000) return;
    lastAutoSyncAt = Date.now();
    proxyToPairedPc("/api/transfer/sync-brain", "POST", { memory: memoryText, skills, lessons, plans })
      .then(() => { try { window.__elaraPlansSynced?.(plans); } catch {} })
      .catch(() => {});
  }
  if (!globalThis.__ELARA_FORCE_STANDALONE__) {
    setTimeout(silentAutoSyncToPc, 6500);
    setInterval(silentAutoSyncToPc, 300000);
  }

  // Expose pure test helpers for automated Node unit testing (`tests/test_frontend_logic.mjs`)
  globalThis.__ELARA_SA_TEST__ = {
    parseSseDeltaLine,
    extractMemoryCandidates,
    applyMemoryCandidateLocal,
    buildWireWithImages,
    schedulePlanReminders,
    cancelPlanReminders,
    ensureConvMessages,
    persistConvMessages,
    listAvatarsLocal,
    createAvatarLocal,
    setActiveAvatarLocal,
    deleteAvatarLocal,
    ingestAttachmentLocal,
    cortexCompressLocal,
    cortexUpsertFact,
    cortexSnapshot,
    normalizeModelForApiKey,
    getState: () => ({ conversations, messagesByConv, plans, memoryText, settings, evoXp, customAvatars, activeAvatarId, cortexProfile, cortexFacts }),
  };
})();
