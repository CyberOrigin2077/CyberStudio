// Only local user clicks can start a model session. Opening a result only reads it.
window.makeTrialJourney=function({document,Flow,location,history,setTimeout,addEventListener}){
  const by=id=>document.getElementById(id), el=Flow.el;
  let api, active, newest, busy=false, timer=0, attempts=0, visible=false, wantSetup=false, checking=false, jobID=Flow.query.get('job')||null;
  const apiBase='/api/codex-play';
  const isRunning=j=>j&&['connecting','designing','scoring','evaluated'].includes(j.phase);
  const caption=(cls,text)=>el('div',{class:cls,text});
  const button=(label,cb,cls='')=>el('button',{type:'button',text:label,onclick:cb,class:cls});
  function target(id,panel){
    const query=api.parameters();
    query.set('run',id); query.delete('tool');query.delete('job');query.delete('t');query.delete('at');
    if(panel)query.set('panel',panel);
    return '/play?'+query;
  }
  async function request(path,body) {
    const headers={'Content-Type':'application/json'};
    if(body)headers[active.header]=active.token;
    const response=await fetch(apiBase+path,{cache:'no-store',...(body?{method:'POST',headers,body:JSON.stringify(body)}:{})});
    const data=await response.json();
    if(!response.ok||data.error)throw Error(data.error||'Service unavailable');
    return data;
  }
  const fail=e=>{by('cx-error').textContent=String(e.message||e);by('cx-error').hidden=false};
  function updatePlan(){
    const n=Number(by('cx-rounds').value);
    by('cx-cost').textContent=`Up to ${n} model ${n===1?'request':'requests'} · ${n*63} local simulations`;
    by('cx-start').textContent=`Run ${n} ${n===1?'round':'rounds'} with Codex`;
    by('cx-start').disabled=checking||busy||!active?.ready||!by('cx-consent').checked||isRunning(newest);
  }
  async function connect(){
    if(checking)return;
    checking=true;updatePlan();
    by('cx-status').textContent='Checking local Codex…';
    by('cx-error').hidden=true;
    try{
      active=await request('?check=1');
      by('cx-status').textContent=active.ready?'Connected · '+active.model:'Connection unavailable';
      by('cx-status').classList.toggle('ready',active.ready);
      by('cx-setup').hidden=!active.ready;
      by('cx-why').hidden=active.ready;
      by('cx-why').textContent=active.ready?'':active.reason;
      by('cx-retry').hidden=active.ready;
      by('cx-info').textContent=active.ready?'Codex '+active.version+' · Read-only session. No tools or MCP access. Each round returns joint offsets as data.':'';
      if(!active.ready)by('cx-advanced').open=true;
    }catch(e){active=null;fail(e);by('cx-status').textContent='Connection failed';by('cx-retry').hidden=false}
    finally{checking=false;updatePlan()}
  }
  function historyLink(jid){
    const u=new URL(location.href);u.searchParams.set('tool','codex');
    u.searchParams.delete('setup');if(jid)u.searchParams.set('job',jid);else u.searchParams.delete('job');
    const best=newest?.results?.find(r=>r.run===newest.best);
    if(jid&&jid===newest?.id&&!isRunning(newest)&&best?.experiment_name){
      u.searchParams.delete('job');u.searchParams.delete('run');u.searchParams.delete('v');u.searchParams.set('experiment',best.experiment_name)
    }
    history.replaceState(null,'',u.pathname+u.search);
  }
  function showSetup(){
    wantSetup=true;historyLink(null);by('cx-builtin').hidden=false;
    by('cx-form').hidden=false;by('cx-session').hidden=true;by('cx-consent').checked=false;
    by('cx-seed').value=api.current()==='reference'?'reference':'random-search';
    if(api.current()!=='reference'&&api.current()!=='random-search')by('cx-seed').value='random-search';
    if(api.current()!==by('cx-seed').value)api.preview(by('cx-seed').value,null).catch(fail);
    by('cx-old').hidden=!newest;
    connect();updatePlan();
  }
  async function start(){
    if(!active?.ready||!by('cx-consent').checked||busy||isRunning(newest))return;
    busy=true;by('cx-error').hidden=true;updatePlan();
    try{
      const result=await request('',{action:'start',rounds:Number(by('cx-rounds').value),challenge:api.ref(),seed:by('cx-seed').value,model:active.model,consent:'one-session'});
      jobID=result.id;wantSetup=false;historyLink(jobID);by('cx-consent').checked=false;
      await refresh()
    }catch(e){fail(e)}
    finally{busy=false;updatePlan()}
  }
  function paintJob(j){
    if(!j)return;
    const pending=isRunning(j),best=j.results.find(r=>r.run===j.best);
    const root=by('cx-session');
    by('cx-form').hidden=true;root.hidden=false;
    const phases={connecting:'Connecting to Codex',designing:'Codex is adjusting the grip',scoring:'Testing 63 conditions',evaluated:'Comparing results',done:'Evaluation complete',stopped:'Stopped',error:'Session ended',interrupted:'Session interrupted'};
    if(visible&&best&&api.current()!==best.run&&by('cx-session').dataset.preview!==best.run){
      by('cx-session').dataset.preview=best.run;api.preview(best.run,j.id).catch(fail).finally(()=>{delete by('cx-session').dataset.preview});
    }
    const start=j.seed==='reference'?'Copied motion':'Tuned example';
    const effect=best?best.points-j.base_points:0;
    const heading=caption('cx-heading',j.phase==='done'&&best?
      (effect>0?'A stronger grip':effect===0?'No change in score':'The starting grip scored higher'):phases[j.phase]||j.phase);
    const time=ExperimentLabels.fields(j);
    const items=[heading];
    if(pending){
      const checklist=el('ol',{class:'cx-steps','aria-live':'polite'});
      const index={connecting:0,designing:1,scoring:2,evaluated:3}[j.phase];
      const labels=['Connect to Codex','Adjust finger positions','Test 63 conditions','Compare scores'];
      labels.forEach((label,i)=>checklist.append(el('li',{class:i<index?'finished':i===index?'working':'waiting','aria-current':i===index?'step':null},[el('i',{},[i<index?'✓':'']),label])));
      const progress=el('div',{class:'cx-meter'},[
        el('div',{class:'meter-label'},[caption('step-active','In progress'),caption('cx-meta',`Round ${Math.max(1,j.round)} of ${j.rounds}`)]),
        el('progress',{max:j.rounds,value:j.results.length,'aria-label':'Completed rounds'}),checklist,
        caption('cx-meta','Runs on this computer. You can leave this page.')]);
      if(!j.results.length)progress.querySelector('progress').removeAttribute('value');
      items.push(progress);
    }
    if(best){
      items.push(caption('cx-meta','Best result across all attempts'));
      items.push(el('div',{class:'bigscore'},[el('strong',{text:best.points}),el('span',{text:'/ 63'}),caption('cx-delta',`${effect>0?'+':''}${effect} vs. start`)]));
      const first=best.by_friction?.findIndex(n=>n===0);
      if(!pending){
        if(best.points===63)items.push(caption('cx-insight','All 63 tests passed.'));
        else if(first>0&&best.by_friction.slice(first).every(n=>n===0))items.push(caption('cx-insight',`No successful grasps at friction ${[.8,.6,.4,.3,.2,.15,.1][first].toFixed(2)} or below. Review a failed start to see why.`));
        else items.push(caption('cx-insight',`${63-best.points} of 63 conditions still fail. Inspect a failure to plan the next attempt.`));
      }
    }
    const rows=el('div',{class:'cx-rounds'});
    if(j.base_points!=null)rows.append(el('a',{href:target(j.seed)},[el('span',{text:start}),el('b',{text:j.base_points+' / 63'})]));
    j.results.forEach((r,i)=>{
      rows.append(el('a',{href:target(r.run),'data-cx-run':r.run,class:r.run===j.best?'best':''},[
        el('span',{text:'Round '+(i+1)+(r.run===j.best?' · Best':'')}),el('b',{text:r.points+' / 63  ↗'})]));
    });
    if(best){
      const summary=el('summary',{text:`Compare ${j.results.length} ${j.results.length===1?'round':'rounds'} with the starting grip`});
      const compare=el('details',{class:'support cx-compare'},[summary,rows]);
      compare.open=!!root.querySelector('.cx-compare[open]');
      items.push(compare);
    }
    if(j.error)items.push(caption('cx-error','Could not finish this run. Your previous results are safe.'),
      el('details',{class:'support'},[el('summary',{text:'Technical details'}),caption('cx-error',j.error)]));
    if(pending){
      const stop=button('Stop after current test',async()=>{
        stop.disabled=true;
        try{if(!active)await connect();await request('',{action:'stop',id:j.id});stop.textContent='Stopping…'}catch(e){stop.disabled=false;fail(e)}
      });items.push(stop)
    }else{
      if(best){
        items.push(el('a',{class:'btn primary-forward',id:'cx-results',href:target(best.run),text:'Review best run →'}));
        items.push(el('button',{class:'btn',type:'button',text:'Replay best grip',onclick:()=>api.replay(best.run)}));
        const technical=el('details',{class:'support'},[el('summary',{text:'Technical details'}),caption('cx-meta',`${start} · ${j.agent?.model||'Codex'}`),caption('cx-meta',`Local MuJoCo · 40 mm · ${j.results.length*63} scored trials · ${j.agent.client_version}`)]);
        if(time)technical.append(caption('study-when',time.date+' '+time.time));
        technical.append(ExperimentLabels.detail([['Experiment name',j.experiment_name],['Session ID',j.id]]));
        for(const [i,r] of j.results.entries()){
          const joints=[...new Set(r.changes.map(k=>k.joint))].join(', ');
          const row=el('details',{class:'study-panel'},[el('summary',{text:'Round '+(i+1)}),ExperimentLabels.detail([['Experiment name',r.experiment_name],['Run ID',r.run],['Changed joints',joints]])]);
          technical.append(row);
        }
        items.push(technical);
      }
      items.push(button('Set up another run',showSetup,'quiet-link'));
    }
    by('cx-builtin').hidden=pending||!!best;
    root.replaceChildren(...items);
  }
  async function refresh(){
    clearTimeout(timer);
    const id=jobID;
    try{
      const {job}=await request(id?'?id='+encodeURIComponent(id):'');
      if(id!==jobID)return;
      newest=job;
      if(visible&&job?.phase==='done'&&!wantSetup)historyLink(job.id);
      if(job&&job.level!==api.fingerprint()){newest=null;throw Error('This result belongs to another level version.')}
      const panel=by('last-codex');
      if(job?.best){
        const best=job.results.find(r=>r.run===job.best);
        panel.hidden=false;panel.textContent=`View last Codex result · ${best.points}/63 →`;
        panel.href=target(job.best);
      }
      if(job&&isRunning(job)){wantSetup=false;by('codex-start-link').textContent='Follow Codex · Round '+Math.max(1,job.round)}
      else by('codex-start-link').textContent='Try with my Codex →';
      if(visible){
        if(job&&(isRunning(job)||!wantSetup))paintJob(job);
        else if(!wantSetup)showSetup();
      }
      if(isRunning(job))timer=setTimeout(refresh,1500);
      attempts=0;
    }catch(e){if(visible)fail(e);if(++attempts<4)timer=setTimeout(refresh,3500)}
  }
  function view(open){
    visible=open;
    if(!api||!open)return;
    if(newest&&!wantSetup){historyLink(newest.id);paintJob(newest);return}
    if(!wantSetup)refresh();else if(!checking)showSetup();
  }
  function boot(ctx){
    api=ctx;jobID=Flow.query.get('job')||null;
    const seeds=by('cx-seed');
    function labelSeeds(){
      for(const option of seeds.options){
        const ref=option.value==='reference';
        const row=ref?ctx.level.baseline:ctx.level.examples.find(e=>e.id===option.value);
        option.disabled=!row;
        const label=StudioLocale.t(ref?'Copied motion':'Tuned grip');
        option.textContent=label+(Number.isFinite(row?.points)?' · '+row.points+'/'+ctx.level.score.of:'');
      }
    }
    labelSeeds();
    addEventListener('studio-language',labelSeeds);

    by('cx-start').onclick=start;by('cx-retry').onclick=connect;
    by('cx-old').onclick=()=>{wantSetup=false;if(newest){historyLink(newest.id);paintJob(newest)}};
    by('cx-rounds').onchange=by('cx-seed').onchange=e=>{
      by('cx-consent').checked=false;updatePlan();
      if(e.currentTarget===by('cx-seed'))api.preview(by('cx-seed').value,null).catch(fail)
    };
    by('cx-consent').onchange=updatePlan;
    by('cx-setup-cmd').textContent='codex mcp add studio-challenges --url '+location.origin+'/mcp';
    by('cx-copy').onclick=async()=>{try{await navigator.clipboard.writeText(by('cx-setup-cmd').textContent);by('cx-copy').textContent='Copied'}catch{by('cx-copy').textContent='Select the text above'}};
    by('codex-start-link').onclick=()=>{wantSetup=!isRunning(newest);api.switch('codex')};
    by('cx-builtin').onclick=()=>api.switch('optimize');
    updatePlan();if(visible&&Flow.query.get("setup")==="1")showSetup();refresh();
  }
  return {boot,view};
};
