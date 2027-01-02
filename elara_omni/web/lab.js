// Keep observed execution, multi-suite benchmarks, A/B policy compare and recommendations clear.
window.createCapabilityLab=function({$,api,esc,toast,openDialog,state,openConversation}){
  const lab=$("agent-lab");
  let agents=[],data=null,epoch=0,timer,posting=false,suite="files-v1",loadedAt="";
  const selected=new Set();
  const names={auto:"自动调整",standard:"标准执行",assisted:"辅助复读"};
  const stratLabels={standard:"标准",assisted:"辅助",cli:"CLI",auto:"自动"};
  const active=()=>state.view==="agents"&&!document.hidden;
  const noResult=x=>({stopped:"已停止",timeout:"已超时",error:"调用异常"}[x.status]||"无结果");
  function note(msg){$("lab-note").textContent=msg;}
  function trials(a){return data.history[a.id]?.trials||[];}
  function suiteInfo(id=suite){
    return data?.suites?.[id]||{id,name:id,description:"",checks:data?.checks||{}};
  }
  function measured(a,s=suite){return trials(a).find(t=>t.score!=null && (t.suite||"files-v1")===s);}
  function fmtCost(cost,route){
    if(route==="local_free"||cost===0) return "¥0 本地";
    if(typeof cost==="number") return "≈¥"+(cost<0.001?cost.toFixed(5):cost.toFixed(4));
    return "";
  }
  function fmtTokens(tok){
    const n=tok?.total||0;
    if(!n) return "";
    return n>=1000?(n/1000).toFixed(1)+"k tok":n+" tok";
  }
  function rate(history){
    const chat=history.chat||{},hive=history.hive||{};
    const n=(chat.done||0)+(hive.done||0),fail=(chat.error||0)+(hive.failed||0);
    return {n,fail,total:n+fail,stopped:(chat.stopped||0)+(hive.stopped||0)+(hive.interrupted||0)};
  }
  function syncSuiteSelect(){
    const sel=$("lab-suite");
    if(!sel||!data?.suites) return;
    const keys=Object.keys(data.suites);
    if(!keys.includes(suite)) suite=data.suite||keys[0]||"files-v1";
    if(sel.options.length!==keys.length){
      sel.innerHTML=keys.map(k=>'<option value="'+esc(k)+'">'+esc(data.suites[k].name)+'</option>').join("");
    }
    sel.value=suite;
    const info=suiteInfo(suite);
    if($("lab-suite-desc")) $("lab-suite-desc").textContent=info.description||"";
  }
  function renderComparison(){
    const box=$("lab-ab");
    if(!box) return;
    const ab=data?.policy_comparison;
    if(!ab||!ab.pairs){box.innerHTML="";return;}
    const card=(title,s)=>{
      if(!s) return "";
      const cost=s.total_cost_cny===0?"¥0 本地":typeof s.total_cost_cny==="number"?"≈¥"+s.total_cost_cny.toFixed(4):"--";
      return '<div class="lab-ab-card"><b>'+title+'</b><div class="lab-ab-grid">'+
        '<span><em>通过率</em><strong>'+s.pass_rate+'%</strong></span>'+
        '<span><em>均分</em><strong>'+s.avg_score+'</strong></span>'+
        '<span><em>均耗时</em><strong>'+(s.avg_ms/1000).toFixed(1)+'s</strong></span>'+
        '<span><em>估算费用</em><strong>'+cost+'</strong></span>'+
        '</div></div>';
    };
    const rows=(ab.recent||[]).map(r=>
      '<div class="lab-trial"><span>#'+esc(r.batch)+' · '+esc(suiteInfo(r.suite).name)+'</span><b>标准 '+
      r.standard_score+'分 ('+(r.standard_ms/1000).toFixed(1)+'s) vs 辅助 '+
      r.assisted_score+'分 ('+(r.assisted_ms/1000).toFixed(1)+'s)</b></div>'
    ).join("");
    box.innerHTML='<div class="lab-ab-wrap"><h3>标准 vs 辅助策略固定题集对照（'+ab.pairs+' 组同题）</h3>'+
      '<div class="lab-ab-pair">'+card("标准执行",ab.standard)+card("辅助复读",ab.assisted)+'</div>'+rows+'</div>';
  }
  function policy(){
    const p=data.policy;
    const recent=p.recent||[];
    const count=k=>recent.reduce((sum,r)=>sum+r[k],0);
    $("lab-profile").textContent=p.model+" · "+names[p.active];
    $("lab-runtime").innerHTML='<div class="lab-totals">'+[
      [recent.length,"工具任务"],[count("verified"),"回读文件"],[count("assists"),"辅助复读"],[count("recovered"),"已纠正操作"]
    ].map(([v,text])=>'<span><b>'+v+'</b>'+text+'</span>').join("")+'</div>'+
      '<p>最近 12 次对话、蜂巢和内置实测的文件操作任务，按主机路由和模型分别统计。自动调整仅改变工具出错后的读取行为。</p>'+
      '<div class="lab-actions">'+Object.entries(names).map(([k,n])=>'<button data-policy="'+k+'" aria-pressed="'+(p.mode===k)+'">'+n+'</button>').join("")+
      '<button data-policy="reset">重置</button></div>'+
      '<p>最近六次中有两次未纠正，开启辅助复读。三次出错都没恢复，或连续六次无错误，回到标准执行。手动模式保持固定。</p>'+
      (p.changes.length?p.changes.map(c=>'<p>'+esc(c.at.replace("T"," "))+' · '+esc(c.reason)+'</p>').join(""):"<p>尚无自动切换记录。</p>");
  }
  function render(){
    if(!data)return;
    syncSuiteSelect();
    const job=data.job, busy=!!job.running;
    const curSuite=suiteInfo(suite);
    const checksMap=curSuite.checks||data.checks||{};
    const recById=Object.fromEntries((data.recommendations||[]).map(r=>[r.agent_id,r]));
    const open=new Set([...lab.querySelectorAll("details[data-member][open]")].map(d=>d.dataset.member));
    const available=agents.filter(a=>a.installed&&!a.installing&&!a.running_count);
    const latest=agents.map(a=>measured(a,suite)).filter(Boolean);
    $("lab-meta").textContent=agents.filter(a=>a.installed).length+" 位已安装 · "+latest.length+" 位有「"+curSuite.name+"」实测"+(loadedAt?" · "+loadedAt+" 同步":"");
    $("lab-stop").hidden=!busy;
    $("lab-stop").disabled=!!job.stopping;
    $("lab-all").disabled=busy||posting||!available.length;
    $("lab-run").disabled=busy||posting||!selected.size;
    if($("lab-suite")) $("lab-suite").disabled=busy||posting;
    if($("lab-compare")) $("lab-compare").disabled=busy||posting;
    $("lab-run").textContent=selected.size?"实测已选 "+selected.size+" 位":"选择后实测";
    $("lab-all").textContent=available.length>0&&available.every(a=>selected.has(a.id))?"清空选择":"全选空闲";
    const totalSteps=job.total||job.ids?.length||0;
    const stratTag=job.current_strategy?"（"+(stratLabels[job.current_strategy]||job.current_strategy)+"）":"";
    note(busy?(job.stopping?"正在停止，等待当前调用返回…":"正在测评 · "+(agents.find(a=>a.id===job.current)?.name||"准备中")+stratTag+"　"+job.finished+" / "+totalSteps):
      job.error||(job.cancelled?"上次测评已停止":job.id?"上次测评结束 · "+job.finished+" 项完成":"只读取已有记录，未开始新的模型调用。"));
    const ref=agents.find(a=>a.builtin);
    const refRows=ref?trials(ref):[];
    $("lab-rows").innerHTML=agents.map(a=>{
      const h=data.history[a.id]||{},r=rate(h),t=measured(a,suite),items=trials(a);
      const last=items.find(x=>(x.suite||"files-v1")===suite)||items[0],id=esc(a.id);
      const rec=recById[a.id];
      const stateText=!a.installed?"未安装":a.installing?"安装中":job.current===a.id?"测评中":a.running_count?"执行中":"已安装";
      const rateText=r.total?r.n+"/"+r.total+" 次完成":"暂无任务";
      const pending=last&&last.score==null&&(last.suite||"files-v1")===suite?(noResult(last)):"";
      const score=t?t.score+" 分":"待实测";
      const peer=t&&!a.builtin&&refRows.find(x=>x.batch===t.batch&&(x.suite||"files-v1")===(t.suite||"files-v1")&&x.score!=null);
      const gaps=peer?Object.keys(checksMap).filter(k=>t.checks[k]&&!peer.checks[k]).map(k=>checksMap[k]):[];
      const hints=Object.entries(h.hints||{}).map(([label,count])=>esc(label)+" "+count).join(" · ");
      const recBadge=rec?.recommended
        ?'<span class="lab-rec-pill">推荐 · '+rec.rank_score+'</span>'+(rec.confidence_label?'<span class="lab-conf-pill '+esc(rec.confidence||"none")+'">'+esc(rec.confidence_label)+'</span>':"")
        :(rec?.confidence_label?'<span class="lab-conf-pill '+esc(rec.confidence||"none")+'">'+esc(rec.confidence_label)+'</span>':"");
      const basisTag=rec?.basis_type==="benchmark"?"专项实测":(rec?.basis_type==="history_only"?"仅历史统计":"待专项实测");
      const otherSuites=Object.keys(data.suites||{}).filter(k=>k!==suite).map(k=>{
        const mt=measured(a,k);
        return mt?'<span class="lab-suite-chip">'+esc(suiteInfo(k).name.split(" · ")[0])+" "+mt.score+"分</span>":"";
      }).filter(Boolean).join("");
      const history=items.slice(0,10).map(x=>{
        const st=stratLabels[x.strategy]||"";
        const tok=fmtTokens(x.tokens);
        const cost=fmtCost(x.cost_cny,x.route);
        const extras=[suiteInfo(x.suite||"files-v1").name.split(" · ")[0],st,tok,cost].filter(Boolean).join(" · ");
        return '<div class="lab-trial"><span>'+esc(x.date.replace("T"," "))+" · #"+esc(x.batch.slice(-5))+' · '+esc(x.model)+(extras?" · "+esc(extras):"")+'</span><b>'+
          (x.score==null?(x.hint?esc(x.hint):noResult(x)):x.score+" 分"+(x.status==="incomplete"?" · 执行异常":""))+
          '　'+(x.ms/1000).toFixed(1)+' 秒</b></div>';
      }).join("");
      const latestConv=(state.boot?.conversations||[]).find(c=>(c.agent_id||"elara")===a.id);
      const sourceLine=t
        ? `数据来源：专项基准实测（最近记录 ${t.date.replace("T"," ")}）`
        : (r.total ? `数据来源：日常/蜂巢历史统计（共 ${r.total} 次，尚未跑专项实测）` : "数据来源：暂无专项实测与历史任务");
      const convJumpHtml=latestConv && openConversation
        ? `<div style="margin:4px 0 6px;"><button type="button" class="busy-jump-btn" data-lab-conv="${esc(latestConv.id)}">查看最近执行记录「${esc(String(latestConv.title||"对话").slice(0,20))}」↗</button></div>`
        : "";
      return '<div class="lab-line"><input type="checkbox" aria-label="选择 '+esc(a.name)+'" data-pick="'+id+'" '+
        (selected.has(a.id)?"checked ":"")+(!a.installed||a.running_count||a.installing||busy||posting?"disabled":"")+'>'+
        '<details data-member="'+id+'" '+(open.has(a.id)?"open":"")+'><summary><div><b>'+esc(a.name)+'</b>'+recBadge+'<small>'+stateText+' · '+basisTag+' · '+rateText+(rec?.reason?" · "+esc(rec.reason):"")+'</small></div>'+
        '<div class="lab-bar" title="当前题集最近一次有效实测"><i style="width:'+(t?t.score:0)+'%"></i></div><span class="lab-score">'+(pending||score)+'</span></summary>'+
        '<div class="lab-body"><p><b>'+esc(sourceLine)+'</b>'+(loadedAt?' · '+esc(loadedAt)+' 核对':"")+'</p>'+convJumpHtml+
        '<p>普通任务完成 '+(h.chat?.done||0)+' · 蜂巢工位完成 '+(h.hive?.done||0)+' · 失败 '+r.fail+' · 停止或中断 '+r.stopped+'</p>'+
        (otherSuites?'<div class="lab-other-suites">其他题型：'+otherSuites+'</div>':"")+
        (hints?'<p>后台错误线索（按关键词归类） · '+hints+'</p>':"")+
        (t?'<p>当前题集（'+esc(curSuite.name)+'）最近可评分结果 · '+score+(t.status==="incomplete"?" · 进程未正常完成":"")+'</p><div class="lab-checks">'+Object.entries(checksMap).map(([key,name])=>'<span class="'+(t.checks[key]?"pass":"miss")+'">'+(t.checks[key]?"✓ ":"× ")+esc(name)+'</span>').join("")+'</div>':"<p>当前题集尚无可评分交付。</p>")+
        (gaps.length?'<p>同批 ELARA 还需改进 · '+esc(gaps.join("、"))+'</p>':"")+
        (pending==="调用异常"?"<p>请检查工具登录状态、访问权限及模型额度。</p>":"")+history+'</div></details></div>';
    }).join("");
    renderComparison();
    policy();
  }
  function pause(){clearTimeout(timer);epoch++;}
  async function load(){
    pause();
    const seq=epoch;
    if(!active())return;
    try{
      const snapshot=await api("/api/agents/capabilities");
      if(!active()||seq!==epoch)return;
      if(snapshot.error||!snapshot.policy)throw Error();
      if(data?.job.running&&!snapshot.job.running){
        const roster=await api("/api/agents");
        if(!active()||seq!==epoch)return;
        if(roster.agents)agents=roster.agents;
      }
      data=snapshot;loadedAt=new Date().toTimeString().slice(0,8);render();
      if(data.job.running)timer=setTimeout(load,2300);
    }catch{
      if(seq===epoch){note("测评信息暂时不可用，正在重连。");timer=setTimeout(load,8000);}
    }
  }
  async function post(path,body){
    if(posting)return;
    posting=true;pause();render();
    try{
      const result=await api("/api/agents/"+path,{method:"POST",body:JSON.stringify(body)});
      if(result.error)toast(result.error);
    }catch{toast("连接中断，请先刷新确认状态");}
    finally{posting=false;load();}
  }
  lab.addEventListener("click",e=>{
    const jb=e.target.closest("[data-lab-conv]");
    if(jb && openConversation){
      e.preventDefault();
      openConversation(jb.dataset.labConv);
    }
  });
  lab.onchange=e=>{
    if(e.target.id==="lab-suite"){
      suite=e.target.value||"files-v1";
      render();
      return;
    }
    const id=e.target.dataset.pick;
    if(id){if(e.target.checked)selected.add(id);else selected.delete(id);render();}
  };
  $("lab-all").onclick=()=>{
    const ready=agents.filter(a=>a.installed&&!a.installing&&!a.running_count);
    const clear=ready.every(a=>selected.has(a.id));
    selected.clear();
    if(!clear)ready.slice(0,12).forEach(a=>selected.add(a.id));
    render();
  };
  $("lab-run").onclick=async()=>{
    const ids=[...selected];
    if(!ids.length||ids.length>12)return toast("每批请选择 1 至 12 位成员");
    const cmp=!!$("lab-compare")?.checked;
    const info=suiteInfo(suite);
    const ok=await openDialog({
      title:"运行「"+info.name+"」实测",
      body:"依次调用 "+agents.filter(a=>selected.has(a.id)).map(a=>a.name).join("、")+
        (cmp&&selected.has("elara")?"（ELARA 将用同一题集分别运行标准执行与辅助复读做对照）":"")+
        "。在独立临时目录中运行并自动评分，每位成员限时约 4 分钟，可能消耗 API 或账号额度。",
      confirmText:"确认实测"
    });
    if(ok)post("evaluate",{agent_ids:ids,suite,compare_policies:cmp,confirmed:true});
  };
  $("lab-stop").onclick=()=>post("evaluate/stop",{id:data.job.id});
  $("lab-runtime").onclick=async e=>{
    const mode=e.target.dataset.policy;
    if(!mode)return;
    if(mode==="reset"&&!await openDialog({title:"重置当前模型的工具策略",body:"清空当前策略样本与切换历史，保留各成员的实测分数。",confirmText:"重置"}))return;
    post("policy",{mode});
  };
  document.addEventListener("visibilitychange",()=>active()?load():pause());
  return {pause,show(roster){
    agents=roster;
    for(const id of selected)if(!agents.some(a=>a.id===id&&a.installed))selected.delete(id);
    load();
  }};
};
