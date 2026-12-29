/* The judge uses immutable run IDs. A date and an action identify a run in the UI. */
window.ExperimentLabels=(()=>{
  const fields=r=>{
    const m=/^(\d{4})(\d{2})(\d{2})_(\d{2})(\d{2})_([^_]+)_([^_]+)(?:_(\d+))?(?:_R(\d+))?$/.exec(r?.experiment_name||'');
    if(!m)return null;
    return {date:`${m[1]}-${m[2]}-${m[3]}`,time:`${m[4]}:${m[5]}`,method:m[7],repeat:m[8]?Number(m[8]):0,round:+m[9]||0};
  };
  function title(r){
    const d=fields(r);
    if(!d)return r?.agent?.client==='Codex'?'Codex':'Saved policy';
    return (d.method==='Policy'?'Local policy':d.method)+' · '+d.time+(d.repeat?' ('+d.repeat+')':'')+(d.round?' · Round '+d.round:'');
  }
  function date(r){
    const d=fields(r);
    return d?d.date:'';
  }
  function link(r,extra={}){
    const u=new URL('/play',location.origin);
    u.searchParams.set('experiment',r.experiment_name);
    for(const [k,v] of Object.entries(extra))if(v!=null)u.searchParams.set(k,v);
    return u.href
  }
  function detail(pairs){
    const el=Flow.el;
    const holder=el('div',{class:'study-info'});
    for(const [label,value] of pairs){
      if(!value)continue;
      const code=el('code',{text:value,'data-no-i18n':'',tabindex:0});
      const copy=el('button',{type:'button',class:'btn small-copy',text:'Copy',onclick:async()=>{
        try{await navigator.clipboard.writeText(value);copy.textContent='Copied';}
        catch{const sel=getSelection();const range=document.createRange();range.selectNodeContents(code);sel.removeAllRanges();sel.addRange(range);copy.textContent='Selected'}
        setTimeout(()=>copy.textContent='Copy',1800)
      }});
      holder.append(el('div',{class:'study-id'},[el('span',{text:label}),code,copy]));
    }
    return holder;
  }
  function mount(container,r,version,entry,skipLink=false){
    if(!container)return;
    container.hidden=!r?.experiment_name;
    if(container.hidden)return;
    const open=container.open;
    container.replaceChildren(Flow.el('summary',{text:'Experiment details'}),detail([
      ['Experiment name',r.experiment_name],['Replay link',skipLink?null:link(r)],['Run ID',r.run],['Board entry ID',entry],['Level version',version]
    ]));container.open=open;
  }
  function resolve(level,q){
    if(!q.get('experiment'))return true;
    const r=level.runs.find(x=>x.experiment_name===q.get('experiment')&&x.same_level);
    if(!r||q.has('run')&&q.get('run')!==r.run)return false;
    q.set('run',r.run);
    if(!q.has('c')&&q.has('rung')&&!q.has('v'))q.set('v',level.level_sha256);
    return true;
  }
  function locate(params,r){
    if(!r?.experiment_name||!r.same_level)return params;
    const q=new URLSearchParams(params);
    q.delete('run');q.delete('v');q.set('experiment',r.experiment_name);
    if(q.has('c'))q.set('c',q.get('c').split('@')[0]);
    return q;
  }
  return {title,date,fields,detail,link,mount,resolve,locate};
})();
StudioLocale.register({enToZh:{
 'Experiment details':'实验信息与编号','Experiment name':'实验名','Board entry ID':'榜单记录 ID','Replay link':'回放链接','Level version':'评测版本','Saved policy':'已保存的 Policy','Saved locally':'已保存到本机','Local run':'本机实验','Latest runs':'最近的实验','Try another start':'换个起点看看','Run ID':'运行 ID',
 'Compare the two grips':'对比两种抓法','Choose a starting grip':'从哪种抓法开始？','Which grip should Codex improve?':'希望 Codex 改进哪种抓法？','How many attempts?':'尝试几轮？',
 'Practice · 63 tests':'练习 · 63 个条件','Retest on 84 starts':'换 84 个起点复测','Local board · 84 tests':'本机榜 · 84 次复测','The board uses a different set of starts.':'本机榜会换一批起点，分数可能和练习不同。','On the local board. The retest uses 84 starts.':'已上本机榜。这里用了 84 个另外生成的起点。','Saved on the local board.':'已保存到本机榜。','Checking this grip…':'正在检查当前抓法…',
 'View a failed trial':'查看失败案例','Inspect the failed step →':'查看失败时刻 →','Inspect this grip →':'回看这次抓取 →','All 63 tests passed.':'63 种条件均通过。','This start passed.':'本次抓取成功。','Grip too low':'抬升高度不足','Carry off target':'搬运偏差超限','Position outside the circle':'落点超出目标圈','Still moving after release':'放下后没有停稳','This start failed.':'本次抓取失败。','Placement target':'放置目标',
 'From motion to a stable grip':'从模仿动作到稳定抓取','Lift and hold the piece without dropping it.':'把物体抬起并拿稳。','See how the tuned grip changes the outcome.':'切换到 Random Search，看看调整抓法后的效果。','Try a different grip':'对比另一种抓法',
 'Review this grip':'查看这次抓取','Test across 63 conditions →':'看 63 种条件的成绩 →','One test':'单次结果','Practice results':'练习成绩',
 'First try':'第一次尝试','One grip, 63 tests':'同一抓法，63 种条件','Friction × starting position':'摩擦系数 × 起点','Local scores':'本机成绩',
 'Apply these changes':'应用这些调整','Review run':'查看本次结果','Baseline grip':'参考抓法',
 'Experiment not found. Check the name and level version.':'找不到这个实验，请核对实验名和评测版本。',
 'Start with a small test. You can increase the budget later.':'第一次可先试 1 轮，确认效果后再增加。'
},rules:[
 [/^(Codex|MCP|Python|Local policy) · (\d\d:\d\d(?: \(\d+\))?)(?: · Round (\d+))?( · Best)?$/,(_,n,t,i,b)=>(n==='Local policy'?'本机 Policy':n)+' · '+t+(i?' · 第 '+i+' 轮':'')+(b?' · 组内最佳':'')],
 [/^(\d{4}-\d\d-\d\d) · (Best in session|Kept|Scored)$/,(_,d,label)=>d+({Kept:' · 已保留',Scored:' · 已评测','Best in session':' · 组内最佳'})[label]],
 [/^(\d+) tests · (\d+) passed · (\d+) failed$/,'共 $1 次 · 通过 $2 次 · 失败 $3 次'],
 [/^(\d+) passed, (\d+) failed$/,'通过 $1 次，失败 $2 次'],
 [/^(\d+) starts passed at friction (.+)\.$/,'摩擦系数为 $2 时有 $1 个起点通过。'],
 [/^Friction ([\d.]+) · Position (\d+) of (\d+)$/,'摩擦系数 $1 · 起点 $2 / $3'],
 [/^Saved · (\d+)\/(\d+) passed in (.+) s$/,'已保存 · 通过 $1/$2，用时 $3 秒'],
 [/^Search complete · (\d+)\/(\d+) passed$/,'搜索完成 · 通过 $1/$2']
]});
