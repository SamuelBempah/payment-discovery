import tldextract

POINTS = {
    "ai report (unconfirmed)": 1,
    "company website": 3,
    "search result (company domain)": 2,
    "search result (third party)": 1,
}

ELECTRONIC = {
    "Cards", "Digital wallets", "Mobile money", "Bank transfer",
    "Buy now pay later", "Digital assets",
}
OFFLINE = {"Cash and physical"}


def label_source(found, company_domain):
    if found.get("label") in POINTS and found["source"] == "company website":
        return found["label"]
    if found["source"] == "ai report":
        return "ai report (unconfirmed)"
    if found["source"] == "company website":
        return "company website"

    page_domain = tldextract.extract(found["page"]).top_domain_under_public_suffix.lower()
    if page_domain == company_domain:
        return "search result (company domain)"
    return "search result (third party)"


def confidence_for(points):
    if points >= 4:
        return "High"
    if points >= 2:
        return "Medium"
    return "Low"


def summarise(evidence, company_domain):
    grouped = {}

    for found in evidence:
        key = (found["category"], found["term"])
        entry = grouped.setdefault(key, {"points": 0, "pages": {}})
        if found["page"] not in entry["pages"]:
            label = label_source(found, company_domain)
            entry["pages"][found["page"]] = label
            entry["points"] += POINTS[label]

    rows = []
    for (category, term), entry in grouped.items():
        rows.append({
            "category": category,
            "term": term,
            "points": entry["points"],
            "confidence": confidence_for(entry["points"]),
            "pages": entry["pages"],
        })

    rows.sort(key=lambda row: row["points"], reverse=True)
    return rows


def classify_channel(rows):
    """A first approximation: electronic methods mean online, cash wording means offline."""
    categories = {row["category"] for row in rows}
    electronic = bool(categories & ELECTRONIC)
    offline = bool(categories & OFFLINE)
    if electronic and offline:
        return "Both"
    if electronic:
        return "Online"
    if offline:
        return "Physical"
    return "Undetermined"


# ---------------------------------------------------------------- channel inference
ONLINE_CUES = (
    "add to cart", "add to basket", "checkout", "buy now", "shop online", "online store", "online shop",
    "pay online", "online payment", "payment link", "enrol online", "enroll online", "register online",
    "book online", "apply online", "order online", "subscribe", "online, instructor-led", "instructor-led online",
    "online training", "online course", "e-learning", "webinar", "download", "sign up", "create an account",
)
PHYSICAL_CUES = (
    "visit us", "our office", "our offices", "walk-in", "walk in", "in-person", "in person", "on-site", "onsite",
    "showroom", "our shop", "our store", "pay at the office", "pay at the counter", "pay in cash", "cash payment",
    "cheque", "classroom", "campus", "our branch", "opening hours", "business hours", "collect in store",
)


def _plain(html):
    try:
        from bs4 import BeautifulSoup
        return BeautifulSoup(html or "", "lxml").get_text(" ", strip=True)
    except Exception:
        return html or ""


def infer_channel(pages):
    """Guess the channel from how the business describes itself when it states no payment method.

    Returns (channel, basis) where basis is a list of {"cue", "page", "quote"}. The result is a
    labelled low-confidence inference, never a stated payment method."""
    online, physical = [], []
    for page in pages:
        text = _plain(page.get("html", ""))
        lower = text.lower()
        for bucket, cues in ((online, ONLINE_CUES), (physical, PHYSICAL_CUES)):
            for cue in cues:
                at = lower.find(cue)
                if at >= 0 and not any(b["cue"] == cue for b in bucket):
                    bucket.append({"cue": cue, "page": page["url"],
                                   "quote": text[max(0, at - 50):at + len(cue) + 70].strip()})
    if online and physical:
        return "Both", (online[:2] + physical[:2])
    if online:
        return "Online", online[:4]
    if physical:
        return "Physical", physical[:4]
    return "Undetermined", []
