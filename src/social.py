"""Extra reading for social accounts (TikTok first): how an account takes orders and payment, link-in-bio pages opened and read,
Ghana phone numbers grouped by network, and wider search phrases. Rule-based; the only network use is fetching public link pages."""
import re
from urllib.parse import urljoin, urlparse

from bs4 import BeautifulSoup

from . import signals
from .extract import load_keywords

HUBS = ("linktr.ee", "beacons.ai", "bio.link", "linkin.bio", "lnk.bio", "campsite.bio", "solo.to", "taplink.cc", "carrd.co", "stan.store",
        "tap.bio", "msha.ke", "allmylinks.com", "direct.me", "linkpop.com", "snipfeed.co", "flow.page", "linkfly.to", "withkoji.com", "bento.me",
        "heylink.me", "lit.link", "bio.site", "ig.me", "wa.me", "wa.link")
SOCIAL_HOSTS = ("instagram.com", "facebook.com", "fb.com", "tiktok.com", "twitter.com", "x.com", "youtube.com", "linkedin.com", "snapchat.com", "t.me",
                "telegram.me", "pinterest.com", "threads.net")
ORDER_CUES = (
    ("Orders by direct message", r"\bdm\b|direct message|inbox (?:us|me)|send a message"),
    ("Orders on WhatsApp", r"whatsapp|wa\.me|\bwa\b.{0,12}\d{6}|chat us"),
    ("Orders by phone call", r"call (?:us |me )?(?:to|for|on)|call/?whatsapp|\bcall\b.{0,20}\d{6}|phone orders?"),
    ("Orders through a link or shop page", r"link in bio|order (?:here|online|via link)|shop (?:now|online)|tiktok shop|catalog"),
    ("Delivery offered", r"deliver(?:y|ies|ed)|we deliver|nationwide|dispatch|courier|waybill|bolt|yango|ghana post"),
    ("Pay on delivery", r"pay on delivery|cash on delivery|\bpod\b|\bcod\b|pay when (?:you )?(?:receive|get)"),
    ("Pay before delivery", r"pay(?:ment)? (?:before|first|upfront)|pay(?:ment)? then|deposit|part[- ]payment|50% (?:deposit|upfront)|pay to confirm"),
    ("Physical shop or pick-up", r"visit (?:us|our)|our (?:shop|store|showroom|office|branch)|pick[- ]?up|located (?:at|in|opposite|near)|opposite|beside|behind|walk[- ]?in"),
    ("Booking or appointments", r"book(?:ing)?s?\b|appointments?|reserve"),
    ("Wholesale or bulk", r"wholesale|bulk|retail and wholesale|distributor"),
)
CITIES = ("accra", "kumasi", "tema", "takoradi", "tamale", "cape coast", "koforidua", "sunyani", "ho", "kasoa", "madina", "east legon", "spintex", "osu")
NICHES = ("fashion", "shoes", "wigs", "hair vendor", "skincare", "makeup", "perfume", "phones", "laptops", "electronics", "furniture", "foodstuff",
          "catering", "cakes", "pastries", "jewelry", "bags", "kids clothing", "fitness", "gym", "tailoring", "kente", "african print", "car rental",
          "real estate", "interior design", "photography", "event decor", "printing", "pharmacy", "solar", "building materials", "farm produce",
          "airbnb", "hotel", "travel agency", "tutorials", "online course", "crypto", "forex")


def is_hub(url):
    host = urlparse(url if "//" in url else "//" + url).netloc.lower().removeprefix("www.")
    return any(host == h or host.endswith("." + h) for h in HUBS)


def expand_queries(base, breadth="standard"):
    """Search phrases: the officer's own, plus (wider) every niche in the main cities."""
    queries = [q for q in base if q.strip()]
    if breadth == "wide":
        for niche in NICHES:
            for city in CITIES[:4]:
                queries.append(f"{city} {niche}")
    elif breadth == "deep":
        for niche in NICHES[:20]:
            queries.append(f"ghana {niche} order")
            queries.append(f"accra {niche} delivery")
    return list(dict.fromkeys(queries))


def read_hub(url, fetch):
    """Open a link-in-bio page and sort what it links to: websites, WhatsApp, payment pages, other socials, phones."""
    got = fetch(url)
    if not got or not got.get("ok"):
        return {"url": url, "error": (got or {}).get("error", "could not be opened"), "links": []}
    soup = BeautifulSoup(got["html"], "lxml")
    text = " ".join(soup.get_text(" ", strip=True).split())
    links, seen = [], set()
    for a in soup.find_all("a", href=True):
        href = urljoin(got["url"], a["href"].strip())
        if not href.startswith(("http://", "https://")) or href in seen or is_hub(href) and "wa.me" not in href and "wa.link" not in href:
            continue
        seen.add(href)
        host = urlparse(href).netloc.lower().removeprefix("www.")
        label = " ".join(a.get_text(" ", strip=True).split())[:80]
        if "wa.me" in host or "wa.link" in host or "whatsapp.com" in host:
            kind = "whatsapp"
        elif any(host == s or host.endswith("." + s) for s in SOCIAL_HOSTS):
            kind = "social"
        elif any(re.search(p, href, re.I) for p, _, _ in signals.PAYMENT_LINKS):
            kind = "payment"
        else:
            kind = "website"
        links.append({"kind": kind, "url": href[:300], "text": label})
    return {"url": url, "links": links[:40], "text": text[:1500], "websites": [l["url"] for l in links if l["kind"] == "website"][:5]}


def payment_cues(text, keywords=None):
    """How an account takes orders and money, from its bio, video captions and link page: methods named, ordering routes, a channel verdict."""
    text = " ".join(str(text or "").split())
    page = {"url": "(account text)", "source": "company website"}
    methods, ignored = signals.wording(page, text, keywords if keywords is not None else load_keywords())
    details = signals.published_details(page, text)
    cues, masked = [], signals.mask_digits(text)
    for label, pattern in ORDER_CUES:
        match = re.search(pattern, text, re.I)
        if match:
            cues.append({"what": label, "quote": masked[max(0, match.start() - 40):match.end() + 60]})
    kinds = {c["what"] for c in cues}
    online = bool(kinds & {"Orders by direct message", "Orders on WhatsApp", "Orders through a link or shop page", "Delivery offered", "Pay before delivery"})
    physical = bool(kinds & {"Physical shop or pick-up", "Pay on delivery"}) or any(m["category"] == "Cash and physical" for m in methods)
    electronic = any(m["category"] in signals_electronic() for m in methods + details)
    if electronic:
        online = True
    channel = "Both" if online and physical else "Online" if online else "Physical" if physical else "Undetermined"
    return {"methods": sorted({m["term"] for m in methods + details}), "cues": cues, "channel": channel,
            "momo_networks": sorted({n for n in re.findall(r"\b(MTN|Telecel|Vodafone|AirtelTigo|AT)\b", text, re.I)}, key=str.lower)}


def signals_electronic():
    from .score import ELECTRONIC
    return ELECTRONIC


def phones_by_network(phones):
    """['+233244123456'] -> {'MTN': ['******3456']} using the Ghana network prefixes."""
    found = {}
    for phone in phones or []:
        digits = re.sub(r"\D", "", phone)
        if digits.startswith("233"):
            digits = digits[3:]
        digits = digits.lstrip("0")
        if len(digits) != 9:
            continue
        network = signals.NETWORKS.get(digits[:2], "Other")
        found.setdefault(network, []).append("******" + digits[-3:])
    return found


def enrich_row(row, fetch=None, keywords=None):
    """Adds to one TikTok account: payment cues, link-in-bio page contents, phone networks. Mutates and returns row."""
    pieces = [row.get("name", ""), row.get("bio", "")] + [v.get("caption", "") for v in row.get("videos") or []]
    row["hub"] = None
    if fetch and row.get("link") and is_hub(row["link"]) and "wa.me" not in row["link"]:
        try:
            row["hub"] = read_hub(row["link"], fetch)
        except Exception as error:
            row["hub"] = {"url": row["link"], "error": str(error)[:100], "links": []}
        pieces.append(row["hub"].get("text", ""))
        for link in row["hub"].get("links", []):
            if link["kind"] == "whatsapp":
                number = re.search(r"(\d{9,15})", link["url"])
                if number and number.group(1) not in (row.get("whatsapp") or []):
                    row.setdefault("whatsapp", []).append(number.group(1))
    row["payment"] = payment_cues(" . ".join(pieces), keywords)
    hub_pay = [l for l in (row["hub"] or {}).get("links", []) if l["kind"] == "payment"]
    if hub_pay:
        row["payment"]["payment_links"] = hub_pay[:4]
    row["phone_networks"] = phones_by_network(row.get("phones"))
    return row


def best_website(row):
    """The website to look up for an account: the link in bio, or the first real website on its link-in-bio page."""
    link = row.get("link") or ""
    if link and not is_hub(link) and "tiktok.com" not in link:
        return link
    for site in (row.get("hub") or {}).get("websites", []):
        return site
    return ""
