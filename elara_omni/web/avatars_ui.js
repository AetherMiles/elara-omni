// ELARA Omni Digital Human Asset Hub + Developer Hub Bidirectional Avatar Sync
window.createAvatarsHub = function ({
  $, api, esc, state, toast, openDialog, resolveDevhubUrl, onActiveChanged, onStartCall,
}) {
  let sourceFilter = "all";
  let pendingPortraitB64 = "";

  const DRIVER_LABELS = {
    live_2d: "Live 2D 声动形象",
    vrm_3d: "3D VRM 桌面伴侣",
    livetalking: "LiveTalking 实时视频口型",
  };
  const SOURCE_LABELS = {
    devhub: "DevHub 同步",
    omni: "本机自建",
    builtin: "内置预设",
  };

  function portraitSrc(av) {
    const raw = av?.portrait_url || "/elara-icon.png";
    if (!state.token || !raw.startsWith("/api/")) return raw;
    return `${raw}${raw.includes("?") ? "&" : "?"}token=${encodeURIComponent(state.token)}`;
  }

  function getActive() {
    const list = state.boot?.avatars || [];
    return state.boot?.active_avatar || list.find((a) => a.active) || list[0] || {
      id: "builtin_elara", name: "艾拉拉", role: "全能个人伴侣", voice_id: "xiaoyi",
      voice_label: "晓伊 · 灵动女声", driver_mode: "live_2d", portrait_url: "/elara-icon.png",
    };
  }

  async function previewVoice(voiceId, name) {
    const sample = `你好，我是${name || "艾拉拉"}，现在随时可以陪你语音或视频聊天。`;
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
      au.onended = au.onerror = () => URL.revokeObjectURL(url);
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
    onActiveChanged?.(r.active_avatar);
    render();
    toast(`已切换当前数字人：${r.active_avatar.name}`, "ok");
  }

  function render() {
    const all = state.boot?.avatars || [];
    const active = getActive();

    // Update Hero Showcase
    const hero = $("av-hero-card");
    if (hero && active) {
      const studioUrl = resolveDevhubUrl ? resolveDevhubUrl("/studio/avatars/") : "http://127.0.0.1:8000/studio/avatars/";
      hero.innerHTML = `
        <img src="${esc(portraitSrc(active))}" class="av-hero-portrait" alt="${esc(active.name)}" />
        <div class="av-hero-info">
          <div class="av-hero-name">
            <span>${esc(active.name)}</span>
            <span class="tag-pill active">当前启用</span>
            <span class="tag-pill">${esc(SOURCE_LABELS[active.source] || active.source)}</span>
          </div>
          <div class="row-sub" style="margin-top:4px;">${esc(active.role)} · ${esc(active.voice_label || active.voice_id)} · ${esc(DRIVER_LABELS[active.driver_mode] || active.driver_mode)}</div>
          <div class="av-hero-persona">${esc(active.persona_prompt || "默认全能个人智能体人设，支持多模态问答、电脑/手机操控与实时语音视频通话。")}</div>
          <div class="av-hero-actions">
            <button type="button" id="btn-av-hero-voice" class="act-pill primary" style="height:33px;font-size:12.5px;">📞 发起语音通话</button>
            <button type="button" id="btn-av-hero-video" class="act-pill soft" style="height:33px;font-size:12.5px;">🎥 发起视频通话</button>
            <button type="button" id="btn-av-hero-sample" class="act-pill neutral" style="height:33px;font-size:12.5px;">🔊 试听音色</button>
            <a class="act-pill neutral" style="height:33px;font-size:12.5px;text-decoration:none;display:inline-flex;align-items:center;" href="${esc(studioUrl)}" target="_blank" rel="noopener">Developer Hub 数字人工坊 ↗</a>
          </div>
        </div>`;
      $("btn-av-hero-voice").onclick = () => onStartCall?.("voice");
      $("btn-av-hero-video").onclick = () => onStartCall?.("video");
      $("btn-av-hero-sample").onclick = () => previewVoice(active.voice_id, active.name);
    }

    // Filter chips
    document.querySelectorAll("[data-av-filter]").forEach((b) => {
      b.classList.toggle("active", b.dataset.avFilter === sourceFilter);
    });

    const filtered = all.filter((a) => sourceFilter === "all" || a.source === sourceFilter);
    const grid = $("av-grid");
    if (!grid) return;
    if (!filtered.length) {
      grid.innerHTML = `<div class="group-card pad" style="grid-column:1/-1;text-align:center;color:var(--ink-faint);">当前分类下暂无数字人资产；可点击右上角「＋ 创建数字人」或在 Developer Hub AI 生图工坊一键生成。</div>`;
      return;
    }
    grid.innerHTML = filtered.map((a) => `
      <article class="av-card ${a.active ? "active" : ""}">
        <div class="av-card-top">
          <img src="${esc(portraitSrc(a))}" class="av-card-img" alt="${esc(a.name)}" />
          <div class="av-card-meta">
            <div class="av-card-name">
              <span>${esc(a.name)}</span>
              ${a.active ? '<span class="tag-pill active">使用中</span>' : ""}
            </div>
            <div class="av-card-role">${esc(a.role)}</div>
          </div>
        </div>
        <div class="av-card-persona">${esc(a.persona_prompt || "未填写自定义人设，将使用默认伴侣对话风格。")}</div>
        <div class="av-card-tags">
          <span class="tag-pill ${a.source === "devhub" ? "active" : ""}">${esc(SOURCE_LABELS[a.source] || a.source)}</span>
          <span class="tag-pill">${esc(a.voice_label || a.voice_id)}</span>
          <span class="tag-pill">${esc(DRIVER_LABELS[a.driver_mode] || a.driver_mode)}</span>
        </div>
        <div class="av-card-foot">
          ${a.active
            ? '<button type="button" class="act-pill soft" style="height:29px;font-size:12px;" data-av-call-v="' + esc(a.id) + '">📞 通话</button>'
            : '<button type="button" class="act-pill primary" style="height:29px;font-size:12px;" data-av-use="' + esc(a.id) + '">设为当前</button>'}
          <button type="button" class="act-pill neutral" style="height:29px;font-size:12px;" data-av-listen="${esc(a.voice_id)}" data-av-lname="${esc(a.name)}">试听</button>
          ${a.source === "omni"
            ? '<button type="button" class="act-pill danger" style="height:29px;font-size:12px;margin-left:auto;" data-av-del="' + esc(a.id) + '">删除</button>'
            : ""}
        </div>
      </article>`).join("");

    grid.querySelectorAll("[data-av-use]").forEach((b) => {
      b.onclick = () => activateAvatar(b.dataset.avUse);
    });
    grid.querySelectorAll("[data-av-call-v]").forEach((b) => {
      b.onclick = () => onStartCall?.("voice");
    });
    grid.querySelectorAll("[data-av-listen]").forEach((b) => {
      b.onclick = () => previewVoice(b.dataset.avListen, b.dataset.avLname);
    });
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
        <img src="${esc(portraitSrc(a))}" class="av-card-img" style="width:42px;height:42px;border-radius:12px;" alt="${esc(a.name)}" />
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

  // Bind UI controls
  document.querySelectorAll("[data-av-filter]").forEach((b) => {
    b.onclick = () => { sourceFilter = b.dataset.avFilter; render(); };
  });
  $("btn-av-open-create")?.addEventListener("click", () => {
    $("av-create-card")?.classList.toggle("hidden");
  });
  $("btn-av-cancel-create")?.addEventListener("click", () => {
    $("av-create-card")?.classList.add("hidden");
  });
  $("btn-av-refresh")?.addEventListener("click", async () => {
    await show();
    toast("已同步 Developer Hub 与本机数字人资产", "ok");
  });
  $("btn-av-pick-photo")?.addEventListener("click", () => $("av-photo-file")?.click());
  $("av-photo-file")?.addEventListener("change", (e) => {
    const f = e.target.files?.[0];
    e.target.value = "";
    if (!f) return;
    const reader = new FileReader();
    reader.onload = () => {
      const img = new Image();
      img.onload = () => {
        const maxD = 768;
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
        const url = cv.toDataURL("image/jpeg", 0.88);
        pendingPortraitB64 = url;
        if ($("av-create-preview")) $("av-create-preview").src = url;
      };
      img.src = String(reader.result || "");
    };
    reader.readAsDataURL(f);
  });
  document.querySelectorAll("[data-av-role-preset]").forEach((b) => {
    b.onclick = () => {
      if ($("av-in-role")) $("av-in-role").value = b.dataset.avRolePreset || "";
    };
  });
  $("btn-av-test-voice")?.addEventListener("click", () => {
    previewVoice($("av-in-voice")?.value || "xiaoyi", $("av-in-name")?.value || "数字人");
  });
  $("btn-av-save")?.addEventListener("click", async () => {
    const name = String($("av-in-name")?.value || "").trim();
    if (!name) { toast("请填写数字人名称", "err"); return; }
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
        make_active: true,
      }),
    });
    if (!r.ok) { toast(r.error || "创建数字人失败", "err"); return; }
    state.boot.avatars = r.avatars;
    state.boot.active_avatar = r.active_avatar;
    pendingPortraitB64 = "";
    if ($("av-in-name")) $("av-in-name").value = "";
    if ($("av-in-persona")) $("av-in-persona").value = "";
    if ($("av-create-preview")) $("av-create-preview").src = "/elara-icon.png";
    $("av-create-card")?.classList.add("hidden");
    onActiveChanged?.(r.active_avatar);
    render();
    toast(`已创建并启用数字人「${r.avatar.name}」`, "ok");
  });
  $("avatar-picker-sheet")?.addEventListener("click", (e) => {
    if (e.target === $("avatar-picker-sheet")) $("avatar-picker-sheet").classList.add("hidden");
  });
  $("btn-av-picker-manage")?.addEventListener("click", () => {
    $("avatar-picker-sheet")?.classList.add("hidden");
    document.querySelector('.sb-nav-btn[data-nav="avatars"]')?.click();
  });

  return { show, render, getActive, portraitSrc, openQuickPicker };
};
