"""Credential kinds: how a value is normalized, redacted and shown per kind."""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
from pathlib import Path

from . import values
from .values import InvalidValue

KINDS: tuple[str, ...] = ("token", "password", "ssh-key")


def normalize(kind: str, raw: str, scratch: Path | None = None) -> str:
    """`raw` in the stored form of `kind`. An SSH key is checked with ssh-keygen through a
    short-lived copy inside `scratch` (the tok home's vault/.scratch), never in $TMPDIR."""
    # Messages never include the value: they may end up in logs and terminals.
    if kind == "token":
        return values.normalize_value(raw)
    if kind == "password":
        # Spaces can be part of a password; only the line end typed or piped in goes.
        value = raw.removesuffix("\r\n") if raw.endswith("\r\n") else raw.removesuffix("\n")
        if not value.strip():
            raise InvalidValue("password is empty or only whitespace")
        if "\n" in value or "\r" in value:
            raise InvalidValue("password must be a single line")
        return value
    if kind == "ssh-key":
        if scratch is None:
            raise TypeError("an SSH key is checked inside the tok home: pass scratch")
        value = raw.rstrip("\r\n").replace("\r\n", "\n") + "\n"
        ssh_key_info(value, scratch)
        return value
    raise InvalidValue(f"unknown kind {kind!r}")


def secret_parts(kind: str, value: str) -> list[str]:
    """Strings to register with redact: a key's body lines leak on their own too."""
    parts = [value]
    if kind == "ssh-key":
        parts += [
            line for line in value.splitlines() if line and not line.startswith("-----")
        ]
    return parts


def display(kind: str, value: str, *, key_file: Path | None = None,
            cached: dict | None = None) -> str:
    """How show prints a value. An SSH key: its type and public fingerprint, from `cached`
    (recorded when the version was stored) or else read from `key_file` in the vault."""
    if kind == "token":
        return values.mask(value)
    if kind == "password":
        return "****"
    if cached and cached.get("type") and cached.get("fingerprint"):
        return f"{cached['type']} {cached['fingerprint']}"
    if key_file is None:
        return "ssh key (unreadable)"
    try:
        key_type, fp = ssh_key_file_info(key_file)
    except InvalidValue as e:
        # Say why when the tool, not the key, is the problem (messages are value-free).
        why = "ssh-keygen not found" if "not found" in str(e) else (
            "ssh-keygen timed out" if "timed out" in str(e) else "unreadable")
        return f"ssh key ({why})"
    return f"{key_type} {fp}"


def with_ssh_key(version: dict, kind: str, key_file: Path) -> dict:
    """`version` (a state entry) with the key type and public fingerprint of the SSH key in
    `key_file` under "ssh_key", so show needs no ssh-keygen; unchanged for other kinds or
    when ssh-keygen cannot tell (show then reads the vault file)."""
    if kind != "ssh-key":
        return version
    try:
        key_type, fp = ssh_key_file_info(key_file)
    except InvalidValue:
        return version
    return {**version, "ssh_key": {"type": key_type, "fingerprint": fp}}


def ssh_key_info(value: str, scratch: Path) -> tuple[str, str]:
    """(type, fingerprint) of a candidate SSH private key; refuses anything else.

    ssh-keygen only reads files, so the value goes into a private directory inside
    `scratch` (0700, under the vault) for the moment of the check; never via argv.
    """
    try:
        scratch.mkdir(mode=0o700, parents=True, exist_ok=True)
        scratch.chmod(0o700)
        tmp = Path(tempfile.mkdtemp(prefix="ssh-", dir=scratch))
    except OSError:
        raise InvalidValue("could not check the SSH key") from None
    try:
        path = tmp / "key"
        try:
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write(value)
        except (OSError, UnicodeError):
            raise InvalidValue("could not check the SSH key") from None
        probe = _keygen("-y", "-P", "", path=path)
        if probe.returncode != 0 and "passphrase" not in probe.stderr.lower():
            raise InvalidValue("not an SSH private key")
        return _parse_fingerprint(_keygen("-l", path=path))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def ssh_key_file_info(key_file: Path) -> tuple[str, str]:
    """(type, fingerprint) of the key stored in `key_file`, read in place; a sealed file is
    opened and checked through a private scratch copy (ssh_key_info)."""
    from tokward import vaultcrypt  # vaultcrypt -> paths; keep kinds light for the manifest
    from tokward.paths import TokHome

    try:
        head = key_file.open("rb").read(len(vaultcrypt.SEAL_HEADER))
    except OSError:
        raise InvalidValue("could not read the SSH key") from None
    if vaultcrypt.is_sealed(head):
        home = TokHome.from_env()
        try:
            value = vaultcrypt.read_file(home, key_file).decode("utf-8")
        except (vaultcrypt.VaultLocked, OSError, UnicodeError):
            raise InvalidValue("could not open the sealed SSH key") from None
        return ssh_key_info(value, home.scratch_dir)
    return _parse_fingerprint(_keygen("-l", path=key_file))


def _keygen(*args: str, path: Path) -> subprocess.CompletedProcess[str]:
    try:
        return subprocess.run(
            ["ssh-keygen", *args, "-f", str(path)],
            capture_output=True, text=True, env={**os.environ, "LC_ALL": "C"}, timeout=10,
            stdin=subprocess.DEVNULL,
        )
    except FileNotFoundError:
        raise InvalidValue("ssh-keygen not found; install OpenSSH to store SSH keys") from None
    except subprocess.TimeoutExpired:
        raise InvalidValue("ssh-keygen timed out") from None
    except (OSError, subprocess.SubprocessError):
        raise InvalidValue("could not check the SSH key") from None


def _parse_fingerprint(info: subprocess.CompletedProcess[str]) -> tuple[str, str]:
    # "256 SHA256:abc comment (ED25519)"
    fields = info.stdout.split()
    if info.returncode != 0 or len(fields) < 3 or not fields[1].startswith("SHA256:"):
        return ("SSH", "fingerprint needs the passphrase")
    return (fields[-1].strip("()"), fields[1])
