// ELARA Omni Extensible Frontend Module Registry (Hot-Pluggable Full-Stack Views + Toggle UI).
// Allows built-in and future drop-in `/api/modules` plugins to self-register views,
// navigation entries, CSS/JS assets, show/pause hooks, and live enable/disable controls.
window.ElaraModules = (() => {
  const registry = new Map();
  const dynamicLoaded = new Set();
  let latestManifest = [];

  function register(viewId, controller) {
    if (!viewId || !controller) return;
    registry.set(String(viewId), controller);
  }

  function get(viewId) {
    return registry.get(String(viewId)) || null;
  }

  function list() {
    return latestManifest.slice();
  }

  function allViewIds() {
    return Array.from(document.querySelectorAll("main .view-pane[id^='view-']"))
      .map((el) => el.id.replace(/^view-/, ""));
  }

  function onViewChange(activeView) {
    for (const [vid, ctrl] of registry.entries()) {
      if (vid === activeView) {
        try { ctrl.show?.(); } catch (_) {}
      } else {
        try { ctrl.pause?.(); } catch (_) {}
      }
    }
  }

  function applyModuleStates(modules, { setView, currentView } = {}) {
    if (Array.isArray(modules)) latestManifest = modules.slice();
    for (const mod of latestManifest) {
      const vid = String(mod.view_id || mod.id || "").trim();
      if (!vid) continue;
      const active = mod.active !== false;
      document.querySelectorAll(`.sb-nav-btn[data-nav="${vid}"]`).forEach((btn) => {
        btn.classList.toggle("hidden", !active);
      });
      if (vid === "pilot") {
        document.getElementById("btn-sky-open-pilot")?.classList.toggle("hidden", !active);
        document.getElementById("btn-feat-open-pilot")?.classList.toggle("hidden", !active);
      }
      if (!active) {
        try { registry.get(vid)?.pause?.(); } catch (_) {}
        if (currentView && currentView === vid && typeof setView === "function") {
          setView("home");
        }
      }
    }
  }

  function loadScriptOnce(src) {
    if (dynamicLoaded.has(src)) return Promise.resolve();
    dynamicLoaded.add(src);
    return new Promise((resolve) => {
      const el = document.createElement("script");
      el.src = src;
      el.onload = () => resolve();
      el.onerror = () => resolve();
      document.body.appendChild(el);
    });
  }

  function loadStyleOnce(href) {
    if (dynamicLoaded.has(href)) return;
    dynamicLoaded.add(href);
    const link = document.createElement("link");
    link.rel = "stylesheet";
    link.href = href;
    document.head.appendChild(link);
  }

  async function bootDynamicModules({ api, $, esc, toast, setView }) {
    let data = null;
    try {
      data = await api("/api/modules");
    } catch (_) {
      return [];
    }
    const items = Array.isArray(data?.modules) ? data.modules : [];
    const main = document.querySelector("main.main-pane") || document.querySelector("main");
    const moreBox = $("sb-nav-more");
    for (const mod of items) {
      const vid = String(mod.view_id || mod.id || "").trim();
      if (!vid || mod.builtin_html) continue;

      for (const cssUrl of mod.web_styles || []) loadStyleOnce(cssUrl);

      if (main && !$(`view-${vid}`)) {
        const sec = document.createElement("section");
        sec.id = `view-${vid}`;
        sec.className = "view-pane hidden";
        sec.innerHTML = `<div class="scroll-view"><div class="page-wrap" id="mod-root-${esc(vid)}"></div></div>`;
        main.appendChild(sec);
      }

      if (moreBox && mod.nav_group !== "hidden" && !moreBox.querySelector(`[data-nav="${vid}"]`)) {
        const btn = document.createElement("button");
        btn.className = "sb-nav-btn";
        btn.dataset.nav = vid;
        btn.innerHTML = `${mod.icon_svg || '<svg viewBox="0 0 24 24"><rect x="3" y="3" width="18" height="18" rx="3"/><path d="M12 8v8M8 12h8"/></svg>'}<span>${esc(mod.nav_label || mod.name)}</span>`;
        btn.onclick = () => setView(vid);
        moreBox.appendChild(btn);
      }

      for (const jsUrl of mod.web_scripts || []) {
        await loadScriptOnce(jsUrl);
      }
      const factory = window.ElaraModuleFactories?.[mod.id];
      if (typeof factory === "function" && !registry.has(vid)) {
        const ctrl = factory({
          $, api, esc, toast, setView,
          root: $(`mod-root-${vid}`),
          moduleMeta: mod,
        });
        if (ctrl) register(vid, ctrl);
      }
    }
    applyModuleStates(items, { setView });
    return items;
  }

  async function renderModulesSettingsCard(container, { api, esc, toast, setView, getCurrentView }) {
    if (!container) return;
    let items = latestManifest;
    try {
      const res = await api("/api/modules");
      if (Array.isArray(res?.modules)) {
        items = res.modules;
        applyModuleStates(items, { setView, currentView: getCurrentView?.() });
      }
    } catch (_) {}

    if (!items.length) {
      container.innerHTML = `
        <div class="group-row" data-kw="模块 插件 modules">
          <span class="ico-badge round ico-indigo"><svg viewBox="0 0 24 24"><rect x="3" y="3" width="7" height="7" rx="1.5"/><rect x="14" y="3" width="7" height="7" rx="1.5"/><rect x="3" y="14" width="7" height="7" rx="1.5"/><rect x="14" y="14" width="7" height="7" rx="1.5"/></svg></span>
          <div class="row-body">
            <div class="row-title">暂无已加载的插拔模块</div>
            <div class="row-sub">可用 scripts/scaffold_plugin.py 一键生成热插拔功能模块</div>
          </div>
        </div>`;
      return;
    }

    container.innerHTML = items.map((m) => {
      const active = m.active !== false;
      const srcTag = m.source === "user" ? "用户插件" : "内置模块";
      const routeTxt = `${Number(m.route_count || 0)} API`;
      return `
        <div class="group-row" data-kw="模块 插件 ${esc(m.id)} ${esc(m.name)}">
          <span class="ico-badge round ${active ? "ico-indigo" : "ico-slate"}">
            <svg viewBox="0 0 24 24"><rect x="3" y="3" width="7" height="7" rx="1.5"/><rect x="14" y="3" width="7" height="7" rx="1.5"/><rect x="3" y="14" width="7" height="7" rx="1.5"/><rect x="14" y="14" width="7" height="7" rx="1.5"/></svg>
          </span>
          <div class="row-body">
            <div class="row-title">${esc(m.name)} <span class="tag-pill">v${esc(m.version || "1.0.0")}</span> <span class="tag-pill">${srcTag} · ${routeTxt}</span></div>
            <div class="row-sub">${esc(m.description || m.id)}</div>
          </div>
          <label class="ios-switch" title="${active ? "关闭模块（隐藏侧栏入口）" : "启用模块"}">
            <input type="checkbox" data-module-toggle="${esc(m.id)}" ${active ? "checked" : ""} ${m.can_toggle === false ? "disabled" : ""} />
            <span class="ios-slider"></span>
          </label>
        </div>`;
    }).join("") + `
      <div class="group-row" data-kw="模块 插件 扩展 脚手架">
        <span class="ico-badge round ico-blue"><svg viewBox="0 0 24 24"><path d="M12 5v14M5 12h14"/></svg></span>
        <div class="row-body">
          <div class="row-title">零改核心扩展新模块</div>
          <div class="row-sub">运行 <code>python scripts/scaffold_plugin.py &lt;id&gt; --title "名称"</code> 重启后自动出现于此</div>
        </div>
      </div>`;

    container.querySelectorAll("input[data-module-toggle]").forEach((inp) => {
      inp.onchange = async () => {
        const pid = inp.dataset.moduleToggle;
        const enabled = inp.checked;
        inp.disabled = true;
        try {
          const r = await api("/api/modules/toggle", {
            method: "POST",
            body: JSON.stringify({ id: pid, enabled }),
          });
          if (r?.ok) {
            applyModuleStates(r.modules || [], { setView, currentView: getCurrentView?.() });
            toast(`${enabled ? "已启用" : "已停用"}模块（侧栏实时生效）`, "ok");
            await renderModulesSettingsCard(container, { api, esc, toast, setView, getCurrentView });
          } else {
            inp.checked = !enabled;
            toast(r?.error || "切换失败", "err");
          }
        } catch (err) {
          inp.checked = !enabled;
          toast(err?.message || "切换失败", "err");
        } finally {
          inp.disabled = false;
        }
      };
    });
  }

  return {
    register,
    get,
    list,
    allViewIds,
    onViewChange,
    applyModuleStates,
    bootDynamicModules,
    renderModulesSettingsCard,
  };
})();
