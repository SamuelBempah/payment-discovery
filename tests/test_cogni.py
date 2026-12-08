import json

from src import cogni, engine

PAGE = ("<p>At checkout you can pay by MTN MoMo or Hubtel. Our riders also accept cash on delivery "
        "within Accra.</p>")
PAGES = [{"url": "https://shopfake.com/pay", "html": PAGE, "source": "company website"}]
CATEGORIES = ["Cards", "Mobile money", "Cash and physical"]


def fake_answer(text):
    return lambda prompt: text


def test_prompt_is_small_and_marks_page_text_untrusted():
    prompt = cogni.build_prompt("Shop", "https://shopfake.com/", PAGES, CATEGORIES)
    assert "untrusted" in prompt and "https://shopfake.com/pay" in prompt and len(prompt) < 4000


def test_verified_quotes_become_evidence_and_made_up_ones_do_not():
    answer = json.dumps({
        "methods": [
            {"category": "Mobile money", "term": "MTN MoMo", "quote": "you can pay by MTN MoMo or Hubtel", "page": "https://shopfake.com/pay"},
            {"category": "Cards", "term": "Visa", "quote": "We take Visa everywhere in the world", "page": "https://shopfake.com/pay"},
            {"category": "Nonsense", "term": "X", "quote": "you can pay by MTN MoMo", "page": "https://shopfake.com/pay"},
        ],
        "providers": [{"provider": "Hubtel", "quote": "pay by MTN MoMo or Hubtel", "page": "https://shopfake.com/pay"}],
        "channel": "Online", "note": "ok"})
    out = cogni.review("Shop", "https://shopfake.com/", PAGES, CATEGORIES, "shopfake.com", ask_fn=fake_answer("Sure! " + answer))
    assert out["used"]
    assert [e["term"] for e in out["evidence"]] == ["MTN MoMo"] and out["evidence"][0]["ai"]
    assert [u["name"] for u in out["unverified"]] == ["Visa (Cards)"]
    assert out["provider_signals"][0]["provider"] == "Hubtel"


def test_bad_answer_or_failure_never_breaks_the_run():
    out = cogni.review("Shop", "u", PAGES, CATEGORIES, "shopfake.com", ask_fn=fake_answer("I cannot help"))
    assert not out["used"] and "expected form" in out["error"]

    def boom(prompt):
        raise cogni.CogniError("The AI balance is empty.")
    out = cogni.review("Shop", "u", PAGES, CATEGORIES, "shopfake.com", ask_fn=boom)
    assert out["error"] == "The AI balance is empty." and out["evidence"] == []


def test_pages_without_payment_wording_send_nothing():
    pages = [{"url": "https://shopfake.com/", "html": "<p>Welcome to our lovely shop.</p>", "source": "company website"}]
    assert cogni.build_prompt("Shop", "u", pages, CATEGORIES) is None


def test_engine_merges_ai_findings_into_the_result(monkeypatch):
    monkeypatch.setattr(engine, "get_page", lambda url, use_browser=True: (
        {"ok": True, "url": url, "html": PAGE + "z" * 400, "error": ""} if url == "https://shopfake.com/"
        else {"ok": False, "url": url, "html": "", "error": "HTTP status 404"}))
    monkeypatch.setattr(engine, "search_payment_snippets", lambda name, domain="": [])
    quote = "Our riders also accept cash on delivery within Accra"
    answer = json.dumps({"methods": [{"category": "Cash and physical", "term": "riders take cash", "quote": quote,
                                      "page": "https://shopfake.com/"}], "providers": [], "channel": "Both", "note": "n"})
    ai = lambda *a: cogni.review(*a, ask_fn=fake_answer(answer))
    result = engine.investigate("Shop", "https://shopfake.com/", delay=0, ai=ai)
    assert result["ai"]["used"] and result["ai"]["added_methods"] == 1
    assert any(m["term"] == "riders take cash" for m in result["methods"])
    assert engine.investigate("Shop", "https://shopfake.com/", delay=0)["ai"]["used"] is False
