/* The IK body is a separate kinematic layer on the sealed hand/object replay. */
(() => {
  "use strict";
  const $ = (id) => document.getElementById(id);
  const movie = $("movie"),
    slider = $("scrub"),
    path = "/replay/";
  const palette = getComputedStyle(document.documentElement);
  const green = palette.getPropertyValue("--green").trim(),
    violet = "#c698ff",
    warm = "#ffbe78";
  const handColors = ["--left", "--right"].map((name) => palette.getPropertyValue(name).trim());
  const wristInks = handColors.map((color) => new THREE.Color(color).convertSRGBToLinear());
  const recordedAlpha = 0.65;
  const fmt = (v, digits = 1) => (Number.isFinite(v) ? v.toFixed(digits) : "—");
  const percent = (a, b) => (b ? fmt((100 * a) / b) + "%" : "—");
  const html = (tag, text, cls = "") => {
    const node = document.createElement(tag);
    node.textContent = text;
    node.className = cls;
    return node;
  };
  const notice = (msg) => {
    $("notice").hidden = !msg;
    $("notice").textContent = msg;
  };
  // One readout per digit or palm zone, on the same clock as the replay.
  const side = ["Left", "Right"],
    digits = ["Thumb", "Index", "Middle", "Ring", "Little"];
  const two = (n) => n.toFixed(2);
  const signalText = (n) => (n > 0 && n < 0.001 ? "<.001" : n.toFixed(3));
  const pad = (n) => String(n).padStart(2, "0");
  const forceText = (n) => (!Number.isFinite(n) ? "—" : n > 0 && n < 0.005 ? "<0.01" : two(n));
  const regions = [
    "Upper radial palm",
    "Upper central palm",
    "Upper ulnar palm",
    "Mid ulnar palm",
    "Lower ulnar palm",
    "Lower radial palm",
  ];
  function label(j) {
    return "CH " + pad(j) + " · " + regions[j - 5];
  }
  function describe(j, n, metric) {
    if (!Number.isFinite(n)) return label(j) + " · Region unavailable";
    const text = n > 0 && n < 0.005 ? "<0.01" : n.toFixed(2);
    return (
      label(j) + " · " + text + " N · " + (metric === "net" ? "Net" : "Normal") + " · Estimated zone"
    );
  }
  function contactBuckets(cells, isGlove, k, select) {
    const buttons = Array.from({ length: 11 }, (_, j) => {
      const button = document.createElement("button");
      button.type = "button";
      button.dataset.index = j;
      const label = isGlove || j >= 5 ? "CH " + pad(j) : digits[j];
      button.innerHTML = "<span>" + label + "</span><b></b>";
      button.firstElementChild.dataset.short = isGlove || j >= 5 ? pad(j) : digits[j].slice(0, 3);
      if (j >= 5) button.classList.add("palm-cell");
      button.onclick = () => select(isGlove, k, j);
      cells.append(button);
      return button;
    });
    return (hand, choice, scale, metric) =>
      buttons.forEach((btn, j) => {
        btn.setAttribute("aria-pressed", String(choice?.[0] === k && choice[1] === j));
        if (isGlove) {
          const signal = hand.glove[j];
          if (!Number.isFinite(signal)) {
            btn.style.setProperty("--force", "0%");
            btn.lastElementChild.textContent = "—";
            btn.classList.remove("active");
            btn.title = side[k] + " · CH " + pad(j) + " · No sample";
            btn.setAttribute("aria-label", btn.title);
            return;
          }
          btn.style.setProperty("--force", 100 * (signal / Math.max(1e-9, scale)) + "%");
          btn.lastElementChild.textContent = signalText(signal);
          btn.classList.toggle("active", signal >= 0.001);
          btn.title =
            side[k] +
            " · CH " +
            pad(j) +
            " · " +
            btn.firstElementChild.textContent +
            " (assumed) · " +
            hand.adc[j] +
            " ADC · " +
            signal.toFixed(7) +
            " relative";
        } else {
          const zone = j >= 5;
          const { forceN } = zone ? { forceN: hand.zones[j - 5] } : hand.fingers[j];
          btn.lastElementChild.textContent = forceText(forceN);
          btn.classList.toggle("active", forceN > 0);
          btn.style.setProperty("--force", (Number.isFinite(forceN) ? (100 * forceN) / scale : 0) + "%");
          btn.title =
            side[k] +
            " " +
            (zone
              ? describe(j, forceN, metric)
              : digits[j] +
                " · " +
                forceText(forceN) +
                " N · frame mean " +
                (metric === "net" ? "net" : "normal sum"));
        }
        btn.setAttribute("aria-label", btn.title);
      });
  }

  let revision;
  async function get(file, binary = false) {
    const resp = await fetch(path + file, { cache: "no-store" });
    if (!resp.ok) throw Error("Could not verify replay file " + file);
    const digest = resp.headers.get("X-F501-Index");
    if (file === "index.json") revision = digest;
    if (digest !== revision) throw Error("The replay has changed. Refresh the page to continue.");
    return binary ? resp.arrayBuffer() : resp.json();
  }

  // Draw each rigid visual mesh in its native local coordinates. Only
  // the camera and inspection overlays are controlled by the viewer.
  function shape(g, buffer) {
    if (g.type === "mesh") {
      const def = g.mesh,
        geo = new THREE.BufferGeometry();
      const index = def.indexType === "u16" ? Uint16Array : Uint32Array;
      geo.setAttribute(
        "position",
        new THREE.BufferAttribute(new Float32Array(buffer, def.vertices, def.count * 3), 3),
      );
      geo.setIndex(new THREE.BufferAttribute(new index(buffer, def.indices, def.faces * 3), 1));
      geo.computeVertexNormals();
      return geo;
    }
    const [a, b, c] = g.size;
    if (g.type === "box") return new THREE.BoxGeometry(2 * a, 2 * b, 2 * c);
    if (g.type === "sphere") return new THREE.SphereGeometry(a, 24, 16);
    if (g.type === "cylinder") return new THREE.CylinderGeometry(a, a, 2 * b, 64).rotateX(Math.PI / 2);
    throw Error("Unsupported 3D geometry.");
  }

  // Standard views are picked from a fixed cube. Only the small XYZ triad
  // follows the camera. The axes are in MuJoCo world coordinates.
  function indicateView(name) {
    $("orientation").dataset.angle = name;
    for (const node of $("orientation").querySelectorAll("[data-angle]"))
      node.setAttribute("aria-pressed", String(node.dataset.angle === name));
  }
  function rendererFor(canvas) {
    const renderer = new THREE.WebGLRenderer({ canvas, antialias: true });
    renderer.setPixelRatio(Math.min(devicePixelRatio, 2));
    renderer.outputEncoding = THREE.sRGBEncoding;
    renderer.setClearColor(0x000000);
    const camera = new THREE.OrthographicCamera(-1, 1, 1, -1, 0.001, 100);
    camera.up.set(0, 0, 1);
    const controls = new THREE.OrbitControls(camera, canvas);
    controls.minZoom = 0.2;
    controls.maxZoom = 40;
    let scene,
      paintForces,
      widthM = 0.6,
      heightM = 0.6;
    const axes = Array.from($("axes").children).slice(0, 3);
    const unit = new THREE.Vector3(),
      last = new THREE.Quaternion(0, 0, 0, 0);
    function orient() {
      if (camera.quaternion.equals(last)) return;
      if (Math.abs(camera.quaternion.dot(last)) < 1 - 1e-8) indicateView("");
      last.copy(camera.quaternion);
      axes.forEach((axis, i) => {
        unit.set(0, 0, 0).setComponent(i, 1).transformDirection(camera.matrixWorldInverse);
        const [line, text] = axis.children;
        line.setAttribute("x2", 18 * unit.x);
        line.setAttribute("y2", -18 * unit.y);
        text.setAttribute("x", 24 * unit.x);
        text.setAttribute("y", -24 * unit.y);
        axis.style.visibility = Math.abs(unit.z) > 0.96 ? "hidden" : "visible";
      });
    }
    function paint() {
      if (!scene) return;
      renderer.render(scene, camera);
      orient();
      paintForces(camera);
    }
    function resize() {
      const width = canvas.clientWidth,
        height = canvas.clientHeight;
      if (!width || !height) return;
      renderer.setSize(width, height, false);
      const aspect = width / height;
      camera.top = Math.max(heightM, widthM / aspect) / 2;
      camera.bottom = -camera.top;
      camera.right = camera.top * aspect;
      camera.left = -camera.right;
      camera.updateProjectionMatrix();
      paint();
    }
    controls.addEventListener("change", paint);
    new ResizeObserver(resize).observe(canvas);
    return {
      set(value, forces) {
        paintForces = forces;
        if (scene) {
          scene.traverse((obj) => {
            obj.geometry?.dispose();
            obj.material?.map?.dispose();
            obj.material?.dispose();
            if (obj.isInstancedMesh) obj.dispose?.();
          });
          renderer.renderLists.dispose();
        }
        scene = value;
        const sky = new THREE.HemisphereLight(0xf5fcff, 0xb6ac9b, 0.84);
        sky.position.set(0, 0, 1);
        const light = new THREE.DirectionalLight(0xfff5e4, 0.8);
        light.position.set(0.6, -0.8, 1.6);
        const rim = new THREE.DirectionalLight(0xb3ddff, 0.49);
        rim.position.set(-0.8, 0.6, 1);
        scene.add(sky, light, rim);
      },
      reset(focus, direction, width, height) {
        widthM = width;
        heightM = height;
        camera.zoom = 1;
        controls.target.copy(focus);
        camera.position.copy(focus).add(direction.normalize().multiplyScalar(3));
        camera.lookAt(focus);
        controls.update();
        resize();
      },
      translate(delta) {
        controls.target.add(delta);
        camera.position.add(delta);
      },
      paint,
    };
  }

  // Most WebGL drivers clamp lineWidth to 1 physical pixel. Expand each
  // segment in camera space so zoom and high-DPI screens keep the same width.
  function wristPath(points, ink, simulated) {
    const positions = [],
      axes = [],
      coords = [],
      indices = [];
    let length = 0;
    for (let i = 0; i < points.length; i += 2) {
      const a = points[i],
        b = points[i + 1],
        dir = b.clone().sub(a);
      const start = length,
        n = positions.length / 3;
      if (!dir.lengthSq()) continue;
      length += dir.length();
      dir.normalize();
      for (const p of [a, b])
        for (const side of [-1, 1]) {
          positions.push(p.x, p.y, p.z);
          axes.push(dir.x, dir.y, dir.z);
          coords.push(side, p === a ? start : length);
        }
      indices.push(n, n + 1, n + 2, n + 2, n + 1, n + 3);
    }
    const geometry = new THREE.BufferGeometry();
    geometry.setAttribute("position", new THREE.Float32BufferAttribute(positions, 3));
    geometry.setAttribute("axis", new THREE.Float32BufferAttribute(axes, 3));
    geometry.setAttribute("uv", new THREE.Float32BufferAttribute(coords, 2));
    geometry.setIndex(indices);
    const material = new THREE.ShaderMaterial({
      transparent: !simulated,
      depthWrite: simulated,
      side: THREE.DoubleSide,
      uniforms: {
        ink: { value: ink },
        alpha: { value: simulated ? 1 : recordedAlpha },
        halfWidth: { value: 0 },
      },
      vertexShader: `
        attribute vec3 axis;
        uniform float halfWidth;
        varying float distanceM;
        void main(){
          vec4 p=modelViewMatrix*vec4(position,1.);
          vec2 tangent=(modelViewMatrix*vec4(axis,0.)).xy;
          p.xy+=vec2(-tangent.y,tangent.x)*(halfWidth*uv.x/max(length(tangent),.00001));
          distanceM=uv.y;
          gl_Position=projectionMatrix*p;
        }`,
      fragmentShader: `
        uniform vec3 ink;
        uniform float alpha;
        varying float distanceM;
        void main(){
          if(alpha<1. && mod(distanceM,.027)>.016)discard;
          gl_FragColor=vec4(ink,alpha);
          #include <encodings_fragment>
        }`,
    });
    const path = new THREE.Mesh(geometry, material);
    path.onBeforeRender = (renderer, scene, camera) => {
      const pixel = (camera.top - camera.bottom) / (camera.zoom * renderer.domElement.clientHeight);
      material.uniforms.halfWidth.value = pixel * (simulated ? 0.95 : 0.85);
    };
    return path;
  }

  function sticks(scene, count, edges, radius, tint, overlay, wrists) {
    // A limb takes its distal joint's color, including at the shoulder and hip.
    const colors = Array.isArray(tint) ? tint : null;
    const material = new THREE.MeshBasicMaterial({
      color: colors ? 0xffffff : tint,
      depthTest: !overlay,
      transparent: overlay,
      depthWrite: !overlay,
    });
    const dots = material.clone();
    dots.color.set(0xffffff);
    const points = new THREE.InstancedMesh(new THREE.SphereGeometry(1, 12, 10), dots, count);
    for (let i = 0; i < count; i++) points.setColorAt(i, wrists[i] ?? colors?.[i] ?? material.color);
    const links = new THREE.InstancedMesh(
      new THREE.CylinderGeometry(1, 1, 1, 9),
      material,
      edges.length,
    );
    if (colors) edges.forEach(([, b], i) => links.setColorAt(i, colors[b]));
    const group = new THREE.Group();
    group.add(links, points);
    for (const mesh of [links, points]) {
      mesh.frustumCulled = false;
      mesh.renderOrder = overlay ? 3 : 0;
    }
    scene.add(group);
    const p = new THREE.Object3D(),
      up = new THREE.Vector3(0, 1, 0),
      dir = new THREE.Vector3();
    const v = Array.from({ length: count }, () => new THREE.Vector3());
    return (data, offset, enabled, opacity = 0.85) => {
      group.visible = enabled && Number.isFinite(data[offset]);
      if (!group.visible) return;
      if (overlay) material.opacity = dots.opacity = opacity;
      p.quaternion.identity();
      for (let i = 0; i < count; i++) {
        v[i].fromArray(data, offset + 3 * i);
        if (![v[i].x, v[i].y, v[i].z].every(Number.isFinite)) {
          group.visible = false;
          return;
        }
        p.position.copy(v[i]);
        p.scale.setScalar(!overlay && wrists[i] ? 0.01 : radius);
        p.updateMatrix();
        points.setMatrixAt(i, p.matrix);
      }
      edges.forEach(([a, b], i) => {
        dir.subVectors(v[b], v[a]);
        p.position.lerpVectors(v[a], v[b], 0.5);
        p.scale.set(0.45 * radius, dir.length(), 0.45 * radius);
        p.quaternion.setFromUnitVectors(up, dir.normalize());
        p.updateMatrix();
        links.setMatrixAt(i, p.matrix);
      });
      points.instanceMatrix.needsUpdate = links.instanceMatrix.needsUpdate = true;
    };
  }

  function buildWorld(view, d, bytes, showOriginal = true) {
    const poses = new Float32Array(bytes, d.posesOffset, d.frames * d.bodyCount * 7);
    const optical = showOriginal ? new Float32Array(bytes, d.opticalOffset, d.frames * 126) : null;
    const fused = Number.isInteger(d.fusedOffset)
      ? new Float32Array(bytes, d.fusedOffset, d.frames * 126)
      : null;
    const armData = new Float32Array(bytes, d.armsOffset, d.frames * 18);
    const body = Number.isInteger(d.body22Offset)
      ? new Float32Array(bytes, d.body22Offset, d.frames * 66)
      : null;
    const ik = Number.isInteger(d.ik22Offset)
      ? new Float32Array(bytes, d.ik22Offset, d.frames * 66)
      : null;
    const scene = new THREE.Scene();
    const groups = Array.from({ length: d.bodyCount }, () => new THREE.Group());
    scene.add(...groups);
    const meshes = new Map(),
      hands = new Set(),
      targets = new Set(d.objects.map((o) => o.body));
    for (const g of d.geoms) {
      const isHand = Number.isInteger(g.hand);
      if (isHand) hands.add(g.body);
      const col = new THREE.Color(...g.rgba.slice(0, 3));
      if (g.body === 0) col.setHex(0x586875);
      const material = new THREE.MeshStandardMaterial({
        color: col.convertSRGBToLinear(),
        roughness: 0.77,
        transparent: g.body === 0,
        opacity: g.body === 0 ? 0.5 : 1,
        side: THREE.DoubleSide,
      });
      const id = g.mesh?.vertices;
      if (id !== undefined && !meshes.has(id)) meshes.set(id, shape(g, bytes));
      const obj = new THREE.Mesh(meshes.get(id) || shape(g, bytes), material);
      obj.position.fromArray(g.pos);
      obj.quaternion.fromArray(g.quat).normalize();
      groups[g.body].add(obj);
    }
    const edges = [];
    for (let k = 1; k <= 20; k++) edges.push([k % 4 === 1 ? 0 : k - 1, k]);
    const arms = [0, 1].map((h) =>
      sticks(
        scene,
        3,
        [
          [0, 1],
          [1, 2],
        ],
        0.019,
        wristInks[h],
        false,
        { 2: wristInks[h] },
      ),
    );
    // The fused hand roots are exactly the two wrists of this SMPL-X fit.
    // The pre-fusion optical estimates have their own positions and mask.
    const parents = [0, 0, 0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 9, 9, 12, 13, 14, 16, 17, 18, 19];
    const drawBody =
      body &&
      sticks(
        scene,
        22,
        parents.map((p, j) => [p, j + 1]),
        ik ? 0.013 : 0.019,
        new THREE.Color(green).convertSRGBToLinear(),
        true,
        { 20: wristInks[0], 21: wristInks[1] },
      );
    const layers = [
      { toggle: $("estimate"), data: fused, color: green },
      { toggle: $("ghost"), data: optical, color: violet },
      { toggle: $("robot"), data: poses, color: warm },
    ].filter((layer) => layer.data);
    // SMPL-X joints 0–17 end at the shoulders. The independent arm layer
    // continues from those same positions to the simulated wrists.
    const spine = new THREE.Color(green).convertSRGBToLinear();
    // The first 18 joints alternate center, left and right in SMPL-X order.
    const inks = [spine, ...wristInks],
      ikColors = Array.from({ length: 18 }, (_, j) => inks[j % 3]);
    const drawIK =
      ik &&
      sticks(
        scene,
        18,
        parents.slice(0, 17).map((p, j) => [p, j + 1]),
        0.019,
        ikColors,
        false,
        {},
      );
    // The articulated model includes a rigid forearm shell behind the wrist.
    // Show it in the close view or with the articulated arm switched off.
    const cuffs =
      d.handRootFrame === "Native forearm"
        ? d.skeleton.filter((s) => s.palm !== s.root).map((s) => groups[s.root])
        : [];
    const differences = [
      ["shoulderDiff", 16],
      ["elbowDiff", 18],
      ["wristDiff", 20],
      ["pelvisDiff", 0],
      ["kneeDiff", 4],
      ["ankleDiff", 7],
    ];
    function showBody(i) {
      const wide = anchors === shoulders;
      const modeled = !!ik && $("ikBody").checked;
      const showIK = wide && modeled,
        showArms = $("arms").checked;
      drawIK?.(ik, 66 * i, showIK);
      for (const cuff of cuffs) cuff.visible = $("robot").checked && !(wide && showArms);
      for (let h = 0; h < 2; h++) arms[h](armData, i * 18 + h * 9, showArms);
      $("bodyStats").hidden = !body || !$("estimate").checked || !(modeled || showArms);
      if (!body) return;
      drawBody(body, 66 * i, $("estimate").checked, wide ? (showIK ? 0.42 : 0.85) : 0.22);
      const valid = Number.isFinite(body[66 * i]);
      $("bodyGap").hidden = valid || !($("estimate").checked || showIK);
      if (!valid)
        $("bodyGap").textContent = showIK
          ? "Body estimate missing. IK uses adjacent frames."
          : "Body estimate unavailable";
      if ($("bodyStats").hidden) return;
      differences.forEach(([id, j]) => {
        const field = $(id);
        field.parentElement.hidden = j >= 16 ? !showArms : !modeled;
        if (field.parentElement.hidden) return;
        field.textContent = valid
          ? (j === 0 ? [0] : [0, 1])
              .map((h) => {
                const b = i * 66 + 3 * (j + h);
                const values = ik || armData,
                  a = ik ? b : i * 18 + 9 * h + (3 * (j - 16)) / 2;
                return fmt(
                  100 *
                    Math.hypot(
                      body[b] - values[a],
                      body[b + 1] - values[a + 1],
                      body[b + 2] - values[a + 2],
                    ),
                );
              })
              .join(" / ")
          : "—";
      });
    }
    for (const layer of layers) {
      const simulated = layer.data === poses;
      const color = new THREE.Color(layer.color).convertSRGBToLinear();
      layer.hands = simulated
        ? []
        : [0, 1].map((h) => sticks(scene, 21, edges, 0.004, color, true, { 0: wristInks[h] }));
      layer.trails = new THREE.Group();
      scene.add(layer.trails);
      for (let h = 0; h < 2; h++) {
        const root = d.skeleton[h].root;
        const points = [];
        function read(i) {
          const a = simulated ? 7 * (i * d.bodyCount + root) : i * 126 + h * 63;
          return new THREE.Vector3().fromArray(layer.data, a);
        }
        for (let i = 1; i < d.frames; i++) {
          const a = read(i - 1),
            b = read(i);
          if (Number.isFinite(a.distanceTo(b))) points.push(a, b);
        }
        if (!points.length) continue;
        layer.trails.add(wristPath(points, wristInks[h], simulated));
      }
    }
    // Keep the marker when the IK arm replaces the native forearm mesh.
    const wristDots = d.skeleton.map((_, h) => {
      const marker = ringPoint(wristInks[h], 10);
      scene.add(marker);
      return marker;
    });
    let contacts = [];
    view.set(scene, paintForces);
    // Project object boxes in camera coordinates. A very long motion along
    // one axis need not shrink the whole scene to fit its space diagonal.
    const boxes = new Map();
    for (const id of targets) {
      const box = new THREE.Box3().setFromObject(groups[id]);
      if (box.isEmpty()) box.expandByPoint(new THREE.Vector3());
      const points = [];
      for (const x of [box.min.x, box.max.x])
        for (const y of [box.min.y, box.max.y])
          for (const z of [box.min.z, box.max.z]) points.push(new THREE.Vector3(x, y, z));
      boxes.set(id, points);
    }
    const centers = Array.from({ length: d.frames }, (_, i) => {
      const sum = new THREE.Vector3(),
        p = new THREE.Vector3();
      for (const id of targets) sum.add(p.fromArray(poses, 7 * (i * d.bodyCount + id)));
      return sum.divideScalar(targets.size);
    });
    // Follow the shoulder midpoint in body views, even across an absent
    // observation. This moves only the camera and never fills a body gap.
    const shoulders = Array.from({ length: d.frames }, (_, i) =>
      new THREE.Vector3()
        .fromArray(armData, i * 18)
        .lerp(new THREE.Vector3().fromArray(armData, i * 18 + 9), 0.5),
    );
    let frame = 0,
      anchors = null;
    function draw(i) {
      if (anchors && frame !== i) view.translate(anchors[i].clone().sub(anchors[frame]));
      frame = i;
      groups.forEach((g, b) => {
        const offset = 7 * (i * d.bodyCount + b);
        g.position.fromArray(poses, offset);
        g.quaternion.fromArray(poses, offset + 3).normalize();
        g.visible = !hands.has(b) || $("robot").checked;
      });
      for (const layer of layers) {
        layer.hands.forEach((paint, h) => paint(layer.data, i * 126 + h * 63, layer.toggle.checked));
        // Wrist comparison stays available with the fitted skeleton hidden.
        layer.trails.visible = $("trail").checked && (layer.data === fused || layer.toggle.checked);
      }
      wristDots.forEach((dot, h) => {
        dot.position.copy(groups[d.skeleton[h].root].position);
        dot.visible = $("trail").checked && $("robot").checked;
      });
      showBody(i);
      view.paint();
    }
    function reset(angle = "") {
      const mode = $("views").querySelector('[aria-pressed="true"]').dataset.view;
      const wide = mode === "full" || mode === "upper";
      anchors = wide ? shoulders : mode === "follow" ? centers : null;
      showBody(frame);
      const center = (anchors || centers)[frame].clone();
      const direction = new THREE.Vector3();
      const side = new THREE.Vector3().fromArray(armData, frame * 18 + 9).sub(shoulders[frame]);
      side.z = 0;
      if (side.lengthSq() < 1e-6) side.set(1, 0, 0);
      side.normalize();
      const front = new THREE.Vector3(-side.y, side.x, 0);
      if (angle === "left" || angle === "right")
        direction.copy(side).multiplyScalar(angle === "left" ? -1 : 1);
      else if (angle === "front" || angle === "back")
        direction.copy(front).multiplyScalar(angle === "front" ? 1 : -1);
      else if (angle === "top" || angle === "bottom") {
        // Resolve the polar singularity of Z-up OrbitControls. Keep the
        // person's right on screen right when looking down from above.
        direction.copy(front).multiplyScalar(-0.000002);
        direction.z = angle === "top" ? 1 : -1;
      } else if (angle === "iso") {
        direction.copy(front).sub(side);
        direction.z = 1;
      } else if (wide) {
        direction.copy(front).addScaledVector(side, 0.82);
        direction.z = mode === "full" ? 0.33 : 0.48;
      } else {
        direction.subVectors(shoulders[frame], center);
        direction.z = 0;
        if (direction.lengthSq() < 1e-6) direction.set(0, -1, 0);
        direction.normalize().applyAxisAngle(new THREE.Vector3(0, 0, 1), -0.32);
        direction.z = 0.83;
      }
      direction.normalize();
      const right = new THREE.Vector3(0, 0, 1).cross(direction).normalize();
      const up = direction.clone().cross(right);
      const bounds = new THREE.Box2(),
        screen = new THREE.Vector2();
      const pos = new THREE.Vector3(),
        q = new THREE.Quaternion(),
        v = new THREE.Vector3();
      const include = () => bounds.expandByPoint(screen.set(v.dot(right), v.dot(up)));
      for (let i = 0; i < d.frames; i++) {
        const origin = anchors ? anchors[i] : center;
        if (wide) {
          for (let j = 0; j < 6; j++) {
            v.fromArray(armData, 18 * i + 3 * j).sub(origin);
            include();
          }
          for (const joints of [body, ik]) {
            if (!joints || !Number.isFinite(joints[66 * i])) continue;
            for (let j = 0; j < 22; j++) {
              if (mode === "upper" && j < 12 && j % 3 !== 0) continue;
              v.fromArray(joints, 66 * i + 3 * j).sub(origin);
              include();
            }
          }
          if (fused)
            for (const points of [fused, optical]) {
              if (!points) continue;
              for (let j = 0; j < 42; j++) {
                const a = 126 * i + 3 * j;
                if (!Number.isFinite(points[a])) continue;
                v.fromArray(points, a).sub(origin);
                include();
              }
            }
        }
        for (const [id, corners] of boxes) {
          const a = 7 * (i * d.bodyCount + id);
          pos.fromArray(poses, a).sub(origin);
          q.fromArray(poses, a + 3).normalize();
          for (const p of corners) {
            v.copy(p).applyQuaternion(q).add(pos);
            include();
          }
        }
      }
      const mid = bounds.getCenter(new THREE.Vector2()),
        size = bounds.getSize(new THREE.Vector2());
      center.addScaledVector(right, mid.x).addScaledVector(up, mid.y + 0.018);
      const pad = wide ? Math.max(ik ? 0.26 : 0.18, size.y * 0.15) : anchors ? 0.14 : 0.23;
      view.reset(center, direction, Math.max(0.33, size.x + pad), Math.max(0.3, size.y + pad));
      indicateView(angle);
    }
    function ringPoint(color, size) {
      const ring = document.createElement("canvas");
      ring.width = ring.height = 64;
      const ctx = ring.getContext("2d");
      ctx.beginPath();
      ctx.arc(32, 32, 22, 0, Math.PI * 2);
      ctx.strokeStyle = "#000";
      ctx.lineWidth = 16;
      ctx.stroke();
      ctx.strokeStyle = "#fff";
      ctx.lineWidth = 9;
      ctx.stroke();
      const dot = new THREE.Points(
        new THREE.BufferGeometry().setFromPoints([new THREE.Vector3()]),
        new THREE.PointsMaterial({
          color,
          map: new THREE.CanvasTexture(ring),
          size,
          sizeAttenuation: false,
          depthTest: false,
          depthWrite: false,
          transparent: true,
        }),
      );
      dot.renderOrder = 30;
      return dot;
    }
    // Project after each camera change, even when the clip is paused.
    function paintForces(camera) {
      const canvas = $("pressureDots"),
        w = canvas.clientWidth,
        h = canvas.clientHeight;
      const scale = Math.min(devicePixelRatio, 2);
      if (canvas.width !== Math.round(w * scale) || canvas.height !== Math.round(h * scale)) {
        canvas.width = Math.round(w * scale);
        canvas.height = Math.round(h * scale);
      }
      const ctx = canvas.getContext("2d"),
        p = new THREE.Vector3();
      ctx.setTransform(scale, 0, 0, scale, 0, 0);
      ctx.clearRect(0, 0, w, h);
      const direction = new THREE.Vector3(),
        perN = Math.min(7, w / 64, h / 38);
      let visible = 0,
        vectors = 0;
      // The shaft starts at the marker rim. Project orientation only, so
      // a camera rotation cannot shorten a 5 N force into a smaller load.
      function arrow(x, y, dx, dy, length, color) {
        const tipX = x + length * dx,
          tipY = y + length * dy;
        const head = Math.min(6, length * 0.45),
          wing = head * 0.56;
        ctx.beginPath();
        ctx.moveTo(x, y);
        ctx.lineTo(tipX, tipY);
        ctx.moveTo(tipX - head * dx + wing * dy, tipY - head * dy - wing * dx);
        ctx.lineTo(tipX, tipY);
        ctx.lineTo(tipX - head * dx - wing * dy, tipY - head * dy + wing * dx);
        ctx.lineJoin = "round";
        ctx.lineCap = "butt";
        ctx.lineWidth = 3.6;
        ctx.strokeStyle = "#000c";
        ctx.stroke();
        ctx.lineWidth = 1.9;
        ctx.strokeStyle = color;
        ctx.stroke();
      }
      if ($("robot").checked)
        for (const hit of contacts) {
          p.fromArray(hit.xyz)
            .multiplyScalar(0.001)
            .applyMatrix4(groups[hit.body].matrixWorld)
            .project(camera);
          if (Math.max(Math.abs(p.x), Math.abs(p.y), Math.abs(p.z)) > 1) continue;
          const x = ((p.x + 1) * w) / 2,
            y = ((1 - p.y) * h) / 2,
            color = handColors[hit.hand];
          // V12.1 normal-force scale, in CSS pixels, independent of zoom.
          const radius = Math.max(2.4, Math.min(7, 2 + 1.65 * Math.sqrt(hit.normalN)));
          function circle(r, stroke, fill, width) {
            ctx.beginPath();
            ctx.arc(x, y, r, 0, Math.PI * 2);
            if (fill) {
              ctx.fillStyle = fill;
              ctx.fill();
            }
            ctx.lineWidth = width;
            ctx.strokeStyle = stroke;
            ctx.stroke();
          }
          if (hit.force) {
            const length = Math.hypot(...hit.force) * perN;
            direction.fromArray(hit.force).transformDirection(camera.matrixWorldInverse);
            const projected = Math.hypot(direction.x, direction.y);
            // A vector exactly along the viewing axis has no screen direction.
            if (length > 0 && projected > 1e-6) {
              const dx = direction.x / projected,
                dy = -direction.y / projected;
              arrow(x + dx * (radius + 1), y + dy * (radius + 1), dx, dy, length, color);
              vectors++;
            }
          }
          if (hit.selected) circle(radius + 4, color, null, 1.5);
          circle(radius + 1.15, "#080a09", color, 1.2);
          circle(radius * 0.58, color, "#fff", 0.65);
          visible++;
        }
      if (vectors) {
        const ruler = 5 * perN;
        ctx.font = "11px Arial,sans-serif";
        const text = "5 N · Hand → object";
        const x = w - ruler - ctx.measureText(text).width - 24;
        ctx.fillStyle = "rgba(0,0,0,.82)";
        ctx.fillRect(x - 6, h - 26, w - x + 4, 22);
        arrow(x, h - 15, 1, 0, ruler, "#eee");
        ctx.fillStyle = "#eee";
        ctx.fillText(text, x + ruler + 7, h - 11);
      }
      canvas.dataset.arrows = String(vectors);
      canvas.dataset.points = String(visible);
    }
    return {
      draw,
      reset,
      mark(points) {
        contacts = points;
      },
    };
  }
  let index,
    current,
    showOriginal,
    frame = 0,
    world,
    view,
    signal,
    pixels,
    contacts,
    request = 0,
    callback = null;
  let playing = false,
    generation = 0;
  const picture = $("picture").getContext("2d");
  const overlay = $("projection").getContext("2d");
  function projectHands() {
    overlay.clearRect(0, 0, 960, 600);
    const visible =
      pixels &&
      $("compare").getAttribute("aria-pressed") === "true" &&
      pixels.some((layer) => layer.toggle.checked);
    $("key").hidden = !visible;
    if (!visible) return;
    for (const { toggle, key, color, xy, stride } of pixels) {
      key.hidden = !toggle.checked;
      if (key.hidden) continue;
      for (let i = 0; i < 12; i++) {
        const a = frame * stride + 2 * i;
        const x = xy[a],
          y = xy[a + 1];
        if (!Number.isFinite(x) || !Number.isFinite(y)) continue;
        const wrist = i % 6 === 0;
        const ink = wrist ? handColors[i / 6] : color;
        const r = (wrist ? 7 : 4) + (color === warm ? 3 : 0);
        overlay.beginPath();
        if (color === violet) {
          overlay.moveTo(x, y - r);
          overlay.lineTo(x + r, y);
          overlay.lineTo(x, y + r);
          overlay.lineTo(x - r, y);
          overlay.closePath();
        } else overlay.arc(x, y, r, 0, 2 * Math.PI);
        overlay.strokeStyle = "#000c";
        overlay.lineWidth = color === warm ? 6 : 3;
        overlay.stroke();
        if (color === warm) {
          overlay.lineWidth = 3;
          overlay.strokeStyle = ink;
          overlay.stroke();
        } else {
          overlay.fillStyle = ink;
          overlay.fill();
        }
      }
    }
  }
  const chart = $("chart");
  function graph() {
    if (!signal) return;
    const rect = chart.getBoundingClientRect(),
      w = rect.width,
      h = rect.height;
    const px = Math.min(devicePixelRatio, 2);
    if (chart.width !== Math.round(w * px) || chart.height !== Math.round(h * px)) {
      chart.width = Math.round(w * px);
      chart.height = Math.round(h * px);
    }
    const ctx = chart.getContext("2d");
    ctx.setTransform(px, 0, 0, px, 0, 0);
    ctx.clearRect(0, 0, w, h);
    const x = (i) => 43 + ((w - 52) * i) / (current.frames - 1);
    ctx.font = "12px sans-serif";
    ctx.textBaseline = "middle";
    for (let hand = 0; hand < 2; hand++) {
      const y = (val) => 8 + (h * hand) / 2 + (h / 2 - 16) * (1 - val);
      ctx.fillStyle = handColors[hand];
      ctx.fillText(hand ? "Right" : "Left", 2, y(0.5));
      ctx.lineWidth = 1;
      ctx.strokeStyle = "#353535";
      for (const val of [0, 0.5, 1]) {
        ctx.beginPath();
        ctx.moveTo(x(0), y(val));
        ctx.lineTo(x(current.frames - 1), y(val));
        ctx.stroke();
      }
      for (const ch of [1, 0]) {
        const value = (i) => signal[8 * i + 4 * hand + ch];
        ctx.save();
        ctx.lineWidth = ch ? 1.8 : 2;
        ctx.strokeStyle = handColors[hand];
        ctx.globalAlpha = ch ? 1 : recordedAlpha;
        ctx.setLineDash(ch ? [] : [7, 5]);
        ctx.beginPath();
        let valid = false;
        for (let i = 0; i < current.frames; i++) {
          const v = value(i);
          if (!Number.isFinite(v)) {
            valid = false;
            continue;
          }
          if (!valid) ctx.moveTo(x(i), y(v));
          else ctx.lineTo(x(i), y(v));
          valid = true;
        }
        ctx.stroke();
        if (Number.isFinite(value(frame))) {
          ctx.fillStyle = ctx.strokeStyle;
          ctx.beginPath();
          ctx.arc(x(frame), y(value(frame)), ch ? 3 : 4, 0, Math.PI * 2);
          if (ch) ctx.fill();
          else {
            ctx.setLineDash([]);
            ctx.stroke();
          }
        }
        ctx.restore();
      }
    }
    ctx.strokeStyle = "#f2f2f2";
    ctx.lineWidth = 1;
    ctx.beginPath();
    ctx.moveTo(x(frame), 0);
    ctx.lineTo(x(frame), h);
    ctx.stroke();
  }
  new ResizeObserver(graph).observe(chart);

  function buildContacts(d, bytes) {
    // Per hand: recorded load, normal sum, net force, then 11 sets of
    // relative signal, ADC, sample age, normal force and net force.
    const stride = 3 + 11 * 5,
      size = d.frames * 2 * stride,
      objects = d.objects.length;
    const count = d.frames * objects * 2 * 6 * 4; // normal N + object-local xyz (mm)
    const hasVectors = index.forceVectors === "hand_to_object_world_n_v1";
    const end = d.contactsOffset + count * 4,
      components = d.frames * objects * 2 * 6 * 3;
    if (
      d.contactsOffset !== d.channelsOffset + size * 4 ||
      hasVectors !== Number.isInteger(d.forceVectorsOffset) ||
      (hasVectors && d.forceVectorsOffset !== end) ||
      d.bytes !== end + (hasVectors ? components * 4 : 0)
    )
      throw Error("Contact data is incomplete.");
    const data = new Float32Array(bytes, d.channelsOffset, size);
    const hits = new Float32Array(bytes, d.contactsOffset, count);
    const forces = hasVectors ? new Float32Array(bytes, d.forceVectorsOffset, components) : null;
    if (forces && !forces.every(Number.isFinite)) throw Error("Invalid contact force vectors.");
    const maxGlove = [0, 0],
      maxForce = [0, 0];
    for (let i = 0; i < d.frames * 2; i++)
      for (let j = 0; j < 11; j++) {
        const p = i * stride + 3 + j * 5;
        if (Number.isFinite(data[p])) maxGlove[i % 2] = Math.max(maxGlove[i % 2], data[p]);
        maxForce[0] = Math.max(maxForce[0], data[p + 3]);
        maxForce[1] = Math.max(maxForce[1], data[p + 4]);
      }
    const sides = ["Left", "Right"],
      names = ["Thumb", "Index", "Middle", "Ring", "Little"];
    let channel = [0, 0],
      selected = null;
    function choose(glove, h, j) {
      if (glove) channel = [h, j];
      else selected = selected?.[0] === h && selected[1] === j ? null : [h, j];
      draw(frame);
    }
    function row(slot, h, glove) {
      const group = html("div", "");
      group.dataset.hand = h;
      const head = html("div", "", "contact-side"),
        title = html("strong", sides[h]),
        total = html("output", "");
      const cells = html("div", "", glove ? "contact-cells" : "contact-cells joints");
      title.append(total);
      head.append(title);
      group.append(head, cells);
      slot.append(group);
      const paint = contactBuckets(cells, glove, h, choose);
      return (hand, value, scale, metric) => {
        total.textContent = fmt(value, 2) + (glove ? "" : " N");
        paint(hand, glove ? channel : selected, scale, metric);
      };
    }
    const glove = $("gloveRows"),
      physics = $("physicsRows");
    glove.replaceChildren();
    physics.replaceChildren();
    const rows = sides.map((_, h) => ({
      glove: row(glove, h, true),
      physics: row(physics, h, false),
      hand: { glove: [], adc: [], zones: [], fingers: names.map(() => ({})) },
    }));
    const read = (id, h, name, detail) => {
      const node = $(id);
      node.dataset.hand = h;
      node.firstElementChild.textContent = name ? sides[h] + " · " + name : "";
      node.lastElementChild.textContent = detail;
    };
    $("contacts").hidden = false;
    return (i) => {
      const metric = $("forceMetric").value,
        net = Number(metric === "net"),
        scale = maxForce[net] || 1;
      $("contacts").dataset.frame = i;
      $("forceScale").textContent =
        (net ? "Net incl. friction" : "Normal force") + " · 0–" + fmt(scale, 2) + " N per bar";
      rows.forEach(({ hand, glove, physics }, h) => {
        const base = (i * 2 + h) * stride;
        for (let j = 0; j < 11; j++) {
          const p = base + 3 + j * 5;
          hand.glove[j] = data[p];
          hand.adc[j] = data[p + 1];
          if (j < 5) hand.fingers[j].forceN = data[p + 3 + net];
          else hand.zones[j - 5] = data[p + 3 + net];
        }
        glove(hand, data[base], maxGlove[h], metric);
        physics(hand, data[base + 1 + net], scale, metric);
      });
      const [side, ch] = channel,
        p = (i * 2 + side) * stride + 3 + ch * 5;
      read(
        "gloveRead",
        side,
        "CH " + String(ch).padStart(2, "0"),
        Number.isFinite(data[p])
          ? data[p + 1].toLocaleString("en-US") +
              " ADC · " +
              fmt(data[p], 5) +
              " relative · " +
              fmt(data[p + 2], 2) +
              " ms before exposure"
          : "No sample at this exposure",
      );
      // One force-weighted center per object, hand and digit or whole palm.
      // A net force bar may include friction. The dot always uses normal load.
      const points = [];
      d.objects.forEach(({ body, name }, k) => {
        for (let hand = 0; hand < 2; hand++)
          for (let digit = 0; digit < 6; digit++) {
            const a = (((i * objects + k) * 2 + hand) * 6 + digit) * 4;
            if (!(hits[a] > 0)) continue;
            const match =
              selected &&
              hand === selected[0] &&
              digit === Math.min(selected[1], 5) &&
              data[(i * 2 + hand) * stride + 3 + selected[1] * 5 + 3] > 0;
            const b = (a / 4) * 3;
            points.push({
              body,
              name,
              hand,
              normalN: hits[a],
              xyz: hits.subarray(a + 1, a + 4),
              force: forces?.subarray(b, b + 3),
              selected: match,
            });
          }
      });
      if (selected) {
        const [h, j] = selected,
          base = (i * 2 + h) * stride + 3 + j * 5;
        const name = j < 5 ? names[j] : label(j);
        const detail = points
          .filter((pt) => pt.selected)
          .map((pt) => pt.name + " (" + Array.from(pt.xyz, (v) => fmt(v, 1)).join(", ") + ")")
          .join(" · ");
        read(
          "physicsRead",
          h,
          name,
          fmt(data[base + 3 + net], 3) +
            " N · " +
            (detail
              ? (j >= 5 ? "Whole palm · " : "") + detail + " mm · Object coordinates"
              : "No object contact"),
        );
      } else
        read(
          "physicsRead",
          0,
          "",
          forces
            ? "Dots show normal force. Arrows show the net force on the object, including friction. Select a bar to highlight a contact."
            : "Larger dots show stronger normal forces. Select a bar to highlight a finger or whole palm.",
        );
      world?.mark(points);
    };
  }

  function info(r) {
    document.querySelector("article").setAttribute("aria-label", r.title);
    $("steps").textContent =
      r.frames + " frames · " + r.steps.toLocaleString("en-US") + " physics steps";
    const t = r.tactile;
    $("pressure").textContent =
      "Contacts under load " +
      t.hits +
      " / " +
      t.positive +
      " · Mean absolute error " +
      fmt(t.error / t.covered, 3);
    $("quiet").textContent = r.lowLoad?.frames
      ? "Below 20% glove pressure, MuJoCo detected contact in " +
        r.lowLoad.contacts +
        " of " +
        r.lowLoad.frames +
        " hand samples. Light contact can still occur."
      : "";
    const events = $("events");
    events.replaceChildren();
    for (const e of r.events) {
      const label =
        (e.hand ? "Right" : "Left") + (e.kind === "rise" ? " pressure rise" : " pressure drop");
      const n = Math.abs(e.lag);
      const lag =
        e.lag === null
          ? "unmatched"
          : e.lag === 0
            ? "in sync"
            : n + (n === 1 ? " frame" : " frames") + (e.lag > 0 ? " late" : " early");
      const button = html(
        "button",
        label + " · " + lag,
        e.lag !== null && Math.abs(e.lag) <= 3 ? "green" : "amber",
      );
      button.title = "Go to frame " + (e.frame + 1) + " to compare simulated contact with glove timing";
      button.onclick = () => seek(e.frame);
      events.append(button);
    }
    events.hidden = !events.childElementCount;
    const gate = r.motion && r.common;
    let message = gate
      ? "Hand motion and physics passed."
      : "The combined motion and physics check failed.";
    if (r.retainedUl !== null) {
      message +=
        " With molten glue assumed, the simulation retained " +
        fmt(r.retainedUl, 2) +
        " µL. " +
        (r.withMelt ? "The material model passed." : "The material model failed.") +
        " The recording does not confirm glue transfer.";
    } else {
      message += r.joint
        ? " All applicable mechanism checks passed."
        : " The original mechanism checks failed.";
    }
    if (r.endContact) message += " Hand contact persisted through the last frame.";
    $("status").textContent = message;
    $("status").className = r.joint ? "green" : "amber";
    const data = $("numbers");
    data.replaceChildren();
    for (const [i, v] of r.hands.entries()) {
      const block = html("div", "");
      block.append(
        html("b", (i ? "Right" : "Left") + " hand · Median wrist error " + fmt(v.medianWristMm) + " mm"),
        html(
          "small",
          "Orientation " +
            fmt(v.medianRootDeg) +
            "° · Local fingertip error " +
            fmt(v.medianLocalTipMm) +
            " mm",
        ),
      );
      data.append(block);
    }
    const forces = html("div", "");
    forces.append(
      html("b", "Peak hand force " + fmt(r.peakN, 2) + " N"),
      html("small", "Max penetration " + fmt(Math.max(...Object.values(r.overlapMm)), 2) + " mm"),
    );
    data.append(forces);
    $("rounds").textContent =
      "Planning trials · " + r.forecasts + " total · Trial " + r.selected + " selected";
    $("attempts").replaceChildren();
    const reasons = {
      load: "Load",
      slip: "Object drift",
      collision: "Collision",
      approach: "Approach",
      support: "Support",
      posture: "Posture",
    };
    for (const a of r.attempts) {
      const chosen = a.round === r.selected;
      const tr = html("tr", "", chosen ? "chosen" : "");
      const why = a.placementMm
        ? "Max placement error " + a.placementMm.map((n) => fmt(n)).join(" → ") + " mm"
        : a.timingFrom
          ? "Adjust contact timing"
          : a.holdFrom
            ? "Close fingertip gap"
            : a.pressureFrom
              ? "Adjust grip force"
              : a.withdrawalFrom
                ? "Avoid a second contact on withdrawal"
                : a.maintainFrom
                  ? "Maintain grip while airborne"
                  : a.reachFrom
                    ? "Correct wrist orientation and balance the load"
                    : a.steady
                      ? "Maintain support"
                      : a.pressM
                        ? "Compensate for clearance"
                        : reasons[a.reason] || "—";
      let load = a.forecastInteraction ? "Pass" : "Fail";
      if (a.passiveContacts?.length) load = "Contact with an upper layer";
      else if (a.unsupportedFrames?.length)
        load =
          a.unsupportedFrames.length +
          " unsupported " +
          (a.unsupportedFrames.length === 1 ? "frame" : "frames") +
          " · Sag " +
          Object.values(a.sagM || {})
            .map((g) => fmt(g * 1000, 2))
            .join(" / ") +
          " mm";
      for (const value of [
        (chosen ? "✓ " : "") + a.round,
        a.forecastMotion ? "Pass" : "Fail",
        a.forecastPhysics ? "Pass" : "Fail",
        load,
        a.positionRMSE.map((v) => fmt(v)).join(" / ") + " mm",
        percent(a.missed, 1),
        why,
      ])
        tr.append(html("td", value));
      $("attempts").append(tr);
    }
  }

  function draw(i) {
    if (!current) return;
    frame = Math.max(0, Math.min(current.frames - 1, Math.round(i)));
    slider.value = frame;
    $("frame").textContent = "Frame " + (frame + 1) + " / " + current.frames;
    $("exposure").textContent =
      "Left camera · " + fmt(frame * index.dt, 2) + " / " + fmt(current.frames * index.dt, 2) + " s";
    $("exposure").title = "Source time " + fmt((current.first + frame) * index.dt, 2) + " s";
    contacts?.(frame);
    world?.draw(frame);
    projectHands();
    graph();
  }
  function pauseDecoder(keepPlaying = false) {
    generation++;
    playing = keepPlaying;
    movie.pause();
    if (callback !== null) {
      if (movie.cancelVideoFrameCallback) movie.cancelVideoFrameCallback(callback);
      else cancelAnimationFrame(callback);
      callback = null;
    }
    $("play").textContent = playing ? "Pause" : "Play";
  }
  // The video contains the entire recording. Seek inside the chosen source
  // frame and use clip-local indices for the timeline and every display layer.
  const videoTime = (i) => (current.first + i + 0.25) * index.dt;
  function seek(i, auto = false) {
    if (!current) return;
    pauseDecoder(auto);
    draw(i);
    movie.currentTime = videoTime(frame);
  }
  // The decoder can advance beyond this clip while the GPU is busy. Keep
  // the last paired image on screen until another in-range frame is ready.
  function present(i) {
    picture.drawImage(movie, 0, 0);
    if (i !== frame) draw(i);
  }
  const movieFrame = () => Math.floor(movie.currentTime / index.dt) - current.first;
  function landed() {
    if (!current || movie.seeking || movie.readyState < 2 || !movie.paused) return;
    const i = movieFrame();
    if (i < 0 || i >= current.frames) return;
    present(i);
    play();
  }
  movie.addEventListener("seeked", landed);
  movie.addEventListener("loadeddata", landed);
  function schedule(token) {
    const step = (time, metadata) => {
      if (token !== generation || !playing) return;
      callback = null;
      const clock = movieFrame();
      const i = metadata ? Math.round(metadata.mediaTime / index.dt) - current.first : clock;
      if (!movie.seeking && movie.readyState >= 2) {
        if (i >= 0 && i < current.frames && clock >= 0 && clock < current.frames && i !== frame)
          present(i);
        if (i >= current.frames - 1 || clock >= current.frames) {
          pauseDecoder(true);
          movie.currentTime = videoTime(0);
          return;
        }
      }
      schedule(token);
    };
    callback = movie.requestVideoFrameCallback
      ? movie.requestVideoFrameCallback(step)
      : requestAnimationFrame(step);
  }
  async function play() {
    if (!playing || !world || document.hidden || !movie.paused || movie.seeking || movie.readyState < 2)
      return;
    const token = ++generation;
    movie.muted = true;
    movie.playbackRate = Number($("speed").value);
    try {
      await movie.play();
      if (token === generation && playing) schedule(token);
    } catch (e) {
      if (token !== generation) return;
      pauseDecoder();
      if (e.name !== "NotAllowedError")
        notice("Source video unavailable. You can still step through the simulation.");
    }
  }
  function toggle() {
    if (!current) return;
    if (playing) return seek(frame);
    if (frame >= current.frames - 1) return seek(0, true);
    playing = true;
    $("play").textContent = "Pause";
    play();
  }
  function visibility() {
    if (!playing) return;
    if (document.hidden) {
      pauseDecoder(true);
      movie.currentTime = videoTime(frame);
    } else landed();
  }

  async function select(key, push = true) {
    const token = ++request;
    current = index.entries.find((r) => r.track === key) || index.entries[0];
    const entry = current;
    if (push) history.pushState(null, "", "?run=" + encodeURIComponent(entry.track));
    $("mobile").value = entry.track;
    for (const node of $("list").children) {
      if (node.dataset.key === entry.track) node.setAttribute("aria-current", "true");
      else node.removeAttribute("aria-current");
    }
    slider.max = entry.frames - 1;
    world = null;
    signal = null;
    pixels = null;
    contacts = null;
    $("contacts").hidden = true;
    $("compare").hidden = true;
    $("bodyStats").hidden = true;
    $("bodyGap").hidden = true;
    info(entry);
    picture.clearRect(0, 0, 960, 600);
    seek(0, true);
    notice("Loading geometry and motion…");
    try {
      const [desc, bytes] = await Promise.all([
        get(entry.track + ".json"),
        get(entry.track + ".bin", true),
      ]);
      if (token !== request) return;
      if (
        desc.schema !== "f501_observed_scene_v1" ||
        desc.track !== entry.track ||
        desc.first !== entry.first ||
        desc.frames !== entry.frames ||
        desc.dt !== index.dt ||
        bytes.byteLength !== desc.bytes ||
        Number.isInteger(desc.body22Offset) !== Number.isInteger(entry.bodyFrames) ||
        Number.isInteger(desc.ik22Offset) !== Number.isInteger(entry.ikFrames)
      )
        throw Error("The scene and replay timelines do not match.");
      const paired = !!index.fusionSha256,
        n = entry.frames;
      if (showOriginal !== Number.isInteger(desc.opticalOffset))
        throw Error("The hand layers differ from the selected motion reference.");
      if (
        Number.isInteger(desc.ik22Offset) &&
        (entry.ikFrames !== n ||
          desc.ik22Offset !== desc.body22Offset + n * 66 * 4 ||
          (paired ? desc.fusedOffset : desc.channelsOffset ?? desc.bytes) !== desc.ik22Offset + n * 66 * 4)
      )
        throw Error("The IK body and capture timelines do not match.");
      const hasContacts = index.contacts === "glove_and_contact_forces_v1";
      if (
        hasContacts !== Number.isInteger(desc.channelsOffset) ||
        hasContacts !== Number.isInteger(desc.contactsOffset)
      )
        throw Error("Contact data does not match this replay.");
      if (
        paired !== Number.isInteger(desc.fusedOffset) ||
        paired !== Number.isInteger(desc.fusedPixelsOffset) ||
        (paired &&
          (!Number.isInteger(desc.ik22Offset) ||
            !Number.isInteger(desc.leftPixelsOffset) ||
            desc.fusedPixelsOffset !== desc.fusedOffset + n * 126 * 4 ||
            (hasContacts ? desc.channelsOffset : desc.bytes) !== desc.fusedPixelsOffset + n * 24 * 4))
      )
        throw Error("Fitted hand data is incomplete.");
      if (hasContacts) contacts = buildContacts(desc, bytes);
      signal = new Float32Array(bytes, desc.pressureOffset, entry.frames * 8);
      if (Number.isInteger(desc.leftPixelsOffset)) {
        const original = new Float32Array(bytes, desc.leftPixelsOffset, n * 48);
        pixels = [
          { toggle: $("robot"), key: $("simKey"), color: warm, xy: original.subarray(24), stride: 48 },
        ];
        if (showOriginal)
          pixels.unshift({
            toggle: $("ghost"),
            key: $("opticalKey"),
            color: violet,
            xy: original,
            stride: 48,
          });
        if (paired)
          pixels.unshift({
            toggle: $("estimate"),
            key: $("fusionKey"),
            color: green,
            xy: new Float32Array(bytes, desc.fusedPixelsOffset, n * 24),
            stride: 24,
          });
        $("compare").hidden = false;
      }
      graph();
      if (!window.THREE?.OrbitControls) throw Error("Could not load the 3D controls.");
      if (!view) view = rendererFor($("world"));
      world = buildWorld(view, desc, bytes, showOriginal);
      draw(frame);
      world.reset();
      notice("");
      // The clip may be decoded before its seeked event has been dispatched.
      landed();
    } catch (e) {
      if (token === request) notice("3D replay unavailable. " + e.message);
    }
  }
  async function start() {
    index = await get("index.json");
    if (index.schema !== "f501_observed_review_v1" || index.counts.n !== index.entries.length)
      throw Error("Could not verify the clip list.");
    if (index.version) document.title = "F501 · " + index.version + " · Motion and physics replay";
    if (index.handModel?.name !== "Apollo CyberHand" || index.handModel.motorsPerHand !== 23 ||
        index.handModel.fingerContacts !== true)
      throw Error("Expected an Apollo CyberHand replay.");
    const counts = index.counts;
    $("count").textContent = counts.n + " clips";
    $("both").textContent = counts.handAndCommon + " / " + counts.n;
    $("strict").textContent = counts.joint + " / " + counts.n;
    $("melt").textContent = counts.jointWithMoltenAdhesive + " / " + counts.n;
    $("coverage").textContent =
      counts.contacts.toLocaleString("en-US") + " / " + counts.positive.toLocaleString("en-US");
    if (index.entries.every((r) => r.lowLoad)) {
      const sum = (k) => index.entries.reduce((a, r) => a + r.lowLoad[k], 0).toLocaleString("en-US");
      $("weak").textContent = "Low load " + sum("contacts") + " / " + sum("frames");
    }
    $("note").textContent =
      "Across all clips, simulated contact matched " +
      counts.contacts.toLocaleString("en-US") +
      " of " +
      counts.positive.toLocaleString("en-US") +
      " loaded glove samples. " +
      counts.events.withinThreeFrames +
      " of " +
      counts.events.source +
      " pressure changes matched within three frames. MuJoCo reports force in newtons. The gloves measure relative pressure.";
    $("seal").textContent =
      "Independent replay covered " +
      counts.steps.toLocaleString("en-US") +
      " physics steps. " +
      "Glue volume assumes molten adhesive. Temperature and flow were not measured. " +
      "Passing physics checks alone does not establish task completion. Run " +
      index.receipt.slice(0, 12);
    if (index.repeat) $("seal").textContent += " · Cold repeat " + index.repeat.slice(0, 12);
    for (const entry of index.entries) {
      const button = html("button", "");
      const num = entry.track.slice(0, 2);
      const mark = entry.joint ? "✓" : entry.withMelt ? "◇" : "×";
      button.dataset.key = entry.track;
      button.append(
        html("span", num, "num"),
        html("span", entry.title, "item"),
        html("span", mark, "mark " + (entry.joint ? "green" : "amber")),
      );
      button.title = entry.joint
        ? "Hand motion and applicable physics checks passed"
        : entry.withMelt
          ? "Pass requires molten glue"
          : "Some checks failed";
      button.onclick = () => select(entry.track);
      $("list").append(button);
      $("mobile").add(new Option(num + " · " + entry.title + "  " + mark, entry.track));
    }
    const hasBody = index.entries.every((r) => Number.isInteger(r.bodyFrames));
    $("bodyToggle").hidden = !hasBody;
    const paired = !!index.fusionSha256;
    // Older F501 reviews always used pre-fusion stereo hands. A display
    // fit alone says nothing about which hands drove motion and evaluation.
    const reference = index.motionReference ?? "optical";
    if (!["optical", "fused"].includes(reference) || (reference === "fused" && !paired))
      throw Error("The hand motion reference is inconsistent with the replay.");
    showOriginal = reference === "optical";
    $("opticalToggle").hidden = $("opticalKey").hidden = !showOriginal;
    $("ghost").disabled = !showOriginal;
    $("ghost").checked = !paired;
    $("fusionNote").hidden = !paired;
    if (reference === "fused") {
      $("fusionNote").textContent =
        "The green body and hands come from the same capture-side SMPL-X fit. " +
        "The hands guide planning and motion checks. The shoulders and elbows guide arm IK.";
    }
    $("fusionKey").hidden = !paired;
    if (paired) {
      $("bodyLabel").textContent = "Original body & hands";
      $("bodyToggle").title = showOriginal
        ? "Body and hands fitted together in SMPL-X. Both use the same wrist positions."
        : "The same SMPL-X body and hands used for planning and motion checks.";
      $("diffLabel").textContent = "IK vs. fitted body · L / R (cm)";
    }
    const hasIK = hasBody && index.entries.every((r) => r.ikFrames === r.frames);
    $("ikToggle").hidden = $("ikNote").hidden = !hasIK;
    if (hasIK) $("navHint").textContent = "IK skeleton · MuJoCo hands and objects";
    const modes = [...$("views").querySelectorAll("button")];
    const picker = $("orientation"),
      cube = $("viewCube");
    const expand = (open) => cube.setAttribute("aria-expanded", String(open));
    picker.onpointerenter = (e) => {
      if (e.pointerType === "mouse") expand(true);
    };
    picker.onpointerleave = (e) => {
      if (e.pointerType === "mouse" && !picker.querySelector(":focus-visible")) expand(false);
    };
    picker.onfocusout = (e) => {
      if (!picker.contains(e.relatedTarget)) expand(false);
    };
    picker.onclick = (e) => {
      const face = e.target.closest("path[data-angle],button[data-angle]");
      if (!face) {
        expand(cube.getAttribute("aria-expanded") !== "true");
        return;
      }
      const angle = face.dataset.angle,
        opposite = { front: "back", top: "bottom", left: "right" };
      world?.reset((e.altKey && opposite[angle]) || angle);
      if (!e.detail) cube.focus();
      expand(false);
    };
    picker.onkeydown = (e) => {
      if (e.key === "Escape") {
        cube.focus();
        expand(false);
      }
    };
    function setView(mode, angle = picker.dataset.angle) {
      for (const button of modes)
        button.setAttribute("aria-pressed", String(mode === button.dataset.view));
      world?.reset(angle);
    }
    for (const button of modes) {
      const mode = button.dataset.view;
      button.hidden = !hasBody && (mode === "full" || mode === "upper");
      button.onclick = () => setView(mode);
    }
    if (!hasBody) setView("hand");
    $("mobile").onchange = (e) => select(e.target.value);
    const restore = () => select(new URLSearchParams(location.search).get("run"), false);
    window.onpopstate = restore;
    $("play").onclick = toggle;
    $("prev").onclick = () => seek(frame - 1);
    $("next").onclick = () => seek(frame + 1);
    $("focus").onclick = () => {
      seek(current.focus);
      world?.reset(picker.dataset.angle);
    };
    $("compare").onclick = () => {
      const btn = $("compare");
      btn.setAttribute("aria-pressed", String(btn.getAttribute("aria-pressed") !== "true"));
      projectHands();
    };
    $("home").onclick = () => {
      if ($("follow").getAttribute("aria-pressed") === "true") setView("hand", "");
      else world?.reset();
    };
    $("speed").onchange = (e) => {
      movie.playbackRate = Number(e.target.value);
    };
    $("forceMetric").onchange = () => draw(frame);
    slider.oninput = () => seek(Number(slider.value));
    for (const id of ["estimate", "ikBody", "ghost", "robot", "arms", "trail"])
      $(id).onchange = () => draw(frame);
    const scrub = (e) =>
      seek(
        ((e.clientX - chart.getBoundingClientRect().left - 43) / (chart.clientWidth - 52)) *
          (current.frames - 1),
      );
    chart.onpointerdown = (e) => {
      chart.setPointerCapture(e.pointerId);
      scrub(e);
    };
    chart.onpointermove = (e) => {
      if (chart.hasPointerCapture(e.pointerId)) scrub(e);
    };
    document.addEventListener("visibilitychange", visibility);
    window.addEventListener("keydown", (e) => {
      if (e.altKey || e.ctrlKey || e.metaKey || e.target.matches("input,select,button,a,summary"))
        return;
      if (e.code === "Space") {
        e.preventDefault();
        toggle();
      }
      if (e.key === "ArrowRight" || e.key === "ArrowLeft") {
        e.preventDefault();
        seek(frame + (e.key === "ArrowRight" ? 1 : -1));
      }
    });
    await restore();
  }
  start().catch((e) => notice(e.message));
})();
