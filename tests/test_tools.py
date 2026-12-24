import json
import os

from src import bulk, domaininfo, export, storage, tiktok

RDAP = {"events": [{"eventAction": "registration", "eventDate": "2019-03-04T10:00:00Z"},
                   {"eventAction": "expiration", "eventDate": "2027-03-04T10:00:00Z"},
                   {"eventAction": "last changed", "eventDate": "2025-01-01T00:00:00Z"}],
        "nameservers": [{"ldhName": "NS1.HOST.COM"}, {"ldhName": "ns2.host.com"}], "status": ["client transfer prohibited"],
        "entities": [{"roles": ["registrar"], "vcardArray": ["vcard", [["fn", {}, "text", "Namecheap, Inc."]]],
                      "publicIds": [{"type": "IANA Registrar ID", "identifier": "1068"}]},
                     {"roles": ["registrant"], "vcardArray": ["vcard", [["fn", {}, "text", "REDACTED FOR PRIVACY"]]]}]}

WHOIS = """% Ghana NIC
Domain Name: kofi.com.gh
Registrar: Ghana Domain Registry
Creation Date: 12-Feb-2021
Registry Expiry Date: 2026-02-12T00:00:00Z
Registrant Organization: Kofi Traders Ltd
Name Server: ns1.kofi.net
Domain Status: ok
"""


def test_rdap_record_is_parsed():
    out = domaininfo.parse_rdap(RDAP)
    assert out["registrar"] == "Namecheap, Inc." and out["registrar_iana_id"] == "1068"
    assert out["registered"].year == 2019 and out["expires"].year == 2027
    assert out["nameservers"] == ["ns1.host.com", "ns2.host.com"]
    assert out["registrant"] == ""  # privacy service is not a registrant


def test_whois_text_is_parsed():
    out = domaininfo.parse_whois(WHOIS)
    assert out["registrar"] == "Ghana Domain Registry" and out["registered"].year == 2021
    assert out["registrant"] == "Kofi Traders Ltd" and out["nameservers"] == ["ns1.kofi.net"]


def test_registered_domain_handles_gh_suffixes():
    assert domaininfo.registered_domain("https://WWW.Shop.Kofi.com.gh/a?b=1") == "kofi.com.gh"
    assert domaininfo.registered_domain("not a site") == ""


def test_site_profile_collects_contacts_socials_and_numbers():
    html = ('<html><head><title>Kofi Shop</title></head><body><p>Accra, Ghana. Call 024 412 3456. TIN: C0012345678. '
            'Email sales@kofi.com.gh</p><a href="https://www.instagram.com/kofishop">ig</a>'
            '<a href="https://facebook.com/">home</a><script src="/wp-content/x.js"></script></body></html>')
    out = domaininfo.site_profile(html, "https://kofi.com.gh/")
    assert out["emails"] == ["sales@kofi.com.gh"] and out["phones"] == ["0244123456"]
    assert out["socials"] == {"Instagram": "https://www.instagram.com/kofishop"}
    assert "C0012345678" in out["registration_numbers"] and "WordPress" in out["tech"] and out["mentions_ghana"]


def test_flags_for_new_hidden_foreign_site():
    info = {"domain": "x.com", "registered": "2026-11-01", "registration_source": "RDAP", "registrant": "",
            "hosting": {"country": "US"}, "site": {"emails": [], "phones": [], "mentions_ghana": True, "registration_numbers": []}}
    flags = domaininfo.flags_for(info)
    assert any("less than a year" in f for f in flags) and any("hidden" in f for f in flags)
    assert any("outside Ghana" in f for f in flags) and any("non-.gh" in f for f in flags)


def test_read_sites_from_text_csv_and_excel(tmp_path):
    txt = tmp_path / "a.txt"
    txt.write_text("Kofi Shop, https://www.kofi.com.gh/x\nkofi.com.gh\nhello@bar.com\n", encoding="utf-8")
    out = bulk.read_sites(str(txt))
    assert [s["domain"] for s in out["sites"]] == ["kofi.com.gh"] and out["sites"][0]["rows"] == 2 and out["skipped"] == 1
    csvf = tmp_path / "b.csv"
    csvf.write_text("Business Name;Website\nAma Ltd;ama.com\nNo site;\n", encoding="utf-8")
    assert [(s["name"], s["domain"]) for s in bulk.read_sites(str(csvf))["sites"]] == [("Ama Ltd", "ama.com")]
    from openpyxl import Workbook
    book = Workbook()
    book.active.append(["TIN", "Taxpayer name", "Web address"])
    book.active.append(["C1", "Yaw Ltd", "yaw.com.gh"])
    xl = tmp_path / "c.xlsx"
    book.save(xl)
    assert bulk.read_sites(str(xl))["sites"][0]["name"] == "Yaw Ltd"


def test_run_bulk_collects_rows_and_runs_extras(tmp_path):
    sites = [{"name": "A", "input": "a.com", "domain": "a.com", "rows": 1}, {"name": "B", "input": "b.com", "domain": "b.com", "rows": 1}]
    fake = lambda text, progress=None, wayback=True, use_browser=True, **kw: {"domain": text, "resolves": text != "b.com", "flags": []}  # noqa: E731
    events = []
    batch = bulk.run_bulk(sites, {"payments": True}, progress=events.append, lookup=fake,
                          investigate=lambda n, u: {"channel": "Online", "methods": [{"term": "Visa"}], "providers": []})
    assert batch["count"] == 2
    assert batch["rows"][0]["payments"]["methods"] == ["Visa"]
    assert batch["rows"][1]["payments"] is None  # unreachable site is not crawled
    assert events[-1]["percent"] == 100 or events[-1]["percent"] >= 99


def test_stop_keeps_partial_bulk_results():
    sites = [{"name": "", "input": f"s{i}.com", "domain": f"s{i}.com", "rows": 1} for i in range(5)]
    state = {"n": 0}

    def fake(text, progress=None, wayback=True, use_browser=True, **kw):
        state["n"] += 1
        return {"domain": text, "resolves": False, "flags": []}
    batch = bulk.run_bulk(sites, {"workers": 1}, lookup=fake, should_stop=lambda: state["n"] >= 2)
    assert batch["stopped"] and 1 <= batch["count"] <= 3


def test_tiktok_judges_ghana_business_not_foreign_or_personal():
    good = tiktok.judge("a", {"name": "Ama Beauty", "bio": "Accra | DM to order | delivery nationwide", "link": ""}, "")
    assert good["keep"] and good["confidence"] in ("Medium", "High")
    assert not tiktok.judge("b", {"name": "Mike", "bio": "London based, shop online, delivery UK"}, "")["keep"]
    assert not tiktok.judge("c", {"name": "Kojo", "bio": "Accra boy. Football fan"}, "")["keep"]


def test_batches_and_export(tmp_path, monkeypatch):
    monkeypatch.setenv("TILLSCOUT_HOME", str(tmp_path))
    batch = {"kind": "bulk", "title": "t", "created": "2026-01-01T00:00:00+00:00", "count": 1,
             "rows": [{"name": "=cmd", "input": "kofi.com.gh", "domain": "kofi.com.gh", "payments": None,
                       "profile": {"used": True, "profile": {"business_name": "Kofi"}, "evidence": [{"claim": "c", "quote": "q", "page": "https://p.example/"}], "unconfirmed": []},
                       "info": {"domain": "kofi.com.gh", "registrar": "GDR", "registered": "2021-02-12", "flags": ["f"], "site": {}}}]}
    batch_id = storage.save_batch(batch)
    assert storage.list_batches("bulk")[0]["id"] == batch_id and storage.get_batch(batch_id)["rows"][0]["domain"] == "kofi.com.gh"
    csv_path, xlsx_path = str(tmp_path / "o.csv"), str(tmp_path / "o.xlsx")
    export.export_batch(batch, csv_path, "csv")
    export.export_batch(batch, xlsx_path, "xlsx")
    text = open(csv_path, encoding="utf-8-sig").read()
    assert "GDR" in text and "'=cmd" in text  # formulas are neutralised
    from openpyxl import load_workbook
    assert load_workbook(xlsx_path).sheetnames == ["Websites"]
    tt = {"kind": "tiktok", "title": "x", "created": "2026-01-01T00:00:00+00:00", "count": 1,
          "rows": [{"handle": "kofi", "url": "https://www.tiktok.com/@kofi", "phones": ["+233244123456"], "videos": [], "site": None}]}
    export.export_batch(tt, str(tmp_path / "t.csv"), "csv")
    assert "@kofi" in open(tmp_path / "t.csv", encoding="utf-8-sig").read()
    storage.delete_batch(batch_id)
    assert storage.get_batch(batch_id) is None


def test_certificate_date_format_is_read():
    assert domaininfo.parse_date("Jul 11 12:00:00 2026 GMT").year == 2026


def test_unreadable_site_is_not_reported_as_having_no_contacts():
    info = {"domain": "x.com", "site": {"readable": False, "emails": [], "phones": []}}
    flags = domaininfo.flags_for(info)
    assert any("could not be read" in f for f in flags) and not any("No contact" in f for f in flags)


def test_registration_numbers_in_footers_and_structured_data_are_found():
    html = ('<html><body><p>Welcome</p><footer>© 2026 Kofi Ltd. Registered in Ghana. Business Registration No: CS123456789 | '
            'TIN C0012345678 | Company Reg. Number BN-98765432</footer>'
            '<script type="application/ld+json">{"@type":"Organization","taxID":"P0001234567"}</script></body></html>')
    numbers = domaininfo.site_profile(html, "https://x.com.gh/")["registration_numbers"]
    for want in ("CS123456789", "C0012345678", "P0001234567"):
        assert want in numbers, numbers
    assert not any(n in ("2026",) for n in numbers)


def test_goto_retries_then_explains_a_network_block():
    class Page:
        def __init__(self, fail_times, message):
            self.calls, self.fail, self.message = 0, fail_times, message
        def goto(self, url, **kw):
            self.calls += 1
            if self.calls <= self.fail:
                raise Exception(self.message)
        def wait_for_timeout(self, ms):
            pass
    flaky = Page(1, "Navigation to x is interrupted by another navigation")
    assert tiktok.goto_with_retry(flaky, "https://www.tiktok.com/") is None and flaky.calls == 2
    blocked = Page(9, "net::ERR_NAME_NOT_RESOLVED at https://www.tiktok.com/")
    assert "could not be reached" in tiktok.goto_with_retry(blocked, "https://www.tiktok.com/") and blocked.calls == 3


def test_bot_check_pages_are_recognised_not_mistaken_for_empty_sites():
    assert domaininfo.looks_like_challenge("<html><body>Vercel Security Checkpoint. We're verifying your browser</body></html>")
    assert domaininfo.looks_like_challenge("<html></html>", {"x-vercel-mitigated": "challenge"})
    assert not domaininfo.looks_like_challenge("<html><body>" + "Welcome to our shop. " * 60 + "</body></html>")
    info = {"domain": "x.com", "challenge": True, "site": {"readable": False}}
    assert any("bot check" in f for f in domaininfo.flags_for(info))


HOME = ('<html><head><title>Kofi Stores | Home</title><script type="application/ld+json">{"@type":"LocalBusiness","name":"Kofi Stores",'
        '"legalName":"Kofi Stores Ltd","address":{"streetAddress":"12 Oxford Street","addressLocality":"Osu, Accra","addressCountry":"GH"}}</script></head>'
        '<body><p>Add to cart. Pay with MTN MoMo. GH₵ 120. We deliver nationwide across Ghana.</p>'
        '<footer>© 2026 Kofi Stores Ltd. Call +233 24 412 3456. TIN: C0012345678</footer></body></html>')
ABOUT = ('<html><body><h1>About</h1><p>Kofi Mensah, Founder & CEO</p><p>Ama Boateng - Managing Director</p>'
         '<p>Our office: House No. 5, Ring Road Central, Accra GA-123-4567</p></body></html>')
FOREIGN = ('<html><body><footer>© 2026 Acme Trading LLC, 500 Market Street, San Francisco, United States. Registered in England and Wales. '
           'Call +1 415 555 0100. Prices in $. Subscribe monthly plan.</footer><p>We ship to Ghana. GH₵ 50</p></body></html>')


def test_profile_finds_owner_locations_and_resident_verdict():
    from src import profile
    pages = [{"url": "https://k.com.gh/", "html": HOME, "kind": "other"}, {"url": "https://k.com.gh/about", "html": ABOUT, "kind": "about"}]
    out = profile.build(pages, {"domain": "k.com.gh"}, "Kofi")
    assert [(p["name"], p["role"]) for p in out["people"]] == [("Kofi Mensah", "Founder & CEO"), ("Ama Boateng", "Managing Director")]
    assert any(l["gps"] == "GA-123-4567" for l in out["locations"]) and out["accepts_momo"] and "C0012345678" in out["registration_numbers"]
    assert out["residency"]["verdict"] == "Resident in Ghana" and out["residency"]["confidence"] == "High"


def test_profile_flags_non_resident_targeting_ghana():
    from src import profile
    out = profile.build([{"url": "https://acme.com/", "html": FOREIGN, "kind": "other"}], {"domain": "acme.com"}, "Acme")
    assert out["residency"]["verdict"] == "Non-resident targeting Ghana"
    assert any("registered in" in s["signal"] for s in out["residency"]["non_resident_signals"])


def test_business_profile_exports(tmp_path):
    from src import export, profile
    from openpyxl import load_workbook
    biz = profile.build([{"url": "https://k.com.gh/", "html": HOME, "kind": "other"}], {"domain": "k.com.gh"}, "Kofi")
    result = {"company": "Kofi", "website": "https://k.com.gh/", "channel": "Online", "status": "ok", "blocked_reason": "", "methods": [], "evidence": [],
              "providers": [], "provider_evidence": [], "sources": [], "skipped": [], "business": biz}
    path = str(tmp_path / "r.xlsx")
    export.export_xlsx(result, path)
    assert "Business profile" in load_workbook(path).sheetnames
    batch = {"kind": "bulk", "title": "t", "created": "2026-01-01T00:00:00+00:00", "count": 1,
             "rows": [{"name": "Kofi", "input": "k.com.gh", "domain": "k.com.gh", "info": {"domain": "k.com.gh"}, "business": biz}]}
    export.export_batch(batch, str(tmp_path / "b.csv"), "csv")
    assert "Resident in Ghana" in open(tmp_path / "b.csv", encoding="utf-8-sig").read()


# ---- Registrar General search, crawl and profile.run with the registry ----
def test_registry_lookup_with_fakes():
    from src import registry
    rows = '{"matches":[{"name":"ACME GHANA LIMITED","registration_number":"CS123456789","type":"Company","status":"Active"}],"note":""}'
    portal = lambda url, name: {"text": "x", "shot": b"png"}
    out = registry.lookup("Acme Ghana Ltd", see=lambda img, ins, **kw: rows, portal=portal, searcher=lambda n, s: [])
    assert out["best"] and out["best"]["registration_number"] == "CS123456789"
    assert out["matches"][0]["similarity"] >= 0.6


def test_registry_needs_person_on_captcha():
    from src import registry
    out = registry.lookup("Acme", portal=lambda url, name: {"needs_person": True}, searcher=lambda n, s: [])
    assert out["needs_person"] and out["best"] is None and out["matches"] == []


def test_registry_no_match_is_not_proof():
    from src import registry
    out = registry.lookup("Zzz Qqq", portal=lambda url, name: {"text": "nothing here", "shot": None}, searcher=lambda n, s: [])
    assert out["best"] is None


# ---- deep trace: social pages, people, shared identifiers, mentions, history ----
def test_social_links_skip_share_buttons():
    from src import network
    html = ('<a href="https://www.facebook.com/acmegh">f</a><a href="https://www.facebook.com/sharer/sharer.php?u=x">s</a>'
            '<a href="https://instagram.com/acme.gh/">i</a><a href="https://example.com/x">o</a>')
    found = network.social_links([{"url": "https://acme.com.gh/", "html": html}])
    assert [s["platform"] for s in found] == ["Facebook", "Instagram"]


def test_social_snapshot_reads_public_tags_and_flags_login():
    from src import network
    html = '<meta property="og:title" content="Acme"><meta property="og:description" content="12K Followers, 3 Posts - Acme Ghana">'
    got = network.social_snapshot("https://facebook.com/acme", lambda u: {"ok": True, "html": html})
    assert got["title"] == "Acme" and "12K followers" in got["counts"]
    wall = network.social_snapshot("https://facebook.com/acme", lambda u: {"ok": True, "html": "<title>Log in</title><body>Log in</body>"})
    assert wall["needs_login"]


def test_person_trace_marks_namesakes():
    from src import network
    hits = [{"href": "https://a.com/1", "title": "Kofi Mensah, director of Acme Ghana", "body": "acme.com.gh"},
            {"href": "https://b.com/2", "title": "Kofi Mensah footballer", "body": "plays in Kumasi"},
            {"href": "https://c.com/3", "title": "Ama Boateng", "body": "unrelated"}]
    out = network.person_trace("Kofi Mensah", "Acme Ghana", "acme.com.gh", lambda q, n: hits)
    by_url = {h["url"]: h["linked"] for h in out["hits"]}
    assert by_url == {"https://a.com/1": True, "https://b.com/2": False}
    assert out["hits"][0]["url"] == "https://a.com/1"


def test_identifier_pivot_finds_other_sites_only():
    from src import network
    hit = lambda q, n: [{"href": "https://shop2.com/c", "title": "Contact", "body": "Call 0244 123 456 today"},
                        {"href": "https://acme.com.gh/c", "title": "own", "body": "0244123456"},
                        {"href": "https://x.com/y", "title": "no number", "body": "nothing"}]
    out = network.identifier_pivot([("phone", "+233244123456")], "acme.com.gh", hit)
    assert [s["domain"] for s in out["sites"]] == ["shop2.com"]


def test_trackers_found_in_html():
    from src import network
    page = {"html": "<script>gtag('config','G-ABCDE12345'); fbq('init', '1234567890123456');</script>"}
    kinds = {k: v for k, v in network.identifiers({}, [page])}
    assert kinds["Google Analytics 4"] == "G-ABCDE12345" and kinds["Facebook Pixel"] == "1234567890123456"


def test_mentions_tag_complaints_and_skip_own_site():
    from src import network
    hits = [{"href": "https://forum.com/t", "title": "Acme Ghana scam warning", "body": "never received my order from Acme Ghana"},
            {"href": "https://acme.com.gh/blog", "title": "Acme Ghana", "body": "our blog"}]
    out = network.mentions("Acme Ghana", "acme.com.gh", lambda q, n: hits)
    assert [m["tag"] for m in out["hits"]] == ["Complaint or warning"]


def test_history_lists_what_is_gone():
    from src import network
    rows = [["timestamp", "original"], ["20190101000000", "http://acme.com.gh/contact"]]
    old = '<a href="tel:+233201111111">call</a><a href="mailto:old@acme.com.gh">m</a>'
    out = network.history("acme.com.gh", {"phones": ["+233244000000"], "emails": [], "people": []},
                          get_json=lambda url, params=None: rows if params["url"].endswith("/contact") else [],
                          get_raw=lambda url: old)
    assert out["snapshots"][0]["date"] == "2019-01-01"
    assert "old@acme.com.gh" in out["former_emails"] and any("201111111" in p for p in out["former_phones"])


def test_subdomains_from_certificates():
    from src import network
    rows = [{"name_value": "shop.acme.com.gh\n*.acme.com.gh", "not_before": "2020-03-01T00:00:00"}, {"name_value": "acme.com.gh", "not_before": "2021-01-01"}]
    out = network.subdomains("acme.com.gh", get_json=lambda url, params=None: rows)
    assert out["names"] == ["shop.acme.com.gh"]
    assert out["first_certificate"] == "2020-03-01"


def test_profile_run_with_trace(monkeypatch=None):
    from src import profile
    html = '<html><body><p>Contact Kofi Mensah, Managing Director. Accra, Ghana.</p></body></html>'
    page = {"url": "https://acme.com.gh/", "html": html, "kind": "home", "source": "company website"}
    seen = {}
    out = profile.run("https://acme.com.gh/", "Acme", [page], lookup=lambda u: {"domain": "acme.com.gh"},
                      crawl_fn=lambda *a, **k: ([page], []),
                      network_fn=lambda prof, crawled, company, domain: seen.setdefault("net", {"social": [], "related": {"sites": []}, "mentions": {"hits": []}}))
    assert "net" in seen and out["network"]


# ---- prospect reports: Ghana access, app stores, report assembly, Word files ----
def _page(url, html, kind="other"):
    return {"url": url, "html": html, "kind": kind, "source": "company website"}


def test_access_names_ghana_as_restricted():
    from src import access
    pages = [_page("https://x.com/terms", "<p>Our services are not available in Ghana, Syria and Iran due to sanctions.</p>", "legal")]
    out = access.check(pages, "https://x.com/")
    assert out["status"] == "Restricted for Ghana" and out["quotes"][0]["kind"] == "Ghana named"


def test_access_generic_notice_is_only_possible():
    from src import access
    pages = [_page("https://x.com/", "<p>Your country doesn't support this purchase. Adobe sites, products, and services are not available in all regions.</p>", "home")]
    assert access.check(pages, "https://x.com/")["status"] == "Possibly restricted"


def test_access_available_when_ghana_served_and_not_determined_otherwise():
    from src import access
    ok = access.check([_page("https://x.com/", "<p>We deliver to Ghana within 3 days. Pay with MTN MoMo. Price GHS 120</p>", "home")], "https://x.com/")
    assert ok["status"] == "Available to Ghana" and ok["positive"]
    nothing = access.check([_page("https://x.com/", "<p>Welcome to our store</p>", "home")], "https://x.com/")
    assert nothing["status"] == "Not determined"


def test_access_refused_probe_counts():
    from src import access
    out = access.check([], "https://x.com/", probe=lambda u: {"status": 451, "text": "Unavailable in your country"})
    assert out["status"] == "Restricted for Ghana"


def test_appstore_ghana_lookup_and_missing_app():
    from src import appstore
    html = '<a href="https://apps.apple.com/us/app/acme/id123456789">a</a><a href="https://play.google.com/store/apps/details?id=com.acme.app">p</a>'
    assert appstore.links_from([_page("https://x.com/", html)]) == (["123456789"], ["com.acme.app"])

    def get_json(url, params=None):
        if "lookup" in url:
            return {"results": []}  # not in the Ghana storefront
        if "search" in url:
            return {"results": [{"trackId": 9, "trackName": "Acme Pro", "sellerName": "Acme Inc", "formattedPrice": "Free", "currency": "USD"}]}
        return {"feed": {"entry": [{"title": {"label": "Nice"}, "im:rating": {"label": "5"}, "content": {"label": "works well"}}]}}
    out = appstore.find("Acme Inc", [_page("https://x.com/", html)], get_json=get_json, get_raw=lambda url: "")
    by = {a["id"]: a for a in out["apps"]}
    assert by["123456789"]["in_ghana"] is False and by["9"]["in_ghana"] is True
    assert by["com.acme.app"]["in_ghana"] is False and out["reviews"]["Acme Pro"][0]["text"] == "works well"


def test_parse_entities_variants():
    from src import prospect
    out = prospect.parse_entities("Adobe, adobe.com\nCanva\nnetflix.com.\n\nadobe.com")
    assert out == [{"name": "Adobe", "input": "adobe.com"}, {"name": "Canva", "input": ""}, {"name": "", "input": "netflix.com"}]


def _deps(**extra):
    html = ('<html><head><title>Acme</title></head><body><nav><a href="/p">Photo Editor</a><a href="/v">Video Suite</a></nav>'
            '<h1>Pricing</h1><p>Pro plan US$ 20 per month, billed annually</p><p>Instant download after you pay.</p>'
            '<p>Your country does not support this purchase.</p></body></html>')
    page = _page("https://acme.com/", html, "home")
    return {"find_site": lambda n: "https://acme.com/", "investigate": lambda n, u: {"methods": ["Visa", "PayPal"], "providers": ["Stripe"]},
            "profile_fn": lambda url, name, pay, pages_out: (pages_out.append(page), {"currencies": ["USD"], "title": "Acme", "residency": {"verdict": "Non-resident, no clear Ghana link"},
                                                                                     "domain_info": {"registered": "2001-01-01", "registrar": "X"}, "kinds": {"home": 1}, "pages_read": 1, "people": [], "locations": []})[1],
            "probe": lambda u: {}, "search": lambda q, n: [], "get_json": lambda url, params=None: {"results": []}, "get_raw": lambda url: "", **extra}


def test_run_entity_fills_six_sections():
    from src import prospect
    report = prospect.run_entity({"name": "Acme", "input": ""}, _deps())
    titles = [s["title"] for s in report["sections"]]
    assert titles == ["Basic Information", "Financial Overview", "Website Analysis", "Jurisdiction-based prohibition clauses", "Recommendations", "References, links and documents"]
    assert report["entity"]["auto_picked"] and report["jurisdiction"]["status"] == "Possibly restricted"
    fin = {i["label"]: i["text"] for i in report["sections"][1]["items"]}
    assert fin["Pricing currency"] == "USD" and "Visa" in fin["Payment method options"]
    assert any("Pro" in t for t in report["financial"]["tiers"]) and "monthly" in report["financial"]["plans"]
    assert report["recommendations"] and report["references"]


def test_run_entity_without_website_says_so():
    from src import prospect
    report = prospect.run_entity({"name": "Nobody", "input": ""}, {"find_site": lambda n: ""})
    assert report["errors"] and report["sections"]


def test_resellers_section_and_word_files(tmp_path):
    from docx import Document
    from src import prospect, report_docx
    resellers = [{"name": "Blucore", "domain": "blucoreits.com", "input": "www.blucoreits.com"}]
    fake = lambda site: {"name": site["name"], "domain": site["domain"], "website": site["input"], "residency": "Resident in Ghana", "registration_numbers": ["CS123456789"],
                         "people": ["Billy Wood (Director)"], "phone": "0541170065", "city": "Accra", "registry": "BLUCORE SOLUTIONS LIMITED"}
    batch = prospect.run_batch([{"name": "Acme", "input": ""}], _deps(reseller_fn=fake), resellers=resellers)
    report = batch["rows"][0]
    assert report["sections"][5]["title"] == "Ghana resellers and partners" and "CS123456789" in report["sections"][5]["items"][0]["text"]
    path = report_docx.write_report(report, str(tmp_path / "r.docx"))
    doc = Document(path)
    table_text = " ".join(c.text for r in doc.tables[0].rows for c in r.cells)
    assert "Acme" in " ".join(p.text for p in doc.paragraphs) and "Pro" in table_text and "Possibly restricted" in table_text and "BLUCORE" in " ".join(p.text for p in doc.paragraphs)
    weekly = report_docx.write_weekly(batch, str(tmp_path / "w.docx"))
    assert "Possibly restricted" in " ".join(c.text for r in Document(weekly).tables[0].rows for c in r.cells)
    assert len(report_docx.write_all(batch, str(tmp_path / "all"))) == 1


def test_prospect_export_tables(tmp_path):
    from src import export, prospect
    batch = prospect.run_batch([{"name": "Acme", "input": ""}], _deps())
    path = str(tmp_path / "p.xlsx")
    export.export_batch(batch, path, "xlsx")
    from openpyxl import load_workbook
    sheet = load_workbook(path)["Prospects"]
    assert sheet["A2"].value == "Acme" and sheet["C2"].value == "Possibly restricted"
    export.export_batch(batch, str(tmp_path / "p.csv"), "csv")


# ---- remote computer (SAM / "cogni server"), faster crawling ----
def test_remote_devices_and_pick():
    from src import remote
    home = lambda action, body, timeout=20: {"devices": [{"id": "a", "name": "Laptop", "online": True, "caps": {"gui": True}},
                                                          {"id": "b", "name": "SAM", "online": True, "caps": {"gui": True}, "agentVersion": "2"}]}
    found = remote.devices(home)
    assert remote.pick(found)["id"] == "b" and remote.pick(found, "a")["name"] == "Laptop" and remote.pick(found, "zzz") is None


def test_page_from_read_keeps_text_and_full_links_only():
    from src import remote
    long_href = "/x" + "y" * 90
    out = ("PAGE: Acme\nURL: https://acme.com/\n\nTEXT:\nCall +233 24 000 0000\n\nELEMENTS (use the number with click or type):\n"
           f'[1] link "Contact" -> /contact\n[2] link "Mail" -> mailto:a@acme.com\n[3] link "Cut" -> {long_href}\n[4] button "Go"')
    final, html, challenge = remote.page_from_read(out, "https://acme.com")
    assert "+233 24 000 0000" in html and 'href="https://acme.com/contact"' in html and "mailto:a@acme.com" in html and "yyyy" not in html and not challenge


def test_relay_runs_a_job_and_reports_failures():
    from src import remote
    calls = []

    def home(action, body, timeout=20):
        calls.append(action)
        if action == "job_create":
            return {"id": "j1"}
        if action == "job_get":
            return {"status": "running"} if calls.count("job_get") < 2 else {"status": "done", "result": "PAGE: T\nURL: https://x.com/\n\nTEXT:\nhello\n\nELEMENTS (use the number with click or type):\n"}
        return {}
    relay = remote.Relay("d", "SAM", home=home, sleep=lambda s: None)
    got = relay.fetch("https://x.com/")
    assert got["ok"] and "hello" in got["html"] and got["via"] == "SAM"
    bad = remote.Relay("d", "SAM", home=lambda a, b, timeout=20: {"id": "j"} if a == "job_create" else {"status": "error", "result": "needs screen permission"}, sleep=lambda s: None)
    assert not bad.fetch("https://x.com/")["ok"] and "screen" in bad.last_error


def test_relay_times_out_and_cancels():
    from src import remote
    seen = []
    clock = iter(range(0, 1000, 20))
    relay = remote.Relay("d", home=lambda a, b, timeout=20: (seen.append(a) or ({"id": "j"} if a == "job_create" else {"status": "running"})),
                         sleep=lambda s: None, now=lambda: next(clock), timeout=30)
    assert relay.fetch("https://x.com/")["error"].endswith("timed out") and "job_cancel" in seen


def test_fetcher_falls_back_to_remote_and_then_prefers_it(monkeypatch):
    from src import fetcher
    blocked = {"ok": False, "url": "u", "html": "", "error": "Request failed: network is unreachable"}
    monkeypatch.setattr(fetcher, "fetch_page", lambda url, timeout=15: dict(blocked, url=url))
    monkeypatch.setattr(fetcher, "can_fetch", lambda url: True)

    class Fake:
        name = "SAM"
        calls = 0

        def fetch(self, url):
            Fake.calls += 1
            return {"ok": True, "url": url, "html": "<html><body>" + "ok " * 200 + '<a href="/a">a</a></body></html>', "error": ""}
    fetcher.configure_remote(Fake(), "auto")
    for n in range(3):
        assert fetcher.get_page(f"https://x.com/{n}", use_browser=False)["ok"]
    assert fetcher.REMOTE["prefer"] is True
    monkeypatch.setattr(fetcher, "fetch_page", lambda url, timeout=15: (_ for _ in ()).throw(AssertionError("direct fetch should be skipped")))
    assert fetcher.get_page("https://x.com/next", use_browser=False)["ok"]
    fetcher.configure_remote(None, "off")
    assert fetcher.REMOTE["relay"] is None


def test_fetcher_does_not_use_remote_for_404(monkeypatch):
    from src import fetcher
    monkeypatch.setattr(fetcher, "fetch_page", lambda url, timeout=15: {"ok": False, "url": url, "html": "", "error": "HTTP status 404"})
    monkeypatch.setattr(fetcher, "can_fetch", lambda url: True)

    class Fake:
        name = "SAM"

        def fetch(self, url):
            raise AssertionError("a missing page must not go through the remote computer")
    fetcher.configure_remote(Fake(), "auto")
    try:
        assert not fetcher.get_page("https://x.com/missing", use_browser=False)["ok"]
    finally:
        fetcher.configure_remote(None, "off")


def test_crawl_runs_in_parallel_and_respects_caps(monkeypatch):
    import threading
    import time as _time
    from src import crawl
    monkeypatch.setattr(crawl, "sitemap_urls", lambda *a, **k: [])
    active, peak, lock = [0], [0], threading.Lock()
    links = "".join(f'<a href="/page{i}">Page {i}</a>' for i in range(40))

    def fetch(url):
        with lock:
            active[0] += 1
            peak[0] = max(peak[0], active[0])
        _time.sleep(0.05)
        with lock:
            active[0] -= 1
        return {"ok": True, "url": url, "html": f"<html><body>{links}<p>{url}</p></body></html>", "error": ""}
    pages, skipped = crawl.crawl_site("https://acme.com/", max_pages=25, fetch=fetch, workers=8, delay=0.0, max_seconds=30)
    assert len(pages) == 25 and peak[0] > 2


def test_crawl_stops_at_time_cap(monkeypatch):
    from src import crawl
    monkeypatch.setattr(crawl, "sitemap_urls", lambda *a, **k: [])
    links = "".join(f'<a href="/p{i}">P{i}</a>' for i in range(60))
    import time as _time
    pages, _ = crawl.crawl_site("https://acme.com/", max_pages=500, fetch=lambda u: (_time.sleep(0.05), {"ok": True, "url": u, "html": f"<body>{links}</body>", "error": ""})[1],
                                workers=2, delay=0.0, max_seconds=0.5)
    assert 1 <= len(pages) < 60


def test_settings_remote_and_speed_are_cleaned(tmp_path, monkeypatch):
    monkeypatch.setenv("TILLSCOUT_HOME", str(tmp_path))
    from src import settings
    out = settings.save_settings({"crawl_workers": 99, "remote_mode": "nonsense", "remote_device": "abc", "remote_name": "SAM"})
    assert out["crawl_workers"] == 16 and out["remote_mode"] == "always" and out["remote_device"] == "abc"
    assert settings.save_settings({"remote_mode": "always", "crawl_workers": 0})["crawl_workers"] == 1


# ---------------------------------------------------------------- channel inference and remote routing
def test_infer_channel_online_physical_both_and_none():
    from src.score import infer_channel
    online = [{"url": "u1", "html": "<p>ACHD delivers online training. Enrol online today.</p>"}]
    channel, basis = infer_channel(online)
    assert channel == "Online" and basis and basis[0]["page"] == "u1"
    physical = [{"url": "u2", "html": "<p>Visit us at our office on Ring Road. Pay in cash.</p>"}]
    assert infer_channel(physical)[0] == "Physical"
    both = [{"url": "u3", "html": "<p>Add to cart now, or visit us at our showroom.</p>"}]
    assert infer_channel(both)[0] == "Both"
    assert infer_channel([{"url": "u4", "html": "<p>Hello</p>"}]) == ("Undetermined", [])


def test_api_get_falls_back_to_the_chosen_computer(monkeypatch):
    from src import fetcher

    class Relay:
        name = "cogni server"
        def text(self, url):
            return '{"ok": 1}'

    class Broken:
        def get(self, *a, **k):
            raise OSError("blocked")
    monkeypatch.setattr(fetcher, "_client", Broken())
    fetcher.configure_remote(Relay(), "auto")
    try:
        reply = fetcher.api_get("https://example.test/x", {"a": 1})
        assert reply.json() == {"ok": 1}
    finally:
        fetcher.configure_remote(None, "off")


def test_remote_parsers():
    from src import remote
    hits = remote._parse_cloud_search("[1] Title one\nhttps://a.test/x\nsnippet here\n\n[2] Two\nhttps://b.test")
    assert [h["href"] for h in hits] == ["https://a.test/x", "https://b.test"]
    duck = remote._parse_duck_text("Result title\nexample.com/page\nA snippet")
    assert duck and duck[0]["href"] == "https://example.com/page"


def test_tiktok_remote_parsing():
    out = 'ELEMENTS:\n[1] link "Shop" -> /@kofi.shop\n[2] link "Other" -> https://x.test/y'
    anchors = tiktok.anchors_from_reads([out])
    assert anchors == [{"href": "https://www.tiktok.com/@kofi.shop", "text": "Shop"}]
    assert tiktok._count("1.2K") == 1200 and tiktok._count("3M") == 3_000_000 and tiktok._count("x") == 0


def test_relay_jobs_open_the_browser_by_default_and_read_in_the_background_only_when_chosen():
    from src import remote
    sent = []

    def home(action, body, timeout=20):
        sent.append((action, body))
        return {"id": "j1"}
    relay = remote.Relay("d1", "cogni server", home=home)
    relay._make({"action": "open", "url": "https://example.test"})
    quiet = remote.Relay("d1", "cogni server", home=home, visible=False)
    quiet._make({"action": "open", "url": "https://example.test"})
    quiet._make({"action": "open", "url": "https://example.test"}, visible=True)
    assert [s[1]["args"]["visible"] for s in sent] == [True, False, True]  # by default the chosen computer's browser opens the page, as it always did


def test_browse_waits_for_a_person_to_log_in():
    from src import remote
    reads = iter(["PAGE: Log in\nTEXT:\nLog in to TikTok", 'TEXT:\nx\n\nELEMENTS\n[1] link "Shop" -> /@kofi.shop'])
    log = []

    def home(action, body, timeout=20):
        if action == "job_create":
            log.append(body["args"]["action"])
            return {"id": "j%d" % len(log)}
        act = log[int(body["id"][1:]) - 1]
        text = "PAGE: Log in\nTEXT:\nLog in to TikTok" if act == "open" else next(reads)
        return {"status": "done", "result": text}
    relay = remote.Relay("d", "srv", home=home, sleep=lambda s: None)
    told = []
    out = relay.browse("https://www.tiktok.com/search/video?q=a", wait={
        "needed": lambda outs: "log in" in outs[0].lower(), "ready": lambda outs: bool(tiktok.anchors_from_reads(outs)),
        "minutes": 5, "notify": lambda: told.append(1)})
    assert told and "/@kofi.shop" in out[0] and log.count("read") == 2


def test_login_wall_is_recognised():
    assert tiktok.login_wall("Log in to search for popular content\nUse QR code\nContinue with Google")
    assert not tiktok.login_wall("kumasi shop  Videos  Top")


def test_browse_notices_a_login_pop_up_that_appears_late():
    from src import remote
    log = []
    later = iter(['TEXT:\nLog in to search for popular content\nELEMENTS\n[1] button "Log in"',
                  'TEXT:\nx\nELEMENTS\n[1] link "Shop" -> /@kofi.shop'])

    def home(action, body, timeout=20):
        if action == "job_create":
            log.append(body["args"]["action"])
            return {"id": "j%d" % len(log)}
        act = log[int(body["id"][1:]) - 1]
        return {"status": "done", "result": "TEXT:\nLoading\nELEMENTS\n(none)" if act == "open" else next(later)}
    relay = remote.Relay("d", "srv", home=home, sleep=lambda s: None)
    told = []
    out = relay.browse("https://www.tiktok.com/search/video?q=a", wait={
        "needed": lambda outs: any(tiktok.login_wall(o) or tiktok.LOGIN_BUTTON.search(o) for o in outs),
        "ready": lambda outs: bool(tiktok.anchors_from_reads(outs)) and not any(tiktok.login_wall(o) for o in outs),
        "settle": 4, "minutes": 5, "notify": lambda: told.append(1)})
    assert told and "/@kofi.shop" in out[0]


def test_swap_script_resets_pyinstaller_state_before_relaunch():
    from src import updater
    script = updater.build_swap_script("C:\\t\\new.exe", "C:\\Apps\\TillScout.exe")
    assert "set PYINSTALLER_RESET_ENVIRONMENT=1" in script and "set _MEIPASS2=" in script
    assert script.index("PYINSTALLER_RESET_ENVIRONMENT") < script.index("start ")


def test_login_gate_opens_login_and_waits_for_the_person():
    import threading
    pages = []

    class Relay:
        name = "srv"
        def __init__(self):
            self.reads = iter(['URL: https://www.tiktok.com/login\nTEXT:\nLog in', 'URL: https://www.tiktok.com/foryou\nELEMENTS\n[1] link "Upload"'])
        def page(self, url=None):
            pages.append(url)
            if url == "https://www.tiktok.com/":
                return 'ELEMENTS\n[1] button "Log in"'
            if url:
                return "ok"
            return next(self.reads)
    events = []
    ok = tiktok.login_gate(Relay(), lambda m, p=None, row=None, login=None: events.append((m, login)), lambda: False, sleep=lambda s: None)
    assert ok and "https://www.tiktok.com/login" in pages
    assert (None, True) in events and (None, False) in events


def test_login_gate_skips_when_already_signed_in():
    class Relay:
        def page(self, url=None):
            return 'URL: https://www.tiktok.com/foryou\nELEMENTS\n[1] link "Upload"'
    assert tiktok.login_gate(Relay(), lambda *a, **k: None, lambda: False) is True


# ---- rule-based page reading (no AI) ----
def _one_page(html, source="company website"):
    return [{"url": "https://shop.test/", "html": html, "source": source}]


def test_signals_read_structured_data_logos_and_checkout():
    from src import signals
    html = ('<script type="application/ld+json">{"@type":"Store","paymentAccepted":"Cash, MTN MoMo"}</script>'
            '<img src="/i/visa.svg" alt="Visa"><i class="fa fa-cc-mastercard"></i>'
            '<input type="radio" name="payment_method" value="cod"><label>Cash on delivery</label>')
    found = {(e["category"], e["term"], e["how"]) for e in signals.analyse(_one_page(html), {})["evidence"]}
    assert ("Mobile money", "MTN MoMo", "structured data") in found
    assert ("Cards", "Visa", "logo") in found and ("Cards", "Mastercard", "logo") in found
    assert ("Cash and physical", "cash on delivery", "checkout") in found


def test_signals_ignore_negated_and_gift_card_wording():
    from src import signals
    html = "<p>We do not accept cheque. Gift card payments are welcome. We take Visa.</p>"
    result = signals.analyse(_one_page(html), {"Cards": ["Visa", "gift card"], "Cash and physical": ["cheque"]})
    terms = {e["term"] for e in result["evidence"]}
    assert terms == {"Visa"}
    assert {i["why"] for i in result["ignored"]} == {"the sentence says it is not accepted", "gift card, voucher or loyalty wording"}


def test_signals_mask_numbers_and_find_code_keys_and_commerce():
    from src import signals
    html = ('<p>Pay with MoMo on 0244123456. Account Number: 1234567890123 Ecobank. Visit us in Osu, Accra.</p>'
            "<script>PaystackPop.setup({key:'pk_live_abcdefghijklmnop'})</script><a href='https://wa.me/233244123456'>Chat</a>"
            '<button>Add to cart</button>')
    result = signals.analyse(_one_page(html), {})
    shown = " ".join(e["quote"] for e in result["evidence"])
    assert "0244123456" not in shown and "1234567890123" not in shown
    assert any(s["provider"] == "Paystack" for s in result["provider_signals"])
    commerce = result["commerce"]
    assert any(x["what"] == "WhatsApp" for x in commerce["channels"]) and commerce["online"] and commerce["physical"]
    assert result["coverage"]["pages"] == 1 and result["coverage"]["scripts"] == 1


def test_engine_infers_channel_from_shop_markup(monkeypatch):
    from src import engine
    page = {"ok": True, "url": "https://shop.test/", "html": "<html><body><button>Add to cart</button></body></html>"}
    monkeypatch.setattr(engine, "get_page", lambda url, use_browser=True: page)
    monkeypatch.setattr(engine, "search_payment_snippets", lambda *a, **k: [])
    result = engine.investigate("Shop", "https://shop.test/", use_browser=False, delay=0)
    assert result["channel"] == "Online" and result["channel_source"] == "inferred"
    assert result["coverage"]["pages"] >= 1


def test_sitemap_and_common_paths_and_embedded_data():
    from src import discover, signals
    xml = "<urlset><url><loc>https://shop.test/how-to-pay</loc></url><url><loc>https://other.com/x</loc></url><url><loc>https://shop.test/a.jpg</loc></url></urlset>"
    assert list(discover.sitemap_links(xml, "https://shop.test/")) == ["https://shop.test/how-to-pay"]
    assert "https://shop.test/checkout" in discover.common_urls("https://shop.test/x")
    html = '<script id="__NEXT_DATA__" type="application/json">{"props":{"faq":"You can pay with Vodafone Cash or Visa at checkout"}}</script>'
    got = {e["term"] for e in signals.analyse(_one_page(html))["evidence"]}
    assert {"Vodafone Cash", "Visa"} <= got


def test_deeper_reading_scripts_requests_links_and_frames():
    from src import signals
    providers = {"Paystack": {"region": "Africa", "text": ["Paystack"], "code": ["js.paystack.co"]}}
    assert signals.scan_script("var a=PaystackPop.setup({key:'pk_live_abcdefghijklmnop'})", "https://s.test/app.js", "https://s.test/", providers)
    assert signals.scan_script("load('https://js.paystack.co/v1/inline.js')", "https://s.test/b.js", "https://s.test/", providers)[0]["provider"] == "Paystack"
    seen = signals.from_requests(["https://js.stripe.com/v3/", "https://x.test/a.png"], "https://s.test/", providers)
    assert [s["provider"] for s in seen] == ["Stripe"]
    html = ('<a href="https://paystack.com/pay/kofi-shop">Pay</a><a href="https://wa.me/c/233244123456">Catalog</a><a href="tel:*170%23">Dial</a>'
            '<iframe src="/pay-frame"></iframe><script src="/static/checkout.js"></script><script src="https://www.google-analytics.com/a.js"></script>')
    page = {"url": "https://s.test/", "html": html, "source": "company website"}
    names = {s["provider"] for s in signals.analyse([page], {})["provider_signals"]}
    assert {"Paystack", "WhatsApp catalog"} <= names
    assert signals.script_urls([page]) == ["https://s.test/static/checkout.js"]
    assert signals.frame_urls([page]) == ["https://s.test/pay-frame"]


# ---- pictures, accounts, changes, controls ----
def test_ocr_lines_are_put_back_in_reading_order_and_noise_is_dropped():
    from src import ocr
    box = lambda x, y: [[x, y], [x + 80, y], [x + 80, y + 20], [x + 0, y + 20]]  # noqa: E731
    pieces = [(box(200, 12), "MoMo", 0.9), (box(10, 10), "Pay with", 0.9), (box(10, 60), "Visa", 0.95), (box(10, 120), "smudge", 0.2)]
    assert ocr.lines_from(pieces) == ["Pay with MoMo", "Visa"]
    assert ocr.worth_reading("Pay with MTN MoMo 0244123456") and not ocr.worth_reading("a b")
    page = ocr.as_page("Cash on delivery <b>", "https://x.test/a.jpg#picture")
    assert "&lt;b&gt;" in page["html"]


def test_ocr_reads_a_generated_picture_when_installed():
    from src import ocr
    if not ocr.available():
        return
    from io import BytesIO
    from PIL import Image, ImageDraw, ImageFont
    image = Image.new("RGB", (700, 120), "white")
    try:
        font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 36)
    except OSError:
        return
    ImageDraw.Draw(image).text((20, 30), "Cash on delivery Visa", fill="black", font=font)
    buffer = BytesIO()
    image.save(buffer, "PNG")
    assert "delivery" in ocr.read_bytes(buffer.getvalue()).lower()


def test_candidate_images_prefer_payment_pictures():
    from src import ocr
    html = '<img src="/logo.png"><img src="/img/how-to-pay-banner.jpg"><div style="background-image:url(/img/hero.jpg)"></div><img src="/x.svg">'
    found = ocr.candidate_images([{"url": "https://s.test/", "html": html, "source": "company website"}])
    assert found[0].endswith("how-to-pay-banner.jpg") and any(u.endswith("hero.jpg") for u in found) and not any(u.endswith("x.svg") for u in found)


def test_forwarding_pages_are_followed():
    from src import discover
    assert discover.forwarding_address('<meta http-equiv="refresh" content="0; url=/shop/">', "https://a.test/") == "https://a.test/shop/"
    assert discover.forwarding_address('<script>window.location.href = "https://b.test/home"</script>', "https://a.test/") == "https://b.test/home"
    assert discover.forwarding_address("<p>" + "word " * 200 + "</p>", "https://a.test/") is None


def test_tiktok_account_payment_reading_and_link_in_bio():
    from src import social
    row = {"name": "Ama", "bio": "Accra | DM to order | delivery nationwide | pay on delivery or MoMo 0244123456", "videos": [{"caption": "Visa accepted"}],
           "link": "https://linktr.ee/ama", "phones": ["+233244123456"]}
    fetch = lambda url: {"ok": True, "url": url, "html": '<a href="https://ama.test">Shop</a><a href="https://wa.me/233244123456">Chat</a><a href="https://paystack.com/pay/ama">Pay</a>'}  # noqa: E731
    out = social.enrich_row(row, fetch)
    assert out["payment"]["channel"] == "Both" and "Visa" in out["payment"]["methods"]
    assert any(c["what"] == "Orders by direct message" for c in out["payment"]["cues"])
    assert out["payment"]["payment_links"] and social.best_website(out) == "https://ama.test"
    assert out["phone_networks"] == {"MTN": ["******456"]} and "0244123456" not in str(out["payment"])
    assert "233244123456" in out["whatsapp"]
    assert len(social.expand_queries(["a"], "wide")) > 100 and social.expand_queries(["a", "a"]) == ["a"]


def test_changes_since_last_check():
    from src import compare
    old = {"channel": "Online", "status": "ok", "created": "2026-01-01", "methods": [{"term": "Visa"}], "providers": [{"provider": "Paystack"}], "commerce": {"platform": "WooCommerce"}}
    new = {"channel": "Both", "status": "ok", "methods": [{"term": "Visa"}, {"term": "cash on delivery"}], "providers": [], "commerce": {"platform": "Shopify"}}
    texts = [i["text"] for i in compare.changes(old, new)["items"]]
    assert "Payment method now found: cash on delivery" in texts and "Provider no longer found: Paystack" in texts
    assert any("changed from Online to Both" in t for t in texts) and any("WooCommerce to Shopify" in t for t in texts)
    assert compare.changes(None, new) is None


def test_more_page_facts_forms_badges_policies():
    from src import signals
    html = ('<html lang="en"><form><input name="cardnumber"><input autocomplete="cc-exp"><select name="network"><option>MTN</option></select><input name="momo_number"></form>'
            '<p>Secure checkout. Refund policy. Terms and conditions. Pay in instalments. GHS 50 GHS 200.</p></html>')
    result = signals.analyse(_one_page(html), {})
    more = result["commerce"]["more"]
    assert more["fields"]["card"] and "MTN" in more["fields"]["networks"] and more["deposit_or_instalments"]
    assert "Refund or return policy" in more["policies"] and more["prices"]["highest"] == 200
    assert {"card details collected on the site", "mobile money entered on the site"} <= {e["term"] for e in result["evidence"]}


def test_reading_depth_settings_are_cleaned(tmp_path, monkeypatch):
    from src import settings
    monkeypatch.setenv("TILLSCOUT_HOME", str(tmp_path))
    cleaned = settings._clean({"read_depth": "bogus", "page_delay": 99, "skip_words": " blog \n\n careers ", "mobile_view": 1})
    assert cleaned["read_depth"] == "standard" and cleaned["page_delay"] == 3.0 and cleaned["skip_words"] == "blog\ncareers" and cleaned["mobile_view"] is True


def test_engine_respects_skip_words_and_depth(monkeypatch):
    from src import engine
    home = {"ok": True, "url": "https://s.test/", "html": '<a href="/blog/pay-with-visa">Pay</a><a href="/payment">Payment</a>'}
    opened = []

    def fake(url, use_browser=True):
        opened.append(url)
        return home if url == "https://s.test/" else {"ok": True, "url": url, "html": "<p>x</p>"}
    monkeypatch.setattr(engine, "get_page", fake)
    monkeypatch.setattr(engine, "search_payment_snippets", lambda *a, **k: [])
    engine.investigate("S", "https://s.test/", use_browser=False, delay=0, options={**engine.DEPTHS["quick"], "skip_words": ["blog"]})
    assert "https://s.test/payment" in opened and not any("blog" in u for u in opened) and not any(u.endswith("/checkout") for u in opened)


# ---- social pages and TikTok reliability ----
def test_social_links_are_recognised_and_shares_left_out():
    from src import socialpages as sp
    assert sp.classify("https://www.instagram.com/kofishop/")["handle"] == "kofishop"
    assert sp.classify("https://www.instagram.com/p/abc/") is None and sp.classify("https://www.facebook.com/sharer/sharer.php?u=x") is None
    assert sp.classify("https://facebook.com/profile.php?id=123456")["handle"] == "123456"
    assert sp.classify("https://youtube.com/@kofi")["platform"] == "YouTube" and sp.classify("https://t.me/kofichan")["platform"] == "Telegram"
    assert sp.classify("https://www.linkedin.com/company/kofi-ltd/")["handle"] == "kofi-ltd" and sp.classify("https://example.com/x") is None
    found = sp.find_in_text("IG: instagram.com/kofishop and fb.com/kofi.shop, TikTok tiktok.com/@kofi")
    assert {f["platform"] for f in found} == {"Instagram", "Facebook", "TikTok"}


def test_instagram_page_is_parsed_and_matched_to_the_account():
    from src import socialpages as sp
    html = ('<meta property="og:title" content="Kofi Shop (@kofishop) • Instagram photos">'
            '<meta property="og:description" content="12.3K Followers, 300 Following, 120 Posts - Kofi Shop (@kofishop) on Instagram: &quot;Accra | DM to order | pay on delivery | MoMo 0244123456&quot;">')
    page = sp.parse_page(html, "https://instagram.com/kofishop")
    assert page["name"] == "Kofi Shop" and page["counts"]["followers"] == 12300 and "+233244123456" in page["phones"]
    row = {"name": "Kofi Shop", "handle": "kofishop", "phones": ["+233244123456"], "bio": "IG instagram.com/kofishop"}
    confidence, reasons = sp.match(row, {**page, "handle": "kofishop", "platform": "Instagram", "linked_from_base": True})
    assert confidence == "High" and "shares a phone or WhatsApp number" in reasons
    assert sp.match({"name": "Other Ltd", "phones": ["+233200000000"]}, {**page, "handle": "x"})[0] in ("None", "Low")


def test_read_profiles_keeps_matches_drops_unrelated_guesses_and_merges_contacts():
    from src import socialpages as sp
    pages = {"https://www.instagram.com/kofishop/": '<meta property="og:title" content="Kofi Shop (@kofishop) • Instagram"><meta property="og:description" content="5K Followers - Kofi Shop (@kofishop) on Instagram: &quot;Order on 0201234567 deliver nationwide&quot;">',
             "https://www.facebook.com/kofishop": '<meta property="og:title" content="Totally Different Business"><meta property="og:description" content="Other things. 10 likes">'}
    lookup = lambda url: next((v for k, v in pages.items() if k.split("//www.")[1].rstrip("/") in url), "")  # noqa: E731
    fetch = lambda url: {"ok": bool(lookup(url)), "url": url, "html": lookup(url)}  # noqa: E731
    row = {"handle": "kofishop", "name": "Kofi Shop", "bio": "Accra shop. instagram.com/kofishop", "phones": ["+233201234567"], "emails": [], "whatsapp": [], "link": ""}
    kept = sp.read_profiles(row, fetch)
    assert [p["platform"] for p in kept] == ["Instagram"] and kept[0]["match"] == "High"
    assert any(c["what"] == "Delivery offered" for c in kept[0]["payment"]["cues"])


def test_tiktok_profile_fallback_and_challenge_kinds_and_checkpoint(tmp_path):
    from src import tiktok
    dom = {"title": "kofishop", "name": "Kofi Shop", "bio": "DM to order", "followers": "12.5K", "link": "https://www.tiktok.com/link/v2?q=https%3A%2F%2Fkofi.test", "videos": [{"url": "u", "caption": "c"}]}
    parsed = tiktok.parse_profile_dom(dom)
    assert parsed["followers"] == 12500 and parsed["link"] == "https://kofi.test" and tiktok.parse_profile_dom({}) == {}
    assert tiktok.challenge_kind("Drag the slider to complete the puzzle") == "captcha"
    assert tiktok.challenge_kind("Too many requests. Try again later") == "limit"
    assert tiktok.challenge_kind("Log in to search for popular content") == "login" and tiktok.challenge_kind("ok", status=429) == "limit"
    assert tiktok.challenge_kind("Ghana shops") == ""
    path = str(tmp_path / "c.json")
    one = tiktok.Checkpoint(path, ["a", "b"])
    one.state.update(done=["a"], seen={"kofi": {"videos": [], "text": "", "queries": ["a"]}})
    one.save()
    assert tiktok.checkpoint_summary(path)["done"] == 1
    assert tiktok.Checkpoint(path, ["a", "b"]).load() and not tiktok.Checkpoint(path, ["different"]).load()
    one.clear()
    assert tiktok.checkpoint_summary(path) is None


def test_engine_reads_social_pages_linked_from_the_site(monkeypatch):
    from src import engine
    home = {"ok": True, "url": "https://s.test/", "html": '<a href="https://www.instagram.com/kofishop/">IG</a><a href="https://www.facebook.com/sharer/sharer.php?u=1">share</a>'}
    ig = '<meta property="og:title" content="Kofi Shop (@kofishop) • Instagram"><meta property="og:description" content="5K Followers - Kofi Shop on Instagram: &quot;Pay with Visa or MoMo&quot;">'

    def fake(url, use_browser=True):
        return home if url == "https://s.test/" else {"ok": "instagram" in url, "url": url, "html": ig if "instagram" in url else ""}
    monkeypatch.setattr(engine, "get_page", fake)
    monkeypatch.setattr(engine, "search_payment_snippets", lambda *a, **k: [])
    result = engine.investigate("Kofi Shop", "https://s.test/", use_browser=False, delay=0)
    assert [p["platform"] for p in result["social"]] == ["Instagram"]
    assert {"Visa", "MoMo"} <= {m["term"] for m in result["methods"]}


class _FakeMouse:
    def wheel(self, *a):
        pass


class _FakeLocator:
    def __init__(self, page):
        self.page = page

    def count(self):
        return 1 if self.page.mode == "search" else 0


class _FakePage:
    """Stands in for a TikTok tab: a search page that lists two accounts, and profile pages in the page's own DOM."""
    mouse = _FakeMouse()

    def __init__(self, blocked_first=False):
        self.mode, self.handle, self.blocked = "search", "", blocked_first

    def goto_url(self, url):
        self.mode = "search" if "/search/" in url or "/tag/" in url else "profile"
        self.handle = url.rsplit("@", 1)[-1] if "@" in url else ""

    def locator(self, selector):
        return _FakeLocator(self)

    def inner_text(self, selector, timeout=0):
        return "Drag the slider to verify" if self.blocked else "ok"

    def wait_for_timeout(self, ms):
        pass

    def bring_to_front(self):
        pass

    def content(self):
        return "<html></html>"

    def evaluate(self, script):
        if "href*=\"/@\"" in script:
            return [{"href": "https://www.tiktok.com/@ama/video/1", "text": "Accra delivery order"}, {"href": "https://www.tiktok.com/@kofi/video/2", "text": "Accra shop order"}]
        return {"title": self.handle, "name": self.handle.title(), "bio": "Accra | DM to order | delivery nationwide | MoMo", "followers": "3K",
                "link": "https://linktr.ee/" + self.handle, "videos": [{"url": "https://www.tiktok.com/@%s/video/9" % self.handle, "caption": "pay on delivery"}]}

    def close(self):
        pass


class _FakeContext:
    def __init__(self, page):
        self._page = page
        self.pages = []

    def new_page(self):
        self.pages = [self._page]
        return self._page

    def close(self):
        pass


def test_tiktok_collect_end_to_end_with_a_fake_browser(tmp_path, monkeypatch):
    import contextlib
    import playwright.sync_api as sync_api
    from src import tiktok
    page = _FakePage()
    monkeypatch.setattr(sync_api, "sync_playwright", lambda: contextlib.nullcontext(object()))
    monkeypatch.setattr(tiktok, "_open_context", lambda *a, **k: _FakeContext(page))
    monkeypatch.setattr(tiktok, "goto_with_retry", lambda p, url, **k: p.goto_url(url))
    monkeypatch.setattr("src.fetcher.get_page", lambda url, use_browser=False: {"ok": True, "url": url, "html": '<a href="https://ama.test">Shop</a>'} if "linktr" in url else {"ok": False, "url": url, "html": "", "error": "x"})
    messages = []
    batch = tiktok.collect(["accra shop", "#ghanafashion"], max_profiles=5, scrolls=1, progress=messages.append, data_dir_path=str(tmp_path), pace="fast", social_browser=False)
    assert {r["handle"] for r in batch["rows"]} == {"ama", "kofi"} and batch["count"] == 2
    row = next(r for r in batch["rows"] if r["handle"] == "ama")
    assert row["payment"]["channel"] in ("Both", "Online") and row["hub"]["websites"] == ["https://ama.test"] and row["new"]
    assert tiktok.checkpoint_summary(str(tmp_path / "tiktok-checkpoint.json")) is None  # finished runs leave nothing to resume


def test_tiktok_collect_waits_for_a_person_instead_of_solving_a_check(tmp_path, monkeypatch):
    import contextlib
    import playwright.sync_api as sync_api
    from src import tiktok
    page = _FakePage(blocked_first=True)
    cleared = {"n": 0}
    original = page.wait_for_timeout

    def waiting(ms):  # the person completes the check after a few polls
        cleared["n"] += 1
        if cleared["n"] > 3:
            page.blocked, page.mode = False, "search"
        original(ms)
    page.wait_for_timeout = waiting
    monkeypatch.setattr(sync_api, "sync_playwright", lambda: contextlib.nullcontext(object()))
    monkeypatch.setattr(tiktok, "_open_context", lambda *a, **k: _FakeContext(page))
    monkeypatch.setattr(tiktok, "goto_with_retry", lambda p, url, **k: (p.goto_url(url), setattr(p, "mode", "blocked" if p.blocked else p.mode)) and None)
    monkeypatch.setattr("src.fetcher.get_page", lambda url, use_browser=False: {"ok": False, "url": url, "html": "", "error": "x"})
    events = []
    tiktok.collect(["accra shop"], max_profiles=2, scrolls=1, progress=events.append, data_dir_path=str(tmp_path), pace="fast", social_browser=False, beep=False)
    texts = " ".join(e["message"] for e in events)
    assert "does not solve it" in texts and any(e.get("login") is True for e in events) and any(e.get("login") is False for e in events)


def test_txt_list_with_company_names_and_sites(tmp_path):
    from src import bulk
    path = tmp_path / "list.txt"
    path.write_text("Kofi Shop\nhttps://example.com/shop\nAma Traders Ltd\nkofi shop\n", encoding="utf-8")
    found = bulk.read_entries(str(path))
    assert [s["domain"] for s in found["sites"]] == ["example.com"]
    assert [n["name"] for n in found["names"]] == ["Kofi Shop", "Ama Traders Ltd"]


def test_resolve_names_marks_guesses_and_unfound():
    from src import bulk
    answers = {"Kofi Shop": {"auto": {"url": "https://kofishop.com.gh/", "domain": "kofishop.com.gh", "title": "Kofi"}, "candidates": []},
               "Ama": {"auto": None, "candidates": [{"url": "https://other.com/", "domain": "other.com", "title": "x"}]},
               "Nobody": {"auto": None, "candidates": []}}
    sites, unresolved = bulk.resolve_names([{"name": n, "input": "", "domain": "", "rows": 1} for n in answers], lambda n: answers[n])
    assert [s["resolution"]["needs_check"] for s in sites] == [False, True] and [u["name"] for u in unresolved] == ["Nobody"]
    assert bulk.unresolved_row(unresolved[0])["unresolved"]


def test_bulk_resumes_from_checkpoint_and_retries_failures(tmp_path):
    from src import bulk
    sites = [{"name": "A", "input": "a.test", "domain": "a.test", "rows": 1}, {"name": "B", "input": "b.test", "domain": "b.test", "rows": 1}]
    cp = bulk.BulkCheckpoint(str(tmp_path / "cp.json"), bulk.list_key(sites))
    calls = {"b": 0}

    def investigate(name, url):
        if name == "B":
            calls["b"] += 1
            if calls["b"] == 1:
                raise RuntimeError("flaky")
        return {"channel": "Online", "methods": [], "providers": [], "status": "ok"}
    lookup = lambda domain, **k: {"domain": domain, "resolves": True, "flags": []}  # noqa: E731
    batch = bulk.run_bulk(sites, {"payments": True, "crawl_workers": 2}, lookup=lookup, investigate=investigate, checkpoint=cp)
    assert all(r.get("payments") for r in batch["rows"]) and calls["b"] == 2
    again = bulk.BulkCheckpoint(str(tmp_path / "cp.json"), bulk.list_key(sites))
    again.load()
    assert set(again.rows) == {"a.test", "b.test"}
    second = bulk.run_bulk(sites, {"payments": True}, lookup=lookup, investigate=investigate, prefilled=again.rows)
    assert second["report"]["reused"] == 2 and calls["b"] == 2


def test_fetch_page_retries_busy_replies(monkeypatch):
    import httpx
    from src import fetcher
    monkeypatch.setattr(fetcher, "can_fetch", lambda url: True)
    monkeypatch.setattr("time.sleep", lambda s: None)
    req = httpx.Request("GET", "https://retry.test/")
    replies = iter([httpx.Response(503, request=req), httpx.Response(200, text="hello", request=req)])
    monkeypatch.setattr(fetcher._client, "get", lambda url, timeout=0: next(replies))
    assert fetcher.fetch_page("https://retry.test/")["ok"]
    monkeypatch.setattr(fetcher._client, "get", lambda url, timeout=0: httpx.Response(403, request=req))
    assert fetcher.fetch_page("https://refuse.test/")["error"] == "HTTP status 403"


def test_browser_skips_heavy_and_tracking_requests_and_caches(monkeypatch):
    from src import fetcher

    class Req:
        def __init__(self, kind, url):
            self.resource_type, self.url = kind, url

    class Route:
        def __init__(self, request):
            self.request, self.done = request, ""

        def abort(self):
            self.done = "abort"

        def continue_(self):
            self.done = "go"
    results = {}
    for kind, url in (("image", "https://a.test/x.png"), ("script", "https://www.googletagmanager.com/gtm.js"), ("script", "https://a.test/app.js"), ("document", "https://a.test/")):
        route = Route(Req(kind, url))
        fetcher._route(route)
        results[url] = route.done
    assert results == {"https://a.test/x.png": "abort", "https://www.googletagmanager.com/gtm.js": "abort", "https://a.test/app.js": "go", "https://a.test/": "go"}
    renderer = fetcher._Renderer()
    calls = []
    monkeypatch.setattr(renderer, "submit", lambda job, wait: calls.append(job) or {"status": 200, "html": "<p>x</p>", "url": job[0], "requests": []})
    renderer.render("https://a.test/", 5)
    renderer.render("https://a.test/", 5)
    assert len(calls) == 1


def test_certainty_levels_and_store_probes():
    from src import verify
    ev = [{"category": "Mobile money", "term": "MTN MoMo", "page": "https://s.test/checkout", "source": "checkout test", "how": "checkout test"},
          {"category": "Cards", "term": "Visa", "page": "https://s.test/", "source": "company website", "how": "logos"},
          {"category": "Cash and physical", "term": "cash", "page": "https://s.test/about", "source": "company website", "how": "wording"},
          {"category": "Bank transfer", "term": "bank transfer", "page": "https://other.test/", "source": "search", "how": "wording"}]
    got = verify.method_certainty(ev)
    assert [got[k]["level"] for k in [("Mobile money", "MTN MoMo"), ("Cards", "Visa"), ("Cash and physical", "cash"), ("Bank transfer", "bank transfer")]] == ["Confirmed", "Confirmed", "Stated", "Reported by others"]
    assert verify.channel_certainty("methods", [], got, {}, {})["level"] == "Confirmed"
    only_stated = {("a", "b"): {"level": "Stated", "why": ""}}
    assert verify.channel_certainty("methods", [], only_stated, {}, {})["level"] == "Stated"
    guess = verify.channel_certainty("inferred", [], {}, {"selling": False, "facts": []}, {"added": False})
    assert guess["level"] == "Not confirmed" and guess["next"]
    text = {"https://s.test/products.json?limit=3": '{"products":[{"title":"Phone","variants":[{"price":"500.00"}]}]}'}
    probe = verify.store_probes("https://s.test/", "Shopify", lambda url: text.get(url, ""))
    assert probe["selling"] and "Phone" in probe["facts"][0]["quote"]
    assert verify.channel_certainty("inferred", [], {}, probe, {"added": False})["level"].startswith("Confirmed (sells")


def test_bulk_reads_names_and_sites_in_every_file_kind(tmp_path):
    from src import bulk
    path = tmp_path / "mix.txt"
    path.write_text("Kofi Shop - kofishop.com\nAma Ltd\nwww.yaw.com.gh\nhello@bar.com\n", encoding="utf-8")
    found = bulk.read_entries(str(path))
    assert [(s["domain"], s["name"]) for s in found["sites"]] == [("kofishop.com", "Kofi Shop"), ("yaw.com.gh", "")]
    assert [n["name"] for n in found["names"]] == ["Ama Ltd", "hello@bar.com"] or [n["name"] for n in found["names"]] == ["Ama Ltd"]


def test_tax_facts_identifiers_links_and_review(tmp_path):
    from src import compliance
    page = {"url": "https://a.test/", "source": "company website", "html": '<p>TIN: C0012345678. VAT inclusive. Reg No: CS123456789. Call 024 412 3456, hello@a.test</p>'
            '<script>fbq("init","123456789012345");ga("G-ABC12345XY");var k="pk_live_abcdefghijklmnopqrstuvwxyz123456"</script>'}
    tax = compliance.tax_facts([page])
    assert tax["tin"] == ["C0012345678"] and tax["vat"] and any("CS123456789" in r for r in tax["registration"])
    ids = compliance.identifiers([page])
    assert ids["Meta pixel"] == ["123456789012345"] and ids["Ghana phone"] == ["+233244123456"] and "Paystack key" in ids and ids["Email domain"] == ["a.test"]
    rows = [{"domain": "a.test", "identifiers": ids}, {"domain": "b.test", "identifiers": {"Meta pixel": ["123456789012345"], "Email domain": ["a.test"]}}, {"domain": "c.test", "identifiers": {"Email domain": ["a.test"]}}]
    groups = compliance.related(rows)
    assert groups == [{"sites": ["a.test", "b.test"], "shared": [{"kind": "Meta pixel", "value": "123456789012345"}]}]
    result = {"channel": "Online", "domain": "shop.com.gh", "commerce": {"currencies": ["GHS"], "address": [], "channels": []}, "methods": [{"term": "MTN MoMo"}], "channel_certainty": {"level": "Confirmed"}}
    quiet = compliance.review(result, {"tin": [], "registration": [], "vat": []})
    assert quiet["priority"] == "High" and any("no tax number" in r for r in quiet["reasons"])
    assert compliance.review(result, tax)["priority"] == "Medium"
    saved = compliance.snapshot(b"\x89PNG data", str(tmp_path / "ev"), "a.test", "https://a.test/")
    assert len(saved["sha256"]) == 64 and saved["file"].endswith(".png")


def test_bulk_summary_keeps_single_check_detail_and_overview():
    from src import bulk
    result = {"channel": "Online", "channel_label": "Online", "channel_certainty": {"level": "Confirmed", "reasons": ["x"], "next": ""},
              "methods": [{"term": "Visa", "certainty": "Confirmed"}], "providers": [{"provider": "Paystack"}], "status": "ok", "checkout_options": ["Card"],
              "commerce": {"platform": "WooCommerce", "currencies": ["GHS"]}, "review": {"priority": "High", "score": 6, "reasons": []}, "social": [], "coverage": {"scripts_read": 3}}
    summary = bulk.summarise_payments(result)
    assert summary["method_certainty"] == {"Visa": "Confirmed"} and summary["platform"] == "WooCommerce" and summary["checkout_options"] == ["Card"]
    o = bulk.overview([{"payments": summary}, {"payments": None}])
    assert o["checked"] == 1 and o["channels"] == {"Online": 1} and o["priority"] == {"High": 1} and o["providers"] == [("Paystack", 1)]


def test_case_file_is_built_with_evidence_and_picture(tmp_path):
    from docx import Document
    from src import casefile, compliance
    snap = compliance.snapshot(open("assets/tillscout.png", "rb").read() if __import__("os").path.exists("assets/tillscout.png") else b"", str(tmp_path / "ev"), "a.test", "https://a.test/")
    result = {"company": "Kofi Shop", "website": "https://a.test/", "created": "2026-01-01", "status": "ok", "channel": "Online", "channel_label": "Online",
              "channel_certainty": {"level": "Confirmed", "reasons": ["listed on checkout"], "next": ""}, "review": {"priority": "High", "reasons": ["no tax number"]},
              "methods": [{"category": "Cards", "term": "Visa", "confidence": "High", "certainty": "Confirmed", "pages": {"https://a.test/checkout": "company website"}}],
              "evidence": [{"category": "Cards", "term": "Visa", "page": "https://a.test/checkout", "quote": "We accept Visa"}], "providers": [{"provider": "Paystack", "pages": {"https://a.test/": "x"}}],
              "tax": {"tin": ["C0012345678"], "registration": [], "vat": [], "gps": []}, "checkout_options": ["Card"], "store_facts": [], "snapshot": snap,
              "identifiers": {"Meta pixel": ["1"]}, "sources": [{"source": "company website", "url": "https://a.test/"}]}
    path = casefile.build(result, str(tmp_path / "case.docx"))
    text = " ".join(p.text for p in Document(path).paragraphs) + " ".join(c.text for t in Document(path).tables for r in t.rows for c in r.cells)
    assert "We accept Visa" in text and "C0012345678" in text and "Confirmed" in text and "not been verified" in text


def test_bulk_diff_and_registrant_links():
    from src import bulk
    old = [{"domain": "a.test", "payments": {"channel": "Online", "methods": ["Visa"], "providers": []}}]
    new = [{"domain": "a.test", "payments": {"channel": "Both", "methods": ["Visa", "MTN MoMo"], "providers": ["Paystack"]}}, {"domain": "b.test", "payments": {"channel": "Online", "methods": [], "providers": []}}]
    changes = bulk.diff_rows(old, new)
    assert [c["domain"] for c in changes] == ["a.test", "b.test"] and any("New methods: MTN MoMo" in n for n in changes[0]["changes"]) and changes[1]["changes"] == ["New in this run"]
    sites = [{"name": n, "input": n, "domain": n, "rows": 1} for n in ("x.test", "y.test", "z.test")]
    infos = {"x.test": "Kofi Holdings Ltd", "y.test": "Kofi Holdings Ltd", "z.test": "REDACTED FOR PRIVACY"}
    lookup = lambda domain, **k: {"domain": domain, "resolves": True, "flags": [], "registrant": infos[domain]}  # noqa: E731
    investigate = lambda name, url: {"channel": "Online", "methods": [], "providers": [], "status": "ok", "identifiers": {}}  # noqa: E731
    batch = bulk.run_bulk(sites, {"payments": True}, lookup=lookup, investigate=investigate)
    assert batch["links"] == [{"sites": ["x.test", "y.test"], "shared": [{"kind": "Registrant", "value": "kofi holdings ltd"}]}]


RGD_HTML = """<div><table id="search-results-tbl"><caption><span class="caption-info">Retrieved 3 business name(s)</span></caption><tbody id="tblResultsBody">
<tr data-bizcode="CS" data-bizname="KOFI SHOP LIMITED"><td><span>KOFI SHOP LIMITED</span></td><td><span>Company Limited by Shares</span></td></tr>
<tr data-bizcode="BN" data-bizname="KOFI SHOPPING MALL"><td><span>KOFI SHOPPING MALL</span></td><td><span>Sole Proprietor</span></td></tr>
<tr data-bizcode="CS" data-bizname="ENERGY COMMERCIAL BANK LIMITED"><td><span>ENERGY COMMERCIAL BANK LIMITED</span></td><td><span>Company Limited by Shares</span></td></tr>
</tbody></table></div>"""


def test_registrar_general_results_are_parsed_and_searches_planned():
    from src import registry
    rows = registry.parse_rgd_rows(RGD_HTML)
    assert rows[0] == {"name": "KOFI SHOP LIMITED", "code": "CS", "type": "Company Limited by Shares"} and len(rows) == 3
    assert registry.parse_rgd_rows('<div id="no-search-results">No data found</div>') == []
    assert registry.search_queries("Kofi Shop Ltd") == [("sw", "KOFI SHOP"), ("eq", "KOFI SHOP LIMITED"), ("cn", "KOFI")]


def test_registrar_general_lookup_needs_a_near_identical_name(monkeypatch):
    from src import registry

    class Fake:
        def __init__(self, rows):
            self.rows, self.calls = rows, []

        def search(self, name, kind, timeout=60):
            self.calls.append((kind, name))
            return {"rows": self.rows if kind == "sw" else []}
    monkeypatch.setattr(registry, "_rgd", Fake(registry.parse_rgd_rows(RGD_HTML)))
    monkeypatch.setattr(registry, "load_config", lambda: {"name": "RGD", "portal": "rgd", "portal_url": registry.RGD_URL, "search_pages": [registry.RGD_URL]})
    found = registry.lookup("Kofi Shop Ltd", searcher=lambda n, s: [])
    assert found["best"]["name"] == "KOFI SHOP LIMITED" and found["best"]["type"] == "Company Limited by Shares"
    other = registry.lookup("Ghana Commercial Bank", searcher=lambda n, s: [])
    assert other["best"] is None and other["matches"]  # similar names are listed, but are not taken as the same business
    from src import compliance
    result = {"channel": "Online", "domain": "x.com.gh", "commerce": {"currencies": ["GHS"], "address": [], "channels": []}, "methods": [], "channel_certainty": {"level": "Stated"}}
    quiet = compliance.review(result, {"tin": [], "registration": [], "vat": []}, registry=other)
    assert any("Registrar General" in r for r in quiet["reasons"])


def test_remote_pages_are_opened_once_and_extra_tabs_are_closed():
    from src import remote, tiktok
    opened = []

    def home(action, body, timeout=20):
        if action == "job_create":
            opened.append(body["args"]["url"])
            return {"id": f"j{len(opened)}"}
        return {"status": "done", "result": "URL: https://a.test/\n\nhello world " * 3}
    relay = remote.Relay("d1", home=home, sleep=lambda s: None)
    relay.text("https://a.test/")
    relay.text("https://a.test/")
    assert opened == ["https://a.test/"] and relay.opened == 1 and relay._slots._value == 2

    class Ctx:
        def on(self, event, handler):
            self.handler = handler

    class P:
        closed = False

        def close(self):
            self.closed = True
    ctx, main, popup = Ctx(), P(), P()
    tiktok.keep_one_tab(ctx, lambda: main)
    ctx.handler(popup)
    ctx.handler(main)
    assert popup.closed and not main.closed


def test_crawler_list_mode_skips_domain_lookups_and_has_its_own_export(tmp_path):
    from src import bulk, export
    sites = [{"name": "A", "input": "a.test", "domain": "a.test", "rows": 1}]
    called = []
    lookup = lambda *a, **k: called.append(1) or {"domain": "a.test", "resolves": True, "flags": []}  # noqa: E731
    investigate = lambda name, url: {"channel": "Online", "channel_certainty": {"level": "Confirmed"}, "methods": [{"term": "Visa", "certainty": "Confirmed"}],  # noqa: E731
                                     "providers": [{"provider": "Paystack"}], "status": "ok", "review": {"priority": "High", "reasons": ["x"]},
                                     "registry": {"best": {"name": "A LIMITED", "type": "Company Limited by Shares"}, "matches": []}, "social": []}
    batch = bulk.run_bulk(sites, {"payments": True, "facts": False, "kind": "payments", "title": "T"}, lookup=lookup, investigate=investigate)
    assert not called and batch["kind"] == "payments" and batch["rows"][0]["payments"]["methods"] == ["Visa"]
    head, rows = export.payments_table(batch)
    assert head[0] == "Name" and rows[0][3] == "Online" and "A LIMITED (Company Limited by Shares)" in rows[0] and "Paystack" in rows[0]
    path = str(tmp_path / "p.csv")
    export.export_batch(batch, path, "csv")
    assert "Registrar General match" in open(path, encoding="utf-8-sig").read()


def test_tiktok_skips_known_accounts_and_searches_further_for_new_ones(tmp_path, monkeypatch):
    import contextlib
    import playwright.sync_api as sync_api
    from src import tiktok
    page = _FakePage()
    monkeypatch.setattr(sync_api, "sync_playwright", lambda: contextlib.nullcontext(object()))
    monkeypatch.setattr(tiktok, "_open_context", lambda *a, **k: _FakeContext(page))
    monkeypatch.setattr(tiktok, "goto_with_retry", lambda p, url, **k: p.goto_url(url))
    monkeypatch.setattr("src.fetcher.get_page", lambda url, use_browser=False: {"ok": False, "url": url, "html": "", "error": "x"})
    visited = []
    original = _FakePage.goto_url
    monkeypatch.setattr(_FakePage, "goto_url", lambda self, url: (visited.append(url), original(self, url))[1])
    events = []
    batch = tiktok.collect(["accra shop"], max_profiles=3, scrolls=1, progress=events.append, data_dir_path=str(tmp_path), pace="fast", social_browser=False,
                           skip_handles={"ama"}, extra_queries=["#ghanashops"])
    assert {r["handle"] for r in batch["rows"]} == {"kofi"} and all(r["new"] for r in batch["rows"])
    assert not any(url.endswith("@ama") for url in visited)  # an account already in the history is never opened
    assert any("tag/ghanashops" in url for url in visited)  # too few new accounts: wider phrases were tried
    assert any("not already in your history" in n for n in batch["notes"])


def test_recent_results_are_reused_not_checked_again(monkeypatch):
    import importlib
    from datetime import datetime, timezone
    app = importlib.import_module("app")
    now = datetime.now(timezone.utc).isoformat()
    batches = {1: {"rows": [{"domain": "a.test", "payments": {"channel": "Online"}}, {"domain": "b.test", "payments": None, "payments_error": "x"}]}}
    monkeypatch.setattr(app.storage, "list_batches", lambda kind: [{"id": 1, "created": now}] if kind == "payments" else [])
    monkeypatch.setattr(app.storage, "get_batch", lambda i: batches[i])
    found = app.Api._recent_rows(("payments",), True)
    assert list(found) == ["a.test"] and found["a.test"]["reused_from"] == now[:10]


def test_a_site_checked_this_week_is_offered_from_history(monkeypatch):
    import importlib
    from datetime import datetime, timezone
    app = importlib.import_module("app")
    now = datetime.now(timezone.utc).isoformat()
    monkeypatch.setattr(app.storage, "list_runs", lambda: [{"id": 5, "company": "Kofi", "website": "https://www.kofi.com.gh/", "created": now}])
    api = app.Api.__new__(app.Api)
    assert api.recent_run("https://kofi.com.gh/shop")["id"] == 5 and api.recent_run("https://other.com") is None
    monkeypatch.setattr(app.storage, "list_runs", lambda: [{"id": 4, "company": "Kofi", "website": "https://kofi.com.gh/", "created": "2020-01-01T00:00:00+00:00"}])
    assert api.recent_run("https://kofi.com.gh/") is None


def test_app_bulk_investigator_feeds_run_bulk_without_double_summarising(monkeypatch):
    import importlib
    from src import bulk, engine
    app = importlib.import_module("app")
    raw = {"channel": "Online", "channel_certainty": {"level": "Confirmed"}, "methods": [{"term": "Visa", "certainty": "Confirmed"}], "providers": []}
    monkeypatch.setattr(engine, "investigate", lambda *a, **k: raw)
    api = app.Api.__new__(app.Api)
    api._should_stop = lambda: False
    api.reading_options = lambda settings: {}
    api.depth_pages = lambda settings: 5
    inv = api._bulk_investigator({"use_browser": False, "page_delay": 0})
    sites = [{"name": "A", "input": "a.test", "domain": "a.test", "rows": 1}]
    batch = bulk.run_bulk(sites, {"payments": True, "facts": False, "kind": "payments"}, investigate=inv)
    assert not batch["rows"][0].get("payments_error") and batch["rows"][0]["payments"]["methods"] == ["Visa"]


def test_registry_looks_up_the_trading_name_when_only_a_web_address_is_known():
    from src import registry
    html = '<title>Melcom Ghana | Online Shopping</title><meta property="og:site_name" content="Melcom">'
    assert registry.name_candidates("melcom.com.gh", "melcom.com.gh", html)[:2] == ["Melcom", "Melcom Ghana"]
    assert registry.name_candidates("Kofi Stores", "kofistores.com.gh")[0] == "Kofi Stores"
    assert "Home" not in registry.name_candidates("x.com.gh", "x.com.gh", "<title>Home</title>")


def _market_site():
    pages = {
        "https://jiji.com.gh/search?query=wholesale&page=1": '<a href="/accra/cement-1.html"><img alt="Cement 50kg"> Cement bags GH₵ 95</a><a href="/accra/tiles-2.html">Floor tiles GH₵ 120 wholesale</a><a href="/about">About</a>',
        "https://jiji.com.gh/search?query=wholesale&page=2": "",
        "https://jiji.com.gh/accra/cement-1.html": '<a href="/shop/kofi-building">Kofi Building Supplies</a><p>Cement</p>',
        "https://jiji.com.gh/accra/tiles-2.html": '<script type="application/ld+json">{"@type":"Product","offers":{"seller":{"name":"Ama Tiles Hub","url":"/shop/ama-tiles"}}}</script>',
        "https://jiji.com.gh/shop/kofi-building": '<h1>Kofi Building Supplies</h1><p>On Jiji for 4 years. Verified seller. 63 ads. Wholesale and bulk cement. Call 0244123456</p><a href="https://kofibuild.com.gh">site</a>',
        "https://jiji.com.gh/shop/ama-tiles": '<h1>Ama Tiles Hub</h1><p>Member since 2021. 9 ads. TIN: C0012345678. Call 0201234567</p><a href="https://facebook.com/amatiles">fb</a>',
    }

    class Reader:
        calls = []

        def get(self, url, scrolls=2, pace="normal"):
            Reader.calls.append(url)
            html = pages.get(url)
            if html is None:
                return {"ok": False, "status": 404, "html": "", "text": "", "check": ""}
            from bs4 import BeautifulSoup
            return {"ok": True, "status": 200, "html": html, "text": BeautifulSoup(html, "lxml").get_text(" ", strip=True), "check": ""}
    return Reader()


def test_marketplace_finds_sellers_checks_the_register_and_ranks_leads():
    from src import marketplace
    reader = _market_site()
    reg = lambda name: {"best": {"name": "AMA TILES HUB", "type": "Sole Proprietor"} if "Ama" in name else None, "matches": [], "error": ""}  # noqa: E731
    batch = marketplace.collect(reader, ["jiji"], ["wholesale"], pace="test", registry_fn=reg)
    by = {r["name"]: r for r in batch["rows"]}
    assert set(by) == {"Kofi Building Supplies", "Ama Tiles Hub"} and batch["kind"] == "market"
    kofi, ama = by["Kofi Building Supplies"], by["Ama Tiles Hub"]
    assert kofi["listings_total"] == 63 and kofi["verified"] and kofi["website"] == "https://kofibuild.com.gh" and "0244123456" in kofi["phones"] or "+233244123456" in kofi["phones"]
    assert kofi["registry"]["found"] is False and kofi["lead"]["priority"] == "High" and ama["registry"]["found"] and ama["lead"]["priority"] == "Low"
    assert ama["tax"]["tin"] and ama["socials"].get("Facebook") and batch["rows"][0]["name"] == "Kofi Building Supplies"
    assert batch["report"]["not_in_register"] == 1 and batch["report"]["in_register"] == 1


def test_marketplace_skips_known_sellers_and_stops_at_a_refusal():
    from src import marketplace
    reader = _market_site()
    first = marketplace.collect(reader, ["jiji"], ["wholesale"], pace="test")
    keys = [r["key"] for r in first["rows"]]
    again = marketplace.collect(_market_site(), ["jiji"], ["wholesale"], pace="test", skip_keys=keys)
    assert again["rows"] == [] and again["report"]["skipped_known"] == 2

    class Refuses:
        calls = 0

        def get(self, url, scrolls=2, pace="normal"):
            Refuses.calls += 1
            return {"ok": False, "status": 403, "html": "", "text": "", "check": "refused"}
    out = marketplace.collect(Refuses(), ["jiji", "jumia"], ["a", "b", "c"], pace="test")
    assert Refuses.calls == 2 and any("refused" in n for n in out["notes"])  # one try per platform, then left alone


def test_marketplace_links_the_same_operator_across_platforms():
    from src import marketplace
    rows = [{"platform": "jiji", "name": "Kofi Stores", "phones": ["+233244123456"], "whatsapp": [], "website": ""},
            {"platform": "tonaton", "name": "KOFI STORES GH", "phones": ["+233244123456"], "whatsapp": [], "website": ""}]
    links = marketplace.link_sellers(rows)
    assert links and links[0]["shared"][0] == {"kind": "phone", "value": "+233244123456"}


def test_marketplace_batch_exports_with_its_own_columns(tmp_path):
    from src import export, marketplace
    batch = marketplace.collect(_market_site(), ["jiji"], ["wholesale"], pace="test", registry_fn=lambda n: {"best": None, "matches": [], "error": ""})
    path = str(tmp_path / "m.csv")
    export.export_batch(batch, path, "csv")
    text = open(path, encoding="utf-8-sig").read()
    assert "Lead priority" in text and "Kofi Building Supplies" in text and "No close match" in text


def test_register_keeps_the_real_reason_when_the_remote_fallback_also_fails(monkeypatch):
    from src import fetcher, registry
    monkeypatch.setattr(registry, "search_rgd", lambda n: {"rows": [], "queries": [], "error": "Could not use the Registrar General's search: Timeout", "needs_person": False, "total": 0})
    monkeypatch.setattr(registry, "search_portal", lambda url, name: {"error": "No search box was found on this page.", "needs_person": False})
    monkeypatch.setitem(fetcher.REMOTE, "relay", object())
    monkeypatch.setitem(fetcher.REMOTE, "mode", "always")
    out = registry.lookup("X Co")
    assert out["error"].startswith("Could not use the Registrar General's search: Timeout")


def test_marketplace_can_read_every_page_through_the_chosen_computers_browser():
    from src import marketplace, remote
    outs = {
        "https://jiji.com.gh/search?query=wholesale&page=1": 'PAGE: s\nURL: https://jiji.com.gh/search\nTEXT:\nCement GH₵ 95\n\nELEMENTS (use the number with click or type):\n[1] link "Cement" -> /accra/cement-1.html',
        "https://jiji.com.gh/search?query=wholesale&page=2": "PAGE: s\nURL: x\nTEXT:\n" + "no more results " * 30 + "\n\nELEMENTS (use the number with click or type):",
        "https://jiji.com.gh/accra/cement-1.html": 'PAGE: p\nURL: https://jiji.com.gh/accra/cement-1.html\nTEXT:\n' + "Cement for sale " * 30 + '\n\nELEMENTS (use the number with click or type):\n[1] link "Kofi Building Supplies" -> /shop/kofi-building',
        "https://jiji.com.gh/shop/kofi-building": 'PAGE: k\nURL: u\nTEXT:\n' + "On Jiji for 4 years. 63 ads. Wholesale. Call 0244123456. " * 5 + '\n\nELEMENTS (use the number with click or type):',
    }
    opened = []

    class FakeRelay:
        name = "cogni server"

        def browse(self, url, scrolls=0, wait=None):
            opened.append(url)
            if url not in outs:
                raise RuntimeError("not found")
            return [outs[url]]
    batch = marketplace.collect(marketplace.RelayReader(FakeRelay(), lambda *a: None, lambda: False), ["jiji"], ["wholesale"], pace="test")
    assert [r["name"] for r in batch["rows"]] == ["Kofi Building Supplies"] and batch["rows"][0]["listings_total"] == 63
    assert len(opened) == len(set(opened))  # every page opened once


def test_marketplace_goods_value_changes_and_cross_source_links():
    from src import marketplace
    samples = [{"title": "Cement 50kg", "price": 90.0, "url": "u1"}, {"title": "Floor tiles", "price": 110.0, "url": "u2"}, {"title": "Roofing sheets", "price": 100.0, "url": "u3"}]
    assert marketplace.goods_of(samples)[0] == "Building materials" and marketplace.indicative_value(samples, 63) == 6300
    assert marketplace.indicative_value(samples[:1], 63) is None
    known = [{"source": "TikTok", "label": "@kofibuild", "phones": ["+233244123456"], "sites": []}, {"source": "Website list", "label": "kofibuild.com.gh", "phones": [], "sites": ["kofibuild.com.gh"]}]
    row = {"phones": ["+233244123456"], "whatsapp": [], "website": "https://www.kofibuild.com.gh/"}
    assert {a["source"] for a in marketplace.cross_source(row, known)} == {"TikTok", "Website list"}
    first = marketplace.collect(_market_site(), ["jiji"], ["wholesale"], pace="test")
    old = {r["key"]: dict(r, listings_total=40, seen_on="2026-01-01") for r in first["rows"]}
    again = marketplace.collect(_market_site(), ["jiji"], ["wholesale"], pace="test", previous=old, known_elsewhere=known)
    kofi = next(r for r in again["rows"] if r["name"] == "Kofi Building Supplies")
    assert kofi["change"]["listings_delta"] == 23 and kofi["new"] is False and kofi["goods"] and any(a["source"] == "TikTok" for a in kofi["also_seen"])
    assert again["report"]["changed"] >= 1 and again["report"]["cross_listed"] >= 1


def test_officer_status_for_sellers_is_saved_and_applied_to_exports(tmp_path, monkeypatch):
    import importlib
    app = importlib.import_module("app")
    monkeypatch.setattr(app, "data_dir", lambda: str(tmp_path))
    api = app.Api.__new__(app.Api)
    assert api.market_set_status("jiji:shop/kofi", "To review", "visit shop")["ok"] and not api.market_set_status("k", "Bogus")["ok"]
    assert api.market_notes()["jiji:shop/kofi"]["status"] == "To review"


def test_marketplace_still_finds_adverts_when_the_link_pattern_is_wrong_and_explains_an_empty_page():
    from src import marketplace
    html = '<a href="/x/very-long-title-abc123"><img alt="Bag of rice"> Rice 50kg GH₵ 450</a><a href="/help">Help</a><a href="https://other.com/p">Other GH₵ 5</a>'
    found = marketplace.parse_results(html, "https://jiji.com.gh/search", r"jiji\.com\.gh/never-matches\.html")
    assert [a["url"] for a in found] == ["https://jiji.com.gh/x/very-long-title-abc123"] and found[0]["price"] == 450.0
    seller = marketplace.parse_listing_page('<a href="/store/ama-hub">Ama Hub</a>', "", "https://jiji.com.gh/x/1", r"nothing", "jiji.com.gh")
    assert seller == {"name": "Ama Hub", "url": "https://jiji.com.gh/store/ama-hub"}

    class Blank:
        def get(self, url, scrolls=2, pace="normal"):
            return {"ok": True, "status": 200, "html": "<html><a href='/a'>x</a></html>", "text": "Welcome " * 10, "check": ""}
    out = marketplace.collect(Blank(), ["jiji"], ["wholesale"], pace="test")
    assert any("no adverts were recognised" in n and "Welcome" in n for n in out["notes"])


def test_relay_opens_adverts_with_long_addresses_by_clicking_them():
    from src import marketplace
    long_href = "/accra-metropolitan/building-materials/" + "a" * 60 + ".html"
    search = 'PAGE: s\nURL: https://jiji.com.gh/search\nTEXT:\n' + "Cement GH₵ 95 " * 30 + f'\n\nELEMENTS (use the number with click or type):\n[7] link "Cement 50kg GH₵ 95" -> {long_href}'
    advert = 'PAGE: a\nURL: https://jiji.com.gh/advert-final\nTEXT:\n' + "Cement " * 60 + '\n\nELEMENTS (use the number with click or type):\n[3] link "Kofi Building Supplies" -> /shop/kofi-building'
    seller = 'PAGE: k\nURL: u\nTEXT:\n' + "On Jiji for 4 years. 63 ads. " * 10 + '\n\nELEMENTS (use the number with click or type):'
    jobs = []

    class FakeRelay:
        name = "cogni server"

        def session(self):
            import contextlib
            return contextlib.nullcontext()

        def _job(self, args, summary="", visible=None):
            jobs.append(args)
            if args["action"] == "click":
                return {"result": advert}
            return {"result": search}

        def browse(self, url, scrolls=0, wait=None):
            return [seller if "shop/kofi" in url else search]
    batch = marketplace.collect(marketplace.RelayReader(FakeRelay(), lambda *a: None, lambda: False), ["jiji"], ["wholesale"], pace="test")
    assert [r["name"] for r in batch["rows"]] == ["Kofi Building Supplies"] and {"action": "click", "element": 7} in jobs


def test_marketplace_treats_known_bot_check_pages_as_a_check_for_a_person_not_a_listing(tmp_path):
    from src import marketplace
    for text in ("Just a moment... Performing security verification", "Human Verification", "Verify you are human"):
        assert marketplace.CHECK_PAGE.search(text)

    class Blank:
        def get(self, url, scrolls=2, pace="normal"):
            return {"ok": True, "status": 200, "html": "<a href='/a'>x</a>", "text": "Welcome " * 10, "check": ""}
    out = marketplace.collect(Blank(), ["jiji"], ["wholesale"], pace="test", debug_dir=str(tmp_path))
    assert (tmp_path / "jiji-search.json").exists() and any("saved to" in n for n in out["notes"])
