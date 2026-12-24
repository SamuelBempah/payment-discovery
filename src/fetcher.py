import queue
import re
import time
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


_host_state = {}
_host_lock = threading.Lock()
RETRY_STATUS = (429, 500, 502, 503, 504)


def _pace(host):
    """Per-site politeness: a site that has been slow or has pushed back gets more room between requests."""
    import time
    with _host_lock:
        state = _host_state.setdefault(host, {"delay": 0.0, "last": 0.0})
        wait = state["last"] + state["delay"] - time.time()
        state["last"] = max(time.time(), state["last"] + state["delay"]) if wait > 0 else time.time()
    if wait > 0:
        time.sleep(min(wait, 10))


def _note_host(host, slowed):
    with _host_lock:
        state = _host_state.setdefault(host, {"delay": 0.0, "last": 0.0})
        state["delay"] = min(6.0, max(0.5, state["delay"] * 2)) if slowed else max(0.0, state["delay"] * 0.7)


def _retry_after(response):
    try:
        return min(20.0, float(response.headers.get("retry-after", "")))
    except (TypeError, ValueError):
        return 0.0


def fetch_page(url, timeout=15, tries=3):
    """Fetch one page politely: robots.txt respected, and a few retries (growing waits, Retry-After honoured) for timeouts,
    dropped connections and 'busy' replies. It never changes its identity or works around a refusal (401/403/451)."""
    import time
    if not can_fetch(url):
        return {"ok": False, "url": url, "html": "", "error": "Blocked by robots.txt"}

    host = urlparse(url).netloc
    response, error = None, ""
    for attempt in range(tries):
        _pace(host)
        try:
            response = _client.get(url, timeout=timeout)
        except httpx.TimeoutException:
            response, error = None, "Timed out"
        except Exception as problem:
            response, error = None, f"Request failed: {problem}"
        if response is not None:
            error = ""
            if response.status_code not in RETRY_STATUS:
                _note_host(host, False)
                break
        _note_host(host, True)
        if attempt < tries - 1:
            time.sleep(max(_retry_after(response) if response is not None else 0, 1.2 * (attempt + 1)))
    if response is None:
        return {"ok": False, "url": url, "html": "", "error": error}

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


RENDER = {"scroll": True, "expand": True, "consent": True, "frames": True, "mobile": False}


def set_render_options(**values):
    RENDER.update({k: bool(v) for k, v in values.items() if k in RENDER})


EXPAND_JS = """() => {
  const want = /pay|faq|deliver|shipping|method|how to|more|terms|polic|checkout|mobile money|momo|card|billing|price|plan|refund|return|accept/i;
  const nodes = [...document.querySelectorAll('[aria-expanded="false"], summary, .accordion-header, .accordion-button, .accordion-title, .faq-question, [data-toggle="collapse"], [data-bs-toggle="collapse"], [role="tab"], .tab, .tabs li, button')];
  let done = 0;
  for (const node of nodes) {
    if (done >= 30) break;
    const text = (node.innerText || node.textContent || '').trim();
    if (!text || text.length > 90 || !want.test(text)) continue;
    if (/^(buy|add to|checkout|pay now|sign|log ?in|submit|place order|subscribe|delete|remove|download)/i.test(text)) continue;
    try { node.click(); done++; } catch (e) {}
  }
  document.querySelectorAll('details').forEach(d => { d.open = true; });
  return done;
}"""
CONSENT_JS = """() => {
  const boxes = document.querySelectorAll('[id*="cookie" i],[class*="cookie" i],[id*="consent" i],[class*="consent" i],[class*="gdpr" i],[id*="onetrust" i]');
  for (const box of boxes) {
    for (const b of box.querySelectorAll('button, a, [role="button"]')) {
      const t = (b.innerText || '').trim();
      if (/^(accept|agree|allow all|got it|ok|okay|i agree|accept all)/i.test(t)) { try { b.click(); return 1; } catch (e) {} }
    }
  }
  return 0;
}"""
SHADOW_JS = """() => {
  const out = [];
  for (const el of document.querySelectorAll('*')) {
    if (el.shadowRoot && out.length < 40) out.push(el.shadowRoot.innerHTML.slice(0, 60000));
  }
  return out;
}"""


def _scroll_through(page):
    """Scroll to the bottom in steps until the page stops growing (lazy-loaded products, 'load more' lists, infinite scroll)."""
    last = 0
    for _ in range(14):
        try:
            height = page.evaluate("document.documentElement.scrollHeight")
            page.evaluate("window.scrollTo(0, document.documentElement.scrollHeight)")
        except Exception:
            return
        page.wait_for_timeout(450)
        if height == last:
            break
        last = height
    try:
        page.evaluate("window.scrollTo(0, 0)")
    except Exception:
        pass


HEAVY = ("image", "media", "font")
NOISE = re.compile(r"google-analytics|googletagmanager|doubleclick|facebook\.net|connect\.facebook|hotjar|clarity\.ms|segment\.(?:io|com)|mixpanel|fullstory|"
                   r"intercom|crisp\.chat|tawk\.to|adservice|googlesyndication|criteo|taboola|outbrain|sentry\.io|newrelic|bat\.bing|tiktok\.com/i18n|snap(?:chat)?\.com/(?:p|tr)", re.I)
STABLE_JS = "() => document.body ? document.body.innerText.length + '/' + document.getElementsByTagName('*').length : '0'"


def _route(route):
    """Pictures, fonts, video and tracking scripts add nothing the reader needs and are most of a page's load time."""
    request = route.request
    try:
        if request.resource_type in HEAVY or NOISE.search(request.url):
            return route.abort()
        return route.continue_()
    except Exception:
        pass


def _settle(page, limit_ms=4500):
    """Wait until the page stops changing (text length and element count steady for ~400 ms), instead of fixed pauses."""
    waited, last, steady = 0, None, 0
    while waited < limit_ms:
        try:
            now = page.evaluate(STABLE_JS)
        except Exception:
            return
        steady = steady + 1 if now == last else 0
        if steady >= 2:
            return
        last = now
        page.wait_for_timeout(200)
        waited += 200


def _render(browser, url, timeout):
    context = None
    if RENDER["mobile"]:
        try:
            context = browser.new_context(viewport={"width": 390, "height": 844}, device_scale_factor=2, is_mobile=True,
                                          user_agent="Mozilla/5.0 (Linux; Android 13; Pixel 7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Mobile Safari/537.36")
        except Exception:
            context = None
    page = (context or browser).new_page()
    seen, data_calls = [], []
    try:
        page.route("**/*", _route)
        def keep_response(response):
            try:
                if len(data_calls) < 8 and response.request.resource_type in ("xhr", "fetch") and "json" in (response.headers.get("content-type") or ""):
                    body = response.text()
                    if 40 < len(body) < 200000:
                        data_calls.append((response.url, body))
            except Exception:
                pass
        page.on("response", keep_response)
    except Exception:
        pass
    try:
        page.on("request", lambda request: seen.append(request.url) if len(seen) < 600 else None)
    except Exception:
        pass
    try:
        try:
            response = page.goto(url, timeout=timeout * 1000, wait_until="domcontentloaded")
        except Exception as problem:  # a slow site: keep whatever has been drawn so far rather than lose the page
            response = None
            if "Timeout" not in str(problem) or not page.url or page.url == "about:blank":
                raise
        try:  # single-page sites draw their content after the first load: wait for it to settle
            page.wait_for_load_state("load", timeout=4000)
        except Exception:
            pass
        _settle(page)
        if RENDER["consent"]:
            try:
                page.evaluate(CONSENT_JS)
            except Exception:
                pass
        if RENDER["scroll"]:
            _scroll_through(page)
        else:
            try:
                page.mouse.wheel(0, 4000)
            except Exception:
                pass
        if RENDER["expand"]:
            try:
                if page.evaluate(EXPAND_JS):
                    page.wait_for_timeout(500)
            except Exception:
                pass
        _settle(page, 1500)
        html = page.content()
        extras = []
        for call_url, body in data_calls:  # the data the page loaded for itself (product lists, prices, settings)
            extras.append(f'<script type="application/json" data-xhr="{call_url[:200].replace(chr(34), "")}">{body.replace("</", "<\\/")}</script>')
        try:
            for shadow in page.evaluate(SHADOW_JS) or []:
                extras.append(f'<div data-shadow-root="1">{shadow}</div>')
        except Exception:
            pass
        if RENDER["frames"]:
            for frame in page.frames[1:6]:
                try:
                    inner = frame.evaluate("document.body ? document.body.innerHTML.slice(0, 150000) : ''")
                    if inner and len(inner) > 80:
                        extras.append(f'<div data-frame-url="{frame.url[:200]}">{inner}</div>')
                except Exception:
                    continue
        if extras:
            html = html.replace("</body>", "".join(extras) + "</body>") if "</body>" in html else html + "".join(extras)
        return {"status": response.status if response else 200, "html": html, "url": page.url, "requests": seen}
    finally:
        try:
            page.close()
            if context:
                context.close()
        except Exception:
            pass


def page_picture(url, timeout=30, max_height=7000):
    """A picture of the whole page (for reading text that is drawn rather than typed). None when no browser is available."""
    if REMOTE["relay"] or not can_fetch(url):
        return None
    got = _renderer.submit((url, timeout, queue.Queue(1), "shot", max_height), timeout + 90)
    return got.get("png")


ADD_JS = """() => {
  const bad = /place order|pay now|complete (order|purchase)|confirm (order|payment)|submit|sign ?up|subscribe|newsletter|log ?in|register/i;
  const good = /add to (cart|bag|basket|trolley)|buy now|add item|order now|add$/i;
  const nodes = [...document.querySelectorAll('button, a, input[type=submit], input[type=button], [role=button]')];
  const pick = nodes.find(n => { const t = (n.innerText || n.value || n.getAttribute('aria-label') || '').trim(); return t && t.length < 40 && good.test(t) && !bad.test(t) && n.offsetParent !== null; });
  if (!pick) return false; pick.click(); return true;
}"""
PAY_JS = """() => [...document.querySelectorAll('input[type=radio], input[type=checkbox]')].filter(i => /pay|gateway|method/i.test(i.name + i.id)).map(i => {
  const l = (i.labels && i.labels[0]) ? i.labels[0].innerText : (i.parentElement ? i.parentElement.innerText : ''); return l.trim().slice(0, 200); }).filter(Boolean)"""
WALK_PATHS = ("/cart", "/basket", "/checkout", "/cart/", "/checkout/")


def _walk(browser, url, timeout):
    """Act like a shopper up to the payment step: add one item to the basket, then read the cart and checkout pages.
    It never fills in a detail, never presses pay or place order, and the basket is discarded with the browser page."""
    from urllib.parse import urljoin
    context = browser.new_context()
    page = context.new_page()
    page.route("**/*", _route)
    out = {"pages": [], "added": False, "options": []}
    try:
        page.goto(url, timeout=timeout * 1000, wait_until="domcontentloaded")
        _settle(page, 3000)
        out["added"] = bool(page.evaluate(ADD_JS))
        if not out["added"]:  # a shop front: open the first product and try there
            link = page.evaluate("() => { const a = [...document.querySelectorAll('a[href*=\"/product\"], a[href*=\"/products/\"], li.product a')][0]; return a ? a.href : ''; }")
            if link:
                try:
                    page.goto(link, timeout=timeout * 1000, wait_until="domcontentloaded")
                    _settle(page, 3000)
                    out["added"] = bool(page.evaluate(ADD_JS))
                except Exception:
                    pass
        page.wait_for_timeout(800)
        for path in WALK_PATHS:
            try:
                page.goto(urljoin(url, path), timeout=timeout * 1000, wait_until="domcontentloaded")
            except Exception:
                continue
            _settle(page, 3000)
            html = page.content()
            for frame in page.frames[1:4]:
                try:
                    html += f'<div data-frame-url="{frame.url[:150]}">' + frame.evaluate("document.body ? document.body.innerHTML.slice(0, 80000) : ''") + "</div>"
                except Exception:
                    continue
            try:
                out["options"] += page.evaluate(PAY_JS)
            except Exception:
                pass
            out["pages"].append({"url": page.url, "html": html})
        out["options"] = list(dict.fromkeys(out["options"]))
        try:  # a picture of the last page read (the checkout when there is one), kept as evidence
            out["png"] = page.screenshot(type="png", full_page=False)
        except Exception:
            out["png"] = None
        return out
    finally:
        try:
            page.close()
            context.close()
        except Exception:
            pass


def checkout_walk(url, timeout=25):
    """Pages a shopper sees on the way to paying (cart, checkout) plus the payment options listed there. Empty when no browser or a remote computer is in use."""
    if REMOTE["relay"] or not can_fetch(url):
        return {"pages": [], "added": False, "options": []}
    got = _renderer.submit((url, timeout, queue.Queue(1), "walk"), timeout * 4 + 60)
    return got if "pages" in got else {"pages": [], "added": False, "options": [], "error": got.get("error", "")}


def _shoot(browser, url, timeout, max_height):
    page = browser.new_page(viewport={"width": 1280, "height": 900})
    try:
        page.goto(url, timeout=timeout * 1000, wait_until="load")
        try:
            page.wait_for_load_state("networkidle", timeout=4000)
        except Exception:
            pass
        if RENDER["consent"]:
            try:
                page.evaluate(CONSENT_JS)
            except Exception:
                pass
        _scroll_through(page)
        height = min(int(page.evaluate("document.documentElement.scrollHeight") or 900), max_height)
        return {"png": page.screenshot(type="png", clip={"x": 0, "y": 0, "width": 1280, "height": max(height, 300)}, full_page=True)}
    finally:
        try:
            page.close()
        except Exception:
            pass


MAX_BROWSERS = 2  # each browser is a full set of processes: two is plenty and keeps an ordinary PC responsive
RENDER_CACHE_SECONDS = 600


class _Renderer:
    """Hidden browsers kept open between pages: up to MAX_BROWSERS work through one shared queue in parallel (more are started only
    while pages are waiting), each closes after 45 idle seconds, a crashed one is replaced and its page tried again once,
    and a page rendered in the last ten minutes is served from memory."""

    def __init__(self):
        self.jobs = queue.Queue()
        self.lock = threading.Lock()
        self.workers = []
        self.cache = {}
        self.busy = 0

    def _ensure_workers(self):
        self.workers = [w for w in self.workers if w.is_alive()]
        waiting = self.jobs.qsize()
        if not self.workers or (waiting > 0 and len(self.workers) < MAX_BROWSERS and waiting + self.busy > len(self.workers)):
            worker = threading.Thread(target=self._loop, daemon=True)
            self.workers.append(worker)
            worker.start()

    def submit(self, job, wait):
        box = job[2]
        with self.lock:
            self.jobs.put(job)
            self._ensure_workers()
        try:
            return box.get(timeout=wait)
        except queue.Empty:
            return {"error": "Browser did not answer in time"}

    def render(self, url, timeout):
        key = (url, RENDER["scroll"], RENDER["expand"], RENDER["mobile"])
        hit = self.cache.get(key)
        if hit and time.time() - hit[0] < RENDER_CACHE_SECONDS:
            return hit[1]
        got = self.submit((url, timeout, queue.Queue(1)), timeout + 90)
        if not got.get("error") and len(self.cache) < 200:
            self.cache[key] = (time.time(), got)
        return got

    def _loop(self):
        playwright = browser = None
        try:
            while True:
                try:
                    job = self.jobs.get(timeout=30)
                except queue.Empty:
                    with self.lock:
                        if self.jobs.empty():
                            break
                    continue
                url, timeout, box = job[:3]
                with self.lock:
                    self.busy += 1
                try:
                    for attempt in (1, 2):
                        try:
                            if browser is None:
                                playwright = playwright or sync_playwright().start()
                                browser = launch_browser(playwright)
                            kind = job[3] if len(job) > 3 else ""
                            box.put(_shoot(browser, url, timeout, job[4]) if kind == "shot" else _walk(browser, url, timeout) if kind == "walk" else _render(browser, url, timeout))
                            break
                        except Exception as error:
                            crashed = any(w in str(error).lower() for w in ("closed", "crash", "disconnected", "target page"))
                            try:
                                browser and browser.close()
                            except Exception:
                                pass
                            browser = None
                            if attempt == 2 or not crashed:
                                box.put({"error": str(error)[:160]})
                                break
                finally:
                    with self.lock:
                        self.busy -= 1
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
