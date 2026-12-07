import os
import re
import yaml
from bs4 import BeautifulSoup

from .paths import data_dir, resource_path


def _read(path):
    with open(path, encoding="utf-8") as file:
        data = yaml.safe_load(file)
    if not isinstance(data, dict):
        raise ValueError("keyword file must be a mapping of category to terms")
    return {str(k): [str(t) for t in (v or [])] for k, v in data.items()}


def load_keywords(path=None):
    """Use the officer's own list (in the app data folder) when it exists and is valid."""
    if path:
        return _read(path)
    user_file = os.path.join(data_dir(), "keywords.yaml")
    if os.path.exists(user_file):
        try:
            return _read(user_file)
        except Exception:
            pass
    return _read(resource_path("config/keywords.yaml"))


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
