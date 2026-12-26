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
      const headers = { "Content-Type": "application/json" };
      if (state.token) headers["X-Elara-Token"] = state.token;
      try {
        const res = await fetch("/api/tts", {
          method: "POST",
          headers,
          body: JSON.stringify({ text: seg, voice: $("sky-voice-sel")?.value || "xiaoyi" }),
        });
        if (!res.ok) continue;
        const url = URL.createObjectURL(await res.blob());
        await new Promise((resolve) => {
          const audio = new Audio(url);
          state.ttsAudio = audio;
          audio.onended = audio.onerror = () => { URL.revokeObjectURL(url); resolve(); };
          audio.play().catch(resolve);
        });
      } catch {}
    }
    state.ttsBusy = false;
    setSkyOrbState(state.skyListening ? "listening" : "idle", state.skyListening ? "聆听中" : "待命");
  }

  async function speakText(text) {
    stopTtsAudio();
    if (!text || !text.trim()) return;
    enqueueTts(text.slice(0, 220));
  }

  function startVoiceListen({ forSkydive = false } = {}) {
    stopTtsAudio();
    const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
    if (!SR) {
      toast("当前浏览器不支持原生语音识别，推荐使用 Edge / Chrome 或手机 App", "err");
      return;
    }
    if (state.recognizer) {
      try { state.recognizer.stop(); } catch {}
      state.recognizer = null;
      state.skyListening = false;
      $("btn-sky-mic").textContent = "开始全双工语音";
      $("btn-chat-mic").classList.remove("live");
      $("sky-voice-status").textContent = "已停止聆听";
      setSkyOrbState("idle", "待命");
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
      setSkyOrbState("listening", "聆听中");
    } else {
      $("btn-chat-mic").classList.add("live");
    }

    rec.onresult = (ev) => {
      stopTtsAudio();
      let finalTxt = "";
      let interim = "";
      for (let i = ev.resultIndex; i < ev.results.length; i++) {
        if (ev.results[i].isFinal) finalTxt += ev.results[i][0].transcript;
        else interim += ev.results[i][0].transcript;
      }
      if (interim && forSkydive) $("sky-voice-status").textContent = `听到：${interim}`;
      if (finalTxt.trim()) {
        if (forSkydive) {
          $("sky-voice-status").textContent = `已发送：${finalTxt.trim()}`;
          sendPrompt(finalTxt.trim(), { attachScreen: true, showInSkydive: true });
        } else {
          sendPrompt(finalTxt.trim());
        }
      }
    };
    rec.onerror = rec.onend = () => {
      if (state.skyListening && forSkydive) {
        try { rec.start(); } catch {}
        return;
      }
      state.recognizer = null;
      state.skyListening = false;
      $("btn-sky-mic").textContent = "开始全双工语音";
      $("btn-chat-mic").classList.remove("live");
      setSkyOrbState("idle", "待命");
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
  }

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
  };
};
