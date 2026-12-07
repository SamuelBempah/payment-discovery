from types import SimpleNamespace as S

from src import windowstate


def test_first_run_has_no_state(tmp_path, monkeypatch):
    monkeypatch.setenv("TILLSCOUT_HOME", str(tmp_path))
    assert windowstate.load() is None


def test_round_trip_and_tiny_window_rejected(tmp_path, monkeypatch):
    monkeypatch.setenv("TILLSCOUT_HOME", str(tmp_path))
    windowstate.save({"x": 10, "y": 20, "width": 1300, "height": 800, "maximized": True})
    assert windowstate.load() == {"x": 10, "y": 20, "width": 1300, "height": 800, "maximized": True}
    windowstate.save({"x": 10, "y": 20, "width": 100, "height": 100, "maximized": False})
    assert windowstate.load() is None


def test_unplugged_monitor_means_not_on_screen():
    screens = [S(x=0, y=0, width=1920, height=1080)]
    here = {"x": 100, "y": 100, "width": 1200, "height": 800}
    gone = {"x": 2500, "y": 100, "width": 1200, "height": 800}
    assert windowstate.on_screen(here, screens)
    assert not windowstate.on_screen(gone, screens)
