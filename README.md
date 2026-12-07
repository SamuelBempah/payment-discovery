# TillScout

**Payment channel discovery.** Type a company name; TillScout finds its website, reads the pages that talk
about payment, checks public sources, and reports every payment method it finds (cards, wallets, mobile money,
bank transfer, cash on delivery…) with a confidence level and the exact page and quote behind each one.

Built for the GRA E-Commerce Unit. Reads public pages only, respects `robots.txt`, identifies itself honestly,
and never tries to get around a site's bot protection: blocked sites are flagged for a manual check and the
report falls back to public search results, which count for less.

## Get the Windows app (no Python, no admin)
Push to the `desktop-app` branch (or Actions → *build-windows* → Run workflow), then download the
`TillScout-Windows` artifact:
* `TillScout.exe` — portable single file, run it from anywhere.
* `TillScout-Setup.exe` — optional per-user installer (Start menu + desktop shortcut).

Needs Windows 10/11 with Edge WebView2 (already part of Windows 11 and current Windows 10) and Edge or Chrome
(used invisibly for sites that draw their pages with JavaScript). Unsigned, so SmartScreen may say
"More info → Run anyway".

Your history, settings and keyword list live in `%APPDATA%\TillScout`.

## How it is built
| Part | Choice |
|---|---|
| Window | PyWebView (native window around Edge WebView2) |
| Front-end | plain HTML / CSS / JS in `ui/`, no frameworks, works offline |
| Engine | Python: `src/` (find website → read pages → extract → score) |
| History | SQLite in the data folder |
| Export | Excel (`.xlsx`) and CSV, spreadsheet-formula safe |
| Packaging | PyInstaller one-file exe, Inno Setup installer, built on GitHub Actions |

Open `ui/index.html` in any browser to preview the design with sample data (no Python needed).

## Run from source
```bash
python -m venv .venv && source .venv/bin/activate    # Windows: .venv\Scripts\activate
pip install -r requirements.txt
playwright install chromium          # only needed on machines without Edge or Chrome
python app.py                        # desktop app
python main.py                       # command-line version
python -m pytest -q                  # tests
```

## Keyword list
`config/keywords.yaml` is the default. In the app: Settings → *Edit keywords* opens your own copy
(saved in the data folder and used instead of the default).
