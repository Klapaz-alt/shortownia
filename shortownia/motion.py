"""Manim scenes and the local worker interface used by preview and export."""

import json
import re
import sys
from dataclasses import asdict
from pathlib import Path

from .core import Clip, Visual


def scene_kind(visual: Visual) -> str | None:
    if visual.kind in ("brain", "network"):
        return visual.kind
    text = " ".join([visual.title, *visual.items]).casefold()
    if re.search(r"\b(mózg\w*|neuron\w*|brain|neurons?)\b", text):
        return "brain"
    if visual.kind == "steps":
        return "network"
    return None


def motion_jobs(folder: Path, clip: Clip, width: int, height: int) -> list[dict]:
    jobs = []
    for visual in clip.visuals:
        kind = scene_kind(visual)
        start, end = max(clip.start, visual.start), min(clip.end, visual.end)
        if kind and end - start >= 34:
            jobs.append({
                **asdict(visual), "scene": kind, "source_offset": start - visual.start,
                "start": start - clip.start, "end": end - clip.start,
                "width": min(width, 540), "height": min(height, 960),
                "disruption": bool(re.search(r"uszkodz|zaburze|uraz|damage|injur", " ".join(
                    [visual.title, *visual.items]).casefold())),
                "output": str(folder / f"motion-{len(jobs)}.mov"),
            })
    return jobs


def worker_args(path: Path) -> list[str]:
    entry = [] if getattr(sys, "frozen", False) else [str(Path(__file__).resolve().parents[1] / "main.py")]
    return [sys.executable, *entry, "--render-motion", str(path)]


def run_worker(manifest: str) -> None:
    from .motion_scenes import render_scene

    for job in json.loads(Path(manifest).read_text(encoding="utf-8")):
        render_scene(job)
