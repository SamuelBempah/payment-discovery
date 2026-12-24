"""Facts a tax officer wants next to the payment picture: tax and registration numbers a site publishes, whether it trades towards Ghana,
identifiers that tie several sites to one operator, and a review priority with the reasons. All rule-based, read from pages already fetched."""
import hashlib
import re
from datetime import datetime, timezone

from bs4 import BeautifulSoup

TIN = re.compile(r"\b(?:TIN|Tax\s*(?:Identification|ID)\s*(?:No\.?|Number)?)\s*[:#-]?\s*([CPGQV]\d{10})\b", re.I)
TIN_BARE = re.compile(r"(?<![A-Z0-9])([CPGQV]00\d{8})(?![A-Z0-9])")
VAT_WORDS = re.compile(r"\b(?:VAT(?:\s*(?:reg(?:istration)?\.?\s*)?(?:no\.?|number|#))|VAT\s*(?:inclusive|exclusive|registered)|(?:incl|excl)\.?\s*VAT|E-?VAT|GRA\s*(?:invoice|receipt)|NHIL|GETFund|COVID-?19 levy)", re.I)
REG_NO = re.compile(r"\b(?:Reg(?:istration)?\.?\s*(?:No\.?|Number)|Company\s*(?:No\.?|Number)|Registrar[- ]General)\s*[:#-]?\s*((?:CS|BN|RG|GH)?[-\s]?[A-Z0-9]{5,14})", re.I)
GPS = re.compile(r"\b[A-Z]{2}-\d{3}-\d{4}\b")
IDENTIFIERS = {
    "Google Analytics": re.compile(r"\b(UA-\d{5,10}-\d{1,3}|G-[A-Z0-9]{8,12})\b"),
    "Google Tag Manager": re.compile(r"\b(GTM-[A-Z0-9]{5,8})\b"),
    "Meta pixel": re.compile(r"fbq\(\s*['\"]init['\"]\s*,\s*['\"](\d{10,20})['\"]"),
    "TikTok pixel": re.compile(r"ttq\.load\(\s*['\"]([A-Z0-9]{15,25})['\"]"),
    "Hotjar": re.compile(r"hjid\s*[:=]\s*(\d{5,9})"),
    "Paystack key": re.compile(r"\b(pk_(?:live|test)_[A-Za-z0-9]{20,})\b"),
    "Flutterwave key": re.compile(r"\b(FLWPUBK(?:_TEST)?-[A-Za-z0-9]{20,}-X)\b"),
    "Shopify store": re.compile(r"\b([a-z0-9-]+\.myshopify\.com)\b", re.I),
    "Telegram": re.compile(r"t\.me/([A-Za-z0-9_]{4,})"),
}
GH_PHONE = re.compile(r"(?<!\d)(?:\+?233[\s-]?|0)((?:2[0-9]|5[0-9])[\s-]?\d{3}[\s-]?\d{4})(?!\d)")
EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@([A-Za-z0-9.-]+\.[A-Za-z]{2,})")
GENERIC_MAIL = {"gmail.com", "yahoo.com", "outlook.com", "hotmail.com", "icloud.com", "example.com", "sentry.io", "wixpress.com"}


def _text(pages):
    parts = []
    for page in pages:
        try:
            parts.append(BeautifulSoup(page.get("html", ""), "lxml").get_text(" ", strip=True))
        except Exception:
            continue
    return " ".join(parts)


def tax_facts(pages):
    text = _text(pages)
    tins = sorted({m.upper() for m in TIN.findall(text)} | {m for m in TIN_BARE.findall(text)})
    regs = sorted({m.strip() for m in REG_NO.findall(text) if re.search(r"\d", m)})[:4]
    vat = sorted({m.group(0).strip() for m in VAT_WORDS.finditer(text)})[:6]
    return {"tin": tins[:3], "registration": regs, "vat": vat, "gps": sorted(set(GPS.findall(text)))[:3]}


def identifiers(pages):
    """Tracking, payment-key, store and contact identifiers found in the page code and text, as {kind: [values]}."""
    code = " ".join(page.get("html", "") for page in pages)
    found = {}
    for kind, pattern in IDENTIFIERS.items():
        values = sorted(set(pattern.findall(code)))[:5]
        if values:
            found[kind] = values
    text = _text(pages)
    phones = sorted({"+233" + re.sub(r"[\s-]", "", m) for m in GH_PHONE.findall(text)})[:6]
    mails = sorted({d.lower() for d in EMAIL.findall(text)} - GENERIC_MAIL)[:4]
    if phones:
        found["Ghana phone"] = phones
    if mails:
        found["Email domain"] = mails
    return found


def related(rows):
    """Groups of sites that share an identifier (same analytics account, same payment key, same phone...). rows: dicts with 'domain' and 'identifiers'.
    Email domains alone are too weak to link and are not used."""
    owners = {}
    for row in rows:
        for kind, values in (row.get("identifiers") or {}).items():
            if kind == "Email domain":
                continue
            for value in values:
                owners.setdefault((kind, value), set()).add(row["domain"])
    links = {}
    for (kind, value), domains in owners.items():
        if len(domains) > 1:
            links.setdefault(frozenset(domains), []).append({"kind": kind, "value": value})
    return [{"sites": sorted(group), "shared": shared} for group, shared in links.items()]


def trades_to_ghana(result):
    commerce = result.get("commerce") or {}
    signs = []
    if "GHS" in (commerce.get("currencies") or []) or any("GH" in c.upper() for c in commerce.get("currencies") or []):
        signs.append("prices in cedis")
    if any("ghana" in str(a).lower() for a in commerce.get("address") or []):
        signs.append("a Ghana address")
    if any(m["term"].lower() in ("mtn momo", "mtn mobile money", "vodafone cash", "telecel cash", "airteltigo money", "mobile money", "momo") for m in result.get("methods") or []):
        signs.append("takes mobile money")
    if (result.get("domain") or "").endswith(".gh") or ".com.gh" in (result.get("domain") or ""):
        signs.append("a .gh web address")
    if any(c.get("what", "").lower().find("deliver") >= 0 and "ghana" in c.get("quote", "").lower() for c in commerce.get("channels") or []):
        signs.append("delivers in Ghana")
    return signs


def review(result, tax, linked=(), registry=None):
    """A review priority with reasons. High: sells online to Ghana but shows no tax or registration number."""
    reasons, score = [], 0
    ghana = trades_to_ghana(result)
    online = result.get("channel") in ("Online", "Both")
    shows_tax = bool(tax["tin"] or tax["registration"] or tax["vat"])
    if ghana:
        reasons.append("trades towards Ghana: " + ", ".join(ghana))
        score += 1 if len(ghana) == 1 else 2
    if online:
        score += 1
        reasons.append("takes payment online")
    if ghana and online and not shows_tax:
        score += 2
        reasons.append("shows no tax number, VAT mention or registration number on the pages read")
    if registry and not registry.get("error") and not registry.get("needs_person"):
        best = registry.get("best")
        if best:
            reasons.append(f"name found in the Registrar General's register: {best['name']} ({best.get('type') or 'type not shown'})")
        elif ghana and online:
            score += 1
            reasons.append("no close name match in the Registrar General's register (the business may be registered under another name or abroad)")
    if tax["tin"]:
        reasons.append("publishes a TIN: " + ", ".join(tax["tin"]) + " (verify it with GRA)")
    if (result.get("channel_certainty") or {}).get("level", "").startswith("Confirmed"):
        score += 1
    if linked:
        score += 1
        reasons.append("shares identifiers with other sites in this list")
    level = "High" if score >= 5 else "Medium" if score >= 3 else "Low"
    return {"priority": level, "score": score, "reasons": reasons}


def snapshot(png, directory, domain, url):
    """Save a page picture as evidence with its time and SHA-256, so it can be shown later unchanged. Returns {} when there is no picture."""
    import os
    if not png or not directory:
        return {}
    os.makedirs(directory, exist_ok=True)
    stamp = datetime.now(timezone.utc)
    digest = hashlib.sha256(png).hexdigest()
    name = f"{re.sub(r'[^a-z0-9.-]', '_', domain.lower())}-{stamp:%Y%m%d-%H%M%S}.png"
    path = os.path.join(directory, name)
    with open(path, "wb") as handle:
        handle.write(png)
    return {"file": path, "sha256": digest, "taken": stamp.isoformat(timespec="seconds"), "url": url}
