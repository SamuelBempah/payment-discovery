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
    for backend in BACKENDS:
        try:
            results = list(DDGS().text(query, max_results=max_results, backend=backend))
            if results:
                return results
        except Exception as error:
            print(f"  ({backend} failed)")
        time.sleep(1)
    return []


def search_websites(company_name, max_results=10):
    results = run_search(f"{company_name} official website", max_results)
    if not results:
        results = run_search(company_name, max_results)
    if not results:
        print("Search failed: no search engine returned results.")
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


def search_payment_snippets(company_name, max_results=10):
    results = run_search(f"{company_name} payment methods accepted", max_results)
    snippets = []

    for result in results:
        url = result.get("href", "")
        if "aclick" in url:
            continue
        text = f"{result.get('title', '')}. {result.get('body', '')}"
        snippets.append({
            "url": url,
            "html": "<p>" + html_lib.escape(text) + "</p>",
            "source": "search result",
        })

    return snippets