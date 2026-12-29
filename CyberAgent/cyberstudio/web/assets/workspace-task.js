// Retain protocol values in explicit copy controls, apart from the labels used for reading.
window.WorkspaceEvidence = (() => {
  const pad=n=>String(n).padStart(2,'0');
  function stamp(utc) {
    if (!utc || typeof utc!=='string') return null;
    const d=new Date(utc);
    if (!Number.isFinite(d.getTime()))return null;
    const day=[d.getFullYear(),pad(d.getMonth()+1),pad(d.getDate())].join('');
    const time=pad(d.getHours())+':'+pad(d.getMinutes());
    return {id:day+'_'+time.replace(':',''),time};
  }
  function field(label,value) {
    const node=document.createElement('div');
    node.className='ws-ref-row';
    const text=document.createElement('span'), code=document.createElement('code'), copy=document.createElement('button');
    text.textContent=label;
    code.textContent=String(value);
    copy.type='button';copy.textContent='Copy';
    copy.addEventListener('click',async()=>{
      try {await navigator.clipboard.writeText(String(value));copy.textContent='Copied';}
      catch {
        const selection=getSelection(), range=document.createRange();
        range.selectNodeContents(code);selection.removeAllRanges();selection.addRange(range);
        copy.textContent='Selected';
      }
      setTimeout(()=>copy.textContent='Copy',1500);
    });
    node.append(text,copy,code);
    return node;
  }
  function details(label,values) {
    const box=document.createElement('details'),summary=document.createElement('summary');
    box.className='ws-ref';summary.textContent=label;box.append(summary);
    for(const [k,v]of Object.entries(values)) if(v!=='' && v!=null)box.append(field(k,v));
    return box;
  }
  const practiceName=rep=>{
    if(rep.experiment_name)return rep.experiment_name;
    const date=stamp(rep.timestamp_utc);
    if(!date || !rep.skill_id || !Number.isInteger(rep.rounds) || rep.rounds<1)return '';
    const id=rep.skill_id.split('-').map(w=>w.charAt(0).toUpperCase()+w.slice(1)).join('');
    return date.id+'_'+id+'_Practice_R'+pad(rep.rounds);
  };
  return {field,details,stamp,practiceName};
})();

/* The workspace for one Pinch trial. Loading this screen only reads saved measurements. */
window.openPinchWorkspace = async function () {
  const {el} = Flow;
  const $ = id => document.getElementById(id);
  const q = new URLSearchParams(location.search);
  const line = (text, props) => el('p', {text, ...props});
  const link = (text, href, id) => el('a', {text, href, id, class:'btn btn-line'});
  const btn = (text, onclick, props) => el('button', {type:'button', text, onclick, ...props});
  const actions = (...kids) => el('div', {class:'pw-actions'}, kids);
  const base = el('div', {class:'pw-wrap', id:'carried'}, [line('Opening Pinch…')]);
  document.querySelectorAll('body > .app, body > .modal-bg, #toast, #bench-tools').forEach(n => n.remove());
  document.title = 'Pinch workspace · CyberStudio';
  Flow.header('physics', null, {view:'play'});
  document.body.append(el('main', {id:'pinch-workspace'}, [base]));
  const footer = el('div', {class:'pw-footer'}, [el('a', {id:'pw-assembly',href:'/workspace',text:'Christmas assembly · practice model'}),el('a',{id:'pw-challenges',href:'/challenges',text:'Challenges · compare tasks'})]);
  const api = async (url, payload) => {
    const res = await fetch(url, payload ? {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(payload)} : {});
    if (!(res.headers.get('content-type') || '').includes('json')) throw new Error('The local Pinch service is unavailable.');
    const out = await res.json();
    if (!res.ok || out.error) throw new Error(out.error || 'Could not open Pinch.');
    return out;
  };
  let found, level, circle, run, initial, record, score;
  try {
    if(!q.has('c') && q.get('experiment'))q.set('c',(await Challenge.list()).default);
    if (!q.get('c')?.trim()) throw new Error('This link has no trial ID. Select a trial in Play.');
    found = Challenge.resolve(await Challenge.list(), q.get('c'));
    if (found.error) throw new Error(found.error);
    const range = found.adjustable[0];
    circle = q.has('circle') ? Number(q.get('circle')) : range.official;
    if (!Number.isFinite(circle) || circle < range.min || circle > range.max) throw new Error(`Choose a target radius between ${range.min} and ${range.max} mm.`);
    circle = Math.round(circle);
    const query = '?c=' + found.ref + '&circle_mm=' + circle;
    [level, initial] = await Promise.all([api('/api/play/level'), api('/api/play/task' + query)]);
    if (level.level_sha256 !== found.level_sha256) throw new Error('The level has changed. Reopen the trial in Play.');
    if(q.has('experiment') && (!q.get('experiment') || !window.ExperimentLabels?.resolve?.(level,q)))
      throw new Error('Experiment not found. Check the name and level version.');
    run = q.get('run') || (!initial.kept?.original && initial.kept?.run) || found.pair?.first || found.runs[0]?.id;
    record = found.runs.find(r => r.id === run);
    score = record ? (run === 'reference' ? level.baseline : level.examples.find(r => r.id === run))
      : level.runs.find(r => r.run === run && r.same_level && r.form === 'data');
    if (!record && !score) throw new Error('This grip is missing, incompatible or cannot be replayed on this computer. Choose an available grip in Play.');
  } catch (e) {
    base.dataset.state = 'refused';
    base.replaceChildren(el('h1', {text:'Pinch trial unavailable'}), line(e.message, {id:'carried-why'}),
      actions(link('Choose a trial in Play', '/play', 'carried-play'), link('Open Try','/try','carried-try')), footer);
    return;
  }
  const official = found.adjustable[0].official;
  const name = r => {
    if (r==='reference') return 'Reference grip';
    if (r==='random-search') return 'Adjusted grip';
    const match=level.runs.find(entry=>entry.run===r && entry.same_level && entry.form==='data');
    if (!match) return 'Local grip';
    const label=window.ExperimentLabels?.title?.(match);
    if (label && label!=='Local run' && label!==match.experiment_name && !String(label).includes(r) && !/\b[0-9a-f]{12,64}\b/i.test(label)) return label;
    const named=(match.experiment_name||'').match(/^\d{8}_(\d\d)(\d\d)_Pinch_(.+)_R(\d+)$/);
    if(named) return named[3]+' · '+named[1]+':'+named[2]+' · Round '+Number(named[4]);
    const when=WorkspaceEvidence.stamp(match.created_utc);
    const from=match.agent?.client || match.agent?.model || 'Local grip';
    return when ? from+' · '+when.time : from;
  };
  function readable(text) {
    return String(text || '').replace(/(pinch-\d+-\d+)@[a-f0-9]{8,64}\b/gi,'$1')
      .replace(/\bt-[a-f0-9]{10}\b/gi,'current search')
      .replace(/\b[a-f0-9]{12,64}\b/gi,id=>name(id));
  }
  function url(path, grip=run, task='') {
    const local=level.runs.find(r=>r.run===grip && r.same_level && r.form==='data');
    const params=new URLSearchParams({c:found.ref,run:grip,circle});
    if(task)params.set('task',task);
    return path+'?'+(window.ExperimentLabels?.locate?.(params,local)||params).toString().replaceAll('%40','@');
  }
  const cross = new URLSearchParams({fromPinch:found.ref,fromCircle:circle});
  if(!record && score?.experiment_name) {
    const standard=window.ExperimentLabels.locate(q,score);
    standard.set('circle',circle);
    history.replaceState(history.state,'',location.pathname+'?'+standard+location.hash);
    cross.set('fromExperiment',score.experiment_name);
    cross.set('fromPinch',found.id);
  } else cross.set('fromRun',run);
  footer.querySelector('#pw-assembly').href='/workspace?'+cross;
  for (const view of ['try', 'play']) {
    const a=document.querySelector('#views a[data-view="'+view+'"]');
    if (a) a.href=url('/'+view);
  }
  const cond = found.condition;
  const result = el('section',{class:'pw-panel glass lit','aria-label':'Selected trial'});
  const log = el('div',{id:'chat-list','aria-live':'polite'});
  const choices = el('div',{class:'pw-actions',id:'quick-chips','data-kind':'challenge'});
  const next = el('div',{class:'pw-sep',id:'carried-next','aria-live':'polite'});
  const input = el('input',{id:'chat-input',type:'text',placeholder:'e.g. Compare the versions', 'aria-label':'Pinch command', maxlength:250});
  const send = el('button',{type:'submit',id:'chat-send',class:'btn-line',text:'Send'});
  const kept = line('', {id:'kept-grip'});
  const commands = el('details',{class:'pw-options',id:'pw-commands'},[
    el('summary',{text:'Commands & saved grip'}),kept,choices,
    el('form',{class:'pw-input',onsubmit:e=>{e.preventDefault(); typed();}},[input,send])
  ]);
  function choice(id,title,description,href) {
    const props = {class:'pw-choice', id};
    const spot = href ? el('a',{...props,href}) : btn('',()=>request('improve'),{...props,'aria-controls':'carried-next'});
    spot.append(el('span',{},[el('b',{text:title}),el('small',{text:description})]),el('span',{'aria-hidden':'true',text:'→'}));
    return spot;
  }
  const builtin=choice('pw-search','Built-in search','Choose a local simulation budget. No AI model needed.');
  Object.assign(base.dataset, {state:'carried', c:found.id, run, circle});
  base.replaceChildren(el('div', {class:'pw-flex pw-heading'}, [
    el('div', {}, [el('span',{class:'pw-eyebrow',text:'Pinch · Simulation'}),
      el('h1',{text:'Place the piece within ' + circle + ' mm'}),
      line(`Fingertip friction ${cond.pad_friction.toFixed(2)} · Start ${cond.start + 1}`, {id:'carried-what'})]),
    el('nav', {'aria-label':'Same trial'}, [link('Replay trial',url('/try'),'carried-try'),link('View grid',url('/play'),'carried-play')])]),
    el('div',{class:'pw-grid'},[result,el('section',{class:'pw-panel glass lit'},[
      el('h2',{text:'Choose how to improve'}),
      choice('pw-codex','Run with Codex','Use your Codex account on this trial.',url('/try')+'&tool=codex'),
      choice('pw-edit','Edit policy','Test your own joint corrections across the grid.',url('/play')+'&panel=policy'),
      builtin,next,log,commands
    ])]),footer);
  const checks = found.success;
  function showCell(cell) {
    const source=record ? 'Recorded simulation' : 'Local policy';
    result.replaceChildren(el('div',{class:'pw-flex pw-caption'},[
      el('h2',{id:'pw-experiment',text:name(run)}),el('span',{text:source})
    ]));
    if (!record && score?.experiment_name) result.append(line(score.experiment_name,{id:'pw-run-label','data-no-i18n':''}));
    const badge = value => el('strong',{'data-verdict':value===null?'review':value?'pass':'fail',text:value===null?'At limit':value?'Pass':'Fail'});
    if (cell) {
      const verdict = Challenge.judge(cell, checks, circle);
      const atLimit = circle !== official && cell.final_xy_mm === circle;
      const placed = circle === official ? cell.placed : atLimit && cell.placed ? null : verdict.placed;
      const ok = verdict.lifted && verdict.carried && placed;
      const check = (title, value, detail) => el('div',{class:'pw-check'},[el('b',{text:title}),el('small',{text:detail}),badge(value)]);
      const lift = record?.explain?.limits?.lift_need_mm;
      const delta=Math.round((cell.final_xy_mm-circle)*10)/10;
      const reason=!verdict.lifted ? 'The piece did not lift high enough.' :
        !verdict.carried ? 'The grip lost control during transport.' :
        placed===null ? 'The saved distance is rounded. Replay to check the exact result.' :
        delta>0 ? `The piece finished ${delta} mm outside the target.` :
        !placed ? 'The piece was still moving at the end.' : 'All three checks passed.';
      result.append(el('div',{class:'pw-outcome'},[
        el('div',{class:'pw-flex'},[el('span',{text:(circle===official?'Standard target':'Your target')+' · '+circle+' mm'}),badge(ok)]),
        line(reason)]),
        check('Lift',verdict.lifted,`${cell.lift_mm} mm · minimum ${lift!=null?lift+' mm':checks.lifted.lift_min_fraction*100+'% of reference'}`),
        check('Carry',verdict.carried,`Path ${cell.error_max_mm}/${checks.carried.error_max_m*1000} mm · Turn ${cell.turn_max_deg}/${checks.carried.turn_max_deg}°`),
        check('Place',placed,`Offset ${cell.final_xy_mm}/${circle} mm · Speed ${cell.final_speed_mm_s}/${checks.placed.final_speed_max_m_s*1000} mm/s`));
      if (circle!==official) result.append(el('div',{class:'pw-flex pw-official'},[el('span',{text:'Standard target · '+official+' mm'}),badge(cell.ok)]));
    } else {
      const verdict=score?.grid?.[cond.rung]?.[cond.start];
      if (verdict!=null) result.append(el('div',{class:'pw-flex pw-official'},[el('span',{text:'Standard target · '+official+' mm'}),badge(!!verdict)]));
      result.append(line('No measurements saved for this trial. Replay it to inspect each check.'));
    }
    if (score?.points != null) result.append(el('div',{class:'pw-score'},[
      el('div',{},[el('span',{text:'Standard grid · '+official+' mm'}),el('b',{text:score.points+' / '+score.of+' passed'})]),
      link('Local board',url('/play')+'&panel=boards','pw-board')]));
    const rules=el('details',{class:'pw-options'},[
      el('summary',{text:'Scoring rules & source'}),
      line('Lift and carry use the recorded reference. Carry checks both path error and rotation. Placement checks the final distance and speed.'),
      line(`A custom target changes only this trial. The ${score?.of || level.baseline.of} grid tests keep the ${official} mm target. The local board evaluates 84 separate tests.`),
      line('The public board runs its own 240 tests. Publishing a policy is a separate step.'),
      WorkspaceEvidence.field('Trial reference',found.ref),
      WorkspaceEvidence.field(record ? 'Grip reference' : 'Run ID',run),
      ...(!record && score?.experiment_name ? [WorkspaceEvidence.field('Experiment name',score.experiment_name)] : []),
      ...(!record && score?.agent ? [line('Reported by '+([score.agent.client,score.agent.model].filter(Boolean).join(' · ') || 'an unnamed client')+'.')] : [])
    ]);
    result.append(rules);
  }
  showCell(record?.cell);
  if (!record) api('/api/play/attempts?c='+found.ref).then(d=>{
    const cell = d.attempts?.find(a => a.policy?.run===run && a.level_sha256===level.level_sha256)?.report?.cell;
    if (cell) showCell(cell);
  }).catch(()=>{});
  const verbs = [
    ['reproduce','Reproduce saved · ' + level.baseline.of + ' sims','Score the saved grip again on the standard grid (' + level.baseline.of + ' simulations).'],
    ['explain',record ? 'Explain this grip' : 'Explain · 1 simulation','Find the first failed check for the selected grip.'],
    ['improve','Built-in search','Choose a simulation budget before starting a local search.'],
    ['compare','Compare','Compare the latest result or the two example grips.'],
    ['keep','Keep best','Save the improved grip from the search shown below.'],
    ['undo','Undo save','Restore the previous saved grip for this trial.'],
    ['stop','Stop search','Stop the search shown below.']
  ];
  let active, held, wait, other, busy=false, revision=0;
  const enabled = i => {
    if (busy) return false;
    if (i==='keep') return !!(active?.state!=='running' && active?.result?.improved && active.best?.run && active.best.run!==held?.run);
    if (i==='undo') return !!held && !held.original;
    if (i==='stop') return active?.state==='running';
    if (i==='improve') return !other && active?.state!=='running' && level.physics_available;
    return i!=='reproduce' || level.physics_available;
  };
  function sync() {
    choices.querySelectorAll('button').forEach(b=>{b.disabled=!enabled(b.dataset.intent);});
    input.disabled = send.disabled = busy;
    builtin.disabled=!enabled('improve') || next.dataset.state==='grant';
    kept.textContent = 'Saved for this trial · ' + name(held?.run || 'reference');
  }
  for (const [intent,label,title] of verbs) choices.append(btn(label,()=>request(intent),{class:'chip'+(intent==='improve'?' btn-primary':''),'data-intent':intent,title}));
  function reply(title, text, detail) {
    const brief=readable(text);
    const row = el('div',{},[el('b',{text:title}),line(brief)]);
    if(!detail && brief!==text) detail=text;
    if (detail) row.append(el('details',{},[el('summary',{text:'Original response'}),line(detail.replace(/\*\*|`/g,''))]));
    log.prepend(row); log.scrollTop=0; row.scrollIntoView({block:'nearest'});
  }
  function display(doc) {
    const t = doc.task;
    held = doc.kept;
    active = t && t.challenge===found.id && Number(t.goal?.circle_mm)===circle ? t : null;
    other=doc.running && doc.running.id!==active?.id ? doc.running : null;
    Object.assign(next.dataset,{state:active?.state || 'idle',task:active?.id || ''});
    sync();
    const expanded=!!$('pw-search-details')?.open;
    next.replaceChildren();
    next.hidden=!active && !other && level.physics_available;
    if (next.hidden) return;
    if (active) next.append(el('h2',{text:(active.agent?.alias || 'Built-in search')+' · '+(active.state==='running'?'running':'latest result')}));
    if (other) {
      const sameTrial=t?.id===other.id && t?.challenge===found.id;
      next.append(line(sameTrial ? 'A search is already running for a different target on this trial.' : 'A search is running for another trial. Wait for it to finish before starting a new search.'));
      if (sameTrial) next.append(link('View the '+t.goal.circle_mm+' mm search', '/try?c='+found.ref+'&circle='+encodeURIComponent(t.goal.circle_mm)+'&task='+encodeURIComponent(t.id)));
      wait=setTimeout(()=>refresh(),1800);
      if (!active) return;
    }
    if (!active) {
      next.append(line('Local physics is unavailable. You can review saved results.'));
      return;
    }
    const watch = link('Watch in Try',url('/try', t.best?.run || t.start.run, t.id),'carried-watch');
    const more=el('details',{id:'pw-search-details'},[el('summary',{text:'Search details'}),line(`Started from ${name(t.start.run)} · ${circle} mm target`)]);
    more.open=expanded;
    if (t.id) more.append(WorkspaceEvidence.field('Search ID',t.id));
    if (t.best?.run) more.append(WorkspaceEvidence.field('Best run ID',t.best.run));
    if (t.state==='running') {
      const p=t.progress;
      next.append(line(`${p.rollouts} of ${p.of} simulations used · ${p.candidates} candidates`,{id:'carried-progress'}),
        el('progress',{value:p.rollouts,max:p.of,'aria-label':'Simulations used'}),
        line('The search continues if you close this page.'),more,actions(btn('Stop search',()=>request('stop'),{id:'carried-stop'}),watch));
      wait=setTimeout(()=>refresh(t.id),1000);
    } else {
      if (t.exit_say) more.append(line(t.exit_say));
      if (t.error) more.append(line(t.error));
      const end=readable(t.error) || (t.state==='stopped'?'Stopped':t.result?.improved?'Found a better grip.':'No improvement recorded.');
      next.append(line(end,{id:'carried-progress'}));
      if (t.best && t.baseline) {
        next.append(line(`Standard grid · ${t.baseline.points} → ${t.best.points} of ${t.best.of}`));
        if (t.best.cell && t.baseline.cell) next.append(line(`Final offset · ${t.baseline.cell.final_xy_mm} → ${t.best.cell.final_xy_mm} mm`));
      }
      const options=actions(watch);
      options.id='carried-offers';
      if (active.result?.improved && active.best?.run && active.best.run!==held?.run) options.prepend(btn('Keep best',()=>request('keep'),{'data-intent':'keep'}));
      if (held && !held.original) options.append(btn('Undo save',()=>request('undo'),{'data-intent':'undo'}));
      next.append(options,more);
    }
  }
  async function refresh(id) {
    const token=++revision;
    clearTimeout(wait);
    try {
      const d=await api('/api/play/task?c='+found.ref+'&circle_mm='+circle+(id?'&id='+encodeURIComponent(id):''));
      if (token===revision) display(d);
    } catch(e) {
      if (token!==revision) return;
      active=null; next.hidden=false; next.dataset.state='error'; sync();
      next.replaceChildren(line('Search status unavailable. '+readable(e.message)),btn('Retry',()=>refresh()));
    }
  }
  function grant(plan, requested) {
    const key='workspace-'+Array.from(crypto.getRandomValues(new Uint8Array(12)),v=>v.toString(16).padStart(2,'0')).join('');
    next.hidden=false;
    Object.assign(next.dataset,{state:'grant',task:''});
    const limits=requested==null ? plan.offered :
      Number.isInteger(requested) && requested>=plan.minimum && requested<=plan.maximum
      ? [{rollouts:requested,about_s:Math.round(requested*plan.rollout_ms/1000)}] : [];
    next.replaceChildren(el('h2',{text:'Built-in search · choose a limit'}), line(limits.length ?
      `${name(run)} · ${circle} mm target · runs on this computer` :
      `Choose a budget between ${plan.minimum} and ${plan.maximum} simulations. Nothing has started.`, {id:'carried-grant'}),
      actions(...limits.map(o=>btn(`Start · ${o.rollouts} simulations (~${o.about_s} s)`,()=>request('improve', {grant:{rollouts:o.rollouts},key}),{'data-rollouts':o.rollouts}))),
      actions(btn('Cancel',()=>refresh())));
    next.scrollIntoView({block:'nearest'});
  }
  async function request(intent,extra={},requested) {
    if (!enabled(intent)) return;
    busy=true; ++revision; clearTimeout(wait); sync();
    next.querySelectorAll('button').forEach(b=>{b.disabled=true;});
    const title = verbs.find(([i])=>i===intent)[1];
    try {
      if (intent==='compare' && active?.best && active?.baseline && active.state!=='running') {
        const a=active.baseline,b=active.best;
        const offset=(a.cell && b.cell) ? (' Final offset '+a.cell.final_xy_mm+' → '+b.cell.final_xy_mm+' mm.') : '';
        reply('Compare · '+circle+' mm target',name(active.start.run)+' → '+name(b.run)+'. Standard grid '+a.points+' → '+b.points+' of '+b.of+'.'+offset);
      } else if (intent==='compare' && found.pair) {
        const details=[found.pair.first,found.pair.other].map(id=>{
          const item=found.runs.find(r=>r.id===id), cell=item.cell;
          const v=Challenge.judge(cell,checks,circle);
          const state=circle===official ? (cell.ok?'Pass':'Fail') : (!v.lifted || !v.carried ? 'Fail' : cell.final_xy_mm===circle ? 'At limit' : v.ok?'Pass':'Fail');
          return name(id)+' · '+cell.final_xy_mm+' mm offset · '+state;
        });
        reply('Compare examples · '+circle+' mm target',details.join('. ')+'.');
      } else if (intent==='stop') {
        await api('/api/play/task/stop',{id:active.id});
        reply(title,'Stop requested. Waiting for the current simulation to finish.');
      } else if (intent==='keep' || intent==='undo') {
        const payload = intent==='keep' ? {c:found.ref,task:active.id,run:active.best.run} : {c:found.ref};
        const d = await api('/api/play/'+intent,payload);
        reply(title,'Saved for this trial · '+name(d.kept.run));
      } else {
        const d=await api('/api/chat',{body:'Pinch',challenge:found.ref,carried:{run,circle_mm:circle},intent,message:intent+' it',...extra});
        const a=d.action || {};
        if (a.needs==='grant' && a.plan) { grant(a.plan,requested); return; }
        const text=d.reply || 'No result available.';
        const lines=text.split('\n').map(s=>s.replace(/^• |\*\*|`/g,''));
        const main=a.error ? lines[0] : intent==='explain' ? (lines.find(s=>/^First check/.test(s)) || lines[0])
          : intent==='compare' ? lines.filter(s=>/^(Before|After)/.test(s)).join(' ') || lines[0]
          : intent==='reproduce' ? lines.slice(0,3).join(' ') : lines[0];
        reply(title,main,lines.length>1 ? text : '');
        if (intent==='improve' && a.task && !a.error) { await refresh(a.task); return; }
      }
      await refresh();
    } catch(e) { reply(title,e.message); await refresh(); }
    finally { busy=false; sync(); }
  }
  function typed() {
    const original=input.value.trim().toLowerCase().replace(/[?.!。？！]+$/,'');
    if (!original) return;
    // Only translate complete commands. A phrase containing a negation must not trigger a request.
    const zh = [
      [/^(?:对比|比较)(?:一下)?(?:两个版本|版本|抓法|两种抓法)?$/, 'compare'],
      [/^(?:分析|解释)(?:一下)?(?:当前抓法|这次结果|失败原因|原因)?$|^为什么(?:没有通过|没过|失败)$/, 'explain'],
      [/^(?:内置搜索|改进|优化)(?:一下)?(?:抓法|当前抓法)?$/, 'improve'],
      [/^(?:复测|复现)(?:已保存的?抓法)?$/, 'reproduce'],
      [/^(?:保存|保留)(?:最佳抓法|最佳版本|新版本)$/, 'keep'],
      [/^(?:撤销保存|撤销|恢复上一版)$/, 'undo'],
      [/^(?:停止搜索|停止)$/, 'stop']
    ].find(([pattern])=>pattern.test(original))?.[1];
    const amount=original.match(/^(?:内置搜索|搜索|优化|改进)(?:抓法)?[，, ]*(?:最多|上限)?\s*(\d+)\s*次(?:仿真)?$/);
    const text=amount ? 'improve with at most '+amount[1]+' simulations' : zh || original;
    const command=verbs.find(([i,label])=>text===label.toLowerCase() || text===StudioLocale.t(label,'zh').toLowerCase() || text===i || text===i+' it');
    const intent=command?.[0] || (/^(why|what happened|explain)\b/.test(text) ? 'explain' :
      /^(improve|make it better|find a better|optimize|do better)\b/.test(text) ? 'improve' :
      /^(compare the versions|before and after|compare grips)$/.test(text) ? 'compare' :
      /^(keep the (new|best|better) version|keep this)$/.test(text) ? 'keep' :
      /^(undo|go back|previous version|revert)$/.test(text) ? 'undo' :
      /^(reproduce saved grip|repeat|rerun|run it again)$/.test(text) ? 'reproduce' :
      /^(stop it|stop the search|cancel|halt)$/.test(text) ? 'stop' : '');
    if (!intent || !enabled(intent)) { reply('Command unavailable','Choose one of the enabled Pinch commands above.'); return; }
    const stated=text.match(/(\d+(?:\.\d+)?)\s*mm\b/);
    if (stated && Number(stated[1])!==circle) { reply('Different target','Change the target in Try before using this command.');return; }
    const budget=text.match(/(\d+)\s*(?:simulations?|sims?|rollouts?)\b|budget(?: of)?\s*(\d+)/);
    input.value='';
    request(intent,{},intent==='improve' && budget ? Number(budget[1] || budget[2]) : undefined);
  }
  display(initial);
  document.body.dataset.ready='pinch';
};

// The reference and practice pages also work on machines without WebGL.
// Use the same camera and measured or keyframed positions for a labelled point view.
window.workspaceView = function (stage) {
  const canvas=document.createElement('canvas');
  stage.prepend(canvas);
  const opts={antialias:true,powerPreference:'high-performance'};
  const context=canvas.getContext('webgl2',opts) || canvas.getContext('webgl',opts);
  if (context) return {canvas,renderer:new THREE.WebGLRenderer({...opts,canvas,context})};
  document.body.dataset.view='points';
  canvas.style.cssText='width:100%;height:100%;display:block';
  const g=canvas.getContext('2d');
  let w,h,scale,cam;
  function resize(width,height) {
    w=width;h=height;scale=Math.min(2,devicePixelRatio || 1);
    canvas.width=Math.round(w*scale);canvas.height=Math.round(h*scale);
  }
  function project(v) {
    const p=v.clone().project(cam);
    return [(p.x+1)*w/2,(1-p.y)*h/2];
  }
  function segment(a,b,color,weight=1) {
    g.beginPath();g.moveTo(...project(a));g.lineTo(...project(b));g.strokeStyle=color;g.lineWidth=weight;g.stroke();
  }
  function point(p,color,radius,label) {
    const [x,y]=project(p);
    g.beginPath();g.arc(x,y,radius,0,Math.PI*2);g.fillStyle=color;g.fill();
    if (label) {
      label=StudioLocale.t(label);
      g.font='500 12px Inter, sans-serif';g.textAlign='center';
      g.lineWidth=4;g.strokeStyle='#08130f';g.strokeText(label,x,y-radius-6);
      g.fillText(label,x,y-radius-6);
    }
  }
  function start(camera) {
    cam=camera;cam.updateMatrixWorld();
    g.setTransform(scale,0,0,scale,0,0);g.fillStyle='#08130f';g.fillRect(0,0,w,h);
    for (let i=-7;i<=7;i++) {
      const v=i/20;
      segment(new THREE.Vector3(v,0,-.35),new THREE.Vector3(v,0,.35),'#173327');
      segment(new THREE.Vector3(-.35,0,v),new THREE.Vector3(.35,0,v),'#173327');
    }
  }
  return {canvas,renderer:null,resize,start,point,segment};
};
