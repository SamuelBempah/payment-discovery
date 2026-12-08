import re
import yaml
from bs4 import BeautifulSoup


def load_keywords(path="config/keywords.yaml"):
    with open(path, encoding="utf-8") as file:
        return yaml.safe_load(file)


def page_text(html):
    soup = BeautifulSoup(html, "lxml")
    for tag in soup(["script", "style", "noscript"]):
        tag.decompose()
    return " ".join(soup.get_text(" ", strip=True).split())


def find_payment_terms(html, page_url, keywords):
    text = page_text(html)
    evidence = []

    for category, terms in keywords.items():
        for term in terms:
            pattern = r"(?<!\w)" + re.escape(term) + r"(?!\w)"
            match = re.search(pattern, text, flags=re.IGNORECASE)
            if match:
                start = max(match.start() - 80, 0)
                end = min(match.end() + 80, len(text))
                evidence.append({
                    "category": category,
                    "term": term,
                    "page": page_url,
                    "quote": text[start:end],
                })

    return evidence