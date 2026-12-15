import httpx
from bs4 import BeautifulSoup
from urllib.parse import urlparse
from urllib.robotparser import RobotFileParser
from playwright.sync_api import sync_playwright

USER_AGENT = "GRA-Ecommerce-Unit-Payment-Discovery/1.0"

robots_cache = {}


def can_fetch(url):
    parts = urlparse(url)
    base = f"{parts.scheme}://{parts.netloc}"

    if base not in robots_cache:
        parser = RobotFileParser()
        try:
            response = httpx.get(
                base + "/robots.txt",
                headers={"User-Agent": USER_AGENT},
                timeout=10,
                follow_redirects=True,
            )
            if response.status_code == 200:
                parser.parse(response.text.splitlines())
            else:
                parser.parse([])
        except Exception:
            parser.parse([])
        robots_cache[base] = parser

    return robots_cache[base].can_fetch(USER_AGENT, url)


def fetch_page(url, timeout=15):
    if not can_fetch(url):
        return {"ok": False, "url": url, "html": "", "error": "Blocked by robots.txt"}

    headers = {"User-Agent": USER_AGENT}

    try:
        response = httpx.get(
            url, headers=headers, timeout=timeout, follow_redirects=True
        )
    except httpx.TimeoutException:
        return {"ok": False, "url": url, "html": "", "error": "Timed out"}
    except Exception as error:
        return {"ok": False, "url": url, "html": "", "error": f"Request failed: {error}"}

    if response.status_code != 200:
        return {
            "ok": False,
            "url": str(response.url),
            "html": "",
            "error": f"HTTP status {response.status_code}",
        }

    return {"ok": True, "url": str(response.url), "html": response.text, "error": ""}


def looks_empty(html):
    soup = BeautifulSoup(html, "lxml")
    return len(soup.get_text(strip=True)) < 300 or not soup.find("a", href=True)


def launch_browser(playwright):
    """Prefer the Edge or Chrome already on the PC; fall back to Playwright's own."""
    last_error = None
    for options in ({"channel": "msedge"}, {"channel": "chrome"}, {}):
        try:
            return playwright.chromium.launch(**options)
        except Exception as error:
            last_error = error
    raise last_error


def fetch_with_browser(url, timeout=30):
    if not can_fetch(url):
        return {"ok": False, "url": url, "html": "", "error": "Blocked by robots.txt"}

    try:
        with sync_playwright() as playwright:
            browser = launch_browser(playwright)
            page = browser.new_page()
            response = page.goto(url, timeout=timeout * 1000, wait_until="load")
            try:  # single-page sites draw their content after the first load: let the network settle, then scroll once
                page.wait_for_load_state("networkidle", timeout=9000)
            except Exception:
                pass
            try:
                page.mouse.wheel(0, 4000)
            except Exception:
                pass
            page.wait_for_timeout(2500)
            status = response.status if response else 0
            html = page.content()
            final_url = page.url
            browser.close()
    except Exception as error:
        return {"ok": False, "url": url, "html": "", "error": f"Browser failed: {str(error)[:160]}"}

    if status != 200:
        return {"ok": False, "url": final_url, "html": "", "error": f"HTTP status {status}"}

    return {"ok": True, "url": final_url, "html": html, "error": ""}


def get_page(url, use_browser=True):
    page = fetch_page(url)
    if page["error"] == "Blocked by robots.txt":
        return page
    if page["ok"] and not looks_empty(page["html"]):
        return page
    if not use_browser:
        return page

    browser_page = fetch_with_browser(url)
    if browser_page["ok"]:
        return browser_page

    if page["ok"]:
        return page
    page["error"] += f" | browser mode: {browser_page['error']}"
    return page
