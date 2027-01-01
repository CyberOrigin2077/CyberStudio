// CyberDex interaction for individual models. The full task pauses while inspecting one object.
window.CloseUp = page => {
  'use strict';
  const $ = id => document.getElementById(id);
  const lib = page.library;
  const modes = { hold: 'Grasp', pinch: 'Pinch', touch: 'Touch' };
  const how = { touch: 'Move over the object to stroke it. Press to push harder.', other: $('how').textContent };
  let scene = null, active = false, wanted = null, mode = 'hold';
  const buttons = [...document.querySelectorAll('#moves [data-mode]')];

  // Here Pinch names a gesture, not the Pinch challenge.
  const pinchLabel=()=>StudioLocale.lang==='zh'?'捏取':'Pinch';
  const localizeGrip=()=>{buttons.find(b=>b.dataset.mode==='pinch').lastChild.textContent=pinchLabel();};
  localizeGrip();
  addEventListener('studio-language',localizeGrip);
  const flow=$('flowControls'), tilt=$('flowTilt'), action=$('flowAction');
  let live=null;
  function write(el,text){ if(el.textContent!==text)el.textContent=text; }
  function liquid(q){
    live=q;
    const visible=!!q;
    if(flow.hidden===visible){
      flow.hidden=$('flowHelp').hidden=!visible;
      $('again').title=visible?'Reset interaction and refill':'Reset interaction';
      $('again').setAttribute('aria-label',$('again').title);
    }
    if(!visible)return;
    const empty=q.volumeMl<.05, running=q.sloshing||q.targetDeg>0;
    const verb=empty?'Refill':q.spray?'Spray':running?'Upright':q.sealed?'Slosh':'Pour';
    write(action.lastElementChild,verb);
    action.title=empty?'Reset the vessel and replenish the initial volume':q.spray?'Dispense one spray pulse':
      running?'Return the vessel to vertical':q.sealed?'Rock the sealed vessel':'Lift and tip the vessel';
    action.classList.toggle('active',!empty&&(q.flowMlS>.02||!q.spray&&running));
    tilt.max=q.spray?'45':'125';
    tilt.value=String(Math.round(q.targetDeg));
    const deg=Math.round(q.actualDeg);
    write($('flowAngle'),deg+'°');
    tilt.setAttribute('aria-valuetext',Math.round(q.targetDeg)+' degrees requested, '+deg+' degrees actual');
    tilt.style.setProperty('--percent',Math.round(100*q.targetDeg/Number(tilt.max))+'%');
    write($('flowRemaining'),q.volumeMl.toFixed(1)+' mL');
    write($('flowRate'),q.sealed&&!q.spray?'Sealed':q.flowMlS.toFixed(1)+' mL/s');
    $('flowMeasures').title='Remaining volume and outflow rate · '+q.spilledMl.toFixed(1)+' mL released';
    $('flowMeasures').classList.toggle('running',q.flowMlS>.02);
  }
  function state(s) {
    if (!active || s.key!==wanted) return;
    mode = s.mode;
    liquid(s.liquid);
    if(s.liquid)lib.liveMass(s.key,s.liquid,s.mass);
    buttons.forEach(b => b.setAttribute('aria-pressed', b.dataset.mode === s.mode));
    const label=s.pressed?'Release':s.mode==='touch'?'Press':s.mode==='pinch'?pinchLabel():'Lift';
    if($('press').lastElementChild.textContent!==label)$('press').lastElementChild.textContent=label;
    $('press').setAttribute('aria-pressed',String(s.pressed));
    $('tip').textContent = s.tip; $('how').textContent = how[s.mode] || how.other;
    $('status').textContent = s.doing[0].toUpperCase() + s.doing.slice(1);
    const rows = [['Action', modes[s.mode]], ['Lifted', Math.round(s.height * 1000) + ' mm'], ['Tilt', Math.round(s.tilt) + '°'], ['Model mass', s.mass < 1 ? Math.round(s.mass * 1000) + ' g' : s.mass.toFixed(1) + ' kg']];
    if (lib.get(wanted)) rows.splice(3,1);
    rows.shift();
    const html = rows.map(([k, v]) => `<div><span>${k}</span><b>${v}</b></div>`).join('');
    if ($('facts').innerHTML !== html) $('facts').innerHTML = html;
  }
  const fail = text => { $('readout').hidden = false; $('readout').textContent = text; document.body.dataset.ready = 'error'; };
  const loading = item => item.cottage && StudioLocale.lang==='zh' ? '正在加载'+item.zh+'…' : 'Loading '+item.name.toLowerCase()+'…';
  const engines=new Map();
  let glyph;
  function make(cottage) {
    const base='/assets/physics/live/';
    if(!engines.has(cottage))engines.set(cottage,Promise.all([
      import(base+'closeup/src/mount.js'),import(base+'closeup/src/glyph.js'),
      cottage?import(base+'cottage/src/runtime.js'):undefined
    ]).then(([m,g,runtime])=>m.mount($('stage'),{
    glyph: glyph??=new g.Glyph($('glyph'),$('touching')),runtime,
    on: { state, progress: k => { if (active && !!lib.get(wanted)?.cottage===cottage) $('readout').textContent = `${loading(lib.get(wanted))} ${Math.round(k * 100)}%`; }, lost: () => fail('The graphics card was reset. Reload the page to go on.') },
  })).catch(e => { engines.delete(cottage);throw e; }));
    return engines.get(cottage);
  }

  // Recorded motion owns its own renderer. Start the interactive hand only
  // when its tab is actually needed, especially on small or slow devices.
  let deferred = null;
  $('inspect').addEventListener('click', () => {
    if (deferred && deferred === wanted && active && !lib.filmed) prepare(deferred);
  });
  async function show(key) {
    deferred = null;
    if (scene) { scene.cancel(); scene.pause();scene.canvas.hidden=true;scene.canvas.removeAttribute('id'); }
    page.rest();
    liquid(null);
    active = true; wanted = key;
    document.body.classList.add('closeup');
    document.body.dataset.ready = 'loading';
    if(lib.get(key).study)scene=null;
    lib.show(key);
    if(lib.get(key).study)return;
    if(page.stillOnly){lib.offline('WebGL unavailable');return;}
    $('press').disabled=true;
    if (lib.filmed) {
      deferred = key;
      if (scene) scene.canvas.hidden = true;
      document.body.dataset.ready = 'recording';
      return;
    }
    return prepare(key);
  }
  async function prepare(key) {
    deferred = null;
    const entry=lib.get(key);
    document.body.dataset.ready = 'loading';
    $('readout').hidden = false; $('readout').textContent = loading(entry);
    try {
      const [ready, config] = await Promise.all([make(!!entry.cottage), lib.spec(key)]);
      if (wanted !== key) return;
      scene = ready;
      scene.canvas.id='closeup';
      scene.canvas.hidden = false;
      lib.bind(scene);
      if (!await scene.show(key, config) || wanted !== key) return;
      const entries=config.entries;
      const part=new URLSearchParams(location.search).get('part');
      const start=entries && (Object.hasOwn(entries,part)?entries[part]:entries.box);
      scene.setMode(start?.mode ?? mode,start?.grip);
      if (!lib.filmed) scene.resume();
      $('still').hidden = $('readout').hidden = true;
      $('press').disabled=false;
      document.body.dataset.ready = key;
    } catch (e) {
      console.error(e);
      if (wanted === key && entry) lib.offline(e);
      else if (wanted === key) fail('Could not open the object. ' + e.message);
    }
  }
  function hide() {
    if (!active) return;
    liquid(null);
    active = false; wanted = null; lib.clear();
    document.body.classList.remove('closeup');
    if (scene) { scene.cancel(); scene.pause(); scene.canvas.hidden = true; }
  }

  // A click on a button gives the keyboard back to the hand, or the space bar would press that button again.
  const act = f => e => { if (!scene || document.body.dataset.ready !== wanted) return; f(); if (e.detail) scene.canvas.focus({ preventScroll: true }); };
  buttons.forEach(b => b.onclick = act(() => scene.setMode(b.dataset.mode)));
  $('press').onclick = act(() => scene.toggle());
  const resetCloseup=act(()=>scene.reset());
  $('again').onclick = e=>StudyObjects.active?StudyObjects.reset():resetCloseup(e);
  tilt.oninput=()=>{
    if(live&&scene&&document.body.dataset.ready===wanted)scene.setTilt(Number(tilt.value));
  };
  action.onclick=act(()=>{
    if(!live)return;
    if(live.volumeMl<.05)scene.reset();
    else if(live.spray)scene.spray();
    else if(live.sloshing||live.targetDeg>0)scene.setTilt(0);
    else if(live.sealed)scene.slosh();
    else scene.setTilt(lib.get(wanted)?.vessel?.wide?75:112);
  });
  return { show, hide, view: () => scene?.view(), get active() { return active; }, get scene() { return scene; } };
};
