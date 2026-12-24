// Keep observed execution, scored fixtures and the ELARA controller separate.
window.createCapabilityLab=function({$,api,esc,toast,openDialog,state}){
  const lab=$("agent-lab");
  let agents=[],data=null,epoch=0,timer,posting=false;
  const selected=new Set();
  const names={auto:"自动调整",standard:"标准执行",assisted:"辅助复读"};
  const active=()=>state.view==="agents"&&!document.hidden;
  const noResult=x=>({stopped:"已停止",timeout:"已超时",error:"调用异常"}[x.status]||"无结果");
  function note(msg){$("lab-note").textContent=msg;}
  function trials(a){return data.history[a.id]?.trials||[];}
  function measured(a){return trials(a).find(t=>t.score!=null && t.suite===data.suite);}
  function rate(history){
    const chat=history.chat||{},hive=history.hive||{};
    const n=(chat.done||0)+(hive.done||0),fail=(chat.error||0)+(hive.failed||0);
    return {n,fail,total:n+fail,stopped:(chat.stopped||0)+(hive.stopped||0)+(hive.interrupted||0)};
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
    const job=data.job, busy=!!job.running;
    const open=new Set([...lab.querySelectorAll("details[data-member][open]")].map(d=>d.dataset.member));
    const available=agents.filter(a=>a.installed&&!a.installing&&!a.running_count);
    const latest=agents.map(measured).filter(Boolean);
    $("lab-meta").textContent=agents.filter(a=>a.installed).length+" 位已安装 · "+latest.length+" 位有文件实测 · "+data.suite;
    $("lab-stop").hidden=!busy;
    $("lab-stop").disabled=!!job.stopping;
    $("lab-all").disabled=busy||posting||!available.length;
    $("lab-run").disabled=busy||posting||!selected.size;
    $("lab-run").textContent=selected.size?"实测已选 "+selected.size+" 位":"选择后实测";
    $("lab-all").textContent=available.length>0&&available.every(a=>selected.has(a.id))?"清空选择":"全选空闲";
    note(busy?(job.stopping?"正在停止，等待当前调用返回…":"正在测评 · "+(agents.find(a=>a.id===job.current)?.name||"准备中")+"　"+job.finished+" / "+job.ids.length):
      job.error||(job.cancelled?"上次测评已停止":job.id?"上次测评结束 · "+job.finished+" 位":"只读取已有记录，未开始新的模型调用。"));
    const ref=agents.find(a=>a.builtin);
    const refRows=ref?trials(ref):[];
    $("lab-rows").innerHTML=agents.map(a=>{
      const h=data.history[a.id]||{},r=rate(h),t=measured(a),items=trials(a);
      const last=items[0],id=esc(a.id);
      const stateText=!a.installed?"未安装":a.installing?"安装中":job.current===a.id?"测评中":a.running_count?"执行中":"已安装";
      const rateText=r.total?r.n+"/"+r.total+" 次完成":"暂无任务";
      const pending=last&&last.score==null?(noResult(last)):"";
      const score=t?t.score+" 分":"待实测";
      const peer=t&&!a.builtin&&refRows.find(x=>x.batch===t.batch&&x.suite===t.suite&&x.score!=null);
      const gaps=peer?Object.keys(data.checks).filter(k=>t.checks[k]&&!peer.checks[k]).map(k=>data.checks[k]):[];
      const hints=Object.entries(h.hints||{}).map(([label,count])=>esc(label)+" "+count).join(" · ");
      const history=items.map(x=>'<div class="lab-trial"><span>'+esc(x.date.replace("T"," "))+" · #"+esc(x.batch.slice(-5))+' · '+esc(x.model)+' · '+esc(x.version||"版本未知")+'</span><b>'+
        (x.score==null?(x.hint?esc(x.hint):noResult(x)):x.score+" 分"+(x.status==="incomplete"?" · 执行异常":""))+
        '　'+(x.ms/1000).toFixed(1)+' 秒</b></div>').join("");
      return '<div class="lab-line"><input type="checkbox" aria-label="选择 '+esc(a.name)+'" data-pick="'+id+'" '+
        (selected.has(a.id)?"checked ":"")+(!a.installed||a.running_count||a.installing||busy||posting?"disabled":"")+'>'+
        '<details data-member="'+id+'" '+(open.has(a.id)?"open":"")+'><summary><div><b>'+esc(a.name)+'</b><small>'+stateText+' · '+rateText+'</small></div>'+
        '<div class="lab-bar" title="最近一次有效文件实测"><i style="width:'+(t?t.score:0)+'%"></i></div><span class="lab-score">'+(pending||score)+'</span></summary>'+
        '<div class="lab-body"><p>普通任务完成 '+(h.chat?.done||0)+' · 蜂巢工位完成 '+(h.hive?.done||0)+' · 失败 '+r.fail+' · 停止或中断 '+r.stopped+'</p>'+
        (hints?'<p>后台错误线索（按关键词归类） · '+hints+'</p>':"")+
        (t?'<p>最近一次可评分结果 · '+score+(t.status==="incomplete"?" · 进程未正常完成":"")+'</p><div class="lab-checks">'+Object.entries(data.checks).map(([key,name])=>'<span class="'+(t.checks[key]?"pass":"miss")+'">'+(t.checks[key]?"✓ ":"× ")+esc(name)+'</span>').join("")+'</div>':"<p>尚无可评分的文件交付。</p>")+
        (gaps.length?'<p>同批 ELARA 还需改进 · '+esc(gaps.join("、"))+'</p>':"")+
        (pending==="调用异常"?"<p>请检查工具登录状态、访问权限及模型额度。</p>":"")+history+'</div></details></div>';
    }).join("");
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
      data=snapshot;render();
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
  lab.onchange=e=>{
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
    const ok=await openDialog({title:"运行文件实测",body:"依次调用 "+agents.filter(a=>selected.has(a.id)).map(a=>a.name).join("、")+"。使用合成订单和临时目录。每位成员限时约 4 分钟，可能消耗 API 或账号额度。外部 CLI 使用本机权限，目录隔离不限制系统访问。",confirmText:"确认实测"});
    if(ok)post("evaluate",{agent_ids:ids,confirmed:true});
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
