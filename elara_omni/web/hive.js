// One board per page. Snapshots are read-only and scoped to a conversation.
window.createHiveView = function ({$, api, esc, state, isHealthy, toast, openDialog, openConversation, manage, refresh, sendToDevHub, resolveDevhubUrl}) {
  const cr=window.createCommandRoom({$,state,esc,api,toast});
  const ready = () => (state.boot?.agents || []).filter(isHealthy);
  let defaults={}, busy=[], activeRuns=[], handoffs=[], approvals=[], recommendations=[];
  const labels = {blocked:"受阻",busy:"忙碌",ready:"就绪", queued:"排队", running:"执行中", done:"完成", failed:"失败",
    stopped:"已停止", interrupted:"已中断", partial:"部分完成"};
  const colors = ["#5476dc","#e78350","#219b90","#9369ce","#d2648b","#3286b0"];
  const status = m => '<span class="hv-state s-'+m.status+'">'+labels[m.status]+'</span>';
  const button = (action,text) => '<button data-hv="'+action+'">'+esc(text)+'</button>';
  const clock = m => m.started && (m.ended || m.status==="running")
    ? '<time data-start="'+m.started+'" data-end="'+(m.ended || "")+'"></time>' : "";
  let mission=null, recent=[], selected="", revision="", generation=0, failures=0, lobby=false;
  let timer, ticker, controller, mode="lobby", focus=0, nextVisit=0, members=[], stopping="", workspace="";
  const view = $("view-hive");
  const active = () => state.view==="hive" && !document.hidden;
  const list = () => [...$("hv-people").querySelectorAll("details")];

  function station(i, m) {
    const hats = [
      '<path d="M80 45L78 20Q79 14 98 32M119 32Q138 14 139 20L136 46" fill="currentColor"/>',
      '<path d="M108 37V17" stroke="#405273" stroke-width="4"/><circle cx="108" cy="14" r="6" fill="currentColor"/>',
      '<path d="M108 35Q87 29 92 15Q110 15 108 35Q109 13 127 12Q129 28 108 35" fill="#5cad85"/>'
    ];
    return '<svg aria-hidden="true" viewBox="0 0 210 150">'+
      '<ellipse cx="105" cy="136" rx="96" ry="9" fill="#455984" opacity=".12"/>'+
      '<rect x="73" y="57" width="71" height="49" rx="18" fill="#556486"/>'+
      '<path d="M29 104v30m151-30v30M45 104v22m119-22v22" stroke="#64758a" stroke-width="7" stroke-linecap="round"/>'+
      '<rect x="85" y="72" width="46" height="36" rx="17" fill="currentColor"/>'+
      '<g class="hv-head">'+hats[i%3]+
      '<rect x="72" y="43" width="72" height="20" rx="7" fill="currentColor"/>'+
      '<rect x="77" y="29" width="62" height="48" rx="21" fill="#d6e3f6"/>'+
      '<rect x="77" y="26" width="62" height="47" rx="21" fill="#fcfdff"/>'+
      '<rect x="82" y="33" width="52" height="35" rx="16" fill="#213452"/>'+
      '<path d="M89 44q5-8 21-7" stroke="#617496" stroke-width="3" fill="none" stroke-linecap="round"/>'+
      '<g class="hv-eyes" stroke="#86f4ee" stroke-linecap="round" stroke-width="5"><path d="M98 49v5m20-5v5"/></g>'+
      '<path d="M105 56q3 4 6 0" stroke="white" stroke-width="1.6" fill="none"/>'+
      '<path d="M90 59h3m30 0h3" stroke="#f39e99" stroke-linecap="round" stroke-width="3"/></g>'+
      '<rect x="12" y="100" width="186" height="12" rx="4" fill="#c48c66"/>'+
      '<path d="M13 99l13-12h158l13 12q3 6-4 6H17q-7 0-4-6" fill="#ffdba9"/>'+
      '<path d="M108 95h30m-86 2h21" stroke="#627799" stroke-width="5" stroke-linecap="round"/>'+
      '<g class="hv-paws" fill="white"><ellipse cx="99" cy="91" rx="9" ry="6"/><ellipse cx="130" cy="91" rx="9" ry="6"/></g>'+
      '<path d="M62 80v15" stroke="#475874" stroke-width="7"/>'+
      '<g transform="rotate(-5 58 73)"><rect x="31" y="56" width="58" height="36" rx="4" fill="#30405e"/>'+
      '<rect x="34" y="59" width="52" height="29" rx="2" fill="#e8f4ff"/>'+
      '<path d="M40 66h19m-19 6h35m-35 6h24" stroke="currentColor" stroke-width="3"/></g>'+
      '<path d="M168 85q-20-4-16-17 14 1 16 17-7-21 3-25 9 11-3 25 7-18 17-15 2 11-17 15" fill="#449979"/>'+
      '<path d="M157 82h22l-3 15h-16" fill="#fffaf4"/><path d="M157 83h22" stroke="#d0b9a3" stroke-width="3"/>'+
      '</svg>';
  }

  function visit(i, follow=false) {
    focus=i;
    [...$("hv-floor").children].forEach((b,j)=>b.setAttribute("aria-pressed",j===i));
    list().forEach((d,j)=>{
      d.classList.toggle("picked",j===i);
      if (follow || j===i) d.open=j===i;
    });
    nextVisit=Date.now()+5500;
    syncExpand();
  }
  function syncExpand(){
    $("hv-expand").textContent=list().every(d=>d.open)?"收起全部":"展开全部";
  }
  function tick(){
    view.querySelectorAll("time[data-start]").forEach(t=>{
      const sec=Math.max(0,Math.floor((Number(t.dataset.end)||Date.now()/1000)-Number(t.dataset.start)));
      t.textContent=Math.floor(sec/60)+" 分 "+sec%60+" 秒";
    });
    if (mode==="patrol" && members.length>1 && Date.now()>=nextVisit) visit((focus+1)%members.length,true);
  }
  function changeMode(value){
    mode=value;
    for(const v of ["lobby","list","patrol"]) $("hv-"+v).setAttribute("aria-pressed",v===mode);
    view.classList.toggle("compact",mode==="list");
    if(mode==="patrol") visit(focus,true);
  }
  function render(reset=false){
    const job=lobby?null:mission;
    const opened=list().map(d=>d.open);
    const prevScroll=list().map(d=>d.querySelector("pre")?.scrollTop||0);
    const lastButton=document.activeElement?.dataset.hv;
    members=job?job.members:ready().map(a=>({...a,status:busy.includes(a.id)?"busy":"ready",role:a.subtitle||"可接收新任务"}));
    if(reset || focus>=members.length) focus=0;
    const done=members.filter(m=>m.status==="done").length;
    const allInst=ready();
    const authedCnt=allInst.filter(a=>a.auth?.authenticated).length;
    const syncHm=new Date().toTimeString().slice(0,5);
    $("hive-device-meta").textContent=job? (job.mode==="command"?"总指挥":job.mode==="divide"?"分工协作":"独立提案")+" · "+done+" / "+members.length+" 位完成（"+syncHm+" 同步）":
      `本机 · 已认证可用 ${authedCnt} / 共已装 ${allInst.length} 位（与工作台同口径 · ${syncHm}）· 点击工位单独派活`;
    cr.board(job,members,status);
    $("hv-team").hidden=!job;
    $("hv-manage").hidden=!!job;
    $("hv-patrol").disabled=members.length<2;
    if(members.length<2 && mode==="patrol") changeMode("lobby");
    const aprStrip = (() => {
      if (!job || (!handoffs.length && !approvals.length)) return "";
      const byHid = Object.create(null);
      for (const a of approvals) {
        if (a.handoff_id) byHid[a.handoff_id] = a;
      }
      const pills = [];
      for (const h of handoffs.slice(0, 4)) {
        const matched = byHid[h.handoff_id];
        if (matched) {
          const href = resolveDevhubUrl ? resolveDevhubUrl(matched.detail_path) : matched.detail_path;
          pills.push(
            '<a class="hv-apr s-' + esc(matched.status) + '" href="' + esc(href) + '" target="_blank" rel="noopener">' +
            esc(matched.code) + " · " + esc(matched.status_label) + " ↗</a>"
          );
        } else {
          const href = resolveDevhubUrl
            ? resolveDevhubUrl("/ai/approvals/omni-handoff/?id=" + encodeURIComponent(h.handoff_id))
            : "#";
          pills.push(
            '<a class="hv-apr s-ticket" href="' + esc(href) + '" target="_blank" rel="noopener">' +
            "已送审票据 · 待在 DevHub 提交 ↗</a>"
          );
        }
      }
      return pills.length ? '<div class="hv-apr-strip">' + pills.join("") + "</div>" : "";
    })();
    $("hv-job").innerHTML=job?'<div class="hv-row">'+status(job)+clock(job)+button("chat","打开对话")+
      (job.status==="running"?(stopping===job.id?"正在停止…":button("stop","停止任务")):button("reflect","记下经验")+(sendToDevHub?button("devhub","送入 DevHub 待审"):"")+button("again","再次派活"))+
      '</div><div class="hv-goal">'+esc(job.goal)+'</div><progress aria-label="已完成成员" value="'+done+'" max="'+Math.max(1,members.length)+'"></progress>'+
      aprStrip+(job.note?'<p>'+esc(job.note)+'</p>':""):"";
    $("hv-floor").style.setProperty("--cols",Math.max(1,Math.min(members.length,3)));
    $("hv-floor").innerHTML=members.map((m,i)=>{
      const same=members.slice(0,i).filter(x=>(x.agent_id||x.id)===(m.agent_id||m.id)).length;
      const avatar=(cr.identity(m.agent_id||m.id)+same)%colors.length;
      const bubble=({blocked:"前置任务未完成",ready: ["等待派活","准备就绪","随时加入"][i%3],busy:"正在执行其他任务",running:m.role.length>22?m.role.slice(0,22)+"…":m.role,queued:"等待工位",done:"已交付 · 查看结果",failed:"需要检查",stopped:"已停止",interrupted:"等待重新派活"})[m.status];
      return '<button data-hv="seat-'+i+'" class="hv-seat '+m.status+'" style="--suit:'+colors[avatar%colors.length]+'" aria-pressed="'+(focus===i)+'">'+
        '<span class="hv-speech">'+esc(bubble)+'</span>'+station(avatar,m)+
        '<span class="hv-plaque"><b>'+esc(m.name)+'</b>'+status(m)+'</span></button>';
    }).join("");
    $("hv-title").textContent=job?"子任务 · "+members.length:"成员 · "+members.length;
    $("hv-people").innerHTML=members.map((m,i)=>{
      const runHit = m.status==="busy" ? activeRuns.find(r=>r.agent_id===(m.agent_id||m.id)) : null;
      const jumpHtml = runHit?.conv_id
        ? '<button type="button" class="busy-jump-btn" data-hv="jump-conv-'+esc(runHit.conv_id)+'">⚡ 运行中：查看当前任务（'+esc((runHit.title||"对话").slice(0,16))+'）↗</button>'
        : "";
      return '<details class="'+(focus===i?"picked":"")+'" '+((reset?focus===i:opened[i]??i===0)?"open":"")+'>'+
        '<summary><b>'+String(i+1).padStart(2,"0")+'　'+esc(m.name)+'</b>'+status(m)+'</summary>'+
        '<p>'+esc(m.role)+'</p>'+jumpHtml+cr.info(m,i,job)+clock(m)+(m.output?'<pre tabindex="0">'+esc(m.output)+'</pre>':"")+
        (m.status==="running"||m.status==="queued"||m.status==="busy"?"":button("assign-"+i,job?"单独重新派活":"单独派活"))+'</details>';
    }).join("");
    list().forEach((d,i)=>{
      d.ontoggle=syncExpand;
      if(!reset && d.querySelector("pre")) d.querySelector("pre").scrollTop=prevScroll[i]||0;
    });
    $("hv-result").innerHTML=job?.summary?'<details open><summary>综合结论</summary><pre>'+esc(job.summary)+'</pre></details>':"";
    if(lastButton && !reset) [...view.querySelectorAll("[data-hv]")].find(b=>b.dataset.hv===lastButton)?.focus({preventScroll:true});
    syncExpand();
    tick();
  }
  function history(){
    const older=(state.boot?.conversations||[]).filter(c=>c.title?.startsWith("蜂巢 · ")&&!recent.some(r=>r.id===c.id));
    $("hive-history-card").innerHTML=[...recent,...older].map(c=>
      '<button class="hv-record" data-hv="'+(recent.includes(c)?"job-":"old-")+esc(c.id)+'" aria-pressed="'+(!lobby&&mission?.id===c.id)+'">'+
      '<b>'+esc(c.title.slice(5))+'</b><small>'+esc((c.created_at||c.updated_at||"").slice(5,16).replace("T"," "))+'</small>'+
      (recent.includes(c)?status(c):"对话 ›")+'</button>').join("")||'<p>派出第一项任务后，可以在这里回看每位成员的结果。</p>';
  }
  function pause(){
    generation++;
    clearTimeout(timer); clearInterval(ticker); controller?.abort();
  }
  async function poll(token){
    if(!active() || token!==generation) return;
    controller=new AbortController();
    const request=controller;
    const timeout=setTimeout(()=>request.abort(),12000);
    try{
      const data=await api("/api/hive/dashboard?"+new URLSearchParams({id:selected,revision}),{signal:request.signal});
      if(token!==generation) return;
      if(!Array.isArray(data.recent)) throw Error();
      defaults=data.roles||{};
      if(Array.isArray(data.recommendations)) recommendations=data.recommendations;
      const busyChanged=JSON.stringify(busy)!==JSON.stringify(data.active) || JSON.stringify(activeRuns)!==JSON.stringify(data.active_runs||[]);
      busy=data.active||[];
      activeRuns=Array.isArray(data.active_runs)?data.active_runs:[];
      if(busyChanged && (lobby||!mission)) render();
      const changed=JSON.stringify(recent)!==JSON.stringify(data.recent);
      if(changed && recent.some(a=>a.status==="running")) refresh().catch(()=>{});
      recent=data.recent;
      const nextHandoffs = Array.isArray(data.devhub_handoffs) ? data.devhub_handoffs : [];
      const nextApprovals = Array.isArray(data.devhub_approvals) ? data.devhub_approvals : [];
      const aprChanged =
        JSON.stringify(handoffs) !== JSON.stringify(nextHandoffs) ||
        JSON.stringify(approvals) !== JSON.stringify(nextApprovals);
      handoffs = nextHandoffs;
      approvals = nextApprovals;
      if("mission" in data){
        const reset=mission?.id!==data.mission?.id||!mission?.members.length;
        mission=data.mission;
        selected=mission?.id||"";
        revision=data.revision;
        if(reset || (mission && !lobby) || failures) render(reset);
      } else if (aprChanged && mission && !lobby) {
        render(false);
      }
      if(changed || data.mission || !recent.length) history();
      failures=0;
      $("hv-alert").hidden=true;
    }catch(e){
      if(token!==generation) return;
      failures++;
      $("hv-alert").textContent="暂时无法同步，保留上次记录。正在尝试重新连接…";
      $("hv-alert").hidden=false;
    }finally{
      clearTimeout(timeout);
      if(active() && token===generation) timer=setTimeout(()=>poll(token),failures?Math.min(30000,2000*2**failures):mission?.status==="running"?1800:8000);
    }
  }
  function resume(){
    pause();
    if(!active()) return;
    nextVisit=Date.now()+5500;
    ticker=setInterval(tick,1000);
    poll(generation);
  }
  function select(id){
    selected=id; lobby=false; revision=""; stopping="";
    view.querySelector(".scroll-view").scrollTop=0;
    resume();
  }
  document.addEventListener("visibilitychange",()=>active()?resume():pause());
  $("hv-refresh").onclick=async()=>{
    resume();
    try{
      const snapshot=await api("/api/agents");
      if(active() && state.boot && snapshot.agents){
        state.boot.agents=snapshot.agents;
        if(lobby||!mission) render();
      }
    }catch{toast("未能刷新本机成员");}
  };
  $("hv-team").onclick=()=>{lobby=true;render(true);history();};
  if($("hv-cleanup")) $("hv-cleanup").onclick=async()=>{
    try{
      const st=await api("/api/hive/workrooms");
      const mb=b=>(Number(b||0)/(1024*1024)).toFixed(1)+" MB";
      if(!st.cleanable_dirs){
        toast("当前共 "+st.total_dirs+" 个工位（"+mb(st.total_bytes)+"），已自动保留最近 "+st.keep_recent+" 个，无需清理");
        return;
      }
      const ok=await openDialog({
        title:"清理过期工位目录",
        body:"检测到 "+st.total_dirs+" 个工位目录共占用 "+mb(st.total_bytes)+"。将保留所有运行中任务及最近 "+st.keep_recent+" 个已完成工位，清理 "+st.cleanable_dirs+" 个旧工位（预计释放 "+mb(st.cleanable_bytes)+"），不影响已合入的原项目文件与对话记录。",
        confirmText:"确认清理",
        danger:true
      });
      if(!ok) return;
      const res=await api("/api/hive/workrooms/cleanup",{method:"POST",body:JSON.stringify({confirmed:true,keep_recent:st.keep_recent})});
      if(!res.ok) return toast(res.error||"清理失败","err");
      toast("已清理 "+res.removed+" 个旧工位，释放 "+mb(res.freed_bytes),"ok");
    }catch{toast("读取工位磁盘状态失败","err");}
  };
  for(const v of ["lobby","patrol","list"]) $("hv-"+v).onclick=()=>changeMode(v);
  $("hv-expand").onclick=()=>{
    if(mode==="patrol") changeMode("lobby");
    const open=list().some(d=>!d.open);
    list().forEach(d=>d.open=open);
  };
  view.addEventListener("click",async e=>{
    const b=e.target.closest("[data-hv]");
    if(!b) return;
    const action=b.dataset.hv, i=Number(action.split("-")[1]);
    if(action.startsWith("seat-")){
      visit(i,mode==="patrol");
      list()[i].scrollIntoView({block:"nearest"});
    }else if(action==="manage") manage();
    else if(action==="chat") openConversation(mission.id);
    else if(action.startsWith("jump-conv-")) openConversation(action.slice(10));
    else if(action.startsWith("old-")) openConversation(action.slice(4));
    else if(action.startsWith("job-")) select(action.slice(4));
    else if(action==="reflect"){
      const goal=mission.goal;
      const feedback=await openDialog({title:"记下协作经验",body:"保存到本机经验库，供后续任务引用。最多 240 字，请勿填写密钥。",input:true,placeholder:"例如，验收时分别检查手机端和桌面端",confirmText:"保存"});
      if(!feedback?.trim()) return;
      if(feedback.trim().length>240) return toast("经验请控制在 240 字以内");
      try{
        const r=await api("/api/evolution/reflect",{method:"POST",body:JSON.stringify({goal,feedback})});
        if(!r.lesson) throw Error();
        state.boot.lessons=r.lessons;
        state.boot.evolution=r.evolution;
        $("evo-badge").textContent="Lv."+r.evolution.level+" "+r.evolution.rank+" · "+r.evolution.xp+" XP";
        toast("已保存，可在派任务时引用","ok");
      }catch{toast("保存失败，请检查连接");}
    }
    else if(action==="devhub" && sendToDevHub && mission){
      const parts = [];
      if (mission.summary) parts.push("## 综合结论\n\n" + mission.summary);
      for (const m of (mission.members || [])) {
        if (m.output) {
          let sec = `## ${m.name}（${m.role || "成员"}）\n\n${m.output}`;
          const t = m.runtime?.tests;
          if (t && t.final) {
            sec += `\n\n### 实测验证结果\n- 状态：${t.final.ok ? "通过" : "失败"}（共运行 ${t.runs || 0} 次，重试 ${t.retries || 0} 次）\n- 摘要：${t.final.summary || ""}`;
          }
          if (m.runtime?.diff) {
            sec += `\n\n### 代码差异 (Diff)\n\`\`\`diff\n${m.runtime.diff.slice(0, 4000)}\n\`\`\``;
          }
          parts.push(sec);
        }
      }
      const body = parts.join("\n\n---\n\n") || mission.goal || "";
      const res = await sendToDevHub({
        kind: "knowledge_topic",
        mission_id: mission.id || "",
        title: `Hive 协作结论：${String(mission.goal || "未命名任务").slice(0, 120)}`,
        content: body,
        source_ref: `omni:hive:${mission.id || ""}`,
        diff_summary: `来自 ELARA Omni Hive 协作（模式：${mission.mode || "divide"}，成员：${(mission.members || []).length} 位）`,
      });
      if (res && res.handoff_id) {
        revision = "";
        poll(generation);
      }
    }
    else if(action==="again") sheet(mission);
    else if(action.startsWith("assign-")) sheet(lobby||!mission?null:mission,members[i]);
    else if(action.startsWith("merge-") && mission) openMergeDialog(mission.id, i);
    else if(action.startsWith("undo-merge-") && mission) undoMemberMerge(mission.id, Number(action.slice(11)));
    else if(action==="stop" && confirm("停止本次协作？已发出的模型请求可能仍会计费。")){
      const id=mission.id;
      b.disabled=true;
      try{
        const r=await api("/api/conversations/"+id+"/stop",{method:"POST",body:"{}"});
        if(!r.ok) throw Error();
        if(mission?.id===id){stopping=id;render();resume();}
      }catch{b.disabled=false;toast("未能停止，请检查连接");}
    }
  });

  async function undoMemberMerge(cid, idx){
    const ok=await openDialog({
      title:"撤回本次合入",
      body:"系统将先校验合入后原项目文件是否被你手工修改（若有修改会拒绝覆盖并报错），校验通过后恢复合入前的原文件并移除新增文件。",
      confirmText:"确认撤回",
      danger:true
    });
    if(!ok) return;
    try{
      const res=await api("/api/hive/merge/undo",{method:"POST",body:JSON.stringify({id:cid,member:idx,confirmed:true})});
      if(!res.ok) return toast(res.error||"撤回失败","err");
      toast("已撤回本次合入，恢复 "+res.count+" 份文件","ok");
      revision="";
      poll(generation);
    }catch{toast("撤回合入失败，请检查原项目状态","err");}
  }

  let folderCur="", folderParent="", folderOnPick=null;
  async function loadFolderDialog(targetPath){
    const cur=$("hv-folder-cur"), listBox=$("hv-folder-list"), warn=$("hv-folder-warn");
    warn.textContent="";
    listBox.innerHTML='<p class="hv-tip">正在读取目录…</p>';
    try{
      const q=targetPath?"?"+new URLSearchParams({path:targetPath}):"";
      const data=await api("/api/files"+q);
      if(data.error||data.kind!=="dir"){
        warn.textContent=data.error||"请选择文件夹路径";
        listBox.innerHTML="";
        return;
      }
      folderCur=data.path||"";
      folderParent=data.parent||"";
      cur.textContent=folderCur;
      const dirs=(data.entries||[]).filter(e=>e.is_dir);
      listBox.innerHTML=dirs.map(d=>
        '<button type="button" class="hv-folder-item" data-dir="'+esc(d.path)+'">📁 '+esc(d.name)+'</button>'
      ).join("")||'<p class="hv-tip">当前目录下没有子文件夹，可直接点下方「选用当前目录」。</p>';
      listBox.querySelectorAll("[data-dir]").forEach(btn=>{
        btn.onclick=()=>loadFolderDialog(btn.dataset.dir);
      });
    }catch{
      warn.textContent="无法读取目录，请检查主机连接。";
      listBox.innerHTML="";
    }
  }
  function openFolderPicker(startPath, onPick=null){
    const dlg=$("hv-folder-dialog");
    if(!dlg) return;
    folderOnPick=typeof onPick==="function"?onPick:null;
    dlg.showModal();
    loadFolderDialog(startPath||state.boot?.settings?.default_workspace||"");
  }
  window.__elaraOpenFolderPicker=openFolderPicker;
  if($("btn-hv-browse")) $("btn-hv-browse").onclick=()=>{
    openFolderPicker($("hv-source").value.trim(), null);
  };
  if($("hv-folder-up")) $("hv-folder-up").onclick=()=>{if(folderParent) loadFolderDialog(folderParent);};
  if($("hv-folder-close")) $("hv-folder-close").onclick=()=>{folderOnPick=null;$("hv-folder-dialog")?.close();};
  if($("hv-folder-pick")) $("hv-folder-pick").onclick=()=>{
    const pickedPath=folderCur;
    const cb=folderOnPick;
    folderOnPick=null;
    $("hv-folder-dialog")?.close();
    if(pickedPath){
      if(cb) cb(pickedPath);
      else {$("hv-source").value=pickedPath; updatePreflight();}
    }
  };

  async function loadSourcePresets(){
    const box=$("hv-source-presets");
    if(!box) return;
    try{
      const data=await api("/api/hive/project-presets");
      const items=data.presets||[];
      box.innerHTML=items.map(p=>
        '<button type="button" class="hv-preset-chip" data-src="'+esc(p.path)+'" title="'+esc(p.path)+'">'+esc(p.label)+'</button>'
      ).join("");
      box.querySelectorAll("[data-src]").forEach(btn=>{
        btn.onclick=()=>{$("hv-source").value=btn.dataset.src;updatePreflight();};
      });
    }catch{box.innerHTML="";}
  }

  let mergeState=null;
  async function openMergeDialog(cid, idx){
    const dlg=$("hv-merge-dialog");
    if(!dlg) return;
    $("hv-merge-meta").textContent="正在校验源项目基线并生成差异…";
    $("hv-merge-tests").innerHTML="";
    $("hv-merge-files").innerHTML="";
    $("hv-merge-diff").textContent="";
    $("hv-merge-warn").textContent="";
    $("hv-merge-confirm").disabled=true;
    mergeState=null;
    dlg.showModal();
    try{
      const p=await api("/api/hive/merge-preview?"+new URLSearchParams({id:cid,member:String(idx)}));
      if(p.error){$("hv-merge-warn").textContent=p.error;return;}
      mergeState={id:cid,member:idx,preview:p};
      $("hv-merge-meta").textContent="目标项目："+p.source+" · 成员："+(p.member?.name||"")+"（"+(p.member?.role||"")+"）";
      const t=p.member?.tests;
      if(t?.final){
        $("hv-merge-tests").innerHTML='<div class="cr-tests '+(t.final.ok?"ok":"fail")+'"><b>自动化测试报告</b>：'+
          (t.final.ok?"通过 ✓":"失败 ✕")+' · '+esc(t.final.summary||"")+'</div>';
      }else{
        $("hv-merge-tests").innerHTML='<div class="cr-tests">未运行自动化测试，请人工审阅下方差异后再确认合入。</div>';
      }
      const opLbl={added:"新增",modified:"修改",deleted:"删除"};
      $("hv-merge-files").innerHTML=(p.items||[]).map(it=>{
        const tag=it.conflict?'<span class="hv-tag-err">冲突：'+esc(it.conflict_reason)+'</span>':
          it.already_synced?'<span class="hv-tag-ok">原项目已一致</span>':
          '<span class="hv-tag-op">'+(opLbl[it.op]||it.op)+'</span>';
        const chkDisabled=it.conflict||it.already_synced?"disabled":"";
        const checked=!it.conflict&&!it.already_synced?"checked":"";
        return '<label class="hv-merge-row"><input type="checkbox" data-merge-file="'+esc(it.path)+'" '+checked+' '+chkDisabled+'><code>'+esc(it.path)+'</code>'+tag+'</label>';
      }).join("")||'<p class="hv-tip">未检测到可合入的文件变更。</p>';
      $("hv-merge-diff").textContent=p.diff||"（无可展示文本差异，或原项目已与工位一致）";
      if(p.conflicts?.length){
        $("hv-merge-warn").textContent="检测到 "+p.conflicts.length+" 处原项目基线冲突，请先处理原项目改动后再合入。";
      }
      $("hv-merge-confirm").disabled=!p.ok||p.pending_count===0;
    }catch{
      $("hv-merge-warn").textContent="预览差异失败，请检查主机连接。";
    }
  }
  if($("hv-merge-close")) $("hv-merge-close").onclick=()=>$("hv-merge-dialog")?.close();
  if($("hv-merge-confirm")) $("hv-merge-confirm").onclick=async e=>{
    if(!mergeState) return;
    const btn=e.currentTarget;
    const files=[...$("hv-merge-files").querySelectorAll("input[data-merge-file]:checked")].map(el=>el.dataset.mergeFile);
    if(!files.length){$("hv-merge-warn").textContent="请至少勾选 1 个文件";return;}
    btn.disabled=true;
    $("hv-merge-warn").textContent="";
    try{
      const res=await api("/api/hive/merge",{method:"POST",body:JSON.stringify({id:mergeState.id,member:mergeState.member,files,confirmed:true})});
      if(!res.ok){
        $("hv-merge-warn").textContent=res.error||"合入失败";
        btn.disabled=false;
        return;
      }
      $("hv-merge-dialog").close();
      toast("已安全合入 "+res.count+" 份文件到原项目","ok");
      revision="";
      poll(generation);
    }catch{
      $("hv-merge-warn").textContent="网络异常，请刷新确认原项目状态。";
      btn.disabled=false;
    }
  };

  function renderRecommendations(){
    const box=$("hv-recommend");
    if(!box) return;
    const recReady=recommendations.filter(r=>r.recommended && ready().some(a=>a.id===r.agent_id));
    if(!recReady.length){box.classList.add("hidden");box.innerHTML="";return;}
    box.classList.remove("hidden");
    box.innerHTML='<div class="hv-rec-head"><span><b>算法参考推荐</b>（与下方「当前已选」分开；高/中样本优先，低样本仅供参考，需你手动确认采用）</span>'+
      '<button type="button" class="act-pill soft" id="btn-hv-apply-rec" style="height:26px;font-size:12px;">采用推荐替换已选</button></div>'+
      '<div class="hv-rec-list">'+recReady.map(r=>{
        const confTag=r.confidence_label?' <span class="lab-conf-pill '+esc(r.confidence||"none")+'">'+esc(r.confidence_label)+'</span>':"";
        return '<span class="hv-rec-chip"><b>'+esc(r.name)+'</b> · '+r.rank_score+'分'+confTag+'（'+esc(r.reason)+'）</span>';
      }).join("")+'</div>';
    $("btn-hv-apply-rec").onclick=()=>{
      const recIds=new Set(recReady.map(r=>r.agent_id));
      for(const btn of $("hive-checks").querySelectorAll("[data-hive-id]")){
        btn.classList.toggle("active",recIds.has(btn.dataset.hiveId));
      }
      roleFields();
      toast("已按能力评分替换当前已选成员，请核对下方预检摘要后开始协作","ok");
    };
  }

  const picked=()=>[...$("hive-checks").querySelectorAll(".active")].map(b=>b.dataset.hiveId);
  let drafts={};
  function updatePreflight(){
    const box=$("hv-preflight-card");
    if(!box) return;
    const ids=picked();
    const list=ready();
    const recMap=Object.fromEntries(recommendations.map(r=>[r.agent_id,r]));
    const chosen=ids.map(id=>list.find(a=>a.id===id)).filter(Boolean);
    const goalTrim=($("hive-goal")?.value||"").trim();
    const goalOk=goalTrim.length>=2;
    const memberNames=chosen.length?chosen.map(a=>{
      const rc=recMap[a.id];
      const tag=rc?.confidence_label?` [${rc.confidence_label}]`:"";
      return a.name+(a.auth?.authenticated?"":"（未认证）")+tag;
    }).join("、"):"尚未选择";
    const recNames=recommendations.filter(r=>r.recommended&&list.some(a=>a.id===r.agent_id)).map(r=>`${r.name}(${r.rank_score}分)`).join("、");
    const recIdsSet=new Set(recommendations.filter(r=>r.recommended).map(r=>r.agent_id));
    const differsRec=recNames && (ids.length!==recIdsSet.size || ids.some(id=>!recIdsSet.has(id)));
    const src=$("hv-source")?.value.trim()||"";
    const wsDesc=src?`独立副本复制自 ${src.split(/[\\/]/).filter(Boolean).pop()||src}（不改原目录，合入需人工确认）`:"空白隔离工位目录（纯文本方案，不触碰本机源码）";
    const allowFiles=Boolean($("hv-files")?.checked && ids.includes("elara"));
    const permDesc=allowFiles?"ELARA 可读写隔离副本（最多 8 轮）；不开放系统终端":"纯文字协作（默认禁止文件写入与终端）";
    const routeMap={deepseek_account:"DeepSeek 官方账号额度",api_key:"自定义 API Key",local_free:"本地 Ollama ¥0"};
    const routeTxt=routeMap[state.boot?.settings?.billing_route||"deepseek_account"]||"官方账号额度";
    const extNames=chosen.filter(a=>!a.builtin).map(a=>a.name);
    const costDesc=extNames.length?`${routeTxt} + ${extNames.join("/")} 各自账号/积分（共 ${ids.length} 路并发）`:`${routeTxt}（${ids.length||0} 个工位）`;
    const outbound=src&&allowFiles?"任务说明 + 选定源码副本内容将发往对应模型服务商":"任务目标文本（及所选经验）将发往对应模型服务商";
    box.innerHTML='<div class="hv-preflight-title">📋 启动前预检摘要（核对已选与影响范围后再开始）</div>'+
      (!goalOk?'<div class="hv-goal-hint is-err" style="margin:0 0 6px;">⚠ 尚未填写协作目标（至少 2 字），填写后「确认开始协作」按钮才会解锁。</div>':"")+
      '<div class="hv-preflight-grid">'+
      '<div class="hv-pf-item" style="grid-column:1/-1;"><b>当前已选成员</b>'+esc(memberNames)+(differsRec?` <span style="color:var(--text-3);">（算法参考推荐：${esc(recNames)}，当前仍按你已选执行）</span>`:"")+'</div>'+
      '<div class="hv-pf-item"><b>工作区</b>'+esc(wsDesc)+'</div>'+
      '<div class="hv-pf-item"><b>权限边界</b>'+esc(permDesc)+'</div>'+
      '<div class="hv-pf-item"><b>外发内容</b>'+esc(outbound)+'</div>'+
      '<div class="hv-pf-item"><b>计费与费用预估</b>'+esc(costDesc)+'</div>'+
      '</div>';
  }
  function roleFields(){
    for(const el of $("hv-roles").querySelectorAll("input")) drafts[el.dataset.id]=el.value;
    const ids=picked();
    const goalTrim=($("hive-goal")?.value||"").trim();
    const goalOk=goalTrim.length>=2;
    const hint=$("hv-goal-hint");
    if(hint){
      if(!goalOk){
        hint.className="hv-goal-hint is-err";
        hint.textContent=goalTrim.length===0
          ?"必填 · 请先填写协作目标（至少 2 个字），填写后下方提交按钮自动解锁"
          :"目标过短 · 请至少填写 2 个字描述协作目标";
      }else{
        hint.className="hv-goal-hint is-ok";
        hint.textContent=`✓ 协作目标已填写（${goalTrim.length} 字）`;
      }
    }
    const auto=state.hiveMode==="command";
    $("hv-roles").hidden=auto;
    $("cr-cost").textContent=auto?"总指挥从候选中选人，运行 2 至 6 个子任务。另有规划和验收调用，计划无效时最多重试一次。":"每个工位执行一次。独立提案至少两人成功时，会额外调用模型汇总。";
    const single=!auto && ids.length===1 && ids[0]==="elara";
    $("hv-dual-wrap").hidden=!single;
    if(!single) $("hv-dual").checked=false;
    if($("hv-dual").checked) ids.push("elara:2");
    const roles=defaults[state.hiveMode]||[];
    $("hv-roles").innerHTML=ids.map((id,i)=>'<label>'+esc(ready().find(a=>a.id===id)?.name||"ELARA · 第二角色")+
      '<input class="clean-input" maxlength="120" data-id="'+esc(id)+'" placeholder="'+esc(ids.length===1?"独立完成整个目标":roles[i%roles.length]||"留空自动分配职责")+'" value="'+esc(drafts[id])+'"></label>').join("");
    const canRun=Boolean(ids.length && goalOk && !pending);
    $("btn-run-hive").disabled=!canRun;
    $("btn-run-hive").classList.toggle("btn-run-disabled",!canRun);
    $("btn-run-hive").textContent=!ids.length?"请先选择成员":(!goalOk?"请先填写协作目标":"确认开始协作 · "+ids.length+(auto?" 位候选":" 个工位"));
    updatePreflight();
  }
  function sheet(job=null,member=null){
    const team=member?[member]:job?.mode==="command"?job.candidates.map(agent_id=>({agent_id})):job?.members;
    const ids=team?.map(m=>m.agent_id||m.id);
    if(ids?.some(id=>!ready().some(a=>a.id===id))) return toast("有成员未就绪，请先在 Agent 中心检查");
    workspace=job?.workspace||state.boot?.settings?.default_workspace||"";
    $("hive-ws-pill").textContent=workspace||"默认工作区";
    $("hive-goal").value=job?.goal||"";
    if(job && member?.task) $("hive-goal").value+="\n单独执行："+member.task+
      (member.after||[]).map(j=>"\n前置交付："+job.members[j-1].output.slice(0,1800)).join("");
    $("hv-files").checked=false;
    cr.load(job);
    $("hv-dual").checked=ids?.length===2 && ids.every(id=>id==="elara");
    state.hiveMode=member?"divide":job?.mode||"divide";
    document.querySelectorAll(".hive-mode-card").forEach(c=>c.classList.toggle("active",c.dataset.hiveMode===state.hiveMode));
    $("hive-checks").innerHTML="";
    $("hv-roles").innerHTML="";
    drafts=Object.create(null);
    if(job) team.forEach((m,i)=>drafts[$("hv-dual").checked && i?"elara:2":m.agent_id]=m.role);
    const recMap=Object.fromEntries(recommendations.map(r=>[r.agent_id,r]));
    for(const a of ready()){
      const rec=recMap[a.id];
      const b=document.createElement("button");
      const isSelected=ids?ids.includes(a.id):a.builtin;
      b.className="eng-pill"+(isSelected?" active":"");
      b.dataset.hiveId=a.id;
      const suffix=rec?.bench_score!=null
        ?" · 实测"+Math.round(rec.bench_score)+"分"
        :(rec?.recommended && rec.confidence!=="low"?" · 参考推荐":(rec?.sample_count?" · n="+rec.sample_count:""));
      b.textContent=a.name+suffix;
      if(rec?.reason) b.title=`${rec.confidence_label||""} · ${rec.reason}`;
      b.onclick=()=>{b.classList.toggle("active");roleFields();};
      $("hive-checks").appendChild(b);
    }
    renderRecommendations();
    loadSourcePresets();
    roleFields();
    $("hive-sheet").classList.remove("hidden");
    $("hive-goal").focus();
  }
  $("hv-dual").onchange=roleFields;
  $("hive-goal")?.addEventListener("input", roleFields);
  $("hv-files")?.addEventListener("change", updatePreflight);
  $("hv-source")?.addEventListener("input", updatePreflight);
  $("btn-hive-sheet-close")?.addEventListener("click", ()=>$("hive-sheet").classList.add("hidden"));
  $("btn-hive-sheet-cancel")?.addEventListener("click", ()=>$("hive-sheet").classList.add("hidden"));
  document.querySelectorAll(".hive-mode-card").forEach(b=>b.addEventListener("click",()=>queueMicrotask(roleFields)));
  let pending=false;
  $("btn-run-hive").onclick=async()=>{
    const goal=$("hive-goal").value.trim(), agent_ids=picked();
    if(!goal) return toast("请填写目标");
    if(goal.length>12000) return toast("目标及引用材料合计不能超过 12000 字，请缩短后重试");
    if(pending || !agent_ids.length) return;
    const roles=Object.fromEntries([...$("hv-roles").querySelectorAll("input")].map(e=>[e.dataset.id,e.value.trim()]));
    pending=true;
    $("btn-run-hive").disabled=true;
    try{
      const data=await api("/api/hive/run",{method:"POST",body:JSON.stringify({
        goal,agent_ids,roles,file_tools:$("hv-files").checked&&agent_ids.includes("elara"),recipe_id:cr.choice(),source:$("hv-source").value.trim(),dual:$("hv-dual").checked,mode:state.hiveMode,workspace})});
      if(!data.conversation?.id) return toast(data.error||"派活失败");
      $("hive-sheet").classList.add("hidden");
      select(data.conversation.id);
      refresh().catch(()=>{});
    }catch{toast("未收到确认，请先查看协作记录，避免重复派活");}
    finally{pending=false;roleFields();}
  };
  return {show(){render(!members.length);history();resume();},pause,sheet,select};
};
