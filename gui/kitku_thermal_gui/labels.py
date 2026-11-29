# Copyright (c) 2026 Michał (Kitku) <73398738+KitkuFoto@users.noreply.github.com>
# SPDX-License-Identifier: MIT
"""GUI layout texts plus fallbacks for older cores.

Option names and control dependencies come from the core schema
(option_labels / enabled_if); the tables below are used only when an
item does not provide them.
"""

from __future__ import annotations

# Order of collapsible sections in the side panel.
GROUP_ORDER = ["Wygładzanie", "Szczegóły", "Kontrast", "Obraz", "Temperatura", "NUC"]

GROUP_HINTS = {
    "Wygładzanie": "Redukcja szumu w czasie i w przestrzeni",
    "Szczegóły": "Wyostrzanie krawędzi i drobnych struktur",
    "Kontrast": "Automatyczne dopasowanie jasności (AGC)",
    "Obraz": "Skalowanie obrazu w rdzeniu",
    "Temperatura": "Jednostki i emisyjność",
    "NUC": "Kalibracja migawką i korekcje matrycy",
}

# Keys shown in the "Profil obrazu" card instead of a section.
HEADER_KEYS = {"sharpness", "palette"}

# Fallback option names (schema option_labels take precedence).
PRESET_LABELS = {
    "soft": "Miękki – gładki obraz",
    "normal": "Normalny",
    "sharp": "Ostry – więcej detalu",
    "custom": "Własny",
}

OPTION_LABELS = {
    "palette": {
        "ironbow": "Ironbow",
        "rainbow": "Tęcza",
        "gray": "Skala szarości",
        "white-hot": "Biały = gorący",
        "black-hot": "Czarny = gorący",
    },
    "upscale_method": {
        "nearest": "Najbliższy sąsiad",
        "bilinear": "Dwuliniowa",
        "bicubic": "Dwusześcienna",
        "lanczos": "Lanczos",
    },
    "spatial_method": {
        "guided": "Filtr prowadzony",
        "bilateral": "Bilateralny",
        "nlm": "Non-local means",
    },
    "agc": {"plateau": "Plateau (histogram)", "percentile": "Percentyle"},
    "units": {"C": "°C", "F": "°F"},
    "sharpness": PRESET_LABELS,
}

# Fallback dependencies, key -> (controlling key, value that enables it).
ENABLED_IF = {
    "temporal_sigma": ("temporal", True),
    "temporal_w_min": ("temporal", True),
    "temporal_w_max": ("temporal", True),
    "spatial_method": ("spatial", True),
    "spatial_radius": ("spatial", True),
    "spatial_eps": ("spatial", True),
    "spatial_sigma": ("spatial", True),
    "spatial_range": ("spatial", True),
    "residual_stripe_sigma": ("residual_stripe", True),
    "residual_stripe_bands": ("residual_stripe", True),
    "auto_nuc": ("nuc_enabled", True),
    "nuc_interval": ("auto_nuc", True),
    "nuc_min_interval": ("auto_nuc", True),
    "auto_nuc_drift": ("auto_nuc", True),
    "agc_plateau": ("agc", "plateau"),
    "agc_bins": ("agc", "plateau"),
    "low": ("agc", "percentile"),
    "high": ("agc", "percentile"),
}


def option_label(key: str, value: str) -> str:
    return OPTION_LABELS.get(key, {}).get(value, value)


def decimals_for(step) -> int:
    if step is None:
        return 2
    text = f"{float(step):.6f}".rstrip("0")
    return max(0, len(text.split(".")[1])) if "." in text else 0
