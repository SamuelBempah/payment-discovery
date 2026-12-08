from src import engine, providers
from src.export import export_csv, export_xlsx

PROVIDERS = providers.load_providers()

CHECKOUT = ('<html><head><script src="https://js.paystack.co/v1/inline.js"></script></head>'
            '<body><p>Pay securely with Visa.</p><a href="https://www.paypal.com/x"><img src="/pp.png"></a>'
            '<p>Powered by Flutterwave.</p></body></html>')


def test_catalogue_loads_with_ghana_providers():
    assert {"Paystack", "Hubtel", "Stripe", "Flutterwave"} <= set(PROVIDERS)


def test_code_integration_beats_a_plain_link_and_text_is_found():
    sigs = providers.find_provider_signals(CHECKOUT, "https://shopfake.com/checkout", "company website", PROVIDERS)
    by = {(s["provider"], s["how"]): s for s in sigs}
    assert by[("Paystack", "page code")]["label"] == "page code (integration)"
    assert by[("PayPal", "page code")]["label"] == "page code (link or logo)"
    assert ("Flutterwave", "page text") in by
    rows = providers.summarise_providers(sigs, PROVIDERS, "shopfake.com")
    top = {r["provider"]: r for r in rows}
    assert top["Paystack"]["confidence"] == "High"
    assert top["PayPal"]["confidence"] == "Medium"
    assert top["Flutterwave"]["points"] == 3


def test_search_snippets_only_count_as_text_and_square_alone_is_ignored():
    html = "<p>They use Stripe. We sell a square table.</p>"
    sigs = providers.find_provider_signals(html, "https://other.com/p", "search result", PROVIDERS)
    assert [s["provider"] for s in sigs] == ["Stripe"]
    rows = providers.summarise_providers(sigs, PROVIDERS, "shopfake.com")
    assert rows[0]["points"] == 1 and rows[0]["confidence"] == "Low"


def test_investigation_reports_providers_and_exports_them(monkeypatch, tmp_path):
    pages = {"https://shopfake.com/": CHECKOUT + "y" * 400}
    monkeypatch.setattr(engine, "get_page", lambda url, use_browser=True: (
        {"ok": True, "url": url, "html": pages[url], "error": ""} if url in pages
        else {"ok": False, "url": url, "html": "", "error": "HTTP status 404"}))
    monkeypatch.setattr(engine, "search_payment_snippets", lambda name, domain="": [])
    result = engine.investigate("Shop", "https://shopfake.com/", delay=0)
    assert result["providers"][0]["provider"] == "Paystack"
    export_csv(result, str(tmp_path / "a.csv"))
    export_xlsx(result, str(tmp_path / "a.xlsx"))
    assert "Payment service provider" in (tmp_path / "a.csv").read_text(encoding="utf-8-sig")
