/* The shared look of the 3D pages, in two themes that share soft contact shadows, blurred reflections and an HDR
   post chain (depth of field, bloom on what is brighter than white, filmic tone curve).
   'lab': a lab bench under ceiling panels. A brushed stainless top that mirrors what stands on it, a printed
   cutting mat, a room of casework and racks behind.
   'xmas': a living room on a Christmas evening. A varnished wooden table with a felt mat, a fire, a tree,
   wrapped gifts and a window at dusk.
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

  /* Which theme the page shows: ?scene=lab|xmas in the address wins, then the stored choice, then the lab. */
  const THEMES = ['lab', 'xmas'], THEME_KEY = 'cyberstudio.scene';
  function theme() {
    const asked = new URLSearchParams(location.search).get('scene');
    if (THEMES.includes(asked)) return asked;
    try { const kept = localStorage.getItem(THEME_KEY); if (THEMES.includes(kept)) return kept; } catch (e) { /* storage can be blocked */ }
    return 'lab';
  }
  // A scene is built once per page load, so changing the theme reloads the page.
  function setTheme(name) {
    if (!THEMES.includes(name)) return;
    try { localStorage.setItem(THEME_KEY, name); } catch (e) { /* storage can be blocked */ }
    const url = new URL(location.href);
    url.searchParams.set('scene', name);
    if (url.href === location.href) location.reload(); else location.replace(url.href);
  }

  /* Per theme: the backdrop colour, what shiny surfaces reflect (wall colour and panels as [x, y, z, w, h, r, g, b]), and the lights.
     lab: grey walls, six ceiling panels, a window wall and the bright casework at the back.
     xmas: warm walls, the lamp over the table, the fire, a window at dusk, a reading lamp and the lights on the tree. */
  const LIGHTING = {
    lab: {
      back: 0x0a0c10, walls: [0.13, 0.14, 0.16],
      panels: [
        ...[-2.2, 0, 2.2].flatMap((x) => [-1.2, 1.8].map((z) => [x, 4.2, z, 1.5, 0.7, 6.0, 6.2, 6.5])),
        [6, 1.5, 1.0, 3, 3.5, 2.6, 3.0, 3.6], [0, 0.8, 6, 8, 2.4, 0.5, 0.53, 0.56], [0, -3, 0, 12, 12, 0.16, 0.17, 0.18],
      ],
      sky: [0xe8eef6, 0x6c7178, 0.42], key: [0xf4f7ff, 1.2],
      // Fill from the other ceiling panels, daylight from the window side, a little bounce from the front.
      fill: [[0xffffff, 0.4, 0.2, 3.0, 0.4], [0xcfe2ff, 0.4, 2.2, 1.0, 1.4], [0xffe9d2, 0.15, -1.2, 1.0, -1.8]],
    },
    xmas: {
      back: 0x0b0806, walls: [0.11, 0.08, 0.055],
      panels: [
        [0.3, 4.2, -0.3, 2.2, 1.3, 7.5, 5.7, 3.7], [-1.6, 0.2, 6, 1.3, 0.9, 5.5, 2.2, 0.5], [2.2, 1.8, 6, 1.4, 1.9, 0.3, 0.55, 1.3],
        [0, 0.9, 6.2, 9, 2.6, 0.36, 0.26, 0.17], [-6, 1.2, 1.5, 0.9, 0.9, 4.5, 3.0, 1.4], [0, -3, 0, 12, 12, 0.17, 0.11, 0.07],
        ...[0, 1, 2, 3, 4, 5, 6, 7].map((i) => [3.5 + (i % 3) * 0.35, 0.2 + i * 0.42, 4.8 - (i % 2) * 0.5, 0.13, 0.13, 9, 6.4, 3]),
      ],
      sky: [0xffe6c6, 0x6e5642, 0.4], key: [0xffe8cc, 1.22],
      // The lamp over the table, dusk from the window side, a little bounce from the front.
      fill: [[0xffdcae, 0.36, 0.2, 3.0, 0.4], [0xa9c2ff, 0.26, 2.2, 1.0, 1.4], [0xffd2a0, 0.16, -1.2, 1.0, -1.8]],
    },
  };

  /* Background, room reflections and the lights of a theme. `target` is the point on the work surface the key light aims at. */
  function setup(renderer, scene, target = [0, 0, 0], look = theme()) {
    const L = LIGHTING[look] || LIGHTING.lab;
    renderer.outputEncoding = THREE.sRGBEncoding;
    renderer.shadowMap.enabled = true;
    renderer.shadowMap.type = THREE.PCFSoftShadowMap;
    renderer.shadowMap.autoUpdate = false;   // post().render() refreshes it once per frame, not once per pass
    scene.background = lin(L.back);

    const room = new THREE.Scene();
    room.background = new THREE.Color(...L.walls);
    for (const [x, y, z, w, h, r, g, b] of L.panels) {
      const p = new THREE.Mesh(new THREE.PlaneGeometry(w, h), new THREE.MeshBasicMaterial({ color: new THREE.Color(r, g, b), side: THREE.DoubleSide }));
      p.position.set(x, y, z);
      p.lookAt(0, 0, 0);
      room.add(p);
    }
    const pm = new THREE.PMREMGenerator(renderer);
    scene.environment = pm.fromScene(room, 0.03).texture;
    pm.dispose();

    scene.add(new THREE.HemisphereLight(lin(L.sky[0]), lin(L.sky[1]), L.sky[2]));
    const key = new THREE.SpotLight(lin(L.key[0]), L.key[1], 0, 0.5, 1.0, 0);
    key.position.set(target[0] + 0.35, target[1] + 2.0, target[2] - 0.55);
    key.target.position.set(...target);
    key.castShadow = true;
    key.shadow.mapSize.set(4096, 4096);
    key.shadow.camera.near = 0.6;
    key.shadow.camera.far = 4.5;
    key.shadow.bias = -0.0003;
    key.shadow.normalBias = 0.003;
    scene.add(key, key.target);
    for (const [hex, intensity, x, y, z] of L.fill) {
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

  /* The print of the cutting mat: a centimetre grid with rulers. P = { a, W, H, m, X, Y, B, ink }, see bench(). */
  function cuttingMat(P) {
    const { a, W, H, m, X, Y, B, ink } = P;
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
  }

  /* The print of the felt mat: fibres, a stitched edge, a mark every five centimetres, rulers along two edges. */
  function feltMat(P) {
    const { a, W, H, m, X, Y, B, ink, zones } = P;
    const bg = a.createRadialGradient(W / 2, H / 2, 0, W / 2, H / 2, W * 0.62);
    bg.addColorStop(0, '#2a5440'); bg.addColorStop(1, '#1f4232');
    a.fillStyle = bg; a.fillRect(0, 0, W, H);
    const rnd = prng(19);
    for (let i = 0; i < 420; i++) {   // felt is never quite even
      const x = rnd() * W, y = rnd() * H, r = 30 + rnd() * 110, blot = a.createRadialGradient(x, y, 0, x, y, r);
      blot.addColorStop(0, rnd() < 0.5 ? 'rgba(170,220,186,0.035)' : 'rgba(0,12,5,0.055)'); blot.addColorStop(1, 'rgba(0,0,0,0)');
      a.fillStyle = blot; a.fillRect(x - r, y - r, 2 * r, 2 * r);
    }
    for (let i = 0; i < 30000; i++) {   // fibres
      a.strokeStyle = rnd() < 0.5 ? `rgba(196,232,206,${0.04 + rnd() * 0.08})` : `rgba(0,14,6,${0.06 + rnd() * 0.1})`;
      a.lineWidth = 0.8 + rnd() * 0.8;
      const x = rnd() * W, y = rnd() * H, ang = rnd() * Math.PI * 2, len = 3 + rnd() * 12;
      a.beginPath(); a.moveTo(x, y);
      a.quadraticCurveTo(x + Math.cos(ang + 0.6) * len * 0.5, y + Math.sin(ang + 0.6) * len * 0.5, x + Math.cos(ang) * len, y + Math.sin(ang) * len);
      a.stroke();
    }
    const e = 0.014 * m, lip = 0.004 * m;
    ink(0.7, (g) => {   // blanket stitch around the edge
      g.lineWidth = 3; g.lineCap = 'round';
      g.beginPath(); roundedRect(g, e, e, W - 2 * e, H - 2 * e, Math.max(0.002, B.r - 0.006) * m); g.stroke();
      g.beginPath();
      for (let i = 1, n = Math.round((W - 4 * e) / (0.011 * m)); i < n; i++) { const x = 2 * e + (W - 4 * e) * i / n; g.moveTo(x, e); g.lineTo(x, lip); g.moveTo(x, H - e); g.lineTo(x, H - lip); }
      for (let i = 1, n = Math.round((H - 4 * e) / (0.011 * m)); i < n; i++) { const y = 2 * e + (H - 4 * e) * i / n; g.moveTo(e, y); g.lineTo(lip, y); g.moveTo(W - e, y); g.lineTo(W - lip, y); }
      g.stroke();
      g.lineCap = 'butt';
    });
    const cm = (v) => Math.round(v * 100);
    const inset = 0.036;
    const x0 = cm(B.cx - B.w / 2 + inset), x1 = cm(B.cx + B.w / 2 - inset);
    const z0 = cm(B.cz - B.d / 2 + inset), z1 = cm(B.cz + B.d / 2 - inset);
    ink(0.3, (g) => {
      const s = 0.0045 * m;
      g.lineWidth = 2;
      g.beginPath();
      for (let i = x0; i <= x1; i++) if (i % 5 === 0) for (let j = z0; j <= z1; j++) if (j % 5 === 0) {
        const x = X(i / 100), y = Y(j / 100);
        g.moveTo(x - s, y); g.lineTo(x + s, y); g.moveTo(x, y - s); g.lineTo(x, y + s);
      }
      g.stroke();
    });
    ink(0.6, (g) => {
      // Rulers in centimetres from the far left corner as the viewer sees it.
      g.lineWidth = 2;
      g.font = `500 ${Math.round(0.0085 * m)}px ${MONO}`;
      g.textBaseline = 'middle';
      g.beginPath();
      for (let i = x0; i <= x1; i++) { g.moveTo(X(i / 100), Y(z1 / 100)); g.lineTo(X(i / 100), Y(z1 / 100) - (i % 5 ? 0.003 : 0.0055) * m); }
      for (let i = z0; i <= z1; i++) { g.moveTo(X(x1 / 100), Y(i / 100)); g.lineTo(X(x1 / 100) - (i % 5 ? 0.003 : 0.0055) * m, Y(i / 100)); }
      g.stroke();
      g.textAlign = 'center';
      for (let i = x0; i < x1; i++) if (i % 5 === 0) g.fillText(String(x1 - i), X(i / 100), Y(z1 / 100) - 0.0125 * m);
      g.textAlign = 'right';
      for (let i = z0; i < z1; i++) if (i % 5 === 0) g.fillText(String(z1 - i), X(x1 / 100) - 0.008 * m, Y(i / 100));
    });
    // An embroidered snowflake in each near corner that no zone needs.
    for (const sx of [-1, 1]) {
      const x = W / 2 + sx * (W / 2 - 0.075 * m), y = H - 0.075 * m;
      if (zones.some((z) => Math.abs(X(z.x) - x) < ((z.r || z.w / 2) + 0.06) * m && Math.abs(Y(z.z) - y) < ((z.r || z.d / 2) + 0.07) * m)) continue;
      ink(0.42, (g) => {
        g.lineWidth = 3; g.lineCap = 'round';
        g.beginPath();
        for (let k = 0; k < 6; k++) {
          const c = Math.cos(k * Math.PI / 3), s = Math.sin(k * Math.PI / 3), r = 0.028 * m;
          g.moveTo(x, y); g.lineTo(x + c * r, y + s * r);
          for (const [u, len] of [[0.5, 0.3], [0.76, 0.2]]) for (const side of [-1, 1]) {
            const bc = Math.cos(k * Math.PI / 3 + side * 1.05), bs = Math.sin(k * Math.PI / 3 + side * 1.05);
            g.moveTo(x + c * r * u, y + s * r * u); g.lineTo(x + c * r * u + bc * r * len, y + s * r * u + bs * r * len);
          }
        }
        g.stroke();
        g.lineCap = 'butt';
      });
    }
  }

  /* The lab: a brushed stainless bench on white casework, in a room with racks and ceiling panels.
     T is the toolkit of bench(). Returns what bench() needs to finish the surface: the outline of the top and where it lies,
     how strongly the top and the mat mirror ([strength, reflectance at normal incidence, blur 0..1]), and the tints of dust and contact shadows. */
  function labRoom(T) {
    const { scene, group, B, benchY, sheet, texture, std, put, bx, cy, flat, plate } = T;
    /* ---- the bench: a brushed stainless top on white casework ---- */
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
    return { outline: benchOutline, x: cx, z: tz, mirror: [0.95, 0.6, '0.5'], matMirror: [0.5, 0.2, '0.5'], dust: '0.9, 0.95, 1.0', shade: '0.0, 0.003, 0.01' };
  }

  /* The Christmas living room: a varnished wooden table in a room with a fire, a tree, wrapped gifts and a window at dusk.
     Takes and returns what labRoom() does, and adds frame(t, scale): the fire, the candles and the fairy lights move with t in seconds. */
  function livingRoom(T) {
    const { scene, group, B, benchY, sheet, texture, std, put, bx, cy, flat, plate } = T;
    const TW = 2.1, TD = B.d + 0.48, tz = B.cz + 0.12, cx = B.cx;
    const zNear = tz - TD / 2, zFar = tz + TD / 2, floorY = benchY - 0.78;
    const rnd = prng(311);
    const sub = (x, y, z, ry = 0, parent = group) => { const g = new THREE.Group(); g.position.set(x, y, z); g.rotation.y = ry; parent.add(g); return g; };
    // Unlike bx and cy, these are placed by their own origin.
    const add = (geo, material, x, y, z, cast, parent) => put(new THREE.Mesh(geo, material), x, y, z, cast, parent);
    const turned = (profile, material, x, y, z, cast, parent, seg = 28) => add(new THREE.LatheGeometry(profile.map(([r, h]) => new THREE.Vector2(r, h)), seg), material, x, y, z, cast, parent);
    const ball = (r, material, x, y, z, cast, parent) => add(new THREE.SphereGeometry(r, 20, 14), material, x, y, z, cast, parent);
    const lit = (r, g, b, o) => new THREE.MeshBasicMaterial(Object.assign({ color: new THREE.Color(r, g, b) }, o));
    const tiled = (g, u, v) => { const t = texture(g); t.wrapS = t.wrapT = THREE.RepeatWrapping; t.repeat.set(u, v); return t; };
    // An upholstered block with rounded edges, standing on y.
    const soft = (w, h, d, material, x, y, z, parent, cast) => {
      const r = Math.min(w, h, d) * 0.24, s = new THREE.Shape();
      roundedRect(s, -w / 2 + r, r, w - 2 * r, h - 2 * r, Math.min(r, (Math.min(w, h) - 2 * r) * 0.45));
      const geo = new THREE.ExtrudeGeometry(s, { depth: d - 2 * r, bevelEnabled: true, bevelSize: r, bevelThickness: r, bevelSegments: 3, curveSegments: 5 });
      geo.translate(0, 0, -(d - 2 * r) / 2);
      return add(geo, material, x, y, z, cast, parent);
    };
    // Fairy lights are collected here and drawn as one set of points. A bulb is given in the frame of `parent`, a direct child of the group.
    const bulbAt = [], bulbTint = [], bulbSeed = [], WARM = [1.0, 0.66, 0.3], _v = new THREE.Vector3();
    const bulb = (parent, x, y, z, k = 6, c = WARM) => {
      parent.updateMatrix();
      _v.set(x, y, z).applyMatrix4(parent.matrix);
      bulbAt.push(_v.x, _v.y, _v.z); bulbTint.push(c[0] * k, c[1] * k, c[2] * k); bulbSeed.push(rnd());
    };

    // Boards side by side, the grain running along x.
    const planks = (w, h, n, seed, [r0, g0, b0], butts) => {
      const g = sheet(w, h), q = prng(seed), bh = h / n;
      for (let b = 0; b < n; b++) {
        const y0 = b * bh, shade = 0.84 + q() * 0.3, ph = q() * 50, f = 0.0012 + q() * 0.003, sway = 2 + q() * 9;
        g.save(); g.beginPath(); g.rect(0, y0, w, bh); g.clip();
        g.fillStyle = `rgb(${r0 * shade | 0},${g0 * shade | 0},${b0 * shade | 0})`; g.fillRect(0, y0, w, bh);
        for (let y = -sway; y < bh + sway; y += 0.9 + q() * 2.2) {
          g.strokeStyle = q() < 0.62 ? `rgba(30,14,5,${0.05 + q() * 0.2})` : `rgba(255,212,158,${0.03 + q() * 0.1})`;
          g.lineWidth = 0.5 + q() * 1.8;
          g.beginPath();
          for (let x = 0; x <= w; x += 32) g.lineTo(x, y0 + y + Math.sin(x * f + ph + y * 0.04) * sway + Math.sin(x * f * 3.7 + y) * sway * 0.15);
          g.stroke();
        }
        if (q() < 0.55) {   // a knot
          const kx = q() * w, ky = y0 + bh * (0.25 + q() * 0.5);
          for (let i = 5; i > 0; i--) { g.strokeStyle = `rgba(26,11,4,${0.1 + 0.06 * (5 - i)})`; g.lineWidth = 1.5; g.beginPath(); g.ellipse(kx, ky, i * 9, i * 3.4, 0, 0, Math.PI * 2); g.stroke(); }
          g.fillStyle = 'rgba(30,13,5,0.6)'; g.beginPath(); g.ellipse(kx, ky, 7, 3, 0, 0, Math.PI * 2); g.fill();
        }
        if (butts) { g.fillStyle = 'rgba(14,7,3,0.7)'; g.fillRect(0, y0, 2, bh); for (let x = w * (0.2 + q() * 0.3); x < w - 40; x += w * (0.3 + q() * 0.3)) g.fillRect(x, y0, 2, bh); }
        g.restore();
        g.fillStyle = 'rgba(14,7,3,0.6)'; g.fillRect(0, y0, w, butts ? 2 : 1.4);
      }
      return g;
    };

    /* ---- the table: a varnished top on a painted frame with turned legs ---- */
    const topSheet = planks(2048, 1184, 7, 53, [94, 60, 39]);
    const varnish = std(0xffffff, { map: texture(topSheet), bumpMap: texture(topSheet, false), bumpScale: 0.00025, roughness: 0.33, envMapIntensity: 0.75 });
    const outline = plate(TW, TD, 0.018, 0.034, 0.004, varnish, cx, benchY, tz);
    const cream = std(0xddd2bc, { roughness: 0.5 }), walnut = std(0x4a2c1a, { roughness: 0.42, envMapIntensity: 0.6 });
    const brass = std(0xb08a3e, { metalness: 1, roughness: 0.3, envMapIntensity: 1 }), steel = std(0xc8ccd0, { metalness: 1, roughness: 0.25, envMapIntensity: 1 });
    const under = benchY - 0.042;
    bx(TW - 0.14, 0.1, TD - 0.14, cream, cx, under - 0.1, tz);
    for (const sx of [-1, 1]) for (const sz of [-1, 1]) {
      const x = cx + sx * (TW / 2 - 0.1), z = tz + sz * (TD / 2 - 0.1);
      bx(0.09, 0.13, 0.09, cream, x, under - 0.13, z);
      turned([[0.02, 0], [0.027, 0.03], [0.024, 0.12], [0.034, 0.36], [0.04, 0.47], [0.028, 0.53], [0.042, 0.56], [0.03, 0.59], [0.036, 0.608]], cream, x, floorY, z);
    }

    /* ---- the room: boards, a rug, papered walls over a painted dado ---- */
    const rx0 = cx - 3.3, rx1 = cx + 3.3, rzN = zNear - 2.9, rzF = zFar + 2.3, roomH = 2.8, rzc = (rzN + rzF) / 2, RW = rx1 - rx0, RD = rzF - rzN;
    put(flat(new THREE.Mesh(new THREE.PlaneGeometry(RW, RD), std(0xffffff, { map: tiled(planks(1024, 1024, 9, 71, [128, 84, 50], true), 3, 3), roughness: 0.48, envMapIntensity: 0.4 })), 0, 0), cx, floorY, rzc);
    const rug = sheet(1024, 448);
    rug.fillStyle = '#6f1f1d'; rug.fillRect(0, 0, 1024, 448);
    rug.strokeStyle = '#d8c6a2'; rug.lineWidth = 22; rug.strokeRect(34, 34, 956, 380);
    rug.strokeStyle = '#2d4a36'; rug.lineWidth = 8; rug.strokeRect(62, 62, 900, 324);
    rug.fillStyle = '#d8c6a2';
    for (let i = 0; i < 11; i++) for (let j = 0; j < 3; j++) {
      const x = 137 + i * 75, y = 134 + j * 90, r = (i + j) % 2 ? 9 : 16;
      rug.beginPath(); rug.moveTo(x, y - r); rug.lineTo(x + r, y); rug.lineTo(x, y + r); rug.lineTo(x - r, y); rug.fill();
    }
    rug.fillStyle = '#2d4a36'; rug.beginPath(); rug.ellipse(512, 224, 120, 70, 0, 0, Math.PI * 2); rug.fill();
    rug.fillStyle = '#d8c6a2'; rug.beginPath(); rug.ellipse(512, 224, 92, 50, 0, 0, Math.PI * 2); rug.fill();
    rug.fillStyle = '#6f1f1d'; rug.beginPath(); rug.ellipse(512, 224, 64, 32, 0, 0, Math.PI * 2); rug.fill();
    for (let i = 0; i < 5000; i++) { rug.fillStyle = rnd() < 0.5 ? 'rgba(255,240,220,0.05)' : 'rgba(0,0,0,0.08)'; rug.fillRect(rnd() * 1024, rnd() * 448, 3, 1.5); }
    put(flat(new THREE.Mesh(new THREE.PlaneGeometry(3.0, 1.3), std(0xffffff, { map: texture(rug), roughness: 0.97, envMapIntensity: 0.05 })), 0, 0), cx - 0.6, floorY + 0.005, zFar + 0.8);

    const paperSheet = sheet(256, 256);
    paperSheet.fillStyle = '#9d8566'; paperSheet.fillRect(0, 0, 256, 256);
    for (let i = 0; i < 64; i++) { paperSheet.fillStyle = `rgba(255,240,214,${0.02 + rnd() * 0.04})`; paperSheet.fillRect(i * 4, 0, 2, 256); }
    paperSheet.fillStyle = 'rgba(232,210,172,0.2)';
    for (const [x, y] of [[128, 128], [0, 0], [256, 0], [0, 256], [256, 256]]) {   // a damask repeat
      for (const [dx, dy, rx, ry] of [[0, 0, 16, 34], [0, -46, 9, 15], [0, 46, 9, 15], [-26, 0, 7, 17], [26, 0, 7, 17], [-17, -30, 5, 9], [17, -30, 5, 9], [-17, 30, 5, 9], [17, 30, 5, 9]]) { paperSheet.beginPath(); paperSheet.ellipse(x + dx, y + dy, rx, ry, 0, 0, Math.PI * 2); paperSheet.fill(); }
    }
    const dadoSheet = sheet(256, 256);
    dadoSheet.fillStyle = '#d8cdb6'; dadoSheet.fillRect(0, 0, 256, 256);
    dadoSheet.lineWidth = 5;
    dadoSheet.strokeStyle = 'rgba(96,78,54,0.5)'; dadoSheet.strokeRect(30, 34, 196, 188);
    dadoSheet.strokeStyle = 'rgba(255,255,255,0.6)'; dadoSheet.strokeRect(35, 39, 196, 188);
    const dadoH = 0.9;
    const paper = std(0xffffff, { map: tiled(paperSheet, RW / 0.6, (roomH - dadoH) / 0.6), roughness: 0.92, envMapIntensity: 0.15 });
    const dado = std(0xffffff, { map: tiled(dadoSheet, RW / 0.55, 1), roughness: 0.6, envMapIntensity: 0.3 });
    const plaster = std(0x9a8263, { roughness: 0.92, envMapIntensity: 0.15 });
    // The lamp hangs low over the table, so the walls fall into shadow toward the ceiling.
    const dimSheet = sheet(4, 128), dimFade = dimSheet.createLinearGradient(0, 0, 0, 128);
    dimFade.addColorStop(0, 'rgba(8,4,2,0.62)'); dimFade.addColorStop(1, 'rgba(8,4,2,0)');
    dimSheet.fillStyle = dimFade; dimSheet.fillRect(0, 0, 4, 128);
    const dim = new THREE.MeshBasicMaterial({ map: texture(dimSheet), transparent: true, depthWrite: false });
    // A wall stands at the origin of its group and faces +z there, into the room.
    const wall = (w, x, z, ry) => {
      const g = sub(x, floorY, z, ry);
      add(new THREE.PlaneGeometry(w, roomH - dadoH), paper, 0, dadoH + (roomH - dadoH) / 2, 0, false, g);
      add(new THREE.PlaneGeometry(w, dadoH), dado, 0, dadoH / 2, 0, false, g);
      add(new THREE.PlaneGeometry(w, roomH - 0.5), dim, 0, (roomH + 0.5) / 2, 0.002, false, g);
      bx(w, 0.035, 0.03, cream, 0, dadoH - 0.015, 0.014, false, g); bx(w, 0.1, 0.02, cream, 0, 0, 0.01, false, g); bx(w, 0.08, 0.05, cream, 0, roomH - 0.08, 0.025, false, g);
      return g;
    };
    const backWall = wall(RW, cx, rzF, Math.PI), nearWall = wall(RW, cx, rzN, 0), sideR = wall(RD, rx0, rzc, Math.PI / 2), sideL = wall(RD, rx1, rzc, -Math.PI / 2);
    const ceiling = new THREE.Mesh(new THREE.PlaneGeometry(RW, RD), std(0xe9e1d2, { roughness: 0.95, envMapIntensity: 0.1 }));
    ceiling.rotation.x = Math.PI / 2; put(ceiling, cx, floorY + roomH, rzc);

    /* ---- windows at dusk, with curtains ---- */
    const dusk = sheet(512, 640), sky = dusk.createLinearGradient(0, 0, 0, 640);
    sky.addColorStop(0, '#0b1740'); sky.addColorStop(0.55, '#234a98'); sky.addColorStop(0.82, '#5b7fc6'); sky.addColorStop(1, '#8aa5d8');
    dusk.fillStyle = sky; dusk.fillRect(0, 0, 512, 640);
    for (let i = 0; i < 9; i++) {   // firs on the far side of the garden
      const x = rnd() * 512, h = 90 + rnd() * 170, y = 548 + rnd() * 30;
      dusk.fillStyle = `rgb(${14 + i},${26 + i * 2},${58 + i * 3})`;
      dusk.beginPath(); dusk.moveTo(x, y - h); dusk.lineTo(x + h * 0.18, y); dusk.lineTo(x - h * 0.18, y); dusk.fill();
    }
    dusk.fillStyle = '#93a8d6'; dusk.beginPath(); dusk.moveTo(0, 560); dusk.quadraticCurveTo(256, 524, 512, 572); dusk.lineTo(512, 640); dusk.lineTo(0, 640); dusk.fill();
    for (let i = 0; i < 260; i++) { dusk.fillStyle = `rgba(235,242,255,${0.25 + rnd() * 0.6})`; dusk.beginPath(); dusk.arc(rnd() * 512, rnd() * 640, 0.8 + rnd() * 2.4, 0, 7); dusk.fill(); }
    const duskGlass = new THREE.MeshBasicMaterial({ map: texture(dusk), color: new THREE.Color(1.5, 1.5, 1.6) });
    const linen = std(0xe9dfca, { roughness: 0.9, envMapIntensity: 0.1, side: THREE.DoubleSide });
    // In the frame of a wall: x along it, y up from the floor.
    function windowIn(g, x, w, h, sill, lights) {
      add(new THREE.PlaneGeometry(w, h), duskGlass, x, sill + h / 2, 0.004, false, g);
      bx(w + 0.14, 0.07, 0.06, cream, x, sill + h, 0.03, false, g); bx(w + 0.22, 0.045, 0.13, cream, x, sill - 0.045, 0.065, false, g);
      for (const s of [-1, 1]) bx(0.07, h, 0.06, cream, x + s * (w / 2 + 0.035), sill, 0.03, false, g);
      bx(0.032, h, 0.03, cream, x, sill, 0.02, false, g);
      for (const u of [0.36, 0.7]) bx(w, 0.028, 0.03, cream, x, sill + h * u, 0.02, false, g);
      for (const s of [-1, 1]) {
        const drop = sill + h + 0.1, geo = new THREE.PlaneGeometry(0.4, drop, 28, 1), p = geo.attributes.position;
        for (let i = 0; i < p.count; i++) p.setZ(i, Math.sin(p.getX(i) * 58 + s) * 0.02);
        geo.computeVertexNormals();
        add(geo, linen, x + s * (w / 2 + 0.16), 0.03 + drop / 2, 0.1, false, g);
      }
      const rod = add(new THREE.CylinderGeometry(0.012, 0.012, w + 1.0, 12), brass, x, sill + h + 0.16, 0.1, false, g);
      rod.rotation.z = Math.PI / 2;
      if (lights) for (let i = 0; i < 26; i++) {   // a string of lights around the frame
        const u = i / 25 * (2 * h + w), k = 5 + rnd() * 3;
        if (u < h) bulb(g, x - w / 2 - 0.035, sill + u, 0.07, k); else if (u < h + w) bulb(g, x - w / 2 + (u - h), sill + h + 0.035, 0.07, k); else bulb(g, x + w / 2 + 0.035, sill + h - (u - h - w), 0.07, k);
      }
    }
    windowIn(backWall, -1.05, 1.0, 1.45, 0.88, true);
    windowIn(sideR, 0.3, 1.3, 1.45, 0.88, false);

    /* ---- trees ---- */
    const needleSheet = sheet(256, 256);
    needleSheet.fillStyle = '#15301f'; needleSheet.fillRect(0, 0, 256, 256);
    for (let i = 0; i < 3400; i++) {   // the lower rows wrap the tips of a tier and carry the snow
      const x = rnd() * 256, y = rnd() * 256, tip = y / 256;
      needleSheet.strokeStyle = rnd() < 0.3 * tip * tip ? `rgba(228,238,230,${0.3 + rnd() * 0.4})` : `rgba(${40 + tip * 40 | 0},${88 + tip * 50 | 0},${52 + tip * 24 | 0},${0.35 + rnd() * 0.4})`;
      needleSheet.lineWidth = 1 + rnd();
      needleSheet.beginPath(); needleSheet.moveTo(x, y); needleSheet.lineTo(x + (rnd() - 0.5) * 9, y + 6 + rnd() * 12); needleSheet.stroke();
    }
    const tierSheet = sheet(256, 256);   // the same needles; the upper rows wrap the shaded underside of a tier
    tierSheet.drawImage(needleSheet.canvas, 0, 0);
    tierSheet.fillStyle = 'rgba(0,0,0,0.5)'; tierSheet.fillRect(0, 0, 256, 128);
    const needles = (u, v, g = needleSheet) => std(0xffffff, { map: tiled(g, u, v), roughness: 0.92, envMapIntensity: 0.12 });
    const bark = std(0x3a2a1c, { roughness: 0.9 }), redFelt = std(0x8c1c20, { roughness: 0.95, envMapIntensity: 0.1 });
    const starShape = new THREE.Shape();
    for (let i = 0; i < 10; i++) { const a = i * Math.PI / 5, r = i % 2 ? 0.45 : 1; starShape[i ? 'lineTo' : 'moveTo'](Math.sin(a) * r, Math.cos(a) * r); }
    const starGeo = new THREE.ExtrudeGeometry(starShape, { depth: 0.24, bevelEnabled: false });
    starGeo.translate(0, 0, -0.12);
    const baubleGeo = new THREE.SphereGeometry(1, 16, 12), baubleMat = std(0xffffff, { metalness: 0.85, roughness: 0.22, envMapIntensity: 1.4 });
    const baubleTints = [0xb01f2b, 0xd2a03a, 0xe9e1d2, 0x8f1a22, 0xc9902c].map(lin);
    // A fir of stacked tiers standing on y0, hung with baubles and lights.
    function fir(x, z, h, r, seed, nBulbs, nBaubles, y0 = floorY) {
      const g = sub(x, y0, z), q = prng(seed), n = Math.round(4 + h * 2.6), foot = h * 0.14, step = (h - foot) / n, pts = [];
      const girth = (i) => r * Math.pow(1 - i / n, 0.85) + 0.025;
      const lobe = (a, y) => 1 + 0.1 * Math.sin(a * 9 + y * 17 + seed) + 0.06 * Math.sin(a * 23 + y * 31);
      for (let i = 0; i < n; i++) pts.push([girth(i), foot + i * step], [girth(i) * 0.4, foot + (i + 1) * step]);
      pts.push([0.001, h + 0.03]);
      const geo = new THREE.LatheGeometry(pts.map(([a, b]) => new THREE.Vector2(a, b)), 40), p = geo.attributes.position;
      for (let i = 0; i < p.count; i++) { const k = lobe(Math.atan2(p.getZ(i), p.getX(i)), p.getY(i)); p.setX(i, p.getX(i) * k); p.setZ(i, p.getZ(i) * k); }
      geo.computeVertexNormals();
      add(geo, needles(9, n, tierSheet), 0, 0, 0, false, g);
      cy(0.045, 0.055, foot + 0.02, bark, 0, 0, 0, false, g);
      add(starGeo, lit(3.4, 2.4, 0.8), 0, h + h * 0.06, 0, false, g).scale.setScalar(h * 0.045);
      const hung = new THREE.InstancedMesh(baubleGeo, baubleMat, nBaubles), m4 = new THREE.Matrix4(), at = new THREE.Vector3(), size = new THREE.Vector3(), upright = new THREE.Quaternion();
      for (let j = 0; j < nBaubles; j++) {
        const i = Math.floor(Math.pow(q(), 1.5) * (n - 1)), a = q() * Math.PI * 2, y = foot + i * step, s = 0.026 + q() * 0.016;
        const R = girth(i) * lobe(a, y) * 0.96;
        hung.setMatrixAt(j, m4.compose(at.set(Math.cos(a) * R, y - s * 0.7, Math.sin(a) * R), upright, size.setScalar(s)));
        hung.setColorAt(j, baubleTints[Math.floor(q() * baubleTints.length)]);
      }
      hung.frustumCulled = false;
      g.add(hung);
      for (let j = 0; j < nBulbs; j++) {
        const i = Math.floor(Math.pow(q(), 1.4) * n), a = q() * Math.PI * 2, y = foot + i * step, R = girth(i) * lobe(a, y) + 0.012;
        bulb(g, Math.cos(a) * R, y + 0.008 + q() * step * 0.25, Math.sin(a) * R, 5 + q() * 4);
      }
      return g;
    }
    const treeX = cx + 1.6, treeZ = rzF - 0.75;
    cy(0.58, 0.66, 0.012, redFelt, 0, 0, 0, false, fir(treeX, treeZ, 2.1, 0.62, 3, 210, 46));
    const small = fir(cx - 2.2, rzF - 0.42, 1.05, 0.34, 8, 46, 14, floorY + 0.2);
    turned([[0, 0], [0.12, 0], [0.16, 0.24], [0.165, 0.25], [0.15, 0.24], [0, 0.22]], std(0x9a7446, { roughness: 0.8 }), 0, -0.2, 0, false, small);

    /* ---- wrapped gifts ---- */
    const wrap = (base, draw, o) => { const g = sheet(128, 128); g.fillStyle = base; g.fillRect(0, 0, 128, 128); draw(g); return std(0xffffff, Object.assign({ map: texture(g), roughness: 0.55, envMapIntensity: 0.4 }, o)); };
    const dots = (g, colour, n, r) => { g.fillStyle = colour; for (let i = 0; i < n; i++) for (let j = 0; j < n; j++) { g.beginPath(); g.arc((i + 0.25 + (j % 2) * 0.5) * 128 / n, (j + 0.5) * 128 / n, r, 0, 7); g.fill(); } };
    const wraps = [
      wrap('#a81e26', (g) => dots(g, '#f3ead8', 6, 4)),
      wrap('#1f4a33', (g) => { g.fillStyle = '#c9a03c'; for (let i = 0; i < 8; i++) g.fillRect(i * 16 + 6, 0, 4, 128); }),
      wrap('#efe6d2', (g) => dots(g, '#b3232a', 5, 5)),
      wrap('#b9905f', (g) => { g.strokeStyle = 'rgba(255,250,240,0.75)'; g.lineWidth = 2; for (let i = 0; i < 4; i++) for (let j = 0; j < 4; j++) for (let k = 0; k < 3; k++) { const x = (i + 0.5) * 32, y = (j + 0.5) * 32, c = Math.cos(k * Math.PI / 3) * 8, s = Math.sin(k * Math.PI / 3) * 8; g.beginPath(); g.moveTo(x - c, y - s); g.lineTo(x + c, y + s); g.stroke(); } }),
      wrap('#c9a545', (g) => { g.fillStyle = 'rgba(255,244,200,0.25)'; for (let i = 0; i < 16; i++) g.fillRect(0, i * 8, 128, 2); }, { metalness: 0.7, roughness: 0.35, envMapIntensity: 1 }),
      wrap('#f1ece2', (g) => { g.fillStyle = '#b3232a'; for (let i = -8; i < 8; i++) { g.beginPath(); g.moveTo(i * 24, 0); g.lineTo(i * 24 + 9, 0); g.lineTo(i * 24 + 137, 128); g.lineTo(i * 24 + 128, 128); g.fill(); } }),
    ];
    const satin = [0xcaa23c, 0xb01f2b, 0xf2ead8].map((hex, i) => std(hex, { roughness: 0.32, metalness: i ? 0 : 0.7, envMapIntensity: 0.9, side: THREE.DoubleSide }));
    function gift(x, y, z, w, h, d, paper, ribbon, ry = 0, cast = false, parent = group) {
      const g = sub(x, y, z, ry, parent), band = Math.min(w, d) * 0.15, r = satin[ribbon];
      bx(w, h, d, wraps[paper], 0, 0, 0, cast, g);
      bx(band, h + 0.002, d + 0.004, r, 0, 0, 0, false, g); bx(w + 0.004, h + 0.002, band, r, 0, 0, 0, false, g);
      for (const s of [-1, 1]) {
        const loop = add(new THREE.TorusGeometry(band * 0.8, band * 0.2, 8, 18), r, s * band * 0.85, h + band * 0.5, 0, cast, g);
        loop.rotation.set(0, s * 0.35, s * 0.5); loop.scale.set(1.15, 0.72, 1);
      }
      ball(band * 0.34, r, 0, h + band * 0.24, 0, false, g);
      return g;
    }
    for (const [dx, dy, dz, w, h, d, paper, ribbon, ry] of [
      [-0.62, 0, -0.5, 0.36, 0.26, 0.3, 0, 0, 0.3], [-0.6, 0.262, -0.5, 0.2, 0.12, 0.2, 4, 1, 0.7], [-0.16, 0, -0.74, 0.28, 0.18, 0.28, 1, 0, -0.2],
      [0.32, 0, -0.66, 0.44, 0.3, 0.32, 2, 1, 0.5], [-0.92, 0, -0.12, 0.3, 0.42, 0.3, 3, 1, 0.1], [0.74, 0, -0.22, 0.26, 0.2, 0.26, 5, 0, -0.4],
    ]) gift(treeX + dx, floorY + dy, treeZ + dz, w, h, d, paper, ribbon, ry);

    /* ---- the fireplace: a painted surround on a chimney breast, a fire, stockings, a garland ---- */
    const fx = cx - 0.85, hearth = sub(fx, floorY, rzF, Math.PI);
    for (const s of [-1, 1]) bx(0.52, roomH, 0.3, plaster, s * 0.69, 0, 0.15, false, hearth);
    bx(0.86, roomH - 0.72, 0.3, plaster, 0, 0.72, 0.15, false, hearth);
    const brick = sheet(256, 256);
    brick.fillStyle = '#15100d'; brick.fillRect(0, 0, 256, 256);
    for (let r = 0; r < 8; r++) for (let c = -1; c < 4; c++) { const v = 0.75 + rnd() * 0.5; brick.fillStyle = `rgb(${72 * v | 0},${40 * v | 0},${30 * v | 0})`; brick.fillRect(c * 64 + (r % 2) * 32 + 2, r * 32 + 2, 60, 28); }
    const sootFade = brick.createLinearGradient(0, 0, 0, 256);
    sootFade.addColorStop(0, 'rgba(0,0,0,0.85)'); sootFade.addColorStop(1, 'rgba(0,0,0,0.15)');
    brick.fillStyle = sootFade; brick.fillRect(0, 0, 256, 256);
    add(new THREE.BoxGeometry(0.84, 0.7, 0.265), std(0xffffff, { map: texture(brick), roughness: 0.95, envMapIntensity: 0.05, side: THREE.BackSide }), 0, 0.355, 0.1675, false, hearth);
    for (const s of [-1, 1]) { bx(0.2, 1.0, 0.1, cream, s * 0.55, 0, 0.35, false, hearth); bx(0.24, 0.12, 0.13, cream, s * 0.55, 0, 0.355, false, hearth); }
    bx(1.3, 0.26, 0.1, cream, 0, 0.74, 0.35, false, hearth); bx(0.3, 0.14, 0.012, cream, 0, 0.8, 0.4, false, hearth);
    bx(1.44, 0.05, 0.16, cream, 0, 1.0, 0.36, false, hearth); bx(1.6, 0.045, 0.26, cream, 0, 1.05, 0.4, false, hearth);
    bx(1.5, 0.03, 0.46, std(0x3a3531, { roughness: 0.55 }), 0, 0, 0.53, false, hearth);
    const embers = sheet(128, 128);
    embers.fillStyle = '#000'; embers.fillRect(0, 0, 128, 128);
    for (let i = 0; i < 220; i++) {
      const x = rnd() * 128, y = rnd() * 128, r = 2 + rnd() * 7, v = rnd(), blot = embers.createRadialGradient(x, y, 0, x, y, r);
      blot.addColorStop(0, `rgba(255,${100 + v * 120 | 0},${v * 50 | 0},${0.4 + rnd() * 0.5})`); blot.addColorStop(1, 'rgba(255,60,0,0)');
      embers.fillStyle = blot; embers.fillRect(x - r, y - r, 2 * r, 2 * r);
    }
    const emberTex = texture(embers);
    const charred = std(0x1c120c, { roughness: 1, envMapIntensity: 0, emissive: new THREE.Color(2.4, 0.7, 0.12), emissiveMap: emberTex });
    for (const [x, y, z, len, yaw] of [[-0.02, 0.07, 0.13, 0.5, 0.12], [0.03, 0.07, 0.22, 0.5, -0.1], [0, 0.155, 0.17, 0.42, 0.5]]) {
      add(new THREE.CylinderGeometry(0.045, 0.05, len, 14), charred, x, y, z, false, hearth).rotation.set(0, yaw, Math.PI / 2);
    }
    add(new THREE.PlaneGeometry(0.62, 0.26), lit(2.4, 0.65, 0.1, { map: emberTex }), 0, 0.022, 0.17, false, hearth).rotation.x = -Math.PI / 2;
    // Flames: upright sheets in the firebox, each with its own phase.
    const flamePos = [], flameUv = [], flameSeed = [], flameIdx = [];
    [[-0.2, 0.15, 0.24, 0.34], [-0.07, 0.19, 0.3, 0.5], [0.08, 0.14, 0.3, 0.46], [0.2, 0.2, 0.24, 0.36], [0.0, 0.24, 0.36, 0.42], [-0.13, 0.25, 0.2, 0.28], [0.15, 0.26, 0.2, 0.3]].forEach(([x, z, w, h], i) => {
      const yaw = (i % 3 - 1) * 0.5, c = Math.cos(yaw) * w / 2, s = Math.sin(yaw) * w / 2;
      flamePos.push(x - c, 0.05, z + s, x + c, 0.05, z - s, x + c, 0.05 + h, z - s, x - c, 0.05 + h, z + s);
      flameUv.push(0, 0, 1, 0, 1, 1, 0, 1);
      flameSeed.push(i * 0.37, i * 0.37, i * 0.37, i * 0.37);
      flameIdx.push(4 * i, 4 * i + 1, 4 * i + 2, 4 * i, 4 * i + 2, 4 * i + 3);
    });
    const flameGeo = new THREE.BufferGeometry();
    flameGeo.setAttribute('position', new THREE.Float32BufferAttribute(flamePos, 3));
    flameGeo.setAttribute('uv', new THREE.Float32BufferAttribute(flameUv, 2));
    flameGeo.setAttribute('seed', new THREE.Float32BufferAttribute(flameSeed, 1));
    flameGeo.setIndex(flameIdx);
    const flameMat = new THREE.ShaderMaterial({
      blending: THREE.AdditiveBlending, transparent: true, depthWrite: false, side: THREE.DoubleSide,
      uniforms: { uTime: { value: 0 } },
      vertexShader: 'attribute float seed; varying vec2 vUv; varying float vSeed; void main() { vUv = uv; vSeed = seed; gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0); }',
      fragmentShader: `
        uniform float uTime; varying vec2 vUv; varying float vSeed;
        float hash(vec2 p) { return fract(sin(dot(p, vec2(127.1, 311.7))) * 43758.5453); }
        float noise(vec2 p) {
          vec2 i = floor(p), f = fract(p);
          f = f * f * (3.0 - 2.0 * f);
          return mix(mix(hash(i), hash(i + vec2(1.0, 0.0)), f.x), mix(hash(i + vec2(0.0, 1.0)), hash(i + vec2(1.0, 1.0)), f.x), f.y);
        }
        void main() {
          vec2 q = vec2(vUv.x * 3.0 + vSeed * 9.0, vUv.y * 2.6 - uTime * 1.6 - vSeed * 20.0);
          float n = 0.6 * noise(q) + 0.3 * noise(q * 2.1) + 0.1 * noise(q * 4.3);
          float x = abs((vUv.x - 0.5) * 2.0 + (n - 0.5) * 0.9 * vUv.y);
          float width = (1.0 - pow(vUv.y, 0.8)) * 0.75 * (0.7 + 0.6 * n) + 0.001;
          float body = (1.0 - smoothstep(width * 0.35, width, x)) * smoothstep(0.0, 0.1, vUv.y);
          float core = body * (1.0 - smoothstep(0.0, 0.75, vUv.y + (n - 0.5) * 0.4));
          gl_FragColor = vec4(mix(vec3(2.2, 0.4, 0.04), vec3(5.2, 2.7, 0.7), core) * body * (0.55 + 0.45 * n), 1.0);
        }`,
    });
    const fire = new THREE.Mesh(flameGeo, flameMat);
    fire.renderOrder = 5;
    hearth.add(fire);
    const fireLight = new THREE.PointLight(lin(0xff8436), 1.3, 5.5, 1.7);
    fireLight.position.set(fx, floorY + 0.3, rzF - 0.5);
    scene.add(fireLight);

    const wax = std(0xefe3cc, { roughness: 0.45, emissive: new THREE.Color(0.2, 0.09, 0.03) }), wick = std(0x1a1512, { roughness: 1 });
    const flameGlow = lit(7.5, 4.0, 1.2), flamelets = [];
    function candle(parent, x, y, z, r, h, cast) {
      cy(r, r, h, wax, x, y, z, cast, parent);
      cy(0.0012, 0.0012, 0.008, wick, x, y + h, z, false, parent);
      const f = turned([[0, 0], [0.0042, 0.004], [0.0056, 0.011], [0.004, 0.02], [0.0015, 0.028], [0, 0.032]], flameGlow, x, y + h + 0.005, z, false, parent, 12);
      f.scale.setScalar(r > 0.02 ? 1.05 : 0.85);
      flamelets.push(f);
    }
    const berry = std(0xa3161e, { roughness: 0.3, envMapIntensity: 0.8 });
    // The garland lies along the mantel and hangs down at both ends.
    const swag = new THREE.CatmullRomCurve3([[-0.86, 0.76, 0.5], [-0.82, 1.0, 0.5], [-0.7, 1.135, 0.45], [-0.35, 1.14, 0.47], [0, 1.135, 0.44], [0.35, 1.14, 0.47], [0.7, 1.135, 0.45], [0.82, 1.0, 0.5], [0.86, 0.76, 0.5]].map(([x, y, z]) => new THREE.Vector3(x, y, z)));
    add(new THREE.TubeGeometry(swag, 56, 0.045, 8), needles(14, 1), 0, 0, 0, false, hearth);
    for (let i = 0; i < 26; i++) {
      const p = swag.getPoint((i + 0.5) / 26), a = rnd() * Math.PI;
      if (i % 3) bulb(hearth, p.x, p.y + Math.sin(a) * 0.05, p.z + Math.cos(a) * 0.05 + 0.01, 5 + rnd() * 3); else ball(0.013, berry, p.x, p.y + 0.02, p.z + 0.045, false, hearth);
    }
    for (const s of [-1, 1]) {
      turned([[0.04, 0], [0.04, 0.01], [0.012, 0.03], [0.016, 0.08], [0.01, 0.1], [0.022, 0.13], [0.022, 0.14]], brass, s * 0.52, 1.095, 0.33, false, hearth);
      candle(hearth, s * 0.52, 1.235, 0.33, 0.011, 0.16);
    }
    const sock = new THREE.Shape();
    sock.moveTo(-0.055, 0); sock.lineTo(0.055, 0); sock.lineTo(0.055, -0.2);
    sock.quadraticCurveTo(0.06, -0.26, 0.13, -0.275); sock.quadraticCurveTo(0.2, -0.29, 0.195, -0.34); sock.quadraticCurveTo(0.18, -0.385, 0.1, -0.385);
    sock.lineTo(-0.01, -0.385); sock.quadraticCurveTo(-0.07, -0.38, -0.06, -0.3); sock.lineTo(-0.055, 0);
    const sockGeo = new THREE.ExtrudeGeometry(sock, { depth: 0.02, bevelEnabled: true, bevelSize: 0.008, bevelThickness: 0.008, bevelSegments: 2, curveSegments: 8 });
    const fleece = std(0xf1ece2, { roughness: 1, envMapIntensity: 0.1 });
    [[-0.42, 0xa81e26], [0, 0x1f4a33], [0.42, 0xc08a2c]].forEach(([x, hex], i) => {
      add(sockGeo, std(hex, { roughness: 0.95, envMapIntensity: 0.1 }), x, 1.04, 0.548, false, hearth).rotation.z = (i - 1) * 0.06;
      bx(0.14, 0.065, 0.052, fleece, x, 0.975, 0.558, false, hearth);
    });
    // A wreath with a bow, hung flat against a wall or a door.
    function wreath(parent, x, y, z, r) {
      add(new THREE.TorusGeometry(r, r * 0.3, 10, 28), needles(10, 2), x, y, z, false, parent);
      for (const s of [-1, 1]) {
        const loop = add(new THREE.TorusGeometry(r * 0.2, r * 0.06, 8, 16), satin[1], x + s * r * 0.24, y - r * 0.98, z + r * 0.36, false, parent);
        loop.rotation.z = s * 0.45; loop.scale.set(1.25, 0.7, 1);
        bx(r * 0.13, r * 0.5, 0.004, satin[1], x + s * r * 0.12, y - r * 1.52, z + r * 0.36, false, parent).rotation.z = s * 0.3;
      }
      ball(r * 0.09, satin[1], x, y - r, z + r * 0.38, false, parent);
      for (let i = 0; i < 12; i++) { const a = i * Math.PI / 6 + 0.2; if (i % 2) bulb(parent, x + Math.cos(a) * r, y + Math.sin(a) * r, z + r * 0.32, 5 + rnd() * 3); else ball(r * 0.06, berry, x + Math.cos(a) * r * 1.05, y + Math.sin(a) * r * 1.05, z + r * 0.3, false, parent); }
    }
    wreath(hearth, 0, 1.7, 0.31, 0.22);
    for (const [dx, dz, w, h, d, paper, ribbon, ry] of [[1.12, 0.48, 0.34, 0.3, 0.3, 1, 0, 0.15], [1.5, 0.42, 0.24, 0.16, 0.22, 0, 2, -0.3]]) gift(fx + dx, floorY, rzF - dz, w, h, d, paper, ribbon, ry);
    for (let i = 0; i < 6; i++) {   // firewood stacked beside the hearth
      add(new THREE.CylinderGeometry(0.05, 0.05, 0.4, 12), bark, fx - 1.08 - (i % 3) * 0.105 - (i > 2 ? 0.05 : 0), floorY + 0.05 + (i > 2 ? 0.09 : 0), rzF - 0.55, false).rotation.x = Math.PI / 2;
    }

    /* ---- seats, a lamp, doors ---- */
    const velvet = std(0x6a2028, { roughness: 0.9, envMapIntensity: 0.12 }), oatmeal = std(0xb9a587, { roughness: 0.95, envMapIntensity: 0.1 }), moss = std(0x2f4f3a, { roughness: 0.95, envMapIntensity: 0.1 });
    // An upholstered seat w wide between its arms, facing +z in its own frame.
    function seat(x, z, ry, w, fabric, pillows) {
      const g = sub(x, floorY, z, ry);
      for (const sx of [-1, 1]) for (const sz of [-1, 1]) cy(0.025, 0.018, 0.1, walnut, sx * (w / 2 - 0.02), 0, sz * 0.3, false, g);
      soft(w + 0.1, 0.22, 0.78, fabric, 0, 0.1, 0, g);
      soft(w - 0.16, 0.12, 0.62, fabric, 0, 0.3, 0.06, g);
      soft(w + 0.06, 0.6, 0.2, fabric, 0, 0.26, -0.3, g).rotation.x = -0.14;
      for (const sx of [-1, 1]) soft(0.17, 0.36, 0.76, fabric, sx * (w / 2 + 0.01), 0.18, 0, g);
      pillows.forEach(([px, material]) => { const p = soft(0.36, 0.32, 0.11, material, px, 0.4, -0.13, g); p.rotation.set(-0.3, 0, px * 0.25); });
      return g;
    }
    seat(cx - 2.3, rzF - 1.5, 2.2, 0.6, velvet, [[0.02, oatmeal]]);
    seat(rx0 + 0.5, tz + 0.3, Math.PI / 2, 1.7, oatmeal, [[-0.55, redFelt], [0.5, moss]]);
    const lampX = cx - 2.85, lampZ = rzF - 0.8;
    cy(0.17, 0.19, 0.02, walnut, lampX, floorY, lampZ); cy(0.022, 0.03, 0.5, walnut, lampX, floorY + 0.02, lampZ); cy(0.24, 0.24, 0.025, walnut, lampX, floorY + 0.52, lampZ);
    turned([[0.07, 0], [0.07, 0.012], [0.02, 0.03], [0.036, 0.12], [0.02, 0.22], [0.012, 0.3]], brass, lampX, floorY + 0.545, lampZ);
    add(new THREE.CylinderGeometry(0.1, 0.17, 0.2, 28, 1, true), lit(2.5, 1.55, 0.62, { side: THREE.DoubleSide }), lampX, floorY + 0.945, lampZ);
    const lamp = new THREE.PointLight(lin(0xffb46a), 0.7, 3.2, 1.6);
    lamp.position.set(lampX, floorY + 0.98, lampZ);
    scene.add(lamp);
    // A dining chair pulled out from the end of the table.
    const chair = sub(cx - TW / 2 - 0.38, floorY, tz + 0.12, Math.PI / 2 - 0.3);
    bx(0.44, 0.035, 0.42, walnut, 0, 0.425, 0, false, chair);
    soft(0.4, 0.045, 0.38, redFelt, 0, 0.455, 0, chair);
    for (const sx of [-1, 1]) { cy(0.019, 0.014, 0.425, walnut, sx * 0.19, 0, 0.18, false, chair); cy(0.019, 0.016, 0.98, walnut, sx * 0.19, 0, -0.19, false, chair); }
    bx(0.4, 0.09, 0.022, walnut, 0, 0.87, -0.19, false, chair); bx(0.38, 0.045, 0.02, walnut, 0, 0.64, -0.19, false, chair);
    for (const x of [-0.1, 0, 0.1]) cy(0.008, 0.008, 0.19, walnut, x, 0.685, -0.19, false, chair);
    // Double doors on the wall opposite the sofa, a sideboard on the wall behind the viewer.
    const doorMat = std(0xffffff, { map: tiled(dadoSheet, 1, 2.2), roughness: 0.55, envMapIntensity: 0.3 });
    bx(1.56, 2.14, 0.05, cream, -0.9, 0, 0.025, false, sideL);
    for (const s of [-1, 1]) { bx(0.7, 2.04, 0.04, doorMat, -0.9 + s * 0.36, 0.02, 0.05, false, sideL); ball(0.022, brass, -0.9 + s * 0.07, 1.0, 0.1, false, sideL); }
    wreath(sideL, -1.26, 1.5, 0.095, 0.17);
    bx(1.6, 0.8, 0.42, walnut, 0.6, 0, 0.24, false, nearWall);
    for (const [x, w, h, paper, ribbon] of [[0.2, 0.26, 0.2, 2, 1], [0.62, 0.34, 0.14, 5, 0], [1.02, 0.2, 0.26, 1, 0]]) gift(x, 0.8, 0.24, w, h, 0.22, paper, ribbon, 0.2, false, nearWall);
    for (let i = 0; i < 18; i++) bulb(nearWall, -0.15 + i * 0.09, 0.82 + 0.02 * Math.sin(i * 1.7), 0.43, 5 + rnd() * 3);
    const winter = std(0xffffff, { map: duskGlass.map, roughness: 0.6, envMapIntensity: 0.3 });
    for (const [x, w, h] of [[0.25, 0.42, 0.52], [0.98, 0.54, 0.4]]) { bx(w + 0.07, h + 0.07, 0.025, walnut, x, 1.3, 0.0125, false, nearWall); add(new THREE.PlaneGeometry(w, h), winter, x, 1.335 + h / 2, 0.027, false, nearWall); }
    // The lamp over the table, where the key light comes from.
    const pendant = sub(B.cx + 0.35, floorY + roomH, B.cz - 0.55);
    cy(0.004, 0.004, 0.62, wick, 0, -0.62, 0, false, pendant);
    turned([[0.2, -0.8], [0.19, -0.78], [0.05, -0.64], [0.03, -0.62]], std(0xb08a3e, { metalness: 1, roughness: 0.35, envMapIntensity: 1, side: THREE.DoubleSide }), 0, 0, 0, false, pendant);
    add(new THREE.CircleGeometry(0.17, 28), lit(3.2, 2.5, 1.5), 0, -0.775, 0, false, pendant).rotation.x = Math.PI / 2;

    /* ---- on the table, between the mat and the far edge: what wrapping gifts leaves lying about ---- */
    const strip = zFar - 0.17;
    cy(0.05, 0.042, 0.007, brass, cx + 0.78, benchY, strip, true);
    candle(group, cx + 0.78, benchY + 0.007, strip, 0.03, 0.11, true);
    candle(group, cx + 0.69, benchY, strip - 0.075, 0.024, 0.065, true);
    const candleLight = new THREE.PointLight(lin(0xffb163), 0.5, 1.1, 2);
    candleLight.position.set(cx + 0.75, benchY + 0.19, strip - 0.03);
    scene.add(candleLight);
    gift(cx + 0.46, benchY, strip + 0.02, 0.16, 0.085, 0.12, 0, 0, 0.2, true);
    gift(cx + 0.31, benchY, strip - 0.06, 0.075, 0.06, 0.075, 1, 2, -0.4, true);
    // A spool of ribbon with a length pulled off it.
    turned([[0.02, 0], [0.047, 0], [0.047, 0.026], [0.02, 0.026], [0.02, 0]], satin[1], cx + 0.1, benchY, strip + 0.03, true, group, 48);
    cy(0.0205, 0.0205, 0.03, std(0xd9c9a8, { roughness: 0.8, side: THREE.DoubleSide }), cx + 0.1, benchY, strip + 0.03, false, group, true);
    const tail = new THREE.CatmullRomCurve3([[0.054, 0.013, 0.03], [0.02, 0.003, -0.01], [-0.05, 0.0016, -0.05], [-0.1, 0.007, -0.02], [-0.15, 0.0016, -0.065]].map(([x, y, z]) => new THREE.Vector3(cx + x, benchY + y, strip + z)));
    const tailPos = [], tailIdx = [];
    for (let i = 0; i <= 60; i++) {
      const p = tail.getPoint(i / 60), t = tail.getTangent(i / 60), s = _v.set(-t.z, 0, t.x).normalize().multiplyScalar(0.007);
      tailPos.push(p.x + s.x, p.y, p.z + s.z, p.x - s.x, p.y, p.z - s.z);
      if (i < 60) tailIdx.push(2 * i, 2 * i + 1, 2 * i + 2, 2 * i + 1, 2 * i + 3, 2 * i + 2);
    }
    const tailGeo = new THREE.BufferGeometry();
    tailGeo.setAttribute('position', new THREE.Float32BufferAttribute(tailPos, 3));
    tailGeo.setIndex(tailIdx);
    tailGeo.computeVertexNormals();
    add(tailGeo, satin[1], 0, 0, 0, true);
    // Scissors, lying open.
    const snips = sub(cx - 0.27, benchY + 0.0006, strip - 0.03, 0.7);
    const blade = new THREE.Shape();
    blade.moveTo(-0.05, -0.0035); blade.lineTo(0, -0.007); blade.lineTo(0.105, 0); blade.lineTo(0, 0.004); blade.lineTo(-0.05, 0.003);
    const bladeGeo = new THREE.ExtrudeGeometry(blade, { depth: 0.0016, bevelEnabled: false });
    const grip = std(0xa81e26, { roughness: 0.35, envMapIntensity: 0.8 });
    for (const s of [-1, 1]) {
      const half = sub(0, s > 0 ? 0.0017 : 0, 0, s * 0.17, snips);
      const b = add(bladeGeo, steel, 0, 0, 0, true, half);
      b.rotation.x = -Math.PI / 2; b.scale.y = s;
      const loop = add(new THREE.TorusGeometry(0.016, 0.0042, 8, 24), grip, -0.066, 0.004, s * 0.012, true, half);
      loop.rotation.x = Math.PI / 2; loop.scale.set(1.3, 1, 1);
    }
    ball(0.003, steel, 0, 0.0034, 0, false, snips);
    // A roll of wrapping paper, a mug of cocoa on a coaster, a bowl of baubles.
    add(new THREE.CylinderGeometry(0.021, 0.021, 0.42, 24), wraps[1], cx - 0.5, benchY + 0.021, strip + 0.075, true).rotation.set(0, 0.07, Math.PI / 2);
    const mugX = cx - 0.6, mugZ = strip - 0.07;
    cy(0.05, 0.05, 0.004, std(0xa98a64, { roughness: 0.9 }), mugX, benchY, mugZ, true);
    turned([[0, 0], [0.036, 0], [0.04, 0.006], [0.04, 0.085], [0.038, 0.088], [0.036, 0.085], [0.036, 0.012], [0, 0.012]], std(0xa3242b, { roughness: 0.25, envMapIntensity: 0.9 }), mugX, benchY + 0.004, mugZ, true);
    cy(0.0358, 0.0358, 0.002, std(0x3b2014, { roughness: 0.3, envMapIntensity: 0.8 }), mugX, benchY + 0.074, mugZ);
    add(new THREE.TorusGeometry(0.022, 0.006, 10, 20, Math.PI), std(0xa3242b, { roughness: 0.25, envMapIntensity: 0.9 }), mugX - 0.039, benchY + 0.05, mugZ, true).rotation.z = Math.PI / 2;
    const bowlX = cx - 0.86, bowlZ = strip + 0.01;
    turned([[0, 0], [0.04, 0], [0.075, 0.035], [0.078, 0.04], [0.072, 0.037], [0.036, 0.008], [0, 0.008]], walnut, bowlX, benchY, bowlZ, true);
    for (const [dx, dy, dz, hex] of [[-0.028, 0.03, -0.012, 0xb01f2b], [0.024, 0.031, -0.02, 0xd2a03a], [0.002, 0.03, 0.03, 0xe9e1d2], [0.0, 0.058, 0.0, 0xb01f2b]]) {
      ball(0.024, std(hex, { metalness: 0.85, roughness: 0.2, envMapIntensity: 1.4 }), bowlX + dx, benchY + dy, bowlZ + dz, true);
    }
    // Beside the mat: two more rolls on the viewer's left, a plate of gingerbread on the right.
    for (const [dx, paper, yaw] of [[0.8, 5, 0.06], [0.87, 3, -0.03]]) add(new THREE.CylinderGeometry(0.021, 0.021, 0.5, 24), wraps[paper], cx + dx, benchY + 0.021, tz - 0.08, true).rotation.set(Math.PI / 2, 0, yaw);
    cy(0.09, 0.06, 0.012, std(0xefe8da, { roughness: 0.3, envMapIntensity: 0.8 }), cx - 0.8, benchY, tz - 0.1, true);
    const ginger = std(0x8a5528, { roughness: 0.85 });
    for (let i = 0; i < 5; i++) cy(0.024, 0.024, 0.006, ginger, cx - 0.8 + Math.cos(i * 1.257) * 0.042, benchY + 0.012 + (i % 2) * 0.004, tz - 0.1 + Math.sin(i * 1.257) * 0.042, true);

    /* ---- every fairy light in the room, as one set of points ---- */
    const bulbGeo = new THREE.BufferGeometry();
    bulbGeo.setAttribute('position', new THREE.Float32BufferAttribute(bulbAt, 3));
    bulbGeo.setAttribute('tint', new THREE.Float32BufferAttribute(bulbTint, 3));
    bulbGeo.setAttribute('seed', new THREE.Float32BufferAttribute(bulbSeed, 1));
    const bulbMat = new THREE.ShaderMaterial({
      blending: THREE.AdditiveBlending, transparent: true, depthWrite: false,
      uniforms: { uTime: { value: 0 }, uScale: { value: 600 } },
      vertexShader: `
        attribute vec3 tint; attribute float seed; uniform float uTime, uScale; varying vec3 vC;
        void main() {
          vec4 mv = modelViewMatrix * vec4(position, 1.0);
          gl_Position = projectionMatrix * mv;
          gl_PointSize = max(2.0, 0.016 * uScale / -mv.z);
          vC = tint * (0.72 + 0.28 * sin(uTime * (0.5 + seed * 1.4) + seed * 50.0));
        }`,
      fragmentShader: 'varying vec3 vC; void main() { gl_FragColor = vec4(vC * smoothstep(0.5, 0.15, length(gl_PointCoord - 0.5)), 1.0); }',
    });
    const fairy = new THREE.Points(bulbGeo, bulbMat);
    fairy.frustumCulled = false;
    fairy.renderOrder = 5;
    group.add(fairy);

    return {
      outline, x: cx, z: tz, mirror: [0.75, 0.4, '0.8'], matMirror: null, dust: '1.0, 0.86, 0.62', shade: '0.012, 0.005, 0.0',
      frame(t, scale) {
        bulbMat.uniforms.uTime.value = flameMat.uniforms.uTime.value = t;
        bulbMat.uniforms.uScale.value = scale;
        fireLight.intensity = 1.3 * (0.84 + 0.09 * Math.sin(t * 7.3) + 0.05 * Math.sin(t * 17.1 + 1.0) + 0.03 * Math.sin(t * 31.7 + 2.0));
        candleLight.intensity = 0.5 * (0.92 + 0.05 * Math.sin(t * 11.3) + 0.03 * Math.sin(t * 23.9 + 0.7));
        flamelets.forEach((f, i) => {
          f.scale.y = f.scale.x * (1 + 0.08 * Math.sin(t * 9 + i * 2.1) + 0.05 * Math.sin(t * 21 + i));
          f.rotation.z = 0.07 * Math.sin(t * 5 + i * 1.3);
        });
      },
    };
  }

  /* The work surface and its room. B = { cx, cz, w, d, r, t } in metres is the mat, its top face at y = 0.
     A zone is { x, z, label, dashed } with either r, or w, d, yaw, ox. opts.theme picks the look, by default the page's theme.
     Returns the group. Everything in it is backdrop: it is left out of the reflections and of the contact shadows. */
  function bench(renderer, scene, B, zones = [], opts = {}) {
    const xmas = (opts.theme || theme()) === 'xmas';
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

    /* ---- the mat and its print ---- */
    const W = 2400, H = Math.round(W * B.d / B.w), m = W / B.w;   // m: pixels per metre
    // +x is screen-left and +z is away from the viewer, so the print reads the right way round from the camera.
    const X = (x) => ((B.cx - x) / B.w + 0.5) * W;
    const Y = (z) => (0.5 - (z - B.cz) / B.d) * H;
    const a = sheet(W, H);
    const tone = xmas ? '248,238,214' : '226,232,235';
    const ink = (alpha, draw) => { a.strokeStyle = a.fillStyle = `rgba(${tone},${alpha})`; draw(a); };
    (xmas ? feltMat : cuttingMat)({ a, W, H, m, X, Y, B, ink, zones });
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
    const matOutline = plate(B.w, B.d, B.r, B.t, matBevel, opts.surface || std(0xffffff, { map: texture(a), roughness: xmas ? 0.97 : 0.78, envMapIntensity: xmas ? 0.1 : 0.3 }), B.cx, 0, B.cz);

    const benchY = -(B.t + 2 * matBevel) - 0.0003;                 // the surface the mat lies on
    // Optional clear worktop. Keep the same contact-shadow and reflection passes.
    const set = opts.surface ? {
      outline: matOutline, x: B.cx, z: B.cz, dust: '0.94, 0.9, 0.84', shade: '0.009, 0.006, 0.004',
      mirror: [0, 0, '0.0'], matMirror: [0.26, 0.16, '0.86'],
    } : (xmas ? livingRoom : labRoom)({ scene, group, B, benchY, sheet, texture, std, put, bx, cy, flat, plate });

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
          gl_FragColor = vec4(vec3(${set.dust}) * vA * 0.08 * smoothstep(0.5, 0.1, d), 1.0);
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
      fragmentShader: `uniform sampler2D tTight, tWide; uniform float uDark; varying vec2 vS; void main() { float s = texture2D(tTight, vS).r * 0.55 + texture2D(tWide, vS).r * 0.6; gl_FragColor = vec4(${set.shade}, clamp(s, 0.0, 1.0) * uDark); }`,
    })), 0.0004, 2);
    csPlane.position.x = B.cx; csPlane.position.z = B.cz;

    /* The table top and, where it has a sheen, the mat mirror what stands on the mat: hands and props are drawn once more from
       below the plane y = 0 and blurred. Where they cover the surface, they replace what it would otherwise show. */
    const mirrorCam = new THREE.PerspectiveCamera();
    mirrorCam.matrixAutoUpdate = false;
    mirrorCam.layers.set(0);
    const mirrorVP = new THREE.Matrix4();
    const rf = { size: new THREE.Vector2(), w: 0, h: 0, sharp: new THREE.WebGLRenderTarget(2, 2, Object.assign({}, k.opts, { depthBuffer: true })), soft: k.pair(), softer: k.pair() };
    const mirrorMat = ([strength, f0, soft]) => new THREE.ShaderMaterial({
      transparent: true, depthWrite: false, blending: THREE.CustomBlending, blendSrc: THREE.OneFactor, blendDst: THREE.OneMinusSrcAlphaFactor,
      uniforms: { tA: { value: rf.soft.b.texture }, tB: { value: rf.softer.b.texture }, uVP: { value: mirrorVP }, uStrength: { value: strength }, uF0: { value: f0 } },
      vertexShader: 'uniform mat4 uVP; varying vec4 vP; varying vec3 vW; void main() { vec4 wp = modelMatrix * vec4(position, 1.0); vW = wp.xyz; vP = uVP * wp; gl_Position = projectionMatrix * viewMatrix * wp; }',
      fragmentShader: `
        uniform sampler2D tA, tB; uniform float uStrength, uF0; varying vec4 vP; varying vec3 vW;
        void main() {
          vec2 uv = vP.xy / vP.w * 0.5 + 0.5;
          vec4 r = mix(texture2D(tA, uv), texture2D(tB, uv), ${soft});
          float fres = uF0 + (1.0 - uF0) * pow(1.0 - normalize(cameraPosition - vW).y, 5.0);
          gl_FragColor = r * (uStrength * fres);
        }`,
    });
    const benchMirror = flat(new THREE.Mesh(new THREE.ShapeGeometry(set.outline, 6), mirrorMat(set.mirror)), benchY + 0.0004, 1);
    benchMirror.position.x = set.x; benchMirror.position.z = set.z;
    group.add(benchMirror, csPlane);
    if (set.matMirror) {
      const matMirror = flat(new THREE.Mesh(matShape, mirrorMat(set.matMirror)), 0.0006, 3);
      matMirror.position.x = B.cx; matMirror.position.z = B.cz;
      group.add(matMirror);
    }
    group.add(dust);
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
      const now = performance.now() / 1000;
      if (!still) dustMat.uniforms.uTime.value = now;
      renderer.getDrawingBufferSize(rf.size);
      dustMat.uniforms.uScale.value = rf.size.y / (2 * Math.tan(cam.fov * Math.PI / 360));
      if (set.frame) set.frame(still ? 0 : now, dustMat.uniforms.uScale.value);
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
  return { lin, prng, MONO, roundedRect, canvasTexture, decor, theme, setTheme, setup, post, bench };
})();
