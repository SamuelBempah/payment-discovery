import hashlib
import json
import os
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from src import updater

EXE = b"MZ" + os.urandom(200_000)
GOOD_SUMS = f"{hashlib.sha256(EXE).hexdigest()}  TillScout.exe\n"


class FakeGitHub:
    """Serves a release JSON, the exe and the checksum file on localhost."""

    def __init__(self, tag="v1.2.0", exe=EXE, sums=GOOD_SUMS, with_assets=True, host_prefix=True):
        self.routes = {}
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_GET(self):
                body = outer.routes.get(self.path)
                if body is None:
                    self.send_response(404)
                    self.end_headers()
                    return
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        self.server = HTTPServer(("127.0.0.1", 0), Handler)
        self.base = f"http://127.0.0.1:{self.server.server_port}"
        files = f"{self.base}/dl/"
        assets = []
        if with_assets:
            assets = [
                {"name": "TillScout.exe", "size": len(exe), "browser_download_url": files + "TillScout.exe"},
                {"name": "SHA256SUMS.txt", "size": 100, "browser_download_url": files + "SHA256SUMS.txt"},
            ]
        self.routes["/repos/o/r/releases/latest"] = json.dumps(
            {"tag_name": tag, "body": "Faster and smoother", "assets": assets}).encode()
        self.routes["/dl/TillScout.exe"] = exe
        self.routes["/dl/SHA256SUMS.txt"] = sums.encode()
        self.files_prefix = files
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()


@pytest.fixture
def github():
    made = []

    def make(**kwargs):
        fake = FakeGitHub(**kwargs)
        made.append(fake)
        return fake

    yield make
    for fake in made:
        fake.close()


def check(fake, current="1.1.0", prefix=None):
    return updater.check_for_update(current, repo="o/r", api_base=fake.base,
                                    download_prefix=prefix or fake.files_prefix)


def test_version_parsing():
    assert updater.parse_version("v1.2.10") == (1, 2, 10)
    assert updater.parse_version("1.2.3") == (1, 2, 3)
    assert updater.parse_version("1.2") is None
    assert updater.parse_version("v1.2.3-beta") is None
    assert updater.parse_version("1.2.10") > updater.parse_version("1.2.9")   # numeric, not text


def test_newer_release_is_offered(github):
    info = check(github(tag="v1.2.0"))
    assert info["ok"] and info["available"] and info["version"] == "1.2.0"
    assert info["notes"] == "Faster and smoother"


def test_same_or_older_release_is_not_offered(github):
    assert check(github(tag="v1.1.0"))["available"] is False
    assert check(github(tag="v1.0.9"))["available"] is False


def test_release_without_files_or_from_unexpected_address_is_refused(github):
    assert "missing" in check(github(with_assets=False))["error"]
    assert "unexpected address" in check(github(), prefix="https://github.com/o/r/releases/download/")["error"]


def test_unknown_repo_is_reported_calmly(github):
    fake = github()
    info = updater.check_for_update("1.1.0", repo="no/such", api_base=fake.base, download_prefix="x")
    assert info == {"ok": False, "error": "No published update was found."}


def test_server_down_is_reported_calmly():
    info = updater.check_for_update("1.1.0", repo="o/r", api_base="http://127.0.0.1:9", timeout=2)
    assert info["ok"] is False and "reach" in info["error"]


def test_good_download_is_verified_and_progress_reported(github, tmp_path):
    info = check(github())
    events = []
    path = updater.download_update(info, progress=events.append, dest_dir=str(tmp_path))
    assert open(path, "rb").read() == EXE
    assert events[-1]["stage"] == "verify"
    assert any(e["stage"] == "download" for e in events)


def test_tampered_download_is_discarded(github, tmp_path):
    fake = github(sums=f"{'0' * 64}  TillScout.exe\n")
    with pytest.raises(updater.UpdateError, match="checksum"):
        updater.download_update(check(fake), dest_dir=str(tmp_path))
    assert not os.path.exists(tmp_path / "TillScout-new.exe")


def test_checksum_file_without_our_exe_is_refused(github, tmp_path):
    fake = github(sums=f"{hashlib.sha256(EXE).hexdigest()}  Other.exe\n")
    with pytest.raises(updater.UpdateError, match="did not list"):
        updater.download_update(check(fake), dest_dir=str(tmp_path))


def test_download_that_is_not_a_windows_program_is_discarded(github, tmp_path):
    junk = b"<html>not an exe</html>" * 100
    fake = github(exe=junk, sums=f"{hashlib.sha256(junk).hexdigest()}  TillScout.exe\n")
    with pytest.raises(updater.UpdateError, match="not a Windows program"):
        updater.download_update(check(fake), dest_dir=str(tmp_path))


def test_updates_refuse_to_run_outside_the_packaged_app():
    with pytest.raises(updater.UpdateError, match="packaged"):
        updater.apply_update("whatever.exe")


def test_swap_script_rejects_risky_paths():
    with pytest.raises(updater.UpdateError):
        updater.build_swap_script("C:\\a\\new.exe", "C:\\100%\\TillScout.exe")


def test_swap_script_waits_swaps_and_relaunches():
    text = updater.build_swap_script("C:\\Temp\\new.exe", "C:\\Apps\\TillScout.exe")
    assert 'move /Y "C:\\Temp\\new.exe" "C:\\Apps\\TillScout.exe"' in text
    assert 'start "" "C:\\Apps\\TillScout.exe"' in text
    assert text.index("move /Y") < text.index("start")
    assert "relaunch" not in updater.build_swap_script("a", "b", relaunch=False) and \
        'start ""' not in updater.build_swap_script("a", "b", relaunch=False)


@pytest.mark.skipif(not sys.platform.startswith("win"), reason="runs the real batch file on Windows only")
def test_swap_script_really_replaces_a_file_on_windows(tmp_path):
    new, target = tmp_path / "new.exe", tmp_path / "TillScout.exe"
    new.write_text("new version")
    target.write_text("old version")
    script = tmp_path / "swap.cmd"
    script.write_text(updater.build_swap_script(str(new), str(target), relaunch=False), newline="")
    subprocess.run(["cmd.exe", "/c", str(script)], timeout=60, check=True)
    assert target.read_text() == "new version"
    assert not new.exists()
    assert not script.exists()          # the script deletes itself
