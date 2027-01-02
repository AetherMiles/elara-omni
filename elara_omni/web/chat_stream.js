// Modularized Chat Streaming, Markdown Cache, Reasoning Separation, Approvals & Multimodal Attachments.
window.createChatStreamUI = function createChatStreamUI({
  $, api, esc, toast, state, ROUTE_LABELS, shortModel, renderMd, enhanceCodeBlocks,
  isHealthy, setView, openDialog, openModelSheet, openAgentAuthSheet, saveSetting,
  sendToDevHubApproval, refreshConversations, renderConversations, renderInspectorSession,
  updateEngineBadges, getSkydive, getCompanionPlanner, getBotsHub, getCallStage, getStation,
}) {
  const msgHtmlCache = new Map();
  const convMsgsCache = new Map();

  function maybeScrollBottom(force = false) {
    const sc = $("messages-scroll");
    if (!sc) return;
    if (force) state.pinnedToBottom = true;
    if (force || state.pinnedToBottom) {
      state._suppressScrollTrack = true;
      sc.scrollTop = sc.scrollHeight;
      $("btn-scroll-bottom")?.classList.add("hidden");
      if (force) {
        requestAnimationFrame(() => {
          if (state.pinnedToBottom) sc.scrollTop = sc.scrollHeight;
          requestAnimationFrame(() => {
            if (state.pinnedToBottom) sc.scrollTop = sc.scrollHeight;
            state._suppressScrollTrack = false;
          });
        });
        setTimeout(() => {
          if (state.pinnedToBottom) sc.scrollTop = sc.scrollHeight;
        }, 70);
      } else {
        requestAnimationFrame(() => { state._suppressScrollTrack = false; });
      }
    }
  }

  function scheduleStreamPaint() {
    if (state.streamRaf) return;
    state.streamRaf = requestAnimationFrame(() => {
      state.streamRaf = 0;
      paintStreamSlot();
    });
  }

  function paintStreamSlot() {
    const slot = $("stream-slot");
    const hasStream = Boolean(state.streamText || state.streamReasoning || state.streamSteps.length);
    $("empty-hero").classList.toggle("hidden", state.messages.length > 0 || hasStream);
    if (!hasStream) {
      if (slot.childNodes.length) slot.replaceChildren();
      return;
    }
    let wrap = slot.firstElementChild;
    if (!wrap) {
      wrap = document.createElement("div");
      wrap.className = "msg assistant";
      wrap.innerHTML = `<details class="reasoning-card hidden" open><summary></summary><div class="reasoning-body"></div></details><details class="process-card hidden" open><summary></summary><div class="stream-steps-body"></div></details><div class="msg-bubble"></div>`;
      slot.appendChild(wrap);
    }
    const rCard = wrap.children[0];
    const det = wrap.children[1];
    const bubble = wrap.children[2];
    if (state.streamReasoning) {
      rCard.classList.remove("hidden");
      rCard.querySelector("summary").innerHTML = `<span class="step-spin"></span>正在深度思考 · ${state.streamReasoning.length} 字`;
      rCard.querySelector(".reasoning-body").textContent = state.streamReasoning;
    } else {
      rCard.classList.add("hidden");
    }
    if (state.streamSteps.length) {
      det.classList.remove("hidden");
      det.querySelector("summary").innerHTML = `<span class="step-spin"></span>正在执行 · ${state.streamSteps.length} 步`;
      det.querySelector(".stream-steps-body").innerHTML = state.streamSteps
        .map((s) => `<div class="step-row ${s.ok ? "ok" : "err"}">${s.pending ? '<span class="step-spin"></span>' : ""}${esc(s.badge)}</div>`).join("");
    } else {
      det.classList.add("hidden");
    }
    bubble.innerHTML = state.streamText
      ? `${renderMd(state.streamText)}<span class="stream-caret"></span>`
      : '思考中…<span class="stream-caret"></span>';
    maybeScrollBottom(false);
  }

  function isErrorContent(txt) {
    const s = String(txt || "");
    const low = s.toLowerCase();
    return (
      s.startsWith("❌") ||
      s.includes("Error:") ||
      s.includes("MISSING_CREDENTIAL") ||
      s.includes("ACCOUNT_SIGN_IN_REQUIRED") ||
      low.includes("401 authentication required") ||
      low.includes("please use /login") ||
      low.includes("please run /login") ||
      low.includes("not logged in") ||
      low.includes("auth_expired") ||
      low.includes("request failed with status code 401") ||
      s.includes("尚未认证") ||
      s.includes("登录已过期") ||
      s.includes("HTTP 401") ||
      s.includes("HTTP 403") ||
      s.includes("at async ")
    );
  }

  function splitMessageReasoning(rawContent, existingReasoning = "") {
    let txt = String(rawContent || "").trim();
    const parts = existingReasoning ? [String(existingReasoning).trim()] : [];
    txt = txt.replace(/<(?:think|thinking|reasoning)>([\s\S]*?)<\/(?:think|thinking|reasoning)>/gi, (_, inner) => {
      if (inner && inner.trim()) parts.push(inner.trim());
      return "";
    }).trim();
    if (/^(?:dsh\s*:\s*)?reasoning\s*:/im.test(txt) || /^(?:Could try|Maybe |Wait,|Let me |No approval|So commands)/i.test(txt)) {
      const paras = txt.split(/\n{2,}/).map((p) => p.trim()).filter(Boolean);
      const rParas = [];
      let keepIdx = 0;
      for (let i = 0; i < paras.length; i++) {
        const p = paras[i];
        const cjk = (p.match(/[\u4e00-\u9fff]/g) || []).length;
        const looksTrace = /^(?:dsh\s*:\s*)?reasoning\s*:/i.test(p) ||
          (/^(?:Could try|Maybe |Wait,|Let me |I(?:'ll| should| need| can)|No approval|So commands|First,|Next,|Checking )/i.test(p) && cjk < 6);
        if (looksTrace) {
          rParas.push(p.replace(/^(?:dsh\s*:\s*)?reasoning\s*:\s*/i, ""));
          keepIdx = i + 1;
        } else {
          break;
        }
      }
      if (rParas.length && keepIdx < paras.length) {
        parts.push(rParas.join("\n\n"));
        txt = paras.slice(keepIdx).join("\n\n");
      } else if (rParas.length && keepIdx === paras.length) {
        parts.push(rParas.join("\n\n"));
        txt = "外部引擎仅输出了过程日志（已折叠至上方「思考与原始日志」），点下方「一键重试」或切回 ELARA Omni 可重新获取中文结论。";
      }
    }
    return { clean: txt || String(rawContent || ""), reasoning: parts.filter(Boolean).join("\n\n").trim() };
  }

  function renderMdCached(m, overrideText = null) {
    const content = overrideText !== null ? overrideText : String(m.content || "");
    const key = `${m.id || ""}:${content.length}:${content.slice(0, 24)}`;
    if (msgHtmlCache.has(key)) return msgHtmlCache.get(key);
    const out = renderMd(content);
    if (msgHtmlCache.size > 260) msgHtmlCache.clear();
    msgHtmlCache.set(key, out);
    return out;
  }

  function setRunningUI(running) {
    $("btn-send").classList.toggle("hidden", running);
    $("btn-stop").classList.toggle("hidden", !running);
  }

  function renderApprovals() {
    const box = $("approval-banner");
    const ap = state.pendingApprovals[0];
    if (!ap) { box.classList.add("hidden"); return; }
    box.classList.remove("hidden");
    $("approval-body").textContent = `[${ap.tool_name}] ${ap.reason}\n${ap.preview || ""}`;
    $("ap-allow").onclick = () => resolveApproval(ap.approval_id, "allow");
    $("ap-allow-all").onclick = () => resolveApproval(ap.approval_id, "allow_all");
    $("ap-deny").onclick = () => resolveApproval(ap.approval_id, "deny");
  }

  async function resolveApproval(approvalId, decision) {
    await api("/api/approvals/resolve", { method: "POST", body: JSON.stringify({ approval_id: approvalId, decision }) });
    state.pendingApprovals = []; renderApprovals();
  }

  function renderCommittedMessages() {
    const list = $("messages-committed");
    const hasAny = state.messages.length > 0 || Boolean(state.streamText || state.streamReasoning || state.streamSteps.length);
    $("empty-hero").classList.toggle("hidden", hasAny);
    const collapse = Boolean(state.boot?.settings?.collapse_process_on_done);
    const PERM_SHORT = { confirm_writes: "写前确认", auto_safe: "安全自动", read_only: "仅只读" };
    let html = "";
    for (let idx = 0; idx < state.messages.length; idx++) {
      const m = state.messages[idx];
      const split = m.role === "assistant" ? splitMessageReasoning(m.content, m.meta?.reasoning || "") : { clean: m.content, reasoning: "" };
      let reasonHtml = "";
      if (m.role === "assistant" && split.reasoning) {
        reasonHtml = `<details class="reasoning-card"><summary>思考过程与原始日志 · ${split.reasoning.length} 字（默认折叠）⌄</summary><div class="reasoning-body">${esc(split.reasoning)}</div></details>`;
      }
      let proc = "";
      if (m.steps && m.steps.length) {
        const allOk = m.steps.every((s) => s.ok !== false);
        const lines = m.steps.map((s) => `<div class="step-row ${s.ok ? "ok" : "err"}">${esc(s.badge)} ${s.ms ? `· ${s.ms}ms` : ""}</div>`).join("");
        proc = `<details class="process-card" ${collapse ? "" : "open"}><summary><span class="p-dot" style="background:${allOk ? "var(--ok)" : "var(--danger)"};"></span>${allOk ? "已完成" : "执行异常"} · ${m.steps.length} 步<span class="p-chev">›</span></summary>${lines}</details>`;
      }
      let bubble = "";
      if (m.role === "user") {
        const atts = Array.isArray(m.meta?.attachments) ? m.meta.attachments : [];
        const attRow = atts.length
          ? `<div class="msg-att-row">${atts.map((a, ai) => {
              const icon = a.kind === "video" ? "🎬" : (a.kind === "audio" ? "🎙" : "📄");
              const sub = a.chars ? ` · ${a.chars >= 1000 ? `${(a.chars / 1000).toFixed(1)}K` : a.chars}字` : "";
              const canHandoff = a.kind === "document" || a.kind === "audio";
              return `<span class="msg-att-badge">${icon} ${esc(a.filename)}${sub}${canHandoff ? ` <button type="button" class="msg-att-handoff" data-att-devhub="${idx}:${ai}" title="提交摘要到 Developer Hub 审批队列">↗ DevHub</button>` : ""}</span>`;
            }).join("")}</div>`
          : "";
        const imgTag = m.meta?.image_count ? `<div class="msg-img-tag">🖼 已附 ${Number(m.meta.image_count)} 张视觉画面</div>` : "";
        const callTag = m.meta?.is_call ? `<div class="msg-img-tag">📞 实时通话语音</div>` : "";
        bubble = `<div class="msg-bubble">${callTag}${attRow}${imgTag}${esc(m.content)}</div>`;
      } else if (isErrorContent(m.content)) {
        const isStepLimit = m.content.includes("轮次上限") || m.content.includes("步数上限");
        const lowMsg = String(m.content || "").toLowerCase();
        const isAuthErr = (
          m.content.includes("尚未认证") ||
          m.content.includes("登录已过期") ||
          m.content.includes("MISSING_CREDENTIAL") ||
          lowMsg.includes("401 authentication required") ||
          lowMsg.includes("please use /login") ||
          lowMsg.includes("please run /login") ||
          lowMsg.includes("not logged in") ||
          lowMsg.includes("auth_expired") ||
          lowMsg.includes("status code 401") ||
          m.content.includes("ACCOUNT_SIGN_IN_REQUIRED")
        );
        const isExpired401 = lowMsg.includes("401") || lowMsg.includes("/login") || lowMsg.includes("auth_expired");
        const headline = isStepLimit
          ? "已达当前执行步数上限"
          : (isExpired401
            ? "当前引擎登录会话已过期（HTTP 401）· 请重新 /login 或改用永久 API Key"
            : (isAuthErr ? "当前引擎尚未完成登录或认证" : "本次执行遇到异常"));
        bubble = `
          <div class="err-recovery-card">
            <div class="err-recovery-head">${headline}</div>
            <div class="err-recovery-detail">${esc(m.content.slice(0, 600))}</div>
            <div class="err-recovery-actions">
              ${isStepLimit ? '<button class="act-pill primary" style="height:28px;font-size:12px;" data-bump-steps="1">⚡ 调高步数并继续</button><button class="act-pill soft" style="height:28px;font-size:12px;" data-open-steps="1">⚙ 调整步数上限</button>' : ""}
              ${isAuthErr ? `<button class="act-pill primary" style="height:28px;font-size:12px;" data-auth-agent="1">去登录 / 配置认证</button>` : ""}
              <button class="act-pill ${isAuthErr || isStepLimit ? "neutral" : "primary"}" style="height:28px;font-size:12px;" data-retry-msg="${idx}">一键重试</button>
              <button class="act-pill soft" style="height:28px;font-size:12px;" data-switch-elara="${idx}">切回 ELARA Omni</button>
              ${isStepLimit ? "" : '<button class="act-pill neutral" style="height:28px;font-size:12px;" data-open-apihub="1">打开 API 中心</button>'}
            </div>
          </div>`;
      } else {
        bubble = `<div class="msg-bubble">${renderMdCached(m, split.clean)}</div>`;
      }
      let provHtml = "";
      if (m.role === "assistant" && m.meta) {
        const pills = [];
        if (m.meta.agent_id) pills.push(m.meta.agent_id);
        if (m.meta.model) pills.push(shortModel(m.meta.model));
        if (m.meta.cost_hint) pills.push(m.meta.cost_hint);
        else if (m.meta.route) pills.push(ROUTE_LABELS[m.meta.route] || m.meta.route);
        if (m.meta.elapsed_ms > 0) pills.push(`${(Number(m.meta.elapsed_ms) / 1000).toFixed(1)}s`);
        if (m.meta.permission_mode) pills.push(`权限：${PERM_SHORT[m.meta.permission_mode] || m.meta.permission_mode}`);
        if (pills.length) {
          provHtml = `<div class="msg-provenance">${pills.map((x) => `<span class="msg-prov-pill">${esc(x)}</span>`).join("")}</div>`;
        }
      }
      const hasScheduleHint = m.role === "assistant" && /(今天|明天|今晚|明晚|后天|周[一二三四五六日天]|\d{1,2}\s*[:：]\s*\d{2}|\d{1,2}\s*点)/.test(String(m.content || ""));
      const memCands = (m.role === "assistant" && Array.isArray(m.meta?.memory_candidates))
        ? m.meta.memory_candidates.filter((c) => c && c.fact && !c._dismissed)
        : [];
      const memHtml = memCands.length
        ? `<div class="mem-cand-stack">${memCands.map((c, ci) => `
            <div class="mem-cand-pill ${c._saved ? "saved" : ""}">
              <span class="mem-cand-txt">✨ ${c.mode === "replace" ? "更新记忆" : "发现新记忆"}：<b>${esc(c.fact)}</b>${c.replaces ? ` <small>（替换：${esc(c.replaces.slice(0, 28))}）</small>` : ""}</span>
              ${c._saved
                ? '<span class="mem-cand-done">✓ 已记住</span>'
                : `<div class="mem-cand-btns">
                     <button type="button" class="mem-cand-btn primary" data-mem-save="${idx}:${ci}">${c.mode === "replace" ? "✓ 替换" : "✓ 记住"}</button>
                     <button type="button" class="mem-cand-btn" data-mem-skip="${idx}:${ci}">忽略</button>
                   </div>`}
            </div>`).join("")}</div>`
        : "";
      const tools = m.role === "assistant"
        ? `<div class="msg-tools">
            <button class="msg-tool-btn" data-copy-msg="${idx}"><svg viewBox="0 0 24 24"><rect x="9" y="9" width="13" height="13" rx="2"/><path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1"/></svg>复制</button>
            <button class="msg-tool-btn" data-retry-msg="${idx}"><svg viewBox="0 0 24 24"><path d="M21 12a9 9 0 1 1-2.64-6.36L21 8"/><path d="M21 3v5h-5"/></svg>重试</button>
            <button class="msg-tool-btn" data-speak-msg="${idx}"><svg viewBox="0 0 24 24"><polygon points="11 5 6 9 2 9 2 15 6 15 11 19 11 5"/><path d="M15.54 8.46a5 5 0 0 1 0 7.07"/></svg>朗读</button>
            ${hasScheduleHint ? `<button class="msg-tool-btn" data-to-plan="${idx}"><svg viewBox="0 0 24 24"><rect x="3" y="4" width="18" height="18" rx="2"/><path d="M16 2v4M8 2v4M3 10h18"/></svg>存为规划</button>` : ""}
            <button class="msg-tool-btn" data-evo-skill="${idx}"><svg viewBox="0 0 24 24"><path d="M12 2l2.4 7.2L22 12l-7.6 2.8L12 22l-2.4-7.2L2 12l7.6-2.8z"/></svg>进化技能</button>
            <button class="msg-tool-btn" data-evo-reflect="${idx}"><svg viewBox="0 0 24 24"><path d="M12 20h9"/><path d="M16.5 3.5a2.121 2.121 0 0 1 3 3L7 19l-4 1 1-4L16.5 3.5z"/></svg>纠偏</button>
          </div>`
        : "";
      html += `<div class="msg ${m.role}">${reasonHtml}${proc}${bubble}${provHtml}${memHtml}${tools}</div>`;
    }
    list.innerHTML = html;
    enhanceCodeBlocks(list);

    list.querySelectorAll("[data-copy-msg]").forEach((b) => {
      b.onclick = async () => {
        await navigator.clipboard.writeText(state.messages[Number(b.dataset.copyMsg)]?.content || "");
        toast("已复制到剪贴板", "ok");
      };
    });
    list.querySelectorAll("[data-att-devhub]").forEach((b) => {
      b.onclick = () => {
        const [mi, ai] = String(b.dataset.attDevHub || b.dataset.attDevhub || "").split(":").map(Number);
        const att = state.messages[mi]?.meta?.attachments?.[ai];
        if (!att) return;
        sendToDevHubApproval({
          kind: "knowledge_topic",
          title: `附件资料 · ${att.filename}`,
          content: `附件来源：${att.filename}（${att.kind}）\n\n摘要预览：\n${att.preview || state.messages[mi]?.content || ""}`,
          source_ref: `elara-upload:${att.filename}`,
          diff_summary: "从对话附件一键交接至 Developer Hub 知识与审批队列",
        });
      };
    });
    list.querySelectorAll("[data-retry-msg]").forEach((b) => {
      b.onclick = () => {
        const i = Number(b.dataset.retryMsg);
        const goal = state.messages[i]?.meta?.goal || state.messages[Math.max(0, i - 1)]?.content || "";
        if (goal) sendPrompt(goal);
      };
    });
    list.querySelectorAll("[data-switch-elara]").forEach((b) => {
      b.onclick = () => {
        state.selectedAgentId = "elara";
        updateEngineBadges();
        toast("已切换回 ELARA Omni，可直接重试", "ok");
      };
    });
    list.querySelectorAll("[data-open-apihub]").forEach((b) => { b.onclick = () => setView("apihub"); });
    list.querySelectorAll("[data-open-steps]").forEach((b) => { b.onclick = () => openModelSheet(); });
    list.querySelectorAll("[data-bump-steps]").forEach((b) => {
      b.onclick = async () => {
        const cur = Number(state.boot?.settings?.max_tool_steps || 24);
        const nxt = Math.min(200, Math.max(cur + 24, 48));
        await saveSetting({ max_tool_steps: nxt });
        toast(`已将单次最大执行步数调高至 ${nxt} 步，正在继续执行…`, "ok");
        sendPrompt("请接着刚才的进度继续完成剩余步骤，不要重复已完成的操作。");
      };
    });
    list.querySelectorAll("[data-auth-agent]").forEach((b) => {
      b.onclick = () => {
        const ag = (state.boot?.agents || []).find((x) => x.id === state.selectedAgentId);
        if (ag) openAgentAuthSheet(ag);
        else setView("apihub");
      };
    });
    list.querySelectorAll("[data-speak-msg]").forEach((b) => {
      b.onclick = () => getSkydive()?.speakText?.(state.messages[Number(b.dataset.speakMsg)]?.content || "");
    });
    list.querySelectorAll("[data-to-plan]").forEach((b) => {
      b.onclick = () => {
        const m = state.messages[Number(b.dataset.toPlan)];
        const snippet = String(m?.content || "").split(/\r?\n/).find((ln) => /(今天|明天|今晚|明晚|\d{1,2}[:：]\d{2})/.test(ln)) || String(m?.content || "");
        getCompanionPlanner()?.quickAddFromText?.(snippet);
      };
    });
    list.querySelectorAll("[data-mem-save]").forEach((b) => {
      b.onclick = async () => {
        const [mi, ci] = String(b.dataset.memSave || "").split(":").map(Number);
        const cand = state.messages[mi]?.meta?.memory_candidates?.[ci];
        if (!cand) return;
        const r = await api("/api/evolution/memory-apply", {
          method: "POST",
          body: JSON.stringify({ fact: cand.fact, mode: cand.mode, replaces: cand.replaces || "" }),
        });
        if (r?.ok) {
          cand._saved = true;
          if (state.boot) {
            state.boot.memory = r.memory;
            if (r.evolution) {
              state.boot.evolution = r.evolution;
              $("evo-badge").textContent = `Lv.${r.evolution.level} ${r.evolution.rank} · ${r.evolution.xp} XP`;
            }
          }
          window.__elaraPlaySound?.("check");
          renderCommittedMessages();
          toast(cand.mode === "replace" ? "已更新长期记忆（+15 XP）" : "已存入长期记忆（+15 XP）", "ok");
        }
      };
    });
    list.querySelectorAll("[data-mem-skip]").forEach((b) => {
      b.onclick = () => {
        const [mi, ci] = String(b.dataset.memSkip || "").split(":").map(Number);
        const cand = state.messages[mi]?.meta?.memory_candidates?.[ci];
        if (cand) { cand._dismissed = true; renderCommittedMessages(); }
      };
    });
    list.querySelectorAll("[data-evo-skill]").forEach((b) => {
      b.onclick = async () => {
        const m = state.messages[Number(b.dataset.evoSkill)];
        const goal = m?.meta?.goal || state.messages[Math.max(0, Number(b.dataset.evoSkill) - 1)]?.content || "";
        const name = await openDialog({ title: "进化为永久技能", body: "为这条可复用技能起个简短名称：", input: true, defaultValue: goal.slice(0, 20), confirmText: "保存技能" });
        if (!name) return;
        const r = await api("/api/evolution/crystallize", { method: "POST", body: JSON.stringify({ name, goal, steps: m?.steps || [] }) });
        state.boot.skills = r.skills; state.boot.evolution = r.evolution;
        $("evo-badge").textContent = `Lv.${r.evolution.level} ${r.evolution.rank} · ${r.evolution.xp} XP`;
        toast(`已沉淀永久技能「${r.skill.name}」（+45 XP）`, "ok");
      };
    });
    list.querySelectorAll("[data-evo-reflect]").forEach((b) => {
      b.onclick = async () => {
        const m = state.messages[Number(b.dataset.evoReflect)];
        const goal = m?.meta?.goal || state.messages[Math.max(0, Number(b.dataset.evoReflect) - 1)]?.content || "";
        const fb = await openDialog({ title: "纠偏并记住经验", body: "告诉艾拉拉下次应怎么做（永久写入避坑经验）：", input: true, placeholder: "例如：优先用 winget 静默安装到 D:\\software", confirmText: "记住经验" });
        if (!fb) return;
        const r = await api("/api/evolution/reflect", { method: "POST", body: JSON.stringify({ goal, feedback: fb }) });
        state.boot.lessons = r.lessons; state.boot.evolution = r.evolution;
        $("evo-badge").textContent = `Lv.${r.evolution.level} ${r.evolution.rank} · ${r.evolution.xp} XP`;
        toast("已记住这条避坑经验（+15 XP）", "ok");
      };
    });
    maybeScrollBottom(true);
  }

  function connectStream(convId) {
    if (state.sseReconnectTimer) { clearTimeout(state.sseReconnectTimer); state.sseReconnectTimer = null; }
    if (state.sse) { state.sse.close(); state.sse = null; }
    const tok = state.token ? `&token=${encodeURIComponent(state.token)}` : "";
    const es = new EventSource(`/api/stream?conv_id=${encodeURIComponent(convId)}${tok}`);
    es.onopen = () => {
      state.sseRetryMs = 1500;
      if (state.boot) {
        $("host-sub").innerHTML = `<span class="live-dot"></span><span class="host-sub-txt">${window.__ELARA_STANDALONE__ ? "独立运行中" : "运行中"}</span>`;
      }
    };
    es.onerror = () => {
      es.close();
      if (state.sse === es) state.sse = null;
      $("host-sub").innerHTML = '<span class="live-dot warn"></span> 重连中…';
      const wait = state.sseRetryMs;
      state.sseRetryMs = Math.min(10000, Math.round(state.sseRetryMs * 1.6));
      state.sseReconnectTimer = setTimeout(() => {
        if (state.activeConvId === convId) {
          selectConversation(convId, true).catch(() => connectStream(convId));
        }
      }, wait);
    };
    es.onmessage = (e) => {
      const ev = JSON.parse(e.data);
      const sky = getSkydive();
      if (ev.type === "emergency_stop") {
        sky?.stopTtsAudio?.(); setRunningUI(false);
        $("sky-voice-status").textContent = `已触发急停：${ev.reason || ""}`;
        toast("已紧急中止全部桌面操作", "err");
        return;
      }
      if (ev.conv_id !== state.activeConvId) return;
      if (ev.type === "status") {
        setRunningUI(ev.status === "running" || ev.status === "pending_approval");
        refreshConversations();
      } else if (ev.type === "step_start") {
        state.streamSteps.push({ badge: ev.badge, ok: true, pending: true });
        scheduleStreamPaint();
      } else if (ev.type === "step_done") {
        if (state.streamSteps.length && state.streamSteps[state.streamSteps.length - 1].pending) {
          state.streamSteps[state.streamSteps.length - 1] = ev.step;
        } else state.streamSteps.push(ev.step);
        scheduleStreamPaint();
      } else if (ev.type === "reasoning_delta") {
        state.streamReasoning += ev.delta || "";
        scheduleStreamPaint();
      } else if (ev.type === "text_delta") {
        state.streamText += ev.delta || "";
        scheduleStreamPaint();
        if (state.view === "skydive" && $("chk-sky-tts").checked) {
          sky?.flushSkydiveStreamTts?.(false);
        }
      } else if (ev.type === "approval_needed") {
        state.pendingApprovals = [ev]; renderApprovals();
      } else if (ev.type === "approval_resolved") {
        state.pendingApprovals = []; renderApprovals();
      } else if (ev.type === "plans_updated") {
        if (state.boot && Array.isArray(ev.plans)) {
          state.boot.plans = ev.plans;
          const cp = getCompanionPlanner();
          cp?.syncWidget?.();
          if (state.view === "companion") cp?.show?.();
          if (state.view === "home") getStation()?.stats?.();
        }
      } else if (ev.type === "done" || ev.type === "error") {
        const doneMsg = ev.message;
        if (state.view === "skydive" && $("chk-sky-tts").checked) {
          sky?.flushSkydiveStreamTts?.(true);
        }
        state.streamText = ""; state.streamReasoning = ""; state.streamSteps = [];
        state.ttsSpokenCursor = 0;
        paintStreamSlot();
        setRunningUI(false);
        if (doneMsg && doneMsg.content && state.view === "skydive") {
          const rb = $("sky-reply-box");
          rb.classList.remove("hidden"); rb.innerHTML = renderMd(doneMsg.content);
        }
        const cs = getCallStage();
        if (doneMsg && doneMsg.content && cs?.isActive?.()) {
          cs.onAssistantReply(doneMsg.content);
        } else if (doneMsg && doneMsg.content && state.voiceHandsFree) {
          sky?.onAssistantReplyForVoice?.(doneMsg.content);
        }
        selectConversation(state.activeConvId, false);
        refreshConversations();
      }
    };
    state.sse = es;
  }

  async function selectConversation(convId, reconnect = true) {
    state.activeConvId = convId;
    state.streamText = ""; state.streamSteps = [];
    paintStreamSlot();
    const cached = convMsgsCache.get(convId);
    if (cached) {
      state.activeConv = cached.conversation || state.activeConv;
      state.messages = cached.messages || [];
      renderCommittedMessages();
    }
    const data = await api(`/api/conversations/${convId}/messages`);
    if (state.activeConvId !== convId) return;
    convMsgsCache.set(convId, data);
    state.activeConv = data.conversation || null;
    if ($("st-title")) $("st-title").textContent = (state.activeConv?.title || "新对话").slice(0, 48);
    state.messages = data.messages || [];
    state.artifacts = data.artifacts || [];
    state.pendingApprovals = data.pending_approvals || [];
    state.telemetry = data.telemetry || null;
    if (data.conversation) {
      const aObj = (state.boot?.agents || []).find((x) => x.id === data.conversation.agent_id && isHealthy(x));
      state.selectedAgentId = aObj ? aObj.id : "elara";
      setRunningUI(data.conversation.status === "running" || data.conversation.status === "pending_approval");
    }
    state.pinnedToBottom = true;
    renderConversations();
    getBotsHub()?.renderSidebarBots?.();
    renderCommittedMessages();
    renderApprovals();
    renderInspectorSession();
    if (reconnect) requestAnimationFrame(() => { if (state.activeConvId === convId) connectStream(convId); });
  }

  function renderPendingImages() {
    const box = $("composer-attachments");
    if (!box) return;
    if (!state.pendingImages.length && !state.pendingAttachments.length) {
      box.classList.add("hidden");
      box.innerHTML = "";
      return;
    }
    box.classList.remove("hidden");
    const imgHtml = state.pendingImages.map((img, i) => `
      <div class="att-chip">
        <img src="${img.previewUrl}" alt="视觉画面" />
        <button type="button" class="att-rm" data-rm-img="${i}" title="移除">×</button>
      </div>`).join("");
    const attHtml = state.pendingAttachments.map((a, i) => {
      const cls = a.kind === "video" ? "video" : (a.kind === "audio" ? "audio" : "doc");
      const svg = a.kind === "video"
        ? '<svg viewBox="0 0 24 24"><polygon points="23 7 16 12 23 17 23 7"/><rect x="1" y="5" width="15" height="14" rx="2"/></svg>'
        : (a.kind === "audio"
          ? '<svg viewBox="0 0 24 24"><path d="M12 1a3 3 0 0 0-3 3v8a3 3 0 0 0 6 0V4a3 3 0 0 0-3-3z"/><path d="M19 10v2a7 7 0 0 1-14 0v-2"/></svg>'
          : '<svg viewBox="0 0 24 24"><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><polyline points="14 2 14 8 20 8"/></svg>');
      const sub = a.kind === "video"
        ? `已提取 ${a.frames || 0} 个视频关键帧`
        : (a.kind === "audio"
          ? (a.chars ? `已转写 ${a.chars} 字` : "语音已就绪")
          : (a.chars ? `已解析 ${a.chars >= 1000 ? `${(a.chars / 1000).toFixed(1)}K` : a.chars} 字` : "文件已就绪"));
      return `
        <div class="att-file-chip ${cls}" title="${esc(a.preview || a.filename)}">
          <span class="att-ico">${svg}</span>
          <div class="att-file-meta">
            <div class="att-file-name">${esc(a.filename)}</div>
            <div class="att-file-sub">${esc(sub)}</div>
          </div>
          <button type="button" class="att-rm" data-rm-att="${i}" title="移除">×</button>
        </div>`;
    }).join("");
    box.innerHTML = imgHtml + attHtml;
    box.querySelectorAll("[data-rm-img]").forEach((b) => {
      b.onclick = () => { state.pendingImages.splice(Number(b.dataset.rmImg), 1); renderPendingImages(); };
    });
    box.querySelectorAll("[data-rm-att]").forEach((b) => {
      b.onclick = () => { state.pendingAttachments.splice(Number(b.dataset.rmAtt), 1); renderPendingImages(); };
    });
  }

  function extractVideoKeyframes(file) {
    return new Promise((resolve) => {
      const url = URL.createObjectURL(file);
      const vid = document.createElement("video");
      vid.muted = true; vid.playsInline = true; vid.preload = "auto"; vid.src = url;
      const frames = [];
      const cleanup = () => { URL.revokeObjectURL(url); resolve(frames); };
      const timer = setTimeout(cleanup, 12000);
      vid.onerror = () => { clearTimeout(timer); cleanup(); };
      vid.onloadedmetadata = async () => {
        const dur = Number.isFinite(vid.duration) && vid.duration > 0.2 ? vid.duration : 1;
        const points = dur < 2 ? [0.2] : [dur * 0.15, dur * 0.5, dur * 0.82];
        const maxD = 960;
        let w = vid.videoWidth || 640, h = vid.videoHeight || 360;
        if (w > maxD || h > maxD) {
          const sc = maxD / Math.max(w, h);
          w = Math.max(1, Math.round(w * sc)); h = Math.max(1, Math.round(h * sc));
        }
        const cv = document.createElement("canvas");
        cv.width = w; cv.height = h;
        const ctx = cv.getContext("2d");
        for (const t of points) {
          await new Promise((rSeek) => {
            const onSeek = () => {
              vid.removeEventListener("seeked", onSeek);
              try {
                ctx.drawImage(vid, 0, 0, w, h);
                const dataUrl = cv.toDataURL("image/jpeg", 0.78);
                const b64 = dataUrl.split(",")[1] || "";
                if (b64) frames.push({ b64, previewUrl: dataUrl });
              } catch {}
              rSeek();
            };
            vid.addEventListener("seeked", onSeek, { once: true });
            try { vid.currentTime = Math.min(dur - 0.05, Math.max(0, t)); } catch { rSeek(); }
          });
        }
        clearTimeout(timer); cleanup();
      };
    });
  }

  function fileToBase64(file) {
    return new Promise((resolve, reject) => {
      const reader = new FileReader();
      reader.onerror = () => reject(new Error("读取文件失败"));
      reader.onload = () => {
        const s = String(reader.result || "");
        resolve(s.includes(",") ? s.split(",", 2)[1] : s);
      };
      reader.readAsDataURL(file);
    });
  }

  function compressImageFile(file) {
    return new Promise((resolve) => {
      const reader = new FileReader();
      reader.onerror = () => resolve(null);
      reader.onload = () => {
        const img = new Image();
        img.onerror = () => resolve(null);
        img.onload = () => {
          const maxDim = 1280;
          let w = img.naturalWidth || img.width, h = img.naturalHeight || img.height;
          if (w > maxDim || h > maxDim) {
            const sc = maxDim / Math.max(w, h);
            w = Math.max(1, Math.round(w * sc)); h = Math.max(1, Math.round(h * sc));
          }
          const cv = document.createElement("canvas");
          cv.width = w; cv.height = h;
          cv.getContext("2d").drawImage(img, 0, 0, w, h);
          const dataUrl = cv.toDataURL("image/jpeg", 0.82);
          const b64 = dataUrl.split(",")[1] || "";
          resolve(b64 ? { b64, previewUrl: dataUrl } : null);
        };
        img.src = String(reader.result || "");
      };
      reader.readAsDataURL(file);
    });
  }

  async function addUniversalFiles(fileList) {
    const files = Array.from(fileList || []).filter(Boolean);
    for (const f of files) {
      const mime = String(f.type || "").toLowerCase();
      const low = String(f.name || "").toLowerCase();
      const isImg = mime.startsWith("image/") || /\.(png|jpe?g|webp|gif|bmp)$/.test(low);
      const isVid = mime.startsWith("video/") || /\.(mp4|mov|mkv|avi|m4v|webm)$/.test(low);
      if (isImg) {
        if (state.pendingImages.length >= 4) { toast("单次最多附带 4 张图片/视频帧", "info"); continue; }
        const item = await compressImageFile(f);
        if (item) state.pendingImages.push(item);
        renderPendingImages();
      } else if (isVid) {
        toast(`正在提取视频关键帧：${f.name}…`);
        const frames = await extractVideoKeyframes(f);
        const room = Math.max(0, 4 - state.pendingImages.length);
        const added = frames.slice(0, room);
        state.pendingImages.push(...added);
        state.pendingAttachments.push({
          id: `vid_${Date.now()}`, filename: f.name, kind: "video", frames: added.length,
          text: `用户上传了视频文件「${f.name}」（${(f.size / 1048576).toFixed(1)} MB），已自动抽取 ${added.length} 张按时间分布的关键画面帧附在本次消息中，请结合这些画面连续分析视频内容。`,
          preview: `视频关键帧 × ${added.length}`, chars: 0,
        });
        renderPendingImages();
        toast(added.length ? `已提取 ${added.length} 帧视频画面` : "视频关键帧提取失败，可尝试 MP4 格式", added.length ? "ok" : "err");
      } else {
        if (state.pendingAttachments.length >= 6) { toast("单次最多附带 6 个文档/音频文件", "info"); continue; }
        if (f.size > 32 * 1024 * 1024) { toast(`${f.name} 超过 32 MB 限制`, "err"); continue; }
        try {
          toast(`正在解析附件：${f.name}…`);
          const b64 = await fileToBase64(f);
          const r = await api("/api/attachments/ingest", {
            method: "POST",
            body: JSON.stringify({ filename: f.name, mime: f.type || "", content_b64: b64 }),
          });
          if (!r || !r.ok) throw new Error(r?.error || "解析失败");
          state.pendingAttachments.push(r);
          renderPendingImages();
          toast(`已解析「${r.filename}」(${r.chars || 0} 字)`, "ok");
        } catch (err) {
          toast(`解析 ${f.name} 失败：${err?.message || err}`, "err");
        }
      }
    }
  }

  $("btn-chat-attach")?.addEventListener("click", () => $("chat-img-file")?.click());
  $("chat-img-file")?.addEventListener("change", async (e) => {
    await addUniversalFiles(e.target.files);
    e.target.value = "";
  });
  $("composer-input")?.addEventListener("paste", (e) => {
    const items = Array.from(e.clipboardData?.items || []);
    const files = items.filter((it) => it.kind === "file").map((it) => it.getAsFile()).filter(Boolean);
    if (files.length) addUniversalFiles(files);
  });
  const compCard = $("composer-card");
  if (compCard) {
    compCard.addEventListener("dragover", (e) => { e.preventDefault(); compCard.classList.add("drag-over"); });
    compCard.addEventListener("dragleave", () => compCard.classList.remove("drag-over"));
    compCard.addEventListener("drop", (e) => {
      e.preventDefault(); compCard.classList.remove("drag-over");
      if (e.dataTransfer?.files?.length) addUniversalFiles(e.dataTransfer.files);
    });
  }

  async function sendPrompt(text, opts = {}) {
    const inp = $("composer-input");
    const extraImgs = Array.isArray(opts.extraImages) ? opts.extraImages : [];
    const rawImages = [...state.pendingImages.map((x) => x.b64), ...extraImgs].slice(0, 4);
    const rawAttachments = state.pendingAttachments.slice(0, 6);
    const content = (text || inp.value).trim() || (
      rawAttachments.length
        ? "请阅读并分析我上传的文件/音视频内容，提炼核心要点。"
        : (rawImages.length ? "请查看并分析我发送的图片/视频画面。" : "")
    );
    if (!content && !rawImages.length && !rawAttachments.length) return;
    if (!opts.isCall) { inp.value = ""; inp.style.height = "auto"; }
    state.pendingImages = [];
    state.pendingAttachments = [];
    renderPendingImages();
    if (!state.activeConvId) {
      const created = await api("/api/conversations", {
        method: "POST", body: JSON.stringify({ title: content.slice(0, 28), agent_id: state.selectedAgentId }),
      });
      await selectConversation(created.conversation.id);
    }
    state.pinnedToBottom = true;
    state.streamText = ""; state.streamReasoning = ""; state.streamSteps = [];
    state.ttsSpokenCursor = 0;
    const optimisticMeta = {};
    if (rawImages.length) optimisticMeta.image_count = rawImages.length;
    if (rawAttachments.length) optimisticMeta.attachments = rawAttachments;
    if (opts.isCall) optimisticMeta.is_call = true;
    state.messages.push({ role: "user", content, steps: [], meta: optimisticMeta });
    renderCommittedMessages();
    paintStreamSlot();
    setRunningUI(true);
    if (opts.showInSkydive) {
      const rb = $("sky-reply-box");
      rb.classList.remove("hidden"); rb.textContent = "正在看屏思考与执行…";
    }
    const sent = await api(`/api/conversations/${state.activeConvId}/send`, {
      method: "POST",
      body: JSON.stringify({
        content, agent_id: state.selectedAgentId, channel_id: state.selectedChannelId,
        attach_screen: Boolean(opts.attachScreen || state.attachScreen),
        images: rawImages, attachments: rawAttachments, is_call: Boolean(opts.isCall),
      }),
    });
    if (sent.error) {
      if (!opts.isCall && !inp.value) inp.value = content;
      toast(sent.error);
      await selectConversation(state.activeConvId, false);
    }
    refreshConversations();
  }

  return {
    maybeScrollBottom, scheduleStreamPaint, paintStreamSlot, isErrorContent,
    splitMessageReasoning, renderMdCached, renderCommittedMessages, connectStream,
    setRunningUI, selectConversation, renderApprovals, resolveApproval,
    renderPendingImages, addUniversalFiles, sendPrompt,
  };
};
