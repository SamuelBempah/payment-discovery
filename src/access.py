"""Is this entity's offering available to a buyer in Ghana? Reads the pages TillScout already crawled for jurisdiction-based
prohibition clauses (Adobe's "Your country doesn't support this purchase" is the model) and for signs that Ghana is served.
It never buys or submits anything. The most reliable test is a visit from a Ghana connection with the VPN off, which is how
the app runs on an officer's computer; the note says so."""
import re

from .profile import page_lines

GHANA = r"\bghana\b|\bgh\b|\bghs\b|ghanaian"
BLOCK_PATTERNS = [
    r"(?:your|this) (?:country|region|location|market)[^.]{0,50}(?:isn'?t|is not|doesn'?t|does not|not|cannot|can'?t)[^.]{0,30}(?:support|available|eligible|permitted|served|allowed)",
    r"not available (?:in|to|for)[^.]{0,20}(?:your|all|some|certain|these|selected) (?:country|countries|region|regions|location|locations|markets?)",
    r"(?:sites?|products?|services?|offers?)[^.]{0,60}(?:are |is )?not available in all (?:regions|countries)",
    r"(?:we|this (?:site|service|website|store|offer))[^.]{0,20}(?:do(?:es)? not|doesn'?t|cannot|can'?t|are unable to)[^.]{0,20}(?:ship|deliver|sell|serve|operate|accept orders)[^.]{0,50}(?:outside|to your|to this|internationally|overseas)",
    r"(?:only|solely|exclusively) (?:available|offered|intended|directed|valid)[^.]{0,70}(?:residents|customers|users|located|within|in) [^.]{0,40}",
    r"not intended for (?:use|users|residents|customers)[^.]{0,50}",
    r"(?:geo-?(?:block|restrict)|region(?:al)? (?:lock|restriction)|sanctioned countries)",
    r"(?:unavailable|not supported|not offered|prohibited|restricted) (?:in|for|to) (?:users|customers|residents)? ?(?:in |of )?your",
]
GHANA_NEGATIVE = [rf"(?:{GHANA})[^.]{{0,90}}(?:not (?:available|supported|eligible|served)|restricted|prohibited|excluded|unavailable|cannot)",
                  rf"(?:not (?:available|supported|eligible|offered)|restricted|prohibited|excluded|unavailable)[^.]{{0,90}}(?:{GHANA})"]
POSITIVE_LINE = [("Ships or serves Ghana", rf"(?:ship|deliver|serv|available|operat)[a-z]*[^.]{{0,40}}(?:to|in|across)[^.]{{0,20}}(?:{GHANA})"),
                 ("Prices in Ghana cedis", r"GH\s?[₵¢C]\s?\d|GHS\s?\d|₵\s?\d|\d\s?(?:GHS|cedis)\b"),
                 ("Mobile money accepted", r"mtn momo|mobile money|telecel cash|vodafone cash|airteltigo money"),
                 ("Ghana contact or office", rf"(?:{GHANA})[^.]{{0,40}}(?:office|branch|team|support|hotline|phone|address|reseller|partner|distributor)")]
LOCALE_HINT = re.compile(r"hreflang=[\"']en-gh[\"']|/en-gh/|/gh/(?:en/)?|\.com\.gh\b|[?&](?:country|region|locale)=gh\b", re.IGNORECASE)
OPTION_GHANA = re.compile(r"<option[^>]*>\s*Ghana\s*</option>|\"(?:name|label|country)\"\s*:\s*\"Ghana\"", re.IGNORECASE)
LEGAL_KINDS = ("legal", "payment", "shipping", "help", "pricing", "shop")


def _snippet(line):
    line = " ".join(line.split())
    return line[:260]


def check(pages, website, probe=None):
    """Returns {status, summary, quotes, positive, probe, note}. `probe(url)` -> {"status": int, "text": str} (replaceable)."""
    quotes, positive, seen = [], [], set()
    for page in pages:
        html = page.get("html") or ""
        kind = page.get("kind", "other")
        try:
            lines = page_lines(html)
        except Exception:
            lines = []
        for line in lines:
            if len(line) < 20 or len(line) > 600:
                continue
            for pattern in GHANA_NEGATIVE:
                if re.search(pattern, line, re.IGNORECASE):
                    key = ("ghana", _snippet(line))
                    if key not in seen:
                        seen.add(key)
                        quotes.append({"text": _snippet(line), "page": page["url"], "kind": "Ghana named", "page_kind": kind})
                    break
            else:
                if kind in LEGAL_KINDS or kind == "home":
                    for pattern in BLOCK_PATTERNS:
                        if re.search(pattern, line, re.IGNORECASE):
                            key = ("generic", _snippet(line))
                            if key not in seen:
                                seen.add(key)
                                quotes.append({"text": _snippet(line), "page": page["url"], "kind": "Regional restriction", "page_kind": kind})
                            break
            for label, pattern in POSITIVE_LINE:
                if re.search(pattern, line, re.IGNORECASE) and (label, page["url"]) not in seen:
                    seen.add((label, page["url"]))
                    positive.append({"signal": label, "text": _snippet(line), "page": page["url"]})
        if LOCALE_HINT.search(html) and ("Ghana locale", page["url"]) not in seen and not any(p["signal"] == "A Ghana version of the site" for p in positive):
            seen.add(("Ghana locale", page["url"]))
            positive.append({"signal": "A Ghana version of the site", "text": "The page links to a Ghana language or country version.", "page": page["url"]})
        if OPTION_GHANA.search(html) and not any(p["signal"] == "Ghana in a country list" for p in positive):
            positive.append({"signal": "Ghana in a country list", "text": "Ghana is one of the countries the page lets you choose.", "page": page["url"]})

    probe_result = {}
    if probe is not None:
        try:
            probe_result = probe(website) or {}
        except Exception as error:
            probe_result = {"error": str(error)[:100]}
    refused = probe_result.get("status") in (401, 403, 451) and bool(re.search(r"country|region|location|not available|blocked|restricted", probe_result.get("text", ""), re.IGNORECASE))

    ghana_block = [q for q in quotes if q["kind"] == "Ghana named"]
    strong_positive = [p for p in positive if p["signal"] in ("Ships or serves Ghana", "Prices in Ghana cedis", "Ghana in a country list", "A Ghana version of the site", "Mobile money accepted")]
    if ghana_block or (refused and probe_result.get("status") == 451):
        status, summary = "Restricted for Ghana", "The entity's own pages name Ghana as unavailable or restricted."
    elif quotes and not strong_positive:
        status, summary = "Possibly restricted", "A regional restriction notice was found but Ghana is not named. Confirm with a test visit from Ghana."
    elif refused:
        status, summary = "Possibly restricted", "The server refused the visit and mentioned a country or region. Confirm with a test visit from Ghana."
    elif strong_positive:
        status, summary = "Available to Ghana", "The site shows signs that Ghana buyers are served."
        if quotes:
            summary += " A regional notice was also found: read it."
    else:
        status, summary = "Not determined", "No restriction was found and no sign that Ghana is served. A test visit from Ghana is needed."
    note = ("Pages were read from this computer's own connection. For an access test that counts, run TillScout in Ghana with the VPN off, "
            "then try the product page or checkout up to the country gate. TillScout never buys or submits anything.")
    return {"status": status, "summary": summary, "quotes": quotes[:8], "positive": positive[:10], "probe": probe_result, "note": note}


def http_probe(url):
    import httpx
    from .fetcher import USER_AGENT
    reply = httpx.get(url, timeout=20, headers={"User-Agent": USER_AGENT}, follow_redirects=True)
    return {"status": reply.status_code, "text": reply.text[:2000], "final_url": str(reply.url)}
