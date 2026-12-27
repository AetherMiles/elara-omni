// ELARA Omni Studio-Grade Digital Human Asset Hub
// Triple-Mode Interactive Showcase:
//   1. Real Live2D Cubism 4 (PixiJS + pixi-live2d-display: gaze tracking, tap reactions & TTS lip-sync!)
//   2. Real WebGL2 41-Bone 3D Full-Body Stage (.glb / .vrm with direct 360° orbit, poses & framing)
//   3. Full-Bleed Anthropomorphic Standing Portrait Studio (3:4 / 9:16)
window.createAvatarsHub = function ({
  $, api, esc, state, toast, openDialog, resolveDevhubUrl, onActiveChanged, onStartCall,
}) {
  let sourceFilter = "all";
  let stageMode = "live2d"; // "rig2d" | "live2d" | "3d" | "2d"
  let activeStageInst = null;
  let activeRigData = null;
  let rigStudioOpen = false;
  let showRigBones = true;
  let showRigMesh = false;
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

  function iconSrc(av) {
    return withToken(av?.icon_url || av?.portrait_url || "/vendor/posters/elara_head.jpg");
  }

  function rig2dSrc(av) {
    return withToken(av?.rig2d_url || "");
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
    if (av?.has_rig2d && av?.rig2d_url) return "rig2d";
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
    if (mode === "rig2d" && typeof window.mountElaraRig2DStage === "function" && av?.rig2d_url) {
      setStageStatusText("自制 Live2D · WebGL2 FK 引擎加载中…");
      activeStageInst = window.mountElaraRig2DStage(canvas, wrap, {
        rigUrl: rig2dSrc(av),
        cameraPreset: "full",
        showBones: rigStudioOpen && showRigBones,
        showMesh: rigStudioOpen && showRigMesh,
        onRigLoaded: (rigData) => {
          activeRigData = rigData;
          renderRigStudioPanel(av, rigData);
        },
        onBoneEdited: (bones) => {
          if (activeRigData) activeRigData.bones = bones;
          toast("已拖动骨骼关节点，点「保存骨骼」持久化", "info");
        },
        onState: (st) => {
          const fb = $("av-stage-fb");
          if (st === "ready") {
            setStageStatusText("WebGL2 自制 Live2D · FK 骨骼 + 物理 + 口型");
            fb?.classList.add("hidden");
          } else if (st === "fallback") {
            setStageStatusText("全身立绘模式");
            fb?.classList.remove("hidden");
          }
        },
      });
    } else if (mode === "live2d" && typeof window.mountElaraLive2DStage === "function") {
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

  async function forgeAvatarRig(av, framing = "auto") {
    if (!av) return;
    if (window.__ELARA_STANDALONE__) {
      toast("单图自动拆层与 FK 绑骨需在电脑主机端运行，联动电脑后即可使用", "info");
      return;
    }
    const btn = $("btn-av-forge-rig");
    if (btn) { btn.disabled = true; btn.textContent = "拆层与绑骨中…"; }
    try {
      const r = await api(`/api/avatars/${encodeURIComponent(av.id)}/forge-rig2d`, {
        method: "POST",
        body: JSON.stringify({ framing }),
      });
      if (!r.ok) { toast(r.error || "自动生成 Live2D 骨骼失败", "err"); return; }
      if (Array.isArray(r.avatars)) state.boot.avatars = r.avatars;
      if (r.active_avatar) state.boot.active_avatar = r.active_avatar;
      activeRigData = r.rig || null;
      stageMode = "rig2d";
      rigStudioOpen = true;
      showRigBones = true;
      render();
      toast(`✨ 已完成 ${r.rig?.layers?.length || 10} 层拆分与 ${r.rig?.bones?.length || 12} 根 FK 骨骼自动绑定！`, "ok");
    } catch {
      toast("生成 Live2D 骨骼失败，请确认电脑端服务运行正常", "err");
    } finally {
      if (btn) btn.disabled = false;
    }
  }

  function renderRigStudioPanel(av, rigData) {
    const panel = $("av-rig-studio");
    if (!panel) return;
    if (!rigStudioOpen || !av?.has_rig2d) {
      panel.classList.add("hidden");
      return;
    }
    panel.classList.remove("hidden");
    const rig = rigData || activeRigData;
    const layers = rig?.layers || [];
    const bones = rig?.bones || [];
    const params = activeStageInst?.getParams?.() || rig?.params || {};
    const exportUrl = withToken(`/api/avatars/${encodeURIComponent(av.id)}/rig2d/export.zip`);

    const sliders = [
      { key: "ParamAngleX", label: "头部左右 X", min: -30, max: 30, step: 1, val: params.ParamAngleX ?? 0 },
      { key: "ParamAngleY", label: "头部上下 Y", min: -30, max: 30, step: 1, val: params.ParamAngleY ?? 0 },
      { key: "ParamAngleZ", label: "头部倾斜 Z", min: -25, max: 25, step: 1, val: params.ParamAngleZ ?? 0 },
      { key: "ParamEyeLOpen", label: "双眼开合", min: 0.1, max: 1.25, step: 0.05, val: params.ParamEyeLOpen ?? 1.0 },
      { key: "ParamMouthOpenY", label: "口型张合", min: 0, max: 1.0, step: 0.05, val: params.ParamMouthOpenY ?? 0 },
      { key: "ParamPhysicsGain", label: "发丝/裙摆物理", min: 0, max: 2.2, step: 0.1, val: params.ParamPhysicsGain ?? 1.0 },
      { key: "ParamBreath", label: "胸腔呼吸幅度", min: 0, max: 1.5, step: 0.1, val: params.ParamBreath ?? 0.5 },
    ];
    const exps = [
      ["default", "默认"], ["happy", "开心"], ["shy", "害羞"], ["surprised", "惊讶"], ["focus", "专注"],
    ];

    panel.innerHTML = `
      <div class="rig-studio-head">
        <div>
          <div class="rig-studio-title">✦ Live2D 自制拆层与 FK 绑骨工坊 <span class="tag-pill ok">${layers.length || av.rig2d_layers_count || 10} 图层 · ${bones.length || av.rig2d_bones_count || 12} FK 骨骼</span></div>
          <div class="rig-studio-sub">WebGL2 2.5D 网格变形 · 耦合摆锤物理 · 开启骨架后可直接在左侧画布拖拽关节点微调</div>
        </div>
        <button type="button" id="btn-rig-close" class="av-icon-x" title="收起工坊">✕</button>
      </div>

      <div class="rig-toolbar">
        <label class="rig-chk"><input type="checkbox" id="chk-rig-bones" ${showRigBones ? "checked" : ""} /> <span>显示 FK 骨骼（可拖拽）</span></label>
        <label class="rig-chk"><input type="checkbox" id="chk-rig-mesh" ${showRigMesh ? "checked" : ""} /> <span>显示变形网格</span></label>
        <select id="sel-rig-framing" class="clean-input rig-sel">
          <option value="auto" ${rig?.framing === "auto" ? "selected" : ""}>自动构图</option>
          <option value="full" ${rig?.framing === "full" ? "selected" : ""}>全身立绘拆层</option>
          <option value="upper" ${rig?.framing === "upper" ? "selected" : ""}>半身特写拆层</option>
        </select>
        <button type="button" id="btn-rig-reforge" class="av-ghost-btn sm">↻ 重新拆层绑骨</button>
        <button type="button" id="btn-rig-save" class="av-primary-btn sm">保存骨骼修改</button>
        <a class="av-soft-btn sm" style="text-decoration:none;" href="${esc(exportUrl)}" download>⬇ 导出图层+骨骼 .zip</a>
      </div>

      <div class="rig-studio-grid">
        <div class="rig-col">
          <div class="rig-sec-k">表情预设（实时联动眼神与口型）</div>
          <div class="rig-exp-row">
            ${exps.map(([k, lbl]) => `<button type="button" class="av-chip-btn" data-rig-exp="${k}">${lbl}</button>`).join("")}
            <button type="button" class="av-chip-btn" id="btn-rig-reset">重置全部</button>
          </div>
          <div class="rig-sec-k" style="margin-top:12px;">WebGL2 实时参数与物理控制</div>
          <div class="rig-sliders">
            ${sliders.map((s) => `
              <label class="rig-slider-row">
                <span>${esc(s.label)}</span>
                <input type="range" data-rig-param="${esc(s.key)}" min="${s.min}" max="${s.max}" step="${s.step}" value="${s.val}" />
                <b data-rig-val="${esc(s.key)}">${Number(s.val).toFixed(s.step < 1 ? 2 : 0)}</b>
              </label>`).join("")}
          </div>
        </div>

        <div class="rig-col">
          <div class="rig-sec-k">自动拆分图层（${layers.length} 层对齐 RGBA，点按单独显隐验收拆件）</div>
          <div class="rig-layers-grid">
            ${layers.map((ly) => `
              <button type="button" class="rig-layer-chip ${ly.visible !== false ? "on" : ""}" data-rig-layer="${esc(ly.id)}">
                <span class="rig-ly-dot"></span>
                <span class="rig-ly-name">${esc(ly.name)}</span>
                <small>z=${ly.z_depth} · ${ly.coverage_pct || 0}%</small>
              </button>`).join("") || '<div class="row-sub">加载图层清单中…</div>'}
          </div>
        </div>
      </div>
    `;

    $("btn-rig-close").onclick = () => {
      rigStudioOpen = false;
      activeStageInst?.setShowBones?.(false);
      activeStageInst?.setShowMesh?.(false);
      panel.classList.add("hidden");
    };
    $("chk-rig-bones").onchange = (e) => {
      showRigBones = e.target.checked;
      activeStageInst?.setShowBones?.(showRigBones);
    };
    $("chk-rig-mesh").onchange = (e) => {
      showRigMesh = e.target.checked;
      activeStageInst?.setShowMesh?.(showRigMesh);
    };
    $("btn-rig-reforge").onclick = () => forgeAvatarRig(av, $("sel-rig-framing")?.value || "auto");
    $("btn-rig-reset").onclick = () => {
      activeStageInst?.reset?.();
      renderRigStudioPanel(av, activeRigData);
    };
    panel.querySelectorAll("[data-rig-exp]").forEach((b) => {
      b.onclick = () => {
        panel.querySelectorAll("[data-rig-exp]").forEach((x) => x.classList.remove("active"));
        b.classList.add("active");
        activeStageInst?.setExpression?.(b.dataset.rigExp);
      };
    });
    panel.querySelectorAll("[data-rig-param]").forEach((inp) => {
      inp.oninput = () => {
        const k = inp.dataset.rigParam;
        const v = Number(inp.value);
        activeStageInst?.setParam?.(k, v);
        if (k === "ParamEyeLOpen") activeStageInst?.setParam?.("ParamEyeROpen", v);
        const out = panel.querySelector(`[data-rig-val="${k}"]`);
        if (out) out.textContent = v.toFixed(Number(inp.step) < 1 ? 2 : 0);
      };
    });
    panel.querySelectorAll("[data-rig-layer]").forEach((b) => {
      b.onclick = () => {
        const lid = b.dataset.rigLayer;
        const nextVis = !b.classList.contains("on");
        b.classList.toggle("on", nextVis);
        activeStageInst?.setLayerVisible?.(lid, nextVis);
        const lyObj = (activeRigData?.layers || []).find((x) => x.id === lid);
        if (lyObj) lyObj.visible = nextVis;
      };
    });
    $("btn-rig-save").onclick = async () => {
      const curRig = activeStageInst?.getRigData?.() || activeRigData;
      if (!curRig) return;
      const vis = {};
      for (const ly of curRig.layers || []) vis[ly.id] = ly.visible !== false;
      const r = await api(`/api/avatars/${encodeURIComponent(av.id)}/rig2d`, {
        method: "POST",
        body: JSON.stringify({
          bones: curRig.bones,
          layer_visibility: vis,
          params: activeStageInst?.getParams?.() || curRig.params,
        }),
      });
      if (r.ok) toast("已保存 FK 骨骼关节点、图层与参数配置", "ok");
      else toast(r.error || "保存失败", "err");
    };
  }

  function render() {
    const all = state.boot?.avatars || [];
    const active = getActive();
    if ($("av-total-count")) $("av-total-count").textContent = `共 ${all.length} 位数字人`;

    const hero = $("av-hero-card");
    if (hero && active) {
      const studioUrl = resolveDevhubUrl ? resolveDevhubUrl("/studio/avatars/") : "http://127.0.0.1:8000/studio/avatars/";
      const hasRig2d = Boolean(active.has_rig2d && active.rig2d_url);
      const hasL2d = Boolean(active.has_live2d || active.live2d_model_url);
      const can3d = !window.__ELARA_STANDALONE__ && typeof window.mountElara3DStage === "function";
      let effMode = stageMode;
      if (effMode === "rig2d" && !hasRig2d) effMode = hasL2d ? "live2d" : ((can3d && active.has_model_3d) ? "3d" : "2d");
      if (effMode === "live2d" && !hasL2d) effMode = hasRig2d ? "rig2d" : ((can3d && active.has_model_3d) ? "3d" : "2d");
      if (effMode === "3d" && !can3d) effMode = hasRig2d ? "rig2d" : (hasL2d ? "live2d" : "2d");
      const isInteractive = effMode === "rig2d" || effMode === "live2d" || effMode === "3d";
      const pillLabel = effMode === "rig2d"
        ? "WebGL2 自制 Live2D · FK 骨骼 + 物理 + 口型"
        : (effMode === "live2d"
          ? "Live2D Cubism 4 · 眼动+口型同步"
          : (effMode === "3d" ? "WebGL2 41 骨骼 · 拖拽 360°" : "全身立绘 · 3:4 展示"));

      hero.innerHTML = `
        <div class="av-stage-col">
          <div class="av-stage-tabs">
            <button type="button" class="av-seg-btn ${effMode === "rig2d" ? "active" : ""}" data-stage-m="rig2d">自制 Live2D</button>
            <button type="button" class="av-seg-btn ${effMode === "live2d" ? "active" : ""}" data-stage-m="live2d">Cubism</button>
            <button type="button" class="av-seg-btn ${effMode === "3d" ? "active" : ""}" data-stage-m="3d">3D 骨骼</button>
            <button type="button" class="av-seg-btn ${effMode === "2d" ? "active" : ""}" data-stage-m="2d">立绘</button>
          </div>
          <div id="av-stage-wrap" class="av-fullbody-stage">
            <span id="av-stage-live-pill" class="av-stage-pill">${pillLabel}</span>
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
                  <button type="button" class="av-mini-chip" data-mood="${effMode === "3d" ? "spin" : "reset"}">${effMode === "3d" ? "旋转" : "重置"}</button>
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
              ${hasRig2d ? '<span class="tag-pill ok">自制 FK Live2D</span>' : (hasL2d ? '<span class="tag-pill ok">Live2D</span>' : "")}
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
              <b>${hasRig2d ? "WebGL2 自研 FK + 物理" : esc(DRIVER_LABELS[active.driver_mode] || active.driver_mode)}</b>
            </div>
            <div class="av-spec-item">
              <small>交互能力</small>
              <b>${hasRig2d ? `${active.rig2d_layers_count || 10} 层拆件 · ${active.rig2d_bones_count || 12} 骨 FK` : (hasL2d ? "眼动 · 物理 · 实时口型" : (active.has_model_3d ? "41 骨骼 · 360° 旋转" : "立绘 · 全双工通话"))}</b>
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
            <button type="button" id="btn-av-forge-rig" class="av-soft-btn">
              <span>${hasRig2d ? (rigStudioOpen ? "收起绑骨工坊" : "✦ 打开 FK 绑骨工坊") : "✨ 单图自制 Live2D 骨骼"}</span>
            </button>
            <button type="button" id="btn-av-hero-video" class="av-ghost-btn">视频通话</button>
            <button type="button" id="btn-av-hero-sample" class="av-ghost-btn">${(effMode === "live2d" || effMode === "rig2d") ? "试听 (口型同步)" : "试听音色"}</button>
            <a class="av-ghost-btn" style="text-decoration:none;" href="${esc(studioUrl)}" target="_blank" rel="noopener">DevHub ↗</a>
          </div>
        </div>`;

      $("btn-av-hero-voice").onclick = () => onStartCall?.("voice");
      $("btn-av-hero-video").onclick = () => onStartCall?.("video");
      $("btn-av-hero-sample").onclick = () => previewVoice(active.voice_id, active.name);
      $("btn-av-forge-rig").onclick = () => {
        if (!hasRig2d) {
          forgeAvatarRig(active, "auto");
        } else {
          rigStudioOpen = !rigStudioOpen;
          stageMode = "rig2d";
          render();
          if (rigStudioOpen) $("av-rig-studio")?.scrollIntoView({ behavior: "smooth", block: "nearest" });
        }
      };
      hero.querySelectorAll("[data-stage-m]").forEach((b) => {
        b.onclick = () => {
          const target = b.dataset.stageM;
          if (target === "rig2d" && !hasRig2d) {
            forgeAvatarRig(active, "auto");
            return;
          }
          if (target === "live2d" && !hasL2d) {
            toast("该数字人尚未上传 Cubism .zip，可点「自制 Live2D」直接从立绘生成！", "info");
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
          activeStageInst?.setCamera?.(b.dataset.cam);
        };
      });
      hero.querySelectorAll("[data-mood]").forEach((b) => {
        b.onclick = () => {
          const m = b.dataset.mood;
          if (m === "reset") activeStageInst?.reset?.();
          else if (activeStageInst?.triggerMotion) activeStageInst.triggerMotion(m === "thinking" ? "think" : m);
          activeStageInst?.setMood?.(m);
        };
      });
      if (isInteractive) requestAnimationFrame(() => mountInteractiveStage(active, effMode));
      else disposeStage();
      renderRigStudioPanel(active, activeRigData);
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
          ${a.has_rig2d ? '<span class="av-card-l2d-badge">自制 FK Live2D</span>' : (a.has_live2d ? '<span class="av-card-l2d-badge">Live2D</span>' : (a.has_model_3d ? '<span class="av-card-3d-badge">3D 全身</span>' : ""))}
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
        <img src="${esc(iconSrc(a))}" class="av-card-img" style="width:42px;height:42px;border-radius:12px;object-fit:cover;object-position:center 18%;" alt="${esc(a.name)}" />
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
          auto_forge_rig2d: Boolean($("av-chk-autoforge")?.checked && pendingPortraitB64 && !pendingLive2dZipB64),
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

  return { show, render, getActive, portraitSrc, iconSrc, rig2dSrc, model3dSrc, live2dSrc, openQuickPicker, pause: disposeStage };
};
