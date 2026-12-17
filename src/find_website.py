import re
import time
import html as html_lib
from ddgs import DDGS
import tldextract

BLOCKED_DOMAINS = {
    "wikipedia.org", "linkedin.com", "facebook.com", "instagram.com",
    "twitter.com", "x.com", "youtube.com", "tiktok.com", "reddit.com",
    "crunchbase.com", "glassdoor.com", "trustpilot.com",
    "bing.com", "google.com", "duckduckgo.com", "yahoo.com",
}

BACKENDS = ["auto", "duckduckgo", "bing", "brave", "yahoo"]


def run_search(query, max_results):
    from . import fetcher
    hook = fetcher.REMOTE.get("search")
    if hook and fetcher.remote_first():  # this network blocks the search engines: the chosen computer searches
        hits = hook(query, max_results)
        if hits:
            return hits
    failures = 0
    for backend in BACKENDS:
        try:
            results = list(DDGS().text(query, max_results=max_results, backend=backend))
            if results:
                return results
        except Exception:
            failures += 1
        time.sleep(1)
    if hook:
        if failures == len(BACKENDS):  # every search engine refused or was unreachable: this network blocks them
            fetcher.note_network_failure()
        return hook(query, max_results)
    return []


def tidy_name(name):
    """ALL CAPS names search badly and read as shouting; use Title Case for searching (short acronyms stay)."""
    name = " ".join((name or "").split())
    if name.isupper() and len(name) > 4:
        return " ".join(w if len(w) <= 3 else w.title() for w in name.split(" "))
    return name


def search_websites(company_name, max_results=10):
    company_name = tidy_name(company_name)
    results = run_search(f"{company_name} official website", max_results)
    if not results:
        results = run_search(company_name, max_results)
    if not results:
        return []

    candidates = []
    seen_domains = set()
    for result in results:
        url = result.get("href", "")
        domain = tldextract.extract(url).top_domain_under_public_suffix.lower()
        if not domain or domain in BLOCKED_DOMAINS or domain in seen_domains:
            continue
        seen_domains.add(domain)
        candidates.append({
            "title": result.get("title", ""),
            "url": url,
            "domain": domain,
        })
    return candidates


def rank_candidates(company_name, candidates):
    words = [w for w in company_name.lower().split() if len(w) > 2]

    def score(candidate):
        return sum(1 for w in words if w in candidate["domain"].lower())

    return sorted(candidates, key=score, reverse=True)


COMPANY_SUFFIXES = {"ltd", "limited", "llc", "inc", "plc", "co", "company", "corp", "corporation", "gh", "the"}


def _words(text):
    return re.findall(r"[a-z0-9]+", text.lower())


def mentions_company(company_name, text):
    """True only when the text names this company, not merely shares one word of its name."""
    words = [w for w in _words(company_name) if w not in COMPANY_SUFFIXES] or _words(company_name)
    if not words:
        return False
    haystack = " " + " ".join(_words(text)) + " "
    if " " + " ".join(words) + " " in haystack:  # the whole name, in order
        return True
    return len(words) > 1 and "".join(words) in haystack.replace(" ", "")  # e.g. republicbar


def search_payment_snippets(company_name, company_domain="", max_results=10):
    """Public search results about this company's payments.

    Results from the company's own domain are always relevant. Anything else is kept only if it
    names the whole company, so a search for "Republic Bar" never pulls in republic.com."""
    company_name = tidy_name(company_name)
    queries = [f'"{company_name}" payment methods accepted']
    if company_domain:
        queries.insert(0, f"site:{company_domain} payment methods accepted")
    snippets, seen = [], set()

    for query in queries:
        for result in run_search(query, max_results):
            url = result.get("href", "")
            if not url or "aclick" in url or url in seen:
                continue
            text = f"{result.get('title', '')}. {result.get('body', '')}"
            own = bool(company_domain) and tldextract.extract(url).top_domain_under_public_suffix.lower() == company_domain
            if not own and not mentions_company(company_name, text + " " + url):
                continue
            seen.add(url)
            snippets.append({
                "url": url,
                "html": "<p>" + html_lib.escape(text) + "</p>",
                "source": "search result",
            })

    return snippets


def confident_match(company_name, candidate):
    """True when a search result is clearly this company: its title names the whole company, or every
    meaningful word of the name is in its web address (so a wrong site is never picked silently)."""
    if mentions_company(company_name, candidate.get("title", "")):
        return True
    words = [w for w in _words(company_name) if w not in COMPANY_SUFFIXES and len(w) > 2]
    domain = re.sub(r"[^a-z0-9]", "", candidate.get("domain", "").split(".")[0].lower())
    return bool(words) and all(w in domain for w in words)
