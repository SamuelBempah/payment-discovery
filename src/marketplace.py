"""E-commerce crawling: find the sellers and shops on Ghanaian marketplaces (Jiji, Jumia, Tonaton and others set in config/marketplaces.yaml),
read each seller's public page, look the business name up in the Registrar General's register, and rank the sellers that look like trading
businesses but are not found there. The ranking is a guide to where an officer might look first. It is not a finding: the register shows
names only, and a seller can be registered under another name.

Public pages only. TillScout never logs in for you, never answers a check, never presses 'show contact', and stops a platform that refuses it (403, 429, 451)."""
import json
import os
import random
import re
import time
from datetime import datetime, timezone
from urllib.parse import quote_plus, urljoin, urlparse

import yaml
from bs4 import BeautifulSoup

from . import compliance
from .paths import resource_path
from .tiktok import GH_PHONE, _plus233, contacts_from

DEFAULT_QUERIES = ["wholesale", "bulk supplier", "distributor", "importer", "building materials", "electronics wholesale", "fashion wholesale",
                   "cosmetics wholesale", "food wholesale", "auto spare parts", "furniture", "phones and accessories"]
CITIES = ["Accra", "Kumasi", "Takoradi", "Tamale", "Tema", "Cape Coast"]
WHOLESALE = re.compile(r"\b(wholesale|wholesaler|bulk|moq|minimum order|per carton|cartons?|distributor|supplier|importer|import(?:ed)? directly|retail and wholesale|factory price|dealers?)\b", re.I)
BUSINESS_WORDS = re.compile(r"\b(ltd|limited|company|co\.|enterprise|enterprises|ventures?|stores?|shop|mart|trading|trade|international|group|services|solutions|supplies|supply|"
                            r"electronics|motors|auto|investments?|industries|logistics|global|resources|hub|palace|world|centre|center|boutique|fashion|foods?)\b", re.I)
MEMBER = re.compile(r"(?:member since|joined(?: on)?|on (?:jiji|tonaton|jumia) for|selling since|registered since|active since)[:\s]*([A-Za-z0-9 ,]{3,24})", re.I)
VERIFIED = re.compile(r"\b(verified seller|id verified|identity verified|verified business|verified account|top seller|official store|jumia mall|brand store)\b", re.I)
OFFICIAL = re.compile(r"\b(official store|jumia mall|brand store|authorised? (?:dealer|distributor|retailer))\b", re.I)
COUNT = re.compile(r"(\d[\d,]*)\s*(?:\+)?\s*(?:active\s+)?(?:ads?|adverts?|listings?|products?|items|followers? of)\b", re.I)
PRICE = re.compile(r"(?:GH\s?[₵C¢S]|₵|GHS|GHC|cedis?)\s?([\d][\d,]*(?:\.\d+)?)", re.I)
CHECK_PAGE = re.compile(r"just a moment|performing security verification|human verification|verify you are human|checking your browser|attention required|access denied|are you a robot|captcha|security check|"
                        r"unusual traffic|too many requests|press (?:and|&) hold", re.I)
GENERIC_SELLER = r"/(?:seller|sellers|shop|shops|store|stores|profile|user|member|vendor|merchant|sp-)[-/][^?#]+"
PACES = {"careful": (3.5, 6.5), "normal": (1.8, 3.6), "fast": (0.8, 1.8)}
EXTRA_SOCIAL = re.compile(r"(facebook|instagram|twitter|x\.com|tiktok|youtube|t\.me|wa\.me|whatsapp|linkedin|snapchat)", re.I)


def load_platforms():
    for path in (os.path.join(_data(), "marketplaces.yaml"), resource_path("config/marketplaces.yaml")):
        try:
            with open(path, encoding="utf-8") as handle:
                data = (yaml.safe_load(handle) or {}).get("platforms")
            if isinstance(data, dict) and data:
                return data
        except (OSError, yaml.YAMLError):
            continue
    return {}


def _data():
    from .paths import data_dir
    return data_dir()


def platform_list():
    return [{"id": key, "name": value.get("name", key), "host": value.get("host", ""), "categories": value.get("categories", [])} for key, value in load_platforms().items()]


def expand_queries(base, breadth="standard"):
    out = [q.strip() for q in base if q.strip()]
    if breadth in ("deep", "wide"):
        out += [f"{q} {city}" for q in out[:6] for city in CITIES[:3]]
    if breadth == "wide":
        out += [f"{q} {city}" for q in out[:12] for city in CITIES[3:]]
    return list(dict.fromkeys(out))


def seller_key(platform, url="", name=""):
    path = urlparse(url or "").path.strip("/").lower()
    if path:
        return f"{platform}:{path}"
    return f"{platform}:name:{re.sub(r'[^a-z0-9]+', '', (name or '').lower())}"


def clean_name(text):
    text = re.sub(r"\s+", " ", str(text or "")).strip(" -|:·")
    text = re.sub(r"\s*[|\-–]\s*(jiji|jumia|tonaton)[^|]*$", "", text, flags=re.I)
    text = re.sub(r"^(seller|sold by|shop|store|visit store|follow)\s*[:\-]?\s*", "", text, flags=re.I)
    return text[:80].strip()


def price_of(text):
    match = PRICE.search(text or "")
    return float(match.group(1).replace(",", "")) if match else None


def parse_results(html, base_url, listing_re):
    """The adverts shown on a search or category page: [{url, title, price, text}]."""
    soup = BeautifulSoup(html or "", "lxml")
    out, seen = [], set()
    pattern = re.compile(listing_re, re.I) if listing_re else None
    host = urlparse(base_url).netloc.lower().removeprefix("www.")
    for strict in ((True, False) if pattern else (False,)):
        if out:
            break
        out = _cards(soup, base_url, pattern if strict else None, host, seen)
    return out


def _cards(soup, base_url, pattern, host, seen):
    """Adverts on a page. With a pattern, links that match it. Without one (the pattern found nothing, or the layout changed), any link on the
    same site whose card shows a price: that is what an advert looks like on every marketplace."""
    out = []
    for anchor in soup.find_all("a", href=True):
        url = urljoin(base_url, anchor["href"]).split("#")[0]
        if url in seen or (pattern and not pattern.search(url)):
            continue
        if not pattern and (urlparse(url).netloc.lower().removeprefix("www.") != host or urlparse(url).path.strip("/") == ""):
            continue
        seen.add(url)
        holder = anchor
        for _ in range(4):  # the card's text is a few levels up from its link
            parent = holder.parent
            if parent is not None and len(parent.get_text(" ", strip=True)) < 400 and (pattern or len(parent.find_all("a", href=True)) <= 1):
                holder = parent
        card = " ".join(holder.get_text(" ", strip=True).split())
        image = anchor.find("img")
        title = " ".join(anchor.get_text(" ", strip=True).split()) or (image.get("alt", "") if image else "")
        if not pattern and price_of(card) is None:
            seen.discard(url)
            continue
        out.append({"url": url, "title": title[:140] or card[:100], "price": price_of(card), "text": card[:300]})
    return out


def seller_from_jsonld(html):
    """Seller names a product page states in its structured data."""
    found = []
    for block in re.findall(r"<script[^>]+application/ld\+json[^>]*>(.*?)</script>", html or "", re.I | re.S):
        try:
            data = json.loads(block.strip())
        except ValueError:
            continue
        stack = [data]
        while stack:
            item = stack.pop()
            if isinstance(item, dict):
                seller = item.get("seller") or item.get("brand")
                if isinstance(seller, dict) and seller.get("name"):
                    found.append({"name": str(seller["name"]), "url": str(seller.get("url") or "")})
                stack.extend(v for v in item.values() if isinstance(v, (dict, list)))
            elif isinstance(item, list):
                stack.extend(item)
    return found


def parse_listing_page(html, text, url, seller_re, host):
    """From one advert's page: who is selling it. {name, url} or {}."""
    soup = BeautifulSoup(html or "", "lxml")
    for pattern in [re.compile(x, re.I) for x in (seller_re, GENERIC_SELLER) if x]:
        for anchor in soup.find_all("a", href=True):
            target = urljoin(url, anchor["href"]).split("#")[0]
            name = clean_name(anchor.get_text(" ", strip=True))
            if pattern.search(target) and 2 < len(name) <= 80 and urlparse(target).netloc.lower().removeprefix("www.") == urlparse(url).netloc.lower().removeprefix("www."):
                return {"name": name, "url": target}
    for item in seller_from_jsonld(html):
        if item["name"] and not item["name"].lower().startswith(host.split(".")[0]):
            return {"name": clean_name(item["name"]), "url": urljoin(url, item["url"]) if item["url"] else ""}
    match = re.search(r"(?:sold by|seller|posted by|shop)\s*[:\-]?\s*\n?\s*([A-Z][^\n|]{2,60})", text or "", re.I)
    if match:
        return {"name": clean_name(match.group(1)), "url": ""}
    return {}


def parse_seller_page(html, text, url, host):
    """What a seller's public page says: name, how long, verified, how many adverts, contacts, website and social pages."""
    from . import socialpages
    soup = BeautifulSoup(html or "", "lxml")
    title = ""
    for tag in (soup.find("h1"), soup.find("meta", attrs={"property": "og:title"}), soup.title):
        if tag is not None:
            title = clean_name(tag.get("content", "") if tag.name == "meta" else tag.get_text(" ", strip=True))
            if title:
                break
    body = " ".join((text or soup.get_text(" ", strip=True) or "").split())
    contact = contacts_from(body)
    website, socials = "", {}
    for anchor in soup.find_all("a", href=True):
        target = urljoin(url, anchor["href"])
        if not target.lower().startswith("http") or host in urlparse(target).netloc.lower():
            continue
        item = socialpages.classify(target)
        if item:
            socials.setdefault(item["platform"], target)
        elif not website and not EXTRA_SOCIAL.search(target) and "mailto" not in target:
            website = target
    counts = [int(c.replace(",", "")) for c in COUNT.findall(body)]
    member = MEMBER.search(body)
    tax = compliance.tax_facts([{"html": html or "", "text": body}])
    return {"name": title, "member_since": (member.group(1).strip() if member else ""), "verified": sorted({v.lower() for v in VERIFIED.findall(body)}),
            "official": bool(OFFICIAL.search(body)), "listings_total": max(counts) if counts else None, "phones": contact["phones"], "emails": contact["emails"],
            "whatsapp": contact["whatsapp"], "website": website, "socials": socials, "tax": tax, "wholesale": sorted({w.lower() for w in WHOLESALE.findall(body)})[:5],
            "about": body[:400]}


GOODS = {"Electronics": r"phone|iphone|samsung|laptop|computer|tv\b|television|speaker|charger|camera|tablet|earbud|headphone|printer|router|generator|inverter|solar",
         "Fashion": r"shoe|sneaker|dress|shirt|trouser|jean|wig|bag|clothing|cloth|fabric|kente|ankara|suit|watch|jewel",
         "Building materials": r"cement|tile|iron rod|roofing|roof|paint|plywood|pipe|door|window|block|sand|gravel|bathroom|toilet|aluminium|wire|cable",
         "Food and agriculture": r"rice|oil|maize|tomato|fish|yam|cassava|plantain|chicken|egg|flour|sugar|beans|cocoa|fertili[sz]er|seed|feed|spice|drink|water",
         "Beauty and health": r"cream|perfume|hair|lotion|soap|makeup|cosmetic|skincare|supplement|drug|pharmacy|medical",
         "Vehicles and parts": r"tyre|tire|engine|spare part|toyota|honda|hyundai|car\b|motor|truck|brake|battery|bike|tricycle",
         "Home and furniture": r"sofa|bed|mattress|chair|table|wardrobe|furniture|fridge|freezer|cooker|blender|curtain|carpet",
         "Machinery and industrial": r"machine|equipment|industrial|welding|pump|mixer|crusher|boiler|packaging"}


def goods_of(samples, queries=()):
    """The kinds of goods a seller deals in, from the titles of its adverts and the searches that found it."""
    text = " ".join([s.get("title", "") for s in samples] + list(queries)).lower()
    hits = {kind: len(re.findall(pattern, text)) for kind, pattern in GOODS.items()}
    return [k for k, n in sorted(hits.items(), key=lambda kv: -kv[1]) if n][:3]


def indicative_value(samples, total):
    """Typical advert price x number of adverts, in cedis. A rough size indicator, not turnover or stock."""
    prices = sorted(s["price"] for s in samples if s.get("price"))
    if len(prices) < 2 or not total:
        return None
    return round(prices[len(prices) // 2] * total)


def years_since(text):
    match = re.search(r"(\d{4})", text or "")
    if match and 1990 < int(match.group(1)) <= datetime.now().year:
        return datetime.now().year - int(match.group(1))
    match = re.search(r"(\d+)\s*(year|yr)", text or "", re.I)
    return int(match.group(1)) if match else None


def assess(row):
    """Rule-based lead priority. Every reason is shown, so an officer can see why. A guide, never a finding."""
    points, reasons = 0, []
    reg = row.get("registry") or {}

    def add(n, why):
        nonlocal points
        points += n
        reasons.append(("+" if n > 0 else "") + f"{n}: {why}")
    if reg.get("checked"):
        if reg.get("found"):
            kind = reg.get("type", "")
            add(-2 if "Company" in kind else -1, f"name found in the register ({reg.get('name')}, {kind})")
        elif reg.get("error"):
            reasons.append("register not searched: " + reg["error"])
        else:
            add(3, "no business with this name in the Registrar General's register")
    if row.get("official"):
        add(-2, "the platform shows it as an official or brand store")
    elif row.get("verified"):
        add(-1, "the platform verified the seller (identity, not tax registration)")
    total = row.get("listings_total") or row.get("listings_seen") or 0
    if total >= 50:
        add(3, f"{total} adverts: trading at scale")
    elif total >= 20:
        add(2, f"{total} adverts: trading regularly")
    elif total >= 8:
        add(1, f"{total} adverts")
    value = row.get("indicative_value")
    if value and value >= 100_000:
        add(1, f"adverts add up to roughly GH₵ {value:,} (typical price x number of adverts: a size indicator only)")
    if row.get("also_seen"):
        add(1, "also found on " + ", ".join(sorted({a["source"] for a in row["also_seen"]})) + " under the same phone, WhatsApp or website")
    if row.get("wholesale"):
        add(1, "sells in bulk or to other businesses (" + ", ".join(row["wholesale"][:3]) + ")")
    age = years_since(row.get("member_since", ""))
    if age is not None and age >= 2:
        add(1, f"on the platform for about {age} years")
    if not row.get("website"):
        add(1, "no website of its own")
    tax = row.get("tax") or {}
    if not (tax.get("tin") or tax.get("registration") or tax.get("vat")):
        add(1, "no TIN, registration number or VAT mention on its page")
    else:
        add(-2, "publishes a TIN, registration number or VAT mention")
    if row.get("phones") or row.get("whatsapp"):
        add(1, "gives a phone or WhatsApp number to trade by")
    if row.get("name") and not BUSINESS_WORDS.search(row["name"]) and len(row["name"].split()) <= 3:
        add(1, "trades under what looks like a personal name")
    priority = "High" if points >= 7 else "Medium" if points >= 4 else "Low"
    return {"priority": priority, "score": points, "reasons": reasons,
            "note": "A guide to where to look first. The register lists names only, and a seller may be registered under another name."}


def _phones_in(values):
    out = set()
    for value in values or []:
        for match in GH_PHONE.findall(str(value)):
            out.add(_plus233(match))
        if str(value).startswith("+233"):
            out.add(str(value))
    return out


def cross_source(row, known):
    """Where else the same phone, WhatsApp number or website appears in TillScout's other lists (TikTok accounts, website lists, Crawler lists).
    known: [{"source", "label", "phones", "sites"}]."""
    mine_phones = _phones_in(row.get("phones", []) + row.get("whatsapp", []))
    mine_site = urlparse(row.get("website") or "").netloc.lower().removeprefix("www.")
    found = []
    for other in known:
        shared = sorted(mine_phones & _phones_in(other.get("phones", [])))
        if mine_site and mine_site in {s.lower().removeprefix("www.") for s in other.get("sites", [])}:
            shared.append(mine_site)
        if shared:
            found.append({"source": other["source"], "what": other["label"], "shared": shared[:3]})
    return found[:6]


def link_sellers(rows):
    """Sellers that share a phone, WhatsApp number, website or name across (or within) platforms."""
    owners = {}
    for index, row in enumerate(rows):
        keys = [("phone", p) for p in row.get("phones", [])] + [("WhatsApp", w) for w in row.get("whatsapp", [])]
        if row.get("website"):
            keys.append(("website", urlparse(row["website"]).netloc.lower().removeprefix("www.")))
        norm = re.sub(r"[^a-z0-9]+", "", (row.get("name") or "").lower())
        if len(norm) >= 6:
            keys.append(("name", norm))
        for kind, value in keys:
            owners.setdefault((kind, value), set()).add(index)
    groups = {}
    for (kind, value), members in owners.items():
        if len(members) > 1:
            groups.setdefault(frozenset(members), []).append({"kind": kind, "value": value})
    return [{"sellers": [f"{rows[i]['platform']}: {rows[i]['name']}" for i in sorted(g)], "shared": shared} for g, shared in groups.items()]


class MarketBrowser:
    """A hidden browser of its own. It opens a window only when a platform shows a check or a login, and then waits for a person."""

    def __init__(self, data_dir, say, stopped, confirmed=None, minutes=8, show=False, beep=True):
        from .socialpages import BrowserReader
        self.core = BrowserReader(data_dir, say, stopped, confirmed, minutes, show, beep)
        self.core.dir = data_dir
        self.say, self.stopped, self.confirmed = say, stopped, confirmed
        self.minutes = minutes

    def close(self):
        self.core.close()

    def get(self, url, scrolls=2, pace="normal"):
        """{"ok","status","html","text","check"}. Never logs in and never answers a check: a person does that in the window."""
        core = self.core
        try:
            if core.page is None:
                core._open(core.show)
            response = core.page.goto(url, wait_until="domcontentloaded", timeout=45000)
            status = response.status if response else 0
            core.page.wait_for_timeout(2200)
            text = core.page.inner_text("body", timeout=5000)
            if status in (401, 403, 405, 429, 451) or CHECK_PAGE.search(text[:1500]):
                if status in (401, 451) or (status in (403, 405) and not CHECK_PAGE.search(text[:1500]) and len(text) > 200):
                    return {"ok": False, "status": status, "html": "", "text": "", "check": "refused"}
                if not core.visible:
                    core._open(True)
                    core.page.goto(url, wait_until="domcontentloaded", timeout=45000)
                    core.page.wait_for_timeout(2200)
                if not self._wait(url):
                    return {"ok": False, "status": status, "html": "", "text": "", "check": "not cleared"}
            if status >= 400:
                return {"ok": False, "status": status, "html": "", "text": "", "check": ""}
            for _ in range(scrolls):
                core.page.mouse.wheel(0, random.randint(900, 1500))
                core.page.wait_for_timeout(int(PACES.get(pace, PACES["normal"])[0] * 450))
            return {"ok": True, "status": status, "html": core.page.content(), "text": core.page.inner_text("body", timeout=5000), "check": ""}
        except Exception as error:
            return {"ok": False, "status": 0, "html": "", "text": "", "check": "", "error": str(error)[:120]}

    def _wait(self, url):
        core = self.core
        if self.confirmed is not None:
            self.confirmed.clear()
        end = time.time() + self.minutes * 60
        core._alert(f"{urlparse(url).netloc} is showing a check. Complete it in the window that opened (TillScout never does this for you). "
                    f"It carries on by itself, or click 'I have logged in'. Waiting up to {self.minutes} minutes.")
        while time.time() < end and not self.stopped():
            try:
                text = core.page.inner_text("body", timeout=3000)
            except Exception:
                text = ""
            if (self.confirmed is not None and self.confirmed.is_set()) or (len(text) > 300 and not CHECK_PAGE.search(text[:1500])):
                self.say("Carrying on.", None, None, False)
                return True
            core.page.wait_for_timeout(2500)
        self.say("That was not cleared in time.", None, None, False)
        return False


class Checkpoint:
    def __init__(self, path, key):
        self.path, self.key = path, key
        self.state = {"key": key, "done": [], "sellers": {}, "rows": [], "notes": []}

    def load(self):
        try:
            with open(self.path, encoding="utf-8") as handle:
                saved = json.load(handle)
            if saved.get("key") == self.key:
                self.state = saved
                return True
        except Exception:
            pass
        return False

    def save(self):
        try:
            with open(self.path, "w", encoding="utf-8") as handle:
                json.dump(self.state, handle)
        except Exception:
            pass

    def clear(self):
        try:
            os.remove(self.path)
        except OSError:
            pass


def checkpoint_summary(path):
    try:
        with open(path, encoding="utf-8") as handle:
            saved = json.load(handle)
        return {"done": len(saved.get("done", [])), "sellers": len(saved.get("sellers", {})), "kept": len(saved.get("rows", []))}
    except Exception:
        return None


def collect(reader, platforms, queries, pages_per_search=2, listings_per_search=12, max_sellers=40, pace="normal", skip_keys=(), registry_fn=None,
            site_fn=None, progress=None, should_stop=None, checkpoint=None, config=None, resume=False, previous=None, known_elsewhere=None, debug_dir=None):
    """The whole pass. reader.get(url, scrolls, pace) returns {"ok","status","html","text","check"}. Returns a batch dict."""
    emit = progress or (lambda event: None)
    stopped = should_stop or (lambda: False)
    config = config or load_platforms()
    skip = set(skip_keys)
    notes, rows = [], []
    sellers = {}
    done = []
    blocked = set()
    if checkpoint and resume and checkpoint.load():
        sellers, rows, notes, done = checkpoint.state["sellers"], checkpoint.state["rows"], checkpoint.state["notes"], checkpoint.state["done"]
    outcome = {"kind": "market", "title": "E-commerce sellers", "created": datetime.now(timezone.utc).isoformat(), "queries": queries,
               "platforms": platforms, "rows": rows, "notes": notes, "count": 0, "stopped": False}

    def say(message, percent=None, row=None):
        emit({"message": message, "percent": percent, "row": row})

    def nap():
        low, high = PACES.get(pace, PACES["normal"])
        time.sleep(random.uniform(low, high) if pace != "test" else 0)

    def fetch(platform, url, scrolls=2):
        if platform in blocked:
            return None
        got = reader.get(url, scrolls, pace)
        if got.get("check") == "refused" or got.get("status") in (401, 451):
            blocked.add(platform)
            notes.append(f"{config[platform].get('name', platform)} refused the request (HTTP {got.get('status')}), so it was left alone. TillScout does not work around a refusal.")
            return None
        if got.get("check") == "not cleared":
            blocked.add(platform)
            notes.append(f"{config[platform].get('name', platform)} showed a check that was not completed, so it was skipped.")
            return None
        if not got.get("ok"):
            reason = got.get("error") or (f"HTTP {got.get('status')}" if got.get("status") else "no answer")
            tag = f"{platform}:error"
            if tag not in blocked:
                blocked.add(tag)
                notes.append(f"Could not open {config[platform].get('name', platform)} ({url}): {reason}")
                say(f"Could not open {config[platform].get('name', platform)}: {reason}")
            return None
        return got

    wanted = [p for p in platforms if p in config]
    plan = [(p, q) for p in wanted for q in queries]
    # 1. search pages -> adverts
    for number, (platform, query) in enumerate(plan, start=1):
        if stopped():
            break
        label = f"{platform}|{query}"
        if label in done or platform in blocked:
            continue
        spec = config[platform]
        say(f"{spec.get('name', platform)}: searching '{query}'", int(30 * (number - 1) / max(len(plan), 1)))
        adverts = []
        for page in range(1, pages_per_search + 1):
            if stopped():
                break
            url = spec["search"].format(q=quote_plus(query), page=page)
            got = fetch(platform, url)
            if not got:
                break
            found = parse_results(got["html"], url, spec.get("listing"))
            if not found and page == 1:
                links = re.findall(r'href="([^"]+)"', got["html"])
                if debug_dir:
                    try:
                        os.makedirs(debug_dir, exist_ok=True)
                        with open(os.path.join(debug_dir, f"{platform}-search.json"), "w", encoding="utf-8") as dump:
                            json.dump({"url": url, "status": got.get("status"), "text": got["text"][:3000], "links": links[:80]}, dump, indent=1)
                        notes.append(f"What {spec.get('name', platform)} showed was saved to {os.path.join(debug_dir, platform + '-search.json')} so the link patterns can be fixed.")
                    except OSError:
                        pass
                notes.append(f"{spec.get('name', platform)}: the search page for '{query}' opened ({len(got['text'])} characters, {len(links)} links) but no adverts were recognised in it. "
                             f"Page starts: {' '.join(got['text'].split())[:140]!r}. Some links: {', '.join(links[:4])}" + (f". {got['long']} links were too long for the remote computer to report." if got.get("long") else ""))
            adverts += [a for a in found if a["url"] not in {x["url"] for x in adverts}]
            if got.get("long_links") and len(found) < listings_per_search:  # long addresses the remote agent cannot report: open them by clicking
                adverts += [{"url": f"click:{url}#{e['n']}", "title": e["label"][:140], "price": price_of(e["label"]), "text": e["label"]} for e in got["long_links"]
                            if re.search(r"\d", e["label"]) or len(e["label"]) > 12][:listings_per_search]
            nap()
            if not found:
                break
        # 2. advert pages -> sellers
        for advert in adverts[:listings_per_search]:
            if stopped():
                break
            known = next((k for k, v in sellers.items() if advert["url"] in [s["url"] for s in v["samples"]]), None)
            if known:
                continue
            if advert["url"].startswith("click:") and hasattr(reader, "open_element"):
                search_url, number = advert["url"][6:].rsplit("#", 1)
                got = reader.open_element(search_url, int(number))
                if not got.get("ok"):
                    notes.append(got.get("error", "An advert could not be opened."))
                    continue
                advert = dict(advert, url=got.get("url") or advert["url"])
            else:
                got = fetch(platform, advert["url"], 0)
            if not got:
                continue
            who = parse_listing_page(got["html"], got["text"], advert["url"], spec.get("seller"), spec.get("host", ""))
            nap()
            if not who.get("name"):
                continue
            key = seller_key(platform, who.get("url"), who["name"])
            entry = sellers.setdefault(key, {"platform": platform, "name": who["name"], "url": who.get("url", ""), "samples": [], "queries": []})
            entry["samples"] = (entry["samples"] + [{"title": advert["title"], "price": advert["price"], "url": advert["url"]}])[:6]
            if query not in entry["queries"]:
                entry["queries"].append(query)
        done.append(label)
        if checkpoint:
            checkpoint.state.update(done=done, sellers=sellers, rows=rows, notes=notes)
            checkpoint.save()

    # 3. sellers -> profile, register, website
    fresh = [k for k, v in sellers.items() if k not in skip and k not in {r["key"] for r in rows}]
    fresh.sort(key=lambda k: -len(sellers[k]["samples"]))
    skipped = len([k for k in sellers if k in skip])
    say(f"Found {len(sellers)} sellers; reading {min(len(fresh), max_sellers)}" + (f" ({skipped} already in earlier runs are skipped)" if skipped else ""), 30)
    for number, key in enumerate(fresh[:max_sellers], start=1):
        if stopped():
            break
        entry = sellers[key]
        spec = config[entry["platform"]]
        say(f"Reading {entry['name']} ({spec.get('name', entry['platform'])})", 30 + int(60 * number / max(min(len(fresh), max_sellers), 1)))
        page = {}
        if entry["url"]:
            got = fetch(entry["platform"], entry["url"], 3)
            if got:
                page = parse_seller_page(got["html"], got["text"], entry["url"], spec.get("host", ""))
                nap()
        names = [entry["name"]]
        if page.get("name") and page["name"].lower() != entry["name"].lower():
            names.append(page["name"])
        row = {"key": key, "platform": entry["platform"], "platform_name": spec.get("name", entry["platform"]), "name": entry["name"], "url": entry["url"],
               "queries": entry["queries"], "samples": entry["samples"], "listings_seen": len(entry["samples"]), "read": bool(page),
               "member_since": "", "verified": [], "official": False, "listings_total": None, "phones": [], "emails": [], "whatsapp": [], "website": "",
               "socials": {}, "tax": {}, "wholesale": [], "new": True, **{k: v for k, v in page.items() if k != "name"}}
        sample_text = " ".join(s["title"] for s in entry["samples"])
        row["wholesale"] = sorted(set(row.get("wholesale") or []) | {w.lower() for w in WHOLESALE.findall(sample_text)})[:5]
        row["registry"] = {"checked": False}
        if registry_fn:
            say(f"Looking '{entry['name']}' up in the Registrar General's register", None)
            try:
                found = None
                for candidate in names[:2]:
                    found = registry_fn(candidate)
                    found["looked_up_as"] = candidate
                    if found.get("best") or found.get("error") or found.get("needs_person"):
                        break
                best = (found or {}).get("best")
                row["registry"] = {"checked": True, "found": bool(best), "name": (best or {}).get("name", ""), "type": (best or {}).get("type", ""),
                                   "similar": [m["name"] for m in (found or {}).get("matches", [])[:4] if not best or m["name"] != best["name"]],
                                   "error": (found or {}).get("error", ""), "looked_up_as": (found or {}).get("looked_up_as", "")}
            except Exception as error:
                row["registry"] = {"checked": True, "found": False, "error": str(error)[:100]}
        if site_fn and row.get("website"):
            say(f"Checking the website of {entry['name']}", None)
            try:
                row["site"] = site_fn(row["website"], entry["name"])
            except Exception as error:
                row["site_error"] = str(error)[:100]
        row["goods"] = goods_of(row["samples"], row["queries"])
        row["indicative_value"] = indicative_value(row["samples"], row.get("listings_total") or 0)
        before = (previous or {}).get(key)
        if before:
            row["new"] = False
            was, now = before.get("listings_total"), row.get("listings_total")
            row["change"] = {"since": before.get("seen_on", ""), "listings_before": was, "listings_now": now,
                             "listings_delta": (now - was) if isinstance(was, int) and isinstance(now, int) else None,
                             "registry_before": bool((before.get("registry") or {}).get("found")), "registry_now": bool(row["registry"].get("found"))}
        if known_elsewhere:
            row["also_seen"] = cross_source(row, known_elsewhere)
        row["lead"] = assess(row)
        rows.append(row)
        say(f"Kept {entry['name']}", None, row)
        if checkpoint:
            checkpoint.state.update(done=done, sellers=sellers, rows=rows, notes=notes)
            checkpoint.save()

    if not rows and not notes:
        notes.append("No sellers were found. The platforms may have changed their layout: adjust config/marketplaces.yaml (Settings > Edit marketplace pages).")
    rank = {"High": 0, "Medium": 1, "Low": 2}
    rows.sort(key=lambda r: (rank[r["lead"]["priority"]], -r["lead"]["score"]))
    outcome["links"] = link_sellers(rows)
    outcome["count"] = len(rows)
    outcome["stopped"] = stopped()
    outcome["report"] = {"changed": sum(1 for r in rows if (r.get("change") or {}).get("listings_delta")), "cross_listed": sum(1 for r in rows if r.get("also_seen")),
                         "sellers_found": len(sellers), "skipped_known": skipped, "high": sum(r["lead"]["priority"] == "High" for r in rows),
                         "medium": sum(r["lead"]["priority"] == "Medium" for r in rows), "not_in_register": sum(1 for r in rows if r["registry"].get("checked") and not r["registry"].get("found") and not r["registry"].get("error")),
                         "in_register": sum(1 for r in rows if r["registry"].get("found")),
                         "by_platform": {p: sum(1 for r in rows if r["platform"] == p) for p in wanted}}
    outcome["notes"] = list(dict.fromkeys(notes))
    return outcome


class RelayReader:
    """The same reader, but every page is opened by the chosen computer's browser (the cogni server), like the TikTok and page crawls.
    The computer's agent reports each page's text and up to 150 links (addresses cut at 80 characters are dropped). A check or login
    on its screen is left for a person there, and the page is read again once it has cleared."""

    def __init__(self, relay, say, stopped, minutes=8):
        self.relay, self.say, self.stopped, self.minutes = relay, say, stopped, minutes
        self.name = getattr(relay, "name", "") or "the remote computer"

    def close(self):
        pass

    def get(self, url, scrolls=2, pace="normal"):
        from . import remote
        self.say(f"Opening {url} on {self.name}", None, None, None)
        try:
            checked = lambda outs: any(CHECK_PAGE.search(remote.body_text(o)[:1500]) for o in outs)  # noqa: E731
            outputs = self.relay.browse(url, min(scrolls, 3), wait={
                "needed": checked, "ready": lambda outs: not checked(outs) and any(len(remote.body_text(o)) > 300 for o in outs), "settle": 2,
                "minutes": self.minutes, "stopped": self.stopped,
                "notify": lambda: self.say(f"{urlparse(url).netloc} is showing a check on {self.name}. Complete it in the browser window there (TillScout never does this for you); "
                                           f"it carries on by itself. Waiting up to {self.minutes} minutes.", None, None, True)})
        except Exception as error:
            return {"ok": False, "status": 0, "html": "", "text": "", "check": "", "error": f"{self.name} did not open the page: {str(error)[:140]}"}
        if checked(outputs):
            return {"ok": False, "status": 403, "html": "", "text": "", "check": "not cleared"}
        elements = [(int(m.group(1)), m.group(2), m.group(3)) for o in outputs for line in str(o).splitlines()
                    for m in [re.match(r'^\[(\d+)\]\s+link\s+"(.*?)"\s+->\s+(\S+)\s*$', line.strip())] if m]
        long_links = [e for e in elements if len(e[2]) >= 80]
        pages = [remote.page_from_read(o, url) for o in outputs]
        html = "<html><body>" + "".join(p[1].split("<body>", 1)[-1].rsplit("</body>", 1)[0] for p in pages) + "</body></html>"
        text = "\n".join(dict.fromkeys(line for o in outputs for line in remote.body_text(o).splitlines()))
        if not text.strip():
            return {"ok": False, "status": 0, "html": "", "text": "", "check": "", "error": f"{self.name} opened the page but it came back empty (it may need a check completed on that computer's screen)"}
        self.say(f"{self.name} read {len(text)} characters and {html.count('<a ')} links", None, None, None)
        return {"ok": True, "status": 200, "html": html, "text": text, "check": "", "long": len(long_links),
                "long_links": [{"n": n, "label": label} for n, label, _ in long_links]}

    def open_element(self, search_url, number):
        """Open the page behind link number `number` of a search page by clicking it, for addresses too long for the agent to report."""
        from . import remote
        try:
            with self.relay.session():
                self.relay._job({"action": "open", "url": search_url}, visible=True)
                got = self.relay._job({"action": "click", "element": number}, visible=True).get("result", "")
        except Exception as error:
            return {"ok": False, "status": 0, "html": "", "text": "", "check": "", "error": f"{self.name} could not open advert {number}: {str(error)[:100]}"}
        final, html, _ = remote.page_from_read(got, search_url)
        text = remote.body_text(got)
        if not text.strip() or final == search_url:
            return {"ok": False, "status": 0, "html": "", "text": "", "check": "", "error": f"{self.name} could not open advert {number}"}
        return {"ok": True, "status": 200, "html": html, "text": text, "check": "", "url": final}
