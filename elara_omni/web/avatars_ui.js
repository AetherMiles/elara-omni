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
  let studioStageInst = null;
  let activeRigData = null;
  let rigStudioOpen = false;
  let showRigBones = false;
  let showRigMesh = false;
  let studioCheckerBg = false;
  let studioGuideOpen = false;
  let studioPendingSlot = "";
  let studioActiveAv = null;
  let pendingPortraitB64 = "";
  let pendingIconB64 = "";
  let pendingModel3dB64 = "";
  let pendingLive2dZipB64 = "";

  const AI_LAYER_PROMPT = `请将该二次元人物立绘拆分为同一画布尺寸、透明背景（RGBA PNG）的 Live2D 独立部件图层。
严格保持每个图层像素位置完全对齐、不要裁剪画布边缘、不要加阴影背景，并对被遮挡区域（如颈部延伸入下巴、后发完整轮廓、眼白底图）做干净补全：
【精简 6 必选层】
01_hair_back.png   - 后发/披肩长发/马尾（完整轮廓）
02_body_clothes.png - 躯干与服装裙摆（不含头颈）
05_neck.png        - 颈部与锁骨阴影（向上延伸防转头断颈）
06_head_face.png   - 干净脸型与双耳
10_mouth.png       - 嘴巴（微张或标准微笑，便于口型同步）
13_hair_front.png  - 刘海与呆毛
【进阶五官与手臂 7 选配层】
03_arm_left.png / 04_arm_right.png - 左右臂（含手持法杖/道具，肩部圆角延伸）
07_eyes_sclera.png - 左右眼白
08_eyes_iris.png   - 左右瞳孔与眼神光（支持独立视线追踪）
09_eyes_lid.png    - 上下眼睑与睫毛（支持眨眼）
11_brows.png       - 左右眉毛
12_hair_side.png   - 脸颊两侧鬓发`;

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
      setStageStatusText("自制 Live2D · WebGL2 引擎加载中…");
      activeStageInst = window.mountElaraRig2DStage(canvas, wrap, {
        rigUrl: rig2dSrc(av),
        cameraPreset: "full",
        showBones: false,
        showMesh: false,
        onRigLoaded: (rigData) => {
          activeRigData = rigData;
          const mLabel = rigData?.render_mode === "multi_layer"
            ? `真多图层 Live2D · ${rigData.uploaded_layers_count || 0} 层独立物理`
            : "单图无缝 LBS · 12 骨 FK + 物理 + 口型";
          setStageStatusText(mLabel);
        },
        onState: (st) => {
          const fb = $("av-stage-fb");
          if (st === "ready") {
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

  async function previewVoice(voiceId, name, targetStage) {
    const sample = `你好，我是${name || "艾拉拉"}，现在支持 Live2D 实时口型同步、眼动追踪和全双工语音视频通话。`;
    if (window.__ELARA_STANDALONE__ && window.ElaraVoice?.speak) {
      window.ElaraVoice.speak(sample);
      return;
    }
    const stageRef = targetStage || studioStageInst || activeStageInst;
    try {
      const headers = { "Content-Type": "application/json" };
      if (state.token) headers["X-Elara-Token"] = state.token;
      const r = await fetch("/api/tts", {
        method: "POST", headers, body: JSON.stringify({ text: sample, voice: voiceId || "xiaoyi" }),
      });
      if (!r.ok || r.status === 204) { toast("当前未启用在线音色预览"); return; }
      const url = URL.createObjectURL(await r.blob());
      const au = new Audio(url);
      if (stageRef?.attachAudioElement) {
        stageRef.attachAudioElement(au);
        stageRef.setMood?.("happy");
      }
      au.onended = au.onerror = () => {
        stageRef?.setMouthOpen?.(0);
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

  function readFileAsBase64(file) {
    return new Promise((resolve, reject) => {
      const fr = new FileReader();
      fr.onload = () => {
        const s = String(fr.result || "");
        resolve(s.includes(",") ? s.split(",", 2)[1] : s);
      };
      fr.onerror = () => reject(new Error("读取文件失败"));
      fr.readAsDataURL(file);
    });
  }

  async function forgeAvatarRig(av, framing = "auto", { openStudio = true } = {}) {
    if (!av) return;
    if (window.__ELARA_STANDALONE__) {
      toast("单图自动抠图与 FK 绑骨需在电脑主机端运行，联动电脑后即可使用", "info");
      return;
    }
    const btn = $("btn-av-forge-rig");
    if (btn) { btn.disabled = true; btn.textContent = "抠图与自动绑骨中…"; }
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
      const updatedAv = r.avatar || (state.boot.avatars || []).find((a) => a.id === av.id) || state.boot.active_avatar || av;
      onActiveChanged?.(state.boot.active_avatar);
      render();
      toast(`✨ 已生成无缝 LBS 蒙皮 + ${r.rig?.bones?.length || 12} 根 FK 骨骼！`, "ok");
      if (openStudio) openRigStudioModal(updatedAv, r.rig);
    } catch {
      toast("生成 Live2D 骨骼失败，请确认电脑端服务运行正常", "err");
    } finally {
      if (btn) btn.disabled = false;
    }
  }

  function disposeStudioStage() {
    if (studioStageInst) {
      try { studioStageInst.dispose(); } catch {}
      studioStageInst = null;
    }
  }

  function closeRigStudioModal({ rerenderHero = true } = {}) {
    rigStudioOpen = false;
    studioActiveAv = null;
    disposeStudioStage();
    const modal = $("rig-studio-modal");
    if (modal) {
      modal.classList.add("hidden");
      modal.innerHTML = "";
    }
    if (rerenderHero) render();
    else activeStageInst?.resume?.();
  }

  function mountStudioCanvas(av) {
    disposeStudioStage();
    const stageEl = $("rig-modal-stage");
    const cvEl = $("rig-modal-canvas");
    if (!stageEl || !cvEl || typeof window.mountElaraRig2DStage !== "function" || !av?.rig2d_url) return;
    studioStageInst = window.mountElaraRig2DStage(cvEl, stageEl, {
      rigUrl: rig2dSrc(av),
      cameraPreset: "full",
      showBones: showRigBones,
      showMesh: showRigMesh,
      onRigLoaded: (rigData) => {
        activeRigData = rigData;
        updateStudioSlotList(av, rigData);
        syncStudioSliders(studioStageInst?.getParams?.() || rigData?.params || {});
        updateStudioModeBadge(rigData);
      },
      onBoneEdited: (bones) => {
        if (activeRigData) activeRigData.bones = bones;
        toast("已微调 FK 关节，点右上角「保存」写入配置", "info");
      },
    });
  }

  function updateStudioModeBadge(rig) {
    const badge = $("rig-top-mode-badge");
    if (!badge || !rig) return;
    const upCnt = Number(rig.uploaded_layers_count || 0);
    const curMode = studioStageInst?.getRenderMode?.() || rig.render_mode || "single_mesh";
    const qa = rig.qa_report || null;
    if (curMode === "multi_layer" && upCnt >= 2) {
      const gTxt = qa?.grade ? `${qa.grade}级 · ` : "";
      badge.textContent = `真多图层 ${gTxt}${upCnt}/13 层`;
      badge.className = "tag-pill ok";
    } else {
      badge.textContent = `单图零畸变预览 · ${(rig.bones || []).length || 12} 骨`;
      badge.className = "tag-pill active";
    }
    const swBtn = $("btn-rig-toggle-mode");
    if (swBtn) {
      swBtn.classList.toggle("hidden", upCnt < 2);
      swBtn.textContent = curMode === "multi_layer" ? "切回单图预览" : "切到多图层模式";
    }
    const qaBox = $("rig-qa-banner");
    if (qaBox) {
      if (curMode === "multi_layer" && qa) {
        const warns = (qa.warnings || []).map((w) => `<div>• ${esc(w)}</div>`).join("");
        qaBox.className = `rig-qa-banner ${qa.grade === "S" ? "is-s" : ""}`;
        qaBox.innerHTML = `<div><b>质检 ${esc(qa.grade)} 级（${qa.score}/100）</b> · ${esc(qa.mobility_label || "")}${qa.has_eye_clip_mask ? " · ✓ 眼白硬件遮罩已开启" : ""}</div>${warns}`;
      } else {
        qaBox.className = "rig-qa-banner";
        qaBox.innerHTML = "<b>单图零畸变预览</b>：已切为等比度量空间（零拉伸畸变）。导入 <b>6–13 层透明 PNG / .zip / .psd</b> 即可解锁硬件遮罩大角度转头、独立眼珠追踪与双节摆锤极致可动！";
      }
    }
  }

  function syncStudioSliders(params) {
    const modal = $("rig-studio-modal");
    if (!modal || !params) return;
    modal.querySelectorAll("[data-rig-param]").forEach((inp) => {
      const k = inp.dataset.rigParam;
      if (k in params) {
        const v = Number(params[k]);
        inp.value = String(v);
        const out = modal.querySelector(`[data-rig-val="${k}"]`);
        if (out) out.textContent = v.toFixed(Number(inp.step) < 1 ? 2 : 0);
      }
    });
  }

  function updateStudioSlotList(av, rig) {
    const box = $("rig-slot-list");
    if (!box) return;
    const layers = rig?.layers || [];
    const upCnt = layers.filter((x) => x.uploaded).length;
    if ($("rig-slot-count")) $("rig-slot-count").textContent = `${upCnt} / ${layers.length || 13} 层已上传`;
    if (!layers.length) {
      box.innerHTML = '<div class="row-sub">加载 13 槽位清单中…</div>';
      return;
    }
    box.innerHTML = layers.map((ly) => `
      <div class="rig-slot-row ${ly.uploaded ? "uploaded" : ""}" title="${esc(ly.tip || "")}">
        <span class="rig-slot-dot"></span>
        <div class="rig-slot-meta">
          <div class="rig-slot-name">${esc(ly.name)}${ly.required ? ' <span style="color:var(--accent);font-size:10px;">必选</span>' : ""}${ly.clip_mask ? ' <span style="color:#0EA5E9;font-size:10px;">遮罩</span>' : ""}</div>
          <div class="rig-slot-file">${esc(ly.filename || `${ly.id}.png`)}</div>
        </div>
        ${ly.uploaded ? `<button type="button" class="rig-slot-btn rig-slot-eye" data-slot-eye="${esc(ly.id)}" data-vis="${ly.visible !== false ? "1" : "0"}" title="切换显隐">${ly.visible !== false ? "👁" : "◌"}</button>` : ""}
        <button type="button" class="rig-slot-btn" data-slot-up="${esc(ly.id)}" title="上传该层透明 PNG">${ly.uploaded ? "替换" : "↑ PNG"}</button>
      </div>`).join("");

    box.querySelectorAll("[data-slot-up]").forEach((b) => {
      b.onclick = () => {
        studioPendingSlot = b.dataset.slotUp || "";
        $("rig-slot-file")?.click();
      };
    });
    box.querySelectorAll("[data-slot-eye]").forEach((b) => {
      b.onclick = () => {
        const lid = b.dataset.slotEye;
        const nextVis = b.dataset.vis !== "1";
        b.dataset.vis = nextVis ? "1" : "0";
        b.textContent = nextVis ? "👁" : "◌";
        studioStageInst?.setLayerVisible?.(lid, nextVis);
        const target = (activeRigData?.layers || []).find((x) => x.id === lid);
        if (target) target.visible = nextVis;
      };
    });
  }

  function openRigStudioModal(av, rigData) {
    const modal = $("rig-studio-modal");
    if (!modal || !av) return;
    rigStudioOpen = true;
    studioActiveAv = av;
    if (rigData) activeRigData = rigData;
    activeStageInst?.pause?.();

    const rig = rigData || activeRigData || {};
    const params = rig.params || {};
    const exportUrl = withToken(`/api/avatars/${encodeURIComponent(av.id)}/rig2d/export.zip`);
    const templateUrl = withToken("/api/live2d/template.zip");

    const sliderGroups = [
      {
        title: "头部与身体联动（4×4 贝塞尔）",
        items: [
          { key: "ParamAngleX", label: "头部左右 X", min: -30, max: 30, step: 1, val: params.ParamAngleX ?? 0 },
          { key: "ParamAngleY", label: "头部上下 Y", min: -30, max: 30, step: 1, val: params.ParamAngleY ?? 0 },
          { key: "ParamAngleZ", label: "头部侧倾 Z", min: -25, max: 25, step: 1, val: params.ParamAngleZ ?? 0 },
          { key: "ParamBodyAngleX", label: "身体左右 X", min: -15, max: 15, step: 1, val: params.ParamBodyAngleX ?? 0 },
          { key: "ParamBodyAngleZ", label: "身体倾侧 Z", min: -12, max: 12, step: 1, val: params.ParamBodyAngleZ ?? 0 },
        ],
      },
      {
        title: "眼部、眉毛与硬件遮罩视线",
        items: [
          { key: "ParamEyeLOpen", label: "左眼开合", min: 0.06, max: 1.25, step: 0.05, val: params.ParamEyeLOpen ?? 1.0 },
          { key: "ParamEyeROpen", label: "右眼开合", min: 0.06, max: 1.25, step: 0.05, val: params.ParamEyeROpen ?? 1.0 },
          { key: "ParamEyeBallX", label: "视线水平 X", min: -1, max: 1, step: 0.05, val: params.ParamEyeBallX ?? 0 },
          { key: "ParamEyeBallY", label: "视线垂直 Y", min: -1, max: 1, step: 0.05, val: params.ParamEyeBallY ?? 0 },
          { key: "ParamBrowLY", label: "眉毛高度", min: -1, max: 1, step: 0.05, val: params.ParamBrowLY ?? 0 },
        ],
      },
      {
        title: "口型、微笑与脸颊微红",
        items: [
          { key: "ParamMouthOpenY", label: "口型张合", min: 0, max: 1.0, step: 0.05, val: params.ParamMouthOpenY ?? 0 },
          { key: "ParamMouthForm", label: "嘴角笑意", min: -1, max: 1, step: 0.05, val: params.ParamMouthForm ?? 0.2 },
          { key: "ParamCheek", label: "害羞腮红", min: 0, max: 1.0, step: 0.05, val: params.ParamCheek ?? 0 },
        ],
      },
      {
        title: "双节物理摆锤与呼吸",
        items: [
          { key: "ParamPhysicsGain", label: "发丝/裙摆双节摆锤", min: 0, max: 2.2, step: 0.1, val: params.ParamPhysicsGain ?? 1.0 },
          { key: "ParamBreath", label: "胸腔呼吸幅度", min: 0, max: 1.5, step: 0.1, val: params.ParamBreath ?? 0.5 },
        ],
      },
    ];

    const exps = [
      ["default", "默认"], ["pat", "摸头"], ["wink", "Wink"], ["happy", "开心"],
      ["shy", "害羞"], ["surprised", "惊讶"], ["nod", "点头"], ["shake", "摇头"],
    ];
    const vowels = ["A", "I", "U", "E", "O"];

    modal.innerHTML = `
      <div class="rig-modal-shell">
        <header class="rig-topbar">
          <div class="rig-top-brand">
            <img src="${esc(iconSrc(av))}" class="rig-top-av" alt="${esc(av.name)}" />
            <span class="rig-top-name">${esc(av.name)} · Live2D v3 工坊</span>
            <span id="rig-top-mode-badge" class="tag-pill active">单图零畸变预览 · 12 骨</span>
          </div>
          <div class="rig-top-tools">
            <button type="button" id="btn-rig-t-bones" class="rig-tool-btn ${showRigBones ? "active" : ""}">FK 骨骼</button>
            <button type="button" id="btn-rig-t-mesh" class="rig-tool-btn ${showRigMesh ? "active" : ""}">变形网格</button>
            <button type="button" id="btn-rig-t-checker" class="rig-tool-btn ${studioCheckerBg ? "active" : ""}">透明底</button>
            <button type="button" id="btn-rig-t-guide" class="rig-tool-btn ${studioGuideOpen ? "active" : ""}">规范与自产</button>
          </div>
          <div class="rig-top-acts">
            <a class="av-ghost-btn sm" style="text-decoration:none;" href="${esc(templateUrl)}" download title="下载 13 层对齐模板与规范说明">📐 标准模板</a>
            <button type="button" id="btn-rig-import-zip" class="av-soft-btn sm">导入 .zip / .psd</button>
            <button type="button" id="btn-rig-save" class="av-primary-btn sm">保存</button>
            <a class="av-ghost-btn sm" style="text-decoration:none;" href="${esc(exportUrl)}" download>导出</a>
            <button type="button" id="btn-rig-close" class="av-icon-x" title="关闭工坊 (Esc)">✕</button>
          </div>
        </header>

        <div class="rig-workspace">
          <aside class="rig-dock left">
            <div class="rig-pane-card">
              <div class="rig-pane-title"><span>互动动作与表情（点画布头/脸可摸头）</span><button type="button" id="btn-rig-lip-test" class="rig-slot-btn">🔊 对口型</button></div>
              <div class="rig-exp-grid cols4">
                ${exps.map(([k, lbl]) => `<button type="button" class="rig-pill-btn ${k === "default" ? "active" : ""}" data-rig-exp="${k}">${lbl}</button>`).join("")}
              </div>
              <div class="rig-pane-title" style="margin-top:10px;"><span>元音口型 (A / I / U / E / O)</span></div>
              <div class="rig-vowel-row">
                ${vowels.map((v) => `<button type="button" class="rig-pill-btn" data-rig-vowel="${v}">${v}</button>`).join("")}
              </div>
            </div>

            <div class="rig-pane-card">
              <div class="rig-pane-title">
                <span>13 层标准规范 &amp; 质检</span>
                <span id="rig-slot-count">0 / 13 层已上传</span>
              </div>
              <div id="rig-qa-banner" class="rig-qa-banner">加载质检状态…</div>
              <div style="display:flex;gap:5px;flex-wrap:wrap;margin-bottom:8px;">
                <button type="button" id="btn-rig-toggle-guide" class="rig-slot-btn">${studioGuideOpen ? "收起规范与流水线" : "📋 AI 拆层规范 &amp; 自产体检"}</button>
                <button type="button" id="btn-rig-auto-decomp" class="rig-slot-btn">⚡ 工作站自动拆层</button>
                <button type="button" id="btn-rig-toggle-mode" class="rig-slot-btn hidden">切回单图预览</button>
              </div>
              <div id="rig-guide-box" class="rig-guide-box ${studioGuideOpen ? "" : "hidden"}">
                <div><b>工作站全自产 4 阶段状态</b>：</div>
                <div id="rig-pipe-list" class="rig-pipe-list"><div class="row-sub">检测本机 ComfyUI 与模型状态…</div></div>
                <div style="margin-top:8px;"><b>外部 AI / PS 标准化导入</b>：用 <code>See-Through</code>、<code>Qwen-Image-Layered</code> 或 Photoshop 拆出透明层，直接拖入 <b>.psd</b> 或打包 <b>.zip</b>（自动识别 <code>01..13</code> / 中文 / 日文 / See-Through 命名并合并左右眼子层 + 去白边）。</div>
                <pre class="rig-guide-prompt">${esc(AI_LAYER_PROMPT)}</pre>
                <div style="display:flex;gap:6px;">
                  <button type="button" id="btn-rig-copy-prompt" class="av-primary-btn sm" style="flex:1;justify-content:center;">📋 复制拆层提示词</button>
                  <a class="av-soft-btn sm" style="text-decoration:none;" href="${esc(templateUrl)}" download>📐 模板包</a>
                </div>
              </div>
              <div id="rig-slot-list" class="rig-slot-list" style="margin-top:8px;"></div>
            </div>
          </aside>

          <main id="rig-modal-stage" class="rig-stage-center ${studioCheckerBg ? "checker" : ""}">
            <canvas id="rig-modal-canvas" class="rig-stage-canvas"></canvas>
            <div class="rig-center-hud">
              <button type="button" class="rig-tool-btn active" data-st-cam="full">全身</button>
              <button type="button" class="rig-tool-btn" data-st-cam="portrait">半身</button>
              <button type="button" class="rig-tool-btn" data-st-cam="closeup">特写</button>
              <span style="width:1px;height:14px;background:var(--rule-inset);"></span>
              <button type="button" id="btn-st-pat" class="rig-tool-btn">摸头</button>
              <button type="button" id="btn-st-bounce" class="rig-tool-btn">Wink</button>
              <button type="button" id="btn-st-reset" class="rig-tool-btn">重置</button>
            </div>
          </main>

          <aside class="rig-dock right">
            ${sliderGroups.map((grp) => `
              <div class="rig-pane-card">
                <div class="rig-pane-title"><span>${esc(grp.title)}</span></div>
                <div class="rig-param-list">
                  ${grp.items.map((s) => `
                    <div class="rig-param-item">
                      <div class="rig-param-head">
                        <span>${esc(s.label)}</span>
                        <span class="rig-param-val" data-rig-val="${esc(s.key)}">${Number(s.val).toFixed(s.step < 1 ? 2 : 0)}</span>
                      </div>
                      <input type="range" class="rig-range" data-rig-param="${esc(s.key)}" min="${s.min}" max="${s.max}" step="${s.step}" value="${s.val}" />
                    </div>`).join("")}
                </div>
              </div>`).join("")}

            <div class="rig-pane-card">
              <div class="rig-pane-title"><span>自动构图与骨骼重算</span></div>
              <div style="display:flex;gap:6px;flex-direction:column;">
                <select id="sel-rig-framing" class="clean-input" style="height:32px;font-size:12px;">
                  <option value="auto" ${rig.framing === "auto" ? "selected" : ""}>自动识别构图</option>
                  <option value="full" ${rig.framing === "full" ? "selected" : ""}>全身立绘构图</option>
                  <option value="upper" ${rig.framing === "upper" ? "selected" : ""}>半身特写构图</option>
                </select>
                <div style="display:flex;gap:6px;">
                  <button type="button" id="btn-rig-reforge" class="av-soft-btn sm" style="flex:1;">↻ 重新抠图绑骨</button>
                  <button type="button" id="btn-rig-reset-all" class="av-ghost-btn sm">重置参数</button>
                </div>
              </div>
            </div>
          </aside>
        </div>

        <input id="rig-slot-file" type="file" accept="image/png,image/webp" class="hidden" />
        <input id="rig-zip-file" type="file" accept=".zip,.psd,application/zip" class="hidden" />
      </div>`;

    modal.classList.remove("hidden");
    updateStudioSlotList(av, rig);
    updateStudioModeBadge(rig);

    // Load live workstation self-production pipeline status asynchronously
    if (!window.__ELARA_STANDALONE__) {
      api("/api/live2d/spec").then((d) => {
        const listEl = $("rig-pipe-list");
        if (!listEl || !d?.pipeline?.stages) return;
        listEl.innerHTML = d.pipeline.stages.map((st) => `
          <div class="rig-pipe-step ${st.ready ? "ready" : ""}">
            <span class="rig-pipe-dot"></span>
            <div>
              <b>${esc(st.title)}</b> · <span>${esc(st.engine)}</span>
              <div style="color:var(--ink-faint);font-size:10.5px;">${esc(st.detail)}</div>
            </div>
          </div>`).join("");
      }).catch(() => {});
    }

    // Wire toolbar & modal controls
    $("btn-rig-close").onclick = () => closeRigStudioModal({ rerenderHero: true });
    modal.onclick = (e) => { if (e.target === modal) closeRigStudioModal({ rerenderHero: true }); };

    $("btn-rig-t-bones").onclick = () => {
      showRigBones = !showRigBones;
      $("btn-rig-t-bones")?.classList.toggle("active", showRigBones);
      studioStageInst?.setShowBones?.(showRigBones);
      if (showRigBones) toast("已开启 FK 骨骼：可直接拖拽白色关节点微调", "info");
    };
    $("btn-rig-t-mesh").onclick = () => {
      showRigMesh = !showRigMesh;
      $("btn-rig-t-mesh")?.classList.toggle("active", showRigMesh);
      studioStageInst?.setShowMesh?.(showRigMesh);
    };
    $("btn-rig-t-checker").onclick = () => {
      studioCheckerBg = !studioCheckerBg;
      $("btn-rig-t-checker")?.classList.toggle("active", studioCheckerBg);
      $("rig-modal-stage")?.classList.toggle("checker", studioCheckerBg);
    };
    const toggleGuide = () => {
      studioGuideOpen = !studioGuideOpen;
      $("btn-rig-t-guide")?.classList.toggle("active", studioGuideOpen);
      $("rig-guide-box")?.classList.toggle("hidden", !studioGuideOpen);
      const gb = $("btn-rig-toggle-guide");
      if (gb) gb.textContent = studioGuideOpen ? "收起规范与流水线" : "📋 AI 拆层规范 & 自产体检";
      if (studioGuideOpen) $("rig-guide-box")?.scrollIntoView({ behavior: "smooth", block: "nearest" });
    };
    $("btn-rig-t-guide").onclick = toggleGuide;
    $("btn-rig-toggle-guide").onclick = toggleGuide;
    let decompPollTimer = null;
    const stopDecompPoll = () => {
      if (decompPollTimer) { clearInterval(decompPollTimer); decompPollTimer = null; }
    };
    const origClose = $("btn-rig-close").onclick;
    $("btn-rig-close").onclick = () => { stopDecompPoll(); origClose(); };

    $("btn-rig-auto-decomp").onclick = async () => {
      if (window.__ELARA_STANDALONE__) {
        toast("工作站 AI 自动拆层需连接电脑端 RTX 主机运行", "info");
        return;
      }
      const btn = $("btn-rig-auto-decomp");
      const qaBox = $("rig-qa-banner");
      if (btn) { btn.disabled = true; btn.textContent = "⏳ 启动 See-Through…"; }
      try {
        const r = await api(`/api/avatars/${encodeURIComponent(av.id)}/auto-decompose`, {
          method: "POST",
          body: JSON.stringify({ resolution: 1280, steps: 28 }),
        });
        if (!r.ok) {
          if (r.needs_setup && !studioGuideOpen) toggleGuide();
          if (qaBox) qaBox.innerHTML = `<b>工作站拆层提示</b>：${esc(r.error || "请检查 ComfyUI-See-through 状态")}`;
          toast(r.error || "无法启动自动拆层", "info");
          if (btn) { btn.disabled = false; btn.textContent = "⚡ 工作站自动拆层"; }
          return;
        }
        toast("🚀 已提交 See-Through 24 层透明补全任务至 RTX 显卡！", "ok");
        stopDecompPoll();
        const pollOnce = async () => {
          try {
            const st = await api(`/api/avatars/${encodeURIComponent(av.id)}/auto-decompose`);
            const job = st?.job || {};
            if (qaBox && job.message) {
              qaBox.className = "rig-qa-banner";
              qaBox.innerHTML = `<b>⚡ See-Through 自动拆层（${Number(job.progress || 0)}%）</b> · ${esc(job.message)}`;
            }
            if (btn) btn.textContent = `⏳ 拆层中 ${Number(job.progress || 0)}%`;
            if (job.status === "done") {
              stopDecompPoll();
              if (btn) { btn.disabled = false; btn.textContent = "⚡ 工作站自动拆层"; }
              if (Array.isArray(st.avatars)) state.boot.avatars = st.avatars;
              if (st.active_avatar) state.boot.active_avatar = st.active_avatar;
              if (job.rig) activeRigData = job.rig;
              const freshAv = (state.boot.avatars || []).find((x) => x.id === av.id) || av;
              studioActiveAv = freshAv;
              updateStudioSlotList(freshAv, activeRigData);
              updateStudioModeBadge(activeRigData);
              mountStudioCanvas(freshAv);
              toast(job.message || "✨ See-Through 自动拆层与绑骨完成！", "ok");
            } else if (job.status === "error") {
              stopDecompPoll();
              if (btn) { btn.disabled = false; btn.textContent = "⚡ 工作站自动拆层"; }
              toast(job.error || "自动拆层失败", "err");
            }
          } catch {}
        };
        await pollOnce();
        decompPollTimer = setInterval(pollOnce, 2000);
      } catch {
        if (btn) { btn.disabled = false; btn.textContent = "⚡ 工作站自动拆层"; }
        toast("启动自动拆层失败", "err");
      }
    };
    $("btn-rig-copy-prompt").onclick = async () => {
      try {
        await navigator.clipboard.writeText(AI_LAYER_PROMPT);
        toast("已复制 AI 拆层规范与提示词，可直接粘贴给生图/拆层模型！", "ok");
      } catch {
        toast("复制失败，请手动选中提示词复制", "err");
      }
    };
    $("btn-rig-toggle-mode").onclick = () => {
      const cur = studioStageInst?.getRenderMode?.() || "single_mesh";
      const next = cur === "multi_layer" ? "single_mesh" : "multi_layer";
      const actual = studioStageInst?.setRenderMode?.(next);
      if (activeRigData && actual) activeRigData.render_mode = actual;
      updateStudioModeBadge(activeRigData);
      toast(actual === "multi_layer" ? "已切换为真多图层极致可动模式" : "已切换为单图零畸变预览模式", "info");
    };

    $("btn-rig-lip-test").onclick = () => previewVoice(av.voice_id, av.name, studioStageInst);
    modal.querySelectorAll("[data-rig-exp]").forEach((b) => {
      b.onclick = () => {
        const k = b.dataset.rigExp;
        if (k === "nod" || k === "shake" || k === "pat" || k === "wink") {
          studioStageInst?.triggerMotion?.(k);
          return;
        }
        modal.querySelectorAll("[data-rig-exp]").forEach((x) => x.classList.remove("active"));
        b.classList.add("active");
        studioStageInst?.setExpression?.(k);
      };
    });
    modal.querySelectorAll("[data-rig-vowel]").forEach((b) => {
      b.onclick = () => {
        const already = b.classList.contains("active");
        modal.querySelectorAll("[data-rig-vowel]").forEach((x) => x.classList.remove("active"));
        if (already) {
          studioStageInst?.setVowel?.("");
        } else {
          b.classList.add("active");
          studioStageInst?.setVowel?.(b.dataset.rigVowel);
        }
        syncStudioSliders(studioStageInst?.getParams?.());
      };
    });
    modal.querySelectorAll("[data-st-cam]").forEach((b) => {
      b.onclick = () => {
        modal.querySelectorAll("[data-st-cam]").forEach((x) => x.classList.remove("active"));
        b.classList.add("active");
        studioStageInst?.setCamera?.(b.dataset.stCam);
      };
    });
    $("btn-st-pat").onclick = () => studioStageInst?.triggerMotion?.("pat");
    $("btn-st-bounce").onclick = () => studioStageInst?.triggerMotion?.("wink");
    const doResetAll = () => {
      studioStageInst?.reset?.();
      modal.querySelectorAll("[data-rig-vowel]").forEach((x) => x.classList.remove("active"));
      modal.querySelectorAll("[data-rig-exp]").forEach((x) => x.classList.toggle("active", x.dataset.rigExp === "default"));
      modal.querySelectorAll("[data-st-cam]").forEach((x) => x.classList.toggle("active", x.dataset.stCam === "full"));
      syncStudioSliders(studioStageInst?.getParams?.());
    };
    $("btn-st-reset").onclick = doResetAll;
    $("btn-rig-reset-all").onclick = doResetAll;

    modal.querySelectorAll("[data-rig-param]").forEach((inp) => {
      inp.oninput = () => {
        const k = inp.dataset.rigParam;
        const v = Number(inp.value);
        studioStageInst?.setParam?.(k, v);
        const out = modal.querySelector(`[data-rig-val="${k}"]`);
        if (out) out.textContent = v.toFixed(Number(inp.step) < 1 ? 2 : 0);
      };
    });

    $("btn-rig-reforge").onclick = () => forgeAvatarRig(av, $("sel-rig-framing")?.value || "auto", { openStudio: true });

    // Single-slot PNG upload
    $("rig-slot-file").onchange = async (e) => {
      const f = e.target.files?.[0];
      e.target.value = "";
      if (!f || !studioPendingSlot) return;
      const slot = studioPendingSlot;
      studioPendingSlot = "";
      try {
        toast(`正在上传并去白边精修图层 ${slot}…`, "info");
        const png_b64 = await readFileAsBase64(f);
        const r = await api(`/api/avatars/${encodeURIComponent(av.id)}/rig2d/layer`, {
          method: "POST",
          body: JSON.stringify({ slot_id: slot, png_b64 }),
        });
        if (!r.ok) { toast(r.error || "上传图层失败", "err"); return; }
        if (Array.isArray(r.avatars)) state.boot.avatars = r.avatars;
        if (r.active_avatar) state.boot.active_avatar = r.active_avatar;
        activeRigData = r.rig;
        const freshAv = (state.boot.avatars || []).find((x) => x.id === av.id) || av;
        studioActiveAv = freshAv;
        updateStudioSlotList(freshAv, r.rig);
        updateStudioModeBadge(r.rig);
        mountStudioCanvas(freshAv);
        toast(`✓ 已导入图层 ${slot}（已传 ${r.rig?.uploaded_layers_count || 1}/13 层）`, "ok");
      } catch {
        toast("图层上传失败", "err");
      }
    };

    // Bulk multi-layer .zip or .psd direct upload!
    $("btn-rig-import-zip").onclick = () => $("rig-zip-file")?.click();
    $("rig-zip-file").onchange = async (e) => {
      const f = e.target.files?.[0];
      e.target.value = "";
      if (!f) return;
      if (f.size > 96 * 1024 * 1024) { toast("多图层文件不能超过 96 MB", "err"); return; }
      try {
        toast(`正在解析 ${f.name}、去毛边质检并绑定 52D 骨骼…`, "info");
        const file_b64 = await readFileAsBase64(f);
        const r = await api(`/api/avatars/${encodeURIComponent(av.id)}/rig2d/import-layers`, {
          method: "POST",
          body: JSON.stringify({ file_b64, filename: f.name }),
        });
        if (!r.ok) { toast(r.error || "导入多图层失败", "err"); return; }
        if (Array.isArray(r.avatars)) state.boot.avatars = r.avatars;
        if (r.active_avatar) state.boot.active_avatar = r.active_avatar;
        activeRigData = r.rig;
        const freshAv = (state.boot.avatars || []).find((x) => x.id === av.id) || av;
        studioActiveAv = freshAv;
        updateStudioSlotList(freshAv, r.rig);
        updateStudioModeBadge(r.rig);
        mountStudioCanvas(freshAv);
        const qaG = r.qa_report?.grade ? `（质检 ${r.qa_report.grade} 级 · ${r.qa_report.score} 分）` : "";
        toast(`✨ 已导入 ${r.rig?.uploaded_layers_count || 0} 层并启用硬件遮罩与双节物理${qaG}！`, "ok");
      } catch {
        toast("导入 .zip / .psd 失败", "err");
      }
    };

    $("btn-rig-save").onclick = async () => {
      const curRig = studioStageInst?.getRigData?.() || activeRigData;
      if (!curRig) return;
      const vis = {};
      for (const ly of curRig.layers || []) vis[ly.id] = ly.visible !== false;
      const r = await api(`/api/avatars/${encodeURIComponent(av.id)}/rig2d`, {
        method: "POST",
        body: JSON.stringify({
          bones: curRig.bones,
          layer_visibility: vis,
          params: studioStageInst?.getParams?.() || curRig.params,
          render_mode: studioStageInst?.getRenderMode?.() || curRig.render_mode,
        }),
      });
      if (r.ok) {
        if (Array.isArray(r.avatars)) state.boot.avatars = r.avatars;
        if (r.active_avatar) state.boot.active_avatar = r.active_avatar;
        activeRigData = r.rig;
        toast("已保存 FK 骨骼、图层与参数配置", "ok");
      } else {
        toast(r.error || "保存失败", "err");
      }
    };

    requestAnimationFrame(() => mountStudioCanvas(av));
  }

  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && rigStudioOpen) closeRigStudioModal({ rerenderHero: true });
  });

  function render() {
    const all = state.boot?.avatars || [];
    const active = getActive();
    if ($("av-total-count")) $("av-total-count").textContent = `共 ${all.length} 位数字人`;

    const hero = $("av-hero-card");
    if (hero && active) {
      const studioUrl = resolveDevhubUrl ? resolveDevhubUrl("/studio/avatars/") : "http://127.0.0.1:8000/studio/avatars/";
      const hasRig2d = Boolean(active.has_rig2d && active.rig2d_url);
      const isMultiRig = hasRig2d && active.rig2d_mode === "multi_layer" && (active.rig2d_uploaded_count || 0) >= 2;
      const hasL2d = Boolean(active.has_live2d || active.live2d_model_url);
      const can3d = !window.__ELARA_STANDALONE__ && typeof window.mountElara3DStage === "function";
      let effMode = stageMode;
      if (effMode === "rig2d" && !hasRig2d) effMode = hasL2d ? "live2d" : ((can3d && active.has_model_3d) ? "3d" : "2d");
      if (effMode === "live2d" && !hasL2d) effMode = hasRig2d ? "rig2d" : ((can3d && active.has_model_3d) ? "3d" : "2d");
      if (effMode === "3d" && !can3d) effMode = hasRig2d ? "rig2d" : (hasL2d ? "live2d" : "2d");
      const isInteractive = effMode === "rig2d" || effMode === "live2d" || effMode === "3d";
      const pillLabel = effMode === "rig2d"
        ? (isMultiRig
          ? `真多图层 Live2D · ${active.rig2d_uploaded_count} 层独立物理`
          : "单图无缝 LBS · 12 骨 FK + 物理 + 口型")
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
                  <button type="button" class="av-mini-chip" data-mood="pat">摸头</button>
                  <button type="button" class="av-mini-chip" data-mood="wink">Wink</button>
                  <button type="button" class="av-mini-chip" data-mood="nod">点头</button>
                  <button type="button" class="av-mini-chip" data-mood="happy">开心</button>
                  <button type="button" class="av-mini-chip" data-mood="${effMode === "3d" ? "spin" : "reset"}">${effMode === "3d" ? "旋转" : "重置"}</button>
                </div>
              </div>
            </div>
            <div class="av-stage-2d ${isInteractive ? "hidden" : ""}">
              <img src="${esc(portraitSrc(active))}" class="av-fullbody-img" alt="${esc(active.name)}" />
            </div>
          </div>
          <div class="av-cubism-hint">
            <span>${active.has_live2d ? "✓ 已挂载 Cubism 4 模型包（.model3.json）" : "ℹ Cubism 模式需含 .model3.json 的标准 Cubism 4 .zip；无包时可用「自制 Live2D」"}</span>
            <button type="button" id="btn-av-quick-cubism" class="act-pill soft" style="height:24px;font-size:11.5px;padding:0 9px;">📦 导入 Cubism .zip</button>
          </div>
        </div>
        <div class="av-hero-info">
          <div class="av-hero-top">
            <div class="av-hero-name">
              <img src="${esc(iconSrc(active))}" class="av-hero-qicon" alt="${esc(active.name)} Q版头像" title="切换后全局显示的小头像（点下方按钮可 AI 生成或替换）" />
              <span>${esc(active.name)}</span>
              <span class="tag-pill active">当前启用</span>
              <span class="tag-pill">${esc(SOURCE_LABELS[active.source] || active.source)}</span>
              ${hasRig2d ? `<span class="tag-pill ok">${isMultiRig ? `多图层 Live2D · ${active.rig2d_uploaded_count}层` : "无缝 FK Live2D"}</span>` : (hasL2d ? '<span class="tag-pill ok">Live2D</span>' : "")}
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
              <b>${hasRig2d ? (isMultiRig ? "WebGL2 真多图层物理" : "WebGL2 无缝 LBS + FK") : esc(DRIVER_LABELS[active.driver_mode] || active.driver_mode)}</b>
            </div>
            <div class="av-spec-item">
              <small>交互能力</small>
              <b>${hasRig2d ? (isMultiRig ? `${active.rig2d_uploaded_count} 层独立 · ${active.rig2d_bones_count || 12} 骨 FK` : `${active.rig2d_bones_count || 12} 骨 FK · 零缝蒙皮 · 口型`) : (hasL2d ? "眼动 · 物理 · 实时口型" : (active.has_model_3d ? "41 骨骼 · 360° 旋转" : "立绘 · 全双工通话"))}</b>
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
              <span>${hasRig2d ? "✦ 打开 Live2D 工坊" : "✨ 单图自制 Live2D"}</span>
            </button>
            <button type="button" id="btn-av-gen-qicon" class="av-ghost-btn" title="调用本机 ComfyUI 一键生成 Q 版大头头像">AI 生成 Q 版头像</button>
            <button type="button" id="btn-av-upload-qicon" class="av-ghost-btn" title="上传任意 Q 版小头像图片替换当前图标">换 Q 版头像</button>
            <button type="button" id="btn-av-hero-video" class="av-ghost-btn">视频通话</button>
            <button type="button" id="btn-av-hero-sample" class="av-ghost-btn">${(effMode === "live2d" || effMode === "rig2d") ? "试听 (口型同步)" : "试听音色"}</button>
            <a class="av-ghost-btn" style="text-decoration:none;" href="${esc(studioUrl)}" target="_blank" rel="noopener">DevHub ↗</a>
          </div>
        </div>`;

      $("btn-av-hero-voice").onclick = () => onStartCall?.("voice");
      $("btn-av-hero-video").onclick = () => onStartCall?.("video");
      $("btn-av-hero-sample").onclick = () => previewVoice(active.voice_id, active.name, activeStageInst);
      $("btn-av-upload-qicon").onclick = () => $("av-hero-qicon-file")?.click();
      $("btn-av-gen-qicon").onclick = async () => {
        if (window.__ELARA_STANDALONE__) {
          toast("AI 生成 Q 版头像需连接电脑主机端（也可点「换 Q 版头像」直接上传）", "info");
          return;
        }
        const b = $("btn-av-gen-qicon");
        if (b) { b.disabled = true; b.textContent = "生成 Q 版中…"; }
        try {
          toast("正在调用本机 ComfyUI 为角色生成 Q 版大头头像（约 10 秒）…", "info");
          const r = await api(`/api/avatars/${encodeURIComponent(active.id)}/generate-q-icon`, {
            method: "POST",
            body: JSON.stringify({}),
          });
          if (!r.ok) { toast(r.error || "生成 Q 版头像失败", "err"); return; }
          if (Array.isArray(r.avatars)) state.boot.avatars = r.avatars;
          if (r.active_avatar) state.boot.active_avatar = r.active_avatar;
          onActiveChanged?.(state.boot.active_avatar);
          render();
          toast(`✨ 已为「${active.name}」生成专属 Q 版头像并全局同步！`, "ok");
        } catch {
          toast("生成 Q 版头像失败，请确认本机 ComfyUI 运行状态", "err");
        } finally {
          if (b) { b.disabled = false; b.textContent = "AI 生成 Q 版头像"; }
        }
      };
      $("btn-av-forge-rig").onclick = () => {
        if (!hasRig2d) {
          forgeAvatarRig(active, "auto", { openStudio: true });
        } else {
          openRigStudioModal(active);
        }
      };
      hero.querySelector("#btn-av-quick-cubism")?.addEventListener("click", () => {
        const drawer = $("av-create-card");
        if (drawer) {
          drawer.classList.remove("hidden");
          drawer.scrollIntoView({ behavior: "smooth", block: "nearest" });
        }
        setTimeout(() => $("av-in-live2d")?.click(), 180);
      });
      hero.querySelectorAll("[data-stage-m]").forEach((b) => {
        b.onclick = () => {
          const target = b.dataset.stageM;
          if (target === "rig2d" && !hasRig2d) {
            forgeAvatarRig(active, "auto", { openStudio: true });
            return;
          }
          if (target === "live2d" && !hasL2d) {
            toast("该数字人尚未上传 Cubism .zip，可点「自制 Live2D」直接进入工坊或导入多图层！", "info");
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
      if (isInteractive && !rigStudioOpen) requestAnimationFrame(() => mountInteractiveStage(active, effMode));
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
          ${a.has_rig2d ? `<span class="av-card-l2d-badge">${a.rig2d_mode === "multi_layer" ? `多图层 ${a.rig2d_uploaded_count || 2}层` : "无缝 FK Live2D"}</span>` : (a.has_live2d ? '<span class="av-card-l2d-badge">Live2D</span>' : (a.has_model_3d ? '<span class="av-card-3d-badge">3D 全身</span>' : ""))}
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

  function handleQIconFile(f) {
    if (!f) return;
    const reader = new FileReader();
    reader.onload = () => {
      const img = new Image();
      img.onload = () => {
        const side = Math.min(512, Math.max(256, Math.min(img.naturalWidth || 512, img.naturalHeight || 512)));
        const minD = Math.min(img.naturalWidth || side, img.naturalHeight || side);
        const sx = Math.max(0, Math.round(((img.naturalWidth || minD) - minD) / 2));
        const sy = Math.max(0, Math.round(((img.naturalHeight || minD) - minD) / 2));
        const cv = document.createElement("canvas");
        cv.width = side; cv.height = side;
        cv.getContext("2d").drawImage(img, sx, sy, minD, minD, 0, 0, side, side);
        pendingIconB64 = cv.toDataURL("image/jpeg", 0.92);
        if ($("av-dz-qicon-sub")) $("av-dz-qicon-sub").textContent = `✓ ${f.name} (${fmtSize(f.size)})`;
        $("av-dz-qicon")?.classList.add("has-file");
      };
      img.src = String(reader.result || "");
    };
    reader.readAsDataURL(f);
  }

  $("av-hero-qicon-file")?.addEventListener("change", async (e) => {
    const f = e.target.files?.[0];
    e.target.value = "";
    const cur = getActive();
    if (!f || !cur) return;
    try {
      const b64 = await readFileAsBase64(f);
      const r = await api(`/api/avatars/${encodeURIComponent(cur.id)}/icon`, {
        method: "POST",
        body: JSON.stringify({ icon_b64: b64 }),
      });
      if (!r.ok) { toast(r.error || "更换 Q 版头像失败", "err"); return; }
      if (Array.isArray(r.avatars)) state.boot.avatars = r.avatars;
      if (r.active_avatar) state.boot.active_avatar = r.active_avatar;
      onActiveChanged?.(state.boot.active_avatar);
      render();
      toast(`✓ 已更新「${cur.name}」的 Q 版小头像并全局同步！`, "ok");
    } catch {
      toast("更换 Q 版头像失败", "err");
    }
  });

  wireDropzone("av-dz-photo", "av-photo-file", handlePhotoFile);
  wireDropzone("av-dz-qicon", "av-qicon-file", handleQIconFile);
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
    pendingIconB64 = "";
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
    if ($("av-dz-qicon-sub")) $("av-dz-qicon-sub").textContent = "留空自动截取头部；可上传专属 Q 版大头照";
    if ($("av-dz-l2d-sub")) $("av-dz-l2d-sub").textContent = "含 .model3.json 与 .moc3（≤64MB）";
    if ($("av-dz-glb-sub")) $("av-dz-glb-sub").textContent = "支持拖拽上传（≤48MB）";
    ["av-dz-photo", "av-dz-qicon", "av-dz-l2d", "av-dz-glb"].forEach((id) => $(id)?.classList.remove("has-file"));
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
          icon_b64: pendingIconB64,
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

  return {
    show, render, getActive, portraitSrc, iconSrc, rig2dSrc, model3dSrc, live2dSrc, openQuickPicker,
    pause: () => { disposeStage(); if (rigStudioOpen) closeRigStudioModal({ rerenderHero: false }); },
  };
};
