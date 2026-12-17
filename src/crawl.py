"""A whole-site crawler for business profiling. Polite (robots.txt, a pause between pages), limited to the one
organisation's own domain, and it reads the pages that say who the business is first: contact, about, team, legal,
terms, shipping and payment pages, then store locators, then the rest."""
import re
import threading
import time
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from urllib.parse import urljoin, urlparse

import httpx
import tldextract
from bs4 import BeautifulSoup

from .discover import SKIP_EXTENSIONS
from .fetcher import REMOTE, USER_AGENT, can_fetch, get_page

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


def sitemap_urls(site_url, base_domain, limit=500):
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


IMAGE_HINTS = ("contact", "banner", "flyer", "price", "menu", "team", "about", "slide", "hero", "brochure", "poster", "cover", "whatsapp",
               "order", "how-to", "payment", "pay", "delivery", "certificate", "licen", "registration", "staff", "founder", "director", "ceo", "map")
IMAGE_SKIP = ("icon", "sprite", "favicon", "pixel", "tracking", "avatar", "emoji", "arrow", "spinner", ".svg", "data:")


def image_urls(html, base_url, limit=6):
    """Pictures on a page that probably carry words (banners, flyers, price lists, team photos, certificates)."""
    soup = BeautifulSoup(html or "", "lxml")
    out = []
    for tag in soup.find_all("img"):
        src = (tag.get("src") or tag.get("data-src") or "").strip()
        if not src or any(w in src.lower() for w in IMAGE_SKIP):
            continue
        hint = " ".join([src, tag.get("alt", ""), " ".join(tag.get("class", []))]).lower()
        if any(w in hint for w in IMAGE_HINTS):
            full = urljoin(base_url, src)
            if full.startswith(("http://", "https://")) and full not in out:
                out.append(full)
        if len(out) >= limit:
            break
    return out


DEFAULT_WORKERS = {"n": 8}  # set from Settings


def sitemap_via(site_url, base_domain, fetch, limit=500):
    """Sitemap addresses read through `fetch` (used when a direct request is blocked and a remote computer fetches for us)."""
    origin = f"{urlparse(site_url).scheme}://{urlparse(site_url).netloc}"
    got = fetch(origin + "/sitemap.xml")
    if not got.get("ok"):
        return []
    text = BeautifulSoup(got["html"], "lxml").get_text("\n")
    out = []
    for loc in re.findall(r"https?://[^\s<>\"']+", text):
        if same_site(loc, base_domain) and not urlparse(loc).path.lower().endswith(SKIP_EXTENSIONS) and not loc.lower().endswith(".xml"):
            out.append(loc)
    return list(dict.fromkeys(out))[:limit]


def crawl_site(start_url, max_pages=120, use_browser=True, delay=0.2, progress=None, should_stop=None, existing=None,
               max_depth=5, fetch=None, workers=None, max_seconds=420):
    """Read the site's own pages, most informative first, `workers` at a time with no waiting for the slowest of a batch.
    `existing` pages already fetched are kept, not re-read. Requests start at least `delay` seconds apart. Stops at max_pages,
    max_depth, or max_seconds. Returns (pages, skipped); each page is {"url", "html", "source": "company website", "kind", "depth"}."""
    workers = max(1, int(workers or DEFAULT_WORKERS["n"]))
    emit = progress or (lambda message: None)
    stopped = should_stop or (lambda: False)
    fetch = fetch or (lambda url: get_page(url, use_browser=use_browser))
    base_domain = tldextract.extract(start_url).top_domain_under_public_suffix.lower()
    pages, skipped, seen = [], [], set()
    queue = []  # (priority, depth, url, link text)
    started = time.time()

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
        listed = sitemap_urls(start_url, base_domain)
        if not listed and REMOTE["relay"]:
            listed = sitemap_via(start_url, base_domain, fetch)
        for url in listed:
            enqueue(url, 2)
    except Exception:
        pass

    pace_lock, last_start = threading.Lock(), [0.0]

    def one(item):
        with pace_lock:  # request starts are spaced `delay` apart across all workers, so the site is never hit in a burst
            wait = last_start[0] + delay - time.time()
            if wait > 0:
                time.sleep(wait)
            last_start[0] = time.time()
        return item, fetch(item[2])

    pool = ThreadPoolExecutor(max_workers=max(1, int(workers)))
    running = {}

    def fill():
        queue.sort(key=lambda q: -q[0])
        while queue and len(running) < workers and len(pages) + len(running) < max_pages and not stopped():
            item = queue.pop(0)
            key = item[2].rstrip("/").lower()
            if key in seen:
                continue
            seen.add(key)
            running[pool.submit(one, item)] = item

    try:
        fill()
        while running:
            done, _ = wait(list(running), timeout=1, return_when=FIRST_COMPLETED)
            for future in done:
                running.pop(future)
                (_priority, depth, url, text), got = future.result()
                if not got.get("ok"):
                    skipped.append({"url": url, "error": got.get("error", "")})
                    continue
                pages.append({"url": got["url"], "html": got["html"], "source": "company website", "kind": kind_of(url, text), "depth": depth})
                emit(f"Crawling: {len(pages)} pages read, {len(queue) + len(running)} waiting ({text or url})")
                if depth < max_depth:
                    for link, label in links_in(got["html"], got["url"], base_domain).items():
                        enqueue(link, depth + 1, label)
            if stopped() or time.time() - started >= max_seconds:
                break
            fill()
    finally:
        pool.shutdown(wait=False, cancel_futures=True)
    return pages, skipped
