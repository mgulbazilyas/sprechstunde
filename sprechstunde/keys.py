"""API keys in the Mac Keychain or the Windows Credential Manager, one per address.

A key is saved under the address it was entered for, so it is never sent to another server.
"""

import logging

import keyring
from keyring.errors import KeyringError, PasswordDeleteError

SERVICE = "Sprechstunde"
log = logging.getLogger("uvicorn.error")


def get(url: str) -> str:
    try:
        return keyring.get_password(SERVICE, url) or ""
    except KeyringError as exc:
        log.warning("reading the API key failed: %s", type(exc).__name__)
        return ""


def put(url: str, key: str) -> None:
    keyring.set_password(SERVICE, url, key)


def delete(url: str) -> None:
    try:
        keyring.delete_password(SERVICE, url)
    except PasswordDeleteError:  # there was none
        pass
