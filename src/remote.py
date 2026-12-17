"""Use a computer registered in the owner's Cogni account (for example "SAM" or "cogni server") as TillScout's way out to the web.

Many Wi-Fi networks block the sites TillScout needs. A computer that is always on with open internet can fetch them instead.
TillScout asks that computer's Cogni agent to open a page in its own hidden browser ("browser" jobs: open and read only; no shell,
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
    from . import cogni
    return cogni._home(action, body, timeout=timeout)


def devices(home=None):
    """The computers in the Cogni account: [{id, name, online, platform, gui}]."""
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


class Relay:
    """Fetches pages through one registered computer. Thread-safe; the computer works through jobs one at a time."""

    def __init__(self, device_id, name="", home=None, sleep=time.sleep, now=time.time, timeout=70, poll=0.7, slots=6):
        self.device_id, self.name = device_id, name
        self.home, self.sleep, self.now, self.timeout, self.poll = home or _home, sleep, now, timeout, poll
        self._slots = threading.Semaphore(slots)
        self.fetched = 0
        self.last_error = ""

    def online(self):
        try:
            found = devices(self.home)
        except Exception as error:
            self.last_error = str(error)[:120]
            return False
        match = next((d for d in found if d["id"] == self.device_id), None)
        if not match:
            self.last_error = "That computer is no longer in the Cogni account."
        elif not match["online"]:
            self.last_error = f"{match['name'] or 'The computer'} is offline."
        elif not match["gui"]:
            self.last_error = f"{match['name'] or 'The computer'} runs its Cogni agent without screen permission, so it cannot open a browser. Start the agent with --allow-gui."
        else:
            self.last_error = ""
        return not self.last_error

    def fetch(self, url):
        with self._slots:
            try:
                created = self.home("job_create", {"deviceId": self.device_id, "type": "browser", "args": {"action": "open", "url": url},
                                                   "summary": "TillScout: read a public page"})
                job_id = created.get("id")
                if not job_id:
                    raise RuntimeError("The job was not created.")
                deadline = self.now() + self.timeout
                while True:
                    job = self.home("job_get", {"id": job_id})
                    status = job.get("status")
                    if status in DONE:
                        final, html, challenge = page_from_read(job.get("result", ""), url)
                        self.fetched += 1
                        return {"ok": True, "url": final, "html": html, "error": "", "via": self.name or "remote computer", "challenge": challenge}
                    if status in FAILED:
                        message = str(job.get("result", ""))[:160] or "The computer could not open the page."
                        if "permission" in message.lower() or "screen" in message.lower():
                            self.last_error = message
                        return {"ok": False, "url": url, "html": "", "error": f"Remote computer: {message}", "via": self.name}
                    if self.now() > deadline:
                        try:
                            self.home("job_cancel", {"id": job_id})
                        except Exception:
                            pass
                        return {"ok": False, "url": url, "html": "", "error": "Remote computer: timed out", "via": self.name}
                    self.sleep(self.poll)
            except Exception as error:
                return {"ok": False, "url": url, "html": "", "error": f"Remote computer: {str(error)[:120]}", "via": self.name}
