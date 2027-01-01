/* The person's hand as recorded and Wuji Hand 2.2 as simulated, drawn from `scribe-twin.json` and its arrays.

   HandTwin(doc, buf, hosts, page) builds one scene per host and returns { frame(), invalidate(), quality(), views, ghost }.
     ghost  the outline of the piece where the recording has it, in the Wuji Hand 2.2 scene.
     hosts  { robot, human, glove }: elements. `human` and `glove` may be left out; then only Wuji Hand 2.2 is drawn.
     page   what the page shows now, read on every frame: `s` seconds into the window, `run` the replay on show,
            `rows` the contact rows of that replay (or null), `peak` the force that lights a pad fully,
            `hot` the site under the pointer (-1 for none), and `setHot(site)`. Two optional switches:
            `still` keeps the camera where it is, `lite` draws at a lower resolution.
   Both scenes share one camera: turning either turns the other, and both follow the same calm path. */
(() => {
  'use strict';
  const el = Flow.el;
  const TYPES = { '<i2': Int16Array, '<u2': Uint16Array, 'u1': Uint8Array, 'i1': Int8Array, '<f4': Float32Array };
  const SHORT = { thumb: 'Th', index: 'In', middle: 'Mi', ring: 'Ri', little: 'Li', inner_palm: 'IP', center_palm: 'CP', outer_palm: 'OP', palm_edge: 'PE', palm_heel: 'PH', thumb_base: 'TB' };
  // A part that ends where the model ends fades out instead of showing a cut.
  const DITHER = '\n if (vFade < fract(52.9829189 * fract(dot(gl_FragCoord.xy, vec2(0.06711056, 0.00583715))))) discard;';

  window.HandTwin = function (doc, buf, hosts, page) {
    const lin = CyberStage.lin;
    const arr = d => new TYPES[d.type](buf, d.offset, d.shape.reduce((a, b) => a * b, 1));
    const C_GLOVE = new THREE.Color(1, .54, .235).convertSRGBToLinear(), C_SIM = new THREE.Color(.25, .815, .91).convertSRGBToLinear(), C_IDLE = new THREE.Color(.95, .95, .92).convertSRGBToLinear();
    const up = p => new THREE.Vector3(p[0], p[2], -p[1]);                     // the recording has z up; the page has y up
    const H = doc.human, O = doc.object, R = doc.robot, focus = arr(doc.focus);
    if (R.model !== 'wuji22-left') throw Error('The Wuji hand geometry is unavailable.');
    hosts.robot.dataset.hand = R.model;
    const lookAt = k => up([focus[3 * k], focus[3 * k + 1], focus[3 * k + 2] + .03]);
    const setQuat = (obj, a, o) => obj.quaternion.set(a[o + 1], a[o + 2], a[o + 3], a[o]).normalize();
    let dirty = true;
    const pieceGeo = new THREE.BufferGeometry();
    pieceGeo.setAttribute('position', new THREE.BufferAttribute(arr(O.vertices), 3));
    pieceGeo.setAttribute('normal', new THREE.BufferAttribute(arr(O.normals), 3, true));
    pieceGeo.setIndex(new THREE.BufferAttribute(arr(O.faces), 1));
    const finish = {
      red:   { color: lin(0xa11223), roughness: .64 },
      white: { color: lin(0xeee5d9), roughness: .78 },
      gold:  { color: lin(0xc58f43), roughness: .61 },
    };
    const pieceMaterials = O.parts.map(({name, start, count}, index) => {
      pieceGeo.addGroup(start, count, index);
      return new THREE.MeshStandardMaterial({ name, ...finish[name], metalness: 0, envMapIntensity: .35 });
    });
    const marker = () => { const m = new THREE.Mesh(new THREE.SphereGeometry(.0026, 16, 12), new THREE.MeshBasicMaterial({ color: C_IDLE.clone(), transparent: true, opacity: .9, depthTest: false })); m.renderOrder = 5; return CyberStage.decor(m); };
    // A dim horizon behind the floor, so the upper part of the picture is not a black hole.
    const backdrop = (() => {
      const c = document.createElement('canvas'); c.width = 4; c.height = 256; const g = c.getContext('2d'), gr = g.createLinearGradient(0, 0, 0, 256);
      gr.addColorStop(0, '#040706'); gr.addColorStop(.42, '#0f1613'); gr.addColorStop(.6, '#0b110e'); gr.addColorStop(1, '#060a08');
      g.fillStyle = gr; g.fillRect(0, 0, 4, 256);
      const t = new THREE.CanvasTexture(c); t.encoding = THREE.sRGBEncoding; return t;
    })();
    function floor() {
      const c = document.createElement('canvas'); c.width = c.height = 1024; const g = c.getContext('2d');
      g.fillStyle = '#19211d'; g.fillRect(0, 0, 1024, 1024);
      for (let i = 0; i <= 1024; i += 32) { g.fillStyle = `rgb(243 242 236 / ${i % 128 ? .045 : .1})`; g.fillRect(i - .5, 0, 1, 1024); g.fillRect(0, i - .5, 1024, 1); }
      const a = document.createElement('canvas'); a.width = a.height = 256; const ga = a.getContext('2d'), rg = ga.createRadialGradient(128, 128, 20, 128, 128, 128);
      rg.addColorStop(0, '#fff'); rg.addColorStop(.55, '#aaa'); rg.addColorStop(1, '#000'); ga.fillStyle = rg; ga.fillRect(0, 0, 256, 256);
      const map = new THREE.CanvasTexture(c); map.encoding = THREE.sRGBEncoding; map.anisotropy = 8;
      const m = new THREE.Mesh(new THREE.CircleGeometry(.8, 72), new THREE.MeshStandardMaterial({ map, alphaMap: new THREE.CanvasTexture(a), transparent: true, roughness: .86, metalness: 0, envMapIntensity: .25 }));
      m.rotation.x = -Math.PI / 2; m.receiveShadow = true; return m;
    }
    function stage(host) {
      const renderer = new THREE.WebGLRenderer({ antialias: true, powerPreference: 'high-performance' });
      renderer.domElement.id = 'gl-' + (host.id || 'view').replace(/^s-/, '');
      host.insertBefore(renderer.domElement, host.firstChild);
      const scene = new THREE.Scene(), cam = new THREE.PerspectiveCamera(27, 1, .02, 8);
      const key = CyberStage.setup(renderer, scene, [0, .06, 0], 'lab');
      key.shadow.mapSize.set(2048, 2048);
      scene.background = backdrop;
      const post = CyberStage.post(renderer, scene, cam); post.aperture = 0;
      const world = new THREE.Group(); world.rotation.x = -Math.PI / 2; scene.add(world, floor());
      const piece = new THREE.Mesh(pieceGeo, pieceMaterials);
      piece.name = 'tree-base';
      piece.castShadow = piece.receiveShadow = true; world.add(piece);
      // where the piece rests before the lift: a support that is not simulated
      const p0 = arr(O.reference), rest = new THREE.Object3D(); rest.position.set(p0[0], p0[1], p0[2]); setQuat(rest, p0, 3); rest.updateMatrix();
      const box = new THREE.Box3(), v = new THREE.Vector3(), pv = arr(O.vertices);
      for (let i = 0; i < pv.length; i += 3) box.expandByPoint(v.set(pv[i], pv[i + 1], pv[i + 2]).applyMatrix4(rest.matrix));
      const sg = new THREE.BoxGeometry(box.max.x - box.min.x + .012, box.max.y - box.min.y + .012, Math.max(.002, box.min.z));
      const support = new THREE.LineSegments(new THREE.EdgesGeometry(sg), new THREE.LineDashedMaterial({ color: 0xf3f2ec, transparent: true, opacity: .26, dashSize: .005, gapSize: .004 }));
      support.computeLineDistances(); support.position.set((box.max.x + box.min.x) / 2, (box.max.y + box.min.y) / 2, box.min.z / 2); world.add(CyberStage.decor(support));
      const controls = new THREE.OrbitControls(cam, renderer.domElement);
      Object.assign(controls, { enableDamping: true, dampingFactor: .14, enablePan: false, minDistance: .16, maxDistance: 1.1, maxPolarAngle: Math.PI * .49 });
      // A page that sets `lite` draws one pixel per CSS pixel: a quarter of the work on a phone.
      const fit = () => {
        const w = host.clientWidth || 320, h = host.clientHeight || 240;
        cam.aspect = w / h; cam.updateProjectionMatrix();
        renderer.setPixelRatio(page.lite ? 1 : Math.min(2, Math.max(1.5, devicePixelRatio || 1))); renderer.setSize(w, h, false);
        const sz = renderer.getDrawingBufferSize(new THREE.Vector2()); post.resize(sz.x, sz.y); dirty = true;
      };
      new ResizeObserver(fit).observe(host);
      return { host, renderer, scene, cam, post, world, piece, controls, fit };
    }
    const B = stage(hosts.robot), A = hosts.human ? stage(hosts.human) : null, views = A ? [A, B] : [B];
    // one camera for all: turning either scene turns the other
    const at = lookAt(0); let mirroring = false;
    for (const v of views) { v.controls.target.copy(at); v.cam.position.copy(at).add(new THREE.Vector3(.27, .23, .5)); v.controls.update(); }
    for (const from of views) from.controls.addEventListener('change', () => {
      dirty = true;
      if (mirroring) return;
      mirroring = true;
      for (const to of views) if (to !== from) { to.cam.position.copy(from.cam.position); to.controls.target.copy(from.controls.target); to.controls.update(); }
      mirroring = false;
    });

    /* the person's hand: the recorded surface, lit where the glove reads a signal */
    const human = A && (() => {
      const nv = H.vertices, nf = H.positions.shape[0], raw = arr(H.positions), hp = new Float32Array(raw.length);
      for (let i = 0; i < raw.length; i++) hp[i] = raw[i] * H.positions.scale;
      const hg = new THREE.BufferGeometry(), cur = new Float32Array(nv * 3), glow = new Float32Array(nv * 3), fade = new Float32Array(nv), f8 = arr(H.fade);
      for (let i = 0; i < nv; i++) fade[i] = f8[i] / 255;
      hg.setAttribute('position', new THREE.BufferAttribute(cur, 3)); hg.setAttribute('glow', new THREE.BufferAttribute(glow, 3)); hg.setAttribute('fade', new THREE.BufferAttribute(fade, 1));
      hg.setIndex(new THREE.BufferAttribute(new Uint16Array(arr(H.faces)), 1));
      const skin = new THREE.MeshStandardMaterial({ color: lin(0xb9b3a7), roughness: .68, metalness: 0, envMapIntensity: .3, side: THREE.DoubleSide });
      skin.onBeforeCompile = sh => {
        sh.vertexShader = 'attribute float fade; attribute vec3 glow; varying float vFade; varying vec3 vGlow;\n' + sh.vertexShader.replace('#include <begin_vertex>', '#include <begin_vertex>\n vFade = fade; vGlow = glow;');
        sh.fragmentShader = 'varying float vFade; varying vec3 vGlow;\n' + sh.fragmentShader
          .replace('#include <clipping_planes_fragment>', '#include <clipping_planes_fragment>' + DITHER)
          .replace('#include <emissivemap_fragment>', '#include <emissivemap_fragment>\n totalEmissiveRadiance += vGlow;');
      };
      const mesh = new THREE.Mesh(hg, skin); mesh.frustumCulled = false; mesh.castShadow = true; A.world.add(mesh);
      const sig = arr(H.signal), con = arr(H.contact), ns = H.sites.length, gSite = arr(H.glow.site), gVert = arr(H.glow.vertex), gW = arr(H.glow.weight);
      // A site that never touches is not blown up to full brightness: its scale is at least a few times the contact threshold.
      const sitePeak = H.sites.map((_, i) => { let p = 0; for (let f = 0; f < nf; f++) p = Math.max(p, sig[f * ns + i]); return Math.max(p, 3 * H.threshold.on); });
      const marks = H.sites.map(marker); A.world.add(...marks);
      // under the video: the same 11 readings as bars
      const now = el('b', { text: '' });
      const bars = !hosts.glove ? [] : H.sites.map((name, i) => {
        const fill = el('i'), g = el('div', { class: 'g', title: name.replace('_', ' ') + ' · raw glove signal' }, [el('u', {}, [fill]), el('span', { text: SHORT[name] || name.slice(0, 2) })]);
        g.onpointerenter = () => page.setHot(Math.min(i, 5)); g.onpointerleave = () => page.setHot(-1); g.fill = fill; return g;
      });
      if (hosts.glove) {
        hosts.glove.replaceChildren(el('h5', {}, ['CyberGlove · ' + ns + ' sites · raw', now]),
          el('div', { class: 'bars' }, [...bars.slice(0, 5), el('span'), ...bars.slice(5)]), el('div', { class: 'cap2' }, [el('span', { text: 'finger pads' }), el('i'), el('span', { text: 'palm' })]));
        hosts.glove.hidden = false;
      }
      const recObj = arr(O.trackedVisual), qa = new THREE.Quaternion(), qb = new THREE.Quaternion();
      return () => {
        // between the two recording frames around this moment
        const fh = Math.min(nf - 1, Math.max(0, (doc.window_s[0] + page.s) / H.frame_s - H.frames[0])), f0 = Math.floor(fh), f1 = Math.min(nf - 1, f0 + 1), t = fh - f0, fn = t < .5 ? f0 : f1;
        for (let i = 0, a = f0 * nv * 3, b = f1 * nv * 3; i < nv * 3; i++) cur[i] = hp[a + i] * (1 - t) + hp[b + i] * t;
        hg.attributes.position.needsUpdate = true; hg.computeVertexNormals();
        const level = sitePeak.map((p, i) => Math.min(1, (sig[f0 * ns + i] * (1 - t) + sig[f1 * ns + i] * t) / p));
        glow.fill(0);
        for (let j = 0; j < gSite.length; j++) { const w = gW[j] / 255 * level[gSite[j]] * 2.6, o = gVert[j] * 3; glow[o] += C_GLOVE.r * w; glow[o + 1] += C_GLOVE.g * w; glow[o + 2] += C_GLOVE.b * w; }
        hg.attributes.glow.needsUpdate = true;
        let touching = 0;
        bars.forEach((g, i) => { const on = con[fn * ns + i] > 0; touching += on; g.fill.style.height = (level[i] * 100).toFixed(1) + '%'; g.classList.toggle('on', on); g.classList.toggle('hot', page.hot === Math.min(i, 5)); });
        now.textContent = touching ? touching + ' in contact' : 'no contact';
        const nrm = hg.attributes.normal.array;
        marks.forEach((m, i) => {
          const o = H.site_vertex[i] * 3, on = con[fn * ns + i] > 0, lit = page.hot === Math.min(i, 5);
          m.position.set(cur[o] + nrm[o] * .0012, cur[o + 1] + nrm[o + 1] * .0012, cur[o + 2] + nrm[o + 2] * .0012);
          m.material.color.copy(on ? C_GLOVE : C_IDLE).multiplyScalar(on ? 2.2 : lit ? 1.4 : .55);
          m.scale.setScalar(lit ? 2.1 : on ? 1.35 : 1);
        });
        const oa = f0 * 7, ob = f1 * 7;
        A.piece.position.set(recObj[oa] * (1 - t) + recObj[ob] * t, recObj[oa + 1] * (1 - t) + recObj[ob + 1] * t, recObj[oa + 2] * (1 - t) + recObj[ob + 2] * t);
        qa.set(recObj[oa + 4], recObj[oa + 5], recObj[oa + 6], recObj[oa + 3]); qb.set(recObj[ob + 4], recObj[ob + 5], recObj[ob + 6], recObj[ob + 3]); A.piece.quaternion.copy(qa).slerp(qb, t).normalize();
      };
    })();

    /* Wuji Hand 2.2: the links of the simulated hand, where the replay has them */
    const groups = R.bodies.map(() => new THREE.Group()), pads = R.bodies.map(() => []);
    groups.forEach(g => B.world.add(g));
    for (const m of R.meshes) {
      const u = arr(m.positions), n8 = arr(m.normals), pos = new Float32Array(u.length), nor = new Float32Array(u.length);
      for (let i = 0; i < u.length; i++) { pos[i] = m.origin[i % 3] + u[i] * m.scale; nor[i] = n8[i] / 127; }
      const g = new THREE.BufferGeometry(); g.setAttribute('position', new THREE.BufferAttribute(pos, 3)); g.setAttribute('normal', new THREE.BufferAttribute(nor, 3));
      g.setIndex(new THREE.BufferAttribute(new Uint16Array(arr(m.indices)), 1));
      const mesh = new THREE.Mesh(g, new THREE.MeshStandardMaterial({
        color: lin(m.light ? 0xb1bbc4 : 0x374350), metalness: m.light ? .54 : .24, roughness: .42, envMapIntensity: .52
      }));
      mesh.name=m.link;
      mesh.castShadow = mesh.receiveShadow = true; groups[m.body].add(mesh);
      if (R.bodies[m.body].pad) pads[R.bodies[m.body].site].push(mesh.material);
    }
    const rMarks = R.tips.map(t => { const m = marker(); m.position.set(...t.pos); groups[t.body].add(m); return m; });
    const outline = new THREE.BufferGeometry();
    outline.setAttribute('position', pieceGeo.attributes.position);
    outline.setIndex(new THREE.BufferAttribute(arr(O.outline), 1));
    const ghost = CyberStage.decor(new THREE.LineSegments(outline, new THREE.LineBasicMaterial({ color: 0xf3f2ec, transparent: true, opacity: .4, depthWrite: false })));
    B.world.add(ghost);
    const UP = new THREE.Vector3(0, 1, 0), shaft = new THREE.CylinderGeometry(1, 1, 1, 10), head = new THREE.ConeGeometry(1, 1, 14);
    shaft.translate(0, .5, 0); head.translate(0, .5, 0);
    const arrows = R.sites.map(() => {
      const mat = new THREE.MeshBasicMaterial({ color: C_SIM.clone().multiplyScalar(1.5), transparent: true, opacity: .95, depthTest: false });
      const g = new THREE.Group(), a = new THREE.Mesh(shaft, mat), b = new THREE.Mesh(head, mat);
      a.renderOrder = b.renderOrder = 6; g.add(a, b); g.userData = { a, b }; g.visible = false; B.world.add(CyberStage.decor(g)); return g;
    });
    const data = {}, refObj = arr(O.reference), nb = R.bodies.length, dir = new THREE.Vector3();
    for (const [id, r] of Object.entries(R.runs)) data[id] = { pose: arr(r.pose), obj: arr(r.object), at: arr(r.contact_point), f: arr(r.contact_force) };
    let seen = lookAt(0);

    function pose() {
      const k = Math.min(doc.steps - 1, Math.max(0, Math.round(page.s / doc.step_s)));
      if (human) human();
      const d = data[page.run] || data.model, P = d.pose, rows = page.rows, pk = page.peak || 1;
      groups.forEach((g, i) => { const o = (k * nb + i) * 7; g.position.set(P[o], P[o + 1], P[o + 2]); setQuat(g, P, o + 3); });
      B.piece.position.set(d.obj[k * 7], d.obj[k * 7 + 1], d.obj[k * 7 + 2]); setQuat(B.piece, d.obj, k * 7 + 3);
      ghost.position.set(refObj[k * 7], refObj[k * 7 + 1], refObj[k * 7 + 2]); setQuat(ghost, refObj, k * 7 + 3);
      ghost.visible = ghost.position.distanceTo(B.piece.position) > .004;
      R.sites.forEach((_, i) => {
        const o = (k * 6 + i) * 3, len = dir.set(d.f[o], d.f[o + 1], d.f[o + 2]).length(), f = rows ? rows[i].force_n[k] : len, lit = page.hot === i;
        for (const m of pads[i]) m.emissive.copy(C_SIM).multiplyScalar(Math.min(1, f / pk) * 1.1);
        if (rMarks[i]) { rMarks[i].material.color.copy(f > 0 ? C_SIM : C_IDLE).multiplyScalar(f > 0 ? 2.2 : lit ? 1.4 : .55); rMarks[i].scale.setScalar(lit ? 2.1 : f > 0 ? 1.35 : 1); }
        const g = arrows[i];
        g.visible = len > .05;
        if (g.visible) {
          const L = len * .0055, hd = Math.min(.008, L * .45);
          g.position.set(d.at[o], d.at[o + 1], d.at[o + 2]); g.quaternion.setFromUnitVectors(UP, dir.multiplyScalar(1 / len));
          g.userData.a.scale.set(.0011, L - hd, .0011); g.userData.b.scale.set(.0028, hd, .0028); g.userData.b.position.y = L - hd;
        }
      });
      // the camera follows one calm path, the same for every scene; a page that sets `still` keeps it where it is
      if (!page.still) {
        const next = lookAt(k).sub(seen);
        mirroring = true; for (const v of views) { v.cam.position.add(next); v.controls.target.add(next); } mirroring = false;
        seen = lookAt(k);
      }
    }
    return {
      views, ghost, lookAt,
      invalidate() { dirty = true; },
      quality() { for (const v of views) v.fit(); },   // after the page changed `lite`
      frame() {
        for (const v of views) v.controls.update();
        if (!dirty) return;
        dirty = false; pose();
        for (const v of views) { v.controls.update(); v.post.render(); }
      },
    };
  };
  // Keep the viewer, camera and storage identical on the single trial and the full grid.
  window.HandTwin.forLevel = async function (level) {
    const head = await Flow.json('/assets/scribe/scribe-twin.json');
    if (head.robot.model!=='wuji22-left' || head.robot.bodies.length!==28)
      throw Error('Wuji geometry unavailable');
    const response = await fetch('/assets/scribe/'+head.bin);
    if (!response.ok) throw Error('Missing hand geometry');
    const src=await response.arrayBuffer(), n=level.steps+level.settle_steps;
    const layout={focus:[n,3],reference:[n,7],pose:[n,head.robot.bodies.length,7],object:[n,7],
                  contact_point:[n,head.robot.sites.length,3],contact_force:[n,head.robot.sites.length,3]};
    const at={},slots={};
    let offset=Math.ceil(src.byteLength/4)*4;
    for (const [name,shape] of Object.entries(layout)) {
      const length=shape.reduce((a,b)=>a*b,1);
      at[name]={offset,type:'<f4',shape,length};
      offset+=4*length;
    }
    const buf=new ArrayBuffer(offset);
    new Uint8Array(buf).set(new Uint8Array(src));
    Object.assign(head,{steps:n,step_s:level.step_s,focus:at.focus});
    head.object.reference=at.reference;
    head.robot.runs={model:{pose:at.pose,object:at.object,contact_point:at.contact_point,contact_force:at.contact_force}};
    for (const [name,d] of Object.entries(at)) slots[name]=new Float32Array(buf,d.offset,d.length);
    return {head,buf,slots};
  };
  // The non-WebGL view projects the same measured link origins. No legacy robot video.
  window.HandTwin.projection = function (doc,buf,page) {
    if (doc.robot.model!=='wuji22-left') throw Error('Wuji geometry unavailable');
    const unpack=d=>new Float32Array(buf,d.offset,d.shape.reduce((a,b)=>a*b,1));
    const frames={};
    for (const [key,run] of Object.entries(doc.robot.runs)){
      frames[key]={run:key,steps:doc.steps,step_s:doc.step_s,bodies:doc.robot.bodies.length,
        pose:unpack(run.pose),object:unpack(run.object),reference:unpack(doc.object.reference)};
    }
    return {projected:true,invalidate(){},frame(){PinchUI.projection(frames[page.run]||frames.model,page.s)}};
  };
})();
