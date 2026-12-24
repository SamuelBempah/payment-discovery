import time
from datetime import datetime, timezone

from urllib.parse import urljoin

import tldextract

from . import compliance, ocr, registry as registry_search, signals, social, socialpages, verify
from .discover import common_urls, forwarding_address, find_links, rank_links, sitemap_addresses, sitemap_links
from .extract import load_keywords
from .fetcher import checkout_walk, get_page, page_picture, requests_made
from .providers import find_provider_signals, load_providers, summarise_providers
from .find_website import confident_match, rank_candidates, search_payment_snippets, search_websites, tidy_name
from .score import classify_channel, infer_channel, summarise


SHOP_PLATFORMS = {"WooCommerce", "Shopify", "Magento", "OpenCart", "PrestaShop", "BigCommerce", "Wix Stores", "Squarespace Commerce", "Ecwid"}


def _skipped(url, options):
    low = url.lower()
    return any(w and w.lower() in low for w in options.get("skip_words", []))


def _fetch_text(url, limit=1_500_000):
    data = _fetch_bytes(url)
    return data[:limit].decode("utf-8", errors="ignore") if data else ""


def _fetch_bytes(url):
    try:
        import httpx
        got = httpx.get(url, timeout=15, follow_redirects=True, headers={"User-Agent": "Mozilla/5.0 TillScout"})
        return got.content if got.status_code == 200 else None
    except Exception:
        return None


# what to read: the Settings "reading depth" picks a set of these
DEFAULT_OPTIONS = {"skip_words": [], "extra_paths": [], "scripts": True, "network": True, "social": True, "verify": True, "registry": True, "images": False, "pictures": False, "follow_redirects": True, "hidden_pages": True}
DEPTHS = {
    "quick": {"scripts": False, "network": False, "social": False, "verify": False, "registry": False, "images": False, "pictures": False, "hidden_pages": False},
    "standard": {"scripts": True, "network": True, "social": True, "images": False, "pictures": False, "hidden_pages": True},
    "thorough": {"scripts": True, "network": True, "social": True, "images": True, "pictures": True, "hidden_pages": True},
}


class Stopped(Exception):
    """Raised when the officer presses Stop."""


def domain_of(url):
    return tldextract.extract(url).top_domain_under_public_suffix.lower()


def find_candidates(company_name, limit=5):
    return rank_candidates(company_name, search_websites(company_name))[:limit]


def pick_site(company_name):
    """Find the official website without asking. Returns {"auto": candidate or None, "candidates": [...], "how": ...}.
    A search result is picked automatically only when it clearly is this company; otherwise the officer gets the short list to confirm."""
    name = tidy_name(company_name)
    try:
        local = find_candidates(company_name)
    except Exception:
        local = []
    for candidate in local:
        if confident_match(name, candidate):
            return {"auto": candidate, "candidates": local, "how": "search"}
    return {"auto": None, "candidates": local, "how": ""}


def investigate(company_name, website, progress=None, should_stop=None,
                max_pages=20, use_browser=True, delay=0.4, profiler=None, options=None):
    emit = progress or (lambda event: None)
    stopped = should_stop or (lambda: False)
    options = dict(DEFAULT_OPTIONS, **(options or {}))
    from .fetcher import REMOTE
    if REMOTE["relay"]:  # every page read through another computer opens a browser page there: keep a run small
        max_pages = min(max_pages, 12)
        options = dict(options, social=False)  # social platforms need a login and would only open tabs on that computer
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
    if home["ok"] and options["follow_redirects"]:
        for _ in range(2):  # a page that only forwards (meta refresh or a script) hides the real site behind it
            target = forwarding_address(home["html"], home["url"])
            if not target or target == home["url"]:
                break
            step("site", f"Following the page to {target}", 5)
            moved = get_page(target, use_browser=use_browser)
            if not moved["ok"]:
                break
            home = moved
            website = moved["url"]

    if home["ok"]:
        pages.append({"url": home["url"], "html": home["html"], "source": "company website"})
        links = {u: t for u, t in find_links(home["html"], home["url"]).items() if not _skipped(u, options)}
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
                if url not in seen and url not in deeper and not _skipped(url, options):
                    deeper[url] = text
        second = rank_links(deeper, max_pages=max(max_pages // 2, 3))
        second = second[:max(0, max_pages * 2 - len(pages))]
        for item, extra in read_all(second, "Reading deeper", 65, 69):
            if extra["ok"]:
                pages.append({"url": extra["url"], "html": extra["html"], "source": "company website"})
            else:
                skipped.append({"url": item["url"], "error": extra["error"]})
        # payment pages are often not linked from the home page: read the sitemaps and try the usual addresses
        known = {p["url"].rstrip("/") for p in pages} | {s["url"].rstrip("/") for s in skipped}
        hidden = {}
        queue = []
        if options["hidden_pages"]:
            robots = get_page(urljoin(home["url"], "/robots.txt"), use_browser=False)
            queue = sitemap_addresses(robots["html"] if robots["ok"] else "", home["url"])
        for address in queue:
            if len(queue) > 8:
                break
            sitemap = get_page(address, use_browser=False)
            if not sitemap["ok"]:
                continue
            found = sitemap_links(sitemap["html"], home["url"])
            nested = [u for u in found if u.lower().split("?")[0].endswith(".xml")]
            queue.extend(u for u in nested[:3] if u not in queue)
            hidden.update({u: t for u, t in found.items() if u not in nested})
        for url, text in (common_urls(home["url"], options["extra_paths"]) if options["hidden_pages"] else {}).items():
            hidden.setdefault(url, text)
        hidden = {u: t for u, t in hidden.items() if u.rstrip("/") not in known and not _skipped(u, options)}
        third = rank_links(hidden, max_pages=max(max_pages // 2, 6))
        for item, extra in read_all(third, "Trying", 69, 71):
            if extra["ok"] and len(extra["html"]) > 200:
                pages.append({"url": extra["url"], "html": extra["html"], "source": "company website"})

        # embedded pay or order pages (frames) are separate documents
        for item, extra in read_all([{"url": u, "text": "embedded page"} for u in signals.frame_urls(pages)], "Reading embedded page", 71, 72):
            if extra["ok"] and len(extra["html"]) > 200:
                pages.append({"url": extra["url"], "html": extra["html"], "source": "company website"})
    else:
        status = "blocked"
        blocked_reason = home["error"]
        step("pages", "Website could not be read - flagged for a manual check", 65)

    step("search", "Searching public sources for payment information", 72)
    pages.extend(search_payment_snippets(company_name, company_domain))

    picture_pages = []
    if status == "ok" and (options["images"] or options["pictures"]) and ocr.available() and not stopped():
        if options["images"]:
            step("score", "Reading the words inside banners, flyers and price pictures", 84)
            picture_pages += ocr.read_images(ocr.candidate_images(pages, limit=14), _fetch_bytes, limit=14, should_stop=stopped,
                                             progress=lambda m: emit({"stage": "score", "message": m, "percent": 85}))
        if options["pictures"] and use_browser:
            shots = [home["url"]] + [p["url"] for p in pages[1:] if any(w in p["url"].lower() for w in ("pay", "checkout", "how", "deliver", "faq", "price"))][:2]
            for number, target in enumerate(shots, start=1):
                if stopped():
                    break
                step("score", f"Taking a picture of {target} and reading it", 86 + number)
                png = page_picture(target)
                text = ocr.read_bytes(png) if png else ""
                if ocr.worth_reading(text):
                    picture_pages.append(ocr.as_page(text, target + "#screenshot", kind="screenshot"))
        pages.extend(picture_pages)
    elif (options["images"] or options["pictures"]) and not ocr.available():
        skipped.append({"url": "(pictures)", "error": "Picture reading is not installed in this build"})

    step("score", "Reading page code, logos, structured data, checkout markup and wording", 88)
    keywords = load_keywords()
    providers = load_providers()
    analysis = signals.analyse(pages, keywords)
    extra_docs = []
    if status == "ok" and analysis["commerce"]["documents"] and not stopped():
        step("score", "Reading linked price lists and order forms (PDF)", 91)
        extra_docs = signals.read_documents(analysis["commerce"], home["url"], _fetch_bytes)
        if extra_docs:
            pages.extend(extra_docs)
            more = signals.analyse(extra_docs, keywords)
            analysis["evidence"].extend(more["evidence"])
            analysis["provider_signals"].extend(more["provider_signals"])
    evidence = analysis["evidence"]

    social_profiles = []
    if status == "ok" and options["social"] and not stopped():
        step("score", "Reading the business's Instagram, Facebook and other pages linked from its site", 89)
        links = []
        for checked in pages:
            if checked["source"] == "company website":
                for item in socialpages.find_in_html(checked["html"], checked["url"]):
                    if item["platform"] not in ("WhatsApp",) and (item["platform"], item["handle"].lower()) not in {(l["platform"], l["handle"].lower()) for l in links}:
                        links.append(item)
        base = {"name": company_name, "website": website, "phones": [], "emails": [], "whatsapp": []}
        for item in links[:6]:
            if stopped():
                break
            data = socialpages.read_public(item["url"], lambda u: get_page(u, use_browser=False))
            data["linked_from_base"], data["origin"] = True, "website"
            data["match"], data["match_reasons"] = socialpages.match(base, data)[0], socialpages.match(base, data)[1]
            data["payment"] = social.payment_cues(" . ".join([data.get("bio", ""), (data.get("text") or "")[:800]] + (data.get("posts") or [])))
            data.pop("text", None)
            social_profiles.append(data)
            for method in data["payment"]["methods"]:
                category = next((c for c, terms in keywords.items() if method in terms), "")
                if category:
                    evidence.append({"category": category, "term": method, "page": item["url"], "source": "social page",
                                     "quote": (data.get("bio") or data.get("title") or "")[:200], "label": None, "how": "wording"})

    provider_evidence = []
    for checked in pages:
        provider_evidence.extend(find_provider_signals(checked["html"], checked["url"], checked["source"], providers))
    provider_evidence.extend(analysis["provider_signals"])
    bundles = 0
    if status == "ok" and options["scripts"] and not stopped():
        step("score", "Reading the site's script files for payment integrations", 91)
        for url in signals.script_urls(pages):
            body = _fetch_text(url)
            if body:
                bundles += 1
                provider_evidence.extend(signals.scan_script(body, url, home["url"], providers))
    if status == "ok" and use_browser and options["network"] and not stopped():
        step("score", "Watching what the checkout pages contact while they load", 92)
        targets = [home["url"]] + [p["url"] for p in pages[1:] if any(w in p["url"].lower() for w in ("checkout", "cart", "pay", "order", "shop", "book"))][:2]
        watched = 0
        for target in targets:
            contacted = requests_made(target)
            if contacted:
                watched += 1
                provider_evidence.extend(signals.from_requests(contacted, target, providers))
        analysis["coverage"]["pages_watched"] = watched
    analysis["coverage"]["scripts_read"] = bundles
    provider_rows = summarise_providers(provider_evidence, providers, company_domain)
    coverage = dict(analysis["coverage"], documents_read=len(extra_docs), skipped=len(skipped), pictures_read=len(picture_pages))

    probes, walked = {"selling": False, "facts": []}, {"pages": [], "added": False, "options": []}
    rows = summarise(evidence, company_domain)
    certainty = verify.method_certainty(evidence, company_domain)
    if status == "ok" and options["verify"] and not stopped() and "Confirmed" not in {c["level"] for c in certainty.values()}:
        step("score", "Checking the site's own shop data and checkout to be sure of the payment method", 93)
        platform = analysis["commerce"].get("platform") or ""
        probes = verify.store_probes(home["url"], platform, _fetch_text)
        looks_like_shop = probes["selling"] or platform in SHOP_PLATFORMS or analysis["commerce"]["online"] or analysis["commerce"]["channels"]
        if use_browser and looks_like_shop and not stopped():
            step("score", "Adding an item to the basket and reading the checkout (nothing is bought or submitted)", 94)
            walked = checkout_walk(home["url"])
            walk_pages = [dict(p, source="checkout test", kind="checkout") for p in walked["pages"] if p.get("html")]
            if walked["options"]:
                from html import escape
                walk_pages.append({"url": home["url"] + "#checkout-options", "source": "checkout test", "kind": "checkout",
                                   "html": "<html><body>" + "".join(f"<p>{escape(o)}</p>" for o in walked["options"]) + "</body></html>"})
            if walk_pages:
                more = signals.analyse(walk_pages, keywords)
                for found in more["evidence"]:
                    found["source"], found["how"] = "checkout test", "checkout test"
                evidence.extend(more["evidence"])
                provider_evidence.extend(more["provider_signals"])
                pages.extend(walk_pages)
                rows = summarise(evidence, company_domain)
                certainty = verify.method_certainty(evidence, company_domain)
                provider_rows = summarise_providers(provider_evidence, providers, company_domain)
        analysis["coverage"]["checkout_read"] = len(walked["pages"])
    channel, channel_source, channel_basis = classify_channel(rows), "methods", []
    commerce = analysis["commerce"]
    if channel == "Undetermined":
        guess, basis = infer_channel(pages)
        basis = list(basis)
        online = guess in ("Online", "Both") or bool(commerce["online"] or commerce["channels"] or commerce["platform"] in SHOP_PLATFORMS)
        physical = guess in ("Physical", "Both") or bool(commerce["physical"] or commerce["address"])
        for item in commerce["online"] + commerce["channels"] + commerce["physical"]:
            basis.append({"cue": item["what"], "page": item["page"], "quote": item["quote"]})
        if online or physical:
            channel = "Both" if online and physical else "Online" if online else "Physical"
            channel_source, channel_basis = "inferred", basis[:8]
    for row in rows:
        info = certainty.get((row["category"], row["term"]))
        row["certainty"], row["certainty_why"] = (info["level"], info["why"]) if info else ("Stated", "")
    channel_check = verify.channel_certainty(channel_source, rows, certainty, probes, walked)
    register = None
    if options["registry"] and status == "ok" and not stopped():
        step("score", "Looking the business name up in the Registrar General's register", 95)
        try:
            register = None
            for candidate in registry_search.name_candidates(company_name, company_domain, home.get("html", "") if home.get("ok") else ""):
                found = registry_search.lookup(candidate, searcher=lambda n, s: [])
                found.pop("web_hits", None)
                found["looked_up_as"] = candidate
                register = register or found
                if found.get("best") or found.get("error") or found.get("needs_person"):
                    register = found
                    break
            register = register or {"error": "", "matches": [], "best": None, "note": "No usable business name was found to look up."}
        except Exception as error:
            register = {"error": str(error)[:100], "matches": [], "best": None}
    tax = compliance.tax_facts(pages)
    found_ids = compliance.identifiers(pages)
    snapshot = compliance.snapshot(walked.get("png"), options.get("evidence_dir"), company_domain, home["url"]) if walked.get("png") else {}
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
        "channel_label": channel + ("" if channel_check["level"].startswith("Confirmed") or channel == "Undetermined" else " (" + channel_check["level"].lower() + ")"),
        "channel_source": channel_source,
        "channel_basis": channel_basis,
        "channel_certainty": channel_check,
        "store_facts": probes["facts"],
        "tax": tax,
        "identifiers": found_ids,
        "snapshot": snapshot,
        "registry": register,
        "review": compliance.review({"channel": channel, "commerce": commerce, "methods": rows, "domain": company_domain, "channel_certainty": channel_check}, tax, registry=register),
        "checkout_options": walked["options"],
        "methods": rows,
        "evidence": evidence,
        "providers": provider_rows,
        "commerce": commerce,
        "social": social_profiles,
        "coverage": coverage,
        "ignored": analysis["ignored"],
        "business": business,
        "provider_evidence": provider_evidence,
        "sources": sources,
        "skipped": skipped,
        "created": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }
