"""Public parameter schema and named presets for the processing pipeline."""

from __future__ import annotations

from dataclasses import fields

from kitku_thermal.core.palettes import PALETTE_NAMES
from kitku_thermal.core.render import RenderOptions
from kitku_thermal.core.presets import sharpness_options

EXTRA_DEFAULTS: dict = {
    "nuc_enabled": True,
    "auto_nuc": True,
    "nuc_interval": 120.0,
    "nuc_min_interval": 60.0,
    "auto_nuc_drift": True,
    "max_fps": 30.0,
    "emissivity": 0.98,
    "units": "C",
}


def _item(key, label, group, typ, default, *, min_v=None, max_v=None, step=None, options=None) -> dict:
    item = {"key": key, "label": label, "group": group, "type": typ, "default": default}
    if min_v is not None:
        item["min"] = min_v
    if max_v is not None:
        item["max"] = max_v
    if step is not None:
        item["step"] = step
    if options is not None:
        item["options"] = list(options)
    return item


def _normal_defaults() -> dict:
    opts = sharpness_options("normal", "ironbow", 4)
    params = {field.name: getattr(opts, field.name) for field in fields(RenderOptions)}
    params.update(EXTRA_DEFAULTS)
    params["sharpness"] = "normal"
    return params



OPTION_LABELS = {
    "sharpness": {
        "soft": "Miękki – gładki obraz",
        "normal": "Normalny",
        "sharp": "Ostry – więcej detalu",
        "custom": "Własny",
    },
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
}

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
    "agc_gamma": ("agc", "plateau"),
    "agc_headroom": ("agc", "plateau"),
    "agc_knee": ("agc", "plateau"),
}


def _annotate_schema(items: list[dict]) -> list[dict]:
    """Attach display labels and enable-if dependencies."""
    deps = {k: v for k, v in ENABLED_IF.items() if v[1] is not None}
    for item in items:
        if item.get("type") == "enum":
            labels = OPTION_LABELS.get(item["key"], {})
            item["option_labels"] = {value: labels.get(value, value) for value in item.get("options") or []}
        dep = deps.get(item["key"])
        if dep:
            item["enabled_if"] = {"key": dep[0], "value": dep[1]}
    return items

def param_schema() -> list[dict]:
    """Describe every live-adjustable processing parameter."""
    d = _normal_defaults()
    return _annotate_schema([
        _item("sharpness", "Ostrość (preset)", "Obraz", "enum", d["sharpness"], options=("soft", "normal", "sharp", "custom")),
        _item("palette", "Paleta", "Obraz", "enum", d["palette"], options=PALETTE_NAMES),
        _item("scale", "Skala podglądu", "Obraz", "int", d["scale"], min_v=1, max_v=8, step=1),
        _item("max_fps", "Limit klatek (0 = bez limitu)", "Obraz", "float", d["max_fps"], min_v=0.0, max_v=120.0, step=1.0),
        _item("upscale_method", "Metoda skalowania", "Obraz", "enum", d["upscale_method"], options=("nearest", "bilinear", "bicubic", "lanczos")),
        _item("upscale_before_palette", "Skaluj przed paletą", "Obraz", "bool", d["upscale_before_palette"]),
        _item("units", "Jednostka", "Temperatura", "enum", d["units"], options=("C", "F")),
        _item("emissivity", "Emisyjność", "Temperatura", "float", d["emissivity"], min_v=0.1, max_v=1.0, step=0.01),
        _item("nuc_enabled", "NUC włączone", "NUC", "bool", d["nuc_enabled"]),
        _item("auto_nuc", "Automatyczny NUC", "NUC", "bool", d["auto_nuc"]),
        _item("nuc_interval", "Interwał NUC (s)", "NUC", "float", d["nuc_interval"], min_v=30.0, max_v=600.0, step=1.0),
        _item("nuc_min_interval", "Minimalny odstęp NUC (s)", "NUC", "float", d["nuc_min_interval"], min_v=15.0, max_v=300.0, step=1.0),
        _item("auto_nuc_drift", "NUC przy dryfie kolumn", "NUC", "bool", d["auto_nuc_drift"]),
        _item("apply_nuc", "Stosuj mapę NUC", "NUC", "bool", d["apply_nuc"]),
        _item("replace_bad", "Wymiana martwych pikseli", "NUC", "bool", d["replace_bad"]),
        _item("column_offset", "Korekcja kolumn (pełna)", "NUC", "bool", d["column_offset"]),
        _item("residual_stripe", "Usuwanie prążków", "NUC", "bool", d["residual_stripe"]),
        _item("residual_stripe_sigma", "Prążki: sigma", "NUC", "float", d["residual_stripe_sigma"], min_v=0.5, max_v=8.0, step=0.1),
        _item("residual_stripe_bands", "Prążki: pasma", "NUC", "int", d["residual_stripe_bands"], min_v=1, max_v=16, step=1),
        _item("temporal", "Wygładzanie czasowe", "Wygładzanie", "bool", d["temporal"]),
        _item("temporal_sigma", "Czasowe: próg ruchu", "Wygładzanie", "float", d["temporal_sigma"], min_v=2.0, max_v=40.0, step=0.5),
        _item("temporal_w_min", "Czasowe: waga klatki (statyczne)", "Wygładzanie", "float", d["temporal_w_min"], min_v=0.01, max_v=0.8, step=0.01),
        _item("temporal_w_max", "Czasowe: waga klatki (ruch)", "Wygładzanie", "float", d["temporal_w_max"], min_v=0.2, max_v=1.0, step=0.01),
        _item("spatial", "Wygładzanie przestrzenne", "Wygładzanie", "bool", d["spatial"]),
        _item("spatial_method", "Filtr przestrzenny", "Wygładzanie", "enum", d["spatial_method"], options=("guided", "bilateral", "nlm")),
        _item("spatial_radius", "Przestrzenne: promień", "Wygładzanie", "int", d["spatial_radius"], min_v=1, max_v=6, step=1),
        _item("spatial_eps", "Przestrzenne: eps (guided)", "Wygładzanie", "float", d["spatial_eps"], min_v=1.0, max_v=200.0, step=1.0),
        _item("spatial_sigma", "Przestrzenne: sigma", "Wygładzanie", "float", d["spatial_sigma"], min_v=0.4, max_v=6.0, step=0.1),
        _item("spatial_range", "Przestrzenne: zakres / NLM", "Wygładzanie", "float", d["spatial_range"], min_v=1.0, max_v=40.0, step=0.5),
        _item("enhance", "Wzmocnienie szczegółów", "Szczegóły", "float", d["enhance"], min_v=0.0, max_v=2.0, step=0.05),
        _item("enhance_sigma", "Szczegóły: sigma bazy", "Szczegóły", "float", d["enhance_sigma"], min_v=0.4, max_v=4.0, step=0.05),
        _item("enhance_core", "Szczegóły: coring", "Szczegóły", "float", d["enhance_core"], min_v=0.0, max_v=8.0, step=0.1),
        _item("upscale_sharpen", "Ostrość po skalowaniu", "Szczegóły", "float", d["upscale_sharpen"], min_v=0.0, max_v=1.5, step=0.05),
        _item("upscale_sharpen_sigma", "Ostrość po skalowaniu: sigma", "Szczegóły", "float", d["upscale_sharpen_sigma"], min_v=0.3, max_v=3.0, step=0.05),
        _item("upscale_sharpen_core", "Ostrość po skalowaniu: coring", "Szczegóły", "float", d["upscale_sharpen_core"], min_v=0.0, max_v=4.0, step=0.1),
        _item("agc", "Tryb AGC", "Kontrast", "enum", d["agc"], options=("plateau", "percentile")),
        _item("agc_plateau", "Plateau", "Kontrast", "float", d["agc_plateau"], min_v=0.0005, max_v=0.05, step=0.0005),
        _item("agc_gamma", "Gamma", "Kontrast", "float", d["agc_gamma"], min_v=0.4, max_v=2.0, step=0.05),
        _item("agc_headroom", "Rezerwa świateł", "Kontrast", "float", d["agc_headroom"], min_v=0.0, max_v=0.2, step=0.01),
        _item("agc_knee", "Kolano świateł", "Kontrast", "float", d["agc_knee"], min_v=0.5, max_v=1.0, step=0.01),
        _item("agc_bins", "Pojemniki histogramu", "Kontrast", "int", d["agc_bins"], min_v=64, max_v=1024, step=64),
        _item("low", "Percentyl dolny", "Kontrast", "float", d["low"], min_v=0.0, max_v=20.0, step=0.1),
        _item("high", "Percentyl górny", "Kontrast", "float", d["high"], min_v=80.0, max_v=100.0, step=0.1),
    ])


def default_params() -> dict:
    return dict(_normal_defaults())


def _options_to_params(opts: RenderOptions, sharpness: str = "") -> dict:
    params = default_params()
    for field in fields(RenderOptions):
        params[field.name] = getattr(opts, field.name)
    if sharpness:
        params["sharpness"] = sharpness
    return params


# Keys a sharpness preset owns. palette, scale, and NUC/units stay as the user set them.
_PRESET_EXCLUDE = {
    "palette",
    "scale",
    "units",
    "emissivity",
    "nuc_enabled",
    "auto_nuc",
    "nuc_interval",
    "nuc_min_interval",
    "auto_nuc_drift",
    "max_fps",
    "sharpness",
}


def preset_keys() -> tuple[str, ...]:
    """Parameter keys that belong to a named sharpness preset."""
    sample = _options_to_params(sharpness_options("normal", "ironbow", 4), "normal")
    return tuple(key for key in sample if key not in _PRESET_EXCLUDE)


def _preset_body(name: str) -> dict:
    params = _options_to_params(sharpness_options(name, "ironbow", 4), name)
    keys = ("sharpness",) + preset_keys()
    return {key: params[key] for key in keys if key in params}


def presets() -> dict[str, dict]:
    """Named sharpness presets. Each dict contains only that preset's own keys."""
    return {
        "soft": _preset_body("soft"),
        "normal": _preset_body("normal"),
        "sharp": _preset_body("sharp"),
    }


def palettes() -> dict[str, object]:
    """Return a copy of each built-in 256x3 uint8 RGB LUT."""
    from kitku_thermal.core.palettes import palette_lut

    return {name: palette_lut(name).copy() for name in PALETTE_NAMES}


SCHEMA_BY_KEY: dict[str, dict] = {}


def _schema_map() -> dict[str, dict]:
    global SCHEMA_BY_KEY
    if not SCHEMA_BY_KEY:
        SCHEMA_BY_KEY = {item["key"]: item for item in param_schema()}
    return SCHEMA_BY_KEY


def validate_params(updates: dict, current: dict | None = None) -> dict:
    """Return a cleaned partial update, or raise ValueError."""
    cleaned = {}
    known = _schema_map()
    for key, value in updates.items():
        if key not in known:
            raise ValueError(f"unknown parameter: {key!r}")
        spec = known[key]
        typ = spec["type"]
        if typ == "bool":
            cleaned[key] = bool(value)
        elif typ == "int":
            number = int(round(float(value)))
            if "min" in spec:
                number = max(int(spec["min"]), number)
            if "max" in spec:
                number = min(int(spec["max"]), number)
            cleaned[key] = number
        elif typ == "float":
            number = float(value)
            if "min" in spec:
                number = max(float(spec["min"]), number)
            if "max" in spec:
                number = min(float(spec["max"]), number)
            cleaned[key] = number
        elif typ == "enum":
            text = str(value)
            options = list(spec.get("options") or [])
            if text not in options:
                raise ValueError(f"invalid value {text!r} for {key}; expected one of {options}")
            cleaned[key] = text
        else:
            cleaned[key] = value
    return cleaned


def params_to_options(params: dict) -> RenderOptions:
    allowed = {field.name for field in fields(RenderOptions)}
    return RenderOptions(**{key: params[key] for key in allowed if key in params})
