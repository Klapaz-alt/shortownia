"""Manim scenes and the local worker interface used by preview and export."""

import json
import re
import sys
from dataclasses import asdict, replace
from pathlib import Path

from .core import AppError, Clip, Visual

HACKER = re.compile(r"\b(?:haker\w*|hacker\w*|hakuj\w*|hack(?:ing|ed)?)\b", re.I)
CYBER_ATTACK = re.compile(r"\b(?:cyberatak\w*|cyber[ -]?attack\w*)\b", re.I)
ATTACK = re.compile(r"\b(?:atak\w*|attack\w*|włama\w*|breach\w*)\b", re.I)
BROLL_DIR = Path(__file__).resolve().with_name("broll")
ASSET_ID = re.compile(r"[a-f0-9]{32}")
GENERATED_DIRECTORY = "generated-scenes"
GENERATED_DURATION = 3000
BROLL = {"hackers": (4000, "Atak hakerów"), "datacenter": (3000, "Przepływ danych w centrum obliczeniowym")}
COMPUTING = re.compile(r"\b(?:model\w*\s*ai|ai|sztuczn\w* inteligenc\w*|serwer\w*|centr\w* (?:danych|obliczeniow\w*)|data cent[er]+\w*)\b", re.I)
DATA_FLOW = re.compile(r"\b(?:danych|dane|przesył\w*|transfer\w*|oblicz\w*|pakiet\w*|inference|training|data|signal\w*)\b", re.I)


def cyberattack_topic(text: str) -> bool:
    return bool(CYBER_ATTACK.search(text) or (HACKER.search(text) and ATTACK.search(text)))


def cinematic_kind(text: str) -> str | None:
    if cyberattack_topic(text):
        return "hackers"
    if COMPUTING.search(text) and DATA_FLOW.search(text):
        return "datacenter"
    return None


def cinematic_proposals(rows, clip: Clip) -> list[Visual]:
    for index, row in enumerate(rows):
        last = row
        kind = cinematic_kind(row.text)
        if not kind and index + 1 < len(rows):
            following = rows[index + 1]
            if following.start - row.end <= 1000 and following.end - row.start <= 6000:
                last = following
                kind = cinematic_kind(f"{row.text} {following.text}")
        if kind:
            seconds, title = BROLL[kind]
            duration = min(clip.end - clip.start - row.start, max(seconds - 800, min(last.end - row.start, seconds + 500)))
            if duration >= 1300:
                return [Visual(clip.start + row.start, clip.start + row.start + duration, "fullscreen", kind, title)]
    return []


def edited_visuals(clip: Clip, rows) -> list[Visual]:
    result = []
    for visual in clip.visuals:
        kind = cinematic_kind(" ".join([visual.title, *visual.items]))
        if visual.kind in ("network", "steps") and kind:
            end = min(visual.end, visual.start + BROLL[kind][0])
            result.append(replace(visual, end=end, mode="fullscreen", kind=kind, items=[]))
        elif not clip.dynamic or visual.kind not in ("network", "steps"):
            result.append(visual)
    if clip.dynamic and not any(scene_kind(visual) in (*BROLL, "generated") and visual.start < clip.end and clip.start < visual.end
                                for visual in result):
        for scene in cinematic_proposals(rows, clip):
            if not any(scene.start < visual.end and visual.start < scene.end for visual in result):
                result.append(scene)
    return sorted(result, key=lambda visual: visual.start)


def scene_kind(visual: Visual) -> str | None:
    if visual.kind in ("brain", "network", "generated", *BROLL):
        return visual.kind
    text = " ".join([visual.title, *visual.items]).casefold()
    if kind := cinematic_kind(text):
        return kind
    if re.search(r"\b(mózg\w*|neuron\w*|brain|neurons?)\b", text):
        return "brain"
    if visual.kind == "steps":
        return "network"
    return None


def motion_jobs(folder: Path, clip: Clip, width: int, height: int, generated_dir: Path) -> list[dict]:
    jobs = []
    for visual in clip.visuals:
        kind = scene_kind(visual)
        start, end = max(clip.start, visual.start), min(clip.end, visual.end)
        if kind and end - start >= 34:
            asset = folder / f"motion-{len(jobs)}.mov"
            duration = 0
            if kind == "generated":
                if not ASSET_ID.fullmatch(visual.asset_id):
                    raise AppError("Nieprawidłowy identyfikator wygenerowanej przebitki.")
                asset = generated_dir / f"{visual.asset_id}.mp4"
                if not asset.is_file():
                    raise AppError("Brakuje wygenerowanej przebitki. Możesz utworzyć ją ponownie w montażu klipu.")
                duration = GENERATED_DURATION
            elif kind in BROLL:
                asset, duration = BROLL_DIR / f"{kind}.mp4", BROLL[kind][0]
            jobs.append({
                **asdict(visual), "scene": kind, "source_offset": start - visual.start,
                "start": start - clip.start, "end": end - clip.start,
                "width": min(width, 540), "height": min(height, 960),
                "disruption": bool(re.search(r"uszkodz|zaburze|uraz|damage|injur", " ".join(
                    [visual.title, *visual.items]).casefold())),
                "output": str(asset), "asset_duration": duration, "visual_duration": visual.end - visual.start,
            })
    return jobs


def worker_args(path: Path) -> list[str]:
    entry = [] if getattr(sys, "frozen", False) else [str(Path(__file__).resolve().parents[1] / "main.py")]
    return [sys.executable, *entry, "--render-motion", str(path)]


def run_worker(manifest: str) -> None:
    from .motion_scenes import render_scene

    for job in json.loads(Path(manifest).read_text(encoding="utf-8")):
        render_scene(job)
