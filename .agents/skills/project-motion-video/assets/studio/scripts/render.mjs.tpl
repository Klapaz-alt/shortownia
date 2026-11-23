import {bundle} from '@remotion/bundler';
import {openBrowser, selectComposition, renderMedia} from '@remotion/renderer';
import {access, mkdir, readFile, writeFile, open, unlink} from 'node:fs/promises';
import {constants} from 'node:fs';
import {resolve, dirname} from 'node:path';
import {fileURLToPath} from 'node:url';

const args = process.argv.slice(2);
const options = {};
for (let i = 0; i < args.length; i += 2) {
  if (!['--out', '--props'].includes(args[i]) || !args[i + 1] || options[args[i]]) {
    throw new Error('Usage: npm run render -- --out output/new-version.mp4 [--props props.json]');
  }
  options[args[i]] = args[i + 1];
}
const root = resolve(dirname(fileURLToPath(import.meta.url)), '..');
process.chdir(root);
const filename = options['--out'] || `output/film-${new Date().toISOString().replace(/[:.]/g, '-')}.mp4`;
const output = resolve(filename);
if (!output.endsWith('.mp4')) throw new Error('Output must end in .mp4');
await mkdir(dirname(output), {recursive: true});
const lockPath = `${output}.lock`;
const lock = await open(lockPath, 'wx');
let browser;
try {
  for (const path of [output, `${output}.json`]) {
    try { await access(path, constants.F_OK); }
    catch (error) { if (error.code === 'ENOENT') continue; throw error; }
    throw new Error(`Refusing to overwrite ${path}. Choose a new version filename.`);
  }
  const inputProps = options['--props'] ? JSON.parse(await readFile(resolve(options['--props']), 'utf8')) : undefined;
  const serveUrl = await bundle({entryPoint: resolve('src/index.ts')});
  browser = await openBrowser('chrome', {browserExecutable: process.env.REMOTION_BROWSER || undefined});
  const composition = await selectComposition({serveUrl, id: 'ProjectFilm', inputProps, puppeteerInstance: browser});
  await renderMedia({serveUrl, composition, inputProps, puppeteerInstance: browser,
    codec: 'h264', crf: 18, pixelFormat: 'yuv420p', audioCodec: 'aac', audioBitrate: '256k',
    outputLocation: output, concurrency: 2,
  });
  await writeFile(`${output}.json`, JSON.stringify({composition: composition.id,
    width: composition.width, height: composition.height, fps: composition.fps,
    frames: composition.durationInFrames, props: composition.props,
    renderedAt: new Date().toISOString(),
  }, null, 2) + '\n', {flag: 'wx'});
  console.log(`Rendered ${output}`);
} finally {
  try { if (browser) await browser.close({silent: true}); }
  finally { await lock.close(); await unlink(lockPath); }
}
