"""The private key of the App in the Keychain of macOS.

The key goes to `security` over its standard input, never as an argument, where other programs of this Mac could see it. What `security`
prints is only read here and never shown: in an error it repeats its input. Its exit code after a write proves nothing, so the item is
read again and compared. An item that is there is never replaced or deleted: nobody here can know whose key it is.
"""

from __future__ import annotations

import base64
import re
from typing import Any, Optional

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

from ..errors import NhctlError
from ..github import SECURITY, parse_app_key
from .base import Blocked, Uncertain

# The exit code of `security find-generic-password` when there is no such item.
_NO_ITEM = 44
# `security -i` cuts a longer line into two commands without a word.
LINE_LIMIT = 4094
_NAME_RE = re.compile(r"[A-Za-z0-9._@-]+")


def item(setup: Any) -> str:
    return f"{setup.value('github_app.keychain.service')} of the account {setup.value('github_app.keychain.account')}"


def read(setup: Any) -> Optional[Any]:
    """The key in the item of the settings, or None when there is no such item."""
    result = setup.tools.run([SECURITY, "find-generic-password", "-a", _name(setup, "account"), "-s", _name(setup, "service"), "-w"])
    if result.code == _NO_ITEM:
        return None
    if result.code != 0:
        raise Blocked(f"The Keychain did not give the item {item(setup)} (exit code {result.code}). Unlock the Keychain, or allow it when macOS asks.")
    try:
        return parse_app_key(result.out)
    except NhctlError:
        raise Blocked(f"The item {item(setup)} is in the Keychain, but it holds no key of an App. {_other_name()}") from None


def check_room(setup: Any, key: Any = None) -> bool:
    """Whether the item of the settings holds this key already. Blocked when it holds something else."""
    found = read(setup)
    if found is None:
        return False
    if key is None or not same(found, key):
        raise Blocked(f"There is an item {item(setup)} in the Keychain already, {'with another key' if key is not None else 'and it may belong to something else'}. "
                      f"Setup never replaces or deletes one. {_other_name()}")
    return True


def store(setup: Any, pem: bytes) -> None:
    """Puts a key into the item of the settings, which has to be missing, and reads it back."""
    line = f"add-generic-password -a {_name(setup, 'account')} -s {_name(setup, 'service')} -w {base64.b64encode(pem).decode()}\n"
    if len(line) > LINE_LIMIT:
        raise NhctlError("The key is too long for the command security. GitHub makes keys of 2,048 bits. Nothing was stored.")
    try:
        # Without -U it does not touch an item that appeared in the meantime.
        setup.tools.run([SECURITY, "-i"], text=line)
    except Uncertain:
        pass
    if not check_room(setup, load(pem)):
        raise NhctlError(f"The Keychain has not taken the item {item(setup)}.")


def load(pem: bytes) -> Any:
    """The private key of a PEM file. NhctlError without a word of the content when it is something else."""
    try:
        key = serialization.load_pem_private_key(pem, password=None)
    except Exception:  # noqa: BLE001 - some errors of the library repeat what they could not read
        key = None
    if not isinstance(key, rsa.RSAPrivateKey):
        raise NhctlError("This is no private RSA key in a PEM file without a password.") from None
    return key


def same(one: Any, other: Any) -> bool:
    return isinstance(one, rsa.RSAPrivateKey) and isinstance(other, rsa.RSAPrivateKey) and one.private_numbers() == other.private_numbers()


def _name(setup: Any, what: str) -> str:
    value = setup.value(f"github_app.keychain.{what}")
    if not _NAME_RE.fullmatch(value):
        raise Blocked(f"github_app.keychain.{what} may only have letters, digits and . _ @ -: {value}")
    return value


def _other_name() -> str:
    return "Choose a name that is not used yet: nhctl setup plan settings --set github_app.keychain.service=<name>. Then start this again."
