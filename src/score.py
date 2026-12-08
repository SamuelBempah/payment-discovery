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
OFFLINE = {"Physical cash", "Cash and physical"}


def label_source(found, company_domain):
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
