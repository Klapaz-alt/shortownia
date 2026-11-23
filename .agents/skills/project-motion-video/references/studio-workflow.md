# Studio implementation

The bundled starter uses Remotion 4.0.526, React 19.2.3 and Zod 4.5.4. Versions are explicit; this is a tested baseline, not a claim about the latest release. Install within the generated directory and retain its bundled package-lock.json. Keep all Remotion packages aligned if upgrading.

```sh
npm ci
npm run check
npm run studio
npm run render -- --out output/project-v1.mp4
```

Node 22+ and npm are recommended. Chromium is needed to render. Remotion can provision Chrome Headless Shell; if offline or restricted, use an existing compatible Chrome through `REMOTION_BROWSER`. Do not hardcode one user's operating-system path. Use the equivalent environment-variable syntax on Windows PowerShell.

## Starter contract

- `src/Root.tsx` has an inline `defaultProps` object so Studio can save edits back to source.
- `src/schema.ts` constrains formats, colors, scene durations, image crops, and gains.
- `src/Film.tsx` contains a sample brandable composition and independent music/effect tracks. Replace/adapt it with project-specific scene components.
- `public/` owns render assets independently from the host app's assets.
- `scripts/render.mjs` renders current persisted defaults or `--props file.json`, and refuses an existing destination. It writes a props/timing sidecar for that export. A lock prevents simultaneous exports to the same path.

In Studio, select ProjectFilm, edit the Props controls, then confirm those defaults were saved to source (the tested Studio version saves field edits automatically on commit/blur). Allow the source update to finish before making the next edit. Refresh/reopen to verify persistence. CLI rendering does not inherit unsaved browser changes. Alternatively supply a complete JSON props object to the render command. The render's sidecar contains `props`; extract that object into a props JSON to reuse it. Back up assets and source as well: props alone do not reproduce changed code or overwritten images.

For media: copy the file into `public/images/` and set the scene's image path to `images/name.png`. The sample SVG is only demonstration artwork. `fit` and `positionX`/`positionY` determine the crop. Do not use a host-app `public/` path unless assets really reside in the video workspace.

Reordering the scenes array changes order; seconds changes timing and total duration. Add/remove scenes in source if the installed Studio does not expose the required array operation. Large structural changes remain code edits. Save a new filename for every export, including Studio UI exports (the UI does not use our script's overwrite protection).

Music/effect paths are blank by default because the package does not redistribute third-party recordings. This is a silent functional starter, not a fulfilled request for sound. Add licensed/local audio and expose any additional voiceover/caption controls needed by the approved brief. Derive effect timing from the same scene/animation timing, not a second hand-maintained timeline.

Use fonts that are available and redistributable. Local font assets make typography reproducible. Adapt layouts for each aspect ratio; do not just crop a portrait canvas. Validate longer user-edited copy for overflow.

## Official references

Check relevant current docs when changing APIs:
- https://www.remotion.dev/docs/studio
- https://www.remotion.dev/docs/schemas
- https://www.remotion.dev/docs/props-resolution
- https://www.remotion.dev/docs/parameterized-rendering
- https://www.remotion.dev/docs/renderer/render-media
- https://www.remotion.dev/docs/renderer/render-still
- https://www.remotion.dev/docs/licensing

Remotion has its own license terms. This skill does not grant third-party software, fonts, music or media rights.
