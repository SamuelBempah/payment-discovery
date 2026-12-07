"""Find Payment Service Providers (PSPs) two ways: named in the wording, or wired into the page's code."""
import os
import re

import yaml
from bs4 import BeautifulSoup

from .extract import page_text
from .paths import data_dir, resource_path
from .score import POINTS, confidence_for, label_source

POINTS["page code (integration)"] = 4
POINTS["page code (link or logo)"] = 2

# Tags that load or post to the provider: a real integration. Plain links and logos are weaker.
STRONG = (("script", "src"), ("iframe", "src"), ("form", "action"))
WEAK = (("a", "href"), ("img", "src"), ("link", "href"))


def load_providers(path=None):
    """The officer's own providers.yaml (app data folder) wins when valid, like keywords."""
    candidates = [path] if path else [os.path.join(data_dir(), "providers.yaml"),
                                      resource_path("config/providers.yaml")]
    for candidate in candidates:
        if not candidate or not os.path.exists(candidate):
            continue
        try:
            with open(candidate, encoding="utf-8") as handle:
                data = yaml.safe_load(handle)
            if not isinstance(data, dict):
                raise ValueError("providers file must be a mapping")
            return {str(name): {"region": str((spec or {}).get("region", "")),
                                "text": [str(t) for t in (spec or {}).get("text", [])],
                                "code": [str(c).lower() for c in (spec or {}).get("code", [])]}
                    for name, spec in data.items()}
        except Exception:
            if path:
                raise
    return {}


def _attr_values(soup, pairs):
    for tag, attr in pairs:
        for node in soup.find_all(tag):
            value = node.get(attr)
            if isinstance(value, str) and value:
                yield tag, value.strip()


def find_provider_signals(html, page_url, source, providers):
    """Return one signal per provider-and-way found on this page."""
    soup = BeautifulSoup(html, "lxml")
    signals = []
    done = set()

    def add(provider, how, detail, label):
        key = (provider, how)
        if key not in done:
            done.add(key)
            signals.append({"provider": provider, "how": how, "page": page_url,
                            "source": source, "detail": detail, "label": label})

    if source == "company website":
        strong = list(_attr_values(soup, STRONG))
        strong += [("script", s.get_text()[:20000]) for s in soup.find_all("script") if not s.get("src")]
        weak = list(_attr_values(soup, WEAK))
        for name, spec in providers.items():
            for sig in spec["code"]:
                hit = next(((t, v) for t, v in strong if sig in v.lower()), None)
                if hit:
                    where = "script" if hit[0] == "script" else hit[0]
                    add(name, "page code", f"The page's {where} uses {sig}", "page code (integration)")
                    break
            else:
                for sig in spec["code"]:
                    hit = next(((t, v) for t, v in weak if sig in v.lower()), None)
                    if hit:
                        add(name, "page code", f"The page links to {sig}", "page code (link or logo)")
                        break

    text = page_text(html)
    for name, spec in providers.items():
        for term in spec["text"]:
            match = re.search(r"(?<!\w)" + re.escape(term) + r"(?!\w)", text, flags=re.IGNORECASE)
            if match:
                start, end = max(match.start() - 80, 0), min(match.end() + 80, len(text))
                add(name, "page text", text[start:end], None)
                signals[-1]["term"] = term
                break
    return signals


def summarise_providers(signals, providers, company_domain):
    grouped = {}
    for sig in signals:
        label = sig["label"] or label_source({"source": sig["source"], "page": sig["page"]}, company_domain)
        sig["label"] = label
        entry = grouped.setdefault(sig["provider"], {"pages": {}, "best": {}})
        points = POINTS[label]
        # a page counts once per provider, at its strongest way of mentioning it
        if points > entry["best"].get(sig["page"], 0):
            entry["best"][sig["page"]] = points
            entry["pages"][sig["page"]] = label
    rows = []
    for name, entry in grouped.items():
        total = sum(entry["best"].values())
        rows.append({"provider": name, "region": providers.get(name, {}).get("region", ""),
                     "points": total, "confidence": confidence_for(total), "pages": entry["pages"]})
    rows.sort(key=lambda r: r["points"], reverse=True)
    return rows
