# Editable project video

This starter must be customized to the approved project brief before final delivery.

```sh
npm ci
npm run check
npm run studio
```

Select **ProjectFilm**. Use its Props panel for copy, format, colors, scene durations, image paths/crops and music/effects gain. The tested Studio version saves field edits to source on commit/blur. Wait for each source update, and confirm edits survive a reload before rendering from the terminal. Defaults live in `src/Root.tsx`; advanced visual changes live in `src/Film.tsx`. The timeline previews scene order; this is not a full drag-and-drop video editor.

Copy images into this project's `public/images/` and set the corresponding scene image to `images/filename.png`. Copy licensed sound into `public/audio/` (create the directory) and set musicFile/effectFile to `audio/filename`. Empty audio paths produce silence. Document credits in asset-sources.md. The original sample artwork belongs to this starter, not to the target product.

```sh
npm run render -- --out output/project-v1.mp4
npm run render -- --out output/project-v2.mp4
```

Outputs are never automatically replaced by this command. Studio UI renders must also use new filenames. Existing MP4 files do not change when you edit a photo, code or props: render again. If the process is forcibly killed, inspect any partial output before manually removing its `.lock` file or choose another output filename.

For a saved complete props JSON:

```sh
npm run render -- --props approved-props.json --out output/project-v3.mp4
```

Each export writes a `.mp4.json` sidecar containing resolved props and timing. Save the source revision, lockfile and assets too for reproducibility. Audio requires local licensed files; no music is included. Install may need network access, and rendering requires compatible Chrome. Set REMOTION_BROWSER to an existing Chrome executable if needed.
