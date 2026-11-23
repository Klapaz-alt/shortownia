import { mkdir, readFile } from 'node:fs/promises';
import path from 'node:path';
import { PathTracer } from './vendor/higgsfield/src/host.mjs';
import { Scene } from './vendor/higgsfield/src/scene.mjs';
import { box, cylinder, sphere } from './vendor/higgsfield/src/geom.mjs';
import { workstationScene } from './workstation-scene.mjs';

const [briefFile, directory, count = '36', size = '432'] = process.argv.slice(2);
const brief = JSON.parse(await readFile(briefFile, 'utf8'));
const frames = Number(count);
const width = Number(size);
const height = Math.round(width * 16 / 9 / 2) * 2;
const samples = 6;
const block = box();
const ball = sphere(1, { segments: 22, rings: 12 });
const wheel = cylinder(0.5, 1, { segments: 20 });
const palettes = { cyan: [[0.11, .65, 1], [1, .31, .12]], amber: [[1, .56, .20], [.25, .56, .9]],
  neutral: [[.72, .84, 1], [.42, .89, .68]] };
const [key, accent] = palettes[brief.palette];
await mkdir(directory, { recursive: true });

function shot(index) {
  const t = frames > 1 ? index / (frames - 1) : .3;
  if (brief.theme === 'workstation') {
    return workstationScene(Scene, { box, sphere }, {
      t, width, height, samples, palette: [key, accent], camera: brief.camera, variant: brief.variant,
    });
  }
  const scene = new Scene({ width, height, spp: samples, maxBounces: 3,
    post: { tonemap: 'agx', exposure: .48 } });
  const floor = scene.material({ baseColor: [.13, .16, .20], metallic: .34, roughness: .48 });
  const wall = scene.material({ baseColor: [.06, .085, .12], roughness: .85 });
  const steel = scene.material({ baseColor: [.12, .16, .22], metallic: .62, roughness: .42 });
  const matte = scene.material({ baseColor: [.30, .34, .41], roughness: .64 });
  const dark = scene.material({ baseColor: [.016, .021, .03], roughness: .65 });
  const led = scene.material({ baseColor: key, emission: key, emissionStrength: 1.4 });
  const signal = scene.material({ baseColor: accent, emission: accent, emissionStrength: 2.2 });
  const meshes = new Map();
  function object(material, position, scale, rotation, geometry = block) {
    const id = material + ':' + (geometry === block ? 'b' : geometry === ball ? 's' : 'c');
    if (!meshes.has(id)) meshes.set(id, scene.mesh(geometry, { materials: [material] }));
    scene.instance(meshes.get(id), { position, scale, rotation });
  }

  object(floor, [0, -.09, -.4], [12, .18, 11]);
  object(wall, [0, 2.6, -5], [12, 5.2, .14]);
  const theme = brief.theme;
  let target = [0, .9, -.3];
  if (theme === 'datacenter') {
    target = [0, 1.26, -2.2];
    for (const side of [-1, 1]) for (let bay = 0; bay < 4; bay++) {
      const z = 1.1 - bay * 1.46;
      object(steel, [side * 1.49, 1.13, z], [.73, 2.26, 1.16]);
      for (let row = 0; row < 7; row++) {
        const y = .26 + row * .257;
        object(matte, [side * 1.11, y, z], [.062, .164, 1.03]);
        object(dark, [side * 1.067, y, z - .1], [.034, .073, .64]);
        object((row + bay + brief.variant + Math.floor(t * 12)) % 7 === 0 ? signal : led,
          [side * 1.045, y, z + .32], [.019, .025, .05]);
      }
    }
  } else if (theme === 'city') {
    target = [0, 1.45, -1.8];
    for (const side of [-1, 1]) for (let building = 0; building < 5; building++) {
      const z = .7 - building * 1.12;
      const height = 1.25 + .32 * ((building * 7 + brief.variant + side + 1) % 6);
      object(steel, [side * 1.24, height / 2, z], [.78, height, .89]);
      for (let row = .28; row < height - .18; row += .27) {
        object((Math.round(row * 8) + building) % 3 === 0 ? signal : led,
          [side * .841, row, z + .12], [.024, .077, .43]);
      }
    }
    for (let i = 0; i < 4; i++) {
      const z = 2 - ((i * 1.4 + t * 5.6) % 5.6);
      object(i % 2 ? led : signal, [i % 2 ? .25 : -.27, .12, z], [.09, .05, .26]);
    }
  } else {
    object(steel, [0, .33, -.32], [2.5, .65, 1.53]);
    const angle = 28 + 110 * t + 19 * brief.variant;
    object(matte, [0, 1.05, -.31], [.88, .81, .83], [0, angle, 17], brief.variant % 2 ? wheel : block);
    object(led, [0, 1.46, -.31], [.35, .035, .35], [0, angle, 17], wheel);
    for (let i = 0; i < 5; i++) {
      const phase = i * Math.PI * .4 + t * Math.PI * .8;
      object(i % 2 ? signal : steel, [Math.cos(phase) * .91, .74 + .15 * Math.cos(phase), -.31 + .62 * Math.sin(phase)],
        [.13, .13, .13], [0, angle, 0], i % 2 ? ball : block);
    }
  }

  scene.light({ type: 'rect', position: [-.89, 3.32, .25], target, size: [1.5, 1.2], color: key,
    intensity: 43, visible: false });
  scene.light({ type: 'rect', position: [2.14, 2.81, -1.65], target, size: [1.18, 1.1], color: accent,
    intensity: 31, visible: false });
  const position = brief.camera === 'orbit' ? [1.12 - 2.24 * t, 1.69, 2.35 - .19 * t] :
    brief.camera === 'track' ? [-.57 + 1.09 * t, 1.57 + .37 * t, 2.53] : [.27 - .3 * t, 1.79 - .32 * t, 3.22 - 1.15 * t];
  scene.camera({ position, target, focalLength: theme === 'datacenter' ? 26 : 33 });
  return scene;
}

const tracer = await PathTracer.launch();
try {
  await tracer.renderSequence(Array.from({ length: frames }, (_, i) => i), shot,
    (i) => path.join(directory, `frame-${String(i).padStart(4, '0')}.png`), { maxSeconds: 5 });
} finally {
  await tracer.close();
}
