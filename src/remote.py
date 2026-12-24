"""Use a computer registered in the owner's Dwenlite account (for example "SAM" or "cogni server") as TillScout's way out to the web.

Many Wi-Fi networks block the sites TillScout needs. A computer that is always on with open internet can fetch them instead.
TillScout asks that computer's Dwenlite agent to open a page in its own hidden browser ("browser" jobs: open and read only; no shell,
no clicking, no typing), then turns what the browser read into a page TillScout can analyse.

What comes back is the page's visible text and up to 150 visible links per page, not the raw HTML, so pages fetched this way show a
little less than a direct fetch: that is why TillScout fetches directly first and uses the computer only when the direct fetch is
blocked (mode "auto"), unless you choose "always"."""
import html as htmllib
import re
import threading
import time
from urllib.parse import urljoin, urlparse

NAMES = ("cogni server", "sam")  # names tried when no computer has been chosen
DONE, FAILED = {"done"}, {"error", "cancelled", "failed"}
LINK = re.compile(r'^\[\d+\]\s+link\s+"(.*?)"\s+->\s+(\S+)\s*$')
BLOCK_NOTE = re.compile(r"bot check|cookie notice|captcha|access denied", re.IGNORECASE)


def _home(action, body, timeout=20):
    from . import account
    return account._home(action, body, timeout=timeout)


def devices(home=None):
    """The computers in the Dwenlite account: [{id, name, online, platform, gui}]."""
    reply = (home or _home)("device_list", {})
    out = []
    for d in reply.get("devices", []):
        out.append({"id": str(d.get("id", "")), "name": str(d.get("name", "")), "online": bool(d.get("online")), "platform": str(d.get("platform", "")),
                    "hostname": str(d.get("hostname", "")), "gui": bool((d.get("caps") or {}).get("gui")), "version": str(d.get("agentVersion", ""))})
    return out


def pick(found, wanted_id=""):
    """The chosen computer, else one named like the defaults."""
    if wanted_id:
        return next((d for d in found if d["id"] == wanted_id), None)
    for name in NAMES:
        match = next((d for d in found if d["name"].strip().lower() == name), None)
        if match:
            return match
    return None


def page_from_read(output, requested_url):
    """Turn the browser agent's `read` text (PAGE / URL / TEXT / ELEMENTS) into a simple HTML page."""
    text = str(output or "")
    title = (re.search(r"^PAGE:\s*(.*)$", text, re.MULTILINE) or [None, ""])[1].strip()
    final = (re.search(r"^URL:\s*(\S+)", text, re.MULTILINE) or [None, requested_url])[1]
    note = (re.search(r"^NOTE:\s*(.*)$", text, re.MULTILINE) or [None, ""])[1]
    body_match = re.search(r"\nTEXT:\n(.*?)\n\nELEMENTS", text, re.DOTALL)
    body = body_match.group(1) if body_match else ""
    elements = text.split("ELEMENTS (use the number with click or type):", 1)[-1] if "ELEMENTS" in text else ""
    parts = ["<html><head><title>", htmllib.escape(title), "</title></head><body>"]
    if note:
        parts.append("<p>" + htmllib.escape(note) + "</p>")
    for line in body.splitlines():
        if line.strip():
            parts.append("<p>" + htmllib.escape(line.strip()) + "</p>")
    seen = set()
    for line in elements.splitlines():
        match = LINK.match(line.strip())
        if not match:
            continue
        label, href = match.group(1), match.group(2)
        if len(href) >= 80 and not href.startswith(("mailto:", "tel:")):  # the agent cuts addresses at 80 characters: a cut address would be a dead link
            continue
        absolute = href if href.startswith(("mailto:", "tel:")) else urljoin(final, href)
        if absolute not in seen:
            seen.add(absolute)
            parts.append(f'<a href="{htmllib.escape(absolute, quote=True)}">{htmllib.escape(label)}</a>')
    parts.append("</body></html>")
    return final, "".join(parts), bool(note and BLOCK_NOTE.search(note))


class RemoteResponse:
    """Looks enough like an httpx response for the code that reads public JSON and text."""

    def __init__(self, text, status_code=200):
        self.text, self.status_code = text, status_code

    def json(self):
        import json
        start = min([p for p in (self.text.find("{"), self.text.find("[")) if p >= 0] or [0])
        data, _ = json.JSONDecoder().raw_decode(self.text[start:])
        return data

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"status {self.status_code}")


def body_text(output):
    """Just the visible text of a browser `read` result."""
    match = re.search(r"\nTEXT:\n(.*?)\n\nELEMENTS", str(output or ""), re.DOTALL)
    return match.group(1) if match else str(output or "")


def element_number(output, kinds=("input[text]", "input[search]", "input[email]", "input[url]", "textarea", "input[")):
    """The number of the first text box in a browser `read` result, or None."""
    for line in str(output or "").splitlines():
        match = re.match(r"^\[(\d+)\]\s+(input\[(?:text|search|email|url|tel)\]|input\[\]|textarea)", line.strip())
        if match:
            return int(match.group(1))
    return None


class Relay:
    """Does browser work through one registered computer. Thread-safe. The computer works through jobs one at a time, so a
    page-by-page fetch can be queued by many threads, while a multi-step visit (type into a form, scroll a feed) takes the
    computer to itself with session()."""

    def __init__(self, device_id, name="", home=None, sleep=time.sleep, now=time.time, timeout=70, poll=0.7, slots=2, visible=False):
        self.device_id, self.name, self.visible = device_id, name, visible
        self.home, self.sleep, self.now, self.timeout, self.poll = home or _home, sleep, now, timeout, poll
        self._slots = threading.Semaphore(slots)
        self._cond = threading.Condition()
        self._active, self._exclusive = 0, False
        self._create = threading.Lock()
        self.fetched = 0
        self.opened = 0       # browser pages opened on the computer this run
        self.cache = {}       # a page opened once is not opened again for 15 minutes
        self.cache_lock = threading.Lock()
        self.last_error = ""
        self.poll_wait = 4

    def online(self):
        try:
            found = devices(self.home)
        except Exception as error:
            self.last_error = str(error)[:120]
            return False
        match = next((d for d in found if d["id"] == self.device_id), None)
        if not match:
            self.last_error = "That computer is no longer in the Dwenlite account."
        elif not match["online"]:
            self.last_error = f"{match['name'] or 'The computer'} is offline."
        elif not match["gui"]:
            self.last_error = f"{match['name'] or 'The computer'} runs its Dwenlite agent without screen permission, so it cannot open a browser. Start the agent with --allow-gui."
        else:
            self.last_error = ""
        return not self.last_error

    # ---- jobs -----------------------------------------------------------
    def _make(self, args, summary="TillScout: read a public page", visible=None):
        # Plain page reading uses the agent's own hidden browser, so nothing opens in the person's everyday browser. A visible window is
        # used only where a person must act (TikTok login or checks), or when the "show pages" setting is on.
        args = dict(args, visible=self.visible if visible is None else visible)
        created = self.home("job_create", {"deviceId": self.device_id, "type": "browser", "args": args, "summary": summary})
        if not created.get("id"):
            raise RuntimeError("The job was not created.")
        return created["id"]

    def _wait(self, job_id):
        deadline = self.now() + self.timeout
        while True:
            job = self.home("job_get", {"id": job_id})
            status = job.get("status")
            if status in DONE:
                return job
            if status in FAILED:
                message = str(job.get("result", ""))[:160] or "The computer could not complete the step."
                if "permission" in message.lower() or "screen" in message.lower():
                    self.last_error = message
                raise RuntimeError(message)
            if self.now() > deadline:
                try:
                    self.home("job_cancel", {"id": job_id})
                except Exception:
                    pass
                raise RuntimeError("timed out")
            self.sleep(self.poll)

    def _job(self, args, summary="TillScout: read a public page", visible=None):
        with self._create:
            job_id = self._make(args, summary, visible)
        return self._wait(job_id)

    class _Shared:
        def __init__(self, relay):
            self.relay = relay

        def __enter__(self):
            r = self.relay
            r._slots.acquire()
            with r._cond:
                while r._exclusive:
                    r._cond.wait()
                r._active += 1

        def __exit__(self, *exc):
            r = self.relay
            with r._cond:
                r._active -= 1
                r._cond.notify_all()
            r._slots.release()

    def session(self):
        """Hold the computer for several steps in a row (nothing else is queued meanwhile)."""
        relay = self

        class Session:
            def __enter__(self_inner):
                with relay._cond:
                    while relay._exclusive or relay._active:
                        relay._cond.wait()
                    relay._exclusive = True
                return relay

            def __exit__(self_inner, *exc):
                with relay._cond:
                    relay._exclusive = False
                    relay._cond.notify_all()
        return Session()

    # ---- what callers use ------------------------------------------------
    def _cached(self, key):
        with self.cache_lock:
            hit = self.cache.get(key)
        if hit and self.now() - hit[0] < 900:
            return hit[1]
        return None

    def _remember(self, key, value):
        with self.cache_lock:
            if len(self.cache) > 300:
                self.cache.clear()
            self.cache[key] = (self.now(), value)

    def fetch(self, url):
        cached = self._cached(("fetch", url))
        if cached is not None:
            return cached
        got = self._fetch(url)
        if got.get("ok"):
            self._remember(("fetch", url), got)
        return got

    def _fetch(self, url):
        with Relay._Shared(self):
            try:
                job = self._job({"action": "open", "url": url})
            except Exception as error:
                return {"ok": False, "url": url, "html": "", "error": f"Remote computer: {str(error)[:140]}", "via": self.name}
            final, html, challenge = page_from_read(job.get("result", ""), url)
            self.fetched += 1
            self.opened += 1
            return {"ok": True, "url": final, "html": html, "error": "", "via": self.name or "remote computer", "challenge": challenge}

    def text(self, url):
        """The visible text of a page (a JSON address shows its JSON). Raises RuntimeError when it cannot be opened."""
        cached = self._cached(("text", url))
        if cached is not None:
            return cached
        with Relay._Shared(self):
            job = self._job({"action": "open", "url": url})
            self.fetched += 1
            self.opened += 1
            text = body_text(job.get("result", ""))
        self._remember(("text", url), text)
        return text

    def screenshot(self, url):
        """JPEG bytes of a page's first screen. The open and the screenshot are queued side by side so nothing falls between them."""
        import base64
        with Relay._Shared(self):
            with self._create:
                first = self._make({"action": "open", "url": url})
                second = self._make({"action": "screenshot", "novision": True, "look": "page"}, "TillScout: picture of a public page")
            self._wait(first)
            job = self._wait(second)
        image = job.get("image") or ""
        if not image:
            raise RuntimeError("The computer sent no picture.")
        return base64.b64decode(image)

    def page(self, url=None):
        """The raw browser read of `url` (opened first), or of whatever is showing when url is None."""
        with Relay._Shared(self):
            return self._job({"action": "open", "url": url} if url else {"action": "read"}, visible=True).get("result", "")

    def read(self):
        """The page now showing in the computer's browser, without opening anything."""
        return self._job({"action": "read"}, "TillScout: look at the open page", visible=True).get("result", "")

    def browse(self, url, scrolls=0, wait=None):
        """Open a page, scroll `scrolls` times, and return every `read` result (feeds and results lists load as you scroll).

        wait={"needed": f(outputs)->bool, "ready": f(outputs)->bool, "minutes": 5, "notify": f(), "stopped": f()->bool}: when the page
        needs a person (a login or check), keep the page open and look at it every few seconds until `ready` is true, so they can sign in."""
        with self.session():
            outputs = [self._job({"action": "open", "url": url}, visible=True).get("result", "")]
            for _ in range(wait.get("settle", 0) if wait else 0):  # the login pop-up often appears a few seconds after the page loads
                if wait["ready"](outputs) or wait["needed"](outputs):
                    break
                self.sleep(self.poll_wait)
                try:
                    outputs = [self.read()]
                except Exception:
                    break
            if wait and wait["needed"](outputs) and not wait["ready"](outputs):
                if wait.get("notify"):
                    wait["notify"]()
                deadline = self.now() + wait.get("minutes", 5) * 60
                while self.now() < deadline and not (wait.get("stopped") and wait["stopped"]()):
                    self.sleep(self.poll_wait)
                    try:
                        latest = self.read()
                    except Exception:
                        continue
                    if wait["ready"]([latest]):
                        outputs = [latest]
                        break
            for _ in range(scrolls):
                outputs.append(self._job({"action": "scroll", "direction": "down"}, visible=True).get("result", ""))
            return outputs

    def form_search(self, url, query):
        """Open a page, type `query` into its first text box, press Enter. Returns {text, shot, url, needs_person}."""
        import base64
        with self.session():
            opened = self._job({"action": "open", "url": url}).get("result", "")
            number = element_number(opened)
            if number is None:
                return {"text": body_text(opened), "shot": None, "url": url, "error": "No search box was found on this page.", "needs_person": False}
            typed = self._job({"action": "type", "element": number, "text": query, "submit": True}).get("result", "")
            shot = None
            try:
                image = self._job({"action": "screenshot", "novision": True, "look": "results"}).get("image") or ""
                shot = base64.b64decode(image) if image else None
            except Exception:
                shot = None
            final = (re.search(r"^URL:\s*(\S+)", typed, re.MULTILINE) or [None, url])[1]
            note = bool(re.search(r"bot check|captcha|access denied", typed, re.IGNORECASE))
            return {"text": body_text(typed)[:6000], "shot": shot, "url": final, "error": "", "needs_person": note}


# ---------------------------------------------------------------- search and other public look-ups through the computer
def _parse_cloud_search(text):
    hits = []
    for block in re.split(r"\n\s*\n", str(text or "")):
        lines = [l.strip() for l in block.splitlines() if l.strip()]
        if len(lines) >= 2 and re.match(r"^\[\d+\]", lines[0]) and lines[1].startswith("http"):
            hits.append({"title": re.sub(r"^\[\d+\]\s*", "", lines[0]), "href": lines[1], "body": " ".join(lines[2:])[:300]})
    return hits


def _parse_duck_text(text):
    """Results from the text of a DuckDuckGo results page: a title, then its address, then a snippet."""
    lines = [l.strip() for l in str(text or "").splitlines() if l.strip()]
    hits = []
    for index, line in enumerate(lines):
        if re.match(r"^[\w.-]+\.[a-z]{2,}(?:/\S*)?$", line, re.IGNORECASE) and index >= 1 and " " not in line:
            hits.append({"title": lines[index - 1][:140], "href": "https://" + line.rstrip("\u2026.").rstrip("/"), "body": (lines[index + 1] if index + 1 < len(lines) else "")[:300]})
    return hits


def make_search(relay, home=None):
    """search(query, n) for when direct search engines are blocked: the computer's browser first, then the cloud search."""
    from urllib.parse import quote
    home = home or _home

    def search(query, n):
        try:
            hits = _parse_duck_text(relay.text("https://html.duckduckgo.com/html/?q=" + quote(query)))
            if hits:
                return hits[:n]
        except Exception:
            pass
        try:
            return _parse_cloud_search(home("web", {"kind": "search", "query": query}).get("text", ""))[:n]
        except Exception:
            return []
    return search


def doh_records(relay, domain):
    """DNS answers over HTTPS through the computer (DNS itself is often blocked on the same networks)."""
    import json
    out = {"a": [], "aaaa": [], "mx": [], "ns": [], "spf": "", "has_dmarc": False}
    for kind, key in (("A", "a"), ("AAAA", "aaaa"), ("NS", "ns"), ("MX", "mx"), ("TXT", "spf")):
        try:
            data = RemoteResponse(relay.text(f"https://dns.google/resolve?name={domain}&type={kind}")).json()
        except Exception:
            continue
        for answer in data.get("Answer", []) or []:
            value = str(answer.get("data", "")).strip().rstrip(".")
            if key == "mx":
                value = value.split(" ")[-1].rstrip(".")
            if key == "spf":
                if value.strip('"').lower().startswith("v=spf1"):
                    out["spf"] = value.strip('"')[:200]
                continue
            if value and value.lower() not in out[key]:
                out[key].append(value.lower())
    try:
        out["has_dmarc"] = bool(RemoteResponse(relay.text(f"https://dns.google/resolve?name=_dmarc.{domain}&type=TXT")).json().get("Answer"))
    except Exception:
        pass
    return out
