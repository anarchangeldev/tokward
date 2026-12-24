"""Token value normalization, fingerprinting and masking."""

from __future__ import annotations

import hashlib
import hmac
import os
import secrets
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from tokward.paths import TokHome


class InvalidValue(ValueError):
    pass


def normalize_value(raw: str) -> str:
    value = raw.strip()
    if not value:
        raise InvalidValue("token value is empty")
    if "\n" in value or "\r" in value:
        raise InvalidValue("token value must be a single line")
    return value


def fingerprint(value: str, key: bytes | None = None) -> str:
    data = value.encode("utf-8")
    digest = hmac.new(key, data, hashlib.sha256) if key is not None else hashlib.sha256(data)
    return digest.hexdigest()[:12]


def fingerprint_for(home: TokHome, kind: str, value: str) -> str:
    """The fingerprint tok shows and records for a value of `kind`.

    A password is chosen by a human: its plain SHA-256 would let anyone who sees the
    fingerprint (show, history, the audit log) test guesses offline, so it is keyed with a
    random secret kept in the vault. Tokens and SSH keys keep the plain SHA-256.
    """
    return fingerprint(value, _fingerprint_key(home) if kind == "password" else None)


class FingerprintKeyMissing(Exception):
    pass


_may_create_key = True


@contextmanager
def read_only() -> Iterator[None]:
    """For a command that must change nothing: a missing fingerprint key is an error."""
    global _may_create_key
    before, _may_create_key = _may_create_key, False
    try:
        yield
    finally:
        _may_create_key = before


def _fingerprint_key(home: TokHome) -> bytes:
    """The key in vault/.fingerprint-key, created (32 random bytes, 0600) on first use; sealed
    when the vault is initialised, so the disk alone gives no guessing oracle."""
    from tokward import vaultcrypt  # vaultcrypt -> paths; keep values importable on its own

    path = home.fingerprint_key
    try:
        return vaultcrypt.read_file(home, path)
    except FileNotFoundError:
        if not _may_create_key:
            raise FingerprintKeyMissing(
                "vault/.fingerprint-key is missing; password fingerprints cannot be compared"
            ) from None
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    key = secrets.token_bytes(32)
    data = vaultcrypt.seal(home, key) if vaultcrypt.initialised(home) else key
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".tmp.")
    try:
        with os.fdopen(fd, "wb") as f:
            os.fchmod(f.fileno(), 0o600)
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.link(tmp, path)  # never replaces a key another process just created
    except FileExistsError:
        return vaultcrypt.read_file(home, path)
    finally:
        Path(tmp).unlink(missing_ok=True)
    return key


def mask(value: str) -> str:
    if len(value) >= 20:
        return value[:5] + "…" + value[-4:]
    return "****"
