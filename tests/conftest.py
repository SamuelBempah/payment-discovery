import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ["TILLSCOUT_HOME"] = tempfile.mkdtemp()


import pytest


@pytest.fixture(autouse=True)
def _no_network_for_scripts(monkeypatch):
    """The engine opens a site's script files and watches a browser load; tests never do either."""
    from src import engine
    monkeypatch.setattr(engine, "_fetch_bytes", lambda url: None)
    monkeypatch.setattr(engine, "requests_made", lambda url, timeout=30: [])
    monkeypatch.setattr(engine, "checkout_walk", lambda url, timeout=25: {"pages": [], "added": False, "options": []})
    import types
    monkeypatch.setattr(engine, "registry_search", types.SimpleNamespace(lookup=lambda name, **k: {"matches": [], "best": None, "error": "", "searched": [], "note": ""}))
