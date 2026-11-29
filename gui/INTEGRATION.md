# Integracja GUI z rdzeniem

`kitku_thermal_gui` 0.2.1 ↔ `kitku_thermal` ≥ 0.4.2. GUI używa wyłącznie publicznego API rdzenia (import `kitku_thermal`), bez modułów wewnętrznych.

## Uruchomienie

```powershell
py -m pip install -e "<ścieżka do rdzenia>[snapshots]"   # najpierw rdzeń (≥ 0.4.2)
py -m pip install -r requirements.txt                    # PySide6 ≥ 6.7, numpy, opencv-python
py -m kitku_thermal_gui --source camera:0         # albo mock:C:\...\clip.npz, bez --source = wybór automatyczny
```

Test bez ekranu (Linux/Windows): `QT_QPA_PLATFORM=offscreen python scripts/selftest.py --clip <clip.npz>` (opcja `--mock-fps 0` = maksymalne tempo). Zrzuty trafiają do `render/`.

## Zależności

- PySide6 (Qt Quick + Controls, styl Material), numpy.
- opencv-python: przechwytywanie MSMF i zapis PNG w rdzeniu (`[snapshots]`/`[desktop]`). Bez niego zdjęcie kończy się komunikatem błędu z rdzenia.

## Czego GUI oczekuje od rdzenia

| API | Użycie w GUI |
| --- | --- |
| `list_devices()` | lista źródeł; `preferred: true` wybierany automatycznie (kamera przed nagraniem); `id` musi być unikalne |
| `Pipeline(id, cal_file)` | `id` w postaci `camera:N` albo `mock:/ścieżka`; tempo nagrania zostawiamy rdzeniowi (`--mock-fps` nadpisuje przez `MockSource(path, fps=)`) |
| `start()` / `stop()` | wywoływane w osobnym wątku; `start()` nie blokuje, `stop()` < 1 s |
| `on_status(cb)` | `connected`, `disconnected`, `nuc_running`, `nuc_done{worked}`, `error{msg}`, `fps{fps}` – przekazywane do Qt sygnałem kolejkowanym |
| `param_schema()` | panel generowany automatycznie: `type`, `min/max/step`, `default`, `group`, `label`, `option_labels`, `enabled_if`; `sharpness` i `palette` są w karcie „Profil obrazu” |
| `set_params()` / `get_params()` | każda zmiana kontrolki = jedno `set_params({klucz: wartość})`; stan panelu bierzemy ze zwróconego słownika |
| `presets()` / `preset_keys()` | lista profili; `sharpness == "custom"` wyświetlane jako „Własny”; kropka przy kontrolkach z `preset_keys()` |
| `palettes()` | gradienty 256×3 w liście palet i legendzie |
| `latest_frame()` | odpytywane co 40 ms (max 25 kl/s), nowa klatka gdy zmieni się `frame_id`; bez kolejki |
| `Frame.rgb` | obraz (dowolna skala, proporcje 4:3); skalowanie na ekran robi GPU (*Piksele / Gładko*) |
| `Frame.stats` | `min`, `max`, `center`, `mid`, `unit` (już w wybranej jednostce), `min_xy`, `max_xy` w siatce 256×192, `approximate_temp` |
| `lut_temp(index)` | legenda: znaczniki pośrednie dla indeksów palety 64/128/192 (środek z `stats['mid']`, awaryjnie `lut_temp(128)`) |
| `temp_at(x, y, space="sensor")` | odczyt pod kursorem i przypięty punkt |
| `nuc()` / `nuc("uniform")` | przycisk NUC i jego menu |
| `save_snapshot(stem, raw=True)` | przycisk „Zdjęcie”: `<katalog>/kitku_RRRRMMDD_GGMMSS.png` + `_raw.npy` |

Jeśli element schematu nie ma `option_labels` albo `enabled_if`, GUI używa zapasowych tabel z `labels.py`. Nowe klucze w schemacie pojawią się w panelu bez zmian w GUI (nieznana grupa trafia na koniec listy).
