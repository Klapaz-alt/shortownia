import json
import re
import subprocess
import urllib.parse
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from .assets import download, https_url
from .core import AppError
from .media import inspect_video


YTDLP_URL = "https://github.com/yt-dlp/yt-dlp/releases/download/2026.10.26/yt-dlp.exe"
YTDLP_SHA = "f5389d3698ecde4ef06f4e6b1ce0294fe9ac1396228c8990b8d3416d6d177a7d"
DENO_URL = "https://github.com/denoland/deno/releases/download/v2.9.8/deno-x86_64-pc-windows-msvc.zip"
DENO_SHA = "cba84b26e0df5ae7f74fc66b86a95b866872a86292ebd84fa1e959927edd93bf"


def is_youtube(url: str) -> bool:
    parsed = https_url(url)
    host = parsed.hostname.lower().rstrip(".")
    return host in {"youtu.be", "youtube.com", "youtube-nocookie.com"} or host.endswith(".youtube.com")


def video_url(url: str) -> str:
    parsed = https_url(url)
    parts = parsed.path.strip("/").split("/")
    if parsed.hostname.lower() == "youtu.be":
        video_id = parts[0]
    elif parts[0] == "watch":
        video_id = urllib.parse.parse_qs(parsed.query).get("v", [""])[0]
    elif len(parts) == 2 and parts[0] in {"shorts", "live", "embed"}:
        video_id = parts[1]
    else:
        video_id = ""
    if not is_youtube(url) or not re.fullmatch(r"[A-Za-z0-9_-]{11}", video_id):
        raise AppError("Wklej link do jednego filmu z YouTube, np. youtube.com/watch?v=… albo youtu.be/…")
    return "https://www.youtube.com/watch?v=" + video_id


def import_youtube(assets, url, work):
    url = video_url(url)
    assets.ensure_media(work)
    tools = assets.root / "youtube"
    executable = tools / "yt-dlp.exe"
    if not executable.is_file():
        download(YTDLP_URL, executable, work, "Przygotowywanie importu YouTube", sha=YTDLP_SHA, resume=True)
    deno = tools / "deno" / "deno.exe"
    if not deno.is_file():
        assets._install(DENO_URL, DENO_SHA, deno.parent, "Pobieranie obsługi YouTube", work, {"deno.exe"})
    destination = assets.recordings / (uuid4().hex + ".mp4")
    destination.parent.mkdir(exist_ok=True)
    work.report("Pobieranie informacji o filmie z YouTube")
    published = False
    try:
        with TemporaryDirectory(prefix="youtube-", dir=assets.root) as directory:
            temp = Path(directory)
            output = temp / "video.%(ext)s"
            args = [str(executable), "--ignore-config", "--no-playlist", "--no-cache-dir", "--newline",
                    "--encoding", "utf-8", "--no-simulate", "--progress", "--socket-timeout", "20",
                    "--retries", "2", "--fragment-retries", "2", "--concurrent-fragments", "3",
                    "--match-filters", "!is_live",
                    "--js-runtimes", f"deno:{deno}", "--ffmpeg-location", str(assets.ffmpeg.parent),
                    "--format", "bv*[height<=1080][vcodec^=avc1]+ba[ext=m4a]/b[height<=1080][ext=mp4]/bv*[height<=1080]+ba/b",
                    "--merge-output-format", "mp4", "--remux-video", "mp4", "--output", str(output),
                    "--print", "before_dl:TITLE:%(title)j", "--print", "after_move:FILE:%(filepath)j",
                    "--progress-template", "download:PROGRESS:%(progress._percent_str)s", url]
            title = "Film z YouTube"
            downloaded = None
            previous = -1
            with (temp / "download.log").open("w+b") as log:
                with work.process(args, stdout=subprocess.PIPE, stderr=log) as process:
                    for raw in process.stdout:
                        work.check()
                        line = raw.decode("utf-8", errors="replace").strip()
                        if line.startswith("TITLE:"):
                            title = json.loads(line[6:])
                            work.report(f"Pobieranie · {title}")
                        elif line.startswith("FILE:"):
                            downloaded = Path(json.loads(line[5:])).resolve()
                        elif percent := re.search(r"PROGRESS:\s*(\d+(?:\.\d+)?)%", line):
                            value = min(99, int(float(percent[1])))
                            if value != previous:
                                work.report(f"Pobieranie · {title}", value)
                                previous = value
                    return_code = process.wait()
                    work.check()
                if return_code or downloaded is None:
                    log.seek(0)
                    details = log.read().decode("utf-8", errors="replace").strip().splitlines()
                    detail = next((line for line in reversed(details) if "ERROR" in line), "")
                    raise AppError("Nie udało się pobrać filmu z YouTube.\n" +
                                   (detail or "Film jest niedostępny albo wymaga zalogowania."))
            if downloaded.parent != temp.resolve() or not downloaded.is_file():
                raise AppError("Nie udało się odnaleźć pobranego filmu.")
            work.report("Sprawdzanie pobranego filmu")
            project = inspect_video(assets.ffprobe, downloaded, work, title)
            downloaded.replace(destination)
            project.source = str(destination)
            published = True
            return project
    finally:
        if not published:
            destination.unlink(missing_ok=True)
