// ELARA Omni Studio-Grade Digital Human Asset Hub
// Triple-Mode Interactive Showcase:
//   1. Real Live2D Cubism 4 (PixiJS + pixi-live2d-display: gaze tracking, tap reactions & TTS lip-sync!)
//   2. Real WebGL2 41-Bone 3D Full-Body Stage (.glb / .vrm with direct 360° orbit, poses & framing)
//   3. Full-Bleed Anthropomorphic Standing Portrait Studio (3:4 / 9:16)
window.createAvatarsHub = function ({
  $, api, esc, state, toast, openDialog, resolveDevhubUrl, onActiveChanged, onStartCall,
}) {
  let sourceFilter = "all";
  let stageMode = "live2d"; // "live2d" | "3d" | "2d"
  let activeStageInst = null;
  let pendingPortraitB64 = "";
  let pendingModel3dB64 = "";
  let pendingLive2dZipB64 = "";

  const DRIVER_LABELS = {
    live_2d: "Live2D 眼动口型",
    vrm_3d: "3D 全身骨骼",
    livetalking: "LiveTalking 推流",
  };
  const SOURCE_LABELS = {
    devhub: "DevHub 同步",
    omni: "本机自建",
    builtin: "内置预设",
  };

  function withToken(raw) {
    if (!state.token || !raw || !raw.startsWith("/api/")) return raw || "/vendor/posters/elara.jpg";
    return `${raw}${raw.includes("?") ? "&" : "?"}token=${encodeURIComponent(state.token)}`;
  }

  function portraitSrc(av) {
    return withToken(av?.portrait_url || "/vendor/posters/elara.jpg");
  }

  function model3dSrc(av) {
    const raw = av?.model_3d_url || `/api/avatars/${encodeURIComponent(av?.id || "builtin_elara")}/model3d`;
    return withToken(raw);
  }

  function live2dSrc(av) {
    const raw = av?.live2d_model_url || "/vendor/live2d/hiyori/Hiyori.model3.json";
    return withToken(raw);
  }

  function getActive() {
    const list = state.boot?.avatars || [];
    return state.boot?.active_avatar || list.find((a) => a.active) || list[0] || {
      id: "builtin_elara", name: "艾拉拉", role: "全能个人伴侣", voice_id: "xiaoyi",
      voice_label: "晓伊 · 灵动女声", driver_mode: "live_2d", has_live2d: true, has_model_3d: true,
      live2d_model_url: "/vendor/live2d/hiyori/Hiyori.model3.json",
      portrait_url: "/vendor/posters/elara.jpg",
      model_3d_url: "/api/avatars/builtin_elara/model3d",
    };
  }

  function defaultModeFor(av) {
    if (av?.has_live2d || av?.live2d_model_url) return "live2d";
    if (av?.has_model_3d && !window.__ELARA_STANDALONE__) return "3d";
    return "2d";
  }

  function disposeStage() {
    if (activeStageInst) {
      try { activeStageInst.dispose(); } catch {}
      activeStageInst = null;
    }
  }

  function setStageStatusText(txt) {
    const pill = $("av-stage-live-pill");
    if (pill && txt) pill.textContent = txt;
  }

  function mountInteractiveStage(av, mode) {
    disposeStage();
    const wrap = $("av-stage-wrap");
    const canvas = $("av-stage-canvas");
    if (!wrap || !canvas) return;
    if (mode === "live2d" && typeof window.mountElaraLive2DStage === "function") {
      setStageStatusText("Live2D · 加载中…");
      activeStageInst = window.mountElaraLive2DStage(canvas, wrap, {
        modelUrl: live2dSrc(av),
        cameraPreset: "full",
        onState: (st) => {
          const fb = $("av-stage-fb");
          if (st === "ready") {
            setStageStatusText("Live2D Cubism 4 · 眼动+口型同步");
            fb?.classList.add("hidden");
          } else if (st === "fallback") {
            setStageStatusText("全身立绘模式");
            fb?.classList.remove("hidden");
          }
        },
      });
    } else if (mode === "3d" && typeof window.mountElara3DStage === "function") {
      setStageStatusText("3D 全身骨骼 · 加载中…");
      activeStageInst = window.mountElara3DStage(canvas, wrap, {
        modelUrl: model3dSrc(av),
        cameraPreset: "full",
        lightPreset: "mist",
        showRing: true,
        onState: (st) => {
          const fb = $("av-stage-fb");
          if (st === "ready") {
            setStageStatusText("WebGL2 41 骨骼 · 拖拽 360°");
            fb?.classList.add("hidden");
          } else if (st === "fallback") {
            setStageStatusText("全身立绘模式");
            fb?.classList.remove("hidden");
          }
        },
      });
    }
  }

  async function previewVoice(voiceId, name) {
    const sample = `你好，我是${name || "艾拉拉"}，现在支持 Live2D 实时口型同步、眼动追踪和全双工语音视频通话。`;
    if (window.__ELARA_STANDALONE__ && window.ElaraVoice?.speak) {
      window.ElaraVoice.speak(sample);
      return;
    }
    try {
      const headers = { "Content-Type": "application/json" };
      if (state.token) headers["X-Elara-Token"] = state.token;
      const r = await fetch("/api/tts", {
        method: "POST", headers, body: JSON.stringify({ text: sample, voice: voiceId || "xiaoyi" }),
      });
      if (!r.ok || r.status === 204) { toast("当前未启用在线音色预览"); return; }
      const url = URL.createObjectURL(await r.blob());
      const au = new Audio(url);
      // Real-time Live2D audio lip-sync while previewing voice!
      if (activeStageInst?.attachAudioElement) {
        activeStageInst.attachAudioElement(au);
        activeStageInst.setMood?.("happy");
      }
      au.onended = au.onerror = () => {
        activeStageInst?.setMouthOpen?.(0);
        URL.revokeObjectURL(url);
      };
      au.play().catch(() => {});
    } catch {
      toast("音色试听失败", "err");
    }
  }

  async function activateAvatar(id) {
    const r = await api("/api/avatars/activate", { method: "POST", body: JSON.stringify({ id }) });
    if (!r.ok) { toast(r.error || "切换数字人失败", "err"); return; }
    state.boot.avatars = r.avatars;
    state.boot.active_avatar = r.active_avatar;
    stageMode = defaultModeFor(r.active_avatar);
    onActiveChanged?.(r.active_avatar);
    render();
    toast(`已切换当前数字人：${r.active_avatar.name}`, "ok");
  }

  function render() {
    const all = state.boot?.avatars || [];
    const active = getActive();
    if ($("av-total-count")) $("av-total-count").textContent = `共 ${all.length} 位数字人`;

    const hero = $("av-hero-card");
    if (hero && active) {
      const studioUrl = resolveDevhubUrl ? resolveDevhubUrl("/studio/avatars/") : "http://127.0.0.1:8000/studio/avatars/";
      const hasL2d = Boolean(active.has_live2d || active.live2d_model_url);
      const can3d = !window.__ELARA_STANDALONE__ && typeof window.mountElara3DStage === "function";
      let effMode = stageMode;
      if (effMode === "live2d" && !hasL2d) effMode = (can3d && active.has_model_3d) ? "3d" : "2d";
      if (effMode === "3d" && !can3d) effMode = hasL2d ? "live2d" : "2d";
      const isInteractive = effMode === "live2d" || effMode === "3d";

      hero.innerHTML = `
        <div class="av-stage-col">
          <div class="av-stage-tabs">
            <button type="button" class="av-seg-btn ${effMode === "live2d" ? "active" : ""}" data-stage-m="live2d" ${hasL2d ? "" : 'title="上传 Live2D .zip 模型后可用"'}>Live2D 全身</button>
            <button type="button" class="av-seg-btn ${effMode === "3d" ? "active" : ""}" data-stage-m="3d">3D 骨骼</button>
            <button type="button" class="av-seg-btn ${effMode === "2d" ? "active" : ""}" data-stage-m="2d">全身立绘</button>
          </div>
          <div id="av-stage-wrap" class="av-fullbody-stage">
            <span id="av-stage-live-pill" class="av-stage-pill">${effMode === "live2d" ? "Live2D Cubism 4 · 眼动+口型同步" : (effMode === "3d" ? "WebGL2 41 骨骼 · 拖拽 360°" : "全身立绘 · 3:4 展示")}</span>
            <div class="av-stage-3d ${isInteractive ? "" : "hidden"}">
              <canvas id="av-stage-canvas" class="av-stage-canvas"></canvas>
              <div id="av-stage-fb" class="av-stage-fb hidden">
                <img src="${esc(portraitSrc(active))}" class="av-fullbody-img" alt="${esc(active.name)}" />
              </div>
              <div class="av-stage-bar">
                <div class="av-stage-grp">
                  <button type="button" class="av-mini-chip active" data-cam="full">全身</button>
                  <button type="button" class="av-mini-chip" data-cam="portrait">半身</button>
                  <button type="button" class="av-mini-chip" data-cam="closeup">特写</button>
                </div>
                <div class="av-stage-grp">
                  <button type="button" class="av-mini-chip" data-mood="wave">互动</button>
                  <button type="button" class="av-mini-chip" data-mood="happy">开心</button>
                  <button type="button" class="av-mini-chip" data-mood="thinking">思考</button>
                  <button type="button" class="av-mini-chip" data-mood="${effMode === "live2d" ? "reset" : "spin"}">${effMode === "live2d" ? "重置" : "旋转"}</button>
                </div>
              </div>
            </div>
            <div class="av-stage-2d ${isInteractive ? "hidden" : ""}">
              <img src="${esc(portraitSrc(active))}" class="av-fullbody-img" alt="${esc(active.name)}" />
            </div>
          </div>
        </div>
        <div class="av-hero-info">
          <div class="av-hero-top">
            <div class="av-hero-name">
              <span>${esc(active.name)}</span>
              <span class="tag-pill active">当前启用</span>
              <span class="tag-pill">${esc(SOURCE_LABELS[active.source] || active.source)}</span>
              ${hasL2d ? '<span class="tag-pill ok">Live2D</span>' : ""}
            </div>
            <div class="av-hero-role">${esc(active.role)}</div>
          </div>

          <div class="av-spec-strip">
            <div class="av-spec-item">
              <small>专属音色</small>
              <b>${esc(active.voice_label || active.voice_id)}</b>
            </div>
            <div class="av-spec-item">
              <small>驱动引擎</small>
              <b>${esc(DRIVER_LABELS[active.driver_mode] || active.driver_mode)}</b>
            </div>
            <div class="av-spec-item">
              <small>交互能力</small>
              <b>${hasL2d ? "眼动 · 物理 · 实时口型" : (active.has_model_3d ? "41 骨骼 · 360° 旋转" : "立绘 · 全双工通话")}</b>
            </div>
          </div>

          <div class="av-hero-persona-box">
            <div class="av-persona-k">角色人设提示词</div>
            <div class="av-hero-persona">${esc(active.persona_prompt || "默认全能个人智能体人设，支持全身拟人展示、多模态问答、电脑/手机后台操控与实时通话。")}</div>
          </div>

          <div class="av-hero-actions">
            <button type="button" id="btn-av-hero-voice" class="av-primary-btn">
              <svg viewBox="0 0 24 24"><path d="M22 16.92v3a2 2 0 0 1-2.18 2 19.79 19.79 0 0 1-8.63-3.07 19.5 19.5 0 0 1-6-6 19.79 19.79 0 0 1-3.07-8.67A2 2 0 0 1 4.11 2h3a2 2 0 0 1 2 1.72c.13.96.36 1.9.7 2.81a2 2 0 0 1-.45 2.11L8.09 9.91a16 16 0 0 0 6 6l1.27-1.27a2 2 0 0 1 2.11-.45c.91.34 1.85.57 2.81.7A2 2 0 0 1 22 16.92z"/></svg>
              <span>发起语音通话</span>
            </button>
            <button type="button" id="btn-av-hero-video" class="av-soft-btn">视频通话</button>
            <button type="button" id="btn-av-hero-sample" class="av-ghost-btn">${effMode === "live2d" ? "试听音色 (口型同步)" : "试听音色"}</button>
            <a class="av-ghost-btn" style="text-decoration:none;" href="${esc(studioUrl)}" target="_blank" rel="noopener">DevHub 工坊 ↗</a>
          </div>
        </div>`;

      $("btn-av-hero-voice").onclick = () => onStartCall?.("voice");
      $("btn-av-hero-video").onclick = () => onStartCall?.("video");
      $("btn-av-hero-sample").onclick = () => previewVoice(active.voice_id, active.name);
      hero.querySelectorAll("[data-stage-m]").forEach((b) => {
        b.onclick = () => {
          const target = b.dataset.stageM;
          if (target === "live2d" && !hasL2d) {
            toast("该数字人尚未绑定 Live2D 模型包，可在「创建数字人」上传任意 Live2D .zip", "info");
            return;
          }
          if (target === "3d" && !can3d) {
            toast("手机独立版默认展示 Live2D 与全身立绘；联动电脑可开启 3D 骨骼舞台", "info");
            return;
          }
          stageMode = target;
          render();
        };
      });
      hero.querySelectorAll("[data-cam]").forEach((b) => {
        b.onclick = () => {
          hero.querySelectorAll("[data-cam]").forEach((x) => x.classList.remove("active"));
          b.classList.add("active");
          activeStageInst?.setCameraPreset?.(b.dataset.cam);
        };
      });
      hero.querySelectorAll("[data-mood]").forEach((b) => {
        b.onclick = () => activeStageInst?.setMood?.(b.dataset.mood);
      });
      if (isInteractive) requestAnimationFrame(() => mountInteractiveStage(active, effMode));
      else disposeStage();
    }

    document.querySelectorAll("[data-av-filter]").forEach((b) => {
      b.classList.toggle("active", b.dataset.avFilter === sourceFilter);
    });

    const filtered = all.filter((a) => sourceFilter === "all" || a.source === sourceFilter);
    const grid = $("av-grid");
    if (!grid) return;
    if (!filtered.length) {
      grid.innerHTML = `<div class="group-card pad" style="grid-column:1/-1;text-align:center;color:var(--ink-faint);">当前分类下暂无数字人资产；点右上角「创建数字人」上传立绘、Live2D .zip 或 3D .glb 模型。</div>`;
      return;
    }
    grid.innerHTML = filtered.map((a) => `
      <article class="av-card ${a.active ? "active" : ""}">
        <div class="av-card-poster">
          <img src="${esc(portraitSrc(a))}" class="av-card-poster-img" alt="${esc(a.name)}" loading="lazy" />
          <div class="av-card-poster-scrim"></div>
          <span class="av-card-src-badge">${esc(SOURCE_LABELS[a.source] || a.source)}</span>
          ${a.has_live2d ? '<span class="av-card-l2d-badge">Live2D</span>' : (a.has_model_3d ? '<span class="av-card-3d-badge">3D 全身</span>' : "")}
        </div>
        <div class="av-card-body">
          <div class="av-card-name">
            <span>${esc(a.name)}</span>
            ${a.active ? '<span class="tag-pill active">使用中</span>' : ""}
          </div>
          <div class="av-card-role">${esc(a.role)} · ${esc(a.voice_label || a.voice_id)}</div>
          <div class="av-card-persona">${esc(a.persona_prompt || "默认全能个人伴侣人设。")}</div>
          <div class="av-card-foot">
            ${a.active
              ? '<button type="button" class="av-soft-btn sm" data-av-call-v="' + esc(a.id) + '">发起通话</button>'
              : '<button type="button" class="av-primary-btn sm" data-av-use="' + esc(a.id) + '">设为当前</button>'}
            <button type="button" class="av-ghost-btn sm" data-av-listen="${esc(a.voice_id)}" data-av-lname="${esc(a.name)}">试听</button>
            ${a.source === "omni"
              ? '<button type="button" class="av-del-btn sm" data-av-del="' + esc(a.id) + '">删除</button>'
              : ""}
          </div>
        </div>
      </article>`).join("");

    grid.querySelectorAll("[data-av-use]").forEach((b) => { b.onclick = () => activateAvatar(b.dataset.avUse); });
    grid.querySelectorAll("[data-av-call-v]").forEach((b) => { b.onclick = () => onStartCall?.("voice"); });
    grid.querySelectorAll("[data-av-listen]").forEach((b) => { b.onclick = () => previewVoice(b.dataset.avListen, b.dataset.avLname); });
    grid.querySelectorAll("[data-av-del]").forEach((b) => {
      b.onclick = async () => {
        const ok = await openDialog({ title: "删除数字人资产", body: "删除后将无法恢复，确定要删除这个自定义数字人吗？", confirmText: "确认删除", danger: true });
        if (!ok) return;
        const r = await api(`/api/avatars/${encodeURIComponent(b.dataset.avDel)}`, { method: "DELETE" });
        if (!r.ok) { toast(r.error || "删除失败", "err"); return; }
        state.boot.avatars = r.avatars;
        state.boot.active_avatar = r.active_avatar;
        onActiveChanged?.(r.active_avatar);
        render();
        toast("已删除该数字人资产");
      };
    });
  }

  async function show() {
    try {
      const d = await api("/api/avatars");
      if (state.boot && Array.isArray(d.avatars)) {
        state.boot.avatars = d.avatars;
        state.boot.active_avatar = d.active_avatar;
        stageMode = defaultModeFor(d.active_avatar);
        onActiveChanged?.(d.active_avatar);
      }
    } catch {}
    render();
  }

  function openQuickPicker() {
    const sheet = $("avatar-picker-sheet");
    const box = $("avatar-picker-list");
    if (!sheet || !box) return;
    const all = state.boot?.avatars || [];
    box.innerHTML = all.map((a) => `
      <div class="group-row clickable" data-pick-av="${esc(a.id)}">
        <img src="${esc(portraitSrc(a))}" class="av-card-img" style="width:42px;height:56px;border-radius:10px;object-position:top center;" alt="${esc(a.name)}" />
        <div class="row-body">
          <div class="row-title">${esc(a.name)} ${a.active ? '<span class="tag-pill active">当前</span>' : ""}</div>
          <div class="row-sub">${esc(a.role)} · ${esc(a.voice_label || a.voice_id)}</div>
        </div>
        <span class="chev">›</span>
      </div>`).join("");
    box.querySelectorAll("[data-pick-av]").forEach((row) => {
      row.onclick = async () => {
        sheet.classList.add("hidden");
        await activateAvatar(row.dataset.pickAv);
      };
    });
    sheet.classList.remove("hidden");
  }

  function fmtSize(bytes) {
    if (!bytes) return "";
    if (bytes >= 1048576) return `${(bytes / 1048576).toFixed(1)} MB`;
    return `${Math.max(1, Math.round(bytes / 1024))} KB`;
  }

  function setDriverSeg(val) {
    if ($("av-in-driver")) $("av-in-driver").value = val;
    document.querySelectorAll("#av-driver-seg [data-av-drv]").forEach((b) => {
      b.classList.toggle("active", b.dataset.avDrv === val);
    });
  }

  function handlePhotoFile(f) {
    if (!f) return;
    const reader = new FileReader();
    reader.onload = () => {
      const img = new Image();
      img.onload = () => {
        const maxD = 1280;
        let w = img.naturalWidth || img.width;
        let h = img.naturalHeight || img.height;
        if (w > maxD || h > maxD) {
          const sc = maxD / Math.max(w, h);
          w = Math.max(1, Math.round(w * sc));
          h = Math.max(1, Math.round(h * sc));
        }
        const cv = document.createElement("canvas");
        cv.width = w; cv.height = h;
        cv.getContext("2d").drawImage(img, 0, 0, w, h);
        const url = cv.toDataURL("image/jpeg", 0.9);
        pendingPortraitB64 = url;
        if ($("av-create-preview")) $("av-create-preview").src = url;
        if ($("av-preview-badge")) $("av-preview-badge").textContent = `已载入立绘 · ${f.name.slice(0, 18)}`;
        if ($("av-dz-photo-sub")) $("av-dz-photo-sub").textContent = `✓ ${f.name} (${fmtSize(f.size)})`;
        $("av-dz-photo")?.classList.add("has-file");
      };
      img.src = String(reader.result || "");
    };
    reader.readAsDataURL(f);
  }

  function handleLive2dZip(f) {
    if (!f) return;
    if (f.size > 64 * 1024 * 1024) { toast("Live2D 模型压缩包不能超过 64 MB", "err"); return; }
    const reader = new FileReader();
    reader.onload = () => {
      const raw = String(reader.result || "");
      pendingLive2dZipB64 = raw.includes(",") ? raw.split(",", 2)[1] : raw;
      setDriverSeg("live_2d");
      if ($("av-dz-l2d-sub")) $("av-dz-l2d-sub").textContent = `✓ ${f.name} (${fmtSize(f.size)})`;
      $("av-dz-l2d")?.classList.add("has-file");
      toast(`已载入 Live2D 模型包：${f.name}`, "ok");
    };
    reader.readAsDataURL(f);
  }

  function handleGlbFile(f) {
    if (!f) return;
    if (f.size > 48 * 1024 * 1024) { toast("3D 模型文件不能超过 48 MB", "err"); return; }
    const reader = new FileReader();
    reader.onload = () => {
      const raw = String(reader.result || "");
      pendingModel3dB64 = raw.includes(",") ? raw.split(",", 2)[1] : raw;
      if ($("av-in-3dref")) $("av-in-3dref").value = f.name;
      if (!pendingLive2dZipB64) setDriverSeg("vrm_3d");
      if ($("av-dz-glb-sub")) $("av-dz-glb-sub").textContent = `✓ ${f.name} (${fmtSize(f.size)})`;
      $("av-dz-glb")?.classList.add("has-file");
      toast(`已载入 3D 全身模型：${f.name}`, "ok");
    };
    reader.readAsDataURL(f);
  }

  function wireDropzone(zoneId, inputId, handler) {
    const z = $(zoneId);
    const inp = $(inputId);
    if (!z || !inp) return;
    z.addEventListener("click", (e) => {
      if (e.target.tagName !== "INPUT") inp.click();
    });
    z.addEventListener("dragover", (e) => { e.preventDefault(); z.classList.add("dragover"); });
    z.addEventListener("dragleave", () => z.classList.remove("dragover"));
    z.addEventListener("drop", (e) => {
      e.preventDefault();
      z.classList.remove("dragover");
      const f = e.dataTransfer?.files?.[0];
      if (f) handler(f);
    });
    inp.addEventListener("change", (e) => {
      const f = e.target.files?.[0];
      e.target.value = "";
      if (f) handler(f);
    });
  }

  wireDropzone("av-dz-photo", "av-photo-file", handlePhotoFile);
  wireDropzone("av-dz-l2d", "av-l2d-file", handleLive2dZip);
  wireDropzone("av-dz-glb", "av-glb-file", handleGlbFile);

  document.querySelectorAll("[data-av-filter]").forEach((b) => {
    b.onclick = () => { sourceFilter = b.dataset.avFilter; render(); };
  });
  const toggleCreate = (open) => {
    const card = $("av-create-card");
    if (!card) return;
    const willOpen = typeof open === "boolean" ? open : card.classList.contains("hidden");
    card.classList.toggle("hidden", !willOpen);
    if (willOpen) card.scrollIntoView({ behavior: "smooth", block: "nearest" });
  };
  $("btn-av-open-create")?.addEventListener("click", () => toggleCreate());
  $("btn-av-cancel-create")?.addEventListener("click", () => toggleCreate(false));
  $("btn-av-close-x")?.addEventListener("click", () => toggleCreate(false));
  $("btn-av-refresh")?.addEventListener("click", async () => {
    await show();
    toast("已同步 Developer Hub 与本机数字人资产", "ok");
  });
  document.querySelectorAll("#av-driver-seg [data-av-drv]").forEach((b) => {
    b.onclick = () => setDriverSeg(b.dataset.avDrv || "live_2d");
  });
  document.querySelectorAll("[data-av-role-preset]").forEach((b) => {
    b.onclick = () => { if ($("av-in-role")) $("av-in-role").value = b.dataset.avRolePreset || ""; };
  });
  $("av-in-persona")?.addEventListener("input", (e) => {
    if ($("av-persona-count")) $("av-persona-count").textContent = `${e.target.value.length} / 800`;
  });
  $("btn-av-test-voice")?.addEventListener("click", () => {
    previewVoice($("av-in-voice")?.value || "xiaoyi", $("av-in-name")?.value || "数字人");
  });

  function resetCreateForm() {
    pendingPortraitB64 = "";
    pendingModel3dB64 = "";
    pendingLive2dZipB64 = "";
    if ($("av-in-name")) $("av-in-name").value = "";
    if ($("av-in-role")) $("av-in-role").value = "";
    if ($("av-in-persona")) $("av-in-persona").value = "";
    if ($("av-persona-count")) $("av-persona-count").textContent = "0 / 800";
    if ($("av-in-3dref")) $("av-in-3dref").value = "";
    if ($("av-in-endpoint")) $("av-in-endpoint").value = "";
    if ($("av-create-preview")) $("av-create-preview").src = "/vendor/posters/elara.jpg";
    if ($("av-preview-badge")) $("av-preview-badge").textContent = "形象预览 · 3:4 全身";
    if ($("av-dz-photo-sub")) $("av-dz-photo-sub").textContent = "点击或拖拽 PNG / JPG / WebP";
    if ($("av-dz-l2d-sub")) $("av-dz-l2d-sub").textContent = "含 .model3.json 与 .moc3（≤64MB）";
    if ($("av-dz-glb-sub")) $("av-dz-glb-sub").textContent = "支持拖拽上传（≤48MB）";
    ["av-dz-photo", "av-dz-l2d", "av-dz-glb"].forEach((id) => $(id)?.classList.remove("has-file"));
    setDriverSeg("live_2d");
  }

  $("btn-av-save")?.addEventListener("click", async () => {
    const name = String($("av-in-name")?.value || "").trim();
    if (!name) { toast("请填写数字人名称", "err"); $("av-in-name")?.focus(); return; }
    const btn = $("btn-av-save");
    if (btn) { btn.disabled = true; btn.textContent = "保存中…"; }
    try {
      const r = await api("/api/avatars", {
        method: "POST",
        body: JSON.stringify({
          name,
          role: String($("av-in-role")?.value || "全能个人伴侣").trim(),
          persona_prompt: String($("av-in-persona")?.value || "").trim(),
          voice_id: $("av-in-voice")?.value || "xiaoyi",
          driver_mode: $("av-in-driver")?.value || "live_2d",
          model_3d_ref: String($("av-in-3dref")?.value || "").trim(),
          live_endpoint: String($("av-in-endpoint")?.value || "").trim(),
          portrait_b64: pendingPortraitB64,
          model_3d_b64: pendingModel3dB64,
          live2d_zip_b64: pendingLive2dZipB64,
          make_active: true,
        }),
      });
      if (!r.ok) { toast(r.error || "创建数字人失败", "err"); return; }
      state.boot.avatars = r.avatars;
      state.boot.active_avatar = r.active_avatar;
      stageMode = defaultModeFor(r.active_avatar);
      resetCreateForm();
      toggleCreate(false);
      onActiveChanged?.(r.active_avatar);
      render();
      toast(`已创建并启用数字人「${r.avatar.name}」`, "ok");
    } finally {
      if (btn) { btn.disabled = false; btn.textContent = "创建并立即启用"; }
    }
  });
  $("avatar-picker-sheet")?.addEventListener("click", (e) => {
    if (e.target === $("avatar-picker-sheet")) $("avatar-picker-sheet").classList.add("hidden");
  });
  $("btn-av-picker-manage")?.addEventListener("click", () => {
    $("avatar-picker-sheet")?.classList.add("hidden");
    document.querySelector('.sb-nav-btn[data-nav="avatars"]')?.click();
  });

  return { show, render, getActive, portraitSrc, model3dSrc, live2dSrc, openQuickPicker, pause: disposeStage };
};
