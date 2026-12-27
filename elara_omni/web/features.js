// Unified API Hub, Ctrl+K Command Palette & All Features subpages (extracted from app.js).
window.createFeatures = function ({
  $, api, esc, state, toast, fmtTime, enhanceSelects, bootstrap, setView,
  selectConversation, toggleInspector, openHiveSheet, setBillingRoute,
  saveSetting, renderAccountUI, updateRouteUI, resolveDevhubUrl,
  sendToDevHubApproval, station,
}) {
  function renderApiHubPage() {
    renderAccountUI(state.boot?.account);
    updateRouteUI();
    window.__elaraRenderActiveNow?.();
    station.stats();
    queueMicrotask(station.filter);
    const wrap = $("hub-channels-wrap");
    wrap.innerHTML = "";
    for (const c of state.boot?.channels || []) {
      const active = c.id === state.boot.active_channel_id;
      const isOllama = c.kind === "ollama";
      const card = document.createElement("div");
      card.className = "group-card pad";
      card.innerHTML = `
        <div style="display:flex;align-items:center;justify-content:space-between;gap:10px;">
          <div style="min-width:0;">
            <div class="row-title">${esc(c.name)} ${active ? '<span class="tag-pill active">当前默认</span>' : ""} ${c.has_key ? '<span class="tag-pill ok">已配置</span>' : '<span class="tag-pill warn">未填 Key</span>'}</div>
            <div class="row-sub">${esc(c.model)} · ${esc(c.base_url)}${c.api_key_masked ? ` · Key ${esc(c.api_key_masked)}` : ""}</div>
          </div>
          <div class="row-tail">
            ${!active ? '<button class="act-pill soft" data-hub-use="1">设为默认</button>' : ""}
            <button class="act-pill neutral" data-hub-models="1">拉取模型</button>
            <button class="act-pill neutral" data-hub-test="1">测速</button>
            <button class="act-pill neutral" data-hub-edit="1">编辑</button>
          </div>
        </div>
        <div class="pill-wrap-row hidden" data-hub-model-chips="1" style="margin-top:8px;"></div>
        ${isOllama ? "" : `
          <div class="api-key-row">
            <input type="password" class="clean-input" data-hub-key-in="1" placeholder="直接粘贴新的 API Key（回车或点保存即同步全项目）" />
            <button class="act-pill primary" data-hub-save-key="1">保存 Key</button>
          </div>
        `}
      `;
      card.querySelector("[data-hub-use]")?.addEventListener("click", async () => {
        await api("/api/channels/activate", { method: "POST", body: JSON.stringify({ id: c.id }) });
        await bootstrap();
        renderApiHubPage();
        toast(`默认模型已切换并同步：${c.name}`, "ok");
      });
      card.querySelector("[data-hub-models]")?.addEventListener("click", async (ev) => {
        const btn = ev.currentTarget;
        const box = card.querySelector("[data-hub-model-chips]");
        btn.textContent = "拉取中…";
        try {
          const r = await api("/api/channels/fetch-models", {
            method: "POST",
            body: JSON.stringify({ id: c.id }),
          });
          if (!r.ok || !Array.isArray(r.models) || !r.models.length) {
            toast(r.message || "未拉取到模型列表", "err");
            btn.textContent = "拉取模型";
            return;
          }
          box.classList.remove("hidden");
          box.innerHTML = r.models.slice(0, 24).map((m) =>
            `<button type="button" class="eng-pill ${m === c.model ? "active" : ""}" data-pick-m="${esc(m)}">${esc(m)}</button>`
          ).join("");
          box.querySelectorAll("[data-pick-m]").forEach((mb) => {
            mb.onclick = async () => {
              await api("/api/models/select", {
                method: "POST",
                body: JSON.stringify({ channel_id: c.id, model: mb.dataset.pickM }),
              });
              await bootstrap();
              renderApiHubPage();
              toast(`已切换至 ${c.name} · ${mb.dataset.pickM}`, "ok");
            };
          });
          toast(r.message || `已发现 ${r.models.length} 个模型`, "ok");
        } catch {
          toast("拉取模型列表失败", "err");
        } finally {
          btn.textContent = "拉取模型";
        }
      });
      card.querySelector("[data-hub-test]")?.addEventListener("click", async (ev) => {
        ev.target.textContent = "测速中…";
        const r = await api("/api/channels/test", { method: "POST", body: JSON.stringify({ id: c.id }) });
        ev.target.textContent = r.ok ? "连通 ✓" : "失败";
        toast(r.message, r.ok ? "ok" : "err");
      });
      card.querySelector("[data-hub-edit]")?.addEventListener("click", () => openHubEditor(c));
      const saveKeyFn = async () => {
        const keyVal = card.querySelector("[data-hub-key-in]")?.value.trim() || "";
        if (!keyVal) { toast("请先粘贴 API Key", "err"); return; }
        await api("/api/channels", {
          method: "POST",
          body: JSON.stringify({
            id: c.id, name: c.name, kind: c.kind, base_url: c.base_url,
            model: c.model, api_key: keyVal, proxy_url: c.proxy_url,
            supports_vision: c.supports_vision, make_active: true,
          }),
        });
        await bootstrap();
        renderApiHubPage();
        toast(`已保存 ${c.name} Key 并同步全项目`, "ok");
      };
      card.querySelector("[data-hub-save-key]")?.addEventListener("click", saveKeyFn);
      card.querySelector("[data-hub-key-in]")?.addEventListener("keydown", (e) => {
        if (e.key === "Enter") saveKeyFn();
      });
      wrap.appendChild(card);
    }

    const sg = $("hub-sync-grid");
    sg.innerHTML = (state.boot?.api_sync || []).map((t) => `
      <div class="sync-item">
        <span class="live-dot ${t.ok ? "" : "warn"}"></span>
        <div style="min-width:0;">
          <div style="font-weight:600;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">${esc(t.name)}</div>
          <div style="font-size:11.5px;color:var(--ink-faint);">${esc(t.detail)}</div>
        </div>
      </div>
    `).join("");

    const hp = $("hub-presets");
    hp.innerHTML = "";
    for (const [k, p] of Object.entries(state.boot?.channel_presets || {})) {
      const b = document.createElement("button");
      b.className = "eng-pill";
      b.textContent = p.name.split("（")[0];
      b.onclick = () => {
        state.editingChannelId = k;
        $("hub-ch-name").value = p.name;
        $("hub-ch-kind").value = p.kind;
        $("hub-ch-url").value = p.base_url;
        $("hub-ch-model").value = p.model;
        $("hub-ch-vision").checked = p.model.includes("flash") || p.kind === "anthropic" || p.model.includes("4o");
      };
      hp.appendChild(b);
    }
  }

  function openHubEditor(c) {
    $("hub-custom-card").classList.remove("hidden");
    state.editingChannelId = c ? c.id : "";
    $("hub-ch-name").value = c ? c.name : "";
    $("hub-ch-kind").value = c ? c.kind : "openai_compat";
    $("hub-ch-url").value = c ? c.base_url : "";
    $("hub-ch-model").value = c ? c.model : "";
    $("hub-ch-key").value = "";
    $("hub-ch-proxy").value = c ? c.proxy_url : "";
    $("hub-ch-vision").checked = c ? Boolean(c.supports_vision) : true;
    enhanceSelects($("hub-custom-card"));
    $("hub-custom-card").scrollIntoView({ behavior: "smooth", block: "nearest" });
  }

  function openCmdPalette() {
    $("cmd-palette").classList.remove("hidden");
    $("cmd-input").value = "";
    renderCmdResults("");
    setTimeout(() => $("cmd-input").focus(), 40);
  }

  function renderCmdResults(q) {
    const low = q.trim().toLowerCase();
    const actions = [
      { title: "新建对话", sub: "开启一段全新对话", run: () => $("btn-new-chat").click() },
      { title: "数字人资产库", sub: "创建、切换专属数字人并同步 Developer Hub 资产", run: () => setView("avatars") },
      { title: "发起实时语音通话（ChatGPT 风格）", sub: "全双工连续语音对话，随人声脉动，点头像随时打断", run: () => $("btn-chat-voice-call")?.click() },
      { title: "发起实时视频通话（摄像头 / 共享屏幕）", sub: "边看画面边语音聊天，视觉模型实时理解所见", run: () => $("btn-chat-video-call")?.click() },
      { title: "Developer Hub · 数字人资产工坊", sub: "从 AI 生图一键生成并托管私有数字人资产", run: () => window.open(resolveDevhubUrl("/studio/avatars/"), "_blank", "noopener") },
      { title: "统一 API 与模型中心", sub: "切换官方账号额度 / API Key / 本地免费 Ollama", run: () => setView("apihub") },
      { title: "切换为本地 Ollama 免费模式（¥0）", sub: "完全免费离线，不消耗任何额度", run: () => setBillingRoute("local_free") },
      { title: "切换为 DeepSeek 官方账号额度", sub: "免 API Key，优先消耗官方赠金", run: () => setBillingRoute("deepseek_account") },
      { title: "Developer Hub · 统一审批中心", sub: "打开 APR 待审队列", run: () => window.open(resolveDevhubUrl("/ai/approvals/"), "_blank", "noopener") },
      { title: "Developer Hub · 项目管理", sub: "打开研发项目、任务与里程碑", run: () => window.open(resolveDevhubUrl("/projects/"), "_blank", "noopener") },
      { title: "Developer Hub · AI 快速生图", sub: "打开极光旧梦 / Krea2 / Qwen 生图工坊", run: () => window.open(resolveDevhubUrl("/studio/image/"), "_blank", "noopener") },
      { title: "Developer Hub · AI 视频编导", sub: "打开分镜剧本与漫剧视频编导", run: () => window.open(resolveDevhubUrl("/studio/director/"), "_blank", "noopener") },
      { title: "Skydive 实时语音看屏", sub: "远程指点电脑 + 流式逐句语音", run: () => setView("skydive") },
      { title: "📱 手机本机操控（无障碍自主控制）", sub: "控制你自己的 Android 手机应用、点击、滑动与输入", run: () => { setView("skydive"); document.querySelector('#sky-target-seg [data-sky-target="phone"]')?.click(); } },
      { title: "📡 手机 ↔ 电脑跨端互传与大脑同步", sub: "双向互传文件、照片、安装包与同步记忆/技能", run: () => { setView("features"); openFeatureSubpage("transfer"); } },
      { title: "蜂巢 · 派发任务", sub: "多 Agent 分工或各想各的", run: () => { setView("hive"); openHiveSheet(); } },
      { title: "Agent 中心 & 能力评估", sub: "管理本机 CLI、多题型实测与官方 DSH 桥接", run: () => setView("agents") },
      { title: "自主进化 · 开源精华引擎", sub: "抓取热门开源项目 → 隔离工位改码测试 → Diff 确认合入", run: () => setView("evolve") },
      { title: "定时自动化（DSH Schedules）", sub: "管理每天或间隔自动运行的任务", run: () => { setView("features"); openFeatureSubpage("schedules"); } },
      { title: "切换深浅主题", sub: "在晨雾蓝与深海石板间切换", run: () => saveSetting({ theme: state.boot?.settings?.theme === "midnight" ? "mist_blue" : "midnight" }) },
      { title: "切换纯沉浸全屏模式", sub: "手机端隐藏状态栏 / 桌面端浏览器全屏", run: () => { const el = $("set-fullscreen"); if (el) { el.checked = !el.checked; el.dispatchEvent(new Event("change")); } } },
    ];
    const convItems = (state.boot?.conversations || []).slice(0, 12).map((c) => ({
      title: c.title,
      sub: `对话 · ${c.agent_id} · ${fmtTime(c.updated_at)}`,
      run: () => { setView("chat"); selectConversation(c.id); },
    }));
    const all = [...actions, ...convItems].filter((x) => !low || (x.title + " " + x.sub).toLowerCase().includes(low));
    const box = $("cmd-results");
    box.innerHTML = "";
    for (const item of all.slice(0, 12)) {
      const row = document.createElement("div");
      row.className = "group-row no-ico clickable";
      row.innerHTML = `<div class="row-body"><div class="row-title" style="font-size:14px;">${esc(item.title)}</div><div class="row-sub">${esc(item.sub)}</div></div><span class="chev">›</span>`;
      row.onclick = () => { $("cmd-palette").classList.add("hidden"); item.run(); };
      box.appendChild(row);
    }
  }

  function showFeaturesHome() {
    $("features-home").classList.remove("hidden");
    $("feature-subpage").classList.add("hidden");
  }

  function renderFeaturesHeader() {
    const cur = (state.boot?.conversations || []).find((c) => c.id === state.activeConvId);
    $("feat-cur-conv").innerHTML = `
      <div class="group-row clickable" id="btn-feat-open-chat">
        <span class="ico-badge round ico-blue"><svg viewBox="0 0 24 24"><path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z"/></svg></span>
        <div class="row-body">
          <div class="row-title">${esc(cur ? cur.title : "新对话")}</div>
          <div class="row-sub">当前打开的对话</div>
        </div>
        <span class="chev">›</span>
      </div>
    `;
    $("btn-feat-open-chat").onclick = () => setView("chat");
  }

  async function loadFileBrowser(path) {
    const box = $("feature-detail");
    const data = await api(`/api/files?path=${encodeURIComponent(path)}`);
    if (data.kind === "file") {
      box.innerHTML = `<div style="display:flex;justify-content:space-between;align-items:center;"><div class="row-title">${esc(data.path)}</div><button id="fb-up" class="act-pill neutral">返回</button></div><pre class="term-box">${esc(data.content)}</pre>`;
      $("fb-up").onclick = () => loadFileBrowser(path.replace(/[\\/][^\\/]+$/, ""));
      return;
    }
    const rows = (data.entries || []).map((e) => `
      <div class="group-row no-ico clickable" data-fb="${esc(e.path)}">
        <div class="row-body"><div class="row-title">${esc(e.name)}</div><div class="row-sub">${e.is_dir ? "文件夹" : `${e.size.toLocaleString()} B`}</div></div>
        <span class="chev">›</span>
      </div>`).join("");
    box.innerHTML = `<div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:6px;"><div class="row-title" style="font-size:13.5px;">${esc(data.path)}</div><button id="fb-parent" class="act-pill neutral">上级</button></div>${rows}`;
    $("fb-parent").onclick = () => loadFileBrowser(data.parent);
    box.querySelectorAll("[data-fb]").forEach((r) => { r.onclick = () => loadFileBrowser(r.dataset.fb); });
  }

  async function openFeatureSubpage(tool) {
    if (tool === "export") {
      if (!state.activeConvId) { toast("请先选择一个对话"); return; }
      const tok = state.token ? `?token=${encodeURIComponent(state.token)}` : "";
      window.open(`/api/conversations/${state.activeConvId}/export.zip${tok}`, "_blank");
      return;
    }
    if (tool === "details") { setView("chat"); toggleInspector(true); return; }
    $("features-home").classList.add("hidden");
    $("feature-subpage").classList.remove("hidden");
    const box = $("feature-detail");

    if (tool === "artifacts") {
      const items = state.artifacts.map((a) => `<div class="group-row no-ico"><div class="row-body"><div class="row-title">${esc(a.name)}</div><div class="row-sub">${esc(a.path)} · ${a.size_bytes} B</div></div></div>`).join("");
      box.innerHTML = `<div class="row-title" style="margin-bottom:6px;">产出的文件</div>${items || '<div class="row-sub">当前对话暂无产出文件。</div>'}`;
      return;
    }
    if (tool === "files") { await loadFileBrowser(state.boot.settings.default_workspace); return; }
    if (tool === "terminal") {
      const shellName = state.boot?.host?.shell_name || "Shell";
      const isWin = (state.boot?.host?.platform || "").startsWith("win");
      const ph = isWin ? "nvidia-smi / git status / dir" : "git status / ls -la / uname -a";
      box.innerHTML = `
        <div class="row-title">工作区终端（${esc(shellName)}）</div>
        <div style="display:flex;gap:8px;margin-top:10px;">
          <input id="term-cmd" class="clean-input" placeholder="${esc(ph)}" />
          <button id="term-run" class="act-pill primary">执行</button>
        </div>
        <pre id="term-out" class="term-box">就绪。</pre>
      `;
      $("term-run").onclick = async () => {
        const cmd = $("term-cmd").value.trim(); if (!cmd) return;
        $("term-out").textContent = "执行中…";
        const r = await api("/api/terminal/exec", { method: "POST", body: JSON.stringify({ command: cmd }) });
        $("term-out").textContent = r.output || `(exit=${r.exit_code})`;
      };
      return;
    }
    if (tool === "tasks") {
      await bootstrap();
      const rows = (state.boot.tasks || []).map((t) => `<div class="group-row no-ico"><div class="row-body"><div class="row-title">${esc(t.title)}</div><div class="row-sub">${esc(t.agent_id)} · ${esc(t.status)} · ${fmtTime(t.started_at)}</div></div></div>`).join("");
      box.innerHTML = `<div class="row-title" style="margin-bottom:6px;">后台任务</div>${rows || '<div class="row-sub">暂无后台任务。</div>'}`;
      return;
    }
    if (tool === "plans") {
      const rows = (state.boot.plans || []).map((p) => `
        <div class="group-row no-ico">
          <div class="row-body"><div class="row-title">${p.status === "done" ? "✓ " : ""}${esc(p.title)}</div></div>
          <div class="row-tail">
            <button class="act-pill soft" data-plan-tog="${p.id}" data-next="${p.status === "done" ? "todo" : "done"}">${p.status === "done" ? "重开" : "完成"}</button>
            <button class="act-pill neutral" data-plan-del="${p.id}">删除</button>
          </div>
        </div>`).join("");
      box.innerHTML = `
        <div class="row-title">计划与目标</div>
        <div style="display:flex;gap:8px;margin:10px 0;"><input id="new-plan" class="clean-input" placeholder="新增目标或待办…" /><button id="btn-add-plan" class="act-pill primary">添加</button></div>
        ${rows || '<div class="row-sub">暂无计划。</div>'}
      `;
      $("btn-add-plan").onclick = async () => {
        const title = $("new-plan").value.trim(); if (!title) return;
        state.boot.plans = (await api("/api/plans", { method: "POST", body: JSON.stringify({ title }) })).plans;
        openFeatureSubpage("plans");
      };
      box.querySelectorAll("[data-plan-tog]").forEach((b) => {
        b.onclick = async () => {
          state.boot.plans = (await api("/api/plans/status", { method: "POST", body: JSON.stringify({ id: b.dataset.planTog, status: b.dataset.next }) })).plans;
          openFeatureSubpage("plans");
        };
      });
      box.querySelectorAll("[data-plan-del]").forEach((b) => {
        b.onclick = async () => {
          state.boot.plans = (await api(`/api/plans/${b.dataset.planDel}`, { method: "DELETE" })).plans;
          openFeatureSubpage("plans");
        };
      });
      return;
    }
    if (tool === "skills") {
      const evo = await api("/api/evolution");
      state.boot.evolution = evo.stats;
      const sRows = (evo.skills || []).map((sk) => `
        <div class="group-row no-ico">
          <div class="row-body"><div class="row-title">${esc(sk.name)} <span class="tag-pill active">Lv.${sk.level}</span></div><div class="row-sub">${esc(sk.description)}</div></div>
          <button class="act-pill soft" data-use-sk="${esc(sk.prompt_template)}">使用</button>
        </div>`).join("");
      const lRows = (evo.lessons || []).map((ls) => `
        <div class="group-row no-ico">
          <div class="row-body"><div class="row-title">${esc(ls.lesson)}</div><div class="row-sub">来源：${esc(ls.goal || "纠偏")}</div></div>
          <div style="display:flex;gap:6px;flex-shrink:0;">
            <button class="act-pill soft" data-hub-ls="${esc(ls.id)}">送审入记忆</button>
            <button class="act-pill neutral" data-del-ls="${esc(ls.id)}">删除</button>
          </div>
        </div>`).join("");
      box.innerHTML = `
        <div class="row-title">3 层自主进化中心 <span class="tag-pill active">Lv.${evo.stats.level} · ${evo.stats.xp} XP</span></div>
        <div class="row-sub" style="margin:4px 0 8px;">已沉淀 ${evo.stats.skill_count} 项技能 · ${evo.stats.lesson_count} 条避坑经验 · ${evo.stats.trace_count} 条轨迹</div>
        ${sRows}
        <div class="section-eyebrow" style="padding-left:0;margin-top:12px;">避坑反思经验</div>
        ${lRows || '<div class="row-sub" style="padding:8px 0;">暂无避坑经验。</div>'}
        <div class="section-eyebrow" style="padding-left:0;margin-top:12px;">长期记忆（memory.md）</div>
        <textarea id="evo-mem-area" class="clean-input" rows="4" style="margin-top:6px;">${esc(evo.memory || "")}</textarea>
        <div style="margin-top:8px;display:flex;justify-content:flex-end;"><button id="btn-save-mem" class="act-pill primary">保存记忆</button></div>
      `;
      box.querySelectorAll("[data-use-sk]").forEach((b) => {
        b.onclick = () => {
          setView("chat");
          $("composer-input").value = b.dataset.useSk;
          $("composer-input").focus();
        };
      });
      box.querySelectorAll("[data-del-ls]").forEach((b) => {
        b.onclick = async () => {
          await api(`/api/lessons/${b.dataset.delLs}`, { method: "DELETE" });
          openFeatureSubpage("skills");
        };
      });
      box.querySelectorAll("[data-hub-ls]").forEach((b) => {
        b.onclick = () => {
          const ls = (evo.lessons || []).find((x) => String(x.id) === String(b.dataset.hubLs));
          if (!ls) return;
          const rawKey = String(ls.id || "omni_lesson").replace(/[^a-zA-Z0-9_-]/g, "_").slice(0, 48);
          sendToDevHubApproval({
            kind: "memory",
            title: `Omni 避坑经验：${String(ls.lesson || "").slice(0, 80)}`,
            key: `omni_${rawKey}`,
            content: ls.goal ? `${ls.lesson}\n\n来源场景：${ls.goal}` : String(ls.lesson || ""),
            source_ref: `omni:lesson:${ls.id || ""}`,
            diff_summary: "来自 ELARA Omni 3 层进化避坑经验库，待 Owner 审阅后沉淀至可维护记忆。",
          });
        };
      });
      $("btn-save-mem").onclick = async () => {
        await api("/api/memory", { method: "POST", body: JSON.stringify({ content: $("evo-mem-area").value }) });
        toast("长期记忆已保存", "ok");
      };
      return;
    }
    if (tool === "schedules") {
      const dsh = await api("/api/dsh/status");
      state.boot.schedules = dsh.schedules || [];
      const rows = state.boot.schedules.map((sc) => `
        <div class="group-row no-ico">
          <div class="row-body">
            <div class="row-title">${esc(sc.name)} <span class="tag-pill ${sc.enabled ? "ok" : ""}">${sc.kind === "daily" ? `每天 ${esc(sc.time_hhmm)}` : `每 ${sc.interval_minutes} 分钟`}</span></div>
            <div class="row-sub">${esc(sc.prompt)} · 已跑 ${sc.run_count || 0} 次${sc.last_run_at ? ` · 上次 ${esc(sc.last_run_at)}` : ""}</div>
          </div>
          <div class="row-tail">
            <button class="act-pill soft" data-sch-run="${sc.id}">立即跑</button>
            <label class="ios-switch"><input type="checkbox" data-sch-tog="${sc.id}" ${sc.enabled ? "checked" : ""} /><span class="ios-slider"></span></label>
            <button class="act-pill neutral" data-sch-del="${sc.id}">删</button>
          </div>
        </div>`).join("");
      box.innerHTML = `
        <div class="row-title" style="margin-bottom:8px;">定时自动化（DSH Schedules）</div>
        <div style="display:grid;grid-template-columns:1fr 120px 100px;gap:8px;margin-bottom:8px;">
          <input id="sch-name" class="clean-input" placeholder="任务名称（如 每日 AI 简报）" />
          <select id="sch-kind" class="clean-input"><option value="daily">每天定时</option><option value="interval">每隔分钟</option></select>
          <input id="sch-time" class="clean-input" value="09:00" placeholder="09:00 / 60" />
        </div>
        <div style="display:flex;gap:8px;margin-bottom:12px;">
          <input id="sch-prompt" class="clean-input" placeholder="定时让 ELARA 自动执行的指令…" />
          <button id="btn-add-sch" class="act-pill primary">添加</button>
        </div>
        ${rows || '<div class="row-sub">暂无定时任务，添加后后台自动运行并将结果写入对话。</div>'}
      `;
      enhanceSelects(box);
      $("btn-add-sch").onclick = async () => {
        const prompt = $("sch-prompt").value.trim();
        if (!prompt) { toast("请填写定时执行的指令", "err"); return; }
        const kind = $("sch-kind").value;
        const tv = $("sch-time").value.trim();
        await api("/api/schedules", {
          method: "POST",
          body: JSON.stringify({
            name: $("sch-name").value.trim(),
            prompt,
            kind,
            time_hhmm: kind === "daily" ? (tv || "09:00") : "09:00",
            interval_minutes: kind === "interval" ? (parseInt(tv, 10) || 60) : 60,
          }),
        });
        toast("定时任务已创建", "ok");
        openFeatureSubpage("schedules");
      };
      box.querySelectorAll("[data-sch-run]").forEach((b) => {
        b.onclick = async () => {
          await api("/api/schedules/run", { method: "POST", body: JSON.stringify({ id: b.dataset.schRun }) });
          toast("已触发执行，结果将写入新对话", "ok");
          openFeatureSubpage("schedules");
        };
      });
      box.querySelectorAll("[data-sch-tog]").forEach((inp) => {
        inp.onchange = async () => {
          await api("/api/schedules/toggle", { method: "POST", body: JSON.stringify({ id: inp.dataset.schTog, enabled: inp.checked }) });
          toast(inp.checked ? "已启用定时任务" : "已暂停定时任务");
        };
      });
      box.querySelectorAll("[data-sch-del]").forEach((b) => {
        b.onclick = async () => {
          await api(`/api/schedules/${b.dataset.schDel}`, { method: "DELETE" });
          toast("已删除定时任务");
          openFeatureSubpage("schedules");
        };
      });
      return;
    }
    if (tool === "transfer") {
      const data = await api("/api/transfer/list");
      const items = data.items || [];
      const errBanner = data.error
        ? `<div class="row-sub" style="color:var(--warn);margin-bottom:10px;">${esc(data.error)}</div>`
        : "";
      const rows = items.map((it) => `
        <div class="group-row no-ico">
          <div class="row-body">
            <div class="row-title">${esc(it.filename)} <span class="tag-pill ${it.sender === "phone" ? "active" : "ok"}">${it.sender === "phone" ? "📱 手机发" : "💻 电脑发"}</span></div>
            <div class="row-sub">${(Number(it.size_bytes || 0) / 1024).toFixed(1)} KB · ${esc(it.created_at || "")}${it.note ? ` · ${esc(it.note)}` : ""}</div>
          </div>
          <div class="row-tail">
            <button class="act-pill soft" data-tr-dl="${esc(it.download_url || `/api/transfer/download/${it.id}`)}" data-tr-name="${esc(it.filename)}">⬇ 保存</button>
            <button class="act-pill neutral" data-tr-del="${esc(it.id)}">删</button>
          </div>
        </div>`).join("");
      box.innerHTML = `
        <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap;margin-bottom:8px;">
          <div class="row-title">📡 手机 ↔ 电脑跨端互传与大脑同步</div>
          <button id="btn-tr-sync-brain" class="act-pill primary" style="height:30px;font-size:12.5px;">🧠 双向同步记忆与技能</button>
        </div>
        ${errBanner}
        <div style="display:flex;gap:8px;flex-wrap:wrap;margin-bottom:10px;">
          <button id="btn-tr-pick" class="act-pill soft">📎 选择文件/照片发送</button>
          <input id="tr-file-in" type="file" class="hidden" />
          <input id="tr-text-in" class="clean-input" style="flex:1;min-width:160px;" placeholder="或输入一段跨端快传文本/链接…" />
          <button id="btn-tr-send-txt" class="act-pill neutral">发文本</button>
        </div>
        ${rows || '<div class="row-sub">互传箱暂无文件。选任意文件或照片即可在手机与电脑间高速互传。</div>'}
      `;
      $("btn-tr-pick").onclick = () => $("tr-file-in").click();
      $("tr-file-in").onchange = async (e) => {
        const file = e.target.files?.[0];
        e.target.value = "";
        if (!file) return;
        if (file.size > 20 * 1024 * 1024) { toast("单文件建议不超过 20 MB", "err"); return; }
        toast(`正在发送 ${file.name}…`);
        const buf = await file.arrayBuffer();
        const bytes = new Uint8Array(buf);
        let bin = "";
        for (let i = 0; i < bytes.length; i += 8192) {
          bin += String.fromCharCode(...bytes.subarray(i, i + 8192));
        }
        const r = await api("/api/transfer/upload", {
          method: "POST",
          body: JSON.stringify({
            filename: file.name,
            content_b64: btoa(bin),
            sender: window.__ELARA_STANDALONE__ ? "phone" : "pc",
          }),
        });
        toast(r.ok ? `已发送：${file.name}` : (r.error || "发送失败"), r.ok ? "ok" : "err");
        openFeatureSubpage("transfer");
      };
      $("btn-tr-send-txt").onclick = async () => {
        const txt = $("tr-text-in").value.trim();
        if (!txt) return;
        const r = await api("/api/transfer/upload", {
          method: "POST",
          body: JSON.stringify({
            filename: `note_${Date.now().toString().slice(-6)}.txt`,
            content_text: txt,
            sender: window.__ELARA_STANDALONE__ ? "phone" : "pc",
            note: txt.slice(0, 40),
          }),
        });
        toast(r.ok ? "文本已发送至跨端互传箱" : (r.error || "发送失败"), r.ok ? "ok" : "err");
        openFeatureSubpage("transfer");
      };
      $("btn-tr-sync-brain").onclick = async () => {
        const r = await api("/api/transfer/sync-brain", { method: "POST", body: JSON.stringify({}) });
        if (r.ok) {
          toast(`双向大脑同步完成：新增记忆 ${r.added_memories || 0}、技能 ${r.added_skills || 0}、经验 ${r.added_lessons || 0}`, "ok");
          await bootstrap();
        } else {
          toast(r.error || "同步失败，请确认已配对电脑主机", "err");
        }
      };
      box.querySelectorAll("[data-tr-dl]").forEach((b) => {
        b.onclick = () => {
          const url = b.dataset.trDl;
          const name = b.dataset.trName || "file.bin";
          let tok = state.token || "";
          if (!tok) {
            try {
              const hs = JSON.parse(localStorage.getItem("elara_hosts") || "[]");
              tok = hs[0]?.token || "";
            } catch {}
          }
          if (window.ElaraFiles?.downloadToPhone) {
            toast(`正在保存到手机：${name}…`);
            window.ElaraFiles.downloadToPhone(url, name, tok);
          } else {
            const sep = url.includes("?") ? "&" : "?";
            window.open(tok ? `${url}${sep}token=${encodeURIComponent(tok)}` : url, "_blank");
          }
        };
      });
      box.querySelectorAll("[data-tr-del]").forEach((b) => {
        b.onclick = async () => {
          await api(`/api/transfer/${encodeURIComponent(b.dataset.trDel)}`, { method: "DELETE" });
          toast("已删除互传文件");
          openFeatureSubpage("transfer");
        };
      });
      return;
    }
    if (tool === "media") {
      const m = await api("/api/media/status");
      box.innerHTML = `
        <div class="row-title">图像与视频 · ComfyUI 联动</div>
        <div class="row-sub" style="margin:6px 0 12px;">ComfyUI (${esc(m.comfyui_url)})：${m.comfyui_online ? `在线（运行 ${m.queue_running} / 排队 ${m.queue_pending}）` : "未启动"}</div>
        <div style="display:flex;gap:8px;flex-wrap:wrap;">
          <a class="act-pill primary" style="text-decoration:none;" href="${esc(m.comfyui_url)}" target="_blank">打开 ComfyUI</a>
          <a class="act-pill soft" style="text-decoration:none;" href="${esc(resolveDevhubUrl("/studio/image/", m.devhub_url))}" target="_blank" rel="noopener">打开 AI 生图工坊</a>
        </div>
      `;
    }
  }

  return {
    renderApiHubPage,
    openHubEditor,
    openCmdPalette,
    renderCmdResults,
    showFeaturesHome,
    renderFeaturesHeader,
    openFeatureSubpage,
    loadFileBrowser,
  };
};
