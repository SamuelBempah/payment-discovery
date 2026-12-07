"""Remember where the window was and whether it was maximized."""
import json
import os

from .paths import data_dir

MIN_W, MIN_H = 980, 640


def _file():
    return os.path.join(data_dir(), "window.json")


def load():
    """Return {"maximized": bool, "x","y","width","height"} or None on a first run."""
    try:
        with open(_file(), encoding="utf-8") as handle:
            raw = json.load(handle)
        state = {"maximized": bool(raw.get("maximized", False))}
        for key in ("x", "y", "width", "height"):
            state[key] = int(raw[key])
        if state["width"] < MIN_W or state["height"] < MIN_H:
            return None
        return state
    except Exception:
        return None


def on_screen(state, screens):
    """True if the saved rectangle still overlaps a connected monitor (a monitor may have been unplugged)."""
    if not screens:
        return True
    for s in screens:
        left, top = state["x"], state["y"]
        right, bottom = left + state["width"], top + state["height"]
        overlap_w = min(right, s.x + s.width) - max(left, s.x)
        overlap_h = min(bottom, s.y + s.height) - max(top, s.y)
        if overlap_w >= 200 and overlap_h >= 120:
            return True
    return False


def save(state):
    try:
        os.makedirs(data_dir(), exist_ok=True)
        with open(_file(), "w", encoding="utf-8") as handle:
            json.dump(state, handle)
    except Exception:
        pass
