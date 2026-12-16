"""App Store and Google Play facts about an entity's apps, from public store pages and Apple's public lookup service.
Looks the app up in the Ghana storefronts, so "not found in the Ghana store" is itself a finding."""
import re
from html import unescape

from .network import _json, _raw
from .registry import similarity

APPLE_LINK = re.compile(r"apps\.apple\.com/(?:[a-z]{2}/)?app/(?:[^/\"' ]+/)?id(\d{6,})", re.IGNORECASE)
PLAY_LINK = re.compile(r"play\.google\.com/store/apps/details\?id=([A-Za-z0-9_.]+)", re.IGNORECASE)


def links_from(pages):
    apple, play = [], []
    for page in pages:
        html = page.get("html") or ""
        for match in APPLE_LINK.finditer(html):
            if match.group(1) not in apple:
                apple.append(match.group(1))
        for match in PLAY_LINK.finditer(html):
            if match.group(1) not in play:
                play.append(match.group(1))
    return apple[:6], play[:6]


def _apple_row(item):
    return {"store": "Apple App Store", "id": str(item.get("trackId", "")), "name": item.get("trackName", ""), "developer": item.get("sellerName") or item.get("artistName", ""),
            "price": item.get("formattedPrice", ""), "currency": item.get("currency", ""), "rating": item.get("averageUserRating"),
            "rating_count": item.get("userRatingCount"), "genres": (item.get("genres") or [])[:3], "released": str(item.get("releaseDate", ""))[:10],
            "url": item.get("trackViewUrl", ""), "description": " ".join(str(item.get("description", "")).split())[:300], "in_ghana": True,
            "in_app_purchases": "", "downloads": ""}


def apple_lookup(app_id, get_json=None, country="gh"):
    get_json = get_json or _json
    try:
        data = get_json("https://itunes.apple.com/lookup", {"id": app_id, "country": country})
    except Exception:
        return None
    items = data.get("results") or []
    if items:
        return _apple_row(items[0])
    return {"store": "Apple App Store", "id": str(app_id), "name": "", "developer": "", "price": "", "currency": "", "rating": None, "rating_count": None,
            "genres": [], "released": "", "url": f"https://apps.apple.com/app/id{app_id}", "description": "", "in_ghana": False, "in_app_purchases": "", "downloads": ""}


def apple_search(company, get_json=None, country="gh"):
    get_json = get_json or _json
    try:
        data = get_json("https://itunes.apple.com/search", {"term": company, "country": country, "entity": "software", "limit": 8})
    except Exception:
        return []
    return [_apple_row(i) for i in (data.get("results") or []) if similarity(company, f"{i.get('sellerName', '')} {i.get('artistName', '')}") >= 0.5]


def apple_reviews(app_id, get_json=None, country="gh", limit=5):
    get_json = get_json or _json
    try:
        data = get_json(f"https://itunes.apple.com/{country}/rss/customerreviews/id={app_id}/sortBy=mostRecent/json")
    except Exception:
        return []
    out = []
    for entry in (data.get("feed", {}).get("entry") or [])[:limit + 1]:
        text = (entry.get("content") or {}).get("label", "")
        if text:
            out.append({"title": (entry.get("title") or {}).get("label", "")[:100], "rating": (entry.get("im:rating") or {}).get("label", ""), "text": text[:300]})
    return out[:limit]


def play_page(package, get_raw=None, gl="GH"):
    """The Google Play page as seen with the Ghana country code. A missing page means it is not offered in Ghana."""
    get_raw = get_raw or _raw
    url = f"https://play.google.com/store/apps/details?id={package}&hl=en&gl={gl}"
    try:
        html = get_raw(url)
    except Exception:
        html = ""
    row = {"store": "Google Play", "id": package, "name": "", "developer": "", "price": "", "currency": "", "rating": None, "rating_count": None, "genres": [],
           "released": "", "url": url, "description": "", "in_ghana": bool(html), "in_app_purchases": "", "downloads": ""}
    if not html:
        return row
    title = re.search(r"<title[^>]*>([^<]+)</title>", html)
    if title:
        row["name"] = unescape(title.group(1)).replace(" - Apps on Google Play", "").strip()
    description = re.search(r"<meta[^>]+(?:name|property)=[\"'](?:og:description|description)[\"'][^>]+content=[\"']([^\"']+)", html)
    if description:
        row["description"] = unescape(description.group(1))[:300]
    downloads = re.search(r"([\d][\d.,]*\s?[KMB]?\+?)\s*(?:<[^>]*>\s*)*Downloads", html)
    if downloads:
        row["downloads"] = downloads.group(1).strip()
    rating = re.search(r"\"ratingValue\"\s*:\s*\"?([\d.]+)", html)
    if rating:
        row["rating"] = float(rating.group(1))
    count = re.search(r"\"ratingCount\"\s*:\s*\"?(\d+)", html)
    if count:
        row["rating_count"] = int(count.group(1))
    author = re.search(r"\"author\"\s*:\s*\{[^}]*\"name\"\s*:\s*\"([^\"]+)", html)
    if author:
        row["developer"] = unescape(author.group(1))
    if re.search(r"In-app purchases", html, re.IGNORECASE):
        row["in_app_purchases"] = "Offers in-app purchases"
    return row


def find(company, pages, search=None, get_json=None, get_raw=None):
    """Apps tied to the entity: ones its site links to, plus a search of both stores. Returns {apps, reviews, note}."""
    apple_ids, play_ids = links_from(pages)
    if search:
        try:
            for hit in search(f'site:play.google.com/store/apps "{company}"', 6) or []:
                match = PLAY_LINK.search(hit.get("href", ""))
                if match and match.group(1) not in play_ids and similarity(company, f"{hit.get('title', '')} {hit.get('body', '')}") >= 0.2:
                    play_ids.append(match.group(1))
        except Exception:
            pass
    apps, seen = [], set()
    for app_id in apple_ids[:4]:
        row = apple_lookup(app_id, get_json)
        if row and row["id"] not in seen:
            seen.add(row["id"])
            apps.append(row)
    for row in apple_search(company, get_json)[:4]:
        if row["id"] not in seen:
            seen.add(row["id"])
            apps.append(row)
    for package in play_ids[:4]:
        apps.append(play_page(package, get_raw))
    reviews = {}
    for app in apps:
        if app["store"] == "Apple App Store" and app["in_ghana"] and len(reviews) < 3:
            got = apple_reviews(app["id"], get_json)
            if got:
                reviews[app["name"] or app["id"]] = got
    note = ("Looked up in the Ghana storefronts. An app missing there is not offered to Ghana buyers through that store." if apps
            else "No app was found for this entity in the Ghana App Store, and none is linked from its site.")
    return {"apps": apps, "reviews": reviews, "note": note}
