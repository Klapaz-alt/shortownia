const $ = (id) => document.getElementById(id);
const video = $('video');
const captionOverlay = $('live-caption');
const captionX = $('caption-x');
const captionY = $('caption-y');
const cloudflareNotice = 'Cloudflare ocenia krótkie fragmenty tekstu. Film i plik transkrypcji zostają na komputerze.';
let token = '';
let project = null;
let selectedId = null;
let dirty = false;
let visualsDirty = false;
let busy = false;
let uploading = false;
let followImport = false;
let previewMode = false;
let renderedPreview = false;
let sourceError = false;
let starting = false;
let libraryEntries = [];
let finishedJob = '';
let polling = false;
let online = true;
let toastTimer;
let captionDrag;
let studioMode = false;
let studioState = null;
let studioSelection = new Set();

// The order and the scene library are independent of the clip-specific timings.
const studioScenes = [
  {match: /cyberatak|haker|włam\S*\s+(?:do|na)\s+\S*|atak\S*.{0,35}(?:serwer|informatycz|ministerstw)/iu,
    title: 'Osoby przy komputerach', shot: 'Postacie pracują przy monitorach. Kamera płynnie zbliża się do stanowiska.'},
  {match: /serwer|centr(?:um|a) danych|przesył\S*\s+danych|infrastruktur\S+\s+(?:ai|chmur)/iu,
    title: 'Centrum danych', shot: 'Kamera przesuwa się między szafami serwerowymi, a lampki na urządzeniach zmieniają się w rytmie ujęcia.'},
  {match: /ulic|panoram|wieżow|metropol|(?:w|na) (?:centrum|obrzeżach) miasta/iu,
    title: 'Panorama miasta', shot: 'Szerokie ujęcie miasta z łagodnym przesunięciem kamery nad zabudową.'},
];

function time(ms, precise = false) {
  const seconds = Math.floor(ms / 1000);
  const stamp = [Math.floor(seconds / 3600), Math.floor(seconds / 60) % 60, seconds % 60]
    .map((part) => String(part).padStart(2, '0')).join(':');
  return precise ? `${stamp}.${String(ms % 1000).padStart(3, '0')}` : stamp;
}

function parseTime(value) {
  const parts = value.trim().replace(',', '.').split(':');
  if (parts.length > 3 || parts.some((part) => !/^\d+(?:\.\d{1,3})?$/.test(part))) {
    throw new Error('Wpisz czas w sekundach lub w formacie GG:MM:SS.mmm.');
  }
  return Math.round(parts.reduce((total, part) => total * 60 + Number(part), 0) * 1000);
}

function notify(message) {
  clearTimeout(toastTimer);
  $('toast').textContent = message;
  $('toast').hidden = false;
  toastTimer = setTimeout(() => { $('toast').hidden = true; }, 8000);
}

async function api(path, body) {
  const options = body === undefined ? {} : {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', 'X-Shortownia-Token': token },
    body: JSON.stringify(body),
  };
  const response = await fetch(path, options);
  const data = await response.json();
  if (!response.ok) throw new Error(data.error || 'Nie udało się wykonać operacji.');
  return data;
}

function clip() {
  return project?.clips.find((item) => item.id === selectedId);
}

function setBusy(value) {
  busy = value;
  const blocked = busy || starting;
  document.body.classList.toggle('starting', starting || !online);
  document.querySelectorAll('.mutate').forEach((element) => { element.disabled = blocked; });
  $('cancel').hidden = !busy;
  $('quit').disabled = blocked;
  const exists = project?.source_exists;
  const detailed = $('analysis-mode').value !== 'standard';
  $('analyze').disabled = blocked || !exists || !project.has_audio || (project.suggestions_done && !detailed);
  $('analyze').textContent = project?.suggestions_done && detailed ? 'Szukaj kolejnych klipów' : 'Znajdź klipy z AI';
  $('analysis-mode').disabled = blocked || !exists || !project.has_audio;
  $('language').disabled = blocked || !project || project.has_transcript;
  $('library-button').disabled = starting || !online;
  $('manual').disabled = starting || !online || !exists;
  $('projects').disabled = starting || !online || !$('projects').value;
  $('source-tab').disabled = !exists;
  $('preview-tab').disabled = !online || !exists || !clip() || sourceError;
  $('render-preview').hidden = !sourceError || !clip();
  const visualCount = $('visuals').childElementCount;
  $('plan-visuals').disabled = blocked || !clip() || !(project?.has_transcript || (exists && project?.has_audio)) || visualCount >= 4;
  $('generate-scene').disabled = blocked || !clip() || !exists || !(project?.has_transcript || project?.has_audio);
  $('add-visual').disabled = blocked || !clip() || visualCount >= 4;
  $('preview-visuals').hidden = !visualCount;
  $('preview-visuals').disabled = blocked || !exists;
  $('preview-edit').disabled = blocked || !exists || !clip();
  $('visuals').querySelectorAll('input, select, button').forEach((element) => { element.disabled = blocked; });
  $('export-selected').disabled = blocked || !exists || !clip();
  const count = project?.clips.filter((item) => item.id === selectedId && dirty ? $('approved').checked : item.approved).length || 0;
  $('export').hidden = !count;
  $('export').disabled = blocked || !exists || !count;
  $('export').textContent = `Eksportuj zatwierdzone (${count})`;
  $('studio-open').disabled = !studioMode && (blocked || !project || !studioSelection.size);
  $('studio-open').textContent = studioMode ? 'Wróć do klipów' : `Przejdź do Studia${studioSelection.size ? ` (${studioSelection.size})` : ''}`;
  $('studio-send').disabled = blocked || !studioState?.codex_available || !clip();
  $('studio-input').disabled = blocked;
  $('studio-idea-list').querySelectorAll('button').forEach((button) => { button.disabled = blocked; });
  $('studio-undo').disabled = blocked || !studioState?.can_undo;
  $('studio-preview').disabled = $('studio-export').disabled = blocked || !exists || !clip();
  document.querySelectorAll('.studio-pick').forEach((element) => { element.disabled = blocked; });
}

function renderStudio() {
  $('studio-panel').hidden = !studioMode;
  $('studio-back').hidden = !studioMode;
  document.body.classList.toggle('in-studio', studioMode);
  $('studio-selection').textContent = `${studioSelection.size} klipów w Studio · ${clip()?.title || ''}`;
  if (studioMode) {
    syncStudioDraft(clip());
    renderStudioIdeas(clip());
  }
  const log = $('studio-messages');
  const messages = studioState?.messages || [];
  const fingerprint = JSON.stringify([studioState?.codex_available, messages]);
  if (log.dataset.fingerprint !== fingerprint) {
    log.replaceChildren();
    for (const message of messages) {
      const item = document.createElement('div');
      item.className = `studio-message ${message.role === 'user' ? 'user' : 'assistant'}`;
      const name = document.createElement('strong');
      name.textContent = message.role === 'user' ? 'Ty' : 'Codex';
      item.append(name, document.createTextNode(message.content));
      log.append(item);
    }
    if (!messages.length) log.textContent = studioState?.codex_available
      ? 'Opisz, co dodać i jak zmontować wybrane klipy. Możesz też zapytać o pomysł na montaż.'
      : 'Studio wymaga zalogowanego Codex CLI i podłączonego repozytorium.';
    log.dataset.fingerprint = fingerprint;
    log.scrollTop = log.scrollHeight;
  }
}

function syncStudioDraft(selected) {
  const input = $('studio-input');
  const previousKey = `shortownia-studio-draft-${project.id}`;
  const draftKey = selected ? `${previousKey}-${selected.id}` : '';
  if (input.dataset.draftKey === draftKey) return;
  input.dataset.draftKey = draftKey;
  input.value = draftKey ? localStorage.getItem(draftKey) || '' : '';
  const previousDraft = draftKey && localStorage.getItem(previousKey);
  if (previousDraft && !input.value) {
    input.value = previousDraft;
    localStorage.setItem(draftKey, previousDraft);
    localStorage.removeItem(previousKey);
  }
  $('studio-scope').value = 'current';
}

function studioIdeas(selected) {
  const cues = (selected.cues || []).filter((cue) => cue.text.trim());
  if (!cues.length) return [];
  const first = cues[0];
  const last = cues.reduce((latest, cue) => cue.end >= latest.end ? cue : latest);
  const duration = selected.end - selected.start;
  const seconds = (ms) => `${(ms / 1000).toFixed(2).replace('.', ',')} s`;
  const quote = (cue) => {
    const text = cue.text.trim().replace(/\s+/g, ' ');
    return `„${text.length > 115 ? `${text.slice(0, 112)}…` : text}”`;
  };
  const card = (stage, title, cue, edit) => ({stage, title, cue: `${seconds(cue.start)} · ${quote(cue)}`, edit});
  const intro = first.start >= 700
    ? card('Początek', 'Szybsze wejście w wypowiedź', first,
      `Skróć klip od początku o ${seconds(first.start - 200)}. Zostaw około 0,2 s przed słowami ${quote(first)}.`)
    : card('Początek', 'Pierwsze zdanie jako otwarcie', first,
      `Zacznij od wypowiedzi ${quote(first)} i zachowaj ją w całości. ${selected.captions ? 'Zachowaj obecne napisy.' : 'Włącz napisy od pierwszej wypowiedzi.'}`);

  const ideas = [intro];
  if (selected.visuals.length < 4 && !selected.visuals.some((visual) => visual.kind === 'generated')) {
    for (const cue of cues) {
      const start = selected.start + cue.start;
      const end = start + Math.min(3000, duration - cue.start);
      if (end - start < 1300 || selected.visuals.some((visual) => visual.start < end && start < visual.end)) continue;
      const scene = studioScenes.find(({match}) => match.test(cue.text));
      if (!scene) continue;
      ideas.push(card('Rozwinięcie', scene.title, cue,
        `Dodaj pełnoekranową przebitkę 3D przy ${seconds(cue.start)} od początku klipu, przy słowach ${quote(cue)}. ${scene.shot} Zachowaj głos i płynny powrót do rozmówcy.`));
      break;
    }
  }
  if (ideas.length === 1 && !selected.dynamic && cues.length >= 2) {
    const emphasis = cues.slice(1).reduce((best, cue) => cue.text.length > best.text.length ? cue : best);
    ideas.push(card('Rozwinięcie', 'Rytm rozmowy', emphasis,
      `Włącz dynamiczny montaż dla tego klipu. Zachowaj w całości wypowiedź ${quote(emphasis)} i istniejące animacje.`));
  }

  const outro = duration - last.end >= 700
    ? card('Zakończenie', 'Koniec tuż po ostatnim zdaniu', last,
      `Ustaw koniec klipu na ${seconds(last.end + 200)} od jego obecnego początku. Zostaw około 0,2 s po wypowiedzi ${quote(last)}.`)
    : card('Zakończenie', 'Puenta na głosie rozmówcy', last,
      `Zostaw wypowiedź ${quote(last)} w całości na końcu klipu. Zachowaj głos i przy doborze przebitki wróć do rozmówcy na to zdanie.`);
  return [...ideas, outro];
}

function renderStudioIdeas(selected) {
  const list = $('studio-idea-list');
  const ideas = selected ? studioIdeas(selected) : [];
  const fingerprint = JSON.stringify([selected?.id, ideas]);
  if (list.dataset.fingerprint === fingerprint) return;
  list.dataset.fingerprint = fingerprint;
  list.replaceChildren();
  if (!ideas.length) {
    const empty = document.createElement('p');
    empty.className = 'hint';
    empty.textContent = 'Propozycje pojawią się po zapisaniu transkrypcji tego klipu.';
    list.append(empty);
    return;
  }
  for (const idea of ideas) {
    const item = document.createElement('details');
    item.className = 'studio-idea';
    item.name = 'studio-idea';
    const summary = document.createElement('summary');
    summary.textContent = `${idea.stage} · ${idea.title}`;
    const cue = document.createElement('p');
    cue.className = 'hint';
    cue.textContent = idea.cue;
    const edit = document.createElement('p');
    edit.className = 'hint';
    edit.textContent = idea.edit;
    const button = document.createElement('button');
    button.type = 'button';
    button.className = 'small';
    button.textContent = 'Dodaj do polecenia';
    button.disabled = busy || starting;
    button.addEventListener('click', () => {
      const input = $('studio-input');
      const draft = input.value.trim();
      if (!draft.includes(idea.edit)) {
        const next = draft ? `${draft}\n\n${idea.edit}` : idea.edit;
        if (next.length > input.maxLength) return notify('Skróć polecenie przed dodaniem propozycji.');
        input.value = next;
        input.dispatchEvent(new Event('input', {bubbles:true}));
      }
      $('studio-scope').value = 'current';
      input.focus();
    });
    item.append(summary, cue, edit, button);
    list.append(item);
  }
}

async function loadStudio() {
  if (!project) return;
  studioState = await api(`/api/project/${project.id}/studio`);
  renderStudio();
  setBusy(busy);
}

function showSource(position) {
  previewMode = false;
  renderedPreview = false;
  $('video-frame').classList.remove('vertical', 'fit');
  $('live-caption').hidden = true;
  $('source-tab').classList.add('active');
  $('preview-tab').classList.remove('active');
  $('ratio').hidden = true;
  $('video-title').textContent = project?.title || 'Od rozmowy do shorta';
  const available = project?.source_exists;
  $('video-frame').hidden = !available;
  $('empty').hidden = !!available;
  if (available) {
    const source = `/media/source/${project.id}`;
    const destination = position ?? 0;
    if (video.getAttribute('src') !== source) {
      sourceError = false;
      video.src = source;
      video.currentTime = destination / 1000;
    } else if (position !== undefined) {
      video.currentTime = destination / 1000;
    }
  } else if (video.hasAttribute('src')) {
    video.removeAttribute('src');
    video.load();
  }
  $('video-hint').textContent = available ? `Nagranie · ${time(project.duration)}` :
    (project ? 'Plik źródłowy jest niedostępny. Dodaj ponownie nagranie.' : 'Film i transkrypcja są zapisane na tym komputerze.');
  if (sourceError && available) $('video-hint').textContent = 'To nagranie wymaga wyrenderowanego podglądu.';
}

function playhead() {
  return Math.round(video.currentTime * 1000) + (renderedPreview ? clip().start : 0);
}

function clipBounds() {
  const selected = clip();
  try {
    const start = parseTime($('start').value);
    const end = parseTime($('end').value);
    if (start < end && end <= project.duration) return [start, end];
  } catch {}
  return [selected.start, selected.end];
}

function updateLiveCaption() {
  if (!previewMode || renderedPreview || !$('captions').checked || !clip()) {
    captionOverlay.hidden = true;
    return;
  }
  const position = playhead() - clip().start;
  const cue = clip().cues.find((item) => item.start <= position && position < item.end);
  const field = cue && [...$('cues').querySelectorAll('textarea')].find((text) => text.dataset.key === cue.key);
  const text = (field?.value ?? cue?.text ?? '').trim();
  const placeholder = !text && video.paused;
  const displayed = placeholder ? 'Przeciągnij napisy' : text;
  if (captionOverlay.firstElementChild.textContent !== displayed) {
    captionOverlay.firstElementChild.textContent = displayed;
  }
  captionOverlay.toggleAttribute('data-placeholder', placeholder);
  captionOverlay.hidden = !displayed;
}

function updateCaptionPosition() {
  const x = captionX.valueAsNumber;
  const y = captionY.valueAsNumber;
  $('caption-x-value').textContent = `${captionX.value.replace('.', ',')}%`;
  $('caption-y-value').textContent = `${captionY.value.replace('.', ',')}%`;
  captionOverlay.style.setProperty('--caption-x', `${x}%`);
  captionOverlay.style.setProperty('--caption-bottom', `${100 - y}%`);
  // Match the horizontal padding used by the subtitle renderer.
  captionOverlay.style.setProperty('--caption-width', `${2 * Math.min(x, 100 - x) - 22400 / 1080}%`);
}

function setCaptionPosition(x, y) {
  const previousX = captionX.value;
  const previousY = captionY.value;
  captionX.value = x;
  captionY.value = y;
  if (captionX.value !== previousX || captionY.value !== previousY) {
    captionX.dispatchEvent(new Event('input', { bubbles: true }));
  }
}

function updateFraming() {
  if (!previewMode || renderedPreview) return;
  $('video-frame').classList.toggle('fit', $('framing').value === 'fit');
  video.style.setProperty('--crop-position', `${$('horizontal').value}%`);
  captionOverlay.dataset.style = $('caption-style').value;
  $('video-hint').textContent = $('captions').checked
    ? 'Podgląd na żywo · Przeciągnij napisy, aby je przesunąć.'
    : 'Podgląd na żywo · Przesuń kadr suwakiem.';
  updateLiveCaption();
}

function showLivePreview(startAtClip = true) {
  if (!clip() || sourceError) return;
  if (renderedPreview || video.getAttribute('src') !== `/media/source/${project.id}`) showSource();
  previewMode = true;
  $('video-frame').classList.add('vertical');
  $('source-tab').classList.remove('active');
  $('preview-tab').classList.add('active');
  $('ratio').hidden = false;
  $('video-title').textContent = $('title').value || clip().title;
  if (startAtClip) video.currentTime = clipBounds()[0] / 1000;
  updateFraming();
}

function renderClips() {
  $('count').textContent = (studioMode ? studioSelection.size : project?.clips.length) || '';
  const list = $('clips');
  const focusedId = document.activeElement?.dataset.clipId;
  list.replaceChildren();
  for (const item of project?.clips || []) {
    if (studioMode && !studioSelection.has(item.id)) continue;
    const row = document.createElement('div');
    row.className = 'clip-row';
    const check = document.createElement('input');
    check.type = 'checkbox';
    check.className = 'studio-pick';
    check.checked = studioSelection.has(item.id);
    check.hidden = studioMode;
    check.setAttribute('aria-label', `Wybierz do Studia: ${item.title}`);
    check.addEventListener('change', () => {
      if (check.checked) studioSelection.add(item.id); else studioSelection.delete(item.id);
      localStorage.setItem(`shortownia-studio-selection-${project.id}`, JSON.stringify([...studioSelection]));
      setBusy(busy);
    });
    const button = document.createElement('button');
    button.className = `clip-item ${item.id === selectedId ? 'selected' : ''}`;
    button.dataset.clipId = item.id;
    button.setAttribute('aria-pressed', String(item.id === selectedId));
    const title = document.createElement('strong');
    title.textContent = item.title;
    const meta = document.createElement('span');
    meta.className = 'clip-meta';
    meta.textContent = `${time(item.start)} – ${time(item.end)}`;
    if (item.approved) {
      const badge = document.createElement('span');
      badge.className = 'approved-tag';
      badge.textContent = '✓';
      meta.append(badge);
    }
    button.append(title, meta);
    button.addEventListener('click', () => action(async () => {
      if (starting || !online || selectedId === item.id) return;
      await saveClip();
      selectedId = item.id;
      localStorage.setItem(`shortownia-clip-${project.id}`, selectedId);
      renderClips();
      renderEditor();
      if (previewMode && !sourceError) showLivePreview();
      else showSource(item.start);
      setBusy(busy);
      if (studioMode) renderStudio();
    }));
    row.append(check, button);
    list.append(row);
    if (item.id === focusedId) button.focus({ preventScroll: true });
  }
  if (!list.children.length) {
    const hint = document.createElement('p');
    hint.className = 'hint empty-list';
    hint.textContent = 'Uruchom AI lub dodaj własny fragment.';
    list.append(hint);
  }
}

function renderEditor() {
  const selected = clip();
  $('editor').hidden = !selected;
  $('editor-empty').hidden = !!selected;
  if (!selected) return;
  for (const name of ['title', 'framing', 'horizontal']) $('' + name).value = selected[name];
  for (const name of ['captions', 'approved', 'dynamic']) $(name).checked = selected[name];
  $('caption-style').value = selected.caption_style;
  captionX.value = selected.caption_x;
  captionY.value = selected.caption_y;
  updateCaptionPosition();
  $('start').value = time(selected.start, true);
  $('end').value = time(selected.end, true);
  $('reason').textContent = selected.reason;
  $('reason').hidden = !selected.reason;
  $('duration').textContent = `Długość · ${((selected.end - selected.start) / 1000).toFixed(2)} s`;
  $('position-control').hidden = selected.framing !== 'crop';
  $('position-value').textContent = `${selected.horizontal}%`;
  $('caption-hint').textContent = project.has_transcript ?
    (selected.cues.length ? '' : 'Brak wypowiedzi w tym fragmencie.') : 'Napisy pojawią się po transkrypcji nagrania.';
  $('cues').replaceChildren();
  for (const cue of selected.cues) {
    const row = document.createElement('div');
    row.className = 'cue';
    const stamp = document.createElement('time');
    stamp.textContent = time(cue.start).slice(3);
    const text = document.createElement('textarea');
    text.value = cue.text;
    text.dataset.key = cue.key;
    text.maxLength = 2000;
    text.setAttribute('aria-label', `Napis ${stamp.textContent}`);
    row.append(stamp, text);
    $('cues').append(row);
  }
  $('caption-controls').hidden = $('cues').hidden = !selected.captions;
  renderVisuals();
  dirty = false;
  $('save-state').textContent = 'Wszystkie zmiany zapisane.';
  updateFraming();
}

function renderVisuals() {
  $('visuals').replaceChildren();
  for (const visual of clip()?.visuals ?? []) addVisualCard(visual);
  visualsDirty = false;
  updateVisualHint();
}

function updateVisualHint() {
  $('visual-hint').textContent = $('visuals').childElementCount
    ? 'Czasy są liczone od początku nagrania. Głos rozmówcy gra przez całą animację.'
    : 'Dobierz animacje z wypowiedzi lub dodaj planszę ręcznie.';
}

function markVisualsDirty() {
  dirty = visualsDirty = true;
  $('save-state').textContent = 'Niezapisane zmiany.';
  updateVisualHint();
  setBusy(busy);
}

function addVisualCard(visual, open = false) {
  const card = $('visual-template').content.firstElementChild.cloneNode(true);
  const field = (name) => card.querySelector(`[name="${name}"]`);
  const items = [...card.querySelectorAll('[data-visual-item]')];
  card.open = open;
  field('mode').value = visual.mode;
  if (visual.kind === 'generated') {
    card.dataset.assetId = visual.asset_id;
    field('kind').add(new Option('Wygenerowana scena 3D', 'generated'));
  }
  field('kind').value = visual.kind;
  field('visual-title').value = visual.title;
  field('visual-start').value = time(visual.start, true);
  field('visual-end').value = time(visual.end, true);
  items.forEach((item, i) => { item.querySelector('input').value = visual.items[i] ?? ''; });
  const updateCard = () => {
    const kind = field('kind');
    const mode = field('mode');
    const labels = {
      generated: [],
      hackers: [],
      datacenter: [],
      brain: [],
      network: [],
      headline: ['Liczba lub hasło (opcjonalne)'],
      comparison: ['Pierwsza wartość', 'Druga wartość'],
      steps: ['Pierwszy krok', 'Drugi krok', 'Trzeci krok (opcjonalny)'],
    }[kind.value];
    items.forEach((item, index) => {
      item.hidden = index >= labels.length;
      item.querySelector('span').textContent = labels[index] ?? '';
    });
    card.querySelector('summary strong').textContent = field('visual-title').value.trim() || kind.selectedOptions[0].text;
    card.querySelector('summary span').textContent = `${mode.selectedOptions[0].text} · ${field('visual-start').value} – ${field('visual-end').value}`;
  };
  card.addEventListener('input', () => { updateCard(); markVisualsDirty(); });
  card.querySelector('.remove-visual').addEventListener('click', () => { card.remove(); markVisualsDirty(); });
  updateCard();
  $('visuals').append(card);
  if (open) field('visual-title').focus();
}

function readVisuals() {
  return [...$('visuals').children].map((card) => {
    const value = (name) => card.querySelector(`[name="${name}"]`).value;
    return {
      start: parseTime(value('visual-start')), end: parseTime(value('visual-end')),
      mode: value('mode'), kind: value('kind'), title: value('visual-title'),
      ...(value('kind') === 'generated' && { asset_id: card.dataset.assetId }),
      items: [...card.querySelectorAll('[data-visual-item]:not([hidden]) input')].map((input) => input.value),
    };
  });
}

function addManualVisual() {
  const [lower, upper] = clipBounds();
  const visuals = readVisuals().sort((a, b) => a.start - b.start);
  const preferred = Math.max(lower, Math.min(playhead(), upper - 700));
  for (const position of [preferred, lower]) {
    let start = position;
    for (const visual of [...visuals, { start: upper, end: upper }]) {
      const end = Math.min(upper, visual.start, start + 3000);
      if (end - start >= 700) {
        addVisualCard({ start, end, mode: 'overlay', kind: 'network', title: '', items: [] }, true);
        markVisualsDirty();
        return;
      }
      start = Math.max(start, visual.end);
    }
  }
  throw new Error('W klipie nie ma wolnego odcinka na kolejną animację. Skróć jedną z animacji lub zmień zakres klipu.');
}

function renderExports() {
  $('exports-section').hidden = !project?.exports.length;
  $('exports').replaceChildren();
  for (const output of project?.exports || []) {
    const link = document.createElement('a');
    link.href = output.url;
    link.download = output.name;
    link.className = 'download';
    link.textContent = `↓ ${output.name}`;
    $('exports').append(link);
  }
}

function renderLibrary() {
  const query = $('library-search').value.trim().toLocaleLowerCase('pl');
  const list = $('library-list');
  list.replaceChildren();
  for (const entry of libraryEntries.filter((item) => item.title.toLocaleLowerCase('pl').includes(query))) {
    const button = document.createElement('button');
    button.className = 'recording';
    const title = document.createElement('strong');
    title.textContent = entry.title;
    const meta = document.createElement('span');
    const labels = [time(entry.duration), `Klipy: ${entry.clip_count}`];
    if (!entry.source_exists) labels.push('Plik niedostępny');
    else if (entry.has_transcript) labels.push('Transkrypcja zapisana');
    meta.textContent = labels.join(' · ');
    button.title = entry.filename;
    button.append(title, meta);
    button.addEventListener('click', () => action(async () => {
      await saveClip();
      followImport = false;
      await loadProject(entry.id, null);
      showSource(0);
      $('library-dialog').close();
    }));
    list.append(button);
  }
  if (!list.children.length) {
    const empty = document.createElement('p');
    empty.textContent = query ? 'Brak pasujących nagrań.' : 'Dodaj pierwsze nagranie z dysku lub z linku.';
    list.append(empty);
  }
}

async function loadProject(id, selected = selectedId, { refresh = false } = {}) {
  if (!id) return;
  const updated = await api(`/api/project/${id}`);
  if (refresh && project?.id !== id) return;
  const changed = project?.id !== id;
  const firstAnalysis = !project?.suggestions_done && updated.suggestions_done;
  const keepDraft = refresh && dirty && updated.clips.some((item) => item.id === selectedId);
  const sameProject = project?.id === id;
  project = updated;
  if (!sameProject) {
    studioSelection = new Set(JSON.parse(localStorage.getItem(`shortownia-studio-selection-${id}`) || '[]')
      .filter((key) => project.clips.some((item) => item.id === key)));
    studioMode = localStorage.getItem('shortownia-studio-project') === id && studioSelection.size > 0;
    studioState = null;
  }
  if (refresh) selected = selectedId;
  const remembered = localStorage.getItem(`shortownia-clip-${id}`);
  selectedId = project.clips.some((item) => item.id === selected) ? selected :
    project.clips.some((item) => item.id === remembered) ? remembered : project.clips[0]?.id;
  localStorage.setItem('shortownia-project', id);
  if (selectedId) localStorage.setItem(`shortownia-clip-${id}`, selectedId);
  if (studioMode && !studioSelection.has(selectedId)) selectedId = [...studioSelection][0];
  $('projects').value = id;
  $('projects').title = project.title;
  $('language').value = project.language;
  const mode = $('analysis-mode');
  if (changed || (firstAnalysis && mode.value === 'standard')) {
    mode.value = project.suggestions_done ? 'detailed' : 'standard';
  }
  updateAnalysisHint();
  if (changed || !previewMode) showSource(changed ? 0 : undefined);
  renderClips();
  if (!keepDraft) renderEditor();
  else if (!visualsDirty) renderVisuals();
  renderExports();
  if (previewMode && clip()) $('video-title').textContent = clip().title;
  renderStudio();
  if (studioMode) await loadStudio();
  setBusy(busy);
}

function updateAnalysisHint() {
  if (!project) return;
  const mode = $('analysis-mode').value;
  if (mode === 'cloudflare') {
    $('analysis-hint').textContent = cloudflareNotice;
    return;
  }
  $('analysis-hint').textContent = mode === 'detailed'
    ? 'Porównuje wypowiedzi z całego filmu pod kątem początku i puenty.'
    : (project.suggestions_done ? 'Wybierz analizę dokładną, aby znaleźć kolejne klipy.'
      : (project.has_transcript ? 'Transkrypcja zapisana. Możesz wznowić wybór klipów.' : 'Pierwsza analiza pobiera modele. Kolejne działają offline.'));
}

async function saveClip() {
  if (!dirty || !clip()) return;
  const selected = clip();
  const edits = { ...selected.edits };
  $('cues').querySelectorAll('textarea').forEach((field) => { edits[field.dataset.key] = field.value; });
  project = await api(`/api/project/${project.id}/save`, {
    id: selected.id, title: $('title').value, start: parseTime($('start').value), end: parseTime($('end').value),
    framing: $('framing').value, horizontal: Number($('horizontal').value),
    captions: $('captions').checked, caption_style: $('caption-style').value,
    dynamic: $('dynamic').checked,
    caption_x: captionX.valueAsNumber, caption_y: captionY.valueAsNumber, approved: $('approved').checked, edits,
    ...(visualsDirty && { visuals: readVisuals() }),
  });
  if (renderedPreview) showSource(selected.start);
  renderClips();
  renderEditor();
  if (previewMode) showLivePreview(false);
  setBusy(busy);
}

async function startJob(kind, data = {}) {
  if (starting || busy) return;
  starting = true;
  setBusy(busy);
  try {
    await saveClip();
    if (kind !== 'analyze') video.pause();
    await api(`/api/project/${project.id}/${kind}`, data);
    setBusy(true);
  } finally {
    starting = false;
    setBusy(busy);
    await poll();
  }
}

async function action(operation) {
  try { await operation(); } catch (error) { notify(error.message); }
}

async function poll() {
  if (polling || !online) return;
  polling = true;
  try {
    const state = await api('/api/state');
    token = state.token;
    document.querySelectorAll('option[value="cloudflare"]').forEach((option) => {
      option.disabled = !state.cloudflare_available;
    });
    const currentId = project?.id || localStorage.getItem('shortownia-project');
    const options = $('projects');
    const fingerprint = JSON.stringify(state.projects);
    if (options.dataset.fingerprint !== fingerprint) {
      options.replaceChildren();
      for (const entry of state.projects) options.add(new Option(entry.title, entry.id));
      if (!state.projects.length) options.add(new Option('Dodaj pierwsze nagranie', ''));
      options.value = state.projects.some((item) => item.id === currentId) ? currentId : (state.projects[0]?.id || '');
      options.dataset.fingerprint = fingerprint;
    }
    setBusy(state.job.running || uploading);
    $('studio-progress').textContent = state.job.running ? state.job.message : '';
    if (state.job.running) {
      $('status').textContent = state.job.message + (state.job.percent >= 0 ? ` · ${state.job.percent}%` : '');
      $('progress').hidden = false;
      if (state.job.percent >= 0) $('progress').value = state.job.percent;
      else $('progress').removeAttribute('value');
    } else {
      $('progress').hidden = true;
      if (state.job.id && state.job.id !== finishedJob && !uploading) {
        finishedJob = state.job.id;
        const job = state.job;
        $('status').textContent = job.error || (
          job.kind === 'export' && job.result ? `Eksport zakończony · Pliki: ${job.result.count}` :
          job.kind === 'generate' && job.result ? 'Przebitka 3D zapisana. Wybierz Podgląd montażu.' :
          job.kind === 'visuals' && job.result ? (job.result.visuals_added
            ? `Dodane animacje: ${job.result.visuals_added}` : 'Brak nowych propozycji animacji dla tego klipu.') :
          typeof job.result?.count === 'number' ? `Nowe propozycje klipów: ${job.result.count}` : job.message);
        if (job.error) notify(job.error);
        const id = job.result?.project_id || job.project_id;
        const openImport = job.kind === 'import' && followImport && !dirty;
        if (job.kind === 'import') followImport = false;
        if (id && (!project || openImport)) await loadProject(id);
        else if (id && id === project?.id) await loadProject(id, selectedId, { refresh: true });
        if (job.kind === 'studio' && studioMode && clip()) {
          showSource(clip().start);
          showLivePreview();
        }
        if ((job.kind === 'generate' || (job.kind === 'visuals' && job.result?.visuals_added)) &&
            clip()?.id === job.result?.clip_id && renderedPreview) {
          showSource(clip().start);
          showLivePreview();
        }
        if (job.kind === 'preview' && job.result?.url && clip()?.id === job.result.clip_id) {
          previewMode = true;
          renderedPreview = true;
          video.src = job.result.url;
          $('video-frame').classList.add('vertical', 'fit');
          $('live-caption').hidden = true;
          $('source-tab').classList.remove('active');
          $('preview-tab').classList.add('active');
          $('ratio').hidden = false;
          $('video-title').textContent = clip().title;
          $('video-hint').textContent = clip().dynamic ? 'Podgląd dynamicznego montażu.' : clip().visuals.length ? 'Podgląd klipu z animacjami.' :
            'Podgląd kadru i napisów. Eksport zapisuje pełne 1080 × 1920.';
          video.play().catch(() => {});
        }
      }
    }
    if (!project && options.value) await loadProject(options.value);
    if (studioMode) await loadStudio();
  } catch (error) {
    $('status').textContent = 'Utracono połączenie z lokalną aplikacją. Uruchom ponownie skrót Shortownia w przeglądarce.';
  } finally { polling = false; }
}

async function upload(file) {
  if (!file) return;
  await saveClip();
  uploading = true;
  setBusy(true);
  $('status').textContent = 'Kopiowanie nagrania do lokalnego projektu…';
  video.pause();
  try {
    const response = await fetch('/api/upload', {
      method: 'POST', headers: { 'X-Shortownia-Token': token, 'X-File-Name': encodeURIComponent(file.name) }, body: file,
    });
    const result = await response.json();
    if (!response.ok) throw new Error(result.error || 'Nie udało się dodać filmu.');
    followImport = true;
  } finally {
    uploading = false;
    $('file').value = '';
    await poll();
  }
}

$('file-button').addEventListener('click', () => $('file').click());
$('empty-add').addEventListener('click', () => $('file').click());
$('file').addEventListener('change', () => action(() => upload($('file').files[0])));
$('library-button').addEventListener('click', () => action(async () => {
  const result = await api('/api/library');
  libraryEntries = result.recordings;
  $('library-folder').textContent = result.folder;
  $('library-search').value = '';
  renderLibrary();
  $('library-dialog').showModal();
}));
$('library-close').addEventListener('click', () => $('library-dialog').close());
$('library-search').addEventListener('input', renderLibrary);
$('open-folder').addEventListener('click', () => action(() => api('/api/library/open-folder', {})));
$('link-button').addEventListener('click', () => $('link-dialog').showModal());
$('link-cancel').addEventListener('click', () => $('link-dialog').close());
$('link-mode').addEventListener('change', () => {
  const hint = $('link-cloudflare-hint');
  hint.hidden = $('link-mode').value !== 'cloudflare';
  hint.textContent = cloudflareNotice;
});
$('link-form').addEventListener('submit', (event) => {
  event.preventDefault();
  action(async () => {
    await saveClip();
    await api('/api/link', { url: $('url').value, mode: $('link-mode').value });
    followImport = true;
    $('link-dialog').close();
    await poll();
  });
});
$('projects').addEventListener('change', () => action(async () => {
  const id = $('projects').value;
  try { await saveClip(); } catch (error) { $('projects').value = project.id; throw error; }
  followImport = false;
  selectedId = null;
  await loadProject(id);
}));
$('manual').addEventListener('click', () => action(async () => {
  await saveClip();
  const start = playhead();
  const result = await api(`/api/project/${project.id}/clips`, { start });
  await loadProject(project.id, result.clip_id);
  showSource(clip().start);
}));
$('analysis-mode').addEventListener('change', () => { updateAnalysisHint(); setBusy(busy); });
$('analyze').addEventListener('click', () => action(() =>
  startJob('analyze', { language: $('language').value, mode: $('analysis-mode').value })));
$('preview-tab').addEventListener('click', () => { if (!previewMode) showLivePreview(); });
$('source-tab').addEventListener('click', () => { if (previewMode) showSource(playhead()); });
$('render-preview').addEventListener('click', () => action(() => startJob('preview', { id: selectedId })));
$('preview-visuals').addEventListener('click', () => action(() => startJob('preview', { id: selectedId })));
$('preview-edit').addEventListener('click', () => action(() => startJob('preview', { id: selectedId })));
function leaveStudio() {
  if (!studioMode) return;
  studioMode = false;
  localStorage.removeItem('shortownia-studio-project');
  renderClips();
  renderStudio();
  setBusy(busy);
  $('clips').querySelector('[aria-pressed="true"]')?.focus();
}

$('studio-open').addEventListener('click', () => action(async () => {
  if (studioMode) return leaveStudio();
  if (busy || starting || !studioSelection.size) return;
  await saveClip();
  studioState = await api(`/api/project/${project.id}/studio`, {clip_ids: [...studioSelection]});
  studioMode = true;
  localStorage.setItem('shortownia-studio-project', project.id);
  if (!studioSelection.has(selectedId)) selectedId = [...studioSelection][0];
  renderClips(); renderEditor(); renderStudio(); setBusy(busy);
  showLivePreview();
  $('studio-input').focus();
}));
$('studio-back').addEventListener('click', leaveStudio);
$('studio-input').addEventListener('input', () => {
  const input = $('studio-input');
  if (input.dataset.draftKey) localStorage.setItem(input.dataset.draftKey, input.value);
});
$('studio-form').addEventListener('submit', (event) => {
  event.preventDefault();
  action(async () => {
    const input = $('studio-input');
    const message = input.value.trim();
    const draftKey = input.dataset.draftKey;
    if (!message || busy || starting) return;
    await startJob('studio', {clip_ids: [...studioSelection],
      target_ids: $('studio-scope').value === 'all' ? [...studioSelection] : [selectedId], message});
    if (input.dataset.draftKey === draftKey) input.value = '';
    if (draftKey) localStorage.removeItem(draftKey);
    await loadStudio();
  });
});
$('studio-undo').addEventListener('click', () => action(async () => {
  if (busy || starting) return;
  studioState = await api(`/api/project/${project.id}/studio`, {undo:true});
  await loadProject(project.id, selectedId);
  showLivePreview();
}));
$('studio-preview').addEventListener('click', () => action(() => startJob('preview', {id:selectedId})));
$('studio-export').addEventListener('click', () => action(() => startJob('export', {id:selectedId})));
$('generate-scene').addEventListener('click', () => action(() => startJob('generate', { id: selectedId })));
$('plan-visuals').addEventListener('click', () => action(() => startJob('visuals', { id: selectedId })));
$('add-visual').addEventListener('click', () => action(addManualVisual));
$('export').addEventListener('click', () => action(() => startJob('export')));
$('export-selected').addEventListener('click', () => action(() => startJob('export', { id: selectedId })));
$('cancel').addEventListener('click', () => action(async () => { await api('/api/cancel', {}); $('status').textContent = 'Anulowanie…'; }));
$('editor').addEventListener('submit', (event) => { event.preventDefault(); action(saveClip); });
$('caption-reset').addEventListener('click', () => setCaptionPosition(captionX.defaultValue, captionY.defaultValue));
captionOverlay.addEventListener('pointerdown', (event) => {
  if (event.button !== 0 || !event.isPrimary || !online || starting) return;
  const frame = $('video-frame').getBoundingClientRect();
  event.preventDefault();
  video.pause();
  captionOverlay.setPointerCapture(event.pointerId);
  captionDrag = {
    pointerId: event.pointerId,
    x: event.clientX, y: event.clientY, width: frame.width, height: frame.height,
    positionX: captionX.valueAsNumber, positionY: captionY.valueAsNumber,
  };
  captionOverlay.classList.add('dragging');
});
captionOverlay.addEventListener('pointermove', (event) => {
  if (captionDrag?.pointerId !== event.pointerId || !online || starting) return;
  const x = captionDrag.positionX + (event.clientX - captionDrag.x) * 100 / captionDrag.width;
  const y = captionDrag.positionY + (event.clientY - captionDrag.y) * 100 / captionDrag.height;
  setCaptionPosition(x, y);
});
captionOverlay.addEventListener('lostpointercapture', () => {
  captionDrag = undefined;
  captionOverlay.classList.remove('dragging');
});
$('editor').addEventListener('input', (event) => {
  if (event.target.closest('#visuals')) return;
  dirty = true;
  $('save-state').textContent = 'Masz niezapisane zmiany.';
  $('position-control').hidden = $('framing').value !== 'crop';
  $('position-value').textContent = `${$('horizontal').value}%`;
  $('caption-controls').hidden = $('cues').hidden = !$('captions').checked;
  updateCaptionPosition();
  if (!previewMode && project?.source_exists
      && ['framing', 'horizontal', 'captions', 'caption-style', 'caption-x', 'caption-y'].includes(event.target.id)) {
    const [start, end] = clipBounds();
    const position = playhead();
    showLivePreview(position < start || position >= end);
  }
  updateFraming();
  if (event.target.id === 'approved') setBusy(busy);
});
for (const field of ['start', 'end']) {
  $(`set-${field}`).addEventListener('click', () => {
    const position = playhead();
    $(field).value = time(position, true);
    $(field).dispatchEvent(new Event('input', { bubbles: true }));
  });
}
$('quit').addEventListener('click', () => action(async () => {
  await saveClip();
  await api('/api/shutdown', {});
  online = false;
  video.pause();
  $('status').textContent = 'Shortownia jest wyłączona. Możesz zamknąć kartę. Skrót na pulpicie uruchomi ją ponownie.';
  setBusy(true);
  $('cancel').hidden = true;
}));
video.addEventListener('error', () => {
  if (!project || !video.hasAttribute('src')) return;
  if (!renderedPreview) sourceError = true;
  $('video-hint').textContent = 'Przeglądarka nie odtwarza tej ścieżki. Możesz wyrenderować zgodny podgląd.';
  setBusy(busy);
});
video.addEventListener('play', () => {
  if (!previewMode || renderedPreview) return;
  const [start, end] = clipBounds();
  const position = playhead();
  if (position < start || position >= end) video.currentTime = start / 1000;
  updateLiveCaption();
});
video.addEventListener('pause', updateLiveCaption);
video.addEventListener('timeupdate', () => {
  if (!previewMode || renderedPreview || !clip()) return;
  if (!video.paused && playhead() >= clipBounds()[1]) video.pause();
  updateLiveCaption();
});
window.addEventListener('beforeunload', (event) => { if (dirty) { event.preventDefault(); event.returnValue = ''; } });
poll();
setInterval(poll, 900);
