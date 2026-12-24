"""Registrar General (ORC, Ghana) company search. Opens the register's public search page in a hidden browser, types the
business name, and reads the results from the page text. Also
collects public web pages on the registry's own sites that name the business. Reports what it found and what it could
not do, and never solves or bypasses a security check. Never raises."""
import json
import os
import queue
import re
import threading
import time

import yaml

from .find_website import run_search
from .paths import data_dir, resource_path

RGD_URL = "https://rgdonline.gegov.gov.gh/orc-app/"
BUSINESS_TYPES = {"CS": "Company Limited by Shares", "CG": "Company Limited by Guarantee", "BN": "Sole Proprietor", "SN": "Subsidiary Business Name"}
LEGAL_END = re.compile(r"[\s,.]+(?:limited|ltd|llc|inc|plc|company|co|corp|corporation|enterprise|enterprises|ventures|gh|ghana)\.?$", re.IGNORECASE)
SUFFIXES = re.compile(r"\b(?:limited|ltd|llc|inc|plc|company|co|enterprise|enterprises|ventures|group|services|ghana|gh|the|and|&)\b\.?", re.IGNORECASE)
CHECK_WORDS = ("captcha", "verify you are human", "security check", "i'm not a robot", "are you a robot")
RESULT_INSTRUCTION = (
    "This is a results page from the Ghana Registrar General's register of companies and businesses, searched for the name '{name}'. "
    "List every company or business shown. Reply with JSON only, exactly this shape: "
    '{{"matches":[{{"name":"","registration_number":"","type":"","status":"","registered_on":"","address":"","directors":[{{"name":"","role":""}}]}}],'
    '"note":"one short sentence, for example no records found"}}. Copy text exactly as shown; leave a field empty when it is not shown.')


def load_config():
    for path in (os.path.join(data_dir(), "registry.yaml"), resource_path("config/registry.yaml")):
        try:
            with open(path, encoding="utf-8") as handle:
                data = yaml.safe_load(handle) or {}
            if isinstance(data, dict) and data.get("search_pages"):
                return data
        except (OSError, yaml.YAMLError):
            continue
    return {"name": "Registrar General's Department (ORC), Ghana", "portal": "rgd", "portal_url": RGD_URL,
            "search_pages": [RGD_URL], "web_search_sites": ["orc.gov.gh", "rgd.gov.gh"]}


def normalise(name):
    cleaned = SUFFIXES.sub(" ", (name or "").lower())
    return {t for t in re.findall(r"[a-z0-9]+", cleaned) if len(t) > 1}


def similarity(a, b):
    x, y = normalise(a), normalise(b)
    if not x or not y:
        return 0.0
    return len(x & y) / len(x | y)


def rank(matches, name):
    ranked = []
    for match in matches:
        if isinstance(match, dict) and str(match.get("name", "")).strip():
            ranked.append({**match, "similarity": round(similarity(name, match["name"]), 2)})
    ranked.sort(key=lambda m: -m["similarity"])
    return ranked


def parse_matches(text):
    decoder = json.JSONDecoder()
    for start in [m.start() for m in re.finditer(r"\{", text or "")]:
        try:
            data, _ = decoder.raw_decode(text[start:])
        except ValueError:
            continue
        if isinstance(data, dict) and "matches" in data:
            rows = []
            for item in data.get("matches") or []:
                if isinstance(item, dict):
                    rows.append({k: (item.get(k) if k == "directors" else str(item.get(k, ""))[:200])
                                 for k in ("name", "registration_number", "type", "status", "registered_on", "address", "directors")})
            return rows, str(data.get("note", ""))[:200]
    return [], ""


def search_portal(url, name, use_browser=True):
    """Type the name into the page's search box. Returns {"text","shot","url","error","needs_person"}.
    Through the chosen remote computer when this network blocks us (or when the local browser could not use the page)."""
    from . import fetcher
    relay = fetcher.REMOTE["relay"]
    if relay and fetcher.remote_first():
        try:
            got = relay.form_search(url, name)
            if got.get("text") or got.get("shot"):
                got["needs_person"] = got.get("needs_person") or any(w in (got.get("text") or "").lower() for w in CHECK_WORDS)
                return got
        except Exception:
            pass
    local = _local_portal(url, name)
    if local.get("error") and relay and fetcher.REMOTE["mode"] in ("auto", "always"):
        try:
            got = relay.form_search(url, name)
            if got.get("text") or got.get("shot"):
                got["needs_person"] = got.get("needs_person") or any(w in (got.get("text") or "").lower() for w in CHECK_WORDS)
                return got
        except Exception as error:
            local["error"] += f" | remote computer: {str(error)[:80]}"
    return local


def _local_portal(url, name):
    from playwright.sync_api import sync_playwright
    from .fetcher import launch_browser
    out = {"text": "", "shot": None, "url": url, "error": "", "needs_person": False}
    try:
        with sync_playwright() as playwright:
            browser = launch_browser(playwright)
            page = browser.new_page(viewport={"width": 1280, "height": 1000})
            page.goto(url, timeout=40000, wait_until="load")
            try:
                page.wait_for_load_state("networkidle", timeout=8000)
            except Exception:
                pass
            box = page.locator("input[type=search]:visible, input[type=text]:visible, input:not([type]):visible").first
            if box.count() == 0:
                out["error"] = "No search box was found on this page."
            else:
                box.fill(name)
                box.press("Enter")
                try:
                    page.wait_for_load_state("networkidle", timeout=10000)
                except Exception:
                    pass
                page.wait_for_timeout(2500)
                body = page.inner_text("body")
                if any(w in body.lower() for w in CHECK_WORDS):
                    out["needs_person"] = True
                out.update(text=body[:6000], url=page.url, shot=page.screenshot(type="jpeg", quality=60, full_page=False))
            browser.close()
    except Exception as error:
        out["error"] = f"Could not use the page: {str(error).splitlines()[0][:140]}"
    return out


# ---- the Registrar General's online search (https://rgdonline.gegov.gov.gh/orc-app/) ----
# The page is a small form: Business Name, a search type (Exact / Starts with / Ends with / Contains) and a Search button. The answer is a table of
# business names with their business type (company limited by shares or guarantee, sole proprietor, subsidiary business name). The page shows
# nothing else (no registration number, date or directors), so a match proves the name is registered, not who is behind it.
def parse_rgd_rows(html):
    """Rows of the portal's results table: [{"name","code","type"}]. [] when nothing was found."""
    from bs4 import BeautifulSoup
    rows = []
    for tr in BeautifulSoup(html or "", "lxml").select("#tblResultsBody tr"):
        cells = tr.find_all("td")
        name = " ".join((tr.get("data-bizname") or (cells[0].get_text(" ", strip=True) if cells else "")).split())
        if not name:
            continue
        code = (tr.get("data-bizcode") or "").strip()
        kind = " ".join(cells[1].get_text(" ", strip=True).split()) if len(cells) > 1 else ""
        rows.append({"name": name, "code": code, "type": kind or BUSINESS_TYPES.get(code, code)})
    return rows


def search_queries(name):
    """The searches to try, most specific first: ('sw', core name) finds the exact entry and its LIMITED/LTD forms; then ('cn', the most distinctive word)."""
    core = re.sub(r"\s+", " ", name or "").strip()
    previous = None
    while previous != core:  # strip trailing legal words (Ltd, Limited, Company, Ghana ...)
        previous, core = core, LEGAL_END.sub("", core).strip(" ,.")
    core = core or (name or "").strip()
    generic = {"shop", "store", "stores", "trading", "general", "services", "service", "enterprise", "company", "group", "ghana", "limited", "ventures", "international",
               "global", "solutions", "technologies", "tech", "online", "mart", "market", "business", "center", "centre", "agency", "associates"}
    words = [w for w in re.findall(r"[A-Za-z0-9]+", core) if len(w) >= 4 and w.lower() not in generic]
    queries = [("sw", core.upper())]
    if len(core.split()) > 1:
        queries.append(("eq", core.upper() + " LIMITED"))
    if words and words[0].upper() != core.upper():
        queries.append(("cn", words[0].upper()))
    return queries[:3]


class _RgdWorker:
    """One hidden browser on a thread of its own (browser objects belong to the thread that made them), kept for a minute between searches."""

    def __init__(self):
        self.jobs, self.lock, self.thread = queue.Queue(), threading.Lock(), None

    def search(self, name, kind, timeout=60):
        box = queue.Queue(1)
        with self.lock:
            if self.thread is None or not self.thread.is_alive():
                self.thread = threading.Thread(target=self._loop, daemon=True)
                self.thread.start()
            self.jobs.put((name, kind, box))
        try:
            return box.get(timeout=timeout + 60)
        except queue.Empty:
            return {"error": "The register did not answer in time."}

    def _open(self, playwright):
        from .fetcher import launch_browser
        browser = launch_browser(playwright)
        page = browser.new_page(viewport={"width": 1280, "height": 900})
        page.goto(RGD_URL, timeout=45000, wait_until="domcontentloaded")  # not "load": a slow font or tracker must not stop the search
        page.wait_for_selector("#bizName", state="attached", timeout=30000)
        return browser, page

    def _once(self, page, name, kind):
        page.fill("#bizName", name)
        page.evaluate("""(id) => { const r = document.getElementById(id); if (r) { r.checked = true; r.dispatchEvent(new Event('change', {bubbles: true})); } }""", kind)  # works whether or not the radio is styled
        with page.expect_response(lambda r: "search-for-name" in r.url, timeout=30000) as info:
            page.evaluate("document.getElementById('saveRequest').click()")
        response = info.value
        body = response.text()
        if response.status != 200:
            raise RuntimeError(f"HTTP {response.status}")
        return body

    def _loop(self):
        from playwright.sync_api import sync_playwright
        playwright = browser = page = None
        try:
            while True:
                try:
                    name, kind, box = self.jobs.get(timeout=60)
                except queue.Empty:
                    with self.lock:
                        if self.jobs.empty():
                            break
                    continue
                last = ""
                for attempt in range(3):
                    try:
                        if page is None:
                            playwright = playwright or sync_playwright().start()
                            browser, page = self._open(playwright)
                        body = self._once(page, name, kind)
                        if any(w in body.lower()[:3000] for w in CHECK_WORDS):
                            box.put({"needs_person": True, "rows": []})
                        else:
                            box.put({"rows": parse_rgd_rows(body), "empty": "No data found" in body[:2000]})
                        break
                    except Exception as error:
                        last = str(error).splitlines()[0][:140]
                        try:
                            browser and browser.close()
                        except Exception:
                            pass
                        browser = page = None
                        time.sleep(2 * (attempt + 1))
                else:
                    box.put({"error": "Could not use the Registrar General's search: " + last})
                time.sleep(0.8)  # politeness between searches
        finally:
            for closer in (lambda: browser and browser.close(), lambda: playwright and playwright.stop()):
                try:
                    closer()
                except Exception:
                    pass


_rgd = _RgdWorker()


def search_rgd(name, worker=None):
    """Search the register for a business name. Returns {"rows": [ranked matches], "queries": [...], "error", "needs_person", "total"}."""
    worker = worker or _rgd
    out = {"rows": [], "queries": [], "error": "", "needs_person": False, "total": 0}
    seen = {}
    for kind, text in search_queries(name):
        got = worker.search(text, kind)
        out["queries"].append({"type": kind, "text": text, "found": len(got.get("rows") or [])})
        if got.get("needs_person"):
            out["needs_person"] = True
            break
        if got.get("error"):
            out["error"] = got["error"]
            break
        for row in got.get("rows") or []:
            seen.setdefault((row["name"].lower(), row["code"]), row)
        ranked = rank(list(seen.values()), name)
        if any(m["similarity"] >= 0.8 for m in ranked):  # a clear match: no need for broader searches
            break
    ranked = rank(list(seen.values()), name)
    out["total"] = len(ranked)
    out["rows"] = [m for m in ranked if m["similarity"] >= 0.3][:25]
    return out


def web_hits(name, sites, limit=6):
    out = []
    for site in sites:
        try:
            for hit in run_search(f'site:{site} "{name}"', 5):
                url, title = hit.get("href", ""), hit.get("title", "")
                snippet = hit.get("body", "")
                if similarity(name, title + " " + snippet) >= 0.3 and url not in [h["url"] for h in out]:
                    out.append({"url": url, "title": title[:120], "snippet": snippet[:200]})
        except Exception:
            continue
    return out[:limit]


def lookup(name, see=None, progress=None, portal=None, searcher=None):
    """Look a business up in the register. Every dependency can be replaced for tests."""
    emit = progress or (lambda message: None)
    config = load_config()
    injected = portal is not None
    portal = portal or search_portal
    searcher = searcher or web_hits
    out = {"registry": config.get("name", ""), "searched": [], "matches": [], "best": None, "needs_person": False,
           "note": "", "web_hits": [], "error": "", "search_url": (config.get("search_pages") or [""])[0]}
    emit("Searching the Registrar General's register")
    direct_error = ""
    if config.get("portal") == "rgd" and not injected:
        out["search_url"] = config.get("portal_url") or RGD_URL
        direct = search_rgd(name)
        out["searched"].append({"url": out["search_url"], "error": direct["error"], "needs_person": direct["needs_person"], "queries": direct["queries"]})
        out["needs_person"], out["error"] = direct["needs_person"], direct["error"]
        out["matches"] = [{"name": m["name"], "registration_number": "", "type": m["type"], "status": "", "registered_on": "", "address": "",
                           "directors": [], "similarity": m["similarity"]} for m in direct["rows"]]
        out["note"] = "No entry in the register has a name close to this one." if not out["matches"] and not direct["error"] and not direct["needs_person"] else ""
        if direct["error"] and not direct["needs_person"]:
            direct_error = direct["error"]
            from . import fetcher
            if not (fetcher.REMOTE["relay"] and fetcher.REMOTE["mode"] in ("auto", "always")):
                config = dict(config, search_pages=[])
            else:
                config = dict(config, portal="")
        else:
            config = dict(config, search_pages=[])
    for url in config.get("search_pages", [])[:3] if config.get("portal") != "rgd" or injected else []:
        result = portal(url, name)
        out["searched"].append({"url": url, "error": result.get("error", ""), "needs_person": bool(result.get("needs_person"))})
        if result.get("needs_person"):
            out["needs_person"] = True
            continue
        if result.get("error"):
            out["error"] = result["error"]
            continue
        rows, note = [], ""
        if see and result.get("shot"):
            try:
                rows, note = parse_matches(see(result["shot"], RESULT_INSTRUCTION.format(name=name)))
            except Exception as error:
                out["error"] = f"Picture reading failed: {str(error)[:100]}"
        if not rows:  # no picture reader, or it found nothing: fall back to lines of page text that resemble the name
            for line in (result.get("text") or "").splitlines():
                if 4 <= len(line.strip()) <= 120 and similarity(name, line) >= 0.5:
                    rows.append({"name": line.strip(), "registration_number": "", "type": "", "status": "", "registered_on": "",
                                 "address": "", "directors": []})
        out["matches"] = rank(rows, name)
        out["note"] = note
        if out["matches"] or note:
            out["error"] = ""
            break
    try:
        out["web_hits"] = searcher(name, config.get("web_search_sites", []))
    except Exception:
        pass
    if direct_error and not out["matches"] and out["error"]:
        out["error"] = direct_error + (f" (Trying through the remote computer failed too: {out['error']})" if out["error"] != direct_error else "")
    direct_used = config.get("portal") == "rgd" and not injected and any(s.get("queries") for s in out["searched"])
    good = [m for m in out["matches"] if m["similarity"] >= (0.8 if direct_used else 0.6)]  # the register shows names only, so a match must be a near-identical name
    out["best"] = good[0] if good else None
    return out


def name_candidates(given, domain="", html=""):
    """Names worth looking up for a site: the name given (unless it is only the web address), the site's own name tag, its page title, and the address itself spelled out."""
    import re as _re
    out = []

    def add(text):
        text = " ".join(str(text or "").replace("&amp;", "&").split()).strip(" -|:·")
        if 3 <= len(text) <= 60 and text.lower() not in {t.lower() for t in out} and not _re.fullmatch(r"(home|welcome|index|shop|online shop)", text.lower()):
            out.append(text)

    given = (given or "").strip()
    if given and not (_re.fullmatch(r"[\w.-]+\.[a-z]{2,}", given.lower()) and " " not in given):
        add(given)
    if html:
        site = _re.search(r"<meta[^>]+property=[\"']og:site_name[\"'][^>]+content=[\"']([^\"']+)", html, _re.I) or \
            _re.search(r"<meta[^>]+content=[\"']([^\"']+)[\"'][^>]+property=[\"']og:site_name[\"']", html, _re.I)
        if site:
            add(site.group(1))
        title = _re.search(r"<title[^>]*>(.*?)</title>", html, _re.I | _re.S)
        if title:
            for part in _re.split(r"\s[|\-–—:·]\s", title.group(1))[:1]:
                add(part)
    label = (domain or "").lower().replace("www.", "").split(".")[0]
    if label:
        add(" ".join(_re.sub(r"([a-z])([A-Z])", r"\1 \2", label).replace("-", " ").replace("_", " ").split()).title())
    return out[:4]
