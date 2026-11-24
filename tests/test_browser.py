import http.client
import json
import threading
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from shortownia.browser import BrowserApp, LocalServer
from shortownia.cloudflare import Cloudflare
from shortownia.core import Clip, Cue, Library, Project, Transcript


class BrowserTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.app = BrowserApp(Path(self.temp.name))
        self.server = LocalServer(self.app)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.project = Project("Film", str(Path(self.temp.name) / "film.mp4"), 10000, True)
        Path(self.project.source).write_bytes(b"0123456789")
        self.project.clips = [Clip("Fragment", 0, 5000)]
        self.app.library.save_project(self.project)
        self.app.library.save_clips(self.project)

    def tearDown(self):
        self.server.shutdown()
        self.thread.join()
        self.server.server_close()
        self.app.temp.cleanup()
        self.temp.cleanup()

    def request(self, method, path, body=None, headers=None):
        connection = http.client.HTTPConnection("127.0.0.1", self.server.server_port, timeout=5)
        try:
            connection.request(method, path, body, headers or {})
            response = connection.getresponse()
            return response.status, dict(response.getheaders()), response.read()
        finally:
            connection.close()

    def test_media_ranges_allow_seek_and_handle_invalid_offsets(self):
        url = f"/media/source/{self.project.id}"
        status, headers, body = self.request("GET", url, headers={"Range": "bytes=2-5"})
        self.assertEqual((status, body), (206, b"2345"))
        self.assertEqual(headers["Content-Range"], "bytes 2-5/10")
        status, _, body = self.request("GET", url, headers={"Range": "bytes=-3"})
        self.assertEqual((status, body), (206, b"789"))
        status, headers, body = self.request("GET", url, headers={"Range": "bytes=99-"})
        self.assertEqual((status, body, headers["Content-Range"]), (416, b"", "bytes */10"))

    def test_only_local_same_origin_requests_can_write(self):
        status, _, _ = self.request("POST", "/api/cancel", "{}")
        self.assertEqual(status, 403)
        status, _, _ = self.request("GET", "/api/state", headers={"Host": "example.org"})
        self.assertEqual(status, 403)
        status, _, _ = self.request("POST", "/api/cancel", "{}", {
            "X-Shortownia-Token": self.app.token, "Origin": "https://example.org"})
        self.assertEqual(status, 403)

    def test_editor_updates_existing_project_and_rejects_invalid_ranges(self):
        clip = self.project.clips[0]
        payload = {**vars(clip), "start": 2000, "end": 7000, "framing": "fit", "approved": True,
                   "caption_style": "yellow", "caption_x": 65.5, "caption_y": 35}
        headers = {"X-Shortownia-Token": self.app.token}
        url = f"/api/project/{self.project.id}/save"
        status, _, body = self.request("POST", url, json.dumps(payload), headers)
        self.assertEqual(status, 200, body)
        saved = self.app.library.load(self.project.id).clips[0]
        self.assertEqual((saved.start, saved.end, saved.framing, saved.approved), (2000, 7000, "fit", True))
        self.assertEqual(saved.caption_style, "yellow")
        self.assertEqual((saved.caption_x, saved.caption_y), (65.5, 35))
        payload["caption_x"] = 100
        status, _, _ = self.request("POST", url, json.dumps(payload), headers)
        self.assertEqual(status, 400)
        self.assertEqual(self.app.library.load(self.project.id).clips[0].caption_x, 65.5)
        del payload["caption_x"], payload["caption_y"]
        payload["end"] = 20000
        status, _, _ = self.request("POST", url, json.dumps(payload), headers)
        self.assertEqual(status, 400)
        self.assertEqual(self.app.library.load(self.project.id).clips[0].end, 7000)

    def test_library_moves_managed_recordings_and_preserves_clip_data(self):
        previous = self.app.root / "sources"
        previous.mkdir()
        source = previous / "managed.mp4"
        source.write_bytes(b"source")
        self.project.source = str(source)
        self.app.library.save_project(self.project)
        Library(self.app.root)
        status, _, body = self.request("GET", "/api/library")
        recording, = json.loads(body)["recordings"]
        self.assertEqual(status, 200)
        self.assertEqual((recording["clip_count"], recording["source_exists"]), (1, True))
        self.assertEqual(Path(recording["source"]), self.app.assets.recordings / source.name)
        self.assertEqual(Path(recording["source"]).read_bytes(), b"source")
        self.assertFalse(source.exists())

    def test_exports_selected_clip_without_approval_or_preview(self):
        clip = self.project.clips[0]
        headers = {"X-Shortownia-Token": self.app.token}
        url = f"/api/project/{self.project.id}/export"
        with patch.object(self.app.assets, "ensure_media"), patch("shortownia.browser.export_clips", return_value=[]) as export:
            status, _, body = self.request("POST", url, json.dumps({"id": clip.id}), headers)
            self.assertEqual(status, 202, body)
            self.app.thread.join(5)
            self.assertEqual(export.call_args.kwargs["selected"], clip)

    def test_studio_scopes_command_and_restores_persistent_conversation(self):
        selected = self.project.clips[0]
        self.project.clips.append(Clip("Nie wybrany", 5000, 10000))
        self.app.library.save_clips(self.project)
        url = f"/api/project/{self.project.id}/studio"
        headers = {"X-Shortownia-Token": self.app.token}
        plan = {"reply": "Ustawiam żółte napisy", "actions": [{"clip_id": selected.id,
            "changes": [{"field": "caption_style", "value": '"yellow"'}],
            "generate_3d": False, "scene_instruction": ""}]}
        with patch("shortownia.studio.codex_checkout", return_value=("codex", self.app.root)), \
                patch("shortownia.studio.ask_codex", return_value=plan):
            status, _, body = self.request("POST", url, json.dumps({"clip_ids": [selected.id],
                "message": "Żółte napisy"}), headers)
            self.assertEqual(status, 202, body)
            self.app.thread.join(5)
        self.assertFalse(self.app.job["error"], self.app.job)
        saved = self.app.library.load(self.project.id)
        self.assertEqual(saved.clips[0].caption_style, "yellow")
        self.assertEqual(saved.clips[1].caption_style, "classic")
        status, _, body = self.request("GET", url)
        self.assertEqual(status, 200)
        self.assertEqual(len(json.loads(body)["messages"]), 2)
        status, _, body = self.request("POST", url, '{"undo":true}', headers)
        self.assertEqual(status, 200, body)
        self.assertEqual(self.app.library.load(self.project.id).clips[0].caption_style, "classic")

    def test_generated_scene_persists_for_selected_clip_and_can_change_mode(self):
        clip, other = self.project.clips[0], Clip("Drugi klip", 0, 8000)
        self.project.clips.append(other)
        self.project.transcript = Transcript("pl", [Cue(500, 3100, "Pracują przy komputerach.")], [])
        self.app.library.save_project(self.project)
        self.app.library.save_clips(self.project)
        headers = {"X-Shortownia-Token": self.app.token}
        route = f"/api/project/{self.project.id}"
        plan = dict(cue=1, title="Komputery", theme="workstation", palette="cyan", camera="track",
                    mode="fullscreen", variant=3)

        def render(_assets, _work, _plan, staging, _runtime):
            asset = staging / "scene.mp4"
            asset.write_bytes(b"rendered scene")
            return asset

        with patch.object(self.app.assets, "ensure_media"), patch("shortownia.generation.renderer"), \
             patch("shortownia.generation.ask_local_model", return_value=plan), \
             patch("shortownia.generation.render_scene", side_effect=render):
            status, _, body = self.request("POST", route + "/generate", json.dumps({"id": clip.id}), headers)
            self.assertEqual(status, 202, body)
            self.app.thread.join(5)
        self.assertFalse(self.app.job["error"])
        saved, untouched = self.app.library.load(self.project.id).clips
        self.assertEqual(untouched, other)
        self.assertTrue(saved.dynamic)
        visual, = saved.visuals
        self.assertEqual((visual.start, visual.end, visual.kind), (500, 3500, "generated"))
        self.assertTrue((self.app.root / "generated-scenes" / f"{visual.asset_id}.mp4").is_file())
        payload = {**vars(saved), "visuals": [{**vars(visual), "mode": "overlay"}]}
        status, _, body = self.request("POST", route + "/save", json.dumps(payload), headers)
        self.assertEqual(status, 200, body)
        resaved = self.app.library.load(self.project.id).clips[0].visuals[0]
        self.assertEqual((resaved.mode, resaved.asset_id), ("overlay", visual.asset_id))

    def test_animation_planning_runs_only_for_the_selected_clip(self):
        clip = self.project.clips[0]
        other = Clip("Druga propozycja", 0, 7000)
        self.project.clips.append(other)
        self.project.transcript = Transcript("pl", [Cue(1000, 2300, "Najpierw robimy nagranie.")], [])
        self.app.library.save_project(self.project)
        self.app.library.save_clips(self.project)
        headers = {"X-Shortownia-Token": self.app.token}
        base = f"/api/project/{self.project.id}"
        offer = dict(first=1, last=1, mode="fullscreen", kind="headline", title="Nagranie", items=[])
        with patch("shortownia.ai.ask_local_model", return_value={"visuals": [offer]}) as model:
            status, _, body = self.request("GET", base)
            self.assertEqual(status, 200, body)
            self.assertTrue(all(not row["visuals"] for row in json.loads(body)["clips"]))
            model.assert_not_called()
            status, _, body = self.request("POST", base + "/visuals", json.dumps({"id": clip.id}), headers)
            self.assertEqual(status, 202, body)
            self.app.thread.join(5)
            model.assert_called_once()
        saved, untouched = self.app.library.load(self.project.id).clips
        self.assertEqual(untouched, other)
        visual, = saved.visuals
        self.assertEqual((visual.start, visual.end, visual.mode), (1000, 3400, "fullscreen"))
        payload = {key: value for key, value in vars(clip).items() if key != "visuals"}
        payload["title"] = "Po zmianie tytułu"
        self.assertEqual(self.request("POST", base + "/save", json.dumps(payload), headers)[0], 200)
        self.assertEqual(self.app.library.load(self.project.id).clips[0].visuals, [visual])
        payload["visuals"] = [{**vars(visual), "mode": "overlay"}]
        self.assertEqual(self.request("POST", base + "/save", json.dumps(payload), headers)[0], 200)
        self.assertEqual(self.app.library.load(self.project.id).clips[0].visuals[0].mode, "overlay")

    def test_can_add_and_edit_clips_while_ranking(self):
        self.project.transcript = Transcript("pl", [Cue(0, 9800, "Zdanie.")], [])
        self.app.library.save_project(self.project)
        entered, resume = threading.Event(), threading.Event()
        suggested = Clip("Propozycja AI", 6000, 9500)

        def ranking(*_args, **_kwargs):
            entered.set()
            if not resume.wait(5):
                raise RuntimeError("Ranking test timed out")
            return [suggested]

        headers = {"X-Shortownia-Token": self.app.token}
        base = f"/api/project/{self.project.id}"
        with patch("shortownia.ai.rank", side_effect=ranking):
            try:
                self.assertEqual(self.request("POST", base + "/analyze", "{}", headers)[0], 202)
                self.assertTrue(entered.wait(5))
                status, _, body = self.request("POST", base + "/clips", '{"start":1500}', headers)
                self.assertEqual(status, 200, body)
                manual_id = json.loads(body)["clip_id"]
                payload = {**vars(self.project.clips[0]), "title": "Zmieniona nazwa"}
                self.assertEqual(self.request("POST", base + "/save", json.dumps(payload), headers)[0], 200)
                self.assertTrue(self.app.job["running"])
            finally:
                resume.set()
                self.app.thread.join(5)
        saved = self.app.library.load(self.project.id)
        self.assertTrue(saved.suggestions_done)
        self.assertEqual(saved.clips[0].title, "Zmieniona nazwa")
        self.assertEqual(saved.clips[1].id, manual_id)
        self.assertEqual(saved.clips[2], suggested)

    def test_cloudflare_mode_uses_only_candidate_text(self):
        transcript = Transcript("pl", [Cue(0, 35_000, "Przykładowa wypowiedź.")], [])
        project = Project("Cloud test", self.project.source, 35_000, True, transcript=transcript)
        self.app.library.save_project(project)
        self.app.cloudflare = Cloudflare("a" * 32, "test-token" * 3)
        reply = {"clips": [{"id": 1, "title": "Próba", "reason": "Konkretny przykład"}]}
        headers = {"X-Shortownia-Token": self.app.token}
        with patch.object(Cloudflare, "rank", return_value=reply) as cloud, patch("shortownia.ai.ask_local_model") as local:
            status, _, body = self.request("POST", f"/api/project/{project.id}/analyze",
                                          '{"mode":"cloudflare"}', headers)
            self.assertEqual(status, 202, body)
            self.app.thread.join(5)
            local.assert_not_called()
        self.assertEqual(self.app.job["result"], {"count": 1})
        messages = json.dumps(cloud.call_args.args[0], ensure_ascii=False)
        self.assertIn("Przykładowa wypowiedź", messages)
        self.assertNotIn(project.source, messages)
        self.assertNotIn(project.id, messages)
        self.assertEqual(self.app.library.load(project.id).clips[0].title, "Próba")

    def test_upload_cleans_up_failure_and_clears_busy_state(self):
        with patch.object(self.app, "import_file", side_effect=ValueError("bad media")):
            status, _, _ = self.request("POST", "/api/upload", b"invalid", {
                "X-Shortownia-Token": self.app.token, "X-File-Name": "bad.mp4"})
        self.assertEqual(status, 400)
        self.assertFalse(self.app.job["running"])
        self.assertEqual(list(self.app.assets.recordings.iterdir()), [])
        self.assertEqual(list(self.app.root.glob("upload-*")), [])


if __name__ == "__main__":
    unittest.main()
