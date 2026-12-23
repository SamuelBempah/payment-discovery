from urllib.parse import urljoin, urlparse
from bs4 import BeautifulSoup
import tldextract

SKIP_EXTENSIONS = (".jpg", ".jpeg", ".png", ".gif", ".svg", ".pdf", ".zip", ".css", ".js")

KEYWORD_SCORES = {
    "checkout": 10, "payment": 10, "how to pay": 10, "ways to pay": 10,
    "billing": 8, "cart": 6, "basket": 6, "faq": 6, "terms": 6,
    "conditions": 6, "privacy": 5, "pricing": 5, "help": 4, "plans": 4,
    "shipping": 4, "delivery": 4, "returns": 4, "refund": 4, "support": 3,
    "subscribe": 3, "contact": 3, "stores": 3, "locations": 3, "branches": 3,
}


def find_links(html, base_url):
    soup = BeautifulSoup(html, "lxml")
    base_domain = tldextract.extract(base_url).top_domain_under_public_suffix.lower()
    links = {}

    for tag in soup.find_all("a", href=True):
        href = tag["href"].strip()
        if href.startswith(("mailto:", "tel:", "javascript:", "#")):
            continue

        full_url = urljoin(base_url, href).split("#")[0]
        parsed = urlparse(full_url)
        if parsed.scheme not in ("http", "https"):
            continue
        if parsed.path.lower().endswith(SKIP_EXTENSIONS):
            continue

        domain = tldextract.extract(full_url).top_domain_under_public_suffix.lower()
        if domain != base_domain:
            continue

        if full_url not in links:
            links[full_url] = tag.get_text(" ", strip=True)

    return links


def rank_links(links, max_pages=8):
    scored = []
    for url, text in links.items():
        haystack = (text + " " + urlparse(url).path).lower()
        score = sum(points for word, points in KEYWORD_SCORES.items() if word in haystack)
        if score > 0:
            scored.append({"url": url, "text": text, "score": score})

    scored.sort(key=lambda item: item["score"], reverse=True)
    return scored[:max_pages]


# Pages where payment information usually sits, tried even when the home page does not link to them.
COMMON_PATHS = ("/checkout", "/cart", "/payment", "/payments", "/pay", "/how-to-pay", "/payment-methods", "/payment-options",
                "/faq", "/faqs", "/delivery", "/shipping", "/terms", "/terms-and-conditions", "/pricing", "/contact", "/contact-us",
                "/about", "/about-us", "/help", "/support", "/shop", "/store", "/book", "/booking")
SITEMAP_WORDS = tuple(KEYWORD_SCORES)


def sitemap_links(xml, base_url, limit=400):
    """Addresses listed in a sitemap.xml (or sitemap index), on the same site, best payment-related ones first."""
    import re
    base_domain = tldextract.extract(base_url).top_domain_under_public_suffix.lower()
    found = {}
    for loc in re.findall(r"<loc>\s*(?:<!\[CDATA\[)?\s*([^<\s\]]+)", xml or "", flags=re.I):
        loc = loc.strip()
        if not loc.startswith(("http://", "https://")) or loc.lower().endswith(SKIP_EXTENSIONS):
            continue
        if tldextract.extract(loc).top_domain_under_public_suffix.lower() != base_domain:
            continue
        found[loc] = loc.rsplit("/", 1)[-1].replace("-", " ").replace("_", " ")
        if len(found) >= limit:
            break
    return found


def common_urls(base_url, extra=()):
    parsed = urlparse(base_url)
    root = f"{parsed.scheme}://{parsed.netloc}"
    paths = list(COMMON_PATHS) + ["/" + p.strip().lstrip("/") for p in extra if p.strip()]
    return {root + path: path.strip("/").replace("-", " ") for path in paths}


def sitemap_addresses(robots_text, base_url):
    """Sitemap addresses named in robots.txt, then the usual one."""
    import re
    found = re.findall(r"(?im)^\s*sitemap:\s*(\S+)", robots_text or "")
    usual = urljoin(base_url, "/sitemap.xml")
    return list(dict.fromkeys(found + [usual]))[:4]


def forwarding_address(html, base_url):
    """Where a page that only forwards sends the visitor (meta refresh, or a one-line script). None for a normal page."""
    import re
    soup = BeautifulSoup(html or "", "lxml")
    if len(soup.get_text(" ", strip=True)) > 400 or len(soup.find_all("a")) > 12:
        return None
    meta = soup.find("meta", attrs={"http-equiv": re.compile("refresh", re.I)})
    if meta and meta.get("content"):
        match = re.search(r"url\s*=\s*['\"]?([^'\";]+)", meta["content"], re.I)
        if match:
            return urljoin(base_url, match.group(1).strip())
    for script in soup.find_all("script"):
        code = script.get_text()
        match = re.search(r"(?:window\.|document\.|top\.)?location(?:\.href|\.replace)?\s*(?:=|\()\s*['\"]([^'\"]+)['\"]", code)
        if match and not match.group(1).startswith(("#", "javascript:")):
            return urljoin(base_url, match.group(1))
    return None
