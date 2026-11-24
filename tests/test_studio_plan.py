import unittest

from shortownia.core import AppError, Clip, Cue, Visual
from shortownia.studio_plan import build_plan, local_plan


class StudioPicturePlanTests(unittest.TestCase):
    def test_local_plan_marks_a_cutaway_overlay_and_uncovered_spans(self):
        clip = Clip("Rozmowa", 10000, 30000)
        rows = [Cue(0, 2300, "Chcę wyjaśnić, co zaszło."),
                Cue(3500, 5500, "Opowiada o cyberataku."),
                Cue(10000, 12500, "Udział wyniósł 32%."),
                Cue(15000, 17600, "Tak to oceniam.")]
        plan = local_plan(clip, rows)
        self.assertEqual([(row["start"], row["end"], row["mode"]) for row in plan], [
            (0, 3500, "speaker"), (3500, 6500, "fullscreen"), (6500, 10000, "speaker"),
            (10000, 13000, "overlay"), (13000, 20000, "speaker"),
        ])
        self.assertEqual(plan[3]["what"], "32%")
        self.assertEqual(plan[3]["quote"], "Udział wyniósł 32%.")
        self.assertFalse(clip.visuals)

    def test_model_times_are_relative_and_must_not_overlap_edits_or_clip_end(self):
        clip = Clip("Rozmowa", 10000, 20000, visuals=[Visual(12500, 15500, "fullscreen", "hackers", "Ujęcie")])
        rows = [Cue(3000, 5100, "W centrum miasta."), Cue(9200, 10000, "Koniec.")]
        shot = {"cue": 0, "duration_ms": 2000, "kind": "city", "what": "Miasto nocą", "why": "Kontekst"}
        for cue in range(2):
            with self.subTest(cue=cue), self.assertRaises(AppError):
                build_plan(clip, rows, [{**shot, "cue": cue}])
