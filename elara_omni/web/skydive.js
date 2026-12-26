// Skydive v2 live screen polling, Pipecat-style streamed TTS queue & full-duplex voice input.
window.createSkydive = function ({ $, api, esc, state, toast, enhanceSelects, sendPrompt }) {
  function setSkyOrbState(mode, label) {
    const orb = $("sky-orb");
    const pill = $("sky-state-pill");
    if (!orb || !pill) return;
    orb.classList.remove("listening", "speaking");
    if (mode === "listening") orb.classList.add("listening");
    if (mode === "speaking") orb.classList.add("speaking");
    pill.textContent = label || "待命";
    pill.className = `tag-pill ${mode === "listening" ? "ok" : mode === "speaking" ? "active" : ""}`;
  }

  function stopTtsAudio() {
    state.ttsQueue = [];
    state.ttsBusy = false;
    if (state.ttsAudio) {
      try { state.ttsAudio.pause(); state.ttsAudio.currentTime = 0; } catch {}
      state.ttsAudio = null;
    }
    try { window.ElaraVoice?.stopSpeak?.(); } catch {}
    setSkyOrbState(state.skyListening ? "listening" : "idle", state.skyListening ? "聆听中" : "待命");
  }

  function flushSkydiveStreamTts(isFinal) {
    const tail = state.streamText.slice(state.ttsSpokenCursor);
    if (!tail.trim()) return;
    const match = tail.match(/^([\s\S]*?[。！？!?;\n])/);
    if (match) {
      const seg = match[1].trim();
      state.ttsSpokenCursor += match[1].length;
      if (seg.length >= 2) enqueueTts(seg);
    } else if (isFinal && tail.trim().length >= 2) {
      state.ttsSpokenCursor = state.streamText.length;
      enqueueTts(tail.trim());
    }
  }

  function enqueueTts(text) {
    if (!text || !text.trim()) return;
    state.ttsQueue.push(text.slice(0, 180));
    if (!state.ttsBusy) drainTtsQueue();
  }

  async function drainTtsQueue() {
    if (state.ttsBusy) return;
    state.ttsBusy = true;
    while (state.ttsQueue.length) {
      const seg = state.ttsQueue.shift();
      setSkyOrbState("speaking", "播报中");
      if (window.__ELARA_STANDALONE__ && window.ElaraVoice?.speak) {
        try { window.ElaraVoice.speak(seg); } catch {}
        await new Promise((r) => setTimeout(r, Math.min(4500, Math.max(900, seg.length * 165))));
        continue;
      }
      const headers = { "Content-Type": "application/json" };
      if (state.token) headers["X-Elara-Token"] = state.token;
      try {
        const res = await fetch("/api/tts", {
          method: "POST",
          headers,
          body: JSON.stringify({ text: seg, voice: $("sky-voice-sel")?.value || "xiaoyi" }),
        });
        if (!res.ok || res.status === 204) {
          if (window.ElaraVoice?.speak) window.ElaraVoice.speak(seg);
          continue;
        }
        const url = URL.createObjectURL(await res.blob());
        await new Promise((resolve) => {
          const audio = new Audio(url);
          state.ttsAudio = audio;
          audio.onended = audio.onerror = () => { URL.revokeObjectURL(url); resolve(); };
          audio.play().catch(() => {
            if (window.ElaraVoice?.speak) window.ElaraVoice.speak(seg);
            resolve();
          });
        });
      } catch {
        if (window.ElaraVoice?.speak) window.ElaraVoice.speak(seg);
      }
    }
    state.ttsBusy = false;
    setSkyOrbState(state.skyListening ? "listening" : "idle", state.skyListening ? "聆听中" : "待命");
  }

  async function speakText(text) {
    stopTtsAudio();
    if (!text || !text.trim()) return;
    enqueueTts(text.slice(0, 220));
  }

  let nativeWavActive = false;
  let webRec = null;
  let webRecChunks = [];
  let webRecStream = null;
  let pendingVoiceForSkydive = false;

  function dispatchVoiceText(spoken, forSkydive) {
    const clean = String(spoken || "").trim();
    if (!clean) return;
    if (forSkydive) {
      if ($("sky-voice-status")) $("sky-voice-status").textContent = `已识别并发送：${clean}`;
      const isPhone = state.skyTargetMode === "phone";
      sendPrompt(isPhone ? `[手机操控任务] ${clean}` : clean, {
        attachScreen: !isPhone,
        showInSkydive: true,
      });
    } else {
      sendPrompt(clean);
    }
  }

  function setVoiceBusyUI(on, forSkydive, label) {
    state.skyListening = on;
    $("btn-chat-mic")?.classList.toggle("live", on);
    if ($("btn-sky-mic")) $("btn-sky-mic").textContent = on ? (label || "停止录音并发送") : "开始全双工语音";
    if ($("sky-voice-status") && forSkydive) {
      $("sky-voice-status").textContent = on ? (label || "正在录音…再次点击发送") : "待命中：支持原生语音与离线 Whisper 识别";
    }
    setSkyOrbState(on ? "listening" : "idle", on ? "聆听中" : "待命");
  }

  window.__elaraVoiceResult = (txt) => {
    setVoiceBusyUI(false, pendingVoiceForSkydive);
    if (txt && String(txt).trim()) {
      dispatchVoiceText(txt, pendingVoiceForSkydive);
    } else {
      toast("未识别到语音内容，请再说一次");
    }
  };

  async function transcribeViaHostStt(b64, ext, forSkydive) {
    toast("正在本地离线转写语音…");
    try {
      const r = await api("/api/stt", { method: "POST", body: JSON.stringify({ audio_b64: b64, ext }) });
      if (r.ok && r.text) {
        dispatchVoiceText(r.text, forSkydive);
      } else {
        toast(r.error || "未能识别到清晰语音", "err");
      }
    } catch {
      toast("语音转文字服务暂不可用", "err");
    }
  }

  async function startVoiceListen({ forSkydive = false } = {}) {
    stopTtsAudio();
    pendingVoiceForSkydive = forSkydive;

    // 1) Stop any active recording and transcribe immediately
    if (nativeWavActive && window.ElaraVoice?.stopWavRecordBase64) {
      nativeWavActive = false;
      setVoiceBusyUI(false, forSkydive);
      const b64 = window.ElaraVoice.stopWavRecordBase64();
      if (!b64) { toast("录音太短，请说话后再点停止"); return; }
      await transcribeViaHostStt(b64, "wav", forSkydive);
      return;
    }
    if (webRec && webRec.state === "recording") {
      webRec.stop();
      setVoiceBusyUI(false, forSkydive);
      return;
    }
    if (state.recognizer) {
      try { state.recognizer.stop(); } catch {}
      state.recognizer = null;
      setVoiceBusyUI(false, forSkydive);
      return;
    }

    // 2) Tier 1: Android Native Voice Bridge (works on Xiaomi HyperOS / HarmonyOS / China ROMs!)
    if (window.ElaraVoice) {
      if (!window.ElaraVoice.hasAudioPermission()) {
        window.__elaraAudioPermResult = (granted) => {
          window.__elaraAudioPermResult = null;
          if (granted) startVoiceListen({ forSkydive });
          else toast("未授予麦克风权限，无法使用语音输入", "err");
        };
        window.ElaraVoice.requestAudioPermission();
        toast("请在弹窗中允许麦克风权限");
        return;
      }
      if (!window.__ELARA_STANDALONE__ && window.ElaraVoice.startWavRecord) {
        if (window.ElaraVoice.startWavRecord()) {
          nativeWavActive = true;
          setVoiceBusyUI(true, forSkydive, "🎙 正在录音…再次点击发送");
          toast("正在录音…说完再点一次麦克风发送");
          return;
        }
      }
      if (window.ElaraVoice.hasSystemSpeechRecognizer?.()) {
        setVoiceBusyUI(true, forSkydive, "🎙 正在呼出系统语音识别…");
        if (window.ElaraVoice.startSystemSpeechRecognition()) return;
        setVoiceBusyUI(false, forSkydive);
      }
      if (window.__ELARA_STANDALONE__) {
        toast("当前手机未装系统语音识别引擎，请点键盘语音键说话，或联动电脑启用离线 Whisper 语音", "err");
        return;
      }
    }

    // 3) Tier 2: Browser MediaRecorder -> PC Local Offline faster-whisper (/api/stt)
    if (!window.__ELARA_STANDALONE__ && window.MediaRecorder && navigator.mediaDevices?.getUserMedia) {
      try {
        webRecStream = await navigator.mediaDevices.getUserMedia({ audio: true });
        webRecChunks = [];
        const mime = MediaRecorder.isTypeSupported("audio/webm;codecs=opus")
          ? "audio/webm;codecs=opus"
          : (MediaRecorder.isTypeSupported("audio/webm") ? "audio/webm" : "");
        webRec = mime ? new MediaRecorder(webRecStream, { mimeType: mime }) : new MediaRecorder(webRecStream);
        webRec.ondataavailable = (ev) => { if (ev.data && ev.data.size > 0) webRecChunks.push(ev.data); };
        webRec.onstop = async () => {
          const stream = webRecStream; webRecStream = null;
          if (stream) stream.getTracks().forEach((t) => t.stop());
          const blob = new Blob(webRecChunks, { type: webRec?.mimeType || "audio/webm" });
          webRec = null; webRecChunks = [];
          const buf = await blob.arrayBuffer();
          const bytes = new Uint8Array(buf);
          let bin = "";
          for (let i = 0; i < bytes.length; i += 8192) {
            bin += String.fromCharCode(...bytes.subarray(i, i + 8192));
          }
          await transcribeViaHostStt(btoa(bin), "webm", forSkydive);
        };
        webRec.start();
        setVoiceBusyUI(true, forSkydive, "🎙 正在录音…再次点击发送");
        toast("正在录音…说完再点一次麦克风发送");
        return;
      } catch {
        // Fall through to Web Speech API if microphone capture rejected
      }
    }

    // 4) Tier 3: Standard Web Speech API fallback
    const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
    if (!SR) {
      toast("当前环境未授予麦克风权限或不支持语音识别", "err");
      return;
    }
    const rec = new SR();
    rec.lang = "zh-CN";
    rec.interimResults = true;
    rec.continuous = forSkydive;
    state.recognizer = rec;
    setVoiceBusyUI(true, forSkydive, "停止语音（说话自动打断）");
    rec.onresult = (ev) => {
      stopTtsAudio();
      let finalTxt = "";
      let interim = "";
      for (let i = ev.resultIndex; i < ev.results.length; i++) {
        if (ev.results[i].isFinal) finalTxt += ev.results[i][0].transcript;
        else interim += ev.results[i][0].transcript;
      }
      if (interim && forSkydive) $("sky-voice-status").textContent = `听到：${interim}`;
      if (finalTxt.trim()) dispatchVoiceText(finalTxt.trim(), forSkydive);
    };
    rec.onerror = rec.onend = () => {
      state.recognizer = null;
      setVoiceBusyUI(false, forSkydive);
    };
    rec.start();
  }

  async function syncSkydiveStatus() {
    const st = await api("/api/skydive/status");
    state.skyWatching = Boolean(st.watching);
    if (st.screen_w) state.skyScreenW = st.screen_w;
    if (st.screen_h) state.skyScreenH = st.screen_h;
    if (st.interval_s) {
      state.skyIntervalMs = Math.round(st.interval_s * 1000);
      if ($("sky-rate-sel")) $("sky-rate-sel").value = String(st.interval_s);
    }
    enhanceSelects($("view-skydive"));
    $("btn-sky-watch").textContent = state.skyWatching ? "停止实时看屏" : "开启实时看屏";
    if (st.window_title) {
      $("sky-meta").textContent =
        `当前前台：${st.window_title} (${st.screen_w}×${st.screen_h}) · 点击画面任意位置可指点坐标`;
    }
    const wRow = $("sky-windows-row");
    if (wRow && Array.isArray(st.open_windows)) {
      wRow.innerHTML = st.open_windows.slice(0, 8).map((w) =>
        `<button class="eng-pill ${w === st.window_title ? "active" : ""}" data-sky-win="${esc(w)}">${esc(w.slice(0, 20))}</button>`
      ).join("");
      wRow.querySelectorAll("[data-sky-win]").forEach((b) => {
        b.onclick = async () => {
          const r = await api("/api/skydive/focus", {
            method: "POST",
            body: JSON.stringify({ title: b.dataset.skyWin }),
          });
          toast(r.message, r.ok ? "ok" : "err");
          syncSkydiveStatus();
        };
      });
    }
    if (state.skyWatching) startSkydivePoll();
    syncPhoneStatus().catch(() => {});
  }

  let phoneMeta = { screen_w: 1080, screen_h: 2400 };

  function renderPhoneStatus(st) {
    if (!st) return;
    phoneMeta = { screen_w: st.screen_w || 1080, screen_h: st.screen_h || 2400 };
    const tag = $("ph-conn-tag");
    const sub = $("ph-conn-sub");
    if (tag) {
      if (!st.connected) { tag.textContent = "未连接手机"; tag.className = "tag-pill"; }
      else if (st.accessibility_enabled && st.enabled) { tag.textContent = "已就绪 ✓"; tag.className = "tag-pill ok"; }
      else if (st.accessibility_enabled) { tag.textContent = "已授权 · 待开启"; tag.className = "tag-pill active"; }
      else { tag.textContent = "待授权无障碍"; tag.className = "tag-pill warn"; }
    }
    if (sub) {
      sub.textContent = st.connected
        ? `${st.device_name || "Android 手机"} (${st.screen_w || 0}×${st.screen_h || 0}) · 无障碍${st.accessibility_enabled ? "已开启" : "未开启"}${st.foreground_package ? ` · 前台 ${st.foreground_package}` : ""}`
        : "用新版 ELARA Omni Android App（v0.13.0+）连接后即可直接操控手机本身";
    }
    if ($("chk-ph-enabled")) $("chk-ph-enabled").checked = Boolean(st.enabled);
    if ($("set-phone-status")) {
      $("set-phone-status").textContent = !st.connected
        ? "未连接"
        : (st.enabled && st.accessibility_enabled ? "已开启" : (st.accessibility_enabled ? "已授权" : "未授权"));
    }
    if ($("set-phone-sub") && st.connected) {
      $("set-phone-sub").textContent = `${st.device_name || "Android"} · 点击配置无障碍与五项操控权限`;
    }
    document.querySelectorAll("[data-ph-perm]").forEach((cb) => {
      if (st.permissions && cb.dataset.phPerm in st.permissions) {
        cb.checked = Boolean(st.permissions[cb.dataset.phPerm]);
      }
    });
  }

  async function syncPhoneStatus() {
    const st = await api("/api/phone/status");
    renderPhoneStatus(st);
    return st;
  }

  function setSkyTargetMode(mode) {
    state.skyTargetMode = mode === "phone" ? "phone" : "pc";
    const isPh = state.skyTargetMode === "phone";
    $("sky-pc-pane")?.classList.toggle("hidden", isPh);
    $("sky-phone-pane")?.classList.toggle("hidden", !isPh);
    document.querySelectorAll("#sky-target-seg [data-sky-target]").forEach((b) => {
      b.classList.toggle("active", b.dataset.skyTarget === state.skyTargetMode);
    });
    if ($("sky-text-input")) {
      $("sky-text-input").placeholder = isPh
        ? "直接下达手机操控指令（如：打开B站搜最新AI开源项目 / 打开设置）…"
        : "或直接打字下达看屏指令…";
    }
    if (isPh) syncPhoneStatus().catch(() => {});
  }

  function bindPhoneControls() {
    document.querySelectorAll("#sky-target-seg [data-sky-target]").forEach((b) => {
      b.onclick = () => setSkyTargetMode(b.dataset.skyTarget);
    });
    if ($("chk-ph-enabled")) {
      $("chk-ph-enabled").onchange = async (e) => {
        const st = await api("/api/phone/config", { method: "POST", body: JSON.stringify({ enabled: e.target.checked }) });
        renderPhoneStatus(st);
        toast(e.target.checked ? "已开启手机本机操控" : "已关闭手机操控");
      };
    }
    document.querySelectorAll("[data-ph-perm]").forEach((cb) => {
      cb.onchange = async () => {
        const st = await api("/api/phone/config", {
          method: "POST",
          body: JSON.stringify({ permissions: { [cb.dataset.phPerm]: cb.checked } }),
        });
        renderPhoneStatus(st);
      };
    });
    if ($("btn-ph-open-a11y")) {
      $("btn-ph-open-a11y").onclick = () => {
        if (window.ElaraPhone?.openAccessibilitySettings) {
          window.ElaraPhone.openAccessibilitySettings();
        } else {
          toast("请在手机端打开 ELARA Omni App（v0.13.0+）点击此按钮跳转系统无障碍设置");
        }
      };
    }
    if ($("btn-ph-snap")) {
      $("btn-ph-snap").onclick = async () => {
        const r = await api("/api/phone/action", {
          method: "POST",
          body: JSON.stringify({ action: "ui_tree", with_screenshot: true, max_nodes: 60 }),
        });
        if (!r.ok) { toast(r.message || "获取手机画面失败", "err"); return; }
        const tok = state.token ? `&token=${encodeURIComponent(state.token)}` : "";
        const img = $("ph-screen-img");
        if (r.jpeg_b64 && img) {
          img.src = `/api/phone/screen.jpg?t=${Date.now()}${tok}`;
          img.classList.remove("hidden");
          $("ph-screen-placeholder")?.classList.add("hidden");
        }
        toast(`已获取手机画面（识别 ${(r.nodes || []).length} 个控件）`, "ok");
        syncPhoneStatus().catch(() => {});
      };
    }
    for (const [id, key] of [["btn-ph-back", "back"], ["btn-ph-home", "home"], ["btn-ph-recents", "recents"]]) {
      if ($(id)) {
        $(id).onclick = async () => {
          const r = await api("/api/phone/action", { method: "POST", body: JSON.stringify({ action: "global_key", key }) });
          toast(r.message || (r.ok ? "已执行" : "失败"), r.ok ? "ok" : "err");
        };
      }
    }
    if ($("btn-ph-stop")) {
      $("btn-ph-stop").onclick = async () => {
        const r = await api("/api/phone/stop", { method: "POST" });
        toast(r.message || "已急停手机操控", "ok");
      };
    }
    if ($("ph-stage")) {
      $("ph-stage").onclick = async (e) => {
        const img = $("ph-screen-img");
        if (!img || img.classList.contains("hidden")) return;
        const rect = img.getBoundingClientRect();
        const rx = (e.clientX - rect.left) / rect.width;
        const ry = (e.clientY - rect.top) / rect.height;
        if (rx < 0 || rx > 1 || ry < 0 || ry > 1) return;
        const x = Math.round(rx * phoneMeta.screen_w);
        const y = Math.round(ry * phoneMeta.screen_h);
        const r = await api("/api/phone/action", { method: "POST", body: JSON.stringify({ action: "tap", x, y }) });
        toast(r.message || `点击 (${x}, ${y})`, r.ok ? "ok" : "err");
      };
    }
    const loadPhoneApps = async () => {
      const q = $("ph-app-search")?.value?.trim() || "";
      const r = await api("/api/phone/action", { method: "POST", body: JSON.stringify({ action: "list_apps", query: q }) });
      const row = $("ph-apps-row");
      if (!row) return;
      if (!r.ok) { row.innerHTML = `<span class="row-sub">${esc(r.message || "请先连接手机")}</span>`; return; }
      const apps = (r.apps || []).slice(0, 24);
      row.innerHTML = apps.map((a) =>
        `<button type="button" class="eng-pill" data-ph-launch="${esc(a.package)}">${esc(a.name)}</button>`
      ).join("") || '<span class="row-sub">未找到匹配应用</span>';
      row.querySelectorAll("[data-ph-launch]").forEach((btn) => {
        btn.onclick = async () => {
          const res = await api("/api/phone/action", {
            method: "POST",
            body: JSON.stringify({ action: "launch_app", target: btn.dataset.phLaunch }),
          });
          toast(res.message || (res.ok ? "已打开应用" : "启动失败"), res.ok ? "ok" : "err");
        };
      });
    };
    if ($("btn-ph-apps-load")) $("btn-ph-apps-load").onclick = loadPhoneApps;
    if ($("ph-app-search")) {
      $("ph-app-search").addEventListener("keydown", (e) => {
        if (e.key === "Enter") { e.preventDefault(); loadPhoneApps(); }
      });
    }
  }
  bindPhoneControls();
  if (window.__ELARA_STANDALONE__) setSkyTargetMode("phone");

  function startSkydivePoll() {
    if (state.skyTimer) clearInterval(state.skyTimer);
    const pull = () => {
      if (!state.skyWatching || state.view !== "skydive" || state.skyLoadingFrame) return;
      state.skyLoadingFrame = true;
      const tok = state.token ? `&token=${encodeURIComponent(state.token)}` : "";
      const nextUrl = `/api/skydive/screen.jpg?t=${Date.now()}${tok}`;
      const pre = new Image();
      pre.onload = () => {
        const img = $("sky-screen-img");
        img.src = nextUrl;
        img.classList.remove("hidden");
        $("sky-screen-placeholder").classList.add("hidden");
        if (!$("sky-fs-modal").classList.contains("hidden")) {
          $("sky-fs-img").src = nextUrl;
        }
        state.skyLoadingFrame = false;
      };
      pre.onerror = () => { state.skyLoadingFrame = false; };
      pre.src = nextUrl;
    };
    pull();
    state.skyTimer = setInterval(pull, Math.max(550, state.skyIntervalMs));
  }

  return {
    setSkyOrbState,
    stopTtsAudio,
    flushSkydiveStreamTts,
    speakText,
    startVoiceListen,
    syncSkydiveStatus,
    startSkydivePoll,
    syncPhoneStatus,
    renderPhoneStatus,
    setSkyTargetMode,
  };
};
