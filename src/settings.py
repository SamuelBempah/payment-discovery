import json
import os

from .paths import data_dir

DEFAULTS = {"max_pages": 20, "use_browser": True, "auto_update": True, "ai_review": True, "ai_minutes": 8, "ai_images": True,
            "browser": "auto", "browser_path": "", "proxy": "", "browser_visible": False}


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
    browser = str(values.get("browser", "auto"))
    cleaned["browser"] = browser if browser in ("auto", "edge", "chrome", "brave", "opera", "vivaldi", "custom") else "auto"
    cleaned["browser_path"] = str(values.get("browser_path", ""))[:400]
    proxy = str(values.get("proxy", "")).strip()[:200]
    cleaned["proxy"] = proxy if proxy.lower().startswith(("http://", "https://", "socks5://", "socks4://")) else ""
    cleaned["browser_visible"] = bool(values.get("browser_visible", False))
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
