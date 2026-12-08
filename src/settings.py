import json
import os

from .paths import data_dir

DEFAULTS = {"max_pages": 8, "use_browser": True, "auto_update": True, "ai_review": True}


def _file():
    return os.path.join(data_dir(), "settings.json")


def _clean(values):
    cleaned = dict(DEFAULTS)
    try:
        cleaned["max_pages"] = max(3, min(12, int(values.get("max_pages", DEFAULTS["max_pages"]))))
    except (TypeError, ValueError):
        pass
    cleaned["use_browser"] = bool(values.get("use_browser", DEFAULTS["use_browser"]))
    cleaned["auto_update"] = bool(values.get("auto_update", DEFAULTS["auto_update"]))
    cleaned["ai_review"] = bool(values.get("ai_review", DEFAULTS["ai_review"]))
    return cleaned


def load_settings():
    try:
        with open(_file(), encoding="utf-8") as handle:
            return _clean(json.load(handle))
    except Exception:
        return dict(DEFAULTS)


def save_settings(values):
    cleaned = _clean(values or {})
    with open(_file(), "w", encoding="utf-8") as handle:
        json.dump(cleaned, handle)
    return cleaned
