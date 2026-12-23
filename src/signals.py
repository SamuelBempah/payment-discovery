"""Rule-based reading of a web page beyond its visible words. Every finding shows the exact text, tag or code it came from, so an officer can check it.

What it looks at, per page:
  structured data   schema.org JSON-LD and microdata (paymentAccepted, acceptedPaymentMethod, price currency)
  payment logos     <img>, <svg>, <picture> and icon-font classes (visa.svg, fa-cc-mastercard, "mtn-momo.png")
  checkout markup   WooCommerce gateway buttons (name="payment_method" value="cod"), Shopify/Magento/OpenCart/PrestaShop
  code keys         public keys and widget calls that only a working integration carries (pk_live_, FLWPUBK-, PaystackPop.setup)
  numbers           mobile money numbers, USSD codes, merchant / till / paybill numbers, bank account details (masked)
  wording           the keyword list, now with negation handling ("we do not accept cash" is not evidence of cash)
  commerce facts    shop platform, cart and checkout, prices and currencies, delivery and pick-up, order by WhatsApp or phone,
                    shop address, GPS digital address, opening hours, map embeds, price lists and order forms (PDF)
and it reports its coverage (pages, images, scripts, forms and structured blocks read), so "nothing found" says what was checked.
"""
import json
import re

from bs4 import BeautifulSoup

from .extract import page_text
from .score import POINTS

POINTS.setdefault("structured data", 4)
POINTS.setdefault("payment logo", 3)
POINTS.setdefault("page code (integration)", 4)
POINTS.setdefault("published details", 4)

# ---------------------------------------------------------------- what a token means
# (token regex on file names, alt text and class names) -> (category, term)
LOGO_TOKENS = [
    (r"visa(?!ge)", "Cards", "Visa"),
    (r"master[-_ ]?card|mastercard|\bmc[-_]?logo", "Cards", "Mastercard"),
    (r"american[-_ ]?express|\bamex\b", "Cards", "American Express"),
    (r"\bverve\b", "Cards", "Verve"),
    (r"\bmaestro\b", "Cards", "Maestro"),
    (r"union[-_ ]?pay", "Cards", "UnionPay"),
    (r"\bjcb\b", "Cards", "JCB"),
    (r"diners", "Cards", "Diners Club"),
    (r"discover[-_ ]?card|cc-discover", "Cards", "Discover"),
    (r"apple[-_ ]?pay|applepay", "Digital wallets", "Apple Pay"),
    (r"google[-_ ]?pay|gpay|g-pay", "Digital wallets", "Google Pay"),
    (r"samsung[-_ ]?pay", "Digital wallets", "Samsung Pay"),
    (r"paypal", "Digital wallets", "PayPal"),
    (r"amazon[-_ ]?pay", "Digital wallets", "Amazon Pay"),
    (r"\bmtn\b.*(momo|mobile)|momo|mobile[-_ ]?money|\bmtn[-_ ]?money", "Mobile money", "MTN MoMo"),
    (r"vodafone[-_ ]?cash|telecel[-_ ]?cash|telecel", "Mobile money", "Telecel Cash"),
    (r"airtel[-_ ]?tigo|at[-_ ]?money|airteltigo", "Mobile money", "AirtelTigo Money"),
    (r"m-?pesa", "Mobile money", "M-Pesa"),
    (r"orange[-_ ]?money", "Mobile money", "Orange Money"),
    (r"cash[-_ ]?on[-_ ]?delivery|\bcod\b|pay[-_ ]?on[-_ ]?delivery", "Cash and physical", "cash on delivery"),
    (r"bank[-_ ]?transfer|wire[-_ ]?transfer", "Bank transfer", "bank transfer"),
    (r"klarna", "Buy now pay later", "Klarna"),
    (r"afterpay|clearpay", "Buy now pay later", "Afterpay"),
    (r"\baffirm\b", "Buy now pay later", "Affirm"),
    (r"bitcoin|\bbtc\b|crypto|ethereum|usdt|tether", "Digital assets", "cryptocurrency"),
]
LOGO_HINT = re.compile(r"pay|card|logo|badge|icon|cc-|checkout|secure|accept|momo|wallet|bank|gateway|footer", re.I)

# WooCommerce lists each payment gateway as <input name="payment_method" value="...">
WOO_GATEWAYS = {
    "cod": ("Cash and physical", "cash on delivery"), "bacs": ("Bank transfer", "bank transfer"),
    "cheque": ("Cash and physical", "cheque"), "paypal": ("Digital wallets", "PayPal"), "ppcp-gateway": ("Digital wallets", "PayPal"),
    "stripe": ("Cards", "Stripe card payment"), "paystack": ("Cards", "Paystack"), "flutterwave": ("Cards", "Flutterwave"),
    "hubtel": ("Mobile money", "Hubtel"), "mtn": ("Mobile money", "MTN MoMo"), "momo": ("Mobile money", "MoMo"),
    "expresspay": ("Mobile money", "ExpressPay"), "slydepay": ("Mobile money", "Slydepay"), "razorpay": ("Cards", "Razorpay"),
    "square": ("Cards", "Square"), "mpesa": ("Mobile money", "M-Pesa"), "klarna": ("Buy now pay later", "Klarna"),
}

# keys and widget calls that only appear where an integration really exists: (regex, provider, detail)
CODE_KEYS = [
    (r"\bpk_live_[A-Za-z0-9]{10,}", "Stripe or Paystack", "a live public key (pk_live_…) is in the page code"),
    (r"\bFLWPUBK-[A-Za-z0-9\-]{8,}|\bFLWPUBK_TEST", "Flutterwave", "a Flutterwave public key (FLWPUBK) is in the page code"),
    (r"PaystackPop\.setup|new\s+PaystackPop|paystack\.com/(?:inline|v1)", "Paystack", "the Paystack checkout widget is called by the page"),
    (r"FlutterwaveCheckout\s*\(", "Flutterwave", "the Flutterwave checkout widget is called by the page"),
    (r"\bStripe\s*\(\s*['\"]pk_", "Stripe", "Stripe.js is started with a public key"),
    (r"paypal\.Buttons\s*\(|paypal\.com/sdk/js", "PayPal", "the PayPal button script is loaded"),
    (r"\brzp_live_[A-Za-z0-9]{8,}|checkout\.razorpay\.com", "Razorpay", "the Razorpay checkout is loaded"),
    (r"\bsq0idp-[A-Za-z0-9_\-]{10,}|squarecdn\.com|web\.squarecdn", "Square", "Square's web payments script is loaded"),
    (r"hubtel\.com/[\w/]*checkout|checkout\.hubtel|hubtelcheckout", "Hubtel", "the Hubtel checkout is called by the page"),
    (r"expresspaygh\.com/api|expressPay", "ExpressPay", "ExpressPay's checkout is called by the page"),
    (r"checkout\.shopify\.com|cdn\.shopify\.com/shopifycloud/shop-js", "Shopify Payments", "Shopify's checkout is loaded"),
    (r"js\.braintreegateway\.com|braintree\.client", "Braintree", "Braintree's client script is loaded"),
    (r"secure\.adyen|checkoutshopper-live\.adyen", "Adyen", "Adyen's checkout is loaded"),
    (r"payu\.in|secure\.payu|payumoney", "PayU", "PayU's checkout is loaded"),
]

PLATFORMS = [
    ("WooCommerce", r"woocommerce|wc-ajax|wp-content/plugins/woocommerce|wc_add_to_cart"),
    ("Shopify", r"cdn\.shopify\.com|myshopify\.com|Shopify\.theme|shopify-section"),
    ("Magento", r"Magento_|mage-cache|/static/version\d+/frontend/|magento"),
    ("OpenCart", r"route=checkout/|catalog/view/theme|opencart"),
    ("PrestaShop", r"prestashop|/modules/ps_|id_product_attribute"),
    ("BigCommerce", r"bigcommerce\.com|cdn11\.bigcommerce"),
    ("Wix Stores", r"wixstores|static\.wixstatic\.com.*store|wix-ecommerce"),
    ("Squarespace Commerce", r"squarespace-commerce|static1\.squarespace\.com.*commerce|sqs-add-to-cart"),
    ("Jumia/Kasapa-style marketplace", r"jumia|kasapa"),
    ("WordPress (no shop plugin seen)", r"wp-content|wp-includes"),
    ("Webflow", r"webflow\.com|w-commerce"),
    ("Ecwid", r"ecwid\.com|Ecwid\."),
]

CURRENCIES = [("GHS", r"GH[\u20b5S]|GHS|\u20b5|cedi", "Ghana cedi"), ("USD", r"US\s?\$|USD", "US dollar"), ("EUR", r"\u20ac|EUR\b", "euro"),
              ("GBP", r"\u00a3|GBP", "pound sterling"), ("NGN", r"\u20a6|NGN", "naira")]
PRICE = re.compile(r"(?:GH[\u20b5S]|GHS|\u20b5|US\s?\$|\$|\u20ac|\u00a3|\u20a6)\s?\d[\d,]*(?:\.\d{1,2})?|\d[\d,]*(?:\.\d{1,2})?\s?(?:GHS|cedis?|USD)\b", re.I)

NEGATION = re.compile(r"(?:\bdo(?:es)? not\b|\bdon'?t\b|\bdoesn'?t\b|\bno\b|\bnot\b|\bnever\b|\bcannot\b|\bcan'?t\b|\bunable to\b|\bwithout\b|\bno longer\b|"
                      r"\bstopped\b|\bnot accept|\bnor\b|\bsorry\b)", re.I)
GIFT = re.compile(r"gift[\s-]?(?:card|voucher|certificate)|voucher|loyalty|store credit|coupon", re.I)

GH_MOBILE = re.compile(r"(?<!\d)(?:\+?233|0)\s?-?(2[0-9]|5[0-9])\s?-?(\d{3})\s?-?(\d{4})(?!\d)")
NETWORKS = {"24": "MTN", "54": "MTN", "55": "MTN", "59": "MTN", "25": "MTN", "53": "MTN",
            "20": "Telecel", "50": "Telecel", "26": "AirtelTigo", "56": "AirtelTigo", "27": "AirtelTigo", "57": "AirtelTigo"}
PAY_CONTEXT = re.compile(r"pay|momo|mobile money|merchant|send (?:money|payment)|transfer|deposit|account|till|paybill|ussd|dial", re.I)
USSD = re.compile(r"\*\d{2,4}(?:\*[\w]{1,12}){0,5}#")
MERCHANT = re.compile(r"(merchant\s*(?:id|code|number|no\.?)|till\s*(?:number|no\.?)|pay\s?bill(?:\s*number)?|business\s*number)\s*[:\-]?\s*(\d{4,10})", re.I)
BANK_NAMES = ("GCB", "Ecobank", "Stanbic", "Absa", "Fidelity", "CalBank", "Cal Bank", "Zenith", "Access Bank", "UBA", "Republic Bank", "ADB",
              "Agricultural Development Bank", "Standard Chartered", "First National Bank", "FNB", "Prudential", "Societe Generale",
              "SG Ghana", "Consolidated Bank", "CBG", "OmniBSIC", "GTBank", "Guaranty Trust", "First Atlantic", "Bank of Africa",
              "National Investment Bank", "NIB", "Universal Merchant Bank", "UMB", "Zenith Bank", "First Bank")
BANK_ACCOUNT = re.compile(r"(account\s*(?:no\.?|number|#)|acc(?:ount)?\.?\s*no\.?|a/c)\s*[:\-]?\s*([0-9][0-9\s\-]{8,18}[0-9])", re.I)
GPS_ADDRESS = re.compile(r"\b[A-Z]{2}-\d{3,4}-\d{3,4}\b")
HOURS = re.compile(r"(?:open(?:ing)?\s*(?:hours|times)|business hours|mon(?:day)?\s*[-\u2013to]+\s*(?:fri|sat|sun)[a-z]*\s*[:,]?\s*\d)", re.I)
ADDRESS = re.compile(r"(?:P\.?\s?O\.?\s?Box\s*\d+|\b(?:street|road|avenue|junction|circle|market|mall|plaza|opposite|near|behind|beside|osu|accra|kumasi|tema|takoradi|tamale)\b)", re.I)

ONLINE_ORDER = (
    ("Add to cart or basket", r"add to (?:cart|basket|bag)|add_to_cart|add-to-cart"),
    ("Buy now button", r"buy now|buy_now|buy-now"),
    ("Checkout", r"\bcheckout\b|/checkout|proceed to checkout"),
    ("Online order form", r"order online|place (?:an )?order|order now|online order"),
    ("Online booking", r"book (?:now|online|a (?:room|table|ticket|seat|session|service))|reserve (?:now|online)|booking engine|/booking"),
    ("Online payment wording", r"pay online|online payment|pay now|pay securely|secure payment|payment link"),
    ("Account sign-up and login", r"create (?:an )?account|sign up|log ?in|my account"),
    ("Subscription or plan", r"subscribe|subscription|per month|/month|monthly plan|annual plan|pricing plan"),
    ("Download or digital delivery", r"instant download|download now|digital (?:product|delivery)|e-?books?"),
)
PHYSICAL = (
    ("Visit or walk-in wording", r"visit us|walk[- ]?in|come (?:to|and see) us|our (?:shop|store|showroom|office|branch(?:es)?|outlets?)|find us at|store locator"),
    ("In-person service", r"in[- ]?person|on[- ]?site|onsite|face[- ]to[- ]face|classroom|on campus"),
    ("Pay at the premises", r"pay (?:at|in) (?:the )?(?:office|store|shop|counter|branch|premises|reception)|pay in person|pay on arrival|pay at pick[- ]?up|cash payment"),
    ("Pick-up", r"pick[- ]?up|collect(?:ion)? (?:in|from) (?:store|shop)|click (?:and|&) collect"),
)
DELIVERY = re.compile(r"deliver(?:y|ies|ed)?\b|shipping|courier|dispatch|we ship|nationwide", re.I)
ORDER_CHANNELS = (
    ("WhatsApp", r"wa\.me/|api\.whatsapp\.com|whatsapp\.com/send|chat\.whatsapp|order (?:via|on|through|by) whatsapp|whatsapp (?:us|to order|order)"),
    ("Phone order", r"call (?:us )?to order|order by (?:phone|call)|phone orders?|call now"),
    ("Email order or quote", r"request (?:a )?quote|get (?:a )?quote|email (?:us )?(?:your|to) order|order by email"),
    ("Instagram or Facebook shop", r"instagram\.com/[\w.]+|facebook\.com/(?:shops|marketplace)|dm (?:us )?to order|order (?:via|on) (?:instagram|facebook|dm)"),
    ("Telegram", r"t\.me/"),
)


def _norm_space(text):
    return " ".join(str(text or "").split())


def _quote(text, start, end, pad=70):
    return _norm_space(text[max(0, start - pad):min(len(text), end + pad)])[:240]


def negated(text, start):
    """True when a negation sits in the same sentence just before position `start` ("we do not accept cash")."""
    lead = text[max(0, start - 60):start]
    sentence = re.split(r"[.;!?\n]", lead)[-1]
    return bool(NEGATION.search(sentence))


def _terms(token):
    return [(cat, term) for pattern, cat, term in LOGO_TOKENS if re.search(pattern, token, re.I)]


# ---------------------------------------------------------------- the detectors (each returns evidence rows)
LONG_DIGITS = re.compile(r"(?<!\d)(\d{9,})(?!\d)")


def mask_digits(text):
    """Long digit runs (phone and account numbers) are shown with all but the last four hidden."""
    return LONG_DIGITS.sub(lambda m: "*" * (len(m.group(1)) - 4) + m.group(1)[-4:], text)


def _row(page, category, term, quote, label, how):
    return {"category": category, "term": term, "page": page["url"], "quote": mask_digits(quote)[:240], "source": page["source"],
            "label": label, "how": how}


def structured_data(page, soup):
    out, blocks = [], 0
    docs = []
    for tag in soup.find_all("script", attrs={"type": re.compile(r"ld\+json", re.I)}):
        blocks += 1
        try:
            docs.append(json.loads(tag.string or tag.get_text() or "null"))
        except ValueError:
            continue

    def walk(node):
        if isinstance(node, dict):
            for key, value in node.items():
                lowered = key.lower()
                if lowered in ("paymentaccepted", "acceptedpaymentmethod", "paymentmethod", "paymentmethodtype"):
                    values = value if isinstance(value, list) else [value]
                    for item in values:
                        text = item.get("name", "") if isinstance(item, dict) else str(item)
                        for category, term in _terms(text.replace("http://purl.org/goodrelations/v1#", "").replace("http://schema.org/", "")) or []:
                            out.append(_row(page, category, term, f'{key}: {text}'[:200], "structured data", "structured data"))
                        low = text.lower()
                        if re.search(r"\bcash\b|goodrelations/v1#cash|cod\b", low):
                            out.append(_row(page, "Cash and physical", "cash", f"{key}: {text}"[:200], "structured data", "structured data"))
                        if re.search(r"invoice", low):
                            out.append(_row(page, "Invoice", "invoice", f"{key}: {text}"[:200], "structured data", "structured data"))
                        if re.search(r"banktransfer|bank transfer|wire", low):
                            out.append(_row(page, "Bank transfer", "bank transfer", f"{key}: {text}"[:200], "structured data", "structured data"))
                        if re.search(r"creditcard|debitcard|credit card|debit card|card", low):
                            out.append(_row(page, "Cards", "credit card", f"{key}: {text}"[:200], "structured data", "structured data"))
                else:
                    walk(value)
        elif isinstance(node, list):
            for item in node:
                walk(item)
    for doc in docs:
        walk(doc)
    for node in soup.find_all(attrs={"itemprop": re.compile(r"payment(accepted|method)", re.I)}):
        text = node.get("content") or node.get_text(" ", strip=True)
        blocks += 1
        for category, term in _terms(text):
            out.append(_row(page, category, term, f"itemprop: {text}"[:200], "structured data", "structured data"))
    return out, blocks


def logos(page, soup):
    out, seen, images = [], set(), 0
    for tag in soup.find_all(["img", "source", "svg", "use", "picture", "i", "span", "li", "a", "div"]):
        tokens = []
        for attr in ("src", "data-src", "data-lazy-src", "srcset", "href", "xlink:href", "alt", "title", "aria-label", "data-icon", "data-payment"):
            value = tag.get(attr)
            if isinstance(value, str) and value:
                tokens.append(value.rsplit("/", 1)[-1] if attr in ("src", "data-src", "data-lazy-src", "href", "xlink:href") else value)
        classes = tag.get("class")
        if classes:
            tokens.append(" ".join(classes))
        if tag.name in ("img", "source", "svg", "use", "picture"):
            images += 1
        joined = " ".join(tokens)
        if not joined:
            continue
        is_image = tag.name in ("img", "source", "svg", "use", "picture", "i")
        # a bare word like "visa" on a layout box is not enough: it must be an image or icon, or sit in something named for payment
        if not is_image and not LOGO_HINT.search(joined):
            continue
        if GIFT.search(joined):
            continue
        for category, term in _terms(joined):
            if (category, term) in seen:
                continue
            seen.add((category, term))
            out.append(_row(page, category, term, f"payment logo or icon on the page: {_norm_space(joined)[:120]}", "payment logo", "logo"))
    return out, images


def checkout_markup(page, soup, raw):
    out = []
    for inp in soup.find_all("input", attrs={"name": re.compile(r"payment[_-]?method", re.I)}):
        value = str(inp.get("value", "")).lower()
        for gateway, (category, term) in WOO_GATEWAYS.items():
            if gateway in value:
                label = inp.find_next("label")
                said = _norm_space(label.get_text(" ", strip=True))[:80] if label else value
                out.append(_row(page, category, term, f"checkout option: {said} (payment_method = {value})", "structured data", "checkout"))
                break
    for label in soup.select("li[class*=payment_method], div[class*=payment_method], .wc_payment_method"):
        classes = " ".join(label.get("class", []))
        for gateway, (category, term) in WOO_GATEWAYS.items():
            if f"payment_method_{gateway}" in classes:
                out.append(_row(page, category, term, f"checkout option: {_norm_space(label.get_text(' ', strip=True))[:80]}", "structured data", "checkout"))
                break
    return out


def code_keys(page, raw):
    found = []
    for pattern, provider, detail in CODE_KEYS:
        match = re.search(pattern, raw)
        if match:
            found.append({"provider": provider, "how": "page code", "page": page["url"], "source": page["source"],
                          "detail": detail, "label": "page code (integration)", "term": provider})
    return found


def published_details(page, text):
    """Mobile money numbers, USSD codes, merchant numbers and bank account details written on the page (account numbers are masked)."""
    out = []
    for match in GH_MOBILE.finditer(text):
        context = text[max(0, match.start() - 90):match.end() + 60]
        if PAY_CONTEXT.search(context) and not negated(text, match.start()):
            network = NETWORKS.get(match.group(1), "")
            term = f"{network} MoMo number" if network and re.search(r"momo|mobile money|merchant", context, re.I) else "mobile money number"
            masked = match.group(0)[:-4] + "****"
            out.append(_row(page, "Mobile money", term, _norm_space(context).replace(match.group(0), masked)[:240], "published details", "number"))
            break
    for match in USSD.finditer(text):
        context = text[max(0, match.start() - 80):match.end() + 40]
        if PAY_CONTEXT.search(context):
            out.append(_row(page, "Mobile money", "USSD payment code", _quote(text, match.start(), match.end()), "published details", "number"))
            break
    for match in MERCHANT.finditer(text):
        out.append(_row(page, "Mobile money", match.group(1).title().strip(), _quote(text, match.start(), match.end()), "published details", "number"))
        break
    for match in BANK_ACCOUNT.finditer(text):
        digits = re.sub(r"\D", "", match.group(2))
        if len(digits) < 8:
            continue
        context = text[max(0, match.start() - 120):match.end() + 80]
        bank = next((b for b in BANK_NAMES if re.search(r"(?<!\w)" + re.escape(b) + r"(?!\w)", context)), "")
        shown = _norm_space(context).replace(match.group(2), "*" * (len(digits) - 4) + digits[-4:])
        out.append(_row(page, "Bank transfer", f"bank account details{' (' + bank + ')' if bank else ''}", shown[:240], "published details", "number"))
        break
    return out


def wording(page, text, keywords):
    """The keyword list, with negation and gift-card handling. Returns (evidence, ignored)."""
    out, ignored = [], []
    for category, terms in keywords.items():
        for term in terms:
            hit = None
            for match in re.finditer(r"(?<!\w)" + re.escape(term) + r"(?!\w)", text, flags=re.IGNORECASE):
                before = re.split(r"[.;!?\n]", text[max(0, match.start() - 60):match.start()])[-1]
                after = re.split(r"[.;!?\n]", text[match.end():match.end() + 40])[0]
                context = before + match.group(0) + after
                if GIFT.search(context) and category in ("Cards", "Cash and physical", "Digital wallets"):
                    ignored.append({"term": term, "page": page["url"], "why": "gift card, voucher or loyalty wording", "quote": _norm_space(context)})
                    continue
                if negated(text, match.start()):
                    ignored.append({"term": term, "page": page["url"], "why": "the sentence says it is not accepted", "quote": _norm_space(context)})
                    continue
                hit = match
                break
            if hit:
                out.append({"category": category, "term": term, "page": page["url"], "quote": mask_digits(_quote(text, hit.start(), hit.end(), 80)),
                            "source": page["source"], "label": None, "how": "wording"})
    return out, ignored


def commerce_facts(page, soup, raw, text):
    facts = {"platform": "", "online": [], "physical": [], "channels": [], "delivery": False, "documents": [], "prices": 0,
             "currencies": [], "address": [], "hours": False, "map": False}
    for name, pattern in PLATFORMS:
        if re.search(pattern, raw, re.I):
            if name.startswith("WordPress") and facts["platform"]:
                continue
            facts["platform"] = name
            if not name.startswith("WordPress"):
                break
    lower = (text + " " + " ".join(str(a.get("href", "")) for a in soup.find_all("a"))).lower()
    for label, pattern in ONLINE_ORDER:
        match = re.search(pattern, lower)
        if match:
            facts["online"].append({"what": label, "quote": _quote(lower, match.start(), match.end(), 50), "page": page["url"]})
    for label, pattern in PHYSICAL:
        match = re.search(pattern, lower)
        if match:
            facts["physical"].append({"what": label, "quote": _quote(lower, match.start(), match.end(), 50), "page": page["url"]})
    blob = lower + " " + raw.lower()[:200000]
    for label, pattern in ORDER_CHANNELS:
        match = re.search(pattern, blob)
        if match:
            facts["channels"].append({"what": label, "quote": _quote(blob, match.start(), match.end(), 40), "page": page["url"]})
    facts["delivery"] = bool(DELIVERY.search(text))
    prices = PRICE.findall(text)
    facts["prices"] = len(prices)
    for code, pattern, name in CURRENCIES:
        if len(re.findall(pattern, text, re.I)) >= 1 and prices:
            facts["currencies"].append(code)
    for match in GPS_ADDRESS.finditer(text):
        facts["address"].append("GPS digital address " + match.group(0))
        break
    for match in ADDRESS.finditer(text):
        context = _quote(text, match.start(), match.end(), 40)
        if re.search(r"\d|box|street|road|avenue|junction|circle|opposite|near|behind|beside|market|mall|plaza", context, re.I):
            facts["address"].append(context)
            break
    facts["hours"] = bool(HOURS.search(text))
    facts["map"] = bool(re.search(r"google\.com/maps|maps\.google|goo\.gl/maps|maps\.app\.goo\.gl|openstreetmap\.org|mapbox", raw, re.I))
    for a in soup.find_all("a", href=True):
        href = a["href"].split("?")[0].lower()
        if href.endswith((".pdf", ".docx", ".xlsx")):
            facts["documents"].append({"url": a["href"], "text": _norm_space(a.get_text(" ", strip=True))[:80]})
    return facts


def embedded_text(soup):
    """Words held in a page's own data (Next.js, Nuxt and other app state, JSON scripts) that never show as plain text."""
    out = []
    for tag in soup.find_all("script"):
        kind = str(tag.get("type", "")).lower()
        if "ld+json" in kind or not (kind == "application/json" or tag.get("id") in ("__NEXT_DATA__", "__NUXT_DATA__")):
            continue
        try:
            data = json.loads(tag.string or tag.get_text() or "null")
        except ValueError:
            continue
        stack = [data]
        while stack and sum(map(len, out)) < 60000:
            node = stack.pop()
            if isinstance(node, dict):
                stack.extend(node.values())
            elif isinstance(node, list):
                stack.extend(node)
            elif isinstance(node, str) and 3 < len(node) < 400 and " " in node:
                out.append(node)
    return " ".join(out)


PAYMENT_LINKS = [
    (r"paystack\.com/pay/|paystack\.shop|pay\.paystack", "Paystack", "a Paystack payment page"),
    (r"flutterwave\.com/pay/|flutterwave\.com/store", "Flutterwave", "a Flutterwave payment link"),
    (r"paypal\.me/|paypal\.com/(?:donate|paypalme|cgi-bin|checkoutnow|webapps)", "PayPal", "a PayPal payment link"),
    (r"buy\.stripe\.com|checkout\.stripe\.com|donate\.stripe\.com", "Stripe", "a Stripe payment link"),
    (r"selar\.co|selar\.com", "Selar", "a Selar checkout link"),
    (r"hubtel\.com/pay|pay\.hubtel", "Hubtel", "a Hubtel payment link"),
    (r"expresspaygh\.com", "ExpressPay", "an ExpressPay link"),
    (r"slydepay\.com", "Slydepay", "a Slydepay link"),
    (r"gumroad\.com/l/|gum\.co/", "Gumroad", "a Gumroad checkout link"),
    (r"sumup\.com/pay|pay\.sumup", "SumUp", "a SumUp payment link"),
    (r"wa\.me/c/|wa\.me/p/|whatsapp\.com/catalog", "WhatsApp catalog", "a WhatsApp catalog or product link"),
    (r"patreon\.com/|buymeacoffee\.com/|ko-fi\.com/", "Online donations", "a donation or support page"),
    (r"momo\.mtn|mtn\.com\.gh/momo", "MTN MoMo", "an MTN MoMo page"),
]
# hosts contacted while a page loads that mean a payment integration is running
REQUEST_HOSTS = [
    ("js.paystack.co", "Paystack"), ("checkout.paystack.com", "Paystack"), ("api.paystack.co", "Paystack"),
    ("checkout.flutterwave.com", "Flutterwave"), ("api.flutterwave.com", "Flutterwave"), ("checkout-v2.flutterwave", "Flutterwave"),
    ("js.stripe.com", "Stripe"), ("api.stripe.com", "Stripe"), ("m.stripe.network", "Stripe"),
    ("paypal.com/sdk", "PayPal"), ("www.paypalobjects.com", "PayPal"), ("paypal.com/xoplatform", "PayPal"),
    ("hubtel.com", "Hubtel"), ("expresspaygh.com", "ExpressPay"), ("slydepay.com", "Slydepay"), ("theteller.net", "Payswitch (theteller)"),
    ("squareup.com", "Square"), ("squarecdn.com", "Square"), ("js.braintreegateway.com", "Braintree"), ("checkout.razorpay.com", "Razorpay"),
    ("checkoutshopper-live.adyen.com", "Adyen"), ("pay.google.com", "Google Pay"), ("applepay", "Apple Pay"),
    ("klarna.com", "Klarna"), ("2checkout.com", "2Checkout"), ("payu.", "PayU"), ("mpesa", "M-Pesa"),
    ("cardinalcommerce.com", "Card 3-D Secure"), ("secure.worldpay", "Worldpay"), ("pay.mtn", "MTN MoMo"),
]
SCRIPT_SKIP = re.compile(r"google-analytics|googletagmanager|gtag|facebook\.net|fbevents|hotjar|clarity\.ms|doubleclick|jquery|bootstrap|"
                         r"fontawesome|fonts\.g|cdnjs\.cloudflare\.com/ajax/libs/(?:jquery|bootstrap|font|popper|slick|swiper|lodash)", re.I)


def payment_links(page, soup):
    """Links out to payment pages, catalogues and USSD dial links: a business that sells through these has no checkout of its own."""
    out, seen = [], set()
    for a in soup.find_all("a", href=True):
        href = a["href"].strip()
        for pattern, provider, detail in PAYMENT_LINKS:
            if re.search(pattern, href, re.I) and (provider, href[:60]) not in seen:
                seen.add((provider, href[:60]))
                out.append({"provider": provider, "how": "page code", "page": page["url"], "source": page["source"],
                            "detail": f"The page links to {detail}: {href[:100]}", "label": "page code (integration)", "term": provider})
                break
        if href.lower().startswith("tel:") and re.search(r"\*\d{2,4}[*#]|%2A\d", href):
            out.append({"provider": "Mobile money (USSD)", "how": "page code", "page": page["url"], "source": page["source"],
                        "detail": "The page has a tap-to-dial USSD payment code: " + href[:60], "label": "page code (integration)", "term": "USSD"})
    return out


def script_urls(pages, limit=12):
    """Script files worth reading: the site's own bundles and third-party checkout scripts, not analytics or common libraries."""
    from urllib.parse import urljoin, urlparse
    found, seen = [], set()
    for page in pages:
        if page.get("source") != "company website":
            continue
        for tag in BeautifulSoup(page.get("html") or "", "lxml").find_all("script", src=True):
            url = urljoin(page["url"], tag["src"].strip())
            if urlparse(url).scheme not in ("http", "https") or url in seen or SCRIPT_SKIP.search(url):
                continue
            seen.add(url)
            found.append((0 if any(w in url.lower() for w in ("pay", "checkout", "cart", "order", "main", "app", "bundle", "chunk", "index")) else 1, url))
    found.sort(key=lambda x: x[0])
    return [u for _, u in found[:limit]]


def scan_script(text, url, page_url, providers):
    """Provider integrations named inside a JavaScript file (keys, widget calls, provider addresses)."""
    out, lowered = [], text.lower()
    for pattern, provider, detail in CODE_KEYS:
        if re.search(pattern, text):
            out.append({"provider": provider, "how": "page code", "page": page_url, "source": "company website",
                        "detail": f"{detail} (in {url.rsplit('/', 1)[-1][:50]})", "label": "page code (integration)", "term": provider})
    for name, spec in (providers or {}).items():
        for sig in spec.get("code", []):
            if sig in lowered:
                out.append({"provider": name, "how": "page code", "page": page_url, "source": "company website",
                            "detail": f"The script {url.rsplit('/', 1)[-1][:50]} contains {sig}", "label": "page code (integration)", "term": name})
                break
    return out


def from_requests(urls, page_url, providers):
    """Provider integrations seen as live network requests while the page loaded."""
    out, done = [], set()
    for url in urls:
        low = url.lower()
        for sig, provider in REQUEST_HOSTS:
            if provider and sig in low and provider not in done:
                done.add(provider)
                out.append({"provider": provider, "how": "page code", "page": page_url, "source": "company website",
                            "detail": f"The page contacted {sig} while loading", "label": "page code (integration)", "term": provider})
        for name, spec in (providers or {}).items():
            if name in done:
                continue
            for sig in spec.get("code", []):
                if sig in low:
                    done.add(name)
                    out.append({"provider": name, "how": "page code", "page": page_url, "source": "company website",
                                "detail": f"The page contacted {sig} while loading", "label": "page code (integration)", "term": name})
                    break
    return out


def frame_urls(pages, limit=6):
    """Same-site frames (embedded pay or order pages) that were not read as pages of their own."""
    from urllib.parse import urljoin, urlparse
    import tldextract
    have = {p["url"] for p in pages}
    found = []
    for page in pages:
        base = tldextract.extract(page["url"]).top_domain_under_public_suffix.lower()
        for tag in BeautifulSoup(page.get("html") or "", "lxml").find_all(["iframe", "frame"], src=True):
            url = urljoin(page["url"], tag["src"].strip()).split("#")[0]
            if urlparse(url).scheme in ("http", "https") and url not in have and url not in found \
                    and tldextract.extract(url).top_domain_under_public_suffix.lower() == base:
                found.append(url)
    return found[:limit]


# ---------------------------------------------------------------- putting it together
def analyse(pages, keywords=None, providers=None):
    """pages: [{"url","html","source"}]. Returns evidence rows, provider signals, commerce facts and a coverage report."""
    from .extract import load_keywords
    keywords = keywords if keywords is not None else load_keywords()
    evidence, provider_signals, ignored = [], [], []
    commerce = {"platform": "", "online": [], "physical": [], "channels": [], "delivery": False, "documents": [], "prices": 0, "currencies": [],
                "address": [], "hours": False, "map": False}
    coverage = {"pages": 0, "images": 0, "scripts": 0, "forms": 0, "structured": 0, "text_chars": 0, "js_only": []}
    seen_docs = set()

    for page in pages:
        html = page.get("html") or ""
        if not html.strip():
            continue
        page = {"url": page["url"], "html": html, "source": page.get("source", "company website")}
        soup = BeautifulSoup(html, "lxml")
        text = page_text(html)
        coverage["pages"] += 1
        coverage["text_chars"] += len(text)
        scripts = soup.find_all("script")
        coverage["scripts"] += len(scripts)
        coverage["forms"] += len(soup.find_all("form"))
        if len(text) < 300 and len(scripts) >= 5:
            coverage["js_only"].append(page["url"])

        text = text + " " + embedded_text(soup)
        rows, ignored_here = wording(page, text, keywords)
        evidence.extend(rows)
        ignored.extend(ignored_here)
        own_site = page["source"] == "company website"
        if own_site:
            structured, blocks = structured_data(page, soup)
            logo_rows, images = logos(page, soup)
            coverage["structured"] += blocks
            coverage["images"] += images
            evidence.extend(structured)
            evidence.extend(logo_rows)
            evidence.extend(checkout_markup(page, soup, html))
            provider_signals.extend(code_keys(page, html))
            provider_signals.extend(payment_links(page, soup))
        evidence.extend(published_details(page, text))

        facts = commerce_facts(page, soup, html, text)
        if facts["platform"] and (not commerce["platform"] or commerce["platform"].startswith("WordPress")):
            commerce["platform"] = facts["platform"]
        for key in ("online", "physical", "channels"):
            have = {x["what"] for x in commerce[key]}
            commerce[key].extend(x for x in facts[key] if x["what"] not in have)
        commerce["delivery"] = commerce["delivery"] or facts["delivery"]
        commerce["prices"] += facts["prices"]
        commerce["currencies"] = sorted(set(commerce["currencies"]) | set(facts["currencies"]))
        commerce["address"].extend(a for a in facts["address"] if a not in commerce["address"])
        commerce["hours"] = commerce["hours"] or facts["hours"]
        commerce["map"] = commerce["map"] or facts["map"]
        for doc in facts["documents"]:
            if doc["url"] not in seen_docs and len(commerce["documents"]) < 10:
                seen_docs.add(doc["url"])
                commerce["documents"].append(doc)

    # one row per (category, term, page); the strongest label wins
    best = {}
    for row in evidence:
        key = (row["category"], row["term"], row["page"])
        rank = POINTS.get(row.get("label") or "company website", 3)
        if key not in best or rank > POINTS.get(best[key].get("label") or "company website", 3):
            best[key] = row
    evidence = list(best.values())
    commerce["address"] = commerce["address"][:3]
    return {"evidence": evidence, "provider_signals": provider_signals, "commerce": commerce, "coverage": coverage, "ignored": ignored[:30]}


def read_documents(commerce, base_url, get_bytes, limit=3):
    """Read the text of a few linked PDFs (price lists, order forms, invoices) with pypdf, when it is installed.
    get_bytes(url) -> bytes or None. Returns [{"url","html","source"}] in the page shape so the normal detectors can read them."""
    try:
        from io import BytesIO

        from pypdf import PdfReader
    except Exception:
        return []
    out = []
    for doc in commerce.get("documents", []):
        if len(out) >= limit or not doc["url"].lower().split("?")[0].endswith(".pdf"):
            continue
        from urllib.parse import urljoin
        url = urljoin(base_url, doc["url"])
        data = get_bytes(url)
        if not data or len(data) > 6_000_000:
            continue
        try:
            reader = PdfReader(BytesIO(data))
            text = " ".join((reader.pages[i].extract_text() or "") for i in range(min(len(reader.pages), 12)))
        except Exception:
            continue
        if text.strip():
            out.append({"url": url, "html": "<p>" + re.sub(r"[<>&]", " ", text)[:60000] + "</p>", "source": "company website"})
    return out
