import os
import sys

APP_NAME = "TillScout"


def resource_path(relative):
    """Find a bundled file, both when run from source and inside the exe."""
    base = getattr(sys, "_MEIPASS", None)
    if not base:
        base = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base, relative)


def data_dir():
    """Folder for history, settings and the user's own keyword list."""
    override = os.environ.get("TILLSCOUT_HOME")
    if override:
        path = override
    else:
        root = os.environ.get("APPDATA") or os.path.join(os.path.expanduser("~"), ".config")
        path = os.path.join(root, APP_NAME)
    os.makedirs(path, exist_ok=True)
    return path
