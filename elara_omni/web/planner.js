// High-Craft Companion & Smart Planner (Things 3 + Super Productivity + Open-Sunsama + Zero Calendar + Vikunja + Muse)
// + Native Android Home-Screen Widget Sync (`window.ElaraWidget`) & Lock-Screen Reminders (`window.ElaraReminder`)
window.createCompanionPlanner = function ({ $, api, esc, state, toast, openDialog, saveSetting, sendPrompt, setView }) {
  let activeTab = "planner";
  let selectedDay = ""; // "" means All / Smart Buckets; "YYYY-MM-DD" filters that day's focus
  let parsedDraft = null;
  let suppressDate = false;
  let suppressBucket = false;
  let editingTaskId = "";
  let editingSubtasks = [];

  // Super Productivity Focus Pomodoro State
  let focusMins = 25;
  let focusRemainingSec = 25 * 60;
  let focusRunning = false;
  let focusTimer = null;
  let focusTaskId = "";
  let focusTaskTitle = "";
  let focusedMinutesToday = Number(localStorage.getItem(`elara_focus_${new Date().toISOString().slice(0, 10)}`) || 0);

  const WEEKDAYS = ["周日", "周一", "周二", "周三", "周四", "周五", "周六"];
  const REPEAT_LABELS = { none: "", daily: "每天", weekdays: "工作日", weekly: "每周" };
  const GOAL_AREAS = [
    { id: "health", cls: "ico-rose", svg: '<path d="M20.84 4.61a5.5 5.5 0 0 0-7.78 0L12 5.67l-1.06-1.06a5.5 5.5 0 0 0-7.78 7.78l1.06 1.06L12 21.23l7.78-7.78 1.06-1.06a5.5 5.5 0 0 0 0-7.78z"/>', name: "健康与作息", hint: "运动、睡眠、饮食与精力管理" },
    { id: "career", cls: "ico-blue", svg: '<rect x="2" y="7" width="20" height="14" rx="2"/><path d="M16 7V5a2 2 0 0 0-2-2h-4a2 2 0 0 0-2 2v2"/>', name: "学业与事业", hint: "课程、项目交付与核心技能突破" },
    { id: "focus", cls: "ico-indigo", svg: '<polygon points="13 2 3 14 12 14 11 22 21 10 12 10 13 2"/>', name: "效率与习惯", hint: "专注时间块、每日收尾与复盘" },
    { id: "creative", cls: "ico-purple", svg: '<path d="M12 19l7-7 3 3-7 7-3-3z"/><path d="M18 13l-1.5-7.5L2 2l3.5 14.5L13 18l5-5z"/>', name: "兴趣与创作", hint: "AI 漫剧、开源作品、阅读与写作" },
    { id: "finance", cls: "ico-green", svg: '<line x1="12" y1="1" x2="12" y2="23"/><path d="M17 5H9.5a3.5 3.5 0 0 0 0 7h5a3.5 3.5 0 0 1 0 7H6"/>', name: "财务与储蓄", hint: "预算、账单与长期理财目标" },
    { id: "social", cls: "ico-amber", svg: '<path d="M17 21v-2a4 4 0 0 0-4-4H5a4 4 0 0 0-4 4v2"/><circle cx="9" cy="7" r="4"/><path d="M23 21v-2a4 4 0 0 0-3-3.87"/>', name: "人际与陪伴", hint: "家人朋友联系与重要纪念日" },
  ];
  const NAME_PRESETS = ["艾拉拉", "小慕", "Dot", "Phoenix", "Arlo"];

  const pad2 = (n) => String(n).padStart(2, "0");
  const fmtYmd = (d) => `${d.getFullYear()}-${pad2(d.getMonth() + 1)}-${pad2(d.getDate())}`;

  // ── Real-Time Chinese + English Natural-Language Parser (<1ms offline!) ──
  // Supports: dates, full/halfwidth colons, relative times, durations (90分钟/1.5小时),
  // repeat rules (每天/工作日/每周), #tags, and !重要 priority.
  function parseNaturalTask(rawInput) {
    const raw = String(rawInput || "");
    if (!raw.trim()) return null;
    const now = new Date();
    let targetDate = null;
    let dateWord = "";
    let hour = null;
    let minute = 0;
    let durationMin = 45;
    let hasExplicitDur = false;
    let repeat = "none";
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

    // 0) Repeat rule: 每天 / 每日 / 每个工作日 / 工作日 / 每周[一..日]?
    const repDaily = raw.match(/(每天|每日)/);
    const repWork = raw.match(/(每个工作日|工作日)/);
    const repWeekly = raw.match(/(每周[一二三四五六日天]?|每星期[一二三四五六日天]?)/);
    if (repDaily) { repeat = "daily"; mark(repDaily); }
    else if (repWork) { repeat = "weekdays"; mark(repWork); }
    else if (repWeekly) { repeat = "weekly"; mark(repWeekly); }

    // 0.5) Duration: 预计90分钟 / 45分钟 / 1.5小时 / 2小时 (not followed by 后)
    const durMinM = raw.match(/(?:预计|时长|耗时|共)?\s*(\d{1,3})\s*分钟(?!后)/);
    const durHrM = raw.match(/(?:预计|时长|耗时|共)?\s*(\d(?:\.\d)?)\s*(?:个)?小时(?!后)/);
    if (durMinM && !raw.slice(Math.max(0, durMinM.index - 2), durMinM.index).includes("提前")) {
      durationMin = Math.max(10, Math.min(480, Number(durMinM[1])));
      hasExplicitDur = true;
      mark(durMinM);
    } else if (durHrM && !raw.slice(Math.max(0, durHrM.index - 2), durHrM.index).includes("提前")) {
      durationMin = Math.max(15, Math.min(480, Math.round(Number(durHrM[1]) * 60)));
      hasExplicitDur = true;
      mark(durHrM);
    }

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
      if (!targetDate) targetDate = new Date(now.getFullYear(), now.getMonth(), now.getDate() + offset);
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

    // 3) Period & explicit time (supports both ":" and Chinese fullwidth "：")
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
    const priM = raw.match(/!(高|紧急|重要|high)/i);
    if (priM) { priority = "high"; mark(priM); }

    // 5) Bucket & date chip derivation
    const todayStr = fmtYmd(now);
    if ((hour !== null || repeat !== "none" || periodHint === "晚上" || periodHint === "今晚" || periodHint === "傍晚") && !targetDate) {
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

    spans.sort((a, b) => a[0] - b[0]);
    const merged = [];
    for (const sp of spans) {
      if (!merged.length || sp[0] > merged[merged.length - 1][1]) merged.push([...sp]);
      else merged[merged.length - 1][1] = Math.max(merged[merged.length - 1][1], sp[1]);
    }
    let cleaned = "";
    let cur = 0;
    for (const [s, e] of merged) { cleaned += raw.slice(cur, s); cur = e; }
    cleaned += raw.slice(cur);
    cleaned = cleaned
      .replace(/^[\s,，、。;；:：·]+/, "")
      .replace(/[\s·]+$/, "")
      .replace(/([,，])\s*([,，])/g, "$1")
      .replace(/\s{2,}/g, " ")
      .trim();
    if (!cleaned) cleaned = raw.trim();

    return {
      raw: raw.trim(),
      cleanTitle: cleaned,
      dueDate, dueTime, dateChip,
      durationMin: hasExplicitDur ? durationMin : 45,
      hasExplicitDur,
      repeat,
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
      kind: meta.kind || "task",
      bucket: meta.bucket || (meta.due_date ? "today" : "inbox"),
      due_date: meta.due_date || "",
      due_time: meta.due_time || "",
      duration_min: Number(meta.duration_min || 45),
      repeat: meta.repeat || "none",
      date_label: meta.date_label || "",
      priority: meta.priority || "normal",
      tags: Array.isArray(meta.tags) ? meta.tags : [],
      subtasks: Array.isArray(meta.subtasks) ? meta.subtasks : [],
      area: meta.area || "focus",
      progress: Number(meta.progress || 0),
      note: meta.note || "",
      rawMeta: meta,
    };
  }

  function toMin(hhmm) {
    if (!hhmm || !hhmm.includes(":")) return -1;
    const [h, m] = hhmm.split(":").map(Number);
    return Number.isNaN(h) || Number.isNaN(m) ? -1 : h * 60 + m;
  }

  // Zero-Calendar Time Conflict Detector
  function detectConflicts(tasks) {
    const conflicts = new Set();
    const timed = tasks
      .filter((t) => t.status !== "done" && t.due_date && t.due_time)
      .map((t) => ({ id: t.id, d: t.due_date, s: toMin(t.due_time), e: toMin(t.due_time) + Math.max(15, t.duration_min || 45) }))
      .filter((x) => x.s >= 0);
    for (let i = 0; i < timed.length; i++) {
      for (let j = i + 1; j < timed.length; j++) {
        if (timed[i].d === timed[j].d && timed[i].s < timed[j].e && timed[j].s < timed[i].e) {
          conflicts.add(timed[i].id);
          conflicts.add(timed[j].id);
        }
      }
    }
    return conflicts;
  }

  function nextRepeatDate(ymd, rule) {
    const base = ymd ? new Date(`${ymd}T09:00:00`) : new Date();
    if (Number.isNaN(base.getTime())) return fmtYmd(new Date(Date.now() + 86400000));
    if (rule === "daily") { base.setDate(base.getDate() + 1); return fmtYmd(base); }
    if (rule === "weekly") { base.setDate(base.getDate() + 7); return fmtYmd(base); }
    if (rule === "weekdays") {
      base.setDate(base.getDate() + 1);
      while (base.getDay() === 0 || base.getDay() === 6) base.setDate(base.getDate() + 1);
      return fmtYmd(base);
    }
    return "";
  }

  // ── Native Lock-Screen Reminders & Interactive Android Home-Screen Widget ──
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
        window.ElaraReminder.scheduleReminderJson(`${it.id}_pre`, dueMs - 600000, `10分钟后 (${it.due_time})`, it.title);
      }
      if (dueMs > now + 15000) {
        window.ElaraReminder.scheduleReminderJson(`${it.id}_due`, dueMs, `规划提醒 (${it.due_time})`, it.title);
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
        const r = await api("/api/plans/status", { method: "POST", body: JSON.stringify({ id: String(id), status: "done" }) });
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

  // ── RFC 5545 .ics Standard Calendar Export (Works 100% offline!) ──
  function buildIcsCalendar(tasks) {
    const lines = [
      "BEGIN:VCALENDAR",
      "VERSION:2.0",
      "PRODID:-//ELARA Omni//Smart Planner//ZH",
      "CALSCALE:GREGORIAN",
    ];
    const nowStamp = new Date().toISOString().replace(/[-:]/g, "").slice(0, 15) + "Z";
    for (const t of tasks) {
      if (t.status === "done" || !t.due_date) continue;
      const ymd = t.due_date.replace(/-/g, "");
      const uidStr = `${t.id}@elara.omni`;
      lines.push("BEGIN:VEVENT", `UID:${uidStr}`, `DTSTAMP:${nowStamp}`);
      if (t.due_time) {
        const [hh, mm] = t.due_time.split(":").map(Number);
        const start = new Date(`${t.due_date}T${pad2(hh)}:${pad2(mm)}:00`);
        const end = new Date(start.getTime() + Math.max(15, t.duration_min || 45) * 60000);
        const fmtLocal = (d) => `${d.getFullYear()}${pad2(d.getMonth() + 1)}${pad2(d.getDate())}T${pad2(d.getHours())}${pad2(d.getMinutes())}00`;
        lines.push(`DTSTART:${fmtLocal(start)}`, `DTEND:${fmtLocal(end)}`);
      } else {
        lines.push(`DTSTART;VALUE=DATE:${ymd}`);
      }
      if (t.repeat === "daily") lines.push("RRULE:FREQ=DAILY");
      else if (t.repeat === "weekdays") lines.push("RRULE:FREQ=WEEKLY;BYDAY=MO,TU,WE,TH,FR");
      else if (t.repeat === "weekly") lines.push("RRULE:FREQ=WEEKLY");
      lines.push(`SUMMARY:${t.title.replace(/[\r\n,;]/g, " ")}`);
      if (t.note) lines.push(`DESCRIPTION:${t.note.replace(/[\r\n]/g, "\\n")}`);
      lines.push("BEGIN:VALARM", "TRIGGER:-PT10M", "ACTION:DISPLAY", `DESCRIPTION:${t.title.replace(/[\r\n]/g, " ")}`, "END:VALARM");
      lines.push("END:VEVENT");
    }
    lines.push("END:VCALENDAR");
    return lines.join("\r\n");
  }

  // ── Super Productivity Focus Pomodoro Timer ──
  function renderFocusClock() {
    const mm = Math.floor(focusRemainingSec / 60);
    const ss = focusRemainingSec % 60;
    if ($("pln-focus-clock")) $("pln-focus-clock").textContent = `${pad2(mm)}:${pad2(ss)}`;
    if ($("pln-focus-today")) $("pln-focus-today").textContent = `今日 ${focusedMinutesToday} 分钟`;
    if ($("pln-focus-task")) {
      $("pln-focus-task").textContent = focusTaskTitle
        ? `专注中：${focusTaskTitle}`
        : "未绑定任务 · 点任意任务右侧 ▶ 开始专注";
    }
    if ($("btn-focus-toggle")) $("btn-focus-toggle").textContent = focusRunning ? "暂停专注" : "开始专注";
    $("btn-focus-done")?.classList.toggle("hidden", !focusTaskId);
  }

  function startFocusForTask(task) {
    if (task) {
      focusTaskId = task.id;
      focusTaskTitle = task.title;
      focusMins = Math.min(60, Math.max(15, [15, 25, 45, 60].find((m) => m >= (task.duration_min || 25)) || 25));
      focusRemainingSec = focusMins * 60;
      document.querySelectorAll(".pln-dur-pill").forEach((b) => b.classList.toggle("active", Number(b.dataset.focusMin) === focusMins));
    }
    if (!focusRunning) toggleFocusTimer();
    renderFocusClock();
  }

  function toggleFocusTimer() {
    if (focusRunning) {
      focusRunning = false;
      clearInterval(focusTimer); focusTimer = null;
      renderFocusClock();
      return;
    }
    focusRunning = true;
    window.__elaraPlaySound?.("start");
    focusTimer = setInterval(() => {
      if (focusRemainingSec > 0) {
        focusRemainingSec -= 1;
        renderFocusClock();
      } else {
        clearInterval(focusTimer); focusTimer = null; focusRunning = false;
        focusedMinutesToday += focusMins;
        localStorage.setItem(`elara_focus_${fmtYmd(new Date())}`, String(focusedMinutesToday));
        window.__elaraPlaySound?.("send");
        toast(`完成 ${focusMins} 分钟深度专注！`, "ok");
        focusRemainingSec = focusMins * 60;
        renderFocusClock();
      }
    }, 1000);
    renderFocusClock();
  }

  // ── UI Rendering: Briefing, 7-Day Week Strip, Buckets, Timeline, Detail Drawer, Memory Cards ──
  function renderBriefAndHeader(tasks) {
    const now = new Date();
    const todayStr = fmtYmd(now);
    if ($("pln-date-sub")) {
      $("pln-date-sub").textContent = `${now.getMonth() + 1}月${now.getDate()}日 ${WEEKDAYS[now.getDay()]} · 自然语言排程 · 时间块 · 专注计时`;
    }
    const todayTasks = tasks.filter((t) => t.due_date === todayStr || t.bucket === "today" || t.bucket === "evening");
    const doneToday = todayTasks.filter((t) => t.status === "done").length;
    const pct = todayTasks.length ? Math.round((doneToday * 100) / todayTasks.length) : 0;
    const totalMins = todayTasks.filter((t) => t.status !== "done").reduce((a, t) => a + (t.duration_min || 45), 0);
    const hrs = Math.round((totalMins / 60) * 10) / 10;
    const s = state.boot?.settings || {};
    const cname = s.companion_name || "艾拉拉";
    const ucall = s.user_callname ? ` ${s.user_callname}` : "";
    const nextUp = todayTasks.filter((t) => t.status !== "done").sort((a, b) => (a.due_time || "99:99").localeCompare(b.due_time || "99:99"))[0];

    if ($("pln-brief-title")) $("pln-brief-title").textContent = `嗨${ucall}，${cname}已为你梳理今日节奏`;
    if ($("pln-brief-sub")) {
      $("pln-brief-sub").textContent = nextUp
        ? `今日共 ${todayTasks.length} 项（已完成 ${doneToday} 项）· 下一项：${nextUp.due_time ? `${nextUp.due_time} ` : ""}${nextUp.title}`
        : `今天日程很清爽，已专注 ${focusedMinutesToday} 分钟 · 可输入自然语言或点「AI 排今天」开启计划`;
    }
    if ($("pln-load-lbl")) $("pln-load-lbl").textContent = `已排 ${hrs}h / 8h · 专注 ${focusedMinutesToday}m`;
    if ($("pln-load-fill")) {
      $("pln-load-fill").style.width = `${Math.max(4, Math.min(100, (hrs / 8) * 100))}%`;
      $("pln-load-fill").classList.toggle("over", hrs > 8);
    }
    if ($("pln-ring-pct")) $("pln-ring-pct").textContent = `${pct}%`;
    if ($("pln-ring-arc")) $("pln-ring-arc").setAttribute("stroke-dashoffset", (113.1 * (1 - pct / 100)).toFixed(1));

    const dh = state.boot?.devhub;
    const dhPill = $("pln-devhub-pill");
    const dhCard = $("pln-devhub-card");
    if (dh?.available) {
      if (dhPill) {
        dhPill.textContent = `DevHub ${dh.active_projects || 0} 项目 · ${dh.pending_approvals || 0} 待审`;
        dhPill.classList.remove("hidden");
      }
      if (dhCard) {
        dhCard.classList.remove("hidden");
        dhCard.innerHTML = `
          <span><strong>Developer Hub 研发同步</strong>：进行中项目 ${dh.active_projects || 0} 个 · 待审 APR ${dh.pending_approvals || 0} 条 · 有效记忆 ${dh.active_memories || 0} 条</span>
          <a href="${esc((state.boot?.settings?.devhub_url || "http://127.0.0.1:8000").replace(/\/+$/, ""))}/ai/approvals/" target="_blank" rel="noopener" class="act-pill primary" style="height:28px;font-size:12px;text-decoration:none;">查看待审 ↗</a>`;
      }
    } else {
      dhPill?.classList.add("hidden");
      dhCard?.classList.add("hidden");
    }
  }

  function renderWeekStrip(tasks) {
    const strip = $("pln-week-strip");
    if (!strip) return;
    const now = new Date();
    const todayStr = fmtYmd(now);
    const pills = [];
    for (let off = 0; off < 7; off++) {
      const d = new Date(now.getFullYear(), now.getMonth(), now.getDate() + off);
      const ymd = fmtYmd(d);
      const count = tasks.filter((t) => t.status !== "done" && (t.due_date === ymd || (off === 0 && (t.bucket === "today" || t.bucket === "evening") && !t.due_date))).length;
      const isActive = selectedDay === ymd;
      const dots = Array.from({ length: Math.min(3, count) }).map(() => "<i></i>").join("");
      pills.push(`
        <button type="button" class="pln-day-pill ${off === 0 ? "today" : ""} ${isActive ? "active" : ""}" data-pick-day="${ymd}">
          <span class="pln-day-wd">${off === 0 ? "今天" : WEEKDAYS[d.getDay()]}</span>
          <span class="pln-day-num">${d.getDate()}</span>
          <span class="pln-day-dots">${dots}</span>
        </button>`);
    }
    strip.innerHTML = pills.join("");
    strip.querySelectorAll("[data-pick-day]").forEach((b) => {
      b.onclick = () => {
        selectedDay = selectedDay === b.dataset.pickDay ? "" : b.dataset.pickDay;
        renderAll();
      };
    });
  }

  function renderTimeline(tasks, conflicts) {
    const tl = $("pln-timeline");
    if (!tl) return;
    const targetDay = selectedDay || fmtYmd(new Date());
    const todayStr = fmtYmd(new Date());
    const nowHr = new Date().getHours();
    const dayTasks = tasks.filter((t) => t.status !== "done" && (t.due_date === targetDay || (targetDay === todayStr && !t.due_date && (t.bucket === "today" || t.bucket === "evening"))) && t.due_time);
    const hasConflict = dayTasks.some((t) => conflicts.has(t.id));
    $("pln-tl-conflict")?.classList.toggle("hidden", !hasConflict);
    if ($("pln-tl-title")) {
      $("pln-tl-title").innerHTML = `<svg class="pln-ico" viewBox="0 0 24 24"><path d="M12 6v6l4 2"/><circle cx="12" cy="12" r="10"/></svg>${targetDay === todayStr ? "今日时间轴" : `${targetDay.slice(5)} 时间轴`}`;
    }

    const rows = [];
    for (let hr = 7; hr <= 23; hr++) {
      const hrStr = `${pad2(hr)}:00`;
      const items = dayTasks.filter((t) => parseInt(t.due_time.split(":")[0], 10) === hr);
      const isNow = targetDay === todayStr && hr === nowHr;
      const blocks = items.map((it) => `
        <div class="pln-tl-block ${it.priority === "high" ? "high" : ""} ${conflicts.has(it.id) ? "conflict" : ""}" data-tl-edit="${esc(it.id)}">
          <span style="overflow:hidden;text-overflow:ellipsis;white-space:nowrap;">${esc(it.due_time)} ${esc(it.title)}</span>
          <small>${it.duration_min || 45}m</small>
        </div>`).join("");
      rows.push(`
        <div class="pln-tl-row ${isNow ? "now-hr" : ""}">
          <span class="pln-tl-hr">${hrStr}</span>
          <div class="pln-tl-slot" data-tl-add="${targetDay} ${hrStr}" title="点击在此时间段快速排程">${blocks}</div>
        </div>`);
    }
    tl.innerHTML = rows.join("");
    tl.querySelectorAll("[data-tl-edit]").forEach((el) => {
      el.onclick = (e) => {
        e.stopPropagation();
        const found = tasks.find((x) => x.id === el.dataset.tlEdit);
        if (found) openTaskDetail(found);
      };
    });
    tl.querySelectorAll("[data-tl-add]").forEach((el) => {
      el.onclick = () => {
        if (el.childElementCount) return;
        const [dStr, hStr] = el.dataset.tlAdd.split(" ");
        const prefix = dStr === todayStr ? `今天 ${hStr} ` : `${Number(dStr.slice(5, 7))}月${Number(dStr.slice(8, 10))}日 ${hStr} `;
        const inp = $("pln-quick-input");
        if (inp) {
          inp.value = prefix;
          inp.focus();
          parsedDraft = parseNaturalTask(prefix);
          renderPreviewChips();
        }
      };
    });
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
      chips.push(`<span class="pln-chip indigo">${esc(parsedDraft.bucketLabel)} <button type="button" data-rm-bucket="1">×</button></span>`);
    }
    if (parsedDraft.hasExplicitDur) {
      chips.push(`<span class="pln-chip green">${parsedDraft.durationMin} 分钟</span>`);
    }
    if (parsedDraft.repeat && parsedDraft.repeat !== "none") {
      chips.push(`<span class="pln-chip indigo">${REPEAT_LABELS[parsedDraft.repeat]}</span>`);
    }
    for (const tg of parsedDraft.tags) chips.push(`<span class="pln-chip slate">#${esc(tg)}</span>`);
    if (parsedDraft.priority === "high") chips.push('<span class="pln-chip warn">重要优先</span>');

    // Live pre-save duplicate & time-slot conflict detection against existing plans!
    const existing = (state.boot?.plans || []).map(decodePlan).filter((x) => x.kind === "task" && x.status !== "done");
    const normTitle = parsedDraft.cleanTitle.replace(/\s+/g, "").toLowerCase();
    const effDate = suppressDate ? "" : (parsedDraft.dueDate || selectedDay || "");
    const effTime = suppressDate ? "" : (parsedDraft.dueTime || "");
    const dupHit = normTitle.length >= 3 ? existing.find((t) => {
      const tn = t.title.replace(/\s+/g, "").toLowerCase();
      return tn === normTitle || (tn.length >= 4 && (tn.includes(normTitle) || normTitle.includes(tn)));
    }) : null;
    if (dupHit) {
      chips.push(`<span class="pln-warn-chip">⚠ 疑似重复：与「${esc(dupHit.title.slice(0, 14))}」相似</span>`);
    }
    if (effDate && effTime) {
      const s0 = toMin(effTime);
      const e0 = s0 + Math.max(15, parsedDraft.durationMin || 45);
      const confHit = existing.find((t) => {
        if (t.due_date !== effDate || !t.due_time) return false;
        const s1 = toMin(t.due_time);
        const e1 = s1 + Math.max(15, t.duration_min || 45);
        return s0 >= 0 && s1 >= 0 && s0 < e1 && s1 < e0;
      });
      if (confHit) {
        chips.push(`<span class="pln-warn-chip danger">⚠ 时间冲突：与 ${esc(confHit.due_time)}「${esc(confHit.title.slice(0, 12))}」重叠</span>`);
      }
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
      due_date: suppressDate ? "" : (p.dueDate || (selectedDay || "")),
      due_time: suppressDate ? "" : (p.dueTime || ""),
      duration_min: p.durationMin || 45,
      repeat: p.repeat || "none",
      date_label: suppressDate ? "" : (p.dateChip || ""),
      priority: p.priority || "normal",
      tags: p.tags || [],
      subtasks: [],
    };
    const title = (!suppressDate && !suppressBucket) ? p.cleanTitle : raw;
    inp.value = "";
    parsedDraft = null; suppressDate = false; suppressBucket = false;
    renderPreviewChips();
    const r = await api("/api/plans", { method: "POST", body: JSON.stringify({ title, notes: JSON.stringify(meta) }) });
    state.boot.plans = r.plans || [];
    window.__elaraPlaySound?.("check");
    renderAll();
    syncToAndroidWidget();
    toast(meta.due_time ? `已排入 ${meta.due_time}（${meta.duration_min}m）并同步提醒` : "已加入规划收件箱", "ok");
  }

  function renderTaskRow(it, conflicts) {
    const done = it.status === "done";
    const timeTag = it.due_time
      ? `<span class="pln-time">${esc(it.due_time)}</span>`
      : (it.date_label ? `<span class="pln-time muted">${esc(it.date_label.split("·")[0].trim())}</span>` : "");
    const metaPills = [];
    if (it.due_time && it.duration_min) metaPills.push(`<span class="pln-row-badge">${it.duration_min}m</span>`);
    if (it.repeat && it.repeat !== "none") metaPills.push(`<span class="pln-row-badge">${REPEAT_LABELS[it.repeat]}</span>`);
    if (conflicts.has(it.id)) metaPills.push('<span class="pln-row-badge conflict">时间冲突</span>');
    if (it.subtasks.length) {
      const sd = it.subtasks.filter((s) => s.done).length;
      metaPills.push(`<span class="pln-row-badge">子项 ${sd}/${it.subtasks.length}</span>`);
    }
    for (const t of it.tags) metaPills.push(`<span class="pln-row-badge tag">#${esc(t)}</span>`);
    const alarmBtn = (!done && it.due_time && window.ElaraDevice?.setAlarmJson)
      ? `<button type="button" class="pln-mini-btn" data-pln-alarm="${esc(it.id)}" title="设手机闹钟"><svg class="pln-ico" viewBox="0 0 24 24"><circle cx="12" cy="13" r="8"/><path d="M12 9v4l2 2M5 3L2 6M22 6l-3-3"/></svg></button>`
      : "";
    return `
      <div class="pln-row ${done ? "done" : ""}">
        <button type="button" class="pln-check ${it.priority === "high" ? "high" : ""} ${done ? "checked" : ""}" data-pln-toggle="${esc(it.id)}" data-pln-st="${done ? "todo" : "done"}" aria-label="完成"></button>
        <div class="pln-row-main" data-pln-edit="${esc(it.id)}">
          <div class="pln-row-top">${timeTag}<span class="pln-row-title">${esc(it.title)}</span></div>
          ${metaPills.length ? `<div class="pln-row-meta">${metaPills.join("")}</div>` : ""}
        </div>
        <div class="pln-row-acts">
          ${!done ? `<button type="button" class="pln-mini-btn" data-pln-focus="${esc(it.id)}" title="开始番茄专注"><svg class="pln-ico" viewBox="0 0 24 24"><polygon points="6 4 20 12 6 20 6 4"/></svg></button>` : ""}
          ${alarmBtn}
          <button type="button" class="pln-mini-btn" data-pln-ask="${esc(it.id)}" title="交给助手执行"><svg class="pln-ico" viewBox="0 0 24 24"><path d="M12 2l2.2 6.8L21 11l-6.8 2.2L12 20l-2.2-6.8L3 11l6.8-2.2z"/></svg></button>
          <button type="button" class="pln-mini-btn del" data-pln-del="${esc(it.id)}" title="删除"><svg class="pln-ico" viewBox="0 0 24 24"><path d="M18 6L6 18M6 6l12 12"/></svg></button>
        </div>
      </div>`;
  }

  function renderPlannerTab(items) {
    const tasks = items.filter((x) => x.kind === "task");
    const conflicts = detectConflicts(tasks);
    renderBriefAndHeader(tasks);
    renderWeekStrip(tasks);
    renderTimeline(tasks, conflicts);
    renderFocusClock();

    const todayStr = fmtYmd(new Date());
    const visible = selectedDay
      ? tasks.filter((x) => x.due_date === selectedDay || (selectedDay === todayStr && !x.due_date && (x.bucket === "today" || x.bucket === "evening")))
      : tasks;
    const inbox = visible.filter((x) => x.status !== "done" && x.bucket === "inbox");
    const today = visible.filter((x) => x.status !== "done" && x.bucket === "today");
    const evening = visible.filter((x) => x.status !== "done" && x.bucket === "evening");
    const upcoming = visible.filter((x) => x.status !== "done" && x.bucket === "upcoming");
    const done = visible.filter((x) => x.status === "done").slice(0, 12);

    const sortByTime = (a, b) => (a.due_time || "99:99").localeCompare(b.due_time || "99:99");
    today.sort(sortByTime); evening.sort(sortByTime); upcoming.sort((a, b) => (a.due_date || "9").localeCompare(b.due_date || "9"));

    if ($("pln-inbox-count")) {
      $("pln-inbox-count").textContent = selectedDay
        ? `筛选：${selectedDay}（再点日期取消）`
        : `${inbox.length} 项待整理 · ${today.length + evening.length} 项今日`;
    }
    const sections = [];
    const secHead = (svg, title, n) => `<div class="pln-sec-head"><span><svg class="pln-ico" viewBox="0 0 24 24">${svg}</svg>${title}</span><b>${n}</b></div>`;
    if (today.length) sections.push(`<div class="pln-sec">${secHead('<circle cx="12" cy="12" r="5"/><path d="M12 1v2M12 21v2M4.22 4.22l1.42 1.42M18.36 18.36l1.42 1.42M1 12h2M21 12h2"/>', `今天 · ${todayStr.slice(5)}`, today.length)}${today.map((x) => renderTaskRow(x, conflicts)).join("")}</div>`);
    if (evening.length) sections.push(`<div class="pln-sec">${secHead('<path d="M21 12.79A9 9 0 1 1 11.21 3 7 7 0 0 0 21 12.79z"/>', "今晚", evening.length)}${evening.map((x) => renderTaskRow(x, conflicts)).join("")}</div>`);
    if (inbox.length) sections.push(`<div class="pln-sec">${secHead('<polyline points="22 12 16 12 14 15 10 15 8 12 2 12"/><path d="M5.45 5.11L2 12v6a2 2 0 0 0 2 2h16a2 2 0 0 0 2-2v-6l-3.45-6.89A2 2 0 0 0 16.76 4H7.24a2 2 0 0 0-1.79 1.11z"/>', "收件箱", inbox.length)}${inbox.map((x) => renderTaskRow(x, conflicts)).join("")}</div>`);
    if (upcoming.length) sections.push(`<div class="pln-sec">${secHead('<rect x="3" y="4" width="18" height="18" rx="2"/><path d="M16 2v4M8 2v4M3 10h18"/>', "即将到来", upcoming.length)}${upcoming.map((x) => renderTaskRow(x, conflicts)).join("")}</div>`);
    if (!sections.length) {
      sections.push(`
        <div class="pln-empty-hero">
          <h4>${selectedDay ? `${selectedDay} 暂无日程` : "此刻日程清爽，随时开启新安排"}</h4>
          <p>在上方输入任意自然语言（支持时间、预计时长、重复周期与 #标签），或直接点击右侧时间轴空档快速排程。</p>
        </div>`);
    }
    if (done.length) {
      sections.push(`<details class="pln-done-det"><summary>已完成 · ${done.length}</summary>${done.map((x) => renderTaskRow(x, conflicts)).join("")}</details>`);
    }
    const listEl = $("pln-sections");
    if (!listEl) return;
    listEl.innerHTML = sections.join("");

    listEl.querySelectorAll("[data-pln-toggle]").forEach((b) => {
      b.onclick = async () => {
        const it = tasks.find((x) => x.id === b.dataset.plnToggle);
        const nextSt = b.dataset.plnSt;
        const r = await api("/api/plans/status", { method: "POST", body: JSON.stringify({ id: b.dataset.plnToggle, status: nextSt }) });
        state.boot.plans = r.plans || [];
        // Auto-spawn next occurrence for repeating habits/classes!
        if (nextSt === "done" && it && it.repeat && it.repeat !== "none") {
          const nd = nextRepeatDate(it.due_date || todayStr, it.repeat);
          if (nd) {
            const nextMeta = Object.assign({}, it.rawMeta, {
              kind: "task", bucket: nd === todayStr ? it.bucket : "upcoming",
              due_date: nd, due_time: it.due_time, duration_min: it.duration_min,
              repeat: it.repeat, priority: it.priority, tags: it.tags,
              subtasks: it.subtasks.map((s) => ({ text: s.text, done: false })),
            });
            const r2 = await api("/api/plans", { method: "POST", body: JSON.stringify({ title: it.title, notes: JSON.stringify(nextMeta) }) });
            state.boot.plans = r2.plans || state.boot.plans;
            toast(`已自动生成下一次重复日程（${nd}）`, "ok");
          }
        }
        window.__elaraPlaySound?.("check");
        renderAll();
        syncToAndroidWidget();
      };
    });
    listEl.querySelectorAll("[data-pln-edit]").forEach((el) => {
      el.onclick = () => {
        const it = tasks.find((x) => x.id === el.dataset.plnEdit);
        if (it) openTaskDetail(it);
      };
    });
    listEl.querySelectorAll("[data-pln-focus]").forEach((b) => {
      b.onclick = () => {
        const it = tasks.find((x) => x.id === b.dataset.plnFocus);
        if (it) startFocusForTask(it);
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
        sendPrompt(`帮我处理并细化这项任务：${it.title}${it.due_time ? `（时间 ${it.due_date || "今天"} ${it.due_time}，预计 ${it.duration_min} 分钟）` : ""}`);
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

  // ── Vikunja-Style Task Detail Edit Sheet ──
  function renderDetailSubtasks() {
    const box = $("pd-subtasks");
    if (!box) return;
    box.innerHTML = editingSubtasks.map((st, i) => `
      <div class="pd-sub-row ${st.done ? "done" : ""}">
        <input type="checkbox" ${st.done ? "checked" : ""} data-sub-chk="${i}" />
        <span>${esc(st.text)}</span>
        <button type="button" class="pln-mini-btn del" data-sub-rm="${i}">×</button>
      </div>`).join("");
    box.querySelectorAll("[data-sub-chk]").forEach((c) => {
      c.onchange = () => { editingSubtasks[Number(c.dataset.subChk)].done = c.checked; renderDetailSubtasks(); };
    });
    box.querySelectorAll("[data-sub-rm]").forEach((b) => {
      b.onclick = () => { editingSubtasks.splice(Number(b.dataset.subRm), 1); renderDetailSubtasks(); };
    });
  }

  function openTaskDetail(it) {
    editingTaskId = it.id;
    editingSubtasks = it.subtasks.map((s) => ({ text: String(s.text || ""), done: Boolean(s.done) }));
    if ($("pd-title")) $("pd-title").value = it.title;
    if ($("pd-date")) $("pd-date").value = it.due_date || fmtYmd(new Date());
    if ($("pd-time")) $("pd-time").value = it.due_time || "";
    if ($("pd-dur")) $("pd-dur").value = String(it.duration_min || 45);
    if ($("pd-repeat")) $("pd-repeat").value = it.repeat || "none";
    if ($("pd-pri")) $("pd-pri").value = it.priority || "normal";
    if ($("pd-note")) $("pd-note").value = it.note || "";
    renderDetailSubtasks();
    $("pln-detail-sheet")?.classList.remove("hidden");
  }

  $("btn-pd-close")?.addEventListener("click", () => $("pln-detail-sheet")?.classList.add("hidden"));
  $("pln-detail-sheet")?.addEventListener("click", (e) => {
    if (e.target === $("pln-detail-sheet")) $("pln-detail-sheet").classList.add("hidden");
  });
  const addSub = () => {
    const inp = $("pd-sub-input");
    const txt = (inp?.value || "").trim();
    if (!txt) return;
    inp.value = "";
    editingSubtasks.push({ text: txt, done: false });
    renderDetailSubtasks();
  };
  $("btn-pd-sub-add")?.addEventListener("click", addSub);
  $("pd-sub-input")?.addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); addSub(); } });

  $("btn-pd-focus")?.addEventListener("click", () => {
    const found = (state.boot?.plans || []).map(decodePlan).find((x) => x.id === editingTaskId);
    $("pln-detail-sheet")?.classList.add("hidden");
    if (found) startFocusForTask(found);
  });

  $("btn-pd-save")?.addEventListener("click", async () => {
    const all = (state.boot?.plans || []).map(decodePlan);
    const orig = all.find((x) => x.id === editingTaskId);
    if (!orig) return;
    const title = ($("pd-title")?.value || "").trim() || orig.title;
    const dueDate = $("pd-date")?.value || "";
    const dueTime = $("pd-time")?.value || "";
    const dur = Number($("pd-dur")?.value || 45);
    const rep = $("pd-repeat")?.value || "none";
    const pri = $("pd-pri")?.value || "normal";
    const note = ($("pd-note")?.value || "").trim();
    const todayStr = fmtYmd(new Date());
    let bucket = orig.bucket;
    if (dueDate === todayStr) bucket = dueTime && parseInt(dueTime.split(":")[0], 10) >= 18 ? "evening" : "today";
    else if (dueDate) bucket = "upcoming";
    const nextMeta = Object.assign({}, orig.rawMeta, {
      kind: "task", bucket, due_date: dueDate, due_time: dueTime,
      duration_min: dur, repeat: rep, priority: pri, note, subtasks: editingSubtasks,
    });
    const r = await api("/api/plans/update", {
      method: "POST",
      body: JSON.stringify({ id: orig.id, title, notes: JSON.stringify(nextMeta) }),
    });
    state.boot.plans = r.plans || [];
    $("pln-detail-sheet")?.classList.add("hidden");
    window.__elaraPlaySound?.("check");
    renderAll();
    syncToAndroidWidget();
    toast("任务详情已保存并同步日程", "ok");
  });

  // ── Goals, Ideas & Companion + Graphiti-Style Structured Memory Cards ──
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
                <div class="row-title"><span class="ico-badge ${ar.cls}" style="width:28px;height:28px;border-radius:9px;"><svg class="pln-ico" viewBox="0 0 24 24">${ar.svg}</svg></span>${esc(g.title)}</div>
                <span class="tag-pill active">${g.progress}%</span>
              </div>
              <div class="ctx-track" style="margin-bottom:8px;"><div class="ctx-fill" style="width:${Math.max(4, Math.min(100, g.progress))}%;"></div></div>
              ${(g.rawMeta?.deadline || g.rawMeta?.metric) ? `<div class="row-sub" style="margin-bottom:6px;line-height:1.5;">${g.rawMeta.deadline ? `截止：<b>${esc(g.rawMeta.deadline)}</b>` : ""}${g.rawMeta.deadline && g.rawMeta.metric ? " · " : ""}${g.rawMeta.metric ? `衡量：${esc(g.rawMeta.metric)}` : ""}</div>` : ""}
              ${Array.isArray(g.rawMeta?.milestones) && g.rawMeta.milestones.length ? `<div class="row-sub" style="margin-bottom:8px;line-height:1.55;">拆解：${g.rawMeta.milestones.slice(0, 4).map((m, mi) => `${mi + 1}. ${esc(m)}`).join(" ／ ")}</div>` : ""}
              <div style="display:flex;gap:6px;flex-wrap:wrap;">
                <button type="button" class="act-pill soft" style="height:28px;font-size:12px;" data-goal-step="${esc(g.id)}">＋ 推进 20%</button>
                <button type="button" class="act-pill primary" style="height:28px;font-size:12px;" data-goal-break="${esc(g.id)}">AI 拆解今日行动</button>
                <button type="button" class="act-pill neutral" style="height:28px;font-size:12px;" data-goal-del="${esc(g.id)}">删除</button>
              </div>
            </div>`;
        }).join("")
      : '<div class="pln-empty-hero"><h4>尚未开启长期目标</h4><p>点击下方任意生活领域卡片，设定你想持续推进的阶段目标。</p></div>';

    box.querySelectorAll("[data-goal-step]").forEach((b) => {
      b.onclick = async () => {
        const g = goals.find((x) => x.id === b.dataset.goalStep);
        if (!g) return;
        const nextP = Math.min(100, (g.progress || 0) + 20);
        const nextMeta = Object.assign({}, g.rawMeta, { kind: "goal", area: g.area, progress: nextP });
        const r = await api("/api/plans/update", { method: "POST", body: JSON.stringify({ id: g.id, status: nextP >= 100 ? "done" : "todo", notes: JSON.stringify(nextMeta) }) });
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
        sendPrompt(`请帮我把目标「${g.title}」（当前进度 ${g.progress}%）拆解成今天和本周可立即执行的 3 个小步骤，并直接调用 plan_add 工具帮我写入今日规划。`);
      };
    });
    box.querySelectorAll("[data-goal-del]").forEach((b) => {
      b.onclick = async () => {
        const r = await api(`/api/plans/${b.dataset.goalDel}`, { method: "DELETE" });
        state.boot.plans = r.plans || [];
        renderAll();
      };
    });

    const GOAL_TEMPLATES = {
      health: {
        milestones: ["确定每周运动/作息固定时段", "连续打卡 14 天并记录精力变化", "复盘调整强度形成稳定习惯"],
        metric: "每周达标 ≥ 4 天且平均睡眠 ≥ 7 小时",
      },
      career: {
        milestones: ["梳理目标交付清单与核心难点", "每周完成 1 个可验证里程碑并提交测试", "形成完整文档与作品集复盘"],
        metric: "核心交付全部通过验证并归档复盘",
      },
      focus: {
        milestones: ["每天早晨排定 3 件最重要时间块", "使用番茄专注完成核心深度工作", "每日晚间 5 分钟收尾复盘"],
        metric: "连续 21 天完成每日收尾与专注记录",
      },
      creative: {
        milestones: ["完成选题大纲与素材收集", "产出初稿/原型并做一轮打磨", "正式发布作品并沉淀可复用模板"],
        metric: "完成至少 1 份可公开展示的完整作品",
      },
      finance: {
        milestones: ["盘点月度收支与固定账单", "设定分类预算与强制储蓄比例", "月末核对偏差并优化支出项"],
        metric: "月度预算偏差 ≤ 10% 且按计划储蓄",
      },
      social: {
        milestones: ["列出重要纪念日与常联系名单", "每月主动安排 2 次高质量交流", "记录重要约定避免遗忘"],
        metric: "关键节点 100% 提前提醒并完成互动",
      },
    };
    let pendingGoalArea = GOAL_AREAS[2];
    const closeGoalSheet = () => $("goal-preview-sheet")?.classList.add("hidden");
    const openGoalPreviewSheet = (ar) => {
      pendingGoalArea = ar || GOAL_AREAS[2];
      const tpl = GOAL_TEMPLATES[pendingGoalArea.id] || GOAL_TEMPLATES.focus;
      const d30 = new Date(Date.now() + 30 * 86400000);
      if ($("gp-sheet-title")) $("gp-sheet-title").textContent = `新建「${pendingGoalArea.name}」目标 · 保存前预览`;
      if ($("gp-area-lbl")) $("gp-area-lbl").value = pendingGoalArea.name;
      if ($("gp-title")) {
        $("gp-title").value = "";
        $("gp-title").placeholder = `例如：${pendingGoalArea.hint}`;
      }
      if ($("gp-deadline")) $("gp-deadline").value = fmtYmd(d30);
      if ($("gp-milestones")) $("gp-milestones").value = tpl.milestones.map((m, i) => `${i + 1}. ${m}`).join("\n");
      if ($("gp-metric")) $("gp-metric").value = tpl.metric;
      $("goal-preview-sheet")?.classList.remove("hidden");
      setTimeout(() => $("gp-title")?.focus(), 40);
    };
    if ($("btn-gp-close") && !$("btn-gp-close").dataset.bound) {
      $("btn-gp-close").dataset.bound = "1";
      $("btn-gp-close").onclick = closeGoalSheet;
      if ($("btn-gp-cancel")) $("btn-gp-cancel").onclick = closeGoalSheet;
      $("goal-preview-sheet")?.addEventListener("click", (ev) => {
        if (ev.target === $("goal-preview-sheet")) closeGoalSheet();
      });
      if ($("btn-gp-save")) {
        $("btn-gp-save").onclick = async () => {
          const title = ($("gp-title")?.value || "").trim();
          if (!title) {
            toast("请先填写目标名称", "err");
            $("gp-title")?.focus();
            return;
          }
          const deadline = ($("gp-deadline")?.value || "").trim();
          const metric = ($("gp-metric")?.value || "").trim();
          const milestones = String($("gp-milestones")?.value || "")
            .split(/\r?\n/)
            .map((l) => l.replace(/^\s*\d+[.、)\s]+/, "").trim())
            .filter(Boolean)
            .slice(0, 8);
          const r = await api("/api/plans", {
            method: "POST",
            body: JSON.stringify({
              title,
              notes: JSON.stringify({
                kind: "goal",
                area: pendingGoalArea.id,
                progress: 0,
                deadline,
                milestones,
                metric,
              }),
            }),
          });
          state.boot.plans = r.plans || [];
          closeGoalSheet();
          window.__elaraPlaySound?.("check");
          renderAll();
          toast(`已保存目标「${title}」（含 ${milestones.length} 步拆解）`, "ok");
        };
      }
    }

    const tmplBox = $("cmp-goal-areas");
    if (tmplBox && !tmplBox.childElementCount) {
      tmplBox.innerHTML = GOAL_AREAS.map((a) => `
        <button type="button" class="cmp-area-card" data-new-area="${a.id}">
          <span class="cmp-area-ico ${a.cls}"><svg class="pln-ico" viewBox="0 0 24 24">${a.svg}</svg></span>
          <div class="row-body"><div class="row-title">${esc(a.name)}</div><div class="row-sub">${esc(a.hint)}</div></div>
          <span class="chev">＋</span>
        </button>`).join("");
      tmplBox.querySelectorAll("[data-new-area]").forEach((b) => {
        b.onclick = () => {
          const ar = areaMap[b.dataset.newArea] || GOAL_AREAS[2];
          openGoalPreviewSheet(ar);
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
            <div style="font-size:14.5px;line-height:1.55;margin-bottom:8px;">${esc(id.title)}</div>
            <div style="display:flex;gap:6px;flex-wrap:wrap;">
              <button type="button" class="act-pill soft" style="height:27px;font-size:12px;" data-idea-task="${esc(id.id)}">转为今日规划</button>
              <button type="button" class="act-pill primary" style="height:27px;font-size:12px;" data-idea-chat="${esc(id.id)}">和伴侣聊聊</button>
              <button type="button" class="act-pill neutral" style="height:27px;font-size:12px;" data-idea-del="${esc(id.id)}">删</button>
            </div>
          </div>`).join("")
      : '<div class="pln-empty-hero"><h4>灵感收集箱为空</h4><p>随时记下灵感火花、书影摘录或想做的项目，后续可一键转为今日规划。</p></div>';
    box.querySelectorAll("[data-idea-task]").forEach((b) => {
      b.onclick = async () => {
        const it = ideas.find((x) => x.id === b.dataset.ideaTask);
        if (!it) return;
        const r = await api("/api/plans/update", { method: "POST", body: JSON.stringify({ id: it.id, notes: JSON.stringify({ kind: "task", bucket: "today", due_date: fmtYmd(new Date()) }) }) });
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
        sendPrompt(`我刚记下一个点子，帮我一起发散完善并给出可执行路径：${it.title}`);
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

  function inferMemCategory(line) {
    if (/(安装|winget|scoop|代码|git|python|路径|目录|模型)/i.test(line)) return "工程";
    if (/(上课|日程|收尾|闹钟|提醒|计划|每周|每天)/.test(line)) return "日程";
    if (/(喜欢|习惯|偏好|主题|风格|称呼|叫我)/.test(line)) return "偏好";
    return "记忆";
  }

  function renderMemoryCards() {
    const box = $("mem-cards-list");
    if (!box) return;
    const q = ($("mem-card-search")?.value || "").trim().toLowerCase();
    const lines = String(state.boot?.memory || "")
      .split(/\r?\n/)
      .map((l) => l.trim())
      .filter((l) => l && !l.startsWith("#"))
      .map((l) => l.replace(/^[-•*\s]+/, "").trim())
      .filter(Boolean);
    const filtered = lines.filter((l) => !q || l.toLowerCase().includes(q));
    box.innerHTML = filtered.length
      ? filtered.map((ln, idx) => `
          <div class="mem-card-item">
            <div style="flex:1;min-width:0;"><span class="mem-cat-pill">${inferMemCategory(ln)}</span>${esc(ln)}</div>
            <button type="button" class="pln-mini-btn del" data-mem-del="${idx}" title="移除">×</button>
          </div>`).join("")
      : '<div class="row-sub" style="padding:10px 4px;">暂无匹配的长期记忆卡片。</div>';
    box.querySelectorAll("[data-mem-del]").forEach((b) => {
      b.onclick = async () => {
        const target = filtered[Number(b.dataset.memDel)];
        const kept = String(state.boot?.memory || "")
          .split(/\r?\n/)
          .filter((raw) => raw.replace(/^[-•*\s]+/, "").trim() !== target)
          .join("\n");
        await api("/api/memory", { method: "POST", body: JSON.stringify({ content: kept }) });
        state.boot.memory = kept;
        renderMemoryCards();
        toast("已移除该条记忆", "ok");
      };
    });
  }

  function renderCompanionTab(items) {
    const s = state.boot?.settings || {};
    const cname = s.companion_name || "艾拉拉";
    const ucall = s.user_callname || "";
    const style = s.companion_style || "dot_warm";
    if ($("cmp-greet-title")) $("cmp-greet-title").textContent = `嗨${ucall ? ` ${ucall}` : ""}，我是你的个人智能体「${cname}」`;
    const pendingToday = items.filter((x) => x.kind === "task" && x.status !== "done" && (x.bucket === "today" || x.bucket === "evening"));
    const nextItem = pendingToday.find((x) => x.due_time) || pendingToday[0];
    if ($("cmp-proactive-msg")) {
      $("cmp-proactive-msg").textContent = nextItem
        ? `你今天还有 ${pendingToday.length} 项待办，接下来最重要的是：${nextItem.due_time ? `${nextItem.due_time} ` : ""}${nextItem.title}。`
        : "你今天的日程很清爽！可以聊聊新点子、设定目标，或在右侧维护你的结构化长期记忆。";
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
    renderMemoryCards();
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
    document.querySelectorAll("#cmp-tab-bar [data-cmp-tab]").forEach((b) => b.classList.toggle("active", b.dataset.cmpTab === tab));
    for (const t of ["planner", "goals", "ideas", "companion"]) $(`cmp-pane-${t}`)?.classList.toggle("hidden", t !== tab);
    renderAll();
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
      duration_min: p?.durationMin || 45,
      repeat: p?.repeat || "none",
      date_label: p?.dateChip || "",
      priority: p?.priority || "normal",
      tags: p?.tags || [],
      subtasks: [],
    };
    const r = await api("/api/plans", { method: "POST", body: JSON.stringify({ title: p?.cleanTitle || clean, notes: JSON.stringify(meta) }) });
    if (r && Array.isArray(r.plans)) state.boot.plans = r.plans;
    window.__elaraPlaySound?.("check");
    renderAll();
    syncToAndroidWidget();
    toast(meta.due_time ? `已导入规划（${meta.due_time}）并开启提醒` : "已导入今日规划", "ok");
    return p;
  }

  // Bind Events
  document.querySelectorAll("#cmp-tab-bar [data-cmp-tab]").forEach((b) => { b.onclick = () => switchTab(b.dataset.cmpTab); });
  $("pln-quick-input")?.addEventListener("input", (e) => {
    suppressDate = false; suppressBucket = false;
    parsedDraft = parseNaturalTask(e.target.value);
    renderPreviewChips();
  });
  $("pln-quick-input")?.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); submitNaturalTask(); }
  });
  $("btn-pln-add")?.addEventListener("click", submitNaturalTask);
  document.querySelectorAll("[data-pln-sample]").forEach((b) => {
    b.onclick = () => {
      const inp = $("pln-quick-input");
      if (!inp) return;
      inp.value = b.dataset.plnSample;
      suppressDate = false; suppressBucket = false;
      parsedDraft = parseNaturalTask(inp.value);
      renderPreviewChips();
      inp.focus();
    };
  });

  $("btn-pln-ai-plan")?.addEventListener("click", () => {
    const tasks = (state.boot?.plans || []).map(decodePlan).filter((x) => x.kind === "task" && x.status !== "done");
    const summary = tasks.slice(0, 10).map((t) => `- ${t.due_time || "未排时"} ${t.title} (${t.duration_min}m)`).join("\n");
    setView("chat");
    sendPrompt(`请结合我当前的待办列表，按 Open-Sunsama 时间块原则帮我把未排时任务安排到今天的空余时段，避开已有日程冲突，并直接调用 plan_update / plan_add 工具帮我落地：\n${summary || "（当前收件箱为空，请帮我设计一个高效的一天节奏模板）"}`);
  });

  $("btn-pln-export-ics")?.addEventListener("click", () => {
    const tasks = (state.boot?.plans || []).map(decodePlan).filter((x) => x.kind === "task");
    const ics = buildIcsCalendar(tasks);
    const blob = new Blob([ics], { type: "text/calendar;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url; a.download = `elara-schedule-${fmtYmd(new Date())}.ics`;
    document.body.appendChild(a); a.click(); a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
    toast("已导出标准 .ics 日历文件（可直接导入系统日历）", "ok");
  });

  $("btn-pln-pin-widget")?.addEventListener("click", () => {
    syncToAndroidWidget();
    if (window.ElaraWidget?.requestPinWidget) {
      const ok = window.ElaraWidget.requestPinWidget();
      toast(ok ? "请在系统弹窗中确认添加到手机桌面！" : "请在手机桌面双指捏合 → 添加小组件 → 搜索「ELARA 今日规划」", "ok");
    } else {
      toast("在手机安装 ELARA Omni APK 后，长按桌面添加「ELARA 今日规划」小组件即可实时显示并打勾完成！", "info");
    }
  });

  document.querySelectorAll(".pln-dur-pill").forEach((b) => {
    b.onclick = () => {
      if (focusRunning) return;
      focusMins = Number(b.dataset.focusMin || 25);
      focusRemainingSec = focusMins * 60;
      document.querySelectorAll(".pln-dur-pill").forEach((x) => x.classList.toggle("active", x === b));
      renderFocusClock();
    };
  });
  $("btn-focus-toggle")?.addEventListener("click", toggleFocusTimer);
  $("btn-focus-reset")?.addEventListener("click", () => {
    focusRunning = false; clearInterval(focusTimer); focusTimer = null;
    focusRemainingSec = focusMins * 60;
    renderFocusClock();
  });
  $("btn-focus-done")?.addEventListener("click", async () => {
    if (!focusTaskId) return;
    focusRunning = false; clearInterval(focusTimer); focusTimer = null;
    const r = await api("/api/plans/status", { method: "POST", body: JSON.stringify({ id: focusTaskId, status: "done" }) });
    state.boot.plans = r.plans || [];
    focusTaskId = ""; focusTaskTitle = ""; focusRemainingSec = focusMins * 60;
    window.__elaraPlaySound?.("send");
    renderAll(); syncToAndroidWidget();
    toast("专注任务已完成！", "ok");
  });

  $("btn-pln-shutdown")?.addEventListener("click", async () => {
    const items = (state.boot?.plans || []).map(decodePlan);
    const doneN = items.filter((x) => x.kind === "task" && x.status === "done").length;
    const leftN = items.filter((x) => x.kind === "task" && x.status !== "done" && (x.bucket === "today" || x.bucket === "evening")).length;
    const refl = await openDialog({
      title: "每日收尾复盘",
      body: `今日已完成 ${doneN} 项任务、专注 ${focusedMinutesToday} 分钟，剩余 ${leftN} 项将顺延至明天。写一句今日小结（选填，自动存入长期记忆）：`,
      input: true, placeholder: "例如：推进了核心开发，明天上午优先完成复盘", confirmText: "完成每日收尾",
    });
    if (refl === null) return;
    const r = await api("/api/plans/shutdown", { method: "POST", body: JSON.stringify({ reflection: refl, roll_unfinished: true }) });
    state.boot.plans = r.plans || [];
    window.__elaraPlaySound?.("send");
    renderAll(); syncToAndroidWidget();
    toast(`每日收尾完成${r.rolled ? `，已将 ${r.rolled} 项未完成顺延至明天` : ""}`, "ok");
  });

  $("btn-idea-add")?.addEventListener("click", async () => {
    const inp = $("cmp-idea-input");
    const txt = (inp?.value || "").trim();
    if (!txt) return;
    inp.value = "";
    const r = await api("/api/plans", { method: "POST", body: JSON.stringify({ title: txt, notes: JSON.stringify({ kind: "idea" }) }) });
    state.boot.plans = r.plans || [];
    window.__elaraPlaySound?.("check");
    renderAll();
    toast("已记录灵感火花", "ok");
  });
  $("cmp-idea-input")?.addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); $("btn-idea-add")?.click(); } });

  $("mem-card-search")?.addEventListener("input", renderMemoryCards);
  $("btn-mem-add-card")?.addEventListener("click", async () => {
    const fact = await openDialog({ title: "添加一条长期记忆", body: "所有对话与规划都会自动遵守这条记忆：", input: true, placeholder: "例如：每周二上午8点有高数课，不要安排会议", confirmText: "保存记忆" });
    if (!fact) return;
    const r = await api("/api/evolution/memory-apply", { method: "POST", body: JSON.stringify({ fact, mode: "add" }) });
    if (r?.ok) {
      state.boot.memory = r.memory;
      renderMemoryCards();
      window.__elaraPlaySound?.("check");
      toast("已写入长期记忆卡片（+15 XP）", "ok");
    }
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
    detectConflicts,
    buildIcsCalendar,
  };
};
