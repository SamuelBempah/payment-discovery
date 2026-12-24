import json
import os

from .paths import data_dir

DEFAULTS = {"max_pages": 40, "read_depth": "standard", "scroll_pages": True, "expand_sections": True, "dismiss_banners": True, "mobile_view": False, "page_delay": 0.4, "skip_words": "", "extra_paths": "", "use_browser": True, "auto_update": True, "full_profile": True, "crawl_pages": 120, "crawl_minutes": 7, "deep_trace": True, "crawl_workers": 8, "remote_mode": "always", "remote_visible": False, "remote_device": "", "remote_name": ""}


def _file():
    return os.path.join(data_dir(), "settings.json")


def _clean(values):
    cleaned = dict(DEFAULTS)
    try:
        cleaned["max_pages"] = max(3, min(40, int(values.get("max_pages", DEFAULTS["max_pages"]))))
    except (TypeError, ValueError):
        pass
    cleaned["read_depth"] = values.get("read_depth") if values.get("read_depth") in ("quick", "standard", "thorough") else DEFAULTS["read_depth"]
    for key in ("scroll_pages", "expand_sections", "dismiss_banners", "mobile_view"):
        cleaned[key] = bool(values.get(key, DEFAULTS[key]))
    try:
        cleaned["page_delay"] = max(0.0, min(3.0, float(values.get("page_delay", DEFAULTS["page_delay"]))))
    except (TypeError, ValueError):
        pass
    for key in ("skip_words", "extra_paths"):
        cleaned[key] = "\n".join(line.strip()[:80] for line in str(values.get(key) or "").splitlines() if line.strip())[:1500]
    cleaned["use_browser"] = bool(values.get("use_browser", DEFAULTS["use_browser"]))
    cleaned["auto_update"] = bool(values.get("auto_update", DEFAULTS["auto_update"]))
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
    cleaned["remote_visible"] = bool(values.get("remote_visible", DEFAULTS["remote_visible"]))
    cleaned["remote_device"] = str(values.get("remote_device") or "")[:80]
    cleaned["remote_name"] = str(values.get("remote_name") or "")[:80]
    cleaned["deep_trace"] = bool(values.get("deep_trace", DEFAULTS["deep_trace"]))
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
