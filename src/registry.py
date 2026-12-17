"""Registrar General (ORC, Ghana) company search. Opens the register's public search page in a hidden browser, types the
business name, and reads the results (with Cogni's image model when connected, otherwise from the page text). Also
collects public web pages on the registry's own sites that name the business. Reports what it found and what it could
not do, and never solves or bypasses a security check. Never raises."""
import json
import os
import re

import yaml

from .find_website import run_search
from .paths import data_dir, resource_path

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
    return {"name": "Registrar General's Department (ORC), Ghana", "search_pages": ["https://orc.gov.gh/"], "web_search_sites": ["orc.gov.gh", "rgd.gov.gh"]}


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
    portal = portal or search_portal
    searcher = searcher or web_hits
    out = {"registry": config.get("name", ""), "searched": [], "matches": [], "best": None, "needs_person": False,
           "note": "", "web_hits": [], "error": "", "search_url": (config.get("search_pages") or [""])[0]}
    emit("Searching the Registrar General's register")
    for url in config.get("search_pages", [])[:3]:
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
    good = [m for m in out["matches"] if m["similarity"] >= 0.6]
    out["best"] = good[0] if good else None
    return out
