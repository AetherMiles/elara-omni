(() => {
  const state = {
    boot: null,
    view: "home",
    viewScrollMap: {},
    viewHistory: [],
    filterStatus: "all",
    filterAgent: "",
    activeConvId: "",
    activeConv: null,
    selectedAgentId: "elara",
    selectedChannelId: "",
    attachScreen: false,
    pendingImages: [],
    pendingAttachments: [],
    voiceHandsFree: false,
    _voiceAwaitingSpeakEnd: false,
    hiveMode: "divide",
    messages: [],
    artifacts: [],
    pendingApprovals: [],
    telemetry: null,
    sse: null,
    sseRetryMs: 1500,
    sseReconnectTimer: null,
    streamText: "",
    streamReasoning: "",
    streamSteps: [],
    streamRaf: 0,
    pinnedToBottom: true,
    _suppressScrollTrack: false,
    lastConvSig: "",
    lastQrToken: "",
    editingChannelId: "",
    skyWatching: false,
    skyTimer: null,
    skyIntervalMs: 1200,
    skyScreenW: 2560,
    skyScreenH: 1600,
    skyTarget: null,
    skyLoadingFrame: false,
    skyListening: false,
    ttsQueue: [],
    ttsBusy: false,
    ttsSpokenCursor: 0,
    recognizer: null,
    ttsAudio: null,
    oauthPoll: null,
    token: new URLSearchParams(location.search).get("token") || localStorage.getItem("elara_token") || "",
  };
  if (state.token) localStorage.setItem("elara_token", state.token);

  const $ = (id) => document.getElementById(id);
  const esc = (s) => String(s || "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
  const isDesktop = () => window.innerWidth >= 960;
  const isWide = () => window.innerWidth >= 1180;
  const isHealthy = (a) => Boolean(a && a.installed && (a.builtin || a.version));

  const EFFORT_LABELS = { off: "关", low: "低", medium: "中", high: "高" };
  const AGENT_COLOR = {
    elara: "ico-indigo", dsh: "ico-blue", workbuddy: "ico-green", qoder: "ico-purple",
    claude: "ico-amber", codex: "ico-purple", opencode: "ico-slate", gemini: "ico-blue", qwen: "ico-indigo",
  };

  const {
    toast, openDialog, renderMd, enhanceCodeBlocks,
    closePopover, openPopoverMenu, enhanceSelects,
  } = window.createUiPopovers({ $, esc });

  function shortModel(raw) {
    let txt = String(raw || "").trim();
    if (!txt) return "Model";
    if (txt.includes("/")) txt = txt.split("/").pop();
    txt = txt.replace(/^deepseek[-_ ]?/i, "");
    if (!txt) return raw;
    if (txt.toLowerCase() === "flash") return "V4.1 Flash";
    return txt.replace(/_/g, "-").split("-").filter(Boolean)
      .map((w) => (w.length === 1 ? w.toUpperCase() : w[0].toUpperCase() + w.slice(1))).join(" ");
  }

  function fmtTime(iso) {
    if (!iso) return "";
    const s = String(iso).replace("T", " ");
    const today = new Date().toISOString().slice(0, 10);
    return s.startsWith(today) ? s.slice(11, 16) : s.slice(5, 16);
  }

  function fmtDur(sec) {
    const s = Math.max(0, Math.round(Number(sec || 0)));
    return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
  }

  function fmtTok(n) {
    const v = Number(n || 0);
    if (v >= 1_000_000 && v <= 1_055_000) return "1M";
    if (v > 1_055_000) return `${(v / 1_000_000).toFixed(2).replace(/\.?0+$/, "")}M`;
    if (v === 131_072) return "128K";
    if (v === 262_144) return "256K";
    if (v >= 1000) return `${(v / 1000).toFixed(1).replace(/\.0$/, "")}K`;
    return String(v);
  }

  function stripCtxDup(text) {
    return String(text || "")
      .replace(/(?:1\.05M|1M|128K|200K|256K)\s*上下文(?:\s*[·•|/]\s*)?/gi, "")
      .replace(/^[·•|/\s]+|[·•|/\s]+$/g, "")
      .trim();
  }

  const AGENT_SVG = {
    dsh: '<svg viewBox="0 0 24 24"><path d="M3 14c2-5 6-8 11-7 3 .6 5 2.7 7 5-2 4-6 6-11 6-3 0-5.5-1.3-7-4z"/><circle cx="15" cy="11.5" r="1.2" fill="currentColor"/></svg>',
    workbuddy: '<svg viewBox="0 0 24 24"><rect x="3" y="4" width="18" height="14" rx="3"/><path d="M8 10l2.5 2L8 14M13 14h3"/><path d="M9 21h6"/></svg>',
    qoder: '<svg viewBox="0 0 24 24"><circle cx="11.5" cy="11.5" r="7.5"/><path d="M16.5 16.5L21 21"/><path d="M9 11.5l2 2 3.5-4"/></svg>',
    claude: '<svg viewBox="0 0 24 24"><path d="M12 3v18M3 12h18M5.6 5.6l12.8 12.8M18.4 5.6 5.6 18.4"/></svg>',
    codex: '<svg viewBox="0 0 24 24"><polygon points="12 2 20.5 7 20.5 17 12 22 3.5 17 3.5 7 12 2"/><circle cx="12" cy="12" r="3"/></svg>',
    gemini: '<svg viewBox="0 0 24 24"><path d="M12 2c1 5.5 4.5 9 10 10-5.5 1-9 4.5-10 10-1-5.5-4.5-9-10-10 5.5-1 9-4.5 10-10z"/></svg>',
    qwen: '<svg viewBox="0 0 24 24"><polygon points="12 3 20 8 20 16 12 21 4 16 4 8 12 3"/><path d="M12 8v8M8 12h8"/></svg>',
    opencode: '<svg viewBox="0 0 24 24"><rect x="4" y="4" width="16" height="16" rx="3"/><path d="M9 9h6v6H9z"/></svg>',
  };

  function agentAvatarHtml(a, size = 36) {
    if (a.id === "elara") {
      const curAv = state.boot?.active_avatar;
      const ico = (typeof avatarsHub !== "undefined" && avatarsHub?.iconSrc)
        ? avatarsHub.iconSrc(curAv)
        : (curAv?.icon_url || "/vendor/posters/elara_head.jpg?v=2");
      return `<img src="${esc(ico)}" class="brand-avatar" data-elara-av="1" style="width:${size}px;height:${size}px;object-fit:cover;object-position:center 20%;" alt="ELARA" />`;
    }
    const cls = AGENT_COLOR[a.id] || "ico-slate";
    const svg = AGENT_SVG[a.id];
    if (svg) {
      return `<span class="ico-badge ${cls}" style="width:${size}px;height:${size}px;">${svg}</span>`;
    }
    const ch = (a.name || "A").slice(0, 1).toUpperCase();
    return `<span class="ico-badge ${cls}" style="width:${size}px;height:${size}px;font-weight:800;font-size:${Math.round(size * 0.4)}px;">${esc(ch)}</span>`;
  }

  async function api(path, opts = {}) {
    const headers = Object.assign({ "Content-Type": "application/json" }, opts.headers || {});
    if (state.token) headers["X-Elara-Token"] = state.token;
    const res = await fetch(path, Object.assign({}, opts, { headers }));
    if (res.status === 401) {
      $("auth-modal").classList.remove("hidden");
      throw new Error("Unauthorized");
    }
    return res.json();
  }

  function closeOverlays() {
    $("sidebar").classList.remove("open");
    $("inspector-pane").classList.remove("mobile-open");
    $("drawer-backdrop").classList.add("hidden");
  }

  const ICO_PHONE = '<path d="M22 16.92v3a2 2 0 0 1-2.18 2 19.79 19.79 0 0 1-8.63-3.07 19.5 19.5 0 0 1-6-6 19.79 19.79 0 0 1-3.07-8.67A2 2 0 0 1 4.11 2h3a2 2 0 0 1 2 1.72c.13.96.36 1.9.7 2.81a2 2 0 0 1-.45 2.11L8.09 9.91a16 16 0 0 0 6 6l1.27-1.27a2 2 0 0 1 2.11-.45c.91.34 1.85.57 2.81.7A2 2 0 0 1 22 16.92z"/>';
  const ICO_REFRESH = '<path d="M21 12a9 9 0 1 1-2.64-6.36L21 8"/><path d="M21 3v5h-5"/>';
  const ICO_PLUS = '<path d="M12 5v14M5 12h14"/>';

  function setView(name, opts = {}) {
    const prev = state.view;
    if (prev) {
      const prevScroll = prev === "chat"
        ? $("messages-scroll")
        : $(`view-${prev}`)?.querySelector(".scroll-view");
      if (prevScroll) state.viewScrollMap[prev] = prevScroll.scrollTop;
      if (!opts.isBack && prev !== name) {
        state.viewHistory.push(prev);
        if (state.viewHistory.length > 20) state.viewHistory.shift();
      }
    }
    state.view = name;
    for (const v of ["home", "chat", "bots", "companion", "avatars", "hive", "skydive", "apihub", "agents", "evolve", "features", "settings"]) {
      $(`view-${v}`).classList.toggle("hidden", v !== name);
    }
    document.querySelectorAll(".sb-nav-btn[data-nav]").forEach((b) => {
      b.classList.toggle("active", b.dataset.nav === name);
    });
    if (["chat", "hive", "avatars", "skydive", "agents", "apihub", "evolve"].includes(name)) {
      $("sb-nav-more")?.classList.remove("collapsed");
      $("btn-sb-more-toggle")?.classList.add("expanded");
    }
    const isChat = name === "chat";
    $("btn-back").classList.toggle("hidden", isChat || isDesktop());
    $("btn-model-capsule").classList.toggle("hidden", !isChat);
    $("btn-inspector-toggle").classList.toggle("hidden", !isChat);
    $("inspector-pane").classList.toggle("hidden", !isChat);
    if (isChat) {
      $("top-act-ico").innerHTML = ICO_PHONE;
      $("btn-top-action").title = "发起实时语音通话";
    } else if (name === "hive") {
      $("top-act-ico").innerHTML = ICO_PLUS;
      $("btn-top-action").title = "派发任务";
    } else {
      $("top-act-ico").innerHTML = ICO_REFRESH;
      $("btn-top-action").title = "刷新";
    }
    closeOverlays();
    if (name === "home") station.home();
    if (name === "bots") botsHub?.show?.();
    if (name === "companion") { companionPlanner?.show?.(); renderCortexPanel(); }
    if (name === "avatars") avatarsHub?.show?.(); else avatarsHub?.pause?.();
    if (name === "hive") hive.show(); else hive.pause();
    if (name === "skydive") syncSkydiveStatus();
    if (name === "apihub") renderApiHubPage();
    if (name === "agents") renderAgentsPage(); else capabilityLab.pause();
    if (name === "evolve") selfEvolve.show(); else selfEvolve.pause();
    if (name === "features") { showFeaturesHome(); renderFeaturesHeader(); }
    if (name === "settings") renderSettingsPage();
    if (!isChat) {
      const targetSc = $(`view-${name}`)?.querySelector(".scroll-view");
      if (targetSc) {
        const wantTop = opts.isBack ? (state.viewScrollMap[name] || 0) : 0;
        targetSc.scrollTop = wantTop;
        requestAnimationFrame(() => { targetSc.scrollTop = wantTop; });
      }
    }
  }

  const ROUTE_LABELS = {
    deepseek_account: "账号额度",
    api_key: "API Key",
    local_free: "本地 ¥0",
  };

  function updateRouteUI() {
    const route = state.boot?.settings?.billing_route || "deepseek_account";
    const acc = state.boot?.account || {};
    const bal = acc.balance || {};
    const hasBal = bal.status === "ok" && typeof bal.total === "number";
    document.querySelectorAll("#hub-route-grid .route-card").forEach((el) => {
      el.classList.toggle("active", el.dataset.route === route);
    });
    document.querySelectorAll("#sheet-route-bar .effort-btn").forEach((el) => {
      el.classList.toggle("active", el.dataset.route === route);
    });
    if ($("route-acc-badge")) {
      $("route-acc-badge").textContent = acc.signed_in
        ? (hasBal ? `${bal.symbol || "¥"}${Number(bal.total).toFixed(2)}` : "已登录")
        : "免 API Key";
    }
    if ($("route-acc-desc")) {
      $("route-acc-desc").textContent = acc.signed_in && hasBal
        ? `免 API Key 直连官方平台 · 赠金 ${bal.symbol}${Number(bal.granted || 0).toFixed(2)} + 充值 ${bal.symbol}${Number(bal.topped_up || 0).toFixed(2)}`
        : "直接用官方登录账号额度（优先消耗赠金，余额实时同步）";
    }
  }

  async function setBillingRoute(route) {
    if (!route) return;
    await saveSetting({ billing_route: route });
    updateRouteUI();
    updateEngineBadges();
    const names = {
      deepseek_account: "DeepSeek 官方账号额度（免 API Key）",
      api_key: "自定义 API Key / 中转通道",
      local_free: "本地 Ollama 免费模式（¥0 离线）",
    };
    toast(`已切换至：${names[route] || route}`, "ok");
  }

  function getAgentModelChoice(agent) {
    if (!agent || agent.builtin) return null;
    const list = Array.isArray(agent.models) ? agent.models : [];
    const selId = agent.selected_model || agent.auth?.credentials?.model || "";
    const hit = list.find((m) => m.id === selId) || list[0] || null;
    return hit
      ? { id: hit.id, name: hit.name || shortModel(hit.id), credits: hit.credits || "", free: Boolean(hit.free) }
      : (selId ? { id: selId, name: shortModel(selId), credits: "", free: false } : null);
  }

  function getActiveRuntimeSummary() {
    const s = state.boot?.settings || {};
    const route = s.billing_route || "deepseek_account";
    const a = (state.boot?.agents || []).find((x) => x.id === state.selectedAgentId)
      || { id: "elara", name: "ELARA Omni", builtin: true, auth: { authenticated: true, label: "已就绪" } };
    const chs = state.boot?.channels || [];
    let c = chs.find((x) => x.id === state.selectedChannelId) || chs[0];
    if (route === "local_free") c = chs.find((x) => x.kind === "ollama") || c;
    const acc = state.boot?.account || {};
    const bal = acc.balance || {};
    const balStr = bal.status === "ok" && typeof bal.total === "number"
      ? `${bal.symbol || "¥"}${Number(bal.total).toFixed(2)}`
      : "";
    const isExt = !a.builtin && a.id !== "elara";
    if (isExt) {
      const am = getAgentModelChoice(a);
      const modelName = am ? am.name : "默认模型";
      const credTag = am?.free ? "0x 免费" : (am?.credits ? am.credits : "");
      let billingShort = `${a.name} 自身账号`;
      let billingDetail = `走 ${a.name} 自身登录账号与额度（不消耗 ELARA 的 DeepSeek 余额${balStr ? ` ${balStr}` : ""}）`;
      if (a.id === "workbuddy") {
        billingShort = credTag ? `WorkBuddy 积分 (${credTag})` : "WorkBuddy 自身积分";
        billingDetail = `走 WorkBuddy 腾讯官方账号与积分（${credTag || "按模型倍率"}），当前不走下方 DeepSeek 余额${balStr ? `（${balStr}）` : ""}`;
      } else if (a.id === "dsh") {
        billingShort = balStr ? `DeepSeek 官方账号 ${balStr}` : "DeepSeek 官方账号";
        billingDetail = `与 ELARA 共享同一套 DeepSeek 官方账号额度${balStr ? `（余额 ${balStr}）` : ""}`;
      }
      return {
        agent: a,
        engineId: a.id,
        engineName: a.name,
        modelName,
        isExternal: true,
        usesDeepSeekRoute: a.id === "dsh",
        billingShort,
        billingDetail,
        authOk: Boolean(a.auth?.authenticated),
        authExpired: Boolean(a.auth?.expired),
        authLabel: a.auth?.label || (a.auth?.authenticated ? "已登录" : "未登录"),
      };
    }
    const mName = c ? shortModel(c.model) : "V4.1 Flash";
    const billingShort = route === "local_free"
      ? "本地 Ollama ¥0"
      : (route === "api_key"
        ? `API Key (${c?.name?.split("（")[0] || "自定义"})`
        : (balStr ? `DeepSeek 账号 ${balStr}` : "DeepSeek 官方账号"));
    const billingDetail = route === "local_free"
      ? "纯本机 Ollama 显卡推理，零 API 费用"
      : (route === "api_key"
        ? `通过自定义渠道「${c?.name || "API Key"}」按量计费`
        : `直连 DeepSeek 官方账号额度${balStr ? `（当前余额 ${balStr}）` : ""}`);
    return {
      agent: a,
      engineId: "elara",
      engineName: "ELARA Omni",
      modelName: mName,
      isExternal: false,
      usesDeepSeekRoute: true,
      billingShort,
      billingDetail,
      authOk: Boolean(a.auth?.authenticated !== false),
      authExpired: false,
      authLabel: a.auth?.label || "已就绪",
    };
  }
  window.__elaraActiveSummary = getActiveRuntimeSummary;

  function renderActiveNowCards() {
    const sum = getActiveRuntimeSummary();
    const statusPill = sum.authExpired
      ? '<span class="tag-pill warn">⚠ 登录已过期</span>'
      : (sum.authOk ? '<span class="tag-pill ok">✓ 已就绪</span>' : '<span class="tag-pill warn">尚未登录</span>');
    const htmlFor = (where) => `
      <div class="active-now-left">
        <div class="active-now-eyebrow">${sum.authExpired ? "⚠ 当前引擎认证已过期（需重新登录才可发消息）" : "当前对话正在使用（唯一生效配置）"}</div>
        <div class="active-now-main">
          <span>${esc(sum.engineName)}</span>
          <span style="opacity:.45;">·</span>
          <span>${esc(sum.modelName)}</span>
          ${statusPill}
        </div>
        <div class="active-now-sub">${esc(sum.billingDetail)}</div>
      </div>
      <div class="active-now-acts">
        ${!sum.authOk && sum.isExternal ? `<button type="button" class="act-pill primary" data-an-auth="1">${sum.authExpired ? "🔑 重新登录" : "去登录"}</button>` : ""}
        <button type="button" class="act-pill soft" data-an-pick="1">切换引擎 / 模型</button>
        ${sum.isExternal ? '<button type="button" class="act-pill neutral" data-an-elara="1">切回 ELARA</button>' : ""}
      </div>
    `;
    for (const id of ["hub-active-now", "agents-active-now"]) {
      const box = $(id);
      if (!box) continue;
      box.classList.toggle("is-warn", !sum.authOk);
      box.innerHTML = htmlFor(id);
      box.querySelector("[data-an-pick]")?.addEventListener("click", openModelSheet);
      box.querySelector("[data-an-auth]")?.addEventListener("click", () => {
        if (sum.agent) openAgentAuthSheet(sum.agent);
      });
      box.querySelector("[data-an-elara]")?.addEventListener("click", async () => {
        state.selectedAgentId = "elara";
        await api("/api/settings", { method: "POST", body: JSON.stringify({ default_agent: "elara" }) });
        updateEngineBadges();
        renderActiveNowCards();
        if (state.view === "agents") renderAgentsPage();
        toast("已切回 ELARA Omni（使用 DeepSeek 官方账号 / 自定义渠道）", "ok");
      });
    }
    const dsWrap = $("hub-ds-routes-wrap");
    const dsPill = $("hub-ds-scope-pill");
    if (dsWrap) dsWrap.classList.toggle("route-section-dim", !sum.usesDeepSeekRoute);
    if (dsPill) {
      dsPill.textContent = sum.usesDeepSeekRoute ? "当前正在生效" : `当前由 ${sum.engineName} 计费 · 切回 ELARA 生效`;
      dsPill.className = `tag-pill ${sum.usesDeepSeekRoute ? "ok" : ""}`;
    }
  }
  window.__elaraRenderActiveNow = renderActiveNowCards;

  function updateEngineBadges() {
    const s = state.boot?.settings || {};
    const route = s.billing_route || "deepseek_account";
    const sum = getActiveRuntimeSummary();
    const a = sum.agent;
    const chs = state.boot?.channels || [];
    let c = chs.find((x) => x.id === state.selectedChannelId) || chs[0];
    if (route === "local_free") {
      c = chs.find((x) => x.kind === "ollama") || c;
    }
    const eff = EFFORT_LABELS[s.thinking_effort || "high"] || "高";
    const mName = sum.modelName;
    const rTag = ROUTE_LABELS[route] || "账号额度";
    $("chip-engine-lbl").textContent = a.name;

    if (sum.isExternal) {
      const am = getAgentModelChoice(a);
      const credShort = am?.free ? " · 0x免费" : (am?.credits ? ` · ${am.credits.replace(/\s*积分$/, "")}` : "");
      const warnPrefix = sum.authExpired ? "⚠ " : "";
      $("header-pill-text").textContent = `${warnPrefix}${a.name} · ${mName}${credShort}`;
      if ($("insp-model-val")) $("insp-model-val").textContent = mName;
      if ($("set-cur-model-lbl")) $("set-cur-model-lbl").textContent = `${a.name} · ${mName}`;
    } else {
      $("header-pill-text").textContent = route === "local_free"
        ? `ELARA · ${mName} · 本地 ¥0`
        : `ELARA · ${mName} · ${eff} · ${rTag}`;
      if ($("insp-model-val")) $("insp-model-val").textContent = mName;
      if ($("set-cur-model-lbl")) $("set-cur-model-lbl").textContent = `ELARA · ${mName} (${rTag})`;
    }
    if ($("insp-engine-val")) $("insp-engine-val").textContent = sum.engineName;
    if ($("insp-billing-sub")) $("insp-billing-sub").textContent = sum.billingShort;
    if ($("insp-engine-auth")) {
      $("insp-engine-auth").textContent = sum.authExpired ? "已过期" : (sum.authOk ? "已就绪" : "需登录");
      $("insp-engine-auth").className = `tag-pill ${sum.authOk ? "ok" : "warn"}`;
    }
    if ($("active-ch-tag") && c) $("active-ch-tag").textContent = shortModel(c.model);
    if ($("insp-effort-val")) $("insp-effort-val").textContent = eff;
    if ($("insp-steps-val")) $("insp-steps-val").textContent = `${Number(s.max_tool_steps || 24)} 步`;
    $("btn-toggle-plan").classList.toggle("on", Boolean(s.plan_mode));
    if ($("insp-plan-chk")) $("insp-plan-chk").checked = Boolean(s.plan_mode);
    const permLbl = { confirm_writes: "写前确认", auto_safe: "安全自动", read_only: "仅只读" }[s.permission_mode || "confirm_writes"] || "写前确认";
    if ($("st-route")) $("st-route").textContent = `${sum.billingShort} · ${permLbl}`;
    if ($("st-channel")) $("st-channel").textContent = `当前生效：${sum.engineName} / ${sum.modelName}（${sum.billingShort}）`;
    updateRouteUI();
    renderActiveNowCards();
  }

  function renderAccountUI(acc) {
    const a = acc || state.boot?.account || {};
    const bal = a.balance || {};
    const prof = a.profile || null;
    const hasBal = bal.status === "ok" && typeof bal.total === "number";
    const balStr = hasBal ? `${bal.symbol || "¥"}${Number(bal.total).toFixed(2)}` : "";

    const mini = $("sb-bal-mini");
    if (hasBal) { mini.textContent = balStr; mini.classList.remove("hidden"); }
    else mini.classList.add("hidden");

    const av = $("acc-avatar-slot");
    if (prof && prof.avatar_url) {
      if (av.dataset.av !== prof.avatar_url) {
        av.dataset.av = prof.avatar_url;
        av.innerHTML = `<img src="${esc(prof.avatar_url)}" class="account-avatar" alt="" />`;
      }
    } else if (prof && prof.name) {
      av.dataset.av = ""; av.textContent = prof.name.slice(0, 1).toUpperCase();
    } else {
      av.dataset.av = ""; av.textContent = a.auth_mode === "api_key" ? "KEY" : "DS";
    }

    if (a.signed_in) {
      $("acc-name").textContent = prof?.name || "DeepSeek 官方账号";
      $("acc-balance-line").textContent = hasBal ? `余额 ${balStr}` : "已登录 DeepSeek 官方账号";
      $("btn-acc-action").classList.add("hidden");
      $("acc-extra-row").classList.remove("hidden");
      $("btn-acc-signout").classList.remove("hidden");
      $("acc-wallet-detail").textContent = hasBal
        ? `充值 ${bal.symbol}${Number(bal.topped_up || 0).toFixed(2)} · 赠金 ${bal.symbol}${Number(bal.granted || 0).toFixed(2)}`
        : (prof?.contact || "OAuth 官方令牌已就绪");
    } else if (a.auth_mode === "api_key") {
      $("acc-name").textContent = "DeepSeek API Key";
      $("acc-balance-line").textContent = hasBal
        ? `余额 ${balStr}`
        : (bal.status === "invalid_key" ? "API Key 无效或已过期" : "已配置 API Key（点击登录官方账号）");
      $("btn-acc-action").textContent = "登录账号";
      $("btn-acc-action").classList.remove("hidden");
      $("acc-extra-row").classList.toggle("hidden", !hasBal);
      $("btn-acc-signout").classList.add("hidden");
      if (hasBal) {
        $("acc-wallet-detail").textContent = `充值 ${bal.symbol}${Number(bal.topped_up || 0).toFixed(2)} · 赠金 ${bal.symbol}${Number(bal.granted || 0).toFixed(2)}`;
      }
    } else {
      $("acc-name").textContent = "DeepSeek 官方账号";
      $("acc-balance-line").textContent = "未登录 · 一键浏览器授权查看余额与模型";
      $("btn-acc-action").textContent = "一键登录";
      $("btn-acc-action").classList.remove("hidden");
      $("acc-extra-row").classList.add("hidden");
    }
    if ($("hub-acc-name")) {
      $("hub-acc-name").textContent = $("acc-name").textContent;
      $("hub-acc-sub").textContent = $("acc-balance-line").textContent;
      $("hub-acc-avatar").innerHTML = $("acc-avatar-slot").innerHTML;
      $("btn-hub-acc-login").textContent = a.signed_in ? "刷新余额" : "一键登录";
    }
  }

  function resolveDevhubUrl(subpath = "", explicitBase = "") {
    const rawBase = String(explicitBase || state.boot?.settings?.devhub_url || "http://127.0.0.1:8000").trim().replace(/\/+$/, "");
    let base = rawBase;
    try {
      const parsed = new URL(rawBase);
      const pageHost = (window.location && window.location.hostname) || "";
      const isLoopbackBase = parsed.hostname === "127.0.0.1" || parsed.hostname === "localhost" || parsed.hostname === "::1";
      const isRemoteClient = pageHost && pageHost !== "127.0.0.1" && pageHost !== "localhost" && pageHost !== "::1";
      if (isLoopbackBase && isRemoteClient) {
        parsed.hostname = pageHost;
        base = parsed.toString().replace(/\/+$/, "");
      }
    } catch (_) {}
    const cleanPath = subpath ? (subpath.startsWith("/") ? subpath : `/${subpath}`) : "";
    return `${base}${cleanPath}`;
  }

  function syncDevhubLinks() {
    document.querySelectorAll("a[data-devhub-path]").forEach((a) => {
      const p = a.getAttribute("data-devhub-path") || "/";
      a.href = resolveDevhubUrl(p);
    });
    const meta = $("devhub-live-meta");
    const aprLink = $("devhub-apr-link");
    const snap = state.boot?.devhub;
    if (meta && snap) {
      if (snap.available) {
        meta.textContent =
          `进行中项目 ${snap.active_projects} · 有效记忆 ${snap.active_memories} · ` +
          `知识主题 ${snap.knowledge_topics} · 工坊任务 ${snap.studio_runs}`;
        if (aprLink) {
          const pend = Number(snap.pending_approvals || 0);
          aprLink.textContent = pend > 0 ? `待审 APR (${pend})` : "统一审批队列";
          aprLink.className = pend > 0 ? "act-pill primary" : "act-pill soft";
        }
      } else {
        meta.textContent = "未检测到本机数据库（可独立直达或配置 HUB_DATA_DIR）";
      }
    }
  }

  function buildVersionTag(boot) {
    if (!boot) return "";
    const c = boot.commit && boot.commit !== "unknown"
      ? ` · ${boot.commit}${boot.dirty ? "*" : ""}`
      : "";
    return `v${boot.version || ""}${c}`;
  }

  async function sendToDevHubApproval(payload) {
    try {
      const r = await api("/api/devhub/handoff", {
        method: "POST",
        body: JSON.stringify(payload || {}),
      });
      if (!r || !r.handoff_id) throw new Error((r && r.error) || "生成交接票据失败");
      const url = resolveDevhubUrl(
        `/ai/approvals/omni-handoff/?id=${encodeURIComponent(r.handoff_id)}`
      );
      window.open(url, "_blank", "noopener");
      toast("已打开 Developer Hub 待审确认页，提交后审批编号将自动回显", "ok");
      return r;
    } catch (err) {
      toast("发送至 Developer Hub 失败：" + (err && err.message ? err.message : "请检查连接"), "error");
      return null;
    }
  }

  function syncNativeInsets() {
    try {
      if (window.ElaraSystemBars?.getInsetsJson) {
        const info = JSON.parse(window.ElaraSystemBars.getInsetsJson());
        document.documentElement.style.setProperty("--native-inset-top", `${info.top || 0}px`);
        document.documentElement.style.setProperty("--native-inset-bottom", `${info.bottom || 0}px`);
        if ($("set-fullscreen") && typeof info.immersive === "boolean") {
          $("set-fullscreen").checked = info.immersive;
        }
      }
    } catch {}
  }

  window.__elaraApplyInsets = (top, bottom) => {
    document.documentElement.style.setProperty("--native-inset-top", `${top || 0}px`);
    document.documentElement.style.setProperty("--native-inset-bottom", `${bottom || 0}px`);
  };

  function syncThemeChrome(theme) {
    const isDark = theme === "midnight";
    document.body.dataset.theme = isDark ? "midnight" : "mist_blue";
    const meta = document.querySelector('meta[name="theme-color"]');
    if (meta) meta.setAttribute("content", isDark ? "#1D222C" : "#EBF1FE");
    try {
      window.ElaraSystemBars?.setDarkTheme?.(isDark);
    } catch {}
    try { companionPlanner?.syncWidget?.(); } catch {}
  }

  async function applyFullscreenMode(enabled, { silent = false } = {}) {
    localStorage.setItem("elara_immersive", enabled ? "1" : "0");
    if (window.ElaraSystemBars?.setImmersive) {
      try {
        window.ElaraSystemBars.setImmersive(Boolean(enabled));
        if (!silent) toast(enabled ? "已开启纯沉浸全屏（边缘轻滑可呼出状态栏）" : "已切回 Edge-to-Edge 全屏模式");
      } catch {}
      return;
    }
    try {
      if (enabled) {
        if (!document.fullscreenElement && document.documentElement.requestFullscreen) {
          await document.documentElement.requestFullscreen();
        }
        if (!silent) toast("已进入全屏模式（按 Esc 退出）");
      } else {
        if (document.fullscreenElement && document.exitFullscreen) {
          await document.exitFullscreen();
        }
        if (!silent) toast("已退出浏览器全屏");
      }
    } catch {
      if (!silent) toast("当前浏览器限制自动全屏，请点击地址栏全屏或使用 Android App");
    }
  }

  syncNativeInsets();
  window.addEventListener("resize", syncNativeInsets, { passive: true });
  document.addEventListener("fullscreenchange", () => {
    if ($("set-fullscreen") && !window.ElaraSystemBars?.setImmersive) {
      $("set-fullscreen").checked = Boolean(document.fullscreenElement);
    }
  });

  async function bootstrap() {
    state.boot = await api("/api/bootstrap");
    syncThemeChrome(state.boot.settings.theme || "mist_blue");
    syncNativeInsets();
    if (window.ElaraSystemBars?.openLauncher && $("btn-mobile-relink")) {
      $("btn-mobile-relink").classList.remove("hidden");
    }
    if (state.boot.phone) skydive.renderPhoneStatus(state.boot.phone);
    startPhoneNativeBridge();
    if (window.ElaraSystemBars?.setImmersive && localStorage.getItem("elara_immersive") === "1") {
      applyFullscreenMode(true, { silent: true });
    }
    syncDevhubLinks();
    const evo = state.boot.evolution;
    const verTag = buildVersionTag(state.boot);
    if ($("st-ver-eyebrow")) $("st-ver-eyebrow").textContent = `ELARA　/　OMNI　·　${state.boot.version || ""}`;
    $("evo-badge").textContent = `Lv.${evo.level} ${evo.rank} · ${evo.xp} XP`;
    const hostTitleEl = document.querySelector("#btn-nav-host .host-title");
    if (hostTitleEl && window.__ELARA_STANDALONE__) {
      hostTitleEl.innerHTML = '手机独立版 <span id="sb-bal-mini" class="bal-mini hidden"></span>';
    }
    $("host-sub").innerHTML = `<span class="live-dot"></span><span class="host-sub-txt">${window.__ELARA_STANDALONE__ ? "独立运行中" : "运行中"}</span>`;
    $("host-sub").title = `运行中 · ${verTag}`;
    $("insp-ver-val").textContent = `ELARA ${verTag}`;
    if (state.boot.host?.short_pin && $("pair-pin-code")) {
      const p = String(state.boot.host.short_pin);
      $("pair-pin-code").textContent = p.length === 6 ? `${p.slice(0, 3)} ${p.slice(3)}` : p;
    }
    if (state.boot.host?.is_localhost && !state._pairPollStarted) {
      state._pairPollStarted = true;
      startLocalPairApprovalPoller();
    }
    if (window.ElaraSystemBars && !state._otaCheckedOnce) {
      state._otaCheckedOnce = true;
      setTimeout(() => checkAndPromptOta({ silent: true }), 3800);
    }
    if (window.__ELARA_STANDALONE__) {
      const mobileStarters = [
        { p: "帮我规划今天接下来的日程，并帮我设一个 30 分钟后的系统闹钟提醒", t: "规划日程 & 设闹钟", s: "直接调用手机系统时钟设提醒" },
        { p: "打开手机音乐播放并帮我切换下一首歌", t: "切歌 & 操控手机", s: "原生媒体键切歌或无障碍点控应用" },
        { p: "联网搜索今天最重要的 AI 与开源科技前沿动态，给我 5 条精简要点", t: "全网热点速报", s: "手机直连全网实时检索（无需电脑）" },
        { p: "帮我体检一下我这台手机当前的电量、剩余存储空间和系统状态", t: "手机状态体检", s: "读取电量、存储、音量与无障碍状态" },
      ];
      document.querySelectorAll("#empty-hero .starter-card").forEach((card, i) => {
        const it = mobileStarters[i];
        if (!it) return;
        card.dataset.prompt = it.p;
        const tt = card.querySelector(".starter-title");
        const ss = card.querySelector(".starter-sub");
        if (tt) tt.textContent = it.t;
        if (ss) ss.textContent = it.s;
      });
      if ($("composer-input")) $("composer-input").placeholder = "问我任何问题，或让我设闹钟、切歌、搜全网、控手机…";
    }

    const defA = state.boot.agents.find((x) => x.id === state.boot.settings.default_agent && isHealthy(x));
    state.selectedAgentId = defA ? defA.id : "elara";
    state.selectedChannelId = state.boot.active_channel_id || (state.boot.channels[0]?.id || "");
    updateEngineBadges();
    renderAccountUI(state.boot.account);
    syncActiveAvatarGlobally(state.boot.active_avatar);
    botsHub?.renderSidebarBots?.();
    renderAgentPills();
    renderConversations();
    renderInspectorPlugins();
    renderInspectorSession();
    enhanceSelects();

    if (!state._initialViewChosen) {
      state._initialViewChosen = true;
      const widgetTarget = window.ElaraWidget?.consumePendingView?.() || "";
      if (widgetTarget === "companion") {
        state.view = "companion";
      } else {
        const pref = state.boot.settings.start_page || "auto";
        const wantChat = pref === "chat" || (pref === "auto" && (!isDesktop() || window.__ELARA_STANDALONE__));
        state.view = wantChat ? "chat" : "home";
      }
    }
    setView(state.view);
    companionPlanner?.consumeWidgetToggles?.();
    companionPlanner?.syncWidget?.();
    if (state.view === "chat" && !state.activeConvId && state.boot.conversations.length) {
      await selectConversation(state.boot.conversations[0].id);
    }
    if (window.__ELARA_STANDALONE__ && state.boot.account?.signed_in && !state._saAccRefreshed) {
      state._saAccRefreshed = true;
      api("/api/account?refresh=1").then((acc) => {
        if (state.boot && acc && typeof acc === "object") {
          state.boot.account = acc;
          renderAccountUI(acc);
          updateRouteUI();
        }
      }).catch(() => {});
    }
    if (state.boot.account?.refreshing) {
      setTimeout(async () => {
        try {
          const acc = await api("/api/account");
          if (state.boot && acc && typeof acc === "object") {
            state.boot.account = acc;
            renderAccountUI(acc);
            updateRouteUI();
          }
        } catch {}
      }, 1500);
    }
  }

  function renderAgentPills() {
    const a = (state.boot?.agents || []).find((x) => x.id === state.filterAgent);
    if ($("filter-agent-lbl")) $("filter-agent-lbl").textContent = a ? a.name : "全部引擎";
  }

  async function refreshConversations() {
    const q = encodeURIComponent($("conv-search").value.trim());
    const data = await api(`/api/conversations?status=${state.filterStatus}&agent_id=${state.filterAgent}&q=${q}`);
    state.boot.conversations = data.conversations;
    renderConversations();
  }

  // Signature-diffed Conversation List (zero redundant DOM wipes -> zero sidebar flicker!)
  function renderConversations() {
    const convs = state.boot?.conversations || [];
    const sig = `${state.activeConvId}|` + convs.map((c) => `${c.id}:${c.title}:${c.status}:${c.unread}:${c.updated_at}`).join(",");
    if (sig === state.lastConvSig) return;
    state.lastConvSig = sig;

    const list = $("conv-list");
    if (!convs.length) {
      list.innerHTML = '<div class="row-sub" style="padding:14px 8px;">暂无对话，点上方「新对话」开始。</div>';
      return;
    }
    const frag = document.createDocumentFragment();
    for (const c of convs) {
      const div = document.createElement("div");
      div.className = "conv-item" + (c.id === state.activeConvId ? " active" : "");
      const dotCls = c.status === "running" ? "running" : (c.status === "pending_approval" ? "pending_approval" : (c.unread ? "unread" : ""));
      div.innerHTML = `
        <div style="min-width:0;flex:1;">
          <div class="conv-title">${esc(c.title)}</div>
          <div class="conv-sub">${esc(c.agent_id)} · ${fmtTime(c.updated_at)}</div>
        </div>
        ${dotCls ? `<span class="state-dot ${dotCls}"></span>` : ""}
        <button class="conv-del-btn" title="删除对话">✕</button>
      `;
      div.onclick = (ev) => {
        if (ev.target.closest(".conv-del-btn")) return;
        setView("chat");
        selectConversation(c.id);
      };
      div.querySelector(".conv-del-btn").onclick = async (ev) => {
        ev.stopPropagation();
        const ok = await openDialog({ title: "删除对话", body: `确定删除「${c.title}」？`, confirmText: "删除", danger: true });
        if (!ok) return;
        await api(`/api/conversations/${c.id}`, { method: "DELETE" });
        state.lastConvSig = "";
        if (state.activeConvId === c.id) {
          state.activeConvId = ""; state.activeConv = null; state.messages = [];
          renderCommittedMessages(); renderInspectorSession();
        }
        await refreshConversations();
        toast("对话已删除");
      };
      frag.appendChild(div);
    }
    list.replaceChildren(frag);
  }

  // ── Right Inspector ──
  function renderInspectorSession() {
    const s = state.boot?.settings || {};
    const conv = state.activeConv;
    $("insp-conv-title").textContent = conv?.title || "新对话";
    const t = state.telemetry || {
      rounds: Math.floor(state.messages.length / 2), elapsed_s: 0, steps: 0, modified_files: 0,
      tokens_per_sec: 0, context_used: 0, context_max: 1_048_576, context_pct: 0, total_tokens: 0, cache_hit_pct: 0,
    };
    $("insp-rounds").textContent = `共 ${t.rounds} 轮`;
    $("tele-time").textContent = fmtDur(t.elapsed_s);
    $("tele-steps").textContent = String(t.steps);
    $("tele-files").textContent = String(t.modified_files);
    $("tele-tps").textContent = t.tokens_per_sec ? String(t.tokens_per_sec) : "--";
    $("tele-ctx-nums").textContent = `${t.context_pct}% · ${fmtTok(t.context_used)} / ${fmtTok(t.context_max)}`;
    $("tele-ctx-fill").style.width = `${Math.max(2, Math.min(100, t.context_pct))}%`;
    $("tele-ctx-foot").textContent = `已用 ${fmtTok(t.total_tokens)} tokens · 命中 ${t.cache_hit_pct}%`;

    const ws = (conv?.workspace || s.default_workspace || "workspace").split(/[\\/]/).filter(Boolean).pop() || "workspace";
    $("insp-ws-val").textContent = ws;
    if ($("insp-steps-val")) $("insp-steps-val").textContent = `${Number(s.max_tool_steps || 24)} 步`;
    $("insp-perm-sel").value = s.permission_mode || "confirm_writes";
    const permBox = $("insp-perm-explain");
    if (permBox) {
      const pm = s.permission_mode || "confirm_writes";
      const webTxt = s.web_search_enabled !== false ? "联网已开" : "联网已关";
      const cuaTxt = s.computer_control_enabled !== false ? "控机已开" : "控机已关";
      const explainMap = {
        confirm_writes: `<b>读写</b>：工作区内自动读，写/改/删前弹窗确认 · <b>命令</b>：高危终端需确认 · <b>${webTxt}</b> · <b>${cuaTxt}</b>`,
        auto_safe: `<b>读写</b>：工作区内安全读写自动执行 · <b>命令</b>：系统级高危仍拦截 · <b>${webTxt}</b> · <b>${cuaTxt}</b>`,
        read_only: `<b>读写</b>：仅只读分析，禁止任何文件修改 · <b>命令</b>：禁止写操作终端 · <b>${webTxt}</b> · <b>${cuaTxt}</b>`,
      };
      permBox.innerHTML = explainMap[pm] || explainMap.confirm_writes;
    }
    if ($("insp-perm-scope-tag")) {
      $("insp-perm-scope-tag").textContent = "全局默认 · 本会话即时生效";
    }
    $("insp-plan-chk").checked = Boolean(s.plan_mode);
    $("insp-preset-sel").value = s.agent_preset || "standard";
    const inspEl = $("inspector-pane");
    if (inspEl && !inspEl.classList.contains("hidden") && (isWide() || inspEl.classList.contains("mobile-open"))) {
      enhanceSelects(inspEl);
    }
    updateEngineBadges();
  }

  function renderInspectorPlugins() {
    const box = $("insp-plugins-list");
    const items = state.boot?.plugins_overview || [];
    const flowMeta = (p) => {
      const n = String((p.name || "") + " " + (p.desc || "")).toLowerCase();
      if (n.includes("web") || n.includes("search") || n.includes("联网")) {
        return '<span class="tag-pill">联网只读 · 仅发检索词</span>';
      }
      if (n.includes("devhub") || n.includes("bridge") || n.includes("桥")) {
        return '<span class="tag-pill ok">纯本机只读 · 写需审批</span>';
      }
      if (n.includes("cua") || n.includes("screen") || n.includes("桌面") || n.includes("手机")) {
        return '<span class="tag-pill warn">控机动作 · 写前确认/急停</span>';
      }
      return '<span class="tag-pill ok">本机工具 · 受权限策略约束</span>';
    };
    box.innerHTML = items.map((p) => `
      <div class="group-row no-ico">
        <div class="row-body">
          <div class="row-title" style="font-size:14px;">${esc(p.name)}</div>
          <div class="row-sub">${esc(p.desc)}</div>
          <div style="margin-top:4px;">${flowMeta(p)}</div>
        </div>
        <span class="tag-pill ${p.enabled ? "ok" : ""}">${p.enabled ? "已启用" : "已停用"}</span>
      </div>
    `).join("") || '<div class="group-row no-ico"><div class="row-sub">暂无已加载插件。</div></div>';
  }

  // ── Smart Scroll & Surgical Zero-Flicker Streaming ──
  function maybeScrollBottom(force = false) {
    const sc = $("messages-scroll");
    if (!sc) return;
    if (force) state.pinnedToBottom = true;
    if (force || state.pinnedToBottom) {
      state._suppressScrollTrack = true;
      sc.scrollTop = sc.scrollHeight;
      $("btn-scroll-bottom")?.classList.add("hidden");
      if (force) {
        requestAnimationFrame(() => {
          if (state.pinnedToBottom) sc.scrollTop = sc.scrollHeight;
          requestAnimationFrame(() => {
            if (state.pinnedToBottom) sc.scrollTop = sc.scrollHeight;
            state._suppressScrollTrack = false;
          });
        });
        setTimeout(() => {
          if (state.pinnedToBottom) sc.scrollTop = sc.scrollHeight;
        }, 70);
      } else {
        requestAnimationFrame(() => { state._suppressScrollTrack = false; });
      }
    }
  }

  function scheduleStreamPaint() {
    if (state.streamRaf) return;
    state.streamRaf = requestAnimationFrame(() => {
      state.streamRaf = 0;
      paintStreamSlot();
    });
  }

  function paintStreamSlot() {
    const slot = $("stream-slot");
    const hasStream = Boolean(state.streamText || state.streamReasoning || state.streamSteps.length);
    $("empty-hero").classList.toggle("hidden", state.messages.length > 0 || hasStream);
    if (!hasStream) {
      if (slot.childNodes.length) slot.replaceChildren();
      return;
    }
    let wrap = slot.firstElementChild;
    if (!wrap) {
      wrap = document.createElement("div");
      wrap.className = "msg assistant";
      wrap.innerHTML = `<details class="reasoning-card hidden" open><summary></summary><div class="reasoning-body"></div></details><details class="process-card hidden" open><summary></summary><div class="stream-steps-body"></div></details><div class="msg-bubble"></div>`;
      slot.appendChild(wrap);
    }
    const rCard = wrap.children[0];
    const det = wrap.children[1];
    const bubble = wrap.children[2];
    if (state.streamReasoning) {
      rCard.classList.remove("hidden");
      rCard.querySelector("summary").innerHTML = `<span class="step-spin"></span>正在深度思考 · ${state.streamReasoning.length} 字`;
      rCard.querySelector(".reasoning-body").textContent = state.streamReasoning;
    } else {
      rCard.classList.add("hidden");
    }
    if (state.streamSteps.length) {
      det.classList.remove("hidden");
      det.querySelector("summary").innerHTML = `<span class="step-spin"></span>正在执行 · ${state.streamSteps.length} 步`;
      det.querySelector(".stream-steps-body").innerHTML = state.streamSteps
        .map((s) => `<div class="step-row ${s.ok ? "ok" : "err"}">${s.pending ? '<span class="step-spin"></span>' : ""}${esc(s.badge)}</div>`).join("");
    } else {
      det.classList.add("hidden");
    }
    bubble.innerHTML = state.streamText
      ? `${renderMd(state.streamText)}<span class="stream-caret"></span>`
      : '思考中…<span class="stream-caret"></span>';
    maybeScrollBottom(false);
  }

  function isErrorContent(txt) {
    const s = String(txt || "");
    const low = s.toLowerCase();
    return (
      s.startsWith("❌") ||
      s.includes("Error:") ||
      s.includes("MISSING_CREDENTIAL") ||
      s.includes("ACCOUNT_SIGN_IN_REQUIRED") ||
      low.includes("401 authentication required") ||
      low.includes("please use /login") ||
      low.includes("please run /login") ||
      low.includes("not logged in") ||
      low.includes("auth_expired") ||
      low.includes("request failed with status code 401") ||
      s.includes("尚未认证") ||
      s.includes("登录已过期") ||
      s.includes("HTTP 401") ||
      s.includes("HTTP 403") ||
      s.includes("at async ")
    );
  }

  const msgHtmlCache = new Map();
  const convMsgsCache = new Map();

  // Separate raw English CLI reasoning / <think> logs from final Chinese/user answer (also cleans old history!)
  function splitMessageReasoning(rawContent, existingReasoning = "") {
    let txt = String(rawContent || "").trim();
    const parts = existingReasoning ? [String(existingReasoning).trim()] : [];
    txt = txt.replace(/<(?:think|thinking|reasoning)>([\s\S]*?)<\/(?:think|thinking|reasoning)>/gi, (_, inner) => {
      if (inner && inner.trim()) parts.push(inner.trim());
      return "";
    }).trim();
    if (/^(?:dsh\s*:\s*)?reasoning\s*:/im.test(txt) || /^(?:Could try|Maybe |Wait,|Let me |No approval|So commands)/i.test(txt)) {
      const paras = txt.split(/\n{2,}/).map((p) => p.trim()).filter(Boolean);
      const rParas = [];
      let keepIdx = 0;
      for (let i = 0; i < paras.length; i++) {
        const p = paras[i];
        const cjk = (p.match(/[\u4e00-\u9fff]/g) || []).length;
        const looksTrace = /^(?:dsh\s*:\s*)?reasoning\s*:/i.test(p) ||
          (/^(?:Could try|Maybe |Wait,|Let me |I(?:'ll| should| need| can)|No approval|So commands|First,|Next,|Checking )/i.test(p) && cjk < 6);
        if (looksTrace) {
          rParas.push(p.replace(/^(?:dsh\s*:\s*)?reasoning\s*:\s*/i, ""));
          keepIdx = i + 1;
        } else {
          break;
        }
      }
      if (rParas.length && keepIdx < paras.length) {
        parts.push(rParas.join("\n\n"));
        txt = paras.slice(keepIdx).join("\n\n");
      } else if (rParas.length && keepIdx === paras.length) {
        parts.push(rParas.join("\n\n"));
        txt = "外部引擎仅输出了过程日志（已折叠至上方「思考与原始日志」），点下方「一键重试」或切回 ELARA Omni 可重新获取中文结论。";
      }
    }
    return { clean: txt || String(rawContent || ""), reasoning: parts.filter(Boolean).join("\n\n").trim() };
  }

  function renderMdCached(m, overrideText = null) {
    const content = overrideText !== null ? overrideText : String(m.content || "");
    const key = `${m.id || ""}:${content.length}:${content.slice(0, 24)}`;
    if (msgHtmlCache.has(key)) return msgHtmlCache.get(key);
    const out = renderMd(content);
    if (msgHtmlCache.size > 260) msgHtmlCache.clear();
    msgHtmlCache.set(key, out);
    return out;
  }

  function renderCommittedMessages() {
    const list = $("messages-committed");
    const hasAny = state.messages.length > 0 || Boolean(state.streamText || state.streamReasoning || state.streamSteps.length);
    $("empty-hero").classList.toggle("hidden", hasAny);
    const collapse = Boolean(state.boot?.settings?.collapse_process_on_done);
    const PERM_SHORT = { confirm_writes: "写前确认", auto_safe: "安全自动", read_only: "仅只读" };
    let html = "";
    for (let idx = 0; idx < state.messages.length; idx++) {
      const m = state.messages[idx];
      const split = m.role === "assistant" ? splitMessageReasoning(m.content, m.meta?.reasoning || "") : { clean: m.content, reasoning: "" };
      let reasonHtml = "";
      if (m.role === "assistant" && split.reasoning) {
        reasonHtml = `<details class="reasoning-card"><summary>思考过程与原始日志 · ${split.reasoning.length} 字（默认折叠）⌄</summary><div class="reasoning-body">${esc(split.reasoning)}</div></details>`;
      }
      let proc = "";
      if (m.steps && m.steps.length) {
        const allOk = m.steps.every((s) => s.ok !== false);
        const lines = m.steps.map((s) => `<div class="step-row ${s.ok ? "ok" : "err"}">${esc(s.badge)} ${s.ms ? `· ${s.ms}ms` : ""}</div>`).join("");
        proc = `<details class="process-card" ${collapse ? "" : "open"}><summary><span class="p-dot" style="background:${allOk ? "var(--ok)" : "var(--danger)"};"></span>${allOk ? "已完成" : "执行异常"} · ${m.steps.length} 步<span class="p-chev">›</span></summary>${lines}</details>`;
      }
      let bubble = "";
      if (m.role === "user") {
        const atts = Array.isArray(m.meta?.attachments) ? m.meta.attachments : [];
        const attRow = atts.length
          ? `<div class="msg-att-row">${atts.map((a, ai) => {
              const icon = a.kind === "video" ? "🎬" : (a.kind === "audio" ? "🎙" : "📄");
              const sub = a.chars ? ` · ${a.chars >= 1000 ? `${(a.chars / 1000).toFixed(1)}K` : a.chars}字` : "";
              const canHandoff = a.kind === "document" || a.kind === "audio";
              return `<span class="msg-att-badge">${icon} ${esc(a.filename)}${sub}${canHandoff ? ` <button type="button" class="msg-att-handoff" data-att-devhub="${idx}:${ai}" title="提交摘要到 Developer Hub 审批队列">↗ DevHub</button>` : ""}</span>`;
            }).join("")}</div>`
          : "";
        const imgTag = m.meta?.image_count ? `<div class="msg-img-tag">🖼 已附 ${Number(m.meta.image_count)} 张视觉画面</div>` : "";
        const callTag = m.meta?.is_call ? `<div class="msg-img-tag">📞 实时通话语音</div>` : "";
        bubble = `<div class="msg-bubble">${callTag}${attRow}${imgTag}${esc(m.content)}</div>`;
      } else if (isErrorContent(m.content)) {
        const isStepLimit = m.content.includes("轮次上限") || m.content.includes("步数上限");
        const lowMsg = String(m.content || "").toLowerCase();
        const isAuthErr = (
          m.content.includes("尚未认证") ||
          m.content.includes("登录已过期") ||
          m.content.includes("MISSING_CREDENTIAL") ||
          lowMsg.includes("401 authentication required") ||
          lowMsg.includes("please use /login") ||
          lowMsg.includes("please run /login") ||
          lowMsg.includes("not logged in") ||
          lowMsg.includes("auth_expired") ||
          lowMsg.includes("status code 401") ||
          m.content.includes("ACCOUNT_SIGN_IN_REQUIRED")
        );
        const isExpired401 = lowMsg.includes("401") || lowMsg.includes("/login") || lowMsg.includes("auth_expired");
        const headline = isStepLimit
          ? "已达当前执行步数上限"
          : (isExpired401
            ? "当前引擎登录会话已过期（HTTP 401）· 请重新 /login 或改用永久 API Key"
            : (isAuthErr ? "当前引擎尚未完成登录或认证" : "本次执行遇到异常"));
        bubble = `
          <div class="err-recovery-card">
            <div class="err-recovery-head">${headline}</div>
            <div class="err-recovery-detail">${esc(m.content.slice(0, 600))}</div>
            <div class="err-recovery-actions">
              ${isStepLimit ? '<button class="act-pill primary" style="height:28px;font-size:12px;" data-bump-steps="1">⚡ 调高步数并继续</button><button class="act-pill soft" style="height:28px;font-size:12px;" data-open-steps="1">⚙ 调整步数上限</button>' : ""}
              ${isAuthErr ? `<button class="act-pill primary" style="height:28px;font-size:12px;" data-auth-agent="1">去登录 / 配置认证</button>` : ""}
              <button class="act-pill ${isAuthErr || isStepLimit ? "neutral" : "primary"}" style="height:28px;font-size:12px;" data-retry-msg="${idx}">一键重试</button>
              <button class="act-pill soft" style="height:28px;font-size:12px;" data-switch-elara="${idx}">切回 ELARA Omni</button>
              ${isStepLimit ? "" : '<button class="act-pill neutral" style="height:28px;font-size:12px;" data-open-apihub="1">打开 API 中心</button>'}
            </div>
          </div>`;
      } else {
        bubble = `<div class="msg-bubble">${renderMdCached(m, split.clean)}</div>`;
      }
      let provHtml = "";
      if (m.role === "assistant" && m.meta) {
        const pills = [];
        if (m.meta.agent_id) pills.push(m.meta.agent_id);
        if (m.meta.model) pills.push(shortModel(m.meta.model));
        if (m.meta.cost_hint) pills.push(m.meta.cost_hint);
        else if (m.meta.route) pills.push(ROUTE_LABELS[m.meta.route] || m.meta.route);
        if (m.meta.elapsed_ms > 0) pills.push(`${(Number(m.meta.elapsed_ms) / 1000).toFixed(1)}s`);
        if (m.meta.permission_mode) pills.push(`权限：${PERM_SHORT[m.meta.permission_mode] || m.meta.permission_mode}`);
        if (pills.length) {
          provHtml = `<div class="msg-provenance">${pills.map((x) => `<span class="msg-prov-pill">${esc(x)}</span>`).join("")}</div>`;
        }
      }
      const hasScheduleHint = m.role === "assistant" && /(今天|明天|今晚|明晚|后天|周[一二三四五六日天]|\d{1,2}\s*[:：]\s*\d{2}|\d{1,2}\s*点)/.test(String(m.content || ""));
      const memCands = (m.role === "assistant" && Array.isArray(m.meta?.memory_candidates))
        ? m.meta.memory_candidates.filter((c) => c && c.fact && !c._dismissed)
        : [];
      const memHtml = memCands.length
        ? `<div class="mem-cand-stack">${memCands.map((c, ci) => `
            <div class="mem-cand-pill ${c._saved ? "saved" : ""}">
              <span class="mem-cand-txt">✨ ${c.mode === "replace" ? "更新记忆" : "发现新记忆"}：<b>${esc(c.fact)}</b>${c.replaces ? ` <small>（替换：${esc(c.replaces.slice(0, 28))}）</small>` : ""}</span>
              ${c._saved
                ? '<span class="mem-cand-done">✓ 已记住</span>'
                : `<div class="mem-cand-btns">
                     <button type="button" class="mem-cand-btn primary" data-mem-save="${idx}:${ci}">${c.mode === "replace" ? "✓ 替换" : "✓ 记住"}</button>
                     <button type="button" class="mem-cand-btn" data-mem-skip="${idx}:${ci}">忽略</button>
                   </div>`}
            </div>`).join("")}</div>`
        : "";
      const tools = m.role === "assistant"
        ? `<div class="msg-tools">
            <button class="msg-tool-btn" data-copy-msg="${idx}"><svg viewBox="0 0 24 24"><rect x="9" y="9" width="13" height="13" rx="2"/><path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1"/></svg>复制</button>
            <button class="msg-tool-btn" data-retry-msg="${idx}"><svg viewBox="0 0 24 24"><path d="M21 12a9 9 0 1 1-2.64-6.36L21 8"/><path d="M21 3v5h-5"/></svg>重试</button>
            <button class="msg-tool-btn" data-speak-msg="${idx}"><svg viewBox="0 0 24 24"><polygon points="11 5 6 9 2 9 2 15 6 15 11 19 11 5"/><path d="M15.54 8.46a5 5 0 0 1 0 7.07"/></svg>朗读</button>
            ${hasScheduleHint ? `<button class="msg-tool-btn" data-to-plan="${idx}"><svg viewBox="0 0 24 24"><rect x="3" y="4" width="18" height="18" rx="2"/><path d="M16 2v4M8 2v4M3 10h18"/></svg>存为规划</button>` : ""}
            <button class="msg-tool-btn" data-evo-skill="${idx}"><svg viewBox="0 0 24 24"><path d="M12 2l2.4 7.2L22 12l-7.6 2.8L12 22l-2.4-7.2L2 12l7.6-2.8z"/></svg>进化技能</button>
            <button class="msg-tool-btn" data-evo-reflect="${idx}"><svg viewBox="0 0 24 24"><path d="M12 20h9"/><path d="M16.5 3.5a2.121 2.121 0 0 1 3 3L7 19l-4 1 1-4L16.5 3.5z"/></svg>纠偏</button>
          </div>`
        : "";
      html += `<div class="msg ${m.role}">${reasonHtml}${proc}${bubble}${provHtml}${memHtml}${tools}</div>`;
    }
    list.innerHTML = html;
    enhanceCodeBlocks(list);

    list.querySelectorAll("[data-copy-msg]").forEach((b) => {
      b.onclick = async () => {
        await navigator.clipboard.writeText(state.messages[Number(b.dataset.copyMsg)]?.content || "");
        toast("已复制到剪贴板", "ok");
      };
    });
    list.querySelectorAll("[data-att-devhub]").forEach((b) => {
      b.onclick = () => {
        const [mi, ai] = String(b.dataset.attDevHub || b.dataset.attDevhub || "").split(":").map(Number);
        const att = state.messages[mi]?.meta?.attachments?.[ai];
        if (!att) return;
        sendToDevHubApproval({
          kind: "knowledge_topic",
          title: `附件资料 · ${att.filename}`,
          content: `附件来源：${att.filename}（${att.kind}）\n\n摘要预览：\n${att.preview || state.messages[mi]?.content || ""}`,
          source_ref: `elara-upload:${att.filename}`,
          diff_summary: `从对话附件一键交接至 Developer Hub 知识与审批队列`,
        });
      };
    });
    list.querySelectorAll("[data-retry-msg]").forEach((b) => {
      b.onclick = () => {
        const i = Number(b.dataset.retryMsg);
        const goal = state.messages[i]?.meta?.goal || state.messages[Math.max(0, i - 1)]?.content || "";
        if (goal) sendPrompt(goal);
      };
    });
    list.querySelectorAll("[data-switch-elara]").forEach((b) => {
      b.onclick = () => {
        state.selectedAgentId = "elara";
        updateEngineBadges();
        toast("已切换回 ELARA Omni，可直接重试", "ok");
      };
    });
    list.querySelectorAll("[data-open-apihub]").forEach((b) => {
      b.onclick = () => setView("apihub");
    });
    list.querySelectorAll("[data-open-steps]").forEach((b) => {
      b.onclick = () => openModelSheet();
    });
    list.querySelectorAll("[data-bump-steps]").forEach((b) => {
      b.onclick = async () => {
        const cur = Number(state.boot?.settings?.max_tool_steps || 24);
        const nxt = Math.min(200, Math.max(cur + 24, 48));
        await saveSetting({ max_tool_steps: nxt });
        toast(`已将单次最大执行步数调高至 ${nxt} 步，正在继续执行…`, "ok");
        sendPrompt("请接着刚才的进度继续完成剩余步骤，不要重复已完成的操作。");
      };
    });
    list.querySelectorAll("[data-auth-agent]").forEach((b) => {
      b.onclick = () => {
        const ag = (state.boot?.agents || []).find((x) => x.id === state.selectedAgentId);
        if (ag) openAgentAuthSheet(ag);
        else setView("apihub");
      };
    });
    list.querySelectorAll("[data-speak-msg]").forEach((b) => {
      b.onclick = () => speakText(state.messages[Number(b.dataset.speakMsg)]?.content || "");
    });
    list.querySelectorAll("[data-to-plan]").forEach((b) => {
      b.onclick = () => {
        const m = state.messages[Number(b.dataset.toPlan)];
        const snippet = String(m?.content || "").split(/\r?\n/).find((ln) => /(今天|明天|今晚|明晚|\d{1,2}[:：]\d{2})/.test(ln)) || String(m?.content || "");
        companionPlanner?.quickAddFromText?.(snippet);
      };
    });
    list.querySelectorAll("[data-mem-save]").forEach((b) => {
      b.onclick = async () => {
        const [mi, ci] = String(b.dataset.memSave || "").split(":").map(Number);
        const cand = state.messages[mi]?.meta?.memory_candidates?.[ci];
        if (!cand) return;
        const r = await api("/api/evolution/memory-apply", {
          method: "POST",
          body: JSON.stringify({ fact: cand.fact, mode: cand.mode, replaces: cand.replaces || "" }),
        });
        if (r?.ok) {
          cand._saved = true;
          if (state.boot) {
            state.boot.memory = r.memory;
            if (r.evolution) {
              state.boot.evolution = r.evolution;
              $("evo-badge").textContent = `Lv.${r.evolution.level} ${r.evolution.rank} · ${r.evolution.xp} XP`;
            }
          }
          window.__elaraPlaySound?.("check");
          renderCommittedMessages();
          toast(cand.mode === "replace" ? "已更新长期记忆（+15 XP）" : "已存入长期记忆（+15 XP）", "ok");
        }
      };
    });
    list.querySelectorAll("[data-mem-skip]").forEach((b) => {
      b.onclick = () => {
        const [mi, ci] = String(b.dataset.memSkip || "").split(":").map(Number);
        const cand = state.messages[mi]?.meta?.memory_candidates?.[ci];
        if (cand) { cand._dismissed = true; renderCommittedMessages(); }
      };
    });
    list.querySelectorAll("[data-evo-skill]").forEach((b) => {
      b.onclick = async () => {
        const m = state.messages[Number(b.dataset.evoSkill)];
        const goal = m?.meta?.goal || state.messages[Math.max(0, Number(b.dataset.evoSkill) - 1)]?.content || "";
        const name = await openDialog({ title: "进化为永久技能", body: "为这条可复用技能起个简短名称：", input: true, defaultValue: goal.slice(0, 20), confirmText: "保存技能" });
        if (!name) return;
        const r = await api("/api/evolution/crystallize", { method: "POST", body: JSON.stringify({ name, goal, steps: m?.steps || [] }) });
        state.boot.skills = r.skills; state.boot.evolution = r.evolution;
        $("evo-badge").textContent = `Lv.${r.evolution.level} ${r.evolution.rank} · ${r.evolution.xp} XP`;
        toast(`已沉淀永久技能「${r.skill.name}」（+45 XP）`, "ok");
      };
    });
    list.querySelectorAll("[data-evo-reflect]").forEach((b) => {
      b.onclick = async () => {
        const m = state.messages[Number(b.dataset.evoReflect)];
        const goal = m?.meta?.goal || state.messages[Math.max(0, Number(b.dataset.evoReflect) - 1)]?.content || "";
        const fb = await openDialog({ title: "纠偏并记住经验", body: "告诉艾拉拉下次应怎么做（永久写入避坑经验）：", input: true, placeholder: "例如：优先用 winget 静默安装到 D:\\software", confirmText: "记住经验" });
        if (!fb) return;
        const r = await api("/api/evolution/reflect", { method: "POST", body: JSON.stringify({ goal, feedback: fb }) });
        state.boot.lessons = r.lessons; state.boot.evolution = r.evolution;
        $("evo-badge").textContent = `Lv.${r.evolution.level} ${r.evolution.rank} · ${r.evolution.xp} XP`;
        toast("已记住这条避坑经验（+15 XP）", "ok");
      };
    });
    maybeScrollBottom(true);
  }

  function connectStream(convId) {
    if (state.sseReconnectTimer) { clearTimeout(state.sseReconnectTimer); state.sseReconnectTimer = null; }
    if (state.sse) { state.sse.close(); state.sse = null; }
    const tok = state.token ? `&token=${encodeURIComponent(state.token)}` : "";
    const es = new EventSource(`/api/stream?conv_id=${encodeURIComponent(convId)}${tok}`);
    es.onopen = () => {
      state.sseRetryMs = 1500;
      if (state.boot) {
        $("host-sub").innerHTML = `<span class="live-dot"></span><span class="host-sub-txt">${window.__ELARA_STANDALONE__ ? "独立运行中" : "运行中"}</span>`;
      }
    };
    es.onerror = () => {
      es.close();
      if (state.sse === es) state.sse = null;
      $("host-sub").innerHTML = '<span class="live-dot warn"></span> 重连中…';
      const wait = state.sseRetryMs;
      state.sseRetryMs = Math.min(10000, Math.round(state.sseRetryMs * 1.6));
      state.sseReconnectTimer = setTimeout(() => {
        if (state.activeConvId === convId) {
          selectConversation(convId, true).catch(() => connectStream(convId));
        }
      }, wait);
    };
    es.onmessage = (e) => {
      const ev = JSON.parse(e.data);
      if (ev.type === "emergency_stop") {
        stopTtsAudio(); setRunningUI(false);
        $("sky-voice-status").textContent = `已触发急停：${ev.reason || ""}`;
        toast("已紧急中止全部桌面操作", "err");
        return;
      }
      if (ev.conv_id !== state.activeConvId) return;
      if (ev.type === "status") {
        setRunningUI(ev.status === "running" || ev.status === "pending_approval");
        refreshConversations();
      } else if (ev.type === "step_start") {
        state.streamSteps.push({ badge: ev.badge, ok: true, pending: true });
        scheduleStreamPaint();
      } else if (ev.type === "step_done") {
        if (state.streamSteps.length && state.streamSteps[state.streamSteps.length - 1].pending) {
          state.streamSteps[state.streamSteps.length - 1] = ev.step;
        } else state.streamSteps.push(ev.step);
        scheduleStreamPaint();
      } else if (ev.type === "reasoning_delta") {
        state.streamReasoning += ev.delta || "";
        scheduleStreamPaint();
      } else if (ev.type === "text_delta") {
        state.streamText += ev.delta || "";
        scheduleStreamPaint();
        if (state.view === "skydive" && $("chk-sky-tts").checked) {
          flushSkydiveStreamTts(false);
        }
      } else if (ev.type === "approval_needed") {
        state.pendingApprovals = [ev]; renderApprovals();
      } else if (ev.type === "approval_resolved") {
        state.pendingApprovals = []; renderApprovals();
      } else if (ev.type === "plans_updated") {
        if (state.boot && Array.isArray(ev.plans)) {
          state.boot.plans = ev.plans;
          companionPlanner?.syncWidget?.();
          if (state.view === "companion") companionPlanner?.show?.();
          if (state.view === "home") station?.stats?.();
        }
      } else if (ev.type === "done" || ev.type === "error") {
        const doneMsg = ev.message;
        if (state.view === "skydive" && $("chk-sky-tts").checked) {
          flushSkydiveStreamTts(true);
        }
        state.streamText = ""; state.streamReasoning = ""; state.streamSteps = [];
        state.ttsSpokenCursor = 0;
        paintStreamSlot();
        setRunningUI(false);
        if (doneMsg && doneMsg.content && state.view === "skydive") {
          const rb = $("sky-reply-box");
          rb.classList.remove("hidden"); rb.innerHTML = renderMd(doneMsg.content);
        }
        if (doneMsg && doneMsg.content && callStage?.isActive?.()) {
          callStage.onAssistantReply(doneMsg.content);
        } else if (doneMsg && doneMsg.content && state.voiceHandsFree) {
          skydive?.onAssistantReplyForVoice?.(doneMsg.content);
        }
        selectConversation(state.activeConvId, false);
        refreshConversations();
      }
    };
    state.sse = es;
  }

  function setRunningUI(running) {
    $("btn-send").classList.toggle("hidden", running);
    $("btn-stop").classList.toggle("hidden", !running);
  }

  async function selectConversation(convId, reconnect = true) {
    state.activeConvId = convId;
    state.streamText = ""; state.streamSteps = [];
    paintStreamSlot();
    // Instant optimistic paint from in-memory cache (zero Home->Chat stutter!)
    const cached = convMsgsCache.get(convId);
    if (cached) {
      state.activeConv = cached.conversation || state.activeConv;
      state.messages = cached.messages || [];
      renderCommittedMessages();
    }
    const data = await api(`/api/conversations/${convId}/messages`);
    if (state.activeConvId !== convId) return;
    convMsgsCache.set(convId, data);
    state.activeConv = data.conversation || null;
    if ($("st-title")) $("st-title").textContent = (state.activeConv?.title || "新对话").slice(0, 48);
    state.messages = data.messages || [];
    state.artifacts = data.artifacts || [];
    state.pendingApprovals = data.pending_approvals || [];
    state.telemetry = data.telemetry || null;
    if (data.conversation) {
      const aObj = (state.boot?.agents || []).find((x) => x.id === data.conversation.agent_id && isHealthy(x));
      state.selectedAgentId = aObj ? aObj.id : "elara";
      setRunningUI(data.conversation.status === "running" || data.conversation.status === "pending_approval");
    }
    state.pinnedToBottom = true;
    renderConversations();
    botsHub?.renderSidebarBots?.();
    renderCommittedMessages();
    renderApprovals();
    renderInspectorSession();
    if (reconnect) requestAnimationFrame(() => { if (state.activeConvId === convId) connectStream(convId); });
  }

  function renderApprovals() {
    const box = $("approval-banner");
    const ap = state.pendingApprovals[0];
    if (!ap) { box.classList.add("hidden"); return; }
    box.classList.remove("hidden");
    $("approval-body").textContent = `[${ap.tool_name}] ${ap.reason}\n${ap.preview || ""}`;
    $("ap-allow").onclick = () => resolveApproval(ap.approval_id, "allow");
    $("ap-allow-all").onclick = () => resolveApproval(ap.approval_id, "allow_all");
    $("ap-deny").onclick = () => resolveApproval(ap.approval_id, "deny");
  }

  async function resolveApproval(approvalId, decision) {
    await api("/api/approvals/resolve", { method: "POST", body: JSON.stringify({ approval_id: approvalId, decision }) });
    state.pendingApprovals = []; renderApprovals();
  }

  function renderPendingImages() {
    const box = $("composer-attachments");
    if (!box) return;
    if (!state.pendingImages.length && !state.pendingAttachments.length) {
      box.classList.add("hidden");
      box.innerHTML = "";
      return;
    }
    box.classList.remove("hidden");
    const imgHtml = state.pendingImages.map((img, i) => `
      <div class="att-chip">
        <img src="${img.previewUrl}" alt="视觉画面" />
        <button type="button" class="att-rm" data-rm-img="${i}" title="移除">×</button>
      </div>`).join("");
    const attHtml = state.pendingAttachments.map((a, i) => {
      const cls = a.kind === "video" ? "video" : (a.kind === "audio" ? "audio" : "doc");
      const svg = a.kind === "video"
        ? '<svg viewBox="0 0 24 24"><polygon points="23 7 16 12 23 17 23 7"/><rect x="1" y="5" width="15" height="14" rx="2"/></svg>'
        : (a.kind === "audio"
          ? '<svg viewBox="0 0 24 24"><path d="M12 1a3 3 0 0 0-3 3v8a3 3 0 0 0 6 0V4a3 3 0 0 0-3-3z"/><path d="M19 10v2a7 7 0 0 1-14 0v-2"/></svg>'
          : '<svg viewBox="0 0 24 24"><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><polyline points="14 2 14 8 20 8"/></svg>');
      const sub = a.kind === "video"
        ? `已提取 ${a.frames || 0} 个视频关键帧`
        : (a.kind === "audio"
          ? (a.chars ? `已转写 ${a.chars} 字` : "语音已就绪")
          : (a.chars ? `已解析 ${a.chars >= 1000 ? `${(a.chars / 1000).toFixed(1)}K` : a.chars} 字` : "文件已就绪"));
      return `
        <div class="att-file-chip ${cls}" title="${esc(a.preview || a.filename)}">
          <span class="att-ico">${svg}</span>
          <div class="att-file-meta">
            <div class="att-file-name">${esc(a.filename)}</div>
            <div class="att-file-sub">${esc(sub)}</div>
          </div>
          <button type="button" class="att-rm" data-rm-att="${i}" title="移除">×</button>
        </div>`;
    }).join("");
    box.innerHTML = imgHtml + attHtml;
    box.querySelectorAll("[data-rm-img]").forEach((b) => {
      b.onclick = () => {
        state.pendingImages.splice(Number(b.dataset.rmImg), 1);
        renderPendingImages();
      };
    });
    box.querySelectorAll("[data-rm-att]").forEach((b) => {
      b.onclick = () => {
        state.pendingAttachments.splice(Number(b.dataset.rmAtt), 1);
        renderPendingImages();
      };
    });
  }

  function extractVideoKeyframes(file) {
    return new Promise((resolve) => {
      const url = URL.createObjectURL(file);
      const vid = document.createElement("video");
      vid.muted = true;
      vid.playsInline = true;
      vid.preload = "auto";
      vid.src = url;
      const frames = [];
      const cleanup = () => { URL.revokeObjectURL(url); resolve(frames); };
      const timer = setTimeout(cleanup, 12000);
      vid.onerror = () => { clearTimeout(timer); cleanup(); };
      vid.onloadedmetadata = async () => {
        const dur = Number.isFinite(vid.duration) && vid.duration > 0.2 ? vid.duration : 1;
        const points = dur < 2 ? [0.2] : [dur * 0.15, dur * 0.5, dur * 0.82];
        const maxD = 960;
        let w = vid.videoWidth || 640;
        let h = vid.videoHeight || 360;
        if (w > maxD || h > maxD) {
          const sc = maxD / Math.max(w, h);
          w = Math.max(1, Math.round(w * sc));
          h = Math.max(1, Math.round(h * sc));
        }
        const cv = document.createElement("canvas");
        cv.width = w; cv.height = h;
        const ctx = cv.getContext("2d");
        for (const t of points) {
          await new Promise((rSeek) => {
            const onSeek = () => {
              vid.removeEventListener("seeked", onSeek);
              try {
                ctx.drawImage(vid, 0, 0, w, h);
                const dataUrl = cv.toDataURL("image/jpeg", 0.78);
                const b64 = dataUrl.split(",")[1] || "";
                if (b64) frames.push({ b64, previewUrl: dataUrl });
              } catch {}
              rSeek();
            };
            vid.addEventListener("seeked", onSeek, { once: true });
            try { vid.currentTime = Math.min(dur - 0.05, Math.max(0, t)); } catch { rSeek(); }
          });
        }
        clearTimeout(timer);
        cleanup();
      };
    });
  }

  function fileToBase64(file) {
    return new Promise((resolve, reject) => {
      const reader = new FileReader();
      reader.onerror = () => reject(new Error("读取文件失败"));
      reader.onload = () => {
        const s = String(reader.result || "");
        resolve(s.includes(",") ? s.split(",", 2)[1] : s);
      };
      reader.readAsDataURL(file);
    });
  }

  function compressImageFile(file) {
    return new Promise((resolve) => {
      const reader = new FileReader();
      reader.onerror = () => resolve(null);
      reader.onload = () => {
        const img = new Image();
        img.onerror = () => resolve(null);
        img.onload = () => {
          const maxDim = 1280;
          let w = img.naturalWidth || img.width;
          let h = img.naturalHeight || img.height;
          if (w > maxDim || h > maxDim) {
            const sc = maxDim / Math.max(w, h);
            w = Math.max(1, Math.round(w * sc));
            h = Math.max(1, Math.round(h * sc));
          }
          const cv = document.createElement("canvas");
          cv.width = w; cv.height = h;
          const ctx = cv.getContext("2d");
          ctx.drawImage(img, 0, 0, w, h);
          const dataUrl = cv.toDataURL("image/jpeg", 0.82);
          const b64 = dataUrl.split(",")[1] || "";
          resolve(b64 ? { b64, previewUrl: dataUrl } : null);
        };
        img.src = String(reader.result || "");
      };
      reader.readAsDataURL(file);
    });
  }

  async function addUniversalFiles(fileList) {
    const files = Array.from(fileList || []).filter(Boolean);
    for (const f of files) {
      const mime = String(f.type || "").toLowerCase();
      const low = String(f.name || "").toLowerCase();
      const isImg = mime.startsWith("image/") || /\.(png|jpe?g|webp|gif|bmp)$/.test(low);
      const isVid = mime.startsWith("video/") || /\.(mp4|mov|mkv|avi|m4v|webm)$/.test(low);
      if (isImg) {
        if (state.pendingImages.length >= 4) { toast("单次最多附带 4 张图片/视频帧", "info"); continue; }
        const item = await compressImageFile(f);
        if (item) state.pendingImages.push(item);
        renderPendingImages();
      } else if (isVid) {
        toast(`正在提取视频关键帧：${f.name}…`);
        const frames = await extractVideoKeyframes(f);
        const room = Math.max(0, 4 - state.pendingImages.length);
        const added = frames.slice(0, room);
        state.pendingImages.push(...added);
        state.pendingAttachments.push({
          id: `vid_${Date.now()}`,
          filename: f.name,
          kind: "video",
          frames: added.length,
          text: `用户上传了视频文件「${f.name}」（${(f.size / 1048576).toFixed(1)} MB），已自动抽取 ${added.length} 张按时间分布的关键画面帧附在本次消息中，请结合这些画面连续分析视频内容。`,
          preview: `视频关键帧 × ${added.length}`,
          chars: 0,
        });
        renderPendingImages();
        toast(added.length ? `已提取 ${added.length} 帧视频画面` : "视频关键帧提取失败，可尝试 MP4 格式", added.length ? "ok" : "err");
      } else {
        if (state.pendingAttachments.length >= 6) { toast("单次最多附带 6 个文档/音频文件", "info"); continue; }
        if (f.size > 32 * 1024 * 1024) { toast(`${f.name} 超过 32 MB 限制`, "err"); continue; }
        try {
          toast(`正在解析附件：${f.name}…`);
          const b64 = await fileToBase64(f);
          const r = await api("/api/attachments/ingest", {
            method: "POST",
            body: JSON.stringify({ filename: f.name, mime: f.type || "", content_b64: b64 }),
          });
          if (!r || !r.ok) throw new Error(r?.error || "解析失败");
          state.pendingAttachments.push(r);
          renderPendingImages();
          toast(`已解析「${r.filename}」(${r.chars || 0} 字)`, "ok");
        } catch (err) {
          toast(`解析 ${f.name} 失败：${err?.message || err}`, "err");
        }
      }
    }
  }

  $("btn-chat-attach")?.addEventListener("click", () => $("chat-img-file")?.click());
  $("chat-img-file")?.addEventListener("change", async (e) => {
    await addUniversalFiles(e.target.files);
    e.target.value = "";
  });
  $("composer-input")?.addEventListener("paste", (e) => {
    const items = Array.from(e.clipboardData?.items || []);
    const files = items.filter((it) => it.kind === "file").map((it) => it.getAsFile()).filter(Boolean);
    if (files.length) addUniversalFiles(files);
  });
  const compCard = $("composer-card");
  if (compCard) {
    compCard.addEventListener("dragover", (e) => { e.preventDefault(); compCard.classList.add("drag-over"); });
    compCard.addEventListener("dragleave", () => compCard.classList.remove("drag-over"));
    compCard.addEventListener("drop", (e) => {
      e.preventDefault();
      compCard.classList.remove("drag-over");
      if (e.dataTransfer?.files?.length) addUniversalFiles(e.dataTransfer.files);
    });
  }

  async function sendPrompt(text, opts = {}) {
    const inp = $("composer-input");
    const extraImgs = Array.isArray(opts.extraImages) ? opts.extraImages : [];
    const rawImages = [...state.pendingImages.map((x) => x.b64), ...extraImgs].slice(0, 4);
    const rawAttachments = state.pendingAttachments.slice(0, 6);
    const content = (text || inp.value).trim() || (
      rawAttachments.length
        ? "请阅读并分析我上传的文件/音视频内容，提炼核心要点。"
        : (rawImages.length ? "请查看并分析我发送的图片/视频画面。" : "")
    );
    if (!content && !rawImages.length && !rawAttachments.length) return;
    if (!opts.isCall) { inp.value = ""; inp.style.height = "auto"; }
    state.pendingImages = [];
    state.pendingAttachments = [];
    renderPendingImages();
    if (!state.activeConvId) {
      const created = await api("/api/conversations", {
        method: "POST", body: JSON.stringify({ title: content.slice(0, 28), agent_id: state.selectedAgentId }),
      });
      await selectConversation(created.conversation.id);
    }
    state.pinnedToBottom = true;
    state.streamText = ""; state.streamReasoning = ""; state.streamSteps = [];
    state.ttsSpokenCursor = 0;
    const optimisticMeta = {};
    if (rawImages.length) optimisticMeta.image_count = rawImages.length;
    if (rawAttachments.length) optimisticMeta.attachments = rawAttachments;
    if (opts.isCall) optimisticMeta.is_call = true;
    state.messages.push({
      role: "user", content, steps: [],
      meta: optimisticMeta,
    });
    renderCommittedMessages();
    paintStreamSlot();
    setRunningUI(true);
    if (opts.showInSkydive) {
      const rb = $("sky-reply-box");
      rb.classList.remove("hidden"); rb.textContent = "正在看屏思考与执行…";
    }
    const sent = await api(`/api/conversations/${state.activeConvId}/send`, {
      method: "POST",
      body: JSON.stringify({
        content, agent_id: state.selectedAgentId, channel_id: state.selectedChannelId,
        attach_screen: Boolean(opts.attachScreen || state.attachScreen),
        images: rawImages,
        attachments: rawAttachments,
        is_call: Boolean(opts.isCall),
      }),
    });
    if (sent.error) {
      if (!opts.isCall && !inp.value) inp.value = content;
      toast(sent.error);
      await selectConversation(state.activeConvId, false);
    }
    refreshConversations();
  }

  // ── DSH-Go Style Engine Auth / Login Sheet ──
  let authSheetAgent = null;
  let authSheetProceed = null;

  function openAgentAuthSheet(agent, { onProceed = null } = {}) {
    authSheetAgent = agent;
    authSheetProceed = onProceed;
    const auth = agent.auth || {};
    const creds = auth.credentials || {};
    $("auth-sheet-title").textContent = `登录 ${agent.name}`;
    $("auth-sheet-status").textContent = auth.authenticated ? `已认证 · ${auth.label}` : (auth.label || "还没登录");
    if ($("auth-sheet-proto")) {
      const pTxt = agent.transport_label || (agent.builtin ? "内置 ReAct + MCP" : "CLI 无头子进程");
      $("auth-sheet-proto").textContent = pTxt;
      $("auth-sheet-proto").className = `tag-pill ${agent.transport === "acp_stdio" ? "ok" : "active"}`;
    }
    $("auth-opt-acc-title").textContent = auth.account_label || `用 ${agent.name} 账号登录`;
    $("auth-opt-acc-sub").textContent = auth.account_sub || "在浏览器或主机终端中完成官方授权";

    // Optional region selector (WorkBuddy CN/Global, Qoder Global/CN)
    const regions = Array.isArray(auth.regions) ? auth.regions : [];
    const regWrap = $("auth-region-wrap");
    const regBar = $("auth-region-bar");
    if (regWrap && regBar) {
      regWrap.classList.toggle("hidden", !regions.length);
      if (regions.length) {
        const curReg = creds.region || regions[0].value;
        regBar.innerHTML = regions.map((r) =>
          `<button type="button" class="effort-btn ${r.value === curReg ? "active" : ""}" data-auth-reg="${esc(r.value)}">${esc(r.label)}</button>`
        ).join("");
        regBar.querySelectorAll("[data-auth-reg]").forEach((btn) => {
          btn.onclick = async () => {
            const val = btn.dataset.authReg;
            const res = await api("/api/agents/credentials", {
              method: "POST",
              body: JSON.stringify({ agent_id: agent.id, region: val }),
            });
            if (res.ok && res.agents) {
              state.boot.agents = res.agents;
              const fresh = res.agents.find((x) => x.id === agent.id) || agent;
              openAgentAuthSheet(fresh, { onProceed: authSheetProceed });
              if (state.view === "agents") renderAgentsPage();
              toast(`已切换服务区：${btn.textContent}`, "ok");
            }
          };
        });
      }
    }

    // Optional Official PAT / Dedicated Token (WorkBuddy CODEBUDDY_API_KEY / Qoder PAT)
    const hasPatSupport = Boolean(auth.pat_label);
    const patRow = $("auth-opt-pat");
    if (patRow) patRow.classList.toggle("hidden", !hasPatSupport);
    if ($("auth-pat-drawer")) $("auth-pat-drawer").classList.add("hidden");
    if (hasPatSupport) {
      $("auth-opt-pat-title").textContent = auth.pat_label;
      $("auth-opt-pat-sub").textContent = creds.has_pat
        ? `已保存令牌 ${creds.pat_masked || "••••"}（点击更新或清除）`
        : (auth.pat_hint || "免浏览器直连，自动注入环境变量");
      $("auth-pat-hint").textContent = auth.pat_hint || "";
      $("auth-pat-secret").placeholder = auth.pat_placeholder || "粘贴官方令牌";
      $("auth-pat-secret").value = "";
      $("auth-pat-badge")?.classList.toggle("hidden", !creds.has_pat);
      $("btn-auth-pat-clear")?.classList.toggle("hidden", !creds.has_pat);
    }

    // Optional ACP vs CLI transport toggle
    const trWrap = $("auth-transport-wrap");
    if (trWrap) {
      trWrap.classList.toggle("hidden", !agent.acp_capable);
      if (agent.acp_capable) {
        const curTr = creds.transport || "cli";
        trWrap.querySelectorAll("[data-transport]").forEach((b) => {
          b.classList.toggle("active", b.dataset.transport === curTr);
        });
      }
    }

    $("auth-opt-term").classList.toggle("hidden", Boolean(agent.builtin));
    $("auth-opt-term-sub").textContent = auth.login_cmd
      ? `在主机运行 ${auth.login_cmd} 登录一次，之后的对话都能用`
      : "登录一次，之后的对话都能用";
    $("auth-key-drawer").classList.add("hidden");
    $("auth-key-url").value = auth.default_url || "";
    $("auth-key-model").value = auth.default_model || "";
    $("auth-key-secret").value = "";
    $("btn-auth-still-use").textContent = auth.authenticated ? `使用 ${agent.name}` : "仍然使用";
    $("agent-auth-sheet").classList.remove("hidden");
  }

  $("btn-auth-sheet-close").onclick = () => $("agent-auth-sheet").classList.add("hidden");
  $("agent-auth-sheet").onclick = (e) => {
    if (e.target === $("agent-auth-sheet")) $("agent-auth-sheet").classList.add("hidden");
  };
  $("auth-opt-pat")?.addEventListener("click", () => {
    $("auth-pat-drawer").classList.toggle("hidden");
    if (!$("auth-pat-drawer").classList.contains("hidden")) $("auth-pat-secret").focus();
  });
  $("btn-auth-pat-cancel")?.addEventListener("click", () => $("auth-pat-drawer").classList.add("hidden"));
  $("btn-auth-pat-save")?.addEventListener("click", async () => {
    if (!authSheetAgent) return;
    const tok = $("auth-pat-secret").value.trim();
    if (!tok) { toast("请粘贴官方 PAT / API Key", "err"); return; }
    const r = await api("/api/agents/credentials", {
      method: "POST",
      body: JSON.stringify({ agent_id: authSheetAgent.id, pat_token: tok }),
    });
    if (!r.ok) { toast(r.error || "保存失败", "err"); return; }
    if (r.agents) state.boot.agents = r.agents;
    const fresh = (r.agents || []).find((x) => x.id === authSheetAgent.id) || authSheetAgent;
    toast(`已保存 ${authSheetAgent.name} 官方令牌`, "ok");
    if (state.view === "agents") renderAgentsPage();
    if (authSheetProceed) {
      $("agent-auth-sheet").classList.add("hidden");
      authSheetProceed();
    } else {
      openAgentAuthSheet(fresh, { onProceed: authSheetProceed });
    }
  });
  $("btn-auth-pat-clear")?.addEventListener("click", async () => {
    if (!authSheetAgent) return;
    const r = await api("/api/agents/credentials", {
      method: "POST",
      body: JSON.stringify({ agent_id: authSheetAgent.id, clear_pat: true }),
    });
    if (r.ok && r.agents) {
      state.boot.agents = r.agents;
      const fresh = r.agents.find((x) => x.id === authSheetAgent.id) || authSheetAgent;
      openAgentAuthSheet(fresh, { onProceed: authSheetProceed });
      if (state.view === "agents") renderAgentsPage();
      toast(`已清除 ${authSheetAgent.name} 官方令牌`);
    }
  });
  document.querySelectorAll("#auth-transport-bar [data-transport]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      if (!authSheetAgent) return;
      const tr = btn.dataset.transport;
      const r = await api("/api/agents/credentials", {
        method: "POST",
        body: JSON.stringify({ agent_id: authSheetAgent.id, transport: tr }),
      });
      if (r.ok && r.agents) {
        state.boot.agents = r.agents;
        const fresh = r.agents.find((x) => x.id === authSheetAgent.id) || authSheetAgent;
        openAgentAuthSheet(fresh, { onProceed: authSheetProceed });
        if (state.view === "agents") renderAgentsPage();
        toast(tr === "acp" ? "已切换为标准 ACP (JSON-RPC) 接入" : "已切换为 CLI 无头模式（稳健默认）", "ok");
      }
    });
  });
  $("auth-opt-key").onclick = () => {
    $("auth-key-drawer").classList.toggle("hidden");
    if (!$("auth-key-drawer").classList.contains("hidden")) $("auth-key-secret").focus();
  };
  $("btn-auth-key-cancel").onclick = () => $("auth-key-drawer").classList.add("hidden");
  $("btn-auth-key-save").onclick = async () => {
    if (!authSheetAgent) return;
    const apiKey = $("auth-key-secret").value.trim();
    if (!apiKey) { toast("请粘贴 API Key", "err"); return; }
    const auth = authSheetAgent.auth || {};
    const r = await api("/api/agents/auth-key", {
      method: "POST",
      body: JSON.stringify({
        agent_id: authSheetAgent.id,
        api_key: apiKey,
        base_url: $("auth-key-url").value.trim() || auth.default_url || "",
        model: $("auth-key-model").value.trim() || auth.default_model || "",
        kind: auth.key_kind || "openai_compat",
        make_active: authSheetAgent.id === "elara",
      }),
    });
    if (!r.ok) { toast(r.error || "保存失败", "err"); return; }
    state.boot.channels = r.channels;
    state.boot.agents = r.agents;
    $("agent-auth-sheet").classList.add("hidden");
    toast(`已为 ${authSheetAgent.name} 配置 API Key`, "ok");
    if (authSheetProceed) authSheetProceed();
    else if (state.view === "agents") renderAgentsPage();
  };
  $("btn-auth-opt-acc").onclick = async () => {
    if (!authSheetAgent) return;
    if (authSheetAgent.id === "elara" || authSheetAgent.id === "dsh") {
      $("agent-auth-sheet").classList.add("hidden");
      $("btn-acc-action").click();
      return;
    }
    const r = await api("/api/agents/auth-terminal", {
      method: "POST",
      body: JSON.stringify({ agent_id: authSheetAgent.id }),
    });
    toast(r.message, r.ok ? "ok" : "err");
  };
  $("btn-auth-opt-term").onclick = async () => {
    if (!authSheetAgent) return;
    const r = await api("/api/agents/auth-terminal", {
      method: "POST",
      body: JSON.stringify({ agent_id: authSheetAgent.id }),
    });
    toast(r.message, r.ok ? "ok" : "err");
  };
  $("btn-auth-sheet-refresh").onclick = async () => {
    if (!authSheetAgent) return;
    const r = await api("/api/agents?refresh=1");
    if (r.agents) state.boot.agents = r.agents;
    const fresh = (state.boot.agents || []).find((x) => x.id === authSheetAgent.id);
    if (fresh) {
      openAgentAuthSheet(fresh, { onProceed: authSheetProceed });
      toast(fresh.auth?.authenticated ? `${fresh.name} 认证已就绪 ✓` : "仍未检测到登录凭据", fresh.auth?.authenticated ? "ok" : "info");
    }
  };
  $("btn-auth-sheet-verify")?.addEventListener("click", async () => {
    if (!authSheetAgent) return;
    const btn = $("btn-auth-sheet-verify");
    btn.disabled = true; btn.textContent = "实测中…";
    try {
      const r = await api("/api/agents/verify-auth", {
        method: "POST",
        body: JSON.stringify({ agent_id: authSheetAgent.id }),
      });
      if (r.agents) state.boot.agents = r.agents;
      const fresh = (state.boot.agents || []).find((x) => x.id === authSheetAgent.id) || authSheetAgent;
      openAgentAuthSheet(fresh, { onProceed: authSheetProceed });
      if (state.view === "agents") renderAgentsPage();
      toast(r.message || (r.ok ? "实测连通成功 ✓" : "尚未完成 CLI 登录"), r.ok ? "ok" : "info");
    } finally {
      btn.disabled = false; btn.textContent = "🧪 实测连通";
    }
  });
  $("btn-auth-still-use").onclick = () => {
    $("agent-auth-sheet").classList.add("hidden");
    if (authSheetProceed) authSheetProceed();
  };

  // ── Model & Thinking Effort Bottom Sheet (Per-Engine Models + Credits/Quota!) ──
  function openModelSheet() {
    updateRouteUI();
    const curEff = state.boot?.settings?.thinking_effort || "high";
    document.querySelectorAll("#effort-bar .effort-btn").forEach((b) => {
      b.classList.toggle("active", b.dataset.effort === curEff);
    });
    const curSteps = Number(state.boot?.settings?.max_tool_steps || 24);
    document.querySelectorAll("#steps-bar .effort-btn").forEach((b) => {
      b.classList.toggle("active", Number(b.dataset.steps) === curSteps);
    });

    const curAgent = (state.boot?.agents || []).find((x) => x.id === state.selectedAgentId) || { id: "elara", name: "ELARA Omni", builtin: true };
    const isExtEngine = !curAgent.builtin && curAgent.id !== "elara";
    const isNonDsExt = isExtEngine && curAgent.id !== "dsh";

    const qStrip = $("sheet-agents-quick");
    if (qStrip) {
      qStrip.innerHTML = "";
      for (const a of (state.boot?.agents || []).filter(isHealthy)) {
        const authed = Boolean(a.auth?.authenticated);
        const expired = Boolean(a.auth?.expired);
        const pill = document.createElement("button");
        pill.type = "button";
        pill.className = `sheet-eng-pill ${a.id === state.selectedAgentId ? "active" : ""} ${!authed ? "is-warn" : ""}`;
        pill.innerHTML = `<span class="sheet-eng-dot"></span><span>${esc(a.name)}${expired ? " (过期)" : (!authed ? " (需登录)" : "")}</span>`;
        pill.onclick = () => {
          const applyQuick = () => {
            state.selectedAgentId = a.id;
            updateEngineBadges();
            openModelSheet();
          };
          if (!authed) {
            $("model-sheet").classList.add("hidden");
            openAgentAuthSheet(a, { onProceed: applyQuick });
          } else {
            applyQuick();
          }
        };
        qStrip.appendChild(pill);
      }
    }

    const engWrap = $("sheet-engine-models-wrap");
    const dsWrap = $("sheet-ds-only-wrap");
    const chWrap = $("sheet-channels-wrap");
    if (engWrap) engWrap.classList.toggle("hidden", !isExtEngine);
    if (dsWrap) dsWrap.classList.toggle("hidden", isNonDsExt);
    if (chWrap) chWrap.classList.toggle("hidden", isNonDsExt);

    if (isExtEngine && engWrap) {
      const q = curAgent.quota || {};
      const models = Array.isArray(curAgent.models) ? curAgent.models : [];
      const curChoice = getAgentModelChoice(curAgent);
      if ($("sheet-engine-models-title")) {
        $("sheet-engine-models-title").textContent = `${curAgent.name} · 积分与可选模型（${models.length} 个）`;
      }
      const qBox = $("sheet-engine-quota");
      if (qBox) {
        const authTxt = curAgent.auth?.authenticated
          ? `<span class="tag-pill ok">${esc(curAgent.auth?.label || "已认证")}</span>`
          : '<span class="tag-pill warn">尚未登录</span>';
        const linkHtml = q.console_url
          ? `<a class="act-pill soft" style="height:26px;font-size:11.5px;text-decoration:none;" href="${esc(q.console_url)}" target="_blank" rel="noopener">${esc(q.console_label || "查看积分余额 ↗")}</a>`
          : "";
        qBox.innerHTML = `
          <div class="engine-quota-top">
            <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;">
              ${agentAvatarHtml(curAgent, 26)}
              <span class="engine-quota-summary">${esc(q.summary || `${curAgent.name} 可用模型目录`)}</span>
              ${authTxt}
            </div>
            ${linkHtml}
          </div>
          ${q.detail ? `<div class="engine-quota-detail">${esc(q.detail)}</div>` : ""}
        `;
      }
      const emBox = $("sheet-engine-models");
      if (emBox) {
        emBox.innerHTML = "";
        for (const m of models) {
          const active = curChoice && curChoice.id === m.id;
          const row = document.createElement("div");
          row.className = "group-row no-ico clickable";
          const credHtml = m.credits
            ? `<span class="credit-pill ${m.free ? "free" : ""}">${esc(m.credits)}</span>`
            : "";
          const ctxTxt = m.context_window ? `${fmtTok(m.context_window)} 上下文` : "";
          const cleanDesc = stripCtxDup(m.desc);
          const subParts = [m.id, ctxTxt, cleanDesc].filter(Boolean);
          row.innerHTML = `
            <div class="row-body">
              <div class="row-title">${esc(m.name || m.id)} ${active ? '<span class="tag-pill active">使用中</span>' : ""} ${credHtml}</div>
              <div class="row-sub">${esc(subParts.join(" · "))}</div>
            </div>
            <span class="chev">›</span>
          `;
          row.onclick = async () => {
            const r = await api("/api/agents/credentials", {
              method: "POST",
              body: JSON.stringify({ agent_id: curAgent.id, model: m.id }),
            });
            if (r?.ok && r.agents) {
              state.boot.agents = r.agents;
              updateEngineBadges();
              $("model-sheet").classList.add("hidden");
              toast(`已切换 ${curAgent.name} 模型：${m.name || m.id}${m.credits ? `（${m.credits}）` : ""}`, "ok");
            } else {
              toast(r?.error || "切换模型失败", "err");
            }
          };
          emBox.appendChild(row);
        }
        if (!models.length) {
          emBox.innerHTML = '<div class="group-row no-ico"><div class="row-sub">该引擎使用默认模型配置。</div></div>';
        }
      }
    }

    const curCh = (state.boot?.channels || []).find((c) => c.id === state.selectedChannelId);
    const dsModels = state.boot?.account?.models || [];
    const dmBox = $("sheet-ds-models");
    dmBox.innerHTML = "";
    for (const m of dsModels) {
      const active = curCh && curCh.model === m.id && (curCh.base_url || "").includes("deepseek");
      const row = document.createElement("div");
      row.className = "group-row no-ico clickable";
      const badgeClean = stripCtxDup(m.badge) || "通用";
      const ctxPart = m.context_window ? `${fmtTok(m.context_window)} 上下文` : "";
      const subLine = [m.id, ctxPart, badgeClean].filter(Boolean).join(" · ");
      row.innerHTML = `
        <div class="row-body">
          <div class="row-title">${esc(m.name)} ${active ? '<span class="tag-pill active">使用中</span>' : ""}</div>
          <div class="row-sub">${esc(subLine)}</div>
        </div>
        <span class="chev">›</span>
      `;
      row.onclick = async () => {
        const dsCh = (state.boot?.channels || []).find((c) => (c.base_url || "").includes("deepseek"));
        const r = await api("/api/models/select", {
          method: "POST",
          body: JSON.stringify({ channel_id: dsCh ? dsCh.id : state.selectedChannelId, model: m.id }),
        });
        state.boot.channels = r.channels;
        state.boot.active_channel_id = r.active_channel_id;
        state.selectedChannelId = r.active_channel_id;
        updateEngineBadges();
        $("model-sheet").classList.add("hidden");
        toast(`已切换模型：${m.name}`, "ok");
      };
      dmBox.appendChild(row);
    }

    const sa = $("sheet-agents");
    sa.innerHTML = "";
    for (const a of state.boot?.agents || []) {
      const ok = isHealthy(a);
      const broken = a.installed && !a.builtin && !a.version;
      const authed = Boolean(a.auth?.authenticated);
      const authPill = ok
        ? (authed ? '<span class="tag-pill ok">已认证</span>' : '<span class="tag-pill warn">需登录</span>')
        : "";
      const mCnt = Array.isArray(a.models) && a.models.length ? ` · ${a.models.length} 模型` : "";
      const row = document.createElement("div");
      row.className = "group-row clickable";
      row.innerHTML = `
        ${agentAvatarHtml(a, 34)}
        <div class="row-body">
          <div class="row-title">${esc(a.name)} ${a.id === state.selectedAgentId ? '<span class="tag-pill active">当前</span>' : ""} ${authPill}</div>
          <div class="row-sub">${ok ? `${esc(a.auth?.label || "已就绪")} · ${esc(a.version)}${mCnt}` : broken ? "安装不完整 · 点去重装" : "未安装（去 Agent 中心安装）"}</div>
        </div>
        <span class="chev">›</span>
      `;
      row.onclick = () => {
        if (!ok) { $("model-sheet").classList.add("hidden"); setView("agents"); return; }
        const applySwitch = () => {
          state.selectedAgentId = a.id;
          updateEngineBadges();
          toast(`当前引擎：${a.name}${a.models?.length ? "（可在上方任选模型）" : ""}`, "ok");
          // Keep sheet open so user can immediately inspect credits & pick that engine's model!
          openModelSheet();
        };
        if (!authed) {
          $("model-sheet").classList.add("hidden");
          openAgentAuthSheet(a, { onProceed: applySwitch });
        } else {
          applySwitch();
        }
      };
      sa.appendChild(row);
    }

    const sc = $("sheet-channels");
    sc.innerHTML = "";
    for (const c of state.boot?.channels || []) {
      const row = document.createElement("div");
      row.className = "group-row no-ico clickable";
      row.innerHTML = `
        <div class="row-body">
          <div class="row-title">${esc(c.name)} ${c.id === state.selectedChannelId ? '<span class="tag-pill active">当前渠道</span>' : ""}</div>
          <div class="row-sub">${esc(c.model)} · ${c.has_key ? "已认证" : (state.boot?.account?.signed_in && (c.base_url || "").includes("deepseek") ? "官方账号已登录" : "未填 Key")}</div>
        </div>
      `;
      row.onclick = async () => {
        state.selectedChannelId = c.id;
        await api("/api/channels/activate", { method: "POST", body: JSON.stringify({ id: c.id }) });
        state.boot.active_channel_id = c.id;
        updateEngineBadges();
        $("model-sheet").classList.add("hidden");
        toast(`已切换渠道：${c.name}`, "ok");
      };
      sc.appendChild(row);
    }
    $("model-sheet").classList.remove("hidden");
  }
  window.__elaraOpenModelSheet = openModelSheet;

  const hive = window.createHiveView({
    $, api, esc, state, isHealthy, toast, openDialog, refresh: refreshConversations,
    openConversation(id) { setView("chat"); selectConversation(id); },
    manage() { setView("agents"); },
    sendToDevHub: sendToDevHubApproval,
    resolveDevhubUrl,
  });
  const capabilityLab=window.createCapabilityLab({
    $,api,esc,toast,openDialog,state,
    openConversation(id) { setView("chat"); selectConversation(id); },
  });
  const selfEvolve=window.createSelfEvolve({$,api,esc,state,toast,openDialog});
  const station=window.createStation({$,state,esc,api,setView,hive,selectConversation,isHealthy,toast,resolveDevhubUrl});
  function openHiveSheet() { hive.sheet(); }

  const skydive = window.createSkydive({ $, api, esc, state, toast, enhanceSelects, sendPrompt });
  const {
    setSkyOrbState, stopTtsAudio, flushSkydiveStreamTts, speakText,
    startVoiceListen, syncSkydiveStatus, startSkydivePoll,
  } = skydive;

  const companionPlanner = window.createCompanionPlanner
    ? window.createCompanionPlanner({ $, api, esc, state, toast, openDialog, saveSetting, sendPrompt, setView })
    : null;

  const botsHub = window.createBotsHub
    ? window.createBotsHub({
        $, api, esc, state, toast, openDialog, setView, selectConversation, refreshConversations,
      })
    : null;

  function syncActiveAvatarGlobally(av) {
    const ico = avatarsHub?.iconSrc ? avatarsHub.iconSrc(av) : (av?.icon_url || "/vendor/posters/elara_head.jpg?v=2");
    if ($("chat-av-mini")) $("chat-av-mini").src = ico;
    if ($("chat-av-name")) $("chat-av-name").textContent = av?.name || "艾拉拉";
    const heroImg = document.querySelector("#empty-hero .hero-logo");
    if (heroImg) heroImg.src = ico;
    const brandImg = document.querySelector("#btn-brand-home .brand-avatar");
    if (brandImg) brandImg.src = ico;
    document.querySelectorAll('.pln-brief-avatar, .cmp-cloud-mascot, img[data-elara-av="1"], .rig-top-av').forEach((img) => { img.src = ico; });
    if ($("sky-voice-sel") && av?.voice_id && [...$("sky-voice-sel").options].some((o) => o.value === av.voice_id)) {
      $("sky-voice-sel").value = av.voice_id;
    }
    callStage?.syncActiveAvatar?.(av);
    if (state.boot?.settings && av?.name && state.boot.settings.companion_name !== av.name) {
      state.boot.settings.companion_name = av.name;
      companionPlanner?.syncWidget?.();
    }
  }

  const avatarsHub = window.createAvatarsHub
    ? window.createAvatarsHub({
        $, api, esc, state, toast, openDialog, resolveDevhubUrl,
        onActiveChanged: syncActiveAvatarGlobally,
        onStartCall: (m) => callStage?.openCall?.({ mode: m }),
      })
    : null;

  const callStage = window.createCallStage
    ? window.createCallStage({
        $, api, esc, state, toast, sendPrompt, skydive,
        getActiveAvatar: () => avatarsHub?.getActive?.() || state.boot?.active_avatar,
        openAvatarPicker: () => avatarsHub?.openQuickPicker?.(),
      })
    : null;

  $("btn-chat-voice-call")?.addEventListener("click", () => callStage?.openCall?.({ mode: "voice" }));
  $("btn-chat-video-call")?.addEventListener("click", () => callStage?.openCall?.({ mode: "video" }));
  $("btn-chat-avatar-pill")?.addEventListener("click", () => avatarsHub?.openQuickPicker?.());
  window.__elaraOpenView = (v, opts) => { if (v) setView(v, opts); };

  const features = window.createFeatures({
    $, api, esc, state, toast, fmtTime, enhanceSelects, bootstrap, setView,
    selectConversation, toggleInspector, openHiveSheet, setBillingRoute,
    saveSetting, renderAccountUI, updateRouteUI, resolveDevhubUrl,
    sendToDevHubApproval, station,
  });
  const {
    renderApiHubPage, openHubEditor, openCmdPalette, renderCmdResults,
    showFeaturesHome, renderFeaturesHeader, openFeatureSubpage, loadFileBrowser,
  } = features;

  // ── Agent Center & Official DSH Deep Bridge ──
  function renderDshBridgeCard(st) {
    const d = st || state.boot?.dsh_bridge || {};
    const tag = $("dsh-daemon-tag");
    const btn = $("btn-dsh-toggle");
    const openLink = $("btn-dsh-open");
    if (d.daemon_running) {
      tag.textContent = "运行中 :8766";
      tag.className = "tag-pill ok";
      btn.textContent = "停止";
      btn.className = "act-pill danger";
      openLink.href = d.daemon_url || "http://127.0.0.1:8766";
      openLink.classList.remove("hidden");
    } else {
      tag.textContent = d.healthy ? `已就绪 ${d.version}` : "待安装 CLI";
      tag.className = `tag-pill ${d.healthy ? "active" : ""}`;
      btn.textContent = "启动";
      btn.className = "act-pill soft";
      openLink.classList.add("hidden");
    }
    $("dsh-sched-sub").textContent = `当前 ${d.active_schedule_count || 0} / ${d.schedule_count || 0} 条定时任务运行中`;
  }

  async function renderAgentsPage() {
    const [data, dshRes] = await Promise.all([api("/api/agents"), api("/api/dsh/status")]);
    state.boot.agents = data.agents;
    if (state.view==="agents") capabilityLab.show(data.agents);
    state.boot.dsh_bridge = dshRes.dsh_bridge;
    state.boot.schedules = dshRes.schedules;
    renderDshBridgeCard(dshRes.dsh_bridge);
    const activeRuns = Array.isArray(data.active_runs) ? data.active_runs : [];
    const hiveCnt = Number(data.running_hive_count ?? activeRuns.filter((r) => r.is_hive).length);
    const singleCnt = activeRuns.filter((r) => !r.is_hive).length;
    const syncAt = data.checked_at || new Date().toTimeString().slice(0, 8);
    $("hive-active-count").textContent = singleCnt
      ? `蜂巢 ${hiveCnt} 运行中 · 另 ${singleCnt} 单会话 (${syncAt})`
      : `蜂巢 ${hiveCnt} 运行中 (${syncAt})`;
    const runByAgent = Object.create(null);
    for (const run of activeRuns) {
      if (run.agent_id && !runByAgent[run.agent_id]) runByAgent[run.agent_id] = run;
    }

    const cl = $("channels-list");
    cl.innerHTML = "";
    for (const c of state.boot.channels) {
      const active = c.id === state.boot.active_channel_id;
      const row = document.createElement("div");
      row.className = "group-row no-ico";
      row.innerHTML = `
        <div class="row-body">
          <div class="row-title">${esc(c.name)} ${active ? '<span class="tag-pill active">使用中</span>' : ""}</div>
          <div class="row-sub">${esc(c.model)} · ${c.has_key ? "Key 已配" : "未填 Key"}</div>
        </div>
        <div class="row-tail">
          ${!active ? '<button class="act-pill soft" data-act="use">启用</button>' : ""}
          <button class="act-pill neutral" data-act="edit">编辑</button>
          <button class="act-pill neutral" data-act="test">测试</button>
        </div>
      `;
      row.querySelector('[data-act="use"]')?.addEventListener("click", async () => {
        await api("/api/channels/activate", { method: "POST", body: JSON.stringify({ id: c.id }) });
        await bootstrap(); renderAgentsPage();
        toast(`已切换至 ${c.name}`, "ok");
      });
      row.querySelector('[data-act="edit"]')?.addEventListener("click", () => openChannelEditor(c));
      row.querySelector('[data-act="test"]')?.addEventListener("click", async (ev) => {
        ev.target.textContent = "测试中";
        const r = await api("/api/channels/test", { method: "POST", body: JSON.stringify({ id: c.id }) });
        ev.target.textContent = r.ok ? "连通" : "失败";
        toast(r.message, r.ok ? "ok" : "err");
      });
      cl.appendChild(row);
    }

    const cp = $("channel-presets");
    cp.innerHTML = "";
    for (const [k, p] of Object.entries(state.boot.channel_presets || {})) {
      const b = document.createElement("button");
      b.className = "eng-pill";
      b.textContent = p.name.split("（")[0];
      b.onclick = () => {
        state.editingChannelId = k;
        $("ch-name").value = p.name; $("ch-kind").value = p.kind;
        $("ch-url").value = p.base_url; $("ch-model").value = p.model;
        $("ch-vision").checked = p.model.includes("flash") || p.kind === "anthropic" || p.model.includes("4o");
      };
      cp.appendChild(b);
    }

    const defSel = $("set-default-agent");
    defSel.innerHTML = "";
    for (const a of data.agents) {
      if (!isHealthy(a)) continue;
      const o = document.createElement("option");
      o.value = a.id; o.textContent = a.name;
      if (a.id === state.boot.settings.default_agent) o.selected = true;
      defSel.appendChild(o);
    }

    const renderAgentGroup = (containerId, list) => {
      const box = $(containerId);
      box.innerHTML = "";
      for (const a of list) {
        const isDef = a.id === state.boot.settings.default_agent;
        const broken = a.installed && !a.builtin && !a.version;
        const authed = Boolean(a.auth?.authenticated);
        const expired = Boolean(a.auth?.expired);
        const mChoice = !a.builtin ? getAgentModelChoice(a) : null;
        const modelChip = mChoice ? `<span class="tag-pill">${esc(mChoice.name)}</span>` : "";
        const subTxt = a.builtin
          ? `ELARA Omni 自带 · v${a.version} · ${a.auth?.label || ""}`
          : a.installing ? "后台安装中…"
            : broken ? "安装不完整 · 建议重装"
              : a.installed ? `${a.version} · ${a.auth?.label || "已安装"}`
                : (a.auth?.authenticated ? `未安装 CLI · ${a.auth.label}` : "未安装 · 点安装即可接入");
        const protoTag = a.transport_label
          ? `<span class="tag-pill agent-proto-tag ${a.transport === "acp_stdio" ? "ok" : ""}">${esc(a.transport_label)}</span>`
          : "";
        const authBtnHtml = (!a.installing && !a.builtin && (a.installed || a.auth?.pat_label))
          ? `<button class="act-pill ${expired ? "primary" : (authed ? "neutral" : (a.installed ? "primary" : "neutral"))}" data-act="auth">${expired ? "重新登录" : (authed ? "认证" : (a.installed ? "去登录" : "配置"))}</button>`
          : "";
        const pickModelHtml = (!a.installing && a.installed && !broken && (a.builtin || (Array.isArray(a.models) && a.models.length)))
          ? '<button class="act-pill neutral" data-act="model">选模型</button>'
          : "";
        const tailHtml = a.builtin
          ? `${pickModelHtml}${isDef ? '<span class="tag-pill active">使用中</span>' : '<button class="act-pill soft" data-act="use">启用</button>'}`
          : a.installing ? '<span class="tag-pill warn">安装中</span>'
            : (!a.installed || broken) ? `${authBtnHtml}<button class="act-pill soft" data-act="install">${broken ? "重装" : "安装"}</button>`
              : `${pickModelHtml}${authBtnHtml}${isDef ? '<span class="tag-pill active">使用中</span>' : '<button class="act-pill soft" data-act="use">启用</button>'}`;

        const activeRun = runByAgent[a.id];
        const busyJumpHtml = activeRun?.conv_id
          ? `<div style="margin-top:5px;"><button type="button" class="busy-jump-btn" data-jump-conv="${esc(activeRun.conv_id)}">⚡ 运行中：查看当前任务（${esc(String(activeRun.title || "对话").slice(0, 16))}）↗</button></div>`
          : "";
        const row = document.createElement("div");
        row.className = "group-row is-agent-row";
        row.innerHTML = `
          <div class="agent-row-main">
            ${agentAvatarHtml(a)}
            <div class="row-body">
              <div class="row-title">${esc(a.name)} ${modelChip} ${protoTag}</div>
              <div class="row-sub" ${expired ? 'style="color:var(--warn);font-weight:600;"' : ""}>${esc(subTxt)}</div>
              ${busyJumpHtml}
              ${a.install_log ? `<pre class="term-box" style="max-height:84px;margin-top:6px;">${esc(a.install_log)}</pre>` : ""}
            </div>
          </div>
          <div class="row-tail agent-row-acts">${tailHtml}</div>
        `;
        row.querySelector('[data-act="model"]')?.addEventListener("click", () => {
          state.selectedAgentId = a.id;
          updateEngineBadges();
          openModelSheet();
        });
        row.querySelector("[data-jump-conv]")?.addEventListener("click", (ev) => {
          const cid = ev.currentTarget.dataset.jumpConv;
          if (cid) { setView("chat"); selectConversation(cid); }
        });
        row.querySelector('[data-act="auth"]')?.addEventListener("click", () => {
          openAgentAuthSheet(a, {
            onProceed: a.installed
              ? async () => {
                  await api("/api/settings", { method: "POST", body: JSON.stringify({ default_agent: a.id }) });
                  state.selectedAgentId = a.id;
                  await bootstrap();
                  renderAgentsPage();
                  toast(`已切换至 ${a.name}`, "ok");
                }
              : null,
          });
        });
        row.querySelector('[data-act="use"]')?.addEventListener("click", async () => {
          if (!authed && !a.builtin) {
            openAgentAuthSheet(a, {
              onProceed: async () => {
                await api("/api/settings", { method: "POST", body: JSON.stringify({ default_agent: a.id }) });
                state.selectedAgentId = a.id;
                await bootstrap();
                renderAgentsPage();
                toast(`已设为默认引擎：${a.name}`, "ok");
              },
            });
            return;
          }
          await api("/api/settings", { method: "POST", body: JSON.stringify({ default_agent: a.id }) });
          state.selectedAgentId = a.id;
          await bootstrap(); renderAgentsPage();
          toast(`已设为默认引擎：${a.name}`, "ok");
        });
        row.querySelector('[data-act="install"]')?.addEventListener("click", async () => {
          const r = await api("/api/agents/install", { method: "POST", body: JSON.stringify({ agent_id: a.id }) });
          toast(r.message, r.ok ? "ok" : "err");
          renderAgentsPage();
        });
        box.appendChild(row);
      }
    };
    renderAgentGroup("primary-agents-card", data.agents.filter((a) => a.group === "primary"));
    renderAgentGroup("more-agents-card", data.agents.filter((a) => a.group !== "primary"));

    $("set-idle-min").value = String(state.boot.settings.idle_reclaim_minutes || 10);
    $("set-max-agents").value = String(state.boot.settings.max_concurrent_agents || 2);
    enhanceSelects($("view-agents"));
    renderActiveNowCards();
  }

  function openChannelEditor(c) {
    $("channel-editor").classList.remove("hidden");
    state.editingChannelId = c ? c.id : "";
    $("ch-name").value = c ? c.name : "";
    $("ch-kind").value = c ? c.kind : "openai_compat";
    $("ch-url").value = c ? c.base_url : "";
    $("ch-model").value = c ? c.model : "";
    $("ch-key").value = "";
    $("ch-proxy").value = c ? c.proxy_url : "";
    $("ch-vision").checked = c ? Boolean(c.supports_vision) : true;
  }

  // All Features, File Browser & Schedules live in features.js

  // ── Settings Page (QR cached per token -> zero QR blank flash!) ──
  function renderSettingsPage() {
    const s = state.boot.settings;
    const evo = state.boot.evolution;
    renderAccountUI(state.boot.account);
    $("set-evo-tag").textContent = `Lv.${evo.level} · ${evo.xp} XP`;
    $("set-engine-line").textContent = `本机引擎 · 运行中 · ELARA Omni v${state.boot.version}`;
    const pairTok = state.boot.host.pairing_token || "";
    if (state.lastQrToken !== pairTok) {
      state.lastQrToken = pairTok;
      const tok = state.token ? `?token=${encodeURIComponent(state.token)}&v=${encodeURIComponent(pairTok)}` : `?v=${encodeURIComponent(pairTok)}`;
      $("pair-qr-img").src = `/api/pair-qr.svg${tok}`;
      if ($("apk-qr-img")) $("apk-qr-img").src = `/api/apk-qr.svg${tok}`;
    }
    $("pair-url-code").textContent = state.boot.host.pair_url;
    if (state.boot.host.short_pin && $("pair-pin-code")) {
      const p = String(state.boot.host.short_pin);
      $("pair-pin-code").textContent = p.length === 6 ? `${p.slice(0, 3)} ${p.slice(3)}` : p;
    }
    refreshApkRelayCard().catch(() => {});
    refreshLanDoctor().catch(() => {});
    $("set-cur-agent-lbl").textContent = s.default_agent || "elara";
    $("set-perm").value = s.permission_mode;
    if ($("set-max-steps")) {
      const ms = String(Number(s.max_tool_steps || 24));
      if (![...$("set-max-steps").options].some((o) => o.value === ms)) {
        const opt = document.createElement("option");
        opt.value = ms; opt.textContent = `${ms} 步 · 自定义`;
        $("set-max-steps").appendChild(opt);
      }
      $("set-max-steps").value = ms;
    }
    $("set-preset").value = s.agent_preset || "standard";
    $("set-cua").checked = Boolean(s.computer_control_enabled);
    $("set-web").checked = Boolean(s.web_search_enabled);
    if ($("set-ws-lbl")) $("set-ws-lbl").textContent = s.default_workspace || "~";
    $("set-theme").value = s.theme || "mist_blue";
    if ($("set-start-page")) $("set-start-page").value = s.start_page || "auto";
    if ($("set-fullscreen")) {
      $("set-fullscreen").checked = window.ElaraSystemBars?.setImmersive
        ? localStorage.getItem("elara_immersive") === "1"
        : Boolean(document.fullscreenElement);
    }
    $("set-collapse").checked = Boolean(s.collapse_process_on_done);
    if ($("set-voice-sound")) $("set-voice-sound").checked = s.voice_sound_feedback !== false;
    $("set-ota-url").value = s.ota_manifest_url || "";
    $("about-ver").textContent = `${buildVersionTag(state.boot)} · ${state.boot.host.lan_url}`;
    enhanceSelects($("view-settings"));
    updateEngineBadges();
  }

  async function refreshLanDoctor() {
    const box = $("lan-diag-box");
    if (!box || window.__ELARA_STANDALONE__) return;
    try {
      const d = await api("/api/network/diagnose");
      box.classList.remove("hidden");
      const hasThirdParty = Boolean(d.third_party_firewall);
      const blocked = !d.firewall_allowed || hasThirdParty;
      box.classList.toggle("is-warn", blocked);
      box.classList.toggle("is-ok", !blocked);
      $("lan-diag-title").textContent = !d.firewall_allowed
        ? `⚠ 检测到 Windows 防火墙拦截手机连接（${d.lan_ip}:${d.http_port}）`
        : (hasThirdParty
          ? `⚠ 检测到第三方防火墙「${d.third_party_firewall}」可能拦截局域网（${d.lan_ip}:${d.http_port}）`
          : `✓ 局域网端口已放行（${d.lan_ip}:${d.http_port}）`);
      $("lan-diag-sub").textContent = (d.issues && d.issues.length)
        ? d.issues.join(" ")
        : "同一 Wi-Fi 或手机热点下可直接扫码或输入 6 位短码秒连本机。";
      $("btn-fix-lan-fw")?.classList.toggle("hidden", Boolean(d.firewall_allowed));
    } catch {}
  }

  if ($("btn-lan-recheck")) {
    $("btn-lan-recheck").onclick = async () => {
      await refreshLanDoctor();
      toast("已刷新局域网与防火墙状态");
    };
  }
  if ($("btn-fix-lan-fw")) {
    $("btn-fix-lan-fw").onclick = async () => {
      const r = await api("/api/network/fix-firewall", { method: "POST", body: "{}" });
      toast(r.message || r.error || "已发起放行", r.ok ? "ok" : "err");
      if (r.ok) setTimeout(() => refreshLanDoctor().catch(() => {}), 3800);
    };
  }
  if ($("btn-lan-adb-reverse")) {
    $("btn-lan-adb-reverse").onclick = async () => {
      const btn = $("btn-lan-adb-reverse");
      btn.disabled = true; btn.textContent = "桥接中…";
      try {
        const r = await api("/api/network/adb-reverse", { method: "POST", body: "{}" });
        toast(r.message || r.error || "USB 直连已处理", r.ok ? "ok" : "info");
      } finally {
        btn.disabled = false; btn.textContent = "🔌 USB 直连 (adb)";
      }
    };
  }

  async function refreshApkRelayCard() {
    if (!$("apk-cache-pill")) return;
    const st = await api("/api/apk/status");
    const dlUrl = st.download_page_url || `${state.boot.host.lan_url}/download/app`;
    if ($("apk-url-code")) $("apk-url-code").textContent = dlUrl;
    if ($("btn-open-apk-page")) $("btn-open-apk-page").href = dlUrl;
    if (st.cached) {
      const mb = (Number(st.size_bytes || 0) / 1048576).toFixed(1);
      $("apk-cache-pill").textContent = `已缓存 v${st.version} · ${mb} MB`;
      $("apk-cache-pill").className = "tag-pill ok";
      $("apk-cache-sub").textContent = `手机相机或浏览器扫码直下最新 APK（局域网免梯子，更新时间 ${st.updated_at || ""}）。`;
    } else {
      $("apk-cache-pill").textContent = "未缓存 · 点击同步";
      $("apk-cache-pill").className = "tag-pill";
    }
  }

  async function saveSetting(patch) {
    const r = await api("/api/settings", { method: "POST", body: JSON.stringify(patch) });
    state.boot.settings = r.settings;
    syncThemeChrome(r.settings.theme || "mist_blue");
    updateEngineBadges();
    renderInspectorSession();
  }

  function toggleInspector(forceOpen) {
    const pane = $("inspector-pane");
    if (isWide()) {
      const willClose = forceOpen === true ? false : !pane.classList.contains("desktop-closed");
      pane.classList.toggle("desktop-closed", willClose);
      $("btn-inspector-toggle").classList.toggle("active", !willClose);
    } else {
      const open = forceOpen === true ? true : !pane.classList.contains("mobile-open");
      pane.classList.toggle("mobile-open", open);
      $("drawer-backdrop").classList.toggle("hidden", !open);
    }
  }

  // ── Smart Scroll Tracker ──
  $("messages-scroll").addEventListener("scroll", () => {
    if (state._suppressScrollTrack) return;
    const sc = $("messages-scroll");
    const dist = sc.scrollHeight - sc.scrollTop - sc.clientHeight;
    state.pinnedToBottom = dist < 84;
    $("btn-scroll-bottom").classList.toggle("hidden", dist < 180);
  }, { passive: true });
  $("btn-scroll-bottom").onclick = () => {
    state.pinnedToBottom = true;
    const sc = $("messages-scroll");
    sc.scrollTo({ top: sc.scrollHeight, behavior: "smooth" });
  };

  // ── Event Bindings ──
  const toggleDesktopSidebar = () => {
    if (isDesktop()) $("sidebar").classList.toggle("desktop-collapsed");
    else { $("sidebar").classList.add("open"); $("drawer-backdrop").classList.remove("hidden"); }
  };
  $("btn-sidebar-toggle").onclick = toggleDesktopSidebar;
  $("btn-sb-collapse")?.addEventListener("click", toggleDesktopSidebar);
  $("btn-sb-search-toggle")?.addEventListener("click", () => {
    const box = $("sb-search-box");
    if (!box) return;
    const willOpen = box.classList.contains("collapsed");
    box.classList.toggle("collapsed", !willOpen);
    $("btn-sb-search-toggle")?.classList.toggle("active", willOpen);
    if (willOpen) setTimeout(() => $("conv-search")?.focus(), 20);
    else if ($("conv-search")?.value) {
      $("conv-search").value = "";
      refreshConversations();
    }
  });
  $("conv-search")?.addEventListener("keydown", (e) => {
    if (e.key === "Escape") {
      $("conv-search").value = "";
      $("sb-search-box")?.classList.add("collapsed");
      $("btn-sb-search-toggle")?.classList.remove("active");
      refreshConversations();
    }
  });
  $("btn-sb-more-toggle")?.addEventListener("click", () => {
    const more = $("sb-nav-more");
    if (!more) return;
    const exp = more.classList.toggle("collapsed") === false;
    $("btn-sb-more-toggle").classList.toggle("expanded", exp);
  });
  $("btn-sb-bots-toggle")?.addEventListener("click", () => {
    const strip = $("sb-bots-strip");
    if (!strip) return;
    const col = strip.classList.toggle("collapsed");
    $("btn-sb-bots-toggle").classList.toggle("collapsed", col);
  });
  $("btn-sb-bots-add")?.addEventListener("click", () => {
    setView("bots");
    botsHub?.startWizard?.();
  });
  $("drawer-backdrop").onclick = closeOverlays;
  $("btn-back").onclick = () => {
    const prev = state.viewHistory.pop() || "chat";
    setView(prev, { isBack: true });
  };
  $("btn-brand-home").onclick = () => setView("home");
  $("btn-inspector-toggle").onclick = () => toggleInspector();

  document.querySelectorAll(".sb-nav-btn[data-nav]").forEach((b) => { b.onclick = () => {setView(b.dataset.nav); if(b.dataset.nav==="chat" && !state.activeConvId && state.boot?.conversations?.length) selectConversation(state.boot.conversations[0].id);}; });
  $("btn-nav-features").onclick = () => setView("features");
    $("btn-nav-settings").onclick = () => setView("settings");
    $("btn-nav-host").onclick = () => {
      if (window.ElaraSystemBars) openHostLinkSheet();
      else setView("settings");
    };
  $("btn-set-go-agents").onclick = () => setView("agents");
  $("btn-set-open-models").onclick = openModelSheet;
  $("btn-agent-go-hive").onclick = () => setView("hive");
  $("btn-open-hive-sheet").onclick = openHiveSheet;
  $("btn-set-pet-card").onclick = () => toast("桌面 3D 艾拉拉已与 ELARA Omni 实时联动，共享记忆与技能", "ok");

  $("btn-model-capsule").onclick = openModelSheet;
  $("btn-pick-engine").onclick = openModelSheet;
  $("btn-model-sheet-close")?.addEventListener("click", () => $("model-sheet").classList.add("hidden"));
  $("model-sheet").onclick = (e) => { if (e.target === $("model-sheet")) $("model-sheet").classList.add("hidden"); };
  $("hive-sheet").onclick = (e) => { if (e.target === $("hive-sheet")) $("hive-sheet").classList.add("hidden"); };

  document.querySelectorAll("#effort-bar .effort-btn").forEach((b) => {
    b.onclick = async () => {
      document.querySelectorAll("#effort-bar .effort-btn").forEach((x) => x.classList.remove("active"));
      b.classList.add("active");
      await saveSetting({ thinking_effort: b.dataset.effort });
      toast(`思考深度：${EFFORT_LABELS[b.dataset.effort]}`);
    };
  });
  document.querySelectorAll("#steps-bar .effort-btn").forEach((b) => {
    b.onclick = async () => {
      const steps = Math.max(4, Math.min(200, Number(b.dataset.steps || 24)));
      document.querySelectorAll("#steps-bar .effort-btn").forEach((x) => x.classList.remove("active"));
      b.classList.add("active");
      await saveSetting({ max_tool_steps: steps });
      toast(`单次最大执行步数已设为 ${steps} 步`, "ok");
    };
  });
  $("btn-sheet-refresh-models").onclick = async () => {
    $("btn-sheet-refresh-models").textContent = "刷新中…";
    state.boot.account = await api("/api/account?refresh=1");
    $("btn-sheet-refresh-models").textContent = "刷新模型";
    renderAccountUI(state.boot.account);
    openModelSheet();
    toast("模型目录已刷新", "ok");
  };

  $("btn-top-action").onclick = () => {
    if (state.view === "chat") callStage?.openCall?.({ mode: "voice" });
    else if (state.view === "home") bootstrap();
    else if (state.view === "avatars") avatarsHub?.show?.();
    else if (state.view === "hive") openHiveSheet();
    else if (state.view === "agents") { renderAgentsPage(); toast("已刷新 Agent 状态"); }
    else if (state.view === "settings") api("/api/account?refresh=1").then((acc) => { state.boot.account = acc; renderSettingsPage(); toast("已刷新账号与余额", "ok"); });
    else if (state.view === "skydive") syncSkydiveStatus();
    else bootstrap();
  };

  $("btn-acc-refresh").onclick = async () => {
    $("acc-balance-line").textContent = "正在刷新余额…";
    state.boot.account = await api("/api/account?refresh=1");
    renderAccountUI(state.boot.account);
    toast("已刷新账号余额", "ok");
  };
  $("btn-acc-action").onclick = async () => {
    $("btn-acc-action").textContent = "跳转中…";
    const r = await api("/api/account/sign-in", { method: "POST", body: JSON.stringify({ open_browser: true }) });
    if (!r.ok) {
      toast(r.error || "发起 DeepSeek 登录失败", "err");
      $("btn-acc-action").textContent = "一键登录";
      return;
    }
    if (r.authorize_url) {
      if (window.ElaraSystemBars?.openExternalUrl) window.ElaraSystemBars.openExternalUrl(r.authorize_url);
      else window.open(r.authorize_url, "_blank");
    }
    $("acc-balance-line").textContent = "请在浏览器中确认 DeepSeek 授权…";
    toast("已打开 DeepSeek 官方授权页，请确认登录");
    if (state.oauthPoll) clearInterval(state.oauthPoll);
    let tries = 0;
    state.oauthPoll = setInterval(async () => {
      tries++;
      const acc = await api("/api/account?refresh=1");
      if (acc.signed_in || tries > 45) {
        clearInterval(state.oauthPoll); state.oauthPoll = null;
        state.boot.account = acc;
        renderAccountUI(acc);
        updateRouteUI();
        updateEngineBadges();
        if (acc.signed_in) {
          api("/api/agents").then((d) => { if (d?.agents) state.boot.agents = d.agents; }).catch(() => {});
          toast("DeepSeek 官方账号登录成功！余额与模型已同步", "ok");
        }
      }
    }, 2200);
  };
  $("btn-acc-signout").onclick = async () => {
    const ok = await openDialog({ title: "退出 DeepSeek 账号", body: "退出后将清除本机官方登录令牌（保留你手动填写的 API Key）。", confirmText: "退出登录", danger: true });
    if (!ok) return;
    const r = await api("/api/account/sign-out", { method: "POST" });
    state.boot.account = r.account;
    renderAccountUI(r.account);
    toast("已退出 DeepSeek 账号");
  };

  $("settings-search").oninput = (e) => {
    const q = e.target.value.trim().toLowerCase();
    document.querySelectorAll("[data-setting-group] .group-row").forEach((row) => {
      const txt = (row.textContent + " " + (row.dataset.kw || "")).toLowerCase();
      row.style.display = (!q || txt.includes(q)) ? "" : "none";
    });
  };

  // Inspector controls
  $("seg-info").onclick = () => {
    $("seg-info").classList.add("active"); $("seg-plugins").classList.remove("active");
    $("insp-body-info").classList.remove("hidden"); $("insp-body-plugins").classList.add("hidden");
  };
  $("seg-plugins").onclick = () => {
    $("seg-plugins").classList.add("active"); $("seg-info").classList.remove("active");
    $("insp-body-plugins").classList.remove("hidden"); $("insp-body-info").classList.add("hidden");
  };
  $("btn-insp-term").onclick = () => { setView("features"); openFeatureSubpage("terminal"); };
  $("btn-insp-export").onclick = () => openFeatureSubpage("export");
  $("btn-insp-rename").onclick = async () => {
    if (!state.activeConvId) return;
    const next = await openDialog({ title: "重命名对话", input: true, defaultValue: state.activeConv?.title || "", confirmText: "保存" });
    if (!next) return;
    const r = await api(`/api/conversations/${state.activeConvId}/rename`, { method: "POST", body: JSON.stringify({ title: next }) });
    state.activeConv = r.conversation;
    renderInspectorSession(); refreshConversations();
    toast("对话名称已更新", "ok");
  };
  $("insp-row-ws").onclick = async () => {
    const next = await openDialog({ title: "设置默认工作区", input: true, defaultValue: state.boot?.settings?.default_workspace || "", confirmText: "保存" });
    if (next) { await saveSetting({ default_workspace: next }); toast("工作区已更新", "ok"); }
  };
  $("insp-row-engine")?.addEventListener("click", openModelSheet);
  $("insp-row-model").onclick = openModelSheet;
  $("insp-row-effort").onclick = async () => {
    const order = ["off", "low", "medium", "high"];
    const cur = state.boot?.settings?.thinking_effort || "high";
    const nxt = order[(order.indexOf(cur) + 1) % order.length];
    await saveSetting({ thinking_effort: nxt });
    toast(`思考深度：${EFFORT_LABELS[nxt]}`);
  };
  $("insp-row-steps")?.addEventListener("click", async () => {
    const cur = Number(state.boot?.settings?.max_tool_steps || 24);
    const val = await openDialog({
      title: "设置最大执行步数",
      body: "单次对话允许连续调用工具的最大轮次（建议 24–80，支持 4–200）：",
      input: true, defaultValue: String(cur), placeholder: "如 48", confirmText: "保存",
    });
    if (!val) return;
    const n = Math.max(4, Math.min(200, parseInt(val, 10) || cur));
    await saveSetting({ max_tool_steps: n });
    toast(`最大执行步数已设为 ${n} 步`, "ok");
  });
  $("insp-perm-sel").onchange = (e) => { saveSetting({ permission_mode: e.target.value }); toast("权限策略已更新"); };
  $("insp-plan-chk").onchange = (e) => { saveSetting({ plan_mode: e.target.checked }); toast(e.target.checked ? "已开启计划模式" : "已关闭计划模式"); };
  $("insp-preset-sel").onchange = (e) => { saveSetting({ agent_preset: e.target.value }); toast("Agent 预设已更新"); };
  $("btn-insp-ft-plugins").onclick = () => $("seg-plugins").click();
  $("btn-insp-ft-agents").onclick = () => setView("agents");
  $("btn-insp-ft-settings").onclick = () => setView("settings");

  const compInp = $("composer-input");
  compInp.addEventListener("input", () => {
    compInp.style.height = "auto";
    compInp.style.height = `${Math.min(compInp.scrollHeight, 160)}px`;
  });
  compInp.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); sendPrompt(); }
  });
  window.addEventListener("keydown", (e) => {
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") {
      e.preventDefault();
      openCmdPalette();
    } else if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "n" && !e.shiftKey) {
      e.preventDefault();
      $("btn-new-chat").click();
    } else if ((e.ctrlKey || e.metaKey) && e.key === "/") {
      e.preventDefault();
      openDialog({
        title: "快捷键指南",
        body: "Ctrl+K 快捷命令面板 · Ctrl+N 新建对话 · Enter 发送 / Shift+Enter 换行 · Esc 关闭浮层 · 全局 Alt+Space 呼出桌面 CLI",
        confirmText: "知道了",
      });
    }
    if (e.key === "Escape") {
      closePopover();
      for (const sid of ["cmd-palette", "sky-fs-modal", "avatar-picker-sheet", "model-sheet", "hive-sheet", "goal-preview-sheet", "agent-auth-sheet", "host-link-sheet", "ota-update-sheet", "auth-modal", "app-dialog"]) {
        $(sid)?.classList.add("hidden");
      }
      if (callStage?.isActive?.()) callStage.closeCall();
    }
  });
  document.querySelectorAll("#hub-route-grid .route-card").forEach((b) => {
    b.onclick = () => setBillingRoute(b.dataset.route);
  });
  document.querySelectorAll("#sheet-route-bar .effort-btn").forEach((b) => {
    b.onclick = () => setBillingRoute(b.dataset.route);
  });
  $("cmd-palette").onclick = (e) => { if (e.target === $("cmd-palette")) $("cmd-palette").classList.add("hidden"); };
  $("cmd-input").oninput = (e) => renderCmdResults(e.target.value);

  // Unified API Hub events
  $("btn-sheet-open-apihub").onclick = () => { $("model-sheet").classList.add("hidden"); setView("apihub"); };
  $("btn-hub-acc-login").onclick = () => {
    if (state.boot?.account?.signed_in) $("btn-acc-refresh").click();
    else $("btn-acc-action").click();
  };
  $("btn-hub-add-ch").onclick = () => { $("hub-fetched-models")?.classList.add("hidden"); openHubEditor(null); };
  $("btn-hub-cancel-ch").onclick = () => $("hub-custom-card").classList.add("hidden");
  $("btn-hub-fetch-models")?.addEventListener("click", async () => {
    const btn = $("btn-hub-fetch-models");
    const box = $("hub-fetched-models");
    const baseUrl = $("hub-ch-url")?.value.trim() || "";
    const apiKey = $("hub-ch-key")?.value.trim() || "";
    const kind = $("hub-ch-kind")?.value || "openai_compat";
    btn.disabled = true; btn.textContent = "拉取中…";
    try {
      const r = await api("/api/channels/fetch-models", {
        method: "POST",
        body: JSON.stringify({ id: state.editingChannelId, base_url: baseUrl, api_key: apiKey, kind }),
      });
      if (!r.ok || !Array.isArray(r.models) || !r.models.length) {
        toast(r.message || "未能拉取到模型列表，请检查 Base URL 和 Key", "err");
        return;
      }
      box.classList.remove("hidden");
      box.innerHTML = r.models.slice(0, 20).map((m) =>
        `<button type="button" class="eng-pill" data-pick-m="${esc(m)}">${esc(m)}</button>`
      ).join("");
      box.querySelectorAll("[data-pick-m]").forEach((chip) => {
        chip.onclick = () => {
          $("hub-ch-model").value = chip.dataset.pickM;
          toast(`已选用模型：${chip.dataset.pickM}`, "ok");
        };
      });
      toast(r.message || `已发现 ${r.models.length} 个模型`, "ok");
    } finally {
      btn.disabled = false; btn.textContent = "自动拉取模型";
    }
  });
  $("btn-hub-save-ch").onclick = async () => {
    await api("/api/channels", {
      method: "POST",
      body: JSON.stringify({
        id: state.editingChannelId, name: $("hub-ch-name").value.trim(), kind: $("hub-ch-kind").value,
        base_url: $("hub-ch-url").value.trim(), model: $("hub-ch-model").value.trim(),
        api_key: $("hub-ch-key").value.trim(), proxy_url: $("hub-ch-proxy").value.trim(),
        supports_vision: $("hub-ch-vision").checked, make_active: true,
      }),
    });
    $("hub-custom-card").classList.add("hidden");
    await bootstrap(); renderApiHubPage();
    toast("渠道已保存并自动同步全项目", "ok");
  };
  $("btn-hub-sync-now").onclick = async () => {
    const r = await api("/api/channels/sync", { method: "POST" });
    state.boot.api_sync = r.api_sync;
    renderApiHubPage();
    toast("已同步最新密钥至本机全部工具", "ok");
  };

  // Skydive v2 Click-to-Target & Adaptive Frame Rate
  $("sky-rate-sel").onchange = async (e) => {
    const sec = Number(e.target.value) || 1.2;
    state.skyIntervalMs = Math.round(sec * 1000);
    await api("/api/skydive/interval", { method: "POST", body: JSON.stringify({ interval_s: sec }) });
    if (state.skyWatching) startSkydivePoll();
    toast(`看屏刷新率：每 ${sec} 秒`);
  };
  $("sky-stage").onclick = (e) => {
    const img = $("sky-screen-img");
    if (img.classList.contains("hidden")) return;
    const rect = img.getBoundingClientRect();
    const natW = img.naturalWidth || 1600;
    const natH = img.naturalHeight || 1000;
    const scale = Math.min(rect.width / natW, rect.height / natH);
    const drawW = natW * scale; const drawH = natH * scale;
    const offX = rect.left + (rect.width - drawW) / 2;
    const offY = rect.top + (rect.height - drawH) / 2;
    const rx = (e.clientX - offX) / drawW;
    const ry = (e.clientY - offY) / drawH;
    if (rx < 0 || rx > 1 || ry < 0 || ry > 1) return;
    const px = Math.round(rx * state.skyScreenW);
    const py = Math.round(ry * state.skyScreenH);
    state.skyTarget = { x: px, y: py };
    const stageRect = $("sky-stage").getBoundingClientRect();
    const ch = $("sky-crosshair");
    ch.style.left = `${e.clientX - stageRect.left}px`;
    ch.style.top = `${e.clientY - stageRect.top}px`;
    ch.classList.remove("hidden");
    $("sky-target-lbl").textContent = `已标记屏幕坐标 (${px}, ${py})`;
    $("sky-target-bar").classList.remove("hidden");
  };
  $("btn-sky-click-now").onclick = async () => {
    if (!state.skyTarget) return;
    const r = await api("/api/skydive/click", { method: "POST", body: JSON.stringify({ x: state.skyTarget.x, y: state.skyTarget.y, action: "click" }) });
    toast(r.message, r.ok ? "ok" : "err");
  };
  $("btn-sky-ask-point").onclick = () => {
    if (!state.skyTarget) return;
    const { x, y } = state.skyTarget;
    sendPrompt(`请查看当前屏幕，操作我在坐标 (${x}, ${y}) 标记的位置并告诉我结果。`, { attachScreen: true, showInSkydive: true });
    $("sky-target-bar").classList.add("hidden");
    $("sky-crosshair").classList.add("hidden");
  };
  $("btn-sky-clear-pt").onclick = () => {
    state.skyTarget = null;
    $("sky-target-bar").classList.add("hidden");
    $("sky-crosshair").classList.add("hidden");
  };

  $("btn-new-chat").onclick = async () => {
    // Reuse existing empty "新对话" instead of spawning duplicate blank threads
    const existingEmpty = (state.boot?.conversations || []).find((c) => c.title === "新对话" && c.id === state.activeConvId && !state.messages.length);
    if (existingEmpty) {
      setView("chat");
      $("composer-input")?.focus();
      return;
    }
    const r = await api("/api/conversations", { method: "POST", body: JSON.stringify({ agent_id: state.selectedAgentId }) });
    setView("chat"); await selectConversation(r.conversation.id); await refreshConversations();
    $("composer-input")?.focus();
  };
  $("conv-search").oninput = () => refreshConversations();
  document.querySelectorAll(".filter-chip").forEach((b) => {
    b.onclick = () => {
      document.querySelectorAll(".filter-chip").forEach((x) => x.classList.remove("active"));
      b.classList.add("active"); state.filterStatus = b.dataset.filter; refreshConversations();
    };
  });

  document.querySelectorAll(".starter-card").forEach((b) => { b.onclick = () => sendPrompt(b.dataset.prompt); });
  $("btn-send").onclick = () => sendPrompt();
  $("btn-stop").onclick = async () => { if (state.activeConvId) await api(`/api/conversations/${state.activeConvId}/stop`, { method: "POST" }); };
  $("btn-toggle-screen").onclick = () => {
    state.attachScreen = !state.attachScreen;
    $("btn-toggle-screen").classList.toggle("on", state.attachScreen);
    toast(state.attachScreen ? "发送时将附带实时桌面画面" : "已关闭附带看屏");
  };
  $("btn-toggle-plan").onclick = () => {
    const nxt = !state.boot?.settings?.plan_mode;
    saveSetting({ plan_mode: nxt });
    toast(nxt ? "已开启计划模式" : "已关闭计划模式");
  };
  // Composer voice button supports tap + hold-to-speak (bound inside skydive.js)
  $("btn-sky-mic").onclick = () => startVoiceListen({ forSkydive: true });
  function syncSkydiveStatusDock() {
    const sh = $("sky-st-share");
    const ls = $("sky-st-listen");
    const ct = $("sky-st-ctrl");
    if (sh) {
      sh.textContent = state.skyWatching ? "画面共享：看屏中" : "画面共享：未开启";
      sh.className = `tag-pill ${state.skyWatching ? "ok" : ""}`;
    }
    if (ls) {
      ls.textContent = state.skyListening ? "语音监听：聆听中" : "语音监听：未开启";
      ls.className = `tag-pill ${state.skyListening ? "ok" : ""}`;
    }
    if (ct && !ct.dataset.estopped) {
      ct.textContent = state.skyWatching ? "桌面控制：就绪（可指点/急停）" : "桌面控制：待命（可急停）";
      ct.className = "tag-pill ok";
    }
  }
  $("btn-sky-watch").onclick = async () => {
    const st = await api("/api/skydive/watch", { method: "POST", body: JSON.stringify({ enabled: !state.skyWatching }) });
    state.skyWatching = Boolean(st.watching);
    $("btn-sky-watch").textContent = state.skyWatching ? "停止实时看屏" : "开启实时看屏";
    if ($("sky-st-ctrl")) delete $("sky-st-ctrl").dataset.estopped;
    syncSkydiveStatusDock();
    if (state.skyWatching) startSkydivePoll();
    else if (state.skyTimer) { clearInterval(state.skyTimer); state.skyTimer = null; }
  };
  const openSkyFs = () => {
    const src = $("sky-screen-img").src;
    if (!src || $("sky-screen-img").classList.contains("hidden")) {
      toast("请先点击「开启实时看屏」获取桌面画面"); return;
    }
    $("sky-fs-img").src = src;
    $("sky-fs-modal").classList.remove("hidden");
  };
  $("btn-sky-fs").onclick = openSkyFs;
  $("btn-sky-fs-close").onclick = () => $("sky-fs-modal").classList.add("hidden");
  $("sky-fs-modal").onclick = (e) => { if (e.target === $("sky-fs-modal")) $("sky-fs-modal").classList.add("hidden"); };

  // Official DSH Deep Bridge handlers
  $("btn-dsh-toggle").onclick = async () => {
    const running = Boolean(state.boot?.dsh_bridge?.daemon_running);
    const r = await api(running ? "/api/dsh/stop" : "/api/dsh/start", { method: "POST" });
    state.boot.dsh_bridge = r.dsh_bridge;
    renderDshBridgeCard(r.dsh_bridge);
    toast(r.message, r.ok ? "ok" : "err");
  };
  $("btn-dsh-go-schedules").onclick = () => { setView("features"); openFeatureSubpage("schedules"); };
  $("btn-dsh-import-trigger").onclick = () => $("dsh-import-file").click();
  $("dsh-import-file").onchange = async (e) => {
    const file = e.target.files?.[0];
    e.target.value = "";
    if (!file) return;
    const buf = await file.arrayBuffer();
    const bytes = new Uint8Array(buf);
    let bin = "";
    for (let i = 0; i < bytes.length; i += 8192) {
      bin += String.fromCharCode(...bytes.subarray(i, i + 8192));
    }
    const r = await api("/api/dsh/import-chat", {
      method: "POST",
      body: JSON.stringify({ filename: file.name, content_b64: btoa(bin) }),
    });
    if (r.ok) {
      toast(`成功导入 ${r.imported_conversations} 条对话（${r.imported_messages} 条消息）`, "ok");
      state.lastConvSig = "";
      await refreshConversations();
    } else {
      toast(`导入失败：${r.error || "格式不支持"}`, "err");
    }
  };
  $("btn-sky-estop").onclick = async () => {
    stopTtsAudio();
    await api("/api/skydive/interrupt", { method: "POST", body: JSON.stringify({ reason: "点击 Skydive 急停" }) });
    $("sky-voice-status").textContent = "已紧急中止全部桌面操作";
    if ($("sky-st-ctrl")) {
      $("sky-st-ctrl").dataset.estopped = "1";
      $("sky-st-ctrl").textContent = "桌面控制：已急停中止";
      $("sky-st-ctrl").className = "tag-pill warn";
    }
    syncSkydiveStatusDock();
  };
  let phoneBridgeStarted = false;
  function syncNativePhoneBridge() {
    if (!window.ElaraPhone?.configurePcBridge) return;
    try {
      if (!window.__ELARA_STANDALONE__ && /^https?:\/\//i.test(location.origin) && !/^(http:\/\/localhost|http:\/\/127\.0\.0\.1)$/i.test(location.origin)) {
        window.ElaraPhone.configurePcBridge(location.origin, state.token || "");
      } else {
        const saved = loadSavedHosts()[0];
        if (saved?.origin) window.ElaraPhone.configurePcBridge(saved.origin, saved.token || "");
      }
    } catch {}
  }

  function startPhoneNativeBridge() {
    syncNativePhoneBridge();
    if (phoneBridgeStarted || !window.ElaraPhone?.getStatusJson) return;
    phoneBridgeStarted = true;
    const sendHb = async () => {
      try {
        const raw = JSON.parse(window.ElaraPhone.getStatusJson());
        const st = await api("/api/phone/heartbeat", { method: "POST", body: JSON.stringify(raw) });
        skydive.renderPhoneStatus(st);
        return st;
      } catch {
        return null;
      }
    };
    sendHb();
    // Native ElaraAccessibilityService keeps background PC bridge alive even when app is closed!
    if (window.__ELARA_STANDALONE__) return;
    setInterval(sendHb, 6000);
    document.addEventListener("visibilitychange", () => { if (!document.hidden) sendHb(); });
    const pollLoop = async () => {
      let delay = 1400;
      try {
        const res = await api("/api/phone/poll");
        const cmd = res && res.command;
        if (cmd && cmd.id && cmd.params) {
          const outRaw = window.ElaraPhone.executeActionJson(JSON.stringify(cmd.params));
          const parsed = JSON.parse(outRaw || '{"ok":false}');
          await api("/api/phone/result", {
            method: "POST",
            body: JSON.stringify({ id: cmd.id, result: parsed }),
          });
          delay = 180;
        }
      } catch {
        delay = 2200;
      }
      setTimeout(pollLoop, delay);
    };
    setTimeout(pollLoop, 500);
  }

  $("btn-sky-send").onclick = () => {
    const txt = $("sky-text-input").value.trim(); if (!txt) return;
    $("sky-text-input").value = "";
    const isPhone = state.skyTargetMode === "phone";
    sendPrompt(isPhone ? `[手机操控任务] ${txt}` : txt, {
      attachScreen: !isPhone,
      showInSkydive: true,
    });
  };
  $("sky-text-input").addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); $("btn-sky-send").click(); } });

  document.querySelectorAll(".hive-mode-card").forEach((c) => {
    c.onclick = () => {
      document.querySelectorAll(".hive-mode-card").forEach((x) => x.classList.remove("active"));
      c.classList.add("active"); state.hiveMode = c.dataset.hiveMode;
    };
  });
  $("btn-toggle-channels").onclick = () => setView("apihub");
  $("btn-toggle-custom").onclick = () => $("custom-drawer").classList.toggle("hidden");
  $("btn-new-ch").onclick = () => {
    const ed = $("channel-editor");
    if (ed.classList.contains("hidden")) openChannelEditor(null);
    else ed.classList.add("hidden");
  };
  $("btn-save-channel").onclick = async () => {
    await api("/api/channels", {
      method: "POST",
      body: JSON.stringify({
        id: state.editingChannelId, name: $("ch-name").value.trim(), kind: $("ch-kind").value,
        base_url: $("ch-url").value.trim(), model: $("ch-model").value.trim(),
        api_key: $("ch-key").value.trim(), proxy_url: $("ch-proxy").value.trim(),
        supports_vision: $("ch-vision").checked, make_active: true,
      }),
    });
    $("channel-editor").classList.add("hidden");
    await bootstrap(); renderAgentsPage();
    toast("模型渠道已保存并设为当前", "ok");
  };
  $("btn-add-custom-agent").onclick = async () => {
    const name = $("ca-name").value.trim(); const binary = $("ca-bin").value.trim();
    if (!name || !binary) return;
    await api("/api/agents/custom", {
      method: "POST",
      body: JSON.stringify({
        name, binary,
        args_template: $("ca-args").value.trim(),
        acp_flag: $("ca-acp")?.value?.trim() || "",
      }),
    });
    $("ca-name").value = ""; $("ca-bin").value = "";
    if ($("ca-acp")) $("ca-acp").value = "";
    renderAgentsPage();
    toast(`已添加自定义 Agent：${name}`, "ok");
  };

  document.querySelectorAll(".tile-card").forEach((b) => { b.onclick = () => openFeatureSubpage(b.dataset.tool); });
  $("btn-feat-back").onclick = showFeaturesHome;

  $("set-default-agent").onchange = async (e) => { await saveSetting({ default_agent: e.target.value }); state.selectedAgentId = e.target.value; updateEngineBadges(); };
  $("set-idle-min").onchange = (e) => saveSetting({ idle_reclaim_minutes: Number(e.target.value) });
  $("set-max-agents").onchange = (e) => saveSetting({ max_concurrent_agents: Number(e.target.value) });
  $("set-perm").onchange = (e) => saveSetting({ permission_mode: e.target.value });
  if ($("set-max-steps")) {
    $("set-max-steps").onchange = (e) => {
      const n = Math.max(4, Math.min(200, Number(e.target.value) || 24));
      saveSetting({ max_tool_steps: n });
      toast(`单次最大执行步数已设为 ${n} 步`, "ok");
    };
  }
  $("set-preset").onchange = (e) => saveSetting({ agent_preset: e.target.value });
  $("btn-filter-agent").onclick = (ev) => {
    ev.stopPropagation();
    const items = [
      { value: "", label: "全部引擎", sub: "显示所有引擎的对话记录" },
      ...(state.boot?.agents || []).slice(0, 6).map((a) => ({
        value: a.id, label: a.name, sub: a.installed ? "已就绪" : "未安装",
      })),
    ];
    openPopoverMenu($("btn-filter-agent"), items, state.filterAgent, (val) => {
      state.filterAgent = val;
      renderAgentPills();
      refreshConversations();
    });
  };
  $("btn-set-ws-row").onclick = async () => {
    const next = await openDialog({ title: "设置默认工作区", input: true, defaultValue: state.boot?.settings?.default_workspace || "", confirmText: "保存" });
    if (next) { await saveSetting({ default_workspace: next }); renderSettingsPage(); toast("默认工作区已更新", "ok"); }
  };
  $("set-cua").onchange = (e) => saveSetting({ computer_control_enabled: e.target.checked });
  $("set-web").onchange = (e) => saveSetting({ web_search_enabled: e.target.checked });
  $("set-theme").onchange = (e) => { saveSetting({ theme: e.target.value }); toast(e.target.value === "midnight" ? "已切换深海石板深色" : "已切换晨雾蓝浅色"); };
  if ($("set-start-page")) {
    $("set-start-page").onchange = (e) => {
      saveSetting({ start_page: e.target.value });
      toast("启动默认页面已保存，下次打开立即生效", "ok");
    };
  }
  if ($("set-fullscreen")) $("set-fullscreen").onchange = (e) => applyFullscreenMode(e.target.checked);
  $("set-collapse").onchange = (e) => saveSetting({ collapse_process_on_done: e.target.checked });
  if ($("set-voice-sound")) {
    $("set-voice-sound").onchange = (e) => {
      saveSetting({ voice_sound_feedback: e.target.checked });
      if (e.target.checked) window.__elaraPlaySound?.("start");
      toast(e.target.checked ? "已开启语音音效与触感反馈" : "已静音语音按键反馈");
    };
  }
  $("btn-save-ota").onclick = async () => { await saveSetting({ ota_manifest_url: $("set-ota-url").value.trim() }); $("update-msg").textContent = "已保存更新源。"; toast("OTA 更新源已保存", "ok"); };
  if ($("btn-set-phone-ctrl")) {
    $("btn-set-phone-ctrl").onclick = () => {
      setView("skydive");
      skydive.setSkyTargetMode("phone");
    };
  }
  if ($("btn-mobile-relink")) {
    $("btn-mobile-relink").onclick = () => openHostLinkSheet();
  }
  $("btn-copy-pair").onclick = async () => {
    await navigator.clipboard.writeText(state.boot.host.pair_url);
    toast("手机直连链接已复制", "ok");
  };
  $("btn-rotate-token").onclick = async () => {
    await saveSetting({ rotate_token: true });
    state.lastQrToken = "";
    await bootstrap(); renderSettingsPage();
    toast("已重置配对码与二维码", "ok");
  };
  if ($("btn-sync-apk")) {
    $("btn-sync-apk").onclick = async () => {
      $("btn-sync-apk").disabled = true;
      $("btn-sync-apk").textContent = "同步拉取中…";
      try {
        const r = await api("/api/apk/sync", { method: "POST", body: JSON.stringify({ force: true }) });
        toast(r.message || r.error || "同步完成", r.ok ? "ok" : "err");
        await refreshApkRelayCard();
      } catch {
        toast("同步 APK 失败，请检查电脑代理或网络", "err");
      } finally {
        $("btn-sync-apk").disabled = false;
        $("btn-sync-apk").textContent = "⬇ 同步最新 APK 到本机";
      }
    };
  }
  if ($("btn-copy-apk-url")) {
    $("btn-copy-apk-url").onclick = async () => {
      const url = $("apk-url-code")?.textContent?.trim() || `${state.boot.host.lan_url}/download/app`;
      await navigator.clipboard.writeText(url);
      toast("手机下载页链接已复制", "ok");
    };
  }
  if ($("btn-host-update-check")) {
    $("btn-host-update-check").onclick = async () => {
      $("host-update-msg").textContent = "正在通过 git fetch 检查远端更新…";
      const r = await api("/api/host/update-check");
      if (!r.ok) {
        $("host-update-msg").textContent = r.error || "检查失败";
        toast(r.error || "检查主机更新失败", "err");
        return;
      }
      if (r.has_update) {
        $("host-update-msg").textContent = `发现 ${r.behind_count} 个新提交 (${r.current_commit} → ${r.remote_commit})：${(r.commits || [])[0] || ""}`;
        $("btn-host-update-apply")?.classList.remove("hidden");
        toast(`发现主机新版本（落后 ${r.behind_count} 个提交）`, "ok");
      } else {
        $("host-update-msg").textContent = `本机终端已是最新 (${r.current_commit}${r.dirty ? "*" : ""})`;
        $("btn-host-update-apply")?.classList.add("hidden");
        toast("本机主机终端已是最新");
      }
    };
  }
  if ($("btn-host-update-apply")) {
    $("btn-host-update-apply").onclick = async () => {
      const ok = await openDialog({
        title: "更新并重启本机主机终端",
        body: "将执行 git pull --ff-only origin main 并自动重启 ELARA Omni 服务（若存在未提交本地改动会自动中止，绝不覆盖）。",
        confirmText: "确认更新并重启",
      });
      if (!ok) return;
      const r = await api("/api/host/self-update", { method: "POST", body: JSON.stringify({ confirmed: true }) });
      if (!r.ok) { toast(r.error || "更新失败", "err"); $("host-update-msg").textContent = r.error || "更新失败"; return; }
      toast(`主机代码已更新至 ${r.new_commit}，正在重启服务…`, "ok");
      await api("/api/host/restart", { method: "POST", body: JSON.stringify({ confirmed: true }) });
      setTimeout(() => location.reload(), 2600);
    };
  }
  window.__elaraApkProgress = (pct, msg) => {
    const pEl = $("ota-sheet-progress");
    const btn = $("btn-ota-sheet-go");
    if (pEl) {
      pEl.classList.remove("hidden");
      pEl.textContent = msg || `下载进度 ${pct}%`;
    }
    if (btn) {
      if (pct >= 0 && pct < 100) btn.textContent = `下载中 ${pct}%…`;
      else if (pct >= 100) btn.textContent = "正在调起安装…";
      else btn.textContent = "重新下载更新";
    }
  };

  async function checkAndPromptOta({ silent = false } = {}) {
    try {
      const r = await api("/api/version/check");
      const dlUrl = r.lan_apk_url || r.apk_url;
      if (r.has_update && dlUrl) {
        if ($("ota-badge")) {
          $("ota-badge").textContent = `v${r.latest_version}`;
          $("ota-badge").className = "tag-pill active";
        }
        if ($("update-msg")) {
          $("update-msg").innerHTML = `发现新版本 <b>v${esc(r.latest_version)}</b> · 点击即可更新`;
        }
        $("ota-sheet-ver").textContent = `ELARA Omni v${r.latest_version}`;
        $("ota-sheet-meta").textContent = `当前 v${r.current_version} · 点击立即下载安装包`;
        $("ota-sheet-notes").textContent = r.notes || "包含最新体验优化与修复。";
        $("ota-sheet-progress")?.classList.add("hidden");
        $("btn-ota-sheet-go").textContent = "立即更新";
        $("btn-ota-sheet-go").href = dlUrl;
        $("btn-ota-sheet-go").dataset.apkUrl = dlUrl;
        $("ota-update-sheet").classList.remove("hidden");
      } else if (!silent) {
        if ($("update-msg")) $("update-msg").textContent = `当前已是最新版本 v${r.current_version}`;
        toast(`已是最新版本 v${r.current_version}`);
      }
    } catch {
      if (!silent) toast("检查更新失败，请检查网络连接", "err");
    }
  }

  $("btn-check-update").onclick = () => checkAndPromptOta({ silent: false });
  $("btn-ota-sheet-go").onclick = (e) => {
    const url = $("btn-ota-sheet-go").dataset.apkUrl || $("btn-ota-sheet-go").href;
    if (!url || url === "#") { e.preventDefault(); return; }
    if (window.ElaraSystemBars?.downloadAndInstallApk) {
      e.preventDefault();
      $("ota-sheet-progress")?.classList.remove("hidden");
      if ($("ota-sheet-progress")) $("ota-sheet-progress").textContent = "正在启动应用内高速下载…";
      $("btn-ota-sheet-go").textContent = "下载中…";
      window.ElaraSystemBars.downloadAndInstallApk(url);
    }
  };
  $("btn-ota-sheet-later").onclick = () => $("ota-update-sheet").classList.add("hidden");
  $("ota-update-sheet").onclick = (e) => {
    if (e.target === $("ota-update-sheet")) $("ota-update-sheet").classList.add("hidden");
  };

  // ── Unified Mobile <-> PC Host Linkage & Fixed Zero-Play-Icon QR Scanner ──
  let hlQrStream = null;
  let hlQrTimer = null;
  let hlConnecting = false;
  const loadSavedHosts = () => { try { return JSON.parse(localStorage.getItem("elara_hosts") || "[]"); } catch { return []; } };
  const saveSavedHosts = (list) => localStorage.setItem("elara_hosts", JSON.stringify(list));

  function stopHostQr() {
    if (hlQrTimer) { clearInterval(hlQrTimer); hlQrTimer = null; }
    if (hlQrStream) { hlQrStream.getTracks().forEach((t) => t.stop()); hlQrStream = null; }
    if ($("hl-qr-video")) $("hl-qr-video").srcObject = null;
    $("hl-qr-box")?.classList.add("hidden");
  }

  function decodeQrFromCanvas(canvas) {
    if (typeof window.jsQR !== "function") return "";
    const ctx = canvas.getContext("2d", { willReadFrequently: true });
    if (!ctx) return "";
    const data = ctx.getImageData(0, 0, canvas.width, canvas.height);
    const hit = window.jsQR(data.data, data.width, data.height, { inversionAttempts: "attemptBoth" });
    return hit && hit.data ? String(hit.data) : "";
  }

  async function handleDecodedQrPayload(rawValue) {
    const cleaned = String(rawValue || "").trim();
    if (!cleaned || hlConnecting) return;
    hlConnecting = true;
    stopHostQr();
    try {
      if ($("hl-status")) $("hl-status").textContent = `✓ 已识别二维码：${cleaned.slice(0, 64)}，正在连接…`;
      toast("✓ 已识别二维码，正在连接电脑主机…", "ok");
      await connectPcHostUrl(cleaned);
    } finally {
      hlConnecting = false;
    }
  }

  async function connectPcHostUrl(rawUrl, label = "我的 Windows 主机") {
    const cleaned = String(rawUrl || "").trim();
    if (!cleaned) { if ($("hl-status")) $("hl-status").textContent = "请先扫码或输入电脑地址"; return; }
    let u;
    try { u = new URL(cleaned.includes("://") ? cleaned : `http://${cleaned}`); } catch {
      if ($("hl-status")) $("hl-status").textContent = "❌ 地址格式不正确";
      return;
    }
    let tok = u.searchParams.get("token") || "";
    if (!tok) {
      const prev = loadSavedHosts().find((h) => h.token);
      if (prev) tok = prev.token;
    }
    const fullUrl = tok ? `${u.origin}/?token=${encodeURIComponent(tok)}` : u.origin;
    if ($("hl-status")) $("hl-status").textContent = `正在连接 ${u.origin} …`;
    try {
      let d = null;
      if (window.ElaraNet?.httpGetJson) {
        try {
          const raw = JSON.parse(window.ElaraNet.httpGetJson(`${u.origin}/api/health`, "{}"));
          if (raw && raw.ok && raw.body) d = JSON.parse(raw.body);
        } catch {}
      }
      if (!d) {
        const ctrl = new AbortController();
        const tm = setTimeout(() => ctrl.abort(), 4500);
        try {
          const r = await fetch(`${u.origin}/api/health`, { cache: "no-store", signal: ctrl.signal });
          d = await r.json();
        } finally {
          clearTimeout(tm);
        }
      }
      if (!d || !d.ok) throw new Error("主机未响应（请点电脑「设置 → 一键放行局域网端口 8765/8769」）");
      const list = loadSavedHosts().filter((h) => h.origin !== u.origin);
      list.unshift({ name: label, origin: u.origin, token: tok, fullUrl, version: d.version || "" });
      saveSavedHosts(list.slice(0, 6));
      try { window.ElaraPhone?.configurePcBridge?.(u.origin, tok); } catch {}
      stopHostQr();
      toast(`已连接电脑主机 v${d.version || ""}，正在切换…`, "ok");
      location.href = fullUrl;
    } catch {
      if ($("hl-status")) $("hl-status").textContent = `❌ 无法连接 ${u.origin}（可能电脑 IP 已变化，点「📡 搜局域网主机」自动找回）`;
    }
  }

  function renderSavedHostsInSheet() {
    const box = $("hl-saved-list");
    if (!box) return;
    const hosts = loadSavedHosts();
    if (!hosts.length) {
      box.innerHTML = '<div class="group-row no-ico"><div class="row-sub">暂无已保存主机，点上方「扫一扫配对」或「搜附近主机」即可快速连接。</div></div>';
      return;
    }
    box.innerHTML = "";
    for (const h of hosts) {
      const row = document.createElement("div");
      row.className = "group-row";
      row.innerHTML = `<span class="ico-badge ico-slate" style="width:34px;height:34px;border-radius:10px;"><svg viewBox="0 0 24 24" style="width:16px;height:16px;"><rect x="2" y="3" width="20" height="14" rx="2"/><path d="M8 21h8M12 17v4"/></svg></span><div class="row-body"><div class="row-title" style="font-size:14px;">${esc(h.name)} ${h.version ? `<span class="tag-pill">v${esc(h.version)}</span>` : ""}</div><div class="row-sub">${esc(h.origin)}</div></div><div class="row-tail"><button class="act-pill neutral" style="height:28px;font-size:12px;" data-hl-del="1">移除</button><button class="act-pill primary" style="height:28px;font-size:12px;" data-hl-enter="1">连接</button></div>`;
      row.querySelector("[data-hl-enter]").onclick = () => connectPcHostUrl(h.fullUrl, h.name);
      row.querySelector("[data-hl-del]").onclick = () => {
        saveSavedHosts(loadSavedHosts().filter((x) => x.origin !== h.origin));
        renderSavedHostsInSheet();
      };
      box.appendChild(row);
    }
  }

  function renderDiscoveredLanHosts(list, manual) {
    if (!list.length) {
      if (manual && $("hl-status")) $("hl-status").textContent = "未发现同 Wi-Fi 电脑主机，请确认电脑已运行 ELARA Omni。";
      return;
    }
    $("hl-lan-card")?.classList.remove("hidden");
    const box = $("hl-lan-list");
    box.innerHTML = "";
    for (const h of list) {
      const r = document.createElement("div");
      r.className = "group-row";
      r.innerHTML = `<span class="ico-badge ico-blue" style="width:34px;height:34px;border-radius:10px;"><svg viewBox="0 0 24 24" style="width:16px;height:16px;"><rect x="2" y="3" width="20" height="14" rx="2"/><path d="M8 21h8M12 17v4"/></svg></span><div class="row-body"><div class="row-title" style="font-size:14px;">${esc(h.host || "Windows 主机")} ${h.version ? `<span class="tag-pill ok">v${esc(h.version)}</span>` : ""}</div><div class="row-sub">${esc(h.lan_url)}</div></div><button class="act-pill primary" style="height:30px;font-size:12.5px;">连接</button>`;
      r.querySelector("button").onclick = () => connectPcHostUrl(h.lan_url, h.host || "Windows 主机");
      box.appendChild(r);
    }
    if (manual && $("hl-status")) $("hl-status").textContent = `✓ 发现 ${list.length} 台电脑主机，点「一键直连」免输登录！`;
  }

  function scanLanHostsInSheet({ manual = false } = {}) {
    if (!window.ElaraSystemBars?.discoverLanHostsAsync && !window.ElaraSystemBars?.discoverLanHostsJson) {
      if (manual && $("hl-status")) $("hl-status").textContent = "请在 Android App 中使用局域网自动发现。";
      return;
    }
    if (manual && $("hl-status")) $("hl-status").textContent = "📡 正在扫描同 Wi-Fi 下的电脑主机…";
    if (window.ElaraSystemBars.discoverLanHostsAsync) {
      const rid = `lan_${Date.now()}`;
      window.__elaraLanCb = (id, raw) => {
        if (id !== rid) return;
        try { renderDiscoveredLanHosts(JSON.parse(raw || "[]"), manual); } catch {}
      };
      window.ElaraSystemBars.discoverLanHostsAsync(rid);
      return;
    }
    setTimeout(() => {
      try { renderDiscoveredLanHosts(JSON.parse(window.ElaraSystemBars.discoverLanHostsJson() || "[]"), manual); } catch {}
    }, 60);
  }

  async function launchHostQrCamera() {
    if (window.ElaraSystemBars?.hasCameraPermission && !window.ElaraSystemBars.hasCameraPermission()) {
      window.__elaraCameraPermResult = (granted) => {
        window.__elaraCameraPermResult = null;
        if (granted) launchHostQrCamera();
        else if ($("hl-status")) $("hl-status").textContent = "未授予相机权限，可使用「🖼 相册截图扫码」或「📡 搜局域网主机」。";
      };
      window.ElaraSystemBars.requestCameraPermission();
      if ($("hl-status")) $("hl-status").textContent = "请在系统弹窗中允许相机权限…";
      return;
    }
    stopHostQr();
    $("hl-qr-box")?.classList.remove("hidden");
    if ($("hl-qr-status")) $("hl-qr-status").textContent = "正在启动相机…";
    if (!navigator.mediaDevices?.getUserMedia) {
      if ($("hl-qr-status")) $("hl-qr-status").textContent = "当前环境不支持网页相机，请点「🖼 相册截图扫码」。";
      return;
    }
    try {
      hlQrStream = await navigator.mediaDevices.getUserMedia({
        video: { facingMode: { ideal: "environment" }, width: { ideal: 960 }, height: { ideal: 960 } },
        audio: false,
      });
      const video = $("hl-qr-video");
      video.srcObject = hlQrStream;
      await video.play();
      const det = ("BarcodeDetector" in window) ? new window.BarcodeDetector({ formats: ["qr_code"] }) : null;
      if ($("hl-qr-status")) $("hl-qr-status").textContent = "将电脑配对二维码放入方框内自动识别…";
      const canvas = $("hl-qr-canvas");
      hlQrTimer = setInterval(async () => {
        if (hlConnecting || video.readyState < 2 || !video.videoWidth) return;
        try {
          if (det) {
            const codes = await det.detect(video);
            if (codes && codes.length && codes[0].rawValue) {
              handleDecodedQrPayload(codes[0].rawValue);
              return;
            }
          }
        } catch {}
        try {
          const w = Math.min(640, video.videoWidth);
          const h = Math.round((video.videoHeight / video.videoWidth) * w);
          canvas.width = w; canvas.height = h;
          canvas.getContext("2d", { willReadFrequently: true }).drawImage(video, 0, 0, w, h);
          const found = decodeQrFromCanvas(canvas);
          if (found) handleDecodedQrPayload(found);
        } catch {}
      }, 240);
    } catch {
      stopHostQr();
      if ($("hl-status")) $("hl-status").textContent = "启动相机失败，请改用「🖼 相册截图扫码」或「📡 搜局域网主机」。";
    }
  }

  function openHostLinkSheet() {
    closeOverlays();
    const isSa = Boolean(window.__ELARA_STANDALONE__);
    if ($("hl-mode-title")) $("hl-mode-title").textContent = isSa ? "手机独立运行中" : "已联动电脑主机";
    if ($("hl-mode-sub")) {
      $("hl-mode-sub").textContent = isSa
        ? "离线独立全功能模式 · 扫码随时连接电脑"
        : `${location.host || location.origin} · 运行中`;
    }
    $("btn-hl-standalone")?.classList.toggle("hidden", isSa || !window.ElaraSystemBars?.openLauncher);
    renderSavedHostsInSheet();
    $("host-link-sheet")?.classList.remove("hidden");
    scanLanHostsInSheet({ manual: false });
  }

  window.__elaraTransferDone = (ok, nameOrErr) => {
    toast(ok ? `✓ 已保存到手机并尝试打开：${nameOrErr}` : `保存文件失败：${nameOrErr}`, ok ? "ok" : "err");
  };

  $("btn-hl-open-transfer")?.addEventListener("click", () => {
    stopHostQr();
    $("host-link-sheet")?.classList.add("hidden");
    setView("features");
    openFeatureSubpage("transfer");
  });

  $("btn-hl-close")?.addEventListener("click", () => { stopHostQr(); $("host-link-sheet")?.classList.add("hidden"); });
  $("host-link-sheet")?.addEventListener("click", (e) => {
    if (e.target === $("host-link-sheet")) { stopHostQr(); $("host-link-sheet").classList.add("hidden"); }
  });
  $("btn-hl-standalone")?.addEventListener("click", () => window.ElaraSystemBars?.openLauncher?.());
  $("btn-hl-scan")?.addEventListener("click", launchHostQrCamera);
  $("btn-hl-discover")?.addEventListener("click", () => scanLanHostsInSheet({ manual: true }));
  $("btn-hl-lan-scan")?.addEventListener("click", () => scanLanHostsInSheet({ manual: true }));
  $("btn-hl-go")?.addEventListener("click", () => connectPcHostUrl($("hl-url-in")?.value || ""));
  $("btn-hl-album")?.addEventListener("click", () => $("hl-qr-file")?.click());
  $("hl-qr-file")?.addEventListener("change", async (e) => {
    const f = e.target.files?.[0];
    e.target.value = "";
    if (!f) return;
    try {
      const bmp = await createImageBitmap(f);
      if ("BarcodeDetector" in window) {
        try {
          const codes = await new window.BarcodeDetector({ formats: ["qr_code"] }).detect(bmp);
          if (codes && codes.length && codes[0].rawValue) { connectPcHostUrl(codes[0].rawValue); return; }
        } catch {}
      }
      const canvas = $("hl-qr-canvas");
      const sc = Math.min(1, 1000 / Math.max(bmp.width, bmp.height));
      canvas.width = Math.max(1, Math.round(bmp.width * sc));
      canvas.height = Math.max(1, Math.round(bmp.height * sc));
      canvas.getContext("2d", { willReadFrequently: true }).drawImage(bmp, 0, 0, canvas.width, canvas.height);
      const hit = decodeQrFromCanvas(canvas);
      if (hit) connectPcHostUrl(hit);
      else if ($("hl-status")) $("hl-status").textContent = "图片中未识别到二维码，请换清晰截图重试。";
    } catch {
      if ($("hl-status")) $("hl-status").textContent = "识别图片失败，请改用粘贴链接。";
    }
  });
  $("btn-hl-paste")?.addEventListener("click", async () => {
    try {
      const txt = (await navigator.clipboard.readText()).trim();
      if (!txt) { toast("剪贴板为空"); return; }
      if ($("hl-url-in")) $("hl-url-in").value = txt;
      if (txt.startsWith("http://") || txt.startsWith("https://")) connectPcHostUrl(txt);
    } catch {
      $("hl-url-in")?.focus();
      toast("请长按输入框粘贴配对链接");
    }
  });
  let activePairRid = "";
  let pairPollTimer = null;

  function renderPairApprovalBanner(reqs) {
    const banner = $("pair-approve-banner");
    if (!banner) return;
    const req = (reqs || [])[0];
    if (!req) { banner.classList.add("hidden"); return; }
    banner.classList.remove("hidden");
    banner.dataset.rid = req.rid;
    if ($("pair-ap-title")) $("pair-ap-title").textContent = `📱 ${req.device || "手机端"} (${req.client_ip}) 请求连接本机`;
    if ($("pair-ap-sub")) $("pair-ap-sub").textContent = `点击「一键允许」后手机自动免输码登录（剩余 ${req.expires_in}s）`;
  }

  function startLocalPairApprovalPoller() {
    const tick = async () => {
      try {
        const d = await api("/api/pair/pending");
        if (d.short_pin && $("pair-pin-code")) {
          const p = String(d.short_pin);
          $("pair-pin-code").textContent = p.length === 6 ? `${p.slice(0, 3)} ${p.slice(3)}` : p;
        }
        renderPairApprovalBanner(d.requests || []);
      } catch {}
    };
    tick();
    setInterval(tick, 3200);
  }

  $("btn-pair-allow")?.addEventListener("click", async () => {
    const rid = $("pair-approve-banner")?.dataset.rid || "";
    if (!rid) return;
    const r = await api("/api/pair/decide", { method: "POST", body: JSON.stringify({ rid, decision: "approve" }) });
    renderPairApprovalBanner(r.requests || []);
    toast("已放行手机连接，手机端正在自动登录", "ok");
  });
  $("btn-pair-deny")?.addEventListener("click", async () => {
    const rid = $("pair-approve-banner")?.dataset.rid || "";
    if (!rid) return;
    const r = await api("/api/pair/decide", { method: "POST", body: JSON.stringify({ rid, decision: "deny" }) });
    renderPairApprovalBanner(r.requests || []);
    toast("已拒绝该配对请求");
  });
  $("btn-rotate-pin")?.addEventListener("click", async () => {
    const d = await api("/api/pair/pending?rotate=1");
    if (d.short_pin && $("pair-pin-code")) {
      const p = String(d.short_pin);
      $("pair-pin-code").textContent = p.length === 6 ? `${p.slice(0, 3)} ${p.slice(3)}` : p;
      toast("已刷新 6 位数字短码", "ok");
    }
  });

  async function finishPairedToken(tok) {
    if (pairPollTimer) { clearInterval(pairPollTimer); pairPollTimer = null; }
    state.token = tok;
    localStorage.setItem("elara_token", tok);
    $("auth-modal").classList.add("hidden");
    $("auth-err-msg")?.classList.add("hidden");
    $("auth-req-status")?.classList.add("hidden");
    await bootstrap();
    toast("验证成功，已记住本机配对状态", "ok");
  }

  async function submitShortPinOrToken() {
    const raw = $("auth-token-input").value.trim();
    const errEl = $("auth-err-msg");
    if (!raw) {
      if (errEl) { errEl.textContent = "请输入电脑上的 6 位数字短码"; errEl.classList.remove("hidden"); }
      return;
    }
    try {
      const res = await fetch("/api/pair/exchange-pin", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ code: raw }),
      });
      const d = await res.json();
      if (res.ok && d.ok && d.token) {
        await finishPairedToken(d.token);
        return;
      }
      if (errEl) { errEl.textContent = d.error || "配对码不正确，请重试"; errEl.classList.remove("hidden"); }
    } catch {
      if (errEl) { errEl.textContent = "网络异常，无法连接主机"; errEl.classList.remove("hidden"); }
    }
  }

  $("btn-auth-submit").onclick = submitShortPinOrToken;
  $("auth-token-input").addEventListener("input", () => {
    const clean = $("auth-token-input").value.replace(/[\s-]/g, "");
    if (/^\d{6}$/.test(clean)) submitShortPinOrToken();
  });
  $("auth-token-input").addEventListener("keydown", (e) => {
    if (e.key === "Enter") { e.preventDefault(); submitShortPinOrToken(); }
  });

  $("btn-auth-req-pc")?.addEventListener("click", async () => {
    const stEl = $("auth-req-status");
    const errEl = $("auth-err-msg");
    errEl?.classList.add("hidden");
    if (stEl) { stEl.classList.remove("hidden"); stEl.textContent = "正在向电脑发送一键放行请求…"; }
    try {
      const dev = /android/i.test(navigator.userAgent) ? "Android 手机" : (/iphone|ipad/i.test(navigator.userAgent) ? "iPhone" : "手机浏览器");
      const r = await fetch("/api/pair/request", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ device: dev }),
      });
      const d = await r.json();
      if (!d.ok || !d.rid) throw new Error("发送失败");
      activePairRid = d.rid;
      if (stEl) stEl.textContent = "✓ 请求已发送到电脑屏幕！请在电脑上点击「✓ 一键允许」…";
      if (pairPollTimer) clearInterval(pairPollTimer);
      pairPollTimer = setInterval(async () => {
        try {
          const pr = await fetch(`/api/pair/poll?rid=${encodeURIComponent(activePairRid)}`, { cache: "no-store" });
          const pd = await pr.json();
          if (pd.status === "approved" && pd.token) {
            await finishPairedToken(pd.token);
          } else if (pd.status === "denied") {
            clearInterval(pairPollTimer); pairPollTimer = null;
            if (stEl) stEl.textContent = "电脑端拒绝了本次连接请求，可重试或改输 6 位数字码。";
          } else if (pd.status === "expired") {
            clearInterval(pairPollTimer); pairPollTimer = null;
            if (stEl) stEl.textContent = "配对请求已过期，请重新点击发送。";
          }
        } catch {}
      }, 1100);
    } catch {
      if (stEl) stEl.textContent = "发送请求失败，请检查与电脑在同一 Wi-Fi。";
    }
  });

  $("btn-auth-scan-qr")?.addEventListener("click", () => {
    $("auth-modal").classList.add("hidden");
    openHostLinkSheet();
    setTimeout(launchHostQrCamera, 120);
  });
  if (window.ElaraSystemBars?.openLauncher) {
    $("btn-auth-go-standalone")?.classList.remove("hidden");
    $("btn-auth-go-standalone")?.addEventListener("click", () => window.ElaraSystemBars.openLauncher());
  }

  // Bidirectional Finger-Tracking Spring Swipe Drawers (DSH-Go Mobile Parity!)
  const swipe = {
    active: false, locked: "", startX: 0, startY: 0, lastX: 0, startT: 0, width: 300,
    ignoreTarget(el) {
      return Boolean(el?.closest?.("input,textarea,select,pre,code,.h-scroll-row,#cr-tree,.sky-stage,.sheet-panel,dialog"));
    },
  };
  window.addEventListener("touchstart", (e) => {
    if (isWide() || e.touches.length !== 1) return;
    const t = e.touches[0];
    const sbOpen = $("sidebar").classList.contains("open");
    const inspOpen = $("inspector-pane").classList.contains("mobile-open");
    if (!sbOpen && !inspOpen && swipe.ignoreTarget(e.target)) return;
    swipe.active = true;
    swipe.locked = "";
    swipe.startX = swipe.lastX = t.clientX;
    swipe.startY = t.clientY;
    swipe.startT = Date.now();
  }, { passive: true });

  window.addEventListener("touchmove", (e) => {
    if (!swipe.active || e.touches.length !== 1) return;
    const t = e.touches[0];
    const dx = t.clientX - swipe.startX;
    const dy = t.clientY - swipe.startY;
    swipe.lastX = t.clientX;

    if (!swipe.locked) {
      if (Math.abs(dx) < 10 && Math.abs(dy) < 10) return;
      if (Math.abs(dy) > Math.abs(dx) * 0.9) { swipe.active = false; return; }
      const sb = $("sidebar"), insp = $("inspector-pane");
      const sbOpen = sb.classList.contains("open");
      const inspOpen = insp.classList.contains("mobile-open");
      const canLeft = !isDesktop();
      const canRight = !isWide() && state.view === "chat";
      if (sbOpen && dx < 0) {
        swipe.locked = "close-left";
        swipe.width = sb.offsetWidth || 300;
        sb.classList.add("dragging");
      } else if (inspOpen && dx > 0) {
        swipe.locked = "close-right";
        swipe.width = insp.offsetWidth || 320;
        insp.classList.add("dragging");
      } else if (!sbOpen && !inspOpen && canLeft && dx > 0 && (swipe.startX < 180 || state.view !== "chat")) {
        swipe.locked = "open-left";
        swipe.width = sb.offsetWidth || 300;
        sb.classList.add("dragging");
        $("drawer-backdrop").classList.remove("hidden");
      } else if (!sbOpen && !inspOpen && canRight && dx < 0 && (window.innerWidth - swipe.startX < 180)) {
        swipe.locked = "open-right";
        swipe.width = insp.offsetWidth || 320;
        insp.classList.add("dragging");
        $("drawer-backdrop").classList.remove("hidden");
      } else {
        swipe.active = false;
        return;
      }
    }

    const w = swipe.width;
    const bd = $("drawer-backdrop");
    if (swipe.locked === "open-left") {
      const clamped = Math.max(0, Math.min(w, dx));
      $("sidebar").style.transform = `translate3d(${clamped - w}px, 0, 0)`;
      bd.style.opacity = String((clamped / w).toFixed(3));
    } else if (swipe.locked === "close-left") {
      const clamped = Math.min(0, Math.max(-w, dx));
      $("sidebar").style.transform = `translate3d(${clamped}px, 0, 0)`;
      bd.style.opacity = String((1 + clamped / w).toFixed(3));
    } else if (swipe.locked === "open-right") {
      const clamped = Math.min(0, Math.max(-w, dx));
      $("inspector-pane").style.transform = `translate3d(${w + clamped}px, 0, 0)`;
      bd.style.opacity = String((-clamped / w).toFixed(3));
    } else if (swipe.locked === "close-right") {
      const clamped = Math.max(0, Math.min(w, dx));
      $("inspector-pane").style.transform = `translate3d(${clamped}px, 0, 0)`;
      bd.style.opacity = String((1 - clamped / w).toFixed(3));
    }
  }, { passive: true });

  window.addEventListener("touchend", () => {
    if (!swipe.active || !swipe.locked) { swipe.active = false; return; }
    const dx = swipe.lastX - swipe.startX;
    const dt = Math.max(16, Date.now() - swipe.startT);
    const vel = Math.abs(dx) / dt;
    const w = swipe.width;
    const sb = $("sidebar"), insp = $("inspector-pane"), bd = $("drawer-backdrop");
    sb.classList.remove("dragging");
    insp.classList.remove("dragging");
    sb.style.transform = "";
    insp.style.transform = "";
    bd.style.opacity = "";

    const commit = Math.abs(dx) > w * 0.28 || vel > 0.38;
    if (swipe.locked === "open-left") {
      if (commit && dx > 0) { sb.classList.add("open"); bd.classList.remove("hidden"); }
      else closeOverlays();
    } else if (swipe.locked === "close-left") {
      if (commit && dx < 0) closeOverlays();
      else { sb.classList.add("open"); bd.classList.remove("hidden"); }
    } else if (swipe.locked === "open-right") {
      if (commit && dx < 0) { insp.classList.add("mobile-open"); bd.classList.remove("hidden"); }
      else closeOverlays();
    } else if (swipe.locked === "close-right") {
      if (commit && dx > 0) closeOverlays();
      else { insp.classList.add("mobile-open"); bd.classList.remove("hidden"); }
    }
    swipe.active = false;
    swipe.locked = "";
  }, { passive: true });

  document.addEventListener("visibilitychange", () => {
    if (document.visibilityState === "visible") {
      companionPlanner?.consumeWidgetToggles?.();
    }
  });
  window.__elaraPlansSynced = (nextPlans) => {
    if (state.boot && Array.isArray(nextPlans)) {
      state.boot.plans = nextPlans;
      companionPlanner?.syncWidget?.();
      if (state.view === "companion") companionPlanner?.show?.();
    }
  };

  // ── ELARA Cortex 4-Layer Global Memory Compression & Hub Federation UI ──
  const CORTEX_CAT_LABELS = {
    identity: "身份", preference: "偏好", project: "项目", routine: "习惯", boundary: "忌讳", skill: "技能",
  };

  async function renderCortexPanel(explicitData = null) {
    const profBox = $("cortex-profile-box");
    const factsBox = $("cortex-facts-list");
    if (!profBox || !factsBox) return;
    let cx = explicitData || state.boot?.cortex || null;
    if (!cx) {
      try { cx = await api("/api/cortex/memory"); } catch { return; }
    }
    if (state.boot) state.boot.cortex = cx;
    const prof = cx.profile || {};
    const stats = prof.last_stats || {};
    const badge = $("cortex-stats-badge");
    if (badge) {
      badge.textContent = stats.ratio_pct > 0
        ? `已压缩 ${stats.ratio_pct}% · ${cx.active_count || 0} 条核心记忆`
        : `${cx.active_count || 0} 条结构化记忆 · v${prof.version || 1}`;
      badge.className = `tag-pill ${stats.ratio_pct > 0 ? "ok" : "active"}`;
    }
    if ($("chk-cortex-auto")) $("chk-cortex-auto").checked = prof.auto_compress !== false;

    const rows = [
      ["综合理解", prof.summary || "尚未执行全局提炼，点下方「一键全局压缩提取」从历史对话沉淀个人画像。"],
      ["重点项目", prof.active_projects || "—"],
      ["技术与设备", prof.tech_stack || "—"],
      ["偏好与风格", [prof.preferences, prof.communication_style].filter(Boolean).join(" · ") || "—"],
      ["明确忌讳", prof.boundaries || "—"],
    ];
    profBox.innerHTML = rows.map(([k, v]) => `
      <div class="cortex-kv">
        <span class="cortex-k">${esc(k)}</span>
        <span class="cortex-v">${esc(v)}</span>
      </div>
    `).join("");

    let lastDeletedFact = null;
    const srcLabel = (s) => ({ chat: "对话提取", compress: "全局压缩", manual: "手动录入", devhub: "DevHub 同步" }[String(s || "").toLowerCase()] || "本机记录");
    const renderFactsList = (undoFact = null) => {
      const undoHtml = undoFact
        ? `<div id="cortex-undo-bar" class="cortex-undo-bar"><span>已删除「${esc(String(undoFact.content || "").slice(0, 26))}」</span><button type="button" id="btn-cortex-undo-del" class="act-pill primary" style="height:26px;font-size:12px;">↩ 撤销删除</button></div>`
        : "";
      const facts = Array.isArray(cx.facts) ? cx.facts : [];
      factsBox.innerHTML = undoHtml + (facts.length
        ? facts.slice(0, 18).map((f) => `
            <div class="cortex-fact-row">
              <div style="flex:1;min-width:0;">
                <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;">
                  <span class="tag-pill">${esc(CORTEX_CAT_LABELS[f.category] || f.category || "记忆")}</span>
                  <span class="cortex-fact-txt">${esc(f.content)}</span>
                </div>
                <div class="cortex-fact-meta">
                  <span>来源：${esc(srcLabel(f.source))}</span>
                  <span>·</span>
                  <span>范围：全局对话注入（仅存本机）</span>
                </div>
              </div>
              <div class="cortex-fact-actions">
                <button type="button" class="cortex-edit-btn" data-cf-edit="${esc(f.id)}" title="编辑这条记忆">编辑</button>
                <button type="button" class="cortex-del-btn" data-cf-del="${esc(f.id)}" title="删除（会二次确认）">✕</button>
              </div>
            </div>
          `).join("")
        : '<div class="row-sub" style="padding:4px 0;">暂无结构化偏好，对话满 12 轮将自动静默提炼，也可随时一键提取。</div>');

      $("btn-cortex-undo-del")?.addEventListener("click", async () => {
        if (!lastDeletedFact) return;
        const restore = lastDeletedFact;
        lastDeletedFact = null;
        await api("/api/cortex/facts", {
          method: "POST",
          body: JSON.stringify({ content: restore.content, category: restore.category || "preference", source: restore.source || "manual" }),
        });
        const fresh = await api("/api/cortex/memory");
        renderCortexPanel(fresh);
        toast("已撤销删除，恢复该条记忆 ✓", "ok");
      });

      factsBox.querySelectorAll("[data-cf-edit]").forEach((btn) => {
        btn.onclick = async () => {
          const item = (cx.facts || []).find((x) => x.id === btn.dataset.cfEdit);
          if (!item) return;
          const nextTxt = await openDialog({
            title: "编辑长期记忆",
            body: `来源：${srcLabel(item.source)} · 范围：全局对话注入`,
            input: true,
            defaultValue: item.content || "",
            confirmText: "保存修改",
          });
          if (!nextTxt || nextTxt.trim() === item.content) return;
          await api(`/api/cortex/facts/${encodeURIComponent(item.id)}`, { method: "DELETE" });
          await api("/api/cortex/facts", {
            method: "POST",
            body: JSON.stringify({ content: nextTxt.trim(), category: item.category || "preference", source: "manual" }),
          });
          const fresh = await api("/api/cortex/memory");
          renderCortexPanel(fresh);
          toast("记忆已更新 ✓", "ok");
        };
      });

      factsBox.querySelectorAll("[data-cf-del]").forEach((btn) => {
        btn.onclick = async () => {
          const item = (cx.facts || []).find((x) => x.id === btn.dataset.cfDel);
          if (!item) return;
          const ok = await openDialog({
            title: "确认删除该条长期记忆？",
            body: `「${item.content}」\n删除后将不再注入后续对话（删除后可点击撤销恢复）。`,
            confirmText: "确认删除",
            danger: true,
          });
          if (!ok) return;
          const r = await api(`/api/cortex/facts/${encodeURIComponent(item.id)}`, { method: "DELETE" });
          if (r.ok) {
            lastDeletedFact = item;
            cx = await api("/api/cortex/memory");
            if (state.boot) state.boot.cortex = cx;
            renderFactsList(lastDeletedFact);
            toast("已删除该条记忆（可点击「↩ 撤销删除」恢复）");
          }
        };
      });
    };
    renderFactsList(null);

    const dhWrap = $("cortex-devhub-wrap");
    const dhList = $("cortex-devhub-list");
    const dhMems = Array.isArray(cx.devhub_memories) ? cx.devhub_memories : [];
    if (dhWrap && dhList) {
      dhWrap.classList.toggle("hidden", !dhMems.length);
      if (dhMems.length) {
        dhList.innerHTML = dhMems.slice(0, 8).map((m) => `
          <div class="cortex-fact-row">
            <span class="tag-pill ok">${esc(m.code || m.scope || "Hub")}</span>
            <span class="cortex-fact-txt"><b>${esc(m.key)}</b>：${esc(String(m.content || "").replace(/\s+/g, " ").slice(0, 90))}</span>
          </div>
        `).join("");
      }
    }
  }

  $("btn-cortex-compress")?.addEventListener("click", async () => {
    const btn = $("btn-cortex-compress");
    btn.disabled = true; btn.textContent = "全局提炼压缩中…";
    try {
      const r = await api("/api/cortex/compress", { method: "POST", body: JSON.stringify({ conv_limit: 12 }) });
      if (!r.ok) { toast(r.error || "压缩失败", "err"); return; }
      renderCortexPanel(r.snapshot);
      const st = r.stats || {};
      toast(`✓ 全局记忆压缩完成：新增 ${st.added || 0} 条、冲突替代 ${st.superseded || 0} 条，体积压缩 ${st.ratio_pct || 0}%`, "ok");
    } finally {
      btn.disabled = false; btn.textContent = "✦ 一键全局压缩提取";
    }
  });

  $("chk-cortex-auto")?.addEventListener("change", async (e) => {
    const r = await api("/api/cortex/profile", {
      method: "POST",
      body: JSON.stringify({ auto_compress: e.target.checked }),
    });
    if (r.ok && state.boot?.cortex) state.boot.cortex.profile = r.profile;
    toast(e.target.checked ? "已开启每 12 轮自动静默提取压缩" : "已关闭自动提取（可随时手动一键压缩）");
  });

  $("btn-cortex-fact-add")?.addEventListener("click", async () => {
    const inp = $("cortex-fact-in");
    const txt = inp?.value.trim() || "";
    if (!txt) return;
    const cat = $("cortex-fact-cat")?.value || "preference";
    const r = await api("/api/cortex/facts", {
      method: "POST",
      body: JSON.stringify({ content: txt, category: cat }),
    });
    if (!r.ok) { toast(r.error || "添加失败", "err"); return; }
    inp.value = "";
    const fresh = await api("/api/cortex/memory");
    renderCortexPanel(fresh);
    toast(r.status === "superseded" ? "已自动更新并替代旧偏好" : "已加入 Cortex 结构化记忆", "ok");
  });

  $("btn-cortex-to-devhub")?.addEventListener("click", async () => {
    const cx = state.boot?.cortex || await api("/api/cortex/memory");
    const preview = String(cx?.prompt_preview || "").trim();
    if (!preview) { toast("请先执行一次全局压缩提取再同步到 Developer Hub"); return; }
    await sendToDevHubApproval({
      kind: "memory_candidate",
      title: "ELARA Cortex 个人理解画像同步",
      content: preview,
      summary: `来自 ELARA Omni Cortex 全局记忆压缩（${cx.active_count || 0} 条结构化事实）`,
    });
  });

  if (isWide()) $("btn-inspector-toggle").classList.add("active");
  bootstrap().catch(() => {});
})();
