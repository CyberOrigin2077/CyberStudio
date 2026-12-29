// Decode the exported world-space motion, never infer a 3D pose from the video.
window.MotionReplay=(()=>{
  'use strict';
  const T=window.THREE, $=id=>document.getElementById(id);
  const video=$('video'),stage=$('stage'),panel=$('motion'),viewport=$('trajectory');
  const slider=$('motionSeek'),play=$('motionPlay'),status=$('motionStatus');
  const image=$('observation'), ctx=image.getContext('2d',{alpha:false});
  const root='/assets/physics/live/';
  let active=null;
  const seconds=t=>t.toFixed(2)+' s';

  // The two views share the capture clock. Only a complete, matched set of
  // mesh, rigid transforms and contact corrections can be shown together.
  const edition=fetch(root+'replay-v2.json').then(r=>{
    if(!r.ok)throw Error('Missing replay index');
    return r.json();
  }).catch(()=>null);
  async function unpack(url,signal,record){
    const res=await fetch(url,{signal});
    if(!res.ok)throw Error('Motion archive '+res.status);
    let stream=res.body;
    if(record){
      const binary=await res.arrayBuffer();
      if(binary.byteLength!==record.bytes)throw Error('Incomplete motion file');
      if(globalThis.crypto?.subtle){
        const digest=await crypto.subtle.digest('SHA-256',binary);
        const hex=Array.from(new Uint8Array(digest),x=>x.toString(16).padStart(2,'0')).join('');
        if(hex!==record.sha256)throw Error('Motion file verification failed');
      }
      stream=new Blob([binary]).stream();
    }
    return new Response(stream.pipeThrough(new DecompressionStream('gzip'))).arrayBuffer();
  }
  async function motion(group,id,signal){
    const catalog=await edition;
    const take=catalog?.takes?.[group+'/'+id];
    if(!take)throw Error('Unrecognized recording');
    const asset=record=>unpack(catalog.local?root+'replay-v2/'+record.file:record.url,signal,record);
    const [data,patch,surface]=await Promise.all([
      take.motion?asset(take.motion):unpack(root+'motion/'+group+'/'+id+'.bin',signal,take.source?{bytes:take.originalBytes,sha256:take.source}:null),
      take.contact?asset(take.contact):null,
      take.liquid?asset(take.liquid):null
    ]);
    const size=new DataView(data).getUint32(0,true);
    const info=JSON.parse(new TextDecoder().decode(new Uint8Array(data,4,size)));
    if(info.version!==1||!info.n||!(info.fps>0))throw Error('Invalid motion archive');
    // Stored URLs are relative to the original host. On a static copy,
    // resolve them under the same base as the player and the archives.
    for(const p of info.parts)for(const key of ['url','texture']){
      if(!p[key])continue;
      const path=p[key].split('/live/')[1];
      if(!path||path.includes('..')||!/^[-a-zA-Z0-9_./]+$/.test(path))throw Error('Invalid asset path');
      p[key]=root+path;
    }
    const types={'<f4':Float32Array,'<u2':Uint16Array,'<u4':Uint32Array,u1:Uint8Array};
    function read([offset,count,type]){return new types[type](data,4+size+offset,count);}
    if(info.n!==take.frames)throw Error('The capture length has changed');
    const adjust=patch?window.ReplayContact.decode(patch,info):null;
    if(adjust&&adjust.source!==take.source)throw Error('Contact data belongs to another recording');
    // Keep the original part indices for the contact map. Reconstructed
    // liquid vertices are already in the corrected world coordinates.
    if(surface){
      const bytes=new DataView(surface).getUint32(0,true);
      const water=JSON.parse(new TextDecoder().decode(new Uint8Array(surface,4,bytes)));
      if(water.version!==1||water.n!==info.n||Math.abs(water.fps-info.fps)>.001||
         !water.parts?.length||water.parts.some(p=>p.kind!=='liquid'||p.frames?.length!==info.n||p.url||p.texture||p.m||p.show))
        throw Error('Fluid data belongs to another recording');
      const blocks=new Set();
      for(const p of water.parts)for(const f of p.frames)if(f){
        blocks.add(f.v);blocks.add(f.idx);
      }
      const get=block=>{
        if(!blocks.has(block))return read(block);
        const [offset,count,type]=block;
        return new types[type](surface,4+bytes+offset,count);
      };
      info.parts=info.parts.filter(p=>p.kind!=='liquid').concat(water.parts);
      return {info,read:get,adjust,take};
    }
    return {info,read,adjust,take};
  }

  // Source rectangles [x,y,w,h] in the 1920 × 1080 composite, before any
  // scaling. The library places its right eye below the main left-eye view.
  // Keep the original multi-view crops (including the tactile strip) intact.
  const cameraLayouts={
    kitchen:{
      left:[36,181,360,328],right:[410,181,360,328],
      wristL:[36,567,360,225],wristR:[410,567,360,225],
      all:[[24,141,755,917]]
    },
    library:{
      left:[96,132,848,680],right:[96,862,224,180],
      wristL:[344,862,288,180],wristR:[656,862,288,180],
      all:[[90,90,860,962],[968,827,431,226]]
    },
    fluid:{
      left:[36,138,352,282],right:[400,138,352,282],
      wristL:[36,432,352,220],wristR:[400,432,352,220],
      all:[[36,136,717,515],[36,702,1118,356]]
    },
    entries:{
      left:[36,112,470,376],right:[518,112,470,376],
      wristL:[36,501,470,294],wristR:[518,501,470,294],
      all:[[36,111,952,684],[36,821,1118,237]]
    }
  };
  function observation(group,id,on){
    const fluid=group==='entries'&&['bottle','onset','pour','scoop'].includes(id);
    const layout=cameraLayouts[fluid?'fluid':group]||cameraLayouts.entries;
    const picker=$('cameraView');
    let crop;
    function select(value){
      const key=Object.prototype.hasOwnProperty.call(layout,value)?value:'left';
      panel.dataset.camera=key;
      if(picker)picker.value=key;
      crop=key==='all'?layout.all:[layout[key]];
      const w=image.width=crop[0][2];
      image.height=crop.reduce((h,r)=>h+Math.round(r[3]*w/r[2]),0);
    }
    function draw(){
      if(video.readyState<2||video.seeking||!video.videoWidth||!video.videoHeight)return;
      const sx=video.videoWidth/1920,sy=video.videoHeight/1080,w=image.width;
      let y=0;
      for(const [x0,y0,cw,ch] of crop){
        const h=Math.round(ch*w/cw);
        ctx.drawImage(video,x0*sx,y0*sy,cw*sx,ch*sy,0,y,w,h);
        y+=h;
      }
    }
    select('left');
    // Redraw the decoded frame even when paused. The existing video remains
    // the sole playback clock, and its seeked handler covers in-flight seeks.
    if(picker)on(picker,'change',()=>{select(picker.value);draw();});
    return draw;
  }

  function buildScene(session,{info,read,adjust,take}){
    const {signal}=session.abort;
    const scene=new T.Scene(), camera=new T.OrthographicCamera(-1,1,1,-1,.002,12);
    const renderer=new T.WebGLRenderer({antialias:true,alpha:true});
    const canvas=renderer.domElement;
    canvas.setAttribute('aria-label','3D trajectory. Drag to rotate, Shift-drag to pan, scroll to zoom.');
    viewport.append(canvas);
    renderer.outputEncoding=T.sRGBEncoding;
    renderer.setPixelRatio(Math.min(devicePixelRatio,1.7));
    renderer.shadowMap.enabled=true;
    renderer.shadowMap.type=T.PCFSoftShadowMap;
    const controls=new T.OrbitControls(camera,canvas);
    controls.minZoom=.4;controls.maxZoom=12;controls.maxPolarAngle=Math.PI*.495;
    controls.screenSpacePanning=true;controls.zoomSpeed=1.2;
    const target=new T.Vector3(...(take.target||info.target));
    const frameWidth=take.width||info.width;
    const eye=new T.Vector3(...(take.eye||info.eye)).normalize().multiplyScalar(2);
    function paint(){if(!signal.aborted)renderer.render(scene,camera);}
    // Fixed framing keeps the scale constant. For a close view use the archived
    // grip point, or a smoothed camera path fitted to the animated hand mesh.
    // Filtering here never modifies hand vertices or object transforms.
    function handTrack(){
      const hands=info.parts.filter(p=>p.kind==='hand'&&p.count>100&&p.v);
      if(!hands.length)return;
      const path=new Float32Array(3*info.n),center=new T.Vector3(),pick=new T.Vector3();
      const shots=hands.map(p=>({p,v:read(p.v)}));
      const h=shots.find(({p})=>/^right/i.test(p.name))||shots[0];
      const {p,v}=h,stride=p.count*3;
      if(v.length!==info.n*stride)return;
      for(let i=0;i<info.n;i++){
        center.set(0,0,0);let count=0;
        for(let j=i*stride;j<(i+1)*stride;j+=21){
          if(p.scale)pick.set(p.origin[0]+v[j]*p.scale,p.origin[1]+v[j+1]*p.scale,p.origin[2]+v[j+2]*p.scale);
          else pick.fromArray(v,j);
          center.add(pick);count++;
        }
        center.multiplyScalar(1/count).toArray(path,i*3);
      }
      return path;
    }
    const path=info.grip?read(info.grip):handTrack();
    const grip=path&&new Float32Array(path.length);
    if(grip)for(let i=0;i<info.n;i++){
      const radius=Math.max(2,Math.ceil(.12*info.fps));
      const q=new T.Vector3();let weight=0;
      for(let j=Math.max(0,i-radius);j<=Math.min(info.n-1,i+radius);j++){
        const w=radius+1-Math.abs(j-i);
        q.addScaledVector(new T.Vector3().fromArray(path,j*3),w);weight+=w;
      }
      q.multiplyScalar(1/weight).toArray(grip,i*3);
    }

    const gripButton=$('gripReplay');
    let tracking=false,frameIndex=0;
    function focus(on){
      tracking=on;
      gripButton.setAttribute('aria-pressed',on);
      gripButton.textContent=on?'Following':'Follow';
      gripButton.title=on?'Stop following the hand':'Follow the hand';
      gripButton.setAttribute('aria-label',gripButton.title);
    }
    function home(){
      focus(false);
      camera.position.copy(target).add(eye);camera.zoom=1;camera.updateProjectionMatrix();
      controls.target.copy(target);controls.update();paint();
    }
    function followGrip(){
      focus(true);
      controls.target.fromArray(grip,frameIndex*3);
      camera.position.copy(info.grip?new T.Vector3(.25,.38,-1).normalize().multiplyScalar(2):eye).add(controls.target);
      camera.zoom=Math.max(1.12,frameWidth/(info.grip ? .229 : .286));camera.updateProjectionMatrix();
      controls.update();paint();
    }
    gripButton.hidden=!grip;
    if(grip)gripButton.addEventListener('click',()=>tracking?home():followGrip(),{signal});
    function pan(value){
      viewport.toggleAttribute('data-pan',value);
      $('panReplay').setAttribute('aria-pressed',value);
      controls.mouseButtons.LEFT=value?T.MOUSE.PAN:T.MOUSE.ROTATE;
      controls.touches.ONE=value?T.TOUCH.PAN:T.TOUCH.ROTATE;
    }
    function resize(){
      const w=viewport.clientWidth,h=viewport.clientHeight;
      if(!w||!h)return;
      const half=frameWidth/2*Math.max(1,w/h/1.38);
      Object.assign(camera,{left:-half,right:half,top:half*h/w,bottom:-half*h/w});
      camera.updateProjectionMatrix();renderer.setSize(w,h,false);paint();
    }
    const observer=new ResizeObserver(resize);
    const cache=new Map(),textures=new Map(),updates=[];
    function dispose(node){
      node.traverse(o=>{
        o.geometry?.dispose();
        for(const m of [].concat(o.material||[])){
          for(const v of Object.values(m))if(v?.isTexture)v.dispose();
          m.dispose();
        }
      });
    }
    let studio;
    session.release=()=>{
      observer.disconnect();controls.dispose();studio?.dispose();dispose(scene);
      for(const t of textures.values())t.dispose();
      renderer.dispose();renderer.forceContextLoss();canvas.remove();
    };
    home();pan(false);
    controls.addEventListener('change',paint);
    $('centerReplay').addEventListener('click',home,{signal});
    $('panReplay').addEventListener('click',()=>pan(!viewport.hasAttribute('data-pan')),{signal});
    observer.observe(viewport);
    function texture(url){
      if(!textures.has(url)){
        const tex=new T.TextureLoader().load(url,paint);
        tex.encoding=T.sRGBEncoding;tex.wrapS=tex.wrapT=T.RepeatWrapping;
        tex.anisotropy=Math.min(renderer.capabilities.getMaxAnisotropy(),4);
        textures.set(url,tex);
      }
      return textures.get(url);
    }
    studio=window.ReplayStage({renderer,scene,info,target,eye,texture});
    const material=studio.material;
    function geometry(g,part=g,at=0){
      const geom=new T.BufferGeometry(),src=read(g.v),size=g.count*3;
      const pos=new T.BufferAttribute(new Float32Array(size),3);
      geom.setAttribute('position',pos);geom.setIndex(new T.BufferAttribute(read(g.idx),1));
      if(g.uv)geom.setAttribute('uv',new T.BufferAttribute(read(g.uv),2));
      const fix=take.interpolateHand;
      const correctedFrame=fix&&part.kind==='hand'&&info.parts[fix.part]===part?fix.frame:-1;
      function sample(i){
        const offset=src.length>size?i*size:0;
        if(g.scale){
          const v=pos.array;
          for(let j=0;j<size;j++)v[j]=g.origin[j%3]+g.scale*src[offset+j];
        }else pos.array.set(src.subarray(offset,offset+size));
        if(adjust)adjust(part,i,pos.array);
      }
      function write(i){
        // One dropped hand pose is bracketed by two validated samples.
        // Use those same samples on playback, reverse stepping and seeks.
        if(i===correctedFrame&&i>0&&i+1<info.n){
          sample(i-1);
          const prev=pos.array.slice();
          sample(i+1);
          for(let j=0;j<size;j++)pos.array[j]=(prev[j]+pos.array[j])*.5;
        }else sample(i);
        pos.needsUpdate=true;geom.computeVertexNormals();
      }
      write(at);
      return {geom,update:src.length>size?write:null};
    }
    // The capture ends at the wrist. Seal that exact open boundary with a short
    // rounded cuff instead of extrapolating the elbow or moving a fingertip.
    function wrist(mesh){
      const hand=mesh.geometry,idx=hand.index.array,pos=hand.attributes.position;
      const edges=new Map(),n=pos.count;
      for(let i=0;i<idx.length;i+=3)for(let j=0;j<3;j++){
        const a=idx[i+j],b=idx[i+(j+1)%3],key=Math.min(a,b)*n+Math.max(a,b);
        if(edges.has(key))edges.delete(key);else edges.set(key,[a,b]);
      }
      if(edges.size<8||edges.size>64)return;
      const next=new Map(edges.values()),rim=[next.keys().next().value];
      while(rim.length<edges.size){
        const j=next.get(rim.at(-1));
        if(j===undefined||rim.includes(j))return;
        rim.push(j);
      }
      if(next.get(rim.at(-1))!==rim[0])return;
      const k=rim.length,profile=[[0,1],[.008,1.002],[.019,1.028],[.023,1.015],[.0248,.974],[.0254,.92],[.0254,.68],[.0254,.35]];
      const geom=new T.BufferGeometry(),last=k*profile.length;
      const v=new T.BufferAttribute(new Float32Array((last+1)*3),3);
      geom.setAttribute('position',v);
      const faces=[];
      for(let j=0;j<profile.length;j++)for(let i=0;i<k;i++){
        const a=j*k+i,b=j*k+(i+1)%k;
        if(j+1===profile.length)faces.push(b,a,last);
        else faces.push(b,a,a+k,b,a+k,b+k);
      }
      geom.setIndex(faces);
      // Keep the short wrist closure distinct from the scanned glove. All
      // materials share the same watertight ring, including the end plate.
      const band=(rgb,metalness,roughness)=>new T.MeshStandardMaterial({
        color:new T.Color(rgb).convertSRGBToLinear(),metalness,roughness,
        envMapIntensity:.88,side:T.DoubleSide
      });
      const graphite=band(0x293238,.28,.47),edge=band(0x849192,.64,.30);
      const inset=band(0x11191e,.27,.52),stripe=band(0x26aa77,.29,.36);
      const colors=[mesh.material,graphite,edge,inset,stripe];
      const trim=[0,1,1,4,2,1,3,3];
      for(let j=0;j<trim.length;j++)geom.addGroup(j*k*6,(j===trim.length-1?3:6)*k,trim[j]);
      const cap=new T.Mesh(geom,colors);
      cap.receiveShadow=cap.castShadow=true;cap.frustumCulled=false;mesh.add(cap);
      const ring=rim.map(()=>new T.Vector3()),dir=new T.Vector3(),palm=new T.Vector3(),mid=new T.Vector3(),q=new T.Vector3();
      function fit(){
        mid.set(0,0,0);palm.set(0,0,0);dir.set(0,0,0);
        for(let j=0;j<k;j++)mid.add(ring[j].fromBufferAttribute(pos,rim[j]));
        mid.multiplyScalar(1/k);
        let count=0;
        for(let j=0;j<n;j+=13){palm.add(q.fromBufferAttribute(pos,j));count++;}
        palm.multiplyScalar(1/count);
        for(let j=0;j<k;j++)ring[j].sub(mid);
        for(let j=0;j<k;j++)dir.add(q.crossVectors(ring[j],ring[(j+1)%k]));
        dir.normalize();
        if(dir.dot(palm.sub(mid))>0)dir.negate();
        for(let j=0;j<profile.length;j++){
          const [d,s]=profile[j];
          for(let i=0;i<k;i++){
            const r=ring[i],h=d-Math.min(1,d/.022)*r.dot(dir);
            q.copy(mid).addScaledVector(r,s).addScaledVector(dir,h);
            v.setXYZ(j*k+i,q.x,q.y,q.z);
          }
        }
        q.copy(mid).addScaledVector(dir,profile.at(-1)[0]);
        v.setXYZ(last,q.x,q.y,q.z);
        v.needsUpdate=true;geom.computeVertexNormals();
        for(let j=0;j<k;j++){
          const normal=geom.attributes.normal,src=hand.attributes.normal;
          q.fromBufferAttribute(src,rim[j]);
          normal.setXYZ(j,q.x,q.y,q.z);
        }
      }
      updates.push(fit);
    }
    function asset(url){
      if(!cache.has(url)){
        cache.set(url,fetch(url,{signal}).then(r=>{
          if(!r.ok)throw Error('Model '+r.status);
          return r.arrayBuffer();
        }).then(bytes=>new Promise((resolve,reject)=>{
          new T.GLTFLoader().parse(bytes,url.slice(0,url.lastIndexOf('/')+1),o=>{
            if(signal.aborted)dispose(o.scene);
            resolve(o.scene);
          },reject);
        })));
      }
      return cache.get(url);
    }
    async function part(p){
      if(p.kind==='sleeve'||(p.kind==='hand'&&p.count<100))return;
      const group=new T.Group();group.name=p.name;scene.add(group);
      const matrices=p.m&&read(p.m),show=p.show&&read(p.show);
      if(matrices)group.matrixAutoUpdate=false;
      if(matrices||show)updates.push(i=>{
        if(show)group.visible=!!show[i];
        if(matrices){
          group.matrix.fromArray(matrices,matrices.length===16?0:i*16);
          adjust?.matrix(p,i,group.matrix.elements);
          group.matrixWorldNeedsUpdate=true;
        }
      });
      if(p.url){
        const model=await asset(p.url);
        if(signal.aborted)return;
        const copy=model.clone(true),exclude=p.exclude&&new RegExp(p.exclude,'i');
        copy.traverse(node=>{
          if(exclude&&exclude.test(node.name))node.visible=false;
          if(node.isMesh)studio.dress(node,p);
        });
        group.add(copy);
      }else{
        const g=p.frames?null:geometry(p);
        const mesh=new T.Mesh(g?.geom||new T.BufferGeometry(),material(p));
        mesh.frustumCulled=false;studio.dress(mesh,p);group.add(mesh);
        if(g?.update)updates.push(g.update);
        if(g&&p.kind==='hand')wrist(mesh);
        if(p.frames)updates.push(i=>{
          const frame=p.frames[i];mesh.visible=!!frame;
          if(frame){mesh.geometry.dispose();mesh.geometry=geometry(frame,p,i).geom;}
        });
      }
    }
    return Promise.all(info.parts.map(part)).then(()=>{
      if(signal.aborted)return;
      resize();
      let last=-1;
      return i=>{
        if(last===i)return;
        if(tracking){
          const shift=new T.Vector3().fromArray(grip,3*i)
            .sub(new T.Vector3().fromArray(grip,3*frameIndex));
          controls.target.add(shift);camera.position.add(shift);
        }
        frameIndex=i;
        for(const step of updates)step(i);
        paint();last=i;
      };
    });
  }

  function close(){
    $('replayNotice').hidden=true;
    $('captureLabel').hidden=true;
    video.pause();
    if(!active)return;
    active.abort.abort();
    if(active.callback)video.cancelVideoFrameCallback(active.callback);
    active.release?.();active=null;
    panel.hidden=true;stage.classList.remove('replaying');video.controls=true;
    delete panel.dataset.edition;delete panel.dataset.ready;delete panel.dataset.frame;delete panel.dataset.take;
    delete panel.dataset.camera;
    if($('cameraView'))$('cameraView').value='left';
    video.removeAttribute('src');video.load();
  }

  async function open(url,group,id){
    close();
    const s=active={abort:new AbortController()}, {signal}=s.abort;
    const on=(node,type,fn)=>node.addEventListener(type,fn,{signal});
    $('replayFrame').textContent='';$('gripReplay').hidden=true;panel.hidden=false;panel.dataset.take=id;stage.classList.add('replaying');
    status.hidden=false;status.textContent='Loading motion…';
    slider.value=0;$('motionTime').textContent='0.00 s';$('motionDuration').textContent='';
    play.setAttribute('aria-label','Play');play.removeAttribute('data-playing');$('motionRate').value='1';
    video.hidden=false;video.muted=true;video.controls=false;video.preload='auto';video.removeAttribute('poster');
    const captureLabel=$('captureLabel');
    captureLabel.textContent='¼× repeat';
    const draw=observation(group,id,on);
    const first=new Promise((resolve,reject)=>{
      signal.addEventListener('abort',()=>reject(signal.reason),{once:true});
      on(video,'loadeddata',()=>{draw();resolve();});
      on(video,'error',()=>reject(Error('Recording unavailable')));
    });
    video.src=url;
    try{
      const [bundle]=await Promise.all([motion(group,id,signal),first]);
      if(signal.aborted)return;
      const update=await buildScene(s,bundle);
      if(signal.aborted)return;
      const {n,fps}=bundle.info;
      const max=Math.max(0,Math.round(video.duration*fps)-1);
      // Short Contact Lab takes contain one real-time pass and a 4× slow pass.
      const slow=group==='library'&&Math.abs(max+1-5*n)<=1;
      slider.max=max;$('motionDuration').textContent=seconds(video.duration);
      function frame(t){
        if(signal.aborted||video.readyState<2||video.seeking)return;
        const j=Math.min(max,Math.max(0,Math.floor(t*fps+.0001)));
        const i=Math.min(n-1,slow&&j>=n?Math.floor((j-n)/4):j);
        const repeat=slow&&j>=n;
        if(captureLabel.hidden===repeat)captureLabel.hidden=!repeat;
        draw();update(i);panel.dataset.frame=i;
        $('replayFrame').textContent=(i+1)+' / '+n;
        slider.value=j;$('motionTime').textContent=seconds(t);
      }
      function follow(){
        if(!video.requestVideoFrameCallback)return;
        s.callback=video.requestVideoFrameCallback((_,meta)=>{
          if(signal.aborted)return;
          frame(meta.mediaTime);follow();
        });
      }
      function seek(j){
        video.pause();slider.value=Math.max(0,Math.min(max,j));
        video.currentTime=(Number(slider.value)+.01)/fps;
      }
      const start=()=>video.play().catch(()=>{ /* A user gesture can resume. */ });
      on(slider,'input',()=>seek(+slider.value));
      on($('motionPrev'),'click',()=>seek(+slider.value-1));
      on($('motionNext'),'click',()=>seek(+slider.value+1));
      on($('motionRate'),'change',e=>video.playbackRate=+e.target.value);
      on(play,'click',()=>video.paused?start():video.pause());
      for(const event of ['play','pause'])on(video,event,()=>{
        play.toggleAttribute('data-playing',!video.paused);
        play.setAttribute('aria-label',video.paused?'Play':'Pause');
      });
      on(video,'seeked',()=>frame(video.currentTime));
      on(video,'timeupdate',()=>{
        // Browsers can throttle decoded-frame callbacks for a hidden video.
        if(!video.requestVideoFrameCallback||Math.abs(+slider.value-video.currentTime*fps)>3)frame(video.currentTime);
      });
      frame(video.currentTime);follow();status.hidden=true;panel.dataset.edition='2';panel.dataset.ready='true';
      video.playbackRate=1;start();
    }catch(error){
      if(signal.aborted)return;
      console.warn('3D replay unavailable, using the composite recording.',error);
      close();video.src=url;
      $('replayNotice').hidden=false;
      $('replayNotice').textContent='3D replay unavailable. Showing the recorded video.';
      video.play().catch(()=>{if(video.error)$('replayNotice').textContent='Could not load this recording.';});
    }
  }
  // Both measured cameras and the mass panel use the same presentation time.
  // Use the simulated contents of each vessel, excluding fluid in flight.
  const tables=new Map();
  async function inventory(key,id){
    const catalog=await edition,take=catalog?.takes?.['kitchen/'+id];
    const record=take?.inventory;
    if(!record)return;
    if(!tables.has(record.sha256)){
      const url=catalog.local?root+'replay-v2/'+record.file:record.url;
      const promise=unpack(url,undefined,record)
        .then(data=>JSON.parse(new TextDecoder().decode(data)))
        .catch(()=>{tables.delete(record.sha256);return null;});
      tables.set(record.sha256,promise);
    }
    const table=await tables.get(record.sha256);
    const values=table?.[key]?.[id];
    if(values?.length===take.frames&&values.every(n=>Number.isFinite(n)&&n>=0))return values;
  }
  return {open,close,inventory};

})();
