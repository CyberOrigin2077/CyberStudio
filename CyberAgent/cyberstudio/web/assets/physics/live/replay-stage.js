// Lighting and finishes for the recording viewer. All distances are in metres.
// This module never edits a recorded transform, a vertex or a simulation input.
window.ReplayStage = ({renderer,scene,info,target,eye,texture}) => {
  const T=window.THREE;
  const color=hex=>new T.Color(hex).convertSRGBToLinear();
  const side=eye.z<0?-1:1;
  const width=Math.max(.25,info.width);
  const origin=new T.Vector3();
  const previous={environment:scene.environment,background:scene.background,
    tone:renderer.toneMapping,exposure:renderer.toneMappingExposure};
  renderer.toneMapping=T.ACESFilmicToneMapping;
  renderer.toneMappingExposure=.80;
  scene.background=new T.Color(0x30363c);

  // Render a tiny, separate photographic studio into one prefiltered texture.
  // The softboxes appear only in reflections, even when orbiting beyond the set.
  function reflections(){
    if(!T.PMREMGenerator || renderer.capabilities.maxTextureSize<1024)return null;
    const room=new T.Scene(),panel=new T.PlaneGeometry(1,1);
    const cards=[];
    function card(x,y,z,w,h,tint,intensity){
      const m=new T.MeshBasicMaterial({color:color(tint).multiplyScalar(intensity),side:T.DoubleSide});
      const box=new T.Mesh(panel,m);
      box.position.set(x*side,y,z*side);box.scale.set(w,h,1);box.lookAt(origin);
      cards.push(m);room.add(box);
    }
    card(-.82,1.13,.92,1.20,.75,0xfff3df,3.62);
    card( .26,.81,-1.1,1.80,.22,0xdcecff,5.42);
    card(-1.3,.13,.12,.19,1.39,0xffe4bb,4.20);
    card(1.16,.39,.81,.48,.86,0xe2eeff,1.50);
    card(1.12,.11,-.44,.12,1.65,0xe4f0ff,3.70);
    card( .1,-1.5,.16,3.3,2.4,0x778896,.20);
    const pmrem=new T.PMREMGenerator(renderer);
    const prevTarget=renderer.getRenderTarget();
    const clear=renderer.autoClear,encoding=renderer.outputEncoding,tm=renderer.toneMapping;
    try{
      room.background=new T.Color(0x2a323b);
      return pmrem.fromScene(room,0,.07,8);
    }catch(e){
      console.warn('Studio reflections unavailable. Using direct lights.',e);
      return null;
    }finally{
      renderer.setRenderTarget(prevTarget);
      renderer.autoClear=clear;renderer.outputEncoding=encoding;renderer.toneMapping=tm;
      pmrem.dispose();panel.dispose();for(const m of cards)m.dispose();
    }
  }
  const probe=reflections();
  if(probe)scene.environment=probe.texture;
  const rig=new T.Group();
  rig.name='Recording studio';
  scene.add(rig);
  rig.add(new T.HemisphereLight(color(0xf6f8ff),color(0xa29a90),probe ? .148 : .37));
  function light(x,y,z,hex,strength){
    const source=new T.DirectionalLight(color(hex),strength);
    source.position.set(x*side,y,z*side).normalize().multiplyScalar(2.1).add(target);
    source.target.position.copy(target);rig.add(source,source.target);
    return source;
  }
  const key=light(-.80,1.17,.69,0xffefda,1.17);
  light(.29,.45,-.94,0xd7eaff,.68);
  light(.81,.29,.60,0xe1edff,.11);
  const mobile=renderer.capabilities.maxTextureSize<4096||window.matchMedia?.('(pointer: coarse)')?.matches;
  const size=mobile?1024:1536;
  const span=Math.max(.33,.82*width),near=.05,far=4.1;
  key.castShadow=true;key.shadow.mapSize.set(size,size);
  const camera=key.shadow.camera;
  Object.assign(camera,{left:-span,right:span,top:span,bottom:-span,near,far});
  camera.updateProjectionMatrix();
  key.shadow.normalBias=.00029;key.shadow.bias=-.000044;
  renderer.shadowMap.enabled=true;
  renderer.shadowMap.type=T.PCFSoftShadowMap;

  // Contact-hardening shadows are restricted to the tabletop. The moving
  // subjects keep the standard filtered shadow path on the shared depth map.
  const deskMaterial=new T.MeshStandardMaterial({
    color:new T.Color(.034,.041,.049),roughness:.77,metalness:.012,
    dithering:true,envMapIntensity:.15
  });
  deskMaterial.onBeforeCompile=shader=>{
    shader.uniforms.poolWidth={value:width};
    shader.uniforms.studioSide={value:side};
    shader.uniforms.shadowRange={value:new T.Vector2(1/(2*span),far-near)};
    shader.vertexShader='varying vec2 tabletop;\n'+shader.vertexShader.replace(
      '#include <begin_vertex>','#include <begin_vertex>\n tabletop=position.xy;');
    shader.fragmentShader='varying vec2 tabletop;\nuniform float poolWidth;\nuniform float studioSide;\nuniform vec2 shadowRange;\n'+
      shader.fragmentShader.replace('#include <color_fragment>',`
        #include <color_fragment>
        vec2 p=tabletop*studioSide/poolWidth;
        vec2 pool=(p-vec2(-.105,.04))*vec2(1.12,1.53);
        float lightPool=exp(-dot(pool,pool)*1.44);
        float sweep=exp(-pow(abs(p.y+.33*p.x-.32)*3.,2.));
        diffuseColor.rgb*=.47+.79*lightPool;
        diffuseColor.rgb+=vec3(.003,.0055,.008)*sweep;
      `).replace('#include <dithering_fragment>',`
        gl_FragColor.rgb=mix(gl_FragColor.rgb,vec3(.1882,.2118,.2353),
          smoothstep(.72,2.3,length(tabletop)/poolWidth));
        #include <dithering_fragment>
      `);
    if(mobile||!T.ShaderChunk.shadowmap_pars_fragment.includes('float getShadow('))return;
    // Projected depth is linear for the orthographic key. Estimate the
    // blocker gap in metres first, then widen the penumbra for lifted parts.
    shader.fragmentShader=shader.fragmentShader.replace('#include <shadowmap_pars_fragment>',`
      #include <shadowmap_pars_fragment>
      #ifdef USE_SHADOWMAP
      float deskLight=1.;
      float deskVisibility(sampler2D mapDepth, vec2 mapSize, float bias, float radius, vec4 q){
        vec3 p=q.xyz/q.w;
        if(any(lessThan(p,vec3(0.)))||any(greaterThan(p,vec3(1.))))return 1.;
        p.z+=bias;
        float gap=0.;
        float count=0.;
        mat2 turn=mat2(-.737369,.675490,-.675490,-.737369);
        vec2 axis=vec2(.8,.6);
        for(int j=0;j<9;j++){
          vec2 d=axis*sqrt(float(j)*.125)*.010*shadowRange.x;
          float z=unpackRGBAToDepth(texture2D(mapDepth,p.xy+d));
          float weight=step(z,p.z);
          gap+=weight*max(p.z-z,0.);
          count+=weight;
          axis=turn*axis;
        }
        if(count==0.)return 1.;
        float h=gap*shadowRange.y/count;
        float extent=1.20/mapSize.x+min(.010,h*.072)*shadowRange.x;
        float sum=0.,weights=0.;
        for(int j=0;j<19;j++){
          float r=(float(j)+.25)/19.;
          float w=1.-.71*r;
          vec2 d=axis*sqrt(r)*extent;
          sum+=w*texture2DCompare(mapDepth,p.xy+d,p.z);
          weights+=w;
          axis=turn*axis;
        }
        deskLight=sum/weights;
        return deskLight;
      }
      #define getShadow deskVisibility
      #endif
    `).replace('#include <lights_fragment_end>',`
      #include <lights_fragment_end>
      reflectedLight.directSpecular*=.14;
      reflectedLight.indirectSpecular*=.48;
      #ifdef USE_SHADOWMAP
        reflectedLight.indirectDiffuse*=mix(.68,1.,deskLight);
        reflectedLight.indirectSpecular*=mix(.76,1.,deskLight);
      #endif
    `);
  };
  const desk=new T.Mesh(new T.PlaneGeometry(30,30),deskMaterial);
  desk.name='Graphite tabletop';desk.rotation.x=-Math.PI/2;
  desk.position.set(target.x,info.floor,target.z);
  desk.receiveShadow=true;rig.add(desk);

  // Preserve the recorded liquid surface. Increase reflected light at
  // grazing angles and keep the liquid behind the outer shell in draw order.
  function fresnel(shader){
    shader.fragmentShader=shader.fragmentShader.replace('#include <tonemapping_fragment>',`
      float steep=1.-clamp(abs(dot(normal,geometry.viewDir)),0.,1.);
      float edge=pow(steep,4.);
      vec3 reflected=reflectedLight.directSpecular+reflectedLight.indirectSpecular;
      gl_FragColor.rgb=reflected+max(gl_FragColor.rgb-reflected,vec3(0.))*(1.-.46*steep*steep);
      float spec=dot(reflected,vec3(.2126,.7152,.0722));
      gl_FragColor.a=mix(gl_FragColor.a,1.,clamp(.69*edge+.74*spec,0.,.93));
      #include <tonemapping_fragment>
    `);
  }
  const finished=new WeakSet();
  function finish(m,kind){
    if(!m||finished.has(m)||!m.isMeshStandardMaterial)return;
    finished.add(m);
    const liquid=kind==='liquid'||/^(liquid|water$|soy sauce$|cooking wine$|oil$)/i.test(m.name);
    const tinted=m.color.b<m.color.r*.6;
    if(liquid||kind==='glass'||m.transparent){
      m.transparent=true;m.depthWrite=liquid;
      m.roughness=liquid ? .104 : .145;
      m.metalness=0;
      m.envMapIntensity=liquid?1.20:1.44;
      if(liquid){
        m.opacity=tinted ? .79 : .47;
        if(!tinted)m.color.lerp(color(0xc8e8ef),.51);
      }else{
        m.opacity=tinted?Math.min(.66,Math.max(.36,m.opacity)) : Math.min(.32,Math.max(.16,m.opacity));
      }
      m.onBeforeCompile=fresnel;
    }else if(kind==='hand'){
      m.color.setRGB(.515,.51,.485);m.roughness=.43;m.envMapIntensity=.42;
    }else if(kind==='sleeve'){
      m.roughness=.78;m.envMapIntensity=.40;
    }else if(m.metalness>.42){
      m.envMapIntensity=1.25;m.roughness=Math.max(.22,m.roughness);
      if(!probe)m.metalness=Math.min(m.metalness,.48);
    }else{
      m.envMapIntensity=.51;
    }
    m.needsUpdate=true;
  }
  function material(p){
    const kind=p.kind;
    const coat=p.clearcoat??(kind==='hand' ? .055 : kind==='glass' ? .22 : kind==='liquid' ? .14 : 0);
    const Surface=coat>0?T.MeshPhysicalMaterial:T.MeshStandardMaterial;
    const mat=new Surface({color:color(p.color??'#dfdfd9'),side:T.DoubleSide,
      roughness:kind==='metal' ? .29 : .54,metalness:kind==='metal' ? .78 : 0,
      opacity:kind==='glass' ? .25 : 1});
    if(p.texture){mat.map=texture(p.texture);mat.color.setHex(0xffffff);}
    finish(mat,kind);
    // A segmented capture can supply a complete finish for each face set.
    // Zero is a valid material value. Keep the supplied sRGB tint and alpha.
    if(p.color!=null&&(p.roughness!=null||p.opacity!=null||p.metalness!=null||p.clearcoat!=null)){
      mat.color.copy(color(p.color));
    }
    if(p.roughness!=null)mat.roughness=p.roughness;
    if(p.metalness!=null)mat.metalness=p.metalness;
    if(p.opacity!=null){
      mat.opacity=p.opacity;mat.transparent=p.opacity<1;
      mat.depthWrite=!mat.transparent||kind==='liquid';
    }
    if(mat.isMeshPhysicalMaterial){
      mat.clearcoat=coat;
      mat.clearcoatRoughness=Math.min(.38,Math.max(.11,mat.roughness*.80));
    }
    // Account for the longer optical path through the filled amber shell.
    if(info.parts.some(q=>q.name==='Amber glass')){
      if(p.name==='Amber glass')mat.color.copy(color('#9c501c'));
      if(p.name==='Filtered liquid core')mat.color.copy(color('#8b400e'));
      if(p.name==='Liquid surface')mat.color.copy(color('#b36922'));
      if(p.name==='Wet film')mat.color.copy(color('#984d17'));
    }
    return mat;
  }
  function dress(node,p){
    const list=Array.isArray(node.material)?node.material:[node.material];
    for(const mat of list)finish(mat,p.kind);
    node.receiveShadow=true;
    node.castShadow=list.some(m=>!m.transparent||m.opacity>.46);
    if(list.some(m=>m.transparent))node.renderOrder=list.some(m=>m.depthWrite)?1:3;
  }
  function dispose(){
    scene.environment=previous.environment;scene.background=previous.background;
    renderer.toneMapping=previous.tone;renderer.toneMappingExposure=previous.exposure;
    scene.remove(rig);desk.geometry.dispose();deskMaterial.dispose();
    key.shadow.map?.dispose();key.shadow.mapPass?.dispose();probe?.dispose();
  }
  return {material,dress,dispose};
};
