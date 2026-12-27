/* ELARA Omni — Mobile <-> PC Host Linkage, QR Scanner & 6-Digit PIN / 1-Click Pairing */
"use strict";

window.createHostLink = function ({
  $, api, esc, state, toast, closeOverlays, setView, openFeatureSubpage, bootstrap,
}) {
  let hlQrStream = null;
  let hlQrTimer = null;
  let hlConnecting = false;
  let activePairRid = "";
  let pairPollTimer = null;

  const loadSavedHosts = () => {
    try { return JSON.parse(localStorage.getItem("elara_hosts") || "[]"); } catch { return []; }
  };
  const saveSavedHosts = (list) => localStorage.setItem("elara_hosts", JSON.stringify(list));

  function stopHostQr() {
    if (hlQrTimer) { clearInterval(hlQrTimer); hlQrTimer = null; }
    if (hlQrStream) { hlQrStream.getTracks().forEach((t) => t.stop()); hlQrStream = null; }
    if ($("hl-qr-video")) $("hl-qr-video").srcObject = null;
    $("hl-qr-box")?.classList.add("hidden");
  }

  function decodeQrFromCanvas(canvas) {
    if (typeof window.jsQR !== "function") return "";
    const ctx = canvas.getContext("2d", { willReadFrequently: true });
    if (!ctx) return "";
    const data = ctx.getImageData(0, 0, canvas.width, canvas.height);
    const hit = window.jsQR(data.data, data.width, data.height, { inversionAttempts: "attemptBoth" });
    return hit && hit.data ? String(hit.data) : "";
  }

  async function handleDecodedQrPayload(rawValue) {
    const cleaned = String(rawValue || "").trim();
    if (!cleaned || hlConnecting) return;
    hlConnecting = true;
    stopHostQr();
    try {
      if ($("hl-status")) $("hl-status").textContent = `✓ 已识别二维码：${cleaned.slice(0, 64)}，正在连接…`;
      toast("✓ 已识别二维码，正在连接电脑主机…", "ok");
      await connectPcHostUrl(cleaned);
    } finally {
      hlConnecting = false;
    }
  }

  async function connectPcHostUrl(rawUrl, label = "我的 Windows 主机") {
    const cleaned = String(rawUrl || "").trim();
    if (!cleaned) { if ($("hl-status")) $("hl-status").textContent = "请先扫码或输入电脑地址"; return; }
    let u;
    try { u = new URL(cleaned.includes("://") ? cleaned : `http://${cleaned}`); } catch {
      if ($("hl-status")) $("hl-status").textContent = "❌ 地址格式不正确";
      return;
    }
    let tok = u.searchParams.get("token") || "";
    if (!tok) {
      const prev = loadSavedHosts().find((h) => h.token);
      if (prev) tok = prev.token;
    }
    const fullUrl = tok ? `${u.origin}/?token=${encodeURIComponent(tok)}` : u.origin;
    if ($("hl-status")) $("hl-status").textContent = `正在连接 ${u.origin} …`;
    try {
      let d = null;
      if (window.ElaraNet?.httpGetJson) {
        try {
          const raw = JSON.parse(window.ElaraNet.httpGetJson(`${u.origin}/api/health`, "{}"));
          if (raw && raw.ok && raw.body) d = JSON.parse(raw.body);
        } catch {}
      }
      if (!d) {
        const ctrl = new AbortController();
        const tm = setTimeout(() => ctrl.abort(), 4500);
        try {
          const r = await fetch(`${u.origin}/api/health`, { cache: "no-store", signal: ctrl.signal });
          d = await r.json();
        } finally {
          clearTimeout(tm);
        }
      }
      if (!d || !d.ok) throw new Error("主机未响应（请点电脑「设置 → 一键放行局域网端口 8765/8769」）");
      const list = loadSavedHosts().filter((h) => h.origin !== u.origin);
      list.unshift({ name: label, origin: u.origin, token: tok, fullUrl, version: d.version || "" });
      saveSavedHosts(list.slice(0, 6));
      try { window.ElaraPhone?.configurePcBridge?.(u.origin, tok); } catch {}
      stopHostQr();
      toast(`已连接电脑主机 v${d.version || ""}，正在切换…`, "ok");
      location.href = fullUrl;
    } catch {
      if ($("hl-status")) $("hl-status").textContent = `❌ 无法连接 ${u.origin}（可能电脑 IP 已变化，点「📡 搜局域网主机」自动找回）`;
    }
  }

  function renderSavedHostsInSheet() {
    const box = $("hl-saved-list");
    if (!box) return;
    const hosts = loadSavedHosts();
    if (!hosts.length) {
      box.innerHTML = '<div class="group-row no-ico"><div class="row-sub">暂无已保存主机，点上方「扫一扫配对」或「搜附近主机」即可快速连接。</div></div>';
      return;
    }
    box.innerHTML = "";
    for (const h of hosts) {
      const row = document.createElement("div");
      row.className = "group-row";
      row.innerHTML = `<span class="ico-badge ico-slate" style="width:34px;height:34px;border-radius:10px;"><svg viewBox="0 0 24 24" style="width:16px;height:16px;"><rect x="2" y="3" width="20" height="14" rx="2"/><path d="M8 21h8M12 17v4"/></svg></span><div class="row-body"><div class="row-title" style="font-size:14px;">${esc(h.name)} ${h.version ? `<span class="tag-pill">v${esc(h.version)}</span>` : ""}</div><div class="row-sub">${esc(h.origin)}</div></div><div class="row-tail"><button class="act-pill neutral" style="height:28px;font-size:12px;" data-hl-del="1">移除</button><button class="act-pill primary" style="height:28px;font-size:12px;" data-hl-enter="1">连接</button></div>`;
      row.querySelector("[data-hl-enter]").onclick = () => connectPcHostUrl(h.fullUrl, h.name);
      row.querySelector("[data-hl-del]").onclick = () => {
        saveSavedHosts(loadSavedHosts().filter((x) => x.origin !== h.origin));
        renderSavedHostsInSheet();
      };
      box.appendChild(row);
    }
  }

  function renderDiscoveredLanHosts(list, manual) {
    if (!list.length) {
      if (manual && $("hl-status")) $("hl-status").textContent = "未发现同 Wi-Fi 电脑主机，请确认电脑已运行 ELARA Omni。";
      return;
    }
    $("hl-lan-card")?.classList.remove("hidden");
    const box = $("hl-lan-list");
    box.innerHTML = "";
    for (const h of list) {
      const r = document.createElement("div");
      r.className = "group-row";
      r.innerHTML = `<span class="ico-badge ico-blue" style="width:34px;height:34px;border-radius:10px;"><svg viewBox="0 0 24 24" style="width:16px;height:16px;"><rect x="2" y="3" width="20" height="14" rx="2"/><path d="M8 21h8M12 17v4"/></svg></span><div class="row-body"><div class="row-title" style="font-size:14px;">${esc(h.host || "Windows 主机")} ${h.version ? `<span class="tag-pill ok">v${esc(h.version)}</span>` : ""}</div><div class="row-sub">${esc(h.lan_url)}</div></div><button class="act-pill primary" style="height:30px;font-size:12.5px;">连接</button>`;
      r.querySelector("button").onclick = () => connectPcHostUrl(h.lan_url, h.host || "Windows 主机");
      box.appendChild(r);
    }
    if (manual && $("hl-status")) $("hl-status").textContent = `✓ 发现 ${list.length} 台电脑主机，点「一键直连」免输登录！`;
  }

  function scanLanHostsInSheet({ manual = false } = {}) {
    if (!window.ElaraSystemBars?.discoverLanHostsAsync && !window.ElaraSystemBars?.discoverLanHostsJson) {
      if (manual && $("hl-status")) $("hl-status").textContent = "请在 Android App 中使用局域网自动发现。";
      return;
    }
    if (manual && $("hl-status")) $("hl-status").textContent = "📡 正在扫描同 Wi-Fi 下的电脑主机…";
    if (window.ElaraSystemBars.discoverLanHostsAsync) {
      const rid = `lan_${Date.now()}`;
      window.__elaraLanCb = (id, raw) => {
        if (id !== rid) return;
        try { renderDiscoveredLanHosts(JSON.parse(raw || "[]"), manual); } catch {}
      };
      window.ElaraSystemBars.discoverLanHostsAsync(rid);
      return;
    }
    setTimeout(() => {
      try { renderDiscoveredLanHosts(JSON.parse(window.ElaraSystemBars.discoverLanHostsJson() || "[]"), manual); } catch {}
    }, 60);
  }

  async function launchHostQrCamera() {
    if (window.ElaraSystemBars?.hasCameraPermission && !window.ElaraSystemBars.hasCameraPermission()) {
      window.__elaraCameraPermResult = (granted) => {
        window.__elaraCameraPermResult = null;
        if (granted) launchHostQrCamera();
        else if ($("hl-status")) $("hl-status").textContent = "未授予相机权限，可使用「🖼 相册截图扫码」或「📡 搜局域网主机」。";
      };
      window.ElaraSystemBars.requestCameraPermission();
      if ($("hl-status")) $("hl-status").textContent = "请在系统弹窗中允许相机权限…";
      return;
    }
    stopHostQr();
    $("hl-qr-box")?.classList.remove("hidden");
    if ($("hl-qr-status")) $("hl-qr-status").textContent = "正在启动相机…";
    if (!navigator.mediaDevices?.getUserMedia) {
      if ($("hl-qr-status")) $("hl-qr-status").textContent = "当前环境不支持网页相机，请点「🖼 相册截图扫码」。";
      return;
    }
    try {
      hlQrStream = await navigator.mediaDevices.getUserMedia({
        video: { facingMode: { ideal: "environment" }, width: { ideal: 960 }, height: { ideal: 960 } },
        audio: false,
      });
      const video = $("hl-qr-video");
      video.srcObject = hlQrStream;
      await video.play();
      const det = ("BarcodeDetector" in window) ? new window.BarcodeDetector({ formats: ["qr_code"] }) : null;
      if ($("hl-qr-status")) $("hl-qr-status").textContent = "将电脑配对二维码放入方框内自动识别…";
      const canvas = $("hl-qr-canvas");
      hlQrTimer = setInterval(async () => {
        if (hlConnecting || video.readyState < 2 || !video.videoWidth) return;
        try {
          if (det) {
            const codes = await det.detect(video);
            if (codes && codes.length && codes[0].rawValue) {
              handleDecodedQrPayload(codes[0].rawValue);
              return;
            }
          }
        } catch {}
        try {
          const w = Math.min(640, video.videoWidth);
          const h = Math.round((video.videoHeight / video.videoWidth) * w);
          canvas.width = w; canvas.height = h;
          canvas.getContext("2d", { willReadFrequently: true }).drawImage(video, 0, 0, w, h);
          const found = decodeQrFromCanvas(canvas);
          if (found) handleDecodedQrPayload(found);
        } catch {}
      }, 240);
    } catch {
      stopHostQr();
      if ($("hl-status")) $("hl-status").textContent = "启动相机失败，请改用「🖼 相册截图扫码」或「📡 搜局域网主机」。";
    }
  }

  function openHostLinkSheet() {
    closeOverlays();
    const isSa = Boolean(window.__ELARA_STANDALONE__);
    if ($("hl-mode-title")) $("hl-mode-title").textContent = isSa ? "手机独立运行中" : "已联动电脑主机";
    if ($("hl-mode-sub")) {
      $("hl-mode-sub").textContent = isSa
        ? "离线独立全功能模式 · 扫码随时连接电脑"
        : `${location.host || location.origin} · 运行中`;
    }
    $("btn-hl-standalone")?.classList.toggle("hidden", isSa || !window.ElaraSystemBars?.openLauncher);
    renderSavedHostsInSheet();
    $("host-link-sheet")?.classList.remove("hidden");
    scanLanHostsInSheet({ manual: false });
  }

  function renderPairApprovalBanner(reqs) {
    const banner = $("pair-approve-banner");
    if (!banner) return;
    const req = (reqs || [])[0];
    if (!req) { banner.classList.add("hidden"); return; }
    banner.classList.remove("hidden");
    banner.dataset.rid = req.rid;
    if ($("pair-ap-title")) $("pair-ap-title").textContent = `📱 ${req.device || "手机端"} (${req.client_ip}) 请求连接本机`;
    if ($("pair-ap-sub")) $("pair-ap-sub").textContent = `点击「一键允许」后手机自动免输码登录（剩余 ${req.expires_in}s）`;
  }

  function startLocalPairApprovalPoller() {
    const tick = async () => {
      try {
        const d = await api("/api/pair/pending");
        if (d.short_pin && $("pair-pin-code")) {
          const p = String(d.short_pin);
          $("pair-pin-code").textContent = p.length === 6 ? `${p.slice(0, 3)} ${p.slice(3)}` : p;
        }
        renderPairApprovalBanner(d.requests || []);
      } catch {}
    };
    tick();
    setInterval(tick, 3200);
  }

  async function finishPairedToken(tok) {
    if (pairPollTimer) { clearInterval(pairPollTimer); pairPollTimer = null; }
    state.token = tok;
    localStorage.setItem("elara_token", tok);
    $("auth-modal").classList.add("hidden");
    $("auth-err-msg")?.classList.add("hidden");
    $("auth-req-status")?.classList.add("hidden");
    await bootstrap();
    toast("验证成功，已记住本机配对状态", "ok");
  }

  async function submitShortPinOrToken() {
    const raw = $("auth-token-input").value.trim();
    const errEl = $("auth-err-msg");
    if (!raw) {
      if (errEl) { errEl.textContent = "请输入电脑上的 6 位数字短码"; errEl.classList.remove("hidden"); }
      return;
    }
    try {
      const res = await fetch("/api/pair/exchange-pin", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ code: raw }),
      });
      const d = await res.json();
      if (res.ok && d.ok && d.token) {
        await finishPairedToken(d.token);
        return;
      }
      if (errEl) { errEl.textContent = d.error || "配对码不正确，请重试"; errEl.classList.remove("hidden"); }
    } catch {
      if (errEl) { errEl.textContent = "网络异常，无法连接主机"; errEl.classList.remove("hidden"); }
    }
  }

  window.__elaraTransferDone = (ok, nameOrErr) => {
    toast(ok ? `✓ 已保存到手机并尝试打开：${nameOrErr}` : `保存文件失败：${nameOrErr}`, ok ? "ok" : "err");
  };

  $("btn-hl-open-transfer")?.addEventListener("click", () => {
    stopHostQr();
    $("host-link-sheet")?.classList.add("hidden");
    setView("features");
    openFeatureSubpage("transfer");
  });
  $("btn-hl-close")?.addEventListener("click", () => { stopHostQr(); $("host-link-sheet")?.classList.add("hidden"); });
  $("host-link-sheet")?.addEventListener("click", (e) => {
    if (e.target === $("host-link-sheet")) { stopHostQr(); $("host-link-sheet").classList.add("hidden"); }
  });
  $("btn-hl-standalone")?.addEventListener("click", () => window.ElaraSystemBars?.openLauncher?.());
  $("btn-hl-scan")?.addEventListener("click", launchHostQrCamera);
  $("btn-hl-discover")?.addEventListener("click", () => scanLanHostsInSheet({ manual: true }));
  $("btn-hl-lan-scan")?.addEventListener("click", () => scanLanHostsInSheet({ manual: true }));
  $("btn-hl-go")?.addEventListener("click", () => connectPcHostUrl($("hl-url-in")?.value || ""));
  $("btn-hl-album")?.addEventListener("click", () => $("hl-qr-file")?.click());
  $("hl-qr-file")?.addEventListener("change", async (e) => {
    const f = e.target.files?.[0];
    e.target.value = "";
    if (!f) return;
    try {
      const bmp = await createImageBitmap(f);
      if ("BarcodeDetector" in window) {
        try {
          const codes = await new window.BarcodeDetector({ formats: ["qr_code"] }).detect(bmp);
          if (codes && codes.length && codes[0].rawValue) { connectPcHostUrl(codes[0].rawValue); return; }
        } catch {}
      }
      const canvas = $("hl-qr-canvas");
      const sc = Math.min(1, 1000 / Math.max(bmp.width, bmp.height));
      canvas.width = Math.max(1, Math.round(bmp.width * sc));
      canvas.height = Math.max(1, Math.round(bmp.height * sc));
      canvas.getContext("2d", { willReadFrequently: true }).drawImage(bmp, 0, 0, canvas.width, canvas.height);
      const hit = decodeQrFromCanvas(canvas);
      if (hit) connectPcHostUrl(hit);
      else if ($("hl-status")) $("hl-status").textContent = "图片中未识别到二维码，请换清晰截图重试。";
    } catch {
      if ($("hl-status")) $("hl-status").textContent = "识别图片失败，请改用粘贴链接。";
    }
  });
  $("btn-hl-paste")?.addEventListener("click", async () => {
    try {
      const txt = (await navigator.clipboard.readText()).trim();
      if (!txt) { toast("剪贴板为空"); return; }
      if ($("hl-url-in")) $("hl-url-in").value = txt;
      if (txt.startsWith("http://") || txt.startsWith("https://")) connectPcHostUrl(txt);
    } catch {
      $("hl-url-in")?.focus();
      toast("请长按输入框粘贴配对链接");
    }
  });
  $("btn-pair-allow")?.addEventListener("click", async () => {
    const rid = $("pair-approve-banner")?.dataset.rid || "";
    if (!rid) return;
    const r = await api("/api/pair/decide", { method: "POST", body: JSON.stringify({ rid, decision: "approve" }) });
    renderPairApprovalBanner(r.requests || []);
    toast("已放行手机连接，手机端正在自动登录", "ok");
  });
  $("btn-pair-deny")?.addEventListener("click", async () => {
    const rid = $("pair-approve-banner")?.dataset.rid || "";
    if (!rid) return;
    const r = await api("/api/pair/decide", { method: "POST", body: JSON.stringify({ rid, decision: "deny" }) });
    renderPairApprovalBanner(r.requests || []);
    toast("已拒绝该配对请求");
  });
  $("btn-rotate-pin")?.addEventListener("click", async () => {
    const d = await api("/api/pair/pending?rotate=1");
    if (d.short_pin && $("pair-pin-code")) {
      const p = String(d.short_pin);
      $("pair-pin-code").textContent = p.length === 6 ? `${p.slice(0, 3)} ${p.slice(3)}` : p;
      toast("已刷新 6 位数字短码", "ok");
    }
  });
  $("btn-auth-submit").onclick = submitShortPinOrToken;
  $("auth-token-input").addEventListener("input", () => {
    const clean = $("auth-token-input").value.replace(/[\s-]/g, "");
    if (/^\d{6}$/.test(clean)) submitShortPinOrToken();
  });
  $("auth-token-input").addEventListener("keydown", (e) => {
    if (e.key === "Enter") { e.preventDefault(); submitShortPinOrToken(); }
  });
  $("btn-auth-req-pc")?.addEventListener("click", async () => {
    const stEl = $("auth-req-status");
    const errEl = $("auth-err-msg");
    errEl?.classList.add("hidden");
    if (stEl) { stEl.classList.remove("hidden"); stEl.textContent = "正在向电脑发送一键放行请求…"; }
    try {
      const dev = /android/i.test(navigator.userAgent) ? "Android 手机" : (/iphone|ipad/i.test(navigator.userAgent) ? "iPhone" : "手机浏览器");
      const r = await fetch("/api/pair/request", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ device: dev }),
      });
      const d = await r.json();
      if (!d.ok || !d.rid) throw new Error("发送失败");
      activePairRid = d.rid;
      if (stEl) stEl.textContent = "✓ 请求已发送到电脑屏幕！请在电脑上点击「✓ 一键允许」…";
      if (pairPollTimer) clearInterval(pairPollTimer);
      pairPollTimer = setInterval(async () => {
        try {
          const pr = await fetch(`/api/pair/poll?rid=${encodeURIComponent(activePairRid)}`, { cache: "no-store" });
          const pd = await pr.json();
          if (pd.status === "approved" && pd.token) {
            await finishPairedToken(pd.token);
          } else if (pd.status === "denied") {
            clearInterval(pairPollTimer); pairPollTimer = null;
            if (stEl) stEl.textContent = "电脑端拒绝了本次连接请求，可重试或改输 6 位数字码。";
          } else if (pd.status === "expired") {
            clearInterval(pairPollTimer); pairPollTimer = null;
            if (stEl) stEl.textContent = "配对请求已过期，请重新点击发送。";
          }
        } catch {}
      }, 1100);
    } catch {
      if (stEl) stEl.textContent = "发送请求失败，请检查与电脑在同一 Wi-Fi。";
    }
  });
  $("btn-auth-scan-qr")?.addEventListener("click", () => {
    $("auth-modal").classList.add("hidden");
    openHostLinkSheet();
    setTimeout(launchHostQrCamera, 120);
  });
  if (window.ElaraSystemBars?.openLauncher) {
    $("btn-auth-go-standalone")?.classList.remove("hidden");
    $("btn-auth-go-standalone")?.addEventListener("click", () => window.ElaraSystemBars.openLauncher());
  }

  return {
    openHostLinkSheet,
    stopHostQr,
    launchHostQrCamera,
    startLocalPairApprovalPoller,
  };
};
