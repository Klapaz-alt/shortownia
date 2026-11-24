import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from shortownia import studio
from shortownia.browser import BrowserApp, Handler
from shortownia.core import AppError, Clip, Project, Work


class StudioTests(unittest.TestCase):
    def setUp(self):
        self.folder = TemporaryDirectory()
        self.app = BrowserApp(Path(self.folder.name))
        self.project = Project("Syntetyczny film", "synthetic.mp4", 12000, True,
                               clips=[Clip("Pierwszy", 1000, 6000), Clip("Drugi", 6000, 11000)])
        self.app.library.save_project(self.project)
        self.app.library.save_clips(self.project)
        self.first, self.second = self.project.clips
        studio.selection(self.app, self.project, [self.first.id, self.second.id])

    def tearDown(self):
        self.app.temp.cleanup()
        self.folder.cleanup()

    def run_plan(self, actions, reply="Plan zmian"):
        with patch("shortownia.studio.ask_codex", return_value={"reply": reply, "actions": actions}):
            return studio.execute(self.app, self.project.id, [self.first.id], "Popraw pierwszy klip",
                                  Work(lambda *args: None), Handler.update_clip)

    def action(self, clip_id=None, **values):
        return {"clip_id": clip_id or self.first.id, "changes": [
            {"field": key, "value": json.dumps(value)} for key, value in values.items()],
            "generate_3d": False, "scene_instruction": ""}

    def test_changes_only_target_and_persists_history_and_undo(self):
        self.run_plan([self.action(start=2000, caption_style="yellow", dynamic=True)])
        updated = self.app.library.load(self.project.id)
        self.assertEqual((updated.clips[0].start, updated.clips[0].caption_style, updated.clips[0].dynamic),
                         (2000, "yellow", True))
        self.assertEqual(updated.clips[1], self.second)
        self.assertEqual(len(studio.load(self.app, self.project.id)["messages"]), 2)
        studio.undo(self.app, updated)
        self.assertEqual(self.app.library.load(self.project.id).clips, self.project.clips)

    def test_rejects_other_clip_and_invalid_batch_without_partial_save(self):
        for action in (self.action(self.second.id, title="Obcy"), self.action(end=20000)):
            with self.assertRaises(AppError):
                self.run_plan([action])
            self.assertEqual(self.app.library.load(self.project.id).clips, self.project.clips)

    def test_questions_preserve_undo_conflict_after_manual_edit(self):
        self.run_plan([self.action(title="Nowy tytuł")])
        updated = self.app.library.load(self.project.id)
        updated.clips[0].title = "Ręczna poprawka"
        self.app.library.save_clips(updated)
        self.run_plan([], "Odpowiedź bez zmian")
        with self.assertRaises(AppError):
            studio.undo(self.app, self.app.library.load(self.project.id))

    def test_3d_receives_user_instruction_and_can_be_undone(self):
        action = self.action()
        action.update(generate_3d=True, scene_instruction="Pełny ekran przy słowach o ataku")
        def generate(assets, library, project, clip, work, **kwargs):
            self.assertEqual(kwargs["instruction"], action["scene_instruction"])
            clip.dynamic = True
            library.save_clips(project)
        with patch("shortownia.studio.generate_scene", side_effect=generate):
            self.run_plan([action])
        studio.undo(self.app, self.app.library.load(self.project.id))
        self.assertEqual(self.app.library.load(self.project.id).clips, self.project.clips)
