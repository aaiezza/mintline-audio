"""Pairing key storage available to the Windows account that approved setup."""

from __future__ import annotations

import base64
import json
import secrets

from .config import atomic_json, authorized, token_digest

UI_FORBIDDEN = 1  # CRYPTPROTECT_UI_FORBIDDEN


def installed_owner_settings():
    import win32api
    import win32security

    from .service import settings

    values = settings()
    token = win32security.OpenProcessToken(win32api.GetCurrentProcess(), win32security.TOKEN_QUERY)
    try:
        sid = win32security.ConvertSidToStringSid(
            win32security.GetTokenInformation(token, win32security.TokenUser)[0]
        )
    finally:
        token.Close()
    if sid != values["OwnerSid"]:
        raise RuntimeError("Sign in as the Windows account selected in Setup.")
    return values


def read_config(directory):
    path = directory / "config.json"
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise RuntimeError("Complete audio setup from the Start menu first.") from None


def protect_key(config, key):
    import win32crypt

    encrypted = win32crypt.CryptProtectData(
        key.encode("ascii"), "Pairing key", None, None, None, UI_FORBIDDEN
    )
    config.update(
        token_hash=token_digest(key),
        protected_pairing_key=base64.b64encode(encrypted).decode("ascii"),
    )


def read_key(directory):
    import pywintypes
    import win32crypt

    config = read_config(directory)
    if "protected_pairing_key" not in config:
        return None
    try:
        encrypted = base64.b64decode(config["protected_pairing_key"], validate=True)
        _, plaintext = win32crypt.CryptUnprotectData(encrypted, None, None, None, UI_FORBIDDEN)
        key = plaintext.decode("ascii")
        if authorized(config, key):
            return key
    except (ValueError, TypeError, pywintypes.error):
        pass
    raise RuntimeError(
        "Windows could not recover the saved key. Rotate it to create a viewable key."
    )


def rotate_key(directory):
    """Replace the verifier and protected copy together while the caller holds the host lock."""
    config = read_config(directory)
    key = secrets.token_urlsafe(32)
    protect_key(config, key)
    atomic_json(directory / "config.json", config)
    return key


def copy_key(key, hwnd):
    import win32clipboard

    win32clipboard.OpenClipboard(hwnd)
    try:
        win32clipboard.EmptyClipboard()
        win32clipboard.SetClipboardText(key, win32clipboard.CF_UNICODETEXT)
    finally:
        win32clipboard.CloseClipboard()
