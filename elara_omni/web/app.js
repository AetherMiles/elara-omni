(() => {
  const state = {
    boot: null,
    view: "chat",
    filterStatus: "all",
    filterAgent: "",
    activeConvId: "",
    selectedAgentId: "elara",
    selectedChannelId: "",
    attachScreen: false,
    messages: [],
    artifacts: [],
    pendingApprovals: [],
    sse: null,
    streamText: "",
    streamSteps: [],
    editingChannelId: "",
    skyWatching: false,
    skyTimer: null,
    skyListening: false,
    recognizer: null,
    ttsAudio: null,
    token: new URLSearchParams(location.search).get("token") || localStorage.getItem("elara_token") || "",
  };
  if (state.token) localStorage.setItem("elara_token", state.token);

  const $ = (id) => document.getElementById(id);
  const esc = (s) => String(s || "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));

  function fmtTime(iso) {
    if (!iso) return "";
    const s = String(iso).replace("T", " ");
    const today = new Date().toISOString().slice(0, 10);
    return s.startsWith(today) ? s.slice(11, 16) : s.slice(5, 16);
  }

  function renderMd(raw) {
    const blocks = [];
    let s = String(raw || "").replace(/```([\w-]*)\n([\s\S]*?)```/g, (_, _lang, code) => {
      const idx = blocks.length;
      blocks.push(`<pre><code>${esc(code.trimEnd())}</code></pre>`);
      return `__CODE_BLOCK_${idx}__`;
    });
    s = esc(s)
      .replace(/`([^`\n]+)`/g, "<code>$1</code>")
      .replace(/\*\*([^*\n]+)\*\*/g, "<b>$1</b>")
      .replace(/^###\s+(.+)$/gm, "<p><b>$1</b></p>")
      .replace(/^##\s+(.+)$/gm, "<p style='font-size:15.5px;'><b>$1</b></p>")
      .replace(/^[-•]\s+(.+)$/gm, "<li>$1</li>");
    s = s.replace(/(<li>[\s\S]*?<\/li>)/g, "<ul>$1</ul>").replace(/<\/ul>\s*<ul>/g, "");
    const paras = s.split(/\n{2,}/).map((p) => {
      const t = p.trim();
      if (!t || t.startsWith("<ul>") || t.startsWith("<p") || t.startsWith("__CODE_BLOCK_")) return t;
      return `<p>${t.replace(/\n/g, "<br>")}</p>`;
    });
    let out = paras.join("");
    blocks.forEach((b, i) => { out = out.replace(`__CODE_BLOCK_${i}__`, b); });
    return out || esc(raw);
  }

  const AGENT_COLOR = {
    elara: "ico-indigo", dsh: "ico-blue", claude: "ico-amber", codex: "ico-purple",
    opencode: "ico-slate", gemini: "ico-blue", qwen: "ico-indigo",
  };
  const isHealthy = (a) => Boolean(a && a.installed && (a.builtin || a.version));
  function agentAvatarHtml(a) {
    if (a.id === "elara") {
      return `<img src="/elara-icon.png" class="brand-avatar" style="width:36px;height:36px;" alt="ELARA" />`;
    }
    const cls = AGENT_COLOR[a.id] || "ico-slate";
    const ch = (a.name || "A").slice(0, 1).toUpperCase();
    return `<span class="ico-badge round ${cls}" style="font-weight:800;font-size:14px;">${esc(ch)}</span>`;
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

  function closeDrawer() {
    $("sidebar").classList.remove("open");
    $("drawer-backdrop").classList.add("hidden");
  }

  const ICO_PHONE = '<path d="M22 16.92v3a2 2 0 0 1-2.18 2 19.79 19.79 0 0 1-8.63-3.07 19.5 19.5 0 0 1-6-6 19.79 19.79 0 0 1-3.07-8.67A2 2 0 0 1 4.11 2h3a2 2 0 0 1 2 1.72c.127.96.361 1.903.7 2.81a2 2 0 0 1-.45 2.11L8.09 9.91a16 16 0 0 0 6 6l1.27-1.27a2 2 0 0 1 2.11-.45c.907.339 1.85.573 2.81.7A2 2 0 0 1 22 16.92z"/>';
  const ICO_REFRESH = '<path d="M21 12a9 9 0 1 1-2.64-6.36L21 8"/><path d="M21 3v5h-5"/>';

  function setView(name) {
    state.view = name;
    for (const v of ["chat", "skydive", "agents", "features", "settings"]) {
      $(`view-${v}`).classList.toggle("hidden", v !== name);
    }
    const isChat = name === "chat";
    $("btn-back").classList.toggle("hidden", isChat);
    $("btn-menu").classList.toggle("hidden", !isChat);
    $("btn-header-pill").classList.toggle("hidden", !isChat);
    $("header-act-ico").innerHTML = isChat ? ICO_PHONE : ICO_REFRESH;
    $("btn-header-action").title = isChat ? "Skydive 实时语音看屏" : "刷新";
    closeDrawer();
    if (name === "skydive") syncSkydiveStatus();
    if (name === "agents") renderAgentsPage();
    if (name === "features") { showFeaturesHome(); renderFeaturesHeader(); }
    if (name === "settings") renderSettingsPage();
  }

  function updateEngineBadges() {
    const a = (state.boot?.agents || []).find((x) => x.id === state.selectedAgentId) || { name: "ELARA Omni" };
    const c = (state.boot?.channels || []).find((x) => x.id === state.selectedChannelId) || (state.boot?.channels || [])[0];
    $("chip-engine-lbl").textContent = a.name;
    $("header-pill-text").textContent = c ? `${a.name} · ${c.model}` : a.name;
    if ($("active-ch-tag") && c) $("active-ch-tag").textContent = c.model;
  }

  async function bootstrap() {
    state.boot = await api("/api/bootstrap");
    document.body.dataset.theme = state.boot.settings.theme || "mist_blue";
    const evo = state.boot.evolution;
    $("evo-badge").textContent = `Lv.${evo.level} ${evo.rank} · ${evo.xp} XP`;
    $("host-sub").innerHTML = `<span class="live-dot"></span> 运行中 · v${esc(state.boot.version)}`;

    // Default to a healthy installed agent (prefer ELARA Omni if saved default is broken/uninstalled)
    const defA = state.boot.agents.find((x) => x.id === state.boot.settings.default_agent && isHealthy(x));
    state.selectedAgentId = defA ? defA.id : "elara";
    state.selectedChannelId = state.boot.active_channel_id || (state.boot.channels[0]?.id || "");
    updateEngineBadges();
    renderAgentPills();
    renderConversations();
    if (!state.activeConvId && state.boot.conversations.length) {
      await selectConversation(state.boot.conversations[0].id);
    }
  }

  function renderAgentPills() {
    const box = $("agent-pills");
    box.innerHTML = "";
    const mk = (id, label) => {
      const b = document.createElement("button");
      b.className = "eng-pill" + (state.filterAgent === id ? " active" : "");
      b.textContent = label;
      b.onclick = () => { state.filterAgent = id; renderAgentPills(); refreshConversations(); };
      box.appendChild(b);
    };
    mk("", "全部");
    for (const a of (state.boot?.agents || []).slice(0, 6)) mk(a.id, a.name);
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
    const convs = state.boot?.conversations || [];
    if (!convs.length) {
      list.innerHTML = '<div class="row-sub" style="padding:14px 8px;">暂无对话，点上方「＋ 新对话」开始。</div>';
      return;
    }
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
      if (ev.type === "emergency_stop") {
        stopTtsAudio();
        setRunningUI(false);
        $("sky-voice-status").textContent = `已触发急停：${ev.reason || ""}`;
        return;
      }
      if (ev.conv_id !== state.activeConvId) return;
      if (ev.type === "status") {
        setRunningUI(ev.status === "running" || ev.status === "pending_approval");
        refreshConversations();
      } else if (ev.type === "step_start") {
        state.streamSteps.push({ badge: ev.badge, ok: true, pending: true });
        renderMessages();
      } else if (ev.type === "step_done") {
        if (state.streamSteps.length && state.streamSteps[state.streamSteps.length - 1].pending) {
          state.streamSteps[state.streamSteps.length - 1] = ev.step;
        } else state.streamSteps.push(ev.step);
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
        const doneMsg = ev.message;
        state.streamText = "";
        state.streamSteps = [];
        setRunningUI(false);
        if (doneMsg && doneMsg.content && state.view === "skydive") {
          const rb = $("sky-reply-box");
          rb.classList.remove("hidden");
          rb.innerHTML = renderMd(doneMsg.content);
          if ($("chk-sky-tts").checked) speakText(doneMsg.content);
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
    const data = await api(`/api/conversations/${convId}/messages`);
    state.messages = data.messages || [];
    state.artifacts = data.artifacts || [];
    state.pendingApprovals = data.pending_approvals || [];
    if (data.conversation) {
      const aObj = (state.boot?.agents || []).find((x) => x.id === data.conversation.agent_id && isHealthy(x));
      state.selectedAgentId = aObj ? aObj.id : "elara";
      updateEngineBadges();
      setRunningUI(data.conversation.status === "running" || data.conversation.status === "pending_approval");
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
    for (let idx = 0; idx < state.messages.length; idx++) {
      const m = state.messages[idx];
      let proc = "";
      if (m.steps && m.steps.length) {
        const lines = m.steps.map((s) => `<div class="step-row ${s.ok ? "ok" : "err"}">${esc(s.badge)} ${s.ms ? `· ${s.ms}ms` : ""}</div>`).join("");
        proc = `<details class="process-card" ${collapse ? "" : "open"}><summary>执行过程 · ${m.steps.length} 步 ⌄</summary>${lines}</details>`;
      }
      const bubble = m.role === "user"
        ? `<div class="msg-bubble">${esc(m.content)}</div>`
        : `<div class="msg-bubble">${renderMd(m.content)}</div>`;
      const tools = m.role === "assistant"
        ? `<div class="msg-tools">
            <button class="msg-tool-btn" data-evo-skill="${idx}">进化成技能</button>
            <button class="msg-tool-btn" data-evo-reflect="${idx}">纠偏记经验</button>
            <button class="msg-tool-btn" data-speak-msg="${idx}">朗读</button>
          </div>`
        : "";
      html += `<div class="msg ${m.role}">${proc}${bubble}${tools}</div>`;
    }
    if (state.streamSteps.length || state.streamText) {
      const lines = state.streamSteps.map((s) => `<div class="step-row ${s.ok ? "ok" : "err"}">${esc(s.badge)}</div>`).join("");
      const proc = state.streamSteps.length ? `<details class="process-card" open><summary>正在执行 · ${state.streamSteps.length} 步</summary>${lines}</details>` : "";
      html += `<div class="msg assistant">${proc}<div class="msg-bubble">${state.streamText ? renderMd(state.streamText) : "思考中…"}</div></div>`;
    }
    list.innerHTML = html;
    list.querySelectorAll("[data-speak-msg]").forEach((b) => {
      b.onclick = () => speakText(state.messages[Number(b.dataset.speakMsg)]?.content || "");
    });
    list.querySelectorAll("[data-evo-skill]").forEach((b) => {
      b.onclick = async () => {
        const m = state.messages[Number(b.dataset.evoSkill)];
        const goal = m?.meta?.goal || state.messages[Math.max(0, Number(b.dataset.evoSkill) - 1)]?.content || "";
        const name = prompt("为这条进化技能起个简短名称：", goal.slice(0, 20));
        if (!name) return;
        const r = await api("/api/evolution/crystallize", {
          method: "POST", body: JSON.stringify({ name, goal, steps: m?.steps || [] }),
        });
        state.boot.skills = r.skills;
        state.boot.evolution = r.evolution;
        $("evo-badge").textContent = `Lv.${r.evolution.level} ${r.evolution.rank} · ${r.evolution.xp} XP`;
        alert(`已沉淀为永久技能「${r.skill.name}」（+45 XP）`);
      };
    });
    list.querySelectorAll("[data-evo-reflect]").forEach((b) => {
      b.onclick = async () => {
        const m = state.messages[Number(b.dataset.evoReflect)];
        const goal = m?.meta?.goal || state.messages[Math.max(0, Number(b.dataset.evoReflect) - 1)]?.content || "";
        const fb = prompt("告诉艾拉拉下次应怎么做（永久写入避坑经验）：");
        if (!fb) return;
        const r = await api("/api/evolution/reflect", { method: "POST", body: JSON.stringify({ goal, feedback: fb }) });
        state.boot.lessons = r.lessons;
        state.boot.evolution = r.evolution;
        $("evo-badge").textContent = `Lv.${r.evolution.level} ${r.evolution.rank} · ${r.evolution.xp} XP`;
        alert("已记住这条避坑经验（+15 XP）");
      };
    });
    const sc = $("messages-scroll");
    sc.scrollTop = sc.scrollHeight;
  }

  async function sendPrompt(text, opts = {}) {
    const content = (text || $("composer-input").value).trim();
    if (!content) return;
    $("composer-input").value = "";
    if (!state.activeConvId) {
      const created = await api("/api/conversations", {
        method: "POST", body: JSON.stringify({ title: content.slice(0, 28), agent_id: state.selectedAgentId }),
      });
      await selectConversation(created.conversation.id);
    }
    const attachScreen = Boolean(opts.attachScreen || state.attachScreen);
    state.streamText = "";
    state.streamSteps = [];
    state.messages.push({ role: "user", content, steps: [] });
    renderMessages();
    setRunningUI(true);
    if (opts.showInSkydive) {
      const rb = $("sky-reply-box");
      rb.classList.remove("hidden");
      rb.textContent = "正在看屏思考与执行…";
    }
    await api(`/api/conversations/${state.activeConvId}/send`, {
      method: "POST",
      body: JSON.stringify({
        content,
        agent_id: state.selectedAgentId,
        channel_id: state.selectedChannelId,
        attach_screen: attachScreen,
      }),
    });
    refreshConversations();
  }

  // ── Engine & Model Bottom Sheet ──
  function openEngineSheet() {
    const sa = $("sheet-agents");
    sa.innerHTML = "";
    for (const a of state.boot?.agents || []) {
      const row = document.createElement("div");
      row.className = "group-row clickable";
      const ok = isHealthy(a);
      const broken = a.installed && !a.builtin && !a.version;
      row.innerHTML = `
        ${agentAvatarHtml(a)}
        <div class="row-body">
          <div class="row-title">${esc(a.name)} ${a.id === state.selectedAgentId ? '<span class="tag-pill active">当前</span>' : ""}</div>
          <div class="row-sub">${ok ? (a.version ? `已就绪 · ${esc(a.version)}` : "已就绪") : broken ? "安装不完整 · 点去重装" : "未安装（去 Agent 中心安装）"}</div>
        </div>
      `;
      row.onclick = () => {
        if (!ok) { $("engine-sheet").classList.add("hidden"); setView("agents"); return; }
        state.selectedAgentId = a.id;
        updateEngineBadges();
        $("engine-sheet").classList.add("hidden");
      };
      sa.appendChild(row);
    }
    const sc = $("sheet-channels");
    sc.innerHTML = "";
    for (const c of state.boot?.channels || []) {
      const row = document.createElement("div");
      row.className = "group-row clickable";
      row.innerHTML = `
        <div class="row-body">
          <div class="row-title">${esc(c.name)} ${c.id === state.selectedChannelId ? '<span class="tag-pill active">使用中</span>' : ""}</div>
          <div class="row-sub">${esc(c.model)} · ${c.has_key ? "Key 已就绪" : "未填 Key"}</div>
        </div>
      `;
      row.onclick = async () => {
        state.selectedChannelId = c.id;
        await api("/api/channels/activate", { method: "POST", body: JSON.stringify({ id: c.id }) });
        state.boot.active_channel_id = c.id;
        updateEngineBadges();
        $("engine-sheet").classList.add("hidden");
      };
      sc.appendChild(row);
    }
    $("engine-sheet").classList.remove("hidden");
  }

  // ── TTS & Full-Duplex Skydive Voice ──
  function stopTtsAudio() {
    if (state.ttsAudio) {
      try { state.ttsAudio.pause(); state.ttsAudio.currentTime = 0; } catch {}
      state.ttsAudio = null;
    }
  }

  async function speakText(text) {
    stopTtsAudio();
    if (!text || !text.trim()) return;
    const headers = { "Content-Type": "application/json" };
    if (state.token) headers["X-Elara-Token"] = state.token;
    try {
      const res = await fetch("/api/tts", {
        method: "POST", headers,
        body: JSON.stringify({ text: text.slice(0, 200), voice: $("sky-voice-sel")?.value || "xiaoyi" }),
      });
      if (!res.ok) return;
      const url = URL.createObjectURL(await res.blob());
      const audio = new Audio(url);
      state.ttsAudio = audio;
      audio.onended = () => URL.revokeObjectURL(url);
      await audio.play();
    } catch {}
  }

  function startVoiceListen({ forSkydive = false } = {}) {
    stopTtsAudio();
    const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
    if (!SR) { alert("当前浏览器不支持原生语音识别（推荐 Edge / Chrome 或手机 App）。"); return; }
    if (state.recognizer) {
      try { state.recognizer.stop(); } catch {}
      state.recognizer = null;
      state.skyListening = false;
      $("btn-sky-mic").textContent = "开始全双工语音";
      $("btn-chat-mic").classList.remove("live");
      $("sky-voice-status").textContent = "已停止聆听";
      return;
    }
    const rec = new SR();
    rec.lang = "zh-CN";
    rec.interimResults = true;
    rec.continuous = forSkydive;
    state.recognizer = rec;
    state.skyListening = true;
    if (forSkydive) {
      $("btn-sky-mic").textContent = "停止语音（说话自动打断）";
      $("sky-voice-status").textContent = "正在全双工聆听…直接说出指令";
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
      state.recognizer = null;
      state.skyListening = false;
      $("btn-sky-mic").textContent = "开始全双工语音";
      $("btn-chat-mic").classList.remove("live");
    };
    rec.start();
  }

  async function syncSkydiveStatus() {
    const st = await api("/api/skydive/status");
    state.skyWatching = Boolean(st.watching);
    $("btn-sky-watch").textContent = state.skyWatching ? "停止实时看屏" : "开启实时看屏";
    if (st.window_title) $("sky-meta").textContent = `当前前台：${st.window_title} (${st.screen_w}×${st.screen_h})`;
    if (state.skyWatching) startSkydivePoll();
  }

  function startSkydivePoll() {
    if (state.skyTimer) clearInterval(state.skyTimer);
    const pull = () => {
      if (!state.skyWatching || state.view !== "skydive") return;
      const tok = state.token ? `&token=${encodeURIComponent(state.token)}` : "";
      const img = $("sky-screen-img");
      img.onload = () => { img.classList.remove("hidden"); $("sky-screen-placeholder").classList.add("hidden"); };
      img.src = `/api/skydive/screen.jpg?t=${Date.now()}${tok}`;
    };
    pull();
    state.skyTimer = setInterval(pull, 1300);
  }

  // ── Agent Center (DSH Go Screenshots 1 & 2) ──
  async function renderAgentsPage() {
    const data = await api("/api/agents");
    state.boot.agents = data.agents;
    $("hive-active-count").textContent = `${(data.active_runs || []).length} 运行中`;

    // Hive pills
    const hc = $("hive-checks");
    hc.innerHTML = "";
    for (const a of data.agents) {
      const b = document.createElement("button");
      b.className = "eng-pill" + (a.id === "elara" ? " active" : "");
      b.dataset.hiveId = a.id;
      b.textContent = a.name;
      b.onclick = () => b.classList.toggle("active");
      hc.appendChild(b);
    }

    // Channels inside collapsible drawer
    const cl = $("channels-list");
    cl.innerHTML = "";
    for (const c of state.boot.channels) {
      const active = c.id === state.boot.active_channel_id;
      const row = document.createElement("div");
      row.className = "group-row";
      row.innerHTML = `
        <div class="row-body">
          <div class="row-title">${esc(c.name)} ${active ? '<span class="tag-pill active">使用中</span>' : ""}</div>
          <div class="row-sub">${esc(c.model)} · ${c.has_key ? "Key 已配" : "未填 Key"}</div>
        </div>
        <div class="row-tail">
          ${!active ? `<button class="act-pill soft" data-act="use">启用</button>` : ""}
          <button class="act-pill neutral" data-act="edit">编辑</button>
          <button class="act-pill neutral" data-act="test">测试</button>
        </div>
      `;
      row.querySelector('[data-act="use"]')?.addEventListener("click", async () => {
        await api("/api/channels/activate", { method: "POST", body: JSON.stringify({ id: c.id }) });
        await bootstrap(); renderAgentsPage();
      });
      row.querySelector('[data-act="edit"]')?.addEventListener("click", () => openChannelEditor(c));
      row.querySelector('[data-act="test"]')?.addEventListener("click", async (ev) => {
        ev.target.textContent = "测试中";
        const r = await api("/api/channels/test", { method: "POST", body: JSON.stringify({ id: c.id }) });
        ev.target.textContent = r.ok ? "连通" : "失败";
        alert(r.message);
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
        $("ch-name").value = p.name;
        $("ch-kind").value = p.kind;
        $("ch-url").value = p.base_url;
        $("ch-model").value = p.model;
        $("ch-vision").checked = p.model.includes("flash") || p.kind === "anthropic" || p.model.includes("4o");
      };
      cp.appendChild(b);
    }

    // Default startup selector
    const defSel = $("set-default-agent");
    defSel.innerHTML = "";
    for (const a of data.agents) {
      if (!isHealthy(a)) continue;
      const o = document.createElement("option");
      o.value = a.id; o.textContent = a.name;
      if (a.id === state.boot.settings.default_agent) o.selected = true;
      defSel.appendChild(o);
    }

    // Split Primary & More Agents (Exact DSH Go Grouping!)
    const renderAgentGroup = (containerId, list) => {
      const box = $(containerId);
      box.innerHTML = "";
      for (const a of list) {
        const isDef = a.id === state.boot.settings.default_agent;
        const broken = a.installed && !a.builtin && !a.version;
        const subTxt = a.builtin
          ? "ELARA Omni 自带 · 就绪"
          : a.installing
            ? "后台安装中…"
            : broken
              ? "安装不完整 · 建议重装"
              : a.installed
                ? `${a.version} · 已安装`
                : "未安装";
        const tailHtml = a.builtin
          ? (isDef ? '<span class="tag-pill active">使用中</span>' : '<button class="act-pill soft" data-act="use">启用</button>')
          : a.installing
            ? '<span class="tag-pill warn">安装中</span>'
            : (!a.installed || broken)
              ? `<button class="act-pill soft" data-act="install">${broken ? "重装" : "安装"}</button>`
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
        });
        row.querySelector('[data-act="install"]')?.addEventListener("click", async () => {
          const r = await api("/api/agents/install", { method: "POST", body: JSON.stringify({ agent_id: a.id }) });
          alert(r.message); renderAgentsPage();
        });
        box.appendChild(row);
      }
    };
    renderAgentGroup("primary-agents-card", data.agents.filter((a) => a.group === "primary"));
    renderAgentGroup("more-agents-card", data.agents.filter((a) => a.group !== "primary"));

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

  // ── All Features 9-Grid & Sub-Pages (DSH Go Screenshot 4) ──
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
      if (!state.activeConvId) { alert("请先选择一个对话。"); return; }
      const tok = state.token ? `?token=${encodeURIComponent(state.token)}` : "";
      window.open(`/api/conversations/${state.activeConvId}/export.zip${tok}`, "_blank");
      return;
    }
    $("features-home").classList.add("hidden");
    $("feature-subpage").classList.remove("hidden");
    const box = $("feature-detail");

    if (tool === "details") {
      box.innerHTML = `<div class="row-title">对话详情</div><div class="row-sub" style="margin-top:6px;">对话 ID：${esc(state.activeConvId || "无")} · 消息数：${state.messages.length} · 产出文件：${state.artifacts.length}</div>`;
      return;
    }
    if (tool === "artifacts") {
      const items = state.artifacts.map((a) => `<div class="group-row"><div class="row-body"><div class="row-title">${esc(a.name)}</div><div class="row-sub">${esc(a.path)} · ${a.size_bytes} B</div></div></div>`).join("");
      box.innerHTML = `<div class="row-title" style="margin-bottom:6px;">产出的文件</div>${items || '<div class="row-sub">当前对话暂无产出文件。</div>'}`;
      return;
    }
    if (tool === "files") { await loadFileBrowser(state.boot.settings.default_workspace); return; }
    if (tool === "terminal") {
      box.innerHTML = `
        <div class="row-title">工作区终端（PowerShell）</div>
        <div style="display:flex;gap:8px;margin-top:10px;">
          <input id="term-cmd" class="clean-input" placeholder="nvidia-smi / git status / dir" />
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
      const rows = (state.boot.tasks || []).map((t) => `<div class="group-row"><div class="row-body"><div class="row-title">${esc(t.title)}</div><div class="row-sub">${esc(t.agent_id)} · ${esc(t.status)} · ${fmtTime(t.started_at)}</div></div></div>`).join("");
      box.innerHTML = `<div class="row-title" style="margin-bottom:6px;">后台任务</div>${rows || '<div class="row-sub">暂无后台任务。</div>'}`;
      return;
    }
    if (tool === "plans") {
      const rows = (state.boot.plans || []).map((p) => `
        <div class="group-row">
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
        <div class="group-row">
          <div class="row-body"><div class="row-title">${esc(sk.name)} <span class="tag-pill active">Lv.${sk.level}</span></div><div class="row-sub">${esc(sk.description)}</div></div>
          <button class="act-pill soft" data-use-sk="${esc(sk.prompt_template)}">使用</button>
        </div>`).join("");
      const lRows = (evo.lessons || []).map((ls) => `
        <div class="group-row">
          <div class="row-body"><div class="row-title">${esc(ls.lesson)}</div><div class="row-sub">来源：${esc(ls.goal || "纠偏")}</div></div>
          <button class="act-pill neutral" data-del-ls="${ls.id}">删除</button>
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
      $("btn-save-mem").onclick = async () => {
        await api("/api/memory", { method: "POST", body: JSON.stringify({ content: $("evo-mem-area").value }) });
        alert("长期记忆已保存。");
      };
      return;
    }
    if (tool === "media") {
      const m = await api("/api/media/status");
      box.innerHTML = `
        <div class="row-title">图像与视频 · ComfyUI 联动</div>
        <div class="row-sub" style="margin:6px 0 12px;">ComfyUI (${esc(m.comfyui_url)})：${m.comfyui_online ? `在线（运行 ${m.queue_running} / 排队 ${m.queue_pending}）` : "未启动"}</div>
        <div style="display:flex;gap:8px;flex-wrap:wrap;">
          <a class="act-pill primary" style="text-decoration:none;" href="${esc(m.comfyui_url)}" target="_blank">打开 ComfyUI</a>
          <a class="act-pill soft" style="text-decoration:none;" href="${esc(m.devhub_url)}/studio/image/" target="_blank">打开 AI 生图工坊</a>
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
      <div class="group-row clickable" data-fb="${esc(e.path)}">
        <div class="row-body"><div class="row-title">${esc(e.name)}</div><div class="row-sub">${e.is_dir ? "文件夹" : `${e.size.toLocaleString()} B`}</div></div>
        <span class="chev">›</span>
      </div>`).join("");
    box.innerHTML = `<div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:6px;"><div class="row-title" style="font-size:13.5px;">${esc(data.path)}</div><button id="fb-parent" class="act-pill neutral">上级</button></div>${rows}`;
    $("fb-parent").onclick = () => loadFileBrowser(data.parent);
    box.querySelectorAll("[data-fb]").forEach((r) => r.onclick = () => loadFileBrowser(r.dataset.fb));
  }

  // ── Settings Page (DSH Go Screenshots 5, 6, 7) ──
  function renderSettingsPage() {
    const s = state.boot.settings;
    const evo = state.boot.evolution;
    $("set-evo-sub").textContent = `Lv.${evo.level} ${evo.rank} · ${evo.xp} XP`;
    $("set-engine-line").textContent = `本机引擎 · 运行中 · ELARA Omni v${state.boot.version}`;
    const tok = state.token ? `?token=${encodeURIComponent(state.token)}&t=${Date.now()}` : `?t=${Date.now()}`;
    $("pair-qr-img").src = `/api/pair-qr.svg${tok}`;
    $("pair-url-code").textContent = state.boot.host.pair_url;
    $("set-cur-agent-lbl").textContent = s.default_agent || "elara";
    $("set-perm").value = s.permission_mode;
    $("set-cua").checked = Boolean(s.computer_control_enabled);
    $("set-web").checked = Boolean(s.web_search_enabled);
    $("set-ws").value = s.default_workspace || "";
    $("set-theme").value = s.theme || "mist_blue";
    $("set-collapse").checked = Boolean(s.collapse_process_on_done);
    $("set-ota-url").value = s.ota_manifest_url || "";
    $("about-ver").textContent = `v${state.boot.version} · ${state.boot.host.lan_url}`;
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
  $("btn-header-pill").onclick = openEngineSheet;
  $("btn-pick-engine").onclick = openEngineSheet;
  $("engine-sheet").onclick = (e) => { if (e.target === $("engine-sheet")) $("engine-sheet").classList.add("hidden"); };

  $("btn-header-action").onclick = () => {
    if (state.view === "chat") setView("skydive");
    else if (state.view === "agents") renderAgentsPage();
    else if (state.view === "settings") bootstrap().then(renderSettingsPage);
    else if (state.view === "skydive") syncSkydiveStatus();
    else bootstrap();
  };

  $("btn-nav-agents").onclick = $("btn-set-go-agents").onclick = () => setView("agents");
  $("btn-nav-features").onclick = () => setView("features");
  $("btn-nav-settings").onclick = $("btn-nav-host").onclick = () => setView("settings");

  $("btn-new-chat").onclick = async () => {
    const r = await api("/api/conversations", { method: "POST", body: JSON.stringify({ agent_id: state.selectedAgentId }) });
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
  $("btn-toggle-screen").onclick = () => {
    state.attachScreen = !state.attachScreen;
    $("btn-toggle-screen").classList.toggle("on", state.attachScreen);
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
  $("btn-sky-estop").onclick = async () => {
    stopTtsAudio();
    await api("/api/skydive/interrupt", { method: "POST", body: JSON.stringify({ reason: "点击 Skydive 急停" }) });
    $("sky-voice-status").textContent = "已紧急中止全部桌面操作";
  };
  $("btn-sky-send").onclick = () => {
    const txt = $("sky-text-input").value.trim(); if (!txt) return;
    $("sky-text-input").value = "";
    sendPrompt(txt, { attachScreen: true, showInSkydive: true });
  };
  $("sky-text-input").addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); $("btn-sky-send").click(); } });

  $("btn-toggle-hive").onclick = () => $("hive-drawer").classList.toggle("hidden");
  $("btn-toggle-channels").onclick = () => $("channels-drawer").classList.toggle("hidden");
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
  };
  $("btn-add-custom-agent").onclick = async () => {
    const name = $("ca-name").value.trim(); const binary = $("ca-bin").value.trim();
    if (!name || !binary) return;
    await api("/api/agents/custom", { method: "POST", body: JSON.stringify({ name, binary, args_template: $("ca-args").value.trim() }) });
    $("ca-name").value = ""; $("ca-bin").value = ""; renderAgentsPage();
  };
  $("btn-run-hive").onclick = async () => {
    const goal = $("hive-goal").value.trim(); if (!goal) return;
    const ids = Array.from(document.querySelectorAll("#hive-checks .eng-pill.active")).map((b) => b.dataset.hiveId);
    const r = await api("/api/hive/run", { method: "POST", body: JSON.stringify({ goal, agent_ids: ids }) });
    $("hive-goal").value = ""; setView("chat");
    await selectConversation(r.conversation.id); await refreshConversations();
  };

  document.querySelectorAll(".tile-card").forEach((b) => { b.onclick = () => openFeatureSubpage(b.dataset.tool); });
  $("btn-feat-back").onclick = showFeaturesHome;

  $("set-default-agent").onchange = async (e) => { await saveSetting({ default_agent: e.target.value }); state.selectedAgentId = e.target.value; updateEngineBadges(); };
  $("set-idle-min").onchange = (e) => saveSetting({ idle_reclaim_minutes: Number(e.target.value) });
  $("set-max-agents").onchange = (e) => saveSetting({ max_concurrent_agents: Number(e.target.value) });
  $("set-perm").onchange = (e) => saveSetting({ permission_mode: e.target.value });
  $("set-cua").onchange = (e) => saveSetting({ computer_control_enabled: e.target.checked });
  $("set-web").onchange = (e) => saveSetting({ web_search_enabled: e.target.checked });
  $("set-ws").onchange = (e) => saveSetting({ default_workspace: e.target.value.trim() });
  $("set-theme").onchange = (e) => saveSetting({ theme: e.target.value });
  $("set-collapse").onchange = (e) => saveSetting({ collapse_process_on_done: e.target.checked });
  $("btn-save-ota").onclick = async () => { await saveSetting({ ota_manifest_url: $("set-ota-url").value.trim() }); $("update-msg").textContent = "已保存更新源。"; };
  $("btn-copy-pair").onclick = async () => {
    await navigator.clipboard.writeText(state.boot.host.pair_url);
    $("btn-copy-pair").textContent = "已复制";
    setTimeout(() => ($("btn-copy-pair").textContent = "复制直连链接"), 1600);
  };
  $("btn-rotate-token").onclick = async () => { await saveSetting({ rotate_token: true }); await bootstrap(); renderSettingsPage(); };
  $("btn-check-update").onclick = async () => {
    const r = await api("/api/version/check");
    if (r.has_update && r.apk_url) {
      $("ota-badge").textContent = `v${r.latest_version}`;
      $("ota-badge").className = "tag-pill active";
      $("update-msg").innerHTML = `发现新版本 <b>v${esc(r.latest_version)}</b> · <a href="${esc(r.apk_url)}" target="_blank">点击下载 APK</a>`;
    } else {
      $("update-msg").textContent = `当前已是最新版本 v${r.current_version}`;
    }
  };
  $("btn-auth-submit").onclick = async () => {
    state.token = $("auth-token-input").value.trim();
    localStorage.setItem("elara_token", state.token);
    $("auth-modal").classList.add("hidden");
    await bootstrap();
  };

  bootstrap().catch(() => {});
})();
