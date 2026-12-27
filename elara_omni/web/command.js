// The board renders persisted mission snapshots, never synthetic task progress.
window.createCommandRoom = function({$,esc,api,toast,state}){
  const palette=["#6385f6","#ec905b","#29b7a0","#ac78e8","#d4608c","#4597c5"];
  const identity=id=>({elara:0,dsh:1,claude:2,codex:3,opencode:4,gemini:5})[id]??
    Array.from(id).reduce((n,c)=>n+c.charCodeAt(0),0)%6;
  function walker(m,i,party){
    const id=(identity(m.agent_id||m.id)+party.slice(0,i).filter(x=>x.agent_id===m.agent_id).length)%6;
    return '<span class="cr-walker" style="--team:'+palette[id]+';--delay:'+(-i*.32)+'s" title="'+esc(m.name)+'">'+
      '<i class="cr-hat cap-'+id+'"></i><i class="cr-face"></i><i class="cr-shoe"></i><i class="cr-shoe right"></i></span>';
  }
  let current;
  function wires(){
    const grid=$("cr-tree"),svg=grid.querySelector("svg");
    if(!svg || !grid.offsetWidth) return;
    const start=grid.getBoundingClientRect();
    svg.setAttribute("width",0);
    svg.setAttribute("height",0);
    svg.setAttribute("width",grid.scrollWidth);
    svg.setAttribute("height",grid.scrollHeight);
    let html="";
    grid.querySelectorAll("[data-parents]").forEach(el=>{
      const q=el.getBoundingClientRect();
      for(const id of el.dataset.parents.split(",")){
        const prev=$("cr-node-"+id);
        if(!prev) continue;
        const p=prev.getBoundingClientRect();
        const x=p.right-start.left+grid.scrollLeft, y=(p.top+p.bottom)/2-start.top+grid.scrollTop;
        const X=q.left-start.left+grid.scrollLeft,Y=(q.top+q.bottom)/2-start.top+grid.scrollTop;
        const mid=(x+X)/2;
        html+='<path class="'+el.dataset.status+'" d="M'+x+' '+y+' C'+mid+' '+y+' '+mid+' '+Y+' '+X+' '+Y+'"/>'+
          '<path class="'+el.dataset.status+'" d="M'+(X-5)+' '+(Y-4)+'l5 4 -5 4"/>';
      }
    });
    svg.innerHTML=html;
  }
  const observer=new ResizeObserver(wires);
  observer.observe($("cr-tree"));
  function board(job,team,status){
    current=job;
    const room=$("cr-room"),tree=$("cr-tree"),panel=$("cr-panel");
    panel.hidden=!job;
    const all=job?.members||team;
    const moving=all.filter(m=>m.status==="running"||m.status==="busy");
    const gathering=job?.phase==="review"||job?.phase==="planning";
    const title=!job?"会议室 · 等待派活":job.phase==="planning"?"总指挥正在制定计划":job.phase==="review"?"会议室 · 成果验收":
      job.status==="running"?"交接走廊 · "+moving.length+" 个工位执行中":"会议室 · "+({done:"交付完成",failed:"任务失败",partial:"待复核",stopped:"已停止",interrupted:"已中断"}[job.status]||"已结束");
    room.className=gathering?"gathering":moving.length?"commuting":"";
    const party=gathering?[{agent_id:"elara",name:"总指挥"},...all]:moving.length?moving:all;
    room.innerHTML='<strong>'+title+'</strong><div class="cr-path">'+party.slice(0,6).map(walker).join("")+'</div>';
    if(!job){tree.replaceChildren();return;}
    const prev=tree.scrollLeft;
    const depths=[0],layers=[];
    const waiting=job.phase==="planning";
    const root=job.mode==="command"?"总指挥":"协作目标";
    layers[0]=['<b class="cr-root" id="cr-node-0">'+root+'<small>'+(waiting?"规划中":job.mode==="command"?"自动拆解":"手动分配")+'</small></b>'];
    const parents=new Set();
    all.forEach((m,i)=>{
      const deps=m.after?.length?m.after:[0];
      deps.forEach(j=>parents.add(j));
      const d=1+Math.max(...deps.map(j=>depths[j]));
      depths.push(d);
      (layers[d]??=[]).push('<button id="cr-node-'+(i+1)+'" data-hv="seat-'+i+'" data-status="'+m.status+'" data-parents="'+deps.join(",")+'"><b>'+(i+1)+" · "+esc(m.name)+'</b><small>'+esc(m.role)+'</small>'+status(m)+'</button>');
    });
    if(all.length && job.mode!=="divide"){
      const last=all.map((m,i)=>i+1).filter(i=>!parents.has(i));
      const label=job.mode==="command"?"验收":"汇总";
      const end=job.audit?(job.audit.passed?"通过":"待改进"):job.summary?"已完成":job.phase==="review"?"进行中":job.status==="running"?"待开始":"未完成";
      layers.push(['<b class="cr-root" data-status="'+(job.audit||job.summary?"done":job.phase==="review"?"running":"queued")+'" data-parents="'+last.join(",")+'">'+label+'<small>'+end+'</small></b>']);
    }
    tree.innerHTML='<svg aria-hidden="true"></svg>'+layers.map(l=>'<div>'+l.join("")+'</div>').join("");
    tree.scrollLeft=prev;
    requestAnimationFrame(wires);
    $("cr-save").hidden=!["partial","done"].includes(job.status);
    const a=job.audit;
    $("cr-audit").innerHTML=a?'<div class="cr-grade"><strong>'+a.score+'<small> / 100</small></strong><span>模型验收 · '+(a.passed?"通过":"待改进")+'</span></div>'+
      Object.entries({coverage:"覆盖 40%",evidence:"证据 40%",usability:"可用性 20%"}).map(([k,v])=>'<div>'+v+'<meter min="0" max="100" value="'+a.scores[k]+'"></meter>'+a.scores[k]+'</div>').join("")+'<p>'+esc(a.feedback)+'</p>':"";
    $("cr-method").textContent=job.recipe?"本轮使用 · "+job.recipe.name+" v"+job.recipe.version:"";
  }
  function info(m, idx=-1, job=null){
    const stats=m.runtime;
    const result=stats?'<p>工具 '+stats.steps.length+' 次 · 回读 '+stats.verified+' 份 · '+(stats.strategy==="assisted"?"辅助复读":"标准执行")+'</p><p>'+stats.steps.map(s=>esc(s.tool)+(s.ok?" ✓":" ×")).join("　")+'</p>':"";
    const t=stats?.tests;
    let testBox="";
    if(t){
      const base=t.baseline?(t.baseline.ok?"基线通过":"基线失败"):"无基线";
      const fin=t.final?(t.final.ok?"终验通过 ✓":"终验失败 ✕"):"未终验";
      const cls=t.final?(t.final.ok?"ok":"fail"):"";
      const retry=t.retries?" · 自动修复重试 "+t.retries+" 次":"";
      testBox='<div class="cr-tests '+cls+'"><b>实测验证</b>：'+base+' → '+fin+'（共跑 '+(t.runs||0)+' 次'+retry+'）'+
        (t.final?.summary?'<br>'+esc(t.final.summary):"")+'</div>';
    }
    const inh=Array.isArray(m.inherited)?m.inherited:[];
    const inhConf=Array.isArray(m.inherited_conflicts)?m.inherited_conflicts:[];
    const opName=op=>({added:"新增",modified:"修改",deleted:"删除"}[op]||op);
    const inhBox=(inh.length||inhConf.length)?'<div class="cr-inherited"><b>上游文件交接</b>：已继承 '+inh.length+' 份改动文件'+
      (inh.length?'<br>'+inh.slice(0,12).map(x=>'任务 '+x.from_task+' '+opName(x.op)+' '+esc(x.path)).join("<br>"):"")+
      (inhConf.length?'<div class="cr-inh-warn">⚠ 上游并行冲突 '+inhConf.length+' 处（已保留靠前任务版本）：'+inhConf.map(c=>esc(c.path)).join("、")+'</div>':"")+'</div>':"";
    const diffTxt=m.diff_preview||stats?.diff||"";
    const diffBox=diffTxt?'<details class="cr-diff"><summary>查看代码差异 (Diff)</summary><pre>'+esc(diffTxt)+'</pre></details>':"";
    const mergedBadge=m.merged?(m.merged.undone_at
      ?'<div class="cr-merged undone">↩ 已撤回合入（'+esc(m.merged.undone_at.replace("T"," "))+'）</div>'
      :'<div class="cr-merged"><span>✓ 已合入原项目 · '+m.merged.count+' 份（'+esc((m.merged.at||"").replace("T"," "))+'）</span>'+
        (m.merged.backup_id&&idx>=0?'<button class="hv-undo-btn" data-hv="undo-merge-'+idx+'">撤回合入</button>':"")+'</div>'):"";
    const canMerge=!!(job?.source && m.room && idx>=0 && m.change_count>0 && m.status!=="running" && m.status!=="queued");
    const mergeBtn=canMerge?'<button class="hv-merge-btn" data-hv="merge-'+idx+'">预览差异并合入原项目</button>':"";
    return result+testBox+inhBox+diffBox+mergedBadge+(m.task?'<p>'+esc(m.task)+'</p>':"")+(m.after?.length?'<p>接收任务 '+m.after.join("、")+' 的交付</p>':"")+
      (m.room?'<div class="cr-folder">独立目录<code>'+esc(m.room)+'</code>'+
        (m.changes?.length?"文件变更 · "+(m.change_count??"待核实")+"<br>"+m.changes.map(esc).join("<br>"):"未检测到可列出的源文件变更")+mergeBtn+'</div>':"");
  }
  $("cr-save").onclick=()=>{
    if(!current) return;
    $("cr-warning").textContent="";
    $("cr-name").value=current.recipe?.name||current.goal.slice(0,24);
    $("cr-instructions").value=current.members.filter(m=>m.status==="done").map((m,i)=>(i+1)+". "+m.role+" · "+(m.task||"交付可核查的结果")).join("\n").slice(0,1200);
    $("cr-dialog").dataset.id=current.id;
    $("cr-dialog").showModal();
  };
  $("cr-confirm").onclick=async e=>{
    const b=e.currentTarget; b.disabled=true;
    try{
      const res=await api("/api/hive/recipes",{method:"POST",body:JSON.stringify({id:$("cr-dialog").dataset.id,
        name:$("cr-name").value,method:$("cr-instructions").value})});
      if(!res.recipe){$("cr-warning").textContent=res.error;return;}
      $("cr-dialog").close();
      toast("技能已保存 · v"+res.recipe.version,"ok");
    }catch{$("cr-warning").textContent="未保存，请检查连接";}finally{b.disabled=false;}
  };
  $("cr-close").onclick=()=>$("cr-dialog").close();
  let recipes=[],lessons=[],selected="",libraryGeneration=0;
  function library(){
    const q=$("cr-query").value.trim().toLowerCase();
    const terms=($("hive-goal").value.toLowerCase().match(/[a-z0-9]{2,}|[\u4e00-\u9fff]+/g)||[])
      .flatMap(t=>t.length>2?[t,...Array.from(t.slice(1),(_,i)=>t.slice(i,i+2))]:[t]);
    const match=t=>t.toLowerCase().includes(q);
    const weight=t=>terms.reduce((v,w)=>v+Number(t.toLowerCase().includes(w)),0);
    const rows=$("cr-options");
    const ranked=[...recipes.map(r=>({...r,text:r.name+" "+r.method})),...lessons.map(l=>({...l,text:l.lesson}))];
    const matching=ranked.filter(r=>match(r.text+(r.version?" v"+r.version:""))).map(r=>({...r,rank:weight(r.text)})).sort((a,b)=>b.rank-a.rank);
    rows.replaceChildren();
    $("cr-chosen").textContent=recipes.find(r=>r.id===selected)?.name||"未选技能";
    for(const item of matching){
      const row=document.createElement("div");
      const b=document.createElement("button");
      b.textContent=(item.rank?"相关 · ":"")+(item.lesson?"引用经验 · "+item.lesson:
        (selected===item.id?"取消 · ":"选用 · ")+item.name+" v"+item.version+"　验收通过 "+item.passed+"/"+item.uses+"\n"+item.method);
      b.onclick=()=>{
        if(item.lesson){
          const input=$("hive-goal");
          const note="参考经验："+item.lesson;
          if(!input.value.includes(note)) input.value=(input.value.trim()+"\n"+note).trim();
        }else selected=selected===item.id?"":item.id;
        library();
      };
      row.appendChild(b);
      if(!item.lesson){
        const remove=document.createElement("button");
        remove.textContent="删除";
        remove.onclick=async()=>{
          if(!confirm("删除这一版技能？已有的任务记录会保留。")) return;
          const data=await api("/api/hive/recipes/"+item.id,{method:"DELETE"});
          if(data.ok){recipes=recipes.filter(r=>r.id!==item.id);if(selected===item.id)selected="";library();}
        };
        row.appendChild(remove);
      }
      rows.appendChild(row);
    }
    if(!matching.length) rows.textContent="没有匹配项。可从已完成任务提炼技能。";
  }
  async function load(job){
    const g=++libraryGeneration;
    selected="";recipes=[];lessons=[];$("cr-query").value="";
    $("hv-lessons").open=false;
    $("hv-source").value=job?.source||"";
    library();
    try{
      const data=await api("/api/hive/recipes");
      if(g!==libraryGeneration) return;
      recipes=data.recipes||[];lessons=data.lessons||[];
      selected=recipes.find(r=>r.id===job?.recipe?.id)?.id||"";
      library();
    }catch{toast("未能载入技能库");}
  }
  $("cr-query").oninput=library;
  $("hive-goal").addEventListener("input",()=>{if($("hv-lessons").open)library();});
  $("hv-lessons").ontoggle=library;
  return {board,identity,info,load,choice:()=>selected};
};

window.createStation=function({$,state,esc,api,setView,hive,selectConversation,isHealthy,toast,resolveDevhubUrl}){
  const routes={deepseek_account:"官方账号",api_key:"API 密钥",local_free:"本地 Ollama"};
  const route=()=>routes[state.boot?.settings?.billing_route]||"官方账号";
  const model=()=>{
    const all=state.boot?.channels||[];
    const c=state.boot?.settings?.billing_route==="local_free"?all.find(x=>x.kind==="ollama"):
      all.find(x=>x.id===state.boot?.active_channel_id);
    return c?.model||"尚未指定";
  };
  function stats(){
    const boot=state.boot;
    if(!boot)return;
    const agents=boot.agents.filter(isHealthy);
    const authed=agents.filter(a=>a.auth?.authenticated);
    const omniPend=boot.pending_approvals?.length||0;
    const dhPend=boot.devhub?.available?Number(boot.devhub.pending_approvals||0):0;
    const permLbl={confirm_writes:"写前确认",auto_safe:"安全自动",read_only:"仅只读"}[boot.settings?.permission_mode||"confirm_writes"]||"写前确认";
    const nowHm=new Date().toTimeString().slice(0,5);
    $("st-count").textContent=`${authed.length} / ${agents.length}`;
    $("st-agents").textContent=`已认证可直接派活 ${authed.length} 位 · 共装 ${agents.length} 位（${nowHm} 更新）`;
    $("st-approvals").textContent=omniPend+dhPend;
    if($("st-approvals-sub")){
      $("st-approvals-sub").textContent=
        omniPend&&dhPend?`Omni ${omniPend} · DevHub ${dhPend} ↗`:
        dhPend?`DevHub 待审 ${dhPend} 项 ↗`:
        omniPend?`Omni 待确认 ${omniPend} 项 ↗`:"当前全部已处理";
    }
    const sum=window.__elaraActiveSummary?.();
    if(sum){
      $("st-model").textContent=sum.engineName;
      $("st-model-id").textContent=`${sum.modelName} · ${sum.billingShort} · ${permLbl}`;
      $("st-title").textContent=(state.activeConv?.title||"新对话").slice(0,48);
      $("st-route").textContent=`${sum.billingShort} · ${permLbl}`;
      $("st-channel").textContent=`当前生效：${sum.engineName} / ${sum.modelName}（${sum.billingShort}）`;
    }else{
      $("st-model").textContent=route();
      $("st-model-id").textContent=`${model()} · 权限：${permLbl}`;
      $("st-title").textContent=(state.activeConv?.title||"新对话").slice(0,48);
      $("st-route").textContent=`${route()} · ${model()} · ${permLbl}`;
      $("st-channel").textContent=route()+"　/　"+model();
    }
    $("st-activity").innerHTML=boot.conversations.slice(0,5).map(c=>
      '<button data-cid="'+esc(c.id)+'"><b>'+esc(c.title)+'</b><small>'+esc(c.updated_at.slice(5,16).replace("T"," "))+'　›</small></button>').join("")||"<p>从一条新对话开始。</p>";
    const tb=$("st-today-box");
    if(tb){
      const active=(boot.plans||[]).filter(p=>p.status!=="done").map(p=>{
        let m={}; try{if(String(p.notes||"").startsWith("{"))m=JSON.parse(p.notes);}catch{}
        return {id:p.id,title:p.title,kind:m.kind||"task",time:m.due_time||"",bucket:m.bucket||"inbox"};
      }).filter(x=>x.kind==="task").slice(0,5);
      tb.innerHTML=active.length
        ? active.map(x=>'<button data-open-pln="1"><b>'+esc(x.title)+'</b>'+(x.time?'<span class="st-today-time">'+esc(x.time)+'</span>':'<small>'+(x.bucket==="evening"?"今晚":x.bucket==="today"?"今天":"收件箱")+'</small>')+'</button>').join("")
        : "<p>今天日程很清爽，点右上角记一条自然语言规划。</p>";
    }
  }
  async function home(){
    stats();
    try{
      const [d,r]=await Promise.all([api("/api/hive/dashboard"),api("/api/hive/recipes")]);
      const hiveCnt=Number(d.running_hive_count??(d.recent||[]).filter(m=>m.status==="running").length);
      const singleCnt=Array.isArray(d.active_runs)?d.active_runs.filter(x=>!x.is_hive).length:0;
      const syncAt=d.checked_at||new Date().toTimeString().slice(0,8);
      $("st-live").textContent=String(hiveCnt);
      if($("st-live-sub")){
        $("st-live-sub").textContent=singleCnt
          ? `蜂巢 ${hiveCnt} · 另 ${singleCnt} 单会话（${syncAt}）↗`
          : `蜂巢口径 · ${syncAt} 同步 ↗`;
      }
      const skillTotal=(state.boot?.skills?.length||0)+(r.recipes?.length||0);
      $("st-skills").textContent=String(skillTotal);
      $("st-feed").innerHTML=d.recent.slice(0,4).map(t=>'<button data-mission="'+esc(t.id)+'"><b>'+esc(t.title.slice(5))+'</b><small>'+
        ({done:"已完成",partial:"待复核",failed:"失败",running:"执行中",stopped:"已停止",interrupted:"已中断"}[t.status]||"已归档")+'　›</small></button>').join("")||
        "<p>派出第一项任务后，交付记录会出现在这里。</p>";
    }catch{$("st-feed").textContent="暂时无法读取协作记录";}
  }
  function launch(goal=""){
    setView("hive"); hive.sheet();
    $("hive-goal").value=goal;
    document.querySelector('[data-hive-mode="command"]').click();
  }
  $("st-send").onclick=()=>launch($("st-goal").value.trim());
  $("st-transfer").onclick=()=>launch($("composer-input").value.trim());
  $("st-chat").onclick=()=>$("btn-new-chat").click();
  $("st-refresh").onclick=()=>$("btn-top-action").click();
  $("st-work").onclick=()=>setView("hive");
  $("st-route").onclick=()=>{if(window.__elaraOpenModelSheet)window.__elaraOpenModelSheet();else setView("apihub");};
  $("st-team").onclick=()=>setView("agents");
  $("st-billing").onclick=()=>setView("apihub");
  $("st-activity").onclick=e=>{
    const id=e.target.closest("[data-cid]")?.dataset.cid;
    if(id){setView("chat");selectConversation(id);}
  };
  $("st-feed").onclick=e=>{
    const id=e.target.closest("[data-mission]")?.dataset.mission;
    if(id){setView("hive");hive.select(id);}
  };
  $("st-approval").onclick=()=>{
    const a=state.boot?.pending_approvals?.[0];
    const dhPend=state.boot?.devhub?.available?Number(state.boot.devhub.pending_approvals||0):0;
    if(a?.conv_id){setView("chat");selectConversation(a.conv_id);}
    else if(dhPend>0 && resolveDevhubUrl){window.open(resolveDevhubUrl("/ai/approvals/"),"_blank","noopener");}
    else toast("暂无待处理的审批");
  };
  $("st-skills-link").onclick=()=>{launch();$("hv-lessons").open=true;};
  $("st-plans-link")?.addEventListener("click",()=>setView("companion"));
  $("st-today-box")?.addEventListener("click",e=>{if(e.target.closest("[data-open-pln]"))setView("companion");});
  function filter(){
    const q=$("st-search").value.trim().toLowerCase();
    let n=0;
    for(const el of $("hub-channels-wrap").children){
      const ok=el.innerText.toLowerCase().includes(q)||el.textContent.toLowerCase().includes(q);
      el.classList.toggle("hidden",!ok);
      if(ok)n++;
    }
    $("st-found").textContent=n+" 个渠道";
  }
  $("st-search").oninput=filter;
  return {stats,home,filter};
};
