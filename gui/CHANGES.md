# Zmiany

## 0.2.1

- Legenda kolorów: środkowy znacznik pokazuje prawdziwą temperaturę (`stats['mid']` w wybranej jednostce, awaryjnie `lut_temp(128)`); dodatkowe znaczniki dla indeksów palety 64 i 192 (`lut_temp`), ukrywane przy niskim oknie. Znaczniki leżą tam, gdzie dany kolor występuje na pasku, więc przy nieliniowym AGC ich odstępy temperaturowe są nierówne.
- Wymagany rdzeń `kitku_thermal` ≥ 0.4.2 (pyproject, requirements).
- Test `scripts/selftest.py` sprawdza znaczniki legendy; domyślnie używa nagrania z `samples/`.
- Windows: start pod Pythonem ze sklepu Microsoft (wtyczki Qt Quick nie znajdowały bibliotek Qt).

## 0.2.0

- Dostosowanie do rdzenia 0.4.1: profile i stan „Własny” z rdzenia, nazwy opcji i zależności ze schematu, jednostki ze `stats`, `temp_at(space="sensor")`, tempo nagrań z rdzenia.
