import logging
import re
import sqlite3
from collections.abc import Callable
from dataclasses import asdict
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from PySide6.QtCore import QLockFile, Qt, QThread, QUrl, Signal
from PySide6.QtGui import QCloseEvent
from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
from PySide6.QtMultimediaWidgets import QVideoWidget
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout, QFrame, QHBoxLayout,
    QHeaderView, QInputDialog,
    QLabel, QLineEdit, QListWidget, QListWidgetItem, QMainWindow, QMessageBox, QProgressBar, QPushButton,
    QScrollArea, QSlider, QSplitter, QStackedLayout, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

from .ai import analyze, plan_visuals
from .assets import Assets
from .core import AppError, Cancelled, Clip, Library, Project, Visual, Work, clock, data_directory
from .generation import generate_scene
from .media import captions_for, export_clips, inspect_video, render
from .motion import GENERATED_DIRECTORY
from .style import STYLE
from .visuals import GENERATED_KIND_LABEL, MAX_VISUAL_ITEM, MAX_VISUAL_TITLE, MAX_VISUALS, VISUAL_KINDS, VISUAL_MODES, validate_visuals


def precise_time(ms: int) -> str:
    return f"{clock(ms)}.{ms % 1000:03d}"


def parse_time(text: str) -> int:
    match = re.fullmatch(r"(?:(\d+):)?(?:(\d+):)?(\d+)(?:[.,](\d{1,3}))?", text.strip())
    if not match:
        raise AppError("Wpisz czas w sekundach lub w formacie GG:MM:SS.mmm.")
    first, second, seconds, fraction = match.groups()
    if second is None:
        hours, minutes = 0, int(first or 0)
    else:
        hours, minutes = int(first), int(second)
    return ((hours * 60 + minutes) * 60 + int(seconds)) * 1000 + int((fraction or "").ljust(3, "0"))


def label(text: str, role: str = "quiet") -> QLabel:
    widget = QLabel(text)
    widget.setObjectName(role)
    widget.setTextFormat(Qt.TextFormat.PlainText)
    return widget


def button(text: str, action, role: str = "") -> QPushButton:
    widget = QPushButton(text)
    widget.setObjectName(role)
    widget.clicked.connect(action)
    return widget


def panel() -> tuple[QFrame, QVBoxLayout]:
    frame = QFrame()
    frame.setObjectName("panel")
    layout = QVBoxLayout(frame)
    layout.setContentsMargins(14, 14, 14, 14)
    layout.setSpacing(10)
    return frame, layout


class Task(QThread):
    progress = Signal(str, int)

    def __init__(self, operation: Callable, parent: QWidget):
        super().__init__(parent)
        self.operation = operation
        self.work = Work(self.progress.emit)
        self.value = None
        self.error = ""
        self.cancelled = False

    def run(self):
        try:
            self.value = self.operation(self.work)
        except Cancelled:
            self.cancelled = True
        except AppError as error:
            self.error = str(error)
        except Exception:
            logging.exception("Błąd podczas wykonywania zadania")
            self.error = "Nie udało się ukończyć operacji. Sprawdź plik i wolne miejsce, a następnie spróbuj ponownie."


class Window(QMainWindow):
    def __init__(self, root: Path):
        super().__init__()
        self.library = Library(root)
        self.assets = Assets(root)
        self.preview_directory = TemporaryDirectory(prefix="preview-", dir=root, ignore_cleanup_errors=True)
        self.project: Project | None = None
        self.clip: Clip | None = None
        self.task: Task | None = None
        self.task_callback = None
        self.after_task = None
        self.loading = False
        self.preview_path: Path | None = None
        self.preview_mode = False
        self.source_position = 0
        self.pending_seek: int | None = None
        self.close_after_task = False
        self.setWindowTitle("Shortownia")
        self.setMinimumSize(930, 640)
        screen = self.screen().availableGeometry()
        self.resize(min(1180, screen.width() - 30), min(800, screen.height() - 50))
        shell = QWidget()
        shell.setObjectName("shell")
        self.setCentralWidget(shell)
        layout = QVBoxLayout(shell)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self.build_header())

        self.body = QWidget()
        body_layout = QHBoxLayout(self.body)
        body_layout.setContentsMargins(16, 16, 16, 16)
        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.setChildrenCollapsible(False)
        splitter.setHandleWidth(12)
        splitter.addWidget(self.build_projects())
        splitter.addWidget(self.build_viewer())
        splitter.addWidget(self.build_editor())
        splitter.setSizes([244, 562, 318])
        splitter.setStretchFactor(1, 1)
        body_layout.addWidget(splitter)
        layout.addWidget(self.body, 1)
        layout.addWidget(self.build_footer())

        self.player = QMediaPlayer(self)
        self.audio = QAudioOutput(self)
        self.player.setAudioOutput(self.audio)
        self.player.setVideoOutput(self.video)
        self.player.positionChanged.connect(self.play_position)
        self.player.mediaStatusChanged.connect(self.media_status)
        self.player.playbackStateChanged.connect(self.play_state)
        self.player.errorOccurred.connect(self.playback_error)
        self.refresh_projects()

    def build_header(self) -> QFrame:
        frame = QFrame()
        frame.setObjectName("top")
        row = QHBoxLayout(frame)
        row.setContentsMargins(20, 12, 20, 12)
        row.setSpacing(10)
        row.addWidget(label("Shortownia", "brand"))
        row.addSpacing(5)
        row.addWidget(label("Przetwarzanie lokalne"))
        row.addStretch()
        self.link_button = button("Z linku", self.add_link)
        self.file_button = button("Z dysku", self.add_file, "primary")
        self.file_button.setToolTip("Otwórz długie nagranie z dysku")
        self.link_button.setToolTip("Pobierz z bezpośredniego linku HTTPS do pliku")
        row.addWidget(self.link_button)
        row.addWidget(self.file_button)
        return frame

    def build_projects(self) -> QWidget:
        frame, layout = panel()
        frame.setMinimumWidth(202)
        layout.addWidget(label("Projekt", "heading"))
        self.projects = QComboBox()
        self.projects.setAccessibleName("Wybierz projekt")
        self.projects.setPlaceholderText("Brak projektów")
        self.projects.currentIndexChanged.connect(self.project_changed)
        layout.addWidget(self.projects)
        self.language = QComboBox()
        self.language.setAccessibleName("Język nagrania")
        self.language.addItem("Język nagrania · Polski", "pl")
        self.language.addItem("Język · Wykryj automatycznie", "auto")
        self.language.currentIndexChanged.connect(self.save_language)
        layout.addWidget(self.language)
        self.analyze_button = button("Znajdź klipy z AI", self.start_analysis, "primary")
        layout.addWidget(self.analyze_button)
        self.analysis_hint = label(" ")
        self.analysis_hint.setWordWrap(True)
        layout.addWidget(self.analysis_hint)
        layout.addSpacing(6)
        self.clips_heading = label("Klipy", "heading")
        layout.addWidget(self.clips_heading)
        self.clips = QListWidget()
        self.clips.setAccessibleName("Klipy w projekcie")
        self.clips.currentItemChanged.connect(self.clip_changed)
        layout.addWidget(self.clips, 1)
        self.manual_button = button("+ Dodaj własny klip", self.add_manual)
        layout.addWidget(self.manual_button)
        return frame

    def build_viewer(self) -> QWidget:
        frame, layout = panel()
        frame.setMinimumWidth(340)
        self.media_title = label("Podgląd", "heading")
        self.media_title.setWordWrap(True)
        layout.addWidget(self.media_title)
        tabs = QHBoxLayout()
        self.source_button = button("Nagranie", self.open_source, "tab")
        self.preview_button = button("Pionowy podgląd", self.start_preview, "tab")
        for item in (self.source_button, self.preview_button):
            item.setCheckable(True)
            tabs.addWidget(item)
        tabs.addStretch()
        layout.addLayout(tabs)
        self.viewer = QFrame()
        self.viewer.setObjectName("viewer")
        self.visual = QStackedLayout(self.viewer)
        self.visual.setContentsMargins(0, 0, 0, 0)
        blank = QWidget()
        blank.setObjectName("blank")
        blank_layout = QVBoxLayout(blank)
        blank_layout.setContentsMargins(22, 16, 22, 16)
        blank_layout.addStretch()
        self.blank_title = label("Dodaj długie nagranie", "blankTitle")
        self.blank_title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.blank_title.setWordWrap(True)
        self.blank_help = label("Wybierz plik MP4 lub MOV albo wklej bezpośredni link do pliku.")
        self.blank_help.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.blank_help.setWordWrap(True)
        blank_layout.addWidget(self.blank_title)
        blank_layout.addWidget(self.blank_help)
        self.relink_button = button("Wskaż plik źródłowy", self.relink_source)
        self.relink_button.hide()
        blank_layout.addWidget(self.relink_button, 0, Qt.AlignmentFlag.AlignHCenter)
        blank_layout.addStretch()
        self.visual.addWidget(blank)
        self.video = QVideoWidget()
        self.visual.addWidget(self.video)
        layout.addWidget(self.viewer, 1)
        row = QHBoxLayout()
        self.play_button = button("Odtwórz", self.play_pause)
        row.addWidget(self.play_button)
        self.timeline = QSlider(Qt.Orientation.Horizontal)
        self.timeline.setAccessibleName("Pozycja w nagraniu")
        self.timeline.valueChanged.connect(self.seek)
        row.addWidget(self.timeline, 1)
        self.play_time = label("00:00:00 / 00:00:00")
        row.addWidget(self.play_time)
        layout.addLayout(row)
        return frame

    def build_editor(self) -> QWidget:
        frame, layout = panel()
        frame.setMinimumWidth(270)
        layout.addWidget(label("Edycja klipu", "heading"))
        self.editor_hint = label("Wybierz klip z listy lub zaznacz własny fragment nagrania.")
        self.editor_hint.setWordWrap(True)
        layout.addWidget(self.editor_hint)
        self.editor = QScrollArea()
        self.editor.setWidgetResizable(True)
        inner = QWidget()
        inner.setObjectName("panelBody")
        editor = QVBoxLayout(inner)
        editor.setContentsMargins(0, 0, 2, 0)
        editor.setSpacing(9)
        self.editor.setWidget(inner)
        layout.addWidget(self.editor, 1)
        self.editor_spacer = QWidget()
        self.editor_spacer.setObjectName("panelBody")
        layout.addWidget(self.editor_spacer, 1)
        editor.addWidget(label("Tytuł", "section"))
        self.clip_title = QLineEdit()
        self.clip_title.setAccessibleName("Tytuł klipu")
        self.clip_title.setMaxLength(100)
        self.clip_title.editingFinished.connect(self.save_settings)
        editor.addWidget(self.clip_title)
        self.reason = label("")
        self.reason.setWordWrap(True)
        editor.addWidget(self.reason)

        self.time_fields = {}
        for field, title in (("start", "Początek"), ("end", "Koniec")):
            editor.addWidget(label(title, "section"))
            row = QHBoxLayout()
            value = QLineEdit()
            value.setAccessibleName(title + " klipu")
            value.setMaxLength(16)
            value.editingFinished.connect(lambda key=field: self.edit_time(key))
            row.addWidget(value, 1)
            use_time = button("Ustaw", lambda _checked=False, key=field: self.use_playhead(key))
            use_time.setToolTip("Ustaw według bieżącej pozycji w nagraniu")
            use_time.setAccessibleName(f"Ustaw {title.lower()} z odtwarzacza")
            row.addWidget(use_time)
            self.time_fields[field] = value
            editor.addLayout(row)
        self.clip_length = label("")
        editor.addWidget(self.clip_length)
        editor.addWidget(label("Kadr 9:16", "section"))
        self.framing = QComboBox()
        self.framing.setAccessibleName("Tryb kadrowania")
        self.framing.addItem("Wypełnij pionowy kadr", "crop")
        self.framing.addItem("Pokaż cały obraz", "fit")
        self.framing.currentIndexChanged.connect(self.save_settings)
        editor.addWidget(self.framing)
        self.horizontal = QSlider(Qt.Orientation.Horizontal)
        self.horizontal.setRange(0, 100)
        self.horizontal.setTracking(False)
        self.horizontal.setAccessibleName("Przesunięcie kadru w poziomie")
        self.horizontal.valueChanged.connect(self.save_settings)
        editor.addWidget(self.horizontal)
        self.dynamic = QCheckBox("Dynamiczny montaż")
        self.dynamic.toggled.connect(self.save_settings)
        editor.addWidget(self.dynamic)
        self.generate_button = button("Generuj przebitkę 3D", self.start_generation)
        editor.addWidget(self.generate_button)

        editor.addWidget(label("Animacje klipu", "section"))
        visual_actions = QHBoxLayout()
        self.plan_visuals_button = button("Dobierz z AI", self.start_visual_plan)
        self.add_visual_button = button("Dodaj ręcznie", lambda: self.edit_visual(None))
        visual_actions.addWidget(self.plan_visuals_button)
        visual_actions.addWidget(self.add_visual_button)
        editor.addLayout(visual_actions)
        self.visuals = QComboBox()
        self.visuals.setAccessibleName("Animacje do edycji")
        self.visuals.currentIndexChanged.connect(self.refresh_visual_actions)
        editor.addWidget(self.visuals)
        visual_actions = QHBoxLayout()
        self.edit_visual_button = button("Edytuj", lambda: self.edit_visual(self.visuals.currentIndex()))
        self.remove_visual_button = button("Usuń", self.remove_visual)
        visual_actions.addWidget(self.edit_visual_button)
        visual_actions.addWidget(self.remove_visual_button)
        editor.addLayout(visual_actions)

        self.caption_toggle = QCheckBox("Napisy w obrazie")
        self.caption_toggle.toggled.connect(self.save_settings)
        editor.addWidget(self.caption_toggle)
        self.caption_note = label("")
        self.caption_note.setWordWrap(True)
        editor.addWidget(self.caption_note)
        self.caption_table = QTableWidget(0, 2)
        self.caption_table.setAccessibleName("Napisy klipu")
        self.caption_table.setHorizontalHeaderLabels(["Czas", "Tekst"])
        self.caption_table.verticalHeader().hide()
        self.caption_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        self.caption_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.caption_table.setMinimumHeight(100)
        self.caption_table.setMaximumHeight(175)
        self.caption_table.itemChanged.connect(self.caption_changed)
        editor.addWidget(self.caption_table)
        editor.addStretch()
        self.approved = QCheckBox("Zatwierdź do eksportu")
        self.approved.toggled.connect(self.save_settings)
        layout.addWidget(self.approved)
        return frame

    def build_footer(self) -> QWidget:
        frame = QFrame()
        frame.setObjectName("footer")
        row = QHBoxLayout(frame)
        row.setContentsMargins(20, 11, 20, 11)
        row.setSpacing(10)
        status = QVBoxLayout()
        status.setSpacing(4)
        self.status = label("Gotowe")
        self.status.setWordWrap(True)
        status.addWidget(self.status)
        self.progress = QProgressBar()
        self.progress.setTextVisible(False)
        self.progress.hide()
        status.addWidget(self.progress)
        row.addLayout(status, 1)
        self.cancel_button = button("Anuluj", self.cancel_task)
        self.cancel_button.hide()
        row.addWidget(self.cancel_button)
        self.export_button = button("Eksportuj", self.start_export, "primary")
        row.addWidget(self.export_button)
        return frame

    def refresh_projects(self, project_id: str | None = None, clip_id: str | None = None):
        projects = self.library.list()
        self.projects.blockSignals(True)
        self.projects.clear()
        for key, title in projects:
            self.projects.addItem(title, key)
        self.projects.setCurrentIndex(self.projects.findData(project_id) if project_id else (0 if projects else -1))
        self.projects.blockSignals(False)
        self.load_project(self.projects.currentData(), clip_id)

    def project_changed(self):
        self.load_project(self.projects.currentData())

    def load_project(self, project_id: str | None, clip_id: str | None = None):
        self.project = self.library.load(project_id) if project_id else None
        self.clip = None
        self.invalidate_preview()
        self.open_source(position=0)
        self.language.blockSignals(True)
        self.language.setCurrentIndex(self.language.findData(self.project.language) if self.project else 0)
        self.language.blockSignals(False)
        self.refresh_clips(clip_id)
        self.refresh_state()

    def refresh_clips(self, clip_id: str | None = None):
        self.clips.blockSignals(True)
        self.clips.clear()
        selected = None
        for clip in self.project.clips if self.project else []:
            item = QListWidgetItem(self.clip_label(clip))
            item.setData(Qt.ItemDataRole.UserRole, clip.id)
            item.setToolTip(clip.title)
            self.clips.addItem(item)
            if clip.id == clip_id:
                selected = item
        self.clips.setCurrentItem(selected or self.clips.item(0))
        self.clips.blockSignals(False)
        self.clip_changed(self.clips.currentItem())
        self.clips_heading.setText(f"Klipy · {self.clips.count()}" if self.clips.count() else "Klipy")

    @staticmethod
    def clip_label(clip: Clip) -> str:
        check = "✓  " if clip.approved else ""
        return f"{check}{clip.title}\n{clock(clip.start)} – {clock(clip.end)}"

    def refresh_state(self):
        project = self.project
        media = bool(project and Path(project.source).is_file())
        self.source_button.setEnabled(media)
        self.preview_button.setEnabled(media and self.clip is not None)
        self.manual_button.setEnabled(project is not None)
        self.language.setEnabled(bool(project and project.has_audio and project.transcript is None))
        self.analyze_button.setEnabled(bool(media and project.has_audio and not project.suggestions_done))
        self.projects.setEnabled(self.projects.count() > 0)
        if not project:
            self.analysis_hint.setText("Po imporcie możesz wybrać klipy ręcznie lub uruchomić analizę AI.")
        elif not project.has_audio:
            self.analysis_hint.setText("Nagranie bez dźwięku. Wybierz klip ręcznie.")
        elif project.suggestions_done:
            self.analysis_hint.setText("Analiza zakończona. Możesz poprawić klipy lub dodać własny.")
        elif project.transcript is not None:
            self.analysis_hint.setText("Transkrypcja zapisana. Wznów wyszukiwanie klipów.")
        else:
            self.analysis_hint.setText("Pierwsza analiza pobiera modele AI. Potem możesz pracować offline.")
        count = sum(clip.approved for clip in project.clips) if project else 0
        self.export_button.setText(f"Eksportuj ({count})" if count else "Eksportuj")
        self.export_button.setEnabled(bool(count and media and not self.task))
        self.refresh_visual_actions()

    def refresh_visual_actions(self):
        has_visuals = self.visuals.count() > 0
        self.visuals.setVisible(has_visuals)
        self.edit_visual_button.setVisible(has_visuals)
        self.remove_visual_button.setVisible(has_visuals)
        can_add = self.clip is not None and self.visuals.count() < MAX_VISUALS
        has_speech = self.project and (self.project.transcript is not None or
                                      (self.project.has_audio and Path(self.project.source).is_file()))
        self.add_visual_button.setEnabled(can_add)
        self.plan_visuals_button.setEnabled(bool(can_add and has_speech))
        self.generate_button.setEnabled(bool(self.clip and has_speech and not self.task))

    def refresh_visuals(self):
        self.visuals.clear()
        for visual in self.clip.visuals if self.clip else []:
            self.visuals.addItem(f"{clock(visual.start)} · {VISUAL_MODES[visual.mode]} · {visual.title}")
        self.refresh_visual_actions()

    def save_language(self):
        if self.project and self.project.transcript is None:
            self.project.language = self.language.currentData()
            self.library.save_project(self.project)

    def clip_changed(self, item, _previous=None):
        selected = item.data(Qt.ItemDataRole.UserRole) if item else None
        self.clip = next((clip for clip in self.project.clips if clip.id == selected), None) if self.project else None
        self.invalidate_preview()
        if self.clip:
            self.open_source(position=self.clip.start)
        self.populate_editor()
        self.refresh_state()

    def populate_editor(self):
        clip = self.clip
        self.editor.setVisible(clip is not None)
        self.approved.setVisible(clip is not None)
        self.editor_spacer.setVisible(clip is None)
        self.editor_hint.setVisible(clip is None)
        if not clip:
            return
        self.loading = True
        self.clip_title.setText(clip.title)
        self.reason.setText(clip.reason)
        self.reason.setVisible(bool(clip.reason))
        self.update_times()
        self.framing.setCurrentIndex(self.framing.findData(clip.framing))
        self.horizontal.setValue(clip.horizontal)
        self.horizontal.setVisible(clip.framing == "crop")
        self.refresh_visuals()
        self.caption_toggle.setChecked(clip.captions)
        self.dynamic.setChecked(clip.dynamic)
        self.approved.setChecked(clip.approved)
        self.fill_captions()
        self.loading = False

    def update_times(self):
        for key, widget in self.time_fields.items():
            widget.setText(precise_time(getattr(self.clip, key)))
        self.clip_length.setText(f"Długość · {(self.clip.end - self.clip.start) / 1000:.2f} s")

    def fill_captions(self):
        history = self.loading
        self.loading = True
        self.caption_table.clearContents()
        rows = captions_for(self.clip, self.project.transcript) if self.clip.captions else []
        self.caption_table.setRowCount(len(rows))
        for row, cue in enumerate(rows):
            time_cell = QTableWidgetItem(precise_time(cue.start)[3:-1])
            time_cell.setFlags(time_cell.flags() & ~Qt.ItemFlag.ItemIsEditable)
            text_cell = QTableWidgetItem(cue.text)
            text_cell.setData(Qt.ItemDataRole.UserRole, cue.key)
            self.caption_table.setItem(row, 0, time_cell)
            self.caption_table.setItem(row, 1, text_cell)
        self.caption_table.setVisible(bool(rows))
        self.caption_note.setVisible(self.clip.captions and not rows)
        self.caption_note.setText("Brak wypowiedzi w tym fragmencie." if self.project.transcript
                                  else "Napisy pojawią się po transkrypcji nagrania.")
        self.loading = history

    def save_clip(self):
        self.library.save_clips(self.project)
        item = self.clips.currentItem()
        if item:
            item.setText(self.clip_label(self.clip))
            item.setToolTip(self.clip.title)
        self.refresh_state()

    def save_settings(self):
        if self.loading or self.clip is None:
            return
        clip = self.clip
        title = self.clip_title.text().strip() or "Klip"
        framing, horizontal, captions = self.framing.currentData(), self.horizontal.value(), self.caption_toggle.isChecked()
        approved = self.approved.isChecked()
        caption_change = captions != clip.captions
        dynamic = self.dynamic.isChecked()
        visual_change = (framing, horizontal, captions, dynamic) != (clip.framing, clip.horizontal, clip.captions, clip.dynamic)
        if not (visual_change or title != clip.title or approved != clip.approved):
            return
        clip.title, clip.framing, clip.horizontal, clip.captions, clip.approved = title, framing, horizontal, captions, approved
        clip.dynamic = dynamic
        self.clip_title.setText(title)
        self.horizontal.setVisible(framing == "crop")
        if caption_change:
            self.fill_captions()
        if visual_change:
            self.invalidate_preview()
        self.save_clip()

    def caption_changed(self, item: QTableWidgetItem):
        if self.loading or not self.clip or item.column() != 1:
            return
        key = item.data(Qt.ItemDataRole.UserRole)
        if key is not None:
            self.clip.edits[key] = item.text()
            self.invalidate_preview()
            self.save_clip()

    def edit_time(self, key: str):
        if self.loading or not self.clip:
            return
        try:
            self.set_clip_time(key, parse_time(self.time_fields[key].text()))
        except AppError as error:
            self.status.setText(str(error))
            self.update_times()

    def set_clip_time(self, key: str, value: int):
        if getattr(self.clip, key) == value:
            return
        start = value if key == "start" else self.clip.start
        end = value if key == "end" else self.clip.end
        if not 0 <= start <= end - 100 or end > self.project.duration:
            raise AppError("Początek musi być przed końcem. Wybierz co najmniej 0,1 s w obrębie filmu.")
        self.clip.start, self.clip.end = start, end
        self.update_times()
        self.fill_captions()
        self.invalidate_preview()
        self.save_clip()
        self.status.setText("Zapisano zakres klipu.")

    def use_playhead(self, key: str):
        value = (self.clip.start + self.player.position()) if self.preview_mode else self.source_position
        try:
            self.set_clip_time(key, value)
        except AppError as error:
            self.status.setText(str(error))

    def add_manual(self):
        if self.project.duration < 100:
            self.status.setText("Nagranie musi mieć co najmniej 0,1 s.")
            return
        start = min(self.source_position, max(0, self.project.duration - 1000))
        clip = Clip(f"Klip {len(self.project.clips) + 1}", start, min(start + 30_000, self.project.duration))
        self.project.clips.append(clip)
        self.library.save_clips(self.project)
        self.refresh_clips(clip.id)

    def file_dialog(self, title: str) -> Path | None:
        path, _selected = QFileDialog.getOpenFileName(self, title, "", "Nagrania wideo (*.mp4 *.mov);;Wszystkie pliki (*)")
        return Path(path).resolve() if path else None

    def add_file(self):
        path = self.file_dialog("Wybierz nagranie")
        if not path:
            return

        def operation(work):
            self.assets.ensure_media(work)
            work.report("Sprawdzanie nagrania")
            return inspect_video(self.assets.ffprobe, path, work)

        self.start_task("Importowanie nagrania", operation, self.imported)

    def add_link(self):
        url, accepted = QInputDialog.getText(self, "Dodaj z linku", "Link do filmu YouTube lub bezpośredni link HTTPS do pliku")
        if accepted and url.strip():
            self.start_task("Importowanie z linku", lambda work: self.assets.import_link(url.strip(), work), self.imported)

    def imported(self, project: Project):
        self.library.save_project(project)
        self.refresh_projects(project.id)
        self.status.setText(f"Dodano nagranie · {clock(project.duration)}")

    def relink_source(self):
        path = self.file_dialog("Wskaż ten sam plik źródłowy")
        if not path:
            return
        project = self.project

        def operation(work):
            self.assets.ensure_media(work)
            candidate = inspect_video(self.assets.ffprobe, path, work)
            if candidate.duration != project.duration or candidate.has_audio != project.has_audio:
                raise AppError("Plik ma inną długość lub ścieżki. Wybierz pierwotne nagranie.")
            return candidate.source

        def linked(source):
            project.source = source
            self.library.save_project(project)
            self.load_project(project.id, self.clip.id if self.clip else None)
            self.status.setText("Przywrócono plik źródłowy.")

        self.start_task("Sprawdzanie źródła", operation, linked)

    def start_analysis(self):
        project = self.library.load(self.project.id)
        clip_id = self.clip.id if self.clip else None

        def complete(count):
            self.status.setText(f"AI znalazło klipy: {count}." if count else
                                "Zapisano transkrypcję. Możesz ręcznie zaznaczyć fragment.")

        self.start_task("Przygotowywanie analizy", lambda work: analyze(self.assets, self.library, project, work),
                        complete, after=lambda: self.load_project(project.id, clip_id))

    def start_visual_plan(self):
        project = self.library.load(self.project.id)
        clip = next(item for item in project.clips if item.id == self.clip.id)

        def complete(count):
            self.status.setText(f"Dodane animacje: {count}. Wybierz Pionowy podgląd, aby je obejrzeć." if count else
                                "Brak nowych propozycji animacji dla tego klipu.")

        self.start_task("Przygotowywanie animacji", lambda work: plan_visuals(self.assets, self.library, project, clip, work),
                        complete, after=lambda: self.load_project(project.id, clip.id))

    def start_generation(self):
        project = self.library.load(self.project.id)
        clip = next(item for item in project.clips if item.id == self.clip.id)
        self.start_task("Przygotowywanie przebitki 3D",
                        lambda work: generate_scene(self.assets, self.library, project, clip, work),
                        lambda _: self.status.setText("Przebitka 3D zapisana. Wybierz Pionowy podgląd."),
                        after=lambda: self.load_project(project.id, clip.id))

    def remove_visual(self):
        index = self.visuals.currentIndex()
        if index >= 0:
            self.clip.visuals.pop(index)
            self.refresh_visuals()
            self.invalidate_preview()
            self.save_clip()

    def edit_visual(self, index: int | None):
        clip = self.clip
        if index is None:
            start = clip.start
            for visual in clip.visuals:
                if visual.start - start >= 700:
                    break
                start = max(start, visual.end)
            end = min(clip.end, start + 3000,
                      min((item.start for item in clip.visuals if item.start >= start), default=clip.end))
            if end - start < 700:
                self.status.setText("W klipie nie ma wolnego odcinka na kolejną animację.")
                return
            visual = Visual(start, end, "overlay", "network", "")
        else:
            visual = clip.visuals[index]
        dialog = QDialog(self)
        dialog.setWindowTitle("Animacja klipu")
        form = QFormLayout(dialog)
        mode, kind = QComboBox(), QComboBox()
        kinds = {**VISUAL_KINDS, "generated": GENERATED_KIND_LABEL} if visual.asset_id else VISUAL_KINDS
        for combo, choices, value in ((mode, VISUAL_MODES, visual.mode), (kind, kinds, visual.kind)):
            for key, name in choices.items():
                combo.addItem(name, key)
            combo.setCurrentIndex(combo.findData(value))
        form.addRow("Tryb", mode)
        form.addRow("Szablon", kind)
        start, end = QLineEdit(precise_time(visual.start)), QLineEdit(precise_time(visual.end))
        form.addRow("Początek w nagraniu", start)
        form.addRow("Koniec w nagraniu", end)
        title = QLineEdit(visual.title)
        title.setMaxLength(MAX_VISUAL_TITLE)
        form.addRow("Tytuł", title)
        items = [QLineEdit() for _ in range(3)]
        for position, field in enumerate(items):
            field.setMaxLength(MAX_VISUAL_ITEM)
            if position < len(visual.items):
                field.setText(visual.items[position])
            form.addRow(f"Element {position + 1}", field)

        def update_items():
            count = {"headline": 1, "comparison": 2, "steps": 3}.get(kind.currentData(), 0)
            for position, field in enumerate(items):
                form.setRowVisible(field, position < count)

        kind.currentIndexChanged.connect(update_items)
        update_items()
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Save).setText("Zapisz")
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("Anuluj")
        form.addRow(buttons)

        def save():
            try:
                proposed = [asdict(item) for position, item in enumerate(clip.visuals) if position != index]
                proposed.append({"start": parse_time(start.text()), "end": parse_time(end.text()), "mode": mode.currentData(),
                                 "kind": kind.currentData(), "title": title.text(), "asset_id": visual.asset_id,
                                 "items": [field.text() for field in items if not field.isHidden()]})
                clip.visuals = validate_visuals(proposed, self.project.duration)
            except AppError as error:
                QMessageBox.warning(dialog, "Animacja klipu", str(error))
                return
            dialog.accept()

        buttons.rejected.connect(dialog.reject)
        buttons.accepted.connect(save)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self.refresh_visuals()
            self.invalidate_preview()
            self.save_clip()

    def start_preview(self):
        if self.preview_path and self.preview_path.is_file():
            self.show_preview(self.preview_path)
            return
        project, clip = self.project, self.clip
        if clip is None:
            return
        self.preview_button.setChecked(False)
        target = Path(self.preview_directory.name) / f"{uuid4().hex}.mp4"

        def operation(work):
            self.assets.ensure_media(work)
            render(self.assets.ffmpeg, project, clip, target, work, preview=True, preview_width=540,
                   generated_dir=self.assets.root / GENERATED_DIRECTORY, label="Renderowanie podglądu")
            return target

        self.start_task("Przygotowywanie podglądu", operation, self.show_preview)

    def show_preview(self, path: Path):
        self.preview_path = path
        self.media_title.setText(self.clip.title)
        self.set_player_source(path, self.clip.end - self.clip.start, 0, preview=True)
        self.status.setText("Podgląd klipu 9:16")
        self.player.play()

    def invalidate_preview(self):
        path = self.preview_path
        if self.preview_mode:
            self.open_source()
        self.preview_path = None
        if path:
            try:
                path.unlink(missing_ok=True)
            except PermissionError:
                pass

    def open_source(self, _checked=False, *, position=None):
        project = self.project
        self.preview_mode = False
        self.source_button.setChecked(True)
        self.preview_button.setChecked(False)
        self.media_title.setText(project.title if project else "Podgląd")
        if project and Path(project.source).is_file():
            self.set_player_source(Path(project.source), project.duration,
                                   self.source_position if position is None else position)
            return
        self.player.setSource(QUrl())
        self.play_button.setEnabled(False)
        self.timeline.setEnabled(False)
        self.play_time.setText("00:00:00 / 00:00:00")
        self.visual.setCurrentIndex(0)
        self.relink_button.setVisible(project is not None)
        self.blank_title.setText("Brakuje pliku źródłowego" if project else "Dodaj długie nagranie")
        self.blank_help.setText("Wskaż plik, aby wrócić do podglądu i eksportu." if project else
                                "Wybierz plik MP4 lub MOV albo wklej bezpośredni link do pliku.")

    def set_player_source(self, path: Path, duration: int, position: int, preview=False):
        self.pending_seek = position
        self.player.stop()
        self.preview_mode = preview
        if not preview:
            self.source_position = position
        self.source_button.setChecked(not preview)
        self.preview_button.setChecked(preview)
        self.player.setSource(QUrl.fromLocalFile(str(path)))
        self.visual.setCurrentIndex(1)
        self.timeline.blockSignals(True)
        self.timeline.setRange(0, min(duration, 2_147_483_647))
        self.timeline.setValue(position)
        self.timeline.blockSignals(False)
        self.timeline.setEnabled(True)
        self.play_button.setEnabled(True)
        self.play_time.setText(f"{clock(position)} / {clock(duration)}")
        self.media_status(self.player.mediaStatus())

    def media_status(self, status):
        if self.pending_seek is not None and status in {QMediaPlayer.MediaStatus.LoadedMedia,
                                                       QMediaPlayer.MediaStatus.BufferedMedia}:
            position, self.pending_seek = self.pending_seek, None
            self.player.setPosition(position)

    def playback_error(self, _error, _detail):
        self.pending_seek = None
        if self.player.source().isEmpty():
            return
        self.status.setText("Nie udało się odtworzyć nagrania. Możesz nadal podać czas klipu ręcznie.")

    def play_position(self, value: int):
        if self.pending_seek is not None:
            return
        if not self.preview_mode:
            self.source_position = value
        self.timeline.blockSignals(True)
        self.timeline.setValue(value)
        self.timeline.blockSignals(False)
        self.play_time.setText(f"{clock(value)} / {clock(self.timeline.maximum())}")

    def seek(self, value: int):
        if self.pending_seek is not None:
            self.pending_seek = value
        else:
            self.player.setPosition(value)

    def play_pause(self):
        if self.player.playbackState() == QMediaPlayer.PlaybackState.PlayingState:
            self.player.pause()
        else:
            self.player.play()

    def play_state(self, state):
        self.play_button.setText("Wstrzymaj" if state == QMediaPlayer.PlaybackState.PlayingState else "Odtwórz")

    def start_export(self):
        folder = QFileDialog.getExistingDirectory(self, "Wybierz folder eksportu")
        if not folder:
            return
        project = self.project

        def operation(work):
            self.assets.ensure_media(work)
            return export_clips(self.assets.ffmpeg, project, Path(folder), work,
                                generated_dir=self.assets.root / GENERATED_DIRECTORY)

        def complete(paths):
            self.status.setText(f"Wyeksportowano klipy: {len(paths)} · {folder}")

        self.start_task("Przygotowywanie eksportu", operation, complete)

    def start_task(self, status: str, operation: Callable, callback: Callable, after: Callable | None = None):
        if self.task is not None:
            return
        self.player.pause()
        self.task = Task(operation, self)
        self.task_callback, self.after_task = callback, after
        self.task.progress.connect(self.update_progress)
        self.task.finished.connect(self.finish_task)
        self.body.setEnabled(False)
        self.file_button.setEnabled(False)
        self.link_button.setEnabled(False)
        self.export_button.setEnabled(False)
        self.cancel_button.setEnabled(True)
        self.cancel_button.show()
        self.progress.show()
        self.update_progress(status, -1)
        self.task.start()

    def update_progress(self, message: str, progress: int):
        if not self.cancel_button.isEnabled():
            return
        self.status.setText(f"{message} · {progress}%" if progress >= 0 else message)
        self.progress.setRange(0, 100 if progress >= 0 else 0)
        if progress >= 0:
            self.progress.setValue(progress)

    def finish_task(self):
        task = self.task
        self.task = None
        self.body.setEnabled(True)
        self.file_button.setEnabled(True)
        self.link_button.setEnabled(True)
        self.cancel_button.hide()
        self.progress.hide()
        if self.after_task:
            self.after_task()
        if task.cancelled:
            self.status.setText("Anulowano operację.")
        elif task.error:
            self.status.setText(task.error.splitlines()[0])
            if not self.close_after_task:
                QMessageBox.warning(self, "Shortownia", task.error)
        else:
            self.task_callback(task.value)
        self.task_callback = self.after_task = None
        task.deleteLater()
        self.refresh_state()
        if self.close_after_task:
            self.close()

    def cancel_task(self):
        if self.task:
            self.status.setText("Anulowanie…")
            self.cancel_button.setEnabled(False)
            self.task.work.cancel()

    def closeEvent(self, event: QCloseEvent):
        if self.task:
            self.close_after_task = True
            self.cancel_task()
            event.ignore()
            return
        self.player.stop()
        self.player.setSource(QUrl())
        self.preview_directory.cleanup()
        super().closeEvent(event)


def run() -> int:
    app = QApplication([])
    app.setApplicationName("Shortownia")
    app.setStyle("Fusion")
    app.setStyleSheet(STYLE)
    root = data_directory().resolve()
    try:
        root.mkdir(parents=True, exist_ok=True)
        lock = QLockFile(str(root / "editor.lock"))
        lock.setStaleLockTime(0)
        if not lock.tryLock(0):
            raise AppError("Inne okno Shortowni korzysta już z tego folderu projektów.")
        logging.basicConfig(filename=root / "shortownia.log", encoding="utf-8", level=logging.WARNING)
        window = Window(root)
    except (OSError, sqlite3.Error, AppError) as error:
        QMessageBox.critical(None, "Shortownia", f"Nie udało się otworzyć danych aplikacji.\n{error}")
        return 1
    window.show()
    return app.exec()
