// Modularized Settings View, LAN Connectivity Doctor, APK Relay Card & OTA Update Prompt.
window.createSettingsViewUI = function createSettingsViewUI({
  $, api, esc, toast, state, renderAccountUI, buildVersionTag, enhanceSelects,
  updateEngineBadges, syncThemeChrome, renderInspectorSession, setView,
}) {
  async function refreshLanDoctor() {
    const box = $("lan-diag-box");
    if (!box || window.__ELARA_STANDALONE__) return;
    try {
      const d = await api("/api/network/diagnose");
      box.classList.remove("hidden");
      const hasThirdParty = Boolean(d.third_party_firewall);
      const blocked = !d.firewall_allowed || hasThirdParty;
      box.classList.toggle("is-warn", blocked);
      box.classList.toggle("is-ok", !blocked);
      $("lan-diag-title").textContent = !d.firewall_allowed
        ? `⚠ 检测到 Windows 防火墙拦截手机连接（${d.lan_ip}:${d.http_port}）`
        : (hasThirdParty
          ? `⚠ 检测到第三方防火墙「${d.third_party_firewall}」可能拦截局域网（${d.lan_ip}:${d.http_port}）`
          : `✓ 局域网端口已放行（${d.lan_ip}:${d.http_port}）`);
      $("lan-diag-sub").textContent = (d.issues && d.issues.length)
        ? d.issues.join(" ")
        : "同一 Wi-Fi 或手机热点下可直接扫码或输入 6 位短码秒连本机。";
      $("btn-fix-lan-fw")?.classList.toggle("hidden", Boolean(d.firewall_allowed));
    } catch {}
  }

  async function refreshApkRelayCard() {
    if (!$("apk-cache-pill")) return;
    const st = await api("/api/apk/status");
    const dlUrl = st.download_page_url || `${state.boot.host.lan_url}/download/app`;
    if ($("apk-url-code")) $("apk-url-code").textContent = dlUrl;
    if ($("btn-open-apk-page")) $("btn-open-apk-page").href = dlUrl;
    if (st.cached) {
      const mb = (Number(st.size_bytes || 0) / 1048576).toFixed(1);
      if (st.stale && st.host_version) {
        $("apk-cache-pill").textContent = `缓存落后 v${st.version}（主机 v${st.host_version}）`;
        $("apk-cache-pill").className = "tag-pill warn";
        $("apk-cache-sub").textContent = `当前本机缓存还是 v${st.version}（${mb} MB），落后主机 v${st.host_version}，建议点下方按钮同步最新版 APK。`;
      } else {
        $("apk-cache-pill").textContent = `已缓存最新 v${st.version} · ${mb} MB`;
        $("apk-cache-pill").className = "tag-pill ok";
        $("apk-cache-sub").textContent = `手机相机或浏览器扫码直下最新 APK（局域网免梯子，更新时间 ${st.updated_at || ""}）。`;
      }
    } else {
      $("apk-cache-pill").textContent = "未缓存 · 点击同步";
      $("apk-cache-pill").className = "tag-pill warn";
    }
  }

  function formatBytes(n) {
    const v = Number(n || 0);
    if (v < 1024) return `${v} B`;
    if (v < 1048576) return `${(v / 1024).toFixed(1)} KB`;
    return `${(v / 1048576).toFixed(2)} MB`;
  }

  async function refreshBackupCard() {
    const pill = $("backup-status-pill");
    const sub = $("backup-summary-sub");
    const listEl = $("backup-snapshots-list");
    if (!pill || !listEl) return;
    try {
      const r = await api("/api/backup/status");
      if (r.standalone) {
        pill.textContent = "主机专属";
        pill.className = "tag-pill";
        if (sub) sub.textContent = r.note || "请连接电脑主机执行离线快照备份与校验。";
        listEl.innerHTML = "";
        return;
      }
      const snaps = Array.isArray(r.snapshots) ? r.snapshots : [];
      if (!snaps.length) {
        pill.textContent = "尚未备份";
        pill.className = "tag-pill warn";
        if (sub) sub.textContent = "建议点击「立即备份」生成经 SHA-256 与 SQLite 校验的离线快照。";
        listEl.innerHTML = "";
        return;
      }
      pill.textContent = `${snaps.length} 份已校验`;
      pill.className = "tag-pill ok";
      const latest = snaps[0];
      const ts = String(latest.created_at || "").slice(0, 19).replace("T", " ");
      if (sub) {
        sub.textContent = `最新快照：${latest.name}（${ts} UTC · ${latest.file_count} 文件 · ${formatBytes(latest.total_bytes)}）`;
      }
      listEl.innerHTML = snaps.slice(0, 5).map((s) => {
        const sTs = String(s.created_at || "").slice(0, 19).replace("T", " ");
        return `<div class="group-row no-ico">
          <div class="row-body">
            <div class="row-title">${esc(s.name)} <span class="tag-pill">v${esc(s.version || "")}</span></div>
            <div class="row-sub">${esc(sTs)} UTC · ${Number(s.file_count || 0)} 文件 · ${formatBytes(s.total_bytes)}</div>
          </div>
        </div>`;
      }).join("");
    } catch {}
  }

  async function saveSetting(patch) {
    const r = await api("/api/settings", { method: "POST", body: JSON.stringify(patch) });
    state.boot.settings = r.settings;
    syncThemeChrome(r.settings.theme || "mist_blue");
    updateEngineBadges();
    renderInspectorSession();
  }

  function renderSettingsPage() {
    const s = state.boot.settings;
    const evo = state.boot.evolution;
    renderAccountUI(state.boot.account);
    $("set-evo-tag").textContent = `Lv.${evo.level} · ${evo.xp} XP`;
    $("set-engine-line").textContent = `本机引擎 · 运行中 · ELARA Omni v${state.boot.version}`;
    const pairTok = state.boot.host.pairing_token || "";
    if (state.lastQrToken !== pairTok) {
      state.lastQrToken = pairTok;
      const tok = state.token ? `?token=${encodeURIComponent(state.token)}&v=${encodeURIComponent(pairTok)}` : `?v=${encodeURIComponent(pairTok)}`;
      $("pair-qr-img").src = `/api/pair-qr.svg${tok}`;
      if ($("apk-qr-img")) $("apk-qr-img").src = `/api/apk-qr.svg${tok}`;
    }
    $("pair-url-code").textContent = state.boot.host.pair_url;
    if (state.boot.host.short_pin && $("pair-pin-code")) {
      const p = String(state.boot.host.short_pin);
      $("pair-pin-code").textContent = p.length === 6 ? `${p.slice(0, 3)} ${p.slice(3)}` : p;
    }
    refreshApkRelayCard().catch(() => {});
    refreshLanDoctor().catch(() => {});
    window.ElaraModules?.renderModulesSettingsCard($("set-modules-list"), {
      api, esc, toast, setView, getCurrentView: () => state.view,
    }).catch(() => {});
    refreshBackupCard().catch(() => {});
    $("set-cur-agent-lbl").textContent = s.default_agent || "elara";
    $("set-perm").value = s.permission_mode;
    if ($("set-max-steps")) {
      const ms = String(Number(s.max_tool_steps || 24));
      if (![...$("set-max-steps").options].some((o) => o.value === ms)) {
        const opt = document.createElement("option");
        opt.value = ms; opt.textContent = `${ms} 步 · 自定义`;
        $("set-max-steps").appendChild(opt);
      }
      $("set-max-steps").value = ms;
    }
    $("set-preset").value = s.agent_preset || "standard";
    $("set-cua").checked = Boolean(s.computer_control_enabled);
    $("set-web").checked = Boolean(s.web_search_enabled);
    if ($("set-ws-lbl")) $("set-ws-lbl").textContent = s.default_workspace || "~";
    $("set-theme").value = s.theme || "mist_blue";
    if ($("set-start-page")) $("set-start-page").value = s.start_page || "auto";
    if ($("set-fullscreen")) {
      $("set-fullscreen").checked = window.ElaraSystemBars?.setImmersive
        ? localStorage.getItem("elara_immersive") === "1"
        : Boolean(document.fullscreenElement);
    }
    $("set-collapse").checked = Boolean(s.collapse_process_on_done);
    if ($("set-voice-sound")) $("set-voice-sound").checked = s.voice_sound_feedback !== false;
    $("set-ota-url").value = s.ota_manifest_url || "";
    $("about-ver").textContent = `${buildVersionTag(state.boot)} · ${state.boot.host.lan_url}`;
    enhanceSelects($("view-settings"));
    updateEngineBadges();
  }

  async function checkAndPromptOta({ silent = false } = {}) {
    try {
      const r = await api("/api/version/check");
      const dlUrl = r.lan_apk_url || r.apk_url;
      if (r.has_update && dlUrl) {
        if ($("ota-badge")) {
          $("ota-badge").textContent = `v${r.latest_version}`;
          $("ota-badge").className = "tag-pill active";
        }
        if ($("update-msg")) {
          $("update-msg").innerHTML = `发现新版本 <b>v${esc(r.latest_version)}</b> · 点击即可更新`;
        }
        $("ota-sheet-ver").textContent = `ELARA Omni v${r.latest_version}`;
        $("ota-sheet-meta").textContent = `当前 v${r.current_version} · 点击立即下载安装包`;
        $("ota-sheet-notes").textContent = r.notes || "包含最新体验优化与修复。";
        $("ota-sheet-progress")?.classList.add("hidden");
        $("btn-ota-sheet-go").textContent = "立即更新";
        $("btn-ota-sheet-go").href = dlUrl;
        $("btn-ota-sheet-go").dataset.apkUrl = dlUrl;
        $("ota-update-sheet").classList.remove("hidden");
      } else if (!silent) {
        if ($("update-msg")) $("update-msg").textContent = `当前已是最新版本 v${r.current_version}`;
        toast(`已是最新版本 v${r.current_version}`);
      }
    } catch {
      if (!silent) toast("检查更新失败，请检查网络连接", "err");
    }
  }

  if ($("btn-lan-recheck")) {
    $("btn-lan-recheck").onclick = async () => {
      await refreshLanDoctor(); toast("已刷新局域网与防火墙状态");
    };
  }
  if ($("btn-fix-lan-fw")) {
    $("btn-fix-lan-fw").onclick = async () => {
      const r = await api("/api/network/fix-firewall", { method: "POST", body: "{}" });
      toast(r.message || r.error || "已发起放行", r.ok ? "ok" : "err");
      if (r.ok) setTimeout(() => refreshLanDoctor().catch(() => {}), 3800);
    };
  }
  if ($("btn-lan-adb-reverse")) {
    $("btn-lan-adb-reverse").onclick = async () => {
      const btn = $("btn-lan-adb-reverse");
      btn.disabled = true; btn.textContent = "桥接中…";
      try {
        const r = await api("/api/network/adb-reverse", { method: "POST", body: "{}" });
        toast(r.message || r.error || "USB 直连已处理", r.ok ? "ok" : "info");
      } finally {
        btn.disabled = false; btn.textContent = "🔌 USB 直连 (adb)";
      }
    };
  }
  if ($("btn-backup-now")) {
    $("btn-backup-now").onclick = async () => {
      const btn = $("btn-backup-now");
      btn.disabled = true; btn.textContent = "备份校验中…";
      try {
        const r = await api("/api/backup/create", { method: "POST", body: "{}" });
        if (r.standalone) {
          toast(r.note || "请在电脑主机端执行完整快照备份", "info");
        } else if (r.ok) {
          toast(`备份已校验：${r.name}（${r.file_count} 文件）`, "ok");
          await refreshBackupCard();
        } else {
          toast(r.error || "备份失败", "err");
        }
      } catch {
        toast("备份请求失败", "err");
      } finally {
        btn.disabled = false; btn.textContent = "立即备份";
      }
    };
  }
  if ($("btn-backup-prune")) {
    $("btn-backup-prune").onclick = async () => {
      if (!window.confirm("仅保留最新 5 份已校验快照并清理更早的快照？")) return;
      const btn = $("btn-backup-prune");
      btn.disabled = true;
      try {
        const r = await api("/api/backup/prune", {
          method: "POST",
          body: JSON.stringify({ confirmed: true, keep_last: 5 }),
        });
        if (r.standalone) {
          toast(r.note || "请在电脑主机端管理快照", "info");
        } else if (r.ok) {
          const n = Array.isArray(r.removed) ? r.removed.length : 0;
          toast(n ? `已清理 ${n} 份旧快照，保留最新 ${r.kept.length} 份` : "快照数量在 5 份以内，无需清理", "ok");
          await refreshBackupCard();
        } else {
          toast(r.error || "清理失败", "err");
        }
      } catch {
        toast("清理旧快照失败", "err");
      } finally {
        btn.disabled = false;
      }
    };
  }
  $("btn-check-update").onclick = () => checkAndPromptOta({ silent: false });
  $("btn-ota-sheet-go").onclick = (e) => {
    const url = $("btn-ota-sheet-go").dataset.apkUrl || $("btn-ota-sheet-go").href;
    if (!url || url === "#") { e.preventDefault(); return; }
    if (window.ElaraSystemBars?.downloadAndInstallApk) {
      e.preventDefault();
      $("ota-sheet-progress")?.classList.remove("hidden");
      if ($("ota-sheet-progress")) $("ota-sheet-progress").textContent = "正在启动应用内高速下载…";
      $("btn-ota-sheet-go").textContent = "下载中…";
      window.ElaraSystemBars.downloadAndInstallApk(url);
    }
  };
  $("btn-ota-sheet-later").onclick = () => $("ota-update-sheet").classList.add("hidden");
  $("ota-update-sheet").onclick = (e) => {
    if (e.target === $("ota-update-sheet")) $("ota-update-sheet").classList.add("hidden");
  };

  return { renderSettingsPage, refreshLanDoctor, refreshApkRelayCard, refreshBackupCard, saveSetting, checkAndPromptOta };
};
