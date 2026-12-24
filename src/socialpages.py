"""Reading a business's pages on Instagram, Facebook, X, YouTube, LinkedIn, Telegram and other platforms, and joining them up.

Two ways in, both of them yours and public:
  * public pages: what a platform shows to anyone who has not logged in (its title and description tags and visible text);
  * your own signed-in browser: a separate TillScout browser profile that YOU log in to once, in a window you can see. TillScout
    never types a password, never solves a login or security check for you, and only reads pages that your account can see.
Pages are joined into one identity (shared phone, email, website, handle or name) so an Instagram page, a Facebook page, a TikTok account
and a website that point at each other are shown as one business, with the reason."""
import re
import time
from urllib.parse import parse_qs, unquote, urlparse

from bs4 import BeautifulSoup

from . import signals, social

PLATFORMS = (
    ("Instagram", ("instagram.com", "instagr.am"), ("p", "reel", "reels", "explore", "stories", "accounts", "tv", "direct", "about", "developer", "legal")),
    ("Facebook", ("facebook.com", "fb.com", "fb.me", "m.facebook.com", "web.facebook.com"), ("sharer", "sharer.php", "share", "dialog", "plugins", "tr", "login", "help", "policies", "groups", "events", "watch", "marketplace", "hashtag", "story.php", "permalink.php", "photo", "photo.php", "video", "reel", "gaming", "privacy", "legal")),
    ("X (Twitter)", ("twitter.com", "x.com"), ("intent", "share", "home", "i", "search", "hashtag", "login", "settings", "explore", "tos", "privacy")),
    ("YouTube", ("youtube.com", "youtu.be", "m.youtube.com"), ("watch", "embed", "results", "feed", "playlist", "shorts", "redirect", "account", "premium", "about", "t")),
    ("LinkedIn", ("linkedin.com",), ("share", "sharing", "login", "feed", "jobs", "learning", "help", "legal", "pulse", "posts")),
    ("Telegram", ("t.me", "telegram.me", "telegram.dog"), ("share", "joinchat", "addstickers", "iv", "login", "proxy")),
    ("Pinterest", ("pinterest.com",), ("pin", "pin-builder", "ideas", "search", "login")),
    ("Snapchat", ("snapchat.com",), ("add", "spotlight", "discover", "story")),
    ("Threads", ("threads.net", "threads.com"), ("login", "search", "settings")),
    ("TikTok", ("tiktok.com",), ("tag", "discover", "music", "login", "search", "foryou", "video", "embed", "legal", "business")),
    ("WhatsApp", ("wa.me", "api.whatsapp.com", "wa.link", "whatsapp.com", "chat.whatsapp.com"), ()),
    ("Jiji", ("jiji.com.gh", "jiji.ng"), ()), ("Tonaton", ("tonaton.com",), ()), ("Jumia", ("jumia.com.gh",), ()),
    ("Etsy", ("etsy.com",), ("listing", "search", "c")), ("Shopify store", ("myshopify.com",), ()), ("Selar", ("selar.co", "selar.com"), ()),
)
LOGIN_WORDS = re.compile(r"log in to (?:see|continue|instagram|facebook|view)|you must log in|sign up to see|create an account or log in|see more on (?:instagram|facebook)|"
                         r"log in or sign up|join facebook|login • instagram|this content isn.t available|content isn.t available right now", re.I)
BLOCK_WORDS = re.compile(r"suspicious activity|unusual traffic|temporarily blocked|try again later|confirm you.re human|checkpoint|"
                         r"we suspect automated|security check|verify it.s you|captcha", re.I)
COUNT = re.compile(r"([\d][\d.,]*\s?[KkMmBb]?)\s+(Followers|Following|Posts|Likes|Subscribers|Members|Videos|talking about this|people follow this|check-ins|were here)", re.I)


def to_number(text):
    match = re.match(r"^([\d][\d.,]*)\s*([KMBkmb]?)$", str(text or "").strip())
    if not match:
        return 0
    try:
        return int(float(match.group(1).replace(",", "")) * {"": 1, "k": 1_000, "m": 1_000_000, "b": 1_000_000_000}[match.group(2).lower()])
    except ValueError:
        return 0


def classify(url):
    """{"platform","handle","url","host"} for a link to a profile or page on a known platform; None for shares, posts and everything else."""
    if not url or not str(url).lower().startswith(("http://", "https://")):
        return None
    parsed = urlparse(str(url).strip())
    host = parsed.netloc.lower().removeprefix("www.")
    for name, hosts, skip in PLATFORMS:
        if not any(host == h or host.endswith("." + h) for h in hosts):
            continue
        parts = [unquote(p) for p in parsed.path.split("/") if p]
        if name == "WhatsApp":
            number = re.search(r"(\d{9,15})", parsed.path + " " + parsed.query)
            return {"platform": name, "handle": number.group(1) if number else "", "url": url.split("#")[0], "host": host}
        if name == "Facebook" and parts and parts[0] == "profile.php":
            ident = (parse_qs(parsed.query).get("id") or [""])[0]
            return {"platform": name, "handle": ident, "url": f"https://www.facebook.com/profile.php?id={ident}", "host": host} if ident else None
        if name in ("Jiji", "Tonaton", "Jumia", "Etsy", "Shopify store", "Selar"):
            return {"platform": name, "handle": parts[-1] if parts else host, "url": url.split("#")[0], "host": host}
        if not parts or parts[0].lower() in skip:
            return None
        first = parts[0].lstrip("@")
        if name == "LinkedIn" and first in ("company", "in", "school") and len(parts) > 1:
            first = parts[1]
        if name == "YouTube" and (parts[0].startswith("@") or parts[0] in ("c", "channel", "user")):
            first = parts[1] if parts[0] in ("c", "channel", "user") and len(parts) > 1 else parts[0].lstrip("@")
        if name == "Telegram" and first == "s" and len(parts) > 1:
            first = parts[1]
        if name == "TikTok" and not parts[0].startswith("@"):
            return None
        if name == "Facebook" and re.fullmatch(r"\d{6,}", first) is None and "." not in first and len(first) < 3:
            return None
        return {"platform": name, "handle": first[:60], "url": url.split("#")[0], "host": host}
    return None


def find_in_html(html, base_url=""):
    """Every profile link in a page's anchors, deduplicated, with share buttons and posts left out."""
    from urllib.parse import urljoin
    soup = BeautifulSoup(html or "", "lxml")
    found, seen = [], set()
    for a in soup.find_all("a", href=True):
        href = urljoin(base_url, a["href"].strip())
        item = classify(href)
        if item and (item["platform"], item["handle"].lower()) not in seen:
            seen.add((item["platform"], item["handle"].lower()))
            item["text"] = " ".join(a.get_text(" ", strip=True).split())[:60]
            found.append(item)
    return found


def find_in_text(text):
    """Profile links written out in plain text (a bio that says 'IG: instagram.com/kofi')."""
    out, seen = [], set()
    for match in re.finditer(r"(?:https?://)?(?:www\.)?((?:instagram|facebook|fb|twitter|x|youtube|linkedin|t|tiktok|threads)\.(?:com|me|net)/[A-Za-z0-9_.@/\-?=]+)", text or "", re.I):
        item = classify("https://" + match.group(1).rstrip(".,)"))
        if item and (item["platform"], item["handle"].lower()) not in seen:
            seen.add((item["platform"], item["handle"].lower()))
            out.append(item)
    return out


def parse_page(html, url, visible_text=""):
    """What a platform page tells: name, bio, counts, website, contact details, category, location. Works on public and signed-in pages."""
    soup = BeautifulSoup(html or "", "lxml")

    def meta(*names):
        for name in names:
            tag = soup.find("meta", attrs={"property": name}) or soup.find("meta", attrs={"name": name})
            if tag and tag.get("content"):
                return " ".join(tag["content"].split())
        return ""
    title = meta("og:title", "twitter:title") or (soup.title.get_text(strip=True) if soup.title else "")
    description = meta("og:description", "description", "twitter:description")
    body = " ".join((visible_text or soup.get_text(" ", strip=True) or "").split())[:6000]
    counts = {}
    for number, label in COUNT.findall(description + " " + title + " " + body[:1500]):
        key = {"talking about this": "talking", "people follow this": "followers", "were here": "checkins", "check-ins": "checkins"}.get(label.lower(), label.lower())
        counts.setdefault(key, to_number(number))
    bio = description
    platform = (classify(url) or {}).get("platform", "")
    quoted = re.search(r'on instagram:\s*["“](.*)["”]\s*$', description, re.I | re.S)
    if platform == "Instagram" and quoted:
        bio = quoted.group(1)
    if platform == "Facebook":
        bio = re.sub(r"^[^.]*\.\s*[\d,.KkMm]+\s+likes[^.]*\.\s*", "", description)
    name = re.sub(r"\s*[|•·\-–]\s*(Instagram|Facebook|Twitter|X|YouTube|LinkedIn|TikTok|Telegram).*$", "", title)
    name = re.sub(r"\s*\(@[^)]*\)", "", name).strip()
    website = ""
    for a in soup.find_all("a", href=True):
        href = a["href"]
        if "l.instagram.com" in href or "l.facebook.com" in href or "facebook.com/l.php" in href:
            target = (parse_qs(urlparse(href).query).get("u") or [""])[0]
            if target:
                website = unquote(target)[:300]
                break
    text = f"{bio} {body}"
    contacts = social_contacts(text, website)
    if not website:
        urls = [u for u in re.findall(r"https?://[^\s\"'<>)]+", text) if not classify(u)]
        website = urls[0][:300] if urls else ""
    category = ""
    cat = re.search(r"(?:Page|Business|Brand|Shopping & retail|Clothing \(Brand\)|Restaurant|Product/service)\s*[·•-]\s*([A-Za-z&/ ,]{3,40})", body[:800])
    if cat:
        category = cat.group(1).strip()
    location = ""
    place = re.search(r"\b(Accra|Kumasi|Tema|Takoradi|Tamale|Cape Coast|Koforidua|Sunyani|Ho|Kasoa|Madina|East Legon|Osu|Spintex|Ghana)\b[^.|]{0,40}", body[:1500])
    if place:
        location = place.group(0).strip()[:60]
    return {"name": name[:100], "title": title[:140], "bio": bio[:500], "counts": counts, "website": website, **contacts, "category": category,
            "location": location, "has_shop": bool(re.search(r"\b(shop|catalog|catalogue|products|menu)\b", body[:1200], re.I) and platform in ("Facebook", "Instagram")),
            "message_button": bool(re.search(r"\b(send message|message us|whatsapp us|contact us|book now|call now|order now)\b", body[:1500], re.I)),
            "text": body[:1500]}


def social_contacts(text, link=""):
    from .tiktok import contacts_from
    return contacts_from(text, link)


def status_of(html, text, response_ok=True):
    """'ok', 'login' (platform wants a login), 'blocked' (platform shows a security check or rate limit) or 'empty'."""
    low = (text or "")[:2500]
    if BLOCK_WORDS.search(low):
        return "blocked"
    parsed = parse_page(html, "")
    if LOGIN_WORDS.search(low) and not parsed["bio"]:
        return "login"
    if not response_ok or (not parsed["bio"] and not parsed["title"] and len(low) < 120):
        return "empty"
    return "ok"


def read_public(url, fetch):
    """The page as anyone sees it, no login. Returns the parsed dict with 'status' and 'via'."""
    item = classify(url) or {"platform": "", "handle": ""}
    target = url
    from . import fetcher
    if fetcher.REMOTE["relay"] and item["platform"] in ("Facebook", "Instagram", "X", "LinkedIn", "TikTok"):
        # these sites need a login; reading them through another computer would only open tabs there, so they are left for a later check on this PC
        return {"url": url, **item, "status": "login", "via": "not read", "error": "Not read through the remote computer (it needs a login)."}
    if item["platform"] == "Telegram" and "/s/" not in url:
        target = f"https://t.me/s/{item['handle']}"  # the public preview of a channel lists its posts
    try:
        got = fetch(target)
    except Exception as error:
        return {"url": url, **item, "status": "empty", "via": "public", "error": str(error)[:100]}
    if not got or not got.get("ok"):
        return {"url": url, **item, "status": "empty", "via": "public", "error": (got or {}).get("error", "could not be opened")}
    data = parse_page(got["html"], url)
    data.update({"url": url, **{k: item[k] for k in ("platform", "handle")}, "via": "public", "status": status_of(got["html"], data["text"])})
    if item["platform"] == "Telegram":
        data["posts"] = [" ".join(m.get_text(" ", strip=True).split())[:300] for m in BeautifulSoup(got["html"], "lxml").select(".tgme_widget_message_text")][:12]
    return data


def captions_of(page, limit=12):
    """Visible post texts on the page (after scrolling): what the business says in its latest posts."""
    try:
        texts = page.evaluate("""() => [...document.querySelectorAll('article, [role="article"], [data-ad-preview="message"], ytd-rich-item-renderer, .tgme_widget_message_text')]
            .map(n => (n.innerText || '').trim()).filter(t => t.length > 20).slice(0, 14).map(t => t.slice(0, 500))""")
    except Exception:
        return []
    return list(dict.fromkeys(texts))[:limit]


class BrowserReader:
    """Your signed-in browser profile for social pages. Opens a window only when a platform wants a login or a person-check, then waits
    for YOU. It reads the page after you are in; it never fills in a login, answers a check, or presses a button on your behalf."""

    def __init__(self, data_dir, say, stopped, confirmed=None, minutes=8, show=False, beep=True):
        self.dir = data_dir
        self.say, self.stopped, self.confirmed = say, stopped, confirmed
        self.minutes, self.show, self.beep = minutes, show, beep
        self.playwright = self.context = self.page = None
        self.visible = False
        self.helped = set()  # platforms you have already been asked to log in to in this run
        self.strikes = 0

    def _open(self, visible):
        from playwright.sync_api import sync_playwright

        from .tiktok import _open_context
        self.close_context()
        if self.playwright is None:
            self.playwright = sync_playwright().start()
        import os
        self.context = _open_context(self.playwright, os.path.join(self.dir, "social-profile"), headless=not visible)
        self.visible = visible
        self.page = self.context.new_page()
        from .tiktok import keep_one_tab
        keep_one_tab(self.context, lambda: self.page)
        for other in list(self.context.pages):
            if other is not self.page:
                try:
                    other.close()
                except Exception:
                    pass

    def close_context(self):
        try:
            self.context and self.context.close()
        except Exception:
            pass
        self.context = self.page = None

    def close(self):
        self.close_context()
        try:
            self.playwright and self.playwright.stop()
        except Exception:
            pass
        self.playwright = None

    def _alert(self, text):
        self.say(text, None, None, True)
        if self.beep:
            try:
                import winsound
                winsound.MessageBeep()
            except Exception:
                pass
        try:
            self.page.bring_to_front()
        except Exception:
            pass

    def _wait_for_person(self, url, platform):
        """A login or check is showing in the visible window: wait for the person to clear it, then carry on."""
        if self.confirmed is not None:
            self.confirmed.clear()
        end = time.time() + self.minutes * 60
        self._alert(f"{platform} wants you to log in or pass a check. Do it in the window that opened (TillScout never does this for you), "
                    f"then click 'I have logged in' if it does not carry on by itself. Waiting up to {self.minutes} minutes.")
        while time.time() < end and not self.stopped():
            try:
                text = self.page.inner_text("body", timeout=3000)
            except Exception:
                text = ""
            if (self.confirmed is not None and self.confirmed.is_set()) or \
                    (text and not LOGIN_WORDS.search(text[:2500]) and not BLOCK_WORDS.search(text[:2500]) and len(text) > 200):
                self.say("Carrying on.", None, None, False)
                return True
            self.page.wait_for_timeout(2500)
        self.say("That was not cleared in time.", None, None, False)
        return False

    def read(self, url):
        """Open the page in your browser profile and read it. Returns the parsed dict with status ok / login / blocked / empty."""
        item = classify(url) or {"platform": "", "handle": ""}
        platform = item["platform"] or "the site"
        try:
            if self.page is None:
                self._open(self.show)
            from .tiktok import goto_with_retry
            problem = goto_with_retry(self.page, url, tries=2)
            if problem:
                return {"url": url, **item, "status": "empty", "via": "your browser", "error": problem[:120]}
            self.page.wait_for_timeout(2500)
            text = self.page.inner_text("body", timeout=5000) if self.page else ""
            state = status_of(self.page.content(), text)
            if state in ("login", "blocked"):
                if not self.visible:
                    self._open(True)
                    goto_with_retry(self.page, url, tries=2)
                    self.page.wait_for_timeout(2500)
                if platform in self.helped and state == "login":
                    return {"url": url, **item, "status": "login", "via": "your browser", "error": "Not logged in"}
                self.helped.add(platform)
                self.strikes += 1
                if not self._wait_for_person(url, platform):
                    return {"url": url, **item, "status": state, "via": "your browser", "error": "Not cleared in time"}
                self.page.wait_for_timeout(1500)
            for _ in range(3):  # a little scrolling shows the latest posts
                self.page.mouse.wheel(0, 1100)
                self.page.wait_for_timeout(900)
            html = self.page.content()
            text = self.page.inner_text("body", timeout=5000)
            data = parse_page(html, url, text)
            data.update({"url": url, **{k: item[k] for k in ("platform", "handle")}, "via": "your browser", "status": status_of(html, text),
                         "posts": captions_of(self.page)})
            return data
        except Exception as error:
            message = str(error)
            if "closed" in message.lower():
                self.close_context()
            return {"url": url, **item, "status": "empty", "via": "your browser", "error": message.splitlines()[0][:120]}


# ---------------------------------------------------------------- joining pages into one identity
def _tokens(text):
    return {t for t in re.findall(r"[a-z0-9]{3,}", (text or "").lower()) if t not in {"the", "and", "ltd", "limited", "ghana", "shop", "store", "official", "online"}}


def match(base, profile):
    """Does this page belong to the same business as `base` (phones, emails, website, handle, name)? Returns (confidence, reasons)."""
    reasons = []
    base_phones = {re.sub(r"\D", "", p)[-9:] for p in base.get("phones", []) + ["+" + w for w in base.get("whatsapp", [])]}
    page_phones = {re.sub(r"\D", "", p)[-9:] for p in profile.get("phones", []) + ["+" + w for w in profile.get("whatsapp", [])]}
    if base_phones & page_phones - {""}:
        reasons.append("shares a phone or WhatsApp number")
    if set(e.lower() for e in base.get("emails", [])) & set(e.lower() for e in profile.get("emails", [])):
        reasons.append("shares an email address")
    bsite, psite = urlparse(base.get("website") or "").netloc.lower().removeprefix("www."), urlparse(profile.get("website") or "").netloc.lower().removeprefix("www.")
    if bsite and psite and bsite == psite:
        reasons.append("links to the same website")
    if base.get("handle") and profile.get("handle") and base["handle"].lower().lstrip("@") == profile["handle"].lower().lstrip("@"):
        reasons.append("uses the same handle")
    bt, pt = _tokens(base.get("name")), _tokens(profile.get("name") or profile.get("title"))
    if bt and pt and len(bt & pt) / max(len(bt), 1) >= 0.6:
        reasons.append("has the same name")
    if profile.get("linked_from_base"):
        reasons.append("is linked from the account itself")
    strong = {"shares a phone or WhatsApp number", "shares an email address", "links to the same website", "is linked from the account itself"}
    confidence = "High" if any(r in strong for r in reasons) else "Medium" if len(reasons) >= 2 else "Low" if reasons else "None"
    return confidence, reasons


GUESSABLE = ("Instagram", "Facebook")


def candidate_links(row, extra_text=""):
    """Profile links tied to a TikTok account or site row: links in its bio, link-in-bio page, website, and (to be checked) the same handle elsewhere."""
    links = []
    seen = set()

    def add(item, origin, linked):
        if item and item["platform"] != "TikTok" and (item["platform"], item["handle"].lower()) not in seen:
            seen.add((item["platform"], item["handle"].lower()))
            links.append({**item, "origin": origin, "linked": linked})
    for item in find_in_text(f"{row.get('bio', '')} {row.get('link', '')} {extra_text}"):
        add(item, "bio", True)
    item = classify(row.get("link") or "")
    add(item, "link in bio", True)
    for link in (row.get("hub") or {}).get("links", []):
        add(classify(link["url"]), "link-in-bio page", True)
    for item in (row.get("site") or {}).get("socials_list", []) if isinstance((row.get("site") or {}).get("socials_list"), list) else []:
        add(item, "website", True)
    handle = (row.get("handle") or "").strip(".")
    if re.fullmatch(r"[A-Za-z0-9_.]{3,30}", handle or ""):
        for platform in GUESSABLE:
            if not any(l["platform"] == platform for l in links):
                add(classify(f"https://www.{'instagram' if platform == 'Instagram' else 'facebook'}.com/{handle}"), "same handle (to be checked)", False)
    return links


def read_profiles(row, fetch, browser=None, limit=5, say=None, stopped=None, only_public=False):
    """Read each candidate page, keep those that belong to the same business, fold their contacts back into the row, and return the list."""
    kept = []
    for link in candidate_links(row)[:limit + 3]:
        if stopped and stopped():
            break
        if say:
            say(f"Reading {link['platform']} page {link['handle']}")
        data = read_public(link["url"], fetch)
        if browser and not only_public and data.get("status") in ("login", "empty", "blocked") and link["platform"] in ("Instagram", "Facebook", "X (Twitter)", "LinkedIn", "Threads"):
            data = browser.read(link["url"])
        data["origin"], data["linked_from_base"] = link["origin"], link["linked"]
        confidence, reasons = match(row, data)
        data["match"], data["match_reasons"] = confidence, reasons
        if not link["linked"] and confidence in ("None", "Low"):
            continue  # a guessed handle that does not match anything is somebody else
        data["payment"] = social.payment_cues(" . ".join([data.get("bio", "")] + (data.get("posts") or []) + [data.get("text", "")[:800]]))
        data.pop("text", None)
        kept.append(data)
        if len(kept) >= limit:
            break
    merge_into(row, kept)
    return kept


def merge_into(row, profiles):
    """Phones, emails, WhatsApp numbers and websites found on the linked pages are added to the row (marked with where they came from)."""
    for key in ("phones", "emails", "whatsapp"):
        have = list(row.get(key) or [])
        for p in profiles:
            if p.get("match") in ("High", "Medium") or p.get("linked_from_base"):
                for value in p.get(key) or []:
                    if value not in have:
                        have.append(value)
        row[key] = have[:8]
    if not row.get("link"):
        for p in profiles:
            if p.get("website") and p.get("match") in ("High", "Medium"):
                row["link"] = p["website"]
                row["link_from"] = p["platform"]
                break
    methods = set((row.get("payment") or {}).get("methods", []))
    for p in profiles:
        methods |= set((p.get("payment") or {}).get("methods", []))
    if row.get("payment") is not None:
        row["payment"]["methods"] = sorted(methods)
        cues = {c["what"] for c in row["payment"].get("cues", [])}
        for p in profiles:
            for c in (p.get("payment") or {}).get("cues", []):
                if c["what"] not in cues:
                    cues.add(c["what"])
                    row["payment"]["cues"].append({**c, "from": p["platform"]})
    return row
