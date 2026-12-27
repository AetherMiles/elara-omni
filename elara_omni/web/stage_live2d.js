/* Real Open-Source Live2D Cubism 4 Interactive Stage for ELARA Omni.
 * Powered by PixiJS 6 + Live2D Cubism Core + pixi-live2d-display (Open-LLM-VTuber / Project AIRI stack).
 * Features:
 *   - Lazy on-demand loading of local /vendor/live2d/{pixi,live2dcubismcore,pixi-live2d-cubism4}.min.js
 *   - Smooth pointer gaze eye-tracking (eyes + head follow cursor/touch)
 *   - Real-time 60fps audio RMS lip-sync (`ParamMouthOpenY`) via WebAudio AnalyserNode OR external RMS energy
 *   - Interactive click/tap body reactions, expression/motion triggers, Full / Portrait / Closeup framing & drag pan
 */
(function () {
  "use strict";

  let runtimePromise = null;

  function loadScriptOnce(src) {
    return new Promise((resolve, reject) => {
      const existing = document.querySelector(`script[data-l2d-src="${src}"]`);
      if (existing) {
        if (existing.dataset.loaded === "1") { resolve(); return; }
        existing.addEventListener("load", () => resolve(), { once: true });
        existing.addEventListener("error", () => reject(new Error(`Failed to load ${src}`)), { once: true });
        return;
      }
      const s = document.createElement("script");
      s.src = src;
      s.async = false;
      s.dataset.l2dSrc = src;
      s.onload = () => { s.dataset.loaded = "1"; resolve(); };
      s.onerror = () => reject(new Error(`Failed to load ${src}`));
      document.head.appendChild(s);
    });
  }

  function ensureLive2DRuntime() {
    if (window.PIXI && window.PIXI.live2d && window.PIXI.live2d.Live2DModel) {
      return Promise.resolve(true);
    }
    if (runtimePromise) return runtimePromise;
    runtimePromise = (async () => {
      await loadScriptOnce("/vendor/live2d/live2dcubismcore.min.js");
      await loadScriptOnce("/vendor/live2d/pixi.min.js");
      await loadScriptOnce("/vendor/live2d/pixi-live2d-cubism4.min.js");
      if (!window.PIXI || !window.PIXI.live2d || !window.PIXI.live2d.Live2DModel) {
        throw new Error("Live2D runtime unavailable");
      }
      return true;
    })().catch((err) => {
      runtimePromise = null;
      throw err;
    });
    return runtimePromise;
  }

  window.mountElaraLive2DStage = function (canvas, wrap, opts) {
    if (!canvas || !wrap) return null;
    opts = opts || {};
    const modelUrl = String(opts.modelUrl || "/vendor/live2d/hiyori/Hiyori.model3.json");
    let disposed = false;
    let app = null;
    let model = null;
    let resizeObs = null;
    let mouthTarget = 0;
    let mouthSmooth = 0;
    let framing = String(opts.cameraPreset || "full"); // "full" | "portrait" | "closeup"
    let panX = 0;
    let panY = 0;
    let zoomMul = 1.0;
    let dragging = false;
    let dragX = 0;
    let dragY = 0;
    let dragMoved = false;
    let audioCtx = null;
    let analyser = null;
    let analyserBuf = null;
    let attachedAudioEl = null;
    let rafMouth = 0;
    let idleMoodTimer = 0;
    const ac = new AbortController();

    function notify(st, msg) {
      wrap.dataset.live2dState = st;
      if (typeof opts.onState === "function") opts.onState(st, msg || "");
    }

    function applyFraming() {
      if (!app || !model) return;
      const w = Math.max(120, wrap.clientWidth || 300);
      const h = Math.max(180, wrap.clientHeight || 420);
      if (app.renderer.width !== w || app.renderer.height !== h) {
        app.renderer.resize(w, h);
      }
      const origW = model.internalModel?.width || 1200;
      const origH = model.internalModel?.height || 2400;
      let baseScale = Math.min((w * 0.98) / origW, (h * 0.96) / origH);
      let yRatio = 0.52;
      if (framing === "portrait") {
        baseScale = Math.min((w * 1.48) / origW, (h * 1.48) / origH);
        yRatio = 0.78;
      } else if (framing === "closeup") {
        baseScale = Math.min((w * 2.25) / origW, (h * 2.25) / origH);
        yRatio = 1.15;
      }
      const finalScale = Math.max(0.05, baseScale * zoomMul);
      model.anchor.set(0.5, 0.5);
      model.scale.set(finalScale, finalScale);
      model.position.set(w * 0.5 + panX, h * yRatio + panY);
    }

    function driveMouthParam(val) {
      if (!model || !model.internalModel || !model.internalModel.coreModel) return;
      const cm = model.internalModel.coreModel;
      const v = Math.max(0, Math.min(1, Number(val) || 0));
      try {
        if (typeof cm.setParameterValueById === "function") {
          cm.setParameterValueById("ParamMouthOpenY", v);
          cm.setParameterValueById("PARAM_MOUTH_OPEN_Y", v);
        }
      } catch {}
    }

    function tickLipSync() {
      if (disposed) return;
      if (analyser && analyserBuf) {
        try {
          analyser.getByteTimeDomainData(analyserBuf);
          let sum = 0;
          for (let i = 0; i < analyserBuf.length; i++) {
            const d = (analyserBuf[i] - 128) / 128;
            sum += d * d;
          }
          const rms = Math.sqrt(sum / analyserBuf.length);
          mouthTarget = Math.min(1, rms * 4.8);
        } catch {}
      }
      mouthSmooth += (mouthTarget - mouthSmooth) * 0.36;
      if (mouthSmooth > 0.015 || mouthTarget > 0.015) {
        driveMouthParam(mouthSmooth);
      } else if (mouthSmooth > 0.001) {
        mouthSmooth = 0;
        driveMouthParam(0);
      }
      rafMouth = requestAnimationFrame(tickLipSync);
    }

    function attachAudioElement(audioEl) {
      if (!audioEl || attachedAudioEl === audioEl) return;
      attachedAudioEl = audioEl;
      try {
        const AC = window.AudioContext || window.webkitAudioContext;
        if (!AC) return;
        if (!audioCtx || audioCtx.state === "closed") audioCtx = new AC();
        if (audioCtx.state === "suspended") audioCtx.resume().catch(() => {});
        const src = audioCtx.createMediaElementSource(audioEl);
        analyser = audioCtx.createAnalyser();
        analyser.fftSize = 256;
        analyserBuf = new Uint8Array(analyser.frequencyBinCount);
        src.connect(analyser);
        analyser.connect(audioCtx.destination);
        audioEl.addEventListener("ended", () => { mouthTarget = 0; }, { once: true });
        audioEl.addEventListener("pause", () => { mouthTarget = 0; }, { once: true });
      } catch {
        // Fallback: animate expressive lip wave while audio plays if MediaElementSource restricted
        const pulse = setInterval(() => {
          if (disposed || audioEl.paused || audioEl.ended) {
            clearInterval(pulse);
            mouthTarget = 0;
            return;
          }
          mouthTarget = 0.25 + Math.random() * 0.65;
        }, 85);
      }
    }

    function triggerMotion(kind) {
      if (!model) return;
      try {
        if (kind === "tap" || kind === "wave" || kind === "happy") {
          const ok = model.motion("TapBody");
          if (!ok) model.motion("Idle");
        } else if (kind === "thinking") {
          model.motion("Idle", 2);
        } else if (kind === "reset") {
          panX = 0; panY = 0; zoomMul = 1.0; framing = "full";
          applyFraming();
          model.motion("Idle", 0);
        } else {
          model.motion("Idle");
        }
      } catch {
        try { model.motion("Idle"); } catch {}
      }
    }

    // Bind pointer gaze eye-tracking + smooth drag-to-pan + wheel zoom
    window.addEventListener("pointermove", (ev) => {
      if (disposed || !model) return;
      if (dragging) {
        const dx = ev.clientX - dragX;
        const dy = ev.clientY - dragY;
        if (Math.abs(dx) + Math.abs(dy) > 4) dragMoved = true;
        panX = Math.max(-140, Math.min(140, panX + dx));
        panY = Math.max(-180, Math.min(180, panY + dy));
        dragX = ev.clientX;
        dragY = ev.clientY;
        applyFraming();
        return;
      }
      const r = canvas.getBoundingClientRect();
      if (!r.width || !r.height) return;
      try {
        model.focus(ev.clientX - r.left, ev.clientY - r.top);
      } catch {}
    }, { passive: true, signal: ac.signal });

    canvas.addEventListener("pointerdown", (ev) => {
      if (ev.button !== 0 || !ev.isPrimary) return;
      dragging = true;
      dragMoved = false;
      dragX = ev.clientX;
      dragY = ev.clientY;
      try { canvas.setPointerCapture(ev.pointerId); } catch {}
    }, { signal: ac.signal });

    const endDrag = (ev) => {
      if (!dragging) return;
      dragging = false;
      try { canvas.releasePointerCapture(ev.pointerId); } catch {}
      if (!dragMoved && model) {
        triggerMotion("tap");
      }
    };
    canvas.addEventListener("pointerup", endDrag, { signal: ac.signal });
    canvas.addEventListener("pointercancel", endDrag, { signal: ac.signal });

    canvas.addEventListener("wheel", (ev) => {
      if (!model) return;
      ev.preventDefault();
      zoomMul = Math.max(0.65, Math.min(2.2, zoomMul * (ev.deltaY < 0 ? 1.08 : 0.92)));
      applyFraming();
    }, { passive: false, signal: ac.signal });

    notify("loading", "正在加载 Live2D Cubism 4 模型…");

    ensureLive2DRuntime()
      .then(async () => {
        if (disposed) return;
        const PIXI = window.PIXI;
        PIXI.utils.skipHello?.();
        const w = Math.max(120, wrap.clientWidth || 300);
        const h = Math.max(180, wrap.clientHeight || 420);
        app = new PIXI.Application({
          view: canvas,
          width: w,
          height: h,
          backgroundAlpha: 0,
          antialias: true,
          autoDensity: true,
          resolution: Math.min(2, window.devicePixelRatio || 1),
        });
        model = await PIXI.live2d.Live2DModel.from(modelUrl, {
          autoInteract: false,
          autoUpdate: true,
        });
        if (disposed) {
          try { model.destroy(); app.destroy(false); } catch {}
          return;
        }
        app.stage.addChild(model);
        applyFraming();
        if (typeof ResizeObserver === "function") {
          resizeObs = new ResizeObserver(() => applyFraming());
          resizeObs.observe(wrap);
        }
        rafMouth = requestAnimationFrame(tickLipSync);
        notify("ready", "Live2D Cubism 4 就绪");
      })
      .catch((err) => {
        if (!disposed) notify("fallback", String(err?.message || err || "Live2D 加载失败"));
      });

    return {
      setCameraPreset(p) {
        framing = p || "full";
        panX = 0; panY = 0; zoomMul = 1.0;
        applyFraming();
      },
      setMood(m) { triggerMotion(m); },
      setMouthOpen(v) { mouthTarget = Math.max(0, Math.min(1, Number(v) || 0)); },
      attachAudioElement,
      dispose() {
        disposed = true;
        ac.abort();
        if (rafMouth) cancelAnimationFrame(rafMouth);
        if (idleMoodTimer) clearInterval(idleMoodTimer);
        if (resizeObs) { try { resizeObs.disconnect(); } catch {} }
        if (audioCtx) { try { audioCtx.close(); } catch {} audioCtx = null; }
        if (model) { try { model.destroy(); } catch {} model = null; }
        if (app) { try { app.destroy(false, { children: true }); } catch {} app = null; }
      },
    };
  };
})();
