/* Fit the original CyberDex PBR parts and the 24 Bind_* bones to the contact
 * rig. Each local calibration is rigid. The collision hand keeps its own FK.
 * P0 maps to the forearm link, P1 to the wrist, P2 to the palm, then the
 * five thumb links and the four joints of each of the other fingers. */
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
  // These transforms register each visual part in the simulated link frame.
  // xyz in metres and quaternion xyzw. The 180 degree thumb carrier branch
  // matches both hinge axes, resolving the cylindrical part's visual symmetry.
  const registration=[
    [0.0,0.0,0.0,1.0,0.0,0.0,0.0],
    [0.0,0.0,0.0,1.0,0.0,0.0,0.0],
    [0.0,0.0,-0.0005,0.0,0.0,0.0,1.0],
    [0.0,0.0,0.0,0.0,0.0,0.5,0.8660254038],
    [0.0,0.0,-0.00025,0.0,0.0,0.0223295445,0.9997506646],
    [0.0,0.0,0.0,0.7071067812,0.7071067812,0.0,0.0],
    [0.0,0.0,0.0,0.0,0.0,0.7071067812,0.7071067812],
    [0.0,0.0,0.0,0.0,0.0,0.7071067812,0.7071067812],
    [0.0,0.0,0.0,0.0,0.0,0.7223639621,0.6915130558],
    [0.0,0.0,0.0,0.0,0.0,0.0,1.0],
    [0.0,0.0,0.0,0.0,0.0,0.0,1.0],
    [0.0,0.0,0.0,0.0,0.0,0.0,1.0],
    [0.0,0.0,0.0,0.0,0.0,0.0,1.0],
    [0.0,0.0,0.0,0.7071067812,0.0,0.0,0.7071067812],
    [0.0,0.0,5e-05,0.0,0.0,0.1239045615,0.9922941397],
    [0.0,0.0,0.0,0.0,0.0,0.0,1.0],
    [0.0,0.0,0.0,0.0,0.0,0.0,1.0],
    [0.0,0.0,0.0,1.0,0.0,0.0,0.0],
    [0.0,0.0,0.0,0.0,0.0,0.0312624789,0.9995112092],
    [0.0,0.0,0.0,0.0,0.0,0.0312624789,0.9995112092],
    [0.0,0.0,0.0,0.0,0.0,0.0135346151,0.9999084029],
    [0.0,0.0,0.0,0.7071067812,0.0,0.0,0.7071067812],
    [0.0,0.0,0.0,0.0,0.0,-0.0244583503,0.9997008498],
    [0.0,0.0,0.0,0.0,0.0,-0.0085520091,0.9999634309]
  ];
  const one=new T.Vector3(1,1,1);
  const C=registration.map(a=>new T.Matrix4().compose(new T.Vector3().fromArray(a),new T.Quaternion().fromArray(a,3).normalize(),one));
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
