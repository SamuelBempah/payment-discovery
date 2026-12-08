import csv
import os

import pytest
from openpyxl import load_workbook

from src import engine, export, storage
from src.discover import find_links, rank_links
from src.extract import find_payment_terms, load_keywords, page_text
from src.score import classify_channel, summarise

KEYWORDS = load_keywords()


def test_extract_matches_whole_words_and_ignores_scripts():
    html = ("<p>We accept <b>Visa</b>, MasterCard and Apple Pay. Pay with MTN MoMo. "
            "No cashback here. Cash on delivery too.</p><script>var paypal = 1</script>")
    terms = {f["term"] for f in find_payment_terms(html, "https://xfake.com", KEYWORDS)}
    assert {"Visa", "Mastercard", "Apple Pay", "MTN MoMo", "cash on delivery"} <= terms
    assert "PayPal" not in terms          # only in a script
    assert "pay with cash" not in terms   # "cashback" must not count


def test_bare_cash_is_no_longer_a_payment_term():
    html = "<p>You do not need to go to the ATM to withdraw cash.</p>"
    assert find_payment_terms(html, "https://xfake.com", KEYWORDS) == []


def test_links_stay_on_site_and_rank_payment_pages_first():
    html = ('<a href="/checkout">Checkout</a><a href="/about">About</a>'
            '<a href="https://help.shopfake.com/faq#top">FAQ</a><a href="https://twitter.com/x">t</a>'
            '<a href="mailto:a@b.c">m</a><a href="/logo.png">i</a><a href="/checkout">dup</a>'
            '<a href="/terms-of-use">Terms</a>')
    links = find_links(html, "https://www.shopfake.com/")
    assert set(links) == {"https://www.shopfake.com/checkout", "https://www.shopfake.com/about",
                          "https://help.shopfake.com/faq", "https://www.shopfake.com/terms-of-use"}
    ranked = rank_links(links)
    assert ranked[0]["url"].endswith("/checkout")
    assert all("/about" not in r["url"] for r in ranked)


def test_scoring_weights_own_domain_above_third_party():
    evidence = [
        {"category": "Cards", "term": "Visa", "page": "https://www.shopfake.com/pay", "source": "company website", "quote": ""},
        {"category": "Digital wallets", "term": "PayPal", "page": "https://blog.otherfake.com/x", "source": "search result", "quote": ""},
        {"category": "Mobile money", "term": "MoMo", "page": "https://help.shopfake.com/momo", "source": "search result", "quote": ""},
    ]
    rows = {r["term"]: r for r in summarise(evidence, "shopfake.com")}
    assert rows["Visa"]["confidence"] == "Medium" and rows["Visa"]["points"] == 3
    assert rows["MoMo"]["points"] == 2
    assert rows["PayPal"]["confidence"] == "Low"


def test_channel_classification():
    cards = [{"category": "Cards"}]
    cash = [{"category": "Cash and physical"}]
    assert classify_channel(cards) == "Online"
    assert classify_channel(cash) == "Physical"
    assert classify_channel(cards + cash) == "Both"
    assert classify_channel([]) == "Undetermined"


def _fake_site(monkeypatch, home_ok=True):
    pages = {
        "https://shopfake.com/": '<a href="/checkout">Checkout</a><a href="/faq">FAQ</a>' + "x" * 400,
        "https://shopfake.com/checkout": "<p>Pay by Visa, Apple Pay or MTN MoMo.</p>",
        "https://shopfake.com/faq": "<p>Yes, we also offer cash on delivery.</p>",
    }

    def fake_get_page(url, use_browser=True):
        if url == "https://shopfake.com/" and not home_ok:
            return {"ok": False, "url": url, "html": "", "error": "HTTP status 403"}
        if url in pages:
            return {"ok": True, "url": url, "html": pages[url], "error": ""}
        return {"ok": False, "url": url, "html": "", "error": "HTTP status 404"}

    monkeypatch.setattr(engine, "get_page", fake_get_page)
    monkeypatch.setattr(engine, "search_payment_snippets", lambda name, domain="": [{
        "url": "https://shopfake.com/help/payments",
        "html": "<p>Shop accepts Mastercard.</p>", "source": "search result"}])


def test_full_investigation_with_fake_network(monkeypatch):
    _fake_site(monkeypatch)
    events = []
    result = engine.investigate("Shop", "https://shopfake.com/", progress=events.append, delay=0)
    terms = {m["term"] for m in result["methods"]}
    assert {"Visa", "Apple Pay", "MTN MoMo", "cash on delivery", "Mastercard"} <= terms
    assert result["channel"] == "Both"
    assert result["status"] == "ok"
    assert events[-1]["percent"] == 100
    assert any(s["source"] == "company website" for s in result["sources"])


def test_blocked_site_falls_back_to_search_evidence(monkeypatch):
    _fake_site(monkeypatch, home_ok=False)
    result = engine.investigate("Shop", "https://shopfake.com/", delay=0)
    assert result["status"] == "blocked" and result["blocked_reason"] == "HTTP status 403"
    assert [m["term"] for m in result["methods"]] == ["Mastercard"]
    assert result["methods"][0]["confidence"] == "Medium"


def test_stop_button_aborts(monkeypatch):
    _fake_site(monkeypatch)
    with pytest.raises(engine.Stopped):
        engine.investigate("Shop", "https://shopfake.com/", should_stop=lambda: True, delay=0)


def test_history_roundtrip_and_delete(monkeypatch):
    _fake_site(monkeypatch)
    result = engine.investigate("Shop", "https://shopfake.com/", delay=0)
    run_id = storage.save_run(result)
    assert storage.list_runs()[0]["id"] == run_id
    assert storage.get_run(run_id)["company"] == "Shop"
    storage.delete_run(run_id)
    assert storage.get_run(run_id) is None


def test_exports_neutralise_spreadsheet_formulas(tmp_path):
    result = {
        "company": "=HYPERLINK(\"http://evil\")", "website": "https://tfake.com", "status": "ok",
        "channel": "Online", "blocked_reason": "", "created": "2026-01-01T00:00:00+00:00",
        "methods": [{"category": "Cards", "term": "Visa", "points": 3, "confidence": "Medium",
                     "pages": {"https://tfake.com/p": "company website"}}],
        "evidence": [{"category": "Cards", "term": "Visa", "page": "https://tfake.com/p",
                      "source": "company website", "quote": "@SUM(1+1) we accept Visa"}],
        "sources": [{"url": "https://tfake.com/p", "source": "company website"}], "skipped": [],
    }
    csv_path, xlsx_path = tmp_path / "r.csv", tmp_path / "r.xlsx"
    export.export_csv(result, csv_path)
    export.export_xlsx(result, xlsx_path)

    first = list(csv.reader(open(csv_path, encoding="utf-8-sig")))[1]
    assert first[0].startswith("'=")
    sheet = load_workbook(xlsx_path)["Evidence"]
    assert sheet["E2"].value.startswith("'@")
    assert load_workbook(xlsx_path).sheetnames == ["Summary", "Evidence", "Providers", "Provider evidence", "Sources"]


def test_user_keyword_file_overrides_and_bad_file_is_ignored(tmp_path, monkeypatch):
    monkeypatch.setenv("TILLSCOUT_HOME", str(tmp_path))
    (tmp_path / "keywords.yaml").write_text("Cards:\n  - Zebra Pay\n", encoding="utf-8")
    assert load_keywords() == {"Cards": ["Zebra Pay"]}
    (tmp_path / "keywords.yaml").write_text("not: [valid", encoding="utf-8")
    assert "Mobile money" in load_keywords()


def test_snippets_ignore_results_that_only_share_a_word_with_the_company(monkeypatch):
    from src import find_website

    results = [
        {"href": "https://republic.com/about", "title": "Republic invests in startups", "body": "Pay by card."},
        {"href": "https://republicbargh.com/menu", "title": "Menu", "body": "We accept MoMo."},
        {"href": "https://blog.example.com/p", "title": "Nightlife", "body": "Republic Bar in Osu takes cash and cards."},
        {"href": "https://news.example.com/x", "title": "Republic of Ghana budget", "body": "Taxes."},
    ]
    monkeypatch.setattr(find_website, "run_search", lambda query, n: results)
    urls = [s["url"] for s in find_website.search_payment_snippets("Republic Bar", "republicbargh.com")]
    assert urls == ["https://republicbargh.com/menu", "https://blog.example.com/p"]
    assert find_website.mentions_company("Republic Bar Ltd", "visit republicbar online")
    assert not find_website.mentions_company("Republic Bar", "Republic of Ghana")
