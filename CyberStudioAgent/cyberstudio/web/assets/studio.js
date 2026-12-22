/* The shared look of the 3D pages: a lab bench under ceiling panels. A brushed stainless top that mirrors what
   stands on it, a printed cutting mat, soft contact shadows, a room of casework and racks behind, and an HDR
   post chain (depth of field, bloom on what is brighter than white, filmic tone curve).
   Needs the global THREE from three.bundle.js. */
const CyberStage = (() => {
  // Hex colours are authored in sRGB; this three.js build expects linear values.
  const lin = (hex) => new THREE.Color(hex).convertSRGBToLinear();
  // Fixed seeds keep generated textures identical on every load.
  const prng = (s) => () => (s = (s * 1664525 + 1013904223) >>> 0) / 4294967296;
  const MONO = 'ui-monospace, "SF Mono", Menlo, Consolas, monospace';
  const BLACK = new THREE.Color(0, 0, 0);
  // Objects on this layer are drawn but leave no contact shadow and no reflection: the bench and the room, trails, markers, dust.
  const DECOR = 1;
  function decor(obj) { obj.traverse((o) => o.layers.set(DECOR)); return obj; }

  // Works on a 2D canvas context and on a THREE.Shape alike.
  function roundedRect(path, x, y, w, h, r) {
    path.moveTo(x + r, y);
    path.lineTo(x + w - r, y); path.quadraticCurveTo(x + w, y, x + w, y + r);
    path.lineTo(x + w, y + h - r); path.quadraticCurveTo(x + w, y + h, x + w - r, y + h);
    path.lineTo(x + r, y + h); path.quadraticCurveTo(x, y + h, x, y + h - r);
    path.lineTo(x, y + r); path.quadraticCurveTo(x, y, x + r, y);
  }

  function canvasTexture(renderer, w, h, draw) {
    const c = document.createElement('canvas');
    c.width = w; c.height = h;
    draw(c.getContext('2d'), w, h);
    const t = new THREE.CanvasTexture(c);
    t.encoding = THREE.sRGBEncoding;
    t.anisotropy = renderer.capabilities.getMaxAnisotropy();
    return t;
  }

  const hasFloat = (renderer) => renderer.capabilities.isWebGL2 && !!renderer.extensions.get('EXT_color_buffer_float');
  const VS = 'varying vec2 vUv; void main() { vUv = uv; gl_Position = vec4(position.xy, 0.0, 1.0); }';
  const shader = (fs, uniforms) => new THREE.ShaderMaterial({ vertexShader: VS, fragmentShader: fs, uniforms, depthTest: false, depthWrite: false });
  const BLUR_FS = `
    uniform sampler2D tex; uniform vec2 dir; varying vec2 vUv;
    void main() {
      vec4 c = texture2D(tex, vUv) * 0.2270270270;
      c += (texture2D(tex, vUv + dir * 1.3846153846) + texture2D(tex, vUv - dir * 1.3846153846)) * 0.3162162162;
      c += (texture2D(tex, vUv + dir * 3.2307692308) + texture2D(tex, vUv - dir * 3.2307692308)) * 0.0702702703;
      gl_FragColor = c;
    }`;
  // One full-screen quad and one blur material per renderer, shared by every pass.
  const kits = new WeakMap();
  function kit(renderer) {
    let k = kits.get(renderer);
    if (k) return k;
    const cam = new THREE.OrthographicCamera(-1, 1, 1, -1, 0, 1);
    const quadScene = new THREE.Scene();
    const quad = new THREE.Mesh(new THREE.PlaneGeometry(2, 2), null);
    quad.frustumCulled = false;
    quadScene.add(quad);
    const blurMat = shader(BLUR_FS, { tex: { value: null }, dir: { value: new THREE.Vector2() } });
    const type = hasFloat(renderer) ? THREE.HalfFloatType : THREE.UnsignedByteType;
    k = {
      opts: { type, format: THREE.RGBAFormat, minFilter: THREE.LinearFilter, magFilter: THREE.LinearFilter, depthBuffer: false, stencilBuffer: false },
      pass(material, target) { quad.material = material; renderer.setRenderTarget(target); renderer.render(quadScene, cam); },
      // Gaussian blur of src into pair.b (pair.a is scratch); the pair may be smaller than src.
      blur(src, pair) {
        blurMat.uniforms.tex.value = src; blurMat.uniforms.dir.value.set(1 / pair.a.width, 0); k.pass(blurMat, pair.a);
        blurMat.uniforms.tex.value = pair.a.texture; blurMat.uniforms.dir.value.set(0, 1 / pair.a.height); k.pass(blurMat, pair.b);
        return pair.b.texture;
      },
      pair() { return { a: new THREE.WebGLRenderTarget(2, 2, k.opts), b: new THREE.WebGLRenderTarget(2, 2, k.opts) }; },
    };
    kits.set(renderer, k);
    return k;
  }
  const sizePair = (p, w, h) => { p.a.setSize(Math.max(2, w), Math.max(2, h)); p.b.setSize(Math.max(2, w), Math.max(2, h)); };

  /* Background, room reflections and the lights of a lab under ceiling panels. `target` is the point on the bench the key light aims at. */
  function setup(renderer, scene, target = [0, 0, 0]) {
    renderer.outputEncoding = THREE.sRGBEncoding;
    renderer.shadowMap.enabled = true;
    renderer.shadowMap.type = THREE.PCFSoftShadowMap;
    renderer.shadowMap.autoUpdate = false;   // post().render() refreshes it once per frame, not once per pass
    scene.background = lin(0x0a0c10);

    // What shiny surfaces reflect: grey walls, six ceiling panels, a window wall and the bright casework at the back.
    const room = new THREE.Scene();
    room.background = new THREE.Color(0.13, 0.14, 0.16);
    const panel = (x, y, z, w, h, r, g, b) => {
      const p = new THREE.Mesh(new THREE.PlaneGeometry(w, h), new THREE.MeshBasicMaterial({ color: new THREE.Color(r, g, b), side: THREE.DoubleSide }));
      p.position.set(x, y, z);
      p.lookAt(0, 0, 0);
      room.add(p);
    };
    for (const x of [-2.2, 0, 2.2]) for (const z of [-1.2, 1.8]) panel(x, 4.2, z, 1.5, 0.7, 6.0, 6.2, 6.5);
    panel(6, 1.5, 1.0, 3, 3.5, 2.6, 3.0, 3.6);
    panel(0, 0.8, 6, 8, 2.4, 0.5, 0.53, 0.56);
    panel(0, -3, 0, 12, 12, 0.16, 0.17, 0.18);
    const pm = new THREE.PMREMGenerator(renderer);
    scene.environment = pm.fromScene(room, 0.03).texture;
    pm.dispose();

    scene.add(new THREE.HemisphereLight(lin(0xe8eef6), lin(0x6c7178), 0.42));
    const key = new THREE.SpotLight(lin(0xf4f7ff), 1.2, 0, 0.5, 1.0, 0);
    key.position.set(target[0] + 0.35, target[1] + 2.0, target[2] - 0.55);
    key.target.position.set(...target);
    key.castShadow = true;
    key.shadow.mapSize.set(4096, 4096);
    key.shadow.camera.near = 0.6;
    key.shadow.camera.far = 4.5;
    key.shadow.bias = -0.0003;
    key.shadow.normalBias = 0.003;
    scene.add(key, key.target);
    // Fill from the other ceiling panels, daylight from the window side, a little bounce from the front.
    for (const [hex, intensity, x, y, z] of [[0xffffff, 0.4, 0.2, 3.0, 0.4], [0xcfe2ff, 0.4, 2.2, 1.0, 1.4], [0xffe9d2, 0.15, -1.2, 1.0, -1.8]]) {
      const l = new THREE.DirectionalLight(lin(hex), intensity);
      l.position.set(x, y, z);
      scene.add(l);
    }
    return key;
  }
  /* Returns { render(), resize(w, h), focus, aperture } drawing scene and camera through the post chain.
     `focus` is the distance along the view axis that stays sharp; `aperture` 0 turns depth of field off.
     Without float buffers the scene is drawn straight to the screen. */
  function post(renderer, scene, cam) {
    cam.layers.enable(DECOR);
    let primed = false;   // the pre-passes reuse the shadow map of the frame before, so the first frame skips them
    const prepare = () => {
      const st = scene.userData.stage;
      if (st && primed) st.userData.prepare(cam);
      renderer.shadowMap.needsUpdate = true;
      primed = true;
    };
    if (!hasFloat(renderer)) {
      renderer.toneMapping = THREE.ACESFilmicToneMapping;
      return { focus: 1.5, aperture: 0, resize() {}, render() { prepare(); renderer.setRenderTarget(null); renderer.render(scene, cam); } };
    }
    const k = kit(renderer);
    const sceneRT = new THREE.WebGLMultisampleRenderTarget(4, 4, Object.assign({}, k.opts, { depthBuffer: true }));
    sceneRT.samples = 4;
    sceneRT.depthTexture = new THREE.DepthTexture(4, 4);
    sceneRT.depthTexture.type = THREE.UnsignedIntType;
    const bright = new THREE.WebGLRenderTarget(2, 2, k.opts);
    const mips = [0, 1, 2, 3, 4].map(() => k.pair());
    const soft = [0, 1, 2].map(() => k.pair());   // the whole frame, blurred three times over, for depth of field
    const brightMat = shader(`
      uniform sampler2D tex; uniform float threshold; varying vec2 vUv;
      void main() {
        vec3 c = texture2D(tex, vUv).rgb;
        float l = max(c.r, max(c.g, c.b));
        gl_FragColor = vec4(min(c * smoothstep(threshold, threshold + 0.7, l), vec3(16.0)), 1.0);
      }`, { tex: { value: null }, threshold: { value: 1.3 } });
    const finalMat = shader(`
      uniform sampler2D tScene, tDepth, s0, s1, s2, b0, b1, b2, b3, b4;
      uniform float bloom, exposure, aperture; uniform vec3 lens; varying vec2 vUv;
      // ACES filmic fit (Stephen Hill), the same curve as three.js ACESFilmicToneMapping
      vec3 rrtOdt(vec3 v) { vec3 a = v * (v + 0.0245786) - 0.000090537; vec3 b = v * (0.983729 * v + 0.4329510) + 0.238081; return a / b; }
      vec3 aces(vec3 c) {
        c = mat3(0.59719, 0.07600, 0.02840, 0.35458, 0.90834, 0.13383, 0.04823, 0.01566, 0.83777) * c;
        c = rrtOdt(c);
        c = mat3(1.60475, -0.10208, -0.00327, -0.53108, 1.10813, -0.07276, -0.07367, -0.00605, 1.07602) * c;
        return clamp(c, 0.0, 1.0);
      }
      float hash(vec2 p) { return fract(sin(dot(p, vec2(12.9898, 78.233))) * 43758.5453); }
      void main() {
        vec3 c = texture2D(tScene, vUv).rgb;
        if (aperture > 0.0) {
          // lens = (near, far, focus). Whatever lies within 20% of the focus distance stays sharp.
          float z = lens.x * lens.y / (lens.y - texture2D(tDepth, vUv).x * (lens.y - lens.x));
          float off = (z - lens.z) / lens.z;
          float coc = clamp((off > 0.0 ? off - 0.2 : (-off - 0.2) * 0.8) * aperture, 0.0, 1.0);
          c = mix(c, texture2D(s0, vUv).rgb, smoothstep(0.0, 0.3, coc));
          c = mix(c, texture2D(s1, vUv).rgb, smoothstep(0.3, 0.62, coc));
          c = mix(c, texture2D(s2, vUv).rgb, smoothstep(0.62, 1.0, coc));
        }
        vec3 glow = texture2D(b0, vUv).rgb * 0.9 + texture2D(b1, vUv).rgb + texture2D(b2, vUv).rgb + texture2D(b3, vUv).rgb * 0.9 + texture2D(b4, vUv).rgb * 0.8;
        c += glow * bloom;
        c *= mix(0.72, 1.0, smoothstep(1.45, 0.45, length((vUv - 0.5) * 2.0)));   // vignette
        c = aces(c * exposure / 0.6);
        c = mix(c * 12.92, 1.055 * pow(c, vec3(1.0 / 2.4)) - 0.055, step(0.0031308, c));
        c += (hash(gl_FragCoord.xy) - 0.5) / 255.0 * 2.0;   // dither: dark gradients band in 8 bits
        gl_FragColor = vec4(c, 1.0);
      }`, {
      tScene: { value: sceneRT.texture }, tDepth: { value: sceneRT.depthTexture },
      s0: { value: soft[0].b.texture }, s1: { value: soft[1].b.texture }, s2: { value: soft[2].b.texture },
      b0: { value: mips[0].b.texture }, b1: { value: mips[1].b.texture }, b2: { value: mips[2].b.texture }, b3: { value: mips[3].b.texture }, b4: { value: mips[4].b.texture },
      bloom: { value: 0.1 }, exposure: { value: 1.0 }, aperture: { value: 1.6 }, lens: { value: new THREE.Vector3(0.05, 20, 1.5) },
    });
    const self = {
      focus: 1.5, aperture: 1.6,
      resize(w, h) {
        sceneRT.setSize(w, h);
        bright.setSize(Math.max(2, w >> 1), Math.max(2, h >> 1));
        mips.forEach((m, i) => sizePair(m, w >> (i + 1), h >> (i + 1)));
        soft.forEach((m, i) => sizePair(m, w >> (i + 1), h >> (i + 1)));
      },
      render() {
        prepare();
        renderer.setRenderTarget(sceneRT);
        renderer.render(scene, cam);
        finalMat.uniforms.aperture.value = self.aperture;
        finalMat.uniforms.lens.value.set(cam.near, cam.far, self.focus);
        if (self.aperture > 0) { let src = sceneRT.texture; for (const m of soft) src = k.blur(src, m); }
        brightMat.uniforms.tex.value = sceneRT.texture;
        k.pass(brightMat, bright);
        let src = bright.texture;
        for (const m of mips) src = k.blur(src, m);
        k.pass(finalMat, null);
      },
    };
    return self;
  }

  /* The bench: a cutting mat on a stainless lab bench, in a room with casework, racks and ceiling panels.
     B = { cx, cz, w, d, r, t } in metres, top face of the mat at y = 0. A zone is { x, z, label, dashed } with either r, or w, d, yaw, ox.
     Returns the group. Everything in it is backdrop: it is left out of the reflections and of the contact shadows. */
  function bench(renderer, scene, B, zones = []) {
    const k = kit(renderer);
    const group = new THREE.Group();
    const sheet = (w, h) => { const c = document.createElement('canvas'); c.width = w; c.height = h; return c.getContext('2d'); };
    const texture = (g, srgb = true) => { const t = new THREE.CanvasTexture(g.canvas); if (srgb) t.encoding = THREE.sRGBEncoding; t.anisotropy = renderer.capabilities.getMaxAnisotropy(); return t; };
    const std = (hex, o = {}) => new THREE.MeshStandardMaterial(Object.assign({ color: lin(hex), roughness: 0.6, metalness: 0, envMapIntensity: 0.5 }, o));
    const put = (mesh, x, y, z, cast, parent = group) => { mesh.position.set(x, y, z); mesh.castShadow = !!cast; mesh.receiveShadow = true; parent.add(mesh); return mesh; };
    // Boxes and cylinders are placed by the centre of their underside.
    const bx = (w, h, d, material, x, y, z, cast, parent) => put(new THREE.Mesh(new THREE.BoxGeometry(w, h, d), material), x, y + h / 2, z, cast, parent);
    const cy = (rt, rb, h, material, x, y, z, cast, parent, open) => put(new THREE.Mesh(new THREE.CylinderGeometry(rt, rb, h, 28, 1, !!open), material), x, y + h / 2, z, cast, parent);
    const flat = (mesh, y, order) => { mesh.rotation.x = -Math.PI / 2; mesh.position.y = y; mesh.renderOrder = order; return mesh; };
    // A slab with rounded corners and edges, textured from above. Returns its outline.
    const plate = (w, d, r, t, bevel, material, x, top, z) => {
      const outline = new THREE.Shape();
      roundedRect(outline, -w / 2, -d / 2, w, d, r);
      const geo = new THREE.ExtrudeGeometry(outline, { depth: t, bevelEnabled: true, bevelSize: bevel, bevelThickness: bevel, bevelSegments: 3, curveSegments: 10 });
      const p = geo.attributes.position, uv = geo.attributes.uv;
      for (let i = 0; i < p.count; i++) uv.setXY(i, p.getX(i) / w + 0.5, p.getY(i) / d + 0.5);
      const mesh = new THREE.Mesh(geo, material);
      mesh.rotation.set(-Math.PI / 2, 0, Math.PI);
      put(mesh, x, top - t - bevel, z, true);
      return outline;
    };

    /* ---- the cutting mat and its print ---- */
    const W = 2400, H = Math.round(W * B.d / B.w), m = W / B.w;   // m: pixels per metre
    // +x is screen-left and +z is away from the viewer, so the print reads the right way round from the camera.
    const X = (x) => ((B.cx - x) / B.w + 0.5) * W;
    const Y = (z) => (0.5 - (z - B.cz) / B.d) * H;
    const a = sheet(W, H);
    const bg = a.createRadialGradient(W / 2, H / 2, 0, W / 2, H / 2, W * 0.62);
    bg.addColorStop(0, '#2b3740'); bg.addColorStop(1, '#222c34');
    a.fillStyle = bg; a.fillRect(0, 0, W, H);
    const rnd = prng(7);
    for (let i = 0; i < 9000; i++) {
      a.fillStyle = rnd() < 0.5 ? 'rgba(255,255,255,0.03)' : 'rgba(0,0,0,0.06)';
      a.fillRect(rnd() * W, rnd() * H, 1.5 + rnd() * 2, 1.5 + rnd() * 2);
    }
    for (let i = 0; i < 70; i++) {   // knife marks left by earlier work
      a.strokeStyle = `rgba(190,205,212,${0.05 + rnd() * 0.09})`; a.lineWidth = 0.8 + rnd();
      const x = rnd() * W, y = rnd() * H, ang = rnd() * Math.PI, len = 30 + rnd() * 260;
      a.beginPath(); a.moveTo(x, y); a.lineTo(x + Math.cos(ang) * len, y + Math.sin(ang) * len); a.stroke();
    }
    const ink = (alpha, draw) => { a.strokeStyle = a.fillStyle = `rgba(226,232,235,${alpha})`; draw(a); };
    const cm = (v) => Math.round(v * 100);
    const inset = 0.02;
    const x0 = cm(B.cx - B.w / 2 + inset), x1 = cm(B.cx + B.w / 2 - inset);
    const z0 = cm(B.cz - B.d / 2 + inset), z1 = cm(B.cz + B.d / 2 - inset);
    for (const major of [false, true]) {
      ink(major ? 0.3 : 0.13, (g) => {
        g.lineWidth = major ? 2.4 : 1.3;
        g.beginPath();
        for (let i = x0; i <= x1; i++) if ((i % 5 === 0) === major) { g.moveTo(X(i / 100), Y(z0 / 100)); g.lineTo(X(i / 100), Y(z1 / 100)); }
        for (let i = z0; i <= z1; i++) if ((i % 5 === 0) === major) { g.moveTo(X(x0 / 100), Y(i / 100)); g.lineTo(X(x1 / 100), Y(i / 100)); }
        g.stroke();
      });
    }
    const first5 = (v) => v + ((5 - (v % 5)) % 5 + 5) % 5;   // first multiple of 5 at or after v
    ink(0.62, (g) => {
      g.lineWidth = 3.2;
      g.beginPath(); roundedRect(g, X(x1 / 100), Y(z1 / 100), (x1 - x0) / 100 * m, (z1 - z0) / 100 * m, 0.006 * m); g.stroke();
      // Rulers in centimetres from the far left corner as the viewer sees it.
      g.font = `500 ${Math.round(0.0085 * m)}px ${MONO}`;
      g.textBaseline = 'middle';
      g.textAlign = 'center';
      for (let i = first5(x0 + 1); i < x1; i += 5) g.fillText(String(x1 - i), X(i / 100), Y(z1 / 100) - 0.0095 * m);
      g.textAlign = 'right';
      for (let i = first5(z0 + 1); i < z1; i += 5) g.fillText(String(z1 - i), X(x1 / 100) - 0.004 * m, Y(i / 100));
    });
    for (const z of zones) {
      ink(0.8, (g) => {
        g.save();
        g.translate(X(z.x), Y(z.z));
        g.rotate(-(z.yaw || 0));
        g.translate(-(z.ox || 0) * m, 0);
        g.lineWidth = 3.4;
        g.setLineDash(z.dashed ? [0.009 * m, 0.006 * m] : []);
        g.beginPath();
        if (z.r) g.arc(0, 0, z.r * m, 0, Math.PI * 2); else roundedRect(g, -z.w / 2 * m, -z.d / 2 * m, z.w * m, z.d * m, 0.008 * m);
        g.stroke();
        g.setLineDash([]);
        g.font = `600 ${Math.round(0.0095 * m)}px ${MONO}`;
        g.textAlign = 'left'; g.textBaseline = 'top';
        g.fillText(z.label, z.r ? -z.r * m : -z.w / 2 * m, (z.r || z.d / 2) * m + 0.005 * m);
        g.restore();
      });
    }
    const matBevel = Math.min(0.002, B.t * 0.35);
    const matOutline = plate(B.w, B.d, B.r, B.t, matBevel, std(0xffffff, { map: texture(a), roughness: 0.78, envMapIntensity: 0.3 }), B.cx, 0, B.cz);

    /* ---- the bench: a brushed stainless top on white casework ---- */
    const benchY = -(B.t + 2 * matBevel) - 0.0003;                 // the bench top surface
    const TW = 2.1, TD = B.d + 0.48, tz = B.cz + 0.12, cx = B.cx;
    const zNear = tz - TD / 2, zFar = tz + TD / 2, floorY = benchY - 0.9;
    const brushed = sheet(2048, 1184), rs = prng(41);
    brushed.fillStyle = 'rgb(104,104,104)'; brushed.fillRect(0, 0, 2048, 1184);
    for (let y = 0; y < 1184; y++) {                               // brushing, along the length of the bench
      for (let x = -rs() * 300; x < 2048;) { const len = 120 + rs() * 700, v = 90 + Math.floor(rs() * 30); brushed.fillStyle = `rgb(${v},${v},${v})`; brushed.fillRect(x, y, len, 1); x += len; }
    }
    for (let i = 0; i < 420; i++) {                                // scratches from use
      const x = rs() * 2048, y = rs() * 1184, ang = rs() < 0.6 ? (rs() - 0.5) * 0.5 : rs() * Math.PI, len = 20 + rs() * rs() * 420, v = 150 + Math.floor(rs() * 70);
      brushed.strokeStyle = `rgba(${v},${v},${v},${0.25 + rs() * 0.5})`; brushed.lineWidth = 0.6 + rs() * 1.1;
      brushed.beginPath(); brushed.moveTo(x, y);
      brushed.quadraticCurveTo(x + Math.cos(ang) * len * 0.5 + (rs() - 0.5) * 20, y + Math.sin(ang) * len * 0.5 + (rs() - 0.5) * 20, x + Math.cos(ang) * len, y + Math.sin(ang) * len);
      brushed.stroke();
    }
    const brushedTex = texture(brushed, false);
    const steelTop = new THREE.MeshStandardMaterial({ color: lin(0x6b7279), metalness: 1, roughness: 1, roughnessMap: brushedTex, bumpMap: brushedTex, bumpScale: 0.0002, envMapIntensity: 0.85 });
    const benchOutline = plate(TW, TD, 0.006, 0.034, 0.003, steelTop, cx, benchY, tz);
    const white = std(0xc9ced2, { roughness: 0.45 }), dark = std(0x23272c, { roughness: 0.5 });
    const steel = std(0x9aa1a8, { metalness: 1, roughness: 0.36, envMapIntensity: 1 });
    bx(TW - 0.1, 0.83, TD - 0.12, white, cx, floorY + 0.03, tz);
    bx(TW - 0.16, 0.03, TD - 0.2, dark, cx, floorY, tz);

    /* ---- the room ---- */
    const rx0 = cx - 3.3, rx1 = cx + 3.3, rzN = zNear - 2.9, rzF = zFar + 2.3, roomH = 3.0, rzc = (rzN + rzF) / 2;
    const wallMat = std(0x87929a, { roughness: 0.92, envMapIntensity: 0.2 });
    put(flat(new THREE.Mesh(new THREE.PlaneGeometry(rx1 - rx0, rzF - rzN), std(0x454b51, { roughness: 0.7, envMapIntensity: 0.3 })), 0, 0), cx, floorY, rzc);
    const wall = (w, x, z, ry) => { const p = new THREE.Mesh(new THREE.PlaneGeometry(w, roomH), wallMat); p.rotation.y = ry; put(p, x, floorY + roomH / 2, z); };
    wall(rx1 - rx0, cx, rzF, Math.PI); wall(rx1 - rx0, cx, rzN, 0);
    wall(rzF - rzN, rx1, rzc, -Math.PI / 2); wall(rzF - rzN, rx0, rzc, Math.PI / 2);
    const ceiling = new THREE.Mesh(new THREE.PlaneGeometry(rx1 - rx0, rzF - rzN), std(0xd5d9dc, { roughness: 0.95, envMapIntensity: 0.1 }));
    ceiling.rotation.x = Math.PI / 2; put(ceiling, cx, floorY + roomH, rzc);
    const glow = new THREE.MeshBasicMaterial({ color: new THREE.Color(2.3, 2.4, 2.5) });
    for (const x of [-1.7, 0, 1.7]) for (const z of [tz - 0.7, tz + 1.5]) { const p = new THREE.Mesh(new THREE.PlaneGeometry(1.2, 0.6), glow); p.rotation.x = Math.PI / 2; put(p, cx + x, floorY + roomH - 0.01, z); }
    put(flat(new THREE.Mesh(new THREE.PlaneGeometry(rx1 - rx0, 0.06), std(0xd8b012, { roughness: 0.6 })), 0, 0), cx, floorY + 0.001, zFar + 0.8);

    const rb = prng(97);
    const kraftSheet = sheet(128, 128);
    kraftSheet.fillStyle = '#b48d60'; kraftSheet.fillRect(0, 0, 128, 128);
    for (let i = 0; i < 500; i++) { kraftSheet.fillStyle = rb() < 0.5 ? 'rgba(255,236,205,0.08)' : 'rgba(72,42,12,0.08)'; kraftSheet.fillRect(rb() * 128, rb() * 128, 4 + rb() * 18, 1); }
    const kraft = std(0xffffff, { map: texture(kraftSheet), roughness: 0.88, envMapIntensity: 0.25 });
    const paint = [0x2f5fa8, 0xd9a520, 0xb53a2e, 0x8a9096, 0x3d7f6a].map((hex) => std(hex, { roughness: 0.42 }));
    const amber = std(0x6e3410, { roughness: 0.12, envMapIntensity: 1.1 }), hdpe = std(0xe9edf0, { roughness: 0.5 });
    const clear = std(0xdfeaf0, { roughness: 0.08, transparent: true, opacity: 0.4, envMapIntensity: 1.2 });
    const labelMat = std(0xf2f1ec, { roughness: 0.7 });
    function bottle(x, y, z, r, h, body, cap, parent, cast) {
      cy(r, r, h * 0.72, body, x, y, z, cast, parent);
      cy(r * 0.42, r * 0.8, h * 0.16, body, x, y + h * 0.72, z, false, parent);
      cy(r * 0.5, r * 0.5, h * 0.12, cap, x, y + h * 0.88, z, false, parent);
      if (body !== hdpe) cy(r * 1.015, r * 1.015, h * 0.3, labelMat, x, y + h * 0.2, z, false, parent, true);
    }
    // Open-fronted parts bin, opening toward -z.
    function bin(x, y, z, w, h, d, material, cast, parent) {
      const t = 0.004;
      bx(w, t, d, material, x, y, z, cast, parent);
      bx(w, h, t, material, x, y, z + d / 2 - t / 2, cast, parent);
      bx(t, h, d, material, x - w / 2 + t / 2, y, z, cast, parent);
      bx(t, h, d, material, x + w / 2 - t / 2, y, z, cast, parent);
      bx(w, h * 0.45, t, material, x, y, z - d / 2 + t / 2, cast, parent);
    }

    // Casework along the back wall, with instruments, a screen and bottles on it, and two shelves of boxes above.
    const backZ = rzF - 0.31, counterY = floorY + 0.9;
    bx(4.8, 0.86, 0.58, white, cx, floorY, backZ);
    for (let i = 0; i <= 8; i++) bx(0.006, 0.78, 0.004, dark, cx - 2.4 + i * 0.6, floorY + 0.04, backZ - 0.292);
    bx(4.9, 0.04, 0.62, dark, cx, floorY + 0.86, backZ);
    bx(0.5, 0.45, 0.45, std(0xcfd0c8, { roughness: 0.5 }), cx - 1.5, counterY, backZ); bx(0.36, 0.2, 0.01, dark, cx - 1.5, counterY + 0.18, backZ - 0.23);
    bx(0.4, 0.3, 0.4, std(0x8f979e, { roughness: 0.5 }), cx - 0.75, counterY, backZ);
    bx(0.56, 0.34, 0.02, dark, cx + 0.5, counterY + 0.12, backZ); bx(0.06, 0.12, 0.06, dark, cx + 0.5, counterY, backZ + 0.02);
    put(new THREE.Mesh(new THREE.PlaneGeometry(0.53, 0.31), new THREE.MeshBasicMaterial({ color: new THREE.Color(0.2, 0.42, 0.58) })), cx + 0.5, counterY + 0.29, backZ - 0.0105).rotation.y = Math.PI;
    for (let i = 0; i < 7; i++) bottle(cx + 1.25 + (i % 4) * 0.12, counterY, backZ - 0.1 + Math.floor(i / 4) * 0.16, 0.04, 0.2, i % 3 ? amber : hdpe, i % 2 ? paint[0] : paint[2]);
    for (const [sy, n] of [[1.55, 10], [1.98, 7]]) {
      bx(4.6, 0.03, 0.32, white, cx, floorY + sy, rzF - 0.17);
      for (let i = 0; i < n; i++) {
        const w = 0.22 + rb() * 0.2, h = 0.14 + rb() * 0.16;
        bx(w, h, 0.24, rb() < 0.55 ? kraft : paint[Math.floor(rb() * 5)], cx - 2.05 + (i + rb() * 0.4) * (4.1 / n), floorY + sy + 0.03, rzF - 0.17);
      }
    }
    // A rack of parts bins on the window side.
    for (const z of [tz - 0.75, tz + 1.15]) for (const x of [rx1 - 0.08, rx1 - 0.55]) bx(0.04, 2.0, 0.04, steel, x, floorY, z);
    for (let s = 0; s < 4; s++) {
      const y = floorY + 0.25 + s * 0.5;
      bx(0.5, 0.03, 1.94, steel, rx1 - 0.315, y, tz + 0.2);
      for (let i = 0; i < 5; i++) bx(0.3, 0.17, 0.24, paint[(i + s * 2) % 5], rx1 - 0.3, y + 0.03, tz - 0.55 + i * 0.37);
    }
    // A second bench and a stool on the other side, and a cart behind.
    bx(0.8, 0.04, 1.9, steel, rx0 + 0.45, benchY - 0.04, tz + 0.3); bx(0.74, 0.86, 1.8, white, rx0 + 0.45, floorY, tz + 0.3);
    bx(0.02, 0.32, 0.5, dark, rx0 + 0.3, benchY + 0.12, tz + 0.1); bx(0.3, 0.26, 0.36, std(0xcfd0c8), rx0 + 0.4, benchY, tz + 0.85);
    cy(0.17, 0.17, 0.05, dark, rx0 + 1.3, floorY + 0.52, tz + 0.25); cy(0.025, 0.025, 0.5, steel, rx0 + 1.3, floorY + 0.03, tz + 0.25); cy(0.22, 0.24, 0.03, dark, rx0 + 1.3, floorY, tz + 0.25);
    for (const y of [0.28, 0.8]) bx(0.62, 0.02, 0.42, steel, cx - 1.75, floorY + y, zFar + 1.25);
    for (const dx of [-0.29, 0.29]) for (const dz of [-0.19, 0.19]) bx(0.025, 0.86, 0.025, steel, cx - 1.75 + dx, floorY, zFar + 1.25 + dz);
    bx(0.3, 0.2, 0.26, kraft, cx - 1.82, floorY + 0.3, zFar + 1.25); bin(cx - 1.6, floorY + 0.82, zFar + 1.25, 0.22, 0.12, 0.3, paint[0]);

    /* ---- on the bench: a shelf of bottles over the far edge, and what a working bench collects ---- */
    const shelfY = benchY + 0.44;
    for (const sx of [-1, 1]) bx(0.03, 0.44, 0.03, steel, cx + sx * (TW / 2 - 0.05), benchY, zFar - 0.1);
    bx(TW - 0.04, 0.012, 0.24, std(0xe6e9ec, { roughness: 0.3, envMapIntensity: 0.8 }), cx, shelfY, zFar - 0.13);
    put(new THREE.Mesh(new THREE.BoxGeometry(TW - 0.3, 0.005, 0.014), new THREE.MeshBasicMaterial({ color: new THREE.Color(2.6, 2.7, 2.8) })), cx, shelfY - 0.004, zFar - 0.2);
    for (const sx of [-0.5, 0.5]) { const l = new THREE.PointLight(lin(0xf2f6ff), 0.45, 1.5, 2); l.position.set(cx + sx, shelfY - 0.05, zFar - 0.2); scene.add(l); }
    for (let i = 0; i < 12; i++) {
      const r = 0.026 + rb() * 0.014, h = 0.11 + rb() * 0.08, pick = rb();
      bottle(cx - 0.92 + i * 0.165 + rb() * 0.03, shelfY + 0.012, zFar - 0.1 - rb() * 0.07, r, h, pick < 0.4 ? amber : pick < 0.7 ? clear : hdpe, paint[Math.floor(rb() * 5)]);
    }
    const strip = zFar - 0.16;                                     // items stand between the mat and the far edge
    bin(cx + 0.66, benchY, strip, 0.13, 0.075, 0.19, paint[0], true); bin(cx + 0.5, benchY, strip, 0.13, 0.075, 0.19, paint[1], true);
    for (let i = 0; i < 14; i++) cy(0.006, 0.006, 0.012 + rb() * 0.01, steel, cx + 0.61 + rb() * 0.1, benchY + 0.004, strip - 0.06 + rb() * 0.13, false);
    const stack = new THREE.Group(); stack.rotation.y = 0.16; put(stack, cx + 0.24, benchY, strip + 0.02);
    bx(0.17, 0.085, 0.12, kraft, 0, 0, 0, true, stack); bx(0.11, 0.055, 0.09, kraft, 0.01, 0.085, 0, true, stack).rotation.y = -0.3;
    // Clipboard with a bench log.
    const log = sheet(512, 720), rl = prng(5);
    log.fillStyle = '#f1efe6'; log.fillRect(0, 0, 512, 720);
    log.fillStyle = log.strokeStyle = '#2a2d31';
    log.font = `700 30px ${MONO}`; log.fillText('BENCH LOG', 36, 64);
    log.font = `500 15px ${MONO}`; log.fillText('STATION 04 · BACKDROP PROP', 36, 92);
    log.lineWidth = 1.2;
    for (let i = 0; i < 12; i++) { log.beginPath(); log.moveTo(36, 130 + i * 46); log.lineTo(476, 130 + i * 46); log.stroke(); }
    for (const x of [36, 120, 380, 476]) { log.beginPath(); log.moveTo(x, 130); log.lineTo(x, 636); log.stroke(); }
    for (let i = 0; i < 8; i++) {   // handwriting
      log.strokeStyle = i === 5 ? '#b3261e' : '#1f3f8f'; log.lineWidth = 1.8;
      for (const [xa, xb] of [[44, 110], [130, 150 + rl() * 210], [392, 440]]) {
        log.beginPath(); log.moveTo(xa, 160 + i * 46);
        for (let x = xa; x < xb; x += 7) log.lineTo(x + 7, 160 + i * 46 + (rl() - 0.5) * 16);
        log.stroke();
      }
    }
    const board = new THREE.Group(); board.rotation.y = 0.14; put(board, cx - 0.2, benchY, strip - 0.01);
    bx(0.235, 0.004, 0.33, std(0x6a4a2f, { roughness: 0.7 }), 0, 0, 0, true, board);
    const paper = new THREE.Mesh(new THREE.PlaneGeometry(0.21, 0.295), std(0xffffff, { map: texture(log), roughness: 0.85, envMapIntensity: 0.2 }));
    paper.rotation.set(-Math.PI / 2, 0, Math.PI); put(paper, 0, 0.0046, -0.005, false, board);
    bx(0.09, 0.012, 0.03, steel, 0, 0.004, 0.148, false, board);
    // Tape roll, lying flat.
    const ring = new THREE.LatheGeometry([[0.038, 0], [0.056, 0], [0.056, 0.048], [0.038, 0.048], [0.038, 0]].map(([r, y]) => new THREE.Vector2(r, y)), 48);
    put(new THREE.Mesh(ring, std(0x9a6b3c, { roughness: 0.3, envMapIntensity: 0.8 })), cx - 0.5, benchY, strip - 0.03, true);
    cy(0.0385, 0.0385, 0.048, kraft, cx - 0.5, benchY, strip - 0.03, false, group, true).material.side = THREE.DoubleSide;
    // A cup of hand tools.
    const cupMat = std(0x2b3036, { roughness: 0.45, side: THREE.DoubleSide });
    cy(0.036, 0.032, 0.095, cupMat, cx - 0.7, benchY, strip + 0.03, true, group, true); cy(0.032, 0.032, 0.003, cupMat, cx - 0.7, benchY, strip + 0.03);
    for (const [dx, dz, tilt, mat] of [[-0.012, 0.004, 0.14, paint[2]], [0.012, -0.006, -0.12, paint[1]], [0.002, 0.014, 0.05, paint[0]]]) {
      const tool = new THREE.Group(); tool.rotation.z = tilt; put(tool, cx - 0.7 + dx, benchY + 0.01, strip + 0.03 + dz);
      cy(0.003, 0.003, 0.1, steel, 0, 0, 0, false, tool); cy(0.0095, 0.008, 0.07, mat, 0, 0.09, 0, true, tool);
    }
    bottle(cx - 0.86, benchY, strip - 0.02, 0.032, 0.15, amber, paint[2], group, true);
    bottle(cx + 0.88, benchY, strip + 0.03, 0.036, 0.17, hdpe, paint[0], group, true);

    // Dust in the light. It drifts with uTime and is left still under reduced motion.
    const dustN = 120, dustPos = new Float32Array(dustN * 3), dustSeed = new Float32Array(dustN), rd = prng(23);
    for (let i = 0; i < dustN; i++) {
      dustPos.set([B.cx + (rd() - 0.5) * 2.2, 0.02 + rd() * 0.75, B.cz + (rd() - 0.35) * 1.9], i * 3);
      dustSeed[i] = rd();
    }
    const dustGeo = new THREE.BufferGeometry();
    dustGeo.setAttribute('position', new THREE.BufferAttribute(dustPos, 3));
    dustGeo.setAttribute('seed', new THREE.BufferAttribute(dustSeed, 1));
    const dustMat = new THREE.ShaderMaterial({
      blending: THREE.AdditiveBlending, transparent: true, depthWrite: false,
      uniforms: { uTime: { value: 0 }, uScale: { value: 600 } },
      vertexShader: `
        attribute float seed; uniform float uTime, uScale; varying float vA;
        void main() {
          vec3 q = position;
          float t = uTime * (0.25 + seed * 0.5) + seed * 60.0;
          q += vec3(sin(t * 0.21) * 0.05, sin(t * 0.13 + seed * 9.0) * 0.03 + 0.012 * sin(t * 0.05), cos(t * 0.17) * 0.05);
          vec4 mv = modelViewMatrix * vec4(q, 1.0);
          gl_Position = projectionMatrix * mv;
          gl_PointSize = (0.002 + 0.004 * fract(seed * 7.13)) * uScale / -mv.z;
          vA = 0.2 + 0.8 * fract(seed * 3.7);
        }`,
      fragmentShader: `
        varying float vA;
        void main() {
          float d = length(gl_PointCoord - 0.5);
          gl_FragColor = vec4(vec3(0.9, 0.95, 1.0) * vA * 0.08 * smoothstep(0.5, 0.1, d), 1.0);
        }`,
    });
    const dust = new THREE.Points(dustGeo, dustMat);
    dust.frustumCulled = false;
    dust.renderOrder = 6;

    /* Contact shadows: everything above the mat is drawn from below, darker the closer it is, then blurred. */
    const cs = { h: 0.22, w: B.w + 0.12, d: B.d + 0.12 };
    const csCam = new THREE.OrthographicCamera(-cs.w / 2, cs.w / 2, cs.d / 2, -cs.d / 2, 0, cs.h + 0.01);
    csCam.position.set(B.cx, -0.01, B.cz);
    csCam.up.set(0, 0, 1);
    csCam.lookAt(B.cx, 1, B.cz);
    csCam.updateMatrixWorld(true);
    const csVP = new THREE.Matrix4().multiplyMatrices(csCam.projectionMatrix, csCam.matrixWorldInverse);
    const csW = 512, csH = Math.round(csW * cs.d / cs.w);
    const csRaw = new THREE.WebGLRenderTarget(csW, csH, Object.assign({}, k.opts, { type: THREE.UnsignedByteType, depthBuffer: true }));
    const csTight = k.pair(), csWide = k.pair();
    for (const pr of [csTight, csWide]) { pr.a.texture.type = pr.b.texture.type = THREE.UnsignedByteType; }
    sizePair(csTight, csW >> 1, csH >> 1); sizePair(csWide, csW >> 3, csH >> 3);
    const heightMat = (skinning) => new THREE.ShaderMaterial({
      skinning, side: THREE.DoubleSide, uniforms: { uH: { value: cs.h } },
      vertexShader: `
        #include <common>
        #include <skinning_pars_vertex>
        varying float vY;
        void main() {
          #include <skinbase_vertex>
          #include <begin_vertex>
          #include <skinning_vertex>
          vec4 wp = modelMatrix * vec4(transformed, 1.0);
          vY = wp.y;
          gl_Position = projectionMatrix * viewMatrix * wp;
        }`,
      fragmentShader: 'uniform float uH; varying float vY; void main() { float s = clamp(1.0 - vY / uH, 0.0, 1.0); gl_FragColor = vec4(vec3(s * s), 1.0); }',
    });
    const csRigid = heightMat(false), csSkinned = heightMat(true);
    const matShape = new THREE.ShapeGeometry(matOutline, 10);
    const csPlane = flat(new THREE.Mesh(matShape, new THREE.ShaderMaterial({
      transparent: true, depthWrite: false,
      uniforms: { tTight: { value: csTight.b.texture }, tWide: { value: csWide.b.texture }, uVP: { value: csVP }, uDark: { value: 0.62 } },
      vertexShader: 'uniform mat4 uVP; varying vec2 vS; void main() { vec4 wp = modelMatrix * vec4(position, 1.0); vec4 q = uVP * wp; vS = q.xy * 0.5 + 0.5; gl_Position = projectionMatrix * viewMatrix * wp; }',
      fragmentShader: 'uniform sampler2D tTight, tWide; uniform float uDark; varying vec2 vS; void main() { float s = texture2D(tTight, vS).r * 0.55 + texture2D(tWide, vS).r * 0.6; gl_FragColor = vec4(0.0, 0.003, 0.01, clamp(s, 0.0, 1.0) * uDark); }',
    })), 0.0004, 2);
    csPlane.position.x = B.cx; csPlane.position.z = B.cz;

    /* The steel top and, faintly, the mat mirror what stands on the mat: hands and props are drawn once more from
       below the plane y = 0 and blurred. Where they cover the surface, they replace what it would otherwise show. */
    const mirrorCam = new THREE.PerspectiveCamera();
    mirrorCam.matrixAutoUpdate = false;
    mirrorCam.layers.set(0);
    const mirrorVP = new THREE.Matrix4();
    const rf = { size: new THREE.Vector2(), w: 0, h: 0, sharp: new THREE.WebGLRenderTarget(2, 2, Object.assign({}, k.opts, { depthBuffer: true })), soft: k.pair(), softer: k.pair() };
    const mirrorMat = (strength, f0) => new THREE.ShaderMaterial({
      transparent: true, depthWrite: false, blending: THREE.CustomBlending, blendSrc: THREE.OneFactor, blendDst: THREE.OneMinusSrcAlphaFactor,
      uniforms: { tA: { value: rf.soft.b.texture }, tB: { value: rf.softer.b.texture }, uVP: { value: mirrorVP }, uStrength: { value: strength }, uF0: { value: f0 } },
      vertexShader: 'uniform mat4 uVP; varying vec4 vP; varying vec3 vW; void main() { vec4 wp = modelMatrix * vec4(position, 1.0); vW = wp.xyz; vP = uVP * wp; gl_Position = projectionMatrix * viewMatrix * wp; }',
      fragmentShader: `
        uniform sampler2D tA, tB; uniform float uStrength, uF0; varying vec4 vP; varying vec3 vW;
        void main() {
          vec2 uv = vP.xy / vP.w * 0.5 + 0.5;
          vec4 r = mix(texture2D(tA, uv), texture2D(tB, uv), 0.5);
          float fres = uF0 + (1.0 - uF0) * pow(1.0 - normalize(cameraPosition - vW).y, 5.0);
          gl_FragColor = r * (uStrength * fres);
        }`,
    });
    const matMirror = flat(new THREE.Mesh(matShape, mirrorMat(0.5, 0.2)), 0.0006, 3);
    matMirror.position.x = B.cx; matMirror.position.z = B.cz;
    const benchMirror = flat(new THREE.Mesh(new THREE.ShapeGeometry(benchOutline, 6), mirrorMat(0.95, 0.6)), benchY + 0.0004, 1);
    benchMirror.position.x = cx; benchMirror.position.z = tz;

    group.add(benchMirror, csPlane, matMirror, dust);
    decor(group);
    scene.add(group);
    scene.userData.stage = group;

    const swapped = [], _pos = new THREE.Vector3(), _dir = new THREE.Vector3(), _up = new THREE.Vector3(), _m = new THREE.Matrix4(), _clear = new THREE.Color();
    const still = matchMedia('(prefers-reduced-motion: reduce)').matches;
    // Called by post().render() before the frame itself is drawn.
    group.userData.prepare = (cam) => {
      const background = scene.background, target = renderer.getRenderTarget(), clearAlpha = renderer.getClearAlpha();
      renderer.getClearColor(_clear);
      scene.background = BLACK;
      if (!still) dustMat.uniforms.uTime.value = performance.now() / 1000;
      renderer.getDrawingBufferSize(rf.size);
      dustMat.uniforms.uScale.value = rf.size.y / (2 * Math.tan(cam.fov * Math.PI / 360));
      const w = Math.max(2, rf.size.x >> 1), h = Math.max(2, rf.size.y >> 1);
      if (w !== rf.w || h !== rf.h) { rf.w = w; rf.h = h; rf.sharp.setSize(w, h); sizePair(rf.soft, w >> 1, h >> 1); sizePair(rf.softer, w >> 2, h >> 2); }

      swapped.length = 0;
      scene.traverseVisible((o) => { if (o.isMesh && o.layers.test(csCam.layers)) { swapped.push(o, o.material); o.material = o.isSkinnedMesh ? csSkinned : csRigid; } });
      renderer.setRenderTarget(csRaw);
      renderer.render(scene, csCam);
      for (let i = 0; i < swapped.length; i += 2) swapped[i].material = swapped[i + 1];
      k.blur(k.blur(csRaw.texture, csTight), csWide);

      // The camera's mirror image in the plane y = 0, looking at the mirrored point with a mirrored up vector.
      cam.updateMatrixWorld();
      _pos.setFromMatrixPosition(cam.matrixWorld);
      cam.getWorldDirection(_dir);
      _up.set(0, 1, 0).applyQuaternion(cam.quaternion);
      _pos.y = -_pos.y; _dir.y = -_dir.y; _up.y = -_up.y;
      _m.lookAt(_pos, _dir.add(_pos), _up);
      mirrorCam.matrix.copy(_m).setPosition(_pos);
      mirrorCam.matrixWorld.copy(mirrorCam.matrix);
      mirrorCam.matrixWorldInverse.copy(mirrorCam.matrixWorld).invert();
      mirrorCam.projectionMatrix.copy(cam.projectionMatrix);
      mirrorCam.projectionMatrixInverse.copy(cam.projectionMatrixInverse);
      mirrorVP.multiplyMatrices(mirrorCam.projectionMatrix, mirrorCam.matrixWorldInverse);
      // Cleared to transparent, so the blurred image carries how much of the surface each thing covers.
      scene.background = null;
      renderer.setClearColor(0x000000, 0);
      renderer.setRenderTarget(rf.sharp);
      renderer.render(scene, mirrorCam);
      k.blur(k.blur(rf.sharp.texture, rf.soft), rf.softer);

      renderer.setClearColor(_clear, clearAlpha);
      scene.background = background;
      renderer.setRenderTarget(target);
    };
    return group;
  }
  return { lin, prng, MONO, roundedRect, canvasTexture, decor, setup, post, bench };
})();
