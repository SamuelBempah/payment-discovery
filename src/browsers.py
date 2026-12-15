"""Which browser TillScout drives, and how it reaches the internet.

The officer picks an installed browser (Edge, Chrome, Brave, Opera, Vivaldi, or any Chromium-based one by file).
A VPN that runs on the computer works for every browser and for TillScout's own downloads without any setting.
A VPN that lives inside one browser (an extension, a browser's built-in VPN) needs that browser's window and profile,
so "show the browser" switches TillScout to a profile of its own for that browser, where the VPN is set up once.
An optional proxy address is applied to the browser and to TillScout's own page downloads."""
import os
import subprocess
import threading
from contextlib import contextmanager

from .paths import data_dir

CHOICES = {
    "edge": ("Microsoft Edge", "msedge", [r"%ProgramFiles(x86)%\Microsoft\Edge\Application\msedge.exe",
                                          r"%ProgramFiles%\Microsoft\Edge\Application\msedge.exe"]),
    "chrome": ("Google Chrome", "chrome", [r"%ProgramFiles%\Google\Chrome\Application\chrome.exe",
                                           r"%ProgramFiles(x86)%\Google\Chrome\Application\chrome.exe",
                                           r"%LocalAppData%\Google\Chrome\Application\chrome.exe"]),
    "brave": ("Brave", None, [r"%ProgramFiles%\BraveSoftware\Brave-Browser\Application\brave.exe",
                              r"%ProgramFiles(x86)%\BraveSoftware\Brave-Browser\Application\brave.exe",
                              r"%LocalAppData%\BraveSoftware\Brave-Browser\Application\brave.exe"]),
    "opera": ("Opera", None, [r"%LocalAppData%\Programs\Opera\opera.exe", r"%ProgramFiles%\Opera\opera.exe",
                              r"%LocalAppData%\Programs\Opera GX\opera.exe"]),
    "vivaldi": ("Vivaldi", None, [r"%LocalAppData%\Vivaldi\Application\vivaldi.exe", r"%ProgramFiles%\Vivaldi\Application\vivaldi.exe"]),
}

_config = {"browser": "auto", "path": "", "proxy": "", "visible": False}
_profile_lock = threading.Lock()  # a browser profile can only be open once at a time


def configure(settings):
    _config.update(browser=settings.get("browser", "auto") or "auto", path=settings.get("browser_path", "") or "",
                   proxy=(settings.get("proxy", "") or "").strip(), visible=bool(settings.get("browser_visible", False)))


def installed():
    """Browsers found on this PC: [{id, name, path}]."""
    found = []
    for key, (name, _channel, paths) in CHOICES.items():
        for template in paths:
            path = os.path.expandvars(template)
            if os.path.isfile(path):
                found.append({"id": key, "name": name, "path": path})
                break
    return found


def chosen():
    """(id, display name, executable path or '') for the current choice. 'auto' resolves to Edge or Chrome."""
    if _config["browser"] == "custom" and _config["path"]:
        return "custom", os.path.basename(_config["path"]), _config["path"]
    have = {b["id"]: b for b in installed()}
    key = _config["browser"]
    if key in have:
        return key, have[key]["name"], have[key]["path"]
    for fallback in ("edge", "chrome"):
        if fallback in have:
            return fallback, have[fallback]["name"], have[fallback]["path"]
    return "", "Playwright's own browser", ""


def http_proxy():
    return _config["proxy"] or None


def _proxy_option():
    return {"server": _config["proxy"]} if _config["proxy"] else None


def launch_kwargs(headless=True):
    """Keyword arguments for chromium.launch / launch_persistent_context for the chosen browser."""
    options = {"headless": headless}
    proxy = _proxy_option()
    if proxy:
        options["proxy"] = proxy
    key, _name, path = chosen()
    if path:
        options["executable_path"] = path
    return options


def profile_dir(name="browse"):
    key = chosen()[0] or "playwright"
    path = os.path.join(data_dir(), f"browser-profile-{key}-{name}")
    os.makedirs(path, exist_ok=True)
    return path


def _launch(playwright, headless):
    last = None
    attempts = [launch_kwargs(headless)]
    if not chosen()[2]:  # nothing installed that we know of: let Playwright try its channels, then its own build
        base = {k: v for k, v in launch_kwargs(headless).items() if k != "executable_path"}
        attempts = [{**base, "channel": "msedge"}, {**base, "channel": "chrome"}, base]
    for options in attempts:
        try:
            return playwright.chromium.launch(**options)
        except Exception as error:
            last = error
    raise last


@contextmanager
def session(playwright, viewport=None):
    """A browser context for the chosen browser. Hidden and clean by default; with 'show the browser' on it is the
    visible TillScout profile of that browser (where a browser VPN extension was set up), one use at a time."""
    viewport = viewport or {"width": 1280, "height": 900}
    if _config["visible"]:
        with _profile_lock:
            context = playwright.chromium.launch_persistent_context(profile_dir(), viewport=viewport, **launch_kwargs(headless=False))
            try:
                yield context
            finally:
                context.close()
        return
    browser = _launch(playwright, True)
    context = browser.new_context(viewport=viewport)
    try:
        yield context
    finally:
        browser.close()


def open_for_setup():
    """Open the chosen browser, visibly, on TillScout's own profile so the officer can sign in to a VPN or install
    its extension once. TillScout does not control this window."""
    key, name, path = chosen()
    if not path:
        return {"ok": False, "error": "No installed browser was found. Choose one in Settings."}
    command = [path, f"--user-data-dir={profile_dir()}", "--no-first-run", "--no-default-browser-check"]
    if _config["proxy"]:
        command.append(f"--proxy-server={_config['proxy']}")
    try:
        subprocess.Popen(command + ["https://www.google.com/"])
    except OSError as error:
        return {"ok": False, "error": str(error)[:160]}
    return {"ok": True, "name": name}


def test_connection():
    """Open the chosen browser (as configured) on a plain page and report what it reaches."""
    from playwright.sync_api import sync_playwright
    key, name, _path = chosen()
    out = {"browser": name, "ok": False, "ip": "", "error": "", "tiktok": ""}
    try:
        with sync_playwright() as playwright:
            with session(playwright) as context:
                page = context.new_page()
                page.goto("https://api.ipify.org/", timeout=30000, wait_until="domcontentloaded")
                out["ip"] = (page.inner_text("body") or "").strip()[:45]
                out["ok"] = True
                try:
                    response = page.goto("https://www.tiktok.com/", timeout=30000, wait_until="domcontentloaded")
                    out["tiktok"] = "reachable" if response and response.status < 500 else "not reachable"
                except Exception as error:
                    out["tiktok"] = "not reachable (" + str(error).splitlines()[0][:60] + ")"
    except Exception as error:
        out["error"] = str(error).splitlines()[0][:200]
    return out
