"""Self-update from GitHub Releases: check, download, verify, swap, restart.

The release must contain TillScout.exe and SHA256SUMS.txt. The download is only
installed when its SHA-256 matches the checksum file published with the release.
"""
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import time

import httpx

from .paths import resource_path

API_BASE = "https://api.github.com"
USER_AGENT = "TillScout-Updater/1.0"
EXE_NAME = "TillScout.exe"
SUMS_NAME = "SHA256SUMS.txt"
MAX_EXE_BYTES = 600 * 1024 * 1024


class UpdateError(Exception):
    """A problem the officer can be told about in plain words."""


def update_repo():
    repo = os.environ.get("TILLSCOUT_UPDATE_REPO", "")
    if not repo:
        try:
            with open(resource_path("update_source.json"), encoding="utf-8") as handle:
                repo = str(json.load(handle).get("repo", ""))
        except Exception:
            return ""
    return repo if re.fullmatch(r"[\w.-]+/[\w.-]+", repo) else ""


def parse_version(text):
    match = re.fullmatch(r"v?(\d+)\.(\d+)\.(\d+)", (text or "").strip())
    return tuple(int(part) for part in match.groups()) if match else None


def check_for_update(current, repo=None, api_base=API_BASE, download_prefix=None, timeout=10):
    repo = repo or update_repo()
    if not repo:
        return {"ok": False, "error": "Updates are not set up for this copy."}
    prefix = download_prefix or f"https://github.com/{repo}/releases/download/"

    try:
        response = httpx.get(
            f"{api_base}/repos/{repo}/releases/latest",
            headers={"User-Agent": USER_AGENT, "Accept": "application/vnd.github+json"},
            timeout=timeout, follow_redirects=True,
        )
    except Exception:
        return {"ok": False, "error": "Could not reach the update server."}
    if response.status_code == 404:
        return {"ok": False, "error": "No published update was found."}
    if response.status_code != 200:
        return {"ok": False, "error": f"The update server answered {response.status_code}."}

    try:
        release = response.json()
        latest = parse_version(release.get("tag_name"))
        mine = parse_version(current)
        assets = {a.get("name"): a for a in release.get("assets", [])}
    except Exception:
        return {"ok": False, "error": "The update information was not understood."}
    if not latest or not mine:
        return {"ok": False, "error": "The update information was not understood."}

    result = {
        "ok": True, "available": False, "current": current,
        "version": ".".join(str(part) for part in latest),
        "notes": (release.get("body") or "").strip()[:600],
    }
    if latest <= mine:
        return result

    exe, sums = assets.get(EXE_NAME), assets.get(SUMS_NAME)
    if not exe or not sums:
        return {"ok": False, "error": "The newest release is missing its files."}
    for asset in (exe, sums):
        if not str(asset.get("browser_download_url", "")).startswith(prefix):
            return {"ok": False, "error": "The update files came from an unexpected address."}

    result.update(available=True, size=int(exe.get("size") or 0),
                  exe_url=exe["browser_download_url"], sums_url=sums["browser_download_url"])
    return result


def expected_hash(sums_text):
    for line in sums_text.splitlines():
        parts = line.split()
        if len(parts) >= 2 and parts[-1].lstrip("*") == EXE_NAME \
                and re.fullmatch(r"[0-9a-fA-F]{64}", parts[0]):
            return parts[0].lower()
    return ""


def download_update(info, progress=None, dest_dir=None):
    emit = progress or (lambda event: None)
    headers = {"User-Agent": USER_AGENT}
    dest_dir = dest_dir or tempfile.mkdtemp(prefix="tillscout-update-")
    target = os.path.join(dest_dir, "TillScout-new.exe")

    emit({"stage": "download", "message": "Starting download…", "percent": 0})
    try:
        sums = httpx.get(info["sums_url"], headers=headers, timeout=20, follow_redirects=True)
        sums.raise_for_status()
    except Exception:
        raise UpdateError("Could not download the checksum file.")
    expected = expected_hash(sums.text)
    if not expected:
        raise UpdateError("The checksum file did not list TillScout.exe.")

    digest = hashlib.sha256()
    received, last_emit, last_percent = 0, 0.0, -1
    total = int(info.get("size") or 0)
    try:
        with httpx.stream("GET", info["exe_url"], headers=headers, timeout=30,
                          follow_redirects=True) as response:
            response.raise_for_status()
            total = int(response.headers.get("content-length") or total)
            with open(target, "wb") as out:
                for chunk in response.iter_bytes(256 * 1024):
                    received += len(chunk)
                    if received > MAX_EXE_BYTES:
                        raise UpdateError("The update file is larger than expected.")
                    digest.update(chunk)
                    out.write(chunk)
                    percent = int(received * 100 / total) if total else 0
                    now = time.monotonic()
                    if percent != last_percent and now - last_emit > 0.4:
                        last_percent, last_emit = percent, now
                        emit({"stage": "download", "percent": percent,
                              "message": f"Downloading {received // 1048576} of {max(total // 1048576, 1)} MB"})
    except UpdateError:
        _discard(target)
        raise
    except Exception:
        _discard(target)
        raise UpdateError("The download was interrupted. Please try again.")

    emit({"stage": "verify", "message": "Verifying download…", "percent": 100})
    if digest.hexdigest().lower() != expected:
        _discard(target)
        raise UpdateError("The download did not match its checksum, so it was discarded.")
    with open(target, "rb") as handle:
        if handle.read(2) != b"MZ":
            _discard(target)
            raise UpdateError("The download is not a Windows program, so it was discarded.")
    return target


def _discard(path):
    try:
        os.remove(path)
    except OSError:
        pass


def build_swap_script(new_path, target_path, relaunch=True):
    """A tiny batch file: wait for this program to exit, swap the files, start the new one."""
    for path in (new_path, target_path):
        if any(char in path for char in '%"^'):
            raise UpdateError("This folder name has characters the updater cannot handle.")
    lines = [
        "@echo off",
        # the new program must not inherit this one's PyInstaller state, or it looks for an unpacked folder that is about to be deleted
        "set PYINSTALLER_RESET_ENVIRONMENT=1",
        "set _MEIPASS2=",
        "set _PYI_APPLICATION_HOME_DIR=",
        "set _PYI_ARCHIVE_FILE=",
        "set _PYI_PARENT_PROCESS_LEVEL=",
        "set _PYI_SPLASH_IPC=",
        "set tries=0",
        "ping 127.0.0.1 -n 6 >nul",
        ":retry",
        f'move /Y "{new_path}" "{target_path}" >nul 2>&1',
        "if not errorlevel 1 goto done",
        "set /a tries+=1",
        "if %tries% GEQ 40 goto finish",
        "ping 127.0.0.1 -n 2 >nul",
        "goto retry",
        ":done",
    ]
    if relaunch:
        lines.append(f'start "" "{target_path}"')
    lines += [":finish", '(goto) 2>nul & del "%~f0" & exit /b 0']
    return "\r\n".join(lines) + "\r\n"


def apply_update(new_path):
    if not getattr(sys, "frozen", False) or not sys.platform.startswith("win"):
        raise UpdateError("Updates can only be installed in the packaged Windows app.")
    target = sys.executable
    if not os.access(os.path.dirname(target), os.W_OK):
        raise UpdateError("This copy of TillScout is in a folder you cannot write to. "
                          "Download the new version instead.")
    script = os.path.join(tempfile.gettempdir(), "tillscout-update.cmd")
    with open(script, "w", newline="") as handle:
        handle.write(build_swap_script(new_path, target))
    detached, no_window = 0x00000008, 0x08000000
    env = {k: v for k, v in os.environ.items() if not (k.startswith("_PYI") or k == "_MEIPASS2")}
    env["PYINSTALLER_RESET_ENVIRONMENT"] = "1"
    subprocess.Popen(["cmd.exe", "/c", script], creationflags=detached | no_window, env=env,
                     close_fds=True, stdin=subprocess.DEVNULL,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
