"""Public facts about a website's domain: registrar, registration dates, DNS, hosting, certificate and what the
site itself publishes (contacts, social accounts, registration numbers). Uses public protocols only (RDAP, WHOIS,
DNS, TLS) and the public home page, honouring robots.txt. Every lookup is optional: a failure never stops the rest."""
import json
import re
import socket
import ssl
import time
from datetime import datetime, timezone
from urllib.parse import urlparse

import httpx
import tldextract
from bs4 import BeautifulSoup

from .discover import find_links
from .fetcher import USER_AGENT, can_fetch, get_page, looks_empty

TIMEOUT = 12
_bootstrap = {}

SOCIALS = {
    "Facebook": ("facebook.com", "fb.com"), "Instagram": ("instagram.com",), "TikTok": ("tiktok.com",),
    "X (Twitter)": ("twitter.com", "x.com"), "LinkedIn": ("linkedin.com",), "YouTube": ("youtube.com", "youtu.be"),
    "WhatsApp": ("wa.me", "whatsapp.com"), "Telegram": ("t.me",), "Snapchat": ("snapchat.com",),
}
TECH = {
    "WordPress": ("wp-content", "wp-includes", 'content="wordpress'), "WooCommerce": ("woocommerce",),
    "Shopify": ("cdn.shopify.com", "myshopify.com"), "Wix": ("wixstatic.com", "wix.com"),
    "Squarespace": ("squarespace.com",), "Magento": ("magento", "mage/"), "PrestaShop": ("prestashop",),
    "OpenCart": ("opencart",), "Joomla": ("joomla",), "Bitrix": ("bitrix",), "Weebly": ("weebly.com",),
    "Google Analytics": ("googletagmanager.com", "google-analytics.com"), "Facebook Pixel": ("fbevents.js", "connect.facebook.net"),
    "Cloudflare": ("cloudflare",),
}
GH_PHONE = re.compile(r"(?<!\d)(?:\+?233[\s-]?|0)(?:2[0-9]|5[0-9])[\s-]?\d{3}[\s-]?\d{4}(?!\d)")
EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
REG_LABEL = re.compile(
    r"\b(?:TIN|T\.I\.N\.?|Tax(?:payer)?\s*(?:ID|Identification|No\.?|Number)|Company\s*(?:Reg(?:istration)?\.?\s*)?(?:No\.?|Number|Nr)|"
    r"(?:Business|Company|Registration|Reg\.?|Registered)\s*(?:Reg(?:istration)?\.?\s*)?(?:No\.?|Number|Nr|ID|#)|"
    r"Registered\s*(?:in\s*Ghana\s*)?(?:under|as)?\s*(?:No\.?|Number)|RGD\s*(?:No\.?|Number)?|ORC\s*(?:No\.?|Number)?|VAT\s*(?:Reg(?:istration)?\.?\s*)?(?:No\.?|Number|ID)?|"
    r"Ghana\s*Card)\s*[:#.\-\u2013]*\s*([A-Z]{0,4}[-/ ]?[0-9][A-Z0-9/\-]{4,22})", re.IGNORECASE)
# shapes that are a registration or tax number on their own (Ghana TIN: C/P/G + 10 digits; Registrar General: BN/CS/CA/GL + digits)
REG_SHAPE = re.compile(r"(?<![A-Za-z0-9])((?:[CPGV]\d{10})|(?:(?:BN|CS|CA|GL|CG)[-/ ]?\d{6,12})|(?:GHA-\d{9}-\d))(?![A-Za-z0-9])")
JSON_LD_IDS = re.compile(r'"(?:taxID|vatID|leiCode|duns|identifier)"\s*:\s*"([^"]{5,30})"', re.IGNORECASE)
GH_PLACES = ("accra", "kumasi", "tema", "takoradi", "tamale", "cape coast", "sunyani", "ho,", "koforidua", "madina",
             "osu", "east legon", "spintex", "adenta", "dansoman", "kasoa", "labadi", "airport", "ghana")


def _get(url, **kwargs):
    from .fetcher import api_get
    return api_get(url, params=kwargs.get("params"), timeout=TIMEOUT, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})


def registered_domain(text):
    """The registrable part of an address (shop.example.com.gh -> example.com.gh), lower case. '' if there is none."""
    value = (text or "").strip()
    if not value:
        return ""
    if "://" not in value:
        value = "https://" + value
    host = urlparse(value).hostname or ""
    extracted = tldextract.extract(host)
    return (extracted.top_domain_under_public_suffix or "").lower()


def parse_date(text):
    if not text:
        return None
    value = str(text).strip()
    value = re.sub(r"\s*\(.*?\)$", "", value)
    for pattern in ("%Y-%m-%dT%H:%M:%S%z", "%Y-%m-%dT%H:%M:%SZ", "%Y-%m-%dT%H:%M:%S.%f%z", "%Y-%m-%dT%H:%M:%S",
                    "%Y-%m-%d %H:%M:%S", "%Y-%m-%d", "%d-%b-%Y", "%d-%b-%Y %H:%M:%S", "%d/%m/%Y", "%Y.%m.%d",
                    "%Y/%m/%d", "%b %d %H:%M:%S %Y %Z", "%b %d %Y", "%d %b %Y", "%Y-%m-%d %H:%M:%S %Z", "%Y%m%d"):
        try:
            moment = datetime.strptime(value, pattern)
            return moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)
        except ValueError:
            continue
    try:
        moment = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def _day(moment):
    return moment.strftime("%Y-%m-%d") if moment else ""


# ---------------------------------------------------------------- RDAP and WHOIS
def _rdap_base(tld):
    if "services" not in _bootstrap:
        try:
            _bootstrap["services"] = _get("https://data.iana.org/rdap/dns.json").json().get("services", [])
        except Exception:
            _bootstrap["services"] = []
    for tlds, urls in _bootstrap["services"]:
        if tld in tlds and urls:
            return urls[0] if urls[0].endswith("/") else urls[0] + "/"
    return ""


def _vcard_name(entity):
    try:
        for item in entity.get("vcardArray", [None, []])[1]:
            if item[0] in ("fn", "org") and item[3]:
                return item[3] if isinstance(item[3], str) else str(item[3][0])
    except Exception:
        pass
    return ""


def parse_rdap(data):
    """Pull the useful fields out of an RDAP domain record."""
    out = {"registrar": "", "registrar_iana_id": "", "registered": None, "updated": None, "expires": None,
           "status": [], "nameservers": [], "registrant": "", "registrant_country": "", "dnssec": ""}
    for event in data.get("events", []):
        action = str(event.get("eventAction", "")).lower()
        when = parse_date(event.get("eventDate"))
        if action == "registration":
            out["registered"] = when
        elif action in ("last changed", "last update of rdap database") and not out["updated"]:
            out["updated"] = when
        elif action == "expiration":
            out["expires"] = when
    out["status"] = [str(s) for s in data.get("status", [])][:6]
    out["nameservers"] = sorted({str(n.get("ldhName", "")).lower() for n in data.get("nameservers", []) if n.get("ldhName")})
    out["dnssec"] = "signed" if (data.get("secureDNS") or {}).get("delegationSigned") else ""
    for entity in data.get("entities", []):
        roles = [str(r).lower() for r in entity.get("roles", [])]
        if "registrar" in roles:
            out["registrar"] = _vcard_name(entity)
            for ident in entity.get("publicIds", []):
                if str(ident.get("type", "")).lower().startswith("iana"):
                    out["registrar_iana_id"] = str(ident.get("identifier", ""))
        if "registrant" in roles:
            name = _vcard_name(entity)
            if name and "redact" not in name.lower() and "privacy" not in name.lower():
                out["registrant"] = name
            try:
                for item in entity.get("vcardArray", [None, []])[1]:
                    if item[0] == "adr" and isinstance(item[3], list) and item[3][-1]:
                        out["registrant_country"] = str(item[3][-1])
            except Exception:
                pass
    return out


def rdap_lookup(domain):
    tld = domain.rsplit(".", 1)[-1]
    base = _rdap_base(tld)
    if not base:
        return None
    response = _get(base + "domain/" + domain)
    if response.status_code != 200:
        return None
    return parse_rdap(response.json())


def _whois_query(server, query):
    with socket.create_connection((server, 43), timeout=TIMEOUT) as sock:
        sock.settimeout(TIMEOUT)
        sock.sendall((query + "\r\n").encode("utf-8"))
        chunks = []
        while True:
            data = sock.recv(4096)
            if not data:
                break
            chunks.append(data)
            if sum(len(c) for c in chunks) > 200_000:
                break
    return b"".join(chunks).decode("utf-8", errors="replace")


WHOIS_KEYS = {
    "registrar": ("registrar", "sponsoring registrar"),
    "registered": ("creation date", "created", "registered on", "registration date", "domain registration date"),
    "updated": ("updated date", "last updated", "last modified", "changed"),
    "expires": ("registry expiry date", "expiry date", "expiration date", "expires", "registrar registration expiration date"),
    "registrant": ("registrant organization", "registrant name", "registrant", "org"),
    "registrant_country": ("registrant country",),
}


def parse_whois(text):
    out = {"registrar": "", "registrar_iana_id": "", "registered": None, "updated": None, "expires": None,
           "status": [], "nameservers": [], "registrant": "", "registrant_country": "", "dnssec": ""}
    for line in text.splitlines():
        if ":" not in line or line.startswith(("%", "#", ">>>")):
            continue
        key, _, value = line.partition(":")
        key, value = key.strip().lower(), value.strip()
        if not value:
            continue
        if key in ("name server", "nserver", "nameserver"):
            out["nameservers"].append(value.split()[0].lower().rstrip("."))
        elif key in ("domain status", "status"):
            out["status"].append(value.split()[0])
        elif key == "registrar iana id":
            out["registrar_iana_id"] = value
        else:
            for field, names in WHOIS_KEYS.items():
                if key in names and not out[field]:
                    out[field] = parse_date(value) if field in ("registered", "updated", "expires") else value
                    break
    out["nameservers"] = sorted(set(out["nameservers"]))
    out["status"] = out["status"][:6]
    if re.search(r"redacted|privacy|proxy", out["registrant"] or "", re.IGNORECASE):
        out["registrant"] = ""
    return out


def whois_lookup(domain):
    tld = domain.rsplit(".", 1)[-1]
    first = _whois_query("whois.iana.org", tld)
    server = ""
    for line in first.splitlines():
        if line.lower().startswith(("whois:", "refer:")):
            server = line.split(":", 1)[1].strip()
            break
    if not server:
        return None
    text = _whois_query(server, domain)
    if not text.strip():
        return None
    info = parse_whois(text)
    # a thin registry record points at the registrar's own server for the full record
    match = re.search(r"Registrar WHOIS Server:\s*(\S+)", text, re.IGNORECASE)
    if match and match.group(1).lower() != server.lower() and not (info["registrant"] and info["expires"]):
        try:
            fuller = parse_whois(_whois_query(match.group(1), domain))
            for key, value in fuller.items():
                if value and not info.get(key):
                    info[key] = value
        except Exception:
            pass
    return info


def registration(domain):
    """RDAP first (structured), WHOIS if the registry has no RDAP. Returns (record, source, error)."""
    errors = []
    try:
        record = rdap_lookup(domain)
        if record and (record["registered"] or record["registrar"]):
            return record, "RDAP", ""
    except Exception as error:
        errors.append(f"RDAP: {str(error)[:60]}")
    try:
        record = whois_lookup(domain)
        if record and (record["registered"] or record["registrar"] or record["nameservers"]):
            return record, "WHOIS", ""
    except Exception as error:
        errors.append(f"WHOIS: {str(error)[:60]}")
    return None, "", "; ".join(errors) or "No registration record was published for this domain."


# ---------------------------------------------------------------- DNS, hosting, certificate
def dns_records(domain):
    out = {"a": [], "aaaa": [], "mx": [], "ns": [], "spf": "", "has_dmarc": False}
    try:
        import dns.resolver
        resolver = dns.resolver.Resolver()
        resolver.lifetime = 6
        for kind, key in (("A", "a"), ("AAAA", "aaaa"), ("NS", "ns")):
            try:
                out[key] = sorted(str(r).rstrip(".").lower() for r in resolver.resolve(domain, kind))
            except Exception:
                pass
        try:
            out["mx"] = sorted(str(r.exchange).rstrip(".").lower() for r in resolver.resolve(domain, "MX"))
        except Exception:
            pass
        try:
            for r in resolver.resolve(domain, "TXT"):
                text = b"".join(r.strings).decode("utf-8", "replace")
                if text.lower().startswith("v=spf1"):
                    out["spf"] = text[:200]
        except Exception:
            pass
        try:
            resolver.resolve("_dmarc." + domain, "TXT")
            out["has_dmarc"] = True
        except Exception:
            pass
    except ImportError:
        try:
            out["a"] = sorted({info[4][0] for info in socket.getaddrinfo(domain, 443, socket.AF_INET)})
        except Exception:
            pass
    from . import fetcher
    if not (out["a"] or out["ns"] or out["mx"]) and fetcher.REMOTE["relay"]:  # DNS is blocked here: ask over HTTPS through the chosen computer
        from .remote import doh_records
        try:
            return doh_records(fetcher.REMOTE["relay"], domain)
        except Exception:
            pass
    return out


def hosting(ip):
    """Who runs the server (the network owner) and in which country, from the public IP registry."""
    try:
        data = _get(f"https://rdap.org/ip/{ip}").json()
        return {"network": str(data.get("name", "")), "country": str(data.get("country", "")),
                "owner": next((_vcard_name(e) for e in data.get("entities", []) if _vcard_name(e)), "")}
    except Exception:
        return {"network": "", "country": "", "owner": ""}


def certificate(domain):
    out = {"issuer": "", "valid_from": "", "valid_to": "", "trusted": None, "names": 0}
    for verify in (True, False):
        try:
            context = ssl.create_default_context()
            if not verify:
                context.check_hostname = False
                context.verify_mode = ssl.CERT_NONE
            with socket.create_connection((domain, 443), timeout=TIMEOUT) as sock:
                with context.wrap_socket(sock, server_hostname=domain) as tls:
                    cert = tls.getpeercert()
            if not cert:  # unverified connections return no parsed certificate
                out["trusted"] = False if not verify else out["trusted"]
                continue
            issuer = dict(x[0] for x in cert.get("issuer", ()))
            out.update(issuer=issuer.get("organizationName") or issuer.get("commonName", ""),
                       valid_from=_day(parse_date(cert.get("notBefore"))), valid_to=_day(parse_date(cert.get("notAfter"))),
                       trusted=verify, names=len(cert.get("subjectAltName", ())))
            return out
        except ssl.SSLError:
            out["trusted"] = False
        except Exception:
            break
    return out


def first_archived(domain):
    """Approximate year the site first appeared, from the Internet Archive's public index."""
    try:
        data = _get("https://archive.org/wayback/available", params={"url": domain, "timestamp": "19960101"}).json()
        stamp = ((data.get("archived_snapshots") or {}).get("closest") or {}).get("timestamp", "")
        return f"{stamp[:4]}-{stamp[4:6]}-{stamp[6:8]}" if len(stamp) >= 8 else ""
    except Exception:
        return ""


# ---------------------------------------------------------------- the site's own front page
def site_profile(html, base_url):
    """Contacts, social accounts, technology, registration numbers and places the site publishes about itself."""
    soup = BeautifulSoup(html or "", "lxml")
    text = " ".join(soup.get_text(" ", strip=True).split())
    socials, links = {}, []
    for tag in soup.find_all("a", href=True):
        href = tag["href"].strip()
        low = href.lower()
        if low.startswith("mailto:"):
            links.append(("email", href[7:].split("?")[0]))
        elif low.startswith("tel:"):
            links.append(("phone", re.sub(r"[^\d+]", "", href[4:])))
        for name, hosts in SOCIALS.items():
            host = urlparse(href).netloc.lower().removeprefix("www.")
            if host in hosts and name not in socials and len(urlparse(href).path.strip("/")) > 0:
                socials[name] = href
    emails = {v.lower() for k, v in links if k == "email"} | {m.lower() for m in EMAIL.findall(text)}
    emails = {e for e in emails if not e.endswith((".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg"))}
    phones = {re.sub(r"[\s-]", "", m) for m in GH_PHONE.findall(text)} | {v for k, v in links if k == "phone" and len(v) >= 9}
    lowered = (html or "").lower()
    tech = [name for name, marks in TECH.items() if any(m in lowered for m in marks)]
    generator = soup.find("meta", attrs={"name": re.compile("^generator$", re.I)})
    numbers = {m.strip(" .:-/") for m in REG_LABEL.findall(text)} | set(REG_SHAPE.findall(text)) | set(JSON_LD_IDS.findall(html or ""))
    numbers = sorted(n for n in numbers if sum(c.isdigit() for c in n) >= 4 and not re.fullmatch(r"(?:19|20)\d{2}", n))
    low_text = text.lower()
    places = [p.strip(" ,").title() for p in GH_PLACES if p in low_text and p != "ghana"]
    title = soup.title.get_text(strip=True) if soup.title else ""
    description = ""
    meta = soup.find("meta", attrs={"name": re.compile("^description$", re.I)})
    if meta and meta.get("content"):
        description = meta["content"].strip()
    footer = soup.find("footer")
    footer_text = " ".join(footer.get_text(" ", strip=True).split()) if footer else ""
    return {"readable": len(text) >= 200, "footer": footer_text[:400], "excerpt": text[:1200], "title": title[:140], "description": description[:240], "emails": sorted(emails)[:6], "phones": sorted(phones)[:6],
            "socials": socials, "tech": tech + ([generator["content"][:40]] if generator and generator.get("content") else []),
            "registration_numbers": numbers[:5], "places": sorted(set(places))[:6],
            "mentions_ghana": "ghana" in low_text or "+233" in low_text or "gh₵" in low_text or "ghs" in low_text}


def front_page(domain, use_browser=True):
    """Fetch the home page politely. Sites that draw themselves with JavaScript come back empty from a plain request,
    so those are opened in the real browser too. Returns (html, final_url, headers, error)."""
    from . import fetcher
    last = "Could not connect"
    for url in (f"https://{domain}/", f"https://www.{domain}/", f"http://{domain}/"):
        try:
            if not can_fetch(url):
                return "", url, {}, "robots.txt does not allow reading this site"
            if fetcher.remote_first():  # this network blocks sites: the chosen computer opens it
                got = get_page(url, use_browser=use_browser)
                if got.get("ok"):
                    return got["html"], got["url"], {}, ("challenge" if got.get("challenge") or looks_like_challenge(got["html"]) else "")
            response = httpx.get(url, headers={"User-Agent": USER_AGENT}, timeout=TIMEOUT, follow_redirects=True)
            if response.status_code == 200:
                html, final = response.text, str(response.url)
                if use_browser and looks_empty(html):
                    rendered = get_page(final, use_browser=True)
                    if rendered.get("ok") and not looks_empty(rendered["html"]):
                        html = rendered["html"]
                return html, final, dict(response.headers), ("challenge" if looks_like_challenge(html, response.headers) else "")
            if use_browser and response.status_code in (401, 403, 429, 503):
                rendered = get_page(str(response.url), use_browser=True)  # a real browser is often let in where a script is not
                if rendered.get("ok"):
                    return rendered["html"], rendered["url"], dict(response.headers), ("challenge" if looks_like_challenge(rendered["html"]) else "")
                if response.headers.get("x-vercel-mitigated") or looks_like_challenge(response.text, response.headers):
                    return "", str(response.url), dict(response.headers), "challenge"
            last = f"HTTP status {response.status_code}"
        except Exception as error:
            last = f"Could not connect ({str(error)[:60]})"
            fetcher.note_network_failure()
            if fetcher.REMOTE["relay"] and fetcher.REMOTE["mode"] in ("auto", "always"):
                got = get_page(url, use_browser=use_browser)
                if got.get("ok"):
                    return got["html"], got["url"], {}, ("challenge" if got.get("challenge") or looks_like_challenge(got["html"]) else "")
    return "", "", {}, last


CONTACT_WORDS = ("contact", "about", "reach", "support", "help", "team", "location", "find-us", "store", "privacy", "terms", "legal",
                 "imprint", "company", "registration", "policy", "policies", "who-we-are", "our-story")


def merge_profiles(base, extra):
    for key in ("emails", "phones", "registration_numbers", "places", "tech"):
        base[key] = sorted(set(base.get(key, [])) | set(extra.get(key, [])))[:8]
    for name, url in (extra.get("socials") or {}).items():
        base.setdefault("socials", {}).setdefault(name, url)
    base["mentions_ghana"] = base.get("mentions_ghana") or extra.get("mentions_ghana")
    for key in ("title", "description"):
        base[key] = base.get(key) or extra.get(key, "")
    return base


def extra_pages(html, base_url, use_browser=True, limit=6):
    """Contact, about and similar pages linked from the home page: where phones, emails and numbers usually are."""
    out = []
    for url, text in find_links(html, base_url).items():
        words = (text + " " + url).lower()
        if any(w in words for w in CONTACT_WORDS) and url not in out:
            out.append(url)
        if len(out) >= limit:
            break
    pages = []
    for url in out:
        got = get_page(url, use_browser=use_browser)
        if got.get("ok"):
            pages.append(got["html"])
    return pages


CHALLENGE_MARKERS = ("verifying your browser", "vercel security checkpoint", "just a moment", "checking your browser",
                     "attention required", "enable javascript and cookies", "are you a robot", "ddos protection by", "access denied")


def looks_like_challenge(html, headers=None):
    """A bot-check page instead of the real site. TillScout reports it; it never tries to get past one."""
    if (headers or {}).get("x-vercel-mitigated"):
        return True
    low = " ".join(BeautifulSoup(html or "", "lxml").get_text(" ", strip=True).split()).lower()
    return len(low) < 600 and any(m in low for m in CHALLENGE_MARKERS)


def flags_for(info):
    """Short plain-language things an officer may want to look at. Hints, not findings."""
    flags = []
    reg = info.get("registered") or ""
    if reg:
        try:
            age = (datetime.now(timezone.utc) - parse_date(reg)).days / 365.25
            if age < 1:
                flags.append("Domain registered less than a year ago")
        except Exception:
            pass
    expires = info.get("expires") or ""
    if expires and parse_date(expires):
        left = (parse_date(expires) - datetime.now(timezone.utc)).days
        if left < 0:
            flags.append("Domain registration has expired")
        elif left < 90:
            flags.append("Domain registration expires within 90 days")
    if info.get("registration_source") and not info.get("registrant"):
        flags.append("Registrant is hidden (privacy service)")
    host = info.get("hosting") or {}
    if host.get("country") and host["country"].upper() != "GH":
        flags.append("Hosted outside Ghana (" + host["country"] + ")")
    if info.get("certificate", {}).get("trusted") is False:
        flags.append("Security certificate is not trusted")
    if info.get("site_error"):
        flags.append("Website could not be read")
    site = info.get("site") or {}
    if info.get("challenge"):
        flags.append("The website shows a bot check, so its pages cannot be read automatically")
    elif site and not site.get("readable"):
        flags.append("Website text could not be read (it may need a browser or be mostly images)")
    elif site and not (site.get("emails") or site.get("phones")):
        flags.append("No contact email or phone found on the pages read")
    if site and site.get("readable") and not site.get("registration_numbers"):
        flags.append("No business registration or TIN number shown")
    if info.get("domain", "").endswith(".gh") is False and site.get("mentions_ghana"):
        flags.append("Ghana business on a non-.gh domain")
    return flags


def lookup(text, progress=None, wayback=True, use_browser=True, see=None):
    """Everything above for one address. Never raises; each part fills in what it can."""
    emit = progress or (lambda message: None)
    domain = registered_domain(text)
    info = {"input": str(text), "domain": domain, "error": ""}
    if not domain:
        info["error"] = "Not a website address"
        return info

    emit(f"{domain}: registration record")
    record, source, error = registration(domain)
    info["registration_source"] = source
    info["registration_error"] = error
    record = record or {}
    info["registrar"] = record.get("registrar", "")
    info["registrar_iana_id"] = record.get("registrar_iana_id", "")
    info["registered"] = _day(record.get("registered"))
    info["updated"] = _day(record.get("updated"))
    info["expires"] = _day(record.get("expires"))
    info["status"] = record.get("status", [])
    info["registrant"] = record.get("registrant", "")
    info["registrant_country"] = record.get("registrant_country", "")
    info["nameservers"] = record.get("nameservers", [])
    when = record.get("registered")
    info["age_years"] = round((datetime.now(timezone.utc) - when).days / 365.25, 1) if when else None

    emit(f"{domain}: DNS and hosting")
    dns_info = dns_records(domain)
    info["dns"] = dns_info
    info["hosting"] = hosting(dns_info["a"][0]) if dns_info["a"] else {"network": "", "country": "", "owner": ""}
    if not info["nameservers"]:
        info["nameservers"] = dns_info["ns"]
    info["resolves"] = bool(dns_info["a"] or dns_info["aaaa"])

    emit(f"{domain}: security certificate")
    info["certificate"] = certificate(domain) if info["resolves"] else {}
    if wayback:
        emit(f"{domain}: first seen online")
        info["first_archived"] = first_archived(domain)
    else:
        info["first_archived"] = ""

    emit(f"{domain}: reading the home page")
    html, final_url, headers, site_error = front_page(domain, use_browser) if info["resolves"] else ("", "", {}, "The domain does not resolve")
    info["challenge"] = site_error == "challenge"
    info["site_error"] = "" if info["challenge"] else site_error
    info["final_url"] = final_url
    info["server"] = headers.get("server", "")[:60]
    info["powered_by"] = headers.get("x-powered-by", "")[:60]
    info["site"] = site_profile(html, final_url) if html else {}
    if html:
        emit(f"{domain}: contact and about pages")
        for page_html in extra_pages(html, final_url, use_browser):
            more = site_profile(page_html, final_url)
            keep_excerpt = info["site"].get("excerpt", "")
            merge_profiles(info["site"], more)
            if len(keep_excerpt) < 400:
                info["site"]["excerpt"] = (keep_excerpt + " " + more.get("excerpt", ""))[:1200]
            info["site"]["readable"] = info["site"].get("readable") or more.get("readable")
    if see and html and not info["challenge"]:
        site = info["site"]
        if not (site.get("readable") and site.get("emails") and site.get("phones") and site.get("registration_numbers")):
            emit(f"{domain}: Cogni is reading screenshots")
            from . import vision
            text, error = vision.read_page_images(final_url, see)
            if text:
                more = site_profile(vision.as_page(text), final_url)
                merge_profiles(site, more)
                site["image_text"] = text[:1500]
                site["readable"] = site.get("readable") or len(text) >= 200
                site["emails"] = sorted(set(site.get("emails", [])) | set(more.get("emails", [])))[:8]
            elif error:
                site["image_error"] = error
    info["flags"] = flags_for(info)
    return info
