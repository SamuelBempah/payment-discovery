# TillScout: System Documentation

**E-commerce crawler for the Ghana Revenue Authority (GRA) E-Commerce Unit**

Version scheme: `1.1.<build number>` (each successful build on the `desktop-app` branch is published automatically as a release).

---

## 1. Purpose and scope

TillScout is a Windows desktop application that helps the E-Commerce Unit work out **how an organisation gets paid** and **whether it looks resident in Ghana**, using public information only. For each organisation it answers:

1. What is the official website?
2. Does the business take payment **online**, **physically** (cash, cheque, in person), or **both**?
3. Which **payment methods** (cards, wallets, mobile money, bank transfer, cash on delivery, and so on) and which **payment service providers** (Paystack, Flutterwave, Hubtel, Stripe, PayPal and others) does it use?
4. How **sure** is each finding, and what exact page, text or code supports it?
5. Who owns or runs the business, where is it, how can it be reached, and does it look resident in Ghana?
6. Which sites deserve a closer look first?

Everything TillScout reports is **a lead for an officer to check**, not a legal finding. Every finding keeps the page address and the exact quote, tag or code it came from so it can be verified by hand.

### What TillScout does not do

- It does **not** solve or bypass CAPTCHAs, bot checks or logins. When a site shows one, TillScout flags it, waits for a person to complete it where that makes sense, or reports the site as "blocked, check manually".
- It does **not** buy anything, fill in a form, press pay or place order, or submit personal details. The checkout check only adds one item to a basket and reads the page.
- It does **not** use any external online reasoning service. Every finding comes from fixed, inspectable rules in the code. Reading text out of pictures runs on the PC's own processor.
- It reads **public** pages only, respects `robots.txt`, identifies itself honestly, and never changes its identity to get around a refusal (HTTP 401, 403 or 451).
- It never asks for, stores or types a social-media or website login. Where a login is needed (for example Instagram), a TillScout browser window opens and the officer signs in personally.

---

## 2. System requirements and installation

| Item | Requirement |
|---|---|
| Operating system | Windows 10 or 11 |
| Window component | Microsoft Edge WebView2 (part of Windows 11 and current Windows 10) |
| Browser for JavaScript sites | Edge or Chrome already on the PC (used invisibly). If neither exists, Playwright's own Chromium is used when installed |
| Internet | Required (public sites, search, registries) |
| Admin rights | Not needed |

### Getting the app

Two files are produced by every build:

- **`TillScout.exe`**: a portable single file; run it from any folder.
- **`TillScout-Setup.exe`**: an optional per-user installer (Start menu and desktop shortcut).

The app is not code-signed, so Windows SmartScreen may say "More info, then Run anyway".

### Data folder

All user data lives in `%APPDATA%\TillScout`:

| Content | Notes |
|---|---|
| `history` database (SQLite) | Every single check and every batch (lists, TikTok, prospects) |
| `settings.json` | Reading depth, delays, browser use, remote computer and so on |
| `keywords.yaml` (optional) | Your own copy of the keyword list; used instead of the built-in one |
| `providers.yaml` (optional) | Your own copy of the provider list |
| `evidence\` | Saved checkout pictures, named by domain, date and time |
| `bulk-checkpoint.json` | Progress of an interrupted website list |
| `tiktok-checkpoint.json` | Progress of an interrupted TikTok run |
| `tiktok-profile\`, `social-profile\` | Separate browser profiles TillScout uses for TikTok and for social pages you log into yourself |
| `cogni.json` | Dwenlite sign-in used only to reach a remote computer (see section 9) |

The "Open data folder" button in Settings opens this location.

### Updating

The installed app checks GitHub Releases on start (and from Settings, Updates). It downloads `TillScout.exe`, verifies the **SHA-256** against `SHA256SUMS.txt`, swaps itself and restarts. Updates apply only to the packaged exe in a folder the user can write to. The repository must be public (or a separate public releases repository configured) for the installed app to read releases.

---

## 3. The screens

The left menu has six entries.

### 3.1 Crawler (single organisation)

1. Type a **company name**. TillScout searches the web and either picks the official site automatically (only when the search result clearly is this company) or shows a short list to confirm. A wrong site gives wrong answers, so the confirmation step matters.
2. Or choose **"I already know the website"** and paste the address.
3. Press **Check how it gets paid**. Progress is shown with the current step. **Pause**, **Resume** and **Stop** are available at any time.
4. The result screen shows:
   - **Channel** (Online, Physical, Both or Undetermined) with a certainty label.
   - **Review priority** card (High, Medium or Low) with the reasons, published tax or registration numbers, identifiers that can tie the site to others, and the saved checkout picture with its SHA-256 fingerprint.
   - **How sure is this?** card: the level of certainty, the reasons, store facts, the options listed on the live checkout, and a **next step** when the finding is not confirmed.
   - **Payment methods**: each with a certainty tag, a confidence meter and expandable evidence (source, page link, highlighted quote).
   - **Payment providers** and the evidence that identified each.
   - **Reading summary**: how many pages, script files, pictures, documents and checkout pages were read, commerce facts, and what was deliberately ignored (for example gift-card wording).
   - **Social pages linked from the site**.
   - **What changed since the last check** of the same site.
   - **Business profile** (owner, locations, contacts, registration, residency indicator).
5. **Export** to Excel or CSV from the result or from History.

The Crawler screen also has its own **list mode** ("Check a whole list for payment methods"). Choose an Excel, CSV or text file of websites, company names, or both. Every row gets the full single-site payment check (methods, providers, how sure, checkout, Registrar General, review priority), with **no domain, hosting or certificate look-ups**. Results stay on the Crawler screen, are saved under their own "previous lists", can be paused, stopped, resumed after an interruption and exported (Excel or CSV, payment columns only). The **Website list** menu is separate: it collects registration, DNS and hosting facts, with the payment check as an option.

### 3.2 Prospects

For entities that may be non-resident but sell to Ghana (for example software or subscription companies). Choose a file of entities and, optionally, a file of known resellers. TillScout produces one filled copy of the **Taxpayer Prospect (pre-identification) Report** template per entity with six sections: basic information, financial overview, website analysis, jurisdiction-based prohibition clauses, recommendations and references. It checks, among other things:

- whether the offering is **available to a buyer in Ghana** (looking for country-restriction clauses and checkout refusals);
- app-store presence in the **Ghana storefronts** (not found in the Ghana store is itself a finding);
- pricing currency, plans and fulfilment cues;
- Ghana resellers.

Output is a Word report per entity and a weekly roll-up report.

### 3.3 Website list (bulk crawl)

See section 6 for the full description. In short: choose an Excel, CSV or `.txt` file containing **websites, company names, or a mix of both**, and TillScout checks every one.

### 3.4 TikTok

See section 7.

### 3.5 History

Every check and batch is saved. From History you can reopen a result, export it, or delete it.

### 3.6 Settings

| Setting | Effect |
|---|---|
| **Reading depth** (quick, standard, thorough) | The main speed versus thoroughness switch; see section 5.1 |
| Page delay | Pause between page requests (0 to 3 seconds) |
| Scroll pages, open hidden sections, dismiss cookie banners, phone view | Browser behaviour while rendering JavaScript pages |
| Skip words / Extra paths | Words that make TillScout skip a page; additional addresses to try on every site |
| Use browser | Allow the hidden browser for pages that need JavaScript |
| Business profile options | Crawl size and time for the profile, the deeper trace |
| Remote computer | Route fetching through a registered computer (section 9) |
| Dwenlite account | Sign-in used only for the remote computer |
| Updates | Check and install updates; automatic updates on or off |
| Edit keywords / registry configuration / Open data folder | Open the editable files |

---

## 4. How a single check works

The engine (`src/engine.py`) runs these stages in order. Each stage is rule-based and every result carries its evidence.

1. **Find the website** (`find_website.py`). Web search for "company name official website"; candidates from known directories and social platforms are excluded; a result is accepted automatically only if its title names the whole company or every meaningful word of the name is in its address.
2. **Fetch pages politely** (`fetcher.py`). `robots.txt` is respected. Fetching uses one shared connection pool, a per-site politeness delay that grows if a site is slow or pushes back, up to three tries for timeouts and "busy" replies with growing waits, and honours `Retry-After`. A refusal (401, 403, 451) is never worked around.
3. **Discover pages** (`discover.py`). Home page, the most promising links, a second level, `sitemap.xml` (including sitemap indexes), `robots.txt` hints and the usual payment addresses (`/checkout`, `/how-to-pay`, `/faq`, `/delivery`, and similar). Meta-refresh and script redirects are followed. Same-site frames and script bundles are read too.
4. **Render JavaScript pages** (see section 5.2). A page that loads but is empty, or that answers with a bot check, is opened in the hidden browser.
5. **Read the page** (`signals.py`). See section 5.3 for each detector.
6. **Read pictures** (`ocr.py`), optional by depth. Banners, flyers and screenshots are read with RapidOCR on the local processor. Nothing is sent anywhere.
7. **Read linked documents**. PDFs (price lists, order forms) are read with `pypdf`.
8. **Match keywords and providers** (`extract.py`, `providers.py`, `score.py`). See section 5.4.
9. **Read the business's social pages** linked from its site (`socialpages.py`), public pages first.
10. **Verify the method** (`verify.py`). Store probes and the safe checkout check; see section 5.5.
11. **Tax facts, identifiers and review priority** (`compliance.py`); see section 5.6.
12. **Registrar General's register** (`registry.py`). The business name is searched at the ORC portal (section 5.7).
13. **Business profile** (`profile.py`, `crawl.py`, `network.py`, `registry.py`, `domaininfo.py`), when enabled.
14. **Compare with the last check** (`compare.py`).
15. **Save** to history and display.

---

## 5. Engine details

### 5.1 Reading depth

| | Quick | Standard | Thorough |
|---|---|---|---|
| Pages read (cap) | up to 15 | the "max pages" setting (default 40) | up to 1.5 times the setting, maximum 60 |
| Script bundles | no | yes | yes |
| Live network watching | no | yes | yes |
| Social pages | no | yes | yes |
| Store probes and checkout check | no | yes | yes |
| Banner/image reading | no | no | yes |
| Whole-page picture reading | no | no | yes |
| Hidden/extra pages | no | yes | yes |

### 5.2 Browser rendering

Used when the plain page is empty or blocked. Up to **three hidden browsers** work in parallel from one queue, each closing after 45 idle seconds. Features:

- images, fonts, video and tracking scripts are **not loaded** (most of a page's load time), except when a picture of the page is wanted;
- the page is read when it **stops changing** (text length and element count steady), not after fixed pauses;
- a slow page keeps what has loaded so far;
- the page is scrolled to trigger lazy content; accordions and tabs are opened; cookie banners dismissed; shadow DOM and same-site frames are included;
- **JSON data calls** the page makes for itself (product lists, prices, settings) are captured and read;
- a crashed browser is replaced and the page tried once more;
- a page rendered in the last ten minutes is served from memory.

### 5.3 Detectors (`signals.py`)

| Detector | What it reads |
|---|---|
| Structured data | schema.org `paymentAccepted`, JSON-LD, microdata |
| Logos | payment logo file names, alt text, icon classes (with guards against gift-card images and layout boxes) |
| Checkout markup | WooCommerce gateway inputs and similar |
| Code keys | public keys and widget calls: `pk_live_`, `FLWPUBK`, `PaystackPop.setup`, PayPal and Square scripts |
| Published details | mobile money numbers, USSD codes, merchant/paybill numbers, bank accounts (**digits are masked**, only the last four shown) |
| Wording | the keyword list, with **negation** ("we do not accept cash") and **gift card / voucher** exclusion handled at sentence level; ignored items are listed |
| Commerce facts | shop platform, add-to-cart or booking, order by WhatsApp or phone, delivery, prices and currencies, address, Ghana digital address, opening hours, maps, linked PDFs |
| Embedded text | words held in Next.js and Nuxt page data |
| Network and scripts | provider hosts contacted while the page loads; payment integrations in script files |
| Extra facts | badges, policies, apps, guest checkout, subscriptions, donations, deposits, quote-only, invoice terms, loyalty |
| Phone networks | Ghana numbers grouped by network (MTN, Telecel, AirtelTigo) |

If no method is stated, the channel can still be **inferred** from commerce facts, and is labelled as such.

### 5.4 Keywords, providers and scoring

- **Keywords** (`config/keywords.yaml`) are grouped into categories: Cards, Digital wallets, Mobile money, Bank transfer, Buy now pay later, Cash and physical, Invoice, Digital assets, Online checkout, Subscriptions and recurring, In-person card and POS. The "electronic" categories imply online; "Cash and physical" and "In-person card and POS" imply physical. You can edit your own copy from Settings.
- **Providers** (`config/providers.yaml`, 56 providers) are found two ways: named in the wording, or wired into the page's code (a script, frame or form is strong evidence; a plain link or logo is weaker).
- **Scoring** (`score.py`). Each distinct source page earns points by where it was found:

| Source | Points |
|---|---|
| The company's own website | 3 |
| Search result on the company's own domain | 2 |
| Search result from a third party | 1 |

Points add up per method: **4 or more = High**, **2 or 3 = Medium**, **below 2 = Low** confidence. Third-party search results are only kept when they clearly refer to the company.

### 5.5 Making sure of the method (`verify.py`)

"Inferred" used to be the end of the road. Now TillScout tries to confirm:

1. **Store probes**: Shopify (`/meta.json`, `/products.json`) and WooCommerce (`/wp-json/wc/store/v1/products`) publish their catalogue and currency openly. A live catalogue with prices confirms the business sells online.
2. **Checkout walk**: in the hidden browser, TillScout adds one item to the basket, opens the cart and checkout pages and reads the payment options listed there. It never types a detail and never presses pay or place order. A picture of the last page is saved.
3. **Certainty grading**:

| Level (per method) | Meaning |
|---|---|
| **Confirmed** | read from the live checkout, structured data, logos or the site's code |
| **Stated** | named in the business's own wording |
| **Reported by others** | only in search results |

| Level (whole verdict) | Meaning |
|---|---|
| **Confirmed** | at least one method is confirmed |
| **Confirmed (sells online)** | a live store was seen, but methods appear only at the final checkout step, which TillScout does not go beyond |
| **Stated** | the business names methods itself, not seen on a live checkout |
| **Not confirmed** | only the way the business describes itself points this way; the result says what to check by hand |

### 5.6 Compliance facts and review priority (`compliance.py`)

- **Tax facts**: TIN (letter plus 10 digits), VAT wording, company registration numbers and Ghana Post GPS codes published on the pages. A published TIN is shown with a note to **verify it with GRA**; TillScout does not check that the number is genuine.
- **Identifiers**: analytics and tag IDs, ad-pixel IDs, Paystack and Flutterwave public keys, Shopify store names, Telegram handles, Ghana phone numbers and email domains.
- **Linked sites**: in a list, sites that share a non-email identifier are grouped as "appear to share an operator".
- **Review priority**: a score from these signals:

| Signal | Effect |
|---|---|
| Trades towards Ghana (cedi prices, Ghana address, mobile money, `.gh` address, delivery in Ghana) | +1 (one sign) or +2 (several) |
| Takes payment online | +1 |
| Trades to Ghana, online, but shows **no tax number, VAT mention or registration number** | +2 |
| Channel certainty is Confirmed | +1 |
| Shares identifiers with other sites in the list | +1 |

**High** is 5 or more, **Medium** is 3 or 4, **Low** is below 3. This ranks where to look first; it is **not** a finding of non-compliance.

- **Evidence pictures**: saved to the `evidence` folder with the date, time and a SHA-256 fingerprint so a picture can later be shown to be unchanged.

### 5.7 Registrar General's register (`registry.py`)

TillScout uses the ORC portal's name search at `https://rgdonline.gegov.gov.gh/orc-app/` directly (a form with **Business Name** and a search type: Exact, Starts with, Ends with, Contains). It runs in the hidden browser, so the page's own security token and session are handled normally, and the full results table is read.

- **What the register returns**: the business **name** and **business type** only (Company Limited by Shares, Company Limited by Guarantee, Sole Proprietor, Subsidiary Business Name). It shows no registration number, date, address or directors.
- **Searches tried** (at most three, with a short pause between them): *starts with* the name without legal words (Ltd, Limited, Company, Ghana...); *exact* name plus "LIMITED"; then *contains* the most distinctive word.
- **Matching**: a match is counted as the same business only when the name is nearly identical (similarity 0.8 or more, ignoring legal words). Similar names are listed but marked as not the same business.
- **In the result**: a "Registrar General's register" card (name found, no close match, or not searched), a line in the review reasons, a column in the exports and a section in the case file. A site that trades to Ghana online and has no close name match gains a review point, with the reason stated.
- **Limits**: a name match proves the name is registered, not who is behind it. A business may be registered under a different name, or abroad. If the portal shows a security check, TillScout reports "needs a person" and does not try to get around it. Reading depth *quick* skips this check.
- **Configuration**: `config/registry.yaml` (Settings, Edit registry search).

---

## 6. Website list (bulk crawl)

### Input

Choose an Excel (`.xlsx`, `.xlsm`), CSV or plain text file. Each row can be:

- a **website** (`https://example.com/shop`, `www.example.com`),
- a **company name** (`Kofi Shop`),
- or both together (`Kofi Shop - kofishop.com`, or a name column and a website column).

Header names such as "Company", "Name", "Website" or "URL" are recognised. Email addresses are not mistaken for websites. Duplicates are merged and counted.

### What happens

1. **Names without a website are searched for.** Matches that clearly are the company are used; best guesses are marked **"check"** for the officer; names with no website are listed as **not found**.
2. For every website, the public **domain facts** are collected: registrar, registration and expiry dates, DNS, hosting, security certificate, and contacts the site publishes, with flags for things worth a look.
3. If **"Crawl each site for how it collects payment"** is ticked (it is by default), each site is read **exactly as a single check is**: same depth, page limit, browser use, delays, reading options, shop probes and checkout check.
4. Up to three sites are crawled at once. A site that fails is **tried once more at the end**.
5. Progress is saved as it goes. If the run is interrupted, the next run of the same list **continues where it stopped** and reuses finished sites.

### Output

- An **Overview** card: channel counts, how sure the verdicts are, review priorities, the most common methods, providers and shop platforms.
- **Sites that appear to share an operator**, grouped by shared identifiers.
- A row per site, sorted with the highest review priority first, each expandable to the full detail.
- A summary line: not reachable, websites not found, guessed websites to check, reused from an interrupted run, errors.
- **Export** to Excel or CSV, including columns for how sure, review priority and reasons, published tax numbers and linked sites.

Choose the **quick** reading depth in Settings for a faster pass on a large list.

**Already checked?** A site checked in the last 30 days (in the Crawler's list mode or the Website list) is not checked again: its saved result is reused and marked "Reused from the check on (date)". Untick the option on the list screen to check everything afresh. A single check of a website done in the last 7 days offers to open the saved result instead of repeating it.

---

## 7. TikTok mode

TillScout opens TikTok in its own browser profile, searches for Ghanaian businesses advertising there, reads each public profile, and reports who they are, how to reach them and how they take orders and payment.

### Behaviour on purpose

- It reads **public** profiles and posts only.
- It **never solves or bypasses** a security check or login. If TikTok shows a CAPTCHA, a login or a "too many requests" pause, TillScout alerts you (message, sound, window brought to the front), waits while you complete it yourself, slows down afterwards and carries on. After repeated stops it ends cleanly and keeps what it has.
- A "too many requests" pause is waited out automatically.

### Options

| Option | Purpose |
|---|---|
| Search phrases | Your own list, or the defaults |
| Search breadth | Standard, deep or wide: more phrase variants per search |
| Scroll depth | How far each search page is scrolled |
| Pace | Careful, normal or fast (waits are scaled) |
| Continue the last unfinished run | Resumes from `tiktok-checkpoint.json` |
| Skip accounts kept in earlier runs (on by default) | Every account already in your TikTok history, however old, is skipped and never opened again. If too few new ones turn up, TillScout searches **deeper** (scrolls further) and then **wider** (more phrases and hashtags) until it has enough new accounts, or says how many it found. New accounts are flagged "new in this run" |
| Follow links to Instagram, Facebook and other pages | See section 8 |
| Show the browser window | Visible mode for watching or for login |

A query starting with `#` searches that hashtag.

### What is read per account

Name, handle, bio, follower count, verified flag, link in bio, recent video captions and links, phones (grouped by network), emails, WhatsApp, payment mode (how orders are taken: DM, WhatsApp, delivery, cash on delivery, and so on), payment links, and the **link-in-bio page** contents (Linktree and similar sites are opened and read). When TikTok's page data is missing, a fallback reads the profile from the page itself. Accounts that fail to load are retried at the end, and a crashed browser is reopened.

Accounts are scored on Ghana evidence and business evidence, then sorted by score and followers. A website found in the bio is crawled for payment information as well.

### Export

Handle, page, name, followers, bio, link in bio, phones, emails, WhatsApp, Ghana and business evidence, confidence, searches, video links, payment mode, payment named, how it takes orders, payment links, phone networks, linked pages (with match confidence) and whether it is new.

---

## 8. Social pages (Instagram, Facebook, X, YouTube, LinkedIn, Telegram and others)

(`socialpages.py`)

- **Where links come from**: a TikTok bio and link-in-bio page, a business's website, and, for Instagram and Facebook, unlinked pages with the same handle (these are dropped unless they match the business).
- **Public first**: the public page is read for name, followers and posts counts, bio, category, location, contact details and website. Telegram uses its public channel view.
- **If a page needs a login**: a TillScout browser window opens (a separate profile that is yours) and waits for **you** to sign in or clear a check; then it continues. TillScout never types credentials or answers checks.
- **Match confidence**: each page is compared with the business using shared phone or WhatsApp numbers, email, website, handle, name words, and "is linked from the account itself". Weak or unrelated pages are dropped.
- **Payment cues** in the bio and posts are read (orders by DM, prices, delivery, mobile money mentions) and merged into the finding.

Instagram and Facebook show little without a login. Results from a signed-in window depend on you logging in.

---

## 9. Remote computer (optional)

Some networks block the sites TillScout needs. A computer registered in the officer's **Dwenlite account** (for example "SAM") can act as TillScout's way out to the web.

- **Settings, Dwenlite account**: sign in. The sign-in is used **only** to reach that computer.
- **Remote mode**: *off*, *auto* (switch to the remote computer after repeated network failures) or *always*.
- TillScout shows how many pages were fetched through the remote computer.

When a remote computer is in use, the local browser features (checkout walk, pictures, social login windows) are not used.

---

## 10. Exports and reports

| Output | Format |
|---|---|
| Single check | Excel (Summary, Evidence, Sources and further sheets) or CSV |
| Website list | Excel or CSV |
| TikTok batch | Excel or CSV |
| Prospect | Word report per entity (from the template), Excel roll-up, weekly Word report |

Spreadsheet exports are made **formula-safe**: cells beginning with `=`, `+`, `-` or `@` are prefixed so they cannot run as formulas.

---

## 11. Architecture

### 11.1 Technology

| Layer | Choice |
|---|---|
| Window | PyWebView around Edge WebView2 |
| Front end | Plain HTML, CSS and JavaScript in `ui/`; no frameworks; works offline |
| Back end | Python 3.12 |
| Pages | httpx, BeautifulSoup, lxml |
| Hidden browser | Playwright (Edge or Chrome already on the PC) |
| Search | `ddgs` |
| Domains and DNS | tldextract, dnspython |
| Reading pictures | RapidOCR (onnxruntime), Pillow, numpy |
| PDFs | pypdf |
| Reports | openpyxl (Excel), python-docx (Word) |
| History | SQLite |
| Packaging | PyInstaller one-file exe; Inno Setup installer; GitHub Actions |

### 11.2 Source map

| File | Responsibility |
|---|---|
| `app.py` | Window, the API exposed to the front end, background workers, self-test |
| `src/engine.py` | The single-check pipeline |
| `src/fetcher.py` | Polite fetching, hidden browsers, checkout walk, remote relay |
| `src/discover.py`, `find_website.py` | Page discovery, finding the official website |
| `src/signals.py`, `extract.py`, `providers.py`, `score.py` | Detectors, keywords, providers, scoring |
| `src/verify.py`, `compliance.py` | Certainty grading, store probes, tax facts, identifiers, review priority |
| `src/ocr.py` | Reading text from pictures |
| `src/socialpages.py`, `social.py`, `tiktok.py` | Social pages, link-in-bio, TikTok mode |
| `src/bulk.py` | Website lists: reading entries, resolving names, resuming, overview |
| `src/profile.py`, `crawl.py`, `network.py`, `registry.py`, `domaininfo.py` | Business profile, residency, Registrar General search, domain facts |
| `src/prospect.py`, `access.py`, `appstore.py`, `report_docx.py` | Prospect reports |
| `src/compare.py` | Changes since the last check |
| `src/export.py`, `storage.py`, `settings.py`, `paths.py` | Exports, history, settings, locations |
| `src/remote.py`, `account.py` | Remote computer through the Dwenlite account |
| `src/updater.py`, `windowstate.py` | Self-update, window position |
| `config/` | `keywords.yaml`, `providers.yaml`, `registry.yaml`, the prospect Word template |
| `ui/` | The screens |
| `tests/` | Offline test suite |

### 11.3 Build and release

Every push to the `desktop-app` branch (except documentation-only changes) triggers the **build-windows** workflow on GitHub Actions:

1. Version is stamped as `MAJOR.MINOR.<run number>`.
2. The test suite runs.
3. PyInstaller builds `TillScout.exe`; the packaged exe is **self-tested** (`app.py --selftest`: libraries load, files are bundled, the engine and the picture reader work). A failing self-test blocks the release.
4. Inno Setup builds the installer.
5. A GitHub Release is published with `TillScout.exe`, `TillScout-Setup.exe` and `SHA256SUMS.txt`.

A build takes about 7 to 8 minutes.

---

## 12. Privacy, ethics and limits

- Public information only; no logins are used or stored for the sites investigated.
- Bank and mobile-money numbers published by a business are **masked** in findings (last four digits shown).
- TikTok, Instagram and Facebook login windows use separate browser profiles; credentials are typed by the officer, never by TillScout.
- The Dwenlite sign-in is stored locally and used only for the remote computer.
- No captcha solving, no impersonation, no workaround for a site's refusal.

### Known limits

- Sites behind a login, a bot check or a regional block give limited results and are flagged for a manual check.
- Payment methods are often shown only at the last checkout step (after personal details are entered). TillScout stops before that, so some shops can only be graded **Confirmed (sells online)**.
- Instagram and Facebook reveal little without a login.
- Review priority is a guide for ordering work, not a compliance finding. Published tax numbers are not verified by TillScout.
- A name search can pick the wrong business; guesses are marked "check".
- Results reflect the page at the time of the check; use **changes since the last check** and the saved checkout pictures to track change.

---

## 13. Running from source and testing

```bash
python -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements.txt
playwright install chromium        # only on machines without Edge or Chrome
python app.py                      # desktop app
python main.py                     # command-line version
python -m pytest -q                # offline test suite
python app.py --selftest           # the packaged self-test
```

The tests run without any network access (a test fixture blocks script-bundle fetching, live network watching and the checkout walk).

---

## 14. Quick-start workflow for an officer

1. **One company**: Crawler, type the name, confirm the website, read the *Review priority* and *How sure is this?* cards, open the methods to see the evidence, export.
2. **Many companies**: Website list, choose the file (names, websites or both), keep the payment crawl ticked, start, read the *Overview*, work down the list from the highest priority, export.
3. **Social sellers**: TikTok, choose phrases and pace, start, complete any check TillScout asks you to, review kept accounts and their linked pages, export.
4. **Non-resident sellers**: Prospects, choose the entity file, generate the reports.
5. **Re-check later**: run the same site again; the result shows what changed.

---

## 15. Glossary

| Term | Meaning |
|---|---|
| Channel | Online, Physical, Both or Undetermined |
| PSP | Payment service provider (Paystack, Flutterwave, Stripe and so on) |
| Certainty | How well supported a finding is: Confirmed, Stated, Reported by others, Not confirmed |
| Confidence | Points-based rating (High, Medium, Low) from how many and which kinds of sources agree |
| Review priority | Rule-based ordering of which sites to examine first |
| Checkout walk | Adding one item to a basket and reading the cart and checkout pages without buying |
| Evidence picture | Saved screenshot with date, time and SHA-256 |
| Link-in-bio | A page (for example Linktree) that lists a social account's links |
| Checkpoint | Saved progress that lets an interrupted list or TikTok run continue |


## E-commerce crawling (marketplaces)

The **E-commerce** menu finds sellers on marketplaces such as Jiji, Jumia and Tonaton, for officers looking for businesses that trade online at scale but may not be registered.

**How it works**
1. Choose the platforms and the searches (products, trades, "wholesale", "supplier"; breadth can add Accra, Kumasi and other cities).
2. TillScout opens each search page in its own hidden browser, opens the adverts, and works out who is selling each one.
3. It reads each new seller's public page: how long on the platform, platform verification, number of adverts, phone and WhatsApp numbers shown, website and social pages, and any TIN, registration or VAT number shown.
4. It looks the seller's name up in the Registrar General's register (trying the shop's own name and variants).
5. Each seller gets a **lead priority** (High, Medium, Low) from visible rules, and every reason is listed: no match in the register, number of adverts, bulk or wholesale wording, years on the platform, no website, no tax number shown, a phone to trade by, a personal-style name. Official stores, platform-verified sellers and sellers that publish a TIN count against.
6. Sellers sharing a phone, WhatsApp number, website or name are grouped as one operator across platforms.

**What it will not do.** It reads public pages only. It never logs in, never answers a security check (a person does that in the window that opens, and it carries on afterwards), never presses "show contact", and leaves a platform alone if it refuses a request (HTTP 401, 403, 429 or 451). The priority is a guide to where to look first and not a finding: the register lists names and types only, and a seller can be registered under another name.

**Repeats.** Sellers found in earlier runs are skipped (untick to include them), so each run shows new sellers. A run that was interrupted can be continued. Results are saved under "Earlier runs" and exported to Excel or CSV with the reasons, register result, contacts and sample adverts.

**Setting up a platform.** Platforms are listed in `config/marketplaces.yaml` (Edit marketplace pages): a search address, and patterns for advert links and seller links. These patterns were written from how the sites are known to be laid out and were not checked against the live sites during the build, so adjust them if a platform returns nothing.

**Which browser opens.** Like TikTok and the page crawls, the E-commerce crawl opens every marketplace page in the browser of the computer chosen in Settings (Dwenlite, for example the cogni server). If none is chosen, it uses this PC's browser. A check shown on that computer is left for a person there to complete, and the crawl carries on afterwards. The remote agent reports each page's text and up to 150 links and drops addresses longer than 80 characters, so a very long advert link may be missed there.

**More on each seller.**
- *Goods*: the kinds of goods a seller deals in (building materials, electronics, fashion and so on), worked out from its advert titles and the searches that found it.
- *Adverts add up to*: the typical advert price multiplied by the number of adverts, in cedis. It is a rough size indicator, not turnover or stock, and adds a point to the lead priority above GH₵ 100,000.
- *Also seen in*: the same phone, WhatsApp number or website found in your TikTok runs, Website lists or Crawler lists. This ties a marketplace seller to an account or site you already have, and adds a point to the lead priority.
- *Since the last run*: when a seller is checked again (untick "Skip sellers already found"), the change in its number of adverts and whether it has since appeared in the register.
- *Your status and note*: mark each seller New, To review, Visited or Not relevant, with a note. These are kept on this PC, can be filtered, appear in the export, and a seller marked Not relevant is skipped in later runs.
