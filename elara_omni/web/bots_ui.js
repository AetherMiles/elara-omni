// ELARA Omni Conversational Guided Bot Studio & Multi-Bot Switcher
// Mirrors Screenshot 2 (Onboarding Card with floating Q-avatars) &
// Screenshot 3 (Conversational Step-1 / Step-2 Guided Bot Creation Wizard).
window.createBotsHub = function ({
  $, api, esc, state, toast, openDialog, setView, selectConversation, refreshConversations,
}) {
  const GOAL_OPTIONS = [
    { key: "work", num: 1, title: "工作上的事（代码、周报）", defaultName: "研发与周报 Bot", defaultAvatar: "builtin_architect" },
    { key: "radar", num: 2, title: "盯动态（项目、行情）", defaultName: "前沿情报 Bot", defaultAvatar: "builtin_elara" },
    { key: "daily", num: 3, title: "日常安排和提醒（日程、邮件）", defaultName: "日程管家 Bot", defaultAvatar: "builtin_muse" },
    { key: "chat", num: 4, title: "先随便聊聊", defaultName: "灵感随聊 Bot", defaultAvatar: "builtin_elara" },
  ];

  let wizardActive = false;
  let wizardStep = 1; // 1 = pick goal, 2 = name/avatar/engine
  let wizardDraft = {
    goal_category: "work",
    goal_label: "",
    custom_goal: "",
    name: "",
    avatar_id: "builtin_elara",
    icon_url: "/vendor/posters/elara_head.jpg?v=2",
    agent_id: "elara",
    workspace: "",
  };
  let searchQuery = "";
  let selectedBotId = "";

  function withToken(raw) {
    if (!state.token || !raw || !raw.startsWith("/api/")) return raw || "/vendor/posters/elara_head.jpg?v=2";
    return `${raw}${raw.includes("?") ? "&" : "?"}token=${encodeURIComponent(state.token)}`;
  }

  function getAvatars() {
    const list = state.boot?.avatars || [];
    if (list.length) return list;
    return [
      { id: "builtin_elara", name: "艾拉拉", icon_url: "/vendor/posters/elara_head.jpg?v=2" },
      { id: "builtin_muse", name: "小慕", icon_url: "/vendor/posters/muse_head.jpg?v=2" },
      { id: "builtin_architect", name: "星穹", icon_url: "/vendor/posters/architect_head.jpg?v=2" },
    ];
  }

  function avatarIconFor(avId, fallback) {
    const av = getAvatars().find((a) => a.id === avId);
    return withToken(av?.icon_url || fallback || "/vendor/posters/elara_head.jpg?v=2");
  }

  function getBots() {
    return Array.isArray(state.boot?.bots) ? state.boot.bots : [];
  }

  function getReadyAgents() {
    const all = state.boot?.agents || [];
    const usable = all.filter((a) => a.builtin || (a.installed && a.auth?.authenticated));
    if (usable.length) return usable;
    return [{ id: "elara", name: "ELARA Omni", builtin: true, auth: { authenticated: true, label: "已就绪" } }];
  }

  function startWizard() {
    wizardActive = true;
    wizardStep = 1;
    selectedBotId = "";
    wizardDraft = {
      goal_category: "work",
      goal_label: "",
      custom_goal: "",
      name: "",
      avatar_id: "builtin_elara",
      icon_url: avatarIconFor("builtin_elara"),
      agent_id: state.selectedAgentId || "elara",
      workspace: state.boot?.settings?.default_workspace || "",
    };
    render();
  }

  function uniqueDefaultName(base) {
    const existing = new Set(getBots().map((b) => String(b.name || "").trim().toLowerCase()));
    if (!existing.has(base.trim().toLowerCase())) return base;
    for (let i = 2; i <= 99; i++) {
      const cand = `${base} ${i}`;
      if (!existing.has(cand.trim().toLowerCase())) return cand;
    }
    return `${base} ${Date.now().toString().slice(-3)}`;
  }

  function hasDuplicateBotName(nameStr) {
    const low = String(nameStr || "").trim().toLowerCase();
    if (!low) return false;
    return getBots().some((b) => String(b.name || "").trim().toLowerCase() === low);
  }

  let wsCheckTimer = null;
  let wsCheckSeq = 0;
  function updateBotNameCheck() {
    const msg = $("bot-wiz-name-msg");
    const inp = $("bot-wiz-name");
    if (!msg || !inp) return;
    const val = inp.value.trim();
    wizardDraft.name = val;
    if (!val) {
      msg.className = "bot-field-msg is-err";
      msg.textContent = "必填 · 请给这位 Bot 起一个名字";
    } else if (hasDuplicateBotName(val)) {
      msg.className = "bot-field-msg is-warn";
      msg.textContent = `⚠ 已有同名 Bot「${val}」，建议修改名称避免在侧栏混淆`;
    } else {
      msg.className = "bot-field-msg is-ok";
      msg.textContent = "✓ 名称可用（未与现有 Bot 重名）";
    }
  }

  function scheduleWsValidityCheck(rawPath) {
    const msg = $("bot-wiz-ws-msg");
    const sumWs = $("bot-wiz-summary-ws");
    const trimmed = String(rawPath || "").trim();
    wizardDraft.workspace = trimmed;
    if (sumWs) sumWs.textContent = trimmed || "本机默认工作区";
    if (!msg) return;
    clearTimeout(wsCheckTimer);
    if (!trimmed) {
      const defWs = state.boot?.settings?.default_workspace || "本机默认目录";
      msg.className = "bot-field-msg is-ok";
      msg.textContent = `ℹ 留空将自动使用默认工作区（${defWs}）`;
      return;
    }
    msg.className = "bot-field-msg";
    msg.textContent = "正在校验目录有效性…";
    const seq = ++wsCheckSeq;
    wsCheckTimer = setTimeout(async () => {
      try {
        const res = await api("/api/files?" + new URLSearchParams({ path: trimmed }));
        if (seq !== wsCheckSeq) return;
        if (res && !res.error && res.kind === "dir") {
          msg.className = "bot-field-msg is-ok";
          msg.textContent = `✓ 目录存在且可访问（${res.path || trimmed}）`;
        } else {
          msg.className = "bot-field-msg is-err";
          msg.textContent = `⚠ ${res?.error || "目录不存在或不是文件夹"}，请重新输入或点右侧「选择目录」`;
        }
      } catch {
        if (seq !== wsCheckSeq) return;
        msg.className = "bot-field-msg is-warn";
        msg.textContent = "⚠ 暂时无法校验目录，请确认路径正确";
      }
    }, 260);
  }

  function chooseGoal(key, customText = "") {
    const opt = GOAL_OPTIONS.find((o) => o.key === key) || GOAL_OPTIONS[3];
    wizardDraft.goal_category = customText ? "custom" : opt.key;
    wizardDraft.custom_goal = customText.trim();
    wizardDraft.goal_label = customText.trim() || opt.title;
    const baseName = customText.trim()
      ? `${customText.trim().slice(0, 10)} Bot`
      : opt.defaultName;
    wizardDraft.name = uniqueDefaultName(baseName);
    wizardDraft.avatar_id = opt.defaultAvatar;
    wizardDraft.icon_url = avatarIconFor(opt.defaultAvatar);
    wizardStep = 2;
    render();
    setTimeout(() => $("bot-wiz-name")?.focus(), 40);
  }

  async function submitWizard() {
    const btn = $("btn-bot-wiz-create");
    if (btn) { btn.disabled = true; btn.textContent = "创建中…"; }
    try {
      const nameVal = ($("bot-wiz-name")?.value || wizardDraft.name || "").trim();
      const wsVal = ($("bot-wiz-ws")?.value || wizardDraft.workspace || "").trim();
      const res = await api("/api/bots", {
        method: "POST",
        body: JSON.stringify({
          name: nameVal,
          goal_category: wizardDraft.goal_category,
          custom_goal: wizardDraft.custom_goal,
          avatar_id: wizardDraft.avatar_id,
          icon_url: wizardDraft.icon_url,
          agent_id: wizardDraft.agent_id,
          workspace: wsVal,
        }),
      });
      if (!res?.ok || !res.bot) {
        toast(res?.error || "创建 Bot 失败", "err");
        return;
      }
      state.boot.bots = res.bots || [res.bot, ...getBots()];
      wizardActive = false;
      selectedBotId = res.bot.id;
      renderSidebarBots();
      await refreshConversations?.();
      toast(`✨ 已创建专属 Bot「${res.bot.name}」`, "ok");
      if (res.bot.conv_id) {
        state.selectedAgentId = res.bot.agent_id || "elara";
        setView("chat");
        await selectConversation(res.bot.conv_id);
      } else {
        render();
      }
    } finally {
      if (btn) { btn.disabled = false; btn.textContent = "✨ 创建并立即对话"; }
    }
  }

  async function openBotChat(bot) {
    if (!bot) return;
    selectedBotId = bot.id;
    state.selectedAgentId = bot.agent_id || "elara";
    if (bot.conv_id) {
      setView("chat");
      await selectConversation(bot.conv_id);
      return;
    }
    const created = await api("/api/conversations", {
      method: "POST",
      body: JSON.stringify({
        title: bot.name,
        agent_id: bot.agent_id || "elara",
        workspace: bot.workspace || "",
      }),
    });
    if (created?.conversation?.id) {
      await api(`/api/bots/${encodeURIComponent(bot.id)}`, {
        method: "POST",
        body: JSON.stringify({ conv_id: created.conversation.id }),
      });
      bot.conv_id = created.conversation.id;
      setView("chat");
      await selectConversation(bot.conv_id);
    }
  }

  async function deleteBot(bot) {
    const ok = await openDialog({
      title: "删除 Bot",
      body: `确定删除「${bot.name}」？（已产生的历史对话记录仍会保留在对话列表中）`,
      confirmText: "删除",
      danger: true,
    });
    if (!ok) return;
    const r = await api(`/api/bots/${encodeURIComponent(bot.id)}`, { method: "DELETE" });
    if (r?.bots) state.boot.bots = r.bots;
    if (selectedBotId === bot.id) selectedBotId = "";
    renderSidebarBots();
    render();
    toast(`已删除 Bot「${bot.name}」`);
  }

  function renderSidebarBots() {
    const strip = $("sb-bots-strip");
    if (!strip) return;
    const bots = getBots();
    if (!bots.length) {
      strip.innerHTML = `<div class="sb-bot-empty-hint">暂无 Bot，点右上 ＋ 创建</div>`;
      return;
    }
    strip.innerHTML = bots.slice(0, 8).map((b) => `
      <button type="button" class="sb-bot-row ${b.conv_id && b.conv_id === state.activeConvId ? "active" : ""}" data-sb-bot="${esc(b.id)}" title="${esc(b.name)} · ${esc(b.goal_summary || b.role || "")}">
        <img src="${esc(avatarIconFor(b.avatar_id, b.icon_url))}" alt="" />
        <span class="sb-bot-row-name">${esc(b.name)}</span>
        <span class="sb-bot-row-eng">${esc(b.agent_id || "elara")}</span>
      </button>
    `).join("");
    strip.querySelectorAll("[data-sb-bot]").forEach((btn) => {
      btn.onclick = () => {
        const b = getBots().find((x) => x.id === btn.dataset.sbBot);
        if (b) openBotChat(b);
      };
    });
  }

  function renderOnboardingCard(hasBots) {
    const avs = getAvatars();
    const orbIcons = [
      avatarIconFor(avs[1]?.id || "builtin_muse", "/vendor/posters/muse_head.jpg?v=2"),
      avatarIconFor(avs[0]?.id || "builtin_elara", "/vendor/posters/elara_head.jpg?v=2"),
      avatarIconFor(avs[2]?.id || "builtin_architect", "/vendor/posters/architect_head.jpg?v=2"),
    ];
    return `
      <div class="bot-onboard-wrap">
        <div class="bot-onboard-card">
          ${hasBots ? '<button type="button" id="btn-bot-ob-close" class="bot-ob-x" title="收起">✕</button>' : ""}
          <div class="bot-orb-stage" aria-hidden="true">
            <span class="bot-orb sm ghost-l"><img src="${esc(orbIcons[2])}" alt="" /></span>
            <span class="bot-orb md"><img src="${esc(orbIcons[0])}" alt="" /></span>
            <span class="bot-orb lg"><img src="${esc(orbIcons[1])}" alt="" /></span>
            <span class="bot-orb md"><img src="${esc(orbIcons[2])}" alt="" /></span>
            <span class="bot-orb sm ghost-r"><img src="${esc(orbIcons[0])}" alt="" /></span>
          </div>
          <h2 class="bot-ob-title">把不同的工作，交给不同的 Bot</h2>
          <ul class="bot-ob-list">
            <li>
              <svg viewBox="0 0 24 24"><polygon points="13 2 3 14 12 14 11 22 21 10 12 10 13 2"/></svg>
              <span>代你执行并跟进任务，让你专注关键决策</span>
            </li>
            <li>
              <svg viewBox="0 0 24 24"><path d="M18 10h-1.26A8 8 0 1 0 9 20h9a5 5 0 0 0 0-10z"/></svg>
              <span>自带独立引擎与工作空间，随时跨端接续工作</span>
            </li>
            <li>
              <svg viewBox="0 0 24 24"><path d="M12 2l2.2 6.8L21 11l-6.8 2.2L12 20l-2.2-6.8L3 11l6.8-2.2z"/></svg>
              <span>跟进工作进展，发现待办并建议下一步</span>
            </li>
          </ul>
          <button type="button" id="btn-bot-create-cta" class="bot-ob-cta">${hasBots ? "创建新的 Bot" : "创建第一个 Bot"}</button>
        </div>
      </div>`;
  }

  function cancelWizard() {
    wizardActive = false;
    wizardStep = 1;
    render();
    toast("已取消并丢弃草稿");
  }

  function renderWizardStage() {
    const nowTime = new Date().toTimeString().slice(0, 5);
    const avs = getAvatars();
    const agents = getReadyAgents();
    const selAgentObj = agents.find((a) => a.id === wizardDraft.agent_id) || agents[0];
    const permLbl = {
      confirm_writes: "工作区内修改（写前弹窗确认）",
      auto_safe: "工作区内安全自动（免逐次确认）",
      read_only: "仅只读（禁止文件写入）",
    }[state.boot?.settings?.permission_mode || "confirm_writes"] || "工作区内修改（写前弹窗确认）";
    const step2Html = wizardStep === 2 ? `
      <div class="bot-wiz-user-reply">
        <div class="bot-wiz-user-bubble">${esc(wizardDraft.goal_label)}</div>
      </div>
      <div class="bot-wiz-bubble">很好！给这位新 Bot 起个名字，选一个 Q 版形象和已登录的驱动引擎即可开聊。</div>
      <div class="bot-wiz-card is-step2">
        <div class="bot-wiz-card-h">步骤 2/2 · 定制你的专属 Bot</div>
        <div class="bot-wiz-field">
          <label>Bot 名称</label>
          <input id="bot-wiz-name" class="clean-input" value="${esc(wizardDraft.name)}" maxlength="40" placeholder="例如：研发周报 Bot" />
          <div id="bot-wiz-name-msg" class="bot-field-msg"></div>
        </div>
        <div class="bot-wiz-field">
          <label>选择 Q 版形象</label>
          <div class="bot-wiz-av-row">
            ${avs.map((a) => {
              const ico = withToken(a.icon_url || "/vendor/posters/elara_head.jpg?v=2");
              const sel = a.id === wizardDraft.avatar_id;
              return `<button type="button" class="bot-wiz-av-btn ${sel ? "active" : ""}" data-wiz-av="${esc(a.id)}" data-wiz-ico="${esc(ico)}">
                <img src="${esc(ico)}" alt="${esc(a.name)}" /><span>${esc(a.name)}</span>
              </button>`;
            }).join("")}
          </div>
        </div>
        <div class="bot-wiz-field">
          <label>驱动引擎（仅列本机已认证可用）</label>
          <div class="bot-wiz-eng-row">
            ${agents.map((a) => `
              <button type="button" class="bot-wiz-eng-btn ${a.id === wizardDraft.agent_id ? "active" : ""}" data-wiz-eng="${esc(a.id)}">
                <span class="live-dot"></span>${esc(a.name)}
              </button>`).join("")}
          </div>
        </div>
        <div class="bot-wiz-field">
          <label>专属工作区路径（选填，支持选择并自动校验目录）</label>
          <div class="bot-ws-row">
            <input id="bot-wiz-ws" class="clean-input" value="${esc(wizardDraft.workspace)}" placeholder="留空使用默认工作区" />
            <button type="button" id="btn-bot-wiz-browse" class="act-pill soft" style="height:36px;white-space:nowrap;">📁 选择目录</button>
          </div>
          <div id="bot-wiz-ws-msg" class="bot-field-msg"></div>
        </div>
        <div class="bot-wiz-summary">
          <b>创建前配置与权限摘要：</b>将创建一个独立对话 Bot（驱动：<b>${esc(selAgentObj?.name || wizardDraft.agent_id)}</b>${selAgentObj?.selected_model ? ` · 模型 <code>${esc(selAgentObj.selected_model)}</code>` : ""}），默认工作区：<b id="bot-wiz-summary-ws">${esc(wizardDraft.workspace || "本机默认工作区")}</b>，继承权限：<b>${esc(permLbl)}</b>。取消不会保留任何草稿或空白对话。
        </div>
        <div class="bot-wiz-foot-acts">
          <div style="display:flex;gap:6px;">
            <button type="button" id="btn-bot-wiz-back" class="act-pill neutral">← 返回上一步</button>
            <button type="button" id="btn-bot-wiz-cancel2" class="act-pill neutral">取消草稿</button>
          </div>
          <button type="button" id="btn-bot-wiz-create" class="bot-ob-cta sm">✨ 确认创建并对话</button>
        </div>
      </div>` : "";

    return `
      <div class="bot-wiz-stage">
        <div class="bot-wiz-stepper">
          <div class="bot-wiz-steps-track">
            <span class="${wizardStep === 1 ? "is-cur" : "is-done"}">${wizardStep > 1 ? "✓" : "1."} 选择目标</span>
            <span>→</span>
            <span class="${wizardStep === 2 ? "is-cur" : ""}">2. 配置形象、引擎与权限</span>
          </div>
          <button type="button" id="btn-bot-wiz-cancel" class="act-pill neutral" style="height:28px;font-size:12px;">取消 / 删除草稿</button>
        </div>
        <div class="bot-wiz-header">
          <img src="${esc(wizardDraft.icon_url)}" class="bot-wiz-av-lg" alt="Bot" />
          <div class="bot-wiz-title">${esc(wizardDraft.name || "新建专属 Bot")}</div>
          <div class="bot-wiz-time">步骤 ${wizardStep} / 2 · ${esc(nowTime)}</div>
        </div>
        <div class="bot-wiz-thread">
          <div class="bot-wiz-bubble">Hi！告诉我你想完成什么，我们从第一步开始。</div>
          <div class="bot-wiz-card ${wizardStep > 1 ? "is-done" : ""}">
            <div class="bot-wiz-card-h">步骤 1/2 · 你最想先让我帮你做什么？</div>
            <div class="bot-wiz-opts">
              ${GOAL_OPTIONS.map((o) => `
                <button type="button" class="bot-wiz-opt ${wizardDraft.goal_category === o.key && wizardStep > 1 ? "selected" : ""}" data-wiz-goal="${o.key}">
                  <span class="bot-wiz-num">${o.num}</span>
                  <span class="bot-wiz-opt-txt">${esc(o.title)}</span>
                  <span class="bot-wiz-ret">↵</span>
                </button>`).join("")}
            </div>
            <div class="bot-wiz-custom-row">
              <span class="bot-wiz-edit-ico">✎</span>
              <input id="bot-wiz-custom-in" class="bot-wiz-custom-in" placeholder="输入其他答案，回车进入下一步…" value="${esc(wizardDraft.custom_goal)}" />
              <button type="button" id="btn-bot-wiz-skip" class="bot-wiz-skip-btn">跳过</button>
            </div>
          </div>
          ${step2Html}
        </div>
      </div>`;
  }

  function render() {
    const listEl = $("bots-left-list");
    const stageEl = $("bots-main-stage");
    if (!listEl || !stageEl) return;

    const allBots = getBots();
    $("bots-search-wrap")?.classList.toggle("hidden", allBots.length < 4);
    const q = searchQuery.trim().toLowerCase();
    const filtered = q
      ? allBots.filter((b) => (b.name + " " + (b.goal_summary || "") + " " + (b.role || "")).toLowerCase().includes(q))
      : allBots;

    let pillsHtml = "";
    if (wizardActive) {
      pillsHtml += `
        <span class="bot-pill-tab active is-draft">
          <img src="${esc(wizardDraft.icon_url)}" alt="" />
          <span>草稿 · ${esc(wizardDraft.name || `步骤 ${wizardStep}/2`)}</span>
          <button type="button" class="bot-pill-del" id="btn-bot-draft-drop" title="放弃并删除草稿">✕</button>
        </span>`;
    }
    if (filtered.length) {
      pillsHtml += filtered.map((b) => `
        <span class="bot-pill-tab ${!wizardActive && b.id === selectedBotId ? "active" : ""}" data-bot-item="${esc(b.id)}" title="${esc(b.goal_summary || b.role || b.agent_id)}">
          <img src="${esc(avatarIconFor(b.avatar_id, b.icon_url))}" alt="" />
          <span>${esc(b.name)}</span>
          <button type="button" class="bot-pill-del" data-bot-del="${esc(b.id)}" title="删除 Bot">✕</button>
        </span>`).join("");
    } else if (!wizardActive) {
      pillsHtml = '<div class="bots-empty-note"><span class="bots-note-title">专属 Bot</span><span class="bots-note-sub"> · 定制独立角色与驱动引擎</span></div>';
    }
    listEl.innerHTML = pillsHtml;

    listEl.querySelectorAll("[data-bot-item]").forEach((el) => {
      el.onclick = (ev) => {
        if (ev.target.closest("[data-bot-del]")) return;
        const b = allBots.find((x) => x.id === el.dataset.botItem);
        if (b) openBotChat(b);
      };
    });
    listEl.querySelectorAll("[data-bot-del]").forEach((btn) => {
      btn.onclick = (ev) => {
        ev.stopPropagation();
        const b = allBots.find((x) => x.id === btn.dataset.botDel);
        if (b) deleteBot(b);
      };
    });

    if (wizardActive) {
      stageEl.innerHTML = renderWizardStage();
      stageEl.querySelectorAll("[data-wiz-goal]").forEach((b) => {
        b.onclick = () => chooseGoal(b.dataset.wizGoal);
      });
      const cin = $("bot-wiz-custom-in");
      if (cin) {
        cin.onkeydown = (e) => {
          if (e.key === "Enter" && cin.value.trim()) {
            e.preventDefault();
            chooseGoal("custom", cin.value.trim());
          }
        };
      }
      if ($("btn-bot-wiz-skip")) $("btn-bot-wiz-skip").onclick = () => chooseGoal("chat");
      stageEl.querySelectorAll("[data-wiz-av]").forEach((b) => {
        b.onclick = () => {
          wizardDraft.avatar_id = b.dataset.wizAv;
          wizardDraft.icon_url = b.dataset.wizIco;
          render();
        };
      });
      stageEl.querySelectorAll("[data-wiz-eng]").forEach((b) => {
        b.onclick = () => {
          wizardDraft.agent_id = b.dataset.wizEng;
          render();
        };
      });
      if ($("btn-bot-draft-drop")) $("btn-bot-draft-drop").onclick = cancelWizard;
      if ($("btn-bot-wiz-cancel")) $("btn-bot-wiz-cancel").onclick = cancelWizard;
      if ($("btn-bot-wiz-cancel2")) $("btn-bot-wiz-cancel2").onclick = cancelWizard;
      if ($("btn-bot-wiz-back")) $("btn-bot-wiz-back").onclick = () => { wizardStep = 1; render(); };
      if ($("btn-bot-wiz-create")) $("btn-bot-wiz-create").onclick = submitWizard;
      if ($("bot-wiz-name")) {
        $("bot-wiz-name").oninput = updateBotNameCheck;
        updateBotNameCheck();
      }
      if ($("bot-wiz-ws")) {
        $("bot-wiz-ws").oninput = (e) => scheduleWsValidityCheck(e.target.value);
        scheduleWsValidityCheck($("bot-wiz-ws").value);
      }
      if ($("btn-bot-wiz-browse")) {
        $("btn-bot-wiz-browse").onclick = () => {
          const cur = ($("bot-wiz-ws")?.value || "").trim();
          if (typeof window.__elaraOpenFolderPicker === "function") {
            window.__elaraOpenFolderPicker(cur, (pickedPath) => {
              if ($("bot-wiz-ws")) $("bot-wiz-ws").value = pickedPath;
              scheduleWsValidityCheck(pickedPath);
            });
          } else {
            toast("请手动输入目录路径");
          }
        };
      }
    } else {
      stageEl.innerHTML = renderOnboardingCard(allBots.length > 0);
      if ($("btn-bot-create-cta")) $("btn-bot-create-cta").onclick = startWizard;
      if ($("btn-bot-ob-close")) $("btn-bot-ob-close").onclick = () => {
        if (allBots[0]) openBotChat(allBots[0]);
      };
    }
  }

  $("btn-bots-plus")?.addEventListener("click", startWizard);
  $("bots-search-in")?.addEventListener("input", (e) => {
    searchQuery = e.target.value || "";
    render();
  });

  return {
    show() {
      renderSidebarBots();
      render();
    },
    startWizard,
    renderSidebarBots,
  };
};
