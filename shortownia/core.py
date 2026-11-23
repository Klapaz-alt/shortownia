from __future__ import annotations

import json
import os
import sqlite3
import subprocess
import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import asdict, dataclass, field
from pathlib import Path
from uuid import uuid4

from .workload import limit_process


class AppError(Exception):
    """An error with a message that can be shown in the editor."""


class Cancelled(Exception):
    pass


def data_directory() -> Path:
    override = os.environ.get("SHORTOWNIA_DATA_DIR")
    return Path(override) if override else Path(os.environ.get("LOCALAPPDATA", Path.home())) / "Shortownia"


def recordings_directory(root: Path) -> Path:
    return root / "Długie nagrania"


def clock(ms: int) -> str:
    hours, remainder = divmod(ms // 1000, 3600)
    minutes, seconds = divmod(remainder, 60)
    return f"{hours:02}:{minutes:02}:{seconds:02}"


@dataclass
class Cue:
    start: int
    end: int
    text: str


@dataclass
class Transcript:
    language: str
    segments: list[Cue]
    words: list[Cue]

    @classmethod
    def from_data(cls, data: dict) -> "Transcript":
        return cls(data["language"], [Cue(**item) for item in data["segments"]],
                   [Cue(**item) for item in data["words"]])


@dataclass
class Visual:
    start: int
    end: int
    mode: str
    kind: str
    title: str
    items: list[str] = field(default_factory=list)
    asset_id: str = ""


@dataclass
class Clip:
    title: str
    start: int
    end: int
    reason: str = ""
    framing: str = "crop"
    horizontal: int = 50
    captions: bool = True
    edits: dict[str, str] = field(default_factory=dict)
    approved: bool = False
    id: str = field(default_factory=lambda: uuid4().hex)
    caption_style: str = "classic"
    caption_x: float = 50
    caption_y: float = 85.5
    visuals: list[Visual] = field(default_factory=list)
    dynamic: bool = False

    @classmethod
    def from_data(cls, data: dict) -> "Clip":
        return cls(**{**data, "visuals": [Visual(**item) for item in data.get("visuals", [])]})


@dataclass
class Project:
    title: str
    source: str
    duration: int
    has_audio: bool
    id: str = field(default_factory=lambda: uuid4().hex)
    language: str = "pl"
    transcript: Transcript | None = None
    suggestions_done: bool = False
    clips: list[Clip] = field(default_factory=list)


class Library:
    def __init__(self, root: Path):
        root.mkdir(parents=True, exist_ok=True)
        self.path = root / "projects.sqlite3"
        with self.connect() as database:
            database.executescript("""
                CREATE TABLE IF NOT EXISTS projects (
                    id TEXT PRIMARY KEY, title TEXT NOT NULL, source TEXT NOT NULL,
                    duration INTEGER NOT NULL, has_audio INTEGER NOT NULL,
                    language TEXT NOT NULL, transcript TEXT, suggestions_done INTEGER NOT NULL DEFAULT 0,
                    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                );
                CREATE TABLE IF NOT EXISTS clips (
                    id TEXT PRIMARY KEY, project_id TEXT NOT NULL REFERENCES projects(id),
                    position INTEGER NOT NULL, data TEXT NOT NULL
                );
            """)
            folder = recordings_directory(root)
            folder.mkdir(exist_ok=True)
            legacy = (root / "sources").resolve()
            for row in database.execute("SELECT DISTINCT source FROM projects").fetchall():
                source = Path(row["source"])
                if not source.is_absolute() or source.parent != legacy:
                    continue
                destination = folder / source.name
                if source.is_file():
                    if destination.exists():
                        continue
                    source.rename(destination)
                elif not destination.is_file():
                    continue
                # Also repairs the database if a previous launch stopped just after the rename.
                database.execute("UPDATE projects SET source = ? WHERE source = ?", (str(destination), row["source"]))

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        database = sqlite3.connect(self.path)
        database.row_factory = sqlite3.Row
        database.execute("PRAGMA foreign_keys = ON")
        try:
            with database:
                yield database
        finally:
            database.close()

    def list(self) -> list[tuple[str, str]]:
        with self.connect() as database:
            return [(row["id"], row["title"]) for row in database.execute(
                "SELECT id, title FROM projects ORDER BY updated_at DESC, rowid DESC")]

    def recordings(self) -> list[dict]:
        with self.connect() as database:
            return [dict(row) for row in database.execute("""
                SELECT id, title, duration, source, suggestions_done,
                    transcript IS NOT NULL AS has_transcript,
                    (SELECT COUNT(*) FROM clips WHERE project_id = projects.id) AS clip_count
                FROM projects ORDER BY updated_at DESC, rowid DESC
            """)]

    def source(self, project_id: str) -> Path:
        with self.connect() as database:
            row = database.execute("SELECT source FROM projects WHERE id = ?", (project_id,)).fetchone()
        if row is None:
            raise AppError("Nie znaleziono projektu.")
        return Path(row["source"])

    def load(self, project_id: str) -> Project:
        with self.connect() as database:
            row = database.execute("SELECT * FROM projects WHERE id = ?", (project_id,)).fetchone()
            if row is None:
                raise AppError("Nie znaleziono projektu.")
            clips = database.execute(
                "SELECT data FROM clips WHERE project_id = ? ORDER BY position", (project_id,)).fetchall()
        return Project(row["title"], row["source"], row["duration"], bool(row["has_audio"]),
                       row["id"], row["language"],
                       Transcript.from_data(json.loads(row["transcript"])) if row["transcript"] else None,
                       bool(row["suggestions_done"]), [Clip.from_data(json.loads(clip["data"])) for clip in clips])

    def save_project(self, project: Project) -> None:
        with self.connect() as database:
            database.execute("""
                INSERT INTO projects (id,title,source,duration,has_audio,language,transcript,suggestions_done)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET source=excluded.source, language=excluded.language,
                    transcript=excluded.transcript, suggestions_done=excluded.suggestions_done,
                    updated_at=CURRENT_TIMESTAMP
            """, (project.id, project.title, project.source, project.duration, project.has_audio, project.language,
                  json.dumps(asdict(project.transcript), ensure_ascii=False) if project.transcript else None,
                  project.suggestions_done))

    def save_clips(self, project: Project, suggestions_done: bool | None = None) -> None:
        with self.connect() as database:
            database.execute("DELETE FROM clips WHERE project_id = ?", (project.id,))
            database.executemany("INSERT INTO clips VALUES (?, ?, ?, ?)", [
                (clip.id, project.id, position, json.dumps(asdict(clip), ensure_ascii=False))
                for position, clip in enumerate(project.clips)
            ])
            if suggestions_done is not None:
                database.execute("UPDATE projects SET suggestions_done = ? WHERE id = ?",
                                 (suggestions_done, project.id))
            database.execute("UPDATE projects SET updated_at = CURRENT_TIMESTAMP WHERE id = ?", (project.id,))


class Work:
    def __init__(self, report: Callable[[str, int], None] = lambda _label, _percent: None):
        self._report = report
        self._cancelled = threading.Event()
        self._lock = threading.Lock()
        self._processes: set[subprocess.Popen] = set()

    def report(self, label: str, percent: int = -1) -> None:
        self.check()
        self._report(label, percent)

    def check(self) -> None:
        if self._cancelled.is_set():
            raise Cancelled()

    def cancel(self) -> None:
        self._cancelled.set()
        with self._lock:
            for process in self._processes:
                if process.poll() is None:
                    self.stop_process(process)

    @staticmethod
    def stop_process(process) -> None:
        try:
            if os.name == "nt":
                subprocess.run(["taskkill.exe", "/PID", str(process.pid), "/T", "/F"],
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                               creationflags=subprocess.CREATE_NO_WINDOW, timeout=5)
            if process.poll() is None:
                process.kill()
        except (OSError, subprocess.TimeoutExpired):
            if process.poll() is None:
                process.kill()

    @contextmanager
    def process(self, args: list[str], *, stdin=subprocess.DEVNULL, **kwargs) -> Iterator[subprocess.Popen]:
        with self._lock:
            self.check()
            default_flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
            default_flags |= getattr(subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0)
            process = subprocess.Popen(args, stdin=stdin,
                                       creationflags=default_flags, **kwargs)
            self._processes.add(process)
        try:
            limit_process(process.pid)
            yield process
            self.check()
        finally:
            try:
                if process.poll() is None:
                    self.stop_process(process)
                process.wait()
            finally:
                for pipe in (process.stdout, process.stderr):
                    if pipe is not None:
                        pipe.close()
                with self._lock:
                    self._processes.discard(process)
