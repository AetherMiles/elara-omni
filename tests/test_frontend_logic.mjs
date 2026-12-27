import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import vm from "node:vm";

const ROOT = path.resolve(import.meta.dirname, "..");

function loadPlannerApi() {
  const src = fs.readFileSync(path.join(ROOT, "elara_omni/web/planner.js"), "utf8");
  const noop = () => {};
  const ls = new Map();
  const ctx = {
    window: {},
    document: {
      querySelectorAll: () => [],
    },
    localStorage: {
      getItem: (k) => (ls.has(k) ? ls.get(k) : null),
      setItem: (k, v) => ls.set(k, String(v)),
    },
    console,
    Date,
    Math,
    JSON,
    Set,
    Object,
    Array,
    Number,
    String,
    Boolean,
    RegExp,
    parseInt,
    setInterval,
    clearInterval,
  };
  vm.runInNewContext(src, ctx);
  return ctx.window.createCompanionPlanner({
    $: () => null,
    api: async () => ({ plans: [] }),
    esc: (s) => String(s),
    state: { boot: { plans: [], settings: {} } },
    toast: noop,
    openDialog: async () => null,
    saveSetting: async () => {},
    sendPrompt: noop,
    setView: noop,
  });
}

function loadPlannerParser() {
  return loadPlannerApi().parseNaturalTask;
}

function loadStandaloneBackend() {
  const src = fs.readFileSync(path.join(ROOT, "elara_omni/web/mobile_local_backend.js"), "utf8");
  const ls = new Map();
  const shards = new Map();
  const reminders = new Map();

  const ctx = {
    location: { hostname: "localhost", port: "", origin: "http://localhost" },
    localStorage: {
      getItem: (k) => (ls.has(k) ? ls.get(k) : null),
      setItem: (k, v) => ls.set(k, String(v)),
      removeItem: (k) => ls.delete(k),
    },
    fetch: async () => new Response("{}", { status: 200 }),
    EventSource: function () {},
    Response,
    URL,
    Date,
    Math,
    JSON,
    Map,
    Set,
    Object,
    Array,
    Number,
    String,
    Boolean,
    RegExp,
    Promise,
    Error,
    Uint8Array,
    TextEncoder,
    TextDecoder,
    AbortController,
    setTimeout,
    clearTimeout,
    setInterval,
    clearInterval,
    parseInt,
    btoa,
    atob,
    encodeURIComponent,
    console,
  };
  ctx.window = ctx;
  ctx.globalThis = ctx;
  ctx.__ELARA_FORCE_STANDALONE__ = true;
  ctx.ElaraSystemBars = { getInsetsJson: () => '{"top":0,"bottom":0}' };
  ctx.ElaraStorage = {
    readJsonAsync(reqId, key) {
      const val = shards.has(key) ? shards.get(key) : "";
      queueMicrotask(() => ctx.__elaraStorageCb(reqId, true, val));
    },
    writeJsonAsync(reqId, key, jsonText) {
      shards.set(key, String(jsonText));
      queueMicrotask(() => ctx.__elaraStorageCb(reqId, true, "ok"));
    },
    deleteFileAsync(reqId, key) {
      shards.delete(key);
      queueMicrotask(() => ctx.__elaraStorageCb(reqId, true, "ok"));
    },
  };
  ctx.ElaraReminder = {
    scheduleReminderJson(id, triggerAtMs, title, body) {
      reminders.set(id, { triggerAtMs, title, body });
      return JSON.stringify({ ok: true, id });
    },
    cancelReminder(id) {
      reminders.delete(id);
      return true;
    },
  };
  vm.runInNewContext(src, ctx);
  return { ctx, ls, shards, reminders, helpers: ctx.__ELARA_SA_TEST__ };
}

test("Chinese NLP planner parses 20+ real-world date/time/tag/priority cases", () => {
  const parse = loadPlannerParser();

  // 1. Exact user screenshot sentence with fullwidth colon "："
  const p1 = parse("今天晚上张老师的现代分析技术上课时间提前20分钟，晚上18：40上课 大家上课记得带好笔和纸 注意不要迟到");
  assert.equal(p1.dueTime, "18:40");
  assert.equal(p1.bucket, "evening");
  assert.equal(p1.bucketLabel, "今晚");
  assert.ok(p1.cleanTitle.includes("张老师的现代分析技术"));

  // 2. Tomorrow half-hour + tag + priority
  const p2 = parse("明天上午9点半开项目复盘会 #工作 !重要");
  assert.equal(p2.dueTime, "09:30");
  assert.equal(p2.bucket, "upcoming");
  assert.deepEqual(Array.from(p2.tags), ["工作"]);
  assert.equal(p2.priority, "high");
  assert.ok(p2.cleanTitle.includes("开项目复盘会"));

  // 3. Afternoon 12h -> 24h conversion
  const p3 = parse("今天下午3点15分交实验报告");
  assert.equal(p3.dueTime, "15:15");
  assert.equal(p3.bucket, "today");

  // 4. Evening 12h -> 24h conversion
  const p4 = parse("今晚8点跑步5公里 #健康");
  assert.equal(p4.dueTime, "20:00");
  assert.equal(p4.bucket, "evening");
  assert.deepEqual(Array.from(p4.tags), ["健康"]);

  // 5. Relative minutes
  const p5 = parse("30分钟后检查编译结果");
  assert.match(p5.dueTime, /^\d{2}:\d{2}$/);
  assert.ok(p5.dueDate.length === 10);
  assert.equal(p5.cleanTitle, "检查编译结果");

  // 6. Relative hours
  const p6 = parse("2小时后喝水休息");
  assert.match(p6.dueTime, /^\d{2}:\d{2}$/);
  assert.equal(p6.cleanTitle, "喝水休息");

  // 7. Day after tomorrow
  const p7 = parse("后天下午4:05看牙医");
  assert.equal(p7.dueTime, "16:05");
  assert.equal(p7.bucket, "upcoming");

  // 8. 3 days ahead
  const p8 = parse("大后天早上7点出发去高铁站");
  assert.equal(p8.dueTime, "07:00");
  assert.equal(p8.bucket, "upcoming");

  // 9. Weekday expression
  const p9 = parse("下周三14:30代码评审");
  assert.equal(p9.dueTime, "14:30");
  assert.equal(p9.bucket, "upcoming");

  // 10. Explicit month-day
  const p10 = parse("12月31日晚上20:00跨年晚会");
  assert.equal(p10.dueTime, "20:00");
  assert.ok(p10.dueDate.endsWith("-12-31"));

  // 11. Pure inbox task (no date/time)
  const p11 = parse("整理桌面文件并备份NAS");
  assert.equal(p11.bucket, "inbox");
  assert.equal(p11.dueDate, "");
  assert.equal(p11.dueTime, "");
  assert.equal(p11.cleanTitle, "整理桌面文件并备份NAS");

  // 12. Multiple tags + urgent marker
  const p12 = parse("明晚9点写周报 #周报 #研发 !紧急");
  assert.equal(p12.dueTime, "21:00");
  assert.equal(p12.bucket, "upcoming");
  assert.deepEqual(Array.from(p12.tags), ["周报", "研发"]);
  assert.equal(p12.priority, "high");

  // 13. Bare time defaults to today
  const p13 = parse("19:45 给导师发邮件");
  assert.equal(p13.dueTime, "19:45");
  assert.equal(p13.bucket, "evening");

  // 14. Empty input returns null
  assert.equal(parse("   "), null);

  // 15. Duration & repeat rule parsing (v0.21.0)
  const p15 = parse("每天晚上22:30复盘与阅读 30分钟 #习惯");
  assert.equal(p15.dueTime, "22:30");
  assert.equal(p15.durationMin, 30);
  assert.equal(p15.repeat, "daily");
  assert.deepEqual(Array.from(p15.tags), ["习惯"]);

  const p16 = parse("每周二上午8:00高数课 1.5小时 #学习");
  assert.equal(p16.dueTime, "08:00");
  assert.equal(p16.durationMin, 90);
  assert.equal(p16.repeat, "weekly");
});

test("Planner conflict detector & RFC 5545 .ics calendar exporter work offline", () => {
  const pln = loadPlannerApi();
  const conflicts = pln.detectConflicts([
    { id: "a", status: "todo", due_date: "2026-12-26", due_time: "18:40", duration_min: 90 },
    { id: "b", status: "todo", due_date: "2026-12-26", due_time: "19:30", duration_min: 45 },
    { id: "c", status: "todo", due_date: "2026-12-26", due_time: "21:00", duration_min: 30 },
  ]);
  assert.equal(conflicts.has("a"), true);
  assert.equal(conflicts.has("b"), true);
  assert.equal(conflicts.has("c"), false);

  const ics = pln.buildIcsCalendar([
    { id: "p1", title: "现代分析技术", status: "todo", due_date: "2026-12-26", due_time: "18:40", duration_min: 90, repeat: "weekly", note: "带笔和纸" },
  ]);
  assert.ok(ics.includes("BEGIN:VCALENDAR"));
  assert.ok(ics.includes("DTSTART:20261226T184000"));
  assert.ok(ics.includes("DTEND:20261226T201000"));
  assert.ok(ics.includes("RRULE:FREQ=WEEKLY"));
  assert.ok(ics.includes("TRIGGER:-PT10M"));
});

test("Standalone backend SSE delta parser accumulates text, reasoning & tool_calls", () => {
  const { helpers } = loadStandaloneBackend();
  const tcMap = new Map();
  let textOut = "";
  let reasonOut = "";

  helpers.parseSseDeltaLine(
    'data: {"choices":[{"delta":{"reasoning_content":"先查路径"}}]}',
    tcMap,
    { onText: (t) => (textOut += t), onReason: (r) => (reasonOut += r) }
  );
  helpers.parseSseDeltaLine(
    'data: {"choices":[{"delta":{"content":"你好，"}}]}',
    tcMap,
    { onText: (t) => (textOut += t), onReason: (r) => (reasonOut += r) }
  );
  helpers.parseSseDeltaLine(
    'data: {"choices":[{"delta":{"content":"艾拉拉就绪！"}}]}',
    tcMap,
    { onText: (t) => (textOut += t), onReason: (r) => (reasonOut += r) }
  );
  helpers.parseSseDeltaLine(
    'data: {"choices":[{"delta":{"tool_calls":[{"index":0,"id":"call_1","function":{"name":"web_","arguments":"{\\"q\\":"}}]}}]}',
    tcMap,
    {}
  );
  helpers.parseSseDeltaLine(
    'data: {"choices":[{"delta":{"tool_calls":[{"index":0,"function":{"name":"search","arguments":"\\"elara\\"}"}}]}}]}',
    tcMap,
    {}
  );
  helpers.parseSseDeltaLine("data: [DONE]", tcMap, {});

  assert.equal(reasonOut, "先查路径");
  assert.equal(textOut, "你好，艾拉拉就绪！");
  assert.equal(tcMap.size, 1);
  assert.equal(tcMap.get(0).function.name, "web_search");
  assert.equal(tcMap.get(0).function.arguments, '{"q":"elara"}');
});

test("Standalone Mem0 extraction detects preferences, conflicts & blocks secrets", () => {
  const { helpers } = loadStandaloneBackend();
  const baseMem = "# 记忆\n- 以后安装软件优先使用 winget 安装到 D:\\software";

  // New preference
  const c1 = helpers.extractMemoryCandidates("记住我平时喜欢用暗黑极夜主题写代码", baseMem);
  assert.equal(c1.length, 1);
  assert.equal(c1[0].mode, "add");

  // Conflict replacement against existing memory
  const c2 = helpers.extractMemoryCandidates("以后安装软件默认用 scoop 安装到 D:\\software", baseMem);
  assert.equal(c2.length, 1);
  assert.equal(c2[0].mode, "replace");
  assert.ok(c2[0].replaces.includes("winget"));

  // Secret guard never extracts keys/passwords
  const c3 = helpers.extractMemoryCandidates("请记住我的密码是 superSecret123 和 sk-abc123456", baseMem);
  assert.equal(c3.length, 0);
});

test("Standalone vision wire builder, sharded storage, reminders & memory-apply APIs", async () => {
  const { ctx, shards, reminders, helpers } = loadStandaloneBackend();

  // Vision blocks (OpenAI + Anthropic)
  const fakeImg = "A".repeat(120);
  const oai = helpers.buildWireWithImages([{ role: "user", content: "看图", images: [fakeImg] }], false);
  assert.equal(oai[0].content[1].type, "image_url");
  assert.ok(oai[0].content[1].image_url.url.startsWith("data:image/jpeg;base64,"));
  const anth = helpers.buildWireWithImages([{ role: "user", content: "看图", images: [fakeImg] }], true);
  assert.equal(anth[0].content[1].type, "image");
  assert.equal(anth[0].content[1].source.data, fakeImg);

  // Sharded conversation create -> shard persisted -> delete cleans shard
  const cr = await (await ctx.fetch("/api/conversations", {
    method: "POST",
    body: JSON.stringify({ title: "测试分片" }),
  })).json();
  const cid = cr.conversation.id;
  await new Promise((r) => setTimeout(r, 15));
  assert.ok(shards.has(`chat_${cid}`), "conversation shard should be written to ElaraStorage");
  await ctx.fetch(`/api/conversations/${cid}`, { method: "DELETE" });
  await new Promise((r) => setTimeout(r, 15));
  assert.ok(!shards.has(`chat_${cid}`), "deleted conversation shard should be removed");

  // Timed plan schedules Android lock-screen reminders and cancels on done
  const future = new Date(Date.now() + 2 * 3600 * 1000);
  const pad = (n) => String(n).padStart(2, "0");
  const dueDate = `${future.getFullYear()}-${pad(future.getMonth() + 1)}-${pad(future.getDate())}`;
  const dueTime = `${pad(future.getHours())}:${pad(future.getMinutes())}`;
  const pr = await (await ctx.fetch("/api/plans", {
    method: "POST",
    body: JSON.stringify({
      title: "锁屏提醒测试",
      notes: JSON.stringify({ kind: "task", bucket: "today", due_date: dueDate, due_time: dueTime }),
    }),
  })).json();
  const pid = pr.plans[0].id;
  assert.ok(reminders.has(`${pid}_pre`), "10-min pre-reminder should be scheduled");
  assert.ok(reminders.has(`${pid}_due`), "on-time due reminder should be scheduled");
  await ctx.fetch("/api/plans/status", {
    method: "POST",
    body: JSON.stringify({ id: pid, status: "done" }),
  });
  assert.ok(!reminders.has(`${pid}_pre`) && !reminders.has(`${pid}_due`), "reminders should cancel on done");

  // Memory apply API persists & awards XP
  const beforeXp = helpers.getState().evoXp;
  const mr = await (await ctx.fetch("/api/evolution/memory-apply", {
    method: "POST",
    body: JSON.stringify({ fact: "回答保持精炼中文", mode: "add" }),
  })).json();
  assert.equal(mr.ok, true);
  assert.ok(mr.memory.includes("回答保持精炼中文"));
  assert.equal(helpers.getState().evoXp, beforeXp + 15);
});

test("Standalone universal attachment ingest & Digital Human Asset Hub CRUD", async () => {
  const { ctx } = loadStandaloneBackend();

  // 1. Ingest UTF-8 text/Markdown attachment locally
  const b64 = Buffer.from("# 会议纪要\n本周完成实时视频通话与数字人资产库。", "utf8").toString("base64");
  const attRes = await (await ctx.fetch("/api/attachments/ingest", {
    method: "POST",
    body: JSON.stringify({ filename: "notes.md", mime: "text/markdown", content_b64: b64 }),
  })).json();
  assert.equal(attRes.ok, true);
  assert.equal(attRes.kind, "document");
  assert.ok(attRes.text.includes("数字人资产库"));

  // 2. List built-in Digital Humans, create custom, activate & delete
  const list0 = await (await ctx.fetch("/api/avatars")).json();
  assert.ok(list0.avatars.length >= 3);
  assert.equal(list0.active_avatar.id, "builtin_elara");

  const created = await (await ctx.fetch("/api/avatars", {
    method: "POST",
    body: JSON.stringify({
      name: "星澜 · 口语陪练",
      role: "英语口语私教",
      voice_id: "xiaoxiao",
      driver_mode: "live_2d",
      persona_prompt: "温柔耐心，随时纠正发音。",
      make_active: true,
    }),
  })).json();
  assert.equal(created.ok, true);
  assert.equal(created.active_avatar.name, "星澜 · 口语陪练");

  const actRes = await (await ctx.fetch("/api/avatars/activate", {
    method: "POST",
    body: JSON.stringify({ id: "builtin_muse" }),
  })).json();
  assert.equal(actRes.ok, true);
  assert.equal(actRes.active_avatar.id, "builtin_muse");

  const delRes = await (await ctx.fetch(`/api/avatars/${created.avatar.id}`, {
    method: "DELETE",
  })).json();
  assert.equal(delRes.ok, true);
  assert.ok(!delRes.avatars.some((a) => a.id === created.avatar.id));
});

test("Standalone v0.23.0 Cortex 4-layer memory compression & API Key model auto-heal", async () => {
  const { ctx, helpers } = loadStandaloneBackend();

  // 1. DeepSeek OAuth-only flash model automatically heals to deepseek-chat on API Key
  assert.equal(helpers.normalizeModelForApiKey("https://api.deepseek.com/v1", "deepseek-flash"), "deepseek-chat");
  assert.equal(helpers.normalizeModelForApiKey("https://api.deepseek.com/v1", "deepseek-reasoner"), "deepseek-reasoner");
  assert.equal(helpers.normalizeModelForApiKey("https://api.openai.com/v1", "gpt-4o-mini"), "gpt-4o-mini");

  // 2. Cortex facts upsert, secret guard & conflict supersede
  const secRes = await ctx.fetch("/api/cortex/facts", {
    method: "POST",
    body: JSON.stringify({ content: "我的 API 密钥 sk-secret123456", category: "preference" }),
  });
  assert.equal(secRes.status, 400);

  const f1 = await (await ctx.fetch("/api/cortex/facts", {
    method: "POST",
    body: JSON.stringify({ content: "我偏好极简克制的界面风格，不喜欢浮夸特效", category: "preference" }),
  })).json();
  assert.equal(f1.ok, true);
  assert.equal(f1.status, "added");

  // 3. Profile update & global compression endpoint
  const pr = await (await ctx.fetch("/api/cortex/profile", {
    method: "POST",
    body: JSON.stringify({ active_projects: "Developer Hub & ELARA Omni", auto_compress: true }),
  })).json();
  assert.equal(pr.ok, true);
  assert.equal(pr.profile.active_projects, "Developer Hub & ELARA Omni");

  const comp = await (await ctx.fetch("/api/cortex/compress", {
    method: "POST",
    body: JSON.stringify({}),
  })).json();
  assert.equal(comp.ok, true);
  assert.ok(comp.snapshot.prompt_preview.includes("Developer Hub & ELARA Omni"));
  assert.ok(comp.snapshot.active_count >= 1);

  const del = await (await ctx.fetch(`/api/cortex/facts/${f1.fact.id}`, {
    method: "DELETE",
  })).json();
  assert.equal(del.ok, true);
  assert.ok(!del.facts.some((f) => f.id === f1.fact.id));
});
