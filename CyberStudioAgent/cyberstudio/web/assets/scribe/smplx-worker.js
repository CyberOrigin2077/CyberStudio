/* Draws the recorded SMPL-X body surface of the F501 recording off the main thread.
   The file stores the surface as 100 spatial modes, so no body model or rig is needed here. */

self.onmessage = async ({ data: frames }) => {
  try {
    const paint = await loadSurface(frames);
    self.onmessage = ({ data }) => {
      const start = performance.now();
      const image = paint(data);
      self.postMessage({ image, frame: data.frame, cost: performance.now() - start }, [image.data.buffer]);
    };
    self.postMessage(null);
  } catch (error) {
    console.error(error);
    self.postMessage(false);
  }
};

async function loadSurface(frames) {
  const response = await fetch('/assets/scribe/f501-smplx.bin');
  if (!response.ok || !response.body) throw new Error('Missing SMPL-X recording');
  const stream = response.body.pipeThrough(new DecompressionStream('gzip'));
  const data = await new Response(stream).arrayBuffer();
  const [count, vertices, triangles, modes] = new Uint32Array(data, 0, 4);
  if (count !== frames || vertices !== 10475 || triangles !== 20908 || modes !== 100) throw new Error('Invalid SMPL-X recording');
  const scales = new Float32Array(data, 16, modes);
  const basis = new Int16Array(data, scales.byteOffset + scales.byteLength, vertices * modes);
  const motion = new Int16Array(data, basis.byteOffset + basis.byteLength, frames * 3 * modes);
  const view = new Int16Array(data, motion.byteOffset + motion.byteLength, frames * 5);
  const faces = new Uint16Array(data, view.byteOffset + view.byteLength, triangles * 3);
  // Undo the temporal delta coding once so any seek is O(1).
  const stride = 3 * modes;
  for (let i = stride; i < motion.length; i++) motion[i] += motion[i - stride];
  const weights = new Float32Array(basis.length);
  for (let i = 0; i < modes; i++) {
    for (let j = 0; j < vertices; j++) weights[j * modes + i] = basis[i * vertices + j] * scales[i];
  }

  const point = new Float32Array(vertices * 3);
  const normal = new Float32Array(point.length);
  const screen = new Float32Array(point.length);
  const rgb = new Float32Array(point.length);
  let depth, last = -1;

  function deform(frame) {
    const start = frame * stride;
    let offset = 0;
    for (let j = 0; j < point.length; j += 3) {
      let x = 0, y = 0, z = 0;
      for (let k = start; k < start + modes; k++) {
        const weight = weights[offset++];
        x += motion[k] * weight;
        y += motion[k + modes] * weight;
        z += motion[k + modes * 2] * weight;
      }
      point[j] = x; point[j + 1] = y; point[j + 2] = z;
    }
    normal.fill(0);
    for (let i = 0; i < faces.length; i += 3) {
      const a = faces[i] * 3, b = faces[i + 1] * 3, c = faces[i + 2] * 3;
      const ux = point[b] - point[a], uy = point[b + 1] - point[a + 1], uz = point[b + 2] - point[a + 2];
      const vx = point[c] - point[a], vy = point[c + 1] - point[a + 1], vz = point[c + 2] - point[a + 2];
      const x = uy * vz - uz * vy, y = uz * vx - ux * vz, z = ux * vy - uy * vx;
      for (let k = i; k < i + 3; k++) {
        const j = faces[k] * 3;
        normal[j] += x; normal[j + 1] += y; normal[j + 2] += z;
      }
    }
    for (let j = 0; j < normal.length; j += 3) {
      const length = Math.sqrt(normal[j] ** 2 + normal[j + 1] ** 2 + normal[j + 2] ** 2) || 1;
      normal[j] /= length; normal[j + 1] /= length; normal[j + 2] /= length;
    }
    last = frame;
  }

  return ({ frame, yaw, width, height }) => {
    if (frame !== last) deform(frame);
    const image = new ImageData(width, height);
    if (!depth || depth.length !== width * height) depth = new Float32Array(width * height);
    // Smooth, orbit-wide bounds in 0.1 mm units. World Y stays vertical.
    const f = frame * 5;
    const cx = view[f] / 10000, cy = view[f + 1] / 10000, cz = view[f + 2] / 10000;
    const size = .46 * Math.min(width / view[f + 3], height / view[f + 4]) * 10000;
    const cos = Math.cos(yaw), sin = Math.sin(yaw);
    for (let j = 0; j < point.length; j += 3) {
      const x = point[j] - cx, z = point[j + 2] - cz;
      screen[j] = width / 2 + size * (x * cos + z * sin);
      screen[j + 1] = height / 2 - size * (point[j + 1] - cy);
      screen[j + 2] = z * cos - x * sin;
      const nx = normal[j] * cos + normal[j + 2] * sin;
      const ny = normal[j + 1];
      const nz = normal[j + 2] * cos - normal[j] * sin;
      const light = .5 + .13 * ny + .42 * Math.max(0, -.48 * nx + .67 * ny + .56 * nz);
      const rim = Math.max(0, 1 - Math.abs(nz)) ** 3 * 34;
      // Cream with a green rim, to sit on the near-black green of the page.
      rgb[j] = 214 * light + rim * .5;
      rgb[j + 1] = 218 * light + rim * 1.5;
      rgb[j + 2] = 206 * light + rim * .9;
    }
    depth.fill(-Infinity);
    rasterize(image, screen, faces, rgb, depth);
    return image;
  };
}

// A small orthographic rasterizer with its own depth buffer, so the page needs no WebGL context for this view.
function rasterize(image, p, faces, rgb, depth) {
  const { width, height, data } = image;
  for (let i = 0; i < faces.length; i += 3) {
    const a = faces[i] * 3, b = faces[i + 1] * 3, c = faces[i + 2] * 3;
    const ax = p[a], ay = p[a + 1], bx = p[b], by = p[b + 1], cx = p[c], cy = p[c + 1];
    const area = (cx - ax) * (by - ay) - (cy - ay) * (bx - ax);
    if (area <= 0) continue;
    const x0 = Math.max(0, Math.ceil(Math.min(ax, bx, cx))), x1 = Math.min(width - 1, Math.max(ax, bx, cx));
    const y0 = Math.max(0, Math.ceil(Math.min(ay, by, cy))), y1 = Math.min(height - 1, Math.max(ay, by, cy));
    const ux = (cy - by) / area, uy = (bx - cx) / area;
    const vx = (ay - cy) / area, vy = (cx - ax) / area;
    for (let y = y0; y <= y1; y++) {
      let u = (x0 - cx) * ux + (y - cy) * uy, v = (x0 - cx) * vx + (y - cy) * vy;
      for (let x = x0; x <= x1; x++, u += ux, v += vx) {
        const w = 1 - u - v;
        if (u < 0 || v < 0 || w < 0) continue;
        const pixel = y * width + x;
        const z = p[a + 2] * u + p[b + 2] * v + p[c + 2] * w;
        if (z <= depth[pixel]) continue;
        depth[pixel] = z;
        for (let k = 0; k < 3; k++) data[pixel * 4 + k] = rgb[a + k] * u + rgb[b + k] * v + rgb[c + k] * w;
        data[pixel * 4 + 3] = 255;
      }
    }
  }
}
