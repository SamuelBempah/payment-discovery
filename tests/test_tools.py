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


def test_browser_choice_and_proxy(tmp_path, monkeypatch):
    from src import browsers, settings
    fake = tmp_path / "brave.exe"
    fake.write_text("x")
    browsers.configure({"browser": "custom", "browser_path": str(fake), "proxy": "http://127.0.0.1:8080", "browser_visible": False})
    assert browsers.chosen() == ("custom", "brave.exe", str(fake))
    options = browsers.launch_kwargs()
    assert options["executable_path"] == str(fake) and options["proxy"] == {"server": "http://127.0.0.1:8080"} and options["headless"]
    assert browsers.http_proxy() == "http://127.0.0.1:8080"
    browsers.configure({})
    assert browsers.http_proxy() is None
    monkeypatch.setenv("TILLSCOUT_HOME", str(tmp_path))
    saved = settings.save_settings({"browser": "netscape", "proxy": "not a proxy", "browser_visible": 1})
    assert saved["browser"] == "auto" and saved["proxy"] == "" and saved["browser_visible"] is True
    assert settings.save_settings({"proxy": "socks5://127.0.0.1:1080"})["proxy"] == "socks5://127.0.0.1:1080"
