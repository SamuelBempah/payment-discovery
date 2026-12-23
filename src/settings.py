import json
import os
import re

from .paths import data_dir

DEFAULTS = {"max_pages": 20, "use_browser": True, "auto_update": True, "ai_review": True, "ai_minutes": 8, "ai_images": True, "full_profile": True, "crawl_pages": 120, "crawl_minutes": 7, "deep_trace": True, "crawl_workers": 8, "remote_mode": "always", "remote_device": "", "remote_name": "", "ai_provider": "auto", "gemini_model": "", "gemini_fast_model": ""}


def _file():
    return os.path.join(data_dir(), "settings.json")


def _clean(values):
    cleaned = dict(DEFAULTS)
    try:
        cleaned["max_pages"] = max(3, min(40, int(values.get("max_pages", DEFAULTS["max_pages"]))))
    except (TypeError, ValueError):
        pass
    cleaned["use_browser"] = bool(values.get("use_browser", DEFAULTS["use_browser"]))
    cleaned["auto_update"] = bool(values.get("auto_update", DEFAULTS["auto_update"]))
    try:
        cleaned["ai_minutes"] = max(1, min(20, int(values.get("ai_minutes", DEFAULTS["ai_minutes"]))))
    except (TypeError, ValueError):
        pass
    cleaned["ai_review"] = bool(values.get("ai_review", DEFAULTS["ai_review"]))
    for key, low, high in (("crawl_pages", 20, 500), ("crawl_minutes", 1, 30)):
        try:
            cleaned[key] = max(low, min(high, int(values.get(key, DEFAULTS[key]))))
        except (TypeError, ValueError):
            pass
    cleaned["full_profile"] = bool(values.get("full_profile", DEFAULTS["full_profile"]))
    try:
        cleaned["crawl_workers"] = max(1, min(16, int(values.get("crawl_workers", DEFAULTS["crawl_workers"]))))
    except (TypeError, ValueError):
        pass
    cleaned["remote_mode"] = ("always" if values.get("remote_mode") == "auto" else values.get("remote_mode")) if values.get("remote_mode") in ("off", "auto", "always") else DEFAULTS["remote_mode"]
    cleaned["remote_device"] = str(values.get("remote_device") or "")[:80]
    cleaned["remote_name"] = str(values.get("remote_name") or "")[:80]
    cleaned["ai_provider"] = values.get("ai_provider") if values.get("ai_provider") in ("auto", "gemini", "cogni") else "auto"
    for key in ("gemini_model", "gemini_fast_model"):
        cleaned[key] = re.sub(r"[^A-Za-z0-9._\-]", "", str(values.get(key) or ""))[:60]
    cleaned["deep_trace"] = bool(values.get("deep_trace", DEFAULTS["deep_trace"]))
    cleaned["ai_images"] = bool(values.get("ai_images", DEFAULTS["ai_images"]))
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
