import queue
import threading
from urllib.parse import urlparse
from urllib.robotparser import RobotFileParser

import httpx
from bs4 import BeautifulSoup
from playwright.sync_api import sync_playwright

USER_AGENT = "GRA-Ecommerce-Unit-Payment-Discovery/1.0"

robots_cache = {}
# One shared connection pool: new connections for every page were a large part of the crawl's time.
_client = httpx.Client(headers={"User-Agent": USER_AGENT}, follow_redirects=True, timeout=15,
                       limits=httpx.Limits(max_connections=60, max_keepalive_connections=30))

# A registered computer (for example "SAM") that fetches pages when this network blocks them. See remote.py.
REMOTE = {"relay": None, "mode": "off", "net_fails": 0, "prefer": False, "lock": threading.Lock(), "via_remote": 0, "search": None}
BLOCK_STATUS = (401, 403, 407, 429, 451, 502, 503, 520, 521, 522, 523, 524, 525, 526)


def configure_remote(relay, mode, search=None):
    with REMOTE["lock"]:
        REMOTE.update(relay=relay if mode in ("auto", "always") else None, mode=mode if relay else "off", net_fails=0, prefer=False, via_remote=0,
                      search=search if relay else None)


def remote_first():
    """True when everything should go through the chosen computer first (mode 'always', or this network proved to block us)."""
    return bool(REMOTE["relay"]) and (REMOTE["mode"] == "always" or REMOTE["prefer"])


def note_network_failure():
    """Three network failures in a row: this network blocks us, so go through the chosen computer first from now on."""
    if REMOTE["relay"] and REMOTE["mode"] == "auto":
        with REMOTE["lock"]:
            REMOTE["net_fails"] += 1
            if REMOTE["net_fails"] >= 3:
                REMOTE["prefer"] = True


class _Reply:
    def __init__(self, text, status_code):
        self.text, self.status_code = text, status_code

    def json(self):
        from .remote import RemoteResponse
        return RemoteResponse(self.text).json()


def api_get(url, params=None, timeout=20, headers=None):
    """A GET for public look-ups (registries, archives, app stores, search indexes). Direct first, or through the chosen computer when
    this network blocks us. Returns an object with status_code, text and json(). Raises only when both routes fail."""
    from urllib.parse import urlencode
    full = url + (("&" if "?" in url else "?") + urlencode(params)) if params else url
    relay = REMOTE["relay"]

    def remote():
        text = relay.text(full)
        with REMOTE["lock"]:
            REMOTE["via_remote"] += 1
        return _Reply(text, 200)
    if relay and remote_first():
        try:
            return remote()
        except Exception:
            pass
    try:
        reply = _client.get(url, params=params, timeout=timeout, headers=headers)
        return reply
    except Exception:
        note_network_failure()
        if relay and REMOTE["mode"] in ("auto", "always"):
            return remote()
        raise


def remote_summary():
    relay = REMOTE["relay"]
    return {"mode": REMOTE["mode"], "name": getattr(relay, "name", "") if relay else "", "pages": REMOTE["via_remote"], "preferred": REMOTE["prefer"]}


def _status_of(page):
    error = page.get("error", "")
    return int(error.split("HTTP status ")[1][:3]) if "HTTP status " in error and error.split("HTTP status ")[1][:3].isdigit() else 0


def _network_failure(page):
    return not page.get("ok") and (page.get("error", "").startswith(("Request failed", "Timed out")))


def _blocked(page):
    return not page.get("ok") and (_network_failure(page) or _status_of(page) in BLOCK_STATUS)


def can_fetch(url):
    parts = urlparse(url)
    base = f"{parts.scheme}://{parts.netloc}"

    if base not in robots_cache:
        parser = RobotFileParser()
        try:
            response = _client.get(base + "/robots.txt", timeout=8)
            if response.status_code == 200:
                parser.parse(response.text.splitlines())
            else:
                parser.parse([])
        except Exception:
            parser.parse([])
        robots_cache[base] = parser

    return robots_cache[base].can_fetch(USER_AGENT, url)


def fetch_page(url, timeout=15):
    if not can_fetch(url):
        return {"ok": False, "url": url, "html": "", "error": "Blocked by robots.txt"}

    try:
        response = _client.get(url, timeout=timeout)
    except httpx.TimeoutException:
        return {"ok": False, "url": url, "html": "", "error": "Timed out"}
    except Exception as error:
        return {"ok": False, "url": url, "html": "", "error": f"Request failed: {error}"}

    if response.status_code != 200:
        return {
            "ok": False,
            "url": str(response.url),
            "html": "",
            "error": f"HTTP status {response.status_code}",
        }

    return {"ok": True, "url": str(response.url), "html": response.text, "error": ""}


def looks_empty(html):
    soup = BeautifulSoup(html, "lxml")
    return len(soup.get_text(strip=True)) < 300 or not soup.find("a", href=True)


def launch_browser(playwright):
    """Prefer the Edge or Chrome already on the PC; fall back to Playwright's own."""
    last_error = None
    for options in ({"channel": "msedge"}, {"channel": "chrome"}, {}):
        try:
            return playwright.chromium.launch(**options)
        except Exception as error:
            last_error = error
    raise last_error


def _render(browser, url, timeout):
    page = browser.new_page()
    seen = []
    try:
        page.on("request", lambda request: seen.append(request.url) if len(seen) < 600 else None)
    except Exception:
        pass
    try:
        response = page.goto(url, timeout=timeout * 1000, wait_until="load")
        try:  # single-page sites draw their content after the first load: let the network settle, then scroll once
            page.wait_for_load_state("networkidle", timeout=5000)
        except Exception:
            pass
        try:
            page.mouse.wheel(0, 4000)
        except Exception:
            pass
        page.wait_for_timeout(900)
        return {"status": response.status if response else 0, "html": page.content(), "url": page.url, "requests": seen}
    finally:
        try:
            page.close()
        except Exception:
            pass


class _Renderer:
    """One hidden browser kept open between pages (it used to be started again for every page), closed after 45 idle seconds."""

    def __init__(self):
        self.jobs = queue.Queue()
        self.lock = threading.Lock()
        self.thread = None

    def render(self, url, timeout):
        box = queue.Queue(1)
        with self.lock:
            if self.thread is None or not self.thread.is_alive():
                self.thread = threading.Thread(target=self._loop, daemon=True)
                self.thread.start()
            self.jobs.put((url, timeout, box))
        try:
            return box.get(timeout=timeout + 90)
        except queue.Empty:
            return {"error": "Browser did not answer in time"}

    def _loop(self):
        playwright = browser = None
        try:
            while True:
                try:
                    url, timeout, box = self.jobs.get(timeout=45)
                except queue.Empty:
                    with self.lock:
                        if self.jobs.empty():
                            self.thread = None
                            break
                    continue
                try:
                    if browser is None:
                        playwright = sync_playwright().start()
                        browser = launch_browser(playwright)
                    box.put(_render(browser, url, timeout))
                except Exception as error:
                    box.put({"error": str(error)[:160]})
                    try:
                        browser and browser.close()
                    except Exception:
                        pass
                    browser = None
        finally:
            for closer in (lambda: browser and browser.close(), lambda: playwright and playwright.stop()):
                try:
                    closer()
                except Exception:
                    pass


_renderer = _Renderer()


def fetch_with_browser(url, timeout=30):
    if not can_fetch(url):
        return {"ok": False, "url": url, "html": "", "error": "Blocked by robots.txt"}
    got = _renderer.render(url, timeout)
    if got.get("error"):
        return {"ok": False, "url": url, "html": "", "error": f"Browser failed: {got['error']}"}
    if got["status"] != 200:
        return {"ok": False, "url": got["url"], "html": "", "error": f"HTTP status {got['status']}"}
    return {"ok": True, "url": got["url"], "html": got["html"], "error": ""}


def requests_made(url, timeout=30):
    """Addresses the page contacts while it loads in a real browser (payment widgets, scripts and frames load from their own hosts).
    Empty when a remote computer is in use or the browser cannot start."""
    if REMOTE["relay"] or not can_fetch(url):
        return []
    try:
        return list(_renderer.render(url, timeout).get("requests") or [])
    except Exception:
        return []


def _via_remote(url):
    relay = REMOTE["relay"]
    got = relay.fetch(url)
    if got.get("ok"):
        with REMOTE["lock"]:
            REMOTE["via_remote"] += 1
    return got


def get_page(url, use_browser=True):
    relay, mode = REMOTE["relay"], REMOTE["mode"]
    if relay and remote_first() and can_fetch(url):
        got = _via_remote(url)
        if got.get("ok"):
            return got
    page = fetch_page(url)
    if page["error"] == "Blocked by robots.txt":
        return page
    if page["ok"] and not looks_empty(page["html"]):
        if REMOTE["net_fails"]:
            REMOTE["net_fails"] = 0
        return page
    if relay and mode == "auto" and _blocked(page):
        if _network_failure(page):
            note_network_failure()
        got = _via_remote(url)
        if got.get("ok"):
            return got
        page["error"] += " | " + got.get("error", "")
        return page
    if not use_browser:
        return page
    # the local browser is only worth starting when the page loaded but is empty (drawn by JavaScript), or the site answered with a bot check
    if not (page["ok"] or _status_of(page) in (401, 403, 429, 503)):
        return page

    browser_page = fetch_with_browser(url)
    if browser_page["ok"]:
        return browser_page

    if page["ok"]:
        return page
    page["error"] += f" | browser mode: {browser_page['error']}"
    return page
