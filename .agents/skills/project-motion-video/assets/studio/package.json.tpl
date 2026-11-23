{
  "name": "project-motion-studio",
  "private": true,
  "version": "1.0.0",
  "type": "module",
  "scripts": {
    "studio": "remotion studio src/index.ts",
    "check": "tsc --noEmit",
    "render": "node scripts/render.mjs"
  },
  "dependencies": {
    "@remotion/cli": "4.0.526",
    "@remotion/bundler": "4.0.526",
    "@remotion/renderer": "4.0.526",
    "remotion": "4.0.526",
    "react": "19.2.3",
    "react-dom": "19.2.3",
    "zod": "4.5.4"
  },
  "devDependencies": {
    "@types/react": "19.2.7",
    "typescript": "5.9.3"
  },
  "engines": {"node": ">=22"}
}
