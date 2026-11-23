#!/usr/bin/env node
import {mkdir, readdir, copyFile} from 'node:fs/promises';
import {resolve, join, dirname} from 'node:path';
import {fileURLToPath} from 'node:url';

const destination = process.argv[2];
if (!destination || process.argv.length !== 3) {
  console.error('Usage: node init-studio.mjs /path/to/new-project-video');
  process.exit(1);
}
const source = resolve(dirname(fileURLToPath(import.meta.url)), '../assets/studio');
const target = resolve(destination);
// mkdir without recursive is an atomic refusal to overwrite an existing directory.
await mkdir(target);
async function copyTree(from, to) {
  for (const entry of await readdir(from, {withFileTypes: true})) {
    const output = join(to, entry.name.replace(/\.tpl$/, ''));
    if (entry.isDirectory()) {
      await mkdir(output);
      await copyTree(join(from, entry.name), output);
    } else if (entry.isFile()) {
      await copyFile(join(from, entry.name), output);
    } else {
      throw new Error(`Unsupported template entry: ${entry.name}`);
    }
  }
}
await copyTree(source, target);
console.log(`Created ${target}\nNext: cd into that directory, then npm ci, npm run check, npm run studio.`);
