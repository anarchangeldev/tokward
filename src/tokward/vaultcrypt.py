"""Sealing of stored values with age (security step 1).

The vault has one age X25519 identity. Its public half (the recipient) lives in
vault/.recipient, so sealing needs no secret; the private half lives in a keystore: the macOS
Keychain, or a file when the test hook TOK_KEYSTORE_FILE is set. A file is sealed iff it
starts with SEAL_HEADER, so plain and sealed files coexist and every reader takes both.
Neither values nor the identity ever appear in argv or in an exception message.
"""

from __future__ import annotations

import json
import os
import subprocess
import time
from pathlib import Path
from collections.abc import Iterator
from typing import Protocol

from pyrage import DecryptError, decrypt, encrypt, passphrase, x25519

from tokward.atomic import atomic_write
from tokward.paths import TokHome

SEAL_HEADER = b"age-encryption.org/v1\n"
SERVICE = "tokward-vault"
ITEM_NOT_FOUND = 44  # errSecItemNotFound as `security` exits; anything else is not "missing"


class VaultLocked(Exception):
    """The vault's identity is not available, so a sealed value cannot be opened."""


class NoVault(Exception):
    """The vault was never initialised (no vault/.recipient)."""


class Keystore(Protocol):
    def get(self, account: str) -> str | None: ...
    def put(self, account: str, identity: str) -> None: ...
    def delete(self, account: str) -> None: ...


def _keychain_args() -> list[str]:
    path = os.environ.get("TOK_KEYCHAIN")
    return [path] if path else []


class KeychainKeystore:
    """The macOS Keychain through the security CLI. The identity goes to `security -i` on
    stdin, never in argv; the item is created by `security`, so `security` reads it back
    without a prompt."""

    def get(self, account: str) -> str | None:
        r = subprocess.run(["security", "find-generic-password", "-a", account, "-s", SERVICE,
                            "-w", *_keychain_args()], capture_output=True, text=True)
        if r.returncode == 0:
            return r.stdout.strip() or None
        if r.returncode == ITEM_NOT_FOUND:
            return None
        raise VaultLocked(f"the Keychain is locked or unavailable (security exit "
                          f"{r.returncode}); unlock it and try again")

    def put(self, account: str, identity: str) -> None:
        keychain = " ".join(_quote(a) for a in _keychain_args())
        line = (f"add-generic-password -U -a {_quote(account)} -s {SERVICE} "
                f"-w {_quote(identity)} {keychain}").rstrip() + "\n"
        r = subprocess.run(["security", "-i"], input=line, capture_output=True, text=True)
        if r.returncode != 0 or "error" in (r.stderr + r.stdout).lower():
            raise OSError("could not store the vault key in the Keychain")

    def delete(self, account: str) -> None:
        subprocess.run(["security", "delete-generic-password", "-a", account, "-s", SERVICE,
                        *_keychain_args()], capture_output=True, text=True)


def _quote(s: str) -> str:
    """Quote one word for `security -i` (it splits on whitespace and honours double quotes)."""
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"') + '"'


class FileKeystore:
    """Test hook (TOK_KEYSTORE_FILE): account -> identity in a 600 JSON file."""

    def __init__(self, path: Path) -> None:
        self.path = path

    def _load(self) -> dict[str, str]:
        try:
            return json.loads(self.path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return {}

    def get(self, account: str) -> str | None:
        return self._load().get(account)

    def put(self, account: str, identity: str) -> None:
        data = self._load() | {account: identity}
        self.path.parent.mkdir(parents=True, exist_ok=True)
        atomic_write(self.path, json.dumps(data).encode(), 0o600)

    def delete(self, account: str) -> None:
        data = self._load()
        if data.pop(account, None) is not None:
            atomic_write(self.path, json.dumps(data).encode(), 0o600)


def keystore() -> Keystore:
    path = os.environ.get("TOK_KEYSTORE_FILE")
    return FileKeystore(Path(path)) if path else KeychainKeystore()


def account(home: TokHome) -> str:
    return str(home.root.resolve())


_identities: dict[str, x25519.Identity] = {}


def forget_identity() -> None:
    """Drop the identities cached in this process (tests, and after `vault recover`)."""
    _identities.clear()


def initialised(home: TokHome) -> bool:
    return home.recipient_file.is_file()


def init(home: TokHome) -> str:
    """Create the vault identity: private half to the keystore, public half to
    vault/.recipient. Returns the identity string for the recovery display."""
    if initialised(home):
        raise FileExistsError("the vault is already initialised")
    # vault/.recipient alone may be lost (a restore that skips dotfiles): never make a second
    # key over a vault that already has one, or the recovery key would stop matching.
    if keystore().get(account(home)):
        raise FileExistsError("the Keychain already holds a vault key for this tok home but "
                              "vault/.recipient is missing; run 'tok vault recover' with your "
                              "recovery key")
    if any_sealed(home):
        raise FileExistsError("sealed files exist but vault/.recipient is missing; run "
                              "'tok vault recover' with your recovery key")
    identity = x25519.Identity.generate()
    secret = str(identity)
    keystore().put(account(home), secret)
    if keystore().get(account(home)) != secret:
        keystore().delete(account(home))
        raise OSError("the vault key did not reach the Keychain; nothing was sealed")
    if home.recovery_file.exists():  # it holds an older key: a backup locked with it never opens
        home.recovery_file.rename(home.recovery_file.with_name(
            f"{home.recovery_file.name}.old-{int(time.time())}"))
    write_recipient(home, identity)
    _identities[account(home)] = identity
    return secret


def write_recipient(home: TokHome, identity: x25519.Identity) -> None:
    home.vault_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
    atomic_write(home.recipient_file, (str(identity.to_public()) + "\n").encode(), 0o600)


def sealed_files(home: TokHome) -> Iterator[Path]:
    """Every sealed file under vault/ (values, backups, trash, the fingerprint key)."""
    if not home.vault_dir.is_dir():
        return
    for f in home.vault_dir.rglob("*"):
        if f.name.startswith(home.recovery_file.name):
            continue  # sealed with a passphrase, not with the vault key
        if f.is_file() and not f.is_symlink():
            try:
                with f.open("rb") as fh:
                    head = fh.read(len(SEAL_HEADER))
            except OSError:
                continue
            if is_sealed(head):
                yield f


def any_sealed(home: TokHome) -> bool:
    return next(sealed_files(home), None) is not None


def opens(identity: x25519.Identity, path: Path) -> bool:
    try:
        decrypt(path.read_bytes(), [identity])
        return True
    except (DecryptError, OSError):
        return False


def recipient(home: TokHome) -> x25519.Recipient:
    try:
        text = home.recipient_file.read_text(encoding="utf-8").strip()
    except FileNotFoundError:
        raise NoVault("the vault is not initialised (run tok setup)") from None
    return x25519.Recipient.from_str(text)


def identity(home: TokHome) -> x25519.Identity:
    key = account(home)
    if key not in _identities:
        secret = keystore().get(key)
        if not secret:
            raise VaultLocked("the vault key is not in the Keychain; put it back with "
                              "'tok vault recover' (your recovery key)")
        try:
            _identities[key] = x25519.Identity.from_str(secret)
        except Exception:
            raise VaultLocked("the vault key in the Keychain is damaged; put it back with "
                              "'tok vault recover'") from None
    return _identities[key]


def is_sealed(data: bytes) -> bool:
    return data.startswith(SEAL_HEADER)


def seal(home: TokHome, data: bytes) -> bytes:
    return encrypt(data, [recipient(home)])


def open_bytes(home: TokHome, data: bytes) -> bytes:
    if not is_sealed(data):
        return data
    try:
        return decrypt(data, [identity(home)])
    except DecryptError:
        raise VaultLocked("a sealed file does not open with the vault key in the Keychain; "
                          "put the right key back with 'tok vault recover'") from None


def read_file(home: TokHome, path: Path) -> bytes:
    return open_bytes(home, path.read_bytes())


MIN_PASSPHRASE = 12


def write_recovery(home: TokHome, identity: str, phrase: str) -> None:
    """vault/.recovery: the identity sealed with `phrase` (age scrypt). Replaces an old one."""
    if len(phrase) < MIN_PASSPHRASE:
        raise ValueError(f"a recovery passphrase needs at least {MIN_PASSPHRASE} characters")
    home.vault_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
    atomic_write(home.recovery_file, passphrase.encrypt(identity.encode(), phrase), 0o600)


def identity_from_passphrase(home: TokHome, phrase: str) -> x25519.Identity:
    """The identity in vault/.recovery; ValueError for a wrong passphrase (never echoed)."""
    try:
        data = passphrase.decrypt(home.recovery_file.read_bytes(), phrase)
        return x25519.Identity.from_str(data.decode())
    except FileNotFoundError:
        raise ValueError("there is no recovery passphrase file (vault/.recovery)") from None
    except Exception:  # noqa: BLE001 -- DecryptError, bad content: say nothing about it
        raise ValueError("wrong recovery passphrase") from None
