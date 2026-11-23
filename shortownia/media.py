import json
import re
import shutil
import subprocess
from dataclasses import dataclass, replace
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from .core import AppError, Clip, Cue, Project, Transcript, Work, data_directory
from .motion import GENERATED_DIRECTORY, edited_visuals, motion_jobs, worker_args
from .visuals import write_visuals


MOV_INPUT = ["-protocol_whitelist", "file,pipe", "-f", "mov"]
CAPTION_STYLES = {
    # Font size, text color, border color, background color, bold, border mode, outline, shadow.
    "classic": (62, "&H00FFFFFF", "&H16101010", "&H66000000", -1, 1, 5, 1),
    "yellow": (66, "&H0000E6FF", "&H00000000", "&H66000000", -1, 1, 6, 1),
    "boxed": (60, "&H00FFFFFF", "&H30191713", "&H30191713", -1, 3, 10, 0),
    "minimal": (52, "&H00FFFFFF", "&H48101010", "&H88000000", 0, 1, 3, 2),
}


@dataclass
class Caption:
    key: str
    start: int
    end: int
    text: str


def capture(work: Work, args: list[str], error: str, cwd: Path | None = None) -> str:
    with work.process(args, stdout=subprocess.PIPE, stderr=subprocess.PIPE, cwd=cwd) as process:
        stdout, stderr = process.communicate()
        work.check()
        if process.returncode:
            detail = stderr.decode("utf-8", errors="replace").strip().splitlines()
            raise AppError(f"{error}\n{detail[-1]}" if detail else error)
    return stdout.decode("utf-8", errors="replace")


def inspect_video(ffprobe: Path, path: Path, work: Work, title: str | None = None) -> Project:
    if not path.is_file():
        raise AppError("Nie można znaleźć pliku źródłowego.")
    output = capture(work, [str(ffprobe), "-v", "error", *MOV_INPUT, "-show_format", "-show_streams",
                            "-of", "json", str(path)], "Nie udało się odczytać pliku MP4 lub MOV.")
    metadata = json.loads(output)
    streams = metadata.get("streams", [])
    videos = [stream for stream in streams if stream["codec_type"] == "video"
              and not stream.get("disposition", {}).get("attached_pic")]
    if not videos:
        raise AppError("Plik nie zawiera ścieżki wideo.")
    video = videos[0]
    for raw in (video.get("duration"), metadata.get("format", {}).get("duration")):
        try:
            duration = round(float(raw) * 1000)
        except (TypeError, ValueError, OverflowError):
            continue
        if duration > 0:
            break
    else:
        raise AppError("Nie można ustalić długości filmu.")
    has_audio = any(stream["codec_type"] == "audio" for stream in streams)
    return Project(title or path.stem, str(path), duration, has_audio)


def group_words(words: list[Cue]) -> list[list[Cue]]:
    groups: list[list[Cue]] = []
    current: list[Cue] = []
    length = 0
    for word in words:
        if current and (length + len(word.text) + 1 > 65 or word.end - current[0].start > 3000
                        or word.start - current[-1].end > 450):
            groups.append(current)
            current, length = [], 0
        current.append(word)
        length += len(word.text) + 1
        if word.text.endswith((".", "?", "!")) and length >= 14:
            groups.append(current)
            current, length = [], 0
    if current:
        groups.append(current)
    return groups


def caption_groups(transcript: Transcript | None) -> list[list[Cue]]:
    if transcript is None:
        return []
    return group_words(transcript.words) if transcript.words else [[cue] for cue in transcript.segments]


def captions_for(clip: Clip, transcript: Transcript | None, *, groups: list[list[Cue]] | None = None) -> list[Caption]:
    result = []
    if groups is None:
        groups = caption_groups(transcript)
    for group in groups:
        if group[0].start >= clip.end:
            break
        if group[-1].end <= clip.start:
            continue
        visible = [cue for cue in group if cue.end > clip.start and cue.start < clip.end]
        if visible:
            key = str(group[0].start)
            text = clip.edits.get(key, " ".join(cue.text for cue in visible))
            result.append(Caption(key, max(visible[0].start - clip.start, 0),
                                   min(visible[-1].end, clip.end) - clip.start, text))
    return result


def ass_time(ms: int) -> str:
    hours, remainder = divmod(ms // 10, 360_000)
    minutes, remainder = divmod(remainder, 6000)
    seconds, centiseconds = divmod(remainder, 100)
    return f"{hours}:{minutes:02}:{seconds:02}.{centiseconds:02}"


def write_subtitles(path: Path, captions: list[Caption], clip: Clip) -> None:
    size, color, border, background, bold, mode, outline, shadow = CAPTION_STYLES[clip.caption_style]
    x = round(1080 * clip.caption_x / 100)
    bottom = 1920 - round(1920 * clip.caption_y / 100)
    half_width = min(x, 1080 - x) - 112
    left, right = x - half_width, 1080 - x - half_width
    header = f"""[Script Info]
ScriptType: v4.00+
PlayResX: 1080
PlayResY: 1920
WrapStyle: 0
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name,Fontname,Fontsize,PrimaryColour,SecondaryColour,OutlineColour,BackColour,Bold,Italic,Underline,StrikeOut,ScaleX,ScaleY,Spacing,Angle,BorderStyle,Outline,Shadow,Alignment,MarginL,MarginR,MarginV,Encoding
Style: Default,Arial,{size},{color},{color},{border},{background},{bold},0,0,0,100,100,0,0,{mode},{outline},{shadow},2,{left},{right},{bottom},1

[Events]
Format: Layer,Start,End,Style,Name,MarginL,MarginR,MarginV,Effect,Text
"""
    events = []
    for cue in captions:
        text = cue.text.strip().translate(str.maketrans({"\\": "＼", "{": "｛", "}": "｝"}))
        if text:
            text = r"\N".join(text.splitlines())
            events.append(f"Dialogue: 0,{ass_time(cue.start)},{ass_time(cue.end + 9)},Default,,0,0,0,,{text}")
    path.write_text(header + "\n".join(events) + "\n", encoding="utf-8")


def punch_in(duration: int, cues: list[Caption], width: int, height: int) -> str:
    if duration < 3800:
        return ""
    if duration > 240_000:
        timing = "gte(mod(on,282),138)"
    else:
        boundaries = [cue.start for cue in cues]
        cuts, start = [0], 0
        while duration - start >= 6200:
            candidates = [point for point in boundaries if start + 3000 <= point <= min(start + 5900, duration - 1900)]
            start = min(candidates, key=lambda point: abs(point - start - 4400)) if candidates else start + 4400
            cuts.append(start)
        cuts.append(duration)
        ranges = list(zip(cuts[1::2], cuts[2::2]))
        if not ranges:
            ranges = [(2800, duration)]
        timing = "+".join(f"between(on,{(begin * 30 + 999) // 1000},{(end * 30 + 999) // 1000 - 1})"
                          for begin, end in ranges)
    return (f"zoompan=z='1+0.13*({timing})':x='(iw-iw/zoom)/2':"
            f"y='(ih-ih/zoom)*0.40':d=1:s={width}x{height}:fps=30,setsar=1")


def video_filter(clip: Clip, width: int, height: int, subtitles: bool, visuals=False, edit="") -> str:
    # Normalize anamorphic footage after FFmpeg applies the source's display rotation.
    normalize = "scale=w='max(2,trunc(iw*sar/2)*2)':h='max(2,trunc(ih/2)*2)',setsar=1"
    if clip.framing == "fit":
        framing = (f"scale={width}:{height}:force_original_aspect_ratio=decrease:force_divisible_by=2,"
                   f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2:color=black")
    else:
        framing = (f"crop=w='max(2,trunc(min(iw,ih*{width}/{height})/2)*2)':"
                   f"h='max(2,trunc(min(ih,iw*{height}/{width})/2)*2)':"
                   f"x=(iw-ow)*{clip.horizontal}/100:y=(ih-oh)/2,scale={width}:{height}")
    parts = [normalize, framing, "setsar=1", "fps=30"]
    if edit:
        parts.append(edit)
    if visuals:
        parts.append("ass=visuals.ass")
    if subtitles:
        parts.append("ass=clip.ass")
    return ",".join(parts)


def motion_filters(clip: Clip, jobs: list[dict], width: int, height: int, subtitles: bool, visuals: bool, edit="") -> list[str]:
    filters = [f"[0:V:0]{video_filter(clip, width, height, False, visuals, edit)}[base0]"]
    for index, job in enumerate(jobs, 1):
        start, end = job["start"] / 1000, job["end"] / 1000
        geometry = f"scale={width}:{height}"
        position = ""
        timing = ""
        if job["asset_duration"]:
            if job["mode"] == "overlay":
                window_width, window_height = round(width * .88 / 2) * 2, round(height * .32 / 2) * 2
                geometry = (f"scale={window_width}:{window_height}:force_original_aspect_ratio=increase,"
                            f"crop={window_width}:{window_height}")
                position = f"x=(W-w)/2:y={round(height * .065)}:"
            ratio = job["visual_duration"] / job["asset_duration"]
            offset = job["source_offset"] / 1000
            length = job["visual_duration"] / 1000
            fade_in = min(0.32, length / 4)
            fade_out = min(0.27, length / 4)
            timing = (f"setpts=(PTS-STARTPTS)*{ratio:.6f},fps=30,tpad=stop_mode=clone:stop_duration=0.15,"
                      f"format=rgba,fade=t=in:st=0:d={fade_in:.3f}:alpha=1,"
                      f"fade=t=out:st={length - fade_out:.3f}:d={fade_out:.3f}:alpha=1,"
                      f"trim=start={offset:.3f}:duration={end - start:.3f},")
        filters.append(f"[{index}:v]{timing}{geometry},setsar=1,format=rgba,setpts=PTS-STARTPTS+{start:.3f}/TB[motion{index}]")
        filters.append(f"[base{index - 1}][motion{index}]overlay=eof_action=pass:"
                       f"{position}enable='gte(t,{start:.3f})*lt(t,{end:.3f})'[base{index}]")
    output = "ass=clip.ass" if subtitles else "null"
    filters.append(f"[base{len(jobs)}]{output}[out]")
    inputs = [arg for job in jobs for arg in ("-i", job["output"])]
    return [*inputs, "-filter_complex", ";".join(filters), "-map", "[out]"]


def render(ffmpeg: Path, project: Project, clip: Clip, destination: Path, work: Work,
           *, preview=False, preview_width=360, generated_dir: Path | None = None, label="Eksportowanie klipu") -> None:
    duration = clip.end - clip.start
    if not (0 <= clip.start < clip.end <= project.duration) or duration < 100:
        raise AppError("Wybierz fragment o długości co najmniej 0,1 s w obrębie filmu.")
    if not Path(project.source).is_file():
        raise AppError("Nie można znaleźć pliku źródłowego. Wskaż jego nowe położenie.")
    destination = destination.resolve()
    partial = destination.with_name(f".{uuid4().hex}.mp4")
    width, height = (preview_width, preview_width * 16 // 9) if preview else (1080, 1920)
    cues = captions_for(clip, project.transcript) if clip.captions or clip.dynamic else []
    subtitles = cues if clip.captions else []
    edit = punch_in(duration, cues, width, height) if clip.dynamic else ""
    clip = replace(clip, visuals=edited_visuals(clip, cues))
    work.report(label, 0)
    try:
        with TemporaryDirectory() as temp_dir:
            temp = Path(temp_dir)
            visuals = write_visuals(temp / "visuals.ass", clip, ass_time)
            if subtitles:
                write_subtitles(temp / "clip.ass", subtitles, clip)
            jobs = motion_jobs(temp, clip, width, height, generated_dir or data_directory() / GENERATED_DIRECTORY)
            generated = [job for job in jobs if not job["asset_duration"]]
            if any(job["asset_duration"] and not Path(job["output"]).is_file() for job in jobs):
                raise AppError("Brakuje filmowej wstawki w paczce Shortowni.")
            if generated:
                work.report("Renderowanie ruchomych ilustracji w Manim")
                manifest = temp / "motion.json"
                manifest.write_text(json.dumps(generated, ensure_ascii=False), encoding="utf-8")
                capture(work, worker_args(manifest), "Nie udało się wyrenderować ruchomej sceny.", temp)
            if jobs:
                filters = motion_filters(clip, jobs, width, height, bool(subtitles), visuals, edit)
            else:
                filters = ["-map", "0:V:0", "-vf", video_filter(clip, width, height, bool(subtitles), visuals, edit)]
            args = [str(ffmpeg), "-hide_banner", "-v", "error", "-nostdin", "-y",
                    "-ss", f"{clip.start / 1000:.3f}", *MOV_INPUT, "-i", project.source,
                    *filters, "-t", f"{duration / 1000:.3f}", "-map", "0:a:0?", "-c:v", "libx264",
                    "-preset", "ultrafast" if preview else "veryfast", "-crf", "21" if preview else "19",
                    "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart",
                    "-map_metadata", "-1", "-progress", "pipe:1", "-nostats", str(partial)]
            with (temp / "ffmpeg.log").open("w+b") as log:
                with work.process(args, stdout=subprocess.PIPE, stderr=log, cwd=temp) as process:
                    for line in process.stdout:
                        if line.startswith(b"out_time_us="):
                            raw = line.partition(b"=")[2].strip()
                            if raw.isdigit():
                                work.report(label, min(99, int(raw) // (duration * 10)))
                    result = process.wait()
                    work.check()
                if result != 0:
                    log.seek(0)
                    detail = log.read().decode("utf-8", errors="replace").strip().splitlines()
                    raise AppError(f"Nie udało się wyrenderować klipu.\n{detail[-1]}" if detail
                                   else "Nie udało się wyrenderować klipu.")
        partial.replace(destination)
    finally:
        partial.unlink(missing_ok=True)


def safe_stem(text: str) -> str:
    stem = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "-", text).strip(" .")[:72].rstrip(" .")
    if stem.split(".")[0].upper() in {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)),
                                          *(f"LPT{i}" for i in range(1, 10))}:
        stem = f"Klip-{stem}"
    return stem or "Klip"


def export_clips(ffmpeg: Path, project: Project, folder: Path, work: Work, *, selected: Clip | None = None,
                 generated_dir: Path | None = None) -> list[Path]:
    approved = [selected] if selected is not None else [clip for clip in project.clips if clip.approved]
    output = []
    for index, clip in enumerate(approved, 1):
        work.check()
        if shutil.disk_usage(folder).free < 10 * 1024 * 1024:
            raise AppError("Na dysku pozostało zbyt mało miejsca na eksport.")
        basename = safe_stem(clip.title)
        number = 1
        while True:
            filename = f"{basename}.mp4" if number == 1 else f"{basename} ({number}).mp4"
            destination = folder / filename
            try:
                destination.touch(exist_ok=False)
                break
            except FileExistsError:
                number += 1
        try:
            render(ffmpeg, project, clip, destination, work, generated_dir=generated_dir,
                   label=f"Eksport {index}/{len(approved)} · {clip.title}")
        except BaseException:
            destination.unlink(missing_ok=True)
            raise
        output.append(destination)
    return output
