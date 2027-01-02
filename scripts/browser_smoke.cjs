// Zero-dependency real Chromium/Edge CDP E2E smoke test for ELARA Omni.
// Usage: node scripts/browser_smoke.cjs [--url http://127.0.0.1:8765] [--browser PATH]
"use strict";

const assert = require("node:assert/strict");
const { spawn } = require("node:child_process");
const fs = require("node:fs");
const net = require("node:net");
const os = require("node:os");
const path = require("node:path");

const pause = (ms) => new Promise((r) => setTimeout(r, ms));

function findBrowser(explicit) {
  if (explicit && fs.existsSync(explicit)) return explicit;
  const candidates = process.platform === "win32"
    ? [
        "C:\\Program Files (x86)\\Microsoft\\Edge\\Application\\msedge.exe",
        "C:\\Program Files\\Microsoft\\Edge\\Application\\msedge.exe",
        "C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe",
        "C:\\Program Files (x86)\\Google\\Chrome\\Application\\chrome.exe",
      ]
    : [
        "/usr/bin/microsoft-edge",
        "/usr/bin/google-chrome",
        "/usr/bin/chromium",
        "/usr/bin/chromium-browser",
      ];
  for (const c of candidates) {
    if (fs.existsSync(c)) return c;
  }
  throw new Error("No Chromium/Edge binary found. Pass --browser <path>.");
}

function freePort() {
  return new Promise((resolve, reject) => {
    const srv = net.createServer();
    srv.listen(0, "127.0.0.1", () => {
      const addr = srv.address();
      const port = typeof addr === "object" && addr ? addr.port : 0;
      srv.close(() => resolve(port));
    });
    srv.on("error", reject);
  });
}

class CdpClient {
  constructor(wsUrl) {
    this.ws = new WebSocket(wsUrl);
    this.seq = 0;
    this.pending = new Map();
    this.events = [];
    this.ready = new Promise((resolve, reject) => {
      this.ws.addEventListener("open", resolve);
      this.ws.addEventListener("error", reject);
    });
    this.ws.addEventListener("message", (ev) => {
      const msg = JSON.parse(String(ev.data));
      if (msg.id) {
        const p = this.pending.get(msg.id);
        if (!p) return;
        this.pending.delete(msg.id);
        clearTimeout(p.timer);
        if (msg.error) p.reject(new Error(JSON.stringify(msg.error)));
        else p.resolve(msg.result);
      } else {
        this.events.push(msg);
      }
    });
  }
  send(method, params = {}) {
    const id = ++this.seq;
    return new Promise((resolve, reject) => {
      const timer = setTimeout(() => {
        this.pending.delete(id);
        reject(new Error(`CDP timeout: ${method}`));
      }, 15000);
      this.pending.set(id, { resolve, reject, timer });
      this.ws.send(JSON.stringify({ id, method, params }));
    });
  }
  async eval(expression) {
    const res = await this.send("Runtime.evaluate", {
      expression,
      awaitPromise: true,
      returnByValue: true,
    });
    if (res.exceptionDetails) {
      throw new Error(`JS exception: ${JSON.stringify(res.exceptionDetails)}`);
    }
    return res.result?.value;
  }
  close() {
    try { this.ws.close(); } catch {}
  }
}

async function main() {
  const args = process.argv.slice(2);
  let targetUrl = "http://127.0.0.1:8765";
  let browserArg = "";
  for (let i = 0; i < args.length; i++) {
    if (args[i] === "--url" && args[i + 1]) targetUrl = args[++i];
    if (args[i] === "--browser" && args[i + 1]) browserArg = args[++i];
  }

  const browserBin = findBrowser(browserArg);
  const cdpPort = await freePort();
  const profileDir = fs.mkdtempSync(path.join(os.tmpdir(), "elara-omni-smoke-"));

  const proc = spawn(
    browserBin,
    [
      "--headless=new",
      "--no-first-run",
      "--no-default-browser-check",
      "--disable-extensions",
      "--disable-background-networking",
      "--no-proxy-server",
      ...(process.platform === "linux" ? ["--no-sandbox", "--disable-dev-shm-usage"] : []),
      `--remote-debugging-port=${cdpPort}`,
      `--user-data-dir=${profileDir}`,
      "about:blank",
    ],
    { stdio: "ignore" }
  );

  let client = null;
  try {
    // Wait for DevTools HTTP endpoint
    let target = null;
    for (let i = 0; i < 40; i++) {
      try {
        const res = await fetch(`http://127.0.0.1:${cdpPort}/json/list`);
        const list = await res.json();
        target = list.find((t) => t.type === "page" && t.webSocketDebuggerUrl);
        if (target) break;
      } catch {}
      await pause(150);
    }
    assert.ok(target, "Failed to connect to headless browser DevTools endpoint");

    client = new CdpClient(target.webSocketDebuggerUrl);
    await client.ready;
    await client.send("Page.enable");
    await client.send("Runtime.enable");
    await client.send("Network.enable");

    const consoleErrors = [];
    const failedUrls = [];

    // 1) Desktop viewport (1440x900) initial load
    await client.send("Emulation.setDeviceMetricsOverride", {
      width: 1440,
      height: 900,
      deviceScaleFactor: 1,
      mobile: false,
    });
    await client.send("Page.navigate", { url: targetUrl });
    let bootReady = false;
    for (let i = 0; i < 100; i++) {
      bootReady = Boolean(await client.eval(`Boolean(window.__elaraBootReady)`));
      if (bootReady) break;
      await pause(150);
    }
    assert.equal(bootReady, true, "Frontend bootstrap() must complete within 15s on cold start");
    await pause(350);

    for (const ev of client.events) {
      if (ev.method === "Runtime.exceptionThrown") {
        consoleErrors.push(JSON.stringify(ev.params?.exceptionDetails?.text || ev.params));
      }
      if (ev.method === "Network.responseReceived") {
        const st = ev.params?.response?.status || 0;
        const u = ev.params?.response?.url || "";
        if (st >= 400 && u.startsWith(targetUrl)) failedUrls.push(`${st} ${u}`);
      }
    }

    const homeCheck = await client.eval(`(() => {
      const home = document.getElementById("view-home");
      const insp = document.getElementById("inspector-pane");
      const overflow = document.documentElement.scrollWidth - window.innerWidth;
      return {
        homeVisible: !!home && !home.classList.contains("hidden"),
        inspHidden: !!insp && insp.classList.contains("hidden"),
        agentsCount: document.getElementById("st-count")?.textContent?.trim(),
        approvals: document.getElementById("st-approvals")?.textContent?.trim(),
        overflow,
      };
    })()`);
    console.log("[1/5] Desktop Home:", JSON.stringify(homeCheck));
    assert.equal(homeCheck.homeVisible, true, "Home view must be visible on initial load");
    assert.equal(homeCheck.inspHidden, true, "Chat inspector must be hidden on home view");
    assert.ok(homeCheck.overflow <= 2, `Desktop horizontal overflow: ${homeCheck.overflow}px`);

    // 2) Navigate to Hive & open dispatch sheet + check recommendations & folder browse button
    const hiveCheck = await client.eval(`(async () => {
      document.querySelector('[data-nav="hive"]').click();
      await new Promise(r => setTimeout(r, 450));
      document.getElementById("btn-open-hive-sheet").click();
      await new Promise(r => setTimeout(r, 450));
      const sheetOpen = !document.getElementById("hive-sheet").classList.contains("hidden");
      const emptyGoalDisabled = Boolean(document.getElementById("btn-run-hive")?.disabled);
      const goalHintText = document.getElementById("hv-goal-hint")?.textContent || "";
      const goalEl = document.getElementById("hive-goal");
      goalEl.value = "对比两套方案并输出报告";
      goalEl.dispatchEvent(new Event("input", { bubbles: true }));
      await new Promise(r => setTimeout(r, 80));
      const filledGoalEnabled = !document.getElementById("btn-run-hive")?.disabled;
      goalEl.value = "";
      goalEl.dispatchEvent(new Event("input", { bubbles: true }));
      const hasBrowse = !!document.getElementById("btn-hv-browse");
      const hasCleanup = !!document.getElementById("hv-cleanup");
      const hasPreflight = (document.getElementById("hv-preflight-card")?.textContent || "").includes("启动前预检摘要");
      const hasStickyCancel = !!document.getElementById("btn-hive-sheet-cancel");
      const presets = document.querySelectorAll("#hv-source-presets .hv-preset-chip").length;
      document.getElementById("btn-hive-sheet-close")?.click();
      const sheetClosed = document.getElementById("hive-sheet").classList.contains("hidden");
      return { sheetOpen, sheetClosed, emptyGoalDisabled, filledGoalEnabled, goalHintText, hasBrowse, hasCleanup, hasPreflight, hasStickyCancel, presets };
    })()`);
    console.log("[2/5] Hive Sheet:", JSON.stringify(hiveCheck));
    assert.equal(hiveCheck.sheetOpen, true);
    assert.equal(hiveCheck.emptyGoalDisabled, true, "Hive submit button must be disabled when goal is empty");
    assert.equal(hiveCheck.filledGoalEnabled, true, "Hive submit button must enable once goal is filled");
    assert.ok(hiveCheck.goalHintText.includes("必填"), `Missing required goal hint: ${hiveCheck.goalHintText}`);
    assert.equal(hiveCheck.sheetClosed, true, "Hive sheet close button must dismiss sheet");
    assert.equal(hiveCheck.hasPreflight, true, "Hive sheet must show preflight summary before start");
    assert.equal(hiveCheck.hasStickyCancel, true, "Hive sheet must pin Cancel button in sticky footer");
    assert.equal(hiveCheck.hasBrowse, true);
    assert.equal(hiveCheck.hasCleanup, true);
    assert.ok(hiveCheck.presets >= 1, "Expected at least 1 quick project preset");

    // 3) Navigate to Agent Center -> Capability Lab, WorkBuddy & Qoder multi-mode auth sheet
    const labCheck = await client.eval(`(async () => {
      document.querySelector('[data-nav="agents"]').click();
      await new Promise(r => setTimeout(r, 550));
      const sel = document.getElementById("lab-suite");
      const opts = [...sel.options].map(o => o.value);
      sel.value = "bugfix-v1";
      sel.dispatchEvent(new Event("change", { bubbles: true }));
      await new Promise(r => setTimeout(r, 150));
      const meta = document.getElementById("lab-meta").textContent;
      const hasCompare = !!document.getElementById("lab-compare");
      const primaryTxt = document.getElementById("primary-agents-card")?.textContent || "";
      const hasWorkBuddy = primaryTxt.includes("WorkBuddy");
      const hasQoder = primaryTxt.includes("Qoder");
      // Open Qoder config sheet and verify Region + PAT + ACP transport controls render cleanly
      const qoderRow = [...document.querySelectorAll("#primary-agents-card .group-row")].find((r) => r.textContent.includes("Qoder"));
      qoderRow?.querySelector('[data-act="auth"]')?.click();
      await new Promise(r => setTimeout(r, 180));
      const authOpen = !document.getElementById("agent-auth-sheet").classList.contains("hidden");
      const hasPatRow = !document.getElementById("auth-opt-pat").classList.contains("hidden");
      const hasRegionBar = !document.getElementById("auth-region-wrap").classList.contains("hidden");
      const hasAcpBar = !document.getElementById("auth-transport-wrap").classList.contains("hidden");
      const hasVerifyBtn = !!document.getElementById("btn-auth-sheet-verify");
      document.getElementById("btn-auth-sheet-close")?.click();
      return { opts, meta, hasCompare, hasWorkBuddy, hasQoder, authOpen, hasPatRow, hasRegionBar, hasAcpBar, hasVerifyBtn };
    })()`);
    console.log("[3/5] Capability Lab & Agents:", JSON.stringify(labCheck));
    assert.ok(labCheck.opts.includes("bugfix-v1") && labCheck.opts.includes("addtests-v1"));
    assert.equal(labCheck.hasCompare, true);
    assert.equal(labCheck.hasWorkBuddy, true, "WorkBuddy must appear in Agent Center");
    assert.equal(labCheck.hasQoder, true, "Qoder must appear in Agent Center");
    assert.equal(labCheck.authOpen, true, "Qoder auth sheet must open");
    assert.equal(labCheck.hasPatRow, true, "Qoder PAT option must be visible");
    assert.equal(labCheck.hasRegionBar, true, "Qoder region toggle must be visible");
    assert.equal(labCheck.hasAcpBar, true, "ACP vs CLI transport toggle must be visible");
    assert.equal(labCheck.hasVerifyBtn, true, "Real CLI verify auth button must exist in Auth Sheet");
    assert.ok(labCheck.meta.includes("Bug 修复"), `Unexpected lab meta: ${labCheck.meta}`);

    // 4) Switch across Chat, Companion Planner (NLP live test!), Avatars Hub, API Hub, Skydive, Self-Evolve, Settings
    const navCheck = await client.eval(`(async () => {
      const seen = {};
      for (const v of ["chat", "bots", "companion", "avatars", "apihub", "skydive", "evolve"]) {
        document.querySelector('[data-nav="' + v + '"]').click();
        await new Promise(r => setTimeout(r, 320));
        seen[v] = !document.getElementById("view-" + v).classList.contains("hidden");
      }
      document.querySelector('[data-nav="bots"]').click();
      await new Promise(r => setTimeout(r, 220));
      const noDoubleBotSidebar = !document.querySelector(".bots-left-pane");
      const hasMoreToggle = !!document.getElementById("btn-sb-more-toggle");
      const hasRealJsQr = typeof window.jsQR === "function";
      const hasBotOnboardCta = !!document.getElementById("btn-bot-create-cta");
      document.getElementById("btn-bot-create-cta")?.click();
      await new Promise(r => setTimeout(r, 200));
      const botWizardOpts = document.querySelectorAll(".bot-wiz-opt").length;
      document.querySelector('[data-wiz-goal="work"]')?.click();
      await new Promise(r => setTimeout(r, 180));
      const hasBotStep2Create = !!document.getElementById("btn-bot-wiz-create");
      const hasBotWsBrowse = !!document.getElementById("btn-bot-wiz-browse");
      const hasBotNameMsg = !!document.getElementById("bot-wiz-name-msg");
      const hasBotWsMsg = !!document.getElementById("bot-wiz-ws-msg");
      document.getElementById("btn-bot-wiz-cancel2")?.click();
      // Live POST /api/bots + DELETE cleanup regression test
      const botCreated = await fetch("/api/bots", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ name: "Smoke测试Bot", goal_category: "work", agent_id: "elara" }),
      }).then((r) => r.json()).catch(() => ({}));
      const botCreateOk = Boolean(botCreated?.ok && botCreated?.bot?.id);
      if (botCreated?.bot?.id) {
        await fetch("/api/bots/" + encodeURIComponent(botCreated.bot.id), { method: "DELETE" }).catch(() => {});
        if (botCreated?.conversation?.id) {
          await fetch("/api/conversations/" + encodeURIComponent(botCreated.conversation.id), { method: "DELETE" }).catch(() => {});
        }
      }
      // Verify Model Sheet renders per-engine models & quota container
      const hasEngineModelsWrap = !!document.getElementById("sheet-engine-models-wrap");
      document.querySelector('[data-nav="avatars"]').click();
      await new Promise(r => setTimeout(r, 900));
      const avCards = document.querySelectorAll("#av-grid .av-card").length;
      const brandSrc = document.querySelector("#btn-brand-home .brand-avatar")?.getAttribute("src") || "";
      const brandUsesHeadshot = brandSrc.includes("_head") || brandSrc.includes("/icon");
      const hasFullBodyStage = !!document.getElementById("av-stage-wrap");
      const hasLive2dDropzone = !!document.getElementById("av-dz-l2d");
      const hasForgeBtn = !!document.getElementById("btn-av-forge-rig");
      const hasGenQIconBtn = !!document.getElementById("btn-av-gen-qicon");
      const hasUploadQIconBtn = !!document.getElementById("btn-av-upload-qicon");
      const hasQIconDropzone = !!document.getElementById("av-dz-qicon");
      const hasRigModal = !!document.getElementById("rig-studio-modal");
      const specRes = await fetch("/api/live2d/spec").then((r) => r.json()).catch(() => ({}));
      const live2dSpecOk = Array.isArray(specRes?.slots) && specRes.slots.length === 13 && Array.isArray(specRes?.pipeline?.stages) && specRes.pipeline.stages.length === 4;
      const tabsEl = document.querySelector(".av-stage-tabs");
      const tabsHeight = tabsEl ? Math.round(tabsEl.getBoundingClientRect().height) : 0;
      const live2dState = document.getElementById("av-stage-wrap")?.dataset?.live2dState || "";
      const hasCallStage = !!document.getElementById("call-stage");
      const hasCall3d = !!document.getElementById("call-3d-canvas");
      const hasVoiceCallBtn = !!document.getElementById("btn-chat-voice-call");
      const hasVideoCallBtn = !!document.getElementById("btn-chat-video-call");
      const fileAccept = document.getElementById("chat-img-file")?.getAttribute("accept") || "";
      document.querySelector('[data-nav="companion"]').click();
      await new Promise(r => setTimeout(r, 200));
      const hasCortexBtn = !!document.getElementById("btn-cortex-compress");
      const inp = document.getElementById("pln-quick-input");
      inp.value = "今天晚上张老师的现代分析技术上课时间提前20分钟，晚上18：40上课 记得带笔和纸";
      inp.dispatchEvent(new Event("input", { bubbles: true }));
      await new Promise(r => setTimeout(r, 100));
      const nlpPreview = document.getElementById("pln-nlp-preview")?.textContent || "";
      inp.value = "";
      inp.dispatchEvent(new Event("input", { bubbles: true }));
      const evoCards = document.querySelectorAll("#evo-repo-grid .evo-repo-card").length;
      const hasAuthSheet = !!document.getElementById("agent-auth-sheet");
      const hasOtaSheet = !!document.getElementById("ota-update-sheet");
      const hasMinimalVoiceDock = !!document.getElementById("voice-overlay") && !document.getElementById("voice-sky-orb");
      const hasFetchModelsBtn = !!document.getElementById("btn-hub-fetch-models");
      document.querySelector('[data-nav="skydive"]').click();
      await new Promise(r => setTimeout(r, 200));
      document.querySelector('#sky-target-seg [data-sky-target="phone"]').click();
      await new Promise(r => setTimeout(r, 200));
      const phonePaneVisible = !document.getElementById("sky-phone-pane").classList.contains("hidden");
      document.getElementById("btn-nav-settings").click();
      await new Promise(r => setTimeout(r, 350));
      seen.settings = !document.getElementById("view-settings").classList.contains("hidden");
      const hasLanDiag = !!document.getElementById("lan-diag-box");
      const hasAdbBtn = !!document.getElementById("btn-lan-adb-reverse");
      const hasModulesCard = !!document.getElementById("set-modules-list");
      const modInp = document.querySelector('#set-modules-list input[data-module-toggle="mobile_pilot"]');
      let moduleToggleRoundtrip = false;
      if (modInp) {
        modInp.checked = false;
        modInp.dispatchEvent(new Event("change", { bubbles: true }));
        await new Promise(r => setTimeout(r, 320));
        const hiddenOff = document.querySelector('.sb-nav-btn[data-nav="pilot"]')?.classList.contains("hidden");
        const modInp2 = document.querySelector('#set-modules-list input[data-module-toggle="mobile_pilot"]');
        if (modInp2) {
          modInp2.checked = true;
          modInp2.dispatchEvent(new Event("change", { bubbles: true }));
          await new Promise(r => setTimeout(r, 320));
        }
        const visibleBack = !document.querySelector('.sb-nav-btn[data-nav="pilot"]')?.classList.contains("hidden");
        moduleToggleRoundtrip = Boolean(hiddenOff && visibleBack);
      }
      return {
        seen, evoCards, avCards, brandUsesHeadshot, hasFullBodyStage, hasLive2dDropzone, hasForgeBtn, hasGenQIconBtn, hasUploadQIconBtn, hasQIconDropzone, hasRigModal, live2dSpecOk, tabsHeight, hasLanDiag, hasAdbBtn, hasModulesCard, moduleToggleRoundtrip, noDoubleBotSidebar, hasMoreToggle, hasRealJsQr, botCreateOk, hasEngineModelsWrap, hasBotOnboardCta, botWizardOpts, hasBotStep2Create, hasBotWsBrowse, hasBotNameMsg, hasBotWsMsg, live2dState, hasCallStage, hasCall3d, hasVoiceCallBtn, hasVideoCallBtn,
        hasCortexBtn, hasFetchModelsBtn,
        universalAcceptOk: fileAccept.includes(".pdf") && fileAccept.includes("video/*") && fileAccept.includes("audio/*"),
        hasAuthSheet, hasOtaSheet, hasMinimalVoiceDock,
        nlpOk: nlpPreview.includes("18:40") && nlpPreview.includes("今晚"), phonePaneVisible,
      };
    })()`);
    console.log("[4/5] Multi-View Navigation:", JSON.stringify(navCheck));
    assert.deepEqual(navCheck.seen, { chat: true, bots: true, companion: true, avatars: true, apihub: true, skydive: true, evolve: true, settings: true });
    assert.equal(navCheck.noDoubleBotSidebar, true, "Bots view must not have a redundant double left sidebar");
    assert.equal(navCheck.hasMoreToggle, true, "ChatGPT-style collapsible More nav drawer must exist");
    assert.equal(navCheck.hasRealJsQr, true, "Real vendored jsQR decoder function must load");
    assert.equal(navCheck.botCreateOk, true, "POST /api/bots must create a Bot successfully");
    assert.equal(navCheck.hasEngineModelsWrap, true, "Per-engine models & credits container must exist in Model Sheet");
    assert.equal(navCheck.hasBotOnboardCta, true, "Bot onboarding CTA button must render");
    assert.equal(navCheck.botWizardOpts, 4, "Conversational Bot wizard must show 4 quick choices");
    assert.equal(navCheck.hasBotStep2Create, true, "Bot wizard Step 2 creation button must render");
    assert.equal(navCheck.hasBotWsBrowse, true, "Bot wizard Step 2 must include visual folder picker button");
    assert.equal(navCheck.hasBotNameMsg, true, "Bot wizard Step 2 must include live duplicate-name check container");
    assert.equal(navCheck.hasBotWsMsg, true, "Bot wizard Step 2 must include live workspace validity check container");
    assert.equal(navCheck.hasAdbBtn, true, "Settings LAN Doctor USB adb reverse button must render");
    assert.equal(navCheck.hasModulesCard, true, "Settings Feature Modules Center must render");
    assert.equal(navCheck.moduleToggleRoundtrip, true, "Toggling mobile_pilot must hide & restore sidebar nav live");
    assert.ok(navCheck.evoCards >= 10, `Expected curated evolve repos, got ${navCheck.evoCards}`);
    assert.ok(navCheck.avCards >= 3, `Expected built-in Digital Humans, got ${navCheck.avCards}`);
    assert.equal(navCheck.brandUsesHeadshot, true, "Sidebar brand icon must use crisp close-up headshot");
    assert.equal(navCheck.hasFullBodyStage, true, "Triple-mode full-body Live2D / 3D avatar stage must exist");
    assert.equal(navCheck.hasLive2dDropzone, true, "Refined studio Live2D .zip upload dropzone must exist");
    assert.equal(navCheck.hasForgeBtn, true, "Single-image auto Live2D forge button must exist");
    assert.equal(navCheck.hasGenQIconBtn, true, "AI Q-version icon generator button must exist");
    assert.equal(navCheck.hasUploadQIconBtn, true, "Custom Q-version icon upload button must exist");
    assert.equal(navCheck.hasQIconDropzone, true, "Create studio Q-icon dropzone must exist");
    assert.equal(navCheck.hasRigModal, true, "Fullscreen 3-column Live2D Studio modal must exist");
    assert.equal(navCheck.live2dSpecOk, true, "/api/live2d/spec must return 13 canonical slots and 4 pipeline stages");
    assert.ok(navCheck.tabsHeight > 0 && navCheck.tabsHeight <= 52, `4-tab bar must stay on 1 single row, got height=${navCheck.tabsHeight}px`);
    assert.equal(navCheck.hasLanDiag, true, "LAN firewall doctor strip must exist in Settings");
    assert.equal(navCheck.hasCallStage, true, "Fullscreen Live Voice/Video Call stage must exist");
    assert.equal(navCheck.hasCall3d, true, "Call stage 3D full-body canvas must exist");
    assert.equal(navCheck.hasCortexBtn, true, "ELARA Cortex global memory compress button must exist");
    assert.equal(navCheck.hasFetchModelsBtn, true, "Universal API Hub auto-fetch models button must exist");
    assert.equal(navCheck.hasVoiceCallBtn, true, "Chat voice call trigger must exist");
    assert.equal(navCheck.hasVideoCallBtn, true, "Chat video call trigger must exist");
    assert.equal(navCheck.universalAcceptOk, true, "Chat uploader must accept docs, video & audio");
    assert.equal(navCheck.hasAuthSheet, true, "DSH-Go agent auth sheet must exist");
    assert.equal(navCheck.hasOtaSheet, true, "DSH-Go OTA update sheet must exist");
    assert.equal(navCheck.hasMinimalVoiceDock, true, "Minimalist voice dock must exist without legacy blocking orb");
    assert.equal(navCheck.nlpOk, true, "Chinese NLP planner must parse 18:40 & 今晚 live");
    assert.equal(navCheck.phonePaneVisible, true, "Skydive phone self-control pane must open");

    // 5) 1024x640 compact laptop check (Skydive controls above fold + Model Sheet Esc close + Bot cancel) & Mobile 390px
    await client.send("Emulation.setDeviceMetricsOverride", {
      width: 1024,
      height: 640,
      deviceScaleFactor: 1,
      mobile: false,
    });
    const laptopCheck = await client.eval(`(async () => {
      document.querySelector('[data-nav="skydive"]').click();
      await new Promise(r => setTimeout(r, 250));
      const watchRect = document.getElementById("btn-sky-watch")?.getBoundingClientRect();
      const estopRect = document.getElementById("btn-sky-estop")?.getBoundingClientRect();
      const skyAboveFold = Boolean(watchRect && estopRect && watchRect.bottom <= 640 && estopRect.bottom <= 640);
      // Verify left sidebar .sb-scroll-body actually scrolls when "更多功能" is expanded at 1024x640!
      const moreBtn = document.getElementById("btn-sb-more-toggle");
      const moreMenu = document.getElementById("sb-nav-more");
      if (moreMenu?.classList.contains("collapsed")) moreBtn?.click();
      await new Promise(r => setTimeout(r, 220));
      const sbSc = document.getElementById("sb-scroll-body");
      let sbScrollable = false;
      if (sbSc) {
        const beforeTop = sbSc.scrollTop;
        sbSc.scrollTop = 180;
        sbScrollable = sbSc.scrollHeight > sbSc.clientHeight && sbSc.scrollTop > beforeTop;
        sbSc.scrollTop = 0;
      }
      // Verify Model Sheet opens with quick engine strip at top, has unified 1M context, & closes via Esc
      document.querySelector('[data-nav="chat"]').click();
      await new Promise(r => setTimeout(r, 200));
      // Open right inspector at 1024x640 and check stacked permission explanation width >= 200px + scrollability
      document.getElementById("btn-inspector-toggle")?.click();
      await new Promise(r => setTimeout(r, 220));
      const permExplainRect = document.getElementById("insp-perm-explain")?.getBoundingClientRect();
      const permExplainWidth = permExplainRect ? Math.round(permExplainRect.width) : 0;
      const permExplainHasDetail = (document.getElementById("insp-perm-explain")?.textContent || "").includes("读写");
      const hasInspEngineRow = !!document.getElementById("insp-row-engine");
      const inspBody = document.getElementById("insp-body-info");
      let inspScrollable = false;
      if (inspBody) {
        inspBody.scrollTop = 120;
        inspScrollable = inspBody.scrollHeight > inspBody.clientHeight && inspBody.scrollTop > 0;
        inspBody.scrollTop = 0;
      }
      document.getElementById("drawer-backdrop")?.click();
      await new Promise(r => setTimeout(r, 150));
      document.getElementById("btn-model-capsule")?.click();
      await new Promise(r => setTimeout(r, 150));
      const modelOpened = !document.getElementById("model-sheet").classList.contains("hidden");
      const quickEngines = document.querySelectorAll("#sheet-agents-quick .sheet-eng-pill").length;
      const dsModelsTxt = document.getElementById("sheet-ds-models")?.textContent || "";
      const no105Dup = !dsModelsTxt.includes("1.05M");
      window.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true }));
      await new Promise(r => setTimeout(r, 120));
      const modelClosedByEsc = document.getElementById("model-sheet").classList.contains("hidden");
      // Verify unified Active-Now card renders in both API Hub and Agent Center
      document.querySelector('[data-nav="apihub"]').click();
      await new Promise(r => setTimeout(r, 200));
      const hasHubActiveNow = (document.getElementById("hub-active-now")?.textContent || "").length > 10;
      // Verify Goal preview sheet opens & closes via Esc without creating orphan goal
      document.querySelector('[data-nav="companion"]').click();
      await new Promise(r => setTimeout(r, 220));
      const compScrollTop = Math.round(document.querySelector("#view-companion .scroll-view")?.scrollTop || 0);
      document.querySelector('#cmp-tab-bar [data-cmp-tab="goals"]')?.click();
      await new Promise(r => setTimeout(r, 180));
      document.querySelector('#cmp-goal-areas [data-new-area="career"]')?.click();
      await new Promise(r => setTimeout(r, 180));
      const goalSheetOpened = !document.getElementById("goal-preview-sheet").classList.contains("hidden");
      const goalHasMilestones = (document.getElementById("gp-milestones")?.value || "").length > 10;
      window.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true }));
      await new Promise(r => setTimeout(r, 120));
      const goalSheetClosedByEsc = document.getElementById("goal-preview-sheet").classList.contains("hidden");
      // Verify fresh entry to Agents resets scrollTop to 0 and shows unified Active-Now card
      document.querySelector('[data-nav="agents"]').click();
      await new Promise(r => setTimeout(r, 260));
      const agentsScrollTop = Math.round(document.querySelector("#view-agents .scroll-view")?.scrollTop || 0);
      const hasAgentsActiveNow = (document.getElementById("agents-active-now")?.textContent || "").length > 10;
      // Verify Avatars always shows Cubism requirement hint
      document.querySelector('[data-nav="avatars"]').click();
      await new Promise(r => setTimeout(r, 250));
      const hasCubismHint = !!document.querySelector(".av-cubism-hint");
      const overflow1024 = document.documentElement.scrollWidth - window.innerWidth;
      return { skyAboveFold, sbScrollable, inspScrollable, hasInspEngineRow, quickEngines, hasHubActiveNow, hasAgentsActiveNow, permExplainWidth, permExplainHasDetail, modelOpened, no105Dup, modelClosedByEsc, goalSheetOpened, goalHasMilestones, goalSheetClosedByEsc, compScrollTop, agentsScrollTop, hasCubismHint, overflow1024 };
    })()`);
    console.log("[4.5/5] Laptop 1024x640 Audit:", JSON.stringify(laptopCheck));
    assert.equal(laptopCheck.skyAboveFold, true, "Skydive watch & E-stop must be visible above 640px fold");
    assert.equal(laptopCheck.sbScrollable, true, "Left sidebar .sb-scroll-body must scroll smoothly when expanded at 1024x640");
    assert.equal(laptopCheck.inspScrollable, true, "Right inspector .inspector-body must scroll smoothly at 1024x640");
    assert.equal(laptopCheck.hasInspEngineRow, true, "Right inspector must explicitly show active engine & billing row");
    assert.ok(laptopCheck.quickEngines >= 1, "Model sheet must show quick engine strip at top");
    assert.equal(laptopCheck.hasHubActiveNow, true, "API Hub must show unified Active-Now banner");
    assert.equal(laptopCheck.hasAgentsActiveNow, true, "Agent Center must show unified Active-Now banner");
    assert.ok(laptopCheck.permExplainWidth >= 200, `Right inspector permission block must be full-width (>=200px) at 1024x640, got ${laptopCheck.permExplainWidth}px`);
    assert.equal(laptopCheck.permExplainHasDetail, true, "Permission explanation must clearly state 读写/命令/联网 boundaries");
    assert.equal(laptopCheck.modelOpened, true, "Model sheet must open");
    assert.equal(laptopCheck.no105Dup, true, "DeepSeek Flash model row must display unified 1M instead of 1.05M");
    assert.equal(laptopCheck.modelClosedByEsc, true, "Escape key must close Model sheet");
    assert.equal(laptopCheck.goalSheetOpened, true, "Long-term goal preview sheet must open on clicking an area card");
    assert.equal(laptopCheck.goalHasMilestones, true, "Goal preview sheet must prefill milestone breakdown before saving");
    assert.equal(laptopCheck.goalSheetClosedByEsc, true, "Escape key must close Goal preview sheet");
    assert.equal(laptopCheck.compScrollTop, 0, "Fresh nav into Companion Planner must start at scrollTop=0");
    assert.equal(laptopCheck.agentsScrollTop, 0, "Fresh nav into Agent Center must start at scrollTop=0");
    assert.equal(laptopCheck.hasCubismHint, true, "Avatars hero must always display Cubism prerequisite & import entry");
    assert.ok(laptopCheck.overflow1024 <= 2, `1024px horizontal overflow: ${laptopCheck.overflow1024}px`);

    await client.send("Emulation.setDeviceMetricsOverride", {
      width: 390,
      height: 844,
      deviceScaleFactor: 2,
      mobile: true,
    });
    const mobCheck = await client.eval(`(async () => {
      document.getElementById("btn-brand-home").click();
      await new Promise(r => setTimeout(r, 250));
      const homeOverflow = document.documentElement.scrollWidth - window.innerWidth;
      const homeVisible = !document.getElementById("view-home").classList.contains("hidden");
      // Check Agent Center on 390px phone: ZERO button/text horizontal overlap!
      window.__elaraOpenView?.("agents");
      await new Promise(r => setTimeout(r, 320));
      const agentOverlapCount = (() => {
        let bad = 0;
        for (const row of document.querySelectorAll("#primary-agents-card .is-agent-row")) {
          const mainR = row.querySelector(".agent-row-main")?.getBoundingClientRect();
          const actsR = row.querySelector(".agent-row-acts")?.getBoundingClientRect();
          if (mainR && actsR && actsR.top < mainR.bottom - 2) bad++;
        }
        return bad;
      })();
      const activeCardStacked = (() => {
        const card = document.getElementById("agents-active-now");
        const l = card?.querySelector(".active-now-left")?.getBoundingClientRect();
        const a = card?.querySelector(".active-now-acts")?.getBoundingClientRect();
        return Boolean(l && a && a.top >= l.bottom - 2);
      })();
      // Check Self-Evolution 4-step pipeline + category pills on 390px
      window.__elaraOpenView?.("evolve");
      await new Promise(r => setTimeout(r, 280));
      const evoSteps = document.querySelectorAll("#evo-pipeline-bar .evo-step").length;
      const evoCats = document.querySelectorAll("#evo-cat-bar .evo-cat-pill").length;
      const evoOverflow = document.documentElement.scrollWidth - window.innerWidth;
      // Check Bots mobile layout on 390px
      window.__elaraOpenView?.("bots");
      await new Promise(r => setTimeout(r, 220));
      const botsOverflow = document.documentElement.scrollWidth - window.innerWidth;
      // Check Chat mobile 390px topbar: title readable (not crushed to '新..'), route hidden, zero overflow
      window.__elaraOpenView?.("chat");
      await new Promise(r => setTimeout(r, 240));
      const chatOverflow = document.documentElement.scrollWidth - window.innerWidth;
      const chatTitleW = Math.round(document.getElementById("st-title")?.getBoundingClientRect()?.width || 0);
      const chatRouteHidden = getComputedStyle(document.getElementById("st-route")).display === "none";
      const hasChatAuthWarnBar = !!document.getElementById("chat-auth-warn-bar");
      // Check Settings page on 390px (APK relay card + backup card + mobile-stack-row)
      document.getElementById("btn-nav-settings")?.click();
      await new Promise(r => setTimeout(r, 280));
      const settingsOverflow = document.documentElement.scrollWidth - window.innerWidth;
      const hasApkCachePill = !!document.getElementById("apk-cache-pill");
      const hasBackupCard = !!document.getElementById("set-backup-card") && !!document.getElementById("btn-backup-now");
      // Check DSH-Go minimalist Host Link Sheet on 390px
      document.getElementById("btn-nav-host")?.click();
      await new Promise(r => setTimeout(r, 200));
      const hostSheetOpen = !document.getElementById("host-link-sheet")?.classList.contains("hidden");
      const hostSheetOverflow = document.documentElement.scrollWidth - window.innerWidth;
      document.getElementById("btn-hl-close")?.click();
      await new Promise(r => setTimeout(r, 120));
      const hostSheetClosed = Boolean(document.getElementById("host-link-sheet")?.classList.contains("hidden"));
      // Check Mobile Pilot view + RTX 5080 training progress panel on 390px
      document.querySelector('[data-nav="pilot"]')?.click();
      await new Promise(r => setTimeout(r, 350));
      const pilotVisible = !document.getElementById("view-pilot")?.classList.contains("hidden");
      const pilotHasProg = !!document.getElementById("mp-prog-fill");
      const pilotOverflow = document.documentElement.scrollWidth - window.innerWidth;
      return {
        overflow: Math.max(homeOverflow, evoOverflow, botsOverflow, chatOverflow, settingsOverflow, hostSheetOverflow, pilotOverflow),
        homeVisible,
        agentOverlapCount,
        activeCardStacked,
        evoSteps,
        evoCats,
        chatTitleW,
        chatRouteHidden,
        hasChatAuthWarnBar,
        hasApkCachePill,
        hasBackupCard,
        hostSheetOpen,
        hostSheetClosed,
        pilotVisible,
        pilotHasProg,
      };
    })()`);
    console.log("[5/5] Mobile 390px:", JSON.stringify(mobCheck));
    assert.equal(mobCheck.homeVisible, true);
    assert.equal(mobCheck.agentOverlapCount, 0, `Mobile Agent rows must have 0 button/text overlap, got ${mobCheck.agentOverlapCount}`);
    assert.equal(mobCheck.activeCardStacked, true, "Mobile Active-Now card must stack vertically cleanly");
    assert.equal(mobCheck.evoSteps, 4, "Self-Evolution must display 4-step pipeline stepper");
    assert.ok(mobCheck.evoCats >= 2, `Self-Evolution must render category filter pills, got ${mobCheck.evoCats}`);
    assert.ok(mobCheck.chatTitleW >= 40, `Mobile chat title must not be crushed (<40px), got ${mobCheck.chatTitleW}px`);
    assert.equal(mobCheck.chatRouteHidden, true, "Duplicate #st-route must hide on 390px mobile chat topbar");
    assert.equal(mobCheck.hasChatAuthWarnBar, true, "Proactive chat auth expiry banner must exist");
    assert.equal(mobCheck.hasApkCachePill, true, "Settings APK cache pill must exist");
    assert.equal(mobCheck.hasBackupCard, true, "Settings offline backup card must exist");
    assert.equal(mobCheck.hostSheetOpen, true, "Host Link Sheet must open on 390px mobile");
    assert.equal(mobCheck.hostSheetClosed, true, "Host Link Sheet must close cleanly");
    assert.equal(mobCheck.pilotVisible, true, "Mobile Pilot view must open cleanly on 390px");
    assert.equal(mobCheck.pilotHasProg, true, "Mobile Pilot must render live training progress bar");
    assert.ok(mobCheck.overflow <= 2, `Mobile horizontal overflow: ${mobCheck.overflow}px`);

    // Final check for runtime JS exceptions & 4xx/5xx local responses
    for (const ev of client.events) {
      if (ev.method === "Runtime.exceptionThrown") {
        const d = ev.params?.exceptionDetails || {};
        const txt = JSON.stringify(d.exception?.description || d.text || ev.params);
        if (!consoleErrors.includes(txt)) consoleErrors.push(txt);
      }
    }
    assert.equal(consoleErrors.length, 0, `Runtime JS errors: ${consoleErrors.join("; ")}`);
    assert.equal(failedUrls.length, 0, `Failed HTTP assets: ${failedUrls.join("; ")}`);
    console.log("ALL 5/5 ELARA Omni Browser E2E Smoke Checks PASSED!");
  } finally {
    if (client) client.close();
    try { proc.kill(); } catch {}
    await pause(300);
    try { fs.rmSync(profileDir, { recursive: true, force: true }); } catch {}
  }
}

main().catch((err) => {
  console.error("BROWSER SMOKE FAILED:", err);
  process.exit(1);
});
