# Kitku Thermal – GUI

Nowoczesny podgląd kamery termowizyjnej Xinfrared T2S+ (256×192) zbudowany na rdzeniu `kitku_thermal` (≥ 0.4.2). Wszystkie ustawienia działają na żywo, bez restartu.

![Widok domyślny](render/01_widok_domyslny.png)

## Uruchomienie (Windows 11, Python 3.13)

```powershell
py -m pip install -e "..[snapshots]"           # rdzeń z katalogu nadrzędnego repozytorium
py -m pip install -r requirements.txt
py -m pip install -e .                        # opcjonalnie: skrót kitku-thermal-gui

py -m kitku_thermal_gui                       # pierwsza kamera albo nagranie
py -m kitku_thermal_gui --source camera:0
py -m kitku_thermal_gui --source mock:..\samples\t2s_plus_shutter.npz
```

Opcje: `--cal plik.json` (kalibracja), `--mock-fps N` (tempo nagrania; domyślnie z pliku albo 25), `--snapshot-dir` (domyślnie *Obrazy\Kitku Thermal*). Jest też `run.bat`.

## Co jest w oknie

- **Górny pasek:** wybór źródła (kamery USB i nagrania), Połącz/Rozłącz, stan i kl/s, °C/°F, NUC (menu: migawką lub z jednolitej sceny), Zdjęcie (PNG + surowe `_raw.npy`).
- **Obraz:** proporcje zachowane, przełącznik *Piksele / Gładko*, znaczniki min (niebieski), max (czerwony), krzyż na środku z temperaturą, odczyt pod kursorem, klik przypina punkt (prawy przycisk usuwa), legenda kolorów z zakresem.
- **Panel ustawień:** profil wygładzania jako lista (Miękki / Normalny / Ostry / Własny) – zmiana ustawienia z kropką przełącza na *Własny* (stan `custom` z rdzenia); paleta jako lista z podglądem gradientu; sekcje generowane z `param_schema()` (Wygładzanie, Szczegóły, Kontrast, Obraz, Temperatura, NUC), zwijane, z przyciskiem *Domyślne*.

## Struktura

```
kitku_thermal_gui/
  __main__.py     argumenty, start aplikacji
  app.py          silnik Qt Quick, dostawcy obrazów
  backend.py      most do Pipeline (tylko publiczne API rdzenia)
  images.py       klatka i gradienty palet jako obrazy dla QML
  labels.py       kolejność i opisy sekcji; nazwy opcji i zależności tylko awaryjnie (domyślnie ze schematu)
  qml/            interfejs (Main, TopBar, ThermalView, SidePanel, ...)
scripts/selftest.py   test bez ekranu na nagraniu + zrzuty do render/
INTEGRATION.md        co GUI wymaga od rdzenia
```

GUI korzysta wyłącznie z publicznego API `kitku_thermal`, więc rdzeń można później użyć w wersji na Androida/iOS.

## Test bez ekranu

```bash
QT_QPA_PLATFORM=offscreen python scripts/selftest.py            # domyślnie ../samples/t2s_plus_shutter.npz
```

## Licencja

MIT © 2026 Michał (Kitku)
