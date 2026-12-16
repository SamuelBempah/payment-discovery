"""Taxpayer prospect (pre-identification) report for the E-Commerce Unit.
One entity in, the template's six sections out: basic information, financial overview, website analysis, jurisdiction-based
prohibition clauses, recommendations, references. Every dependency is passed in, so the app and the tests choose them."""
import re
from datetime import datetime, timezone

from bs4 import BeautifulSoup

from . import access, appstore
from .profile import page_lines

PRICE = re.compile(r"(?:US\$|USD|\$|€|£|GH[₵¢S]|GHS|₵)\s?\d[\d,]*(?:\.\d+)?(?:\s?(?:/|per|a)\s?(?:mo(?:nth)?|yr|year|user|seat|week|day|licen[cs]e))?|\d[\d,]*(?:\.\d+)?\s?(?:USD|GHS|EUR|GBP)\b", re.IGNORECASE)
TIERS = ("free", "basic", "standard", "starter", "plus", "pro", "premium", "business", "team", "teams", "enterprise", "executive", "individual", "student", "family", "personal", "lite")
PLAN_WORDS = {"monthly": "monthly", "per month": "monthly", "/mo": "monthly", "annual": "annual", "yearly": "annual", "per year": "annual", "/yr": "annual",
              "one-time": "one-time purchase", "one time": "one-time purchase", "lifetime": "lifetime licence", "subscription": "subscription",
              "free trial": "free trial", "per user": "per user or seat", "per seat": "per user or seat", "pay as you go": "pay as you go",
              "installment": "instalments", "instalment": "instalments", "volume licens": "volume licensing", "usage-based": "usage based"}
FULFIL = [("Digital delivery", r"instant (?:access|delivery|download)|digital (?:download|delivery|product)|download(?:able)? (?:link|file)|licen[cs]e key|activation code|email(?:ed)? (?:to you|delivery)"),
          ("Account or subscription access", r"sign in|log in|create (?:an )?account|your account|my account"),
          ("Physical delivery", r"shipping (?:cost|rate|fee)|delivery (?:time|fee|within)|ships? (?:within|to)|courier|tracking number|dispatch"),
          ("Cash on delivery", r"cash on delivery|pay on delivery|\bcod\b"),
          ("Returns or refunds", r"return policy|refund policy|money.?back guarantee|refund")]


def parse_entities(text):
    """Lines like 'Adobe', 'Adobe, adobe.com' or just 'adobe.com'."""
    from .bulk import _site_text
    out, seen = [], set()
    for line in (text or "").splitlines():
        parts = [p.strip().strip(" ") for p in re.split(r"[,;\t|]+", line) if p.strip()]
        if not parts:
            continue
        site = next((_site_text(p) for p in parts if _site_text(p)), "")
        name = next((p for p in parts if not _site_text(p)), "")
        key = (site or name).lower().rstrip(".")
        if key and key not in seen:
            seen.add(key)
            out.append({"name": name[:120], "input": site.rstrip(".")[:200]})
    return out


def _clean(url):
    return (url or "").strip().strip(" ").rstrip(".")


# ---------------------------------------------------------------- reading the crawled pages
def offerings(pages, limit=40):
    """Product and service names from the navigation and from headings on product, pricing and shop pages."""
    names, seen = [], set()

    def add(text):
        text = " ".join(text.split())
        low = text.lower()
        if 3 <= len(text) <= 48 and low not in seen and not re.search(r"cookie|privacy|terms|login|log in|sign|contact|cart|search|menu|skip|support|help|about|careers|©", low):
            seen.add(low)
            names.append(text)
    for page in pages[:1]:
        soup = BeautifulSoup(page.get("html") or "", "lxml")
        for nav in soup.find_all(["nav", "header"])[:3]:
            for link in nav.find_all("a"):
                add(link.get_text(" ", strip=True))
    for page in pages:
        if page.get("kind") in ("pricing", "shop"):
            soup = BeautifulSoup(page.get("html") or "", "lxml")
            for heading in soup.find_all(["h1", "h2", "h3"])[:25]:
                add(heading.get_text(" ", strip=True))
    return names[:limit]


def price_lines(pages, limit=12):
    found, seen = [], set()
    for page in pages:
        if page.get("kind") not in ("pricing", "shop", "payment", "home", "other", "shipping"):
            continue
        for line in page_lines(page.get("html") or ""):
            if 6 <= len(line) <= 140 and PRICE.search(line) and line.lower() not in seen:
                seen.add(line.lower())
                found.append({"text": " ".join(line.split()), "page": page["url"]})
                if len(found) >= limit:
                    return found
    return found


def tiers_and_plans(pages):
    tiers, plans = [], []
    for page in pages:
        if page.get("kind") not in ("pricing", "shop", "payment", "home"):
            continue
        for line in page_lines(page.get("html") or ""):
            low = line.lower()
            if len(line) > 160:
                continue
            if PRICE.search(line) or len(line) <= 40:
                for tier in TIERS:
                    if re.search(rf"\b{tier}\b", low) and tier not in tiers:
                        tiers.append(tier)
            for word, label in PLAN_WORDS.items():
                if word in low and label not in plans:
                    plans.append(label)
    return [t.title() for t in tiers[:8]], plans[:8]


def fulfilment(pages):
    found = []
    for label, pattern in FULFIL:
        for page in pages:
            hit = next((" ".join(l.split())[:200] for l in page_lines(page.get("html") or "") if re.search(pattern, l, re.IGNORECASE) and len(l) < 400), "")
            if hit:
                found.append({"signal": label, "text": hit, "page": page["url"]})
                break
    return found


# ---------------------------------------------------------------- recommendations (drafted for an officer to review)
def recommendations(report):
    out = []
    access_status = (report.get("jurisdiction") or {}).get("status", "")
    partners = report.get("resellers") or []
    ai_partners = ((report.get("ai") or {}).get("ghana_partners")) or []
    apps = [a for a in (report.get("apps") or {}).get("apps", []) if a.get("in_ghana")]
    if access_status == "Restricted for Ghana":
        out.append("Direct purchase from Ghana is restricted by the entity itself. Use sales through local resellers, distributors or app stores as the way in.")
    if partners or ai_partners:
        count = len(partners) or len(ai_partners)
        out.append(f"Investigate the {count} Ghana reseller(s) or partner(s) listed in this report. Examine their withholding schedules to learn what they pay the non-resident entity, "
                   "and the amounts and dates of those payments.")
    if apps:
        out.append("The entity's app(s) are on sale in the Ghana store. Contact Google Play / Apple App Store for the account holder, revenue and Ghana download figures, "
                   "and make a test purchase to learn who the vendor is.")
    if access_status in ("Available to Ghana", "Possibly restricted", "Not determined"):
        out.append("Make a test purchase from a Ghana connection (VPN off) to confirm access, the price in Ghana cedis or dollars, the payment methods offered and who the merchant of record is.")
    residency = (report.get("business") or {}).get("residency", {}).get("verdict", "")
    if residency.startswith("Non-resident") or residency.startswith("Possibly non-resident"):
        out.append(f"TillScout's residency indicator reads '{residency}'. Confirm with the Registrar General's register and consider registration as a non-resident e-commerce taxpayer.")
    if not (report.get("financial") or {}).get("global_revenue"):
        out.append("No published revenue was found. Get the annual report or investor filing to size the entity before prioritising it.")
    out.append("Monitor the entity's social media and influencer promotions aimed at Ghana for evidence of continuing sales.")
    return out


def references(report):
    seen, out = set(), []

    def add(url, label=""):
        if isinstance(url, str) and url.startswith(("http://", "https://")) and url not in seen:
            seen.add(url)
            out.append({"url": url, "label": label})
    add((report.get("entity") or {}).get("website"), "Entity website")
    business = report.get("business") or {}
    for page in (business.get("crawl") or {}).get("pages", [])[:60]:
        add(page["url"], f"Page read ({page.get('kind', 'other')})")
    for q in (report.get("jurisdiction") or {}).get("quotes", []):
        add(q["page"], "Jurisdiction notice")
    for app in (report.get("apps") or {}).get("apps", []):
        add(app.get("url"), app.get("store", "App"))
    ai = report.get("ai") or {}
    for field in ("global_revenue", "ghana_or_africa_revenue", "accepts_ghana_customers"):
        add((ai.get(field) or {}).get("page"), "Cogni source: " + field.replace("_", " "))
    for partner in ai.get("ghana_partners", []):
        add(partner.get("page"), "Cogni source: partner")
    for social in (business.get("network") or {}).get("social", []):
        add(social["url"], social["platform"])
    for hit in ((business.get("network") or {}).get("mentions") or {}).get("hits", [])[:8]:
        add(hit["url"], "Public mention")
    return out


# ---------------------------------------------------------------- the six sections
def _lines(*pairs):
    return [{"label": label, "text": text} for label, text in pairs if text not in (None, "", [], "None")]


def _join(values, sep="; "):
    return sep.join(str(v) for v in values if v)


def sections(report):
    entity, business, ai = report["entity"], report.get("business") or {}, report.get("ai") or {}
    payments, fin = report.get("payments") or {}, report.get("financial") or {}
    juris, apps = report.get("jurisdiction") or {}, report.get("apps") or {"apps": []}
    network = business.get("network") or {}
    locations = [l["text"] for l in business.get("locations", [])[:3]]
    people = [f"{p['name']} ({p['role']})" for p in business.get("people", [])[:4]]
    app_text = _join([f"{a['store']}: {a['name'] or a['id']}" + ("" if a["in_ghana"] else " (not offered in the Ghana store)") for a in apps.get("apps", [])])
    social_text = _join([f"{s['platform']}: {s['url']}" for s in network.get("social", [])[:8]]) or _join([f"{k}: {v}" for k, v in (business.get("socials") or {}).items()])
    model = _join([m["model"] for m in business.get("business_model", [])[:3]], ", ")
    basic = _lines(
        ("Entity name", ai.get("legal_name") or ai.get("entity_name") or entity["name"] or entity["website"]),
        ("Nature of digital activity", ai.get("nature_of_digital_activity") or model),
        ("Website", entity["website"] + (" (picked automatically from a search: confirm it)" if entity.get("auto_picked") else "")),
        ("App and software platforms", app_text or "No app was found in the Ghana App Store, and none is linked from the site."),
        ("Social media", social_text),
        ("Entity location", _join([ai.get("headquarters")] + locations)),
        ("Contact address details", _join([_join(business.get("emails", [])[:3], ", "), _join(business.get("phones", [])[:3], ", ")] + locations[:1])),
        ("History", _join([("Founded " + ai["founded"]) if ai.get("founded") else "", ai.get("history", "")], ". ")),
        ("Profile (country of origin)", _join([ai.get("country_of_origin"), (business.get("residency") or {}).get("verdict")])),
        ("Core business", ai.get("core_business") or business.get("description") or business.get("title")),
        ("Owners and directors", _join(people)),
        ("Products and services on offer", _join(ai.get("products_and_services") or report.get("offerings") or [], ", ")))
    rev = ai.get("global_revenue")
    grev = ai.get("ghana_or_africa_revenue")

    def money(r):
        return f"{r['amount']} {r.get('currency', '')} ({r.get('year', '')})".replace("  ", " ").strip() + ("" if r.get("verified") else " [source not confirmed]") if r else ""
    financial = _lines(
        ("Global revenue", money(rev) or "Not found. Check the annual report or investor filing."),
        ("Ghana or sub-regional revenue", (money(grev) + (f", {grev['scope']}" if grev.get("scope") else "")) if grev else "Not published, or not found."),
        ("Pricing currency", _join(business.get("currencies", []), ", ")),
        ("Pricing policy", _join([ai.get("pricing_policy"), ("Tiers seen: " + _join(fin.get("tiers", []), ", ")) if fin.get("tiers") else ""], ". ")),
        ("Prices seen on the site", _join([p["text"] for p in fin.get("price_lines", [])[:6]])),
        ("Payment plan or policy", _join([ai.get("payment_plan"), _join(fin.get("plans", []), ", ")], ". ")),
        ("Payment method options", _join(payments.get("methods", []), ", ") + (f" (providers: {_join(payments.get('providers', []), ', ')})" if payments.get("providers") else "")))
    web_facts = report.get("website") or {}
    website = _lines(
        ("Identification of the website", web_facts.get("identification")),
        ("Nature of information on the website", web_facts.get("nature")),
        ("Transaction fulfilment", web_facts.get("fulfilment")))
    jurisdiction = _lines(("Status of access to Ghana", f"{juris.get('status', 'Not determined')}. {juris.get('summary', '')}"))
    for q in juris.get("quotes", [])[:4]:
        jurisdiction.append({"label": "Notice found", "text": f"“{q['text']}” ({q['page']})"})
    for p in juris.get("positive", [])[:4]:
        jurisdiction.append({"label": "Sign Ghana is served", "text": f"{p['signal']}: “{p['text']}” ({p['page']})"})
    ag = ai.get("accepts_ghana_customers")
    if ag:
        jurisdiction.append({"label": "Cogni's reading", "text": f"{ag['answer']}" + (f": “{ag['quote']}” ({ag['page']})" if ag.get("quote") else "") + ("" if ag.get("verified") else " [not confirmed on the page]")})
    for a in apps.get("apps", []):
        if not a["in_ghana"]:
            jurisdiction.append({"label": "App not offered in Ghana", "text": f"{a['store']}: {a['name'] or a['id']}"})
    jurisdiction.append({"label": "Note", "text": juris.get("note", "")})
    resellers = report.get("resellers") or []
    recs = [{"label": f"{i}", "text": t} for i, t in enumerate(report.get("recommendations", []), 1)]
    refs = [{"label": r["label"] or "Link", "text": r["url"]} for r in report.get("references", [])[:80]]
    out = [{"title": "Basic Information", "items": basic}, {"title": "Financial Overview", "items": financial},
           {"title": "Website Analysis", "items": website}, {"title": "Jurisdiction-based prohibition clauses", "items": jurisdiction},
           {"title": "Recommendations", "items": recs}, {"title": "References, links and documents", "items": refs}]
    if resellers:
        out.insert(5, {"title": "Ghana resellers and partners", "items": [
            {"label": r["name"] or r["domain"], "text": _join([r.get("website"), r.get("residency"), ("Reg. " + _join(r.get("registration_numbers", []), ", ")) if r.get("registration_numbers") else "",
                                                               ("Owners: " + _join(r.get("people", []), ", ")) if r.get("people") else "", r.get("phone"), r.get("city"),
                                                               ("Registrar General: " + r["registry"]) if r.get("registry") else ""])} for r in resellers]})
    return out


# ---------------------------------------------------------------- the whole run for one entity
def run_entity(entity, deps, progress=None, should_stop=None, resellers=None):
    """deps: find_site(name)->url|"", investigate(name,url)->payments dict, profile_fn(url,name,payments,pages_out)->profile,
    review(name,url,known)->cogni result|None, search(query,n), get_json, get_raw, probe(url), reseller_fn(site)->row."""
    emit = progress or (lambda message: None)
    stopped = should_stop or (lambda: False)
    name, url = entity.get("name", ""), _clean(entity.get("input", ""))
    report = {"entity": {"name": name, "website": "", "auto_picked": False}, "generated": datetime.now(timezone.utc).isoformat(), "errors": []}
    if not url and deps.get("find_site"):
        emit(f"Finding the website of {name}")
        try:
            url = deps["find_site"](name) or ""
            report["entity"]["auto_picked"] = bool(url)
        except Exception as error:
            report["errors"].append("Website search failed: " + str(error)[:100])
    if not url:
        report["errors"].append("No website could be found for this entity.")
        report["sections"] = sections({**report, "recommendations": ["Find the entity's website by hand and run it again."], "references": []})
        return report
    if not url.startswith(("http://", "https://")):
        url = "https://" + url
    report["entity"]["website"] = url
    label = name or url

    payments = {}
    if deps.get("investigate") and not stopped():
        emit(f"{label}: checking how it takes payment")
        try:
            payments = deps["investigate"](name or url, url) or {}
        except Exception as error:
            report["errors"].append("Payment check failed: " + str(error)[:100])
    report["payments"] = payments

    pages = []
    if deps.get("profile_fn") and not stopped():
        emit(f"{label}: crawling the site")
        try:
            report["business"] = deps["profile_fn"](url, name or url, payments, pages) or {}
        except Exception as error:
            report["business"] = {}
            report["errors"].append("Crawl failed: " + str(error)[:100])
    business = report.setdefault("business", {})
    report["offerings"] = offerings(pages)
    tiers, plans = tiers_and_plans(pages)
    report["financial"] = {"price_lines": price_lines(pages), "tiers": tiers, "plans": plans}
    kinds = business.get("kinds") or {}
    report["website"] = {
        "identification": _join([("Brand shown: " + (business.get("title") or business.get("trading_name") or "")) if (business.get("title") or business.get("trading_name")) else "",
                                 f"{business.get('pages_read', len(pages))} pages read", f"domain registered {(business.get('domain_info') or {}).get('registered')}" if (business.get("domain_info") or {}).get("registered") else "",
                                 f"registrar {(business.get('domain_info') or {}).get('registrar')}" if (business.get("domain_info") or {}).get("registrar") else ""], ". "),
        "nature": _join([f"{n} {k} page(s)" for k, n in sorted(kinds.items(), key=lambda kv: -kv[1])[:8]], ", ") + ((". Description: " + business["description"]) if business.get("description") else ""),
        "fulfilment": _join([f"{f['signal']}: “{f['text'][:140]}”" for f in fulfilment(pages)]) or "No delivery or fulfilment wording was found.",
    }

    if not stopped():
        emit(f"{label}: checking whether Ghana is served")
        report["jurisdiction"] = access.check(pages, url, deps.get("probe"))
    if not stopped():
        emit(f"{label}: looking in the App Store and Google Play")
        try:
            report["apps"] = appstore.find(name or url, pages, deps.get("search"), deps.get("get_json"), deps.get("get_raw"))
        except Exception as error:
            report["apps"] = {"apps": [], "reviews": {}, "note": "App store lookup failed: " + str(error)[:80]}

    if deps.get("review") and not stopped():
        emit(f"{label}: Cogni is researching revenue, history and Ghana partners")
        known = (f"domain {(business.get('domain_info') or {}).get('domain', '')}; TillScout found currencies {business.get('currencies', [])}; "
                 f"payment methods {payments.get('methods', [])}; Ghana access check: {report['jurisdiction']['status']}; "
                 f"apps {[a['name'] for a in report['apps']['apps']][:4]}; residency indicator {(business.get('residency') or {}).get('verdict', 'unknown')}")
        try:
            result = deps["review"](name or url, url, known)
            if result and result.get("used"):
                report["ai"] = result["data"]
            elif result and result.get("error"):
                report["errors"].append(result["error"])
        except Exception as error:
            report["errors"].append("Cogni research failed: " + str(error)[:100])

    if resellers and deps.get("reseller_fn") and not stopped():
        report["resellers"] = []
        for number, site in enumerate(resellers[:25], 1):
            if stopped():
                break
            emit(f"{label}: Ghana reseller {number} of {min(len(resellers), 25)}: {site.get('name') or site.get('domain')}")
            try:
                report["resellers"].append(deps["reseller_fn"](site))
            except Exception as error:
                report["resellers"].append({"name": site.get("name", ""), "domain": site.get("domain", ""), "website": site.get("input", ""), "error": str(error)[:100]})
    report["recommendations"] = recommendations(report)
    report["references"] = references(report)
    report["sections"] = sections(report)
    return report


def run_batch(entities, deps, options=None, progress=None, should_stop=None, resellers=None):
    options = options or {}
    stopped = should_stop or (lambda: False)
    emit = progress or (lambda event: None)
    total = len(entities)
    rows = []
    for number, entity in enumerate(entities, 1):
        if stopped():
            break
        emit({"done": number - 1, "total": total, "percent": int(100 * (number - 1) / max(total, 1)), "message": f"Starting {entity.get('name') or entity.get('input')}"})
        report = run_entity(entity, deps, progress=lambda message: emit({"done": number - 1, "total": total, "percent": int(100 * (number - 1) / max(total, 1)), "message": message}),
                            should_stop=stopped, resellers=resellers)
        rows.append(report)
        emit({"done": number, "total": total, "percent": int(100 * number / max(total, 1)), "message": f"Finished {entity.get('name') or entity.get('input')}", "row": report})
    return {"kind": "prospect", "title": options.get("title", "Prospect batch"), "created": datetime.now(timezone.utc).isoformat(),
            "count": len(rows), "stopped": stopped(), "rows": rows}
