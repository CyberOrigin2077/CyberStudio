/* The shared look of the 3D pages: a dark studio with one warm key light and two coloured rims, an HDR
   post chain (bloom on what is brighter than white, filmic tone curve), and the printed cutting mat.
   Needs the global THREE from three.bundle.js. */
const CyberStage = (() => {
  // Hex colours are authored in sRGB; this three.js build expects linear values.
  const lin = (hex) => new THREE.Color(hex).convertSRGBToLinear();
  // Fixed seeds keep generated textures identical on every load.
  const prng = (s) => () => (s = (s * 1664525 + 1013904223) >>> 0) / 4294967296;
  const MONO = 'ui-monospace, "SF Mono", Menlo, Consolas, monospace';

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

  /* Background, reflections from a small light room, and the lights. `target` is the point on the bench the key light aims at. */
  function setup(renderer, scene, target = [0, 0, 0]) {
    renderer.outputEncoding = THREE.sRGBEncoding;
    renderer.shadowMap.enabled = true;
    renderer.shadowMap.type = THREE.PCFSoftShadowMap;
    scene.background = lin(0x04060a);

    const room = new THREE.Scene();
    room.background = new THREE.Color(0.012, 0.016, 0.026);
    const panel = (x, y, z, w, h, r, g, b) => {
      const p = new THREE.Mesh(new THREE.PlaneGeometry(w, h), new THREE.MeshBasicMaterial({ color: new THREE.Color(r, g, b), side: THREE.DoubleSide }));
      p.position.set(x, y, z);
      p.lookAt(0, 0, 0);
      room.add(p);
    };
    panel(0, 5, 0.5, 6, 4, 3.0, 3.1, 3.4);          // overhead softbox
    panel(5, 1.6, 2.5, 1.4, 7, 0.8, 5.4, 8.2);      // cyan strip, behind
    panel(-5, 1.4, 2.0, 1.4, 7, 5.0, 2.0, 8.4);     // violet strip, behind
    panel(-1.5, 1.2, -5, 5, 1.2, 4.0, 3.1, 2.2);    // warm strip, camera side
    panel(3.5, 0.5, -4, 1, 4, 1.4, 1.7, 2.2);
    const pm = new THREE.PMREMGenerator(renderer);
    scene.environment = pm.fromScene(room, 0.03).texture;
    pm.dispose();

    scene.add(new THREE.HemisphereLight(lin(0x8fb4ff), lin(0x0b0d14), 0.22));
    const key = new THREE.SpotLight(lin(0xfff0dc), 1.65, 0, 0.36, 1.0, 0);
    key.position.set(target[0] + 0.47, target[1] + 1.8, target[2] - 0.65);
    key.target.position.set(...target);
    key.castShadow = true;
    key.shadow.mapSize.set(4096, 4096);
    key.shadow.camera.near = 0.6;
    key.shadow.camera.far = 4;
    key.shadow.bias = -0.0003;
    key.shadow.normalBias = 0.003;
    scene.add(key, key.target);
    for (const [hex, intensity, x, y, z] of [[0x5fd0ff, 0.62, 1.5, 0.75, 1.9], [0xae8cff, 0.5, -1.7, 0.7, 1.3], [0xbcd0ff, 0.22, -0.8, 1.2, -1.6]]) {
      const l = new THREE.DirectionalLight(lin(hex), intensity);
      l.position.set(x, y, z);
      scene.add(l);
    }
    return key;
  }

  /* Returns { render(), resize(w, h) } drawing scene and camera through the post chain, or null where float buffers are missing. */
  function post(renderer, scene, cam) {
    if (!renderer.capabilities.isWebGL2 || !renderer.extensions.get('EXT_color_buffer_float')) {
      renderer.toneMapping = THREE.ACESFilmicToneMapping;   // no float buffers: draw straight to the screen
      return null;
    }
    const opts = { type: THREE.HalfFloatType, format: THREE.RGBAFormat, minFilter: THREE.LinearFilter, magFilter: THREE.LinearFilter, depthBuffer: false, stencilBuffer: false };
    const sceneRT = new THREE.WebGLMultisampleRenderTarget(4, 4, Object.assign({}, opts, { depthBuffer: true }));
    sceneRT.samples = 4;
    const bright = new THREE.WebGLRenderTarget(2, 2, opts);
    const mips = [0, 1, 2, 3, 4].map(() => ({ a: new THREE.WebGLRenderTarget(2, 2, opts), b: new THREE.WebGLRenderTarget(2, 2, opts) }));
    const quadCam = new THREE.OrthographicCamera(-1, 1, 1, -1, 0, 1);
    const quadScene = new THREE.Scene();
    const quad = new THREE.Mesh(new THREE.PlaneGeometry(2, 2), null);
    quad.frustumCulled = false;
    quadScene.add(quad);
    const vs = 'varying vec2 vUv; void main() { vUv = uv; gl_Position = vec4(position.xy, 0.0, 1.0); }';
    const shader = (fs, uniforms) => new THREE.ShaderMaterial({ vertexShader: vs, fragmentShader: fs, uniforms, depthTest: false, depthWrite: false });
    const brightMat = shader(`
      uniform sampler2D tex; uniform float threshold; varying vec2 vUv;
      void main() {
        vec3 c = texture2D(tex, vUv).rgb;
        float l = max(c.r, max(c.g, c.b));
        gl_FragColor = vec4(min(c * smoothstep(threshold, threshold + 0.7, l), vec3(16.0)), 1.0);
      }`, { tex: { value: null }, threshold: { value: 1.3 } });
    const blurMat = shader(`
      uniform sampler2D tex; uniform vec2 dir; varying vec2 vUv;
      void main() {
        vec3 c = texture2D(tex, vUv).rgb * 0.2270270270;
        c += (texture2D(tex, vUv + dir * 1.3846153846).rgb + texture2D(tex, vUv - dir * 1.3846153846).rgb) * 0.3162162162;
        c += (texture2D(tex, vUv + dir * 3.2307692308).rgb + texture2D(tex, vUv - dir * 3.2307692308).rgb) * 0.0702702703;
        gl_FragColor = vec4(c, 1.0);
      }`, { tex: { value: null }, dir: { value: new THREE.Vector2() } });
    const finalMat = shader(`
      uniform sampler2D tScene, b0, b1, b2, b3, b4; uniform float bloom, exposure; varying vec2 vUv;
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
        vec3 glow = texture2D(b0, vUv).rgb * 0.9 + texture2D(b1, vUv).rgb + texture2D(b2, vUv).rgb + texture2D(b3, vUv).rgb * 0.9 + texture2D(b4, vUv).rgb * 0.8;
        c += glow * bloom;
        c *= mix(0.55, 1.0, smoothstep(1.45, 0.45, length((vUv - 0.5) * 2.0)));   // vignette
        c = aces(c * exposure / 0.6);
        c = mix(c * 12.92, 1.055 * pow(c, vec3(1.0 / 2.4)) - 0.055, step(0.0031308, c));
        c += (hash(gl_FragCoord.xy) - 0.5) / 255.0 * 2.0;   // dither: dark gradients band in 8 bits
        gl_FragColor = vec4(c, 1.0);
      }`, { tScene: { value: sceneRT.texture }, b0: { value: mips[0].b.texture }, b1: { value: mips[1].b.texture }, b2: { value: mips[2].b.texture }, b3: { value: mips[3].b.texture }, b4: { value: mips[4].b.texture }, bloom: { value: 0.14 }, exposure: { value: 1.05 } });
    const pass = (material, target) => { quad.material = material; renderer.setRenderTarget(target); renderer.render(quadScene, quadCam); };
    return {
      resize(w, h) {
        sceneRT.setSize(w, h);
        bright.setSize(Math.max(2, w >> 1), Math.max(2, h >> 1));
        mips.forEach((m, i) => { const mw = Math.max(2, w >> (i + 1)), mh = Math.max(2, h >> (i + 1)); m.a.setSize(mw, mh); m.b.setSize(mw, mh); });
      },
      render() {
        renderer.setRenderTarget(sceneRT);
        renderer.render(scene, cam);
        brightMat.uniforms.tex.value = sceneRT.texture;
        pass(brightMat, bright);
        let src = bright.texture;
        for (const m of mips) {
          blurMat.uniforms.tex.value = src; blurMat.uniforms.dir.value.set(1 / m.a.width, 0); pass(blurMat, m.a);
          blurMat.uniforms.tex.value = m.a.texture; blurMat.uniforms.dir.value.set(0, 1 / m.a.height); pass(blurMat, m.b);
          src = m.b.texture;
        }
        pass(finalMat, null);
      },
    };
  }

  /* The bench: a finite cutting mat in a dark room, printed with a centimetre grid and one outline per zone.
     B = { cx, cz, w, d, r, t } in metres, top face at y = 0. A zone is { x, z, label, dashed } with either r, or w, d, yaw, ox. */
  function bench(renderer, scene, B, zones = []) {
    const W = 2400, H = Math.round(W * B.d / B.w), m = W / B.w;   // m: pixels per metre
    // +x is screen-left and +z is away from the viewer, so the print reads the right way round from the camera.
    const X = (x) => ((B.cx - x) / B.w + 0.5) * W;
    const Y = (z) => (0.5 - (z - B.cz) / B.d) * H;
    const layer = () => { const c = document.createElement('canvas'); c.width = W; c.height = H; return c.getContext('2d'); };
    const a = layer(), e = layer();   // a: surface colour, e: the part of the print that glows
    const bg = a.createRadialGradient(W / 2, H / 2, 0, W / 2, H / 2, W * 0.62);
    bg.addColorStop(0, '#34444f'); bg.addColorStop(1, '#232f39');
    a.fillStyle = bg; a.fillRect(0, 0, W, H);
    const rnd = prng(7);
    for (let i = 0; i < 9000; i++) {
      a.fillStyle = rnd() < 0.5 ? 'rgba(255,255,255,0.035)' : 'rgba(0,0,0,0.06)';
      a.fillRect(rnd() * W, rnd() * H, 1.5 + rnd() * 2, 1.5 + rnd() * 2);
    }
    e.fillStyle = '#000'; e.fillRect(0, 0, W, H);
    const ink = (alpha, glow, draw) => {
      a.strokeStyle = a.fillStyle = `rgba(160,220,242,${alpha})`; draw(a);
      e.strokeStyle = e.fillStyle = `rgba(255,255,255,${glow})`; draw(e);
    };
    const cm = (v) => Math.round(v * 100);
    const inset = 0.02;
    const x0 = cm(B.cx - B.w / 2 + inset), x1 = cm(B.cx + B.w / 2 - inset);
    const z0 = cm(B.cz - B.d / 2 + inset), z1 = cm(B.cz + B.d / 2 - inset);
    for (const major of [false, true]) {
      ink(major ? 0.2 : 0.075, major ? 0.3 : 0.07, (g) => {
        g.lineWidth = major ? 2.4 : 1.3;
        g.beginPath();
        for (let i = x0; i <= x1; i++) if ((i % 5 === 0) === major) { g.moveTo(X(i / 100), Y(z0 / 100)); g.lineTo(X(i / 100), Y(z1 / 100)); }
        for (let i = z0; i <= z1; i++) if ((i % 5 === 0) === major) { g.moveTo(X(x0 / 100), Y(i / 100)); g.lineTo(X(x1 / 100), Y(i / 100)); }
        g.stroke();
      });
    }
    const first5 = (v) => v + ((5 - (v % 5)) % 5 + 5) % 5;   // first multiple of 5 at or after v
    ink(0.5, 0.7, (g) => {
      g.lineWidth = 3.2;
      g.beginPath(); roundedRect(g, X(x1 / 100), Y(z1 / 100), (x1 - x0) / 100 * m, (z1 - z0) / 100 * m, 0.012 * m); g.stroke();
      // Rulers in centimetres from the far left corner as the viewer sees it.
      g.font = `500 ${Math.round(0.0085 * m)}px ${MONO}`;
      g.textBaseline = 'middle';
      g.textAlign = 'center';
      for (let i = first5(x0 + 1); i < x1; i += 5) g.fillText(String(x1 - i), X(i / 100), Y(z1 / 100) - 0.0095 * m);
      g.textAlign = 'right';
      for (let i = first5(z0 + 1); i < z1; i += 5) g.fillText(String(z1 - i), X(x1 / 100) - 0.004 * m, Y(i / 100));
    });
    for (const z of zones) {
      ink(0.62, 0.85, (g) => {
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
    const texture = (ctx) => { const t = new THREE.CanvasTexture(ctx.canvas); t.encoding = THREE.sRGBEncoding; t.anisotropy = renderer.capabilities.getMaxAnisotropy(); return t; };
    const outline = new THREE.Shape();
    roundedRect(outline, -B.w / 2, -B.d / 2, B.w, B.d, B.r);
    const bevel = 0.002;
    const geo = new THREE.ExtrudeGeometry(outline, { depth: B.t, bevelEnabled: true, bevelSize: bevel, bevelThickness: bevel, bevelSegments: 3, curveSegments: 10 });
    const p = geo.attributes.position, uv = geo.attributes.uv;
    for (let i = 0; i < p.count; i++) uv.setXY(i, p.getX(i) / B.w + 0.5, p.getY(i) / B.d + 0.5);
    const slab = new THREE.Mesh(geo, new THREE.MeshStandardMaterial({ map: texture(a), emissiveMap: texture(e), emissive: lin(0x49d6ff), emissiveIntensity: 0.5, roughness: 0.6, metalness: 0, envMapIntensity: 0.35 }));
    slab.rotation.set(-Math.PI / 2, 0, Math.PI);
    slab.position.set(B.cx, -(B.t + bevel), B.cz);
    slab.castShadow = true;
    slab.receiveShadow = true;
    const floor = new THREE.Mesh(new THREE.PlaneGeometry(14, 14), new THREE.MeshStandardMaterial({ color: lin(0x0c1018), roughness: 0.5, metalness: 0.35, envMapIntensity: 0.32 }));
    floor.rotation.x = -Math.PI / 2;
    floor.position.y = -(B.t + bevel + 0.002);
    floor.receiveShadow = true;
    // A faint 10 cm grid on the floor, lined up with the mat and fading out with distance.
    const lines = canvasTexture(renderer, 1024, 1024, (g, w, h) => {
      g.fillStyle = '#000'; g.fillRect(0, 0, w, h);
      g.strokeStyle = 'rgba(120,190,235,0.8)'; g.lineWidth = 1;
      g.beginPath();
      for (let i = 0; i <= 40; i++) { const q = Math.round(i / 40 * (w - 1)) + 0.5; g.moveTo(q, 0); g.lineTo(q, h); g.moveTo(0, q); g.lineTo(w, q); }
      g.stroke();
      const fade = g.createRadialGradient(w / 2, h / 2, w * 0.1, w / 2, h / 2, w * 0.5);
      fade.addColorStop(0, 'rgba(0,0,0,0)'); fade.addColorStop(1, 'rgba(0,0,0,1)');
      g.fillStyle = fade; g.fillRect(0, 0, w, h);
    });
    const floorGrid = new THREE.Mesh(new THREE.PlaneGeometry(4, 4), new THREE.MeshBasicMaterial({ map: lines, blending: THREE.AdditiveBlending, transparent: true, depthWrite: false, opacity: 0.16 }));
    floorGrid.rotation.x = -Math.PI / 2;
    floorGrid.position.y = floor.position.y + 0.0006;
    const group = new THREE.Group();
    group.add(slab, floor, floorGrid);
    scene.add(group);
    return group;
  }

  return { lin, prng, MONO, roundedRect, canvasTexture, setup, post, bench };
})();
