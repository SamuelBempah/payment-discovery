"""Reading pictures: take screenshots of a page in a hidden browser and have Cogni's image model read them.
Used where text alone misses things: contact details and registration numbers in banner images, payment logos,
pages drawn as pictures. Only a screenshot of a public page leaves the computer. Never raises."""
import html as html_lib

from playwright.sync_api import sync_playwright

from .fetcher import can_fetch, launch_browser

SLICE_HEIGHT = 1800
WIDTH = 1280

PAGE_INSTRUCTION = (
    "This is a screenshot of a public business web page. Write down, exactly as shown, ALL text you can read, and especially: "
    "the business name, phone numbers, emails, addresses, business registration or company numbers, TIN or tax numbers, "
    "social media names, and every way of paying that is named or shown by a logo or badge (for example Visa, Mastercard, "
    "MTN MoMo, Telecel Cash, AirtelTigo Money, Paystack, bank transfer, cash on delivery, pay in store). "
    "Say 'logo only' next to a method that is shown just as a logo. Do not guess anything that is not visible.")


def _local_screenshots(url, slices=2, timeout=40):
    """JPEG bytes for the top of a page and (if it is long) its bottom, where footers keep registration numbers."""
    if not can_fetch(url):
        return [], "Blocked by robots.txt"
    try:
        with sync_playwright() as playwright:
            browser = launch_browser(playwright)
            page = browser.new_page(viewport={"width": WIDTH, "height": 900})
            page.goto(url, timeout=timeout * 1000, wait_until="load")
            try:
                page.wait_for_load_state("networkidle", timeout=9000)
            except Exception:
                pass
            for _ in range(3):  # trigger lazy images
                page.mouse.wheel(0, 1500)
                page.wait_for_timeout(500)
            page.mouse.wheel(0, -20000)
            page.wait_for_timeout(500)
            height = int(page.evaluate("document.documentElement.scrollHeight") or 0)
            shots = [page.screenshot(type="jpeg", quality=60, full_page=True,
                                     clip={"x": 0, "y": 0, "width": WIDTH, "height": min(max(height, 900), SLICE_HEIGHT)})]
            if slices > 1 and height > SLICE_HEIGHT * 1.3:
                shots.append(page.screenshot(type="jpeg", quality=60, full_page=True,
                                             clip={"x": 0, "y": max(height - SLICE_HEIGHT, SLICE_HEIGHT), "width": WIDTH,
                                                   "height": min(SLICE_HEIGHT, height - SLICE_HEIGHT)}))
            browser.close()
        return shots, ""
    except Exception as error:
        return [], f"Screenshot failed: {str(error)[:120]}"


def screenshots(url, slices=2, timeout=40):
    """Screenshots of a page: from the chosen remote computer when this network blocks us (or when the local browser fails)."""
    from . import fetcher
    relay = fetcher.REMOTE["relay"]
    if relay and fetcher.remote_first() and can_fetch(url):
        try:
            return [relay.screenshot(url)], ""
        except Exception:
            pass
    shots, error = _local_screenshots(url, slices, timeout)
    if not shots and relay and fetcher.REMOTE["mode"] in ("auto", "always") and error != "Blocked by robots.txt":
        try:
            return [relay.screenshot(url)], ""
        except Exception as remote_error:
            return [], f"{error} | remote computer: {str(remote_error)[:80]}"
    return shots, error


def read_page_images(url, see, instruction=PAGE_INSTRUCTION, slices=2):
    """Screenshot the page, ask Cogni to read each slice. Returns (text, error)."""
    shots, error = screenshots(url, slices=slices)
    if not shots:
        return "", error
    parts, last = [], ""
    for shot in shots:
        try:
            text = (see(shot, instruction) or "").strip()
            if text:
                parts.append(text)
        except Exception as problem:
            last = str(problem)[:160]
    return "\n".join(parts), ("" if parts else last or "The image reader returned nothing")


def as_page(text):
    """The transcript as a tiny HTML page so the normal extraction code can scan it like any other page."""
    return "<html><body><p>" + html_lib.escape(text).replace("\n", "</p><p>") + "</p></body></html>"
