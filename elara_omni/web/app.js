(() => {
  const state = {
    boot: null,
    view: "chat",
    filterStatus: "all",
    filterAgent: "",
    activeConvId: "",
    messages: [],
    artifacts: [],
    pendingApprovals: [],
    sse: null,
    streamText: "",
    streamSteps: [],
    editingChannelId: "",
    token: new URLSearchParams(location.search).get("token") || localStorage.getItem("elara_token") || "",
  };
  if (state.token) localStorage.setItem("elara_token", state.token);

  const $ = (id) => document.getElementById(id);
  const esc = (s) => String(s || "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));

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

  function closeDrawer() {
    $("sidebar").classList.remove("open");
    $("drawer-backdrop").classList.add("hidden");
  }

  function setView(name) {
    state.view = name;
    for (const v of ["chat", "agents", "features", "settings"]) {
      $(`view-${v}`).classList.toggle("hidden", v !== name);
    }
    $("btn-back").classList.toggle("hidden", name === "chat");
    const titles = {
      chat: ["ELARA Omni", "全能多 Agent · 电脑管控 · 持续进化"],
      agents: ["Agent 与蜂巢中心", "统一模型渠道 · ACP 引擎一键安装与并发调度"],
      features: ["全部功能", "对话详情 · 产物 · 终端 · 技能 · 图像与视频"],
      settings: ["设置与远程主机", "手机配对直连 · 权限安全 · 外观与更新"],
    };
    $("topbar-title").textContent = titles[name][0];
    $("topbar-sub").textContent = titles[name][1];
    closeDrawer();
    if (name === "agents") renderAgentsPage();
    if (name === "features") renderFeatureTool("details");
    if (name === "settings") renderSettingsPage();
  }

  async function bootstrap() {
    state.boot = await api("/api/bootstrap");
    document.body.dataset.theme = state.boot.settings.theme || "mist_blue";
    const evo = state.boot.evolution;
    $("evo-badge").textContent = `Lv.${evo.level} ${evo.rank} · ${evo.xp} XP`;
    $("host-sub").textContent = `运行中 · v${state.boot.version}`;
    renderAgentPills();
    renderComposerSelects();
    renderConversations();
    if (!state.activeConvId && state.boot.conversations.length) {
      await selectConversation(state.boot.conversations[0].id);
    }
  }

  function renderAgentPills() {
    const box = $("agent-pills");
    box.innerHTML = "";
    const allBtn = document.createElement("button");
    allBtn.className = "agent-pill" + (!state.filterAgent ? " active" : "");
    allBtn.textContent = "全部引擎";
    allBtn.onclick = () => { state.filterAgent = ""; renderAgentPills(); refreshConversations(); };
    box.appendChild(allBtn);

    for (const a of (state.boot?.agents || []).slice(0, 6)) {
      const b = document.createElement("button");
      b.className = "agent-pill" + (state.filterAgent === a.id ? " active" : "");
      b.textContent = a.name;
      b.onclick = () => { state.filterAgent = a.id; renderAgentPills(); refreshConversations(); };
      box.appendChild(b);
    }
  }

  function renderComposerSelects() {
    const aSel = $("composer-agent");
    aSel.innerHTML = "";
    for (const a of state.boot?.agents || []) {
      const o = document.createElement("option");
      o.value = a.id;
      o.textContent = `${a.installed ? "🟢" : "⚪"} ${a.name}`;
      if (a.id === state.boot.settings.default_agent) o.selected = true;
      aSel.appendChild(o);
    }
    const cSel = $("composer-channel");
    cSel.innerHTML = "";
    for (const c of state.boot?.channels || []) {
      const o = document.createElement("option");
      o.value = c.id;
      o.textContent = `${c.has_key ? "🔑" : "⚠"} ${c.name}`;
      if (c.id === state.boot.active_channel_id) o.selected = true;
      cSel.appendChild(o);
    }
  }

  async function refreshConversations() {
    const q = encodeURIComponent($("conv-search").value.trim());
    const data = await api(`/api/conversations?status=${state.filterStatus}&agent_id=${state.filterAgent}&q=${q}`);
    state.boot.conversations = data.conversations;
    renderConversations();
  }

  function renderConversations() {
    const list = $("conv-list");
    list.innerHTML = "";
    for (const c of state.boot?.conversations || []) {
      const div = document.createElement("div");
      div.className = "conv-item" + (c.id === state.activeConvId ? " active" : "");
      const dotCls = c.status === "running" ? "running" : (c.status === "pending_approval" ? "pending_approval" : (c.unread ? "unread" : ""));
      div.innerHTML = `
        <div style="min-width:0;">
          <div class="conv-title">${esc(c.title)}</div>
          <div class="conv-meta">${esc(c.agent_id)} · ${(c.updated_at || "").slice(5, 16)}</div>
        </div>
        ${dotCls ? `<span class="badge-dot ${dotCls}"></span>` : ""}
      `;
      div.onclick = () => { setView("chat"); selectConversation(c.id); };
      list.appendChild(div);
    }
  }

  function connectStream(convId) {
    if (state.sse) { state.sse.close(); state.sse = null; }
    const tok = state.token ? `&token=${encodeURIComponent(state.token)}` : "";
    const es = new EventSource(`/api/stream?conv_id=${encodeURIComponent(convId)}${tok}`);
    es.onmessage = (e) => {
      const ev = JSON.parse(e.data);
      if (ev.conv_id !== state.activeConvId) return;
      if (ev.type === "status") {
        setRunningUI(ev.status === "running" || ev.status === "pending_approval", ev.status);
        refreshConversations();
      } else if (ev.type === "step_start") {
        state.streamSteps.push({ badge: ev.badge, ok: true, pending: true });
        renderMessages();
      } else if (ev.type === "step_done") {
        if (state.streamSteps.length && state.streamSteps[state.streamSteps.length - 1].pending) {
          state.streamSteps[state.streamSteps.length - 1] = ev.step;
        } else {
          state.streamSteps.push(ev.step);
        }
        renderMessages();
      } else if (ev.type === "text_delta") {
        state.streamText += ev.delta || "";
        renderMessages();
      } else if (ev.type === "approval_needed") {
        state.pendingApprovals = [ev];
        renderApprovals();
      } else if (ev.type === "approval_resolved") {
        state.pendingApprovals = [];
        renderApprovals();
      } else if (ev.type === "done" || ev.type === "error") {
        state.streamText = "";
        state.streamSteps = [];
        setRunningUI(false, "就绪");
        selectConversation(state.activeConvId, false);
        refreshConversations();
      }
    };
    state.sse = es;
  }

  function setRunningUI(running, label) {
    $("btn-send").classList.toggle("hidden", running);
    $("btn-stop").classList.toggle("hidden", !running);
    $("composer-status").textContent = running ? (label === "pending_approval" ? "⏳ 等待你确认…" : "⚡ 执行中…") : "就绪";
  }

  async function selectConversation(convId, reconnect = true) {
    state.activeConvId = convId;
    const data = await api(`/api/conversations/${convId}/messages`);
    state.messages = data.messages || [];
    state.artifacts = data.artifacts || [];
    state.pendingApprovals = data.pending_approvals || [];
    if (data.conversation) {
      $("composer-agent").value = data.conversation.agent_id || "elara";
      setRunningUI(data.conversation.status === "running" || data.conversation.status === "pending_approval", data.conversation.status);
    }
    renderConversations();
    renderMessages();
    renderApprovals();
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
    state.pendingApprovals = [];
    renderApprovals();
  }

  function renderMessages() {
    const list = $("messages-list");
    const hasAny = state.messages.length > 0 || state.streamText || state.streamSteps.length > 0;
    $("empty-hero").classList.toggle("hidden", hasAny);
    const collapse = Boolean(state.boot?.settings?.collapse_process_on_done);
    let html = "";
    for (const m of state.messages) {
      let proc = "";
      if (m.steps && m.steps.length) {
        const lines = m.steps.map((s) => `<div class="step-line ${s.ok ? "ok" : "err"}">${esc(s.badge)} ${s.ms ? `(${s.ms}ms)` : ""}</div>`).join("");
        proc = `<details class="process-details" ${collapse ? "" : "open"}><summary>执行过程（${m.steps.length} 步）</summary>${lines}</details>`;
      }
      html += `<div class="msg ${m.role}">${proc}<div class="msg-bubble">${esc(m.content)}</div></div>`;
    }
    if (state.streamSteps.length || state.streamText) {
      const lines = state.streamSteps.map((s) => `<div class="step-line ${s.ok ? "ok" : "err"}">${esc(s.badge)}</div>`).join("");
      const proc = state.streamSteps.length ? `<details class="process-details" open><summary>正在执行（${state.streamSteps.length} 步）</summary>${lines}</details>` : "";
      html += `<div class="msg assistant">${proc}<div class="msg-bubble">${esc(state.streamText || "思考中…")}</div></div>`;
    }
    list.innerHTML = html;
    const sc = $("messages-scroll");
    sc.scrollTop = sc.scrollHeight;
  }

  async function sendPrompt(text) {
    const content = (text || $("composer-input").value).trim();
    if (!content) return;
    $("composer-input").value = "";
    if (!state.activeConvId) {
      const created = await api("/api/conversations", {
        method: "POST",
        body: JSON.stringify({ title: content.slice(0, 28), agent_id: $("composer-agent").value }),
      });
      await selectConversation(created.conversation.id);
    }
    state.streamText = "";
    state.streamSteps = [];
    state.messages.push({ role: "user", content, steps: [] });
    renderMessages();
    setRunningUI(true, "running");
    await api(`/api/conversations/${state.activeConvId}/send`, {
      method: "POST",
      body: JSON.stringify({
        content,
        agent_id: $("composer-agent").value,
        channel_id: $("composer-channel").value,
      }),
    });
    refreshConversations();
  }

  // ── Agent Hub & Hive Page ──
  async function renderAgentsPage() {
    const data = await api("/api/agents");
    state.boot.agents = data.agents;
    $("hive-active-count").textContent = `${(data.active_runs || []).length} 运行中`;

    // Hive member checkboxes
    const hc = $("hive-checks");
    hc.innerHTML = "";
    for (const a of data.agents) {
      const lb = document.createElement("label");
      lb.className = "chk-label";
      lb.innerHTML = `<input type="checkbox" value="${esc(a.id)}" ${a.id === "elara" ? "checked" : ""} /> ${esc(a.name)}`;
      hc.appendChild(lb);
    }

    // Channels list
    const cl = $("channels-list");
    cl.innerHTML = "";
    for (const c of state.boot.channels) {
      const active = c.id === state.boot.active_channel_id;
      const row = document.createElement("div");
      row.className = "list-row" + (active ? " active-row" : "");
      row.innerHTML = `
        <div>
          <div class="row-title">${esc(c.name)} ${active ? '<span class="tag-badge">使用中</span>' : ""}</div>
          <div class="row-sub">${esc(c.model)} · ${esc(c.base_url)} · ${c.has_key ? "🔑 已配 Key" : "⚠ 未填 Key"}</div>
        </div>
        <div class="row-actions">
          ${!active ? `<button class="btn-ghost btn-sm" data-act="use">启用</button>` : ""}
          <button class="btn-ghost btn-sm" data-act="edit">编辑</button>
          <button class="btn-ghost btn-sm" data-act="test">测试</button>
        </div>
      `;
      row.querySelector('[data-act="use"]')?.addEventListener("click", async () => {
        await api("/api/channels/activate", { method: "POST", body: JSON.stringify({ id: c.id }) });
        await bootstrap(); renderAgentsPage();
      });
      row.querySelector('[data-act="edit"]')?.addEventListener("click", () => openChannelEditor(c));
      row.querySelector('[data-act="test"]')?.addEventListener("click", async (ev) => {
        ev.target.textContent = "测试中…";
        const r = await api("/api/channels/test", { method: "POST", body: JSON.stringify({ id: c.id }) });
        ev.target.textContent = r.ok ? "✅ 连通" : "❌ 失败";
        alert(r.message);
      });
      cl.appendChild(row);
    }

    // Channel presets
    const cp = $("channel-presets");
    cp.innerHTML = "";
    for (const [k, p] of Object.entries(state.boot.channel_presets || {})) {
      const b = document.createElement("button");
      b.className = "agent-pill";
      b.textContent = p.name;
      b.onclick = () => {
        state.editingChannelId = k;
        $("ch-name").value = p.name;
        $("ch-kind").value = p.kind;
        $("ch-url").value = p.base_url;
        $("ch-model").value = p.model;
        $("ch-vision").checked = p.model.includes("flash") || p.kind === "anthropic" || p.model.includes("4o");
      };
      cp.appendChild(b);
    }

    // Agents list
    const al = $("agents-list");
    al.innerHTML = "";
    for (const a of data.agents) {
      const row = document.createElement("div");
      row.className = "list-row" + (a.id === state.boot.settings.default_agent ? " active-row" : "");
      const statusText = a.builtin ? "自带 · 就绪" : (a.installed ? `已安装 ${a.version || ""} · ${a.binary_path}` : (a.installing ? "正在后台安装…" : "未安装"));
      row.innerHTML = `
        <div style="min-width:0;">
          <div class="row-title">${esc(a.name)} ${a.id === state.boot.settings.default_agent ? '<span class="tag-badge">默认</span>' : ""}</div>
          <div class="row-sub">${esc(a.subtitle)} · ${esc(statusText)}</div>
          ${a.install_log ? `<pre class="term-out" style="max-height:90px;">${esc(a.install_log)}</pre>` : ""}
        </div>
        <div class="row-actions">
          ${a.installed ? `<button class="btn-ghost btn-sm" data-act="default">设为默认</button>` : `<button class="btn-primary btn-sm" data-act="install">${a.installing ? "安装中…" : "安装"}</button>`}
        </div>
      `;
      row.querySelector('[data-act="default"]')?.addEventListener("click", async () => {
        await api("/api/settings", { method: "POST", body: JSON.stringify({ default_agent: a.id }) });
        await bootstrap(); renderAgentsPage();
      });
      row.querySelector('[data-act="install"]')?.addEventListener("click", async () => {
        const r = await api("/api/agents/install", { method: "POST", body: JSON.stringify({ agent_id: a.id }) });
        alert(r.message);
        renderAgentsPage();
      });
      al.appendChild(row);
    }

    $("set-idle-min").value = String(state.boot.settings.idle_reclaim_minutes || 10);
    $("set-max-agents").value = String(state.boot.settings.max_concurrent_agents || 2);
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

  // ── All Features 9-Grid ──
  async function renderFeatureTool(tool) {
    const box = $("feature-detail");
    if (tool === "export") {
      if (!state.activeConvId) { box.innerHTML = "<div class='muted-text'>请先选择一个对话。</div>"; return; }
      const tok = state.token ? `?token=${encodeURIComponent(state.token)}` : "";
      window.open(`/api/conversations/${state.activeConvId}/export.zip${tok}`, "_blank");
      box.innerHTML = `<div class="card-title">🗜 已开始下载对话日志 ZIP</div>`;
      return;
    }
    if (tool === "details") {
      box.innerHTML = `<div class="card-title">📈 当前对话详情</div>
        <div class="card-desc">对话 ID：${esc(state.activeConvId || "未选择")} · 消息数：${state.messages.length} · 产出文件：${state.artifacts.length}</div>`;
      return;
    }
    if (tool === "artifacts") {
      const items = state.artifacts.map((a) => `<div class="list-row"><div><div class="row-title">${esc(a.name)}</div><div class="row-sub">${esc(a.path)} · ${a.size_bytes} B</div></div></div>`).join("");
      box.innerHTML = `<div class="card-title">📦 产出的文件</div><div class="stack-list">${items || "<div class='muted-text'>当前对话尚未产出文件。</div>"}</div>`;
      return;
    }
    if (tool === "files") {
      await loadFileBrowser(state.boot.settings.default_workspace);
      return;
    }
    if (tool === "terminal") {
      box.innerHTML = `
        <div class="card-title">💻 工作区终端（PowerShell）</div>
        <div class="inline-form">
          <input id="term-cmd" class="input-field" placeholder="输入命令，如 nvidia-smi / git status / dir" />
          <button id="term-run" class="btn-primary btn-sm">执行</button>
        </div>
        <pre id="term-out" class="term-out">就绪。</pre>
      `;
      $("term-run").onclick = async () => {
        const cmd = $("term-cmd").value.trim();
        if (!cmd) return;
        $("term-out").textContent = "执行中…";
        const r = await api("/api/terminal/exec", { method: "POST", body: JSON.stringify({ command: cmd }) });
        $("term-out").textContent = r.output || `(exit=${r.exit_code})`;
      };
      return;
    }
    if (tool === "tasks") {
      await bootstrap();
      const rows = (state.boot.tasks || []).map((t) => `<div class="list-row"><div><div class="row-title">${esc(t.title)}</div><div class="row-sub">${esc(t.agent_id)} · ${esc(t.status)} · ${esc(t.started_at)}</div></div></div>`).join("");
      box.innerHTML = `<div class="card-title">📋 后台任务</div><div class="stack-list">${rows || "<div class='muted-text'>暂无后台任务。</div>"}</div>`;
      return;
    }
    if (tool === "plans") {
      const rows = (state.boot.plans || []).map((p) => `
        <div class="list-row">
          <div><div class="row-title">${p.status === "done" ? "✅" : "🚩"} ${esc(p.title)}</div></div>
          <div class="row-actions">
            <button class="btn-ghost btn-sm" data-plan-tog="${p.id}" data-next="${p.status === "done" ? "todo" : "done"}">${p.status === "done" ? "重开" : "完成"}</button>
            <button class="btn-ghost btn-sm" data-plan-del="${p.id}">删除</button>
          </div>
        </div>`).join("");
      box.innerHTML = `
        <div class="card-title">🚩 计划与目标</div>
        <div class="inline-form"><input id="new-plan" class="input-field" placeholder="新增长期目标或待办…" /><button id="btn-add-plan" class="btn-primary btn-sm">添加</button></div>
        <div class="stack-list">${rows || "<div class='muted-text'>暂无计划。</div>"}</div>
      `;
      $("btn-add-plan").onclick = async () => {
        const title = $("new-plan").value.trim();
        if (!title) return;
        const r = await api("/api/plans", { method: "POST", body: JSON.stringify({ title }) });
        state.boot.plans = r.plans;
        renderFeatureTool("plans");
      };
      box.querySelectorAll("[data-plan-tog]").forEach((b) => b.onclick = async () => {
        const r = await api("/api/plans/status", { method: "POST", body: JSON.stringify({ id: b.dataset.planTog, status: b.dataset.next }) });
        state.boot.plans = r.plans; renderFeatureTool("plans");
      });
      box.querySelectorAll("[data-plan-del]").forEach((b) => b.onclick = async () => {
        const r = await api(`/api/plans/${b.dataset.planDel}`, { method: "DELETE" });
        state.boot.plans = r.plans; renderFeatureTool("plans");
      });
      return;
    }
    if (tool === "skills") {
      const rows = (state.boot.skills || []).map((sk) => `
        <div class="list-row">
          <div><div class="row-title">🧬 [Lv.${sk.level}] ${esc(sk.name)}</div><div class="row-sub">${esc(sk.description)}</div></div>
          <button class="btn-primary btn-sm" data-use-sk="${esc(sk.prompt_template)}">一键使用</button>
        </div>`).join("");
      box.innerHTML = `<div class="card-title">🧬 自我进化技能库（Lv.${state.boot.evolution.level} · ${state.boot.evolution.xp} XP）</div><div class="stack-list">${rows}</div>`;
      box.querySelectorAll("[data-use-sk]").forEach((b) => b.onclick = () => {
        setView("chat");
        $("composer-input").value = b.dataset.useSk;
        $("composer-input").focus();
      });
      return;
    }
    if (tool === "media") {
      const m = await api("/api/media/status");
      box.innerHTML = `
        <div class="card-title">🎨 图像与视频（ComfyUI 联动）</div>
        <div class="card-desc">ComfyUI (${esc(m.comfyui_url)})：${m.comfyui_online ? `🟢 在线（运行 ${m.queue_running} / 排队 ${m.queue_pending}）` : "⚪ 未启动"}</div>
        <div class="row-actions" style="margin-top:10px;">
          <a class="btn-primary btn-sm" style="text-decoration:none;" href="${esc(m.comfyui_url)}" target="_blank">打开 ComfyUI ↗</a>
          <a class="btn-ghost btn-sm" style="text-decoration:none;" href="${esc(m.devhub_url)}/studio/image/" target="_blank">打开 AI 生图工坊 ↗</a>
        </div>
      `;
    }
  }

  async function loadFileBrowser(path) {
    const box = $("feature-detail");
    const data = await api(`/api/files?path=${encodeURIComponent(path)}`);
    if (data.kind === "file") {
      box.innerHTML = `<div class="card-row"><div class="card-title">📄 ${esc(data.path)}</div><button class="btn-ghost btn-sm" id="fb-up">返回目录</button></div><pre class="term-out">${esc(data.content)}</pre>`;
      $("fb-up").onclick = () => loadFileBrowser(path.replace(/[\\/][^\\/]+$/, ""));
      return;
    }
    const rows = (data.entries || []).map((e) => `
      <div class="list-row" style="cursor:pointer;" data-fb="${esc(e.path)}">
        <div class="row-title">${e.is_dir ? "📁" : "📄"} ${esc(e.name)}</div>
        <div class="row-sub">${e.is_dir ? "目录" : `${e.size.toLocaleString()} B`}</div>
      </div>`).join("");
    box.innerHTML = `<div class="card-row"><div class="card-title">📁 ${esc(data.path)}</div><button class="btn-ghost btn-sm" id="fb-parent">⬆ 上级</button></div><div class="stack-list">${rows}</div>`;
    $("fb-parent").onclick = () => loadFileBrowser(data.parent);
    box.querySelectorAll("[data-fb]").forEach((r) => r.onclick = () => loadFileBrowser(r.dataset.fb));
  }

  // ── Settings Page ──
  function renderSettingsPage() {
    const s = state.boot.settings;
    $("pair-url-code").textContent = state.boot.host.pair_url;
    $("set-perm").value = s.permission_mode;
    $("set-cua").checked = Boolean(s.computer_control_enabled);
    $("set-web").checked = Boolean(s.web_search_enabled);
    $("set-ws").value = s.default_workspace || "";
    $("set-theme").value = s.theme || "mist_blue";
    $("set-collapse").checked = Boolean(s.collapse_process_on_done);
    $("about-ver").textContent = `ELARA Omni v${state.boot.version} · 本机地址 ${state.boot.host.lan_url}`;
  }

  async function saveSetting(patch) {
    const r = await api("/api/settings", { method: "POST", body: JSON.stringify(patch) });
    state.boot.settings = r.settings;
    document.body.dataset.theme = r.settings.theme || "mist_blue";
  }

  // ── Event Bindings ──
  $("btn-menu").onclick = () => { $("sidebar").classList.add("open"); $("drawer-backdrop").classList.remove("hidden"); };
  $("drawer-backdrop").onclick = closeDrawer;
  $("btn-back").onclick = () => setView("chat");
  $("btn-nav-agents").onclick = $("btn-top-agents").onclick = () => setView("agents");
  $("btn-nav-features").onclick = $("btn-top-features").onclick = () => setView("features");
  $("btn-nav-settings").onclick = $("btn-top-settings").onclick = $("btn-nav-host").onclick = () => setView("settings");

  $("btn-new-chat").onclick = async () => {
    const r = await api("/api/conversations", { method: "POST", body: JSON.stringify({ agent_id: $("composer-agent").value }) });
    setView("chat");
    await selectConversation(r.conversation.id);
    await refreshConversations();
  };

  $("conv-search").oninput = () => refreshConversations();
  document.querySelectorAll(".filter-chip").forEach((b) => {
    b.onclick = () => {
      document.querySelectorAll(".filter-chip").forEach((x) => x.classList.remove("active"));
      b.classList.add("active");
      state.filterStatus = b.dataset.filter;
      refreshConversations();
    };
  });

  document.querySelectorAll(".starter-card").forEach((b) => { b.onclick = () => sendPrompt(b.dataset.prompt); });
  $("btn-send").onclick = () => sendPrompt();
  $("composer-input").addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); sendPrompt(); }
  });
  $("btn-stop").onclick = async () => {
    if (state.activeConvId) await api(`/api/conversations/${state.activeConvId}/stop`, { method: "POST" });
  };

  $("btn-toggle-ch-form").onclick = () => {
    const ed = $("channel-editor");
    if (ed.classList.contains("hidden")) openChannelEditor(null);
    else ed.classList.add("hidden");
  };
  $("btn-save-channel").onclick = async () => {
    await api("/api/channels", {
      method: "POST",
      body: JSON.stringify({
        id: state.editingChannelId,
        name: $("ch-name").value.trim(),
        kind: $("ch-kind").value,
        base_url: $("ch-url").value.trim(),
        model: $("ch-model").value.trim(),
        api_key: $("ch-key").value.trim(),
        proxy_url: $("ch-proxy").value.trim(),
        supports_vision: $("ch-vision").checked,
        make_active: true,
      }),
    });
    $("channel-editor").classList.add("hidden");
    await bootstrap();
    renderAgentsPage();
  };

  $("btn-add-custom-agent").onclick = async () => {
    const name = $("ca-name").value.trim();
    const binary = $("ca-bin").value.trim();
    if (!name || !binary) return;
    await api("/api/agents/custom", {
      method: "POST",
      body: JSON.stringify({ name, binary, args_template: $("ca-args").value.trim() }),
    });
    $("ca-name").value = ""; $("ca-bin").value = "";
    renderAgentsPage();
  };

  $("btn-run-hive").onclick = async () => {
    const goal = $("hive-goal").value.trim();
    if (!goal) return;
    const ids = Array.from(document.querySelectorAll("#hive-checks input:checked")).map((i) => i.value);
    const r = await api("/api/hive/run", { method: "POST", body: JSON.stringify({ goal, agent_ids: ids }) });
    $("hive-goal").value = "";
    setView("chat");
    await selectConversation(r.conversation.id);
    await refreshConversations();
  };

  document.querySelectorAll(".feature-tile").forEach((b) => { b.onclick = () => renderFeatureTool(b.dataset.tool); });

  $("set-idle-min").onchange = (e) => saveSetting({ idle_reclaim_minutes: Number(e.target.value) });
  $("set-max-agents").onchange = (e) => saveSetting({ max_concurrent_agents: Number(e.target.value) });
  $("set-perm").onchange = (e) => saveSetting({ permission_mode: e.target.value });
  $("set-cua").onchange = (e) => saveSetting({ computer_control_enabled: e.target.checked });
  $("set-web").onchange = (e) => saveSetting({ web_search_enabled: e.target.checked });
  $("set-ws").onchange = (e) => saveSetting({ default_workspace: e.target.value.trim() });
  $("set-theme").onchange = (e) => saveSetting({ theme: e.target.value });
  $("set-collapse").onchange = (e) => saveSetting({ collapse_process_on_done: e.target.checked });

  $("btn-copy-pair").onclick = async () => {
    await navigator.clipboard.writeText(state.boot.host.pair_url);
    $("btn-copy-pair").textContent = "✅ 已复制链接";
    setTimeout(() => ($("btn-copy-pair").textContent = "📋 复制手机直连链接"), 1800);
  };
  $("btn-rotate-token").onclick = async () => {
    await saveSetting({ rotate_token: true });
    await bootstrap();
    renderSettingsPage();
  };
  $("btn-check-update").onclick = async () => {
    const r = await api("/api/version/check");
    $("update-msg").textContent = r.has_update
      ? `🎉 发现新版本 v${r.latest_version}：${r.notes}`
      : `✅ 当前已是最新版本 v${r.current_version}（${r.notes}）`;
  };
  $("btn-auth-submit").onclick = async () => {
    state.token = $("auth-token-input").value.trim();
    localStorage.setItem("elara_token", state.token);
    $("auth-modal").classList.add("hidden");
    await bootstrap();
  };

  bootstrap().catch(() => {});
})();
