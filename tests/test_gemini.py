import json

import httpx
import pytest

from src import cogni, gemini


class Reply:
    def __init__(self, status, data):
        self.status_code, self._data = status, data
        self.text = json.dumps(data)

    def json(self):
        return self._data


def answer(text, urls=(), queries=()):
    return {"candidates": [{"content": {"parts": [{"text": text}]},
                            "urlContextMetadata": {"urlMetadata": [{"retrievedUrl": u, "urlRetrievalStatus": "URL_RETRIEVAL_STATUS_SUCCESS"} for u in urls]},
                            "groundingMetadata": {"webSearchQueries": list(queries)}}]}


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("TILLSCOUT_HOME", str(tmp_path))
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    gemini.STATE.update(models={}, available=None, last={"research": 0.0, "fast": 0.0})
    cogni.set_provider("auto")
    yield
    cogni.set_provider("auto")


def test_key_is_checked_saved_and_never_in_an_error(monkeypatch):
    key = "AIza" + "x" * 35
    seen = {}

    def get(url, params=None, headers=None, timeout=0):
        seen["headers"] = headers
        return Reply(200, {"models": [{"name": "models/gemini-2.5-flash", "supportedGenerationMethods": ["generateContent"]}]})
    monkeypatch.setattr(httpx, "get", get)
    out = gemini.connect(key)
    assert out["models"] == ["gemini-2.5-flash"] and seen["headers"]["x-goog-api-key"] == key
    assert gemini.has_key() and cogni.provider() == "gemini" and cogni.status()["provider"] == "gemini"
    assert key not in json.dumps(gemini.status())
    gemini.forget()
    assert not gemini.has_key() and cogni.provider() == "cogni"


def test_bad_keys_are_refused_with_a_plain_sentence(monkeypatch):
    with pytest.raises(gemini.GeminiError):
        gemini.connect("not a key")
    monkeypatch.setattr(httpx, "get", lambda *a, **k: Reply(400, {"error": {"message": "API key not valid. Please pass a valid API key.", "status": "INVALID_ARGUMENT"}}))
    with pytest.raises(gemini.GeminiError) as caught:
        gemini.connect("AIza" + "y" * 35)
    assert "did not accept this API key" in str(caught.value)


def test_research_returns_text_and_pages_it_read_and_is_remembered(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "AIza" + "z" * 35)
    calls = []

    def post(url, json=None, headers=None, timeout=0):
        calls.append((url, json))
        return Reply(200, answer('{"methods":[]}', urls=["https://a.test/pay", "https://a.test/pay"], queries=["a pay"]))
    notes = []
    text, visited = gemini.research("TASK use web_search and read_page only. Find x", 4, progress=notes.append, sleep=lambda s: None, post=post)
    assert text == '{"methods":[]}' and visited == ["https://a.test/pay"]
    assert {"google_search": {}} in calls[0][1]["tools"] and {"url_context": {}} in calls[0][1]["tools"]
    assert any("searched" in n for n in notes)
    again = gemini.research("TASK use web_search and read_page only. Find x", 4, sleep=lambda s: None, post=post)
    assert again == (text, visited) and len(calls) == 1 and gemini.usage()["cached"] == 1


def test_per_minute_limit_waits_then_retries_and_daily_limit_stops(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "AIza" + "w" * 35)
    waits = []
    replies = iter([Reply(429, {"error": {"message": "quota", "status": "RESOURCE_EXHAUSTED",
                                          "details": [{"@type": "x/RetryInfo", "retryDelay": "12s"}]}}),
                    Reply(200, answer("ok"))])
    text, _ = gemini.research("go", 1, sleep=waits.append, post=lambda *a, **k: next(replies))
    assert text == "ok" and 13 in waits

    def daily(*a, **k):
        return Reply(429, {"error": {"message": "Quota exceeded for metric ... PerDay", "status": "RESOURCE_EXHAUSTED"}})
    with pytest.raises(gemini.GeminiError) as caught:
        gemini.research("another question", 1, sleep=lambda s: None, post=daily)
    assert "limit is used up" in str(caught.value)


def test_cogni_seams_use_gemini_when_selected(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "AIza" + "q" * 35)
    monkeypatch.setattr(gemini, "research", lambda prompt, minutes, progress=None, should_stop=None: ('{"websites":[{"url":"https://real-shop.com.gh","title":"Real Shop"}]}', ["https://real-shop.com.gh"]))
    found = cogni.find_websites("Real Shop")
    assert found and found[0]["domain"] == "real-shop.com.gh"
    monkeypatch.setattr(gemini, "see", lambda image, instruction, mode="ocr": "TEXT FROM IMAGE")
    assert cogni.see(b"\x89PNGxxxx", "read it") == "TEXT FROM IMAGE"
    cogni.set_provider("cogni")
    assert cogni.provider() == "cogni"


def test_settings_keep_provider_and_model_names_clean(tmp_path, monkeypatch):
    from src import settings
    out = settings.save_settings({"ai_provider": "nonsense", "gemini_model": "gemini 2.5 flash;rm -rf", "gemini_fast_model": "gemini-2.5-flash-lite"})
    assert out["ai_provider"] == "auto" and out["gemini_model"] == "gemini2.5flashrm-rf" and out["gemini_fast_model"] == "gemini-2.5-flash-lite"


def test_newer_and_messy_key_formats_are_accepted(monkeypatch):
    sent = {}

    def get(url, params=None, headers=None, timeout=0):
        sent["key"] = headers["x-goog-api-key"]
        return Reply(200, {"models": []})
    monkeypatch.setattr(httpx, "get", get)
    gemini.connect('  "AQ.Ab8RN6' + "k" * 40 + '_-"\n')
    assert sent["key"] == "AQ.Ab8RN6" + "k" * 40 + "_-"


def test_best_free_models_are_ranked_newest_stable_flash_first():
    names = ["gemini-2.5-pro", "gemini-2.0-flash", "gemini-2.5-flash", "gemini-2.5-flash-lite", "gemini-3-flash-preview",
             "gemini-2.5-flash-image", "gemini-2.0-flash-lite", "gemini-2.5-flash-preview-tts", "gemini-flash-latest", "embedding-001"]
    ranked = gemini.rank_models(names)
    assert ranked["research"][0] == "gemini-2.5-flash" and "gemini-2.5-pro" not in ranked["research"]
    assert "gemini-3-flash-preview" not in ranked["research"] and "gemini-2.5-flash-image" not in ranked["research"]
    assert ranked["fast"][0] == "gemini-2.5-flash-lite"


def test_resolve_models_probes_and_remembers(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "AIza" + "m" * 35)
    tried = []

    def post(url, json=None, headers=None, timeout=0):
        tried.append(url)
        return Reply(404 if "2.5-flash:" in url else 200, {})
    chosen = gemini.resolve_models(names=["gemini-2.5-flash", "gemini-2.0-flash", "gemini-2.5-flash-lite"], post=post)
    assert chosen == {"research": "gemini-2.0-flash", "fast": "gemini-2.5-flash-lite"}
    assert gemini.model_for("research") == "gemini-2.0-flash"


def test_a_wrong_model_name_heals_itself(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "AIza" + "h" * 35)
    gemini.set_models("gemini-9-imaginary", "")
    monkeypatch.setattr(httpx, "get", lambda *a, **k: Reply(200, {"models": [{"name": "models/gemini-2.5-flash", "supportedGenerationMethods": ["generateContent"]},
                                                                                 {"name": "models/gemini-2.5-flash-lite", "supportedGenerationMethods": ["generateContent"]}]}))
    monkeypatch.setattr(httpx, "post", lambda url, **k: Reply(404 if "imaginary" in url else 200, answer("fine")))
    text, _ = gemini.research("question", 1, sleep=lambda s: None)
    assert text == "fine" and gemini.model_for("research") == "gemini-2.5-flash"


def test_a_model_with_no_free_quota_is_dropped_for_the_next_one(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "AIza" + "n" * 35)
    gemini.set_models("gemini-9-flash", "")
    monkeypatch.setattr(httpx, "get", lambda *a, **k: Reply(200, {"models": [{"name": "models/gemini-9-flash", "supportedGenerationMethods": ["generateContent"]},
                                                                                 {"name": "models/gemini-2.5-flash", "supportedGenerationMethods": ["generateContent"]}]}))
    seen = []

    def post(url, **k):
        seen.append(url)
        if "gemini-9-flash:" in url:
            return Reply(429, {"error": {"message": "Quota exceeded for metric: free_tier_requests, limit: 0, model: gemini-9-flash", "status": "RESOURCE_EXHAUSTED"}})
        return Reply(200, answer("worked"))
    monkeypatch.setattr(httpx, "post", post)
    text, _ = gemini.research("q", 1, sleep=lambda s: None)
    assert text == "worked" and "gemini-9-flash" in gemini.bad_models() and gemini.model_for("research") == "gemini-2.5-flash"


def test_repeated_rate_limits_wait_longer_and_then_explain_which_limit(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "AIza" + "r" * 35)
    waits = []
    busy = Reply(429, {"error": {"message": "Quota exceeded for metric: generate_content_free_tier_requests, limit: 5, model: gemini-2.5-flash", "status": "RESOURCE_EXHAUSTED"}})
    with pytest.raises(gemini.GeminiError) as caught:
        gemini.research("q2", 1, sleep=waits.append, post=lambda *a, **k: busy)
    assert "limit: 5" in str(caught.value) and max(waits) >= 60
