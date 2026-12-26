// Modular UI Primitives: Sonner Toast, Frosted Dialog, Markdown Pipeline & Zero-Shift Popover Menus.
window.createUiPopovers = function ({ $, esc }) {
  function toast(msg, kind = "info") {
    const stack = $("toast-stack");
    if (!stack) return;
    const el = document.createElement("div");
    el.className = `toast-item ${kind === "ok" ? "ok" : kind === "err" ? "err" : ""}`;
    el.textContent = String(msg || "");
    stack.appendChild(el);
    setTimeout(() => {
      el.classList.add("out");
      setTimeout(() => el.remove(), 200);
    }, 2400);
  }

  function openDialog({
    title = "提示",
    body = "",
    input = false,
    defaultValue = "",
    placeholder = "",
    confirmText = "确定",
    danger = false,
  } = {}) {
    return new Promise((resolve) => {
      const wrap = $("app-dialog");
      const inp = $("dlg-input");
      const okBtn = $("dlg-ok");
      $("dlg-title").textContent = title;
      $("dlg-body").textContent = body;
      $("dlg-body").classList.toggle("hidden", !body);
      inp.classList.toggle("hidden", !input);
      inp.value = defaultValue || "";
      inp.placeholder = placeholder || "";
      okBtn.textContent = confirmText;
      okBtn.className = `act-pill ${danger ? "danger" : "primary"}`;
      wrap.classList.remove("hidden");
      if (input) setTimeout(() => { inp.focus(); inp.select(); }, 60);

      const finish = (val) => {
        wrap.classList.add("hidden");
        okBtn.onclick = $("dlg-cancel").onclick = wrap.onclick = inp.onkeydown = null;
        resolve(val);
      };
      okBtn.onclick = () => finish(input ? inp.value.trim() : true);
      $("dlg-cancel").onclick = () => finish(input ? null : false);
      wrap.onclick = (e) => { if (e.target === wrap) finish(input ? null : false); };
      inp.onkeydown = (e) => {
        if (e.key === "Enter") { e.preventDefault(); finish(inp.value.trim()); }
        if (e.key === "Escape") finish(null);
      };
    });
  }

  if (window.marked) {
    window.marked.setOptions({ gfm: true, breaks: true });
  }

  function renderMd(raw) {
    const text = String(raw || "");
    if (!text) return "";
    if (window.marked) {
      const dirty = window.marked.parse(text);
      return window.DOMPurify
        ? window.DOMPurify.sanitize(dirty, { USE_PROFILES: { html: true } })
        : dirty;
    }
    return `<p>${esc(text).replace(/\n/g, "<br>")}</p>`;
  }

  function enhanceCodeBlocks(root) {
    if (!root) return;
    root.querySelectorAll("pre").forEach((pre) => {
      if (pre.parentElement?.classList.contains("code-block-wrap")) return;
      const code = pre.querySelector("code");
      let lang = "code";
      if (code) {
        const m = (code.className || "").match(/language-([\w-]+)/);
        if (m) lang = m[1];
        if (window.hljs && !code.dataset.highlighted) {
          try { window.hljs.highlightElement(code); } catch {}
        }
      }
      const wrap = document.createElement("div");
      wrap.className = "code-block-wrap";
      const head = document.createElement("div");
      head.className = "code-block-head";
      head.innerHTML = `<span>${esc(lang)}</span><button class="code-copy-btn">复制</button>`;
      head.querySelector(".code-copy-btn").onclick = async (ev) => {
        await navigator.clipboard.writeText(code ? code.textContent : pre.textContent);
        ev.target.textContent = "已复制";
        setTimeout(() => { ev.target.textContent = "复制"; }, 1200);
      };
      pre.parentNode.insertBefore(wrap, pre);
      wrap.appendChild(head);
      wrap.appendChild(pre);
    });
  }

  let activePopoverAnchor = null;

  function closePopover() {
    const pop = $("elara-popover");
    if (pop) pop.classList.add("hidden");
    activePopoverAnchor = null;
  }

  function openPopoverMenu(anchorEl, items, currentVal, onSelect) {
    const pop = $("elara-popover");
    if (!pop || !anchorEl) return;
    if (!pop.classList.contains("hidden") && activePopoverAnchor === anchorEl) {
      closePopover();
      return;
    }
    activePopoverAnchor = anchorEl;
    pop.innerHTML = "";
    for (const it of items) {
      const btn = document.createElement("button");
      btn.type = "button";
      const active = String(it.value) === String(currentVal);
      btn.className = "popover-item" + (active ? " active" : "");
      btn.innerHTML = `
        <div style="min-width:0;flex:1;">
          <div class="popover-item-title">${esc(it.label)}</div>
          ${it.sub ? `<div class="popover-item-sub">${esc(it.sub)}</div>` : ""}
        </div>
        ${active ? '<svg class="popover-check" viewBox="0 0 24 24"><polyline points="20 6 9 17 4 12"/></svg>' : ""}
      `;
      btn.onclick = (ev) => {
        ev.stopPropagation();
        closePopover();
        onSelect(it.value, it.label);
      };
      pop.appendChild(btn);
    }
    // Use untransformed offsetWidth/offsetHeight so repeated clicks NEVER shift!
    pop.style.animation = "none";
    pop.style.visibility = "hidden";
    pop.classList.remove("hidden");
    const ar = anchorEl.getBoundingClientRect();
    const pw = pop.offsetWidth || 224;
    const ph = pop.offsetHeight || 160;
    const left = Math.min(window.innerWidth - pw - 12, Math.max(12, ar.right - pw));
    let top = ar.bottom + 6;
    if (top + ph > window.innerHeight - 12) {
      top = Math.max(12, ar.top - ph - 6);
    }
    pop.style.left = `${Math.round(left)}px`;
    pop.style.top = `${Math.round(top)}px`;
    pop.style.visibility = "";
    void pop.offsetWidth;
    pop.style.animation = "";
  }

  function syncSelectLabel(sel, btn) {
    const opt = sel.options[sel.selectedIndex] || sel.options[0];
    const lbl = opt ? opt.textContent : "选择";
    btn.innerHTML = `<span style="overflow:hidden;text-overflow:ellipsis;">${esc(lbl)}</span><svg viewBox="0 0 24 24"><path d="m6 9 6 6 6-6"/></svg>`;
  }

  function enhanceSelects(root = document) {
    root.querySelectorAll("select.clean-select, select.clean-input").forEach((sel) => {
      let btn = sel.nextElementSibling;
      if (!btn || !btn.classList.contains("select-pill-btn")) {
        btn = document.createElement("button");
        btn.type = "button";
        btn.className = "select-pill-btn" + (sel.classList.contains("clean-input") ? " full" : "");
        sel.classList.add("native-select-hidden");
        sel.parentNode.insertBefore(btn, sel.nextSibling);
        btn.onclick = (ev) => {
          ev.stopPropagation();
          const opts = Array.from(sel.options).map((o) => ({
            value: o.value, label: o.textContent, sub: o.dataset.sub || "",
          }));
          openPopoverMenu(btn, opts, sel.value, (val) => {
            sel.value = val;
            syncSelectLabel(sel, btn);
            sel.dispatchEvent(new Event("change", { bubbles: true }));
          });
        };
      }
      syncSelectLabel(sel, btn);
    });
  }

  document.addEventListener("click", (e) => {
    const pop = $("elara-popover");
    if (pop && !pop.classList.contains("hidden") && !pop.contains(e.target)) closePopover();
  });
  window.addEventListener("resize", closePopover, { passive: true });
  document.addEventListener("scroll", (e) => {
    const pop = $("elara-popover");
    if (pop && !pop.classList.contains("hidden") && e.target !== pop) closePopover();
  }, { passive: true, capture: true });

  return { toast, openDialog, renderMd, enhanceCodeBlocks, closePopover, openPopoverMenu, enhanceSelects };
};
