"""TikTok mode: open TikTok in a visible browser window, search for Ghanaian businesses advertising there, read each
public profile, and report who they are and how to reach them.

How it behaves (on purpose):
- It browses like a person: one window, slowly, a few searches, no login is forced.
- It never solves or bypasses a security check or login wall. When TikTok shows one, TillScout waits while the officer
  completes it in the open window, then carries on. If nothing changes it stops and says so.
- It only reads what a public page shows (name, bio, public counts, link in bio, video captions)."""
import json
import os
import random
import re
import time
from urllib.parse import quote

from .domaininfo import EMAIL, GH_PHONE

DEFAULT_QUERIES = [
    "ghana business", "accra online shop", "kumasi shop", "ghana fashion brand", "accra delivery order",
    "ghana skincare", "ghana hair vendor", "accra food vendor", "ghana electronics shop", "ghana momo payment shop",
]
GHANA_WORDS = ("ghana", "accra", "kumasi", "tema", "takoradi", "tamale", "cape coast", "sunyani", "koforidua", "madina",
               "osu", "east legon", "spintex", "adenta", "dansoman", "kasoa", "labadi", "achimota", "lapaz", "kaneshie",
               "ghc", "ghs", "cedi", "cedis", "gh", "gh\u20b5", "\U0001F1EC\U0001F1ED", "+233")
GHANA_RE = re.compile(r"(?<![A-Za-z0-9])(" + "|".join(re.escape(w) for w in GHANA_WORDS) + r")(?![A-Za-z0-9])", re.IGNORECASE)
BUSINESS_WORDS = ("order", "dm to order", "dm for", "delivery", "deliver", "shop", "store", "boutique", "vendor", "available",
                  "price", "whatsapp", "call", "contact", "pay", "momo", "mobile money", "cash on delivery", "wholesale",
                  "retail", "orders", "booking", "brand", "ltd", "limited", "enterprise", "services", "sales", "buy")
CHECK_WORDS = ("verify to continue", "drag the slider", "select 2 objects", "captcha", "security check", "log in to tiktok",
               "sign up for tiktok", "log in to follow")

HANDLE = re.compile(r"tiktok\.com/@([A-Za-z0-9._]{2,40})(?:/video/(\d+))?")


def ghana_signals(text):
    hits = [m.lower() for m in GHANA_RE.findall(text or "")]
    if GH_PHONE.search(text or ""):
        hits.append("Ghana phone number")
    return sorted(set(hits))


def business_signals(text):
    low = (text or "").lower()
    return sorted({w for w in BUSINESS_WORDS if w in low})


def _plus233(number):
    digits = re.sub(r"\D", "", number)
    if digits.startswith("233"):
        digits = digits[3:]
    return "+233" + digits.lstrip("0")


def contacts_from(text, link=""):
    text = text or ""
    phones = sorted({_plus233(m) for m in GH_PHONE.findall(text)})
    emails = sorted({e.lower() for e in EMAIL.findall(text)})
    whatsapp = sorted({m for m in re.findall(r"(?:wa\.me/|api\.whatsapp\.com/send\?phone=)\+?(\d{9,15})", f"{text} {link}")})
    return {"phones": phones[:6], "emails": emails[:4], "whatsapp": whatsapp[:3]}


def find_user(data):
    """Locate the profile record inside TikTok's embedded page data, whatever the page version nests it under."""
    stack = [data]
    while stack:
        item = stack.pop()
        if isinstance(item, dict):
            if "uniqueId" in item and ("signature" in item or "nickname" in item):
                return item
            stack.extend(item.values())
        elif isinstance(item, list):
            stack.extend(item)
    return None


def find_stats(data, unique_id):
    stack = [data]
    while stack:
        item = stack.pop()
        if isinstance(item, dict):
            if "followerCount" in item and ("videoCount" in item or "heartCount" in item):
                return item
            stack.extend(item.values())
        elif isinstance(item, list):
            stack.extend(item)
    return {}


def parse_profile_html(html):
    """Name, bio, counts and link in bio from a public profile page. Empty dict when nothing could be read."""
    match = re.search(r'<script[^>]*id="(?:__UNIVERSAL_DATA_FOR_REHYDRATION__|SIGI_STATE)"[^>]*>(.*?)</script>', html or "", re.S)
    if not match:
        return {}
    try:
        data = json.loads(match.group(1))
    except ValueError:
        return {}
    user = find_user(data)
    if not user:
        return {}
    stats = find_stats(data, user.get("uniqueId")) or {}
    link = ""
    bio_link = user.get("bioLink")
    if isinstance(bio_link, dict):
        link = str(bio_link.get("link", ""))
    return {"handle": str(user.get("uniqueId", "")), "name": str(user.get("nickname", "")), "bio": str(user.get("signature", "")),
            "verified": bool(user.get("verified")), "followers": int(stats.get("followerCount", 0) or 0),
            "videos": int(stats.get("videoCount", 0) or 0), "link": link,
            "region": str(user.get("region", "")), "business_account": bool(user.get("commerceUserInfo", {}).get("commerceUser")) if isinstance(user.get("commerceUserInfo"), dict) else False}


def collect_anchors(anchors):
    """anchors: [{"href","text"}] from a search page -> {handle: {"videos":[{url,caption}], "text": ...}}."""
    found = {}
    for anchor in anchors:
        match = HANDLE.search(anchor.get("href", ""))
        if not match:
            continue
        handle = match.group(1)
        entry = found.setdefault(handle, {"videos": [], "text": ""})
        text = " ".join(str(anchor.get("text", "")).split())[:300]
        if match.group(2):
            url = f"https://www.tiktok.com/@{handle}/video/{match.group(2)}"
            if url not in {v["url"] for v in entry["videos"]} and len(entry["videos"]) < 5:
                entry["videos"].append({"url": url, "caption": text})
        if text and text not in entry["text"]:
            entry["text"] = (entry["text"] + " " + text).strip()[:600]
    return found


def judge(handle, profile, seen_text):
    """Combine bio, captions and search text into Ghana and business evidence and an overall confidence."""
    blob = " ".join([profile.get("name", ""), profile.get("bio", ""), seen_text or "", profile.get("region", "")])
    ghana = ghana_signals(blob)
    if profile.get("region", "").upper() == "GH":
        ghana.append("TikTok region GH")
    business = business_signals(blob)
    if profile.get("link"):
        business.append("link in bio")
    if profile.get("business_account"):
        business.append("TikTok business account")
    score = (2 if len(ghana) >= 2 else 1 if ghana else 0) + (2 if len(business) >= 3 else 1 if business else 0)
    confidence = "High" if score >= 4 else "Medium" if score >= 3 else "Low"
    return {"ghana_signals": sorted(set(ghana)), "business_signals": sorted(set(business)), "score": score,
            "confidence": confidence, "keep": bool(ghana) and bool(business)}


PROFILE_INSTRUCTION = (
    "This is a screenshot of a public TikTok profile page. Write down exactly the text you can read in the bio and in the video cover "
    "pictures: phone and WhatsApp numbers, emails, addresses, shop or business names, prices and any way of paying that is named "
    "(MoMo, cash on delivery, bank transfer, cards). Do not guess anything that is not visible.")


LOGIN_WALL = re.compile(r"log in to (search|tiktok|follow|continue)|use qr code|use phone or email|continue with (facebook|google|apple)|sign up for tiktok|verify to continue|drag the slider|captcha|security check", re.IGNORECASE)


def login_wall(text):
    """True when TikTok is showing its login pop-up or a security check instead of results."""
    return bool(LOGIN_WALL.search(str(text or "")))


LOGIN_BUTTON = re.compile(r'(?:button|link)\s+"log in"', re.IGNORECASE)


def _needs_person(text):
    low = (text or "").lower()
    return any(w in low for w in CHECK_WORDS)


def _open_context(playwright, profile_dir, headless=True):
    last = None
    for options in ({"channel": "msedge"}, {"channel": "chrome"}, {}):
        try:
            return playwright.chromium.launch_persistent_context(
                profile_dir, headless=headless, viewport={"width": 1280, "height": 900}, locale="en-GH", **options)
        except Exception as error:
            last = error
    raise last


def keep_one_tab(context, main):
    """Pop-ups and links that open in a new tab are closed straight away, so only the one tab TillScout uses ever exists."""
    def on_page(new):
        if new is not main():
            try:
                new.close()
            except Exception:
                pass
    try:
        context.on("page", on_page)
    except Exception:
        pass


def goto_with_retry(page, url, tries=3, timeout=45000):
    """Open a page. A freshly started browser often redirects its first tab, which interrupts the first navigation,
    and a name lookup can fail once on a busy network, so try again a couple of times before giving up."""
    last = None
    for attempt in range(tries):
        try:
            page.goto(url, wait_until="domcontentloaded", timeout=timeout)
            return None
        except Exception as error:
            last = str(error)
            page.wait_for_timeout(2000 + 1500 * attempt)
    if "ERR_NAME_NOT_RESOLVED" in (last or "") or "ERR_INTERNET_DISCONNECTED" in (last or "") or "ERR_PROXY" in (last or ""):
        return "TikTok could not be reached from this computer. Check the internet connection, VPN or proxy, and that tiktok.com is not blocked on this network."
    return (last or "unknown error").splitlines()[0][:160]


def _wait_for(page, ready, progress, should_stop, seconds=150):
    """Wait while the officer completes a security check or login in the open window. Never interacts with it."""
    end = time.time() + seconds
    told = False
    while time.time() < end:
        if should_stop():
            return False
        try:
            body = page.inner_text("body", timeout=3000)
        except Exception:
            body = ""
        if ready(page) and not _needs_person(body[:1500]):
            return True
        if not told:
            progress("TikTok is asking for a check or login. Complete it in the TikTok window; TillScout will carry on by itself.")
            told = True
        page.wait_for_timeout(2500)
    return False


ANCHORS_JS = """() => [...document.querySelectorAll('a[href*="/@"]')].map(a => {
  let node = a, text = '';
  for (let i = 0; i < 4 && node; i++) { text = (node.innerText || '').trim(); if (text.length > 20) break; node = node.parentElement; }
  return {href: a.href, text: (text || a.getAttribute('title') || '').slice(0, 300)};
})"""


PACE = {"careful": 1.8, "normal": 1.0, "fast": 0.6}
RATE_LIMIT = re.compile(r"too many requests|try again later|rate limit|temporarily (?:blocked|unavailable)|unusual (?:traffic|activity)|something went wrong|maximum number of attempts", re.I)
PROFILE_DOM_JS = """() => {
  const q = (s) => { const n = document.querySelector(s); return n ? (n.innerText || n.textContent || '').trim() : ''; };
  const link = document.querySelector('[data-e2e="user-link"]');
  const videos = [...document.querySelectorAll('a[href*="/video/"]')].slice(0, 16).map(a => ({
    url: a.href, caption: ((a.querySelector('img') || {}).alt || a.getAttribute('title') || a.innerText || '').trim().slice(0, 300)}));
  return {name: q('[data-e2e="user-subtitle"]') || q('h2[data-e2e="user-subtitle"]'), title: q('[data-e2e="user-title"]'), bio: q('[data-e2e="user-bio"]'),
          followers: q('[data-e2e="followers-count"]'), likes: q('[data-e2e="likes-count"]'), link: link ? (link.href || link.innerText) : '', videos};
}"""


def parse_profile_dom(data):
    """The profile as the page shows it (used when TikTok's embedded data is missing). {} when nothing readable."""
    data = data or {}
    if not (data.get("bio") or data.get("title") or data.get("name")):
        return {}
    link = str(data.get("link") or "")
    match = re.search(r"[?&]q=([^&]+)", link)
    if match:
        from urllib.parse import unquote
        link = unquote(match.group(1))
    return {"handle": str(data.get("title", "")), "name": str(data.get("name", "")) or str(data.get("title", "")), "bio": str(data.get("bio", "")),
            "verified": False, "followers": _count(data.get("followers")), "videos": len(data.get("videos") or []), "link": link,
            "region": "", "business_account": False}


def challenge_kind(text, status=None):
    """What kind of stop TikTok is showing: 'captcha', 'login', 'limit' (too many requests) or '' (none)."""
    low = str(text or "")[:2500]
    if status in (403, 429):
        return "limit"
    if re.search(r"captcha|verify to continue|drag the slider|select 2 objects|puzzle|security check|rotate the", low, re.I):
        return "captcha"
    if RATE_LIMIT.search(low):
        return "limit"
    if login_wall(low):
        return "login"
    return ""


def _alert_person(page, say, message, beep=True):
    """Tell the person something needs them: a message in TillScout, a sound, and the browser window brought to the front."""
    say(message, None, None, True)
    if beep:
        try:
            import winsound
            winsound.MessageBeep()
        except Exception:
            pass
    try:
        page.bring_to_front()
    except Exception:
        pass


class Checkpoint:
    """A small file that remembers an unfinished TikTok run (searches done, accounts found, accounts kept) so it can be continued."""

    def __init__(self, path, queries):
        self.path, self.queries = path, queries
        self.state = {"queries": queries, "done": [], "seen": {}, "rows": [], "done_handles": [], "notes": []}

    def load(self):
        try:
            with open(self.path, encoding="utf-8") as handle:
                saved = json.load(handle)
            if saved.get("queries") == self.queries:
                self.state = saved
                return True
        except Exception:
            pass
        return False

    def save(self):
        if not self.path:
            return
        try:
            with open(self.path, "w", encoding="utf-8") as handle:
                json.dump(self.state, handle)
        except Exception:
            pass

    def clear(self):
        try:
            if self.path and os.path.exists(self.path):
                os.remove(self.path)
        except Exception:
            pass


def checkpoint_summary(path):
    try:
        with open(path, encoding="utf-8") as handle:
            saved = json.load(handle)
        return {"queries": len(saved.get("queries", [])), "done": len(saved.get("done", [])), "found": len(saved.get("seen", {})), "kept": len(saved.get("rows", []))}
    except Exception:
        return None


def collect(queries=None, max_profiles=40, scrolls=5, progress=None, should_stop=None, data_dir_path=".",
            lookup_site=None, profile_ai=None, show_window=False, see=None, pace="normal", resume=False, skip_handles=(), extra_queries=(), social_browser=True,
            confirmed=None, challenge_minutes=8, beep=True):
    """Run the whole TikTok pass. progress(event) gets {"message","percent","row"?}. Returns a batch dict.
    It never solves a check or login: it alerts you, waits while you do it, and carries on. After a block it slows down; if the block repeats it stops cleanly and keeps what it has."""
    from datetime import datetime, timezone

    from playwright.sync_api import sync_playwright
    emit = progress or (lambda event: None)
    stopped = should_stop or (lambda: False)
    queries = [q.strip() for q in (queries or DEFAULT_QUERIES) if q.strip()][:200]
    speed = {"factor": PACE.get(pace, 1.0)}
    seen, notes, rows = {}, [], []
    skip_handles = {h.lower() for h in skip_handles}
    outcome = {"kind": "tiktok", "title": "TikTok businesses", "created": datetime.now(timezone.utc).isoformat(),
               "queries": queries, "rows": rows, "notes": notes, "count": 0, "stopped": False}
    checkpoint = Checkpoint(os.path.join(data_dir_path, "tiktok-checkpoint.json"), queries)
    resumed = resume and checkpoint.load()
    if resumed:
        seen.update(checkpoint.state["seen"])
        rows.extend(checkpoint.state["rows"])
        notes.extend(checkpoint.state["notes"])

    def say(message, percent=None, row=None, login=None):
        event = {"message": message, "percent": percent, "row": row}
        if login is not None:
            event["login"] = login
        emit(event)

    def nap(page_, low, high):
        page_.wait_for_timeout(int(random.randint(low, high) * speed["factor"]))

    if resumed:
        say(f"Continuing the earlier run: {len(checkpoint.state['done'])} searches and {len(rows)} accounts already done.", 1)
    blocks = {"count": 0}
    reader = None
    with sync_playwright() as playwright:
        profile_dir = os.path.join(data_dir_path, "tiktok-profile")
        holder = {"context": None, "page": None, "hidden": not show_window}

        def open_browser(hidden):
            if holder["context"] is not None:
                try:
                    holder["context"].close()
                except Exception:
                    pass
            holder["context"] = _open_context(playwright, profile_dir, headless=hidden)
            holder["hidden"] = hidden
            page_ = holder["context"].new_page()  # the browser's own first tab keeps redirecting while it starts up
            for other in list(holder["context"].pages):
                if other is not page_:
                    try:
                        other.close()
                    except Exception:
                        pass
            holder["page"] = page_
            keep_one_tab(holder["context"], lambda: holder["page"])
            return page_

        def show_window_for_person(url):
            """TikTok wants a person (check or login): reopen the same browser profile visibly, once."""
            say("TikTok needs a person (a check or login). Opening its window so you can complete it.")
            page_ = open_browser(False)
            goto_with_retry(page_, url)
            page_.wait_for_timeout(3000)
            return page_

        def clear_with_person(page_, ready, kind):
            """A check or login is showing: alert the person, wait for them, slow down afterwards. False if it was not cleared."""
            blocks["count"] += 1
            if confirmed is not None:
                confirmed.clear()
            speed["factor"] = min(4.0, speed["factor"] * 1.4)
            wording = {"captcha": "a security check (CAPTCHA)", "login": "a login", "limit": "a 'too many requests' pause"}.get(kind, "a check")
            if kind == "limit":
                _alert_person(page_, say, "TikTok is asking TillScout to slow down. Waiting two minutes, then trying again (no action needed).", beep=False)
                end = time.time() + 120
                while time.time() < end and not stopped():
                    page_.wait_for_timeout(2000)
                return not stopped()
            _alert_person(page_, say, f"TikTok is showing {wording}. Complete it yourself in the TikTok window (TillScout does not solve it). "
                                      f"It carries on by itself, or click 'I have logged in'. Waiting up to {challenge_minutes} minutes.", beep=beep)
            end = time.time() + challenge_minutes * 60
            cleared = False
            while time.time() < end and not stopped():
                if confirmed is not None and confirmed.is_set():
                    cleared = True
                    break
                try:
                    body = page_.inner_text("body", timeout=3000)
                except Exception:
                    body = ""
                if ready(page_) and not challenge_kind(body):
                    cleared = True
                    break
                page_.wait_for_timeout(2500)
            say("Carrying on." if cleared else "That was not cleared in time.", None, None, False)
            return cleared

        def too_many_blocks():
            if blocks["count"] >= 4:
                notes.append("TikTok stopped TillScout several times, so it stopped here and kept what it had. Continue later with 'Continue the last unfinished run'.")
                return True
            return False

        page = open_browser(holder["hidden"])
        try:
            def search_one(query, scroll_n, label, percent):
                nonlocal page
                say(label, percent)
                tag = query.lstrip("#").replace(" ", "") if query.startswith("#") else ""
                url = ("https://www.tiktok.com/tag/" + quote(tag)) if tag else ("https://www.tiktok.com/search/video?q=" + quote(query))
                try:
                    problem = goto_with_retry(page, url)
                except Exception as error:
                    problem = str(error)[:100]
                    if "closed" in problem.lower():
                        page = open_browser(holder["hidden"])
                if problem:
                    notes.append(problem if "could not be reached" in problem else f"Could not open the search for '{query}': {problem}")
                    if "could not be reached" in problem:
                        return "stop"  # the same problem would repeat for every search
                    return "skip"
                nap(page, 3000, 4200)
                has_results = lambda p: p.locator('a[href*="/@"]').count() > 0  # noqa: E731
                try:
                    kind = challenge_kind(page.inner_text("body", timeout=3000)) if not has_results(page) else ""
                except Exception:
                    kind = ""
                if not has_results(page) and holder["hidden"] and kind != "limit":
                    page = show_window_for_person(url)
                if not has_results(page):
                    if not clear_with_person(page, has_results, kind or "login"):
                        notes.append(f"TikTok showed no results for '{query}' (a security check, a login wall, or nothing posted).")
                        return "skip"
                    if kind == "limit":
                        goto_with_retry(page, url)
                        nap(page, 3000, 4200)
                for _ in range(scroll_n):
                    if stopped():
                        break
                    page.mouse.wheel(0, random.randint(900, 1400))
                    nap(page, 1500, 2600)
                try:
                    anchors = page.evaluate(ANCHORS_JS)
                except Exception:
                    anchors = []
                for handle, entry in collect_anchors(anchors).items():
                    known = seen.setdefault(handle, {"videos": [], "text": "", "queries": []})
                    known["videos"] = (known["videos"] + [v for v in entry["videos"] if v["url"] not in {x["url"] for x in known["videos"]}])[:5]
                    known["text"] = (known["text"] + " " + entry["text"]).strip()[:800]
                    if query not in known["queries"]:
                        known["queries"].append(query)
                return "ok"


            def note_new():
                known_done = set(checkpoint.state["done_handles"]) | {r["handle"] for r in rows}
                return [h for h in seen if h not in known_done and h.lower() not in skip_handles]

            todo = [q for q in queries if q not in checkpoint.state["done"]]
            for number, query in enumerate(todo, start=1):
                if stopped() or too_many_blocks():
                    break
                got = search_one(query, scrolls, f"Searching TikTok: {query}", int(25 * (number - 1) / max(len(todo), 1)))
                if got == "stop":
                    break
                if got == "ok":
                    checkpoint.state.update(done=checkpoint.state["done"] + [query], seen=seen, rows=rows, notes=list(notes))
                    checkpoint.save()

            # Accounts already kept in earlier runs are skipped, so look further until there are enough NEW ones:
            # first scroll the same searches much deeper (older posts, new accounts), then try wider phrases.
            if skip_handles and not stopped() and not too_many_blocks():
                for label, round_queries, depth in (("deeper", [q for q in queries], max(scrolls * 3, 12)), ("wider", list(extra_queries or []), scrolls * 2)):
                    if len(note_new()) >= max_profiles or stopped() or too_many_blocks():
                        break
                    say(f"{len(note_new())} new accounts so far (wanted {max_profiles}): searching {label} for more", 26)
                    for query in round_queries:
                        if len(note_new()) >= max_profiles or stopped() or too_many_blocks():
                            break
                        if search_one(query, depth, f"Looking for new accounts ({label}): {query}", 26) == "stop":
                            break
                        checkpoint.state.update(seen=seen)
                        checkpoint.save()
                if len(note_new()) < max_profiles:
                    notes.append(f"Only {len(note_new())} accounts that are not already in your history were found (wanted {max_profiles}).")

            done_handles = set(checkpoint.state["done_handles"]) | {r["handle"] for r in rows}
            ranked = sorted(seen, key=lambda h: (-len(seen[h]["queries"]), -len(seen[h]["videos"])))
            handles = [h for h in ranked if h not in done_handles and h.lower() not in skip_handles][:max_profiles]
            skipped_known = len([h for h in ranked if h.lower() in skip_handles])
            say(f"Found {len(seen)} accounts; reading {len(handles)} profiles" + (f" ({skipped_known} already seen in earlier runs are skipped)" if skipped_known else ""), 25)
            retry = []

            def read_one(handle, wait_scale=1.0):
                profile, videos = {}, []
                problem = goto_with_retry(page, f"https://www.tiktok.com/@{handle}", tries=2)
                if problem:
                    return None, problem
                page.wait_for_timeout(int(2500 * wait_scale * speed["factor"]))
                profile = parse_profile_html(page.content())
                if not profile:
                    try:
                        dom = page.evaluate(PROFILE_DOM_JS)
                        profile = parse_profile_dom(dom)
                        videos = dom.get("videos", []) if isinstance(dom, dict) else []
                    except Exception:
                        pass
                if not profile:
                    ready = lambda p: bool(parse_profile_html(p.content())) or bool(parse_profile_dom(p.evaluate(PROFILE_DOM_JS)))  # noqa: E731
                    try:
                        body = page.inner_text("body", timeout=3000)
                    except Exception:
                        body = ""
                    kind = challenge_kind(body)
                    if kind:
                        if clear_with_person(page, ready, kind):
                            profile = parse_profile_html(page.content()) or parse_profile_dom(page.evaluate(PROFILE_DOM_JS))
                    elif _wait_for(page, ready, say, stopped, seconds=40):
                        profile = parse_profile_html(page.content()) or parse_profile_dom(page.evaluate(PROFILE_DOM_JS))
                if profile and not videos:
                    try:  # scroll a little: the latest posts' captions often name prices and how to pay
                        for _ in range(2):
                            page.mouse.wheel(0, 900)
                            page.wait_for_timeout(int(700 * speed["factor"]))
                        videos = page.evaluate(PROFILE_DOM_JS).get("videos", [])
                    except Exception:
                        videos = []
                profile["_videos"] = videos
                return profile, ""

            def keep(handle, profile):
                verdict = judge(handle, profile, seen[handle]["text"] + " " + " ".join(v.get("caption", "") for v in profile.get("_videos", [])))
                if not verdict["keep"]:
                    return
                contacts = contacts_from(f"{profile.get('bio', '')} {seen[handle]['text']}", profile.get("link", ""))
                merged = list({v["url"]: v for v in seen[handle]["videos"] + profile.get("_videos", [])}.values())[:16]
                row = {"handle": handle, "url": f"https://www.tiktok.com/@{handle}", "name": profile.get("name", ""),
                       "bio": profile.get("bio", ""), "followers": profile.get("followers", 0), "verified": profile.get("verified", False),
                       "link": profile.get("link", ""), "queries": seen[handle]["queries"], "videos": merged,
                       "readable": bool(profile), **contacts, **verdict, "site": None, "new": True}
                rows.append(row)
                say(f"Kept @{handle}", None, row)

            for number, handle in enumerate(handles, start=1):
                if stopped() or too_many_blocks():
                    break
                say(f"Reading @{handle}", 25 + int(45 * number / max(len(handles), 1)))
                try:
                    profile, problem = read_one(handle)
                    if problem:
                        notes.append(f"@{handle}: {problem}")
                        retry.append(handle)
                        continue
                    if not profile:
                        retry.append(handle)
                    else:
                        keep(handle, profile)
                except Exception as error:
                    notes.append(f"@{handle}: {str(error)[:80]}")
                    if "closed" in str(error).lower():  # the browser window was closed or crashed: start it again
                        try:
                            page = open_browser(holder["hidden"])
                        except Exception:
                            break
                    retry.append(handle)
                checkpoint.state["done_handles"].append(handle)
                checkpoint.state.update(rows=rows, notes=list(notes))
                checkpoint.save()
                nap(page, 1800, 3500)

            if retry and not stopped() and not too_many_blocks():
                say(f"Trying {len(retry)} accounts again that did not load the first time", 70)
                nap(page, 4000, 7000)
                for handle in retry[:15]:
                    if stopped():
                        break
                    try:
                        profile, problem = read_one(handle, wait_scale=1.8)
                        if profile:
                            keep(handle, profile)
                    except Exception:
                        continue
                    nap(page, 2500, 4500)
        finally:
            try:
                holder["context"].close()
            except Exception:
                pass

    if social_browser and not stopped():
        reader = _social_reader(data_dir_path, say, stopped, confirmed, show_window, beep)
    try:
        result = _finish(outcome, rows, notes, say, stopped, lookup_site, profile_ai, reader=reader)
    finally:
        if reader:
            reader.close()
    if not stopped() and not too_many_blocks():
        checkpoint.clear()
    else:
        checkpoint.state.update(rows=rows, notes=list(notes))
        checkpoint.save()
    return result


def _social_reader(data_dir_path, say, stopped, confirmed, show, beep):
    from .socialpages import BrowserReader
    return BrowserReader(data_dir_path, say, stopped, confirmed=confirmed, show=show, beep=beep)


def _finish(outcome, rows, notes, say, stopped, lookup_site, profile_ai, reader=None):
    from . import social
    from .fetcher import get_page
    deep = [r for r in rows if not stopped()]
    for number, row in enumerate(deep, start=1):
        say(f"Reading how @{row['handle']} takes orders and payment", 66 + int(4 * number / max(len(deep), 1)))
        try:
            social.enrich_row(row, lambda url: get_page(url, use_browser=False))
        except Exception as error:
            row["payment"] = {"methods": [], "cues": [], "channel": "Undetermined", "error": str(error)[:100]}
    from . import socialpages
    for number, row in enumerate(deep, start=1):
        if stopped():
            break
        say(f"Following @{row['handle']}'s links to Instagram, Facebook and other pages", 68 + int(2 * number / max(len(deep), 1)))
        try:
            row["profiles"] = socialpages.read_profiles(row, lambda url: get_page(url, use_browser=False), browser=reader, stopped=stopped)
        except Exception as error:
            row["profiles"] = []
            row["profiles_error"] = str(error)[:100]
    rows.sort(key=lambda r: (-(r.get("score") or 0), -(r.get("followers") or 0)))
    for number, row in enumerate(deep, start=1):
        target = social.best_website(row)
        if target and lookup_site:
            say(f"Checking the website of @{row['handle']}", 70 + int(10 * number / max(len(deep), 1)))
            try:
                row["site"] = lookup_site(target)
            except Exception as error:
                row["site_error"] = str(error)[:120]
    outcome["count"] = len(rows)
    outcome["stopped"] = stopped()
    notes[:] = list(dict.fromkeys(notes))  # the same message once, not once per search
    if not rows and not notes:
        notes.append("No Ghanaian business accounts were found for these searches.")
    return outcome


# ---------------------------------------------------------------- through a registered computer (when this network blocks TikTok)
LINK_LINE = re.compile(r'^\[\d+\]\s+link\s+"(.*?)"\s+->\s+(\S+)\s*$')


def anchors_from_reads(outputs):
    """Links to accounts and videos from the browser agent's `read` results -> [{"href","text"}]."""
    anchors = []
    for output in outputs:
        for line in str(output or "").splitlines():
            match = LINK_LINE.match(line.strip())
            if not match:
                continue
            href = match.group(2)
            if href.startswith("/@"):
                href = "https://www.tiktok.com" + href
            if "/@" in href:
                anchors.append({"href": href, "text": match.group(1)})
    return anchors


def _count(text):
    match = re.match(r"^([\d][\d.,]*)\s*([KMBkmb]?)$", str(text or "").strip())
    if not match:
        return 0
    factor = {"": 1, "k": 1_000, "m": 1_000_000, "b": 1_000_000_000}[match.group(2).lower()]
    return int(float(match.group(1).replace(",", "")) * factor)


def parse_profile_text(output, handle):
    """Name, bio, followers and link in bio from what a browser read of a public profile page. {} when nothing useful."""
    text = str(output or "")
    title = (re.search(r"^PAGE:\s*(.*)$", text, re.MULTILINE) or [None, ""])[1]
    name = re.sub(r"\s*\(@.*$|\s*\|\s*TikTok.*$", "", title).strip()
    body_match = re.search(r"\nTEXT:\n(.*?)\n\nELEMENTS", text, re.DOTALL)
    body = body_match.group(1) if body_match else ""
    lines = [l.strip() for l in body.splitlines() if l.strip()]
    followers = 0
    stats_at = -1
    for index, line in enumerate(lines):
        found = re.search(r"([\d][\d.,]*\s?[KMBkmb]?)\s*Followers", line, re.IGNORECASE)
        if found:
            followers, stats_at = _count(found.group(1).replace(" ", "")), index
            break
        if line.lower() == "followers" and index > 0 and _count(lines[index - 1]):
            followers, stats_at = _count(lines[index - 1]), index
            break
    stop = {"videos", "reposts", "liked", "favorites", "popular", "latest", "oldest", "log in", "sign up"}
    bio = []
    for line in lines[stats_at + 1:stats_at + 8] if stats_at >= 0 else []:
        if line.lower() in stop or re.fullmatch(r"[\d.,KMBkmb ]+(Likes|Following|Followers)?", line):
            continue
        bio.append(line)
        if len(bio) >= 4:
            break
    link = ""
    for line in text.split("ELEMENTS", 1)[-1].splitlines():
        match = LINK_LINE.match(line.strip())
        if match and match.group(2).startswith("http") and "tiktok.com" not in match.group(2) and len(match.group(2)) < 80:
            link = match.group(2)
            break
    if not (followers or bio):
        return {}
    return {"handle": handle, "name": name, "bio": " ".join(bio)[:400], "verified": False, "followers": followers, "videos": 0, "link": link,
            "region": "", "business_account": False}


def signed_in(text):
    return bool(text) and not login_wall(text) and not LOGIN_BUTTON.search(str(text))


def login_gate(relay, say, stopped, confirmed=None, minutes=10, sleep=time.sleep):
    """Make sure TikTok is signed in on the chosen computer before searching. When it is not, open TikTok's login page there and wait
    until the person signs in (seen on the page) or clicks 'I have logged in'. Returns True when it is safe to carry on."""
    try:
        if signed_in(relay.page("https://www.tiktok.com/")):
            return True
        say(f"Not signed in to TikTok on {getattr(relay, 'name', '') or 'the chosen computer'}. Opening the login page.", 3)
        relay.page("https://www.tiktok.com/login")
    except Exception as error:
        say("Could not check the TikTok sign-in: " + str(error)[:100], 3)
        return True
    say("Log in to TikTok in the browser window on " + (getattr(relay, "name", "") or "that computer") + ". TillScout is waiting; click 'I have logged in' when you are done.", 4)
    say(None, 4, login=True)
    deadline = time.time() + minutes * 60
    try:
        while time.time() < deadline and not stopped():
            if confirmed is not None and confirmed.is_set():
                return True
            sleep(4)
            try:
                text = relay.page()
            except Exception:
                continue
            url = (re.search(r"^URL:\s*(\S+)", text, re.MULTILINE) or [None, ""])[1]
            if "/login" not in url and signed_in(text):
                return True
        return False
    finally:
        say(None, 5, login=False)


def collect_remote(relay, queries=None, max_profiles=40, scrolls=3, progress=None, should_stop=None, lookup_site=None, profile_ai=None, see=None, confirmed=None,
                   skip_handles=(), extra_queries=()):
    """The same pass as collect(), with every page opened by a registered computer's browser (a hidden one, no TikTok login).
    Reads text rather than the page's data, so followers and bios are best effort. If TikTok shows a check, it says so."""
    from datetime import datetime, timezone
    emit = progress or (lambda event: None)
    stopped = should_stop or (lambda: False)
    queries = [q.strip() for q in (queries or DEFAULT_QUERIES) if q.strip()][:20]
    seen, notes, rows = {}, [], []
    outcome = {"kind": "tiktok", "title": "TikTok businesses", "created": datetime.now(timezone.utc).isoformat(), "queries": queries, "rows": rows,
               "notes": notes, "count": 0, "stopped": False, "via": getattr(relay, "name", "") or "remote computer"}

    def say(message, percent=None, row=None, login=None):
        event = {"message": message, "percent": percent, "row": row}
        if login is not None:
            event["login"] = login
        emit(event)

    if not login_gate(relay, say, stopped, confirmed):
        notes.append("TikTok was not signed in on " + outcome["via"] + " in time, so no search was made. Run it again and log in when the window opens.")
        queries = []
    skip_handles = {h.lower() for h in skip_handles}

    def search_one(query, scroll_n, label, percent):
        say(label, percent)
        try:
            outputs = relay.browse("https://www.tiktok.com/search/video?q=" + quote(query), scrolls=scroll_n, wait={
                "needed": lambda outs: any(login_wall(o) or _needs_person(o) or LOGIN_BUTTON.search(str(o)) for o in outs), "settle": 4,
                "ready": lambda outs: bool(anchors_from_reads(outs)) and not any(login_wall(o) for o in outs),
                "minutes": 5, "stopped": stopped,
                "notify": lambda: say(f"TikTok wants you to log in or pass a check. Do it in the browser window on {outcome['via']}; TillScout waits up to 5 minutes and carries on by itself. The sign-in is kept for next time.", 5)})
        except Exception as error:
            notes.append(f"{outcome['via']} could not open the TikTok search for '{query}': {str(error)[:100]}")
            return
        anchors = [] if any(login_wall(o) for o in outputs) else anchors_from_reads(outputs)
        if not anchors:
            if any(login_wall(o) or _needs_person(o) for o in outputs):
                notes.append(f"TikTok showed a security check or login on {outcome['via']} for '{query}'. Complete it once in that computer's browser (Dwenlite, Your devices, watch the browser), then run this again.")
            else:
                notes.append(f"TikTok showed no results for '{query}' on {outcome['via']}.")
            return
        for handle, entry in collect_anchors(anchors).items():
            known = seen.setdefault(handle, {"videos": [], "text": "", "queries": []})
            known["videos"] = (known["videos"] + [v for v in entry["videos"] if v["url"] not in {x["url"] for x in known["videos"]}])[:5]
            known["text"] = (known["text"] + " " + entry["text"]).strip()[:800]
            if query not in known["queries"]:
                known["queries"].append(query)

    def new_handles():
        return [h for h in seen if h.lower() not in skip_handles]

    for number, query in enumerate(queries, start=1):
        if stopped():
            break
        search_one(query, scrolls, f"Searching TikTok through {outcome['via']}: {query}", int(25 * (number - 1) / max(len(queries), 1)))
    if skip_handles and queries and not stopped():  # keep looking (deeper, then wider) until there are enough accounts not already in the history
        for label, round_queries, depth in (("deeper", queries, min(scrolls * 3, 12)), ("wider", list(extra_queries or [])[:12], scrolls * 2)):
            if len(new_handles()) >= max_profiles or stopped():
                break
            say(f"{len(new_handles())} new accounts so far (wanted {max_profiles}): searching {label} for more", 26)
            for query in round_queries:
                if len(new_handles()) >= max_profiles or stopped():
                    break
                search_one(query, depth, f"Looking for new accounts ({label}): {query}", 26)
        if len(new_handles()) < max_profiles:
            notes.append(f"Only {len(new_handles())} accounts that are not already in your history were found (wanted {max_profiles}).")

    handles = [h for h in sorted(seen, key=lambda h: (-len(seen[h]["queries"]), -len(seen[h]["videos"]))) if h.lower() not in skip_handles][:max_profiles]
    say(f"Found {len(seen)} accounts; reading {len(handles)} profiles" + (f" ({len(seen) - len(new_handles())} already in your history are skipped)" if skip_handles else ""), 25)
    for number, handle in enumerate(handles, start=1):
        if stopped():
            break
        say(f"Reading @{handle}", 25 + int(45 * number / max(len(handles), 1)))
        url = f"https://www.tiktok.com/@{handle}"
        profile = {}
        try:
            profile = parse_profile_text((relay.browse(url, 0) or [""])[0], handle)
        except Exception as error:
            notes.append(f"@{handle}: {str(error)[:80]}")
        verdict = judge(handle, profile, seen[handle]["text"])
        if not verdict["keep"]:
            continue
        image_text = ""
        if see:
            try:
                say(f"Dwenlite is reading the pictures on @{handle}", None)
                image_text = (see(relay.screenshot(url), PROFILE_INSTRUCTION) or "").strip()
            except Exception as error:
                notes.append(f"@{handle}: picture reading failed ({str(error)[:60]})")
        contacts = contacts_from(f"{profile.get('bio', '')} {seen[handle]['text']} {image_text}", profile.get("link", ""))
        row = {"handle": handle, "url": url, "name": profile.get("name", ""), "bio": profile.get("bio", ""), "followers": profile.get("followers", 0),
               "verified": False, "link": profile.get("link", ""), "queries": seen[handle]["queries"], "videos": seen[handle]["videos"],
               "readable": bool(profile), "image_text": image_text[:1200], **contacts, **verdict, "site": None, "profile_ai": None, "new": True}
        rows.append(row)
        say(f"Kept @{handle}", None, row)
    return _finish(outcome, rows, notes, say, stopped, lookup_site, profile_ai)
