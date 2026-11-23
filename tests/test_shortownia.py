import json
import os
import subprocess
import sys
import threading
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from shortownia.ai import analyze, chosen_clips, cinematic_proposals, fallback_visuals, overlaps, proposed_visuals, sections, shortlist
from shortownia.assets import Assets, https_url
from shortownia.core import AppError, Cancelled, Clip, Cue, Library, Project, Transcript, Visual, Work
from shortownia.media import captions_for, capture, export_clips, inspect_video, punch_in, render
from shortownia.motion import edited_visuals


class ProjectTests(unittest.TestCase):
    def test_project_and_caption_edits_round_trip(self):
        with TemporaryDirectory() as folder:
            library = Library(Path(folder))
            transcript = Transcript("pl", [], [Cue(1000, 2200, "Cześć"), Cue(2200, 2700, "tam")])
            first = Clip("Pierwszy", 1700, 2450, framing="fit", edits={"1000": "Dzień dobry"}, approved=True)
            second = Clip("Drugi", 0, 6500)
            project = Project("Film", "Pobrane/Film.mov", 7000, True, transcript=transcript, clips=[first, second])
            library.save_project(project)
            library.save_clips(project, suggestions_done=True)
            reopened = library.load(project.id)
            self.assertEqual(library.list(), [(project.id, "Film")])
            self.assertTrue(reopened.suggestions_done)
            self.assertEqual(reopened.clips, [first, second])
            caption, = captions_for(reopened.clips[0], reopened.transcript)
            self.assertEqual((caption.start, caption.end, caption.text), (0, 750, "Dzień dobry"))

    def test_failed_ranking_keeps_transcript_and_manual_drafts(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            library = Library(root)
            source = root / "rozmowa.mp4"
            source.touch()
            clip = Clip("Ręczny", 100, 10_000)
            project = Project("Film", str(source), 100_000, True, clips=[clip])
            library.save_project(project)
            library.save_clips(project)
            transcript = Transcript("pl", [Cue(0, 32_000, "Przykładowa wypowiedź.")], [])
            assets = Assets(root)
            with patch.object(assets, "ensure_media"), patch("shortownia.ai.transcribe", return_value=transcript), \
                    patch("shortownia.ai.rank", side_effect=AppError("Błąd modelu")):
                with self.assertRaises(AppError):
                    analyze(assets, library, project, Work())
            saved = library.load(project.id)
            self.assertEqual(saved.transcript, transcript)
            self.assertEqual(saved.clips, [clip])
            self.assertFalse(saved.suggestions_done)
            proposal = Clip("Propozycja", 0, 32_000)
            with patch("shortownia.ai.transcribe") as transcriber, patch("shortownia.ai.rank", return_value=[proposal]):
                self.assertEqual(analyze(assets, library, saved, Work()), 1)
                transcriber.assert_not_called()
            self.assertEqual(library.load(project.id).clips, [clip, proposal])

    def test_proposal_times_are_validated_and_overlaps_removed(self):
        segments = [Cue(i * 10_000, i * 10_000 + 9000, f"Zdanie {i}.") for i in range(60)]
        groups = sections(segments)
        self.assertIn(groups[1][0], groups[0])
        options = shortlist(segments, 600_000)
        self.assertGreaterEqual(len(options), 5)
        self.assertTrue(all(25_000 <= cue.end - cue.start <= 60_000 for cue in options))
        self.assertFalse(any(overlaps(first, second) for i, first in enumerate(options) for second in options[i + 1:]))
        offers = {"clips": [dict(id=number, title="Klip", reason="Powód") for number in [2, 1, 99, 2, 3]]}
        results = chosen_clips(offers, options)
        self.assertEqual([clip.start for clip in results], [options[i].start for i in (1, 0, 2)])

    def test_shortlist_covers_a_long_recording_with_bounded_model_input(self):
        cues = [Cue(i * 10_000, i * 10_000 + 9990, "Całe zdanie do testu.") for i in range(720)]
        for detailed, limit in ((False, 24), (True, 18)):
            with self.subTest(detailed=detailed):
                options = shortlist(cues, 7_200_000, detailed=detailed)
                self.assertLessEqual(len(options), limit)
                self.assertLess(options[0].start, 300_000)
                self.assertGreater(options[-1].end, 6_900_000)

    def test_visual_planning_uses_spoken_values_and_keeps_the_two_intervals_distinct(self):
        clip = Clip("Rozmowa", 5000, 20000)
        transcript = Transcript("pl", [
            Cue(5250, 6800, "Wcześniej montaż trwał 40 minut."), Cue(6900, 8700, "Teraz trwa 15 minut."),
            Cue(9500, 10800, "Najpierw czyścimy dźwięk."), Cue(10900, 12100, "Potem docinamy wypowiedź."),
            Cue(12200, 14800, "Na końcu kadrujemy klip."),
        ], [])
        rows = captions_for(clip, transcript)
        wrong = dict(first=1, last=2, mode="fullscreen", kind="comparison", title="Montaż", items=["40 minut", "12 minut"])
        self.assertEqual(proposed_visuals({"visuals": [wrong]}, rows, clip), [])
        full, overlay = fallback_visuals(rows, clip)
        self.assertEqual((full.mode, full.start, full.end, full.items), ("fullscreen", 5250, 8700, ["40 minut", "15 minut"]))
        self.assertEqual((overlay.mode, overlay.start, overlay.end), ("overlay", 9500, 14800))

    def test_cancel_stops_subprocess(self):
        work = Work()
        with self.assertRaises(Cancelled):
            with work.process([sys.executable, "-c", "import time; time.sleep(30)"]) as child:
                cancel = threading.Thread(target=work.cancel)
                cancel.start()
                child.wait(timeout=5)
                cancel.join()
        self.assertIsNotNone(child.returncode)

    def test_cinematic_proposal_requires_a_cyberattack_in_the_selected_clip(self):
        clip = Clip("Rozmowa", 10_000, 22_000)
        transcript = Transcript("pl", [
            Cue(10_500, 12_200, "Mówili o ataku"),
            Cue(12_300, 14_700, "hakerów na meksykański rząd."),
            Cue(15_500, 17_500, "Inny temat to włamanie do mieszkania."),
        ], [])
        visual, = cinematic_proposals(captions_for(clip, transcript), clip)
        self.assertEqual((visual.start, visual.end, visual.kind, visual.mode), (10_500, 14_700, "hackers", "fullscreen"))
        outside = Clip("Inny temat", 15_500, 22_000)
        self.assertEqual(cinematic_proposals(captions_for(outside, transcript), outside), [])

    def test_saved_network_visual_becomes_a_fullscreen_data_center_cutaway(self):
        card = Visual(1200, 6000, "overlay", "network", "Przesył danych do modeli AI")
        clip = Clip("Rozmowa", 0, 14_000, visuals=[card], dynamic=True)
        result, = edited_visuals(clip, [])
        self.assertEqual((result.start, result.end, result.kind, result.mode), (1200, 4200, "datacenter", "fullscreen"))
        self.assertEqual(clip.visuals, [card])
        cues = captions_for(clip, Transcript("pl", [Cue(4200, 5900, "Dalsza wypowiedź.")], []))
        self.assertIn("between(on,126,", punch_in(14_000, cues, 360, 640))

    def test_direct_links_require_https_without_embedded_credentials(self):
        self.assertEqual(https_url("https://example.org/video.mp4").hostname, "example.org")
        for url in ("http://example.org/video.mp4", "https://user@example.org/file", "file:///my/video.mp4"):
            with self.subTest(url=url), self.assertRaises(AppError):
                https_url(url)


@unittest.skipUnless(os.environ.get("SHORTOWNIA_TEST_MEDIA"), "Set SHORTOWNIA_TEST_MEDIA to the installed runtime directory")
class MediaTests(unittest.TestCase):
    def setUp(self):
        self.assets = Assets(Path(os.environ["SHORTOWNIA_TEST_MEDIA"]).resolve())
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def create_video(self, extension: str) -> Path:
        source = self.root / f"Zażółć.{extension}"
        capture(Work(), [str(self.assets.ffmpeg), "-v", "error", "-f", "lavfi", "-i", "color=red:s=320x360:r=30",
                         "-f", "lavfi", "-i", "color=blue:s=320x360:r=30", "-f", "lavfi", "-i",
                         "sine=frequency=800:sample_rate=48000", "-filter_complex", "[0:v][1:v]hstack[v]",
                         "-map", "[v]", "-map", "2:a", "-t", "2", "-c:v", "libx264", "-c:a", "aac", str(source)],
                "Could not create source fixture")
        return source

    def info(self, path: Path) -> list[dict]:
        return json.loads(capture(Work(), [str(self.assets.ffprobe), "-v", "error", "-show_streams", "-of", "json",
                                           str(path)], "Could not probe output"))["streams"]

    def frame_bytes(self, path: Path, area: str, seconds="0.5") -> bytes:
        result = subprocess.run([str(self.assets.ffmpeg), "-v", "error", "-ss", seconds, "-i", str(path),
                                 "-frames:v", "1", "-vf", f"crop={area}", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
                                capture_output=True, check=True)
        return result.stdout

    def test_import_preview_and_export_with_captions_and_audio(self):
        for name in ("mp4", "mov"):
            with self.subTest(name=name):
                source = self.create_video(name)
                project = inspect_video(self.assets.ffprobe, source, Work())
                self.assertEqual(project.duration, 2000)
                self.assertTrue(project.has_audio)
        project.transcript = Transcript("pl", [], [Cue(400, 1300, "Zażółć gęślą jaźń")])
        first = Clip("Klip", 200, 1500, horizontal=0, approved=True)
        second = Clip("Klip", 200, 1500, horizontal=100, captions=False, approved=True)
        project.clips = [first, second, Clip("Szkic", 0, 500)]
        preview = self.root / "preview.mp4"
        render(self.assets.ffmpeg, project, first, preview, Work(), preview=True)
        with_captions = self.frame_bytes(preview, "268:88:46:464")
        first.captions = False
        plain = self.root / "plain.mp4"
        render(self.assets.ffmpeg, project, first, plain, Work(), preview=True)
        self.assertNotEqual(with_captions, self.frame_bytes(plain, "268:88:46:464"))
        first.captions = True
        outputs = export_clips(self.assets.ffmpeg, project, self.root, Work())
        self.assertEqual([p.name for p in outputs], ["Klip.mp4", "Klip (2).mp4"])
        for output in outputs:
            vs, audio = self.info(output)
            self.assertEqual((vs["codec_name"], vs["width"], vs["height"], vs["avg_frame_rate"]), ("h264", 1080, 1920, "30/1"))
            self.assertEqual(audio["codec_name"], "aac")
            self.assertAlmostEqual(float(vs["duration"]), 1.3, delta=0.04)
            self.assertAlmostEqual(float(vs["duration"]), float(audio["duration"]), delta=0.04)
        red = self.frame_bytes(outputs[0], "2:2:500:500")[:3]
        blue = self.frame_bytes(outputs[1], "2:2:500:500")[:3]
        self.assertGreater(red[0], red[2])
        self.assertGreater(blue[2], blue[0])

    def test_invalid_video_fails(self):
        source = self.root / "invalid.mp4"
        source.write_bytes(b"bad file")
        with self.assertRaises(AppError):
            inspect_video(self.assets.ffprobe, source, Work())

    def test_caption_position_moves_text_on_both_axes(self):
        project = inspect_video(self.assets.ffprobe, self.create_video("mp4"), Work())
        project.transcript = Transcript("pl", [Cue(0, 1400, "Napisy")], [])
        clip = Clip("Klip", 0, 1500, caption_x=70, caption_y=30)
        output = self.root / "position.mp4"
        render(self.assets.ffmpeg, project, clip, output, Work(), preview=True)
        region = self.frame_bytes(output, "96:56:204:140")
        self.assertTrue(any(r > 210 and g > 210 and b > 210 for r, g, b in zip(region[::3], region[1::3], region[2::3])))
        region = self.frame_bytes(output, "100:56:130:500")
        self.assertFalse(any(r > 210 and g > 210 and b > 210 for r, g, b in zip(region[::3], region[1::3], region[2::3])))

    def test_fullscreen_and_overlay_use_source_time_and_keep_audio(self):
        project = inspect_video(self.assets.ffprobe, self.create_video("mp4"), Work())
        clip = Clip("Klip", 100, 1950, horizontal=0, captions=False, visuals=[
            Visual(250, 950, "fullscreen", "comparison", "Czas montażu", ["40 minut", "15 minut"]),
            Visual(1050, 1750, "overlay", "steps", "Uszkodzenie mózgu", ["Impulsy", "Połączenia"]),
        ])
        output = self.root / "animations.mp4"
        render(self.assets.ffmpeg, project, clip, output, Work(), preview=True)
        high, low = "2:2:65:73", "2:2:65:370"
        self.assertGreater(self.frame_bytes(output, low, "0.07")[0], 220)
        self.assertLess(self.frame_bytes(output, low, "0.4")[0], 60)
        self.assertLess(self.frame_bytes(output, high, "1.2")[0], 140)
        self.assertGreater(self.frame_bytes(output, low, "1.2")[0], 220)
        area = "220:110:70:25"
        self.assertNotEqual(self.frame_bytes(output, area, "1.12"), self.frame_bytes(output, area, "1.55"))
        self.assertGreater(self.frame_bytes(output, high, "1.77")[0], 220)
        video, audio = self.info(output)
        self.assertAlmostEqual(float(video["duration"]), float(audio["duration"]), delta=0.04)

    def test_film_cutaway_inserts_actual_motion_without_replacing_audio(self):
        project = inspect_video(self.assets.ffprobe, self.create_video("mp4"), Work())
        clip = Clip("Atak hakerów", 0, 1900, horizontal=0, captions=False, visuals=[
            Visual(0, 900, "fullscreen", "hackers", "Atak hakerów"),
            Visual(1000, 1750, "overlay", "hackers", "Atak hakerów"),
        ])
        output = self.root / "film-cutaway.mp4"
        render(self.assets.ffmpeg, project, clip, output, Work(), preview=True)
        area = "100:100:140:260"
        self.assertNotEqual(self.frame_bytes(output, area, "0.12"), self.frame_bytes(output, area, "0.74"))
        below = "2:2:65:370"
        entry = self.frame_bytes(output, below, "0")[0]
        blended = self.frame_bytes(output, below, "0.1")[0]
        cinematic = self.frame_bytes(output, below, "0.35")[0]
        returning = self.frame_bytes(output, below, "0.81")[0]
        self.assertGreater(entry, 220)
        self.assertLess(cinematic, 150)
        self.assertTrue(cinematic < blended < entry)
        self.assertTrue(cinematic < returning < entry)
        self.assertGreater(self.frame_bytes(output, "2:2:65:370", "1.3")[0], 220)
        self.assertLess(self.frame_bytes(output, "2:2:65:150", "1.3")[0], 150)
        video, audio = self.info(output)
        self.assertAlmostEqual(float(video["duration"]), float(audio["duration"]), delta=0.04)


if __name__ == "__main__":
    unittest.main()
