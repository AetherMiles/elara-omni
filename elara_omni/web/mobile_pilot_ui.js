// ELARA Omni Mobile Pilot UI: 60fps Android Fast-Brain Cockpit + RTX 5080 Live Training Progress.
window.createMobilePilotUI = function ({ $, api, esc, toast }) {
  let pollTimer = null;
  let lastData = null;
  let wasRunning = false;
  let selectedSessions = new Set();
  let sessionsInitialized = false;

  const ACTION_LABELS = {
    left: "左转",
    right: "右转",
    drift: "漂移",
    brake: "刹车",
    mini_boost: "小喷",
    nitro: "氮气1",
    nitro2: "氮气2",
    ecu: "ECU",
    reset: "复位",
  };

  function pause() {
    if (pollTimer) {
      clearTimeout(pollTimer);
      pollTimer = null;
    }
  }

  function fmtSec(sec) {
    if (sec == null || !Number.isFinite(Number(sec))) return "--";
    const s = Math.max(0, Math.round(Number(sec)));
    if (s < 60) return `${s}s`;
    const m = Math.floor(s / 60);
    return `${m}m ${s % 60}s`;
  }

  function renderLossSvg(history) {
    const box = $("mp-loss-chart");
    if (!box) return;
    if (!Array.isArray(history) || history.length < 2) {
      box.classList.add("hidden");
      box.innerHTML = "";
      return;
    }
    box.classList.remove("hidden");
    const w = 360;
    const h = 76;
    const pad = 8;
    const allVals = [];
    history.forEach((pt) => {
      if (typeof pt.train_loss === "number") allVals.push(pt.train_loss);
      if (typeof pt.val_loss === "number") allVals.push(pt.val_loss);
    });
    const minV = Math.min(...allVals, 0);
    const maxV = Math.max(...allVals, minV + 0.05);
    const toPts = (key) => history.map((pt, idx) => {
      const x = pad + (idx / Math.max(1, history.length - 1)) * (w - pad * 2);
      const val = Number(pt[key] ?? maxV);
      const y = h - pad - ((val - minV) / Math.max(1e-5, maxV - minV)) * (h - pad * 2);
      return `${x.toFixed(1)},${y.toFixed(1)}`;
    }).join(" ");
    box.innerHTML = `
      <div class="mp-chart-head">
        <span>Loss 收敛曲线</span>
        <span><i class="mp-dot-tr"></i>Train &nbsp;<i class="mp-dot-va"></i>Val</span>
      </div>
      <svg viewBox="0 0 ${w} ${h}" preserveAspectRatio="none" class="mp-loss-svg">
        <polyline fill="none" stroke="#38bdf8" stroke-width="2" points="${toPts("train_loss")}" />
        <polyline fill="none" stroke="#6366f1" stroke-width="2.2" points="${toPts("val_loss")}" />
      </svg>`;
  }

  function renderTraining(tr) {
    const t = tr || {};
    const running = Boolean(t.running);
    const status = String(t.status || "idle");
    const pct = Math.max(0, Math.min(100, Number(t.percent || 0)));

    const badge = $("mp-train-badge");
    if (badge) {
      const meta = {
        idle: { txt: "待命", cls: "" },
        loading: { txt: "并行加载帧中…", cls: "warn" },
        training: { txt: `RTX 5080 训练中 ${pct.toFixed(0)}%`, cls: "active" },
        exporting: { txt: "导出校准中…", cls: "active" },
        done: { txt: "训练完成 ✓", cls: "ok" },
        cancelled: { txt: "已手动停止", cls: "" },
        interrupted: { txt: "进程已中断", cls: "warn" },
        error: { txt: "训练失败", cls: "err" },
      }[status] || { txt: status, cls: "" };
      badge.textContent = meta.txt;
      badge.className = `tag-pill ${meta.cls}`;
    }

    const stageEl = $("mp-train-stage");
    if (stageEl) stageEl.textContent = t.stage_label || "待命中 · 录完单人赛道后即可一键 RTX 5080 训练";

    const fillEl = $("mp-prog-fill");
    if (fillEl) {
      fillEl.style.width = `${pct}%`;
      fillEl.classList.toggle("is-running", running);
      fillEl.classList.toggle("is-done", status === "done");
      fillEl.classList.toggle("is-err", status === "error");
    }
    const pctEl = $("mp-prog-pct");
    if (pctEl) pctEl.textContent = `${pct.toFixed(1)}%`;

    const metrics = $("mp-train-metrics");
    if (metrics) {
      const epTxt = t.epochs ? `${t.epoch || 0}/${t.epochs}` : "--";
      const trLoss = t.train_loss != null ? Number(t.train_loss).toFixed(4) : "--";
      const vaLoss = t.val_loss != null ? Number(t.val_loss).toFixed(4) : "--";
      const etaTxt = running ? fmtSec(t.eta_sec) : (status === "done" ? "0s" : "--");
      metrics.innerHTML = `
        <div class="mp-metric"><div class="mp-m-lbl">Epoch</div><div class="mp-m-val">${esc(epTxt)}</div></div>
        <div class="mp-metric"><div class="mp-m-lbl">Train Loss</div><div class="mp-m-val">${esc(trLoss)}</div></div>
        <div class="mp-metric"><div class="mp-m-lbl">Val Loss</div><div class="mp-m-val">${esc(vaLoss)}</div></div>
        <div class="mp-metric"><div class="mp-m-lbl">已耗时 / ETA</div><div class="mp-m-val">${esc(fmtSec(t.elapsed_sec))} / ${esc(etaTxt)}</div></div>`;
    }

    const errBox = $("mp-train-error");
    if (errBox) {
      if (t.error) {
        errBox.textContent = `⚠ ${t.error}`;
        errBox.classList.remove("hidden");
      } else {
        errBox.classList.add("hidden");
      }
    }

    renderLossSvg(t.history || []);

    const btnStart = $("btn-mp-train");
    const btnCancel = $("btn-mp-train-cancel");
    if (btnStart) {
      btnStart.disabled = running;
      btnStart.textContent = running ? `⚡ 训练中 (${pct.toFixed(0)}%)` : "⚡ RTX 5080 开始训练";
    }
    if (btnCancel) btnCancel.classList.toggle("hidden", !running);
  }

  function renderPolicy(pol) {
    const box = $("mp-policy-body");
    if (!box) return;
    if (!pol || !pol.loaded) {
      box.innerHTML = `<div class="row-sub">尚未训练策略模型。请先用手机手搓或键盘录制 2–3 圈单人计时赛，再点击上方「⚡ RTX 5080 开始训练」。</div>`;
      return;
    }
    const m = pol.meta || {};
    const f1 = m.val_f1 || {};
    const order = m.action_order || ["left", "right", "drift", "brake", "mini_boost", "nitro", "nitro2", "ecu"];
    const bars = order.map((act) => {
      const score = Number(f1[act] || 0);
      const pct = Math.max(0, Math.min(100, Math.round(score * 100)));
      const cls = pct >= 70 ? "ok" : (pct >= 40 ? "mid" : "low");
      return `
        <div class="mp-f1-item">
          <div class="mp-f1-head"><span>${esc(ACTION_LABELS[act] || act)}</span><b>${pct}%</b></div>
          <div class="mp-f1-track"><div class="mp-f1-bar ${cls}" style="width:${pct}%"></div></div>
        </div>`;
    }).join("");

    const archBadge = m.arch
      ? `<span class="tag-pill active">${esc(m.arch)}</span>`
      : "";
    const augBadge = m.mirror_aug
      ? `<span class="tag-pill">镜像增强 2× · 清洗 ${Number(m.trimmed_idle_frames || 0)} 菜单帧</span>`
      : "";
    box.innerHTML = `
      <div class="mp-policy-meta">
        <span class="tag-pill ok">✓ 已就绪 (${esc(pol.backend || "v3_rtx_cuda")} · ~2-3ms)</span>
        ${archBadge}
        <span class="tag-pill">${esc(m.device || "GPU")}</span>
        <span class="tag-pill">${Number(m.samples || 0)} 帧（含按键 ${Number(m.labeled_samples || 0)}）</span>
        <span class="tag-pill">Val Loss ${m.best_val_loss != null ? Number(m.best_val_loss).toFixed(4) : "--"}</span>
        ${augBadge}
        <span class="row-sub" style="margin-left:auto;">训练于 ${esc(m.trained_at || "")}（耗时 ${esc(fmtSec(m.duration_sec))}）</span>
      </div>
      <div class="mp-f1-grid">${bars}</div>`;
  }

  function renderRecordings(list) {
    const box = $("mp-recordings-list");
    if (!box) return;
    if (!Array.isArray(list) || !list.length) {
      box.innerHTML = `<div class="group-row no-ico"><div class="row-sub">暂无录制数据。打开 60fps 控制台，点「⏺ 录制训练数据」手搓跑 2–3 圈即可。</div></div>`;
      return;
    }
    if (!sessionsInitialized) {
      sessionsInitialized = true;
      list.filter((r) => r.usable).forEach((r) => selectedSessions.add(r.name));
    } else {
      const existing = new Set(list.map((r) => r.name));
      selectedSessions = new Set([...selectedSessions].filter((n) => existing.has(n)));
    }
    box.innerHTML = list.map((r) => {
      const usableCls = r.usable ? "ok" : "warn";
      const usableTxt = r.usable
        ? `✓ 含 ${r.labeled_frames} 有效按键帧`
        : `⚠ 仅 ${r.labeled_frames} 按键帧（建议清理）`;
      const checked = selectedSessions.has(r.name) ? "checked" : "";
      return `
        <div class="group-row no-ico mp-rec-row">
          <label style="display:flex;align-items:center;margin-right:8px;cursor:pointer;" title="勾选参与下次训练（建议只勾选同一张单人赛道！）">
            <input type="checkbox" data-mp-sel="${esc(r.name)}" ${checked} />
          </label>
          <div class="row-body">
            <div class="row-title">${esc(r.name)} <span class="tag-pill ${usableCls}">${esc(usableTxt)}</span></div>
            <div class="row-sub">共 ${r.frames} 帧 · 时长 ${esc(fmtSec(r.duration_sec))} · ${r.size_mb} MB · 丢帧 ${r.dropped}</div>
          </div>
          <div class="row-tail">
            <button type="button" class="act-pill neutral" data-mp-del="${esc(r.name)}" style="height:28px;font-size:12px;">删除</button>
          </div>
        </div>`;
    }).join("");
    box.querySelectorAll("[data-mp-sel]").forEach((chk) => {
      chk.onchange = () => {
        const name = chk.dataset.mpSel || "";
        if (!name) return;
        if (chk.checked) selectedSessions.add(name);
        else selectedSessions.delete(name);
      };
    });
    box.querySelectorAll("[data-mp-del]").forEach((btn) => {
      btn.onclick = async () => {
        const name = btn.dataset.mpDel || "";
        if (!name) return;
        const r = await api("/api/mobile-pilot/recordings/delete", {
          method: "POST",
          body: JSON.stringify({ name }),
        });
        if (r?.ok) {
          toast(`已清理录制 ${name}`, "ok");
          refresh();
        } else {
          toast(r?.error || "删除失败", "err");
        }
      };
    });
  }

  function renderProfile(prof) {
    const box = $("mp-profile-grid");
    if (!box) return;
    const btns = (prof && prof.buttons) || {};
    const order = ["left", "right", "drift", "brake", "mini_boost", "nitro", "nitro2", "ecu", "reset"];
    box.innerHTML = order.filter((k) => btns[k]).map((k) => {
      const b = btns[k];
      const keys = Array.isArray(b.keys) ? b.keys.join("/") : "";
      return `
        <div class="mp-pad-chip">
          <div class="mp-pad-name">${esc(b.label || k)} <span>${esc(keys)}</span></div>
          <div class="mp-pad-coord">(${Number(b.nx).toFixed(3)}, ${Number(b.ny).toFixed(3)}) · #${b.pointer_id}</div>
        </div>`;
    }).join("");
  }

  function renderAll(data) {
    lastData = data;
    const rt = data.runtime || {};
    const dec = data.decoders || {};
    const devs = data.devices || [];

    const rtTag = $("mp-rt-tag");
    if (rtTag) {
      rtTag.textContent = rt.ready ? `scrcpy ${rt.scrcpy_version} 就绪` : "运行时未就绪";
      rtTag.className = `tag-pill ${rt.ready ? "ok" : "err"}`;
    }
    const decTag = $("mp-dec-tag");
    if (decTag) {
      decTag.textContent = dec.preferred ? `硬解 ${dec.preferred}` : "CPU 解码";
      decTag.className = `tag-pill ${dec.preferred === "h264_cuvid" ? "ok" : ""}`;
    }
    const ngTag = $("mp-ng-tag");
    if (ngTag) {
      const ng = data.nitrogen || {};
      if (ng.ready) {
        ngTag.textContent = `🚀 NitroGen 500M 就绪 (${ng.size_mb} MB)`;
        ngTag.className = "tag-pill ok";
      } else if (ng.downloading) {
        ngTag.textContent = `⏳ NitroGen 下载中 (${ng.size_mb}/${ng.expected_mb} MB)`;
        ngTag.className = "tag-pill warn";
      } else {
        ngTag.textContent = "NitroGen 未下载";
        ngTag.className = "tag-pill";
      }
    }
    const devBox = $("mp-dev-status");
    if (devBox) {
      if (!devs.length) {
        devBox.innerHTML = `<span class="tag-pill warn">未检测到 USB Android 手机</span> <span class="row-sub">插上数据线并开启 USB 调试（小米需同时开安全设置）</span>`;
      } else {
        devBox.innerHTML = devs.map((d) => {
          const cls = d.ready ? "ok" : "warn";
          return `<span class="tag-pill ${cls}">📱 ${esc(d.model || d.serial)} [${esc(d.serial)}] · ${d.ready ? "已就绪" : esc(d.state)}</span>`;
        }).join(" ");
      }
    }

    renderTraining(data.training || {});
    renderPolicy(data.policy || {});
    renderRecordings(data.recordings || []);
    renderProfile(data.profile || {});

    const running = Boolean(data.training?.running);
    if (wasRunning && !running && data.training?.status === "done") {
      toast("🎉 RTX 5080 模型训练完成并已导出！", "ok");
    }
    wasRunning = running;
  }

  async function refresh() {
    try {
      const data = await api("/api/mobile-pilot/status");
      if (data && data.ok) {
        renderAll(data);
        schedulePoll(Boolean(data.training?.running));
      }
    } catch (e) {
      toast("读取手机快脑状态失败", "err");
    }
  }

  async function pollProgressOnly() {
    try {
      const r = await api("/api/mobile-pilot/progress");
      if (r && r.ok && r.training) {
        renderTraining(r.training);
        const running = Boolean(r.training.running);
        if (wasRunning && !running) {
          wasRunning = false;
          await refresh();
          return;
        }
        wasRunning = running;
        schedulePoll(running);
      }
    } catch (_) {
      schedulePoll(false);
    }
  }

  function schedulePoll(isRunning) {
    pause();
    const view = $("view-pilot");
    if (!view || view.classList.contains("hidden")) return;
    pollTimer = setTimeout(() => {
      if (isRunning) pollProgressOnly();
      else refresh();
    }, isRunning ? 1000 : 8000);
  }

  function bindEvents() {
    const btnLaunch = $("btn-mp-launch");
    if (btnLaunch) {
      btnLaunch.onclick = async () => {
        const readyDev = (lastData?.devices || []).find((d) => d.ready);
        const r = await api("/api/mobile-pilot/launch-console", {
          method: "POST",
          body: JSON.stringify({ serial: readyDev?.serial || "", auto_connect: true }),
        });
        toast(r?.message || r?.error || "已尝试拉起 60fps 控制台", r?.ok ? "ok" : "err");
      };
    }

    const btnRefresh = $("btn-mp-refresh");
    if (btnRefresh) btnRefresh.onclick = () => refresh();

    const btnSnap = $("btn-mp-snap");
    if (btnSnap) {
      btnSnap.onclick = async () => {
        btnSnap.disabled = true;
        try {
          const r = await api("/api/mobile-pilot/snapshot", { method: "POST", body: "{}" });
          const wrap = $("mp-snap-wrap");
          const img = $("mp-snap-img");
          if (r?.ok && r.data_url && wrap && img) {
            img.src = r.data_url;
            wrap.classList.remove("hidden");
            toast(`已抓取 ${r.serial} 画面 (${r.width}×${r.height})`, "ok");
          } else {
            toast(r?.error || "抓取画面失败", "err");
          }
        } finally {
          btnSnap.disabled = false;
        }
      };
    }

    const btnTrain = $("btn-mp-train");
    if (btnTrain) {
      btnTrain.onclick = async () => {
        const epochs = Number($("mp-epochs-sel")?.value || 24);
        const sessions = [...selectedSessions];
        const r = await api("/api/mobile-pilot/train", {
          method: "POST",
          body: JSON.stringify({ epochs, sessions: sessions.length ? sessions : null }),
        });
        if (r?.ok) {
          toast(r.message || "已开始 RTX 5080 训练", "ok");
          if (r.training) renderTraining(r.training);
          wasRunning = true;
          schedulePoll(true);
        } else {
          toast(r?.error || "启动训练失败", "err");
        }
      };
    }

    const btnCancel = $("btn-mp-train-cancel");
    if (btnCancel) {
      btnCancel.onclick = async () => {
        const r = await api("/api/mobile-pilot/train/cancel", { method: "POST", body: "{}" });
        if (r?.ok) {
          toast("已停止 RTX 5080 训练任务", "ok");
          wasRunning = false;
          refresh();
        }
      };
    }
  }

  bindEvents();
  return {
    show() { refresh(); },
    pause,
    refresh,
  };
};
