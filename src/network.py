"""Deeper crawling around a business: its public social pages, the people who run it, other sites and pages that share its
contact details or tracking codes, public mentions (reviews, complaints, news), old versions of the site, and subdomains.

Public sources only. Nothing here logs in, reads private accounts or collects home addresses, family or ID numbers. People are
traced only in their business role, because a name can match many unrelated people: every hit says whether it also mentions
the business. Every dependency is passed in so the tests (and the app) choose them."""
import re
import time
from urllib.parse import urlparse

import tldextract
from bs4 import BeautifulSoup

SOCIAL_HOSTS = {"facebook.com": "Facebook", "fb.com": "Facebook", "m.facebook.com": "Facebook", "instagram.com": "Instagram",
                "twitter.com": "X", "x.com": "X", "linkedin.com": "LinkedIn", "tiktok.com": "TikTok", "youtube.com": "YouTube",
                "t.me": "Telegram", "wa.me": "WhatsApp", "api.whatsapp.com": "WhatsApp", "threads.net": "Threads",
                "snapchat.com": "Snapchat", "pinterest.com": "Pinterest", "jiji.com.gh": "Jiji", "tonaton.com": "Tonaton",
                "jumia.com.gh": "Jumia", "kikuu.com.gh": "Kikuu"}
SHARE_BITS = ("sharer", "/share", "intent/", "dialog/", "plugins/", "/embed", "/hashtag/", "/explore/")
NEWS_HINTS = ("news", "graphic.com.gh", "myjoyonline", "citinewsroom", "3news", "ghanaweb", "modernghana", "pulse.com.gh", "peacefmonline",
              "businessghana", "thebftonline", "norvanreports", "africanews", "bbc.", "cnn.", "reuters")
DIRECTORY_HINTS = ("yellowpages", "ghanayello", "ghanabusinessweb", "cylex", "hotfrog", "opencorporates", "dnb.com", "linkedin.com/company",
                   "businesslist", "ghana-pages", "findyello", "tupalo")
COMPLAINT_WORDS = ("scam", "fraud", "fraudster", "complaint", "not delivered", "did not deliver", "never received", "rip off", "ripoff",
                   "warning", "beware", "cheated", "stole", "fake", "dupe")
REVIEW_WORDS = ("review", "reviews", "rating", "trustpilot", "testimonial", "feedback", "customers say")
FOLLOWERS = re.compile(r"([\d][\d.,]*\s?[KkMm]?)\s+(Followers|Likes|Subscribers|Following|Posts|Members)", re.IGNORECASE)
TRACKERS = (("Google Analytics (UA)", re.compile(r"\bUA-\d{4,10}-\d{1,3}\b")), ("Google Analytics 4", re.compile(r"\bG-[A-Z0-9]{8,12}\b")),
            ("Google Tag Manager", re.compile(r"\bGTM-[A-Z0-9]{5,8}\b")), ("Google AdSense", re.compile(r"\bca-pub-\d{10,20}\b")),
            ("Facebook Pixel", re.compile(r"fbq\(\s*['\"]init['\"]\s*,\s*['\"](\d{10,20})['\"]")),
            ("TikTok Pixel", re.compile(r"ttq\.load\(\s*['\"]([A-Z0-9]{15,25})['\"]")))


def _domain(url):
    return tldextract.extract(url).top_domain_under_public_suffix.lower()


def _digits(text):
    return re.sub(r"\D", "", text or "")


def _tokens(text):
    return [t for t in re.findall(r"[a-z0-9]+", (text or "").lower()) if len(t) > 2]


def kind_of_site(url):
    low = (url or "").lower()
    host = urlparse(low).netloc.removeprefix("www.")
    if any(host == h or host.endswith("." + h) for h in SOCIAL_HOSTS):
        return "Social media"
    if host.endswith(".gov.gh"):
        return "Government"
    if any(h in low for h in DIRECTORY_HINTS):
        return "Directory"
    if any(h in low for h in NEWS_HINTS):
        return "News"
    return "Web"


# ---------------------------------------------------------------- social pages
def social_links(pages):
    """Every social or marketplace page the site links to (share buttons left out)."""
    found, seen = [], set()
    for page in pages:
        soup = BeautifulSoup(page.get("html") or "", "lxml")
        for tag in soup.find_all("a", href=True):
            href = tag["href"].strip()
            if not href.startswith("http"):
                continue
            low = href.lower()
            host = urlparse(low).netloc.removeprefix("www.")
            platform = next((name for h, name in SOCIAL_HOSTS.items() if host == h or host.endswith("." + h)), "")
            path = urlparse(low).path.strip("/")
            if not platform or not path or any(bit in low for bit in SHARE_BITS):
                continue
            key = (platform, path.lower())
            if key not in seen:
                seen.add(key)
                found.append({"platform": platform, "url": href.split("#")[0], "found_on": page["url"]})
    return found[:20]


def social_snapshot(url, fetch):
    """What a public social page shows without logging in: its title, description and any counts in the page's own tags."""
    out = {"url": url, "title": "", "description": "", "counts": [], "needs_login": False, "error": ""}
    try:
        got = fetch(url)
    except Exception as error:
        out["error"] = str(error)[:100]
        return out
    if not got or not got.get("ok") or not got.get("html"):
        out["error"] = "The page could not be opened."
        return out
    soup = BeautifulSoup(got["html"], "lxml")

    def meta(*names):
        for name in names:
            tag = soup.find("meta", attrs={"property": name}) or soup.find("meta", attrs={"name": name})
            if tag and tag.get("content"):
                return tag["content"].strip()
        return ""
    out["title"] = (meta("og:title", "twitter:title") or (soup.title.get_text(strip=True) if soup.title else ""))[:140]
    out["description"] = meta("og:description", "description", "twitter:description")[:400]
    seen = set()
    for number, label in FOLLOWERS.findall(out["description"] + " " + out["title"]):
        item = f"{number.strip()} {label.lower()}"
        if item not in seen:
            seen.add(item)
            out["counts"].append(item)
    low = (out["title"] + " " + (soup.get_text(" ", strip=True)[:400] if soup else "")).lower()
    out["needs_login"] = not out["description"] and ("log in" in low or "login" in low or "sign in" in low)
    return out


# ---------------------------------------------------------------- the people
def person_trace(name, company, domain, search, limit=12):
    """Public pages that mention this person. A hit is `linked` only when it also mentions the business or its site."""
    queries = [f'"{name}" "{company}"', f'"{name}" Ghana director OR founder OR owner OR CEO',
               f'"{name}" site:linkedin.com/in', f'"{name}" site:facebook.com', f'"{name}" site:instagram.com']
    wanted, company_tokens = _tokens(name), _tokens(company)
    hits, seen = [], set()
    for query in queries:
        try:
            results = search(query, 6) or []
        except Exception:
            results = []
        for hit in results:
            url = hit.get("href", "")
            blob = f"{hit.get('title', '')} {hit.get('body', '')} {url}".lower()
            if not url or url in seen or not wanted or not all(t in blob for t in wanted):
                continue
            seen.add(url)
            linked = bool((domain and domain in blob) or (company_tokens and sum(t in blob for t in company_tokens) >= max(1, len(company_tokens) // 2 + 1)))
            hits.append({"url": url, "title": str(hit.get("title", ""))[:120], "snippet": str(hit.get("body", ""))[:220],
                         "kind": kind_of_site(url), "linked": linked})
    hits.sort(key=lambda h: (not h["linked"], h["kind"] != "Social media"))
    return {"name": name, "hits": hits[:limit],
            "note": "People can share a name. Only hits marked as linked also mention the business; treat the rest as unconfirmed."}


# ---------------------------------------------------------------- reused identifiers
def identifiers(profile, pages):
    """Phones, emails, registration numbers and tracking codes the site publishes: the things that tie several sites to one owner."""
    out = []
    for phone in profile.get("phones", [])[:4]:
        out.append(("phone", phone))
    for email in profile.get("emails", [])[:4]:
        out.append(("email", email))
    for number in profile.get("registration_numbers", [])[:3]:
        out.append(("registration number", number))
    html = " ".join((p.get("html") or "")[:300000] for p in pages[:30])
    seen = set()
    for label, pattern in TRACKERS:
        for match in pattern.finditer(html):
            value = match.group(1) if pattern.groups else match.group(0)
            if value not in seen:
                seen.add(value)
                out.append((label, value))
    return out


def _variants(kind, value):
    if kind != "phone":
        return [value]
    digits = _digits(value)
    if digits.startswith("233") and len(digits) >= 11:
        local = "0" + digits[3:]
        return [local, "+" + digits]
    return [value]


def identifier_pivot(items, own_domain, search, per_item=6):
    """Other pages on the open web that carry the same identifier. Searches only for what the business itself published."""
    related, sites = [], {}
    for kind, value in items:
        found = 0
        for variant in _variants(kind, value)[:2]:
            try:
                results = search(f'"{variant}"', per_item) or []
            except Exception:
                results = []
            for hit in results:
                url = hit.get("href", "")
                blob = f"{hit.get('title', '')} {hit.get('body', '')} {url}"
                if not url or _domain(url) == own_domain:
                    continue
                if kind in ("phone",) and _digits(variant)[-9:] not in _digits(blob):
                    continue
                if kind not in ("phone",) and variant.lower() not in blob.lower():
                    continue
                domain = _domain(url)
                related.append({"identifier": value, "kind": kind, "url": url, "title": str(hit.get("title", ""))[:120],
                                "snippet": str(hit.get("body", ""))[:200], "site_kind": kind_of_site(url), "domain": domain})
                sites.setdefault(domain, set()).add(value)
                found += 1
                if found >= 4:
                    break
            if found >= 4:
                break
    return {"hits": related[:30], "sites": [{"domain": d, "shares": sorted(v)} for d, v in sites.items()][:15]}


# ---------------------------------------------------------------- reviews, complaints, news
def mentions(company, domain, search, limit=14):
    queries = [f'"{company}" reviews Ghana', f'"{company}" complaint OR scam OR fraud OR "not delivered"', f'"{company}" Ghana news']
    wanted, found, seen = _tokens(company), [], set()
    for query in queries:
        try:
            results = search(query, 6) or []
        except Exception:
            results = []
        for hit in results:
            url = hit.get("href", "")
            blob = f"{hit.get('title', '')} {hit.get('body', '')}".lower()
            if not url or url in seen or _domain(url) == domain or not wanted or not all(t in blob for t in wanted):
                continue
            seen.add(url)
            kind = kind_of_site(url)
            tag = ("Complaint or warning" if any(w in blob for w in COMPLAINT_WORDS) else
                   "News" if kind == "News" else "Review" if any(w in blob for w in REVIEW_WORDS) else "Mention")
            found.append({"url": url, "title": str(hit.get("title", ""))[:120], "snippet": str(hit.get("body", ""))[:220], "tag": tag, "kind": kind})
    found.sort(key=lambda m: ["Complaint or warning", "News", "Review", "Mention"].index(m["tag"]))
    return {"hits": found[:limit], "note": "A mention is a lead, not a finding. A complaint can be wrong or about a namesake: read it."}


# ---------------------------------------------------------------- earlier versions and subdomains
def _json(url, params=None, timeout=25):
    import httpx
    from .fetcher import USER_AGENT
    reply = httpx.get(url, params=params, timeout=timeout, headers={"User-Agent": USER_AGENT}, follow_redirects=True)
    reply.raise_for_status()
    return reply.json()


def _raw(url, timeout=25):
    import httpx
    from .fetcher import USER_AGENT
    reply = httpx.get(url, timeout=timeout, headers={"User-Agent": USER_AGENT}, follow_redirects=True)
    return reply.text if reply.status_code == 200 else ""


def history(domain, current, get_json=None, get_raw=None, limit=4):
    """Oldest archived copies of the home, contact and about pages. Contacts and names that were there and are gone are listed."""
    from .domaininfo import site_profile
    from .profile import find_people
    get_json, get_raw = get_json or _json, get_raw or _raw
    out = {"snapshots": [], "former_phones": [], "former_emails": [], "former_people": [], "error": ""}
    old_phones, old_emails, old_people = set(), set(), {}
    paths = ["", "/contact", "/contact-us", "/about", "/about-us", "/team"]
    for path in paths:
        if len(out["snapshots"]) >= limit:
            break
        try:
            rows = get_json("http://web.archive.org/cdx/search/cdx", {"url": domain + path, "output": "json", "limit": 1,
                                                                       "fl": "timestamp,original", "filter": "statuscode:200"})
        except Exception as error:
            out["error"] = "The Internet Archive could not be reached: " + str(error)[:80]
            break
        if not rows or len(rows) < 2:
            continue
        stamp, original = rows[1][0], rows[1][1]
        try:
            html = get_raw(f"https://web.archive.org/web/{stamp}id_/{original}")
        except Exception:
            continue
        if not html:
            continue
        part = site_profile(html, original)
        out["snapshots"].append({"date": f"{stamp[:4]}-{stamp[4:6]}-{stamp[6:8]}", "url": f"https://web.archive.org/web/{stamp}/{original}", "path": path or "/"})
        old_phones.update(part.get("phones", []))
        old_emails.update(part.get("emails", []))
        for person in find_people([{"url": original, "html": html, "kind": "about"}]):
            old_people.setdefault(person["name"].lower(), person)
        time.sleep(0.3)
    now_phones = {_digits(p)[-9:] for p in current.get("phones", [])}
    now_emails = {e.lower() for e in current.get("emails", [])}
    now_people = {p["name"].lower() for p in current.get("people", [])}
    out["former_phones"] = sorted(p for p in old_phones if _digits(p)[-9:] not in now_phones)[:8]
    out["former_emails"] = sorted(e for e in old_emails if e.lower() not in now_emails)[:8]
    out["former_people"] = [{"name": p["name"], "role": p["role"]} for k, p in old_people.items() if k not in now_people][:8]
    return out


def subdomains(domain, get_json=None):
    """Names in public certificate logs: shows shops, admin panels and test sites the owner runs on the same domain."""
    get_json = get_json or _json
    try:
        rows = get_json("https://crt.sh/", {"q": "%." + domain, "output": "json"}, ) or []
    except Exception as error:
        return {"names": [], "first_certificate": "", "error": "Certificate logs could not be reached: " + str(error)[:80]}
    names, first = set(), ""
    for row in rows:
        for name in str(row.get("name_value", "")).splitlines():
            name = name.strip().lower().lstrip("*.")
            if name.endswith(domain) and name != domain:
                names.add(name)
        started = str(row.get("not_before", ""))[:10]
        if started and (not first or started < first):
            first = started
    return {"names": sorted(names)[:40], "first_certificate": first, "error": ""}


# ---------------------------------------------------------------- everything together
def trace(profile, pages, company, domain, progress=None, should_stop=None, search=None, fetch=None, get_json=None, get_raw=None,
          max_people=3, max_social=6):
    """All the wider checks, run side by side (they are independent), so the trace takes as long as its slowest part."""
    from concurrent.futures import ThreadPoolExecutor
    from .find_website import run_search
    emit = progress or (lambda message: None)
    stopped = should_stop or (lambda: False)
    search = search or run_search
    if fetch is None:
        from .fetcher import get_page
        fetch = lambda url: get_page(url, use_browser=False)  # noqa: E731
    out = {"social": [], "people": [], "related": {"hits": [], "sites": []}, "mentions": {"hits": [], "note": ""},
           "history": {}, "subdomains": {}, "trackers": []}
    name = company or profile.get("trading_name") or domain

    links = social_links(pages)
    for platform, url in (profile.get("socials") or {}).items():
        if url and url not in [l["url"] for l in links]:
            links.append({"platform": platform, "url": url, "found_on": ""})
    items = identifiers(profile, pages)
    out["trackers"] = [{"kind": k, "value": v} for k, v in items if k not in ("phone", "email", "registration number")]
    emit("Tracing the owner, social pages, linked sites, reviews and old copies of the site")

    def safe(task, *args):
        if stopped():
            return None
        try:
            return task(*args)
        except Exception:
            return None

    with ThreadPoolExecutor(max_workers=8) as pool:
        f_social = [(link, pool.submit(safe, social_snapshot, link["url"], fetch)) for link in links[:max_social]]
        f_related = pool.submit(safe, identifier_pivot, items[:10], domain, search)
        f_people = [(p, pool.submit(safe, person_trace, p["name"], name, domain, search)) for p in profile.get("people", [])[:max_people]]
        f_mentions = pool.submit(safe, mentions, name, domain, search)
        f_history = pool.submit(safe, history, domain, profile, get_json, get_raw)
        f_subs = pool.submit(safe, subdomains, domain, get_json)
        for link, future in f_social:
            got = future.result()
            if got:
                link.update({k: v for k, v in got.items() if k != "url"})
        out["social"] = links[:20]
        out["related"] = f_related.result() or out["related"]
        for person, future in f_people:
            got = future.result()
            if got:
                out["people"].append({**got, "role": person.get("role", "")})
        out["mentions"] = f_mentions.result() or out["mentions"]
        out["history"] = f_history.result() or {}
        out["subdomains"] = f_subs.result() or {}
    return out


def summary(network):
    """One short line for Cogni's `known` text."""
    if not network:
        return "none"
    return (f"social pages {[s['platform'] for s in network.get('social', [])][:6]}; other sites sharing its contacts "
            f"{[s['domain'] for s in (network.get('related') or {}).get('sites', [])][:5]}; "
            f"complaints or warnings found {sum(1 for m in (network.get('mentions') or {}).get('hits', []) if m['tag'] == 'Complaint or warning')}; "
            f"subdomains {(network.get('subdomains') or {}).get('names', [])[:5]}")
