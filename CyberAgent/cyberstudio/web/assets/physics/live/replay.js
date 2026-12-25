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

  async function motion(group,id,signal){
    const res=await fetch(root+'motion/'+group+'/'+id+'.bin',{signal});
    if(!res.ok)throw Error('Motion archive '+res.status);
    const data=await new Response(res.body.pipeThrough(new DecompressionStream('gzip'))).arrayBuffer();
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
    return {info,read};
  }

  // Rectangles are in original 1920 x 1080 composite coordinates. Crop out
  // the baked render, retaining the separate tactile strip in earlier editions.
  function observation(group,id){
    const fluid=['bottle','onset','pour','scoop'].includes(id);
    const crop=group==='kitchen'?[[24,141,755,917]]:
      group==='library'?[[90,90,860,962],[968,827,431,226]]:
      fluid?[[36,136,717,515],[36,702,1118,356]]:[[36,111,952,684],[36,821,1118,237]];
    const w=image.width=crop[0][2];
    image.height=crop.reduce((h,r)=>h+Math.round(r[3]*w/r[2]),0);
    return ()=>{
      const sx=video.videoWidth/1920,sy=video.videoHeight/1080;
      let y=0;
      for(const [x0,y0,cw,ch] of crop){
        const h=Math.round(ch*w/cw);
        ctx.drawImage(video,x0*sx,y0*sy,cw*sx,ch*sy,0,y,w,h);
        y+=h;
      }
    };
  }

  function buildScene(session,{info,read}){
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
    const target=new T.Vector3(...info.target);
    const eye=new T.Vector3(...info.eye).normalize().multiplyScalar(2);
    function paint(){if(!signal.aborted)renderer.render(scene,camera);}
    const grip=info.grip&&read(info.grip);
    const gripButton=$('gripReplay');
    let tracking=false,frameIndex=0;
    function focus(on){
      tracking=on;
      gripButton.setAttribute('aria-pressed',on);
    }
    function home(){
      focus(false);
      camera.position.copy(target).add(eye);camera.zoom=1;camera.updateProjectionMatrix();
      controls.target.copy(target);controls.update();paint();
    }
    function followGrip(){
      focus(true);
      controls.target.fromArray(grip,frameIndex*3);
      camera.position.set(.25,.38,-1).normalize().multiplyScalar(2).add(controls.target);
      camera.zoom=info.width/.229;camera.updateProjectionMatrix();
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
      const half=info.width/2*Math.max(1,w/h/1.38);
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
    session.release=()=>{
      observer.disconnect();controls.dispose();dispose(scene);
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
    scene.add(new T.HemisphereLight(0xfff8ed,0xb2baca,.45));
    function light(x,y,z,color,power){
      const l=new T.DirectionalLight(color,power);
      l.position.set(x,y,z).add(target);l.target.position.copy(target);
      scene.add(l,l.target);return l;
    }
    const side=eye.z>0?1:-1;
    const key=light(-.65,1,.42*side,0xfff3df,.54);
    light(.5,.38,-.75*side,0xcce4ff,.32);
    key.castShadow=true;key.shadow.mapSize.set(1024,1024);
    const span=Math.max(.42,info.width*.88);
    Object.assign(key.shadow.camera,{left:-span,right:span,top:span,bottom:-span,near:.05,far:3});
    key.shadow.camera.updateProjectionMatrix();key.shadow.normalBias=.00065;key.shadow.bias=-.00008;
    const wood=texture(root+'wood.jpg');wood.repeat.set(3.4,3.4);
    const desk=new T.Mesh(new T.PlaneGeometry(8,8),new T.MeshStandardMaterial({
      roughness:.6,color:0x90979c,map:wood
    }));
    desk.rotation.x=-Math.PI/2;desk.position.set(target.x,info.floor,target.z);
    desk.receiveShadow=true;scene.add(desk);

    function material(p){
      const liquid=p.kind==='liquid',glass=p.kind==='glass',metal=p.kind==='metal';
      const m=new T.MeshStandardMaterial({
        color:new T.Color(p.color).convertSRGBToLinear(),side:T.DoubleSide,
        roughness:(glass||liquid) ? .13 : metal ? .32 : p.kind==='hand' ? .58 : .67,
        metalness:metal ? .48 : 0,transparent:glass||liquid,opacity:glass ? .28 : liquid ? .72 : 1,
        depthWrite:!glass
      });
      if(p.texture){m.map=texture(p.texture);m.color.setHex(0xffffff);}
      return m;
    }
    function geometry(g){
      const geom=new T.BufferGeometry(),src=read(g.v),size=g.count*3;
      const pos=new T.BufferAttribute(new Float32Array(size),3);
      geom.setAttribute('position',pos);geom.setIndex(new T.BufferAttribute(read(g.idx),1));
      if(g.uv)geom.setAttribute('uv',new T.BufferAttribute(read(g.uv),2));
      function write(i){
        const offset=src.length>size?i*size:0;
        if(g.scale){
          const v=pos.array;
          for(let j=0;j<size;j++)v[j]=g.origin[j%3]+g.scale*src[offset+j];
        }else pos.array.set(src.subarray(offset,offset+size));
        pos.needsUpdate=true;geom.computeVertexNormals();
      }
      write(0);
      return {geom,update:src.length>size?write:null};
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
      const group=new T.Group();group.name=p.name;scene.add(group);
      const matrices=p.m&&read(p.m),show=p.show&&read(p.show);
      if(matrices)group.matrixAutoUpdate=false;
      if(matrices||show)updates.push(i=>{
        if(show)group.visible=!!show[i];
        if(matrices){
          group.matrix.fromArray(matrices,matrices.length===16?0:i*16);
          group.matrixWorldNeedsUpdate=true;
        }
      });
      if(p.url){
        const model=await asset(p.url);
        if(signal.aborted)return;
        const copy=model.clone(true),exclude=p.exclude&&new RegExp(p.exclude,'i');
        copy.traverse(node=>{
          if(exclude&&exclude.test(node.name))node.visible=false;
          if(node.isMesh){
            node.castShadow=!node.material.transparent;node.receiveShadow=true;
            if(node.material.transparent){node.material.depthWrite=false;node.renderOrder=3;}
          }
        });
        group.add(copy);
      }else{
        const g=p.frames?null:geometry(p);
        const mesh=new T.Mesh(g?.geom||new T.BufferGeometry(),material(p));
        mesh.frustumCulled=false;mesh.castShadow=!mesh.material.transparent;
        mesh.receiveShadow=true;group.add(mesh);
        if(g?.update)updates.push(g.update);
        if(p.frames)updates.push(i=>{
          const frame=p.frames[i];mesh.visible=!!frame;
          if(frame){mesh.geometry.dispose();mesh.geometry=geometry(frame).geom;}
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
    video.pause();
    if(!active)return;
    active.abort.abort();
    if(active.callback)video.cancelVideoFrameCallback(active.callback);
    active.release?.();active=null;
    panel.hidden=true;stage.classList.remove('replaying');video.controls=true;
    delete panel.dataset.ready;delete panel.dataset.frame;delete panel.dataset.take;
    video.removeAttribute('src');video.load();
  }

  async function open(url,group,id){
    close();
    const s=active={abort:new AbortController()}, {signal}=s.abort;
    const on=(node,type,fn)=>node.addEventListener(type,fn,{signal});
    $('gripReplay').hidden=true;panel.hidden=false;panel.dataset.take=id;stage.classList.add('replaying');
    status.hidden=false;status.textContent='Loading motion…';
    slider.value=0;$('motionTime').textContent='0.00 s';$('motionDuration').textContent='';
    play.setAttribute('aria-label','Play');play.removeAttribute('data-playing');$('motionRate').value='1';
    video.hidden=false;video.muted=true;video.controls=false;video.preload='auto';video.removeAttribute('poster');
    const draw=observation(group,id);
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
        draw();update(i);panel.dataset.frame=i;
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
      frame(video.currentTime);follow();status.hidden=true;panel.dataset.ready='true';
      video.playbackRate=1;start();
    }catch(error){
      if(signal.aborted)return;
      console.warn('3D replay unavailable, using the composite recording.',error);
      close();video.src=url;video.play().catch(()=>{});
    }
  }
  return {open,close};
})();
