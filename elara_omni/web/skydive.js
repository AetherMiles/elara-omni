// Skydive v2 live screen polling, Pipecat-style streamed TTS queue & full-duplex voice input.
window.createSkydive = function ({ $, api, esc, state, toast, enhanceSelects, sendPrompt }) {
  // ── ChatGPT / Apple-Grade WebAudio Harmonic Sound Feedback Engine (Zero External MP3!) ──
  let soundCtx = null;
  function playVoiceSound(kind) {
    if (state.boot?.settings?.voice_sound_feedback === false) return;
    try {
      if (navigator.vibrate) {
        if (kind === "start") navigator.vibrate(14);
        else if (kind === "send") navigator.vibrate([10, 26, 12]);
        else if (kind === "cancel") navigator.vibrate(20);
        else if (kind === "check") navigator.vibrate(8);
      }
    } catch {}
    try {
      const AC = window.AudioContext || window.webkitAudioContext;
      if (!AC) return;
      if (!soundCtx || soundCtx.state === "closed") soundCtx = new AC();
      if (soundCtx.state === "suspended") soundCtx.resume().catch(() => {});
      const now = soundCtx.currentTime;
      const playTone = (freq, startOff, dur, gainPeak, type = "sine") => {
        const osc = soundCtx.createOscillator();
        const gain = soundCtx.createGain();
        osc.type = type;
        osc.frequency.setValueAtTime(freq, now + startOff);
        gain.gain.setValueAtTime(0.0001, now + startOff);
        gain.gain.exponentialRampToValueAtTime(gainPeak, now + startOff + 0.016);
        gain.gain.exponentialRampToValueAtTime(0.0001, now + startOff + dur);
        osc.connect(gain);
        gain.connect(soundCtx.destination);
        osc.start(now + startOff);
        osc.stop(now + startOff + dur + 0.02);
      };
      if (kind === "start") {
        // Warm ascending glass-bell triad (ChatGPT voice activation feel)
        playTone(523.25, 0.00, 0.14, 0.09, "sine");
        playTone(659.25, 0.05, 0.16, 0.10, "sine");
        playTone(783.99, 0.10, 0.22, 0.07, "triangle");
      } else if (kind === "send") {
        playTone(659.25, 0.00, 0.12, 0.09, "sine");
        playTone(987.77, 0.06, 0.18, 0.09, "sine");
      } else if (kind === "cancel") {
        playTone(440.00, 0.00, 0.10, 0.07, "sine");
        playTone(311.13, 0.05, 0.14, 0.07, "sine");
      } else if (kind === "check") {
        playTone(880.00, 0.00, 0.08, 0.06, "sine");
        playTone(1174.66, 0.04, 0.11, 0.06, "sine");
      }
    } catch {}
  }
  window.__elaraPlaySound = playVoiceSound;

  function setSkyOrbState(mode, label) {
    const orb = $("sky-orb");
    const pill = $("sky-state-pill");
    if (orb) {
      orb.classList.remove("listening", "speaking");
      if (mode === "listening") orb.classList.add("listening");
      if (mode === "speaking") orb.classList.add("speaking");
    }
    if (pill) {
      pill.textContent = label || "待命";
      pill.className = `tag-pill ${mode === "listening" ? "ok" : mode === "speaking" ? "active" : ""}`;
    }
    const ls = $("sky-st-listen");
    if (ls) {
      ls.textContent = mode === "listening" ? "语音监听：聆听中" : (mode === "speaking" ? "语音监听：播报中" : "语音监听：未开启");
      ls.className = `tag-pill ${mode === "listening" ? "ok" : mode === "speaking" ? "active" : ""}`;
    }
  }

  let ttsDoneResolver = null;
  window.__elaraTtsDone = () => {
    if (ttsDoneResolver) {
      const fn = ttsDoneResolver;
      ttsDoneResolver = null;
      fn();
    }
  };

  function stopTtsAudio() {
    state.ttsQueue = [];
    state.ttsBusy = false;
    if (ttsDoneResolver) {
      const fn = ttsDoneResolver;
      ttsDoneResolver = null;
      fn();
    }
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
      if (state.voiceHandsFree && $("voice-pill-lbl")) $("voice-pill-lbl").textContent = "回复播报中…（点球体可随时打断）";
      if (window.__ELARA_STANDALONE__ && window.ElaraVoice?.speak) {
        await new Promise((resolve) => {
          const timer = setTimeout(() => { ttsDoneResolver = null; resolve(); }, Math.min(9000, Math.max(1500, seg.length * 240)));
          ttsDoneResolver = () => { clearTimeout(timer); resolve(); };
          try { window.ElaraVoice.speak(seg); } catch { clearTimeout(timer); ttsDoneResolver = null; resolve(); }
        });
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
          if (window.ElaraVoice?.speak) {
            await new Promise((resolve) => {
              const timer = setTimeout(() => { ttsDoneResolver = null; resolve(); }, Math.min(9000, Math.max(1500, seg.length * 240)));
              ttsDoneResolver = () => { clearTimeout(timer); resolve(); };
              try { window.ElaraVoice.speak(seg); } catch { clearTimeout(timer); ttsDoneResolver = null; resolve(); }
            });
          }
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
    if (state.voiceHandsFree && !state.skyListening && state._voiceAwaitingSpeakEnd) {
      state._voiceAwaitingSpeakEnd = false;
      setTimeout(() => {
        if (state.voiceHandsFree && !state.skyListening) {
          startVoiceListen({ forSkydive: pendingVoiceForSkydive, holdMode: false });
        }
      }, 360);
    }
  }

  async function speakText(text) {
    stopTtsAudio();
    if (!text || !text.trim()) return;
    enqueueTts(text.slice(0, 220));
  }

  let nativeWavActive = false;
  let headlessSpeechActive = false;
  let webRec = null;
  let webRecChunks = [];
  let webRecStream = null;
  let webAudioCtx = null;
  let webAnalyser = null;
  let webRmsRaf = 0;
  let pendingVoiceForSkydive = false;
  let voiceCancelled = false;
  let voiceHoldMode = false;
  let voicePartialText = "";
  let voiceIdleTimer = null;
  let voiceEqBars = [];

  function initVoiceEq() {
    const eq = $("voice-eq");
    if (!eq || eq.childElementCount) return;
    const frag = document.createDocumentFragment();
    voiceEqBars = [];
    for (let i = 0; i < 24; i++) {
      const s = document.createElement("span");
      frag.appendChild(s);
      voiceEqBars.push(s);
    }
    eq.appendChild(frag);
  }

  function updateVoiceEq(level) {
    initVoiceEq();
    const norm = Math.max(0.06, Math.min(1, Number(level || 0) / 100));
    const skyOrb = $("voice-sky-orb");
    if (skyOrb) {
      const s = (1 + norm * 0.16).toFixed(3);
      skyOrb.style.setProperty("--orb-scale", s);
      skyOrb.style.setProperty("--orb-energy", norm.toFixed(2));
    }
    const n = voiceEqBars.length;
    const t = Date.now() / 130;
    for (let i = 0; i < n; i++) {
      const dist = Math.abs(i - (n - 1) / 2) / ((n - 1) / 2);
      const env = Math.max(0.18, 1 - dist * dist * 0.72);
      const ripple = 0.72 + 0.28 * Math.sin(t + i * 0.75);
      const sc = Math.max(0.14, Math.min(1.0, (0.14 + norm * 0.88) * env * ripple));
      voiceEqBars[i].style.transform = `scaleY(${sc.toFixed(2)})`;
    }
  }

  function startAmbientVoiceWave() {
    stopAmbientVoiceWave();
    initVoiceEq();
    voiceIdleTimer = setInterval(() => {
      if (!state.skyListening) { stopAmbientVoiceWave(); return; }
      updateVoiceEq(14 + Math.round(Math.sin(Date.now() / 220) * 8));
    }, 110);
  }

  function stopAmbientVoiceWave() {
    if (voiceIdleTimer) { clearInterval(voiceIdleTimer); voiceIdleTimer = null; }
  }

  function showVoiceOverlay({ holdMode = false, status = "我在听" } = {}) {
    initVoiceEq();
    playVoiceSound("start");
    voiceCancelled = false;
    voiceHoldMode = holdMode;
    voicePartialText = "";
    const ov = $("voice-overlay");
    if (!ov) return;
    ov.classList.remove("hidden", "canceling");
    if ($("voice-pill-lbl")) $("voice-pill-lbl").textContent = status;
    const card = $("voice-live-card");
    if (card) {
      card.textContent = "请直接说话，支持实时转写…";
      card.classList.add("placeholder");
    }
    if ($("btn-voice-sys")) {
      $("btn-voice-sys").classList.toggle("hidden", !window.ElaraVoice?.launchSystemVoiceIntent);
    }
    if ($("voice-hint")) {
      $("voice-hint").textContent = holdMode ? "松手发送，上移取消" : "说完点击「发送」，或直接停顿自动发送";
    }
    $("voice-actions")?.classList.toggle("hidden", holdMode);
    startAmbientVoiceWave();
  }

  function setVoiceCancelVisual(canceling) {
    voiceCancelled = Boolean(canceling);
    const ov = $("voice-overlay");
    if (!ov) return;
    ov.classList.toggle("canceling", voiceCancelled);
    if ($("voice-pill-lbl")) $("voice-pill-lbl").textContent = voiceCancelled ? "松开取消" : "我在听";
    if ($("voice-hint")) {
      $("voice-hint").textContent = voiceCancelled ? "松开手指即可取消发送" : "松手发送，上移取消";
    }
  }

  function hideVoiceOverlay() {
    stopAmbientVoiceWave();
    if (webRmsRaf) { cancelAnimationFrame(webRmsRaf); webRmsRaf = 0; }
    if (webAudioCtx) { try { webAudioCtx.close(); } catch {} webAudioCtx = null; webAnalyser = null; }
    $("voice-overlay")?.classList.add("hidden");
    $("voice-overlay")?.classList.remove("canceling");
  }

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
    if ($("btn-sky-mic")) $("btn-sky-mic").textContent = on ? (label || "停止语音并发送") : "开始全双工语音";
    if ($("sky-voice-status") && forSkydive) {
      $("sky-voice-status").textContent = on ? (label || "我在听…说话自动转写") : "待命中：支持无弹窗原生实时语音与 Whisper 离线转写";
    }
    setSkyOrbState(on ? "listening" : "idle", on ? "聆听中" : "待命");
    if (!on) hideVoiceOverlay();
  }

  window.__elaraVoiceReady = () => {
    if ($("voice-pill-lbl")) $("voice-pill-lbl").textContent = "我在听";
  };
  window.__elaraVoiceRms = (lvl) => {
    stopAmbientVoiceWave();
    updateVoiceEq(lvl);
  };
  window.__elaraVoicePartial = (txt) => {
    const clean = String(txt || "").trim();
    if (!clean) return;
    voicePartialText = clean;
    const card = $("voice-live-card");
    if (card) {
      card.textContent = clean;
      card.classList.remove("placeholder");
    }
    if (pendingVoiceForSkydive && $("sky-voice-status")) {
      $("sky-voice-status").textContent = `听到：${clean}`;
    }
  };
  window.__elaraVoiceFinal = (txt) => {
    const wasCanceled = voiceCancelled;
    headlessSpeechActive = false;
    const finalTxt = String(txt || voicePartialText || "").trim();
    setVoiceBusyUI(false, pendingVoiceForSkydive);
    if (wasCanceled) return;
    if (finalTxt) dispatchVoiceText(finalTxt, pendingVoiceForSkydive);
    else toast("未识别到清晰语音，请再试一次");
  };
  window.__elaraVoiceError = (code) => {
    const wasCanceled = voiceCancelled;
    headlessSpeechActive = false;
    const captured = voicePartialText.trim();
    if (wasCanceled) { setVoiceBusyUI(false, pendingVoiceForSkydive); return; }
    if (captured) {
      setVoiceBusyUI(false, pendingVoiceForSkydive);
      dispatchVoiceText(captured, pendingVoiceForSkydive);
      return;
    }
    // Seamless fallback to 16kHz WAV recording inside our luminous overlay if SpeechRecognizer unavailable!
    if (code !== 7 && code !== 6 && window.ElaraVoice?.startWavRecord && window.ElaraVoice.startWavRecord()) {
      nativeWavActive = true;
      if ($("voice-pill-lbl")) $("voice-pill-lbl").textContent = "高精录音中";
      if ($("voice-live-card")) $("voice-live-card").textContent = "正在高保真收音，说完点「说完发送」转写…";
      startAmbientVoiceWave();
      return;
    }
    setVoiceBusyUI(false, pendingVoiceForSkydive);
    if (code === 7 || code === 6) toast("没有听到说话声，请靠近麦克风重试");
    else toast("系统语音引擎暂不可用，请重试或配置 Whisper 渠道", "err");
  };
  window.__elaraVoiceResult = window.__elaraVoiceFinal;

  async function transcribeViaHostStt(b64, ext, forSkydive) {
    if ($("voice-pill-lbl")) $("voice-pill-lbl").textContent = "正在转写…";
    if ($("voice-live-card")) $("voice-live-card").textContent = "正在将语音转为文字…";
    try {
      const r = await api("/api/stt", { method: "POST", body: JSON.stringify({ audio_b64: b64, ext }) });
      setVoiceBusyUI(false, forSkydive);
      if (r.ok && r.text) {
        dispatchVoiceText(r.text, forSkydive);
      } else if (r.need_stt_setup) {
        toast("已为你聚焦输入框，可直接点键盘麦克风说话；或在「模型中心」配置硅基流动 Key 启用内置语音", "info");
        $("composer-input")?.focus();
      } else {
        toast(r.error || "未能识别到清晰语音", "err");
      }
    } catch {
      setVoiceBusyUI(false, forSkydive);
      toast("语音转文字服务暂不可用", "err");
    }
  }

  async function finishOrCancelVoice(cancel = false) {
    voiceCancelled = Boolean(cancel);
    playVoiceSound(cancel ? "cancel" : "send");
    if (headlessSpeechActive) {
      headlessSpeechActive = false;
      if (cancel) {
        window.ElaraVoice?.cancelHeadlessSpeech?.();
        setVoiceBusyUI(false, pendingVoiceForSkydive);
      } else {
        window.ElaraVoice?.stopHeadlessSpeech?.();
        setTimeout(() => {
          if (state.skyListening) {
            const p = voicePartialText.trim();
            setVoiceBusyUI(false, pendingVoiceForSkydive);
            if (p) dispatchVoiceText(p, pendingVoiceForSkydive);
          }
        }, 1200);
      }
      return;
    }
    if (nativeWavActive && window.ElaraVoice?.stopWavRecordBase64) {
      nativeWavActive = false;
      const b64 = window.ElaraVoice.stopWavRecordBase64();
      if (cancel) { setVoiceBusyUI(false, pendingVoiceForSkydive); return; }
      if (!b64) { setVoiceBusyUI(false, pendingVoiceForSkydive); toast("录音太短，请说话后再发送"); return; }
      await transcribeViaHostStt(b64, "wav", pendingVoiceForSkydive);
      return;
    }
    if (webRec && webRec.state === "recording") {
      webRec.stop();
      if (cancel) setVoiceBusyUI(false, pendingVoiceForSkydive);
      return;
    }
    if (state.recognizer) {
      try { if (cancel) state.recognizer.abort(); else state.recognizer.stop(); } catch {}
      state.recognizer = null;
      const p = voicePartialText.trim();
      setVoiceBusyUI(false, pendingVoiceForSkydive);
      if (!cancel && p) dispatchVoiceText(p, pendingVoiceForSkydive);
      return;
    }
    setVoiceBusyUI(false, pendingVoiceForSkydive);
  }

  function syncHandsFreeBtn() {
    const b = $("btn-voice-handsfree");
    if (!b) return;
    b.classList.toggle("active", Boolean(state.voiceHandsFree));
    b.textContent = state.voiceHandsFree ? "🎙 连续通话中" : "🎙 连续对话";
  }

  $("btn-voice-cancel")?.addEventListener("click", () => {
    state.voiceHandsFree = false;
    state._voiceAwaitingSpeakEnd = false;
    syncHandsFreeBtn();
    stopTtsAudio();
    finishOrCancelVoice(true);
  });
  $("btn-voice-send")?.addEventListener("click", () => finishOrCancelVoice(false));
  $("btn-voice-sys")?.addEventListener("click", () => {
    if (!window.ElaraVoice?.launchSystemVoiceIntent) return;
    finishOrCancelVoice(true);
    const ok = window.ElaraVoice.launchSystemVoiceIntent();
    if (!ok) toast("当前设备未安装系统语音识别组件", "err");
  });
  $("btn-voice-handsfree")?.addEventListener("click", () => {
    state.voiceHandsFree = !state.voiceHandsFree;
    syncHandsFreeBtn();
    playVoiceSound("check");
    toast(state.voiceHandsFree ? "已开启免提连续对话：回复播完将自动继续听你说话" : "已关闭连续对话模式", "ok");
  });
  $("voice-sky-orb")?.addEventListener("click", () => {
    if (state.ttsBusy) {
      stopTtsAudio();
      state._voiceAwaitingSpeakEnd = false;
      startVoiceListen({ forSkydive: pendingVoiceForSkydive, holdMode: false });
    }
  });

  function onAssistantReplyForVoice(replyText) {
    if (!state.voiceHandsFree) return;
    const clean = String(replyText || "").replace(/```[\s\S]*?```/g, "代码已输出。").replace(/[#*`_>]/g, "").trim();
    if (!clean) return;
    const ov = $("voice-overlay");
    if (ov) {
      ov.classList.remove("hidden", "canceling");
      if ($("voice-pill-lbl")) $("voice-pill-lbl").textContent = "回复播报中…（点球体打断）";
      if ($("voice-live-card")) {
        $("voice-live-card").textContent = clean.slice(0, 140) + (clean.length > 140 ? "…" : "");
        $("voice-live-card").classList.remove("placeholder");
      }
      if ($("voice-hint")) $("voice-hint").textContent = "连续语音模式：播报结束自动重新开始聆听";
      $("voice-actions")?.classList.remove("hidden");
    }
    state._voiceAwaitingSpeakEnd = true;
    const chunks = clean.slice(0, 420).split(/(?<=[。！？!?])/).map((s) => s.trim()).filter((s) => s.length >= 2);
    stopTtsAudio();
    for (const seg of (chunks.length ? chunks : [clean.slice(0, 200)])) enqueueTts(seg);
  }

  async function startVoiceListen({ forSkydive = false, holdMode = false } = {}) {
    stopTtsAudio();
    pendingVoiceForSkydive = forSkydive;

    // 1) If already listening, finish and send
    if (state.skyListening) {
      await finishOrCancelVoice(false);
      return;
    }

    // 2) Tier 1: Android Native Headless SpeechRecognizer (ZERO ugly system popup!) + Live RMS WAV
    if (window.ElaraVoice) {
      if (!window.ElaraVoice.hasAudioPermission()) {
        window.__elaraAudioPermResult = (granted) => {
          window.__elaraAudioPermResult = null;
          if (granted) startVoiceListen({ forSkydive, holdMode: false });
          else toast("未授予麦克风权限，无法使用语音输入", "err");
        };
        window.ElaraVoice.requestAudioPermission();
        toast("请在弹窗中允许麦克风权限");
        return;
      }
      if (window.ElaraVoice.hasHeadlessSpeech?.()) {
        showVoiceOverlay({ holdMode, status: "我在听" });
        setVoiceBusyUI(true, forSkydive, "我在听…");
        headlessSpeechActive = true;
        if (window.ElaraVoice.startHeadlessSpeech()) return;
        headlessSpeechActive = false;
      }
      if (window.ElaraVoice.startWavRecord && window.ElaraVoice.startWavRecord()) {
        showVoiceOverlay({ holdMode, status: "高精收音中" });
        if ($("voice-live-card")) $("voice-live-card").textContent = "正在高保真收音，说完点「说完发送」转文字…";
        setVoiceBusyUI(true, forSkydive, "正在收音…");
        nativeWavActive = true;
        return;
      }
      toast("当前设备未开启语音识别引擎，请检查麦克风权限", "err");
      return;
    }

    // 3) Tier 2: Browser MediaRecorder + Live WebAudio RMS -> Offline/Cloud STT
    if (window.MediaRecorder && navigator.mediaDevices?.getUserMedia) {
      try {
        webRecStream = await navigator.mediaDevices.getUserMedia({ audio: true });
        webRecChunks = [];
        try {
          const AC = window.AudioContext || window.webkitAudioContext;
          if (AC) {
            webAudioCtx = new AC();
            const src = webAudioCtx.createMediaStreamSource(webRecStream);
            webAnalyser = webAudioCtx.createAnalyser();
            webAnalyser.fftSize = 256;
            src.connect(webAnalyser);
            const arr = new Uint8Array(webAnalyser.frequencyBinCount);
            const pump = () => {
              if (!webAnalyser || !state.skyListening) return;
              webAnalyser.getByteTimeDomainData(arr);
              let sum = 0;
              for (let i = 0; i < arr.length; i++) { const d = (arr[i] - 128) / 128; sum += d * d; }
              const rms = Math.sqrt(sum / arr.length);
              stopAmbientVoiceWave();
              updateVoiceEq(Math.min(100, Math.round(rms * 320)));
              webRmsRaf = requestAnimationFrame(pump);
            };
            webRmsRaf = requestAnimationFrame(pump);
          }
        } catch {}
        const mime = MediaRecorder.isTypeSupported("audio/webm;codecs=opus")
          ? "audio/webm;codecs=opus"
          : (MediaRecorder.isTypeSupported("audio/webm") ? "audio/webm" : "");
        webRec = mime ? new MediaRecorder(webRecStream, { mimeType: mime }) : new MediaRecorder(webRecStream);
        webRec.ondataavailable = (ev) => { if (ev.data && ev.data.size > 0) webRecChunks.push(ev.data); };
        webRec.onstop = async () => {
          const canceled = voiceCancelled;
          const stream = webRecStream; webRecStream = null;
          if (stream) stream.getTracks().forEach((t) => t.stop());
          const blob = new Blob(webRecChunks, { type: webRec?.mimeType || "audio/webm" });
          webRec = null; webRecChunks = [];
          if (canceled || blob.size < 400) { setVoiceBusyUI(false, forSkydive); return; }
          const buf = await blob.arrayBuffer();
          const bytes = new Uint8Array(buf);
          let bin = "";
          for (let i = 0; i < bytes.length; i += 8192) {
            bin += String.fromCharCode(...bytes.subarray(i, i + 8192));
          }
          await transcribeViaHostStt(btoa(bin), "webm", forSkydive);
        };
        showVoiceOverlay({ holdMode, status: "我在听" });
        setVoiceBusyUI(true, forSkydive, "正在收音…");
        webRec.start();
        return;
      } catch {
        // Fall through to Web Speech API
      }
    }

    // 4) Tier 3: Standard Web Speech API inside our same Luminous Voice Overlay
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
    showVoiceOverlay({ holdMode, status: "我在听" });
    setVoiceBusyUI(true, forSkydive, "停止语音（说话自动打断）");
    rec.onresult = (ev) => {
      stopTtsAudio();
      let finalTxt = "";
      let interim = "";
      for (let i = ev.resultIndex; i < ev.results.length; i++) {
        if (ev.results[i].isFinal) finalTxt += ev.results[i][0].transcript;
        else interim += ev.results[i][0].transcript;
      }
      if (interim) window.__elaraVoicePartial(interim);
      if (finalTxt.trim()) {
        voicePartialText = finalTxt.trim();
        if (!voiceHoldMode) {
          state.recognizer = null;
          try { rec.stop(); } catch {}
          setVoiceBusyUI(false, forSkydive);
          if (!voiceCancelled) dispatchVoiceText(finalTxt.trim(), forSkydive);
        }
      }
    };
    rec.onerror = rec.onend = () => {
      if (state.recognizer === rec) {
        state.recognizer = null;
        const p = voicePartialText.trim();
        setVoiceBusyUI(false, forSkydive);
        if (!voiceCancelled && p) dispatchVoiceText(p, forSkydive);
      }
    };
    rec.start();
  }

  // Bind Smooth Tap + Hold-to-Speak (Slide-Up-to-Cancel) on Composer Voice Button
  function bindHoldVoiceButton(btn) {
    if (!btn || btn.dataset.voiceBound) return;
    btn.dataset.voiceBound = "1";
    let holdTimer = null;
    let isHold = false;
    let startY = 0;
    let pointerActive = false;

    btn.addEventListener("pointerdown", (e) => {
      if (e.button && e.button !== 0) return;
      pointerActive = true;
      isHold = false;
      startY = e.clientY;
      try { btn.setPointerCapture(e.pointerId); } catch {}
      holdTimer = setTimeout(() => {
        if (!pointerActive || state.skyListening) return;
        isHold = true;
        startVoiceListen({ forSkydive: false, holdMode: true });
      }, 240);
    });
    btn.addEventListener("pointermove", (e) => {
      if (!pointerActive || !isHold) return;
      setVoiceCancelVisual(startY - e.clientY > 56);
    });
    const release = () => {
      if (!pointerActive) return;
      pointerActive = false;
      if (holdTimer) { clearTimeout(holdTimer); holdTimer = null; }
      if (isHold) {
        const cancel = voiceCancelled;
        isHold = false;
        finishOrCancelVoice(cancel);
      } else {
        startVoiceListen({ forSkydive: false, holdMode: false });
      }
    };
    btn.addEventListener("pointerup", release);
    btn.addEventListener("pointercancel", () => {
      pointerActive = false;
      if (holdTimer) { clearTimeout(holdTimer); holdTimer = null; }
      if (isHold) { isHold = false; finishOrCancelVoice(true); }
    });
  }
  bindHoldVoiceButton($("btn-chat-mic"));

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
      else if (st.accessibility_enabled && st.enabled) {
        tag.textContent = st.background_service ? "后台保活在线 ✓" : "已就绪 ✓";
        tag.className = "tag-pill ok";
      }
      else if (st.accessibility_enabled) { tag.textContent = "已授权 · 待开启"; tag.className = "tag-pill active"; }
      else { tag.textContent = "待授权无障碍"; tag.className = "tag-pill warn"; }
    }
    if (sub) {
      sub.textContent = st.connected
        ? `${st.device_name || "Android 手机"} (${st.screen_w || 0}×${st.screen_h || 0}) · 无障碍${st.accessibility_enabled ? "已开启" : "未开启"}${st.background_service ? " · 后台切出仍可控" : ""}${st.foreground_package ? ` · 前台 ${st.foreground_package}` : ""}`
        : "用新版 ELARA Omni Android App（v0.23.0+）开启无障碍即可后台持续在线操控手机";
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
    onAssistantReplyForVoice,
  };
};
