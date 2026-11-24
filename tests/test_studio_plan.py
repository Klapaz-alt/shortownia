import unittest
from types import SimpleNamespace
from unittest.mock import patch

from shortownia.core import AppError, Clip, Cue, Project, Transcript, Visual
from shortownia.studio_plan import build_plan, local_plan, propose


class StudioPicturePlanTests(unittest.TestCase):
    def test_codex_keeps_usable_shots_when_generated_slots_are_exhausted(self):
        clip = Clip("Rozmowa", 0, 12000)
        project = Project("Film", "synthetic.mp4", 12000, True, transcript=Transcript("pl", [
            Cue(1000, 2300, "Panorama miasta"), Cue(4000, 5300, "Metafora z obiektami"),
            Cue(7000, 8500, "Udział wyniósł 32%."),
        ], []))
        shots = [{"cue": i, "duration_ms": 1800, "kind": kind, "what": kind, "why": "Kontekst"}
                 for i, kind in enumerate(("city", "objects", "headline"))]
        app = SimpleNamespace(assets=object())
        with patch("shortownia.studio_plan.ask_codex", return_value={"shots": shots}) as ask:
            plan = propose(app, project, clip, None)
            self.assertEqual([row["kind"] for row in plan["rows"] if row["mode"] != "speaker"], ["city", "headline"])
            generated = Visual(3500, 5200, "fullscreen", "generated", "Moja scena", asset_id="a" * 32)
            clip.visuals = [generated]
            plan = propose(app, project, clip, None)
            allowed = ask.call_args.kwargs["schema"]["properties"]["shots"]["items"]["properties"]["kind"]["enum"]
            self.assertEqual(set(allowed), {"hackers", "datacenter", "headline"})
            self.assertEqual([row["kind"] for row in plan["rows"] if row["mode"] != "speaker"], ["headline"])
            self.assertEqual(clip.visuals, [generated])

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

    def test_model_direction_survives_in_the_timed_shot(self):
        clip = Clip("Rozmowa", 10000, 20000)
        rows = [Cue(2300, 4300, "Wjeżdżamy w zabudowę miasta.")]
        direction = {"composition": "Ulica w osi kadru i zabudowa po bokach.", "action": "Światła przesuwają się w głąb ulicy.",
                     "camera": "Przesunięcie od czoła budynku do osi ulicy.", "lighting": "Okna świecą ciepło na chłodnym tle.",
                     "transition": "Wejdź na słowie wjeżdżamy i wróć w trakcie ruchu świateł."}
        shot = {"cue": 0, "duration_ms": 2100, "kind": "city", "what": "Przejazd przez miasto", "why": "Kontekst",
                "direction": direction}
        row = build_plan(clip, rows, [shot])[1]
        self.assertEqual((row["start"], row["end"], row["quote"]), (2300, 4400, rows[0].text))
        self.assertEqual(row["direction"], direction)
