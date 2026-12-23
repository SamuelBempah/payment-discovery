"""Reading words out of pictures with Python only (RapidOCR on the PC's own processor: nothing is sent anywhere).

Banners, flyers, price lists, payment-logo strips and screenshots often hold the one line that says how to pay. The text found is
turned into a page-shaped record so the normal readers (wording, numbers, logos by name) treat it like any other page."""
import io
import re
import threading

_LOCK = threading.Lock()
_ENGINE = {"engine": None, "failed": False}
MAX_SIDE = 2400


def available():
    if _ENGINE["failed"]:
        return False
    try:
        import rapidocr_onnxruntime  # noqa: F401
        return True
    except Exception:
        return False


def _engine():
    with _LOCK:
        if _ENGINE["engine"] is None and not _ENGINE["failed"]:
            try:
                from rapidocr_onnxruntime import RapidOCR
                _ENGINE["engine"] = RapidOCR()
            except Exception:
                _ENGINE["failed"] = True
        return _ENGINE["engine"]


def prepare(data):
    """Decode, flatten transparency onto white, upscale small pictures, limit huge ones. Returns a PIL image or None."""
    try:
        from PIL import Image, ImageOps
        image = Image.open(io.BytesIO(data))
        image.load()
        if image.mode in ("RGBA", "LA", "P"):
            image = image.convert("RGBA")
            flat = Image.new("RGB", image.size, "white")
            flat.paste(image, mask=image.split()[-1])
            image = flat
        else:
            image = image.convert("RGB")
        width, height = image.size
        if width < 40 or height < 16:
            return None
        if max(width, height) < 900:  # small text needs room
            scale = min(3.0, 900 / max(width, height))
            image = image.resize((int(width * scale), int(height * scale)))
        elif max(width, height) > MAX_SIDE:
            scale = MAX_SIDE / max(width, height)
            image = image.resize((int(width * scale), int(height * scale)))
        return ImageOps.autocontrast(image)
    except Exception:
        return None


def lines_from(boxes):
    """RapidOCR gives [box, text, score] pieces in no useful order: put them back into lines, top to bottom, left to right."""
    pieces = []
    for item in boxes or []:
        try:
            box, text, score = item[0], str(item[1]).strip(), float(item[2])
        except Exception:
            continue
        if not text or score < 0.45:
            continue
        top = min(p[1] for p in box)
        bottom = max(p[1] for p in box)
        pieces.append({"x": min(p[0] for p in box), "top": top, "mid": (top + bottom) / 2, "h": max(bottom - top, 1), "text": text})
    pieces.sort(key=lambda p: (p["mid"], p["x"]))
    lines, current = [], []
    for piece in pieces:
        if current and abs(piece["mid"] - current[-1]["mid"]) > max(piece["h"], current[-1]["h"]) * 0.6:
            lines.append(current)
            current = []
        current.append(piece)
    if current:
        lines.append(current)
    return [" ".join(p["text"] for p in sorted(line, key=lambda p: p["x"])) for line in lines]


def read_bytes(data):
    """Text found in one picture ('' when there is none or OCR is not installed)."""
    engine = _engine()
    if engine is None:
        return ""
    image = prepare(data)
    if image is None:
        return ""
    try:
        import numpy
        found, _ = engine(numpy.array(image))
    except Exception:
        return ""
    return "\n".join(lines_from(found))[:6000]


def as_page(text, url, kind="image"):
    from html import escape
    return {"url": url, "html": "<html><body>" + "".join(f"<p>{escape(line)}</p>" for line in text.splitlines() if line.strip()) + "</body></html>",
            "source": "company website", "kind": kind, "text": text}


def worth_reading(text):
    """Skip pictures that gave only noise."""
    return len(re.findall(r"[A-Za-z]{3,}|\d{4,}", text or "")) >= 3


def read_images(urls, fetch, limit=10, progress=None, should_stop=None):
    """urls: picture addresses. fetch(url) -> bytes|None. Returns page-shaped records for pictures that held text."""
    found = []
    for url in urls[:limit]:
        if should_stop and should_stop():
            break
        data = fetch(url)
        if not data or len(data) < 1500:
            continue
        if progress:
            progress(f"Reading the picture {url.rsplit('/', 1)[-1][:50]}")
        text = read_bytes(data)
        if worth_reading(text):
            found.append(as_page(text, url + "#picture"))
    return found


PAY_HINT = ("pay", "momo", "method", "accept", "banner", "slider", "slide", "hero", "flyer", "poster", "price", "menu", "promo", "offer", "how",
            "delivery", "order", "checkout", "secure", "card", "bank", "brochure", "catalog", "rate", "tariff", "fee", "plan")
BACKGROUND = re.compile(r"url\(['\"]?([^'\")]+)['\"]?\)", re.I)


def candidate_images(pages, limit=12):
    """Pictures most likely to carry words about payment: banners, flyers, price lists, payment strips, hero and background pictures."""
    from urllib.parse import urljoin

    from bs4 import BeautifulSoup

    from .crawl import IMAGE_SKIP
    scored, seen = [], set()
    for page in pages:
        if page.get("source") != "company website" or not page.get("html"):
            continue
        soup = BeautifulSoup(page["html"], "lxml")
        found = []
        for tag in soup.find_all("img"):
            src = (tag.get("src") or tag.get("data-src") or tag.get("data-lazy-src") or "").strip()
            hint = " ".join([src, tag.get("alt", ""), tag.get("title", ""), " ".join(tag.get("class", []))]).lower()
            found.append((src, hint, 1))
        for tag in soup.find_all(style=True):
            for match in BACKGROUND.finditer(tag["style"]):
                found.append((match.group(1), match.group(1).lower() + " background", 1))
        for src, hint, base in found:
            if not src or src.startswith("data:") or any(w in src.lower() for w in IMAGE_SKIP if w not in ("banner",)):
                continue
            if re.search(r"\.(svg|gif|ico)(\?|$)", src.lower()) and not any(w in hint for w in ("pay", "momo", "method", "accept")):
                continue
            full = urljoin(page["url"], src)
            if not full.startswith(("http://", "https://")) or full in seen:
                continue
            seen.add(full)
            points = sum(2 for w in PAY_HINT if w in hint) + (2 if any(w in page["url"].lower() for w in ("pay", "checkout", "how", "faq", "deliver")) else 0)
            scored.append((points, len(scored), full))
    scored.sort(key=lambda x: (-x[0], x[1]))
    return [u for _, _, u in scored[:limit]]
