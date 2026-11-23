import { access, mkdir } from 'node:fs/promises';
import path from 'node:path';
import { pathToFileURL } from 'node:url';

const [engine, output, frameCount = '48', samples = '4', imageWidth = '360'] = process.argv.slice(2);
if (!engine || !output) throw new Error('node cinema/render-hackers.mjs ENGINE OUTPUT_DIR [FRAMES] [SAMPLES] [WIDTH]');
const upstream = (file) => import(pathToFileURL(path.resolve(engine, 'src', file)));
const [{ Scene }, { PathTracer }, G] = await Promise.all([
  upstream('scene.mjs'), upstream('host.mjs'), upstream('geom.mjs'),
]);
const total = Number(frameCount);
const width = Number(imageWidth);
const height = Math.round(width * 16 / 9 / 2) * 2;
await mkdir(output, { recursive: true });

const boxGeometry = G.box();
const sphereGeometry = G.sphere(1, { segments: 26, rings: 14 });
const gap = 0.055;

function makeScene(frame) {
  const t = total === 1 ? 0.4 : frame / (total - 1);
  const insert = t >= 0.67;
  const s = new Scene({ width, height, spp: Number(samples), maxBounces: 4, post: { tonemap: 'agx', exposure: 0.35 } });
  const wall = s.material({ baseColor: [0.055, 0.075, 0.112], roughness: 0.84 });
  const metal = s.material({ baseColor: [0.034, 0.052, 0.078], roughness: 0.46, metallic: 0.48 });
  const wood = s.material({ baseColor: [0.13, 0.074, 0.052], roughness: 0.54 });
  const coat = s.material({ baseColor: [0.034, 0.061, 0.10], roughness: 0.9, sheenColor: [0.30, 0.50, 0.63] });
  const secondCoat = s.material({ baseColor: [0.095, 0.065, 0.088], roughness: 0.9, sheenColor: [0.43, 0.26, 0.38] });
  const skin = s.material({ baseColor: [0.37, 0.19, 0.142], roughness: 0.7 });
  const display = s.material({ baseColor: [0.012, 0.13, 0.20], emission: [0.03, 0.25, 0.40], emissionStrength: 0.62 });
  const cyan = s.material({ baseColor: [0.023, 0.58, 0.58], emission: [0.016, 0.93, 0.84], emissionStrength: 2 });
  const dim = s.material({ baseColor: [0.062, 0.24, 0.42], emission: [0.05, 0.29, 0.55], emissionStrength: 0.63 });
  const amber = s.material({ baseColor: [0.84, 0.28, 0.08], emission: [1, 0.24, 0.04], emissionStrength: 3 });
  const meshCache = new Map();
  function object(geometry, material, position, scale, rotation) {
    const key = `${geometry === sphereGeometry ? 'sphere' : 'box'}-${material}`;
    if (!meshCache.has(key)) meshCache.set(key, s.mesh(geometry, { key, materials: [material] }));
    s.instance(meshCache.get(key), { position, scale, rotation });
  }
  const box = (mat, xyz, size, rotation) => object(boxGeometry, mat, xyz, size, rotation);
  const ball = (mat, xyz, size, rotation) => object(sphereGeometry, mat, xyz, size, rotation);
  function arm(mat, a, b, radius) {
    const d = b.map((coordinate, i) => coordinate - a[i]);
    const length = Math.hypot(...d);
    const [x, y, z] = d.map((coordinate) => coordinate / length);
    const quaternion = [z, 0, -x, 1 + y];
    const norm = Math.hypot(...quaternion);
    ball(mat, a.map((coordinate, i) => (coordinate + b[i]) / 2), [radius, length / 2 + radius / 3, radius],
      quaternion.map((value) => value / norm));
  }

  box(wall, [0, -0.07, 0], [8, 0.14, 7]);
  box(wall, [0, 2.15, -1.63], [6, 4.3, 0.12]);
  box(wall, [-1.87, 2.15, 0], [0.12, 4.3, 4]);
  box(wood, [0, 0.87, -0.39], [2.77, 0.10, 1.20]);
  for (const x of [-1.24, 1.24]) box(metal, [x, 0.42, -0.36], [0.10, 0.83, 0.73]);
  for (let i = 0; i < 9; i++) {
    box(metal, [-1.05, 1.66 + 0.065 * i, -1.54], [0.88, 0.018, 0.04]);
    box(i % 3 ? dim : amber, [-1.37, 1.66 + 0.065 * i, -1.51], [0.035, 0.012, 0.018]);
  }

  for (const [index, x, z] of [[0, -0.60, 0.44], [1, 0.60, 0.32]]) {
    const fabric = index ? secondCoat : coat;
    box(metal, [x, 0.48, z + 0.11], [0.46, 0.12, 0.48]);
    ball(fabric, [x, 0.87, z], [0.25, 0.38, 0.18], [12, 0, 0]);
    ball(fabric, [x, 1.09, z - 0.045], [0.30, 0.17, 0.16], [12, 0, 5 * (1 - index * 2)]);
    const head = [x + 0.042 * Math.sin(8 * t + index), 1.30 + 0.022 * Math.sin(13 * t + index), z - 0.14];
    ball(fabric, head, [0.175, 0.211, 0.180], [10, 0, 0]);
    for (const side of [-1, 1]) {
      ball(metal, [head[0] + side * 0.157, head[1] - 0.015, head[2] + 0.03], [0.034, 0.083, 0.073]);
    }
    ball(skin, [head[0], head[1] - 0.025, head[2] - 0.118], [0.111, 0.143, 0.077]);
    ball(skin, [head[0] + 0.018, head[1] - 0.020, head[2] - 0.180], [0.045, 0.035, 0.039]);
    for (const side of [-1, 1]) {
      const shoulder = [x + side * 0.216, 1.07, z - 0.035];
      const elbow = [x + side * 0.25, 0.918, z - 0.18];
      const beat = Math.sin(45 * t + index * 1.4 + side * 2.2);
      const palm = [x + side * (0.115 + 0.035 * Math.sin(25 * t + side)), 0.956 + 0.020 * beat, -0.18 + 0.043 * beat];
      arm(fabric, shoulder, elbow, 0.082);
      arm(fabric, elbow, palm, 0.063);
      ball(skin, palm, [0.047, 0.022, 0.067], [-13 * beat, 8 * side, 0]);
    }
    box(metal, [x, 0.925, -0.20], [0.56, 0.035, 0.21]);
    for (let row = 0; row < 3; row++) {
      for (let col = 0; col < 9; col++) {
        const active = (col + row * 3 + Math.floor(t * 28)) % 9 === index * 3;
        box(active ? cyan : wall, [x + gap * (col - 4), .948, -0.15 - row * .052], [.041, .013, .040]);
      }
    }
    box(metal, [x, 0.96, -0.82], [0.31, 0.025, 0.22]);
    box(metal, [x, 1.07, -0.83], [0.07, 0.23, 0.07]);
    box(metal, [x, 1.31, -0.83], [0.88, 0.52, 0.10]);
    box(display, [x, 1.32, -0.774], [0.82, 0.44, 0.014]);
    for (let row = 0; row < 7; row++) {
      const length = 0.10 + 0.06 * ((row * 7 + index * 3) % 5);
      const step = (Math.floor(t * 13) + index * 2) % 7;
      box(row === step ? cyan : dim, [x - 0.34 + length / 2, 1.47 - 0.044 * row, -0.765], [length, 0.013, 0.006]);
      box(row === step + 1 ? amber : dim, [x + 0.25 - 0.014 * row, 1.47 - 0.044 * row, -0.765], [0.073, 0.015, 0.006]);
    }
  }

  box(amber, [1.24, 2.41, -1.47], [0.61, 0.036, 0.027]);
  s.light({ type: 'rect', position: [1.30, 2.43, -1.45], target: [0.3, 1.05, 0.12],
    size: [0.68, 0.28], color: [1, 0.26, 0.11], intensity: 25, visible: false });
  s.light({ type: 'rect', position: [-0.22, 2.28, -0.98], target: [0.10, 0.96, 0.26],
    size: [1.67, 0.31], color: [0.18, 0.64, 1], intensity: 46, visible: false });
  s.light({ type: 'rect', position: [0.40, 1.86, 1.9], target: [0, 1.02, 0],
    size: [1.28, 0.62], color: [0.22, 0.34, 0.58], intensity: 13, visible: false });
  const j = Math.max(0, (t - 0.67) / 0.33);
  s.camera(insert ? {
    position: [1.44 - 0.36 * j, 1.59 + 0.14 * j, 1.18 - 0.17 * j],
    target: [0.57, 1.00, -0.37], focalLength: 35,
  } : {
    position: [1.13 - 1.55 * t, 1.48 + 0.22 * t, 2.52 - 0.61 * t],
    target: [-0.14, 1.15, -0.28], focalLength: 33,
  });
  return s;
}

const tracer = await PathTracer.launch();
try {
  console.log('Higgsfield WebGPU adapter:', tracer.adapter);
  const filename = (index) => path.join(output, `frame-${String(index).padStart(4, '0')}.png`);
  const frames = [];
  for (let index = 0; index < total; index++) {
    try { await access(filename(index)); } catch { frames.push(index); }
  }
  await tracer.renderSequence(frames, makeScene, filename, { maxSeconds: 3 });
} finally {
  await tracer.close();
}
