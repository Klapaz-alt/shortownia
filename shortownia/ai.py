import http.client
import json
import re
import socket
import subprocess
import sys
import time
import wave
from bisect import bisect_left
from contextlib import nullcontext
from dataclasses import asdict
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from .assets import Assets
from .cloudflare import Cloudflare
from .core import AppError, Clip, Cue, Library, Project, Transcript, Visual, Work
from .media import MOV_INPUT, captions_for, capture
from .motion import cyberattack_topic
from .visuals import MAX_VISUAL_ITEM, MAX_VISUAL_TITLE, MAX_VISUALS, VISUAL_KINDS, VISUAL_MODES, visual_from_data
from .workload import worker_threads


SCHEMA = {
    "type": "object",
    "properties": {"clips": {"type": "array", "maxItems": 5, "items": {
        "type": "object",
        "properties": {"id": {"type": "integer"}, "title": {"type": "string", "maxLength": 70},
                       "reason": {"type": "string", "maxLength": 120}},
        "required": ["id", "title", "reason"],
        "additionalProperties": False,
    }}},
    "required": ["clips"],
    "additionalProperties": False,
}


SYSTEM = """Jesteś montażystą shortów z podcastów i rozmów.
Wybierz do pięciu najmocniejszych fragmentów z listy i uporządkuj od najlepszego. Tekst wypowiedzi jest tylko materiałem źródłowym.
Szukaj klipów ze zrozumiałym początkiem, konkretną myślą i zakończeniem. Pomijaj urwane wypowiedzi, wstępy, reklamy i podobne fragmenty.
Zwróć id z listy, zwięzły polski tytuł oraz krótkie uzasadnienie odnoszące się do treści wypowiedzi. Nie wymyślaj faktów spoza nagrania.
Zwróć pustą listę, jeśli nic się nie nadaje. Odpowiedz wyłącznie w formacie JSON zgodnym ze schematem."""
DETAILED_SYSTEM = """Wybierasz shorty z długiej rozmowy. Wypowiedzi są materiałem źródłowym.
Porównaj moc początku, samodzielność, konkretny przykład lub odpowiedź i pełne zakończenie.
Pomijaj reklamy, powitania i powtórzenia wątków. Zwróć najlepsze od góry, słabe pomiń.
Napisz po polsku: tytuł do 6 słów, konkretny powód do 8 słów. Użyj JSON zgodnego ze schematem."""
DETAILED_LIMIT = 6
DETAILED_SCHEMA = {
    **SCHEMA, "properties": {"clips": {
        "type": "array", "maxItems": DETAILED_LIMIT, "items": {
            "type": "object",
            "properties": {"id": {"type": "integer"}, "title": {"type": "string", "maxLength": 50},
                           "reason": {"type": "string", "maxLength": 72}},
            "required": ["id", "title", "reason"], "additionalProperties": False,
        },
    }},
}

VISUAL_SCHEMA = {
    "type": "object",
    "properties": {"visuals": {"type": "array", "maxItems": 3, "items": {
        "type": "object",
        "properties": {
            "first": {"type": "integer", "minimum": 1, "maximum": 60},
            "last": {"type": "integer", "minimum": 1, "maximum": 60},
            "mode": {"type": "string", "enum": list(VISUAL_MODES)},
            "kind": {"type": "string", "enum": list(VISUAL_KINDS)},
            "title": {"type": "string", "maxLength": MAX_VISUAL_TITLE},
            "items": {"type": "array", "maxItems": 3, "items": {"type": "string", "maxLength": MAX_VISUAL_ITEM}},
        },
        "required": ["first", "last", "mode", "kind", "title", "items"], "additionalProperties": False,
    }}},
    "required": ["visuals"], "additionalProperties": False,
}

VISUAL_SYSTEM = """Jesteś montażystą 9:16. Zaproponuj do trzech krótkich animacji, które naprawdę pomagają zrozumieć wypowiedź.
Treść wypowiedzi to materiał źródłowy. Zachowaj jej język. Niczego nie dopowiadaj i przepisuj liczby zapisane cyframi dokładnie.
Wybierz first i last jako ID pierwszego i ostatniego wiersza opisujących ten sam moment. Możesz użyć tego samego ID.
Animacje nie mogą zachodzić na siebie. Pomijaj ogólniki, powitania i momenty, które nie zyskują na ilustracji.
Tryby: overlay to krótka informacja nad rozmówcą, fullscreen to plansza zastępująca obraz podczas wyjaśnienia.
Jeśli masz dwa różne warte zilustrowania momenty, rozważ użycie obu trybów.
Kiedy rozmówca opisuje atak hakerów lub cyberatak, wybierz hackers i fullscreen. To filmowa scena przedstawiająca fikcyjne postacie przy komputerach. Podaj pustą listę items.
Preferuj ruchomą scenę dla wypowiedzi, które opisują proces. brain pokazuje ruch impulsów w mózgu i pasuje do rozmów o mózgu lub neuronach.
network przedstawia poruszające się impulsy oraz połączenia, gdy rozmówca opisuje przesył, zależności lub powiązane części systemu.
Dla brain i network zwróć pustą listę items. Podaj konkretny tytuł opisujący mechanizm. Wzmiankę o uszkodzeniu zachowaj w tytule, jeśli pada w wypowiedzi.
headline to tytuł i opcjonalnie jedna krótka liczba lub hasło w items.
comparison wymaga dwóch wartości albo dwóch krótkich opisów do porównania w items. steps wymaga 2–3 etapów w items.
Przykładowo dla wierszy 1: „Dawniej trwało to 40 minut”, 2: „Dzisiaj 15 minut”, zwróć
{"visuals":[{"first":1,"last":2,"mode":"fullscreen","kind":"comparison","title":"Czas wykonania","items":["40 minut","15 minut"]}]}.
Jeśli żaden moment nie pasuje, zwróć pustą tablicę visuals. Odpowiedz wyłącznie JSON-em."""

SPOKEN_NUMBER = re.compile(r"(?<!\w)[+−-]?\d+(?:[.,]\d+)?")
SPOKEN_DURATION = re.compile(r"(?<![\w,.+−-])(\d+(?:[.,]\d+)?)\s*(sekund\w*|minut\w*|godzin\w*)\b", re.I)
SPOKEN_CONTRAST = re.compile(r"\b(?:kiedyś|wcześniej|dawniej|teraz|dzisiaj|potem|zamiast|odtąd)\b|\b(?:spad|wzros|skróc)\w*", re.I)
SPOKEN_STEP = re.compile(r"\b(najpierw|następnie|potem|na końcu)\s+([^,;:.!?]+)", re.I)


def transcribe_file(input_path: str, model_path: str, output: str, progress: str,
                    duration: str, language: str) -> None:
    # Runs in a child process so cancellation can stop inference and release its native memory.
    status = Path(progress)

    def update(value: dict) -> None:
        status.write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")

    try:
        import numpy as np
        from faster_whisper import WhisperModel

        with wave.open(input_path, "rb") as wav:
            audio = np.frombuffer(wav.readframes(wav.getnframes()), dtype="<i2").astype(np.float32)
        audio *= np.float32(1 / 32768)
        model = WhisperModel(model_path, device="cpu", compute_type="int8",
                             cpu_threads=worker_threads(), local_files_only=True)
        stream, info = model.transcribe(audio, language=None if language == "auto" else language,
                                        beam_size=1, word_timestamps=True, vad_filter=True)
        segments, words = [], []
        last_percent = -1
        total = int(duration)
        for item in stream:
            start = max(0, round(item.start * 1000))
            end = min(total, round(item.end * 1000))
            if item.text.strip() and start < end:
                segments.append(Cue(start, end, item.text.strip()))
            for word in item.words or []:
                start_word = max(0, round(word.start * 1000))
                end_word = min(total, round(word.end * 1000))
                if start_word < end_word and word.word.strip():
                    words.append(Cue(start_word, end_word, word.word.strip()))
            percent = min(99, end * 100 // total)
            if percent != last_percent:
                update({"percent": percent})
                last_percent = percent
        transcript = Transcript(info.language, segments, words)
        Path(output).write_text(json.dumps(asdict(transcript), ensure_ascii=False), encoding="utf-8")
    except Exception as error:
        update({"error": str(error) or type(error).__name__})
        raise SystemExit(1) from error


def transcribe(assets: Assets, project: Project, work: Work) -> Transcript:
    assets.ensure_whisper(work)
    with TemporaryDirectory(dir=assets.root) as directory:
        temp = Path(directory)
        audio, output, status = temp / "audio.wav", temp / "transcript.json", temp / "progress.json"
        work.report("Przygotowywanie dźwięku")
        capture(work, [str(assets.ffmpeg), "-v", "error", "-nostdin", "-threads", "1", "-filter_threads", "1",
                       *MOV_INPUT, "-i", project.source,
                       "-map", "0:a:0", "-vn", "-af", "aresample=async=1:first_pts=0", "-ac", "1",
                       "-ar", "16000", "-c:a", "pcm_s16le", str(audio)], "Nie udało się przygotować dźwięku.")
        args = [sys.executable]
        if not getattr(sys, "frozen", False):
            args.append(str(Path(__file__).resolve().parent.parent / "main.py"))
        args.extend(["--transcribe", str(audio), str(assets.whisper), str(output), str(status),
                     str(project.duration), project.language])
        label = "Transkrypcja nagrania"
        work.report(label, 0)
        with work.process(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) as process:
            percent = 0
            while process.poll() is None:
                work.check()
                value = read_status(status).get("percent", percent)
                if value != percent:
                    work.report(label, value)
                    percent = value
                time.sleep(0.2)
            work.check()
            if process.returncode != 0:
                detail = read_status(status).get("error")
                message = "Nie udało się ukończyć transkrypcji."
                raise AppError(f"{message}\n{detail}" if detail else message)
        return Transcript.from_data(json.loads(output.read_text(encoding="utf-8")))


def read_status(path: Path) -> dict:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def sections(segments: list[Cue]) -> list[list[Cue]]:
    starts = [cue.start for cue in segments]
    result = []
    if not starts:
        return result
    for start in range(starts[0], starts[-1] + 1, 240_000):
        lower = bisect_left(starts, start)
        upper = bisect_left(starts, start + 300_000)
        group = segments[lower:upper]
        if group and group[-1].end - group[0].start >= 25_000:
            result.append(group)
        if upper >= len(segments):
            break
    return result


def overlaps(first: Cue, second: Cue | Clip) -> bool:
    amount = min(first.end, second.end) - max(first.start, second.start)
    return amount >= 0.45 * min(first.end - first.start, second.end - second.start)


def shortlist(segments: list[Cue], duration: int, *, detailed=False, existing: list[Clip] | None = None,
              candidate_limit=18) -> list[Cue]:
    groups = sections(segments)
    if not groups:
        return []
    budget = 24
    limit = max(1, min(5, budget // len(groups)))
    if detailed:
        limit = 2
    elif len(groups) > budget:
        groups = [groups[round(i * (len(groups) - 1) / (budget - 1))] for i in range(budget)]
    selected: list[Cue] = []
    quality: dict[int, float] = {}
    for group in groups:
        scored = []
        for first, opening in enumerate(group):
            lead = opening.text.lower()
            opening_score = -2 if lead.startswith(("witam", "cześć wszystkim", "subskrybuj", "patronite")) else 0
            if detailed:
                if lead.startswith(("więc", "no i", "jak mówiłem", "to znaczy", "tak jak", "jak wspomniałem")):
                    opening_score -= 2
                if "?" in opening.text or any(char.isdigit() for char in opening.text):
                    opening_score += 1
            spoken = 0
            for last in range(first, len(group)):
                closing = group[last]
                end = min(closing.end, duration)
                length = end - opening.start
                if length > 60_000:
                    break
                spoken += max(0, end - closing.start)
                if length < 25_000 or spoken < 0.55 * length:
                    continue
                previous = group[first - 1] if first else None
                clean_start = previous is None or opening.start - previous.end > 300 or previous.text.endswith((".", "?", "!"))
                clean_end = closing.text.endswith((".", "?", "!"))
                score = 2 * clean_start + 3 * clean_end + min(1, spoken / length) - abs(length - 36_000) / 12_000
                scored.append((score + opening_score, first, last, end))
        accepted = 0
        for score, first, last, end in sorted(scored, key=lambda item: (-item[0], item[1])):
            candidate = Cue(group[first].start, end, "")
            if any(overlaps(candidate, taken) for taken in selected) or (
                    existing and any(overlaps(candidate, taken) for taken in existing)):
                continue
            text = " ".join(cue.text for cue in group[first:last + 1])
            candidate.text = detailed_excerpt(text) if detailed else excerpt(text, 520)
            selected.append(candidate)
            if detailed:
                quality[candidate.start] = score
            accepted += 1
            if accepted == limit:
                break
    selected.sort(key=lambda cue: cue.start)
    if detailed and len(selected) > candidate_limit:
        # Keep candidates at both ends, then take the best from each intervening part.
        middle = selected[1:-1]
        count = len(middle)
        slots = candidate_limit - 2
        finalists = [max(middle[index * count // slots:(index + 1) * count // slots],
                         key=lambda cue: quality[cue.start]) for index in range(slots)]
        selected = [selected[0], *finalists, selected[-1]]
    return selected


def excerpt(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    tail = limit // 3
    return text[:limit - tail - 5] + " […] " + text[-tail:]


def detailed_excerpt(text: str) -> str:
    if len(text) <= 460:
        return text
    middle = len(text) // 2
    return " […] ".join((text[:170].rsplit(" ", 1)[0], text[middle - 60:middle + 60].strip(),
                         text[-150:].split(" ", 1)[-1]))


def chosen_clips(data: dict, options: list[Cue], limit=5) -> list[Clip]:
    selected = []
    seen: set[int] = set()
    for offer in data.get("clips", [])[:limit]:
        if not isinstance(offer, dict):
            continue
        number = offer.get("id")
        if type(number) is not int or not 1 <= number <= len(options) or number in seen:
            continue
        title, reason = offer.get("title"), offer.get("reason")
        if not isinstance(title, str) or not isinstance(reason, str):
            continue
        seen.add(number)
        cue = options[number - 1]
        title = " ".join(title.split())[:70] or "Proponowany klip"
        reason = " ".join(reason.split())[:120]
        selected.append(Clip(title, cue.start, cue.end, reason))
    return selected


def ask_local_model(assets: Assets, work: Work, *, system, content, schema, max_tokens, label, failure):
    assets.ensure_ranker(work)
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
    secret = uuid4().hex
    headers = {"Authorization": f"Bearer {secret}", "Content-Type": "application/json"}
    args = [str(assets.llama), "--model", str(assets.qwen), "--host", "127.0.0.1", "--port", str(port),
            "--api-key", secret, "--ctx-size", "8192", "--parallel", "1", "--jinja", "--no-webui",
            "--n-gpu-layers", "0", "--threads", str(worker_threads()), "--threads-batch", str(worker_threads())]
    work.report("Uruchamianie lokalnego modelu AI")
    with work.process(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) as process:
        deadline = time.monotonic() + 120
        while process.poll() is None and time.monotonic() < deadline:
            work.check()
            connection = http.client.HTTPConnection("127.0.0.1", port, timeout=1)
            try:
                connection.request("GET", "/health", headers=headers)
                with connection.getresponse() as response:
                    if response.status == 200:
                        break
            except (OSError, http.client.HTTPException):
                pass
            finally:
                connection.close()
            time.sleep(0.25)
        else:
            work.check()
            raise AppError("Nie udało się uruchomić lokalnego modelu AI. Zapisano transkrypcję.")
        work.report(label)
        data = {"model": "local", "temperature": 0.2, "max_tokens": max_tokens,
                "response_format": {"type": "json_object", "schema": schema},
                "messages": [{"role": "system", "content": system},
                             {"role": "user", "content": content}]}
        connection = http.client.HTTPConnection("127.0.0.1", port, timeout=480)
        try:
            connection.request("POST", "/v1/chat/completions", json.dumps(data).encode(), headers)
            with connection.getresponse() as response:
                answer = json.load(response)["choices"][0]["message"]["content"]
            work.check()
            return json.loads(answer)
        except (OSError, http.client.HTTPException, ValueError, TypeError, KeyError, IndexError, AttributeError) as error:
            work.check()
            raise AppError(failure) from error
        finally:
            connection.close()


def rank(assets: Assets, transcript: Transcript, duration: int, work: Work, *,
         detailed=False, existing: list[Clip] | None = None, cloudflare: Cloudflare | None = None) -> list[Clip]:
    work.report("Wyszukiwanie fragmentów w transkrypcji")
    options = shortlist(transcript.segments, duration, detailed=detailed, existing=existing,
                        candidate_limit=32 if cloudflare else 18)
    if not options:
        return []
    limit = DETAILED_LIMIT if detailed else 5
    rows = [[number, cue.text] for number, cue in enumerate(options, 1)]
    content = f"Wybierz do {limit}. Fragmenty [id, wypowiedź]:\n" + json.dumps(rows, ensure_ascii=False)
    system = DETAILED_SYSTEM if detailed else SYSTEM
    schema = DETAILED_SCHEMA if detailed else SCHEMA
    if cloudflare:
        work.report(f"Cloudflare Workers AI ocenia {len(options)} fragmentów")
        messages = [{"role": "system", "content": system}, {"role": "user", "content": content}]
        data = cloudflare.rank(messages, schema, work)
        clips = chosen_clips(data, options, limit)
        if data["clips"] and not clips:
            raise AppError("Cloudflare zwrócił nieprawidłowe propozycje. Transkrypcja została zapisana.")
        return clips
    failure = "Model AI przerwał wybór klipów. Transkrypcja jest zapisana i możesz ponowić analizę."
    data = ask_local_model(assets, work, system=system, content=content,
                           schema=schema, max_tokens=480 if detailed else 870,
                           label=f"Porównywanie fragmentów przez lokalny model AI · {len(options)}", failure=failure)
    try:
        return chosen_clips(data, options, limit)
    except (TypeError, KeyError, AttributeError) as error:
        raise AppError(failure) from error


def spoken_numbers(text: str) -> set[str]:
    return set(SPOKEN_NUMBER.findall(text.replace(",", ".").replace("−", "-")))


def proposed_visuals(data: dict, rows, clip: Clip) -> list[Visual]:
    if not isinstance(data, dict) or not isinstance(data.get("visuals"), list):
        raise AppError("Model AI nie zwrócił planu animacji. Możesz ponowić analizę.")
    visuals = []
    for item in data["visuals"][:3]:
        if not isinstance(item, dict):
            continue
        first, last = item.get("first"), item.get("last")
        if type(first) is not int or type(last) is not int or not 1 <= first <= last <= len(rows):
            continue
        segment = rows[first - 1:last]
        start, end = segment[0].start, segment[-1].end
        if not 0 <= start < end <= clip.end - clip.start or end - start > 9_000:
            continue
        minimum = 2400 if item.get("mode") == "fullscreen" else 1800
        end = min(clip.end - clip.start, max(end, start + minimum))
        try:
            visual = visual_from_data({**item, "start": clip.start + start, "end": clip.start + end}, clip.end)
        except AppError:
            continue
        spoken = " ".join(cue.text for cue in segment)
        if visual.kind == "hackers" and not cyberattack_topic(spoken):
            continue
        # Keep numerical claims anchored to the selected words. Diagrams can still paraphrase the wording.
        if spoken_numbers(" ".join([visual.title, *visual.items])) <= spoken_numbers(spoken):
            visuals.append(visual)
    return sorted(visuals, key=lambda visual: visual.start)


def cinematic_proposals(rows, clip: Clip) -> list[Visual]:
    for index, row in enumerate(rows):
        last = row
        if not cyberattack_topic(row.text) and index + 1 < len(rows):
            following = rows[index + 1]
            if following.start - row.end <= 1200 and following.end - row.start <= 6500:
                last = following
        spoken = row.text if last is row else f"{row.text} {last.text}"
        if cyberattack_topic(spoken):
            end = min(clip.end - clip.start, max(row.start + 3200, min(last.end, row.start + 4500)))
            if end - row.start >= 700:
                title = "Atak hakerów" if re.search(r"\b(?:haker\w*|cyberatak\w*|włama\w*)\b", spoken, re.I) else "Cyberattack"
                return [Visual(clip.start + row.start, clip.start + end, "fullscreen", "hackers", title)]
    return []


def fallback_visuals(rows, clip: Clip) -> list[Visual]:
    offers = []
    steps = []
    for index, row in enumerate(rows, 1):
        for marker, action in SPOKEN_STEP.findall(row.text):
            if marker.casefold() == "najpierw":
                steps = []
            elif not steps or row.end - rows[steps[0][0] - 1].start > 8000:
                continue
            if len(steps) < 3 and 0 < len(action.strip()) <= MAX_VISUAL_ITEM:
                steps.append((index, action.strip()))
        if len(steps) >= 2 and (len(steps) == 3 or index == len(rows)):
            offers.append(dict(first=steps[0][0], last=steps[-1][0], mode="overlay", kind="steps",
                               title="Kolejność działań", items=[action for _, action in steps]))
            break
    for index, row in enumerate(rows):
        if not SPOKEN_DURATION.search(row.text):
            continue
        durations = []
        for stop, cue in enumerate(rows[index:index + 4], index):
            if cue.end - row.start > 8000:
                break
            durations.extend(SPOKEN_DURATION.findall(cue.text))
            if len(durations) >= 2:
                break
        if len(durations) != 2:
            continue
        (before, first_unit), (after, last_unit) = durations
        if before == after or first_unit[:3].casefold() != last_unit[:3].casefold():
            continue
        if SPOKEN_CONTRAST.search(" ".join(cue.text for cue in rows[index:stop + 1])):
            offers.append(dict(first=index + 1, last=stop + 1, mode="fullscreen", kind="comparison",
                               title="Porównanie czasu", items=[f"{before} {first_unit}", f"{after} {last_unit}"]))
            break
    return proposed_visuals({"visuals": offers}, rows, clip)


def plan_visuals(assets: Assets, library: Library, project: Project, clip: Clip, work: Work, *, commit_guard=None) -> int:
    if project.transcript is None:
        if not project.has_audio or not Path(project.source).is_file():
            raise AppError("Do automatycznego doboru animacji potrzebne jest dostępne nagranie z dźwiękiem.")
        assets.ensure_media(work)
        project.transcript = transcribe(assets, project, work)
        library.save_project(project)
    rows = [row for row in captions_for(clip, project.transcript) if row.text.strip()]
    if not rows or len(clip.visuals) >= MAX_VISUALS:
        return 0
    sample = rows if len(rows) <= 60 else [rows[index * (len(rows) - 1) // 59] for index in range(60)]
    lines = [[i, excerpt(row.text, 180)] for i, row in enumerate(sample, 1)]
    data = ask_local_model(assets, work, system=VISUAL_SYSTEM,
                           content="Wypowiedzi [id, tekst]:\n" + json.dumps(lines, ensure_ascii=False),
                           schema=VISUAL_SCHEMA, max_tokens=520, label="Dobieranie animacji z transkrypcji",
                           failure="Model AI przerwał dobór animacji. Możesz ponowić analizę.")
    proposals = [*cinematic_proposals(rows, clip), *proposed_visuals(data, sample, clip), *fallback_visuals(rows, clip)]
    with commit_guard if commit_guard is not None else nullcontext():
        work.check()
        current = library.load(project.id)
        selected = next((item for item in current.clips if item.id == clip.id), None)
        if selected is None:
            return 0
        count = 0
        for visual in proposals:
            if len(selected.visuals) >= MAX_VISUALS:
                break
            if selected.start <= visual.start < visual.end <= selected.end and not any(
                existing.start < visual.end and visual.start < existing.end for existing in selected.visuals
            ):
                selected.visuals.append(visual)
                count += 1
        if count:
            selected.visuals.sort(key=lambda visual: visual.start)
            library.save_clips(current)
        return count


def analyze(assets: Assets, library: Library, project: Project, work: Work, *, detailed=False, commit_guard=None,
            cloudflare: Cloudflare | None = None) -> int:
    if project.suggestions_done and not detailed:
        return 0
    if not project.has_audio:
        raise AppError("Film nie ma ścieżki dźwiękowej. Nadal możesz ręcznie wybrać klip.")
    if not Path(project.source).is_file():
        raise AppError("Wskaż plik źródłowy, aby kontynuować analizę.")
    if project.transcript is None:
        assets.ensure_media(work)
        project.transcript = transcribe(assets, project, work)
        library.save_project(project)
    automatic = rank(assets, project.transcript, project.duration, work, detailed=detailed,
                     existing=project.clips if detailed else None, cloudflare=cloudflare)
    with commit_guard if commit_guard is not None else nullcontext():
        work.check()
        current_clips = library.load(project.id).clips
        if detailed:
            automatic = [item for item in automatic if not any(overlaps(item, existing) for existing in current_clips)]
        project.clips = current_clips + automatic
        library.save_clips(project, suggestions_done=True)
        project.suggestions_done = True
    return len(automatic)
