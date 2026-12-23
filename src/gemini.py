"""Google Gemini as TillScout's AI helper (free Google AI Studio key).

It plugs into the same seams the Cogni code uses, so every AI feature (payment deep dive, finding a website, business profile,
person check, prospect report, reading screenshots) works with either. TillScout still re-opens every page Gemini cites and
checks its quotes itself, so the AI is a researcher, not an authority.

Cost control (the free tier is limited by requests per minute and per day, not by money):
- two model sizes: a fast, cheap one for small jobs (reading a picture, tidying notes, finding a website) and a stronger one for research;
- one request does a whole research job (Gemini searches Google and reads the pages itself in that single request);
- a pause between requests so the per-minute limit is not hit, and a patient retry when Google says "wait N seconds";
- answers to the same question are remembered for a day, so re-checking an organisation costs nothing;
- a counter of today's requests, shown in Settings.

Privacy: the key is stored protected for this Windows user (DPAPI), is sent only to Google in a header (never in an address),
and never appears in a log or an error. Only the organisation name, public page text and screenshots of public pages are sent.
"""
import base64
import hashlib
import json
import os
import re
import threading
import time
from datetime import datetime, timedelta, timezone

import httpx

from .cogni import CogniError, _protect, _unprotect
from .paths import data_dir

BASE = "https://generativelanguage.googleapis.com/v1beta"
DEFAULT_MODELS = {"research": "gemini-2.5-flash", "fast": "gemini-2.5-flash-lite"}
MIN_GAP = {"research": 6.5, "fast": 4.5}  # seconds between requests (free tier: about 10 and 15 per minute)
CACHE_SECONDS = 24 * 3600
CACHE_MAX = 200
MAX_RETRIES = 5
MAX_WAIT = 90


class GeminiError(CogniError):
    pass


STATE = {"models": {}, "available": None, "last": {"research": 0.0, "fast": 0.0}, "gap": {}}
_lock = threading.Lock()


# ---------------------------------------------------------------- the stored key
def _file():
    return os.path.join(data_dir(), "gemini.json")


def _read():
    try:
        with open(_file(), encoding="utf-8") as handle:
            return json.load(handle)
    except (OSError, ValueError):
        return {}


def _write(data):
    os.makedirs(os.path.dirname(_file()), exist_ok=True)
    with open(_file(), "w", encoding="utf-8") as handle:
        json.dump(data, handle)


def load_key():
    key = os.environ.get("GEMINI_API_KEY", "").strip()
    if key:
        return key
    value = _read().get("key", "")
    try:
        return _unprotect(value) if value else ""
    except Exception:
        return ""


def has_key():
    return bool(load_key())


def save_key(key):
    data = _read()
    data["key"] = _protect(key)
    _write(data)


def forget():
    data = _read()
    data.pop("key", None)
    _write(data)
    STATE["available"] = None


def set_models(research=None, fast=None):
    """Models chosen in Settings (blank keeps the defaults)."""
    STATE["models"] = {k: v.strip() for k, v in (("research", research or ""), ("fast", fast or "")) if v and v.strip()}


def bad_models():
    return set(_read().get("bad", []))


def mark_bad(model):
    data = _read()
    data["bad"] = sorted(set(data.get("bad", [])) | {model})
    data.pop("auto", None)
    _write(data)


def model_for(kind):
    return STATE["models"].get(kind) or _read().get("auto", {}).get(kind) or DEFAULT_MODELS[kind]


SKIP = re.compile(r"preview|exp|image|tts|live|audio|thinking|robotics|computer|embedding|aqa|learnlm|gemma|vision|customtools|-\d{2}-\d{2}|-00\d", re.I)


def rank_models(names):
    """The usable Flash and Flash-Lite models, newest stable first: {"research": [...], "fast": [...]}.
    Flash models are the ones with a free tier; Pro models are left out because free keys often get no quota on them."""
    flash, lite = [], []
    for name in names:
        low = name.lower()
        if not low.startswith("gemini") or SKIP.search(low):
            continue
        match = re.fullmatch(r"gemini-(\d+(?:\.\d+)?)-flash(-lite)?(?:-\d+)?", low)
        if match:
            (lite if match.group(2) else flash).append((float(match.group(1)), name))
        elif low == "gemini-flash-latest":
            flash.append((0.5, name))
        elif low == "gemini-flash-lite-latest":
            lite.append((0.5, name))
    order = lambda items: [n for _, n in sorted(items, key=lambda t: (-t[0], len(t[1])))]  # noqa: E731
    return {"research": order(flash), "fast": order(lite) or order(flash)}


def _probe(key, model, post=None):
    """True when the model answers (or exists but is only rate-limited). One tiny request."""
    body = {"contents": [{"role": "user", "parts": [{"text": "Reply with the word OK."}]}],
            "generationConfig": {"maxOutputTokens": 16, "temperature": 0}}
    if "2.5" in model:
        body["generationConfig"]["thinkingConfig"] = {"thinkingBudget": 0}
    try:
        reply = (post or httpx.post)(f"{BASE}/models/{model}:generateContent", json=body, headers=_headers(key), timeout=30)
    except httpx.HTTPError:
        return False
    return reply.status_code in (200, 429)


def resolve_models(key=None, names=None, post=None):
    """Pick the best free model for each job from what this key can use, test it, and remember the choice."""
    key = key or load_key()
    if names is None:
        try:
            reply = httpx.get(f"{BASE}/models", params={"pageSize": 200}, headers={"x-goog-api-key": key}, timeout=20)
        except httpx.HTTPError:
            return {}
        if reply.status_code != 200:
            return {}
        names = [m.get("name", "").replace("models/", "") for m in reply.json().get("models", [])
                 if "generateContent" in (m.get("supportedGenerationMethods") or [])]
    skip = bad_models()
    ranked = {k: [n for n in v if n not in skip] for k, v in rank_models(names).items()}
    chosen = {}
    for kind in ("research", "fast"):
        for candidate in ranked[kind][:4]:
            if _probe(key, candidate, post):
                chosen[kind] = candidate
                break
    if chosen:
        data = _read()
        data["auto"] = {**data.get("auto", {}), **chosen}
        _write(data)
    return chosen


def _mask(key):
    return key[:4] + "…" + key[-4:] if len(key) > 10 else "saved"


# ---------------------------------------------------------------- usage counter (the free quota resets at midnight Pacific time)
def _today():
    return datetime.now(timezone(timedelta(hours=-8))).strftime("%Y-%m-%d")


def usage():
    data = _read().get("usage", {})
    if data.get("date") != _today():
        return {"date": _today(), "requests": 0, "searches": 0, "cached": 0}
    return {"date": data["date"], "requests": int(data.get("requests", 0)), "searches": int(data.get("searches", 0)),
            "cached": int(data.get("cached", 0))}


def _count(searched=False, cached=False):
    with _lock:
        used = usage()
        if cached:
            used["cached"] += 1
        else:
            used["requests"] += 1
            used["searches"] += 1 if searched else 0
        data = _read()
        data["usage"] = used
        _write(data)


# ---------------------------------------------------------------- answers remembered for a day
def _cache_path():
    return os.path.join(data_dir(), "gemini_cache.json")


def _cache_load():
    try:
        with open(_cache_path(), encoding="utf-8") as handle:
            return json.load(handle)
    except (OSError, ValueError):
        return {}


def _cache_get(key):
    entry = _cache_load().get(key)
    if entry and time.time() - entry.get("t", 0) < CACHE_SECONDS:
        return entry
    return None


def _cache_put(key, text, visited):
    data = _cache_load()
    data[key] = {"t": time.time(), "text": text, "visited": visited}
    if len(data) > CACHE_MAX:
        for old in sorted(data, key=lambda k: data[k].get("t", 0))[: len(data) - CACHE_MAX]:
            del data[old]
    try:
        with open(_cache_path(), "w", encoding="utf-8") as handle:
            json.dump(data, handle)
    except OSError:
        pass


def _cache_key(kind, model, prompt, tools):
    return hashlib.sha256(json.dumps([kind, model, prompt, tools], sort_keys=True).encode()).hexdigest()


# ---------------------------------------------------------------- talking to Google
def _headers(key):
    return {"x-goog-api-key": key, "Content-Type": "application/json"}


def _explain(reply):
    """A plain sentence for an error answer. Never includes the key."""
    try:
        error = reply.json().get("error", {})
    except Exception:
        error = {}
    message = str(error.get("message", ""))
    status = str(error.get("status", ""))
    code = reply.status_code
    if code in (400, 403) and ("API key" in message or "API_KEY" in message or status == "PERMISSION_DENIED"):
        return "Google did not accept this API key. Check that it is copied completely, and that it is from aistudio.google.com/apikey."
    if code == 429:
        if "PerDay" in message or "per day" in message.lower():
            return "Today's free Gemini limit is used up. It resets at midnight Pacific time (about 8am in Ghana), or add billing to the key in Google AI Studio."
        return "Gemini's free limit is still reached after waiting. " + (quota_detail(reply) or "Try again in a few minutes.")
    if code == 404:
        return "No Gemini model that works with this key was found. Check the key at aistudio.google.com or type a model name in Settings."
    if code >= 500:
        return "Google's Gemini service had a problem. Try again in a moment."
    return ("Gemini refused the request: " + message[:160]) if message else f"Gemini answered with status {code}."


def _retry_after(reply):
    try:
        for detail in reply.json().get("error", {}).get("details", []):
            delay = str(detail.get("retryDelay", ""))
            if delay.endswith("s"):
                return float(delay[:-1])
    except Exception:
        pass
    return 0.0


def _pace(kind, sleep=time.sleep, now=time.time):
    with _lock:
        wait = STATE["last"][kind] + STATE["gap"].get(kind, MIN_GAP[kind]) - now()
        if wait > 0:
            sleep(wait)
        STATE["last"][kind] = now()


def _generate(kind, parts, tools=None, system=None, timeout=90, progress=None, should_stop=None, sleep=time.sleep, now=time.time,
              max_tokens=8192, post=None):
    """One generateContent call with pacing and patient retries. Returns the parsed JSON answer."""
    key = load_key()
    if not key:
        raise GeminiError("Gemini is not set up. Paste your Google AI Studio key in Settings.")
    post = post or httpx.post
    healed = False
    for attempt in range(MAX_RETRIES + 1):
        model = model_for(kind)
        body = {"contents": [{"role": "user", "parts": parts}],
                "generationConfig": {"temperature": 0.2, "maxOutputTokens": max_tokens}}
        if "2.5" in model:  # keep thinking small: it uses output tokens and time, not accuracy we need here
            body["generationConfig"]["thinkingConfig"] = {"thinkingBudget": 1024 if kind == "research" else 0}
        if tools:
            body["tools"] = tools
        if system:
            body["systemInstruction"] = {"parts": [{"text": system}]}
        url = f"{BASE}/models/{model}:generateContent"
        if should_stop and should_stop():
            raise GeminiError("Stopped.")
        _pace(kind, sleep, now)
        try:
            reply = post(url, json=body, headers=_headers(key), timeout=timeout)
        except httpx.TimeoutException as error:
            raise GeminiError("Gemini took too long to answer.") from error
        except httpx.HTTPError as error:
            raise GeminiError("Cannot reach Google. Check the internet connection.") from error
        _count(searched=bool(tools))
        if reply.status_code == 200:
            return reply.json()
        if reply.status_code == 404 and not healed:  # the model name is wrong for this key: choose again from what it can use
            healed = True
            STATE["models"].pop(kind, None)
            data = _read()
            data.pop("auto", None)
            _write(data)
            if resolve_models(key).get(kind) and model_for(kind) != model:
                if progress:
                    progress(f"Gemini: switching to {model_for(kind)}")
                continue
        if reply.status_code == 429 and re.search(r"limit:\s*0\b", reply.text):
            # this model has no free quota on this key at all: stop using it and choose another
            mark_bad(model)
            STATE["models"].pop(kind, None)
            if resolve_models(key).get(kind) and model_for(kind) != model:
                if progress:
                    progress(f"Gemini: {model} has no free quota here, switching to {model_for(kind)}")
                continue
            raise GeminiError(f"This key has no free quota for {model}. " + quota_detail(reply))
        wait = _retry_after(reply)
        if reply.status_code == 429 and "PerDay" not in reply.text and attempt < MAX_RETRIES:
            wait = min(MAX_WAIT, wait + 1 if wait else 15 * (attempt + 1))
            STATE["gap"][kind] = min(25.0, STATE["gap"].get(kind, MIN_GAP[kind]) * 1.5)  # slow down from here on
            if progress:
                progress(f"Gemini's free limit: waiting {int(wait)} seconds, then trying again")
            sleep(wait)
            continue
        if reply.status_code in (500, 502, 503, 504) and attempt < MAX_RETRIES:
            sleep(3 * (attempt + 1))
            continue
        raise GeminiError(_explain(reply))
    raise GeminiError("Gemini is busy. Try again in a minute.")


def _text_of(data):
    candidates = data.get("candidates") or []
    if not candidates:
        reason = (data.get("promptFeedback") or {}).get("blockReason", "")
        raise GeminiError("Gemini returned no answer" + (f" ({reason})." if reason else "."))
    parts = (candidates[0].get("content") or {}).get("parts") or []
    text = "".join(str(p.get("text", "")) for p in parts if not p.get("thought"))
    if not text.strip():
        raise GeminiError("Gemini returned an empty answer" + (f" ({candidates[0].get('finishReason')})." if candidates[0].get("finishReason") else "."))
    return text


def _visited(data):
    seen = []
    candidate = (data.get("candidates") or [{}])[0]
    meta = candidate.get("urlContextMetadata") or candidate.get("url_context_metadata") or {}
    for item in meta.get("urlMetadata") or meta.get("url_metadata") or []:
        url = str(item.get("retrievedUrl") or item.get("retrieved_url") or "")
        status = str(item.get("urlRetrievalStatus") or item.get("url_retrieval_status") or "")
        if url.startswith(("http://", "https://")) and "SUCCESS" in status.upper() and url not in seen:
            seen.append(url)
    return seen


def _searches(data):
    meta = (data.get("candidates") or [{}])[0].get("groundingMetadata") or {}
    return [str(q) for q in (meta.get("webSearchQueries") or [])][:8]


# ---------------------------------------------------------------- what the rest of TillScout calls
def status():
    key = load_key()
    used = usage()
    return {"connected": bool(key), "label": ("Google Gemini (" + _mask(key) + ")") if key else "", "requests": used["requests"],
            "cached": used["cached"], "research_model": model_for("research"), "fast_model": model_for("fast")}


def quota_detail(reply):
    """The part of Google's quota message that says which limit was hit (no key in it)."""
    try:
        message = str(reply.json().get("error", {}).get("message", ""))
    except Exception:
        message = ""
    match = re.search(r"Quota exceeded for metric[^\n]*", message)
    return (match.group(0) if match else message)[:200]


def connect(key):
    """Check the key with Google (listing models costs no quota), then save it."""
    key = re.sub(r"^(?i:bearer)\s+", "", (key or "").strip().strip("\"'`")).strip()
    key = re.sub(r"\s+", "", key)  # a key copied from a web page often carries a line break or space
    if not re.fullmatch(r"[A-Za-z0-9_.~+/=\-]{16,300}", key):
        raise GeminiError("That does not look like a Google AI Studio key. Copy the whole key from aistudio.google.com/apikey (no spaces); Google keys start with AIza or AQ.")
    try:
        reply = httpx.get(f"{BASE}/models", params={"pageSize": 200}, headers={"x-goog-api-key": key}, timeout=20)
    except httpx.HTTPError as error:
        raise GeminiError("Cannot reach Google. Check the internet connection.") from error
    if reply.status_code != 200:
        raise GeminiError(_explain(reply))
    names = [m.get("name", "").replace("models/", "") for m in reply.json().get("models", [])
             if "generateContent" in (m.get("supportedGenerationMethods") or [])]
    STATE["available"] = names
    save_key(key)
    data = _read()
    data.pop("auto", None)  # a new key may have different models
    data.pop("bad", None)
    _write(data)
    chosen = resolve_models(key, names)
    return {"models": [n for n in names if n.startswith("gemini")][:40], "chosen": chosen}


def ask(prompt, timeout=60, kind="fast", progress=None, should_stop=None):
    """One plain question with no tools. Returns the answer text."""
    cache = _cache_key("ask", model_for(kind), prompt, None)
    hit = _cache_get(cache)
    if hit:
        _count(cached=True)
        return hit["text"]
    data = _generate(kind, [{"text": prompt}], timeout=timeout, progress=progress, should_stop=should_stop)
    text = _text_of(data)
    _cache_put(cache, text, [])
    return text


RESEARCH_NOTE = (
    "You can use Google Search and read web pages. Wherever the task says web_search use Google Search, and wherever it says read_page "
    "read that page's address. Read the pages you quote from, and copy quotes exactly. If a page cannot be opened, say so instead of guessing.\n\n"
)


def research(prompt, minutes=4, progress=None, should_stop=None, sleep=time.sleep, now=time.time, post=None):
    """Search and read in a single request. Returns (final_text, visited_urls), like Cogni's research run."""
    emit = progress or (lambda message: None)
    tools = [{"google_search": {}}, {"url_context": {}}]
    full = RESEARCH_NOTE + re.sub(r"(?i)\buse only web_search and read_page\b|\buse web_search and read_page only\b",
                                  "use only Google Search and page reading", prompt)
    cache = _cache_key("research", model_for("research"), full, tools)
    hit = _cache_get(cache)
    if hit:
        _count(cached=True)
        emit("Gemini: using the answer from earlier today")
        return hit["text"], hit["visited"]
    emit("Gemini is searching Google and reading pages")
    data = _generate("research", [{"text": full}], tools=tools, timeout=max(60, int(minutes * 60)), progress=emit,
                     should_stop=should_stop, sleep=sleep, now=now, post=post)
    for query in _searches(data):
        emit(f"Gemini searched: {query[:80]}")
    visited = _visited(data)
    for url in visited[:6]:
        emit(f"Gemini read: {url[:90]}")
    text = _text_of(data)
    _cache_put(cache, text, visited)
    return text, visited


def see(image_bytes, instruction, mode="ocr"):
    """Read a screenshot or photo with Gemini's vision. Returns the text."""
    if len(image_bytes) > 14_000_000:
        raise GeminiError("The picture is too large to send.")
    mime = ("image/png" if image_bytes[:4] == b"\x89PNG" else "image/webp" if image_bytes[8:12] == b"WEBP"
            else "image/gif" if image_bytes[:3] == b"GIF" else "image/jpeg")
    lead = "Read all the text in this image exactly. " if mode == "ocr" else ""
    data = _generate("fast", [{"inline_data": {"mime_type": mime, "data": base64.b64encode(image_bytes).decode("ascii")}},
                              {"text": lead + str(instruction)}], timeout=90, max_tokens=4096)
    return _text_of(data)
