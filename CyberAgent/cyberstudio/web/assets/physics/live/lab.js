/* Interactive bench, fixed SI units. No camera frames or trajectory videos drive
   the live physics. A reference clip is fetched only on explicit request. */
(async()=>{
'use strict';
const D=DexTasks,T=THREE,$=id=>document.getElementById(id),V=(...a)=>new T.Vector3(...a);
const root='/assets/physics/live/',stage=$('stage'),video=$('video');
const scenes=D.scenes,fmt=n=>String(n).padStart(2,'0');
let lab,hand,ref=false,view='live',pending=0,drag=null,dirty=true,awake=1;
function error(e){console.error(e);$('readout').hidden=false;$('readout').textContent='Could not open the 3D scene. '+e.message+' • Reference video is available.';document.body.dataset.ready='error';}
const get=async url=>{const r=await fetch(url);if(!r.ok)throw Error(url+' '+r.status);return r.json();};
const library=await ObjectLibrary();
const {previewRecording}=library;
let current=library.requested();
const selectedTake=()=>new URLSearchParams(location.search).get('take');
const requested=()=>current.scenes.includes(selectedTake())?selectedTake():current.scene;
const closeup=CloseUp({library,get stillOnly(){return !renderer;},rest(){
  ++pending;
  if(lab){dispose(lab);lab=null;}
  show('live');canvas.hidden=true;
}});
function go(url){
  history.pushState({},'',url);
  open();
}
function open(){
  if($('materials').open)$('materials').close();
  const query=new URLSearchParams(location.search);
  const item=current=library.requested();
  if(item.study){
    const list=query.get('study')==='all';
    for(const k of ['study','scene','take','body','collection','context','part'])query.delete(k);
    if(query.get('view')!=='capture')query.delete('view');
    query.set('object',item.slug);
    if(query.toString()!==location.search.slice(1))history.replaceState({},'','?'+query);
    const opened=closeup.show(item.key);
    if(list)library.browseModels();
    return opened;
  }
  if(query.has('study')){
    query.delete('study');history.replaceState({},'','?'+query);
  }
  if(item.cottage){
    for(const k of ['scene','take','view','body','context'])query.delete(k);
    if(query.toString()!==location.search.slice(1))history.replaceState({},'','?'+query);
    if(library.openOverview())return;
    return closeup.show(item.key);
  }
  const supplied=query.get('take')||query.get('scene');
  const take=item.scenes.includes(supplied)?supplied:item.scene;
  if(supplied&&take!==supplied&&$('routeNotice').hidden){
    $('routeNotice').hidden=false;
    $('routeNotice').textContent='Recording unavailable. Showing the default take for '+item.name+'.';
  }
  if(take!==item.scene)query.set('take',take);
  else if(query.has('take')&&query.get('take')!==take)query.set('take',take);
  // A bookmarked task should still open the same object and take.
  if(previewRecording){
    if(['simulation','parameters'].includes(query.get('view')))query.delete('view');
    if(query.get('context')==='simulation')query.delete('context');
  }else if(item.scenes.includes(query.get('scene'))&&!query.has('view')&&item.part)query.set('view','simulation');
  const mode=query.get('view');
  if(!item.part&&['simulation','parameters'].includes(mode)&&$('routeNotice').hidden){
    $('routeNotice').hidden=false;
    $('routeNotice').textContent='This object has a preview and recorded actions only.';
    query.delete('view');
  }
  // Links to old tasks resolve to a model. History keeps the live, contextual
  // simulation separate so a return to 3D always shows just the selected object.
  if(query.has('scene')||query.has('body')||query.get('object')!==item.slug||query.toString()!==location.search.slice(1)){
    query.delete('scene');query.delete('body');query.set('object',item.slug);
    history.replaceState({},'','?'+query);
  }
  if(item.soft||item.part&&(['simulation','parameters'].includes(mode)||mode==='recording'&&query.get('context')==='simulation')){
    return load(take,item,mode==='parameters'?'par':mode==='recording'?'ref':'live');
  }
  const opened=closeup.show(item.key);
  if(mode==='materials')Materials.open();
  return opened;
}
addEventListener('popstate',open);
$('simulate').onclick=()=>{
  const take=$('take').value;
  go('?object='+current.slug+'&view=simulation'+(take!==current.scene?'&take='+take:''));
};
$('single').onclick=()=>go('?object='+current.slug+(lab&&lab.id!==current.scene?'&take='+lab.id:''));
const scene=new T.Scene(),cam=new T.PerspectiveCamera(32,1,.004,10);
let renderer;
try { renderer=new T.WebGLRenderer({antialias:true,alpha:false}); }
catch(e) {
  console.warn('WebGL unavailable. Showing object stills and recorded actions.', e);
  document.body.classList.add('noWebGL');
  $('live').lastChild.textContent='Still';
  $('hint').textContent='Enable WebGL for live motion. The recording and physical parameters remain available.';
}
const canvas=renderer?.domElement||document.createElement('canvas');
if(renderer)stage.prepend(canvas);
canvas.setAttribute('aria-label','CyberDex interactive 3D workbench');
const controls=new T.OrbitControls(cam,canvas);
controls.maxPolarAngle=Math.PI*.489;controls.minDistance=.14;controls.maxDistance=1.94;controls.enablePan=false;
controls.addEventListener('change',()=>{dirty=true;});
let post;
const lightPool={value:.5};
if(renderer){
  CyberStage.setup(renderer,scene,[0,0,0],'lab');
  // Use the same lab, physical materials, contact shadows and filmic pipeline as the CyberDex workspace.
  const gl=renderer.getContext(), info=gl.getExtension('WEBGL_debug_renderer_info');
  const software=info&&/swiftshader|llvmpipe/i.test(gl.getParameter(info.UNMASKED_RENDERER_WEBGL));
  const fullQuality=new URLSearchParams(location.search).get('quality')==='studio'||!software;
  post=fullQuality?CyberStage.post(renderer,scene,cam):null;
  if(!post){cam.layers.enable(1);renderer.toneMapping=T.ACESFilmicToneMapping;}
  scene.traverse(m=>{if(m.isSpotLight){m.shadow.mapSize.setScalar(fullQuality?2048:1024);m.shadow.normalBias=.00065;m.shadow.bias=-.00007;m.angle=.38;}});

  function texture(file){
    const t=new T.TextureLoader().load(root+file,()=>{dirty=true;});
    t.anisotropy=Math.min(12,renderer.capabilities.getMaxAnisotropy());
    t.wrapS=t.wrapT=T.RepeatWrapping;t.center.set(.5,.5);t.repeat.set(.92,.67);t.rotation=Math.PI/2;
    return t;
  }
  const albedo=texture('wood.jpg');albedo.encoding=T.sRGBEncoding;
  const wood=new T.MeshStandardMaterial({map:albedo,normalMap:texture('wood-normal.jpg'),normalScale:new T.Vector2(.08,.08),
    roughness:.78,envMapIntensity:.18});
  // Dark stained wood. Keep the original grain and its surface normals at the calibrated scale.
  wood.onBeforeCompile=shader=>{
    shader.uniforms.poolRadius=lightPool;
    shader.vertexShader='varying vec2 tablePosition;\n'+shader.vertexShader.replace('#include <begin_vertex>',
      '#include <begin_vertex>\ntablePosition=(modelMatrix*vec4(position,1.)).xz;');
    shader.fragmentShader='varying vec2 tablePosition;uniform float poolRadius;\n'+shader.fragmentShader;
    shader.fragmentShader=shader.fragmentShader.replace('#include <map_fragment>',`#include <map_fragment>
      float grain = dot(diffuseColor.rgb, vec3(.299,.587,.114));
      diffuseColor.rgb = vec3(.027,.036,.032) + vec3(.117,.114,.106) * grain;
    `).replace('#include <tonemapping_fragment>',`
      vec2 lightUV = tablePosition / poolRadius;
      float pool = exp(-dot(lightUV, lightUV) * 2.95);
      gl_FragColor.rgb *= (.145 + .74 * pool);
      #include <tonemapping_fragment>
    `);
  };
  CyberStage.bench(renderer,scene,{cx:0,cz:0,w:1.32,d:1.01,r:.045,t:.038},[],{theme:'lab',surface:wood});
  // A softly lit photographic sweep behind the table. No props block the orbit camera.
  const sweep=document.createElement('canvas');sweep.width=768;sweep.height=384;
  const backdrop=sweep.getContext('2d'),wash=backdrop.createRadialGradient(182,164,6,204,242,555);
  wash.addColorStop(0,'#52605b');wash.addColorStop(.42,'#25302c');wash.addColorStop(1,'#0c1411');
  backdrop.fillStyle=wash;backdrop.fillRect(0,0,768,384);
  scene.background=new T.CanvasTexture(sweep);scene.background.encoding=T.sRGBEncoding;
  const light=(hex,intensity,x,y,z)=>{const m=new T.DirectionalLight(new T.Color(hex).convertSRGBToLinear(),intensity);m.position.set(x,y,z);scene.add(m);};
  light(0xffe0bd,.32,-1.3,1.3,.62);light(0xd9eeff,.54,.8,1.03,-1.5);
  const edge=new T.Mesh(new T.BoxGeometry(1.26,.004,.96),new T.MeshStandardMaterial({color:0x9b7950,roughness:.3,metalness:.82}));
  edge.position.y=-.044;scene.add(CyberStage.decor(edge));
}
// Camera framing is independent of the contact frames and model transforms.
const viewpoints={
  pour:    [[-.008,.079,0],[-.3,.55,-1]],
  scoop:   [[.071,.062,0]],
  onset:   [[-.036,.106,0]],
  bottle:  [[-.026,.112,0],[1.18,.48,-1]],
  bread:   [[-.018,.032,0],[-.35,.64,1]],
  eggplant:[[0,.051,0],[.36,.7,1]],
  box:     [[0,.066,0]],
  spatula: [[.045,.081,0]],
  plate:   [[.012,.026,.04],[1,.88,.09]],
  key:     [[-.015,.029,0],[.58,1,1]]
};
function home(){
  if(!lab)return;
  const id=lab.id,distance=scenes[id][4]/(2*Math.tan(cam.fov*Math.PI/360))*Math.max(.91,1.01/cam.aspect);
  const [center,direction=[.33,.61,1]]=viewpoints[id];
  lightPool.value=scenes[id][4];
  controls.target.set(...center);
  cam.position.copy(V(...direction).normalize().multiplyScalar(distance).add(controls.target));
  controls.update();dirty=true;
}
function resize(){
  const w=stage.clientWidth,h=stage.clientHeight;if(!w||!h)return;
  renderer.setPixelRatio(Math.min(1.8,devicePixelRatio,Math.max(1,Math.sqrt(2200000/(w*h)))));
  renderer.setSize(w,h,false);const size=renderer.getDrawingBufferSize(new T.Vector2());post?.resize(size.x,size.y);cam.aspect=w/h;cam.updateProjectionMatrix();home();
}
if(renderer){new ResizeObserver(resize).observe(stage);resize();}
$('home').onclick=()=>StudyObjects.active?StudyObjects.resetView():closeup.active?closeup.view():home();
const handReady=renderer&&!previewRecording&&loadDexHand(scene,root).then(h=>hand=h);
function modelGroup(l){
  const alpha={bottle:[.16,.21],dispenser:[.46,.14],flask:[.34,.23],tray:[.34],basin:[.31]};
  for(const o of l.model.objects){
    const obj=l.bodies[o.id]=new T.Group();l.group.add(obj);obj.name=o.id;
    o.parts.forEach((p,i)=>{
      const geo=new T.BufferGeometry();
      geo.setAttribute('position',new T.Float32BufferAttribute(p.vertices,3));geo.setIndex(p.indices);
      if(p.normals?.length===p.vertices.length)geo.setAttribute('normal',new T.Float32BufferAttribute(p.normals,3));else geo.computeVertexNormals();
      const opacity=alpha[o.id]?.[i]??1,glass=opacity<1;
      const mat=new T.MeshStandardMaterial({color:new T.Color(...p.color),roughness:p.roughness,metalness:p.metallic||0,side:glass?T.FrontSide:T.DoubleSide,
        envMapIntensity:glass?.58:.53,transparent:glass,opacity,depthWrite:!glass});
      if(glass){
        // Fresnel edge reflections keep pale water legible through the side walls.
        mat.onBeforeCompile=shader=>{
          shader.fragmentShader=shader.fragmentShader.replace('#include <dithering_fragment>',
            'gl_FragColor.a=min(.94,gl_FragColor.a+.48*pow(1.-abs(dot(normalize(vViewPosition),normal)),3.));');
        };
      }
      const mesh=new T.Mesh(geo,mat);mesh.name=p.name;mesh.castShadow=true;mesh.receiveShadow=true;mesh.renderOrder=glass?5:0;obj.add(mesh);
    });
  }
  D.arrange(l.id,l.bodies,l.model);
  l.start=Object.fromEntries(Object.entries(l.bodies).map(([n,o])=>[n,{p:o.position.clone(),q:o.quaternion.clone()}]));
}
function dispose(l){
  if(!l)return;l.rigid?.dispose();l.liquid?.dispose();l.soft?.dispose();
  l.group.traverse(o=>{o.geometry?.dispose();o.material?.dispose();});scene.remove(l.group);
}
// Three ways to look at a scene: the live bench, the reference clip, and the parameters with their evidence.
// The physics rests while one of the other two covers the stage.
function show(mode){
  document.body.dataset.view=mode;
  view=mode;ref=mode!=='live';const clip=mode==='ref',par=mode==='par';
  video.hidden=!clip;$('ledger').hidden=!par;$('tools').hidden=ref;$('adjust').hidden=ref;$('caption').hidden=!clip;$('legend').hidden=!par;
  for(const id of ['live','ref','par'])$(id).setAttribute('aria-pressed',id===mode);
  $('heading').textContent=clip?scenes[lab?.id||requested()][5]:current.name;
  if(clip){
    const id=lab?.id||requested();
    MotionReplay.open('/assets/physics/'+id+'.mp4','entries',id);
  }else {MotionReplay.close();dirty=true;}
  if(par)ledger();
}
function saveView(mode){
  const url=new URL(location.href),q=url.searchParams;
  q.set('object',current.slug);
  if(previewRecording&&mode==='live')q.delete('view');
  else q.set('view',({live:'simulation',ref:'recording',par:'parameters'})[mode]);
  if(mode==='ref'&&!current.soft)q.set('context','simulation');else q.delete('context');
  if(lab)q.set('take',lab.id);
  history.replaceState(history.state,'',url);
}
function chooseView(mode){saveView(mode);show(mode);}
$('live').onclick=()=>chooseView('live');$('ref').onclick=()=>chooseView('ref');$('par').onclick=$('openPar').onclick=()=>chooseView('par');
const ORIGIN={fit:['Fit','Estimated so that the model reproduces the recording'],measured:['Measured','Read from the recording'],
  hand:['By hand','Picked by hand in the recorded frames, not measured'],
  derived:['Derived','Computed from other values'],prior:['Prior','Assumed, not taken from this recording'],numerical:['Numerical','A setting of the solver']};
// The parameter archive files a value that someone picked by hand in the frames as measured. Here it is a kind of its
// own and is not counted with what the recording gave.
const kindOf=r=>r.kind==='measured'&&/^Hand-picked/.test(r.evidence||'')?'hand':r.kind;
const ORDER=Object.keys(ORIGIN),found=r=>kindOf(r)==='fit'||kindOf(r)==='measured';
const REST={hand:'picked by hand',derived:'derived',prior:'assumed',numerical:'solver settings'};
const rest=list=>{const w=Object.keys(REST).filter(k=>list.some(r=>kindOf(r)===k)).map(k=>REST[k]);return w.length>1?w.slice(0,-1).join(', ')+' or '+w.at(-1):w[0]||'derived';};
// The two deformable objects are filed under the names of their parts. The three keys share an entry for their length.
const PARTS={bread:['loaf'],eggplant:['fruit','flesh','peel'],blade_a:['blade_a','key'],blade_b:['blade_b','key'],blade_c:['blade_c','key']};
const words=s=>{s=String(s).replace(/_/g,' ');return s.charAt(0).toUpperCase()+s.slice(1);};
const node=(tag,props,kids)=>{const n=document.createElement(tag);for(const k in props||{})k==='text'?n.textContent=props[k]:n.setAttribute(k,props[k]);n.append(...(kids||[]).filter(Boolean));return n;};
// Values are stored in SI units. Small lengths and masses read better in mm and g, angles in degrees.
function amount(r){
  const v=r.value,u=r.unit==='1'?'':r.unit||'';
  if(typeof v!=='number')return [v==null?'—':String(v),u];
  const cut=x=>String(+x.toPrecision(4)),small=v!==0&&Math.abs(v)<1;
  if(u==='m'&&small)return [cut(v*1000),'mm'];
  if(u==='kg'&&small)return [cut(v*1000),'g'];
  if(u==='rad')return [cut(v*180/Math.PI),'°'];
  return [cut(v),u];
}
let origin='found',needle='';
function ledger(){
  const l=lab,list=$('lgList');
  if(!l||!l.params){list.replaceChildren(node('p',{class:'lg-none',text:l?.paramsError||'Loading the parameters…'}));return;}
  const all=l.params.records,n=k=>all.filter(r=>kindOf(r)===k).length,hits=all.filter(found).length;
  $('lgLead').textContent=hits+' of '+all.length+' values measured or fitted';
  $('lgSub').textContent='The other '+(all.length-hits)+' are '+rest(all)+'.';
  $('lgBar').replaceChildren(...ORDER.filter(n).map(k=>node('i',{class:'k-'+k,style:'flex-grow:'+n(k),title:ORIGIN[k][0]+' · '+n(k)})));
  $('lgBar').setAttribute('aria-label',ORDER.map(k=>ORIGIN[k][0]+' '+n(k)).join(', '));
  const tabs=[['found','Measured + fitted',hits,'Fit and measured values'],...ORDER.filter(k=>k!=='hand'||n(k)).map(k=>[k,ORIGIN[k][0],n(k),ORIGIN[k][1]]),['all','All',all.length,'Every value of the run']];
  $('lgKinds').replaceChildren(...tabs.map(([id,name,count,hint])=>{
    const b=node('button',{type:'button','data-origin':id,'aria-pressed':id===origin,title:hint,class:ORIGIN[id]?'k-'+id:''},[ORIGIN[id]?node('i'):null,name,node('small',{text:count})]);
    b.onclick=()=>{origin=id;ledger();};return b;}));
  const matches=r=>[r.name,r.asset].some(field=>{
    const label=words(field);
    return [field,label,window.StudioLocale?.t(label,'zh')].some(text=>String(text||'').toLowerCase().includes(needle));
  });
  const rows=all.filter(r=>(origin==='all'||(origin==='found'?found(r):kindOf(r)===origin))&&(!needle||matches(r)));
  const names=[...new Set(rows.map(r=>r.asset))],place=a=>{const i=Object.keys(l.bodies).indexOf(a);return i<0?99:i;};
  names.sort((a,b)=>place(a)-place(b)||a.localeCompare(b));
  list.replaceChildren(...names.map(a=>{
    const mine=rows.filter(r=>r.asset===a).sort((x,y)=>ORDER.indexOf(kindOf(x))-ORDER.indexOf(kindOf(y))||x.name.localeCompare(y.name));
    return node('section',{class:'lg-group','data-asset':a},[node('h3',{},[l.bodies[a]?.userData.label||(l.bodies[a]?D.label(a):words(a)),node('small',{text:mine.length})]),...mine.map(entry)]);
  }));
  if(!rows.length)list.append(node('p',{class:'lg-none',text:needle?'No value with this name.':'No value of this kind in this scene.'}));
  list.scrollTop=0;pin();
}
// The hand is the same in every scene. What one grasp taught about it, in Pinch, is filed above the values of the
// scene under the same labels. A mass that is still assumed is what the same method could take on next.
let study=null;
get('/assets/scribe/scribe-fit.json').then(f=>{study=f;if(view==='par')pin();}).catch(()=>{});
const massOpen=r=>r.kind==='prior'&&r.name==='mass';
// The values a study of its own stands behind: the screen that shows the recording they were fitted to.
const studyOf=r=>r.source==='plate/rig/slide.npz'?'/slide':null;
function pin(){
  const f=study,box=$('lgStudy');if(!f?.fitted||!lab?.params)return;
  if(!box.firstChild){
    const n=f.grid.starts,b=f.baseline,fit=f.fitted,mu=f.parameters.find(p=>p.id==='pad_friction');
    const rest=f.parameters.filter(p=>p!==mu).map(p=>node('span',{class:'k-prior'},[node('i'),p.name+' '+(p.unit==='kg'?p.model_value*1000+' g':p.model_value)+' · '+ORIGIN.prior[0]+' · '+p.identified+': '+p.note+'.']));
    const row=node('div',{class:'lg-row','data-kind':'fit','data-id':'pinch.pad_friction',role:'button',tabindex:0,'aria-expanded':false},[
      node('span',{class:'lg-name'},[node('b',{text:mu.name+' of the CyberDex pads'}),node('small',{text:'One recorded Pinch grasp'})]),
      node('span',{class:'lg-val',title:'The hand model had '+b.pad_friction},[node('b',{text:b.pad_friction+' → ≥ '+fit.pad_friction})]),
      node('span',{class:'lg-kind k-fit',title:ORIGIN.fit[1]},[node('i'),ORIGIN.fit[0]]),
      node('span',{class:'lg-conf c-low',title:'Confidence: low'},[node('i'),node('i'),node('i')]),
      node('p',{class:'lg-why',text:'The fitted replay passes from '+Math.round(fit.carried_share*n)+' of '+n+' starts instead of '+Math.round(b.carried_share*n)+', at an assumed '+fit.mass_kg*1000+' g. Fitted in simulation to one recorded grasp, not measured on the pads.'}),
      node('p',{class:'lg-more'},[...rest,node('span',{text:'This study is separate. The guided grasp here moves objects toward a target.'}),
        node('span',{},[node('a',{href:'/pinch',text:'Open the grasp'}),'  ·  ',node('a',{href:'/fit',text:'Friction against mass'})])]),
    ]);
    const flip=()=>row.setAttribute('aria-expanded',row.getAttribute('aria-expanded')!=='true');
    row.onclick=e=>{if(!e.target.closest('a'))flip();};row.onkeydown=e=>{if((e.key==='Enter'||e.key===' ')&&!e.target.closest('a')){e.preventDefault();flip();}};
    box.append(node('details',{},[node('summary',{text:'Related study · Pinch friction'}),row,node('p',{class:'lg-open',id:'lgOpen'})]));
  }
  const mass=lab.params.records.filter(r=>r.name==='mass'),open=mass.filter(massOpen),show=node('button',{type:'button',id:'lgOpenShow',text:'Show assumed mass values'});
  show.onclick=()=>{origin='prior';needle='mass';$('lgFind').value='mass';ledger();};
  $('lgOpen').replaceChildren(...(open.length?[node('span',{},[node('b',{text:open.length+' of '+mass.length}),' '+(mass.length===1?'mass':'masses')+' in this scene '+(open.length===1?'is':'are')+' assumed.']),show]
    :[node('span',{text:'No assumed mass values in this scene.'})]));
  box.hidden=false;
}
function entry(r){
  const [v,u]=amount(r),same=r.bounds&&r.bounds[0]===r.bounds[1],kind=kindOf(r);
  const row=node('div',{class:'lg-row','data-kind':kind,'data-id':r.id,role:'button',tabindex:0,'aria-expanded':false},[
    node('span',{class:'lg-name'},[node('b',{text:words(r.name)}),node('small',{text:words(r.stage||'')}),
      massOpen(r)?node('em',{class:'lg-tag',title:'No mass measurement is available.',text:'unmeasured'}):null,
      studyOf(r)?node('em',{class:'lg-tag lg-study',title:'See how friction was estimated from the plate recording.',text:'Plate slide'}):null]),
    node('span',{class:'lg-val',title:r.value+' '+(r.unit==='1'?'':r.unit)},[node('b',{text:v}),node('small',{text:u})]),
    node('span',{class:'lg-kind k-'+kind,title:ORIGIN[kind]?.[1]||''},[node('i'),ORIGIN[kind]?.[0]||words(kind)]),
    node('span',{class:'lg-conf c-'+r.confidence,title:'Confidence: '+r.confidence},[node('i'),node('i'),node('i')]),
    node('div',{class:'lg-more'},[
      r.evidence?node('p',{class:'lg-why',text:r.evidence}):null,
      node('span',{text:'Source · '+(r.source||'not stated')}),
      node('span',{text:same||!r.bounds?(r.bounds_source||'No range was reported.'):'Range · '+r.bounds.map(x=>+Number(x).toPrecision(4)).join(' to ')+' '+(r.unit==='1'?'':r.unit)+(r.bounds_source?' · '+r.bounds_source:'')}),
      massOpen(r)?node('span',{text:'A lift depends on both mass and fingertip friction. Weigh the object for an independent mass measurement.'}):null,
      studyOf(r)?node('span',{},[node('a',{href:studyOf(r),text:'Review the plate recording and friction fit'} )]):null]),
  ]);
  const flip=()=>row.setAttribute('aria-expanded',row.getAttribute('aria-expanded')!=='true');
  row.onclick=e=>{if(!e.target.closest('a'))flip();};row.onkeydown=e=>{if((e.key==='Enter'||e.key===' ')&&!e.target.closest('a')){e.preventDefault();flip();}};
  return row;
}
$('lgFind').oninput=e=>{needle=e.target.value.trim().toLowerCase();ledger();};
// What the recording told about the selected object, next to its live state.
function known(){
  const l=lab,box=$('known');if(!l)return;
  if(!l.params){box.replaceChildren(node('p',{text:l.paramsError||'Loading…'}));$('knownCount').textContent='';return;}
  const parts=PARTS[l.active]||[l.active],own=l.params.records.filter(r=>parts.includes(r.asset)),scope=own.length?own:l.params.records,hits=scope.filter(found);
  $('knownCount').textContent=hits.length+' of '+scope.length;
  const rows=hits.slice(0,6).map(r=>{const [v,u]=amount(r);
    return node('div',{title:ORIGIN[kindOf(r)][0]+', confidence '+r.confidence},[node('span',{},[node('i',{class:'k-'+r.kind}),words(r.name)]),node('b',{text:v+(u?' '+u:'')})]);});
  box.replaceChildren(...rows,node('p',{text:!hits.length?'No direct measurements or fits. These '+scope.length+' values are '+rest(scope)+'.'
    :own.length?(hits.length>6?'And '+(hits.length-6)+' more. ':'')+'The other '+(scope.length-hits.length)+' values of this object are '+rest(scope.filter(r=>!found(r)))+'.'
    :'Scene-wide values. No separate data for this part.'}));
}
function fields(){
  const l=lab,n=l.active,opts=Object.keys(l.bodies),choice=$('choice');
  choice.replaceChildren(...opts.map(k=>new Option(l.bodies[k].userData.label||D.label(k),k,k===n,k===n)));
  $('count').textContent=fmt(opts.indexOf(n)+1)+' / '+fmt(opts.length);
  l.profile=library.byBody.get(l.soft?l.id:n);
  library.downloads(l.profile,true);
  $('sceneRef').replaceChildren(PhysicsDetails('Simulation details',[['Object ID',l.profile.slug],['Scene ID',l.id],['Simulation engine',l.profile.solver]]));
  $('choice').closest('.part').hidden=opts.length<2;
  $('object').title=l.soft?'Complete deformable model and solver':'Selected model, collisions, material and physical parameters';
  $('object').querySelector('span').textContent='Download object';
  $('sceneZip').href='/api/physics/objects?scene='+l.id;
  $('clipDownload').href='/assets/physics/'+l.id+'.mp4';
  const origins=l.soft?[]:['mass','sliding_friction'].map(k=>{
    const kind=l.params?.records.find(r=>r.asset===n&&r.name===k)?.kind;
    return ORIGIN[kind]&&{kind,description:ORIGIN[kind].join(' · ')};
  });
  updateBenchPanel(l,origins);
  $('method').textContent=(l.soft?(l.id==='bread'?'XPBD tetrahedral mesh.':'Deformable sections. This model can be cut in ten places; the recording has 19 cuts.'):
    'MuJoCo WASM.'+(l.liquid?' Reduced liquid model with estimated volume.':''))+' Guided grasp · unscored.';
  $('action').querySelector('span').textContent=l.soft?.actionLabel||scenes[l.id][3];
  $('tiltLabel').querySelector('span').textContent=l.soft?'Squeeze':'Tilt';
  $('tilt').min=l.soft?0:-140;$('tilt').max=l.soft?100:140;
  if(renderer)$('hint').textContent='Drag an object to lift and carry. Drag the table or empty space to orbit. Scroll to '+(l.held?'adjust height.':'zoom.');
  known();if(renderer&&!previewRecording)stats();dirty=true;
}
function sliders(){
  $('raise').value=0;$('height').textContent='0 mm';$('tilt').value=0;$('angle').textContent=lab.soft?'0%':'0°';
}
function focus(name){
  if(!lab||!lab.bodies[name])return;
  if(lab.held||lab.auto!==null)release();
  lab.active=name;fields();sliders();awake=.45;
  syncSelection();
}
function syncSelection(){
  if(!lab?.profile || lab.profile===current || !lab.profile.scenes.includes(lab.id))return;
  current=lab.profile;
  library.mark(current);
  saveView(view);
}
function mass(l){
  if(!l.liquid)return;
  const inv=l.liquid.inspect(),f=l.model.fluid;
  for(const [n,v] of [[f.source,inv.source],[f.receiver,inv.receiver]]){
    if(!n)continue;
    const o=l.model.objects.find(a=>a.id===n);if(o)l.rigid.setMass(n,o.mass+v*f.density_kgm3);
  }
}
function reset(){
  const l=lab;if(!l)return;
  controls.enabled=true;drag=null;l.held=null;l.auto=null;l.twist=0;l.angle=0;l.wristYaw=0;l.regrasp=0;l.active=scenes[l.id][2];
  l.rigid?.setGuard?.(false);l.soft?.reset();l.rigid?.reset();D.assembly(l);l.liquid?.reset();mass(l);l.rigid?.update(0);
  fields();sliders();hand.move(D.grip(l,l.active),false,0,true);awake=1;dirty=true;
  if(document.body.dataset.ready!=='loading')syncSelection();
}
async function load(id,item,mode){
  closeup.hide();canvas.hidden=false;
  origin='found';needle='';$('lgFind').value='';$('lgStudy').hidden=true;
  $('lgKinds').replaceChildren();$('lgBar').replaceChildren();$('lgLead').textContent='Scene parameters';$('lgSub').textContent='';
  if(lab){dispose(lab);lab=null;}
  library.mark(item);
  $('single').hidden=item.soft;
  $('live').lastChild.textContent=!renderer?'Still':previewRecording?'3D view':item.soft?'Deformation':'Simulation';
  $('live').querySelector('i').hidden=!item.soft;
  $('status').textContent='Preparing';
  if(!renderer){$('still').src=item.thumb;$('still').alt=item.name;$('still').hidden=false;}
  const ticket=++pending;document.body.dataset.ready='loading';show(mode);drag=null;controls.enabled=true;
  $('choice').disabled=true;for(const el of document.querySelectorAll('#benchLinks a:not(#all)'))el.removeAttribute('href');
  const l={id,bodies:{},group:new T.Group(),active:item.id,auto:null,held:null};
  const params=get('/api/physics/parameters?scene='+id).catch(e=>{l.paramsError='The parameters of this scene could not be read.';return null;});
  $('readout').hidden=false;$('readout').textContent='Loading '+scenes[id][1].toLowerCase()+'…';
  try{
    if(id==='eggplant'||id==='bread'){
      l.soft=await makeSoft({id,group:l.group,root});l.bodies=l.soft.bodies;
    }else{
      l.model=await get(root+'data/'+id+'.json');modelGroup(l);
      if(renderer)l.rigid=await makeRigid({id,group:l.group,bodies:l.bodies,model:l.model,root});
      if(renderer&&l.model.fluid.task)l.liquid=await makeLiquid({id,group:l.group,bodies:l.bodies,params:l.model.fluid,root,floorY:0});
    }
    await handReady;if(ticket!==pending){dispose(l);return;}
    l.params=await params;if(ticket!==pending){dispose(l);return;}
    lab=l;
    if(renderer){
      scene.add(l.group);
      // Bread and eggplant have no rigid grasp preset. Keep their existing
      // rest meshes and orbit camera, without starting the guided task.
      if(previewRecording)fields();else reset();
      home();
      if(l.active!==item.id)focus(item.id);
    }
    else fields();
    $('choice').disabled=false;$('readout').hidden=true;
    if(view==='par')ledger();
    document.body.dataset.ready=renderer?(item.soft?item.key:'simulation-'+id):'preview';
    if(new URLSearchParams(location.search).get('view')==='materials')Materials.open();

  }catch(e){dispose(l);if(ticket===pending){lab=null;error(e);}}
}
function stats(){
  const l=lab;if(!l)return;
  const data=[];
  if(l.liquid)data.push(...l.liquid.metrics());
  if(l.soft)data.push(...l.soft.metrics().slice(1));
  if(l.id==='bottle')data.push({label:'Cap travel',value:(l.twist/90).toFixed(2)+' mm'});
  if(l.rigid&&!l.liquid)data.push({label:'Height',value:Math.round(l.bodies[l.active].position.y*1000)+' mm'},{label:'Contacts',value:String(l.rigid.diagnostics.contacts)});
  const html=data.map(m=>'<div><span>'+m.label+'</span><b>'+m.value+'</b></div>').join('');
  if($('metrics').innerHTML!==html)$('metrics').innerHTML=html;
  const working=l.auto!==null||l.soft?.diagnostics.active;
  $('release').title=l.soft?.diagnostics.active?'Finish the current cut before releasing':'Open the fingers and let go';
  $('choice').disabled=!!l.soft?.diagnostics.active;
  $('tilt').disabled=$('raise').disabled=!!l.soft?.diagnostics.active;
  if(l.auto!==null && !l.soft){
    $('angle').textContent=Math.round(l.angle)+'°';$('tilt').value=l.angle;
    const delta=l.bodies[l.active].position.y-l.start[l.active].p.y;
    $('height').textContent=Math.round(1000*delta)+' mm';$('raise').value=Math.round(1000*delta);
  }
  $('status').textContent=working?'Guided motion':l.rigid?.diagnostics.blocked?'Contact limit':l.held?'Grasp engaged':'Ready to grasp';
  $('release').disabled=!!l.soft?.diagnostics.active||(!l.held&&!working);$('grab').disabled=!!l.held||working;$('lift').disabled=!!working;
  $('action').disabled=!!working||l.soft?.actionLabel==='Sliced';
}
function grab(){
  if(!lab||lab.soft?.diagnostics.active)return;
  if(lab.auto!==null)release();
  if(!lab.held){lab.rigid?.setGuard?.(true);if(!D.hold(lab,lab.active))return;sliders();fields();}
  awake=1;return lab.held;
}
function release(){
  if(!lab)return;
  if(lab.soft?.diagnostics.active)return;
  lab.auto=null;lab.rigid?.setGuard?.(false);D.release(lab);sliders();fields();controls.enabled=true;drag=null;awake=3;
}
function adjust(){
  if(!lab)return;
  const mm=+$('raise').value,a=+$('tilt').value,h=grab();if(!h)return;
  $('raise').value=mm;$('height').textContent=mm+' mm';$('tilt').value=a;$('angle').textContent=a+(lab.soft?'%':'°');
  const p=h.start.clone();p.y+=mm*.001;p.x=(h.goal||h.target).x;p.z=(h.goal||h.target).z;
  let q=h.startQ.clone();if(lab.soft)lab.soft.squeeze(a*.01);else q.premultiply(D.tilt(a));
  h.goal=p;h.rotation=q;
}
function lift(){if(!lab)return;grab();$('raise').value=Math.min(225,+$('raise').value+75);adjust();}
function action(){
  if(!lab||lab.auto!==null||lab.soft?.diagnostics.active)return;
  const l=lab;
  if(l.soft){
    if(l.id==='eggplant'){release();l.active='eggplant';fields();}
    else grab();
    if(l.soft.action()!==false){l.auto=0;awake=3;}
  }else{
    reset();if(l.id==='bottle'){l.active='cap';l.wristYaw=-.75;}if(l.id==='onset')l.active='closure';
    D.hold(l,l.active);l.auto=0;fields();
  }
}
$('choice').onchange=e=>focus(e.target.value);$('raise').oninput=$('tilt').oninput=adjust;
$('action').onclick=action;$('grab').onclick=grab;$('release').onclick=release;$('lift').onclick=lift;$('reset').onclick=reset;
const ray=new T.Raycaster(),mouse=new T.Vector2();
function point(e){
  const r=canvas.getBoundingClientRect();mouse.set((e.clientX-r.left)/r.width*2-1,1-(e.clientY-r.top)/r.height*2);ray.setFromCamera(mouse,cam);
}
function pick(e){
  if(previewRecording||!lab||ref)return null;point(e);
  const b=lab.bodies,entries=Object.entries(b);
  for(const hit of ray.intersectObjects(Object.values(b),true)){
    let o=hit.object;while(o){const pair=entries.find(([n,obj])=>obj===o);if(pair)return pair[0];o=o.parent;}
  }return null;
}
canvas.addEventListener('pointerdown',e=>{
  if(e.button!==0||drag||lab?.soft?.diagnostics.active)return;
  const n=pick(e);if(!n)return;
  e.stopImmediatePropagation();e.preventDefault();focus(n);const h=grab();if(!h)return;
  canvas.setPointerCapture(e.pointerId);controls.enabled=false;
  const plane=new T.Plane(V(0,1,0),-h.start.y),at=ray.ray.intersectPlane(plane,V());
  drag={plane,at,id:e.pointerId};$('raise').value=55;adjust();canvas.style.cursor='grabbing';
},true);
canvas.addEventListener('pointermove',e=>{
  if(drag&&drag.id===e.pointerId&&drag.at&&lab.held){
    point(e);const p=ray.ray.intersectPlane(drag.plane,V());if(!p)return;
    const h=lab.held,offset=p.sub(drag.at).clampLength(0,.38);
    h.goal.x=D.clamp(h.start.x+offset.x,-.36,.36);h.goal.z=D.clamp(h.start.z+offset.z,-.28,.28);
  }else if(!drag)canvas.style.cursor=pick(e)?'grab':'move';
});
for(const event of ['pointerup','pointercancel','lostpointercapture'])canvas.addEventListener(event,e=>{
  if(drag&&e.pointerId===drag.id){release();canvas.style.cursor='grab';}
},true);
canvas.addEventListener('wheel',e=>{
  if(!lab?.held||lab.auto!==null)return;e.preventDefault();e.stopImmediatePropagation();
  $('raise').value=+$('raise').value-Math.sign(e.deltaY)*10;adjust();
},{passive:false,capture:true});
addEventListener('keydown',e=>{
  if(previewRecording||!renderer||!lab||ref||document.querySelector('dialog[open]')||/INPUT|SELECT|BUTTON|A/.test(e.target.tagName)||e.ctrlKey||e.altKey||e.metaKey)return;
  const fn={g:grab,l:lift,r:reset,Escape:release,' ':action}[e.key];if(fn){e.preventDefault();fn();}
});
function step(dt){
  const l=lab;if(!l)return;
  if(l.auto!==null){
    l.auto+=dt;const prior=l.active;
    if(l.soft){
      if(l.auto>(l.id==='bread'?1.88:1.32)){l.auto=null;fields();awake=1;}
    }else if(D.guide(l,l.auto)){
      l.auto=null;
      if(['box','key'].includes(l.id)){
        // The sliders stay at the reached pose. Lift counts from the bench, and tilt from the pose without it.
        const h=l.held;
        h.startQ.copy(h.q).premultiply(D.tilt(-l.angle));l.rigid.setGuard(true);
        fields();
      }
      else release();
    }
    if(prior!==l.active)fields();
  }else if(l.held?.goal){
    const h=l.held;
    h.time+=dt;
    if(h.time>.25){
      const p=h.target.clone(),delta=h.goal.clone().sub(p);
      const goalV=delta.multiplyScalar(13).clampLength(0,.60);
      h.v=(h.v||V()).lerp(goalV,1-Math.exp(-26*dt));
      p.addScaledVector(h.v,dt);
      const q=h.q.clone().rotateTowards(h.rotation,Math.min(3.2*dt,h.q.angleTo(h.rotation)*(1-Math.exp(-13*dt))));
      D.move(l,p,q);
    }
  }
  const hadTool=!!l.soft?.toolGrip,cuts=l.soft?.diagnostics.cuts;
  l.rigid?.update(dt);l.soft?.update(dt);l.liquid?.update(dt);mass(l);
  if(cuts!==l.soft?.diagnostics.cuts)fields();
  hand.move(D.grip(l,l.active),!!(l.held||l.soft?.toolGrip),dt,hadTool&&!l.soft?.toolGrip);
}
let last=0,read=0;
function paint(){
  cam.updateMatrixWorld();const scale=stage.clientHeight*.05/(2*cam.position.distanceTo(controls.target)*Math.tan(cam.fov*Math.PI/360));
  $('scale').firstElementChild.style.width=scale+'px';
  if(post){post.focus=cam.position.distanceTo(controls.target);post.aperture=0;post.render();}
  else {renderer.shadowMap.needsUpdate=true;renderer.render(scene,cam);}
  dirty=false;
}
function frame(t){
  let dt=Math.min(.075,Math.max(.0001,(t-last)/1000));last=t;
  if(lab&&!ref&&!document.hidden){
    try{
      if(!previewRecording&&(awake>0||lab.held||lab.auto!==null||lab.soft?.diagnostics.active)){
        awake-=dt;
        const steps=Math.ceil(dt/.023);for(let i=0;i<steps;i++)step(dt/steps);dirty=true;
      }
      if(dirty)paint();
      if(!previewRecording&&t-read>90){stats();read=t;}
    }catch(e){error(e);dispose(lab);lab=null;}
  }
  requestAnimationFrame(frame);
}
if(renderer)requestAnimationFrame(frame);
library.mount(open);
await open();
})().catch(e=>{console.error(e);document.getElementById('readout').textContent='3D could not start. '+e.message;});
