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
    batch = bulk.run_bulk(sites, {"payments": True, "cogni": True}, progress=events.append, lookup=fake,
                          investigate=lambda n, u: {"channel": "Online", "methods": [{"term": "Visa"}], "providers": []},
                          profile=lambda s, u, row: {"used": True, "profile": {"business_name": s}})
    assert batch["count"] == 2
    assert batch["rows"][0]["payments"]["methods"] == ["Visa"] and batch["rows"][0]["profile"]["profile"]["business_name"] == "A"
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
    assert load_workbook(xlsx_path).sheetnames == ["Websites", "Cogni evidence"]
    tt = {"kind": "tiktok", "title": "x", "created": "2026-01-01T00:00:00+00:00", "count": 1,
          "rows": [{"handle": "kofi", "url": "https://www.tiktok.com/@kofi", "phones": ["+233244123456"], "videos": [], "site": None}]}
    export.export_batch(tt, str(tmp_path / "t.csv"), "csv")
    assert "@kofi" in open(tmp_path / "t.csv", encoding="utf-8-sig").read()
    storage.delete_batch(batch_id)
    assert storage.get_batch(batch_id) is None


def test_profile_review_checks_quotes_itself():
    from src import cogni
    answer = json.dumps({"business_name": "Kofi Shop", "location": "Accra", "phones": ["0244123456"],
                         "socials": [{"platform": "Instagram", "url": "https://instagram.com/kofi"}],
                         "evidence": [{"claim": "Based in Accra", "quote": "We are located at East Legon Accra", "page": "https://kofi.com.gh/about"},
                                      {"claim": "Invented", "quote": "Completely made up sentence here", "page": "https://kofi.com.gh/about"}]})
    home = lambda action, body: ({"runId": "r"} if action == "chat_send" else  # noqa: E731
                                 {"status": "done", "eventCount": 1, "events": [{"n": 1, "type": "done", "text": answer}]})
    fetch = lambda url: {"ok": True, "html": "<p>We are located at East Legon Accra. Open daily.</p>", "url": url}  # noqa: E731
    out = cogni.profile_review("Kofi", "x", minutes=1, home=home, fetch=fetch, sleep=lambda s: None)
    assert out["used"] and out["profile"]["business_name"] == "Kofi Shop"
    assert [e["claim"] for e in out["evidence"]] == ["Based in Accra"] and [e["claim"] for e in out["unconfirmed"]] == ["Invented"]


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


def test_picture_reading_fills_in_what_text_missed():
    from src import vision
    html = "<html><head><title>x</title></head><body><div id=app></div></body></html>"
    seen = []
    vision.screenshots = lambda url, slices=2, timeout=40: ([b"jpeg-bytes"], "")  # no browser in the test
    see = lambda image, instruction: (seen.append(instruction) or  # noqa: E731
                                      "Kofi Ltd. Call 024 412 3456. Business Registration No: CS123456789. We accept Visa and MTN MoMo.")
    text, error = vision.read_page_images("https://kofi.com.gh/", see)
    assert not error and "CS123456789" in text and seen
    profile = domaininfo.site_profile(vision.as_page(text), "https://kofi.com.gh/")
    assert profile["phones"] == ["0244123456"] and "CS123456789" in profile["registration_numbers"]


def test_image_reader_failure_never_raises():
    from src import vision
    vision.screenshots = lambda url, slices=2, timeout=40: ([b"x"], "")
    def broken(image, instruction):
        raise RuntimeError("no vision")
    text, error = vision.read_page_images("https://x.com/", broken)
    assert text == "" and "no vision" in error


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


def test_profile_run_crawls_reads_pictures_and_merges_cogni(tmp_path):
    from src import profile
    seen = {}
    crawl_fn = lambda site, **kw: ([{"url": site, "html": "<html><body>Welcome</body></html>", "kind": "other"}], [])  # noqa: E731
    def read_images(url, see, instruction):
        seen["image"] = url
        return "Director: Yaw Owusu. Office: 3 Ring Road, Accra. Registered in Ghana.", ""
    review = lambda known: {"used": True, "profile": {"operator": "Yaw Owusu", "country": "Ghana", "directors": [{"name": "Esi Darko", "role": "Director"}],  # noqa: E731
                                                       "registered_address": "3 Ring Road, Accra"}, "evidence": [], "unconfirmed": [], "visited": ["x"], "answer": ""}
    out = profile.run("https://y.com.gh/", "Yaw", [], see=lambda b, i: "x", cogni_review=review, lookup=lambda url: {"domain": "y.com.gh"},
                      crawl_fn=crawl_fn, read_images=read_images)
    names = {p["name"] for p in out["people"]}
    assert {"Yaw Owusu", "Esi Darko"} <= names and seen["image"] == "https://y.com.gh/" and out["image_text"]
    assert out["residency"]["verdict"].startswith(("Resident", "Likely resident"))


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


def test_person_review_checks_quotes():
    from src import cogni
    answer = ('{"person":"Kofi Mensah","roles":["Director"],"based_in":"Accra","other_businesses":[{"name":"Beta Ltd","role":"Director","country":"Ghana",'
              '"page":"https://p.com/1","quote":"Kofi Mensah is a director of Beta Limited in Accra"}],"public_profiles":[],'
              '"interactions":[{"with":"Gamma","kind":"partner","what":"supplies","page":"https://p.com/2","quote":"invented words that are not there at all"}],"note":"x"}')
    pages = {"https://p.com/1": "<p>Kofi Mensah is a director of Beta Limited in Accra</p>", "https://p.com/2": "<p>Something else entirely</p>"}
    orig = cogni.run_deep_dive
    cogni.run_deep_dive = lambda *a, **k: (answer, [])
    try:
        out = cogni.person_review("Kofi Mensah", "Director", "Acme", fetch=lambda u: {"ok": True, "html": pages[u]})
    finally:
        cogni.run_deep_dive = orig
    assert out["used"] and out["other_businesses"][0]["verified"] and not out["interactions"][0]["verified"]


def test_profile_run_with_trace_and_person(monkeypatch=None):
    from src import profile
    html = '<html><body><p>Contact Kofi Mensah, Managing Director. Accra, Ghana.</p></body></html>'
    page = {"url": "https://acme.com.gh/", "html": html, "kind": "home", "source": "company website"}
    seen = {}
    out = profile.run("https://acme.com.gh/", "Acme", [page], lookup=lambda u: {"domain": "acme.com.gh"},
                      crawl_fn=lambda *a, **k: ([page], []), read_images=lambda *a, **k: ("", ""),
                      network_fn=lambda prof, crawled, company, domain: seen.setdefault("net", {"social": [], "related": {"sites": []}, "mentions": {"hits": []}}),
                      person_fn=lambda who, role, company, known: {"person": who, "used": True})
    assert out["network"]["person_reviews"][0]["person"] == out["people"][0]["name"] if out["people"] else True
    assert "net" in seen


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
    review = lambda n, u, k: {"used": True, "data": {"entity_name": "Acme Inc", "country_of_origin": "United States", "founded": "1982",
                                                      "global_revenue": {"amount": "$19.4 billion", "currency": "USD", "year": "2024", "verified": True, "page": "https://acme.com/ir"},
                                                      "ghana_partners": [{"name": "Reseller", "verified": True}]}}
    report = prospect.run_entity({"name": "Acme", "input": ""}, _deps(review=review))
    titles = [s["title"] for s in report["sections"]]
    assert titles == ["Basic Information", "Financial Overview", "Website Analysis", "Jurisdiction-based prohibition clauses", "Recommendations", "References, links and documents"]
    assert report["entity"]["auto_picked"] and report["jurisdiction"]["status"] == "Possibly restricted"
    fin = {i["label"]: i["text"] for i in report["sections"][1]["items"]}
    assert "$19.4 billion" in fin["Global revenue"] and fin["Pricing currency"] == "USD" and "Visa" in fin["Payment method options"]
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


def test_prospect_review_checks_quotes():
    from src import cogni
    answer = ('{"entity_name":"Acme","global_revenue":{"amount":"$5 billion","currency":"USD","year":"2024","page":"https://acme.com/ir",'
              '"quote":"Acme reported annual revenue of $5 billion for 2024"},"accepts_ghana_customers":{"answer":"no","page":"https://acme.com/t","quote":"made up words that are nowhere to be found"},'
              '"ghana_partners":[{"name":"Local Ltd","website":"local.com.gh","page":"https://acme.com/p","quote":"x"}]}')
    pages = {"https://acme.com/ir": "<p>Acme reported annual revenue of $5 billion for 2024</p>", "https://acme.com/t": "<p>nothing</p>", "https://acme.com/p": "<p>partners</p>"}
    orig = cogni.run_deep_dive
    cogni.run_deep_dive = lambda *a, **k: (answer, [])
    try:
        out = cogni.prospect_review("Acme", "https://acme.com", fetch=lambda u: {"ok": True, "html": pages[u]})
    finally:
        cogni.run_deep_dive = orig
    d = out["data"]
    assert out["used"] and d["global_revenue"]["verified"] and not d["accepts_ghana_customers"]["verified"] and not d["ghana_partners"][0]["verified"]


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


def test_cogni_prompt_gets_device_rule_only_when_chosen():
    from src import cogni
    cogni.set_device("")
    prompt = "STRICT RULES: use ONLY web_search and read_page. Never use any computer or phone."
    assert cogni._with_device(prompt) == prompt
    cogni.set_device("SAM")
    try:
        out = cogni._with_device(prompt)
        assert 'computer named "SAM"' in out and "never click anything that buys" in out
    finally:
        cogni.set_device("")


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


def test_relay_jobs_open_a_visible_browser_window():
    from src import remote
    sent = []

    def home(action, body, timeout=20):
        sent.append((action, body))
        return {"id": "j1"}
    relay = remote.Relay("d1", "cogni server", home=home)
    relay._make({"action": "open", "url": "https://example.test"})
    assert sent[0][1]["args"]["visible"] is True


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
