// ChatGPT-Style Fullscreen Live Voice Call & Live Video Call Stage
// Supports continuous full-duplex conversation, live camera / screen-share frame capture,
// barge-in interruption, Digital Human persona & voice switching, and offline/online TTS.
window.createCallStage = function ({
  $, api, esc, state, toast, sendPrompt, skydive, getActiveAvatar, openAvatarPicker,
}) {
  let active = false;
  let mode = "voice"; // "voice" | "video"
  let muted = false;
  let captionsOn = true;
  let facingMode = "user"; // "user" | "environment"
  let isScreenShare = false;
  let videoStream = null;
  let startedAt = 0;
  let timerHandle = null;
  let callState = "idle"; // "listening" | "thinking" | "speaking" | "muted"
  let awaitingReply = false;
  let fullBodyMode = true; // Anthropomorphic full-body Live2D / 3D presentation by default in voice call!
  let callStageInst = null;

  // Dedicated in-call speech recognizer + MediaRecorder fallback
  let recObj = null;
  let micStream = null;
  let mediaRec = null;
  let mediaChunks = [];
  let audioCtx = null;
  let analyser = null;
  let rmsRaf = 0;
  let speakEnergyTimer = null;
  let partialTranscript = "";

  function avatarImgUrl(av) {
    const raw = av?.portrait_url || "/vendor/posters/elara.jpg";
    if (!state.token || !raw.startsWith("/api/")) return raw;
    return `${raw}${raw.includes("?") ? "&" : "?"}token=${encodeURIComponent(state.token)}`;
  }

  function avatarIconUrl(av) {
    const raw = av?.icon_url || av?.portrait_url || "/vendor/posters/elara_head.jpg";
    if (!state.token || !raw.startsWith("/api/")) return raw;
    return `${raw}${raw.includes("?") ? "&" : "?"}token=${encodeURIComponent(state.token)}`;
  }

  function setEnergy(norm) {
    const v = Math.max(0.06, Math.min(1, Number(norm || 0)));
    const orb = $("call-avatar-orb");
    if (orb) orb.style.setProperty("--call-energy", v.toFixed(3));
    if (callStageInst?.setMouthOpen && callState === "speaking") {
      callStageInst.setMouthOpen(v);
    }
    const bars = document.querySelectorAll("#call-eq-mini i");
    const t = Date.now() / 110;
    bars.forEach((b, i) => {
      const s = Math.max(0.22, Math.min(1, (0.2 + v * 0.85) * (0.72 + 0.28 * Math.sin(t + i * 1.1))));
      b.style.transform = `scaleY(${s.toFixed(2)})`;
    });
  }

  function disposeCall3d() {
    if (callStageInst) {
      try { callStageInst.dispose(); } catch {}
      callStageInst = null;
    }
  }

  function withTokenUrl(rawUrl) {
    if (!state.token || !rawUrl || !rawUrl.startsWith("/api/")) return rawUrl || "";
    return `${rawUrl}${rawUrl.includes("?") ? "&" : "?"}token=${encodeURIComponent(state.token)}`;
  }

  function applyCallPresentation(av) {
    const orb = $("call-avatar-orb");
    const cv = $("call-3d-canvas");
    const img = $("call-avatar-img");
    if (!orb) return;
    const useFull = mode === "voice" && fullBodyMode;
    orb.classList.toggle("fullbody", useFull);
    const hasRig2d = Boolean(av?.has_rig2d && av?.rig2d_url);
    const hasL2d = Boolean(av?.live2d_model_url || av?.has_live2d);
    const wantRig2d = useFull && hasRig2d && typeof window.mountElaraRig2DStage === "function";
    const wantL2d = useFull && !wantRig2d && hasL2d && typeof window.mountElaraLive2DStage === "function" && (av?.driver_mode === "live_2d" || !av?.has_model_3d);
    const can3d = useFull && !wantRig2d && !wantL2d && !window.__ELARA_STANDALONE__ && typeof window.mountElara3DStage === "function" && (av?.driver_mode === "vrm_3d" || av?.has_model_3d);
    if (wantRig2d && cv) {
      cv.classList.remove("hidden");
      img?.classList.add("hidden");
      disposeCall3d();
      callStageInst = window.mountElaraRig2DStage(cv, orb, {
        rigUrl: withTokenUrl(av.rig2d_url),
        cameraPreset: "portrait",
        onState: (st) => {
          if (st === "fallback") {
            cv.classList.add("hidden");
            img?.classList.remove("hidden");
          }
        },
      });
    } else if (wantL2d && cv) {
      cv.classList.remove("hidden");
      img?.classList.add("hidden");
      disposeCall3d();
      callStageInst = window.mountElaraLive2DStage(cv, orb, {
        modelUrl: withTokenUrl(av.live2d_model_url || "/vendor/live2d/hiyori/Hiyori.model3.json"),
        cameraPreset: "portrait",
        onState: (st) => {
          if (st === "fallback") {
            cv.classList.add("hidden");
            img?.classList.remove("hidden");
          }
        },
      });
    } else if (can3d && cv) {
      cv.classList.remove("hidden");
      img?.classList.add("hidden");
      const rawUrl = av?.model_3d_url || `/api/avatars/${encodeURIComponent(av?.id || "builtin_elara")}/model3d`;
      disposeCall3d();
      callStageInst = window.mountElara3DStage(cv, orb, {
        modelUrl: withTokenUrl(rawUrl),
        cameraPreset: "full",
        lightPreset: "mist",
        showRing: true,
        onState: (st) => {
          if (st === "fallback") {
            cv.classList.add("hidden");
            img?.classList.remove("hidden");
          }
        },
      });
    } else {
      disposeCall3d();
      cv?.classList.add("hidden");
      img?.classList.remove("hidden");
    }
  }

  function syncActiveAvatar(av) {
    const cur = av || getActiveAvatar?.() || { name: "艾拉拉", role: "全能个人伴侣", icon_url: "/vendor/posters/elara_head.jpg?v=2", portrait_url: "/vendor/posters/elara.jpg", voice_id: "xiaoyi" };
    const ico = avatarIconUrl(cur);
    const full = avatarImgUrl(cur);
    const useFull = mode === "voice" && fullBodyMode;
    if ($("call-id-thumb")) $("call-id-thumb").src = ico;
    if ($("call-avatar-img")) $("call-avatar-img").src = useFull ? full : ico;
    if ($("call-id-name")) $("call-id-name").textContent = cur.name || "艾拉拉";
    if (active) applyCallPresentation(cur);
  }

  function updateStatusUI(nextState, label) {
    callState = nextState;
    const orb = $("call-avatar-orb");
    if (orb) {
      orb.classList.toggle("speaking", nextState === "speaking");
      orb.classList.toggle("thinking", nextState === "thinking");
    }
    if (callStageInst) {
      if (nextState === "thinking") {
        callStageInst.setMood?.("thinking");
        callStageInst.setExpression?.("focus");
      } else if (nextState === "speaking") {
        callStageInst.setMood?.("happy");
        callStageInst.setExpression?.("happy");
      } else {
        callStageInst.setMouthOpen?.(0);
        callStageInst.setMood?.("idle");
        callStageInst.setExpression?.("default");
      }
    }
    if ($("call-status-text")) {
      $("call-status-text").textContent = label || (
        nextState === "listening" ? (mode === "video" ? "视频通话中 · 我在看也在听…" : "语音通话中 · 我在听…")
          : nextState === "thinking" ? "思考中…"
            : nextState === "speaking" ? "回复中 · 点头像可随时打断"
              : "麦克风已静音"
      );
    }
    if ($("btn-call-mute")) {
      $("btn-call-mute").classList.toggle("muted", muted);
      $("btn-call-mute").title = muted ? "取消静音" : "静音麦克风";
    }
    if ($("btn-call-cam")) {
      $("btn-call-cam").classList.toggle("active", mode === "video");
    }
    $("btn-call-flip")?.classList.toggle("hidden", mode !== "video" || isScreenShare);
    $("btn-call-screen")?.classList.toggle("active", isScreenShare);
    $("call-stage")?.classList.toggle("video-mode", mode === "video");
    $("call-video-backdrop")?.classList.toggle("hidden", mode !== "video");
  }

  function setCaption(who, text) {
    const box = $("call-captions");
    if (!box) return;
    if (!captionsOn || !text) {
      box.classList.toggle("hidden", !captionsOn);
      return;
    }
    box.classList.remove("hidden");
    box.innerHTML = `<div class="call-cap-who">${esc(who)}</div><div>${esc(text)}</div>`;
    box.scrollTop = box.scrollHeight;
  }

  function stopVideoTracks() {
    if (videoStream) {
      videoStream.getTracks().forEach((t) => { try { t.stop(); } catch {} });
      videoStream = null;
    }
    const v = $("call-video-el");
    if (v) { v.srcObject = null; v.classList.remove("rear", "screen"); }
    isScreenShare = false;
  }

  async function startCamera() {
    stopVideoTracks();
    if (!navigator.mediaDevices?.getUserMedia) {
      toast("当前环境不支持调用摄像头，可点右上角「共享屏幕」开启画面互动", "info");
      return false;
    }
    try {
      videoStream = await navigator.mediaDevices.getUserMedia({
        video: { facingMode, width: { ideal: 1280 }, height: { ideal: 720 } },
        audio: false,
      });
      const v = $("call-video-el");
      if (v) {
        v.srcObject = videoStream;
        v.classList.toggle("rear", facingMode === "environment");
        v.classList.remove("screen");
        await v.play().catch(() => {});
      }
      isScreenShare = false;
      mode = "video";
      updateStatusUI(callState);
      return true;
    } catch {
      toast("未检测到可用摄像头或权限被拒绝，可点「共享屏幕」进行实时视频对话", "info");
      return false;
    }
  }

  async function startScreenShare() {
    if (!navigator.mediaDevices?.getDisplayMedia) {
      toast("当前设备不支持屏幕共享（可在手机使用前/后置摄像头视频通话）", "info");
      return false;
    }
    stopVideoTracks();
    try {
      videoStream = await navigator.mediaDevices.getDisplayMedia({ video: true, audio: false });
      const track = videoStream.getVideoTracks()[0];
      if (track) {
        track.onended = () => {
          if (active && isScreenShare) {
            stopVideoTracks();
            mode = "voice";
            updateStatusUI(callState);
          }
        };
      }
      const v = $("call-video-el");
      if (v) {
        v.srcObject = videoStream;
        v.classList.add("screen");
        v.classList.remove("rear");
        await v.play().catch(() => {});
      }
      isScreenShare = true;
      mode = "video";
      updateStatusUI(callState);
      toast("已开启实时屏幕画面通话，直接说话我就能看到屏幕内容", "ok");
      return true;
    } catch {
      return false;
    }
  }

  function captureLiveVideoFrameB64() {
    if (mode !== "video") return "";
    const v = $("call-video-el");
    if (!v || v.readyState < 2 || !v.videoWidth || !v.videoHeight) return "";
    const maxDim = 960;
    let w = v.videoWidth;
    let h = v.videoHeight;
    if (w > maxDim || h > maxDim) {
      const sc = maxDim / Math.max(w, h);
      w = Math.max(1, Math.round(w * sc));
      h = Math.max(1, Math.round(h * sc));
    }
    const cv = document.createElement("canvas");
    cv.width = w;
    cv.height = h;
    const ctx = cv.getContext("2d");
    ctx.drawImage(v, 0, 0, w, h);
    const dataUrl = cv.toDataURL("image/jpeg", 0.78);
    return dataUrl.split(",")[1] || "";
  }

  function stopMicCapture() {
    if (rmsRaf) { cancelAnimationFrame(rmsRaf); rmsRaf = 0; }
    if (audioCtx) { try { audioCtx.close(); } catch {} audioCtx = null; analyser = null; }
    if (recObj) { try { recObj.abort(); } catch {} recObj = null; }
    if (mediaRec && mediaRec.state === "recording") { try { mediaRec.stop(); } catch {} }
    mediaRec = null;
    mediaChunks = [];
    if (micStream) { micStream.getTracks().forEach((t) => { try { t.stop(); } catch {} }); micStream = null; }
    if (window.ElaraVoice?.cancelHeadlessSpeech) {
      try { window.ElaraVoice.cancelHeadlessSpeech(); } catch {}
    }
    setEnergy(0.08);
  }

  function stopSpeakPulse() {
    if (speakEnergyTimer) { clearInterval(speakEnergyTimer); speakEnergyTimer = null; }
    setEnergy(0.08);
  }

  function submitSpokenTurn(spoken) {
    const clean = String(spoken || "").trim();
    if (!clean || !active) return;
    stopMicCapture();
    awaitingReply = true;
    setCaption("我", clean);
    updateStatusUI("thinking", mode === "video" ? "正在看画面并思考…" : "思考中…");
    const frame = captureLiveVideoFrameB64();
    sendPrompt(clean, {
      extraImages: frame ? [frame] : [],
      isCall: true,
    });
  }

  async function startTurnListening() {
    if (!active || muted || awaitingReply) return;
    stopMicCapture();
    partialTranscript = "";
    updateStatusUI("listening");

    // Tier 1: Android Native Headless SpeechRecognizer
    if (window.ElaraVoice?.hasHeadlessSpeech?.()) {
      if (!window.ElaraVoice.hasAudioPermission()) {
        window.__elaraAudioPermResult = (ok) => {
          window.__elaraAudioPermResult = null;
          if (ok && active) startTurnListening();
          else toast("未授予麦克风权限，可在下方文字框直接互动", "info");
        };
        window.ElaraVoice.requestAudioPermission();
        return;
      }
      const prevPartial = window.__elaraVoicePartial;
      const prevFinal = window.__elaraVoiceFinal;
      const prevErr = window.__elaraVoiceError;
      const prevRms = window.__elaraVoiceRms;
      const restore = () => {
        window.__elaraVoicePartial = prevPartial;
        window.__elaraVoiceFinal = prevFinal;
        window.__elaraVoiceError = prevErr;
        window.__elaraVoiceRms = prevRms;
      };
      window.__elaraVoiceRms = (lvl) => { if (active) setEnergy(Number(lvl || 0) / 100); };
      window.__elaraVoicePartial = (txt) => {
        if (!active) return;
        partialTranscript = String(txt || "").trim();
        if (partialTranscript) setCaption("我（实时识别）", partialTranscript);
      };
      window.__elaraVoiceFinal = (txt) => {
        restore();
        const finalTxt = String(txt || partialTranscript || "").trim();
        if (active && !muted && finalTxt) submitSpokenTurn(finalTxt);
        else if (active && !muted && !awaitingReply) setTimeout(startTurnListening, 450);
      };
      window.__elaraVoiceError = () => {
        restore();
        const cap = partialTranscript.trim();
        if (active && !muted && cap) submitSpokenTurn(cap);
        else if (active && !muted && !awaitingReply) setTimeout(startTurnListening, 700);
      };
      if (window.ElaraVoice.startHeadlessSpeech()) return;
      restore();
    }

    // Tier 2: Web Speech API (Desktop Chrome / Edge instant zero-latency!)
    const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
    if (SR) {
      const rec = new SR();
      rec.lang = "zh-CN";
      rec.interimResults = true;
      rec.continuous = false;
      recObj = rec;
      rec.onresult = (ev) => {
        if (!active) return;
        let fin = "";
        let inter = "";
        for (let i = ev.resultIndex; i < ev.results.length; i++) {
          if (ev.results[i].isFinal) fin += ev.results[i][0].transcript;
          else inter += ev.results[i][0].transcript;
        }
        if (inter) {
          partialTranscript = inter.trim();
          setCaption("我", partialTranscript);
          setEnergy(0.45 + Math.random() * 0.35);
        }
        if (fin.trim()) {
          recObj = null;
          submitSpokenTurn(fin.trim());
        }
      };
      rec.onerror = rec.onend = () => {
        if (recObj === rec) {
          recObj = null;
          if (active && !muted && !awaitingReply) {
            if (partialTranscript.trim()) submitSpokenTurn(partialTranscript.trim());
            else setTimeout(startTurnListening, 550);
          }
        }
      };
      try {
        rec.start();
        return;
      } catch {
        recObj = null;
      }
    }

    // Tier 3: Fallback — prompt user to speak via push-to-send or text bar
    updateStatusUI("listening", "请直接点击下方「说话 / 发送」互动");
  }

  async function speakCallReply(replyText) {
    if (!active) return;
    const av = getActiveAvatar?.() || {};
    const voiceId = av.voice_id || $("sky-voice-sel")?.value || "xiaoyi";
    const clean = String(replyText || "")
      .replace(/```[\s\S]*?```/g, "代码内容已发送在聊天记录里。")
      .replace(/[#*`_>]/g, "")
      .trim();
    if (!clean) {
      awaitingReply = false;
      if (active && !muted) startTurnListening();
      return;
    }
    setCaption(av.name || "艾拉拉", clean);
    updateStatusUI("speaking");
    stopSpeakPulse();
    speakEnergyTimer = setInterval(() => {
      if (!active || callState !== "speaking") { stopSpeakPulse(); return; }
      setEnergy(0.32 + Math.abs(Math.sin(Date.now() / 160)) * 0.48);
    }, 90);

    skydive?.stopTtsAudio?.();
    const prevSel = $("sky-voice-sel")?.value;
    if ($("sky-voice-sel") && voiceId) $("sky-voice-sel").value = voiceId;
    try {
      const segs = clean.slice(0, 480).split(/(?<=[。！？!?])/).map((s) => s.trim()).filter((s) => s.length >= 2);
      const list = segs.length ? segs : [clean.slice(0, 220)];
      for (const seg of list) {
        if (!active || callState !== "speaking") break;
        if (window.__ELARA_STANDALONE__ && window.ElaraVoice?.speak) {
          await new Promise((resolve) => {
            const tm = setTimeout(resolve, Math.min(9500, Math.max(1600, seg.length * 250)));
            window.__elaraTtsDone = () => { clearTimeout(tm); resolve(); };
            try { window.ElaraVoice.speak(seg); } catch { clearTimeout(tm); resolve(); }
          });
        } else {
          const headers = { "Content-Type": "application/json" };
          if (state.token) headers["X-Elara-Token"] = state.token;
          const r = await fetch("/api/tts", {
            method: "POST",
            headers,
            body: JSON.stringify({ text: seg, voice: voiceId }),
          });
          if (r.ok && r.status !== 204) {
            const url = URL.createObjectURL(await r.blob());
            await new Promise((resolve) => {
              const au = new Audio(url);
              state.ttsAudio = au;
              callStageInst?.attachAudioElement?.(au);
              au.onended = au.onerror = () => {
                callStageInst?.setMouthOpen?.(0);
                URL.revokeObjectURL(url);
                resolve();
              };
              au.play().catch(resolve);
            });
          } else if (window.ElaraVoice?.speak) {
            await new Promise((resolve) => {
              const tm = setTimeout(resolve, Math.min(9500, Math.max(1600, seg.length * 250)));
              window.__elaraTtsDone = () => { clearTimeout(tm); resolve(); };
              try { window.ElaraVoice.speak(seg); } catch { clearTimeout(tm); resolve(); }
            });
          }
        }
      }
    } catch {
      // ignore tts error
    } finally {
      if ($("sky-voice-sel") && prevSel) $("sky-voice-sel").value = prevSel;
      stopSpeakPulse();
      awaitingReply = false;
      if (active && !muted) {
        setTimeout(() => { if (active && !muted && !awaitingReply) startTurnListening(); }, 320);
      } else if (active) {
        updateStatusUI("muted");
      }
    }
  }

  function updateClock() {
    if (!active || !$("call-id-sub")) return;
    const av = getActiveAvatar?.() || {};
    const sec = Math.max(0, Math.floor((Date.now() - startedAt) / 1000));
    const mm = String(Math.floor(sec / 60)).padStart(2, "0");
    const ss = String(sec % 60).padStart(2, "0");
    $("call-id-sub").textContent = `${mode === "video" ? "视频通话" : "语音通话"} · ${mm}:${ss} · ${av.voice_label || "自然音色"}`;
  }

  async function openCall({ mode: initMode = "voice" } = {}) {
    skydive?.stopTtsAudio?.();
    active = true;
    muted = false;
    awaitingReply = false;
    mode = initMode === "video" ? "video" : "voice";
    startedAt = Date.now();
    syncActiveAvatar();
    $("call-stage")?.classList.remove("hidden");
    window.__elaraPlaySound?.("start");
    setCaption(getActiveAvatar?.()?.name || "艾拉拉", mode === "video" ? "视频通话已接通，我能看到你的画面，直接说话吧！" : "语音通话已接通，直接说话吧，随时可以打断我。");
    updateStatusUI("listening");
    if (timerHandle) clearInterval(timerHandle);
    updateClock();
    timerHandle = setInterval(updateClock, 1000);
    if (mode === "video") {
      const camOk = await startCamera();
      if (!camOk) mode = "voice";
      updateStatusUI("listening");
    }
    startTurnListening();
  }

  function closeCall() {
    if (!active) return;
    active = false;
    awaitingReply = false;
    if (timerHandle) { clearInterval(timerHandle); timerHandle = null; }
    stopMicCapture();
    stopSpeakPulse();
    stopVideoTracks();
    disposeCall3d();
    skydive?.stopTtsAudio?.();
    $("call-stage")?.classList.add("hidden");
    window.__elaraPlaySound?.("cancel");
  }

  // Bind Stage Controls
  $("btn-call-hangup")?.addEventListener("click", closeCall);
  $("btn-call-mute")?.addEventListener("click", () => {
    muted = !muted;
    if (muted) {
      stopMicCapture();
      updateStatusUI("muted");
    } else {
      updateStatusUI("listening");
      if (!awaitingReply) startTurnListening();
    }
  });
  $("btn-call-cam")?.addEventListener("click", async () => {
    if (mode === "video") {
      stopVideoTracks();
      mode = "voice";
      updateStatusUI(callState);
      toast("已切回语音通话");
    } else {
      await startCamera();
    }
  });
  $("btn-call-flip")?.addEventListener("click", async () => {
    facingMode = facingMode === "user" ? "environment" : "user";
    await startCamera();
  });
  $("btn-call-screen")?.addEventListener("click", async () => {
    if (isScreenShare) {
      stopVideoTracks();
      mode = "voice";
      updateStatusUI(callState);
    } else {
      await startScreenShare();
    }
  });
  $("btn-call-captions")?.addEventListener("click", () => {
    captionsOn = !captionsOn;
    $("btn-call-captions")?.classList.toggle("active", captionsOn);
    $("call-captions")?.classList.toggle("hidden", !captionsOn);
  });
  $("call-avatar-orb")?.addEventListener("click", () => {
    if (!active) return;
    // Barge-in: tap Digital Human portrait to interrupt playback immediately and speak!
    if (callState === "speaking") {
      skydive?.stopTtsAudio?.();
      stopSpeakPulse();
      awaitingReply = false;
      muted = false;
      startTurnListening();
      toast("已打断，请继续说");
    }
  });
  $("btn-call-switch-av")?.addEventListener("click", () => openAvatarPicker?.());
  $("call-identity-pill")?.addEventListener("click", () => openAvatarPicker?.());

  const sendQuickInput = () => {
    const inp = $("call-quick-input");
    const txt = String(inp?.value || "").trim();
    if (!txt) return;
    inp.value = "";
    submitSpokenTurn(txt);
  };
  $("btn-call-quick-send")?.addEventListener("click", sendQuickInput);
  $("call-quick-input")?.addEventListener("keydown", (e) => {
    if (e.key === "Enter") { e.preventDefault(); sendQuickInput(); }
  });

  return {
    isActive: () => active,
    openCall,
    closeCall,
    syncActiveAvatar,
    onAssistantReply(text) {
      if (!active) return false;
      speakCallReply(text);
      return true;
    },
  };
};
