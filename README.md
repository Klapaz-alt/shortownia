# Shortownia

Shortownia to aplikacja na Windows do robienia pionowych klipów z podcastów i rozmów. Film i transkrypcja są przetwarzane lokalnie.

## Uruchomienie

Wersję przeglądarkową uruchom plikiem `Shortownia-Browser.exe`. Aplikacja otworzy lokalny adres w domyślnej przeglądarce. Film, modele AI i eksporty pozostają na komputerze. Aby zakończyć pracę serwera, wybierz **Zakończ** w nagłówku. Zamknij wcześniej okno wersji desktopowej, jeśli jest otwarte.

W przeglądarce dodawany lub pobierany film trafia do folderu **Długie nagrania** w danych Shortowni. Wybierz **Biblioteka**, aby wyszukać film, wrócić do jego klipów lub otworzyć folder źródeł w Eksploratorze. Gotowe eksporty pojawiają się na liście **Gotowe pliki**, skąd można je pobrać. Zmiany w edytorze zapisuje przycisk **Zapisz zmiany**. Eksport zapisuje bieżące poprawki automatycznie.

Rozpakuj `Shortownia-Windows-x64.zip` i uruchom `Shortownia.exe` z rozpakowanego folderu. Zachowaj folder `_internal` obok pliku EXE. Paczka zawiera środowisko Pythona. Przy pierwszym imporcie aplikacja pobiera FFmpeg. Przy pierwszej analizie pobiera modele AI i ich silnik. Pobieranie wymaga internetu i około 4 GB wolnego miejsca, plus miejsce na nagrania i eksport. Po pobraniu pliki z dysku można analizować offline na CPU.

1. Dodaj MP4 lub MOV z dysku albo wklej link do filmu YouTube lub bezpośredni adres HTTPS do pliku. W przeglądarce import z YouTube automatycznie uruchamia analizę i wybór klipów. Obsługiwane są pojedyncze filmy, również linki `youtu.be`, Shorts i zakończone transmisje. Dostęp zależy od dostępności filmu w YouTube. Aplikacja pokazuje błąd pobierania dla materiału wymagającego zalogowania lub niedostępnego w danym regionie.
2. Wybierz **Znajdź klipy z AI** albo **+ Własny**. **Analiza dokładna** porównuje propozycje z kolejnych części nagrania i może dopisać nowe klipy na podstawie zapisanej transkrypcji. Czasy wpiszesz w sekundach lub w formacie `GG:MM:SS.mmm`. Przyciski **Ustaw** pobierają pozycję z odtwarzacza.
3. W **Pionowym klipie** zobaczysz na żywo zmiany kadru i stylu napisów. Przeciągnij napisy w podglądzie lub ustaw ich położenie suwakami. Pozycja zapisana dla klipu jest używana w eksporcie. Jeśli przeglądarka nie obsługuje nagrania, możesz wyrenderować zgodny podgląd.
4. Po wybraniu klipu do dalszego montażu przejdź do **Animacje klipu**. Użyj **Dobierz z AI**, aby lokalny model wskazał miejsca na podstawie transkrypcji, lub wybierz **Dodaj ręcznie**. Każda animacja może zastąpić obraz na pełnym ekranie albo pojawić się jako nakładka. Rozwiń animację, aby zmienić tryb, tekst i czas w nagraniu. Zobacz wynik w **Podglądzie animacji** (w aplikacji desktopowej **Pionowy podgląd**). Głos rozmówcy pozostaje słyszalny.
5. Wybierz **Eksportuj wybrany klip** lub zaznacz kilka klipów w polu **Zatwierdź do eksportu** i wybierz **Eksportuj zatwierdzone**. Aplikacja zapisuje MP4 w proporcjach 9:16, w rozdzielczości 1080 × 1920.

Ruchome ilustracje mózgu i przepływu w sieci renderuje lokalnie [Manim Community](https://github.com/ManimCommunity/manim). W sekcji **Animacje klipu** możesz wybrać ten sam szablon ręcznie i obejrzeć go w **Podglądzie animacji**.

Szablon **Filmowa wstawka: hakerzy** to czterosekundowa scena 3D pokazywana na pełnym ekranie lub jako nakładka. Shortownia proponuje ją przy wypowiedziach o cyberatakach. Źródła sceny oraz przypięty renderer Higgsfield Video Engineer znajdują się w katalogu [cinema](cinema/README.md).

Filmowe przebitki płynnie przechodzą między nagraniem a animacją. Podgląd montażu ma rozdzielczość 540 × 960.

W **Edycji klipu** możesz włączyć **Dynamiczny montaż** i kliknąć **Podgląd montażu**. Ten tryb dodaje cięcia na zbliżenia przy zmianach wypowiedzi i pełnoekranową przebitkę, jeśli transkrypcja pasuje do sceny z biblioteki. Rozpoznany stary schemat przesyłu danych do AI zamienia się na filmową przebitkę z centrum danych również w zapisanym klipie. Ustawienie i odświeżenie podglądu dotyczą wybranego klipu.

W **Edycja klipu → Montaż klipu** wybierz **Generuj przebitkę 3D**. Model wybiera moment, scenerię oraz ruch kamery z wypowiedzi wybranego klipu. Higgsfield renderuje ujęcie na komputerze. W **Animacjach klipu** możesz zmienić czas i przełączyć między pełnym ekranem a nakładką. Ponowne generowanie zastępuje poprzednią wygenerowaną scenę. Do renderowania potrzebne są Node.js 22.12 lub nowszy oraz Edge lub Chrome z działającym WebGPU. Pierwsze użycie może pobrać modele Shortowni, a gotowe przebitki są zapisywane lokalnie w `generated-scenes`.

Możesz użyć lokalnego Codex CLI do planowania przebitek bez `codex cloud exec`. W pliku `%LOCALAPPDATA%\Shortownia\codex-repository.txt` zapisz pełną ścieżkę do checkoutu prywatnego repozytorium Shortowni. Zalogowany `codex` musi być dostępny w PATH. Przy generowaniu Codex czyta instrukcje i źródła scen z repozytorium oraz otrzymuje wypowiedzi wybranego klipu. Render i pliki wideo pozostają na komputerze. Gdy Codex nie odpowie lub ścieżka nie jest skonfigurowana, aplikacja używa lokalnego Qwen.

Projekty i modele trafiają domyślnie do `%LOCALAPPDATA%\Shortownia`. Zarządzane pliki źródłowe trafiają do podfolderu `Długie nagrania`, a klipy do podfolderu `exports`. Gdy dodajesz plik z dysku w wersji desktopowej, projekt zachowuje ścieżkę do oryginału.

## Studio montażu

Zaznacz pola przy pasujących klipach i wybierz **Przejdź do Studia**. W Studio widzisz tylko te klipy, podgląd i rozmowę z Codex. Wybierz zakres polecenia: klip w podglądzie albo wszystkie klipy w Studio. Napisz np. „Skróć początek o 2 sekundy i ustaw żółte napisy” lub „Dodaj przebitkę 3D przy wypowiedzi o cyberataku”. Postęp pojawia się nad polem wiadomości. **Podgląd montażu** renderuje zapisane zmiany, a **Cofnij montaż** przywraca klipy sprzed ostatniej operacji.

Studio używa zalogowanego lokalnego Codex CLI i repozytorium wskazanego w `codex-repository.txt`. Polecenia, historia i tekst wybranych klipów trafiają do Codex; wideo i historia na dysku pozostają lokalnie. Nie wymaga rozmowy w aplikacji Codex ani działającego `codex cloud exec`. Nie jest połączeniem z zadaniem Codex Cloud. Historia i wybór klipów zapisują się w folderze `studio` w danych Shortowni, poza repozytorium.

Obsługiwane są zakres klipu, tytuł, kadr, pozycja i styl napisów, poprawki ich tekstu, dynamiczny montaż, dostępne przebitki i generowanie jednej sceny 3D na klip. Studio potrafi też odpowiedzieć na pytanie bez zmiany klipu. Generowanie korzysta z istniejących scenerii, a moment ujęcia wybiera na granicy wypowiedzi. Nowe modele 3D, muzyka, automatyczne usuwanie ciszy i dowolne wielokrotne cięcia wymagają dalszej rozbudowy.

## Uruchomienie ze źródeł i budowanie

W PowerShell z Pythonem 3.12 x64:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe main.py
```

```powershell
.\.venv\Scripts\python.exe -m pip install PyInstaller==6.19.0
.\build.ps1
```

Paczka powstaje w `dist/Shortownia-Windows-x64.zip`. Zmienna `SHORTOWNIA_DATA_DIR` pozwala użyć osobnego folderu danych podczas testów.

Testy uruchomisz przez `python -m unittest discover -s tests`. Ustaw `SHORTOWNIA_TEST_MEDIA` na folder danych z pobranym FFmpeg, aby uwzględnić testy rzeczywistego renderowania.

Shortownia korzysta z [PySide6](https://doc.qt.io/qtforpython-6/), [FFmpeg](https://ffmpeg.org/), [faster-whisper](https://github.com/SYSTRAN/faster-whisper), [llama.cpp](https://github.com/ggml-org/llama.cpp) i [Qwen3](https://huggingface.co/Qwen/Qwen3-4B-Instruct-2507).

## Wybór klipów przez Cloudflare

Wybierz **Dokładna · Cloudflare** w polu **Tryb analizy** albo przy imporcie z YouTube. Tryb wysyła do Workers AI krótkie fragmenty tekstu do porównania. Pobieranie filmu, transkrypcja, edycja i eksport odbywają się na komputerze. Tryby standardowy i dokładny analizują tekst lokalnie.

Aplikacja odczytuje zmienne użytkownika Windows `CLOUDFLARE_ACCOUNT_ID` i `CLOUDFLARE_API_TOKEN` po uruchomieniu. Identyfikator konta i token znajdziesz w **Workers AI → Use REST API**. Token jest używany przez lokalny serwer Shortowni. Konto **Workers Free** ma dzienną pulę 10 000 Neurons. Gdy limit lub połączenie uniemożliwi analizę, możesz wybrać tryb lokalny i użyć zapisanej transkrypcji. [Konfiguracja REST API](https://developers.cloudflare.com/workers-ai/get-started/rest-api/) · [Limity i rozliczenia](https://developers.cloudflare.com/workers-ai/platform/pricing/).

Import z YouTube pobiera przy pierwszym użyciu [yt-dlp](https://github.com/yt-dlp/yt-dlp) i [Deno](https://deno.com/). Te narzędzia również działają lokalnie. Wybór ciekawych momentów opiera się na wypowiedziach i transkrypcji filmu.
