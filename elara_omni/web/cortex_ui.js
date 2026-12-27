/* ELARA Omni — Cortex 4-Layer Global Memory Compression & Hub Federation UI */
"use strict";

window.createCortexUI = function ({ $, api, esc, state, toast, openDialog, sendToDevHubApproval }) {
  const CORTEX_CAT_LABELS = {
    identity: "身份", preference: "偏好", project: "项目", routine: "习惯", boundary: "忌讳", skill: "技能",
  };

  async function renderCortexPanel(explicitData = null) {
    const profBox = $("cortex-profile-box");
    const factsBox = $("cortex-facts-list");
    if (!profBox || !factsBox) return;
    let cx = explicitData || state.boot?.cortex || null;
    if (!cx) {
      try { cx = await api("/api/cortex/memory"); } catch { return; }
    }
    if (state.boot) state.boot.cortex = cx;
    const prof = cx.profile || {};
    const stats = prof.last_stats || {};
    const badge = $("cortex-stats-badge");
    if (badge) {
      badge.textContent = stats.ratio_pct > 0
        ? `已压缩 ${stats.ratio_pct}% · ${cx.active_count || 0} 条核心记忆`
        : `${cx.active_count || 0} 条结构化记忆 · v${prof.version || 1}`;
      badge.className = `tag-pill ${stats.ratio_pct > 0 ? "ok" : "active"}`;
    }
    if ($("chk-cortex-auto")) $("chk-cortex-auto").checked = prof.auto_compress !== false;

    const rows = [
      ["综合理解", prof.summary || "尚未执行全局提炼，点下方「一键全局压缩提取」从历史对话沉淀个人画像。"],
      ["重点项目", prof.active_projects || "—"],
      ["技术与设备", prof.tech_stack || "—"],
      ["偏好与风格", [prof.preferences, prof.communication_style].filter(Boolean).join(" · ") || "—"],
      ["明确忌讳", prof.boundaries || "—"],
    ];
    profBox.innerHTML = rows.map(([k, v]) => `
      <div class="cortex-kv">
        <span class="cortex-k">${esc(k)}</span>
        <span class="cortex-v">${esc(v)}</span>
      </div>
    `).join("");

    let lastDeletedFact = null;
    const srcLabel = (s) => ({ chat: "对话提取", compress: "全局压缩", manual: "手动录入", devhub: "DevHub 同步" }[String(s || "").toLowerCase()] || "本机记录");
    const renderFactsList = (undoFact = null) => {
      const undoHtml = undoFact
        ? `<div id="cortex-undo-bar" class="cortex-undo-bar"><span>已删除「${esc(String(undoFact.content || "").slice(0, 26))}」</span><button type="button" id="btn-cortex-undo-del" class="act-pill primary" style="height:26px;font-size:12px;">↩ 撤销删除</button></div>`
        : "";
      const facts = Array.isArray(cx.facts) ? cx.facts : [];
      factsBox.innerHTML = undoHtml + (facts.length
        ? facts.slice(0, 18).map((f) => `
            <div class="cortex-fact-row">
              <div style="flex:1;min-width:0;">
                <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;">
                  <span class="tag-pill">${esc(CORTEX_CAT_LABELS[f.category] || f.category || "记忆")}</span>
                  <span class="cortex-fact-txt">${esc(f.content)}</span>
                </div>
                <div class="cortex-fact-meta">
                  <span>来源：${esc(srcLabel(f.source))}</span>
                  <span>·</span>
                  <span>范围：全局对话注入（仅存本机）</span>
                </div>
              </div>
              <div class="cortex-fact-actions">
                <button type="button" class="cortex-edit-btn" data-cf-edit="${esc(f.id)}" title="编辑这条记忆">编辑</button>
                <button type="button" class="cortex-del-btn" data-cf-del="${esc(f.id)}" title="删除（会二次确认）">✕</button>
              </div>
            </div>
          `).join("")
        : '<div class="row-sub" style="padding:4px 0;">暂无结构化偏好，对话满 12 轮将自动静默提炼，也可随时一键提取。</div>');

      $("btn-cortex-undo-del")?.addEventListener("click", async () => {
        if (!lastDeletedFact) return;
        const restore = lastDeletedFact;
        lastDeletedFact = null;
        await api("/api/cortex/facts", {
          method: "POST",
          body: JSON.stringify({ content: restore.content, category: restore.category || "preference", source: restore.source || "manual" }),
        });
        const fresh = await api("/api/cortex/memory");
        renderCortexPanel(fresh);
        toast("已撤销删除，恢复该条记忆 ✓", "ok");
      });

      factsBox.querySelectorAll("[data-cf-edit]").forEach((btn) => {
        btn.onclick = async () => {
          const item = (cx.facts || []).find((x) => x.id === btn.dataset.cfEdit);
          if (!item) return;
          const nextTxt = await openDialog({
            title: "编辑长期记忆",
            body: `来源：${srcLabel(item.source)} · 范围：全局对话注入`,
            input: true,
            defaultValue: item.content || "",
            confirmText: "保存修改",
          });
          if (!nextTxt || nextTxt.trim() === item.content) return;
          await api(`/api/cortex/facts/${encodeURIComponent(item.id)}`, { method: "DELETE" });
          await api("/api/cortex/facts", {
            method: "POST",
            body: JSON.stringify({ content: nextTxt.trim(), category: item.category || "preference", source: "manual" }),
          });
          const fresh = await api("/api/cortex/memory");
          renderCortexPanel(fresh);
          toast("记忆已更新 ✓", "ok");
        };
      });

      factsBox.querySelectorAll("[data-cf-del]").forEach((btn) => {
        btn.onclick = async () => {
          const item = (cx.facts || []).find((x) => x.id === btn.dataset.cfDel);
          if (!item) return;
          const ok = await openDialog({
            title: "确认删除该条长期记忆？",
            body: `「${item.content}」\n删除后将不再注入后续对话（删除后可点击撤销恢复）。`,
            confirmText: "确认删除",
            danger: true,
          });
          if (!ok) return;
          const r = await api(`/api/cortex/facts/${encodeURIComponent(item.id)}`, { method: "DELETE" });
          if (r.ok) {
            lastDeletedFact = item;
            cx = await api("/api/cortex/memory");
            if (state.boot) state.boot.cortex = cx;
            renderFactsList(lastDeletedFact);
            toast("已删除该条记忆（可点击「↩ 撤销删除」恢复）");
          }
        };
      });
    };
    renderFactsList(null);

    const dhWrap = $("cortex-devhub-wrap");
    const dhList = $("cortex-devhub-list");
    const dhMems = Array.isArray(cx.devhub_memories) ? cx.devhub_memories : [];
    if (dhWrap && dhList) {
      dhWrap.classList.toggle("hidden", !dhMems.length);
      if (dhMems.length) {
        dhList.innerHTML = dhMems.slice(0, 8).map((m) => `
          <div class="cortex-fact-row">
            <span class="tag-pill ok">${esc(m.code || m.scope || "Hub")}</span>
            <span class="cortex-fact-txt"><b>${esc(m.key)}</b>：${esc(String(m.content || "").replace(/\s+/g, " ").slice(0, 90))}</span>
          </div>
        `).join("");
      }
    }
  }

  $("btn-cortex-compress")?.addEventListener("click", async () => {
    const btn = $("btn-cortex-compress");
    btn.disabled = true; btn.textContent = "全局提炼压缩中…";
    try {
      const r = await api("/api/cortex/compress", { method: "POST", body: JSON.stringify({ conv_limit: 12 }) });
      if (!r.ok) { toast(r.error || "压缩失败", "err"); return; }
      renderCortexPanel(r.snapshot);
      const st = r.stats || {};
      toast(`✓ 全局记忆压缩完成：新增 ${st.added || 0} 条、冲突替代 ${st.superseded || 0} 条，体积压缩 ${st.ratio_pct || 0}%`, "ok");
    } finally {
      btn.disabled = false; btn.textContent = "✦ 一键全局压缩提取";
    }
  });

  $("chk-cortex-auto")?.addEventListener("change", async (e) => {
    const r = await api("/api/cortex/profile", {
      method: "POST",
      body: JSON.stringify({ auto_compress: e.target.checked }),
    });
    if (r.ok && state.boot?.cortex) state.boot.cortex.profile = r.profile;
    toast(e.target.checked ? "已开启每 12 轮自动静默提取压缩" : "已关闭自动提取（可随时手动一键压缩）");
  });

  $("btn-cortex-fact-add")?.addEventListener("click", async () => {
    const inp = $("cortex-fact-in");
    const txt = inp?.value.trim() || "";
    if (!txt) return;
    const cat = $("cortex-fact-cat")?.value || "preference";
    const r = await api("/api/cortex/facts", {
      method: "POST",
      body: JSON.stringify({ content: txt, category: cat }),
    });
    if (!r.ok) { toast(r.error || "添加失败", "err"); return; }
    inp.value = "";
    const fresh = await api("/api/cortex/memory");
    renderCortexPanel(fresh);
    toast(r.status === "superseded" ? "已自动更新并替代旧偏好" : "已加入 Cortex 结构化记忆", "ok");
  });

  $("btn-cortex-to-devhub")?.addEventListener("click", async () => {
    const cx = state.boot?.cortex || await api("/api/cortex/memory");
    const preview = String(cx?.prompt_preview || "").trim();
    if (!preview) { toast("请先执行一次全局压缩提取再同步到 Developer Hub"); return; }
    await sendToDevHubApproval({
      kind: "memory_candidate",
      title: "ELARA Cortex 个人理解画像同步",
      content: preview,
      summary: `来自 ELARA Omni Cortex 全局记忆压缩（${cx.active_count || 0} 条结构化事实）`,
    });
  });

  return { renderCortexPanel };
};
