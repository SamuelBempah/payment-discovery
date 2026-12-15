"""A whole-site crawler for business profiling. Polite (robots.txt, a pause between pages), limited to the one
organisation's own domain, and it reads the pages that say who the business is first: contact, about, team, legal,
terms, shipping and payment pages, then store locators, then the rest."""
import re
import time
from urllib.parse import urljoin, urlparse

import httpx
import tldextract
from bs4 import BeautifulSoup

from .discover import SKIP_EXTENSIONS
from .fetcher import USER_AGENT, can_fetch, get_page

# page kind -> words in the link text or address, and how early it should be read
KINDS = [
    ("contact", ("contact", "reach-us", "get-in-touch", "find-us", "enquir", "inquir"), 100),
    ("about", ("about", "who-we-are", "our-story", "company", "mission", "profile"), 90),
    ("team", ("team", "leadership", "management", "founder", "director", "board", "people", "staff", "meet-"), 85),
    ("legal", ("terms", "conditions", "privacy", "legal", "imprint", "disclaimer", "policy", "policies", "licen"), 80),
    ("locations", ("location", "store", "branch", "outlet", "showroom", "visit", "address", "map", "depot"), 75),
    ("shipping", ("shipping", "delivery", "deliver", "returns", "refund", "dispatch"), 70),
    ("payment", ("payment", "pay", "checkout", "billing", "cart", "basket", "momo", "how-to-order", "how-to-buy"), 65),
    ("pricing", ("pricing", "plans", "subscribe", "subscription", "membership", "packages"), 55),
    ("help", ("faq", "help", "support"), 50),
    ("careers", ("career", "jobs", "vacanc", "hiring"), 30),
    ("shop", ("shop", "product", "collection", "category", "catalog", "store"), 20),
]
SECTION_FOR = {"contact", "about", "team", "legal", "locations", "shipping", "payment", "pricing", "help", "careers"}


def kind_of(url, text=""):
    haystack = (urlparse(url).path + " " + (text or "")).lower()
    for kind, words, _weight in KINDS:
        if any(w in haystack for w in words):
            return kind
    return "other"


def weight_of(kind):
    return next((w for k, _words, w in KINDS if k == kind), 5)


def same_site(url, base_domain):
    return tldextract.extract(url).top_domain_under_public_suffix.lower() == base_domain


def links_in(html, base_url, base_domain):
    soup = BeautifulSoup(html or "", "lxml")
    found = {}
    for tag in soup.find_all("a", href=True):
        href = tag["href"].strip()
        if href.startswith(("mailto:", "tel:", "javascript:", "#", "whatsapp:")):
            continue
        full = urljoin(base_url, href).split("#")[0]
        parsed = urlparse(full)
        if parsed.scheme not in ("http", "https") or parsed.path.lower().endswith(SKIP_EXTENSIONS):
            continue
        if parsed.query and len(parsed.query) > 60:  # tracking and filter noise
            continue
        if not same_site(full, base_domain):
            continue
        found.setdefault(full, tag.get_text(" ", strip=True)[:80])
    return found


def sitemap_urls(site_url, base_domain, limit=150):
    """Page addresses a site lists in its own sitemap (one level of sitemap index), if robots.txt allows."""
    origin = f"{urlparse(site_url).scheme}://{urlparse(site_url).netloc}"
    pending, seen, out = [origin + "/sitemap.xml"], set(), []
    while pending and len(out) < limit and len(seen) < 6:
        url = pending.pop(0)
        if url in seen or not can_fetch(url):
            continue
        seen.add(url)
        try:
            response = httpx.get(url, headers={"User-Agent": USER_AGENT}, timeout=12, follow_redirects=True)
        except Exception:
            continue
        if response.status_code != 200 or "<" not in response.text[:200]:
            continue
        locs = re.findall(r"<loc>\s*([^<\s]+)\s*</loc>", response.text)
        for loc in locs:
            if loc.lower().endswith(".xml") or "sitemap" in loc.lower().rsplit("/", 1)[-1]:
                pending.append(loc)
            elif same_site(loc, base_domain) and not urlparse(loc).path.lower().endswith(SKIP_EXTENSIONS):
                out.append(loc)
    return out[:limit]


def crawl_site(start_url, max_pages=40, use_browser=True, delay=0.7, progress=None, should_stop=None, existing=None,
               max_depth=3, fetch=None):
    """Read the site's own pages, most informative first. `existing` pages already fetched are kept, not re-read.
    Returns (pages, skipped) with every page tagged {"url", "html", "source": "company website", "kind", "depth"}."""
    emit = progress or (lambda message: None)
    stopped = should_stop or (lambda: False)
    fetch = fetch or (lambda url: get_page(url, use_browser=use_browser))
    base_domain = tldextract.extract(start_url).top_domain_under_public_suffix.lower()
    pages, skipped, seen = [], [], set()
    queue = []  # (priority, depth, url, link text)

    def enqueue(url, depth, text=""):
        key = url.rstrip("/").lower()
        if key in seen or any(q[2].rstrip("/").lower() == key for q in queue):
            return
        kind = kind_of(url, text)
        queue.append((weight_of(kind) - depth * 8, depth, url, text))

    for page in existing or []:
        if page.get("source") == "company website" and page.get("html") and "#" not in page["url"]:
            seen.add(page["url"].rstrip("/").lower())
            kept = dict(page, kind=page.get("kind") or kind_of(page["url"]), depth=page.get("depth", 1))
            pages.append(kept)
            for url, text in links_in(page["html"], page["url"], base_domain).items():
                enqueue(url, kept["depth"] + 1, text)
    if not pages:
        enqueue(start_url, 0)
    emit("Listing the site's pages")
    try:
        for url in sitemap_urls(start_url, base_domain):
            enqueue(url, 2)
    except Exception:
        pass

    fetched = 0
    while queue and len(pages) < max_pages and not stopped():
        queue.sort(key=lambda q: -q[0])
        _priority, depth, url, text = queue.pop(0)
        key = url.rstrip("/").lower()
        if key in seen:
            continue
        seen.add(key)
        kind = kind_of(url, text)
        emit(f"Reading {kind if kind != 'other' else 'page'}: {text or url}")
        if fetched:
            time.sleep(delay)
        fetched += 1
        got = fetch(url)
        if not got.get("ok"):
            skipped.append({"url": url, "error": got.get("error", "")})
            continue
        page = {"url": got["url"], "html": got["html"], "source": "company website", "kind": kind, "depth": depth}
        pages.append(page)
        if depth < max_depth:
            for link, label in links_in(got["html"], got["url"], base_domain).items():
                enqueue(link, depth + 1, label)
    return pages, skipped
