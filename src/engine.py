import time
from datetime import datetime, timezone

import tldextract

from . import cogni
from .discover import find_links, rank_links
from .extract import find_payment_terms, load_keywords
from .fetcher import get_page
from .providers import find_provider_signals, load_providers, summarise_providers
from .find_website import confident_match, rank_candidates, search_payment_snippets, search_websites, tidy_name
from .score import classify_channel, infer_channel, summarise


class Stopped(Exception):
    """Raised when the officer presses Stop."""


def domain_of(url):
    return tldextract.extract(url).top_domain_under_public_suffix.lower()


def find_candidates(company_name, limit=5):
    return rank_candidates(company_name, search_websites(company_name))[:limit]


def pick_site(company_name, finder=None):
    """Find the official website without asking. Returns {"auto": candidate or None, "candidates": [...], "how": ...}.
    A search result is picked automatically only when it clearly is this company; otherwise Cogni (if connected)
    researches it; if that finds nothing the officer gets the short list to confirm."""
    name = tidy_name(company_name)
    try:
        local = find_candidates(company_name)
    except Exception:
        local = []
    for candidate in local:
        if confident_match(name, candidate):
            return {"auto": candidate, "candidates": local, "how": "search"}
    if finder:
        try:
            found = finder(name)
        except Exception:
            found = []
        if found:
            return {"auto": found[0], "candidates": found + [c for c in local if c["domain"] not in {f["domain"] for f in found}], "how": "cogni"}
    return {"auto": None, "candidates": local, "how": ""}


def investigate(company_name, website, progress=None, should_stop=None,
                max_pages=20, use_browser=True, delay=0.4, ai=None, see=None, profiler=None):
    emit = progress or (lambda event: None)
    stopped = should_stop or (lambda: False)
    shown_name = company_name
    company_name = tidy_name(company_name)

    def step(stage, message, percent):
        if stopped():
            raise Stopped()
        emit({"stage": stage, "message": message, "percent": percent})

    company_domain = domain_of(website)
    pages = []
    skipped = []
    status = "ok"
    blocked_reason = ""

    def read_all(items, lead, low, high):
        """Fetch several pages at once (six at a time), yielding (item, page) in order as they finish."""
        from concurrent.futures import ThreadPoolExecutor

        def one(pair):
            number, item = pair
            if stopped():
                return item, {"ok": False, "error": "Stopped"}
            time.sleep(delay * (number % 6))
            return item, get_page(item["url"], use_browser=use_browser)
        with ThreadPoolExecutor(max_workers=6) as pool:
            for index, (item, got) in enumerate(pool.map(one, list(enumerate(items))), start=1):
                step("pages", f"{lead}: {item['text'] or item['url']}", low + int((high - low) * index / max(len(items), 1)))
                yield item, got

    step("site", f"Opening {website}", 4)
    home = get_page(website, use_browser=use_browser)

    if home["ok"]:
        pages.append({"url": home["url"], "html": home["html"], "source": "company website"})
        links = find_links(home["html"], home["url"])
        best = rank_links(links, max_pages=max_pages)
        step("pages", f"Found {len(links)} links; reading the {len(best)} most promising", 20)

        for item, extra in read_all(best, "Reading", 20, 65):
            if extra["ok"]:
                pages.append({"url": extra["url"], "html": extra["html"], "source": "company website"})
            else:
                skipped.append({"url": item["url"], "error": extra["error"]})

        # go one level deeper: payment pages are often linked from the pages just read (FAQ -> delivery -> checkout)
        seen = {p["url"] for p in pages} | {s["url"] for s in skipped} | set(links)
        deeper = {}
        for page in pages[1:]:
            for url, text in find_links(page["html"], page["url"]).items():
                if url not in seen and url not in deeper:
                    deeper[url] = text
        second = rank_links(deeper, max_pages=max(max_pages // 2, 3))
        second = second[:max(0, max_pages * 2 - len(pages))]
        for item, extra in read_all(second, "Reading deeper", 65, 69):
            if extra["ok"]:
                pages.append({"url": extra["url"], "html": extra["html"], "source": "company website"})
            else:
                skipped.append({"url": item["url"], "error": extra["error"]})
    else:
        status = "blocked"
        blocked_reason = home["error"]
        step("pages", "Website could not be read - flagged for a manual check", 65)

    step("search", "Searching public sources for payment information", 72)
    pages.extend(search_payment_snippets(company_name, company_domain))

    if see and status == "ok":
        # pictures: payment logos and badges, and wording drawn as images, are invisible to text matching
        from . import vision
        targets = [home["url"]] + [p["url"] for p in pages[1:] if any(w in p["url"].lower() for w in ("pay", "checkout", "delivery", "faq", "how"))][:1]
        for number, target in enumerate(targets, start=1):
            if stopped():
                raise Stopped()
            step("pages", f"Cogni is reading screenshots of {target}", 80 + number * 3)
            text, _error = vision.read_page_images(target, see)
            if text:
                pages.append({"url": target + "#screenshot", "html": vision.as_page(text), "source": "company website"})

    step("score", "Matching payment terms and scoring the evidence", 90)
    keywords = load_keywords()
    evidence = []
    for checked in pages:
        for found in find_payment_terms(checked["html"], checked["url"], keywords):
            found["source"] = checked["source"]
            evidence.append(found)

    providers = load_providers()
    provider_evidence = []
    for checked in pages:
        provider_evidence.extend(find_provider_signals(
            checked["html"], checked["url"], checked["source"], providers))
    provider_rows = summarise_providers(provider_evidence, providers, company_domain)

    ai_result = {"used": False, "error": "", "note": "", "unverified": [], "added_methods": 0, "added_providers": 0, "channel": ""}
    if ai:
        step("ai", "Cogni is researching this organisation (deep dive)", 92)
        quiet = [92]

        def ai_progress(message):
            quiet[0] = min(95, quiet[0] + 1)
            emit({"stage": "ai", "message": message, "percent": quiet[0]})

        found = sorted({e["term"] for e in evidence} | {r["provider"] for r in provider_rows})
        summary = ("payment wording found: " + ", ".join(found)) if found else (
            "nothing readable about payment" + (" (the website blocked access)" if status == "blocked" else ""))
        review = ai(company_name, website, pages, list(keywords), company_domain,
                    progress=ai_progress, should_stop=stopped, found_summary=summary)
        if stopped():
            raise Stopped()
        for extra in review.get("extra_pages", []):
            if extra["url"] not in {p["url"] for p in pages}:
                pages.append(extra)
        for url in review.get("visited", []):
            if url not in {p["url"] for p in pages}:
                pages.append({"url": url, "html": "", "source": "visited by Cogni"})
        known = {(e["category"], e["term"], e["page"]) for e in evidence}
        for extra in review["evidence"]:
            if (extra["category"], extra["term"], extra["page"]) not in known:
                known.add((extra["category"], extra["term"], extra["page"]))
                evidence.append(extra)
                ai_result["added_methods"] += 1
        seen_signals = {(e["provider"], e["page"]) for e in provider_evidence}
        for signal in review["provider_signals"]:
            if (signal["provider"], signal["page"]) not in seen_signals:
                seen_signals.add((signal["provider"], signal["page"]))
                provider_evidence.append(signal)
                ai_result["added_providers"] += 1
        provider_rows = summarise_providers(provider_evidence, providers, company_domain)
        ai_result.update(used=review["used"], error=review["error"], note=review["note"],
                         unverified=review["unverified"], mode=review.get("mode", "deep"),
                         answer=review.get("answer", ""), reported=review.get("reported", 0),
                         visited=len(review.get("visited", [])),
                         channel=review.get("channel", ""), provider=review.get("provider", ""))

    rows = summarise(evidence, company_domain)
    channel, channel_source, channel_basis = classify_channel(rows), "methods", []
    if channel == "Undetermined":
        said = (ai_result.get("channel") or "").strip().capitalize()
        if said in ("Online", "Physical", "Both"):
            channel, channel_source = said, "cogni"
            channel_basis = [{"cue": "Cogni", "page": website, "quote": ai_result.get("note", "")}]
        else:
            channel, channel_basis = infer_channel(pages)
            channel_source = "inferred" if channel != "Undetermined" else "methods"
    business = None
    if profiler:
        step("profile", "Building the business profile: owner, locations, contacts, residency", 96)
        quiet2 = [96]

        def profile_progress(message):
            quiet2[0] = min(99, quiet2[0] + 1)
            emit({"stage": "profile", "message": message, "percent": quiet2[0]})

        business = profiler(website, company_name, pages, payments={"methods": sorted({r["term"] for r in rows})},
                            progress=profile_progress, should_stop=stopped)
        if stopped():
            raise Stopped()
    seen = set()
    sources = []
    for checked in pages:
        if checked["url"] not in seen:
            seen.add(checked["url"])
            sources.append({"url": checked["url"], "source": checked["source"]})

    emit({"stage": "score", "message": "Done", "percent": 100})
    return {
        "company": shown_name,
        "website": website,
        "domain": company_domain,
        "status": status,
        "blocked_reason": blocked_reason,
        "channel": channel,
        "channel_label": channel + (" (inferred)" if channel_source == "inferred" else " (per Cogni)" if channel_source == "cogni" else ""),
        "channel_source": channel_source,
        "channel_basis": channel_basis,
        "methods": rows,
        "evidence": evidence,
        "providers": provider_rows,
        "ai": ai_result,
        "business": business,
        "provider_evidence": provider_evidence,
        "sources": sources,
        "skipped": skipped,
        "created": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }
