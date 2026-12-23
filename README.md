# TillScout

**E-commerce crawler for GRA.** Type a company name; TillScout finds its website, crawls every page it can reach
(owner, locations, contacts, registration, residency, and the Registrar General's register), and reports every payment method it finds (cards, wallets, mobile money,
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

## Auto-update

Every push to `desktop-app` builds the exe on GitHub Actions, stamps the version as `MAJOR.MINOR.<run number>`, and publishes a GitHub Release with `TillScout.exe` and `SHA256SUMS.txt`. The installed app checks the latest release on start (and from Settings > Updates), downloads it, verifies the SHA-256, then swaps itself and restarts.

An installed app can only read **public** releases. This repo is private, so choose one:

1. Make the repo public.
2. Create a separate public repo for releases, then add the secret `UPDATES_TOKEN` (a token with write access to it) and the variable `UPDATES_REPO` (`owner/name`) to this repo.
3. Leave it as is: the app still works but will not find updates.

The first build with the updater must be installed by hand. Updates apply only to the packaged exe in a folder the user can write to.

## Smoothness

The UI animates only `transform` and `opacity`, batches DOM writes with `requestAnimationFrame`, and enables GPU rasterisation in WebView2, so it follows your monitor's refresh rate (120 Hz on a 120 Hz display). Press Ctrl+Shift+F to show a live FPS meter.

## Payment service providers

TillScout also reports which providers (Paystack, Flutterwave, Hubtel, Stripe, PayPal and others) a company uses. It looks two ways: the provider is named in the wording, or the page's own code loads it (a script, frame or form is strong evidence; a plain link or logo is weaker). The list lives in `config/providers.yaml`; put a copy named `providers.yaml` in the app data folder to add your own.

## How TillScout reads a site

TillScout needs no key or online service beyond the sites themselves. Every finding comes from a fixed rule
(`src/signals.py`) and keeps the exact text, tag or code it came from. For each organisation it:

- crawls the home page, the most promising links, a second level, the `sitemap.xml` and the usual payment addresses (`/checkout`, `/how-to-pay`, `/faq`, `/delivery`...);
- reads **structured data** (schema.org `paymentAccepted`), **payment logos and icons** (file names, alt text, icon classes), **checkout markup** (WooCommerce gateways) and words held in page data (Next.js/Nuxt JSON);
- spots **integrations** by public keys and widget calls (`pk_live_`, `FLWPUBK`, `PaystackPop.setup`, PayPal and Square scripts);
- finds **published payment details**: mobile money numbers, USSD codes, merchant and paybill numbers, bank account details (digits masked);
- handles **negation and gift cards** ("we do not accept cash", "gift card") so they are not counted, and lists what it left out;
- notes **commerce facts**: shop platform, add to cart or booking, order by WhatsApp or phone, delivery, prices and currencies, address, GPS digital address, opening hours, maps, linked PDFs (read when `pypdf` is installed);
- infers online, physical or both from those facts when no payment method is stated, labelled as an inference;
- reports its **coverage** (pages, images, scripts, forms, structured blocks, JavaScript-only pages) so "nothing found" says what was checked.

The Dwenlite account in Settings is used only to reach a remote computer (below).

## Website list and TikTok (v1.2)

**Website list.** Choose an Excel, CSV or text file of websites. For each site TillScout collects the registrar, registration, update and expiry dates and domain age (RDAP, falling back to WHOIS, which covers `.gh`), name servers, IP address and hosting network and country, security certificate, when the site first appeared online (Internet Archive), and what the home page publishes: emails, Ghana phone numbers, social accounts, technology, TIN or registration numbers, places. It adds plain-language flags (new domain, hidden registrant, hosted abroad, no contact details, no registration number). Optional extras: a payment check per site. Results save to the database and export to Excel or CSV.

**TikTok.** Opens TikTok in its own visible browser window, runs the searches you edit, reads each public profile (bio, link in bio, counts, phones), keeps accounts with both Ghana and business signals, runs the domain check on a website in the bio. It works slowly like a person, never solves or bypasses a security check or login (it waits while you do it in the window), and TikTok's terms limit automated collection, so keep use modest and official.

## Full business profile (v1.2)

For GRA's e-commerce work TillScout can build a profile of each business: `src/crawl.py` crawls the organisation's own site (sitemap plus links, most informative pages first: contact, about, team, legal, locations, shipping, payment) politely and within robots.txt; `src/profile.py` extracts the trading and legal names, owners and directors with their roles, addresses and Ghana Post digital addresses, phones with country codes, emails, social accounts, TIN and registration numbers, currencies, delivery areas and business model, and scores **resident in Ghana / non-resident targeting Ghana / unclear** from listed signals (each with its page). The verdict is an indicator for an officer, not a legal finding. Turn it off in Settings; it also runs per site in the Website list.


## Deep trace (owner and network)

With "Trace the owner and linked sites" on, the crawler also looks beyond the business's own pages, using public sources only:
its social pages, other pages that carry the same phone, email, registration number or tracking code, public reviews, complaints
and news, old copies of the site on the Internet Archive (to find former contacts and owners), and subdomains in public
certificate records. The people who run the business are traced in their business role. It never logs in, reads private
accounts, or collects home addresses, family details or ID numbers. Names can match unrelated people, so each hit says whether
it also mentions the business.

## Prospects (non-resident e-commerce entities)

The Prospects screen fills the E-Commerce Unit's Taxpayer Prospect (pre-identification) Report for each entity: basic information,
financial overview, website analysis, jurisdiction-based prohibition clauses (is it available in Ghana?), recommendations, and
references. Type up to 10 entities (a name, a website, or both) or load a list; optionally load the entity's Ghana resellers list,
and each reseller gets a business profile, owner and Registrar General check.

It reads the pages it crawled for notices such as "Your country doesn't support this purchase", looks the entity's apps up in the
Ghana App Store and Google Play.
Reports save as Word files in the unit's template (`config/prospect_template.docx`), one per entity or as a weekly report, plus Excel.
Recommendations are drafts for an officer to review. TillScout never buys or submits anything: a test purchase is the officer's.
For an access test that counts, run it in Ghana with the VPN off.

## Remote computer (open internet) and crawl speed

If the Wi-Fi blocks the sites TillScout needs, choose a computer from your Dwenlite account (for example "SAM", or one you name
"cogni server") in Settings. In "automatic" mode TillScout fetches directly first and sends a page through that computer when the
direct fetch is blocked; after three network failures in a row it goes through the computer first. "Always" routes every page through
it. The computer opens each page in its own hidden browser (open and read only: no shell, no clicking, no typing), so its Dwenlite agent
must be running with screen permission (`--allow-gui`). Pages come back as visible text and up to 150 visible links, not raw HTML, so a
crawl through it sees a little less than a direct one. 

Crawling is faster: pages are read by a pool of workers (Settings, 1 to 16, default 8) with no waiting for the slowest in a batch,
connections are reused, one hidden browser is kept open instead of started for every page, and the registry search, social pages, owner
trace, reviews and old-copy checks run side by side. Requests to one site are still spaced slightly apart, and robots.txt is respected.

## Crawler vs Prospects

- **Crawler** (and Website list) answers one question: does this organisation take payment online, physically, or both, and with which methods and providers. When the site states no method, the channel is shown as an inferred reading (for example "Online (inferred)") with the quotes behind it, or Cogni's own verdict when it gives one.
- **Prospects** runs the full-fledged crawl: owner and directors, locations, contacts, registry checks, residency and the deep trace.
- Every network part (pages, look-ups, search, DNS over HTTPS, screenshots, the registry form, TikTok) goes through the computer chosen in Settings when the network blocks you, or always if you set it so. The Cogni cloud API, TLS certificate and WHOIS (port 43) checks are called directly and cannot be routed.

## Lists, social pages and difficult pages

- **Website lists** accept Excel, CSV or a plain `.txt` file with one website or one company name per line. A name with no website is searched for; matches TillScout is not sure of are marked "check", and names with no website are listed as not found. An interrupted list continues where it stopped, and sites that failed are tried once more at the end.
- **TikTok** runs can be paced (careful, normal, fast), continued after an interruption, and skip accounts kept in earlier runs. Links in a profile to Instagram, Facebook, X, YouTube, Telegram, LinkedIn and similar pages are followed. Public pages are read first; if a page needs a login, you sign in yourself in TillScout's own browser window.
- **Security checks and logins are never solved or bypassed.** When one appears, TillScout alerts you, waits while you complete it, slows down, and carries on. After repeated stops it ends cleanly and keeps what it has.
