// Autonomous Open-Source Scouting & Workroom-Verified Code Self-Evolution UI (v0.34.0 Redesign).
window.createSelfEvolve = function ({ $, api, esc, state, toast, openDialog }) {
  let proposals = [];
  let repos = [];
  let activeCategory = "all";
  let pollTimer = null;
  let scouting = false;

  const STATUS_META = {
    proposed: { lbl: "待工位试改", cls: "active" },
    running: { lbl: "隔离试改与测试中…", cls: "warn" },
    verified: { lbl: "测试通过 · 待确认合入", cls: "ok" },
    needs_review: { lbl: "已产出补丁 · 请复核", cls: "warn" },
    merged: { lbl: "已合入进化 ✓", cls: "ok" },
    failed: { lbl: "试改未通过", cls: "err" },
  };

  function pause() {
    if (pollTimer) { clearTimeout(pollTimer); pollTimer = null; }
  }

  function updatePipelineBar() {
    const bar = $("evo-pipeline-bar");
    if (!bar) return;
    let stage = 1;
    if (proposals.some((p) => p.status === "verified" || p.status === "needs_review" || p.status === "merged")) {
      stage = 4;
    } else if (proposals.some((p) => p.status === "running")) {
      stage = 3;
    } else if (proposals.length > 0) {
      stage = 2;
    }
    bar.querySelectorAll("[data-evo-step]").forEach((el) => {
      const s = Number(el.dataset.evoStep || 0);
      el.classList.toggle("is-done", s < stage);
      el.classList.toggle("is-cur", s === stage);
    });
    const badge = $("evo-prop-count-pill");
    if (badge) {
      const readyN = proposals.filter((p) => ["verified", "needs_review"].includes(p.status)).length;
      const runN = proposals.filter((p) => p.status === "running").length;
      badge.textContent = runN
        ? `${runN} 项试改中`
        : (readyN ? `${readyN} 项待合入` : `${proposals.length} 项提案`);
      badge.className = `tag-pill ${runN ? "warn" : (readyN ? "ok" : (proposals.length ? "active" : ""))}`;
    }
  }

  function bucketCategory(raw) {
    const s = String(raw || "");
    if (/前端|UI|质感|动效|组件|浮层|交互|样式|图标/i.test(s)) return "前端与动效";
    if (/Agent|编程|协议|MCP|ACP|工作流|推理|多智能体|CLI|模型/i.test(s)) return "Agent 架构";
    if (/数字人|Live2D|语音|音频|3D|视觉|看屏/i.test(s)) return "数字人与多模态";
    if (/测试|门禁|质量|评估|安全|沙箱/i.test(s)) return "测试与门禁";
    return "规划与工具";
  }

  function renderCategoryPills() {
    const bar = $("evo-cat-bar");
    if (!bar) return;
    const order = ["all", "前端与动效", "Agent 架构", "数字人与多模态", "测试与门禁", "规划与工具"];
    const present = order.filter((c) => c === "all" || (repos || []).some((r) => bucketCategory(r.category) === c));
    if (!present.includes(activeCategory)) activeCategory = "all";
    bar.innerHTML = present.map((c) => {
      const count = c === "all" ? repos.length : repos.filter((r) => bucketCategory(r.category) === c).length;
      return `<button type="button" class="evo-cat-pill ${c === activeCategory ? "active" : ""}" data-evo-cat="${esc(c)}">${c === "all" ? "全部" : esc(c)} <span>${count}</span></button>`;
    }).join("");
    bar.querySelectorAll("[data-evo-cat]").forEach((btn) => {
      btn.onclick = () => {
        activeCategory = btn.dataset.evoCat || "all";
        renderCategoryPills();
        renderRepos();
      };
    });
  }

  function renderRepos() {
    const box = $("evo-repo-grid");
    if (!box) return;
    const list = activeCategory === "all"
      ? (repos || [])
      : (repos || []).filter((r) => bucketCategory(r.category) === activeCategory);
    box.innerHTML = list.map((r) => `
      <div class="evo-repo-card">
        <div class="evo-repo-top">
          <div class="evo-repo-name" title="${esc(r.repo)}">${esc(r.repo)}</div>
          <span class="tag-pill">${r.stars ? "★ " + (r.stars >= 1000 ? (r.stars / 1000).toFixed(1) + "k" : r.stars) : esc(r.category || "精选")}</span>
        </div>
        <div class="evo-repo-desc">${esc(r.description || "")}</div>
        <div class="evo-repo-foot">
          <a class="act-pill neutral" style="height:28px;font-size:12px;text-decoration:none;" href="${esc(r.url)}" target="_blank" rel="noopener">GitHub ↗</a>
          <button type="button" class="act-pill primary" style="height:28px;font-size:12px;" data-scout-repo="${esc(r.repo)}">✦ 提炼方案</button>
        </div>
      </div>
    `).join("") || '<div class="row-sub" style="padding:8px 4px;">该分类暂无匹配仓库，可直接输入 owner/repo 或切换分类。</div>';
    box.querySelectorAll("[data-scout-repo]").forEach((btn) => {
      btn.onclick = () => scoutRepo(btn.dataset.scoutRepo);
    });
  }

  function renderProposals() {
    const box = $("evo-proposals-list");
    if (!box) return;
    updatePipelineBar();
    if (!proposals.length) {
      box.innerHTML = '<div class="group-card pad"><div class="row-sub">还没有进化提案。点上方任意开源项目「✦ 提炼方案」，或在输入框粘贴 GitHub 仓库即可开始安全隔离进化。</div></div>';
      return;
    }
    box.innerHTML = proposals.map((p) => {
      const st = STATUS_META[p.status] || { lbl: p.status, cls: "" };
      const tFinal = p.tests?.final;
      const testBadge = tFinal
        ? `<div class="cr-tests ${tFinal.ok ? "ok" : "fail"}"><b>工位自动化测试</b>：${tFinal.ok ? "全部通过 ✓" : "存在失败 ✕"} · ${esc(tFinal.summary || "")}</div>`
        : "";
      const diffBlock = p.diff_preview
        ? `<details class="cr-diff"><summary>查看代码补丁差异 (${(p.changes || []).length} 份改动)</summary><pre>${esc(p.diff_preview)}</pre></details>`
        : "";
      const mergedNote = p.merged && !p.merged.undone_at
        ? `<div class="cr-merged"><span>✓ 已合入 ${esc(p.target)} · ${p.merged.count} 份文件（${esc((p.merged.at || "").replace("T", " "))}）</span>${p.merged.backup_id ? `<button class="hv-undo-btn" data-evo-undo="${esc(p.id)}">撤回升级</button>` : ""}</div>`
        : (p.merged?.undone_at ? `<div class="cr-merged undone">↩ 已撤回本次进化（${esc(p.merged.undone_at.replace("T", " "))}）</div>` : "");
      const canTrial = p.status !== "running";
      const canMerge = ["verified", "needs_review"].includes(p.status) && (p.changes || []).length > 0;
      return `
        <div class="group-card pad evo-prop-card">
          <div class="evo-repo-top">
            <div class="row-title">${esc(p.title)}</div>
            <span class="tag-pill ${st.cls}">${esc(st.lbl)}</span>
          </div>
          <div class="row-sub" style="margin:4px 0 8px;">
            来源 <a href="${esc(p.repo_url)}" target="_blank" rel="noopener">${esc(p.repo)}</a>${p.stars ? ` (★ ${p.stars.toLocaleString()})` : ""} · 目标 <b>${esc(p.target)}</b> · 风险 ${esc(p.risk || "low")}
          </div>
          <div class="evo-essence"><b>吸收精华：</b>${esc(p.essence)}</div>
          <details class="evo-plan-det"><summary>展开代码改造方案与验收点</summary>
            <p class="row-sub" style="white-space:pre-wrap;margin:6px 0;">${esc(p.implementation_plan)}</p>
            ${(p.target_files || []).length ? `<p class="row-sub"><b>目标文件：</b><code>${esc(p.target_files.join(" / "))}</code></p>` : ""}
            <p class="row-sub"><b>验收标准：</b>${esc(p.verify_goal)}</p>
          </details>
          ${testBadge}
          ${diffBlock}
          ${mergedNote}
          ${p.output && p.status === "failed" ? `<div class="row-sub" style="color:var(--danger);margin-top:6px;">${esc(p.output.slice(0, 320))}</div>` : ""}
          <div class="evo-prop-actions">
            ${canTrial ? `<button type="button" class="act-pill soft" data-evo-trial="${esc(p.id)}">${p.status === "proposed" ? "🧪 隔离工位试改并跑测试" : "↻ 重新隔离试改"}</button>` : ""}
            ${canMerge ? `<button type="button" class="act-pill primary" data-evo-merge="${esc(p.id)}">👀 审阅差异并合入进化</button>` : ""}
            <button type="button" class="act-pill neutral" data-evo-del="${esc(p.id)}">删除</button>
          </div>
        </div>
      `;
    }).join("");

    box.querySelectorAll("[data-evo-trial]").forEach((btn) => {
      btn.onclick = () => runTrial(btn.dataset.evoTrial);
    });
    box.querySelectorAll("[data-evo-merge]").forEach((btn) => {
      btn.onclick = () => confirmMergeProposal(btn.dataset.evoMerge);
    });
    box.querySelectorAll("[data-evo-undo]").forEach((btn) => {
      btn.onclick = () => undoMergeProposal(btn.dataset.evoUndo);
    });
    box.querySelectorAll("[data-evo-del]").forEach((btn) => {
      btn.onclick = async () => {
        await api(`/api/self-evolve/proposals/${encodeURIComponent(btn.dataset.evoDel)}`, { method: "DELETE" });
        toast("已删除进化提案");
        load();
      };
    });
  }

  async function scoutRepo(repo) {
    if (scouting) return;
    const slug = String(repo || $("evo-repo-input")?.value || "").trim();
    if (!slug) { toast("请输入或选择一个 GitHub 开源仓库", "err"); return; }
    scouting = true;
    const btn = $("btn-evo-scout");
    if (btn) { btn.disabled = true; btn.textContent = "提炼中…"; }
    const statusEl = $("evo-scout-status");
    if (statusEl) statusEl.textContent = `正在读取 ${slug} 源码说明并提炼代码升级方案…`;
    try {
      const r = await api("/api/self-evolve/scout", {
        method: "POST",
        body: JSON.stringify({
          repo: slug,
          target: $("evo-target-sel")?.value || "elara-omni",
          focus: $("evo-focus-input")?.value?.trim() || "",
        }),
      });
      if (!r.ok) {
        toast(r.error || "提炼失败", "err");
        if (statusEl) statusEl.textContent = r.error || "提炼失败";
        return;
      }
      if (statusEl) statusEl.textContent = `✓ 已生成代码级升级提案：「${r.proposal.title}」`;
      toast("已生成代码级进化提案，可点击「隔离工位试改」验证", "ok");
      await load();
      $("evo-proposals-list")?.scrollIntoView({ behavior: "smooth", block: "nearest" });
    } catch {
      toast("网络异常，提炼提案失败", "err");
    } finally {
      scouting = false;
      if (btn) { btn.disabled = false; btn.textContent = "✦ 提炼方案"; }
    }
  }

  async function runTrial(pid) {
    const ok = await openDialog({
      title: "在隔离工位执行自主代码进化",
      body: "将在独立临时副本中复制本项目、自动记录测试基线、按方案修改代码并运行自动化测试（最多自动修复 2 轮）。绝不会直接改动原项目，测试完成后由你审阅 Diff 再决定是否合入。",
      confirmText: "开始隔离试改",
    });
    if (!ok) return;
    const r = await api("/api/self-evolve/trial", {
      method: "POST",
      body: JSON.stringify({ id: pid }),
    });
    if (!r.ok) { toast(r.error || "启动试改失败", "err"); return; }
    toast("已启动隔离工位试改与自动化测试…", "ok");
    load();
  }

  async function confirmMergeProposal(pid) {
    const prev = await api(`/api/self-evolve/preview?id=${encodeURIComponent(pid)}`);
    if (prev.error) { toast(prev.error, "err"); return; }
    if (prev.conflicts?.length) {
      toast(`检测到 ${prev.conflicts.length} 处原项目基线冲突，请先处理冲突`, "err");
      return;
    }
    const fileLines = (prev.items || []).map((i) => `${i.op}: ${i.path}`).join("、");
    const t = prev.proposal?.tests?.final;
    const tTxt = t ? (t.ok ? `自动化测试通过 (${t.summary})` : `⚠ 自动化测试未通过 (${t.summary})`) : "未检测到自动化测试";
    const ok = await openDialog({
      title: `确认合入进化升级：${prev.proposal?.title || ""}`,
      body: `目标项目：${prev.source}\n测试状态：${tTxt}\n将写入 ${prev.pending_count} 份文件（${fileLines}）。合入前会自动创建备份快照，随时可一键撤回。`,
      confirmText: "确认合入升级",
    });
    if (!ok) return;
    const res = await api("/api/self-evolve/merge", {
      method: "POST",
      body: JSON.stringify({ id: pid, confirmed: true }),
    });
    if (!res.ok) { toast(res.error || "合入失败", "err"); return; }
    toast(`进化升级已安全合入 ${res.count} 份文件（支持一键撤回）`, "ok");
    load();
  }

  async function undoMergeProposal(pid) {
    const ok = await openDialog({
      title: "撤回本次进化升级",
      body: "系统将校验原项目文件在合入后未被手工修改，随后原子恢复合入前的原始版本。",
      confirmText: "确认撤回",
      danger: true,
    });
    if (!ok) return;
    const res = await api("/api/self-evolve/undo", {
      method: "POST",
      body: JSON.stringify({ id: pid, confirmed: true }),
    });
    if (!res.ok) { toast(res.error || "撤回失败", "err"); return; }
    toast(`已撤回本次进化升级，恢复 ${res.count} 份文件`, "ok");
    load();
  }

  async function load(query = "") {
    pause();
    try {
      const qs = query ? `?q=${encodeURIComponent(query)}` : "";
      const data = await api(`/api/self-evolve/catalog${qs}`);
      repos = data.repos || [];
      proposals = data.proposals || [];
      renderCategoryPills();
      renderRepos();
      renderProposals();
      if (state.view === "evolve" && proposals.some((p) => p.status === "running")) {
        pollTimer = setTimeout(() => load(query), 2600);
      }
    } catch {}
  }

  if ($("btn-evo-search")) {
    $("btn-evo-search").onclick = () => load($("evo-search-input")?.value?.trim() || "");
  }
  if ($("evo-search-input")) {
    $("evo-search-input").addEventListener("keydown", (e) => {
      if (e.key === "Enter") { e.preventDefault(); load($("evo-search-input").value.trim()); }
    });
  }
  if ($("btn-evo-scout")) {
    $("btn-evo-scout").onclick = () => scoutRepo($("evo-repo-input")?.value || "");
  }
  $("evo-repo-input")?.addEventListener("keydown", (e) => {
    if (e.key === "Enter") { e.preventDefault(); scoutRepo($("evo-repo-input").value); }
  });
  document.querySelectorAll("[data-evo-focus]").forEach((btn) => {
    btn.onclick = () => {
      const inp = $("evo-focus-input");
      if (inp) { inp.value = btn.dataset.evoFocus || ""; inp.focus(); }
    };
  });
  $("evo-prop-count-pill")?.addEventListener("click", () => {
    $("evo-proposals-list")?.scrollIntoView({ behavior: "smooth", block: "start" });
  });

  return { show: () => load(), pause };
};
