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
    const allViews = window.ElaraModules
      ? window.ElaraModules.allViewIds()
      : ["home", "chat", "bots", "companion", "avatars", "hive", "skydive", "pilot", "apihub", "agents", "evolve", "features", "settings"];
    for (const v of allViews) {
      $(`view-${v}`)?.classList.toggle("hidden", v !== name);
    }
    document.querySelectorAll(".sb-nav-btn[data-nav]").forEach((b) => {
      b.classList.toggle("active", b.dataset.nav === name);
    });
    if (
      ["chat", "hive", "avatars", "skydive", "pilot", "agents", "apihub", "evolve"].includes(name)
      || Boolean($("sb-nav-more")?.querySelector(`[data-nav="${name}"]`))
    ) {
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
    window.ElaraModules?.onViewChange(name);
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
    const warnBar = $("chat-auth-warn-bar");
    if (warnBar) {
      warnBar.classList.toggle("hidden", !sum.authExpired);
      if (sum.authExpired && $("chat-auth-warn-text")) {
        $("chat-auth-warn-text").textContent = `⚠ ${sum.engineName} 登录态已过期，发消息将返回 401（可立即续登或配置永久 API Key）`;
      }
    }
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
    window.__elaraBootReady = true;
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
    // Non-blocking proactive auth check for active WorkBuddy CLI session so 401 expiry surfaces before chatting
    if (!window.__ELARA_STANDALONE__ && !state._wbProbed) {
      const curA = (state.boot.agents || []).find((x) => x.id === state.selectedAgentId);
      if (curA && curA.id === "workbuddy" && curA.auth?.method === "local_cli"
          && !curA.auth?.credentials?.verified_auth && !curA.auth?.expired) {
        state._wbProbed = true;
        setTimeout(() => {
          api("/api/agents/verify-auth", {
            method: "POST",
            body: JSON.stringify({ agent_id: "workbuddy" }),
          }).then((res) => {
            if (res?.agents && state.boot) {
              state.boot.agents = res.agents;
              updateEngineBadges();
              if (state.view === "agents") renderAgentsPage();
            }
          }).catch(() => {});
        }, 1200);
      }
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

  // ── Modularized Chat Stream, Reasoning Split, Approvals & Attachments (chat_stream.js) ──
  const chatStream = window.createChatStreamUI({
    $, api, esc, toast, state, ROUTE_LABELS, shortModel, renderMd, enhanceCodeBlocks,
    isHealthy, setView, openDialog, openModelSheet, openAgentAuthSheet, saveSetting,
    sendToDevHubApproval, refreshConversations, renderConversations, renderInspectorSession,
    updateEngineBadges,
    getSkydive: () => skydive,
    getCompanionPlanner: () => companionPlanner,
    getBotsHub: () => botsHub,
    getCallStage: () => callStage,
    getStation: () => station,
  });
  const {
    maybeScrollBottom, renderCommittedMessages, connectStream, setRunningUI,
    selectConversation, renderPendingImages, sendPrompt,
  } = chatStream;

  // ── Modularized Auth Sheet & Per-Engine Model/Credits Bottom Sheet (auth_models.js) ──
  const authModelsUI = window.createAuthModelsUI({
    $, api, esc, state, isHealthy, toast, setView,
    agentAvatarHtml, getAgentModelChoice, updateRouteUI, updateEngineBadges,
    renderAgentsPage: () => renderAgentsPage(),
    fmtTok, stripCtxDup,
  });
  function openAgentAuthSheet(agent, opts = {}) { return authModelsUI.openAgentAuthSheet(agent, opts); }
  function openModelSheet() { return authModelsUI.openModelSheet(); }
  window.__elaraOpenModelSheet = openModelSheet;

  $("btn-chat-auth-fix")?.addEventListener("click", () => {
    const ag = (state.boot?.agents || []).find((x) => x.id === state.selectedAgentId);
    if (ag) openAgentAuthSheet(ag);
  });
  $("btn-chat-auth-fallback")?.addEventListener("click", () => {
    state.selectedAgentId = "elara";
    updateEngineBadges();
    toast("已切回 ELARA Omni 主引擎", "ok");
  });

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
  const mobilePilotUI = window.createMobilePilotUI
    ? window.createMobilePilotUI({ $, api, esc, toast })
    : null;
  if (mobilePilotUI) window.ElaraModules?.register("pilot", mobilePilotUI);
  if ($("btn-sky-open-pilot")) $("btn-sky-open-pilot").onclick = () => setView("pilot");
  if ($("btn-feat-open-pilot")) $("btn-feat-open-pilot").onclick = () => setView("pilot");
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

  // ── Modularized Agent Center & Official DSH Bridge (agents_view.js) ──
  const agentsView = window.createAgentsViewUI({
    $, api, esc, toast, state, isHealthy, getAgentModelChoice, agentAvatarHtml,
    updateEngineBadges, openModelSheet, openAgentAuthSheet, setView, selectConversation,
    bootstrap, enhanceSelects, renderActiveNowCards,
    getCapabilityLab: () => capabilityLab,
  });
  function renderDshBridgeCard(st) { return agentsView.renderDshBridgeCard(st); }
  function renderAgentsPage() { return agentsView.renderAgentsPage(); }
  function openChannelEditor(c) { return agentsView.openChannelEditor(c); }

  // ── Modularized Settings View, LAN Doctor, APK Relay & OTA (settings_view.js) ──
  const settingsView = window.createSettingsViewUI({
    $, api, esc, toast, state, renderAccountUI, buildVersionTag, enhanceSelects,
    updateEngineBadges, syncThemeChrome, renderInspectorSession, setView,
  });
  function renderSettingsPage() { return settingsView.renderSettingsPage(); }
  function refreshLanDoctor() { return settingsView.refreshLanDoctor(); }
  function refreshApkRelayCard() { return settingsView.refreshApkRelayCard(); }
  function saveSetting(patch) { return settingsView.saveSetting(patch); }
  function checkAndPromptOta(opts) { return settingsView.checkAndPromptOta(opts); }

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
      if (window.ElaraSystemBars || !isDesktop()) openHostLinkSheet();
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

  // OTA update handlers now live in settings_view.js.

  // ── Modularized Mobile <-> PC Host Linkage, QR Scanner & Pairing (host_link.js) ──
  const hostLink = window.createHostLink({
    $, api, esc, state, toast, closeOverlays, setView, openFeatureSubpage, bootstrap,
  });
  function openHostLinkSheet() { return hostLink.openHostLinkSheet(); }
  function startLocalPairApprovalPoller() { return hostLink.startLocalPairApprovalPoller(); }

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

  // ── Modularized ELARA Cortex 4-Layer Global Memory Compression UI (cortex_ui.js) ──
  const cortexUI = window.createCortexUI({ $, api, esc, state, toast, openDialog, sendToDevHubApproval });
  function renderCortexPanel(explicitData = null) { return cortexUI.renderCortexPanel(explicitData); }

  if (isWide()) $("btn-inspector-toggle").classList.add("active");
  bootstrap()
    .then(() => window.ElaraModules?.bootDynamicModules({ api, $, esc, toast, setView }))
    .catch(() => {});
})();
