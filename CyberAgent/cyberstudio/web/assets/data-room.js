/* Furnished surroundings for the recorded human motion. The objects being
   manipulated still belong to the recording and keep its original transforms.
   This file deliberately uses the Three.js instance supplied by the viewer. */
(() => {
  'use strict';

  const model = '/assets/salon/salon.glb';
  const yaw = 2 * Math.atan2(.145667, .989334) - Math.PI / 2;

  function release(root, maps) {
    const geometries = new Set(), materials = new Set();
    root.traverse(o => {
      if (o.geometry) geometries.add(o.geometry);
      if (o.material) for (const m of [].concat(o.material)) {
        materials.add(m);
        for (const v of Object.values(m)) if (v?.isTexture) maps.add(v);
      }
      o.shadow?.map?.dispose();
      if (o.isInstancedMesh) o.dispose?.();
    });
    for (const g of geometries) g.dispose();
    for (const m of materials) m.dispose();
    for (const texture of maps) {
      texture.dispose();
      texture.image?.close?.();
    }
  }

  function finish(T, salon, renderer, maps) {
    const anisotropy = Math.min(4, renderer.capabilities.getMaxAnisotropy());
    const seen = new Set();
    salon.traverse(o => {
      if (!o.isMesh) return;
      o.receiveShadow = true;
      o.castShadow = false;
      for (const m of [].concat(o.material)) {
        if (seen.has(m)) continue;
        seen.add(m);
        if (m.map) m.map.anisotropy = anisotropy;
        const paint = hex => m.color.setHex(hex).convertSRGBToLinear();
        if (/^Mat_SnowFlockedPine|^Mat_SnowWhiteFur/.test(m.name)) {
          if (m.map) maps.add(m.map);
          m.map = null;
          paint(0x234936);
          m.roughness = .84;
        }
        if (m.name === 'Mat_EastWallPaint') paint(0x35594f);
        if (m.name === 'Mat_BoiserieWhite') paint(0xc5b89c);
        if (/FairyLight|WarmGlow|CandleFlame/.test(m.name)) {
          m.emissive?.setHex(0xffc076).convertSRGBToLinear();
          m.emissiveIntensity = 2.8;
        }
        // The older GLTFLoader does not import emissive_strength.
        if (m.name === 'Mat_TreeStarGold') m.emissiveIntensity = 2;
        if (m.name === 'Mat_CoveLED') m.emissiveIntensity = 1.5;
        // Small amounts of room reflection keep metallic trim from going black.
        if ('envMapIntensity' in m) m.envMapIntensity = .30;
      }
    });
  }

  // A single Points draw for the glow around actual bulbs. The glTF packs
  // disjoint bulb meshes into one primitive. Connected vertices share a centre.
  function treeGlow(T, tree) {
    if (!tree) return;
    let bulbs;
    tree.traverse(o => { if (o.material?.name === 'Mat_FairyLight') bulbs = o; });
    const index = bulbs?.geometry?.index, positions = bulbs?.geometry?.attributes.position;
    if (!index || !positions) return;
    const parent = Int32Array.from({length: positions.count}, (_, i) => i);
    function root(i) {
      while (parent[i] !== i) { parent[i] = parent[parent[i]]; i = parent[i]; }
      return i;
    }
    for (let i = 0; i < index.count; i += 3) {
      const a = root(index.getX(i));
      parent[root(index.getX(i+1))] = a;
      parent[root(index.getX(i+2))] = a;
    }
    const clusters = new Map(), point = new T.Vector3();
    for (let i = 0; i < positions.count; i++) {
      const k = root(i);
      if (!clusters.has(k)) clusters.set(k, new T.Box3());
      clusters.get(k).expandByPoint(point.fromBufferAttribute(positions, i));
    }
    const centers = [], occupied = new Set();
    for (const box of clusters.values()) {
      box.getCenter(point);
      const cell = point.toArray().map(a => Math.round(a * 24)).join(',');
      if (!occupied.has(cell)) {
        centers.push(point.x, point.y, point.z);
        occupied.add(cell);
      }
    }
    const size = 64, image = document.createElement('canvas');
    image.width = image.height = size;
    const g = image.getContext('2d');
    if (!g || !centers.length) return;
    const radial = g.createRadialGradient(32, 32, 0, 32, 32, 32);
    for (const [offset,color] of [[0,'#ffeac2'],[.1,'#ffcd84aa'],[.28,'#ff9c4930'],[.66,'#ff7f230a'],[1,'#ff7f2300']])
      radial.addColorStop(offset,color);
    g.fillStyle = radial;
    g.fillRect(0,0,size,size);
    const geo = new T.BufferGeometry();
    geo.setAttribute('position', new T.Float32BufferAttribute(centers,3));
    const mat = new T.PointsMaterial({size:.32, map:new T.CanvasTexture(image), transparent:true,
      blending:T.AdditiveBlending, depthWrite:false, toneMapped:false, fog:false, opacity:.86});
    // Bias the halo toward the eye by the bulb radius, keeping depth testing
    // against people and furniture intact.
    mat.onBeforeCompile = shader => {
      shader.vertexShader = shader.vertexShader.replace('#include <project_vertex>', `
        vec4 mvPosition = modelViewMatrix * vec4(transformed, 1.0);
        mvPosition.xyz -= normalize(mvPosition.xyz) * 0.022;
        gl_Position = projectionMatrix * mvPosition;
      `);
    };
    const light = new T.Points(geo,mat);
    light.name = 'Tree lights';
    bulbs.add(light);
  }

  // An inexpensive diffuse interior with warm lamp reflections on metal and a
  // cool window edge. It is independent of the captured interaction lighting.
  function reflections(T, renderer) {
    if (!T.PMREMGenerator || !renderer.capabilities.isWebGL2) return null;
    const data = new Uint8Array(256 * 128 * 4);
    for (let y = 0; y < 128; y++) for (let x = 0; x < 256; x++) {
      const i = (y * 256 + x) * 4;
      const base = 5 + 15 * y / 128;
      const window = x >= 158 && x < 214 && y >= 63 && y < 89 && x % 14 > 1;
      const top = y > 104 || (Math.abs(x-61) < 20 && y >= 71 && y < 84);
      data[i] = window ? 90 : top ? 164 : base;
      data[i+1] = window ? 124 : top ? 127 : base*.91;
      data[i+2] = window ? 142 : top ? 88 : base*.76;
      data[i+3] = 255;
    }
    const source = new T.DataTexture(data,256,128,T.RGBAFormat);
    source.mapping = T.EquirectangularReflectionMapping;
    source.needsUpdate = true;
    const pm = new T.PMREMGenerator(renderer);
    try { return pm.fromEquirectangular(source); }
    catch (error) { console.warn('Room reflections unavailable', error); return null; }
    finally { source.dispose(); pm.dispose(); }
  }

  // Contact shading for the stationary scenery. The moving chair, props and
  // performer receive real-time shadows instead of marks at their first pose.
  function ambientShadows(T,salon,room) {
    const tile=document.createElement('canvas');
    tile.width=tile.height=512;
    const ctx=tile.getContext('2d');
    if (!ctx) return;
    ctx.scale(512 / 5.4, 512 / 5.55);
    function pool(x,y,w,h,alpha) {
      ctx.save();
      ctx.translate(x,y);
      ctx.scale(w,h);
      const grad=ctx.createRadialGradient(0,0,.03,0,0,1);
      grad.addColorStop(0,'rgba(32,16,8,'+alpha+')');
      grad.addColorStop(.6,'rgba(32,16,8,'+(alpha*.52)+')');
      grad.addColorStop(1,'rgba(32,16,8,0)');
      ctx.fillStyle=grad;
      ctx.fillRect(-1,-1,2,2);
      ctx.restore();
    }
    for(const args of [
      [4.75,3.58,1.03,1.01,.52], [5.15,2.18,.53,1.18,.45],
      [.44,1.94,.98,1.84,.54], [1.48,1.73,.69,1.15,.35],
      [2.44,.2,.63,.48,.4], [3.12,.32,.31,.32,.45],
      [1.44,.48,.62,.59,.44], [2.75,5.37,1.25,.56,.46],
      [1.97,5.04,.5,.48,.4], [3.74,5,.48,.48,.42],
    ]) pool(...args);
    const point = new T.Vector3();
    salon.updateMatrix();
    const inverse = salon.matrix.clone().invert();
    for (const b of room.bodies) {
      if (!b.pose || (b.name !== 'table' && b.name !== 'sofa')) continue;
      point.fromArray(b.pose).applyMatrix4(inverse);
      const radius = b.name === 'table' ? .71 : .76;
      pool(point.x,point.y,radius,radius,.53);
    }
    const map=new T.CanvasTexture(tile);
    map.flipY=false;
    const plane=new T.Mesh(new T.PlaneGeometry(5.4,5.55),
      new T.MeshBasicMaterial({map,transparent:true,depthWrite:false,toneMapped:false}));
    plane.name='Floor contact shading';
    plane.position.set(2.7,2.775,.011);
    plane.renderOrder=-1;
    salon.add(plane);
  }

  function furnish(T, salon, room) {
    const color = hex => new T.Color(hex).convertSRGBToLinear();
    const material = (hex,roughness,metalness=0) => new T.MeshStandardMaterial({color:color(hex),roughness,metalness});
    function box(parent,mat,w,d,h,x,y,z) {
      const m = new T.Mesh(new T.BoxGeometry(w,d,h),mat);
      m.position.set(x,y,z);
      m.receiveShadow = true;
      parent.add(m);
    }
    const rear = new T.Group();
    rear.name = 'South return';
    salon.add(rear);
    const panel = material(0x304e44,.81),brass = material(0xaf9062,.44,.38);
    box(rear,panel,5.7,.08,3,2.7,-.08,1.42);
    const rails = new T.InstancedMesh(new T.BoxGeometry(1,1,1),brass,40);
    const matrix = new T.Matrix4();
    let count = 0;
    const rail = (w,h,x,z) => {
      matrix.makeScale(w,.02,h).setPosition(x,-.031,z);
      rails.setMatrixAt(count++,matrix);
    };
    for (let x=.55; x<5.45; x+=1.05) for (const [bottom,top] of [[.12,.68],[.83,2.69]]) {
      for (const side of [-1,1]) rail(.015,top-bottom,x+side*.46,(bottom+top)/2);
      for (const z of [bottom,top]) rail(.94,.015,x,z);
    }
    rails.count=count;
    rails.frustumCulled=false;
    rear.add(rails);
    // Same cabinet anchor as Salon's whole-body set. Both the long work
    // surface and the ornaments are supported at z = 1.1815 metres.
    const fireplace = salon.getObjectByName('East_Classical_Fireplace');
    if (!fireplace) throw Error('Missing mantel in salon asset');
    fireplace.scale.z = 1.1375 / 1.12;
    const slab = new T.Group();
    slab.name = 'Mantel surface';
    box(slab, material(0xe4d9c8,.53),.56,1.38,.044,5.165,2.18,1.1595);
    box(slab, brass,.003,1.38,.003,4.884,2.18,1.148);
    salon.add(slab);
    for (const name of ['Prop_ClassicalBust','Prop_MiniAngel']) {
      const prop = salon.getObjectByName(name);
      if (prop) prop.position.z += .0615;
    }
    // The actor passes the edge of the screen on the way to the sofa.
    // The decorative gifts and small tree would occupy the recorded footpath.
    for (const name of ['NW_Rug_White_Gifts', 'NW_Mini_Snow_Tree']) {
      const prop = salon.getObjectByName(name);
      if (prop) prop.visible = false;
    }
    treeGlow(T, salon.getObjectByName('Main_Tree_Ornaments'));
    ambientShadows(T,salon,room);
  }

  function lightRoom(T, root, salon, renderer) {
    const color = hex => new T.Color(hex).convertSRGBToLinear();
    const ambient = new T.HemisphereLight(color(0xfff0dd), color(0x877668), .155);
    ambient.position.set(0,0,4);
    root.add(ambient);
    const sun = new T.DirectionalLight(color(0xffe6c8), .57);
    sun.position.set(-2.6,1.7,5.4);
    sun.target.position.set(-.42,-1.24,.65);
    sun.castShadow = true;
    const size = Math.min(renderer.capabilities.maxTextureSize,matchMedia('(max-width: 780px)').matches ? 1024 : 2048);
    sun.shadow.mapSize.set(size,size);
    Object.assign(sun.shadow.camera, {near:.2,far:12,left:-2.95,right:2.95,top:2.95,bottom:-2.95});
    sun.shadow.camera.updateProjectionMatrix();
    sun.shadow.bias = -.00018;
    sun.shadow.normalBias = .002;
    root.add(sun, sun.target);
    const rim = new T.DirectionalLight(color(0xbadfff),.215);
    rim.position.set(1,-3,2);
    root.add(rim,rim.target);
    // Three r128 uses the legacy quadratic cutoff for these fixtures.
    const lamp = (parent,x,y,z,tint,power,range) => {
      const l = new T.PointLight(color(tint),power,range,2);
      l.position.set(x,y,z);
      parent.add(l);
    };
    lamp(salon,2.75,3.42,2.08,0xffce8f,1.52,3.4);
    lamp(salon,4.04,3.4,1.65,0xffa543,.81,2.4);
    lamp(root,-1.06,-2.41,2.1,0xffbb78,1.82,2.25);
    lamp(root,-.86,.86,2.08,0xaccfff,.95,2.25);
  }

  // Cut away a near wall when the eye goes outside the room. For furniture
  // only clear the part between the eye and the orbit target. All bounds and
  // decisions use the original Blender room axes, so orbit and zoom agree.
  function cutaway(T,salon,camera,target) {
    const matrix = salon.matrixWorld.clone().invert();
    const eye = new T.Vector3(), point = new T.Vector3(), ray = new T.Ray();
    const hit = new T.Vector3(), expanded = new T.Box3();
    const named = names => names.map(key=>salon.getObjectByName(key)).filter(Boolean);
    const walls = [], props = [];
    function boundary(names,exterior) { walls.push({nodes:named(names), exterior}); }
    boundary(['South return'],p=>p.y<.08);
    boundary(['Wall_East_Boiserie'],p=>p.x>5.16);
    boundary(['Wall_West_Sofa'],p=>p.x<.13);
    boundary(['Wall_Bay_Center','Sheer_Curtain_Center','Bay_Wall_Sconce'],p=>p.y>5.32);
    boundary(['Wall_Bay_NE','Sheer_Curtain_NE'],p=>.61*p.x+p.y>7.48&&p.y>4.23);
    boundary(['Wall_Bay_NW','Sheer_Curtain_NW'],p=>p.x<1.15+.50*(p.y-4)&&p.y>3.6);
    boundary(['Wall_NW_Pier'],p=>p.x<1.20);
    boundary(['Ceiling_MainSlab','Ceiling_CircularIsland','Ceiling_Soffit','Ceiling_Projector'],p=>p.z>2.44);
    boundary(['East_Classical_Fireplace'],p=>p.x>4.88&&p.z<1.20);
    boundary(['Mantel surface'],p=>p.x>4.88&&p.z<1.195);
    const local = new T.Matrix4();
    function group(names,pad=.04) {
      const nodes = named(names);
      if (!nodes.length) return;
      const bounds = new T.Box3(), meshBox = new T.Box3();
      for(const node of nodes)node.traverse(o=>{
        if(!o.isMesh)return;
        if(!o.geometry.boundingBox)o.geometry.computeBoundingBox();
        local.multiplyMatrices(matrix,o.matrixWorld);
        bounds.union(meshBox.copy(o.geometry.boundingBox).applyMatrix4(local));
      });
      if(!bounds.isEmpty())props.push({nodes,bounds,pad,hidden:false});
    }
    group(['Main_Christmas_Tree','Main_Tree_Ornaments','Main_Tree_Base_Gifts'],.10);
    // The recessed west corner can cross the sightline from either side.
    group(['Wall_NW_Step','Wall_AC_Unit'],.09);
    group(['Sofa_Main']);
    group(['Long_Walnut_Table','Long_Table_Props','Prop_FruitBasket','Prop_SantaJar','Prop_TableMiniPine','Prop_PastryStand']);
    group(['Low_Floor_Chair']);
    group(['French_Oval_Vitrine']);
    group(['Globe_Floor_Lamp']);
    group(['White_Folding_Screen'],.11);
    group(['NW_White_Cabinet','NW_Potted_Plant']);
    group(['NW_Slim_Snow_Tree'],.10);
    group(['NE_Berry_Pine_Tree']);
    group(['Prop_ClassicalBust','Prop_MiniAngel']);
    group(['North_Window_Mantel','Prop_MantelBooks','Prop_MantelCandle','Prop_MantelRedBoot','Prop_MantelCandle_Short','Prop_Snowman','Prop_DaisyVase','Gift_Mantel_L','Gift_Mantel_R']);
    group(['Crystal_Chandelier'],.14);
    return function update(aim=target) {
      camera.getWorldPosition(eye).applyMatrix4(matrix);
      for(const wall of walls){
        const visible=!wall.exterior(eye);
        for(const n of wall.nodes)n.visible=visible;
      }
      ray.origin.copy(eye);
      let depth;
      if(aim?.isVector3){
        point.copy(aim).applyMatrix4(matrix);
        depth=point.distanceTo(eye);
        ray.direction.subVectors(point,eye).normalize();
      }else{
        camera.getWorldDirection(ray.direction).transformDirection(matrix);
        depth=ray.direction.z<-.08 ? Math.max(.3,(eye.z-.93)/-ray.direction.z) : 3;
      }
      for(const p of props){
        expanded.copy(p.bounds).expandByScalar(p.pad+(p.hidden ? .08 : 0));
        p.hidden=expanded.containsPoint(eye) || !!(ray.intersectBox(expanded,hit)&&hit.distanceTo(eye)<depth-.025);
        for(const n of p.nodes)n.visible=!p.hidden;
      }
    };
  }

  async function load({THREE:T,scene,renderer,room,camera,target}){
    if(!renderer||!T?.GLTFLoader||!camera)throw Error('The detailed room needs the viewer’s WebGL renderer');
    if(!room?.bodies?.some(b=>b.name==='table'))throw Error('Recording does not match the salon layout');
    const {scene:salon} = await new T.GLTFLoader().loadAsync(model);
    const root = new T.Group(), maps = new Set();
    root.name='Recorded salon';
    // The asset and source measurements both use Z up. The parent camera uses Y up.
    root.rotation.x=-Math.PI/2;
    salon.rotation.z=yaw;
    salon.position.copy(new T.Vector3(-.911233,-2.84769,0)
      .sub(new T.Vector3(5.165,2.18,0).applyAxisAngle(new T.Vector3(0,0,1),yaw)));
    root.add(salon);
    const prior={background:scene.background,fog:scene.fog,environment:scene.environment,exposure:renderer.toneMappingExposure};
    let environment=null, disposed=false;
    function dispose(){
      if(disposed)return;
      disposed=true;
      scene.remove(root);
      scene.background=prior.background;
      scene.fog=prior.fog;
      scene.environment=prior.environment;
      renderer.toneMappingExposure=prior.exposure;
      environment?.dispose();
      release(root,maps);
    }
    try{
      finish(T,salon,renderer,maps);
      furnish(T,salon,room);
      lightRoom(T,root,salon,renderer);
      scene.add(root);
      root.updateMatrixWorld(true);
      const update=cutaway(T,salon,camera,target);
      const haze=new T.Color(0x1d312b).convertSRGBToLinear();
      scene.background=haze;
      scene.fog=new T.FogExp2(haze,.085);
      renderer.toneMappingExposure=.91;
      environment=reflections(T,renderer);
      if(environment)scene.environment=environment.texture;
      update();
      return {update,dispose};
    }catch(error){
      dispose();
      throw error;
    }
  }
  window.DataRoom={load};
})();
