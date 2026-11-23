import { access, mkdir } from 'node:fs/promises';
import path from 'node:path';
import { pathToFileURL } from 'node:url';
import { workstationScene } from './workstation-scene.mjs';

const [engine, output, frameCount = '48', samples = '4', imageWidth = '360', maxSeconds = '3'] = process.argv.slice(2);
if (!engine || !output) throw new Error('node cinema/render-hackers.mjs ENGINE OUTPUT_DIR [FRAMES] [SAMPLES] [WIDTH] [MAX_SECONDS]');
const upstream = (file) => import(pathToFileURL(path.resolve(engine, 'src', file)));
const [{ Scene }, { PathTracer }, G] = await Promise.all([
  upstream('scene.mjs'), upstream('host.mjs'), upstream('geom.mjs'),
]);
const total = Number(frameCount);
const width = Number(imageWidth);
const height = Math.round(width * 16 / 9 / 2) * 2;
await mkdir(output, { recursive: true });

const makeScene = (frame) => workstationScene(Scene, G, {
  t: total === 1 ? 0.4 : frame / (total - 1), width, height, samples,
});

const tracer = await PathTracer.launch();
try {
  console.log('Higgsfield WebGPU adapter:', tracer.adapter);
  const filename = (index) => path.join(output, `frame-${String(index).padStart(4, '0')}.png`);
  const frames = [];
  for (let index = 0; index < total; index++) {
    try { await access(filename(index)); } catch { frames.push(index); }
  }
  await tracer.renderSequence(frames, makeScene, filename, { maxSeconds: Number(maxSeconds) });
} finally {
  await tracer.close();
}
