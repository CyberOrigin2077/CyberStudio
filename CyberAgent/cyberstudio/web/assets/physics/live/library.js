// A single inspector for both simulation archives. Model identity is distinct from
// a recording ID. Switching recordings reads the corresponding physical variant.
window.ObjectLibrary = async () => {
  'use strict';
  const $=id=>document.getElementById(id);
  const index=await objectIndex(), list=index.items;
  const video=$('video'),choices=$('take'), reports=new Map();
  let selected,api,filmed=false,fallback=false,reading=null,trace=null,frameHandle=0;
  const historyData=import('/assets/physics/live/closeup/src/fillTrace.js').then(m=>m.fillTrace).catch(()=>null);
  const put=(el,value)=>{if(el&&el.textContent!==value)el.textContent=value;};
  function paintMass(kg,ml,liquidKg,kind){
    put($('massTitle'),kind==='live'?'Current mass':'Replay mass');
    put($('massValue'),(kg*1000).toFixed(2));
    put($('fluidVolume'),ml.toFixed(2)+' mL');
    put($('fluidMass'),(liquidKg*1000).toFixed(2)+' g');
    put($('origin'),kind==='live'?'Live':'Replay');
    if($('origin').dataset.source!==kind)$('origin').dataset.source=kind;
  }
  function liveMass(key,q,mass){
    if(!selected||selected.key!==key||filmed||fallback)return;
    reading=[mass,q.volumeMl,q.liquidMassKg,'live'];
    paintMass(...reading);
  }
  function replayMass(seconds){
    if(!trace||!filmed||!Number.isFinite(video.duration)||video.duration<=0)return;
    const {series,shell,density}=trace;
    const i=Math.min(series.length-1,Math.max(0,Math.floor(series.length*seconds/video.duration+1e-4)));
    const ml=series[i],kg=ml*density*1e-6;
    paintMass(shell+kg,ml,kg,'replay');
  }
  function stopTrace(){
    if(frameHandle)video.cancelVideoFrameCallback?.(frameHandle);
    frameHandle=0;trace=null;
  }
  function watchFrame(){
    if(!trace||!filmed||frameHandle||!video.requestVideoFrameCallback)return;
    frameHandle=video.requestVideoFrameCallback((_,frame)=>{
      frameHandle=0;replayMass(frame.mediaTime);watchFrame();
    });
  }
  for(const name of ['loadedmetadata','seeked','timeupdate','ended'])
    video.addEventListener(name,()=>replayMass(video.currentTime));
  const node=(tag,text)=>Object.assign(document.createElement(tag),{textContent:text});
  const fixed=(n,places=1)=>Number(n.toFixed(places)).toString();
  function rows(id,pairs){
    $(id).replaceChildren(...pairs.flatMap(([label,value])=>[node('dt',label),node('dd',value)]));
  }
  function recording(){
    const route=selected.routes.find(rec=>rec.id===choices.value);
    if(!route)return;
    $('downloadScene').href=route.zip;
    $('recordingFile').href=route.video;
    $('actionBlend').hidden=!selected.kitchen;
    if(selected.kitchen)$('actionBlend').href=selected.root+'action/'+route.id+'.blend';
    else $('actionBlend').removeAttribute('href');
    const url=new URL(location.href);
    url.searchParams.set('object',selected.slug);
    url.searchParams.set('view','recording');
    url.searchParams.set('take',route.id);
    history.replaceState({},'',url);
    displayTake();
    MotionReplay.open(route.video,selected.kitchen?'kitchen':selected.part?'entries':'library',route.id);
  }
  function view(clip){
    filmed=clip;
    $('inspect').setAttribute('aria-pressed',!clip);
    $('recording').setAttribute('aria-pressed',clip);
    video.hidden=$('sources').hidden=!clip;
    $('tools').hidden=$('home').hidden=clip||fallback;
    document.body.classList.toggle('watching',clip);
    if(clip){api?.pause();recording();}
    else{
      MotionReplay.close();
      const url=new URL(location.href);
      if(url.searchParams.get('view')==='recording'){
        url.searchParams.delete('view');url.searchParams.delete('take');history.replaceState({},'',url);
      }
      if(document.body.dataset.ready===selected.key)api?.resume();
      displayTake();
    }
  }
  choices.onchange=recording;
  $('inspect').onclick=()=>view(false);
  $('recording').onclick=()=>view(true);
  function clear(){
    if(!selected)return;
    fallback=false;
    $('inspect').querySelector('span').textContent='3D view';
    document.body.classList.remove('still-preview','capturing','watching');
    stopTrace();reading=null;selected=null;filmed=false;api=null;
    $('still').hidden=$('sources').hidden=true;
    $('tools').hidden=$('home').hidden=false;
    MotionReplay.close();video.hidden=true;video.removeAttribute('src');video.load();
  }
  // An empty receiver can store different fluids in different recordings.
  // Keep the object's dry geometry and select the liquid from that take's source.
  const receivedFrom={
    'capture-dispenser':{cooking:'capture-cooking',plum:'capture-plum'},
    'kitchen-sprayer16':{'164442':'kitchen-soy16'},
    'kitchen-pan16':{'173849':'kitchen-cooking16','174226':'kitchen-sprayer16'},
    'kitchen-bowl16':{'170055':'kitchen-waterbowl16'},
  };
  function displayTake(){
    if(!selected)return;
    const item=selected,take=filmed?choices.value:item.scene;
    const model=reports.get(item.key)?.variants?.find(v=>v.scene===take)??item;
    const incoming=filmed&&list.get(receivedFrom[item.key]?.[take]);
    const o=incoming?{...model,volume_ml:0,shell_mass_kg:model.shell_mass_kg??model.mass_kg,
      density_kg_m3:incoming.density_kg_m3,viscosity_pa_s:incoming.viscosity_pa_s,
      surface_tension_n_m:incoming.surface_tension_n_m,
      fluid:{...model.fluid,role:'receiver',volume_source:'Empty receiver prior'}}:model;
    stopTrace();
    const fluid=o.volume_ml>0||!!(filmed&&o.fluid?.role&&o.density_kg_m3);
    delete $('origin').dataset.source;
    Materials.select(item,take);
    $('substanceKind').textContent=item.body_ids.length>1?'Assembly':'Rigid body';
    $('solidName').textContent=item.material;
    $('solidName').title=item.material;
    $('fluidLabel').textContent='Fluid · '+Materials.liquid(incoming||item);
    $('massTitle').textContent=fluid?'Filled mass':'Model mass';
    $('massValue').textContent=fixed(o.mass_kg*1000,2);
    $('muValue').textContent=fixed(o.friction,3);
    if(item.part)window.drawPart($('drawing'),item.id);
    else window.drawObject($('drawing'),item.id,o.dimensions_mm);
    rows('dimensions',[
      ['Dimensions',o.dimensions_mm.map(mm=>fixed(mm)).join(' × ')+' mm'],
      ...(fluid?[['Empty mass',fixed(o.shell_mass_kg*1000,2)+' g']]:[]),
      ['Collision shapes',o.collision_parts],
    ]);
    $('liquidProps').hidden=!fluid;
    if(fluid){
      const source=o.fluid?.volume_source??o.volume_source??item.volume_source;
      $('origin').textContent=/estimated from flow/i.test(source)?'Onset estimate':/computed from/i.test(source)?'Derived volume':/prior/i.test(source)?'Assumed volume':'Fitted volume';
      const liquid=[['Volume',fixed(o.volume_ml,2)+' mL'],['Liquid mass',fixed(o.volume_ml*o.density_kg_m3*.001,2)+' g'],['Density',fixed(o.density_kg_m3)+' kg/m³']];
      if(o.viscosity_pa_s!=null)liquid.push(['Viscosity',fixed(o.viscosity_pa_s*1000,3)+' mPa·s']);
      if(o.surface_tension_n_m!=null)liquid.push(['Surface tension',fixed(o.surface_tension_n_m*1000,2)+' mN/m']);
      rows('fluidRows',liquid);
      const cells=$('fluidRows').querySelectorAll('dd');
      cells[0].id='fluidVolume';cells[1].id='fluidMass';
      if(!filmed&&reading)paintMass(...reading);
      if(filmed)Promise.all([historyData,window.MotionReplay?.inventory(item.key,take)]).then(([data,volume])=>{
        const series=volume??data?.[item.key]?.[take];
        if(!series?.length||!filmed||selected!==item||take!==choices.value)return;
        trace={series,shell:o.shell_mass_kg,density:o.density_kg_m3};
        replayMass(video.currentTime);watchFrame();
      });
    }
    const tensor=o.display_shell_inertia_kg_m2??o.inertia_kg_m2;
    $('inertia').hidden=fluid||!tensor;
    if(!$('inertia').hidden){
      const diagonal=tensor.map((row,i)=>row[i]*1e6),peak=Math.max(...diagonal);
      $('axisValues').replaceChildren(...diagonal.map((value,i)=>{
        const line=node('div',''),bar=node('span',''),fill=node('i','');
        fill.style.width=(peak>0?100*value/peak:0)+'%';bar.append(fill);
        line.append(node('span','XYZ'[i]),bar,node('b',Number(value.toPrecision(4)).toString()));
        return line;
      }));
    }
    if(!reports.has(item.key)){
      if(!item.loading)item.loading=Materials.report(item).then(data=>{
        reports.set(item.key,data);
        if(selected===item)displayTake();
      }).catch(()=>{if(selected===item)$('solverNote').textContent='The parameter report could not be read.';})
        .finally(()=>{item.loading=null;});
      return;
    }
    const com=o.display_com_m??o.com_m;
    const extra=[['Rigid solver',o.solver],['Time step',fixed(o.time_step_s*1000,4)+' ms'],
      ['Gravity',fixed(Math.hypot(...o.gravity_m_s2),5)+' m/s²'],
      ['COM · mm',com.map(n=>fixed(n*1000,2)).join(' / ')]];
    if(o.fluid?.solver)extra.push(['Fluid solver',o.fluid.solver]);
    if(o.fluid?.particle_count!=null)extra.push(['Particles',o.fluid.particle_count.toLocaleString('en-US')]);
    if(filmed){
      extra.push(['3D replay','Capture + contact fit']);
      if(fluid)extra.push(['Volume trace','Simulated inventory']);
    }
    rows('solverData',extra);
    $('solverNote').textContent=item.kitchen?
      'Dimensions are estimates from imagery and matched objects. Mass and friction are model priors. The scene ZIP includes the pose evidence and solver diagnostics.' :item.part?
      'Mass uses the model prior'+(fluid?' and the initial water inventory':'')+'. Sliding friction is '+(/fit/i.test(o.friction_source)?'fitted from the recording.':'a model prior.')+' Coordinates use the displayed model frame.':
      'Mass and friction are model values. The center of mass uses the first body’s local axes. The JSON includes the inertia tensor.'+
      (fluid?' Density, viscosity and surface tension use material priors.':' Moments of inertia use the same axes through the center of mass.');
    if(filmed)$('solverNote').textContent+=' The viewer applies contact corrections to the captured motion. Scene downloads retain the archived tracks.';
  }
  function show(key){
    clear();
    const item=selected=list.get(key);
    document.body.classList.add('capturing');
    index.mark(item);index.downloads(item);
    $('identity').querySelector('.propertyScroll').scrollTop=0;
    $('touching').textContent='none';$('facts').replaceChildren();
    $('status').textContent='Preparing';
    for(const el of $('glyph').querySelectorAll('.on'))el.classList.remove('on');
    $('scope').textContent=item.volume_ml>0?
      'Tilt the vessel to move the free surface. Live interaction uses a reduced model. The report describes the archived simulation.':
      item.part?'Simulation opens the original interaction.':'The object ZIP includes collision geometry and model parameters.';
    choices.replaceChildren(...item.routes.map(r=>new Option(r.title,r.id)));
    const url=new URL(location.href),wanted=url.searchParams.get('take');
    choices.value=item.scenes.includes(wanted)?wanted:item.scene;
    choices.disabled=item.routes.length===1;
    $('simulate').hidden=!item.part||document.body.classList.contains('noWebGL');
    $('still').src=item.thumb;$('still').alt=item.name;$('still').hidden=false;
    $('details').open=false;$('solverData').replaceChildren();$('solverNote').textContent='';
    view(url.searchParams.get('view')==='recording');
  }
  async function spec(key){
    const o=list.get(key);
    const config=o.kitchen?(await import('/assets/physics/live/closeup/src/grip16.js')).kitchenSpec(o):o.part?(await import('/assets/physics/live/closeup/src/grips15.js')).partSpec(o):
      (await import('/assets/physics/live/closeup/src/captured.js')).makeSpec(o);
    if(o.volume_ml>0){
      const report=await Materials.report(o);
      const variant=report.variants.find(v=>v.scene===o.scene)??report.variants[0];
      const vessel=o.vessel??variant.fluid?.vessel;
      config.liquid={...o,...variant,key:o.key,id:o.id,
        vessel:o.id==='sprayer16'?{...vessel,dose_ml:.65,speed_m_s:1.69}:vessel};
    }
    config.url=o.mesh.replace('/assets/physics/live/','../');
    config.finish=(mat,mesh)=>{
      if(!config.collide(mesh)){
        mat.transparent=true;mat.depthWrite=false;
        if(o.part){mat.opacity=.76;mat.roughness=.12;}
        else if(o.id==='bottle')mat.opacity=.65;
        else{mat.color.multiplyScalar(.5);mat.opacity=.93;mat.color.g*=.74;mat.color.b*=.63;}
        mat.roughness=.12;mat.metalness=0;mesh.renderOrder=1;mesh.castShadow=false;
      }else if(mat.transparent&&mat.opacity<1){
        mat.depthWrite=false;mat.roughness=.115;mat.metalness=.02;
        if(mat.name.includes('Umber'))mat.opacity=.5;
        if(mat.name.includes('Flint'))mat.opacity=.21;
        mesh.renderOrder=3;mesh.castShadow=false;
      }
    };
    return config;
  }
  function offline(error){
    console.warn('Showing static preview',error);
    fallback=true;document.body.classList.add('still-preview');
    $('still').hidden=false;$('readout').hidden=true;
    $('status').textContent='Still preview · 3D unavailable';
    $('inspect').querySelector('span').textContent='Still';
    $('tools').hidden=$('home').hidden=true;
    document.body.dataset.ready='preview';
  }
  return {...index,show,clear,spec,offline,liveMass,get:key=>list.get(key),get filmed(){return filmed;},
    bind(scene){api=scene;if(filmed)scene.pause();}};
};
