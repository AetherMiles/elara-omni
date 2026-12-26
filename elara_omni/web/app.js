(() => {
  const state = {
    boot: null,
    view: "home",
    filterStatus: "all",
    filterAgent: "",
    activeConvId: "",
    activeConv: null,
    selectedAgentId: "elara",
    selectedChannelId: "",
    attachScreen: false,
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
    elara: "ico-indigo", dsh: "ico-blue", claude: "ico-amber", codex: "ico-purple",
    opencode: "ico-slate", gemini: "ico-blue", qwen: "ico-indigo",
  };

  // ── Sonner-Style Floating Toast & Frosted In-App Dialog (Zero browser alert/prompt!) ──
  function toast(msg, kind = "info") {
    const stack = $("toast-stack");
    const el = document.createElement("div");
    el.className = `toast-item ${kind === "ok" ? "ok" : kind === "err" ? "err" : ""}`;
    el.textContent = String(msg || "");
    stack.appendChild(el);
    setTimeout(() => {
      el.classList.add("out");
      setTimeout(() => el.remove(), 200);
    }, 2400);
  }

  function openDialog({ title = "提示", body = "", input = false, defaultValue = "", placeholder = "", confirmText = "确定", danger = false } = {}) {
    return new Promise((resolve) => {
      const wrap = $("app-dialog");
      const inp = $("dlg-input");
      const okBtn = $("dlg-ok");
      $("dlg-title").textContent = title;
      $("dlg-body").textContent = body;
      $("dlg-body").classList.toggle("hidden", !body);
      inp.classList.toggle("hidden", !input);
      inp.value = defaultValue || "";
      inp.placeholder = placeholder || "";
      okBtn.textContent = confirmText;
      okBtn.className = `act-pill ${danger ? "danger" : "primary"}`;
      wrap.classList.remove("hidden");
      if (input) setTimeout(() => { inp.focus(); inp.select(); }, 60);

      const finish = (val) => {
        wrap.classList.add("hidden");
        okBtn.onclick = $("dlg-cancel").onclick = wrap.onclick = inp.onkeydown = null;
        resolve(val);
      };
      okBtn.onclick = () => finish(input ? inp.value.trim() : true);
      $("dlg-cancel").onclick = () => finish(input ? null : false);
      wrap.onclick = (e) => { if (e.target === wrap) finish(input ? null : false); };
      inp.onkeydown = (e) => {
        if (e.key === "Enter") { e.preventDefault(); finish(inp.value.trim()); }
        if (e.key === "Escape") finish(null);
      };
    });
  }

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
    if (v >= 1_000_000) return `${(v / 1_000_000).toFixed(2)}M`;
    if (v >= 1000) return `${(v / 1000).toFixed(1)}K`;
    return String(v);
  }

  // ── Battle-Tested Open-Source Markdown Pipeline (marked + DOMPurify + highlight.js) ──
  if (window.marked) {
    window.marked.setOptions({ gfm: true, breaks: true });
  }

  function renderMd(raw) {
    const text = String(raw || "");
    if (!text) return "";
    if (window.marked) {
      const dirty = window.marked.parse(text);
      return window.DOMPurify
        ? window.DOMPurify.sanitize(dirty, { USE_PROFILES: { html: true } })
        : dirty;
    }
    return `<p>${esc(text).replace(/\n/g, "<br>")}</p>`;
  }

  function enhanceCodeBlocks(root) {
    if (!root) return;
    root.querySelectorAll("pre").forEach((pre) => {
      if (pre.parentElement?.classList.contains("code-block-wrap")) return;
      const code = pre.querySelector("code");
      let lang = "code";
      if (code) {
        const m = (code.className || "").match(/language-([\w-]+)/);
        if (m) lang = m[1];
        if (window.hljs && !code.dataset.highlighted) {
          try { window.hljs.highlightElement(code); } catch {}
        }
      }
      const wrap = document.createElement("div");
      wrap.className = "code-block-wrap";
      const head = document.createElement("div");
      head.className = "code-block-head";
      head.innerHTML = `<span>${esc(lang)}</span><button class="code-copy-btn">复制</button>`;
      head.querySelector(".code-copy-btn").onclick = async (ev) => {
        await navigator.clipboard.writeText(code ? code.textContent : pre.textContent);
        ev.target.textContent = "已复制";
        setTimeout(() => { ev.target.textContent = "复制"; }, 1200);
      };
      pre.parentNode.insertBefore(wrap, pre);
      wrap.appendChild(head);
      wrap.appendChild(pre);
    });
  }

  // ── Radix / Floating-UI Style Custom Elevated Popover (ZERO native grey <select>!) ──
  function closePopover() {
    $("elara-popover").classList.add("hidden");
  }

  function openPopoverMenu(anchorEl, items, currentVal, onSelect) {
    const pop = $("elara-popover");
    pop.innerHTML = "";
    for (const it of items) {
      const btn = document.createElement("button");
      btn.type = "button";
      const active = String(it.value) === String(currentVal);
      btn.className = "popover-item" + (active ? " active" : "");
      btn.innerHTML = `
        <div style="min-width:0;flex:1;">
          <div class="popover-item-title">${esc(it.label)}</div>
          ${it.sub ? `<div class="popover-item-sub">${esc(it.sub)}</div>` : ""}
        </div>
        ${active ? '<svg class="popover-check" viewBox="0 0 24 24"><polyline points="20 6 9 17 4 12"/></svg>' : ""}
      `;
      btn.onclick = (ev) => {
        ev.stopPropagation();
        closePopover();
        onSelect(it.value, it.label);
      };
      pop.appendChild(btn);
    }
    pop.classList.remove("hidden");
    const ar = anchorEl.getBoundingClientRect();
    const pr = pop.getBoundingClientRect();
    let left = Math.min(window.innerWidth - pr.width - 12, Math.max(12, ar.right - pr.width));
    let top = ar.bottom + 6;
    if (top + pr.height > window.innerHeight - 12) {
      top = Math.max(12, ar.top - pr.height - 6);
    }
    pop.style.left = `${Math.round(left)}px`;
    pop.style.top = `${Math.round(top)}px`;
  }

  function enhanceSelects(root = document) {
    root.querySelectorAll("select.clean-select, select.clean-input").forEach((sel) => {
      let btn = sel.nextElementSibling;
      if (!btn || !btn.classList.contains("select-pill-btn")) {
        btn = document.createElement("button");
        btn.type = "button";
        btn.className = "select-pill-btn" + (sel.classList.contains("clean-input") ? " full" : "");
        sel.classList.add("native-select-hidden");
        sel.parentNode.insertBefore(btn, sel.nextSibling);
        btn.onclick = (ev) => {
          ev.stopPropagation();
          const opts = Array.from(sel.options).map((o) => ({
            value: o.value, label: o.textContent, sub: o.dataset.sub || "",
          }));
          openPopoverMenu(btn, opts, sel.value, (val) => {
            sel.value = val;
            syncSelectLabel(sel, btn);
            sel.dispatchEvent(new Event("change", { bubbles: true }));
          });
        };
      }
      syncSelectLabel(sel, btn);
    });
  }

  function syncSelectLabel(sel, btn) {
    const opt = sel.options[sel.selectedIndex] || sel.options[0];
    const lbl = opt ? opt.textContent : "选择";
    btn.innerHTML = `<span style="overflow:hidden;text-overflow:ellipsis;">${esc(lbl)}</span><svg viewBox="0 0 24 24"><path d="m6 9 6 6 6-6"/></svg>`;
  }

  document.addEventListener("click", (e) => {
    const pop = $("elara-popover");
    if (!pop.classList.contains("hidden") && !pop.contains(e.target)) closePopover();
  });

  const AGENT_SVG = {
    dsh: '<svg viewBox="0 0 24 24"><path d="M3 14c2-5 6-8 11-7 3 .6 5 2.7 7 5-2 4-6 6-11 6-3 0-5.5-1.3-7-4z"/><circle cx="15" cy="11.5" r="1.2" fill="currentColor"/></svg>',
    claude: '<svg viewBox="0 0 24 24"><path d="M12 3v18M3 12h18M5.6 5.6l12.8 12.8M18.4 5.6 5.6 18.4"/></svg>',
    codex: '<svg viewBox="0 0 24 24"><polygon points="12 2 20.5 7 20.5 17 12 22 3.5 17 3.5 7 12 2"/><circle cx="12" cy="12" r="3"/></svg>',
    gemini: '<svg viewBox="0 0 24 24"><path d="M12 2c1 5.5 4.5 9 10 10-5.5 1-9 4.5-10 10-1-5.5-4.5-9-10-10 5.5-1 9-4.5 10-10z"/></svg>',
    qwen: '<svg viewBox="0 0 24 24"><polygon points="12 3 20 8 20 16 12 21 4 16 4 8 12 3"/><path d="M12 8v8M8 12h8"/></svg>',
    opencode: '<svg viewBox="0 0 24 24"><rect x="4" y="4" width="16" height="16" rx="3"/><path d="M9 9h6v6H9z"/></svg>',
  };

  function agentAvatarHtml(a, size = 36) {
    if (a.id === "elara") {
      return `<img src="/elara-icon.png" class="brand-avatar" style="width:${size}px;height:${size}px;" alt="ELARA" />`;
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

  function setView(name) {
    state.view = name;
    for (const v of ["home","chat", "hive", "skydive", "apihub", "agents", "features", "settings"]) {
      $(`view-${v}`).classList.toggle("hidden", v !== name);
    }
    document.querySelectorAll(".sb-nav-btn").forEach((b) => {
      b.classList.toggle("active", b.dataset.nav === name);
    });
    const isChat = name === "chat";
    $("btn-back").classList.toggle("hidden", isChat || isDesktop());
    $("btn-model-capsule").classList.toggle("hidden", !isChat);
    $("btn-inspector-toggle").classList.toggle("hidden", !isChat);
    $("inspector-pane").classList.toggle("hidden", !isChat);
    if (isChat) {
      $("top-act-ico").innerHTML = ICO_PHONE;
      $("btn-top-action").title = "Skydive 语音看屏";
    } else if (name === "hive") {
      $("top-act-ico").innerHTML = ICO_PLUS;
      $("btn-top-action").title = "派发任务";
    } else {
      $("top-act-ico").innerHTML = ICO_REFRESH;
      $("btn-top-action").title = "刷新";
    }
    closeOverlays();
    if(name==="home") station.home(); else station.stats();
    if (name === "hive") hive.show(); else hive.pause();
    if (name === "skydive") syncSkydiveStatus();
    if (name === "apihub") renderApiHubPage();
    if (name === "agents") renderAgentsPage(); else capabilityLab.pause();
    if (name === "features") { showFeaturesHome(); renderFeaturesHeader(); }
    if (name === "settings") renderSettingsPage();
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

  function updateEngineBadges() {
    const s = state.boot?.settings || {};
    const route = s.billing_route || "deepseek_account";
    const a = (state.boot?.agents || []).find((x) => x.id === state.selectedAgentId) || { name: "ELARA Omni" };
    const chs = state.boot?.channels || [];
    let c = chs.find((x) => x.id === state.selectedChannelId) || chs[0];
    if (route === "local_free") {
      c = chs.find((x) => x.kind === "ollama") || c;
    }
    const eff = EFFORT_LABELS[s.thinking_effort || "high"] || "高";
    const mName = c ? shortModel(c.model) : "V4.1 Flash";
    const rTag = ROUTE_LABELS[route] || "账号额度";
    $("chip-engine-lbl").textContent = a.name;
    $("header-pill-text").textContent = route === "local_free"
      ? `${mName} · 本地 ¥0`
      : `${mName} · ${eff} · ${rTag}`;
    if ($("active-ch-tag") && c) $("active-ch-tag").textContent = mName;
    if ($("set-cur-model-lbl")) $("set-cur-model-lbl").textContent = `${mName} (${rTag})`;
    if ($("insp-model-val")) $("insp-model-val").textContent = mName;
    if ($("insp-effort-val")) $("insp-effort-val").textContent = eff;
    $("btn-toggle-plan").classList.toggle("on", Boolean(s.plan_mode));
    if ($("insp-plan-chk")) $("insp-plan-chk").checked = Boolean(s.plan_mode);
    updateRouteUI();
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

  async function bootstrap() {
    state.boot = await api("/api/bootstrap");
    document.body.dataset.theme = state.boot.settings.theme || "mist_blue";
    syncDevhubLinks();
    const evo = state.boot.evolution;
    const verTag = buildVersionTag(state.boot);
    $("evo-badge").textContent = `Lv.${evo.level} ${evo.rank} · ${evo.xp} XP`;
    $("host-sub").innerHTML = `<span class="live-dot"></span><span class="host-sub-txt">运行中 · ${esc(verTag)}</span>`;
    $("host-sub").title = `运行中 · ${verTag}`;
    $("insp-ver-val").textContent = `ELARA ${verTag}`;

    const defA = state.boot.agents.find((x) => x.id === state.boot.settings.default_agent && isHealthy(x));
    state.selectedAgentId = defA ? defA.id : "elara";
    state.selectedChannelId = state.boot.active_channel_id || (state.boot.channels[0]?.id || "");
    updateEngineBadges();
    renderAccountUI(state.boot.account);
    renderAgentPills();
    renderConversations();
    renderInspectorPlugins();
    renderInspectorSession();
    enhanceSelects();

    if (state.view==="home") setView("home");
    if (state.view==="chat" && !state.activeConvId && state.boot.conversations.length) {
      await selectConversation(state.boot.conversations[0].id);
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
    $("insp-perm-sel").value = s.permission_mode || "confirm_writes";
    $("insp-plan-chk").checked = Boolean(s.plan_mode);
    $("insp-preset-sel").value = s.agent_preset || "standard";
    enhanceSelects($("inspector-pane"));
    updateEngineBadges();
  }

  function renderInspectorPlugins() {
    const box = $("insp-plugins-list");
    const items = state.boot?.plugins_overview || [];
    box.innerHTML = items.map((p) => `
      <div class="group-row no-ico">
        <div class="row-body">
          <div class="row-title" style="font-size:14px;">${esc(p.name)}</div>
          <div class="row-sub">${esc(p.desc)}</div>
        </div>
        <span class="tag-pill ${p.enabled ? "ok" : ""}">${p.enabled ? "已启用" : "已停用"}</span>
      </div>
    `).join("") || '<div class="group-row no-ico"><div class="row-sub">暂无已加载插件。</div></div>';
  }

  // ── Smart Scroll & Surgical Zero-Flicker Streaming ──
  function maybeScrollBottom(force = false) {
    const sc = $("messages-scroll");
    if (force || state.pinnedToBottom) {
      sc.scrollTop = sc.scrollHeight;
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
    return s.startsWith("❌") || s.includes("Error:") || s.includes("MISSING_CREDENTIAL") || s.includes("ACCOUNT_SIGN_IN_REQUIRED") || s.includes("尚未认证") || s.includes("HTTP 401") || s.includes("HTTP 403") || s.includes("at async ");
  }

  function renderCommittedMessages() {
    const list = $("messages-committed");
    const hasAny = state.messages.length > 0 || Boolean(state.streamText || state.streamReasoning || state.streamSteps.length);
    $("empty-hero").classList.toggle("hidden", hasAny);
    const collapse = Boolean(state.boot?.settings?.collapse_process_on_done);
    let html = "";
    for (let idx = 0; idx < state.messages.length; idx++) {
      const m = state.messages[idx];
      let reasonHtml = "";
      if (m.role === "assistant" && m.meta?.reasoning) {
        reasonHtml = `<details class="reasoning-card"><summary>已深度思考 · ${m.meta.reasoning.length} 字 ⌄</summary><div class="reasoning-body">${esc(m.meta.reasoning)}</div></details>`;
      }
      let proc = "";
      if (m.steps && m.steps.length) {
        const allOk = m.steps.every((s) => s.ok !== false);
        const lines = m.steps.map((s) => `<div class="step-row ${s.ok ? "ok" : "err"}">${esc(s.badge)} ${s.ms ? `· ${s.ms}ms` : ""}</div>`).join("");
        proc = `<details class="process-card" ${collapse ? "" : "open"}><summary><span class="p-dot" style="background:${allOk ? "var(--ok)" : "var(--danger)"};"></span>${allOk ? "已完成" : "执行异常"} · ${m.steps.length} 步<span class="p-chev">›</span></summary>${lines}</details>`;
      }
      let bubble = "";
      if (m.role === "user") {
        bubble = `<div class="msg-bubble">${esc(m.content)}</div>`;
      } else if (isErrorContent(m.content)) {
        const headline = (m.content.includes("尚未认证") || m.content.includes("MISSING_CREDENTIAL")) ? "模型或外部 Agent 尚未完成认证" : "本次执行遇到异常";
        bubble = `
          <div class="err-recovery-card">
            <div class="err-recovery-head">${headline}</div>
            <div class="err-recovery-detail">${esc(m.content.slice(0, 600))}</div>
            <div class="err-recovery-actions">
              <button class="act-pill primary" style="height:28px;font-size:12px;" data-retry-msg="${idx}">一键重试</button>
              <button class="act-pill soft" style="height:28px;font-size:12px;" data-switch-elara="${idx}">切回 ELARA Omni</button>
              <button class="act-pill neutral" style="height:28px;font-size:12px;" data-open-apihub="1">打开 API 中心</button>
            </div>
          </div>`;
      } else {
        bubble = `<div class="msg-bubble">${renderMd(m.content)}</div>`;
      }
      const tools = m.role === "assistant"
        ? `<div class="msg-tools">
            <button class="msg-tool-btn" data-copy-msg="${idx}"><svg viewBox="0 0 24 24"><rect x="9" y="9" width="13" height="13" rx="2"/><path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1"/></svg>复制</button>
            <button class="msg-tool-btn" data-retry-msg="${idx}"><svg viewBox="0 0 24 24"><path d="M21 12a9 9 0 1 1-2.64-6.36L21 8"/><path d="M21 3v5h-5"/></svg>重试</button>
            <button class="msg-tool-btn" data-speak-msg="${idx}"><svg viewBox="0 0 24 24"><polygon points="11 5 6 9 2 9 2 15 6 15 11 19 11 5"/><path d="M15.54 8.46a5 5 0 0 1 0 7.07"/></svg>朗读</button>
            <button class="msg-tool-btn" data-evo-skill="${idx}"><svg viewBox="0 0 24 24"><path d="M12 2l2.4 7.2L22 12l-7.6 2.8L12 22l-2.4-7.2L2 12l7.6-2.8z"/></svg>进化技能</button>
            <button class="msg-tool-btn" data-evo-reflect="${idx}"><svg viewBox="0 0 24 24"><path d="M12 20h9"/><path d="M16.5 3.5a2.121 2.121 0 0 1 3 3L7 19l-4 1 1-4L16.5 3.5z"/></svg>纠偏</button>
          </div>`
        : "";
      html += `<div class="msg ${m.role}">${reasonHtml}${proc}${bubble}${tools}</div>`;
    }
    list.innerHTML = html;
    enhanceCodeBlocks(list);

    list.querySelectorAll("[data-copy-msg]").forEach((b) => {
      b.onclick = async () => {
        await navigator.clipboard.writeText(state.messages[Number(b.dataset.copyMsg)]?.content || "");
        toast("已复制到剪贴板", "ok");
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
    list.querySelectorAll("[data-speak-msg]").forEach((b) => {
      b.onclick = () => speakText(state.messages[Number(b.dataset.speakMsg)]?.content || "");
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
        $("host-sub").innerHTML = `<span class="live-dot"></span> 运行中 · ${esc(buildVersionTag(state.boot))}`;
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
    const data = await api(`/api/conversations/${convId}/messages`);
    state.activeConv = data.conversation || null;
    station.stats();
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
    renderCommittedMessages();
    renderApprovals();
    renderInspectorSession();
    if (reconnect) connectStream(convId);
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

  async function sendPrompt(text, opts = {}) {
    const inp = $("composer-input");
    const content = (text || inp.value).trim();
    if (!content) return;
    inp.value = ""; inp.style.height = "auto";
    if (!state.activeConvId) {
      const created = await api("/api/conversations", {
        method: "POST", body: JSON.stringify({ title: content.slice(0, 28), agent_id: state.selectedAgentId }),
      });
      await selectConversation(created.conversation.id);
    }
    state.pinnedToBottom = true;
    state.streamText = ""; state.streamReasoning = ""; state.streamSteps = [];
    state.ttsSpokenCursor = 0;
    state.messages.push({ role: "user", content, steps: [] });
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
      }),
    });
    if (sent.error) {
      if (!inp.value) inp.value = content;
      toast(sent.error);
      await selectConversation(state.activeConvId, false);
    }
    refreshConversations();
  }

  // ── Model & Thinking Effort Bottom Sheet ──
  function openModelSheet() {
    updateRouteUI();
    const curEff = state.boot?.settings?.thinking_effort || "high";
    document.querySelectorAll("#effort-bar .effort-btn").forEach((b) => {
      b.classList.toggle("active", b.dataset.effort === curEff);
    });

    const curCh = (state.boot?.channels || []).find((c) => c.id === state.selectedChannelId);
    const dsModels = state.boot?.account?.models || [];
    const dmBox = $("sheet-ds-models");
    dmBox.innerHTML = "";
    for (const m of dsModels) {
      const active = curCh && curCh.model === m.id && (curCh.base_url || "").includes("deepseek");
      const row = document.createElement("div");
      row.className = "group-row no-ico clickable";
      row.innerHTML = `
        <div class="row-body">
          <div class="row-title">${esc(m.name)} ${active ? '<span class="tag-pill active">使用中</span>' : ""}</div>
          <div class="row-sub">${esc(m.id)} · ${fmtTok(m.context_window)} 上下文 · ${esc(m.badge || "通用")}</div>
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
      const row = document.createElement("div");
      row.className = "group-row clickable";
      row.innerHTML = `
        ${agentAvatarHtml(a, 34)}
        <div class="row-body">
          <div class="row-title">${esc(a.name)} ${a.id === state.selectedAgentId ? '<span class="tag-pill active">当前</span>' : ""}</div>
          <div class="row-sub">${ok ? `已就绪 · ${esc(a.version)}` : broken ? "安装不完整 · 点去重装" : "未安装（去 Agent 中心安装）"}</div>
        </div>
      `;
      row.onclick = () => {
        if (!ok) { $("model-sheet").classList.add("hidden"); setView("agents"); return; }
        state.selectedAgentId = a.id;
        updateEngineBadges();
        $("model-sheet").classList.add("hidden");
        toast(`当前引擎：${a.name}`);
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

  const hive = window.createHiveView({
    $, api, esc, state, isHealthy, toast, openDialog, refresh: refreshConversations,
    openConversation(id) { setView("chat"); selectConversation(id); },
    manage() { setView("agents"); },
    sendToDevHub: sendToDevHubApproval,
    resolveDevhubUrl,
  });
  const capabilityLab=window.createCapabilityLab({$,api,esc,toast,openDialog,state});
  const station=window.createStation({$,state,esc,api,setView,hive,selectConversation,isHealthy,toast});
  function openHiveSheet() { hive.sheet(); }

  // ── TTS (Pipecat-Style Streamed Sentence Queue) & Skydive v2 ──
  function setSkyOrbState(mode, label) {
    const orb = $("sky-orb");
    const pill = $("sky-state-pill");
    if (!orb || !pill) return;
    orb.classList.remove("listening", "speaking");
    if (mode === "listening") orb.classList.add("listening");
    if (mode === "speaking") orb.classList.add("speaking");
    pill.textContent = label || "待命";
    pill.className = `tag-pill ${mode === "listening" ? "ok" : mode === "speaking" ? "active" : ""}`;
  }

  function stopTtsAudio() {
    state.ttsQueue = [];
    state.ttsBusy = false;
    if (state.ttsAudio) {
      try { state.ttsAudio.pause(); state.ttsAudio.currentTime = 0; } catch {}
      state.ttsAudio = null;
    }
    setSkyOrbState(state.skyListening ? "listening" : "idle", state.skyListening ? "聆听中" : "待命");
  }

  function flushSkydiveStreamTts(isFinal) {
    const tail = state.streamText.slice(state.ttsSpokenCursor);
    if (!tail.trim()) return;
    const match = tail.match(/^([\s\S]*?[。！？!?;\n])/);
    if (match) {
      const seg = match[1].trim();
      state.ttsSpokenCursor += match[1].length;
      if (seg.length >= 2) enqueueTts(seg);
    } else if (isFinal && tail.trim().length >= 2) {
      state.ttsSpokenCursor = state.streamText.length;
      enqueueTts(tail.trim());
    }
  }

  function enqueueTts(text) {
    if (!text || !text.trim()) return;
    state.ttsQueue.push(text.slice(0, 180));
    if (!state.ttsBusy) drainTtsQueue();
  }

  async function drainTtsQueue() {
    if (state.ttsBusy) return;
    state.ttsBusy = true;
    while (state.ttsQueue.length) {
      const seg = state.ttsQueue.shift();
      setSkyOrbState("speaking", "播报中");
      const headers = { "Content-Type": "application/json" };
      if (state.token) headers["X-Elara-Token"] = state.token;
      try {
        const res = await fetch("/api/tts", {
          method: "POST", headers,
          body: JSON.stringify({ text: seg, voice: $("sky-voice-sel")?.value || "xiaoyi" }),
        });
        if (!res.ok) continue;
        const url = URL.createObjectURL(await res.blob());
        await new Promise((resolve) => {
          const audio = new Audio(url);
          state.ttsAudio = audio;
          audio.onended = audio.onerror = () => { URL.revokeObjectURL(url); resolve(); };
          audio.play().catch(resolve);
        });
      } catch {}
    }
    state.ttsBusy = false;
    setSkyOrbState(state.skyListening ? "listening" : "idle", state.skyListening ? "聆听中" : "待命");
  }

  async function speakText(text) {
    stopTtsAudio();
    if (!text || !text.trim()) return;
    enqueueTts(text.slice(0, 220));
  }

  function startVoiceListen({ forSkydive = false } = {}) {
    stopTtsAudio();
    const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
    if (!SR) { toast("当前浏览器不支持原生语音识别，推荐使用 Edge / Chrome 或手机 App", "err"); return; }
    if (state.recognizer) {
      try { state.recognizer.stop(); } catch {}
      state.recognizer = null; state.skyListening = false;
      $("btn-sky-mic").textContent = "开始全双工语音";
      $("btn-chat-mic").classList.remove("live");
      $("sky-voice-status").textContent = "已停止聆听";
      setSkyOrbState("idle", "待命");
      return;
    }
    const rec = new SR();
    rec.lang = "zh-CN"; rec.interimResults = true; rec.continuous = forSkydive;
    state.recognizer = rec; state.skyListening = true;
    if (forSkydive) {
      $("btn-sky-mic").textContent = "停止语音（说话自动打断）";
      $("sky-voice-status").textContent = "正在全双工聆听…直接说出指令";
      setSkyOrbState("listening", "聆听中");
    } else $("btn-chat-mic").classList.add("live");

    rec.onresult = (ev) => {
      stopTtsAudio();
      let finalTxt = ""; let interim = "";
      for (let i = ev.resultIndex; i < ev.results.length; i++) {
        if (ev.results[i].isFinal) finalTxt += ev.results[i][0].transcript;
        else interim += ev.results[i][0].transcript;
      }
      if (interim && forSkydive) $("sky-voice-status").textContent = `听到：${interim}`;
      if (finalTxt.trim()) {
        if (forSkydive) {
          $("sky-voice-status").textContent = `已发送：${finalTxt.trim()}`;
          sendPrompt(finalTxt.trim(), { attachScreen: true, showInSkydive: true });
        } else sendPrompt(finalTxt.trim());
      }
    };
    rec.onerror = rec.onend = () => {
      if (state.skyListening && forSkydive) { try { rec.start(); } catch {} return; }
      state.recognizer = null; state.skyListening = false;
      $("btn-sky-mic").textContent = "开始全双工语音";
      $("btn-chat-mic").classList.remove("live");
      setSkyOrbState("idle", "待命");
    };
    rec.start();
  }

  async function syncSkydiveStatus() {
    const st = await api("/api/skydive/status");
    state.skyWatching = Boolean(st.watching);
    if (st.screen_w) state.skyScreenW = st.screen_w;
    if (st.screen_h) state.skyScreenH = st.screen_h;
    if (st.interval_s) {
      state.skyIntervalMs = Math.round(st.interval_s * 1000);
      if ($("sky-rate-sel")) $("sky-rate-sel").value = String(st.interval_s);
    }
    enhanceSelects($("view-skydive"));
    $("btn-sky-watch").textContent = state.skyWatching ? "停止实时看屏" : "开启实时看屏";
    if (st.window_title) $("sky-meta").textContent = `当前前台：${st.window_title} (${st.screen_w}×${st.screen_h}) · 点击画面任意位置可指点坐标`;
    const wRow = $("sky-windows-row");
    if (wRow && Array.isArray(st.open_windows)) {
      wRow.innerHTML = st.open_windows.slice(0, 8).map((w) =>
        `<button class="eng-pill ${w === st.window_title ? "active" : ""}" data-sky-win="${esc(w)}">${esc(w.slice(0, 20))}</button>`
      ).join("");
      wRow.querySelectorAll("[data-sky-win]").forEach((b) => {
        b.onclick = async () => {
          const r = await api("/api/skydive/focus", { method: "POST", body: JSON.stringify({ title: b.dataset.skyWin }) });
          toast(r.message, r.ok ? "ok" : "err");
          syncSkydiveStatus();
        };
      });
    }
    if (state.skyWatching) startSkydivePoll();
  }

  function startSkydivePoll() {
    if (state.skyTimer) clearInterval(state.skyTimer);
    const pull = () => {
      if (!state.skyWatching || state.view !== "skydive" || state.skyLoadingFrame) return;
      state.skyLoadingFrame = true;
      const tok = state.token ? `&token=${encodeURIComponent(state.token)}` : "";
      const nextUrl = `/api/skydive/screen.jpg?t=${Date.now()}${tok}`;
      const pre = new Image();
      pre.onload = () => {
        const img = $("sky-screen-img");
        img.src = nextUrl;
        img.classList.remove("hidden");
        $("sky-screen-placeholder").classList.add("hidden");
        if (!$("sky-fs-modal").classList.contains("hidden")) {
          $("sky-fs-img").src = nextUrl;
        }
        state.skyLoadingFrame = false;
      };
      pre.onerror = () => { state.skyLoadingFrame = false; };
      pre.src = nextUrl;
    };
    pull();
    state.skyTimer = setInterval(pull, Math.max(550, state.skyIntervalMs));
  }

  // ── Unified API & Model Hub (Single Source of Truth) ──
  function renderApiHubPage() {
    renderAccountUI(state.boot?.account);
    updateRouteUI();
    station.stats();queueMicrotask(station.filter);
    const wrap = $("hub-channels-wrap");
    wrap.innerHTML = "";
    for (const c of state.boot?.channels || []) {
      const active = c.id === state.boot.active_channel_id;
      const isOllama = c.kind === "ollama";
      const card = document.createElement("div");
      card.className = "group-card pad";
      card.innerHTML = `
        <div style="display:flex;align-items:center;justify-content:space-between;gap:10px;">
          <div style="min-width:0;">
            <div class="row-title">${esc(c.name)} ${active ? '<span class="tag-pill active">当前默认</span>' : ""} ${c.has_key ? '<span class="tag-pill ok">已配置</span>' : '<span class="tag-pill warn">未填 Key</span>'}</div>
            <div class="row-sub">${esc(c.model)} · ${esc(c.base_url)}${c.api_key_masked ? ` · Key ${esc(c.api_key_masked)}` : ""}</div>
          </div>
          <div class="row-tail">
            ${!active ? '<button class="act-pill soft" data-hub-use="1">设为默认</button>' : ""}
            <button class="act-pill neutral" data-hub-test="1">测速</button>
            <button class="act-pill neutral" data-hub-edit="1">编辑</button>
          </div>
        </div>
        ${isOllama ? "" : `
          <div class="api-key-row">
            <input type="password" class="clean-input" data-hub-key-in="1" placeholder="直接粘贴新的 API Key（回车或点保存即同步全项目）" />
            <button class="act-pill primary" data-hub-save-key="1">保存 Key</button>
          </div>
        `}
      `;
      card.querySelector("[data-hub-use]")?.addEventListener("click", async () => {
        await api("/api/channels/activate", { method: "POST", body: JSON.stringify({ id: c.id }) });
        await bootstrap(); renderApiHubPage();
        toast(`默认模型已切换并同步：${c.name}`, "ok");
      });
      card.querySelector("[data-hub-test]")?.addEventListener("click", async (ev) => {
        ev.target.textContent = "测速中…";
        const r = await api("/api/channels/test", { method: "POST", body: JSON.stringify({ id: c.id }) });
        ev.target.textContent = r.ok ? "连通 ✓" : "失败";
        toast(r.message, r.ok ? "ok" : "err");
      });
      card.querySelector("[data-hub-edit]")?.addEventListener("click", () => openHubEditor(c));
      const saveKeyFn = async () => {
        const keyVal = card.querySelector("[data-hub-key-in]")?.value.trim() || "";
        if (!keyVal) { toast("请先粘贴 API Key", "err"); return; }
        await api("/api/channels", {
          method: "POST",
          body: JSON.stringify({
            id: c.id, name: c.name, kind: c.kind, base_url: c.base_url,
            model: c.model, api_key: keyVal, proxy_url: c.proxy_url,
            supports_vision: c.supports_vision, make_active: true,
          }),
        });
        await bootstrap(); renderApiHubPage();
        toast(`已保存 ${c.name} Key 并同步全项目`, "ok");
      };
      card.querySelector("[data-hub-save-key]")?.addEventListener("click", saveKeyFn);
      card.querySelector("[data-hub-key-in]")?.addEventListener("keydown", (e) => { if (e.key === "Enter") saveKeyFn(); });
      wrap.appendChild(card);
    }

    const sg = $("hub-sync-grid");
    sg.innerHTML = (state.boot?.api_sync || []).map((t) => `
      <div class="sync-item">
        <span class="live-dot ${t.ok ? "" : "warn"}"></span>
        <div style="min-width:0;">
          <div style="font-weight:600;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">${esc(t.name)}</div>
          <div style="font-size:11.5px;color:var(--ink-faint);">${esc(t.detail)}</div>
        </div>
      </div>
    `).join("");

    const hp = $("hub-presets");
    hp.innerHTML = "";
    for (const [k, p] of Object.entries(state.boot?.channel_presets || {})) {
      const b = document.createElement("button");
      b.className = "eng-pill";
      b.textContent = p.name.split("（")[0];
      b.onclick = () => {
        state.editingChannelId = k;
        $("hub-ch-name").value = p.name; $("hub-ch-kind").value = p.kind;
        $("hub-ch-url").value = p.base_url; $("hub-ch-model").value = p.model;
        $("hub-ch-vision").checked = p.model.includes("flash") || p.kind === "anthropic" || p.model.includes("4o");
      };
      hp.appendChild(b);
    }
  }

  function openHubEditor(c) {
    $("hub-custom-card").classList.remove("hidden");
    state.editingChannelId = c ? c.id : "";
    $("hub-ch-name").value = c ? c.name : "";
    $("hub-ch-kind").value = c ? c.kind : "openai_compat";
    $("hub-ch-url").value = c ? c.base_url : "";
    $("hub-ch-model").value = c ? c.model : "";
    $("hub-ch-key").value = "";
    $("hub-ch-proxy").value = c ? c.proxy_url : "";
    $("hub-ch-vision").checked = c ? Boolean(c.supports_vision) : true;
    enhanceSelects($("hub-custom-card"));
    $("hub-custom-card").scrollIntoView({ behavior: "smooth", block: "nearest" });
  }

  // ── Flagship Ctrl+K Command Palette ──
  function openCmdPalette() {
    $("cmd-palette").classList.remove("hidden");
    $("cmd-input").value = "";
    renderCmdResults("");
    setTimeout(() => $("cmd-input").focus(), 40);
  }
  function renderCmdResults(q) {
    const low = q.trim().toLowerCase();
    const actions = [
      { title: "新建对话", sub: "开启一段全新对话", run: () => $("btn-new-chat").click() },
      { title: "统一 API 与模型中心", sub: "切换官方账号额度 / API Key / 本地免费 Ollama", run: () => setView("apihub") },
      { title: "切换为本地 Ollama 免费模式（¥0）", sub: "完全免费离线，不消耗任何额度", run: () => setBillingRoute("local_free") },
      { title: "切换为 DeepSeek 官方账号额度", sub: "免 API Key，优先消耗官方赠金", run: () => setBillingRoute("deepseek_account") },
      { title: "Developer Hub · 项目管理", sub: "打开研发项目、任务与里程碑", run: () => window.open(resolveDevhubUrl("/projects/"), "_blank", "noopener") },
      { title: "Developer Hub · AI 快速生图", sub: "打开极光旧梦 / Krea2 / Qwen 生图工坊", run: () => window.open(resolveDevhubUrl("/studio/image/"), "_blank", "noopener") },
      { title: "Developer Hub · AI 视频编导", sub: "打开分镜剧本与漫剧视频编导", run: () => window.open(resolveDevhubUrl("/studio/director/"), "_blank", "noopener") },
      { title: "Skydive 实时语音看屏", sub: "远程指点电脑 + 流式逐句语音", run: () => setView("skydive") },
      { title: "蜂巢 · 派发任务", sub: "多 Agent 分工或各想各的", run: () => { setView("hive"); openHiveSheet(); } },
      { title: "Agent 中心 & 官方 DSH 桥接", sub: "管理本机 CLI 与 DSH 守护进程", run: () => setView("agents") },
      { title: "定时自动化（DSH Schedules）", sub: "管理每天或间隔自动运行的任务", run: () => { setView("features"); openFeatureSubpage("schedules"); } },
      { title: "切换深浅主题", sub: "在晨雾蓝与深海石板间切换", run: () => saveSetting({ theme: state.boot?.settings?.theme === "midnight" ? "mist_blue" : "midnight" }) },
    ];
    const convItems = (state.boot?.conversations || []).slice(0, 12).map((c) => ({
      title: c.title,
      sub: `对话 · ${c.agent_id} · ${fmtTime(c.updated_at)}`,
      run: () => { setView("chat"); selectConversation(c.id); },
    }));
    const all = [...actions, ...convItems].filter((x) => !low || (x.title + " " + x.sub).toLowerCase().includes(low));
    const box = $("cmd-results");
    box.innerHTML = "";
    for (const item of all.slice(0, 12)) {
      const row = document.createElement("div");
      row.className = "group-row no-ico clickable";
      row.innerHTML = `<div class="row-body"><div class="row-title" style="font-size:14px;">${esc(item.title)}</div><div class="row-sub">${esc(item.sub)}</div></div><span class="chev">›</span>`;
      row.onclick = () => { $("cmd-palette").classList.add("hidden"); item.run(); };
      box.appendChild(row);
    }
  }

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
    $("hive-active-count").textContent = `${(data.active_runs || []).length} 运行中`;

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
        const subTxt = a.builtin
          ? `ELARA Omni 自带 · v${a.version}`
          : a.installing ? "后台安装中…"
            : broken ? "安装不完整 · 建议重装"
              : a.installed ? `${a.version} · 已安装` : "未安装";
        const tailHtml = a.builtin
          ? (isDef ? '<span class="tag-pill active">使用中</span>' : '<button class="act-pill soft" data-act="use">启用</button>')
          : a.installing ? '<span class="tag-pill warn">安装中</span>'
            : (!a.installed || broken) ? `<button class="act-pill soft" data-act="install">${broken ? "重装" : "安装"}</button>`
              : (isDef ? '<span class="tag-pill active">使用中</span>' : '<button class="act-pill soft" data-act="use">启用</button>');

        const row = document.createElement("div");
        row.className = "group-row";
        row.innerHTML = `
          ${agentAvatarHtml(a)}
          <div class="row-body">
            <div class="row-title">${esc(a.name)}</div>
            <div class="row-sub">${esc(subTxt)}</div>
            ${a.install_log ? `<pre class="term-box" style="max-height:84px;margin-top:6px;">${esc(a.install_log)}</pre>` : ""}
          </div>
          <div class="row-tail">${tailHtml}</div>
        `;
        row.querySelector('[data-act="use"]')?.addEventListener("click", async () => {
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

  // ── All Features ──
  function showFeaturesHome() {
    $("features-home").classList.remove("hidden");
    $("feature-subpage").classList.add("hidden");
  }
  function renderFeaturesHeader() {
    const cur = (state.boot?.conversations || []).find((c) => c.id === state.activeConvId);
    $("feat-cur-conv").innerHTML = `
      <div class="group-row clickable" id="btn-feat-open-chat">
        <span class="ico-badge round ico-blue"><svg viewBox="0 0 24 24"><path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z"/></svg></span>
        <div class="row-body">
          <div class="row-title">${esc(cur ? cur.title : "新对话")}</div>
          <div class="row-sub">当前打开的对话</div>
        </div>
        <span class="chev">›</span>
      </div>
    `;
    $("btn-feat-open-chat").onclick = () => setView("chat");
  }

  async function openFeatureSubpage(tool) {
    if (tool === "export") {
      if (!state.activeConvId) { toast("请先选择一个对话"); return; }
      const tok = state.token ? `?token=${encodeURIComponent(state.token)}` : "";
      window.open(`/api/conversations/${state.activeConvId}/export.zip${tok}`, "_blank");
      return;
    }
    if (tool === "details") { setView("chat"); toggleInspector(true); return; }
    $("features-home").classList.add("hidden");
    $("feature-subpage").classList.remove("hidden");
    const box = $("feature-detail");

    if (tool === "artifacts") {
      const items = state.artifacts.map((a) => `<div class="group-row no-ico"><div class="row-body"><div class="row-title">${esc(a.name)}</div><div class="row-sub">${esc(a.path)} · ${a.size_bytes} B</div></div></div>`).join("");
      box.innerHTML = `<div class="row-title" style="margin-bottom:6px;">产出的文件</div>${items || '<div class="row-sub">当前对话暂无产出文件。</div>'}`;
      return;
    }
    if (tool === "files") { await loadFileBrowser(state.boot.settings.default_workspace); return; }
    if (tool === "terminal") {
      const shellName = state.boot?.host?.shell_name || "Shell";
      const isWin = (state.boot?.host?.platform || "").startsWith("win");
      const ph = isWin ? "nvidia-smi / git status / dir" : "git status / ls -la / uname -a";
      box.innerHTML = `
        <div class="row-title">工作区终端（${esc(shellName)}）</div>
        <div style="display:flex;gap:8px;margin-top:10px;">
          <input id="term-cmd" class="clean-input" placeholder="${esc(ph)}" />
          <button id="term-run" class="act-pill primary">执行</button>
        </div>
        <pre id="term-out" class="term-box">就绪。</pre>
      `;
      $("term-run").onclick = async () => {
        const cmd = $("term-cmd").value.trim(); if (!cmd) return;
        $("term-out").textContent = "执行中…";
        const r = await api("/api/terminal/exec", { method: "POST", body: JSON.stringify({ command: cmd }) });
        $("term-out").textContent = r.output || `(exit=${r.exit_code})`;
      };
      return;
    }
    if (tool === "tasks") {
      await bootstrap();
      const rows = (state.boot.tasks || []).map((t) => `<div class="group-row no-ico"><div class="row-body"><div class="row-title">${esc(t.title)}</div><div class="row-sub">${esc(t.agent_id)} · ${esc(t.status)} · ${fmtTime(t.started_at)}</div></div></div>`).join("");
      box.innerHTML = `<div class="row-title" style="margin-bottom:6px;">后台任务</div>${rows || '<div class="row-sub">暂无后台任务。</div>'}`;
      return;
    }
    if (tool === "plans") {
      const rows = (state.boot.plans || []).map((p) => `
        <div class="group-row no-ico">
          <div class="row-body"><div class="row-title">${p.status === "done" ? "✓ " : ""}${esc(p.title)}</div></div>
          <div class="row-tail">
            <button class="act-pill soft" data-plan-tog="${p.id}" data-next="${p.status === "done" ? "todo" : "done"}">${p.status === "done" ? "重开" : "完成"}</button>
            <button class="act-pill neutral" data-plan-del="${p.id}">删除</button>
          </div>
        </div>`).join("");
      box.innerHTML = `
        <div class="row-title">计划与目标</div>
        <div style="display:flex;gap:8px;margin:10px 0;"><input id="new-plan" class="clean-input" placeholder="新增目标或待办…" /><button id="btn-add-plan" class="act-pill primary">添加</button></div>
        ${rows || '<div class="row-sub">暂无计划。</div>'}
      `;
      $("btn-add-plan").onclick = async () => {
        const title = $("new-plan").value.trim(); if (!title) return;
        state.boot.plans = (await api("/api/plans", { method: "POST", body: JSON.stringify({ title }) })).plans;
        openFeatureSubpage("plans");
      };
      box.querySelectorAll("[data-plan-tog]").forEach((b) => b.onclick = async () => {
        state.boot.plans = (await api("/api/plans/status", { method: "POST", body: JSON.stringify({ id: b.dataset.planTog, status: b.dataset.next }) })).plans;
        openFeatureSubpage("plans");
      });
      box.querySelectorAll("[data-plan-del]").forEach((b) => b.onclick = async () => {
        state.boot.plans = (await api(`/api/plans/${b.dataset.planDel}`, { method: "DELETE" })).plans;
        openFeatureSubpage("plans");
      });
      return;
    }
    if (tool === "skills") {
      const evo = await api("/api/evolution");
      state.boot.evolution = evo.stats;
      const sRows = (evo.skills || []).map((sk) => `
        <div class="group-row no-ico">
          <div class="row-body"><div class="row-title">${esc(sk.name)} <span class="tag-pill active">Lv.${sk.level}</span></div><div class="row-sub">${esc(sk.description)}</div></div>
          <button class="act-pill soft" data-use-sk="${esc(sk.prompt_template)}">使用</button>
        </div>`).join("");
      const lRows = (evo.lessons || []).map((ls) => `
        <div class="group-row no-ico">
          <div class="row-body"><div class="row-title">${esc(ls.lesson)}</div><div class="row-sub">来源：${esc(ls.goal || "纠偏")}</div></div>
          <div style="display:flex;gap:6px;flex-shrink:0;">
            <button class="act-pill soft" data-hub-ls="${esc(ls.id)}">送审入记忆</button>
            <button class="act-pill neutral" data-del-ls="${esc(ls.id)}">删除</button>
          </div>
        </div>`).join("");
      box.innerHTML = `
        <div class="row-title">3 层自主进化中心 <span class="tag-pill active">Lv.${evo.stats.level} · ${evo.stats.xp} XP</span></div>
        <div class="row-sub" style="margin:4px 0 8px;">已沉淀 ${evo.stats.skill_count} 项技能 · ${evo.stats.lesson_count} 条避坑经验 · ${evo.stats.trace_count} 条轨迹</div>
        ${sRows}
        <div class="section-eyebrow" style="padding-left:0;margin-top:12px;">避坑反思经验</div>
        ${lRows || '<div class="row-sub" style="padding:8px 0;">暂无避坑经验。</div>'}
        <div class="section-eyebrow" style="padding-left:0;margin-top:12px;">长期记忆（memory.md）</div>
        <textarea id="evo-mem-area" class="clean-input" rows="4" style="margin-top:6px;">${esc(evo.memory || "")}</textarea>
        <div style="margin-top:8px;display:flex;justify-content:flex-end;"><button id="btn-save-mem" class="act-pill primary">保存记忆</button></div>
      `;
      box.querySelectorAll("[data-use-sk]").forEach((b) => b.onclick = () => {
        setView("chat"); $("composer-input").value = b.dataset.useSk; $("composer-input").focus();
      });
      box.querySelectorAll("[data-del-ls]").forEach((b) => b.onclick = async () => {
        await api(`/api/lessons/${b.dataset.delLs}`, { method: "DELETE" }); openFeatureSubpage("skills");
      });
      box.querySelectorAll("[data-hub-ls]").forEach((b) => b.onclick = () => {
        const ls = (evo.lessons || []).find((x) => String(x.id) === String(b.dataset.hubLs));
        if (!ls) return;
        const rawKey = String(ls.id || "omni_lesson").replace(/[^a-zA-Z0-9_-]/g, "_").slice(0, 48);
        sendToDevHubApproval({
          kind: "memory",
          title: `Omni 避坑经验：${String(ls.lesson || "").slice(0, 80)}`,
          key: `omni_${rawKey}`,
          content: ls.goal ? `${ls.lesson}\n\n来源场景：${ls.goal}` : String(ls.lesson || ""),
          source_ref: `omni:lesson:${ls.id || ""}`,
          diff_summary: "来自 ELARA Omni 3 层进化避坑经验库，待 Owner 审阅后沉淀至可维护记忆。",
        });
      });
      $("btn-save-mem").onclick = async () => {
        await api("/api/memory", { method: "POST", body: JSON.stringify({ content: $("evo-mem-area").value }) });
        toast("长期记忆已保存", "ok");
      };
      return;
    }
    if (tool === "schedules") {
      const dsh = await api("/api/dsh/status");
      state.boot.schedules = dsh.schedules || [];
      const rows = state.boot.schedules.map((sc) => `
        <div class="group-row no-ico">
          <div class="row-body">
            <div class="row-title">${esc(sc.name)} <span class="tag-pill ${sc.enabled ? "ok" : ""}">${sc.kind === "daily" ? `每天 ${esc(sc.time_hhmm)}` : `每 ${sc.interval_minutes} 分钟`}</span></div>
            <div class="row-sub">${esc(sc.prompt)} · 已跑 ${sc.run_count || 0} 次${sc.last_run_at ? ` · 上次 ${esc(sc.last_run_at)}` : ""}</div>
          </div>
          <div class="row-tail">
            <button class="act-pill soft" data-sch-run="${sc.id}">立即跑</button>
            <label class="ios-switch"><input type="checkbox" data-sch-tog="${sc.id}" ${sc.enabled ? "checked" : ""} /><span class="ios-slider"></span></label>
            <button class="act-pill neutral" data-sch-del="${sc.id}">删</button>
          </div>
        </div>`).join("");
      box.innerHTML = `
        <div class="row-title" style="margin-bottom:8px;">定时自动化（DSH Schedules）</div>
        <div style="display:grid;grid-template-columns:1fr 120px 100px;gap:8px;margin-bottom:8px;">
          <input id="sch-name" class="clean-input" placeholder="任务名称（如 每日 AI 简报）" />
          <select id="sch-kind" class="clean-input"><option value="daily">每天定时</option><option value="interval">每隔分钟</option></select>
          <input id="sch-time" class="clean-input" value="09:00" placeholder="09:00 / 60" />
        </div>
        <div style="display:flex;gap:8px;margin-bottom:12px;">
          <input id="sch-prompt" class="clean-input" placeholder="定时让 ELARA 自动执行的指令…" />
          <button id="btn-add-sch" class="act-pill primary">添加</button>
        </div>
        ${rows || '<div class="row-sub">暂无定时任务，添加后后台自动运行并将结果写入对话。</div>'}
      `;
      enhanceSelects(box);
      $("btn-add-sch").onclick = async () => {
        const prompt = $("sch-prompt").value.trim();
        if (!prompt) { toast("请填写定时执行的指令", "err"); return; }
        const kind = $("sch-kind").value;
        const tv = $("sch-time").value.trim();
        await api("/api/schedules", {
          method: "POST",
          body: JSON.stringify({
            name: $("sch-name").value.trim(),
            prompt,
            kind,
            time_hhmm: kind === "daily" ? (tv || "09:00") : "09:00",
            interval_minutes: kind === "interval" ? (parseInt(tv, 10) || 60) : 60,
          }),
        });
        toast("定时任务已创建", "ok");
        openFeatureSubpage("schedules");
      };
      box.querySelectorAll("[data-sch-run]").forEach((b) => b.onclick = async () => {
        await api("/api/schedules/run", { method: "POST", body: JSON.stringify({ id: b.dataset.schRun }) });
        toast("已触发执行，结果将写入新对话", "ok");
        openFeatureSubpage("schedules");
      });
      box.querySelectorAll("[data-sch-tog]").forEach((inp) => inp.onchange = async () => {
        await api("/api/schedules/toggle", { method: "POST", body: JSON.stringify({ id: inp.dataset.schTog, enabled: inp.checked }) });
        toast(inp.checked ? "已启用定时任务" : "已暂停定时任务");
      });
      box.querySelectorAll("[data-sch-del]").forEach((b) => b.onclick = async () => {
        await api(`/api/schedules/${b.dataset.schDel}`, { method: "DELETE" });
        toast("已删除定时任务");
        openFeatureSubpage("schedules");
      });
      return;
    }
    if (tool === "media") {
      const m = await api("/api/media/status");
      box.innerHTML = `
        <div class="row-title">图像与视频 · ComfyUI 联动</div>
        <div class="row-sub" style="margin:6px 0 12px;">ComfyUI (${esc(m.comfyui_url)})：${m.comfyui_online ? `在线（运行 ${m.queue_running} / 排队 ${m.queue_pending}）` : "未启动"}</div>
        <div style="display:flex;gap:8px;flex-wrap:wrap;">
          <a class="act-pill primary" style="text-decoration:none;" href="${esc(m.comfyui_url)}" target="_blank">打开 ComfyUI</a>
          <a class="act-pill soft" style="text-decoration:none;" href="${esc(resolveDevhubUrl("/studio/image/", m.devhub_url))}" target="_blank" rel="noopener">打开 AI 生图工坊</a>
        </div>
      `;
    }
  }

  async function loadFileBrowser(path) {
    const box = $("feature-detail");
    const data = await api(`/api/files?path=${encodeURIComponent(path)}`);
    if (data.kind === "file") {
      box.innerHTML = `<div style="display:flex;justify-content:space-between;align-items:center;"><div class="row-title">${esc(data.path)}</div><button id="fb-up" class="act-pill neutral">返回</button></div><pre class="term-box">${esc(data.content)}</pre>`;
      $("fb-up").onclick = () => loadFileBrowser(path.replace(/[\\/][^\\/]+$/, ""));
      return;
    }
    const rows = (data.entries || []).map((e) => `
      <div class="group-row no-ico clickable" data-fb="${esc(e.path)}">
        <div class="row-body"><div class="row-title">${esc(e.name)}</div><div class="row-sub">${e.is_dir ? "文件夹" : `${e.size.toLocaleString()} B`}</div></div>
        <span class="chev">›</span>
      </div>`).join("");
    box.innerHTML = `<div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:6px;"><div class="row-title" style="font-size:13.5px;">${esc(data.path)}</div><button id="fb-parent" class="act-pill neutral">上级</button></div>${rows}`;
    $("fb-parent").onclick = () => loadFileBrowser(data.parent);
    box.querySelectorAll("[data-fb]").forEach((r) => r.onclick = () => loadFileBrowser(r.dataset.fb));
  }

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
    }
    $("pair-url-code").textContent = state.boot.host.pair_url;
    $("set-cur-agent-lbl").textContent = s.default_agent || "elara";
    $("set-perm").value = s.permission_mode;
    $("set-preset").value = s.agent_preset || "standard";
    $("set-cua").checked = Boolean(s.computer_control_enabled);
    $("set-web").checked = Boolean(s.web_search_enabled);
    if ($("set-ws-lbl")) $("set-ws-lbl").textContent = s.default_workspace || "~";
    $("set-theme").value = s.theme || "mist_blue";
    $("set-collapse").checked = Boolean(s.collapse_process_on_done);
    $("set-ota-url").value = s.ota_manifest_url || "";
    $("about-ver").textContent = `${buildVersionTag(state.boot)} · ${state.boot.host.lan_url}`;
    enhanceSelects($("view-settings"));
    updateEngineBadges();
  }

  async function saveSetting(patch) {
    const r = await api("/api/settings", { method: "POST", body: JSON.stringify(patch) });
    state.boot.settings = r.settings;
    document.body.dataset.theme = r.settings.theme || "mist_blue";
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
    const sc = $("messages-scroll");
    const dist = sc.scrollHeight - sc.scrollTop - sc.clientHeight;
    state.pinnedToBottom = dist < 72;
    $("btn-scroll-bottom").classList.toggle("hidden", dist < 180);
  }, { passive: true });
  $("btn-scroll-bottom").onclick = () => {
    state.pinnedToBottom = true;
    const sc = $("messages-scroll");
    sc.scrollTo({ top: sc.scrollHeight, behavior: "smooth" });
  };

  // ── Event Bindings ──
  $("btn-sidebar-toggle").onclick = () => {
    if (isDesktop()) $("sidebar").classList.toggle("desktop-collapsed");
    else { $("sidebar").classList.add("open"); $("drawer-backdrop").classList.remove("hidden"); }
  };
  $("drawer-backdrop").onclick = closeOverlays;
  $("btn-back").onclick = () => setView("chat");
  $("btn-brand-home").onclick = () => setView("home");
  $("btn-inspector-toggle").onclick = () => toggleInspector();

  document.querySelectorAll(".sb-nav-btn").forEach((b) => { b.onclick = () => {setView(b.dataset.nav); if(b.dataset.nav==="chat" && !state.activeConvId && state.boot?.conversations?.length) selectConversation(state.boot.conversations[0].id);}; });
  $("btn-nav-features").onclick = () => setView("features");
  $("btn-nav-settings").onclick = $("btn-nav-host").onclick = () => setView("settings");
  $("btn-set-go-agents").onclick = () => setView("agents");
  $("btn-set-open-models").onclick = openModelSheet;
  $("btn-agent-go-hive").onclick = () => setView("hive");
  $("btn-open-hive-sheet").onclick = openHiveSheet;
  $("btn-set-pet-card").onclick = () => toast("桌面 3D 艾拉拉已与 ELARA Omni 实时联动，共享记忆与技能", "ok");

  $("btn-model-capsule").onclick = openModelSheet;
  $("btn-pick-engine").onclick = openModelSheet;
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
  $("btn-sheet-refresh-models").onclick = async () => {
    $("btn-sheet-refresh-models").textContent = "刷新中…";
    state.boot.account = await api("/api/account?refresh=1");
    $("btn-sheet-refresh-models").textContent = "刷新模型";
    renderAccountUI(state.boot.account);
    openModelSheet();
    toast("模型目录已刷新", "ok");
  };

  $("btn-top-action").onclick = () => {
    if (state.view === "chat") setView("skydive");
    else if (state.view === "home") bootstrap();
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
    if (r.authorize_url) window.open(r.authorize_url, "_blank");
    $("acc-balance-line").textContent = "请在浏览器中确认 DeepSeek 授权…";
    toast("已打开 DeepSeek 官方授权页，请确认登录");
    if (state.oauthPoll) clearInterval(state.oauthPoll);
    let tries = 0;
    state.oauthPoll = setInterval(async () => {
      tries++;
      const acc = await api("/api/account?refresh=1");
      if (acc.signed_in || tries > 40) {
        clearInterval(state.oauthPoll); state.oauthPoll = null;
        state.boot.account = acc;
        renderAccountUI(acc);
        if (acc.signed_in) toast("DeepSeek 官方账号登录成功！", "ok");
      }
    }, 2500);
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
  $("insp-row-model").onclick = openModelSheet;
  $("insp-row-effort").onclick = async () => {
    const order = ["off", "low", "medium", "high"];
    const cur = state.boot?.settings?.thinking_effort || "high";
    const nxt = order[(order.indexOf(cur) + 1) % order.length];
    await saveSetting({ thinking_effort: nxt });
    toast(`思考深度：${EFFORT_LABELS[nxt]}`);
  };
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
      $("cmd-palette").classList.add("hidden");
      $("sky-fs-modal").classList.add("hidden");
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
  $("btn-hub-add-ch").onclick = () => openHubEditor(null);
  $("btn-hub-cancel-ch").onclick = () => $("hub-custom-card").classList.add("hidden");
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
    const r = await api("/api/conversations", { method: "POST", body: JSON.stringify({ agent_id: state.selectedAgentId }) });
    setView("chat"); await selectConversation(r.conversation.id); await refreshConversations();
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
  $("btn-chat-mic").onclick = () => startVoiceListen({ forSkydive: false });
  $("btn-sky-mic").onclick = () => startVoiceListen({ forSkydive: true });
  $("btn-sky-watch").onclick = async () => {
    const st = await api("/api/skydive/watch", { method: "POST", body: JSON.stringify({ enabled: !state.skyWatching }) });
    state.skyWatching = Boolean(st.watching);
    $("btn-sky-watch").textContent = state.skyWatching ? "停止实时看屏" : "开启实时看屏";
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
  };
  $("btn-sky-send").onclick = () => {
    const txt = $("sky-text-input").value.trim(); if (!txt) return;
    $("sky-text-input").value = ""; sendPrompt(txt, { attachScreen: true, showInSkydive: true });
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
    await api("/api/agents/custom", { method: "POST", body: JSON.stringify({ name, binary, args_template: $("ca-args").value.trim() }) });
    $("ca-name").value = ""; $("ca-bin").value = ""; renderAgentsPage();
    toast(`已添加自定义 Agent：${name}`, "ok");
  };

  document.querySelectorAll(".tile-card").forEach((b) => { b.onclick = () => openFeatureSubpage(b.dataset.tool); });
  $("btn-feat-back").onclick = showFeaturesHome;

  $("set-default-agent").onchange = async (e) => { await saveSetting({ default_agent: e.target.value }); state.selectedAgentId = e.target.value; updateEngineBadges(); };
  $("set-idle-min").onchange = (e) => saveSetting({ idle_reclaim_minutes: Number(e.target.value) });
  $("set-max-agents").onchange = (e) => saveSetting({ max_concurrent_agents: Number(e.target.value) });
  $("set-perm").onchange = (e) => saveSetting({ permission_mode: e.target.value });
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
  $("set-collapse").onchange = (e) => saveSetting({ collapse_process_on_done: e.target.checked });
  $("btn-save-ota").onclick = async () => { await saveSetting({ ota_manifest_url: $("set-ota-url").value.trim() }); $("update-msg").textContent = "已保存更新源。"; toast("OTA 更新源已保存", "ok"); };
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
  $("btn-check-update").onclick = async () => {
    const r = await api("/api/version/check");
    if (r.has_update && r.apk_url) {
      $("ota-badge").textContent = `v${r.latest_version}`;
      $("ota-badge").className = "tag-pill active";
      $("update-msg").innerHTML = `发现新版本 <b>v${esc(r.latest_version)}</b> · <a href="${esc(r.apk_url)}" target="_blank">点击下载 APK</a>`;
      toast(`发现新版本 v${r.latest_version}`, "ok");
    } else {
      $("update-msg").textContent = `当前已是最新版本 v${r.current_version}`;
      toast(`已是最新版本 v${r.current_version}`);
    }
  };
  $("btn-auth-submit").onclick = async () => {
    state.token = $("auth-token-input").value.trim();
    localStorage.setItem("elara_token", state.token);
    $("auth-modal").classList.add("hidden");
    await bootstrap();
  };

  // Mobile Edge Touch Swipe Gestures (passive -> zero scroll overhead!)
  let touchStartX = 0; let touchStartY = 0;
  window.addEventListener("touchstart", (e) => {
    const t = e.touches[0];
    if (!t) return;
    touchStartX = t.clientX; touchStartY = t.clientY;
  }, { passive: true });
  window.addEventListener("touchend", (e) => {
    if (isDesktop()) return;
    const t = e.changedTouches[0];
    if (!t) return;
    const dx = t.clientX - touchStartX;
    const dy = Math.abs(t.clientY - touchStartY);
    if (dy > 50 || Math.abs(dx) < 64) return;
    if (dx > 0 && touchStartX < 34 && !$("sidebar").classList.contains("open")) {
      $("sidebar").classList.add("open");
      $("drawer-backdrop").classList.remove("hidden");
    } else if (dx < 0 && $("sidebar").classList.contains("open")) {
      closeOverlays();
    } else if (dx > 0 && $("inspector-pane").classList.contains("mobile-open")) {
      closeOverlays();
    }
  }, { passive: true });

  if (isWide()) $("btn-inspector-toggle").classList.add("active");
  bootstrap().catch(() => {});
})();
