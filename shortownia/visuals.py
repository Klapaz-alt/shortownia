import re
from pathlib import Path
from textwrap import wrap

from .core import AppError, Clip, Visual
from .motion import ASSET_ID, scene_kind


VISUAL_MODES = {"fullscreen": "Pełny ekran", "overlay": "Nakładka"}
VISUAL_KINDS = {"hackers": "Filmowa wstawka: hakerzy", "datacenter": "Filmowa wstawka: centrum danych",
                "brain": "Scena mózgu i impulsów", "network": "Scena przepływu w sieci",
                "headline": "Plansza / liczba", "comparison": "Porównanie", "steps": "Schemat kroków"}
GENERATED_KIND_LABEL = "Wygenerowana scena 3D"
MAX_VISUALS = 4
MAX_VISUAL_TITLE = 56
MAX_VISUAL_ITEM = 26
COMPARABLE_VALUE = re.compile(r"(\d{1,9}(?:[.,]\d{1,6})?)\s*(\D*)")


def visual_from_data(data: dict, duration: int) -> Visual:
    start, end = data.get("start"), data.get("end")
    if type(start) is not int or type(end) is not int or not 0 <= start < end <= duration or not 700 <= end - start <= 12_000:
        raise AppError("Animacja musi trwać od 0,7 do 12 sekund i mieścić się w nagraniu.")
    mode, kind = data.get("mode"), data.get("kind")
    if mode not in tuple(VISUAL_MODES) or kind not in (*VISUAL_KINDS, "generated"):
        raise AppError("Wybierz dostępny tryb i rodzaj animacji.")
    asset_id = ""
    if kind == "generated":
        asset_id = data.get("asset_id")
        if not isinstance(asset_id, str) or not ASSET_ID.fullmatch(asset_id):
            raise AppError("Wybierz wygenerowaną przebitkę.")
    raw_title, raw_items = data.get("title"), data.get("items")
    if not isinstance(raw_title, str) or not isinstance(raw_items, list) or not all(isinstance(item, str) for item in raw_items):
        raise AppError("Podaj tekst animacji.")
    title = " ".join(raw_title.split())
    items = [" ".join(item.split()) for item in raw_items if item.split()]
    min_items, max_items = {"generated": (0, 0), "hackers": (0, 0), "datacenter": (0, 0), "brain": (0, 0), "network": (0, 0), "headline": (0, 1),
                            "comparison": (2, 2), "steps": (2, 3)}[kind]
    if not title or len(title) > MAX_VISUAL_TITLE:
        raise AppError(f"Podaj tytuł animacji do {MAX_VISUAL_TITLE} znaków.")
    if not min_items <= len(items) <= max_items or any(len(item) > MAX_VISUAL_ITEM for item in items):
        raise AppError(f"Sprawdź liczbę elementów szablonu i skróć każdy do {MAX_VISUAL_ITEM} znaków.")
    if kind == "comparison" and items[0].casefold() == items[1].casefold():
        raise AppError("Podaj dwie różne wartości do porównania.")
    return Visual(start, end, mode, kind, title, items, asset_id)


def validate_visuals(data: list, duration: int) -> list[Visual]:
    if not isinstance(data, list) or len(data) > MAX_VISUALS or not all(isinstance(item, dict) for item in data):
        raise AppError(f"W klipie można zapisać do {MAX_VISUALS} animacji.")
    visuals = sorted((visual_from_data(item, duration) for item in data), key=lambda item: item.start)
    if any(left.end > right.start for left, right in zip(visuals, visuals[1:])):
        raise AppError("Ustaw czasy tak, aby animacje się nie nakładały.")
    return visuals


def write_visuals(path: Path, clip: Clip, ass_time) -> bool:
    events = []
    for visual in clip.visuals:
        if scene_kind(visual):
            continue
        start, end = max(visual.start, clip.start) - clip.start, min(visual.end, clip.end) - clip.start
        if end - start >= 10:
            draw_visual(events, ass_time, start, end, visual)
    if not events:
        return False
    header = """[Script Info]
ScriptType: v4.00+
PlayResX: 1080
PlayResY: 1920
ScaledBorderAndShadow: yes
WrapStyle: 2

[V4+ Styles]
Format: Name,Fontname,Fontsize,PrimaryColour,SecondaryColour,OutlineColour,BackColour,Bold,Italic,Underline,StrikeOut,ScaleX,ScaleY,Spacing,Angle,BorderStyle,Outline,Shadow,Alignment,MarginL,MarginR,MarginV,Encoding
Style: Visual,Arial,60,&H00FFFFFF,&H00FFFFFF,&H00000000,&H00000000,0,0,0,0,100,100,0,0,1,0,0,7,0,0,0,1

[Events]
Format: Layer,Start,End,Style,Name,MarginL,MarginR,MarginV,Effect,Text
"""
    path.write_text(header + "\n".join(events) + "\n", encoding="utf-8")
    return True


def comparison_ratios(items: list[str]) -> list[float]:
    matches = [COMPARABLE_VALUE.fullmatch(item) for item in items]
    if not all(matches) or len({match[2].strip().casefold() for match in matches}) != 1:
        return []
    values = [float(match[1].replace(",", ".")) for match in matches]
    largest = max(values)
    return [value / largest for value in values] if largest else []


def draw_visual(events: list[str], ass_time, start: int, end: int, visual: Visual) -> None:
    full = visual.mode == "fullscreen"
    duration = end - start
    accent, ink, light = "D8E874", "211A12", "F8F8EF"
    muted, panel = "C9BFAC", "3B3025"

    def event(layer: int, x: int, y: int, content: str, tags: str, delay=0, animated=True):
        delay = min(delay, duration // 3)
        motion = min(300, max(1, (duration - delay) // 2))
        position = (rf"\move({x},{y + 22},{x},{y},0,{motion})\fad({motion},0)" if animated
                    else rf"\pos({x},{y})")
        text = "{" + rf"\an7{position}{tags}" + "}" + content
        events.append(f"Dialogue: {layer},{ass_time(start + delay)},{ass_time(end + 9)},Visual,,0,0,0,,{text}")

    def rectangle(layer, x, y, width, height, color, *, alpha="00", delay=0, animated=True):
        shape = f"m 0 0 l {width} 0 {width} {height} 0 {height}"
        event(layer, x, y, shape, rf"\1c&H{color}&\1a&H{alpha}&\p1", delay, animated)

    def text(layer, x, y, value, size, color, width, *, bold=False, delay=0):
        safe = value.translate(str.maketrans({"\\": "＼", "{": "｛", "}": "｝"}))
        lines = wrap(safe, width, break_on_hyphens=False)
        event(layer, x, y, r"\N".join(lines), rf"\1c&H{color}&\fs{size}\b{int(bold)}", delay)

    if full:
        rectangle(0, 0, 0, 1080, 1920, ink, animated=False)
        rectangle(1, 0, 345, 18, 1070, accent, animated=False)
        rectangle(1, 916, 112, 70, 70, accent, alpha="68", animated=False)
        rectangle(1, 940, 136, 70, 70, panel, animated=False)
        x, y, width = 108, 555, 864
        title_size, title_width = 89, 17
    else:
        panel_height = {"headline": 295, "comparison": 352, "steps": 346}[visual.kind]
        rectangle(0, 76, 160, 928, panel_height, ink, alpha="12", animated=False)
        rectangle(1, 76, 160, 9, panel_height, accent, animated=False)
        x, y, width = 115, 194, 850
        title_size, title_width = 53, 26

    text(2, x, y, visual.title, title_size, light, title_width, bold=True)
    if visual.kind == "headline":
        if visual.items:
            body_y = y + (400 if full else 178)
            rectangle(1, x, body_y - 18, 90, 5, accent, delay=120)
            text(2, x, body_y, visual.items[0], 92 if full else 53, accent, 19 if full else 26, bold=True, delay=150)
        return

    body_y = y + (405 if full else 179)
    if visual.kind == "comparison":
        gap = 24
        card_width = (width - gap) // 2
        for index, item in enumerate(visual.items):
            card_x, delay = x + index * (card_width + gap), 140 + index * 150
            card_height = 210 if full else 132
            rectangle(1, card_x, body_y, card_width, card_height, panel, delay=delay)
            rectangle(2, card_x, body_y, card_width, 5, accent if index == 1 else muted, delay=delay)
            text(3, card_x + 20, body_y + 15, item, 59 if full else 42, light, 12 if full else 16,
                 bold=True, delay=delay)
        for index, ratio in enumerate(comparison_ratios(visual.items)):
            bar_x = x + index * (card_width + gap) + 20
            bar_y, bar_width, thickness = body_y + card_height - 24, card_width - 40, 9
            delay = 270 + index * 150
            rectangle(2, bar_x, bar_y, bar_width, thickness, muted, alpha="B0", delay=delay, animated=False)
            if ratio:
                right = bar_x + max(1, round(bar_width * ratio))
                clip = lambda edge: rf"\clip({bar_x},{bar_y},{edge},{bar_y + thickness})"
                tags = rf"\1c&H{accent}&\p1{clip(bar_x + 1)}\t(0,350,{clip(right)})"
                shape = f"m 0 0 l {bar_width} 0 {bar_width} {thickness} 0 {thickness}"
                event(3, bar_x, bar_y, shape, tags, delay, animated=False)
    else:
        for index, item in enumerate(visual.items):
            delay = 120 + index * 120
            if full:
                item_x, item_y, cell_width, height = x, body_y + index * 145, width, 123
            else:
                cell_width = (width - 12 * (len(visual.items) - 1)) // len(visual.items)
                item_x, item_y, height = x + index * (cell_width + 12), body_y, 128
            rectangle(1, item_x, item_y, cell_width, height, panel, delay=delay)
            text(2, item_x + 15, item_y + 10, str(index + 1), 47 if full else 34, accent, 1, bold=True, delay=delay)
            text(2, item_x + (70 if full else 15), item_y + (12 if full else 47), item,
                 57 if full else 33, light, 24 if full else 14, bold=True, delay=delay)
