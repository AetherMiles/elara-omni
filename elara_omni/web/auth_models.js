/* ELARA Omni — DSH-Go Style Engine Auth Sheet & Per-Engine Model/Credits Bottom Sheet */
"use strict";

window.createAuthModelsUI = function ({
  $, api, esc, state, isHealthy, toast, setView,
  agentAvatarHtml, getAgentModelChoice, updateRouteUI, updateEngineBadges,
  renderAgentsPage, fmtTok, stripCtxDup,
}) {
  let authSheetAgent = null;
  let authSheetProceed = null;

  function openAgentAuthSheet(agent, { onProceed = null } = {}) {
    authSheetAgent = agent;
    authSheetProceed = onProceed;
    const auth = agent.auth || {};
    const creds = auth.credentials || {};
    $("auth-sheet-title").textContent = `登录 ${agent.name}`;
    const stEl = $("auth-sheet-status");
    if (stEl) {
      stEl.textContent = auth.expired
        ? `⚠ 会话已过期 · ${auth.label || "建议重新 /login 或配永久 API Key"}`
        : (auth.authenticated ? `已认证 · ${auth.label}` : (auth.label || "还没登录"));
      stEl.classList.toggle("is-warn", Boolean(auth.expired));
    }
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
    if ($("auth-pat-drawer")) {
      // Auto-expand permanent API Key guide when session has expired so user can fix in 1 step!
      $("auth-pat-drawer").classList.toggle("hidden", !(hasPatSupport && auth.expired && !creds.has_pat));
    }
    if (hasPatSupport) {
      $("auth-opt-pat-title").textContent = auth.pat_label;
      $("auth-opt-pat-sub").textContent = creds.has_pat
        ? `已保存令牌 ${creds.pat_masked || "••••"}（点击更新或清除）`
        : (auth.pat_hint || "免浏览器直连，自动注入环境变量");
      $("auth-pat-hint").textContent = auth.pat_hint || "";
      const docLink = $("auth-pat-doc-link");
      if (docLink) {
        const hasDoc = Boolean(auth.pat_docs_url);
        docLink.classList.toggle("hidden", !hasDoc);
        if (hasDoc) {
          docLink.href = auth.pat_docs_url;
          docLink.textContent = auth.pat_docs_label || "前往官方控制台获取永久 Key ↗";
        }
      }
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
    updateEngineBadges();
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
      updateEngineBadges();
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
    updateEngineBadges();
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
      updateEngineBadges();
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
      updateEngineBadges();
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
          : `<span class="tag-pill warn">${curAgent.auth?.expired ? "会话已过期" : "尚未登录"}</span>`;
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
        ? (authed ? '<span class="tag-pill ok">已认证</span>' : `<span class="tag-pill warn">${a.auth?.expired ? "已过期" : "需登录"}</span>`)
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

  return { openAgentAuthSheet, openModelSheet };
};
