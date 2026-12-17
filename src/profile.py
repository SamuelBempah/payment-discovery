"""Business profile for GRA's e-commerce work: who the business is, who owns or runs it, where it is, how to reach it,
how it takes payment, and whether it looks resident in Ghana or not. Built from a crawl of the organisation's own
site, public registration records, pictures read by Cogni's image model, and Cogni's own research. Every item keeps
the page and the words it came from. The residency verdict is an indicator for an officer, never a legal finding."""
import html as html_lib
import json
import re
from collections import Counter

from bs4 import BeautifulSoup

from .domaininfo import GH_PHONE, site_profile, merge_profiles

COUNTRIES = {
    "Ghana": ("ghana",), "Nigeria": ("nigeria",), "Kenya": ("kenya",), "South Africa": ("south africa",),
    "United States": ("united states", "usa", "u.s.a", "u.s."), "United Kingdom": ("united kingdom", "england", "scotland", "wales", "u.k."),
    "Canada": ("canada",), "China": ("china", "shenzhen", "guangzhou", "hong kong"), "India": ("india",),
    "United Arab Emirates": ("united arab emirates", "uae", "dubai", "abu dhabi"), "Germany": ("germany",), "France": ("france",),
    "Netherlands": ("netherlands", "amsterdam"), "Ireland": ("ireland",), "Singapore": ("singapore",), "Australia": ("australia",),
    "Turkey": ("turkey", "türkiye", "istanbul"), "Togo": ("togo",), "Côte d'Ivoire": ("ivory coast", "côte d'ivoire", "cote d'ivoire"),
    "Senegal": ("senegal",), "Brazil": ("brazil",), "Italy": ("italy",), "Spain": ("spain",), "Switzerland": ("switzerland",),
    "Estonia": ("estonia",), "Cyprus": ("cyprus",), "Malta": ("malta",), "Pakistan": ("pakistan",), "Egypt": ("egypt",),
    "Uganda": ("uganda",), "Tanzania": ("tanzania",), "Rwanda": ("rwanda",), "Zimbabwe": ("zimbabwe",), "Zambia": ("zambia",),
}
DIAL = {"233": "Ghana", "234": "Nigeria", "254": "Kenya", "27": "South Africa", "1": "United States/Canada", "44": "United Kingdom",
        "86": "China", "91": "India", "971": "United Arab Emirates", "49": "Germany", "33": "France", "31": "Netherlands",
        "65": "Singapore", "61": "Australia", "90": "Turkey", "228": "Togo", "225": "Côte d'Ivoire", "221": "Senegal",
        "256": "Uganda", "255": "Tanzania", "250": "Rwanda", "263": "Zimbabwe", "260": "Zambia", "20": "Egypt", "92": "Pakistan"}
GH_PLACES = ("accra", "kumasi", "tema", "takoradi", "tamale", "cape coast", "sunyani", "koforidua", "ho,", "madina", "osu", "east legon",
             "spintex", "adenta", "dansoman", "kasoa", "labadi", "achimota", "lapaz", "kaneshie", "airport city", "cantonments", "ridge",
             "labone", "dzorwulu", "tesano", "teshie", "nungua", "weija", "amasaman", "ashaiman", "obuasi", "wa,", "bolgatanga", "ghana")
STREET = re.compile(r"\b(?:street|st\.|road|rd\.|avenue|ave\.|close|lane|plaza|mall|junction|crescent|highway|estate|complex|house no|"
                    r"p\.?o\.? box|pmb|opposite|near|behind|adjacent|floor|suite|building|tower|market|circle|roundabout)\b", re.IGNORECASE)
GPS_CODE = re.compile(r"\b[A-Z]{2}-\d{3,4}-\d{3,4}\b")
FOREIGN_FORMS = re.compile(r"\b(?:LLC|L\.L\.C\.|Inc\.?|Incorporated|Corp\.?|Pty(?:\.| )?Ltd|GmbH|S\.?A\.?R?\.?L\.?|B\.?V\.?|Sdn\.? Bhd|Pvt\.? Ltd|PLC|"
                           r"Oy|AB|A/S|S\.?r\.?l\.?|FZE|FZ-LLC|FZCO)\b")
GH_FORMS = re.compile(r"\b(?:Limited|Ltd\.?|Enterprise|Enterprises|Ventures|Company Limited|Co\. Ltd)\b", re.IGNORECASE)
LEGAL_NAME = re.compile(
    r"(?:©|&copy;|Copyright)\s*(?:\d{4}(?:\s*[-–]\s*\d{4})?\s*[,.]?\s*)?([A-Z][\w&.,'’ \-]{2,70}?(?:Ltd\.?|Limited|LLC|L\.L\.C\.|Inc\.?|Corp\.?|PLC|"
    r"Enterprises?|Ventures|Technologies|Solutions|Holdings|Group|Services|GmbH|Pty\.? ?Ltd|B\.?V\.?|Company|Co\.))")
REGISTERED = re.compile(r"(?i:registered|incorporated)\s+(?i:in|under the laws of|as)\s+([A-Z][A-Za-z ,'’&]{2,60}?)(?:\s+(?:with|under|as|on|number|no\b|company)|[.;|\n]|$)")
ROLE = (r"(?:Co-?\s?Founder|Founder|Owner|Proprietor|Proprietress|Chief Executive Officer|CEO|Managing Director|Executive Director|"
        r"Director|Chairman|Chairperson|Chair|President|Principal|Partner|General Manager|Country Manager|Head of [A-Z][a-z]+|CFO|CTO|COO)")
NAME = r"((?:(?:Mr|Mrs|Ms|Dr|Prof|Nana|Hon|Rev|Alhaji|Madam|Chief)\.?\s+)?[A-Z][a-z'’\-]{1,20}(?:\s+[A-Z]\.?)?(?:\s+[A-Z][a-z'’\-]{1,20}){1,2})"
PEOPLE_PATTERNS = [
    re.compile(NAME + r"\s*[,|–—\-:(]\s*(?:the\s+)?(" + ROLE + r"(?:\s*(?:&|and|/)\s*" + ROLE + r")?)\b"),
    re.compile(r"\b(" + ROLE + r")\s*[:–—\-]\s*" + NAME),
    re.compile(NAME + r"\s+is\s+(?:the|our|a)\s+(?:\w+\s+){0,2}?(" + ROLE + r")\b", re.IGNORECASE),
    re.compile(r"\b(?:founded|owned|established|started|run|managed|led|directed)\s+by\s+" + NAME),
]
NOT_NAMES = {"contact", "privacy", "terms", "home", "customer", "service", "services", "ghana", "limited", "accra", "company", "about", "our",
             "the", "and", "read", "more", "learn", "click", "here", "shop", "store", "online", "team", "support", "help", "policy",
             "cookie", "cookies", "login", "sign", "register", "cart", "checkout", "terms", "conditions", "managing", "executive",
             "chief", "officer", "director", "founder", "owner", "all", "rights", "reserved", "copyright", "website", "page"}
CURRENCY = {"GHS": re.compile(r"GH\s?[₵¢C]|GHS|GHc|₵\s?\d|cedis?\b", re.IGNORECASE), "USD": re.compile(r"US\$|USD|\$\s?\d", re.IGNORECASE),
            "GBP": re.compile(r"£\s?\d|GBP"), "EUR": re.compile(r"€\s?\d|EUR\b"), "NGN": re.compile(r"₦|NGN\b")}
MODEL_WORDS = {
    "Online store": ("add to cart", "add to basket", "checkout", "buy now", "shopping cart", "order now", "free delivery", "cash on delivery"),
    "Marketplace": ("sell on", "become a seller", "vendors", "sellers", "marketplace", "list your"),
    "Digital service or software": ("subscribe", "subscription", "free trial", "monthly plan", "sign up", "api", "platform", "saas", "download the app", "per month"),
    "Booking or travel": ("book now", "reservation", "check-in", "flight", "hotel", "tour package", "book a table"),
    "Digital content": ("streaming", "download", "e-book", "ebook", "online course", "tutorial", "premium content", "membership"),
    "Advertising or classifieds": ("advertise with us", "post an ad", "classified", "listings"),
    "Delivery or logistics": ("courier", "dispatch rider", "track your parcel", "freight", "logistics"),
}


def page_lines(html):
    soup = BeautifulSoup(html or "", "lxml")
    for tag in soup(["script", "style", "noscript"]):
        tag.decompose()
    return [" ".join(line.split()) for line in soup.get_text("\n", strip=True).splitlines() if line.strip()]


def json_ld(html):
    """All schema.org objects a page declares about itself (businesses, people, places)."""
    out = []
    for block in re.findall(r'<script[^>]*application/ld\+json[^>]*>(.*?)</script>', html or "", re.S | re.I):
        try:
            data = json.loads(html_lib.unescape(block).strip())
        except ValueError:
            continue
        stack = [data]
        while stack:
            item = stack.pop()
            if isinstance(item, list):
                stack.extend(item)
            elif isinstance(item, dict):
                if "@type" in item:
                    out.append(item)
                stack.extend(v for v in item.values() if isinstance(v, (dict, list)))
    return out


def _types(item):
    t = item.get("@type", [])
    return [t] if isinstance(t, str) else [str(x) for x in t]


def good_name(name):
    parts = [p.strip(".").lower() for p in name.split()]
    return 2 <= len(parts) <= 4 and not any(p in NOT_NAMES for p in parts) and all(len(p) > 1 or p.isalpha() for p in parts)


def _quote(line, start, end, width=70):
    return line[max(0, start - width):min(len(line), end + width)].strip()


def find_people(pages):
    people, seen = [], set()
    for page in pages:
        weight = 2 if page.get("kind") in ("about", "team", "legal", "contact", "image") else 1
        for line in page_lines(page["html"]):
            if len(line) > 400:
                continue
            for number, pattern in enumerate(PEOPLE_PATTERNS):
                for match in pattern.finditer(line):
                    groups = match.groups()
                    if number == 0 or number == 2:
                        name, role = groups[0], groups[1]
                    elif number == 1:
                        role, name = groups[0], groups[1]
                    else:
                        name, role = groups[0], "Founder or owner (as worded)"
                    name = re.sub(r"\s+", " ", name).strip(" .,-")
                    if not good_name(name) or (name.lower(), role.lower()) in seen:
                        continue
                    seen.add((name.lower(), role.lower()))
                    people.append({"name": name, "role": role.strip(), "page": page["url"], "quote": _quote(line, match.start(), match.end()),
                                   "weight": weight})
    people.sort(key=lambda p: -p["weight"])
    return [{k: v for k, v in p.items() if k != "weight"} for p in people[:15]]


def country_of(text):
    low = f" {text.lower()} "
    for country, words in COUNTRIES.items():
        for word in words:
            if re.search(r"(?<![a-z])" + re.escape(word) + r"(?![a-z])", low):
                return country
    return ""


def find_locations(pages):
    out, seen = [], set()
    for page in pages:
        for line in page_lines(page["html"]):
            if not 12 <= len(line) <= 200:
                continue
            low = line.lower()
            has_place = any(p in low for p in GH_PLACES)
            gps = GPS_CODE.search(line)
            street = STREET.search(line)
            country = country_of(line)
            if not (gps or (street and (has_place or country)) or (has_place and re.search(r"\d", line) and len(line) < 120 and page.get("kind") in ("contact", "locations", "about", "legal", "image"))):
                continue
            key = re.sub(r"\W+", "", low)[:60]
            if key in seen:
                continue
            seen.add(key)
            out.append({"text": line, "country": country or ("Ghana" if has_place or gps else ""), "page": page["url"],
                        "gps": gps.group(0) if gps else ""})
    for page in pages:
        for item in json_ld(page["html"]):
            address = item.get("address")
            if isinstance(address, dict):
                bits = [str(address.get(k, "")) for k in ("streetAddress", "addressLocality", "addressRegion", "postalCode", "addressCountry")]
                text = ", ".join(b for b in bits if b and b != "None")
                country = country_of(text)
                if text and re.sub(r"\W+", "", text.lower())[:60] not in seen:
                    seen.add(re.sub(r"\W+", "", text.lower())[:60])
                    out.append({"text": text, "country": country or ("Ghana" if any(p in text.lower() for p in GH_PLACES) else ""),
                                "page": page["url"], "gps": ""})
    maps = []
    for page in pages:
        for link in re.findall(r'href="(https?://(?:www\.)?(?:google\.[a-z.]+/maps|maps\.google\.[a-z.]+|goo\.gl/maps|maps\.app\.goo\.gl)[^"]*)"', page["html"] or ""):
            if link not in maps:
                maps.append(link)
    return out[:12], maps[:5]


def find_names(pages, company_name=""):
    legal, seen = [], set()
    trading = ""
    for page in pages:
        for line in page_lines(page["html"]):
            m = LEGAL_NAME.search(line)
            if m and len(m.group(1)) < 80:
                name = m.group(1).strip(" .,-")
                if name.lower() not in seen:
                    seen.add(name.lower())
                    legal.append({"name": name, "page": page["url"], "quote": line[:160]})
        for item in json_ld(page["html"]):
            if any(t in ("Organization", "LocalBusiness", "Store", "Corporation", "OnlineStore", "ProfessionalService", "Restaurant") for t in _types(item)):
                for key in ("legalName", "name"):
                    name = str(item.get(key, "")).strip()
                    if name and name.lower() not in seen:
                        seen.add(name.lower())
                        legal.append({"name": name, "page": page["url"], "quote": f"schema.org {key}: {name}"})
        if not trading:
            soup = BeautifulSoup(page["html"] or "", "lxml")
            tag = soup.find("meta", attrs={"property": "og:site_name"})
            trading = (tag["content"].strip() if tag and tag.get("content") else "") or (soup.title.get_text(strip=True).split("|")[0].split(" - ")[0] if soup.title else "")
    return trading.strip(" |-–")[:100] or company_name, legal[:6]


def find_registered_in(pages):
    out = []
    for page in pages:
        for line in page_lines(page["html"]):
            m = REGISTERED.search(line)
            if m and len(line) < 300:
                out.append({"where": m.group(1).strip(" ,"), "country": country_of(m.group(1)), "page": page["url"], "quote": line[:200]})
    return out[:5]


def phone_countries(text):
    found = Counter()
    for m in re.finditer(r"(?<![\w])\+\s?(\d{1,3})[\s\-.(]?\d", text):
        digits = m.group(1)
        for size in (3, 2, 1):
            if digits[:size] in DIAL:
                found[DIAL[digits[:size]]] += 1
                break
    if GH_PHONE.search(text):
        found["Ghana"] += len(GH_PHONE.findall(text))
    return found


def find_currencies(text):
    return {name: len(pattern.findall(text)) for name, pattern in CURRENCY.items() if pattern.search(text)}


def find_shipping(pages):
    out = []
    pattern = re.compile(r"[^.\n]{0,80}\b(?:deliver(?:y|ies|s)?|ship(?:s|ping)?|dispatch)\b[^.\n]{0,140}", re.IGNORECASE)
    for page in pages:
        if page.get("kind") not in ("shipping", "payment", "help", "legal", "about", "other", "contact", "pricing"):
            continue
        text = " ".join(page_lines(page["html"]))
        for m in pattern.finditer(text):
            sentence = m.group(0).strip()
            if re.search(r"ghana|accra|kumasi|nationwide|countrywide|worldwide|international|region|country|abroad|africa|within|across", sentence, re.I) and sentence not in [s["quote"] for s in out]:
                out.append({"quote": sentence[:220], "page": page["url"]})
        if len(out) >= 6:
            break
    return out[:6]


def business_model(text):
    low = text.lower()
    scored = []
    for model, words in MODEL_WORDS.items():
        hits = [w for w in words if w in low]
        if hits:
            scored.append((len(hits), model, hits[:4]))
    scored.sort(reverse=True)
    return [{"model": m, "signals": h} for _n, m, h in scored[:3]]


def assess_residency(profile, info=None):
    """Indicators for and against being resident in Ghana. Returns the verdict plus every signal with its source."""
    info = info or {}
    res, non, target = [], [], []

    def add(bucket, weight, text, page=""):
        bucket.append({"weight": weight, "signal": text, "page": page})

    domain = info.get("domain", "") or profile.get("domain", "")
    if domain.endswith(".gh"):
        add(res, 2, "Uses a .gh domain")
    phones = Counter(profile.get("phone_countries", {}))
    if phones.get("Ghana"):
        add(res, 3, f"Ghana phone number on the site ({phones['Ghana']})")
    foreign_phones = {c: n for c, n in phones.items() if c != "Ghana"}
    if foreign_phones and not phones.get("Ghana"):
        add(non, 2, "Only foreign phone numbers: " + ", ".join(foreign_phones))
    ghana_addr = [loc for loc in profile.get("locations", []) if loc["country"] == "Ghana"]
    foreign_addr = [loc for loc in profile.get("locations", []) if loc["country"] not in ("", "Ghana")]
    if ghana_addr:
        add(res, 3, "Ghana address: " + ghana_addr[0]["text"][:90], ghana_addr[0]["page"])
        if any(loc["gps"] for loc in ghana_addr):
            add(res, 1, "Ghana Post digital address given")
    if foreign_addr and not ghana_addr:
        add(non, 3, "Address is in " + foreign_addr[0]["country"] + ": " + foreign_addr[0]["text"][:80], foreign_addr[0]["page"])
    elif foreign_addr:
        add(non, 1, "Also lists an address in " + foreign_addr[0]["country"], foreign_addr[0]["page"])
    for numbers in profile.get("registration_numbers", []):
        if re.fullmatch(r"[CPGV]\d{10}|GHA-\d{9}-\d", numbers) or re.fullmatch(r"(?:BN|CS|CA|GL|CG)[-/ ]?\d{6,12}", numbers):
            add(res, 3, f"Ghana-style TIN or registration number: {numbers}")
            break
    for reg in profile.get("registered_in", []):
        if reg["country"] == "Ghana":
            add(res, 3, "States it is registered in Ghana", reg["page"])
        elif reg["country"]:
            add(non, 3, "States it is registered in " + reg["country"], reg["page"])
    for legal in profile.get("legal_names", []):
        if FOREIGN_FORMS.search(legal["name"]) and not GH_FORMS.search(legal["name"]):
            add(non, 2, "Foreign-style company name: " + legal["name"], legal["page"])
            break
    reg_country = (info.get("registrant_country") or "").upper()
    if reg_country in ("GH", "GHANA"):
        add(res, 2, "Domain registrant is in Ghana")
    elif reg_country and reg_country not in ("GH", "GHANA"):
        add(non, 1, f"Domain registrant country: {info.get('registrant_country')}")
    host = (info.get("hosting") or {}).get("country", "").upper()
    if host == "GH":
        add(res, 1, "Hosted in Ghana")
    cur = profile.get("currencies", {})
    if cur.get("GHS"):
        add(target, 2, "Prices or amounts in Ghana cedis")
        if cur["GHS"] >= max([n for k, n in cur.items() if k != "GHS"] or [0]):
            add(res, 1, "Cedi is the main currency shown")
    elif cur:
        add(non, 1, "Prices only in " + ", ".join(cur))
    mentions = profile.get("ghana_mentions", 0)
    if mentions >= 3:
        add(target, 1, f"Mentions Ghana {mentions} times")
    for line in profile.get("shipping", []):
        if re.search(r"ghana|accra|kumasi", line["quote"], re.I):
            add(target, 2, "Delivers to Ghana: " + line["quote"][:90], line["page"])
            break
    if profile.get("accepts_momo"):
        add(target, 2, "Accepts Ghana mobile money")
    if profile.get("ghana_language"):
        add(target, 1, "Written for a Ghanaian audience")
    registry = profile.get("registry") or {}
    if registry.get("best"):
        best = registry["best"]
        add(res, 4, f"Found in the Registrar General's register as {best['name']}" + (f" (No. {best['registration_number']})" if best.get("registration_number") else ""))
    ai = profile.get("ai") or {}
    ai_country = country_of(ai.get("country", "") or "")
    if ai_country == "Ghana":
        add(res, 2, "Cogni found the business based in Ghana")
    elif ai_country:
        add(non, 2, "Cogni found the business based in " + ai_country)

    r, n, t = sum(x["weight"] for x in res), sum(x["weight"] for x in non), sum(x["weight"] for x in target)
    if r >= 5 and r >= n + 2:
        verdict, confidence = "Resident in Ghana", "High" if r >= 8 else "Medium"
    elif n >= 4 and n > r:
        verdict = "Non-resident targeting Ghana" if t >= 2 else "Non-resident, no clear Ghana link"
        confidence = "High" if n >= 6 and r == 0 else "Medium"
    elif r >= 3 and r > n:
        verdict, confidence = "Likely resident in Ghana", "Low"
    elif n >= 2 and t >= 2:
        verdict, confidence = "Possibly non-resident targeting Ghana", "Low"
    else:
        verdict, confidence = "Unclear", "Low"
    return {"verdict": verdict, "confidence": confidence, "resident_signals": res, "non_resident_signals": non, "ghana_targeting": target,
            "scores": {"resident": r, "non_resident": n, "targeting": t},
            "note": "An indicator from public information. An officer decides residency."}


def build(pages, info=None, company_name="", payments=None):
    """Turn crawled pages (and the domain record) into the business profile."""
    info = info or {}
    site_pages = [p for p in pages if p.get("html")]
    merged = {}
    for page in site_pages:
        part = site_profile(page["html"], page["url"])
        merged = merge_profiles(merged, part) if merged else part
    text = " ".join(" ".join(page_lines(p["html"])) for p in site_pages)
    people = find_people(site_pages)
    locations, maps = find_locations(site_pages)
    trading, legal_names = find_names(site_pages, company_name)
    phones = phone_countries(text)
    lowered = text.lower()
    methods = {m.lower() for m in ((payments or {}).get("methods") or [])}
    profile = {
        "domain": info.get("domain", ""), "trading_name": trading, "legal_names": legal_names, "registered_in": find_registered_in(site_pages),
        "people": people, "locations": locations, "map_links": maps, "emails": merged.get("emails", []), "phones": merged.get("phones", []),
        "phone_countries": dict(phones), "socials": merged.get("socials", {}), "registration_numbers": merged.get("registration_numbers", []),
        "currencies": find_currencies(text), "shipping": find_shipping(site_pages), "business_model": business_model(text),
        "ghana_mentions": len(re.findall(r"\bghana\b", lowered)), "technology": merged.get("tech", []),
        "accepts_momo": any(w in lowered for w in ("mtn momo", "mobile money", "telecel cash", "vodafone cash", "airteltigo money")) or any("momo" in m or "mobile money" in m for m in methods),
        "ghana_language": any(w in lowered for w in ("chale", "akwaaba", "medaase", "yɛ", "ghana cedis", "accra")),
        "kinds": dict(Counter(p.get("kind", "other") for p in site_pages)), "pages_read": len(site_pages),
        "description": merged.get("description", ""), "title": merged.get("title", ""),
    }
    profile["residency"] = assess_residency(profile, info)
    return profile


def apply_registry(profile, registry, info=None):
    """Add the Registrar General search to the profile; a close name match is strong evidence of a Ghana registration."""
    if not registry:
        return profile
    profile["registry"] = registry
    best = registry.get("best")
    if best:
        if best.get("registration_number") and best["registration_number"] not in profile["registration_numbers"]:
            profile["registration_numbers"].append(best["registration_number"])
        if best["name"].lower() not in {n["name"].lower() for n in profile["legal_names"]}:
            profile["legal_names"].insert(0, {"name": best["name"], "page": registry.get("search_url", ""), "quote": "Registrar General's register"})
        have = {p["name"].lower() for p in profile["people"]}
        for director in best.get("directors") or []:
            name = str((director or {}).get("name", "")).strip()
            if name and name.lower() not in have:
                have.add(name.lower())
                profile["people"].append({"name": name, "role": str(director.get("role", "")) or "Listed in the register", "page": registry.get("search_url", ""),
                                          "quote": "Registrar General's register", "registry": True})
        if best.get("address") and not any(best["address"][:25].lower() in l["text"].lower() for l in profile["locations"]):
            profile["locations"].append({"text": best["address"], "country": "Ghana", "page": registry.get("search_url", ""), "gps": "", "registry": True})
    profile["residency"] = assess_residency(profile, info)
    return profile


def apply_ai(profile, ai, info=None):
    """Merge Cogni's research (checked claims win) into the profile and re-assess residency."""
    if not ai or not ai.get("used"):
        return profile
    data = ai.get("profile") or {}
    profile["ai"] = {"country": data.get("country", ""), "registered_address": data.get("registered_address", ""),
                     "legal_name": data.get("legal_name", ""), "operator": data.get("operator", ""), "business_name": data.get("business_name", ""),
                     "sector": data.get("sector", ""), "location": data.get("location", ""), "description": data.get("description", ""),
                     "business_model": data.get("business_model", ""), "trading_since": data.get("trading_since", ""),
                     "evidence": ai.get("evidence", []), "unconfirmed": ai.get("unconfirmed", []), "visited": len(ai.get("visited", [])),
                     "answer": ai.get("answer", ""), "note": data.get("note", "")}
    have = {p["name"].lower() for p in profile["people"]}
    for person in data.get("directors", []) or []:
        name = str(person.get("name", "")).strip()
        if name and name.lower() not in have and good_name(name):
            have.add(name.lower())
            profile["people"].append({"name": name, "role": str(person.get("role", ""))[:60] or "Named by Cogni", "page": "", "quote": "Found by Cogni's research", "ai": True})
    if data.get("operator") and data["operator"].lower() not in have and good_name(data["operator"]):
        profile["people"].append({"name": data["operator"], "role": "Operator or owner (Cogni)", "page": "", "quote": "Found by Cogni's research", "ai": True})
    for number in data.get("registration_numbers", []) or []:
        if number not in profile["registration_numbers"]:
            profile["registration_numbers"].append(number)
    for key in ("phones", "emails"):
        for value in data.get(key, []) or []:
            if value not in profile[key]:
                profile[key].append(value)
    for social in data.get("socials", []) or []:
        if social["platform"] and social["platform"] not in profile["socials"]:
            profile["socials"][social["platform"]] = social["url"]
    if data.get("registered_address") and not any(data["registered_address"][:30].lower() in l["text"].lower() for l in profile["locations"]):
        profile["locations"].append({"text": data["registered_address"], "country": country_of(data["registered_address"]) or country_of(data.get("country", "")),
                                     "page": "", "gps": "", "ai": True})
    profile["residency"] = assess_residency(profile, info)
    return profile


VISION_INSTRUCTION = (
    "This is a screenshot of a public page of a business website. Write down exactly what is shown, especially: the business and "
    "company names; the people named with their roles (owner, founder, director, manager); every address, town and country; phone "
    "numbers with their country codes; emails; company registration, TIN or tax numbers; the country the company is registered in; "
    "prices with their currency; the ways of paying that are named or shown by a logo (Visa, Mastercard, MTN MoMo, Telecel Cash, "
    "bank transfer, cash on delivery); and the places it delivers to. Do not guess anything that is not visible.")
IMAGE_KINDS = ("contact", "about", "team", "legal", "locations")


def _fetch_image(url, limit=4_000_000):
    import httpx
    from .fetcher import USER_AGENT, can_fetch
    try:
        if not can_fetch(url):
            return b""
        response = httpx.get(url, headers={"User-Agent": USER_AGENT}, timeout=15, follow_redirects=True)
        if response.status_code == 200 and response.headers.get("content-type", "").startswith("image/") and 3000 < len(response.content) <= limit:
            return response.content
    except Exception:
        pass
    return b""


def _trace_summary(network):
    from .network import summary
    return summary(network)


def run(website, company_name, pages, max_pages=120, use_browser=True, progress=None, should_stop=None, see=None,
        cogni_review=None, lookup=None, crawl_fn=None, payments=None, read_images=None, registry_fn=None, image_fetch=None,
        max_seconds=420, network_fn=None, person_fn=None, pages_out=None):
    """The whole profile for one site. Every dependency is passed in so the app (and the tests) choose them."""
    from . import crawl as crawler, domaininfo, vision
    emit = progress or (lambda message: None)
    stopped = should_stop or (lambda: False)
    lookup = lookup or (lambda url: domaininfo.lookup(url, wayback=True, use_browser=use_browser))
    crawl_fn = crawl_fn or crawler.crawl_site
    read_images = read_images or vision.read_page_images

    emit("Checking the domain's registration, hosting and certificate")
    info = lookup(website)
    if stopped():
        return None
    emit("Crawling the whole site (contact, about, team, legal, shipping, payment pages)")
    crawled, skipped = crawl_fn(website, max_pages=max_pages, use_browser=use_browser, progress=emit, should_stop=stopped, existing=pages,
                                max_seconds=max_seconds)
    profile = build(crawled, info, company_name, payments)
    if pages_out is not None:
        pages_out.extend(crawled)

    image_pages = []
    if see and not stopped():
        wanted = []
        for kind in IMAGE_KINDS:
            for page in crawled:
                if page.get("kind") == kind and page["url"] not in wanted:
                    wanted.append(page["url"])
                    break
        for url in ([crawled[0]["url"]] if crawled else []) + wanted[:3]:
            if stopped():
                break
            emit(f"Cogni is reading screenshots of {url}")
            text, _error = read_images(url, see, VISION_INSTRUCTION)
            if text:
                image_pages.append({"url": url + "#screenshot", "html": vision.as_page(text), "source": "company website", "kind": "image", "text": text})
        if image_pages:
            profile = build(crawled + image_pages, info, company_name, payments)
            profile["image_text"] = [{"page": p["url"], "text": p["text"][:1200]} for p in image_pages]

    if see and crawled and not stopped():  # words inside banner, flyer, price-list and team pictures
        from .crawl import image_urls
        fetch_image = image_fetch or _fetch_image
        picked = []
        for page in crawled[:40]:
            for url in image_urls(page["html"], page["url"], limit=3):
                if url not in picked:
                    picked.append(url)
        texts = []
        for url in picked[:8]:
            if stopped():
                break
            data = fetch_image(url)
            if not data:
                continue
            emit(f"Cogni is reading a picture: {url[-60:]}")
            try:
                text = (see(data, VISION_INSTRUCTION) or "").strip()
            except Exception:
                continue
            if len(text) > 25:
                texts.append({"url": url + "#picture", "html": vision.as_page(text), "source": "company website", "kind": "image", "text": text})
        if texts:
            image_pages += texts
            profile = build(crawled + image_pages, info, company_name, payments)
            profile["image_text"] = [{"page": p["url"], "text": p["text"][:1200]} for p in image_pages]

    def registry_step():
        emit("Searching the Registrar General's register")
        tried, registry = [], None
        for candidate in [n["name"] for n in profile["legal_names"][:1]] + [company_name, profile.get("trading_name", "")]:
            if candidate and candidate.lower() not in tried:
                tried.append(candidate.lower())
                registry = registry_fn(candidate)
                if registry and registry.get("best") or len(tried) >= 2 or (registry and registry.get("needs_person")):
                    break
        return registry

    def network_step():
        emit("Tracing the owner, linked sites and public mentions")
        try:
            return network_fn(profile, crawled, company_name, info.get("domain", ""))
        except Exception as error:
            return {"error": "The wider trace failed: " + str(error)[:120]}

    # the register search and the wider trace do not depend on each other: run them side by side
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(max_workers=2) as pool:
        f_registry = pool.submit(registry_step) if registry_fn and not stopped() else None
        f_network = pool.submit(network_step) if network_fn and not stopped() else None
        registry = f_registry.result() if f_registry else None
        network = f_network.result() if f_network else None
    if f_registry:
        profile = apply_registry(profile, registry, info)
    if f_network:
        profile["network"] = network

    if cogni_review and not stopped():
        emit("Cogni deep dive on who owns it, where it is and how it is registered")
        known = (f"domain {info.get('domain')}; registrar {info.get('registrar') or 'unknown'}; registered {info.get('registered') or 'unknown'}; "
                 f"TillScout found: names {[n['name'] for n in profile['legal_names']][:3]}; people {[p['name'] + ' (' + p['role'] + ')' for p in profile['people']][:5]}; "
                 f"addresses {[l['text'][:80] for l in profile['locations']][:3]}; phones {profile['phones'][:3]}; emails {profile['emails'][:3]}; "
                 f"registration numbers {profile['registration_numbers'][:3]}; "
                 f"Registrar General search: {((profile.get('registry') or {}).get('best') or {}).get('name') or 'no close match found by TillScout (check it yourself)'}; "
                 f"residency indicator: {profile['residency']['verdict']}; "
                 f"wider trace: {_trace_summary(network)}")
        profile = apply_ai(profile, cogni_review(known), info)

    if person_fn and not stopped() and profile["people"]:
        reviews = []
        for person in profile["people"][:2]:
            if stopped():
                break
            emit(f"Cogni is researching {person['name']}'s business dealings")
            reviews.append(person_fn(person["name"], person.get("role", ""), company_name or profile.get("trading_name") or info.get("domain", ""),
                                     _trace_summary(network)))
        profile.setdefault("network", {})["person_reviews"] = [r for r in reviews if r]

    profile["domain_info"] = info
    profile["crawl"] = {"pages": [{"url": p["url"], "kind": p.get("kind", "other")} for p in crawled], "skipped": len(skipped)}
    return profile
