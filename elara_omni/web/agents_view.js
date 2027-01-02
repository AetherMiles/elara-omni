// Modularized Agent Center, Official DSH Deep Bridge & Channel Editor UI.
window.createAgentsViewUI = function createAgentsViewUI({
  $, api, esc, toast, state, isHealthy, getAgentModelChoice, agentAvatarHtml,
  updateEngineBadges, openModelSheet, openAgentAuthSheet, setView, selectConversation,
  bootstrap, enhanceSelects, renderActiveNowCards, getCapabilityLab,
}) {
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

  async function renderAgentsPage() {
    const [data, dshRes] = await Promise.all([api("/api/agents"), api("/api/dsh/status")]);
    state.boot.agents = data.agents;
    if (state.view === "agents") getCapabilityLab()?.show?.(data.agents);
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
          state.selectedAgentId = a.id; updateEngineBadges(); openModelSheet();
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
                  await bootstrap(); renderAgentsPage();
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
                await bootstrap(); renderAgentsPage();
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

  return { renderDshBridgeCard, renderAgentsPage, openChannelEditor };
};
