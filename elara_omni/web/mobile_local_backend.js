// Standalone In-App Virtual Backend for ELARA Omni Android APK.
// Activates ONLY when running standalone inside Capacitor (localhost + ElaraSystemBars)
// so the phone runs the EXACT SAME 100% full Mist-Glass workbench UI even without a PC!
(function () {
  const IS_STANDALONE =
    (location.hostname === "localhost" || location.hostname === "127.0.0.1") &&
    !location.port &&
    Boolean(window.ElaraSystemBars);

  window.__ELARA_STANDALONE__ = IS_STANDALONE;
  if (!IS_STANDALONE) return;

  const APP_VER = "0.15.0";
  const FALLBACK_OTA = "https://github.com/AetherMiles/elara-omni/releases/latest/download/latest.json";
  const RISK_WORDS = ["支付密码", "确认付款", "立即支付", "转账确认", "银行卡密码", "恢复出厂", "格式化手机", "确认卸载"];
  const realFetch = window.fetch.bind(window);
  const RealEventSource = window.EventSource;

  const load = (k, def) => {
    try { return JSON.parse(localStorage.getItem(`elara_sa_${k}`) || "null") ?? def; }
    catch { return def; }
  };
  const save = (k, v) => localStorage.setItem(`elara_sa_${k}`, JSON.stringify(v));
  const nowIso = () => new Date().toISOString().slice(0, 19);
  const uid = (p) => `${p}_${Math.random().toString(36).slice(2, 10)}`;

  // ── Persistent On-Phone State ──
  const CHANNEL_PRESETS = {
    deepseek_flash: { name: "DeepSeek 官方 API", kind: "openai_compat", base_url: "https://api.deepseek.com/v1", model: "deepseek-chat" },
    deepseek_reasoner: { name: "DeepSeek Reasoner", kind: "openai_compat", base_url: "https://api.deepseek.com/v1", model: "deepseek-reasoner" },
    siliconflow: { name: "硅基流动（国内直连）", kind: "openai_compat", base_url: "https://api.siliconflow.cn/v1", model: "Qwen/Qwen2.5-72B-Instruct" },
    anthropic_claude: { name: "Claude 官方 API", kind: "anthropic", base_url: "https://api.anthropic.com", model: "claude-sonnet-4-20250514" },
    openai_gpt4o: { name: "OpenAI / 中转站", kind: "openai_compat", base_url: "https://api.openai.com/v1", model: "gpt-4o-mini" },
  };

  let channels = load("channels", [
    {
      id: "deepseek_flash", name: "DeepSeek 官方 API", kind: "openai_compat",
      base_url: "https://api.deepseek.com/v1", model: "deepseek-chat",
      api_key: "", proxy_url: "", supports_vision: false,
    },
    {
      id: "siliconflow", name: "硅基流动（国内直连）", kind: "openai_compat",
      base_url: "https://api.siliconflow.cn/v1", model: "Qwen/Qwen2.5-72B-Instruct",
      api_key: "", proxy_url: "", supports_vision: false,
    },
  ]);
  let activeChId = load("active_ch", channels[0]?.id || "deepseek_flash");
  let settings = Object.assign({
    theme: "mist_blue",
    thinking_effort: "medium",
    plan_mode: false,
    permission_mode: "confirm_writes",
    agent_preset: "standard",
    default_agent: "elara",
    default_workspace: "Android 本机空间",
    computer_control_enabled: false,
    web_search_enabled: true,
    collapse_process_on_done: true,
    billing_route: "api_key",
    ota_manifest_url: FALLBACK_OTA,
    idle_reclaim_minutes: 15,
    max_concurrent_agents: 2,
    pairing_token: "standalone",
  }, load("settings", {}));

  let conversations = load("convs", []);
  let messagesByConv = load("msgs", {});
  let plans = load("plans", []);
  let skills = load("skills", [
    { id: "sk_phone_open", name: "快速操控手机应用", description: "打开手机本机应用并读取当前屏幕操作", prompt_template: "帮我打开手机上的 ", level: 1 },
  ]);
  let lessons = load("lessons", []);
  let memoryText = load("memory", "");
  let evoXp = load("xp", 10);
  let hiveMissions = load("hives", []);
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

  // Intercept EventSource for /api/stream
  window.EventSource = function (url) {
    const u = String(url || "");
    if (!u.startsWith("/api/stream")) return new RealEventSource(url);
    const parsed = new URL(u, location.origin);
    const cid = parsed.searchParams.get("conv_id") || "__global__";
    const es = {
      url: u,
      readyState: 1,
      onmessage: null,
      onerror: null,
      close() {
        this.readyState = 2;
        sseListeners.get(cid)?.delete(dispatch);
      },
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
    if (Date.now() < phoneStopUntil) {
      return { ok: false, message: "刚刚触发了手机操控急停，请稍后再试。" };
    }
    if (!window.ElaraPhone?.executeActionJson) {
      return { ok: false, message: "当前环境缺少原生 Android 手机操控桥。" };
    }
    if (!phoneCfg.enabled && action !== "list_apps") {
      return { ok: false, message: "请在 Skydive「📱 操控手机」打开总开关。" };
    }
    const permMap = {
      tap: "tap", long_press: "tap", global_key: "tap",
      swipe: "swipe", input_text: "text",
      list_apps: "apps", launch_app: "apps", screenshot: "screenshot",
    };
    const pk = permMap[action] || (action === "ui_tree" && params.with_screenshot ? "screenshot" : "");
    if (pk && !phoneCfg.permissions[pk]) {
      return { ok: false, message: `已关闭「${pk}」手机操控权限。` };
    }
    const riskTxt = `${params.text || ""} ${params.reason || ""}`;
    for (const kw of RISK_WORDS) {
      if (riskTxt.includes(kw)) {
        return { ok: false, message: `安全护栏拦截敏感操作（${kw}），请本人手动完成。` };
      }
    }
    try {
      const payload = Object.assign({}, params, { action });
      const res = JSON.parse(window.ElaraPhone.executeActionJson(JSON.stringify(payload)));
      if (res.jpeg_b64) lastPhoneJpegB64 = res.jpeg_b64;
      return res;
    } catch (e) {
      return { ok: false, message: `手机操控执行失败：${e.message || e}` };
    }
  }

  function buildAgentsList() {
    const hasKey = channels.some((c) => String(c.api_key || "").trim());
    return [
      {
        id: "elara", name: "ELARA Omni", group: "primary", builtin: true,
        installed: true, version: APP_VER, subtitle: "手机独立大脑 · 自主操控本机 · 技能进化",
        auth: {
          authenticated: hasKey, method: hasKey ? "api_key" : "none",
          label: hasKey ? "已配 API Key" : "请先配置 API Key",
          account_label: "连接电脑使用 DeepSeek 账号额度",
          account_sub: "联动电脑主机即可免 Key 用官方账号额度与本地免费模型",
          key_kind: "openai_compat", default_url: "https://api.deepseek.com/v1",
          default_model: "deepseek-chat", login_cmd: "",
        },
      },
      {
        id: "dsh", name: "DSH", group: "primary", builtin: false, installed: false,
        version: "", subtitle: "需联动电脑主机使用（点击底部本机卡片扫码直连）",
        auth: { authenticated: false, method: "none", label: "需联动电脑" },
      },
      {
        id: "claude", name: "Claude Agent", group: "primary", builtin: false, installed: false,
        version: "", subtitle: "需联动电脑主机，或在 API 与模型页配置 Claude Key",
        auth: { authenticated: false, method: "none", label: "需联动电脑" },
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

  const PHONE_TOOLS = [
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
        description: "读取手机当前界面的控件树与中心坐标(cx, cy)。",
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
        description: "在手机输入框填入文本(input_text)或按系统键(global_key: back/home/recents/notifications)。",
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
        name: "memory_remember",
        description: "记录用户长期偏好或重要事实到手机本地长期记忆。",
        parameters: { type: "object", properties: { fact: { type: "string" } }, required: ["fact"] },
      },
    },
  ];

  function runLocalTool(name, args) {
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
    if (name === "phone_tap_swipe") {
      return execPhoneLocal(args.action || "tap", args).message || "已执行";
    }
    if (name === "phone_input_key") {
      return execPhoneLocal(args.action || "global_key", args).message || "已执行";
    }
    return `未知工具：${name}`;
  }

  async function callLlmOnce(ch, msgs, { tools, signal, onText, onReason } = {}) {
    const key = String(ch.api_key || "").trim();
    if (!key) throw new Error("尚未配置 API Key，请前往「API 与模型」填入 DeepSeek / 硅基流动 / OpenAI Key，或点左下角「本机」联动电脑工作台。");
    if (ch.kind === "anthropic") {
      const url = `${(ch.base_url || "https://api.anthropic.com").replace(/\/+$/, "")}/v1/messages`;
      const sys = msgs.find((m) => m.role === "system")?.content || "";
      const rest = msgs.filter((m) => m.role !== "system").map((m) => ({ role: m.role === "assistant" ? "assistant" : "user", content: String(m.content || "") }));
      const r = await realFetch(url, {
        method: "POST", signal,
        headers: { "Content-Type": "application/json", "x-api-key": key, "anthropic-version": "2023-06-01" },
        body: JSON.stringify({ model: ch.model || "claude-sonnet-4-20250514", max_tokens: 2048, system: sys, messages: rest }),
      });
      const d = await r.json();
      if (!r.ok || d.error) throw new Error(d.error?.message || `HTTP ${r.status}`);
      const txt = (d.content || []).map((b) => b.text || "").join("");
      if (txt && onText) onText(txt);
      return { content: txt, tool_calls: [] };
    }
    const url = `${(ch.base_url || "https://api.deepseek.com/v1").replace(/\/+$/, "")}/chat/completions`;
    const body = { model: ch.model || "deepseek-chat", messages: msgs, temperature: 0.45, stream: Boolean(onText) };
    if (tools && tools.length) body.tools = tools;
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
      for (const ln of lines) {
        const s = ln.trim();
        if (!s.startsWith("data:")) continue;
        const payload = s.slice(5).trim();
        if (!payload || payload === "[DONE]") continue;
        try {
          const chunk = JSON.parse(payload);
          const delta = chunk.choices?.[0]?.delta || {};
          if (delta.reasoning_content && onReason) onReason(delta.reasoning_content);
          if (delta.content) { fullText += delta.content; onText(delta.content); }
          for (const tc of (delta.tool_calls || [])) {
            const idx = tc.index ?? 0;
            if (!tcMap.has(idx)) tcMap.set(idx, { id: tc.id || uid("tc"), type: "function", function: { name: "", arguments: "" } });
            const cur = tcMap.get(idx);
            if (tc.id) cur.id = tc.id;
            if (tc.function?.name) cur.function.name += tc.function.name;
            if (tc.function?.arguments) cur.function.arguments += tc.function.arguments;
          }
        } catch {}
      }
    }
    return { content: fullText, tool_calls: Array.from(tcMap.values()) };
  }

  async function runStandaloneChat(convId, userText) {
    const conv = conversations.find((c) => c.id === convId);
    if (!conv) return;
    if (conv.title === "新对话" && userText) conv.title = userText.slice(0, 26);
    conv.status = "running";
    conv.updated_at = nowIso();
    const list = messagesByConv[convId] || (messagesByConv[convId] = []);
    list.push({ id: uid("m"), role: "user", content: userText, steps: [], created_at: nowIso() });
    save("convs", conversations); save("msgs", messagesByConv);

    const ctrl = new AbortController();
    runningAborts.set(convId, ctrl);
    const ch = activeChannel();
    const steps = [];
    const t0 = Date.now();
    const memNote = memoryText ? `\n用户长期记忆：\n${memoryText}` : "";
    const wire = [
      {
        role: "system",
        content: `你是 ELARA Omni（独立手机端全能 AI 助手）。日常问答请流畅清晰回复；需要操控用户自己的手机（打开应用、读屏、点击、滑动、输入、返回主页）时直接调用 phone_* 工具。${memNote}`,
      },
      ...list.slice(-14).map((m) => ({ role: m.role, content: m.content })),
    ];

    let finalContent = "";
    try {
      for (let round = 0; round < 6; round++) {
        let roundText = "";
        const res = await callLlmOnce(ch, wire, {
          tools: window.ElaraPhone ? PHONE_TOOLS : [],
          signal: ctrl.signal,
          onText: (d) => { roundText += d; emitSse(convId, { type: "text_delta", delta: d }); },
          onReason: (d) => emitSse(convId, { type: "reasoning_delta", delta: d }),
        });
        if (!res.tool_calls || !res.tool_calls.length) {
          finalContent = res.content || roundText || "已完成。";
          break;
        }
        wire.push({ role: "assistant", content: res.content || "", tool_calls: res.tool_calls });
        for (const tc of res.tool_calls) {
          const fname = tc.function?.name || "";
          let fargs = {};
          try { fargs = JSON.parse(tc.function?.arguments || "{}"); } catch {}
          emitSse(convId, { type: "step_start", badge: `📱 ${fname}` });
          const out = runLocalTool(fname, fargs);
          const st = { tool: fname, badge: `📱 ${fname}`, ok: !String(out).includes("失败") && !String(out).includes("未开启"), output: String(out).slice(0, 300) };
          steps.push(st);
          emitSse(convId, { type: "step_done", step: st });
          wire.push({ role: "tool", tool_call_id: tc.id, content: String(out).slice(0, 4000) });
        }
      }
      evoXp += 10; save("xp", evoXp);
      const msg = {
        id: uid("m"), role: "assistant", content: finalContent, steps,
        meta: { elapsed_ms: Date.now() - t0 }, created_at: nowIso(),
      };
      list.push(msg);
      conv.status = "idle"; conv.updated_at = nowIso();
      save("convs", conversations); save("msgs", messagesByConv);
      emitSse(convId, { type: "done", message: msg });
    } catch (err) {
      const errTxt = ctrl.signal.aborted ? "已中止本次对话。" : `错误：${err.message || err}`;
      const msg = { id: uid("m"), role: "assistant", content: errTxt, steps, created_at: nowIso() };
      list.push(msg);
      conv.status = "idle"; conv.updated_at = nowIso();
      save("convs", conversations); save("msgs", messagesByConv);
      emitSse(convId, { type: "error", message: msg });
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
          { role: "system", content: "汇总两位蜂巢成员的结论，输出清晰最终交付。" },
          { role: "user", content: mission.members.map((m) => `【${m.role}】\n${m.output}`).join("\n\n") },
        ]);
        mission.synthesis = merged.content || "";
        mission.status = "done";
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

  function jsonResp(obj, status = 200) {
    return new Response(JSON.stringify(obj), {
      status,
      headers: { "Content-Type": "application/json; charset=utf-8" },
    });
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

  async function checkStandaloneVersion() {
    const savedHosts = (() => { try { return JSON.parse(localStorage.getItem("elara_hosts") || "[]"); } catch { return []; } })();
    if (savedHosts[0]?.origin) {
      try {
        const hdrs = savedHosts[0].token ? { "X-Elara-Token": savedHosts[0].token } : {};
        const r = await realFetch(`${savedHosts[0].origin}/api/version/check`, { headers: hdrs, cache: "no-store" });
        if (r.ok) {
          const d = await r.json();
          const latest = d.latest_version || APP_VER;
          return {
            current_version: APP_VER, latest_version: latest,
            has_update: verGreater(latest, APP_VER),
            apk_url: d.lan_apk_url || d.apk_url || "",
            lan_apk_url: d.lan_apk_url || "",
            notes: d.notes || "",
          };
        }
      } catch {}
    }
    try {
      const r = await realFetch(settings.ota_manifest_url || FALLBACK_OTA, { cache: "no-store" });
      if (r.ok) {
        const d = await r.json();
        const latest = d.version || APP_VER;
        return {
          current_version: APP_VER, latest_version: latest,
          has_update: verGreater(latest, APP_VER),
          apk_url: d.apk_url || "", notes: d.notes || "",
        };
      }
    } catch {}
    return { current_version: APP_VER, latest_version: APP_VER, has_update: false, apk_url: "", notes: "" };
  }

  const CURATED_EVO = [
    { repo: "emilkowalski/sonner", category: "前端质感", description: "丝滑弹簧轻提示、堆叠交互与微动效时长曲线", url: "https://github.com/emilkowalski/sonner" },
    { repo: "shadcn-ui/ui", category: "前端质感", description: "高一致性组件层级与无障碍规范", url: "https://github.com/shadcn-ui/ui" },
    { repo: "floating-ui/floating-ui", category: "前端质感", description: "悬浮弹层防溢出定位引擎", url: "https://github.com/floating-ui/floating-ui" },
    { repo: "anthropics/claude-code", category: "Agent 架构", description: "有界工具循环、精准 diff 编辑与测试验证闭环", url: "https://github.com/anthropics/claude-code" },
    { repo: "openai/codex", category: "Agent 架构", description: "隔离工作区执行与人工确认合并工作流", url: "https://github.com/openai/codex" },
    { repo: "browser-use/browser-use", category: "手机与屏幕操控", description: "视觉标注与结构化节点树混合定位", url: "https://github.com/browser-use/browser-use" },
  ];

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

    if (path === "/api/health") {
      return jsonResp({ ok: true, version: APP_VER, commit: "mobile", dirty: false, standalone: true });
    }
    if (path === "/api/bootstrap") {
      return jsonResp({
        version: APP_VER, channel: "mobile-standalone", commit: "手机独立版", dirty: false, started_at: nowIso(),
        host: {
          standalone: true, lan_ip: "localhost", port: 0,
          lan_url: "手机独立运行（可一键联动电脑）", pair_url: "", pairing_token: "",
          platform: "android", shell_name: "Android 本机",
        },
        settings,
        channels: channels.map(pubChannel),
        active_channel_id: activeChId,
        channel_presets: CHANNEL_PRESETS,
        api_sync: [{ name: "ELARA 手机独立引擎", ok: channels.some((c) => c.api_key), detail: channels.some((c) => c.api_key) ? "已就绪" : "请填写 API Key" }],
        agents: buildAgentsList(),
        conversations,
        evolution: evoStats(),
        skills, lessons, traces: [], memory: memoryText,
        skydive: { watching: false, screen_w: 1080, screen_h: 2400, open_windows: [] },
        phone: phoneStatusObj(),
        plans, tasks: [], plugins: ["android_accessibility", "native_voice", "offline_qr"],
        plugins_overview: [
          { name: "Android 无障碍手机操控", desc: "读屏、点击滑动、输入文字与启动本机应用", enabled: phoneStatusObj().accessibility_enabled },
          { name: "原生语音识别与播报", desc: "系统语音识别 + 离线原生中文朗读", enabled: Boolean(window.ElaraVoice) },
          { name: "离线全机型扫码与局域网发现", desc: "支持随时扫码或自动发现联动电脑主机", enabled: true },
        ],
        devhub: { available: false, active_projects: 0, active_memories: 0, knowledge_topics: 0, studio_runs: 0, pending_approvals: 0 },
        account: { signed_in: false, refreshing: false, balance_text: "独立模式（联动电脑可用 DeepSeek 账号额度）", models: [] },
        dsh_bridge: { daemon_running: false, installed: false },
        schedules: [], tool_count: PHONE_TOOLS.length, mcp_servers: [], pending_approvals: [],
      });
    }
    if (path === "/api/conversations" && method === "GET") {
      const q = (u.searchParams.get("q") || "").trim().toLowerCase();
      const filtered = conversations.filter((c) => !q || (c.title || "").toLowerCase().includes(q));
      return jsonResp({ conversations: filtered });
    }
    if (path === "/api/conversations" && method === "POST") {
      const conv = { id: uid("c"), title: body.title || "新对话", agent_id: body.agent_id || "elara", status: "idle", unread: 0, workspace: "Android 本机", created_at: nowIso(), updated_at: nowIso() };
      conversations.unshift(conv);
      messagesByConv[conv.id] = [];
      save("convs", conversations); save("msgs", messagesByConv);
      return jsonResp({ conversation: conv });
    }
    if (path.startsWith("/api/conversations/") && method === "DELETE") {
      const cid = path.split("/")[3];
      conversations = conversations.filter((c) => c.id !== cid);
      delete messagesByConv[cid];
      save("convs", conversations); save("msgs", messagesByConv);
      return jsonResp({ ok: true });
    }
    if (path.startsWith("/api/conversations/") && path.endsWith("/messages") && method === "GET") {
      const cid = path.split("/")[3];
      const conv = conversations.find((c) => c.id === cid) || null;
      const msgs = messagesByConv[cid] || [];
      return jsonResp({
        conversation: conv, messages: msgs, artifacts: [], pending_approvals: [],
        telemetry: { rounds: Math.floor(msgs.length / 2), elapsed_s: 0, steps: 0, modified_files: 0, tokens_per_sec: 0, context_used: 0, context_max: 128000, context_pct: 1, total_tokens: 0, cache_hit_pct: 0 },
      });
    }
    if (path.startsWith("/api/conversations/") && path.endsWith("/messages") && method === "POST") {
      const cid = path.split("/")[3];
      setTimeout(() => runStandaloneChat(cid, String(body.content || "")), 10);
      return jsonResp({ ok: true });
    }
    if (path.startsWith("/api/conversations/") && path.endsWith("/stop")) {
      const cid = path.split("/")[3];
      runningAborts.get(cid)?.abort();
      return jsonResp({ ok: true });
    }
    if (path.startsWith("/api/conversations/") && path.endsWith("/rename")) {
      const cid = path.split("/")[3];
      const conv = conversations.find((c) => c.id === cid);
      if (conv && body.title) { conv.title = String(body.title); save("convs", conversations); }
      return jsonResp({ ok: true, conversation: conv });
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
    if (path === "/api/channels/activate" && method === "POST") {
      activeChId = body.id || activeChId; save("active_ch", activeChId);
      return jsonResp({ ok: true, active_channel_id: activeChId });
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
    if (path === "/api/agents") return jsonResp({ agents: buildAgentsList(), active_runs: [] });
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
      return jsonResp({ suites: { "files-v1": { title: "文件定位", desc: "需联动电脑执行" } }, members: [], policy_comparison: [], recommendations: [] });
    }
    if (path === "/api/settings" && method === "POST") {
      Object.assign(settings, body); save("settings", settings);
      return jsonResp({ settings });
    }
    if (path === "/api/phone/status") return jsonResp(phoneStatusObj());
    if (path === "/api/phone/heartbeat") return jsonResp(phoneStatusObj());
    if (path === "/api/phone/poll") return jsonResp({ command: null });
    if (path === "/api/phone/config" && method === "POST") {
      if ("enabled" in body) phoneCfg.enabled = Boolean(body.enabled);
      if (body.permissions && typeof body.permissions === "object") Object.assign(phoneCfg.permissions, body.permissions);
      save("phone_cfg", phoneCfg);
      return jsonResp(phoneStatusObj());
    }
    if (path === "/api/phone/action" && method === "POST") {
      return jsonResp(execPhoneLocal(String(body.action || ""), body));
    }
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
        roles: { divide: ["拆解与方案", "核验与补充"], parallel: ["方案 A", "方案 B"], command: ["总指挥", "执行"] },
        active: [], recommendations: [], devhub_approvals: [],
      });
    }
    if (path === "/api/hive/recipes") return jsonResp({ recipes: [], lessons });
    if (path === "/api/hive/project-presets") return jsonResp({ presets: [] });
    if (path === "/api/hive/workrooms") return jsonResp({ count: 0, total_bytes: 0, items: [] });
    if (path === "/api/hive/start" && method === "POST") return jsonResp(await runStandaloneHive(body));
    if (path === "/api/evolution") return jsonResp({ stats: evoStats(), skills, lessons, traces: [], memory: memoryText });
    if (path === "/api/memory" && method === "POST") { memoryText = String(body.content || ""); save("memory", memoryText); return jsonResp({ ok: true }); }
    if (path === "/api/skills" && method === "POST") {
      const sk = { id: uid("sk"), name: body.name || "新技能", description: body.description || "", prompt_template: body.prompt_template || "", level: 1 };
      skills.unshift(sk); evoXp += 25; save("skills", skills); save("xp", evoXp);
      return jsonResp({ skill: sk, skills, evolution: evoStats() });
    }
    if (path === "/api/plans" && method === "POST") {
      plans.unshift({ id: uid("p"), title: body.title || "", status: "todo" }); save("plans", plans);
      return jsonResp({ plans });
    }
    if (path === "/api/plans/status" && method === "POST") {
      const p = plans.find((x) => x.id === body.id); if (p) p.status = body.status || "done"; save("plans", plans);
      return jsonResp({ plans });
    }
    if (path.startsWith("/api/plans/") && method === "DELETE") {
      const pid = path.split("/")[3]; plans = plans.filter((x) => x.id !== pid); save("plans", plans);
      return jsonResp({ plans });
    }
    if (path === "/api/self-evolve/catalog") {
      const q = (u.searchParams.get("q") || "").trim().toLowerCase();
      const repos = q ? CURATED_EVO.filter((r) => (r.repo + r.description + r.category).toLowerCase().includes(q)) : CURATED_EVO;
      return jsonResp({ repos: repos.length ? repos : CURATED_EVO, proposals: evoProposals });
    }
    if (path === "/api/self-evolve/scout" && method === "POST") {
      const repo = String(body.repo || "").trim();
      const ch = activeChannel();
      try {
        const res = await callLlmOnce(ch, [
          { role: "system", content: "简要提炼该开源项目最值得 ELARA 吸收的 3 条工程/交互设计精华（中文，300字内）。" },
          { role: "user", content: `开源项目：${repo}\n聚焦方向：${body.focus || "整体体验与架构"}` },
        ]);
        const prop = {
          id: uid("evo"), repo, repo_url: `https://github.com/${repo}`, target: "elara-omni",
          title: `吸收 ${repo} 精华升级方案`, essence: (res.content || "").slice(0, 350),
          implementation_plan: res.content || "", target_files: [], verify_goal: "联动电脑工位执行代码试改与测试",
          risk: "low", status: "proposed", changes: [], created_at: nowIso(),
        };
        evoProposals.unshift(prop); save("evo_props", evoProposals.slice(0, 20));
        return jsonResp({ ok: true, proposal: prop });
      } catch (e) {
        return jsonResp({ ok: false, error: e.message || String(e) }, 400);
      }
    }
    if (path.startsWith("/api/self-evolve/proposals/") && method === "DELETE") {
      const pid = path.split("/").pop(); evoProposals = evoProposals.filter((x) => x.id !== pid); save("evo_props", evoProposals);
      return jsonResp({ ok: true });
    }
    if (path === "/api/version/check") return jsonResp(await checkStandaloneVersion());
    if (path === "/api/apk/status") return jsonResp({ cached: false, host_version: APP_VER, download_page_url: "", direct_apk_url: "" });
    if (path === "/api/skydive/status") return jsonResp({ watching: false, screen_w: 1080, screen_h: 2400, open_windows: [] });
    if (path === "/api/dsh/status") return jsonResp({ dsh_bridge: { daemon_running: false, installed: false }, schedules: [] });
    if (path === "/api/devhub/summary") return jsonResp({ available: false });
    if (path === "/api/account") return jsonResp({ signed_in: false, refreshing: false, balance_text: "独立模式", models: [] });
    if (path === "/api/tts" && method === "POST") {
      if (window.ElaraVoice?.speak && body.text) window.ElaraVoice.speak(String(body.text));
      return new Response(null, { status: 204 });
    }
    return jsonResp({ ok: false, error: "该功能需联动电脑主机（点左下角「本机」扫码直连）" }, 200);
  };
})();
