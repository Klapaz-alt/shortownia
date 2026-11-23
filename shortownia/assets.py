import hashlib
import os
import re
import shutil
import socket
import subprocess
import time
import urllib.error
import urllib.parse
import urllib.request
from email.parser import BytesParser
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4
from zipfile import ZipFile

from .core import AppError, Work, recordings_directory
from .media import inspect_video


FFMPEG_URL = "https://github.com/GyanD/codexffmpeg/releases/download/9.0.2/ffmpeg-9.0.2-essentials_build.zip"
FFMPEG_SHA = "60f467265b1e312373dbcd92200c2618a74850f98d3d078e94296bb3fa2047ba"
LLAMA_URL = "https://github.com/ggml-org/llama.cpp/releases/download/b12650/llama-b12650-bin-win-cpu-x64.zip"
LLAMA_SHA = "98ddbb60ab72c2b5c32fb66c17f4cb1fbc4b7f077aa8f1dee9fe9b941537f74d"
WHISPER_URL = "https://huggingface.co/Systran/faster-whisper-small/resolve/536b0662742c02347bc0e980a01041f333bce120"
WHISPER_SHA = "3e305921506d8872816023e4c273e75d2419fb89b24da97b4fe7bce14170d671"
QWEN_URL = ("https://huggingface.co/unsloth/Qwen3-4B-Instruct-2507-GGUF/resolve/"
            "892322e1c0d25bf63f43c26df479b666d74e7a1b/Qwen3-4B-Instruct-2507-Q4_K_M.gguf")
QWEN_SHA = "3605803b982cb64aead44f6c1b2ae36e3acdb41d8e46c8a94c6533bc4c67e597"


def https_url(value: str) -> urllib.parse.SplitResult:
    try:
        parsed = urllib.parse.urlsplit(value)
        if parsed.scheme == "https" and parsed.hostname and parsed.username is None:
            return parsed
    except ValueError:
        pass
    raise AppError("Wklej prawidłowy link HTTPS prowadzący do pliku.")


class HttpsRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        https_url(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def receive_with_windows_curl(url: str, partial: Path, work: Work, label: str, offset: int) -> str | None:
    curl = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "curl.exe"
    if not curl.is_file():
        raise AppError("Nie można uruchomić obsługi HTTPS. Sprawdź instalację Shortowni.")
    with TemporaryDirectory(dir=partial.parent) as directory:
        headers_path = Path(directory) / "headers.txt"
        args = [str(curl), "--disable", "--silent", "--show-error", "--fail", "--location", "--globoff",
                "--proto", "=https", "--proto-redir", "=https", "--max-redirs", "8", "--connect-timeout", "12",
                "--speed-limit", "1", "--speed-time", "20", "--header", "Accept-Encoding: identity",
                "--user-agent", "Shortownia/1.0", "--output", str(partial), "--dump-header", str(headers_path),
                "--write-out", "%{http_code}"]
        if offset:
            args.extend(["--continue-at", str(offset)])
        args.extend(["--url", url])
        with work.process(args, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as process:
            last_size = -1
            while process.poll() is None:
                work.check()
                try:
                    size_mb = partial.stat().st_size // (1024 * 1024)
                except FileNotFoundError:
                    size_mb = 0
                if size_mb != last_size:
                    work.report(f"{label} · {size_mb} MB")
                    last_size = size_mb
                time.sleep(0.25)
            status = process.stdout.read().decode("ascii", errors="replace").strip()
            result = process.returncode
        if offset and (status == "416" or result == 33):
            partial.unlink(missing_ok=True)
            return receive_with_windows_curl(url, partial, work, label, 0)
        if status.isdigit() and int(status) >= 400:
            raise AppError(f"Serwer zwrócił błąd HTTP {status}. Sprawdź adres i dostęp do pliku.")
        if result == 23:
            raise AppError("Nie udało się zapisać pobieranego pliku. Sprawdź wolne miejsce i uprawnienia do folderu.")
        if result:
            raise AppError("Połączenie HTTPS zostało przerwane lub serwer jest niedostępny. Spróbuj ponownie.")
        blocks = headers_path.read_bytes().strip().split(b"\r\n\r\n")
        response_headers = BytesParser().parsebytes(blocks[-1].partition(b"\r\n")[2])
        if response_headers.get_content_type() in {"text/html", "application/xhtml+xml"}:
            raise AppError("Link otworzył stronę internetową. Użyj bezpośredniego adresu pliku.")
        return response_headers.get_filename()


def receive_with_urllib(opener, url, partial, work, label, offset):
    headers = {"User-Agent": "Shortownia/1.0", "Accept-Encoding": "identity"}
    if offset:
        headers["Range"] = f"bytes={offset}-"
    try:
        response = opener.open(urllib.request.Request(url, headers=headers), timeout=12)
    except urllib.error.HTTPError as error:
        if error.code != 416 or not offset:
            raise
        headers.pop("Range")
        offset = 0
        response = opener.open(urllib.request.Request(url, headers=headers), timeout=12)
    with response:
        if response.headers.get_content_type() in {"text/html", "application/xhtml+xml"}:
            raise AppError("Link otworzył stronę internetową. Użyj bezpośredniego adresu pliku.")
        if response.status == 206:
            content_range = response.headers.get("Content-Range", "")
            if not re.fullmatch(rf"bytes {offset}-\d+/\d+", content_range):
                raise AppError("Serwer zwrócił nieprawidłowy zakres pliku.")
        else:
            offset = 0
        size = response.headers.get("Content-Length", "")
        expected = int(size) if size.isdigit() else None
        if expected is not None and expected > shutil.disk_usage(partial.parent).free:
            raise AppError("Na dysku brakuje miejsca na pobierany plik.")
        done, percent = 0, -2
        with partial.open("ab" if offset else "wb") as file:
            while True:
                work.check()
                chunk = response.read(1024 * 1024)
                if not chunk:
                    break
                file.write(chunk)
                done += len(chunk)
                current = min(99, (offset + done) * 100 // (offset + expected)) if expected else -1
                if current != percent:
                    work.report(label, current)
                    percent = current
        if expected is not None and done != expected:
            raise AppError("Pobieranie zostało przerwane. Spróbuj ponownie.")
        return response.headers.get_filename()


def download(url: str, path: Path, work: Work, label: str, *, sha: str | None = None,
             resume=False) -> str | None:
    https_url(url)
    path.parent.mkdir(parents=True, exist_ok=True)
    partial = path.with_name(path.name + ".part")
    offset = partial.stat().st_size if resume and partial.is_file() else 0
    work.report(label)
    try:
        try:
            opener = urllib.request.build_opener(HttpsRedirect())
        except FileNotFoundError:
            if os.name != "nt":
                raise
            name = receive_with_windows_curl(url, partial, work, label, offset)
        else:
            name = receive_with_urllib(opener, url, partial, work, label, offset)
        if sha:
            digest = hashlib.sha256()
            work.report(f"Sprawdzanie pliku · {label}")
            with partial.open("rb") as file:
                for chunk in iter(lambda: file.read(4 * 1024 * 1024), b""):
                    work.check()
                    digest.update(chunk)
            if digest.hexdigest() != sha:
                partial.unlink()
                raise AppError("Pobrany plik nie przeszedł weryfikacji. Spróbuj ponownie.")
        work.check()
        partial.replace(path)
        return name
    except urllib.error.HTTPError as error:
        raise AppError(f"Serwer zwrócił błąd HTTP {error.code}. Sprawdź adres i dostęp do pliku.") from error
    except FileNotFoundError as error:
        raise AppError("Nie udało się otworzyć pliku potrzebnego do pobrania. Sprawdź instalację Shortowni.") from error
    except (urllib.error.URLError, socket.timeout, ConnectionError) as error:
        raise AppError("Połączenie zostało przerwane lub serwer jest niedostępny. Spróbuj ponownie.") from error
    finally:
        if not resume:
            partial.unlink(missing_ok=True)


class Assets:
    def __init__(self, root: Path):
        self.root = root
        self.recordings = recordings_directory(root)
        self.ffmpeg = root / "ffmpeg" / "ffmpeg.exe"
        self.ffprobe = root / "ffmpeg" / "ffprobe.exe"
        self.llama = root / "llama" / "llama-server.exe"
        self.whisper = root / "models" / "whisper-small"
        self.qwen = root / "models" / "qwen-4b.gguf"

    def ensure_media(self, work: Work) -> None:
        if self.ffmpeg.is_file() and self.ffprobe.is_file():
            return
        self._install(FFMPEG_URL, FFMPEG_SHA, self.ffmpeg.parent, "Pobieranie FFmpeg", work,
                      {"ffmpeg.exe", "ffprobe.exe"})

    def ensure_whisper(self, work: Work) -> None:
        for name in ("config.json", "tokenizer.json", "vocabulary.txt", "model.bin"):
            file = self.whisper / name
            if not file.is_file():
                download(f"{WHISPER_URL}/{name}", file, work, "Pobieranie Whisper (ok. 486 MB)",
                         sha=WHISPER_SHA if name == "model.bin" else None, resume=True)

    def ensure_ranker(self, work: Work) -> None:
        if not self.llama.is_file():
            self._install(LLAMA_URL, LLAMA_SHA, self.llama.parent, "Pobieranie silnika lokalnego AI", work)
        if not self.qwen.is_file():
            download(QWEN_URL, self.qwen, work, "Pobieranie modelu Qwen (ok. 2,5 GB)", sha=QWEN_SHA, resume=True)

    def _install(self, url: str, digest: str, target: Path, label: str, work: Work,
                 keep: set[str] | None = None) -> None:
        self.root.mkdir(parents=True, exist_ok=True)
        archive = self.root / f"{target.name}.zip"
        if not archive.is_file():
            download(url, archive, work, label, sha=digest, resume=True)
        work.report(f"Instalowanie · {target.name}")
        with TemporaryDirectory(dir=self.root) as temp, ZipFile(archive) as files:
            staging = Path(temp) / "runtime"
            staging.mkdir()
            for member in files.infolist():
                work.check()
                name = Path(member.filename).name
                if member.is_dir() or (keep is not None and name not in keep):
                    continue
                if keep is None and Path(name).suffix.lower() not in {".dll", ".exe", ".txt", ".md"}:
                    continue
                with files.open(member) as source, (staging / name).open("wb") as output:
                    shutil.copyfileobj(source, output)
            required = keep if keep is not None else {"llama-server.exe"}
            if not all((staging / name).is_file() for name in required):
                raise AppError(f"Paczka {target.name} jest niekompletna.")
            work.check()
            target.mkdir(exist_ok=True)
            # Publish the entry point after its DLLs are in place.
            for item in sorted(staging.iterdir(), key=lambda path: path.name == "llama-server.exe"):
                item.replace(target / item.name)
        archive.unlink(missing_ok=True)

    def import_link(self, url: str, work: Work):
        from .youtube import import_youtube, is_youtube

        parsed = https_url(url)
        if is_youtube(url):
            return import_youtube(self, url, work)
        self.ensure_media(work)
        self.recordings.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(prefix="download-", dir=self.root) as directory:
            path = Path(directory) / "video.mp4"
            name = download(url, path, work, "Pobieranie nagrania")
            web_name = name or urllib.parse.unquote(parsed.path.rsplit("/", 1)[-1])
            title = Path(web_name).stem.strip() or "Nagranie z linku"
            project = inspect_video(self.ffprobe, path, work, title)
            work.check()
            destination = self.recordings / f"{uuid4().hex}.mp4"
            path.replace(destination)
            project.source = str(destination)
            return project
