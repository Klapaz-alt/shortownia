# Acceptance and verification

## Studio

- Dependency installation and TypeScript check succeed inside the video workspace.
- Studio opens with a working timeline and all requested scenes.
- Change a real text field and one media/color/timing control. Save, reopen and confirm persistence. Render with those values and verify the change reached the output.
- Verify image replacement uses this workspace's public directory; missing assets are errors, not blank success.
- Document exposed controls versus code-only edits. Never claim a full drag-and-drop editor if only props are editable.

## Picture

Render representative stills (Remotion `still` CLI or renderStill API) before a full export. Inspect every scene, transition boundaries, first/last frames, wrapping, legibility, safe areas, crops, and font loading. Test the approved aspect ratio and a long but valid title. Inspect final MP4 frames too; an earlier preview is not proof of the final output.

## Export

Use the bundled safe render command. Verify the final file using ffprobe and a full decode with ffmpeg when available:

```sh
ffprobe -v error -show_streams -show_format -of json output/project-v1.mp4
ffmpeg -v error -i output/project-v1.mp4 -f null -
ffmpeg -hide_banner -i output/project-v1.mp4 -vn -af loudnorm=print_format=json -f null -
```

The loudnorm `input_*` fields describe the source being measured; `output_*` describes a hypothetical filtered output and is not the original file's level. Confirm width/height, fps, frames/duration, H.264/yuv420p and AAC when audio is expected. Check clipping, unintended silence, truncation, cue timing and closing fade. Silence may be deliberate in an effects-only version; do not apply a continuous-music rule to it.

Record expected versus actual results and commands in verification.md. A final export should match the approved brief and not contain sample assets/copy. If ffmpeg/browser/audio playback are unavailable, report the exact unverified checks. Do not mark them passed.

## Regression and handoff

Confirm existing exports still exist and are unchanged (hash if revising). Supply a new output path, source/defaults, dependency lockfile, credits and exact edit/render commands. Keep project-owned assets out of the reusable skill distribution; only the generated video workspace should contain them.
