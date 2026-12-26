// Dot/Muse Personal Companion + Things 3 / Super Productivity Chinese NLP Smart Planner
// + Native Android Home-Screen Widget Sync (`window.ElaraWidget`)
window.createCompanionPlanner = function ({ $, api, esc, state, toast, openDialog, saveSetting, sendPrompt, setView }) {
  let activeTab = "planner"; // "planner" | "goals" | "ideas" | "companion"
  let parsedDraft = null;
  let suppressDate = false;
  let suppressBucket = false;

  const WEEKDAYS = ["周日", "周一", "周二", "周三", "周四", "周五", "周六"];
  const GOAL_AREAS = [
    { id: "health", icon: "❤️", name: "健康与作息", hint: "运动、睡眠、饮食与精力管理" },
    { id: "career", icon: "💼", name: "学业与事业", hint: "课程、项目交付与核心技能突破" },
    { id: "focus", icon: "⚡", name: "效率与习惯", hint: "专注时间块、每日收尾与复盘" },
    { id: "creative", icon: "🎨", name: "兴趣与创作", hint: "漫剧、开源作品、阅读与写作" },
    { id: "finance", icon: "💰", name: "财务与储蓄", hint: "预算、账单与长期理财目标" },
    { id: "social", icon: "🤝", name: "人际与陪伴", hint: "家人朋友联系与重要纪念日" },
  ];
  const NAME_PRESETS = ["艾拉拉", "小慕", "Dot", "Phoenix", "Arlo"];

  const pad2 = (n) => String(n).padStart(2, "0");
  const fmtYmd = (d) => `${d.getFullYear()}-${pad2(d.getMonth() + 1)}-${pad2(d.getDate())}`;

  // ── Real-Time Chinese + English Natural-Language Date/Time Parser (<1ms offline!) ──
  function parseNaturalTask(rawInput) {
    const raw = String(rawInput || "");
    if (!raw.trim()) return null;
    const now = new Date();
    let targetDate = null;
    let dateWord = "";
    let hour = null;
    let minute = 0;
    let bucket = "inbox";
    let bucketLabel = "";
    let priority = "normal";
    const tags = [];
    const spans = [];

    const mark = (match) => {
      if (match && typeof match.index === "number") {
        spans.push([match.index, match.index + match[0].length]);
      }
    };

    // 1) Relative time: "30分钟后" / "2小时后"
    const relMin = raw.match(/(\d+)\s*分钟后/);
    const relHr = raw.match(/(\d+)\s*小时后/);
    if (relMin) {
      const d = new Date(now.getTime() + Number(relMin[1]) * 60000);
      targetDate = d;
      hour = d.getHours();
      minute = d.getMinutes();
      dateWord = fmtYmd(d) === fmtYmd(now) ? "今天" : "明天";
      mark(relMin);
    } else if (relHr) {
      const d = new Date(now.getTime() + Number(relHr[1]) * 3600000);
      targetDate = d;
      hour = d.getHours();
      minute = d.getMinutes();
      dateWord = fmtYmd(d) === fmtYmd(now) ? "今天" : "明天";
      mark(relHr);
    }

    // 2) Date expressions
    const absMd = raw.match(/(\d{1,2})\s*月\s*(\d{1,2})\s*[日号]/);
    const relDay = raw.match(/(今天|今日|今晚|明晚|明天|明日|后天|大后天)/);
    const wdMatch = raw.match(/(下周|本周|这周)?(周|星期)([一二三四五六日天])/);
    if (!targetDate && absMd) {
      const d = new Date(now.getFullYear(), Number(absMd[1]) - 1, Number(absMd[2]));
      if (d < new Date(now.getFullYear(), now.getMonth(), now.getDate())) d.setFullYear(d.getFullYear() + 1);
      targetDate = d;
      dateWord = `${d.getMonth() + 1}月${d.getDate()}日`;
      mark(absMd);
    }
    if (relDay) {
      const w = relDay[1];
      const offset = w === "后天" ? 2 : w === "大后天" ? 3 : (w === "明天" || w === "明日" || w === "明晚") ? 1 : 0;
      if (!targetDate) {
        targetDate = new Date(now.getFullYear(), now.getMonth(), now.getDate() + offset);
      }
      dateWord = offset === 0 ? "今天" : offset === 1 ? "明天" : w;
      if (w === "今晚") { bucket = "evening"; bucketLabel = "今晚"; }
      if (w === "明晚") { bucket = "upcoming"; bucketLabel = "明晚"; }
      mark(relDay);
    } else if (!targetDate && wdMatch) {
      const map = { 一: 1, 二: 2, 三: 3, 四: 4, 五: 5, 六: 6, 日: 0, 天: 0 };
      const want = map[wdMatch[3]];
      const cur = now.getDay();
      let diff = (want - cur + 7) % 7;
      if (wdMatch[1] === "下周" || diff === 0) diff += 7;
      targetDate = new Date(now.getFullYear(), now.getMonth(), now.getDate() + diff);
      dateWord = `${wdMatch[1] || ""}${wdMatch[2]}${wdMatch[3]}`;
      mark(wdMatch);
    }

    // 3) Period & explicit time (supports both ":" and Chinese fullwidth "："!)
    const periodRe = /(凌晨|早上|早晨|上午|中午|下午|傍晚|晚上|今晚|明晚)/g;
    let periodHint = "";
    let pm;
    while ((pm = periodRe.exec(raw)) !== null) {
      periodHint = pm[1];
      mark(pm);
    }

    const colonTime = raw.match(/(?:凌晨|早上|上午|中午|下午|傍晚|晚上|今晚)?\s*(\d{1,2})\s*[:：]\s*(\d{2})/);
    const cnTime = raw.match(/(凌晨|早上|上午|中午|下午|傍晚|晚上|今晚)?\s*(\d{1,2})\s*点\s*(半|\d{1,2}\s*分?)?/);
    if (hour === null && colonTime) {
      let h = Number(colonTime[1]);
      const m = Number(colonTime[2]);
      if (h >= 0 && h <= 23 && m >= 0 && m <= 59) {
        if ((periodHint === "下午" || periodHint === "晚上" || periodHint === "今晚") && h >= 1 && h <= 11) h += 12;
        hour = h; minute = m;
        mark(colonTime);
      }
    } else if (hour === null && cnTime) {
      let h = Number(cnTime[2]);
      let m = 0;
      if (cnTime[3] === "半") m = 30;
      else if (cnTime[3]) m = parseInt(cnTime[3], 10) || 0;
      const p = cnTime[1] || periodHint;
      if ((p === "下午" || p === "晚上" || p === "今晚" || p === "明晚") && h >= 1 && h <= 11) h += 12;
      if (h >= 0 && h <= 23 && m >= 0 && m <= 59) {
        hour = h; minute = m;
        mark(cnTime);
      }
    }

    // 4) Tags & Priority
    const tagRe = /#([\u4e00-\u9fffA-Za-z0-9_-]{1,16})/g;
    let tm;
    while ((tm = tagRe.exec(raw)) !== null) { tags.push(tm[1]); mark(tm); }
    const priRe = /!(高|紧急|重要|high)/i;
    const priM = raw.match(priRe);
    if (priM) { priority = "high"; mark(priM); }

    // 5) Derive bucket & display chips (Exact Screenshot 6 style!)
    const todayStr = fmtYmd(now);
    if (hour !== null && !targetDate) {
      targetDate = new Date(now.getFullYear(), now.getMonth(), now.getDate());
      dateWord = "今天";
    }
    if (!targetDate && (periodHint === "晚上" || periodHint === "今晚" || periodHint === "傍晚")) {
      targetDate = new Date(now.getFullYear(), now.getMonth(), now.getDate());
      dateWord = "今天";
    }
    const dueDate = targetDate ? fmtYmd(targetDate) : "";
    const dueTime = hour !== null ? `${pad2(hour)}:${pad2(minute)}` : "";

    if (dueDate === todayStr) {
      if ((hour !== null && hour >= 18) || periodHint === "晚上" || periodHint === "今晚" || periodHint === "傍晚") {
        bucket = "evening"; bucketLabel = "今晚";
      } else {
        bucket = "today"; bucketLabel = "今天";
      }
    } else if (dueDate) {
      bucket = "upcoming";
      bucketLabel = dateWord || dueDate.slice(5);
    }

    let dateChip = "";
    if (targetDate) {
      const md = `${targetDate.getMonth() + 1}月${targetDate.getDate()}日${WEEKDAYS[targetDate.getDay()]}`;
      const prefix = dueDate === todayStr ? "今天" : (dateWord || "");
      dateChip = dueTime
        ? `${prefix ? `${prefix} ` : ""}${dueTime} · ${md}`
        : `${prefix ? `${prefix} · ` : ""}${md}`;
    }

    // Remove matched date/time phrases cleanly to build cleanTitle
    spans.sort((a, b) => a[0] - b[0]);
    const merged = [];
    for (const sp of spans) {
      if (!merged.length || sp[0] > merged[merged.length - 1][1]) merged.push([...sp]);
      else merged[merged.length - 1][1] = Math.max(merged[merged.length - 1][1], sp[1]);
    }
    let cleaned = "";
    let cur = 0;
    for (const [s, e] of merged) {
      cleaned += raw.slice(cur, s);
      cur = e;
    }
    cleaned += raw.slice(cur);
    cleaned = cleaned
      .replace(/^[\s,，、。;；:：]+/, "")
      .replace(/([,，])\s*([,，])/g, "$1")
      .replace(/\s{2,}/g, " ")
      .trim();
    if (!cleaned) cleaned = raw.trim();

    return {
      raw: raw.trim(),
      cleanTitle: cleaned,
      dueDate, dueTime, dateChip,
      bucket, bucketLabel,
      priority, tags,
    };
  }

  function decodePlan(p) {
    let meta = {};
    try {
      const raw = String(p.notes || "").trim();
      if (raw.startsWith("{")) meta = JSON.parse(raw);
      else if (raw) meta = { note: raw };
    } catch {}
    return {
      id: p.id,
      title: String(p.title || ""),
      status: p.status === "done" ? "done" : "todo",
      kind: meta.kind || "task", // "task" | "goal" | "idea"
      bucket: meta.bucket || (meta.due_date ? "today" : "inbox"),
      due_date: meta.due_date || "",
      due_time: meta.due_time || "",
      date_label: meta.date_label || "",
      priority: meta.priority || "normal",
      tags: Array.isArray(meta.tags) ? meta.tags : [],
      area: meta.area || "focus",
      progress: Number(meta.progress || 0),
      note: meta.note || "",
      rawMeta: meta,
    };
  }

  // ── Sync Today/Tonight Tasks to Native Android Home-Screen Desktop Widget & Lock-Screen Reminders! ──
  function syncPlanReminderNative(it) {
    if (!window.ElaraReminder?.scheduleReminderJson || !it?.id) return;
    if (it.status === "done" || it.kind !== "task" || !it.due_date || !it.due_time) {
      try {
        window.ElaraReminder.cancelReminder(`${it.id}_pre`);
        window.ElaraReminder.cancelReminder(`${it.id}_due`);
      } catch {}
      return;
    }
    const [y, mo, d] = String(it.due_date).split("-").map(Number);
    const [hh, mm] = String(it.due_time).split(":").map(Number);
    if (!y || !mo || !d || Number.isNaN(hh) || Number.isNaN(mm)) return;
    const dueMs = new Date(y, mo - 1, d, hh, mm, 0, 0).getTime();
    const now = Date.now();
    try {
      if (dueMs - 600000 > now + 15000) {
        window.ElaraReminder.scheduleReminderJson(`${it.id}_pre`, dueMs - 600000, `⏰ 10分钟后 (${it.due_time})`, it.title);
      }
      if (dueMs > now + 15000) {
        window.ElaraReminder.scheduleReminderJson(`${it.id}_due`, dueMs, `✦ 规划提醒 (${it.due_time})`, it.title);
      }
    } catch {}
  }

  async function consumeWidgetToggles() {
    if (!window.ElaraWidget?.consumeToggledIdsJson) return false;
    let ids = [];
    try { ids = JSON.parse(window.ElaraWidget.consumeToggledIdsJson() || "[]"); } catch {}
    if (!Array.isArray(ids) || !ids.length) return false;
    let changed = false;
    for (const id of ids) {
      if (!id) continue;
      try {
        const r = await api("/api/plans/status", {
          method: "POST",
          body: JSON.stringify({ id: String(id), status: "done" }),
        });
        if (r && Array.isArray(r.plans)) { state.boot.plans = r.plans; changed = true; }
      } catch {}
    }
    if (changed) {
      renderAll();
      syncToAndroidWidget();
      toast(`已同步在桌面小组件完成的 ${ids.length} 项待办`, "ok");
    }
    return changed;
  }

  function syncToAndroidWidget() {
    const todayStr = fmtYmd(new Date());
    const all = (state.boot?.plans || []).map(decodePlan);
    for (const it of all) syncPlanReminderNative(it);
    if (!window.ElaraWidget?.syncTasksJson && !window.ElaraWidget?.syncTasksThemedJson) return;
    const activeTasks = all.filter((x) => x.kind === "task" && x.status !== "done");
    const prioritized = [
      ...activeTasks.filter((x) => x.bucket === "evening" || x.due_date === todayStr),
      ...activeTasks.filter((x) => x.bucket === "today" && x.due_date !== todayStr),
      ...activeTasks.filter((x) => x.bucket === "inbox" || x.bucket === "upcoming"),
    ];
    const seen = new Set();
    const payload = [];
    for (const it of prioritized) {
      if (seen.has(it.id)) continue;
      seen.add(it.id);
      payload.push({
        id: it.id,
        time: it.due_time || (it.bucket === "evening" ? "今晚" : (it.bucket === "today" ? "今天" : "")),
        title: it.title,
        bucket: it.bucket,
      });
      if (payload.length >= 6) break;
    }
    const cname = state.boot?.settings?.companion_name || "艾拉拉";
    const tonightCount = activeTasks.filter((x) => x.bucket === "evening").length;
    const head = tonightCount > 0 ? `✦ ${cname} · 今晚 ${tonightCount} 项` : `✦ ${cname} · 今日规划`;
    const isDark = (state.boot?.settings?.theme || "mist_blue") === "midnight";
    try {
      if (window.ElaraWidget.syncTasksThemedJson) {
        window.ElaraWidget.syncTasksThemedJson(JSON.stringify(payload), head, isDark);
      } else {
        window.ElaraWidget.syncTasksJson(JSON.stringify(payload), head);
      }
    } catch {}
  }

  async function quickAddFromText(rawText) {
    const clean = String(rawText || "").replace(/[#*`>]/g, " ").replace(/\s+/g, " ").trim().slice(0, 140);
    if (!clean) return null;
    const p = parseNaturalTask(clean);
    const meta = {
      kind: "task",
      bucket: p?.bucket || "today",
      due_date: p?.dueDate || fmtYmd(new Date()),
      due_time: p?.dueTime || "",
      date_label: p?.dateChip || "",
      priority: p?.priority || "normal",
      tags: p?.tags || [],
    };
    const r = await api("/api/plans", {
      method: "POST",
      body: JSON.stringify({ title: p?.cleanTitle || clean, notes: JSON.stringify(meta) }),
    });
    if (r && Array.isArray(r.plans)) state.boot.plans = r.plans;
    window.__elaraPlaySound?.("check");
    renderAll();
    syncToAndroidWidget();
    toast(meta.due_time ? `已导入规划（${meta.due_time}）并开启提醒` : "已导入今日规划", "ok");
    return p;
  }

  function renderPreviewChips() {
    const box = $("pln-nlp-preview");
    if (!box) return;
    if (!parsedDraft) { box.classList.add("hidden"); box.innerHTML = ""; return; }
    const chips = [];
    if (parsedDraft.dateChip && !suppressDate) {
      chips.push(`<span class="pln-chip purple">${esc(parsedDraft.dateChip)} <button type="button" data-rm-date="1">×</button></span>`);
    }
    if (parsedDraft.bucketLabel && !suppressBucket) {
      const ico = parsedDraft.bucket === "evening" ? "🌙 " : (parsedDraft.bucket === "today" ? "☀ " : "📆 ");
      chips.push(`<span class="pln-chip indigo">${ico}${esc(parsedDraft.bucketLabel)} <button type="button" data-rm-bucket="1">×</button></span>`);
    }
    for (const tg of parsedDraft.tags) {
      chips.push(`<span class="pln-chip slate">#${esc(tg)}</span>`);
    }
    if (parsedDraft.priority === "high") {
      chips.push('<span class="pln-chip warn">! 重要</span>');
    }
    if (!chips.length) { box.classList.add("hidden"); box.innerHTML = ""; return; }
    box.classList.remove("hidden");
    box.innerHTML = `${chips.join("")}<span class="pln-arrow">→ ${esc(parsedDraft.cleanTitle)}</span>`;
    box.querySelector("[data-rm-date]")?.addEventListener("click", () => { suppressDate = true; renderPreviewChips(); });
    box.querySelector("[data-rm-bucket]")?.addEventListener("click", () => { suppressBucket = true; renderPreviewChips(); });
  }

  async function submitNaturalTask() {
    const inp = $("pln-quick-input");
    const raw = (inp?.value || "").trim();
    if (!raw) return;
    const p = parsedDraft || parseNaturalTask(raw);
    const meta = {
      kind: "task",
      bucket: suppressBucket ? "inbox" : (p.bucket || "inbox"),
      due_date: suppressDate ? "" : (p.dueDate || ""),
      due_time: suppressDate ? "" : (p.dueTime || ""),
      date_label: suppressDate ? "" : (p.dateChip || ""),
      priority: p.priority || "normal",
      tags: p.tags || [],
    };
    const title = (!suppressDate && !suppressBucket) ? p.cleanTitle : raw;
    inp.value = "";
    parsedDraft = null; suppressDate = false; suppressBucket = false;
    renderPreviewChips();
    const r = await api("/api/plans", {
      method: "POST",
      body: JSON.stringify({ title, notes: JSON.stringify(meta) }),
    });
    state.boot.plans = r.plans || [];
    window.__elaraPlaySound?.("check");
    renderAll();
    syncToAndroidWidget();
    toast(meta.due_time ? `已加入规划（${meta.due_time}）并同步桌面小组件` : "已加入规划收件箱", "ok");
  }

  function renderTaskRow(it) {
    const done = it.status === "done";
    const timeTag = it.due_time
      ? `<span class="pln-time">${esc(it.due_time)}</span>`
      : (it.date_label ? `<span class="pln-time muted">${esc(it.date_label.split("·")[0].trim())}</span>` : "");
    const alarmBtn = (!done && it.due_time && window.ElaraDevice?.setAlarmJson)
      ? `<button type="button" class="pln-mini-btn" data-pln-alarm="${esc(it.id)}" title="设手机系统闹钟">⏰</button>`
      : "";
    return `
      <div class="pln-row ${done ? "done" : ""}">
        <button type="button" class="pln-check ${done ? "checked" : ""}" data-pln-toggle="${esc(it.id)}" data-pln-st="${done ? "todo" : "done"}" aria-label="完成"></button>
        ${timeTag}
        <div class="pln-row-main">
          <div class="pln-row-title">${esc(it.title)}</div>
          ${it.tags.length ? `<div class="pln-row-tags">${it.tags.map((t) => `#${esc(t)}`).join(" ")}</div>` : ""}
        </div>
        <div class="pln-row-acts">
          ${alarmBtn}
          <button type="button" class="pln-mini-btn" data-pln-ask="${esc(it.id)}" title="交给助手执行">✦</button>
          <button type="button" class="pln-mini-btn del" data-pln-del="${esc(it.id)}" title="删除">✕</button>
        </div>
      </div>`;
  }

  function renderPlannerTab(items) {
    const tasks = items.filter((x) => x.kind === "task");
    const todayStr = fmtYmd(new Date());
    const inbox = tasks.filter((x) => x.status !== "done" && x.bucket === "inbox");
    const today = tasks.filter((x) => x.status !== "done" && x.bucket === "today");
    const evening = tasks.filter((x) => x.status !== "done" && x.bucket === "evening");
    const upcoming = tasks.filter((x) => x.status !== "done" && x.bucket === "upcoming");
    const done = tasks.filter((x) => x.status === "done").slice(0, 12);

    const sortByTime = (a, b) => (a.due_time || "99:99").localeCompare(b.due_time || "99:99");
    today.sort(sortByTime); evening.sort(sortByTime); upcoming.sort((a, b) => (a.due_date || "9").localeCompare(b.due_date || "9"));

    if ($("pln-inbox-count")) $("pln-inbox-count").textContent = `${inbox.length} 项待整理`;
    const sections = [];
    if (inbox.length) {
      sections.push(`<div class="pln-sec"><div class="pln-sec-head"><span>📥 收件箱</span><b>${inbox.length}</b></div>${inbox.map(renderTaskRow).join("")}</div>`);
    }
    if (today.length) {
      sections.push(`<div class="pln-sec"><div class="pln-sec-head"><span>☀ 今天 · ${todayStr.slice(5)}</span><b>${today.length}</b></div>${today.map(renderTaskRow).join("")}</div>`);
    }
    if (evening.length) {
      sections.push(`<div class="pln-sec"><div class="pln-sec-head"><span>🌙 今晚</span><b>${evening.length}</b></div>${evening.map(renderTaskRow).join("")}</div>`);
    }
    if (upcoming.length) {
      sections.push(`<div class="pln-sec"><div class="pln-sec-head"><span>📆 即将到来</span><b>${upcoming.length}</b></div>${upcoming.map(renderTaskRow).join("")}</div>`);
    }
    if (!sections.length) {
      sections.push('<div class="pln-empty">在上方输入框直接用自然语言记一件事，例如：「今天晚上18:40张老师上课记得带笔和纸」或「明天上午9点半开项目复盘会」。</div>');
    }
    if (done.length) {
      sections.push(`<details class="pln-done-det"><summary>✓ 已完成 · ${done.length}</summary>${done.map(renderTaskRow).join("")}</details>`);
    }
    const listEl = $("pln-sections");
    if (!listEl) return;
    listEl.innerHTML = sections.join("");

    listEl.querySelectorAll("[data-pln-toggle]").forEach((b) => {
      b.onclick = async () => {
        const r = await api("/api/plans/status", {
          method: "POST",
          body: JSON.stringify({ id: b.dataset.plnToggle, status: b.dataset.plnSt }),
        });
        state.boot.plans = r.plans || [];
        window.__elaraPlaySound?.("check");
        renderAll();
        syncToAndroidWidget();
      };
    });
    listEl.querySelectorAll("[data-pln-alarm]").forEach((b) => {
      b.onclick = () => {
        const it = tasks.find((x) => x.id === b.dataset.plnAlarm);
        if (!it || !it.due_time) return;
        const [hh, mm] = it.due_time.split(":").map(Number);
        try {
          const res = JSON.parse(window.ElaraDevice.setAlarmJson(hh, mm, it.title.slice(0, 40)));
          toast(res.message || `已设闹钟 ${it.due_time}`, res.ok ? "ok" : "err");
        } catch { toast("设置闹钟失败", "err"); }
      };
    });
    listEl.querySelectorAll("[data-pln-ask]").forEach((b) => {
      b.onclick = () => {
        const it = tasks.find((x) => x.id === b.dataset.plnAsk);
        if (!it) return;
        setView("chat");
        sendPrompt(`帮我处理并规划这项任务：${it.title}${it.due_time ? `（时间 ${it.due_date || "今天"} ${it.due_time}）` : ""}`);
      };
    });
    listEl.querySelectorAll("[data-pln-del]").forEach((b) => {
      b.onclick = async () => {
        const r = await api(`/api/plans/${b.dataset.plnDel}`, { method: "DELETE" });
        state.boot.plans = r.plans || [];
        renderAll();
        syncToAndroidWidget();
      };
    });
  }

  function renderGoalsTab(items) {
    const goals = items.filter((x) => x.kind === "goal");
    const box = $("cmp-goals-list");
    if (!box) return;
    const areaMap = Object.fromEntries(GOAL_AREAS.map((a) => [a.id, a]));
    box.innerHTML = goals.length
      ? goals.map((g) => {
          const ar = areaMap[g.area] || GOAL_AREAS[2];
          return `
            <div class="group-card pad cmp-goal-card">
              <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;margin-bottom:6px;">
                <div class="row-title">${ar.icon} ${esc(g.title)}</div>
                <span class="tag-pill active">${g.progress}%</span>
              </div>
              <div class="ctx-track" style="margin-bottom:10px;"><div class="ctx-fill" style="width:${Math.max(4, Math.min(100, g.progress))}%;"></div></div>
              <div style="display:flex;gap:6px;flex-wrap:wrap;">
                <button type="button" class="act-pill soft" style="height:28px;font-size:12px;" data-goal-step="${esc(g.id)}">＋ 推进 20%</button>
                <button type="button" class="act-pill primary" style="height:28px;font-size:12px;" data-goal-break="${esc(g.id)}">✨ AI 拆解今日行动</button>
                <button type="button" class="act-pill neutral" style="height:28px;font-size:12px;" data-goal-del="${esc(g.id)}">删除</button>
              </div>
            </div>`;
        }).join("")
      : '<div class="pln-empty">尚未创建长期目标。点下方任意生活领域卡片，像 Muse 一样开启专属目标追踪。</div>';

    box.querySelectorAll("[data-goal-step]").forEach((b) => {
      b.onclick = async () => {
        const g = goals.find((x) => x.id === b.dataset.goalStep);
        if (!g) return;
        const nextP = Math.min(100, (g.progress || 0) + 20);
        const nextMeta = Object.assign({}, g.rawMeta, { kind: "goal", area: g.area, progress: nextP });
        const r = await api("/api/plans/update", {
          method: "POST",
          body: JSON.stringify({ id: g.id, status: nextP >= 100 ? "done" : "todo", notes: JSON.stringify(nextMeta) }),
        });
        state.boot.plans = r.plans || [];
        window.__elaraPlaySound?.("check");
        renderAll();
      };
    });
    box.querySelectorAll("[data-goal-break]").forEach((b) => {
      b.onclick = () => {
        const g = goals.find((x) => x.id === b.dataset.goalBreak);
        if (!g) return;
        setView("chat");
        sendPrompt(`请像 Muse 个人成长教练一样，帮我把目标「${g.title}」（当前进度 ${g.progress}%）拆解成今天和本周可立即执行的 3 个小步骤。`);
      };
    });
    box.querySelectorAll("[data-goal-del]").forEach((b) => {
      b.onclick = async () => {
        const r = await api(`/api/plans/${b.dataset.goalDel}`, { method: "DELETE" });
        state.boot.plans = r.plans || [];
        renderAll();
      };
    });

    const tmplBox = $("cmp-goal-areas");
    if (tmplBox && !tmplBox.childElementCount) {
      tmplBox.innerHTML = GOAL_AREAS.map((a) => `
        <button type="button" class="cmp-area-card" data-new-area="${a.id}">
          <span class="cmp-area-ico">${a.icon}</span>
          <div class="row-body"><div class="row-title">${esc(a.name)}</div><div class="row-sub">${esc(a.hint)}</div></div>
          <span class="chev">＋</span>
        </button>`).join("");
      tmplBox.querySelectorAll("[data-new-area]").forEach((b) => {
        b.onclick = async () => {
          const ar = areaMap[b.dataset.newArea] || GOAL_AREAS[2];
          const title = await openDialog({
            title: `新建「${ar.name}」目标`,
            body: "写下你想达成的一件具体事，伴侣会陪你拆解并持续追踪：",
            input: true, placeholder: `例如：${ar.hint}`, confirmText: "创建目标",
          });
          if (!title) return;
          const r = await api("/api/plans", {
            method: "POST",
            body: JSON.stringify({ title, notes: JSON.stringify({ kind: "goal", area: ar.id, progress: 0 }) }),
          });
          state.boot.plans = r.plans || [];
          window.__elaraPlaySound?.("check");
          renderAll();
          toast(`已开启目标「${title}」`, "ok");
        };
      });
    }
  }

  function renderIdeasTab(items) {
    const ideas = items.filter((x) => x.kind === "idea");
    const box = $("cmp-ideas-list");
    if (!box) return;
    box.innerHTML = ideas.length
      ? ideas.map((id) => `
          <div class="group-card pad" style="margin-bottom:8px;">
            <div style="font-size:14.5px;line-height:1.55;margin-bottom:8px;">💡 ${esc(id.title)}</div>
            <div style="display:flex;gap:6px;flex-wrap:wrap;">
              <button type="button" class="act-pill soft" style="height:27px;font-size:12px;" data-idea-task="${esc(id.id)}">转为今日规划</button>
              <button type="button" class="act-pill primary" style="height:27px;font-size:12px;" data-idea-chat="${esc(id.id)}">和伴侣聊聊</button>
              <button type="button" class="act-pill neutral" style="height:27px;font-size:12px;" data-idea-del="${esc(id.id)}">删</button>
            </div>
          </div>`).join("")
      : '<div class="pln-empty">随时记下灵感火花、书影摘录或想做的项目，后续可一键转为规划或发给伴侣深入延展。</div>';
    box.querySelectorAll("[data-idea-task]").forEach((b) => {
      b.onclick = async () => {
        const it = ideas.find((x) => x.id === b.dataset.ideaTask);
        if (!it) return;
        const r = await api("/api/plans/update", {
          method: "POST",
          body: JSON.stringify({ id: it.id, notes: JSON.stringify({ kind: "task", bucket: "today", due_date: fmtYmd(new Date()) }) }),
        });
        state.boot.plans = r.plans || [];
        renderAll(); syncToAndroidWidget();
        toast("已转为今日规划任务", "ok");
      };
    });
    box.querySelectorAll("[data-idea-chat]").forEach((b) => {
      b.onclick = () => {
        const it = ideas.find((x) => x.id === b.dataset.ideaChat);
        if (!it) return;
        setView("chat");
        sendPrompt(`我刚记下一个点子，帮我一起发散完善一下并给出可行思路：${it.title}`);
      };
    });
    box.querySelectorAll("[data-idea-del]").forEach((b) => {
      b.onclick = async () => {
        const r = await api(`/api/plans/${b.dataset.ideaDel}`, { method: "DELETE" });
        state.boot.plans = r.plans || [];
        renderAll();
      };
    });
  }

  function renderCompanionTab(items) {
    const s = state.boot?.settings || {};
    const cname = s.companion_name || "艾拉拉";
    const ucall = s.user_callname || "";
    const style = s.companion_style || "dot_warm";
    if ($("cmp-greet-title")) {
      $("cmp-greet-title").textContent = `嗨${ucall ? ` ${ucall}` : ""}，我是你的个人智能体「${cname}」`;
    }
    const pendingToday = items.filter((x) => x.kind === "task" && x.status !== "done" && (x.bucket === "today" || x.bucket === "evening"));
    const nextItem = pendingToday.find((x) => x.due_time) || pendingToday[0];
    if ($("cmp-proactive-msg")) {
      $("cmp-proactive-msg").textContent = nextItem
        ? `你今天还有 ${pendingToday.length} 项待办，接下来最重要的是：${nextItem.due_time ? `${nextItem.due_time} ` : ""}${nextItem.title}。需要我帮你安排节奏或设提醒吗？`
        : "你今天的日程很清爽！可以聊聊新点子、设定一个新目标，或让我帮你调研今天的前沿动态。";
    }
    const nameRow = $("cmp-name-pills");
    if (nameRow) {
      nameRow.innerHTML = NAME_PRESETS.map((nm) =>
        `<button type="button" class="eng-pill ${nm === cname ? "active" : ""}" data-pick-cname="${esc(nm)}">${esc(nm)}</button>`
      ).join("") + '<button type="button" class="eng-pill" data-pick-cname="__custom__">自定义名字…</button>';
      nameRow.querySelectorAll("[data-pick-cname]").forEach((b) => {
        b.onclick = async () => {
          let chosen = b.dataset.pickCname;
          if (chosen === "__custom__") {
            chosen = await openDialog({ title: "给你的个人智能体取名", input: true, defaultValue: cname, placeholder: "例如：小慕 / Dot / 艾拉拉", confirmText: "确定" });
            if (!chosen) return;
          }
          await saveSetting({ companion_name: chosen });
          renderAll(); syncToAndroidWidget();
          toast(`太好了，以后就叫我「${chosen}」啦！`, "ok");
        };
      });
    }
    if ($("cmp-user-call")) $("cmp-user-call").value = ucall;
    if ($("cmp-style-sel")) $("cmp-style-sel").value = style;
  }

  function renderAll() {
    const items = (state.boot?.plans || []).map(decodePlan);
    renderPlannerTab(items);
    renderGoalsTab(items);
    renderIdeasTab(items);
    renderCompanionTab(items);
  }

  function switchTab(tab) {
    activeTab = tab;
    document.querySelectorAll("#cmp-tab-bar [data-cmp-tab]").forEach((b) => {
      b.classList.toggle("active", b.dataset.cmpTab === tab);
    });
    for (const t of ["planner", "goals", "ideas", "companion"]) {
      $(`cmp-pane-${t}`)?.classList.toggle("hidden", t !== tab);
    }
    renderAll();
  }

  // Bind UI events once
  document.querySelectorAll("#cmp-tab-bar [data-cmp-tab]").forEach((b) => {
    b.onclick = () => switchTab(b.dataset.cmpTab);
  });
  $("pln-quick-input")?.addEventListener("input", (e) => {
    const v = e.target.value;
    suppressDate = false; suppressBucket = false;
    parsedDraft = parseNaturalTask(v);
    renderPreviewChips();
  });
  $("pln-quick-input")?.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); submitNaturalTask(); }
  });
  $("btn-pln-add")?.addEventListener("click", submitNaturalTask);

  $("btn-pln-pin-widget")?.addEventListener("click", () => {
    syncToAndroidWidget();
    if (window.ElaraWidget?.requestPinWidget) {
      const ok = window.ElaraWidget.requestPinWidget();
      toast(ok ? "请在系统弹窗中确认添加到手机桌面！" : "请在手机桌面双指捏合 → 添加小组件 → 搜索「ELARA 今日规划」", "ok");
    } else {
      toast("在手机安装 ELARA Omni APK 后，长按桌面添加「ELARA 今日规划」小组件即可实时显示！", "info");
    }
  });

  $("btn-pln-shutdown")?.addEventListener("click", async () => {
    const items = (state.boot?.plans || []).map(decodePlan);
    const doneN = items.filter((x) => x.kind === "task" && x.status === "done").length;
    const leftN = items.filter((x) => x.kind === "task" && x.status !== "done" && (x.bucket === "today" || x.bucket === "evening")).length;
    const refl = await openDialog({
      title: "🌙 每日收尾复盘",
      body: `今日已完成 ${doneN} 项任务，剩余 ${leftN} 项将自动顺延到明天。写一句今日小结（选填，自动沉淀到长期记忆）：`,
      input: true, placeholder: "例如：完成了核心迭代，明天上午优先复习现代分析技术", confirmText: "完成每日收尾",
    });
    if (refl === null) return;
    const r = await api("/api/plans/shutdown", {
      method: "POST",
      body: JSON.stringify({ reflection: refl, roll_unfinished: true }),
    });
    state.boot.plans = r.plans || [];
    window.__elaraPlaySound?.("send");
    renderAll(); syncToAndroidWidget();
    toast(`🌙 每日收尾完成${r.rolled ? `，已将 ${r.rolled} 项未完成顺延至明天` : ""}`, "ok");
  });

  $("btn-idea-add")?.addEventListener("click", async () => {
    const inp = $("cmp-idea-input");
    const txt = (inp?.value || "").trim();
    if (!txt) return;
    inp.value = "";
    const r = await api("/api/plans", {
      method: "POST",
      body: JSON.stringify({ title: txt, notes: JSON.stringify({ kind: "idea" }) }),
    });
    state.boot.plans = r.plans || [];
    window.__elaraPlaySound?.("check");
    renderAll();
    toast("已记录点子火花", "ok");
  });
  $("cmp-idea-input")?.addEventListener("keydown", (e) => {
    if (e.key === "Enter") { e.preventDefault(); $("btn-idea-add")?.click(); }
  });

  $("btn-cmp-save-persona")?.addEventListener("click", async () => {
    await saveSetting({
      user_callname: ($("cmp-user-call")?.value || "").trim(),
      companion_style: $("cmp-style-sel")?.value || "dot_warm",
    });
    renderAll();
    toast("伴侣个性设置已保存，将自动融入后续所有对话", "ok");
  });
  $("btn-cmp-proactive-go")?.addEventListener("click", () => {
    const cname = state.boot?.settings?.companion_name || "艾拉拉";
    setView("chat");
    sendPrompt(`嗨 ${cname}，结合我当前的今日/今晚规划和目标，帮我梳理接下来最高效的时间节奏，并提醒我需要注意的事项。`);
  });

  return {
    show() { consumeWidgetToggles(); renderAll(); syncToAndroidWidget(); },
    syncWidget: syncToAndroidWidget,
    consumeWidgetToggles,
    quickAddFromText,
    parseNaturalTask,
  };
};
