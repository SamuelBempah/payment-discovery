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
    ai = lambda *a, **k: cogni.review(*a, ask_fn=fake_answer(answer))
    result = engine.investigate("Shop", "https://shopfake.com/", delay=0, ai=ai)
    assert result["ai"]["used"] and result["ai"]["added_methods"] == 1
    assert any(m["term"] == "riders take cash" for m in result["methods"])
    assert engine.investigate("Shop", "https://shopfake.com/", delay=0)["ai"]["used"] is False


def _fake_home(events_by_poll, final_json):
    state = {"i": 0, "stopped": False}

    def home(action, body):
        if action == "chat_send":
            return {"runId": "r1"}
        if action == "run_stop":
            state["stopped"] = True
            return {}
        poll = events_by_poll[min(state["i"], len(events_by_poll) - 1)]
        state["i"] += 1
        return poll
    home.state = state
    return home


def test_deep_dive_follows_the_run_and_rechecks_quotes_itself():
    final = json.dumps({
        "methods": [
            {"category": "Mobile money", "term": "MTN MoMo", "quote": "Pay with MTN Mobile Money on arrival", "page": "https://shopfake.com/booking"},
            {"category": "Cards", "term": "Visa", "quote": "We take Visa at the front desk please", "page": "https://blocked-site.com/x"},
            {"category": "Cash and physical", "term": "cash", "quote": "Totally invented sentence here", "page": "https://shopfake.com/booking"},
        ],
        "providers": [], "channel": "Both", "note": "found it"})
    polls = [
        {"status": "running", "events": [{"n": 1, "type": "tool_start", "name": "web_search", "args": {"query": "shop pay"}}]},
        {"status": "running", "events": [{"n": 2, "type": "tool_start", "name": "read_page", "args": {"url": "https://shopfake.com/booking"}}]},
        {"status": "done", "events": [{"n": 3, "type": "done", "status": "done", "text": final}]},
    ]
    notes = []

    def fetch(url):
        if url == "https://shopfake.com/booking":
            return {"ok": True, "url": url, "html": "<p>Pay with MTN Mobile Money on arrival or by card.</p>", "error": ""}
        return {"ok": False, "url": url, "html": "", "error": "HTTP status 403"}

    out = cogni.deep_review("Shop", "https://shopfake.com/", [], CATEGORIES + ["Digital wallets"], "shopfake.com",
                            progress=notes.append, home=_fake_home(polls, final), fetch=fetch, sleep=lambda s: None)
    assert out["used"] and out["mode"] == "deep"
    by_term = {e["term"]: e["source"] for e in out["evidence"]}
    assert by_term == {"MTN MoMo": "company website", "Visa": "ai report"}  # checked vs. page could not be re-read
    assert [u["name"] for u in out["unverified"]] == ["cash (Cash and physical)"]
    assert out["visited"] == ["https://shopfake.com/booking"]
    assert any("searching" in n for n in notes) and any("reading" in n for n in notes)


def test_deep_dive_falls_back_to_quick_review_and_stop_stops_the_run():
    def home(action, body):
        return {"fallback": True}
    answer = json.dumps({"methods": [], "providers": [], "channel": "Undetermined", "note": "n"})
    out = cogni.deep_review("Shop", "u", PAGES, CATEGORIES, "shopfake.com", home=home, ask_fn=fake_answer(answer))
    assert out["mode"] == "quick" and out["used"]

    polls = [{"status": "running", "events": []}]
    h = _fake_home(polls, "")
    out = cogni.deep_review("Shop", "u", [], CATEGORIES, "shopfake.com", home=h, should_stop=lambda: True, sleep=lambda s: None)
    assert out["error"] == "Stopped." and h.state["stopped"]


def test_unconfirmed_ai_reports_score_as_low():
    from src.score import summarise
    rows = summarise([{"category": "Cards", "term": "Visa", "page": "https://x.com/a", "source": "ai report", "quote": "q"}], "shop.com")
    assert rows[0]["confidence"] == "Low" and rows[0]["pages"]["https://x.com/a"] == "ai report (unconfirmed)"


def test_parse_answer_survives_prose_braces_and_fences():
    text = 'Here you go {not json}: ```json\n{"methods":[{"category":"Cards","term":"Visa","quote":"q","page":"p"}],"providers":[]}\n``` hope {that helps}'
    assert cogni.parse_answer(text)["methods"][0]["term"] == "Visa"


def test_paraphrased_quotes_are_checked_leniently_and_the_pages_own_words_are_used():
    final = json.dumps({"methods": [
        {"category": "Mobile money", "term": "MTN MoMo", "quote": "guests may pay using MTN Mobile Money when they arrive at the lodge",
         "page": "https://shopfake.com/booking"},
        {"category": "Cards", "term": "Visa", "quote": "something the page never says about anything", "page": "https://shopfake.com/booking"},
        {"category": "Cash and physical", "term": "cash", "quote": "", "page": "https://blocked.example.com/p"}],
        "providers": [], "channel": "Both", "note": ""})
    polls = [{"status": "done", "events": [{"n": 1, "type": "done", "status": "done", "text": "Result:\n" + final}]}]

    def fetch(url):
        if "shopfake" in url:
            return {"ok": True, "url": url, "html": "<p>Guests can pay using MTN Mobile Money when they arrive at the lodge, or with cash.</p>", "error": ""}
        return {"ok": False, "url": url, "html": "", "error": "HTTP status 403"}

    out = cogni.deep_review("Shop", "https://shopfake.com/", [], ["Mobile money", "Cards", "Cash and physical"], "shopfake.com",
                            home=_fake_home(polls, final), fetch=fetch, sleep=lambda s: None)
    by_term = {e["term"]: e["source"] for e in out["evidence"]}
    assert by_term == {"MTN MoMo": "company website", "cash": "ai report"}
    assert [u["name"] for u in out["unverified"]] == ["Visa (Cards)"]
    assert out["reported"] == 3 and out["answer"]


def test_all_caps_names_are_tidied_for_searching():
    from src.find_website import tidy_name
    assert tidy_name("AFRICAN HOSPITALITY DEVELOPMENT") == "African Hospitality Development"
    assert tidy_name("GRA Ghana Revenue") == "GRA Ghana Revenue"
    assert tidy_name("KFC") == "KFC"


def _cand(title, domain):
    return {"title": title, "url": f"https://www.{domain}/", "domain": domain}


def test_confident_match_needs_the_whole_name_not_one_word():
    from src.find_website import confident_match
    assert confident_match("Republic Bar", _cand("Republic Bar Accra", "republicbargh.com"))
    assert confident_match("Republic Bar", _cand("Home", "republicbargh.com"))
    assert confident_match("AFRICAN HOSPITALITY DEVELOPMENT", _cand("African Hospitality Development", "achospitalitydevelopment.com"))
    assert not confident_match("Republic Bar", _cand("Republic: invest in startups", "republic.com"))


def test_pick_site_auto_picks_only_when_sure_then_asks_cogni_then_asks_the_officer(monkeypatch):
    monkeypatch.setattr(engine, "find_candidates", lambda name, limit=5: [_cand("Republic Bar Accra", "republicbargh.com"), _cand("Republic", "republic.com")])
    out = engine.pick_site("Republic Bar")
    assert out["how"] == "search" and out["auto"]["domain"] == "republicbargh.com"

    monkeypatch.setattr(engine, "find_candidates", lambda name, limit=5: [_cand("Republic", "republic.com")])
    out = engine.pick_site("Republic Bar", finder=lambda n: [_cand("Republic Bar", "republicbargh.com")])
    assert out["how"] == "cogni" and out["auto"]["domain"] == "republicbargh.com"
    assert [c["domain"] for c in out["candidates"]] == ["republicbargh.com", "republic.com"]

    out = engine.pick_site("Republic Bar", finder=lambda n: (_ for _ in ()).throw(RuntimeError("down")))
    assert out["auto"] is None and out["candidates"][0]["domain"] == "republic.com"


def test_cogni_find_websites_validates_what_the_agent_returns():
    final = json.dumps({"websites": [{"url": "https://www.facebook.com/x", "title": "fb"},
                                     {"url": "javascript:alert(1)", "title": "bad"},
                                     {"url": "https://achospitalitydevelopment.com/", "title": "AHD"},
                                     {"url": "https://achospitalitydevelopment.com/about", "title": "dup"}]})
    polls = [{"status": "done", "events": [{"n": 1, "type": "done", "status": "done", "text": final}]}]
    out = cogni.find_websites("African Hospitality Development", home=_fake_home(polls, final), sleep=lambda s: None)
    assert [c["domain"] for c in out] == ["achospitalitydevelopment.com"]


def test_gift_cards_and_vouchers_are_not_payment_methods():
    from src.extract import load_keywords
    kw = load_keywords()
    assert not cogni.plausible("Cash and physical", "Gift card instead of cash", "No need to use cash once you have your gift card!", kw)
    assert not cogni.plausible("Cards", "loyalty card", "earn points with your loyalty card", kw)
    assert cogni.plausible("Cash and physical", "pay on delivery", "You can pay on delivery", kw)
    assert cogni.plausible("Mobile money", "MTN MoMo", "pay with MTN Mobile Money", kw)
    assert not cogni.plausible("Bank transfer", "Wi-Fi", "free wifi for guests", kw)
