"""Sign-in to the owner's Dwenlite account. TillScout uses it for one thing only: to reach the computers registered there
(such as "SAM" or "cogni server") so their browsers can open pages this network blocks. No AI is used anywhere in TillScout."""
import json
import os
import sys
import time

import httpx

from .paths import data_dir

API_KEY = "AIzaSyCcRES5X4RSjWcRGm5crwuSl6qUKx6aG6Y"  # Dwenlite's public Firebase web key (it ships in the Dwenlite web app)
HOME_URL = "https://us-central1-leumas-decipher-softwares.cloudfunctions.net/homeApi"
SIGN_IN_URL = "https://identitytoolkit.googleapis.com/v1/accounts:signInWithPassword"
REFRESH_URL = "https://securetoken.googleapis.com/v1/token"


class AccountError(Exception):
    pass


# ---------------------------------------------------------------- stored sign-in
def _file():
    return os.path.join(data_dir(), "cogni.json")


def _protect(text):
    """Windows DPAPI keeps the saved sign-in readable only by this Windows user."""
    if sys.platform != "win32":
        return "plain:" + text
    import base64
    import ctypes
    from ctypes import wintypes

    class Blob(ctypes.Structure):
        _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]

    raw = text.encode()
    src = Blob(len(raw), ctypes.cast(ctypes.create_string_buffer(raw, len(raw)), ctypes.POINTER(ctypes.c_char)))
    out = Blob()
    if not ctypes.windll.crypt32.CryptProtectData(ctypes.byref(src), None, None, None, None, 0, ctypes.byref(out)):
        return "plain:" + text
    data = ctypes.string_at(out.pbData, out.cbData)
    ctypes.windll.kernel32.LocalFree(out.pbData)
    return "dpapi:" + base64.b64encode(data).decode()


def _unprotect(value):
    if value.startswith("plain:"):
        return value[6:]
    if value.startswith("dpapi:") and sys.platform == "win32":
        import base64
        import ctypes
        from ctypes import wintypes

        class Blob(ctypes.Structure):
            _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]

        raw = base64.b64decode(value[6:])
        src = Blob(len(raw), ctypes.cast(ctypes.create_string_buffer(raw, len(raw)), ctypes.POINTER(ctypes.c_char)))
        out = Blob()
        if ctypes.windll.crypt32.CryptUnprotectData(ctypes.byref(src), None, None, None, None, 0, ctypes.byref(out)):
            data = ctypes.string_at(out.pbData, out.cbData)
            ctypes.windll.kernel32.LocalFree(out.pbData)
            return data.decode()
    raise AccountError("The saved Dwenlite sign-in cannot be read. Connect again.")


def load_account():
    try:
        with open(_file(), encoding="utf-8") as handle:
            raw = json.load(handle)
        return {"email": raw["email"], "refresh": _unprotect(raw["refresh"])}
    except AccountError:
        return None
    except Exception:
        return None


def save_account(email, refresh_token):
    os.makedirs(data_dir(), exist_ok=True)
    with open(_file(), "w", encoding="utf-8") as handle:
        json.dump({"email": email, "refresh": _protect(refresh_token)}, handle)


def forget_account():
    try:
        os.remove(_file())
    except FileNotFoundError:
        pass


def status():
    account = load_account()
    return {"connected": bool(account), "email": account["email"] if account else ""}


# ---------------------------------------------------------------- sign-in
_token = {"value": "", "expires": 0.0}


def _post_json(url, payload, timeout=15):
    try:
        reply = httpx.post(url, json=payload, timeout=timeout)
    except httpx.HTTPError as error:
        raise AccountError("Cannot reach Dwenlite. Check the internet connection.") from error
    return reply


def connect(email, password):
    """Sign in once. The password is not saved; only a refresh token is, protected for this Windows user."""
    email = (email or "").strip()
    if not email or not password:
        raise AccountError("Enter the email and password you use for Dwenlite Dwenlite.")
    reply = _post_json(f"{SIGN_IN_URL}?key={API_KEY}",
                       {"email": email, "password": password, "returnSecureToken": True})
    if reply.status_code != 200:
        message = ""
        try:
            message = reply.json().get("error", {}).get("message", "")
        except Exception:
            pass
        if message.startswith(("INVALID_PASSWORD", "INVALID_LOGIN_CREDENTIALS", "EMAIL_NOT_FOUND")):
            raise AccountError("That email or password is not right. If you sign in to Dwenlite with Google, set a password for the account first.")
        raise AccountError("Dwenlite sign-in failed" + (f" ({message})." if message else "."))
    data = reply.json()
    save_account(email, data["refreshToken"])
    _token.update(value=data["idToken"], expires=time.time() + int(data.get("expiresIn", 3600)) - 120)
    return {"email": email}


def _id_token():
    if _token["value"] and time.time() < _token["expires"]:
        return _token["value"]
    account = load_account()
    if not account:
        raise AccountError("Dwenlite is not connected. Connect it in Settings.")
    reply = _post_json(f"{REFRESH_URL}?key={API_KEY}", {"grant_type": "refresh_token", "refresh_token": account["refresh"]})
    if reply.status_code != 200:
        raise AccountError("The Dwenlite sign-in expired. Connect again in Settings.")
    data = reply.json()
    save_account(account["email"], data.get("refresh_token", account["refresh"]))
    _token.update(value=data["id_token"], expires=time.time() + int(data.get("expires_in", 3600)) - 120)
    return _token["value"]


def _home(action, body, timeout=20):
    """One plain (non-streaming) call to Dwenlite's API."""
    token = _id_token()
    try:
        reply = httpx.post(HOME_URL, json={"action": action, **body}, timeout=timeout,
                           headers={"Authorization": f"Bearer {token}"})
    except httpx.HTTPError as error:
        raise AccountError("Cannot reach Dwenlite. Check the internet connection.") from error
    try:
        data = reply.json()
    except ValueError:
        data = {}
    if reply.status_code == 401:
        _token.update(value="", expires=0.0)
    if reply.status_code != 200:
        raise AccountError(data.get("error") or f"Dwenlite answered with status {reply.status_code}.")
    return data
