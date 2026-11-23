import { access, mkdir } from 'node:fs/promises';
import path from 'node:path';
import { pathToFileURL } from 'node:url';

const [engine, output, frameCount = '36', samples = '3'] = process.argv.slice(2);
if (!engine || !output) throw new Error('node cinema/render-datacenter.mjs ENGINE OUTPUT_DIR [FRAMES] [SAMPLES]');
const upstream = (file) => import(pathToFileURL(path.resolve(engine, 'src', file)));
const [{ Scene }, { PathTracer }, G] = await Promise.all([
  upstream('scene.mjs'), upstream('host.mjs'), upstream('geom.mjs'),
]);
const total = Number(frameCount);
const geometry = G.box();
await mkdir(output, { recursive: true });

function makeScene(frame) {
  const t = total === 1 ? 0.4 : frame / (total - 1);
  const scene = new Scene({ width: 288, height: 512, spp: Number(samples), maxBounces: 3,
    post: { tonemap: 'agx', exposure: 0.38 } });
  const blue = [0.07, 0.65, 1];
  const gold = [1, 0.34, 0.09];
  const floor = scene.material({ baseColor: [0.09, 0.12, 0.15], metallic: 0.62, roughness: 0.37 });
  const wall = scene.material({ baseColor: [0.037, 0.053, 0.068], roughness: 0.88 });
  const rack = scene.material({ baseColor: [0.084, 0.12, 0.15], metallic: 0.56, roughness: 0.49 });
  const unit = scene.material({ baseColor: [0.125, 0.15, 0.19], metallic: 0.49, roughness: 0.51 });
  const grille = scene.material({ baseColor: [0.016, 0.02, 0.027], roughness: 0.72 });
  const glow = scene.material({ emission: blue, emissionStrength: 3.3 });
  const warm = scene.material({ emission: gold, emissionStrength: 3.7 });
  const dim = scene.material({ emission: blue, emissionStrength: 0.56 });
  const meshes = new Map();
  function box(material, position, scale) {
    if (!meshes.has(material)) meshes.set(material, scene.mesh(geometry, { materials: [material] }));
    scene.instance(meshes.get(material), { position, scale });
  }
  box(floor, [0, -0.07, -1.5], [8, 0.14, 13]);
  box(wall, [0, 3.07, -1.5], [8, 0.14, 13]);
  box(wall, [0, 1.5, -6.85], [8, 3.01, 0.14]);
  box(dim, [0, 2.85, -1.4], [0.09, 0.025, 9.7]);
  box(grille, [0, 0.01, -1.6], [1.16, 0.018, 9.4]);
  for (const side of [-1, 1]) {
    for (let bay = 0; bay < 5; bay++) {
      const z = 1.5 - bay * 1.55;
      box(rack, [side * 1.81, 1.33, z], [0.97, 2.64, 1.19]);
      for (const edge of [-1, 1]) {
        box(unit, [side * 1.29, 1.32, z + edge * .53], [.07, 2.58, .07]);
      }
      for (let row = 0; row < 9; row++) {
        const y = 0.28 + row * .246;
        const active = (row + bay * 2 + Math.floor(t * 21)) % 10 === 0;
        box(unit, [side * 1.301, y, z], [.075, .18, 1.007]);
        box(grille, [side * 1.257, y, z - .10], [.027, .081, .65]);
        box(active ? warm : dim, [side * 1.235, y + .019, z + .35], [.019, .029, .061]);
        if (active) box(glow, [side * 1.232, y - .035, z + .26], [.018, .017, .03]);
      }
      box(bay % 2 ? dim : glow, [side * 1.30, 2.70, z], [.045, .022, 1.04]);
    }
    for (let pulse = 0; pulse < 5; pulse++) {
      const z = 2.1 - ((t * 8.4 + pulse * 1.68) % 8.4);
      box(side === 1 ? warm : glow, [side * .72, .04, z], [.03, .02, .30]);
    }
  }
  for (let i = 0; i < 4; i++) {
    const z = 2.5 - i * 2.65;
    scene.light({ type: 'rect', position: [0, 2.94, z], target: [-.15, .8, z - .35], size: [1.7, .71],
      color: i === 2 ? gold : blue, intensity: 31, visible: false });
  }
  const close = Math.max(0, (t - .64) / .36);
  scene.camera(t < .64 ? {
    position: [-.34 + t * .52, 1.46 + t * .18, 3.5 - t * 5.1],
    target: [.08, 1.26, -5.7], focalLength: 25,
  } : {
    position: [0.36 + close * .40, 1.38 + close * .31, -1.25 - close * 1.3],
    target: [1.29, 1.19, -2.5 - close * .61], focalLength: 31,
  });
  return scene;
}

const file = (index) => path.join(output, `frame-${String(index).padStart(4, '0')}.png`);
const frames = [];
for (let index = 0; index < total; index++) {
  try { await access(file(index)); } catch { frames.push(index); }
}
if (frames.length) {
  const tracer = await PathTracer.launch();
  try { await tracer.renderSequence(frames, makeScene, file, { maxSeconds: 3 }); }
  finally { await tracer.close(); }
}
