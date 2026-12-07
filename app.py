"""TillScout desktop app: a local web UI in a native window (PyWebView + Edge WebView2)."""
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import webbrowser

if sys.stdout is None:
    sys.stdout = open(os.devnull, "w")
if sys.stderr is None:
    sys.stderr = open(os.devnull, "w")

from src import engine, export, storage
from src.extract import load_keywords
from src.paths import data_dir, resource_path
from src.settings import load_settings, save_settings

VERSION = "1.0.1"


def _safe_name(text):
    return re.sub(r"[^A-Za-z0-9._-]+", "-", text).strip("-")[:60] or "report"


class Api:
    """Everything the page can call. Names starting with _ stay private."""

    def __init__(self):
        self._window = None
        self._stop = threading.Event()
        self._worker = None

    # ---- helpers -------------------------------------------------------
    def _push(self, handler, payload):
        if self._window is not None:
            self._window.evaluate_js(f"window.TS && window.TS.{handler}({json.dumps(payload)})")

    # ---- info and settings --------------------------------------------
    def app_info(self):
        return {"version": VERSION, "data_dir": data_dir()}

    def get_settings(self):
        return load_settings()

    def update_settings(self, values):
        return save_settings(values)

    # ---- investigation --------------------------------------------------
    def search_candidates(self, name):
        name = (name or "").strip()
        if not name:
            return []
        try:
            return engine.find_candidates(name, limit=5)
        except Exception:
            return []

    def start(self, name, url):
        name = (name or "").strip()
        url = (url or "").strip()
        if not name or not url.lower().startswith(("http://", "https://")):
            return {"ok": False, "error": "A company name and a full website address are needed."}
        if self._worker is not None and self._worker.is_alive():
            return {"ok": False, "error": "An investigation is already running."}
        self._stop.clear()
        self._worker = threading.Thread(target=self._run, args=(name, url), daemon=True)
        self._worker.start()
        return {"ok": True}

    def _run(self, name, url):
        settings = load_settings()
        try:
            result = engine.investigate(
                name, url,
                progress=lambda event: self._push("onProgress", event),
                should_stop=self._stop.is_set,
                max_pages=settings["max_pages"],
                use_browser=settings["use_browser"],
            )
            result["id"] = storage.save_run(result)
            self._push("onDone", result)
        except engine.Stopped:
            self._push("onStopped", {})
        except Exception as error:
            self._push("onError", {"message": str(error)[:300]})

    def stop(self):
        self._stop.set()
        return {"ok": True}

    # ---- history and export --------------------------------------------
    def history(self):
        return storage.list_runs()

    def get_run(self, run_id):
        return storage.get_run(int(run_id))

    def delete_run(self, run_id):
        storage.delete_run(int(run_id))
        return {"ok": True}

    def export_run(self, run_id, fmt):
        result = storage.get_run(int(run_id))
        if not result:
            return {"ok": False, "error": "Report not found."}
        fmt = "xlsx" if fmt == "xlsx" else "csv"

        import webview
        dialog = getattr(getattr(webview, "FileDialog", None), "SAVE", None)
        if dialog is None:
            dialog = webview.SAVE_DIALOG
        chosen = self._window.create_file_dialog(
            dialog, save_filename=f"{_safe_name(result['company'])}-payment-methods.{fmt}")
        if not chosen:
            return {"ok": False, "cancelled": True}

        path = chosen if isinstance(chosen, str) else chosen[0]
        if not path.lower().endswith("." + fmt):
            path += "." + fmt
        (export.export_xlsx if fmt == "xlsx" else export.export_csv)(result, path)
        return {"ok": True, "path": path}

    # ---- small conveniences ---------------------------------------------
    def open_link(self, url):
        if isinstance(url, str) and url.lower().startswith(("http://", "https://")):
            webbrowser.open(url)
        return {"ok": True}

    def _open_path(self, path):
        if sys.platform.startswith("win"):
            os.startfile(path)
        elif sys.platform == "darwin":
            subprocess.Popen(["open", path])
        else:
            subprocess.Popen(["xdg-open", path])

    def open_keywords(self):
        user_file = os.path.join(data_dir(), "keywords.yaml")
        if not os.path.exists(user_file):
            with open(resource_path("config/keywords.yaml"), encoding="utf-8") as source:
                text = source.read()
            with open(user_file, "w", encoding="utf-8") as target:
                target.write(text)
        self._open_path(user_file)
        return {"ok": True}

    def open_data_folder(self):
        self._open_path(data_dir())
        return {"ok": True}


def selftest(report_path):
    """Used by the build to prove the packaged exe has everything it needs."""
    lines, ok = [], True

    def check(name, action):
        nonlocal ok
        try:
            action()
            lines.append(f"PASS {name}")
        except Exception as error:
            ok = False
            lines.append(f"FAIL {name}: {error!r}")

    def ui_files():
        for name in ("index.html", "style.css", "app.js"):
            assert os.path.exists(resource_path(f"ui/{name}")), name

    def keywords():
        assert "Cards" in load_keywords()

    def history():
        os.environ["TILLSCOUT_HOME"] = tempfile.mkdtemp()
        sample = {"company": "Test", "website": "https://t.example", "status": "ok",
                  "channel": "Online", "methods": [], "created": "2026-01-01T00:00:00+00:00"}
        run_id = storage.save_run(sample)
        assert storage.get_run(run_id)["company"] == "Test"

    def window_toolkit():
        import webview  # noqa: F401

    def browser_driver():
        from playwright.sync_api import sync_playwright  # noqa: F401

    def search_library():
        from ddgs import DDGS  # noqa: F401

    def domain_parsing():
        import tldextract
        assert tldextract.extract("https://shop.example.com/x").top_domain_under_public_suffix == "example.com"

    def web_client():
        import httpx  # noqa: F401
        from src import fetcher  # noqa: F401

    def extraction():
        from src.extract import find_payment_terms
        found = find_payment_terms("<p>We accept Visa and Apple Pay.</p>", "https://t.example", load_keywords())
        assert {f["term"] for f in found} >= {"Visa", "Apple Pay"}

    check("ui files bundled", ui_files)
    check("keyword list bundled", keywords)
    check("history database", history)
    check("window toolkit", window_toolkit)
    check("browser driver", browser_driver)
    check("search library", search_library)
    check("domain parsing", domain_parsing)
    check("web client and fetcher", web_client)
    check("payment term extraction", extraction)

    with open(report_path, "w", encoding="utf-8") as handle:
        handle.write("\n".join(lines) + ("\nALL OK\n" if ok else "\nFAILED\n"))
    return 0 if ok else 1


def main():
    if "--selftest" in sys.argv:
        target = sys.argv[sys.argv.index("--selftest") + 1]
        sys.exit(selftest(target))

    import webview

    api = Api()
    window = webview.create_window(
        "TillScout",
        url=resource_path("ui/index.html"),
        js_api=api,
        width=1240,
        height=820,
        min_size=(980, 640),
        background_color="#090E13",
    )
    api._window = window
    webview.start(debug="--debug" in sys.argv)


if __name__ == "__main__":
    main()
