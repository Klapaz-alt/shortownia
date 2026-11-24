import http.client
import json
import logging
import mimetypes
import os
import re
import secrets
import threading
import urllib.parse
import webbrowser
from dataclasses import asdict
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from .ai import analyze, plan_visuals
from .assets import Assets
from .cloudflare import Cloudflare
from .core import AppError, Cancelled, Clip, Library, Work, data_directory
from .generation import generate_scene
from . import studio
from .media import CAPTION_STYLES, caption_groups, captions_for, export_clips, inspect_video, render
from .motion import GENERATED_DIRECTORY
from .visuals import validate_visuals


WEB = Path(__file__).with_name("web")


class BrowserApp:
    def __init__(self, root: Path):
        self.root = root
        self.library = Library(root)
        self.assets = Assets(root)
        self.cloudflare = Cloudflare.from_environment()
        self.guard = threading.RLock()
        self.token = secrets.token_urlsafe(32)
        self.instance = uuid4().hex
        self.temp = TemporaryDirectory(prefix="web-preview-", dir=root)
        self.previews: dict[str, Path] = {}
        self.thread: threading.Thread | None = None
        self.work: Work | None = None
        self.job = {"id": "", "running": False, "message": "Gotowe", "percent": -1,
                    "error": "", "result": None, "kind": "", "project_id": ""}

    def idle(self):
        if self.job["running"]:
            raise AppError("Poczekaj na zakończenie bieżącej operacji lub ją anuluj.")

    def begin(self, kind: str, project_id: str = "") -> Work:
        with self.guard:
            self.idle()
            self.job = {"id": uuid4().hex, "running": True, "message": "Przygotowywanie…", "percent": -1,
                        "error": "", "result": None, "kind": kind, "project_id": project_id}
            self.work = Work(self.progress)
            return self.work

    def progress(self, message, percent):
        with self.guard:
            self.job.update(message=message, percent=percent)

    def finish(self, result=None, error="", cancelled=False):
        with self.guard:
            self.job.update(running=False, error=error, result=result,
                            message="Anulowano operację" if cancelled else (error or "Gotowe"))
            self.work = None

    def start(self, kind, project_id, operation):
        work = self.begin(kind, project_id)

        def execute():
            try:
                result = operation(work)
                self.finish(result)
            except Cancelled:
                self.finish(cancelled=True)
            except AppError as error:
                self.finish(error=str(error))
            except Exception:
                logging.exception("Błąd zadania przeglądarkowego")
                self.finish(error="Operacja została przerwana przez błąd aplikacji. Szczegóły zapisano w shortownia.log.")

        self.thread = threading.Thread(target=execute, daemon=True)
        self.thread.start()

    def project(self, project_id):
        return self.library.load(project_id)

    def describe(self, project):
        groups = caption_groups(project.transcript)
        clips = []
        for clip in project.clips:
            clips.append({**asdict(clip), "cues": [asdict(cue) for cue in captions_for(clip, project.transcript, groups=groups)]})
        folder = self.root / "exports" / project.id
        completed = []
        for path in folder.glob("*.mp4"):
            if path.name.startswith("."):
                continue
            try:
                info = path.stat()
            except FileNotFoundError:
                continue
            if info.st_size > 0:
                completed.append((info.st_mtime, path))
        exports = [{"name": path.name, "url": f"/media/export/{project.id}/{urllib.parse.quote(path.name)}"}
                   for _, path in sorted(completed, reverse=True)]
        return {"id": project.id, "title": project.title, "duration": project.duration,
                "has_audio": project.has_audio, "language": project.language,
                "has_transcript": project.transcript is not None, "suggestions_done": project.suggestions_done,
                "source_exists": Path(project.source).is_file(), "clips": clips, "exports": exports}

    def import_file(self, path, title, work):
        self.assets.ensure_media(work)
        project = inspect_video(self.assets.ffprobe, path, work, title)
        work.check()
        target = self.assets.recordings / (uuid4().hex + path.suffix)
        path.replace(target)
        project.source = str(target)
        try:
            self.library.save_project(project)
        except BaseException:
            target.unlink(missing_ok=True)
            raise
        return {"project_id": project.id}


class LocalServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, app):
        self.app = app
        super().__init__(("127.0.0.1", 0), Handler)
        self.origin = f"http://127.0.0.1:{self.server_port}"


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *_args):
        pass

    def reply(self, status, payload):
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def end_headers(self):
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy", "default-src 'self'; script-src 'self'; style-src 'self'; "
                         "img-src 'self' data:; media-src 'self' blob:; connect-src 'self'; frame-ancestors 'none'")
        super().end_headers()

    def allowed(self, write=False):
        if self.headers.get("Host") != self.server.origin.removeprefix("http://"):
            return False
        origin = self.headers.get("Origin")
        if origin and origin != self.server.origin:
            return False
        if self.headers.get("Sec-Fetch-Site") == "cross-site":
            return False
        return not write or secrets.compare_digest(self.headers.get("X-Shortownia-Token", ""), self.server.app.token)

    def body(self):
        size = int(self.headers.get("Content-Length", "0"))
        if not 0 < size <= 1_000_000:
            raise AppError("Nieprawidłowa wielkość żądania.")
        data = json.loads(self.rfile.read(size))
        if not isinstance(data, dict):
            raise AppError("Nieprawidłowe dane żądania.")
        return data

    def do_HEAD(self):
        self.do_GET()

    def do_GET(self):
        try:
            if not self.allowed():
                self.send_error(HTTPStatus.FORBIDDEN)
                return
            app = self.server.app
            url = urllib.parse.urlsplit(self.path)
            path = urllib.parse.unquote(url.path)
            if path == "/api/state":
                with app.guard:
                    self.reply(200, {"token": app.token, "instance": app.instance,
                                     "cloudflare_available": app.cloudflare is not None,
                                     "projects": [{"id": key, "title": title} for key, title in app.library.list()],
                                     "job": dict(app.job)})
            elif path == "/api/library":
                entries = app.library.recordings()
                for entry in entries:
                    source = Path(entry["source"])
                    entry["filename"] = source.name
                    entry["source_exists"] = source.is_file()
                self.reply(200, {"folder": str(app.assets.recordings), "recordings": entries})
            elif match := re.fullmatch(r"/api/project/([a-f0-9]{32})/studio", path):
                with app.guard:
                    project = app.project(match[1])
                    clip_id = urllib.parse.parse_qs(url.query).get("clip", [None])[0]
                    clip = self.clip(project, clip_id) if clip_id else None
                    self.reply(200, studio.public(app, project.id, project=project, clip=clip))
            elif path.startswith("/api/project/"):
                with app.guard:
                    self.reply(200, app.describe(app.project(path.rsplit("/", 1)[1])))
            elif path in ("/", "/app.js", "/style.css"):
                self.file(WEB / ("index.html" if path == "/" else path[1:]))
            elif path.startswith("/media/source/"):
                self.file(app.library.source(path.rsplit("/", 1)[1]))
            elif path.startswith("/media/preview/"):
                target = app.previews.get(path.rsplit("/", 1)[1])
                if not target:
                    self.send_error(404)
                    return
                self.file(target)
            elif match := re.fullmatch(r"/media/export/([a-f0-9]{32})/([^/\\]+\.mp4)", path):
                self.file(app.root / "exports" / match[1] / match[2], attachment=True)
            else:
                self.send_error(404)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            pass
        except (AppError, FileNotFoundError) as error:
            self.reply(404, {"error": str(error)})

    def file(self, path: Path, attachment=False):
        if not path.is_file():
            raise AppError("Plik jest niedostępny.")
        size = path.stat().st_size
        start, end = 0, size - 1
        requested = self.headers.get("Range")
        if requested:
            match = re.fullmatch(r"bytes=(\d*)-(\d*)", requested)
            if match and (match[1] or match[2]):
                start = int(match[1]) if match[1] else max(0, size - int(match[2]))
                end = min(size - 1, int(match[2])) if match[1] and match[2] else size - 1
            else:
                start = size
            if start >= size or end < start:
                self.send_response(416)
                self.send_header("Content-Range", f"bytes */{size}")
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
        self.send_response(206 if requested else 200)
        content_type = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        self.send_header("Content-Type", content_type + ("; charset=utf-8" if content_type.startswith("text/") else ""))
        self.send_header("Content-Length", str(end - start + 1))
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Cache-Control", "no-store")
        if requested:
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        if attachment:
            self.send_header("Content-Disposition", f"attachment; filename*=UTF-8''{urllib.parse.quote(path.name)}")
        self.end_headers()
        if self.command == "HEAD":
            return
        with path.open("rb") as source:
            source.seek(start)
            remaining = end - start + 1
            while remaining > 0:
                data = source.read(min(512 * 1024, remaining))
                if not data:
                    break
                self.wfile.write(data)
                remaining -= len(data)

    def do_POST(self):
        try:
            if not self.allowed(write=True):
                self.send_error(HTTPStatus.FORBIDDEN)
                return
            app = self.server.app
            route = urllib.parse.urlsplit(self.path).path
            if route == "/api/upload":
                self.upload()
                return
            if route == "/api/cancel":
                with app.guard:
                    work = app.work
                if work:
                    work.cancel()
                self.reply(200, {})
                return
            if route == "/api/shutdown":
                if app.work:
                    app.work.cancel()
                self.reply(200, {})
                threading.Thread(target=self.server.shutdown, daemon=True).start()
                return
            data = self.body()
            if route == "/api/library/open-folder":
                try:
                    os.startfile(str(app.assets.recordings))
                except (OSError, AttributeError) as error:
                    raise AppError("Nie udało się otworzyć folderu długich nagrań.") from error
                self.reply(200, {})
                return
            with app.guard:
                if route == "/api/link":
                    detailed, provider = self.analysis_mode(data)

                    def import_link(work):
                        from .youtube import is_youtube

                        url = str(data.get("url", ""))
                        project = app.assets.import_link(url, work)
                        try:
                            app.library.save_project(project)
                        except BaseException:
                            Path(project.source).unlink(missing_ok=True)
                            raise
                        with app.guard:
                            app.job["project_id"] = project.id
                        result = {"project_id": project.id}
                        if is_youtube(url):
                            result["count"] = analyze(app.assets, app.library, project, work, detailed=detailed,
                                                      commit_guard=app.guard, cloudflare=provider)
                        return result
                    app.start("import", "", import_link)
                elif match := re.fullmatch(r"/api/project/([a-f0-9]{32})/(studio|studio-plan|clips|save|analyze|visuals|generate|preview|export)", route):
                    action = match[2]
                    if action not in ("clips", "save"):
                        app.idle()
                    project = app.project(match[1])
                    if action == "studio-plan":
                        clip = self.clip(project, data.get("id"))
                        if clip.id not in studio.load(app, project.id)["clip_ids"]:
                            raise AppError("Wybierz klip w Studio.")
                        if studio.codex_checkout(app.root) is None:
                            raise AppError("Plan Codex wymaga zalogowanego Codex CLI i podłączonego repozytorium.")
                        app.start("studio-plan", project.id, lambda work: studio.plan_picture(app, project, clip, work))
                    elif action == "studio":
                        if data.get("undo") is True:
                            studio.undo(app, project)
                            self.reply(200, studio.public(app, project.id))
                            return
                        ids = data.get("clip_ids")
                        studio.selection(app, project, ids)
                        message = data.get("message", "")
                        if not isinstance(message, str) or len(message) > 8000:
                            raise AppError("Polecenie może mieć do 8000 znaków.")
                        if message.strip():
                            targets = data.get("target_ids", ids)
                            if not isinstance(targets, list) or not targets or not set(targets) <= set(ids):
                                raise AppError("Polecenie musi dotyczyć klipów w Studio.")
                            if studio.codex_checkout(app.root) is None:
                                raise AppError("Studio wymaga zalogowanego Codex CLI i pliku codex-repository.txt.")
                            app.start("studio", project.id, lambda work: studio.execute(
                                app, project.id, targets, message.strip(), work, self.update_clip))
                        else:
                            self.reply(200, studio.public(app, project.id))
                            return
                    elif action == "clips":
                        start = int(data.get("start", 0))
                        start = max(0, min(start, project.duration - 100))
                        if project.duration < 100:
                            raise AppError("Nagranie jest zbyt krótkie.")
                        clip = Clip(f"Klip {len(project.clips) + 1}", start, min(start + 30_000, project.duration))
                        project.clips.append(clip)
                        app.library.save_clips(project)
                        self.reply(200, {"clip_id": clip.id})
                        return
                    if action == "save":
                        if app.job["running"] and app.job["kind"] == "studio":
                            raise AppError("Poczekaj na zakończenie montażu w Studio.")
                        clip = self.clip(project, data.get("id"))
                        self.update_clip(clip, data, project.duration)
                        app.library.save_clips(project)
                        self.reply(200, app.describe(project))
                        return
                    if action == "analyze":
                        detailed, provider = self.analysis_mode(data)
                        language = data.get("language", "pl")
                        if language not in ("pl", "auto"):
                            raise AppError("Wybierz obsługiwany język.")
                        if project.transcript is None:
                            project.language = language
                            app.library.save_project(project)
                        app.start("analyze", project.id,
                                  lambda work: {"count": analyze(app.assets, app.library, project, work, detailed=detailed,
                                                                 commit_guard=app.guard, cloudflare=provider)})
                    elif action == "visuals":
                        clip = self.clip(project, data.get("id"))
                        app.start("visuals", project.id, lambda work: {
                            "visuals_added": plan_visuals(app.assets, app.library, project, clip, work,
                                                          commit_guard=app.guard), "clip_id": clip.id,
                        })
                    elif action == "generate":
                        clip = self.clip(project, data.get("id"))
                        def generate(work):
                            generate_scene(app.assets, app.library, project, clip, work, commit_guard=app.guard)
                            return {"clip_id": clip.id}
                        app.start("generate", project.id, generate)
                    elif action == "preview":
                        clip = self.clip(project, data.get("id"))
                        def preview(work):
                            app.assets.ensure_media(work)
                            key = uuid4().hex + ".mp4"
                            target = Path(app.temp.name) / key
                            render(app.assets.ffmpeg, project, clip, target, work, preview=True, preview_width=540,
                                   generated_dir=app.root / GENERATED_DIRECTORY, label="Tworzenie pionowego podglądu")
                            app.previews[key] = target
                            return {"url": "/media/preview/" + key, "clip_id": clip.id}
                        app.start("preview", project.id, preview)
                    elif action == "export":
                        selected = self.clip(project, data["id"]) if "id" in data else None
                        if selected is None and not any(clip.approved for clip in project.clips):
                            raise AppError("Zatwierdź przynajmniej jeden klip do eksportu.")
                        def export(work):
                            app.assets.ensure_media(work)
                            folder = app.root / "exports" / project.id
                            folder.mkdir(parents=True, exist_ok=True)
                            outputs = export_clips(app.assets.ffmpeg, project, folder, work, selected=selected,
                                                   generated_dir=app.root / GENERATED_DIRECTORY)
                            return {"count": len(outputs)}
                        app.start("export", project.id, export)
                else:
                    self.send_error(404)
                    return
            self.reply(202, {})
        except (AppError, ValueError, TypeError, KeyError) as error:
            self.reply(400, {"error": str(error) or "Nieprawidłowe dane."})
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            pass
        except Exception:
            logging.exception("Błąd żądania przeglądarkowego")
            self.reply(500, {"error": "Operacja nie powiodła się. Spróbuj ponownie."})

    def analysis_mode(self, data):
        mode = data.get("mode", "standard")
        if mode not in ("standard", "detailed", "cloudflare"):
            raise AppError("Wybierz tryb analizy.")
        if mode == "cloudflare":
            provider = self.server.app.cloudflare
            if provider is None:
                raise AppError("Cloudflare wymaga skonfigurowania konta i tokenu Workers AI.")
            return True, provider
        return mode == "detailed", None

    @staticmethod
    def clip(project, clip_id):
        clip = next((clip for clip in project.clips if clip.id == clip_id), None)
        if not clip:
            raise AppError("Nie znaleziono klipu.")
        return clip

    @staticmethod
    def update_clip(clip, data, duration):
        start, end = data.get("start"), data.get("end")
        if type(start) is not int or type(end) is not int or not 0 <= start <= end - 100 or end > duration:
            raise AppError("Wybierz co najmniej 0,1 s w obrębie nagrania.")
        if data.get("framing") not in ("crop", "fit"):
            raise AppError("Nieprawidłowy tryb kadrowania.")
        horizontal = data.get("horizontal")
        if type(horizontal) is not int or not 0 <= horizontal <= 100:
            raise AppError("Przesunięcie kadru musi być w zakresie 0–100.")
        if type(data.get("captions")) is not bool or type(data.get("approved")) is not bool:
            raise AppError("Nieprawidłowe ustawienia klipu.")
        style = data.get("caption_style", clip.caption_style)
        if style not in CAPTION_STYLES:
            raise AppError("Wybierz dostępny styl napisów.")
        caption_x = data.get("caption_x", clip.caption_x)
        caption_y = data.get("caption_y", clip.caption_y)
        if not (type(caption_x) in (int, float) and 25 <= caption_x <= 75 and
                type(caption_y) in (int, float) and 15 <= caption_y <= 90):
            raise AppError("Ustaw położenie napisów w dostępnym obszarze kadru.")
        edits = data.get("edits", {})
        if not isinstance(edits, dict) or not all(isinstance(k, str) and isinstance(v, str) and len(v) <= 2000
                                                 for k, v in edits.items()):
            raise AppError("Nieprawidłowa treść napisów.")
        title = data.get("title")
        if not isinstance(title, str):
            raise AppError("Podaj tytuł klipu.")
        visuals = validate_visuals(data["visuals"], duration) if "visuals" in data else clip.visuals
        dynamic = data.get("dynamic", clip.dynamic)
        if type(dynamic) is not bool:
            raise AppError("Nieprawidłowy tryb montażu.")
        clip.start, clip.end = start, end
        clip.title = title.strip()[:100] or "Klip"
        clip.framing, clip.horizontal = data["framing"], horizontal
        clip.captions, clip.approved, clip.edits = data["captions"], data["approved"], edits
        clip.caption_style = style
        clip.caption_x, clip.caption_y = caption_x, caption_y
        clip.visuals = visuals
        clip.dynamic = dynamic

    def upload(self):
        app = self.server.app
        size = int(self.headers.get("Content-Length", "0"))
        name = urllib.parse.unquote(self.headers.get("X-File-Name", "nagranie.mp4"))
        if size <= 0 or Path(name).suffix.lower() not in (".mp4", ".mov"):
            raise AppError("Wybierz plik MP4 lub MOV.")
        work = app.begin("import")
        committed = False
        try:
            with TemporaryDirectory(prefix="upload-", dir=app.root) as directory:
                staged = Path(directory) / ("video" + Path(name).suffix.lower())
                self.connection.settimeout(30)
                received, previous = 0, -1
                with staged.open("wb") as output:
                    while received < size:
                        work.check()
                        chunk = self.rfile.read(min(size - received, 512 * 1024))
                        if not chunk:
                            raise AppError("Przerwano kopiowanie pliku. Spróbuj ponownie.")
                        output.write(chunk)
                        received += len(chunk)
                        percent = received * 100 // size
                        if percent != previous:
                            work.report("Kopiowanie filmu do lokalnego projektu", percent)
                            previous = percent
                result = app.import_file(staged, Path(name).stem, work)
            committed = True
            app.finish(result)
            self.reply(200, result)
        except BaseException as error:
            if not committed:
                app.finish(error=str(error), cancelled=isinstance(error, Cancelled))
            raise


def run(open_browser=True):
    from PySide6.QtCore import QLockFile

    root = data_directory().resolve()
    root.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(filename=root / "shortownia.log", encoding="utf-8", level=logging.WARNING)
    record = root / "web-server.json"
    try:
        previous = json.loads(record.read_text(encoding="utf-8"))
        port = int(previous["port"])
        connection = http.client.HTTPConnection("127.0.0.1", port, timeout=2)
        try:
            connection.request("GET", "/api/state")
            with connection.getresponse() as response:
                running = json.load(response) if response.status == 200 else {}
        finally:
            connection.close()
        if running["instance"] == previous["instance"]:
            if open_browser:
                webbrowser.open(f"http://127.0.0.1:{port}")
            return 0
    except (OSError, http.client.HTTPException, ValueError, KeyError):
        pass
    lock = QLockFile(str(root / "editor.lock"))
    lock.setStaleLockTime(0)
    if not lock.tryLock(0):
        from PySide6.QtWidgets import QApplication, QMessageBox
        application = QApplication([])
        QMessageBox.information(None, "Shortownia", "Zamknij poprzednie okno Shortowni i uruchom wersję przeglądarkową ponownie.")
        return 1
    app = BrowserApp(root)
    server = LocalServer(app)
    record.write_text(json.dumps({"port": server.server_port, "instance": app.instance}), encoding="utf-8")
    if open_browser:
        webbrowser.open(server.origin)
    try:
        server.serve_forever(poll_interval=0.2)
    finally:
        server.server_close()
        if app.work:
            app.work.cancel()
        if app.thread:
            app.thread.join(timeout=15)
        app.temp.cleanup()
        record.unlink(missing_ok=True)
        lock.unlock()
    return 0
