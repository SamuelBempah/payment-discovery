"""Turning a guess about how a business is paid into something checked.

Three independent checks, none of which buys anything or submits any detail:
  * store probes: shop platforms publish their catalogue and currency openly (Shopify, WooCommerce); a live catalogue with prices means it sells online.
  * checkout walk (in fetcher.py): put an item in the basket and read the cart and checkout pages, where the payment options are listed.
  * certainty grading: every method and the overall channel gets a stated certainty and the reasons for it.
"""
import json
from urllib.parse import urljoin

STRONG = {"structured_data", "logos", "checkout_markup", "code_keys", "published_details", "checkout test", "page code", "store data"}


def store_probes(base_url, platform, fetch_text):
    """Read the public catalogue endpoints of a known shop platform. fetch_text(url) -> text or ''. Returns facts and whether it sells online."""
    facts, selling = [], False

    def read(path):
        text = fetch_text(urljoin(base_url, path))
        try:
            return json.loads(text) if text and text.lstrip()[:1] in "[{" else None
        except ValueError:
            return None
    platform = (platform or "").lower()
    if "shopify" in platform or not platform:
        meta = read("/meta.json")
        if isinstance(meta, dict) and (meta.get("myshopify_domain") or meta.get("currency")):
            facts.append({"what": "Shopify store details published", "quote": f"{meta.get('name', '')} · {meta.get('currency', '')} · {meta.get('country', '')}".strip(" ·")})
            selling = True
        products = read("/products.json?limit=3")
        items = products.get("products") if isinstance(products, dict) else None
        if items:
            price = (items[0].get("variants") or [{}])[0].get("price")
            facts.append({"what": "Live product catalogue with prices", "quote": f"{items[0].get('title', '')} {price or ''}".strip()})
            selling = True
    if "woo" in platform or not platform:
        products = read("/wp-json/wc/store/v1/products?per_page=3")
        if isinstance(products, list) and products:
            prices = products[0].get("prices") or {}
            facts.append({"what": "WooCommerce store catalogue with prices", "quote": f"{products[0].get('name', '')} {prices.get('price', '')} {prices.get('currency_code', '')}".strip()})
            selling = True
    return {"selling": selling, "facts": facts}


def method_certainty(evidence, company_domain=""):
    """For each (category, term): 'Confirmed' (read from checkout, structured data, logos or code), 'Stated' (the business's own wording)
    or 'Reported by others' (only search results). Returns {(category, term): {"level", "why"}}."""
    seen = {}
    for item in evidence:
        key = (item["category"], item["term"])
        entry = seen.setdefault(key, {"hows": set(), "own": False, "walk": False})
        entry["hows"].add(item.get("how") or "wording")
        entry["own"] = entry["own"] or item.get("source") in ("company website", "checkout test")
        entry["walk"] = entry["walk"] or item.get("source") == "checkout test"
    out = {}
    for key, entry in seen.items():
        strong = sorted(entry["hows"] & STRONG)
        if entry["walk"]:
            out[key] = {"level": "Confirmed", "why": "listed on the live checkout"}
        elif strong and entry["own"]:
            out[key] = {"level": "Confirmed", "why": "found in the site's " + ", ".join(h.replace("_", " ") for h in strong)}
        elif entry["own"]:
            out[key] = {"level": "Stated", "why": "named in the business's own wording"}
        else:
            out[key] = {"level": "Reported by others", "why": "only in search results, not on the business's own site"}
    return out


def channel_certainty(channel_source, rows, certainty, probes, walked):
    """The overall verdict's certainty and what would settle it if it is not Confirmed."""
    levels = {c["level"] for c in certainty.values()}
    reasons = []
    if "Confirmed" in levels:
        reasons.append("at least one payment method is confirmed from the site's own checkout or code")
        return {"level": "Confirmed", "reasons": reasons, "next": ""}
    if probes.get("selling") or walked.get("added"):
        reasons += [f["what"] for f in probes.get("facts", [])] + (["an item was added to the basket"] if walked.get("added") else [])
        return {"level": "Confirmed (sells online)", "reasons": reasons or ["a live store"], "next": "The payment methods themselves are only shown at the final checkout step, which TillScout does not go beyond."}
    if "Stated" in levels:
        return {"level": "Stated", "reasons": ["the business names these methods itself"], "next": "Not seen on a live checkout: ask for a sample invoice or place a test order by hand."}
    if channel_source == "inferred":
        return {"level": "Not confirmed", "reasons": ["only the way the business describes itself points this way"],
                "next": "No payment method is named and no live checkout could be read. Check by hand: call, visit, or ask for payment instructions."}
    return {"level": "Reported by others" if levels else "Not found", "reasons": [], "next": "Check by hand."}
