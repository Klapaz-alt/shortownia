# Filmowe wstawki Shortowni

Scena `render-hackers.mjs` przedstawia dwie fikcyjne postacie przy komputerach. Animuje ruch kamery, dłoni, głów i ekranów. Napisy na monitorach to abstrakcyjna grafika. Wstawka działa z głosem z oryginalnego klipu i nie wymaga konta ani przesyłania nagrania.

Renderer w `vendor/higgsfield` pochodzi z [Higgsfield Video Engineer](https://github.com/higgsfield-ai/higgsfield-video-engineer/tree/082bfd7b7b0b863799fa9afcdfeb3e84ba72e015/skills/code-based-films/engine), rewizja `082bfd7b7b0b863799fa9afcdfeb3e84ba72e015`. Dołączone pliki LICENSE i NOTICE opisują licencję i zależności. Renderer używa Node.js 22.12 lub nowszego oraz przeglądarki z działającym WebGPU. `PT_CHROME` może wskazywać konkretny plik Chrome lub Edge.

## Odtworzenie wstawki

Z katalogu repozytorium:

```powershell
npm --prefix cinema/vendor/higgsfield ci --ignore-scripts
node cinema/render-hackers.mjs cinema/vendor/higgsfield .work/hackers-frames 60 7 432 5
New-Item -ItemType Directory -Path shortownia/broll -Force
ffmpeg -y -framerate 15 -i .work/hackers-frames/frame-%04d.png -vf "crop=396:704,scale=432:768:flags=lanczos,hqdn3d=1.2:1:2.8:2.2,eq=gamma=1.08:saturation=1.06,fps=30" -c:v libx264 -crf 17 -pix_fmt yuv420p -an -movflags +faststart shortownia/broll/hackers.mp4
```

Repozytorium przechowuje gotowe czterosekundowe ujęcie bez dźwięku. Dzięki temu podgląd i eksport Shortowni korzystają z FFmpeg, bez ponownego uruchamiania WebGPU. Manim pozostaje używany do schematów objaśniających.

Scena centrum danych wykorzystuje ten sam renderer. Przez trzy sekundy kamera porusza się między szafami serwerowymi i przechodzi na detal oświetlonych modułów.

```powershell
node cinema/render-datacenter.mjs cinema/vendor/higgsfield .work/datacenter-frames 36 3
ffmpeg -y -framerate 12 -i .work/datacenter-frames/frame-%04d.png -vf "scale=432:768:flags=lanczos,fps=24" -c:v libx264 -crf 19 -pix_fmt yuv420p -an -movflags +faststart shortownia/broll/datacenter.mp4
```

## Skille Codex

Reguły montażu i skille na licencji MIT są w `AGENTS.md` oraz `.agents/skills`. Plik `skills-lock.json` przypina źródła skilli z GitHub. W lokalnym lub chmurowym checkoutcie uruchom `npx skills experimental_install --agent codex --frozen-lockfile`, aby uzupełnić skille Remotion bezpośrednio z ich repozytorium.

W aplikacji `render-generated.mjs` tworzy ujęcia na podstawie parametrów od lokalnego Qwen. Dostępne scenerie to stanowisko komputerowe, centrum danych, nocna panorama i ruchome obiekty. Kod renderera jest dostarczany w paczce Shortowni. Skille w repozytorium pomagają rozwijać nowe scenerie.
