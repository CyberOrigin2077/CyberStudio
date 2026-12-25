/* Dress the contact rig in the CyberDex PBR parts and the 24 Bind_* bones.
 * Both come from the same corrected hand model, so every visual part sits
 * in the frame of its link: P0 on the forearm link, P1 on the wrist, P2 on
 * the palm, then the five thumb links and the four links of each finger. */
window.mountGlove = async function mountGlove({grip,links,frame,head}) {
  const T=window.THREE;
  if(!T.GLTFLoader || links.length!==25 || head.bodies.length!==25)throw Error('CyberDex rig unavailable');
  const legacy=[];
  links.forEach(link=>link.children.forEach(obj=>{if(obj.isMesh)legacy.push([obj,obj.visible])}));
  const gltf=await new Promise((resolve,reject)=>new T.GLTFLoader().load('/assets/CyberDex.glb',resolve,undefined,reject));
  const root=gltf.scene,base=root.getObjectByName('Base'),skin=root.getObjectByName('Glove');
  const parts=Array.from({length:24},(_,i)=>root.getObjectByName('P'+i));
  if(!base||!skin||!parts.every(Boolean))throw Error('Incomplete CyberDex asset');
  const original=base.matrix.clone();base.updateMatrix();original.copy(base.matrix).invert();
  // One correction per part, relative to its link. All are the identity.
  const C=parts.map(()=>new T.Matrix4());
  const prefix=C.map((_,i)=>{
    const parent=head.bodies[i+1].parent-1;
    if(parts[i].parent!==(i===0?base:parts[parent]))throw Error('CyberDex hierarchy mismatch at P'+i);
    return parent<0?original:C[parent].clone().invert();
  });
  const mats=new Set(),textures=new Set(),geometries=new Set(),skeletons=new Set();
  root.traverse(o=>{
    if(!o.isMesh)return;
    o.castShadow=o.receiveShadow=true;o.frustumCulled=false;
    o.raycast=()=>{}; // picking belongs to the held object and the contact rig
    geometries.add(o.geometry);
    if(o.skeleton)skeletons.add(o.skeleton);
    for(const m of Array.isArray(o.material)?o.material:[o.material]){
      mats.add(m);m.envMapIntensity=1.15;
      for(const v of Object.values(m))if(v&&v.isTexture){v.anisotropy=8;textures.add(v)}
    }
  });
  if(!skeletons.size||![...mats].some(m=>m.name==='Twill'&&m.map))throw Error('CyberDex skin or fabric missing');
  const tmp=new T.Matrix4();
  function syncGlove(){
    // The input matrices may have been changed since the previous render.
    // Products telescope through the local parent corrections. The result is
    // independent of the orientation and position of the external grip frame.
    links[0].updateMatrix();
    for(let i=0;i<parts.length;i++){
      const L=links[i+1],P=parts[i];L.updateMatrix();
      tmp.copy(prefix[i]);
      if(i===0)tmp.multiply(links[0].matrix);
      tmp.multiply(L.matrix).multiply(C[i]);
      tmp.decompose(P.position,P.quaternion,P.scale);
    }
    root.updateMatrixWorld(true);
  }
  root.name='CyberDex | workspace glove';
  frame.add(root);
  syncGlove();
  legacy.forEach(([m])=>{m.visible=false});
  syncGlove.root=root;
  syncGlove.parts=parts;
  syncGlove.skin=skin;
  syncGlove.dispose=()=>{
    frame.remove(root);
    for(const [m,visible] of legacy)m.visible=visible;
    for(const list of [skeletons,geometries,textures,mats])for(const item of list)if(item.dispose)item.dispose();
  };
  grip.userData.cyberDexGlove=true;
  return syncGlove;
};
