from math import ceil, pi, sin
from pathlib import Path

import manim as m
import numpy as np


TEAL = "#91F8E2"
INK = "#091322"
BLUE = "#426B91"
AMBER = "#FFAC70"
WHITE = "#ECFDFF"


def point(x, y):
    return np.array([x, y, 0.0])


def curve(points, color=BLUE, width=3, opacity=1):
    return m.VMobject(stroke_color=color, stroke_width=width, stroke_opacity=opacity).set_points_smoothly(
        [point(*xy) for xy in points]
    )


def brain(disruption):
    outline = [(0, 1.82), (-0.6, 2.17), (-1.25, 1.94), (-1.83, 1.4), (-2.03, 0.8), (-2.13, 0.13),
               (-2.02, -0.6), (-1.7, -1.26), (-1.18, -1.78), (-0.57, -1.87), (-0.1, -1.48), (0, 1.82)]
    folds = [
        [(-1.52, 1.6), (-1.55, 1.19), (-1.07, 0.99), (-0.8, 1.18), (-0.79, 1.62)],
        [(-1.94, 0.45), (-1.62, 0.72), (-1.17, 0.6), (-0.83, 0.28), (-0.48, 0.49), (-0.35, 0.91)],
        [(-1.79, -0.44), (-1.53, -0.11), (-1.19, -0.18), (-0.95, -0.53), (-0.53, -0.73), (-0.34, -0.42)],
        [(-1.55, -1.1), (-1.15, -0.92), (-0.83, -1.22), (-0.77, -1.59)],
    ]
    body = m.VGroup()
    for side in (-1, 1):
        positions = [(side * (x - 0.08), y) for x, y in outline]
        hemisphere = m.VMobject(stroke_color=TEAL, stroke_width=3)
        hemisphere.set_points_as_corners([point(*xy) for xy in positions]).make_smooth()
        hemisphere.set_fill("#143352", opacity=0.94)
        body.add(hemisphere)
        body.add(*(curve([(side * (x - 0.08), y) for x, y in fold], BLUE, 4, 0.88) for fold in folds))
    tracks = [
        curve([(-1.62, -0.95), (-1.15, -0.33), (-0.62, 0.08), (0.12, 0.11), (0.86, 0.57), (1.58, 1.14)], TEAL, 2, 0.54),
        curve([(-1.57, 1.16), (-0.82, 0.86), (-0.36, 0.28), (0.31, -0.39), (0.94, -0.56), (1.67, -1.02)], TEAL, 2, 0.5),
        curve([(-1.55, -0.79), (-0.9, -0.68), (-0.29, -0.47), (0.46, -0.76), (1.02, -1.11)], TEAL, 2, 0.55),
    ]
    return body, tracks, point(0.85, 0.59) if disruption else None


def network():
    nodes = [(-2.6, 0.34), (-1.02, 1.3), (-1.03, -1.1), (0.76, 0.15), (2.56, 1.02), (2.56, -0.79)]
    edges = [(0, 1, 3, 4), (0, 2, 3, 5), (1, 3, 5), (2, 3, 4)]
    body = m.VGroup()
    for index, (x, y) in enumerate(nodes):
        size = 0.31 if index == 3 else 0.23
        outer = m.Circle(radius=size + 0.14, color=BLUE, stroke_width=2, stroke_opacity=0.7)
        core = m.Circle(radius=size, color=TEAL, stroke_width=2, fill_color="#214868", fill_opacity=1)
        body.add(m.VGroup(outer, core).move_to(point(x, y)))
    tracks = [curve([nodes[i] for i in edge], TEAL, 2, 0.48) for edge in edges]
    return body, tracks, None


class Illustration(m.Scene):
    def __init__(self, job):
        self.job = job
        super().__init__()

    def construct(self):
        job = self.job
        full = job["mode"] == "fullscreen"
        seconds = ceil((job["end"] - job["start"]) * 30 / 1000) / 30
        time = m.ValueTracker(job["source_offset"] / 1000)
        center = point(0, 0.2 if full else 4.57)
        scale = 1.17 if full else 0.46
        if full:
            self.add(m.Rectangle(width=8.05, height=14.3, stroke_width=0, fill_color=INK, fill_opacity=1))
            for radius in (2.95, 3.25, 3.58):
                self.add(m.Circle(radius=radius, stroke_color=BLUE, stroke_width=1.4, stroke_opacity=0.35).move_to(center))
        else:
            panel = m.RoundedRectangle(width=6.65, height=3.83, corner_radius=0.25,
                                       fill_color=INK, fill_opacity=0.89, stroke_color=BLUE, stroke_width=2)
            self.add(panel.move_to(center))

        body, tracks, alert = brain(job["disruption"]) if job["scene"] == "brain" else network()
        body.scale(scale, about_point=m.ORIGIN).shift(center)
        for track in tracks:
            track.scale(scale, about_point=m.ORIGIN).shift(center)
        self.add(body, *tracks)
        if alert is not None:
            location = center + scale * alert
            halo = m.Circle(radius=0.39 * scale, stroke_width=0, fill_color=AMBER, fill_opacity=0.19).move_to(location)
            ring = m.Circle(radius=0.27 * scale, stroke_color=AMBER, stroke_width=3).move_to(location)
            ring.add_updater(lambda obj: obj.set_width(scale * (0.46 + 0.2 * (1 + sin(time.get_value() * 7)))))
            self.add(halo, ring)

        for index, track in enumerate(tracks):
            for offset in (0, 0.48):
                spark = m.Dot(radius=0.062 * scale, color=WHITE)
                glow = m.Dot(radius=0.17 * scale, color=TEAL, fill_opacity=0.24, stroke_width=0)
                pulse = m.VGroup(glow, spark)

                def move(obj, path=track, phase=index * 0.24 + offset, blocked=alert is not None and index == 0):
                    progress = (time.get_value() * (0.69 if blocked else 0.88) + phase) % 1
                    obj.move_to(path.point_from_proportion(progress * 0.79 if blocked else progress))
                    obj.set_opacity((0.29 if blocked else 0.47) + (0.45 * sin(pi * progress)))

                pulse.add_updater(move)
                move(pulse)
                self.add(pulse)

        caption = m.Text(job["title"], font="Segoe UI", weight="BOLD", color=WHITE, font_size=43 if full else 27)
        if caption.width > 6.3:
            caption.scale_to_fit_width(6.3)
        caption.move_to(point(0, 4.8 if full else 6.01))
        self.add(caption)
        items = job["items"]
        for index, item in enumerate(items):
            x = (index - (len(items) - 1) / 2) * (6.1 / len(items))
            label = m.Text(item, font="Segoe UI", color=TEAL, font_size=23 if full else 17)
            if label.width > 5.8 / len(items):
                label.scale_to_fit_width(5.8 / len(items))
            self.add(label.move_to(point(x, -3.65 if full else 3.12)))
        self.play(time.animate.increment_value(seconds), run_time=seconds, rate_func=m.linear)


def render_scene(job: dict) -> None:
    output = Path(job["output"])
    media = output.parent / output.stem
    with m.tempconfig({
        "media_dir": output.stem, "output_file": output.stem, "format": "mov",
        "pixel_width": job["width"], "pixel_height": job["height"], "frame_width": 8.0, "frame_height": 128 / 9,
        "frame_rate": 30, "transparent": True, "disable_caching": True,
        "progress_bar": "none", "verbosity": "WARNING",
    }):
        Illustration(job).render()
    generated = next(media.rglob(output.name), None)
    if generated is None:
        raise RuntimeError("Manim nie zapisał animacji.")
    generated.replace(output)
