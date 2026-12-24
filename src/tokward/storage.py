"""Plain-file storage of token values: active file, staging and archive.

This is the only module that touches ``*.tkn`` files (apart from the live
expose helpers). Values never appear in exception messages.
"""

from __future__ import annotations

import os
import re
import tempfile
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Callable, Literal, Protocol

from . import redact, vaultcrypt
from .atomic import atomic_write
from .paths import TokHome
from .values import fingerprint_for

ArchiveReason = Literal["replaced", "rejected", "restored-from"]

_STAMP_FORMAT = "%Y%m%dT%H%M%SZ"
_MIN_FINGERPRINT_PREFIX = 6
_ENTRY_RE = re.compile(r"^(\d{8}T\d{6}Z(?:-\d+)?)_(replaced|rejected|restored-from)$")
_SAFE_REF_RE = re.compile(r"^(?:\d{8}T\d{6}Z(?:-\d+)?|[0-9a-f]{6,12})$")
_MAX_ATTEMPTS = 100


class TokenMissing(Exception):
    pass


@dataclass(frozen=True)
class ArchiveEntry:
    id: str
    ts: datetime
    reason: str
    fingerprint: str


class Storage(Protocol):
    def exists(self, name: str) -> bool: ...
    def names(self) -> list[str]: ...
    def read(self, name: str) -> str: ...
    def write_new(self, name: str, value: str) -> None: ...
    def write_staging(self, name: str, value: str) -> None: ...
    def read_staging(self, name: str) -> str | None: ...
    def archive_staging(self, name: str, reason: ArchiveReason) -> ArchiveEntry: ...
    def promote(self, name: str, displaced_reason: ArchiveReason = "replaced") -> ArchiveEntry | None: ...
    def archive_value(self, name: str, value: str, reason: ArchiveReason) -> ArchiveEntry: ...
    def write_active(self, name: str, value: str) -> None: ...
    def versions(self, name: str) -> list[ArchiveEntry]: ...
    def read_version(self, name: str, ref: str) -> str: ...


def _now() -> datetime:
    return datetime.now(UTC)


class PlainStorage:
    def __init__(self, home: TokHome, kind_of: Callable[[str], str] | None = None,
                 sealed: Callable[[str], bool] | None = None) -> None:
        self._home = home
        # The kind decides the fingerprint (a password's is keyed); the manifest knows it.
        self._kind_of = kind_of or (lambda name: "token")
        # Whether a token's values are written sealed (vaultsync.effective_storage).
        self._sealed = sealed or (lambda name: False)

    def _encode(self, name: str, value: str) -> bytes:
        data = value.encode("utf-8")
        return vaultcrypt.seal(self._home, data) if self._sealed(name) else data

    def _read(self, path: Path) -> str:
        return _decode(self._home, path)

    def _fingerprint(self, name: str, value: str) -> str:
        return fingerprint_for(self._home, self._kind_of(name), value)

    # -- active ---------------------------------------------------------

    def exists(self, name: str) -> bool:
        return self._home.token_file(name).is_file()

    def names(self) -> list[str]:
        return sorted(p.stem for p in self._home.vault_dir.glob("*.tkn")
                      if p.is_file() and not p.name.startswith("."))  # e.g. .migrate-tmp.*

    def read(self, name: str) -> str:
        try:
            value = self._read(self._home.token_file(name))
        except FileNotFoundError:
            raise TokenMissing(f"token {name!r} has no value file") from None
        redact.register(value)
        return value

    def write_new(self, name: str, value: str) -> None:
        path = self._home.token_file(name)
        if self.exists(name):
            raise FileExistsError(f"token {name!r} already has a value file")
        _write_noclobber(path, self._encode(name, value))

    def write_active(self, name: str, value: str) -> None:
        atomic_write(self._home.token_file(name), self._encode(name, value))

    # -- staging --------------------------------------------------------

    def write_staging(self, name: str, value: str) -> None:
        path = self._home.staging_file(name)
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        atomic_write(path, self._encode(name, value))

    def read_staging(self, name: str) -> str | None:
        try:
            value = self._read(self._home.staging_file(name))
        except FileNotFoundError:
            return None
        redact.register(value)
        return value

    def archive_staging(self, name: str, reason: ArchiveReason) -> ArchiveEntry:
        staging = self._home.staging_file(name)
        if not staging.is_file():
            raise FileNotFoundError(f"token {name!r} has no staged value")
        return self._move_to_archive(name, staging, reason)

    def promote(self, name: str, displaced_reason: ArchiveReason = "replaced") -> ArchiveEntry | None:
        staging = self._home.staging_file(name)
        if not staging.is_file():
            raise FileNotFoundError(f"token {name!r} has no staged value")
        active = self._home.token_file(name)
        entry = self._move_to_archive(name, active, displaced_reason) if active.is_file() else None
        _move_noclobber(staging, active)
        return entry

    # -- archive --------------------------------------------------------

    def archive_value(self, name: str, value: str, reason: ArchiveReason) -> ArchiveEntry:
        directory = self._archive_dir(name)
        stamp, ts = self._free_stamp(directory)
        for _ in range(_MAX_ATTEMPTS):
            try:
                _write_noclobber(directory / f"{stamp}_{reason}.tkn", self._encode(name, value))
                return ArchiveEntry(stamp, ts, reason, self._fingerprint(name, value))
            except FileExistsError:
                stamp = _bump(stamp)
        raise FileExistsError(f"no free archive slot for token {name!r}")

    def versions(self, name: str) -> list[ArchiveEntry]:
        directory = self._home.archive_dir(name)
        if not directory.is_dir():
            return []
        entries = []
        for path in directory.glob("*.tkn"):
            m = _ENTRY_RE.fullmatch(path.stem)
            if not m:
                continue  # stray file: ignore rather than disable restore
            stamp, reason = m.groups()
            try:
                ts = datetime.strptime(stamp.split("-")[0], _STAMP_FORMAT).replace(tzinfo=UTC)
                fp = self._fingerprint(name, self._read(path))
            except (ValueError, OSError):  # includes UnicodeDecodeError
                continue
            entries.append(ArchiveEntry(stamp, ts, reason, fp))
        # Same-second collisions order by their numeric suffix.
        entries.sort(key=lambda e: (e.ts, _suffix(e.id)), reverse=True)
        return entries

    def every_value(self, name: str) -> tuple[list[tuple[str, bool]], int]:
        """(value, whether it is archived) of every file that holds one, the active first, and
        how many files could not be read."""
        files = [(self._home.token_file(name), False), (self._home.staging_file(name), False)]
        directory = self._home.archive_dir(name)
        if directory.is_dir():
            files += [(p, True) for p in sorted(directory.glob("*.tkn"))]
        out, damaged = [], 0
        for path, archived in files:
            try:
                value = self._read(path)
            except FileNotFoundError:
                continue
            except Exception:  # noqa: BLE001 -- locked vault, other key, not UTF-8, permissions
                damaged += 1
                continue
            redact.register(value)
            out.append((value, archived))
        return out, damaged

    def read_version(self, name: str, ref: str) -> str:
        entries = self.versions(name)
        # The ref may be a pasted secret: only echo it when it looks like an id or hex prefix.
        shown = repr(ref) if _SAFE_REF_RE.fullmatch(ref) else "(given reference)"
        match = [e for e in entries if e.id == ref]
        if not match and len(ref) >= _MIN_FINGERPRINT_PREFIX:
            match = [e for e in entries if e.fingerprint.startswith(ref)]
        if not match:
            if len(ref) < _MIN_FINGERPRINT_PREFIX:
                raise ValueError(
                    f"version reference {shown} is not an archive id; "
                    f"a fingerprint prefix needs at least {_MIN_FINGERPRINT_PREFIX} characters")
            raise TokenMissing(f"token {name!r} has no archived version {shown}")
        if len({e.fingerprint for e in match}) > 1:
            raise ValueError(f"version reference {shown} is ambiguous for token {name!r}")
        entry = match[0]  # equal fingerprints are the same value; newest wins
        path = self._entry_path(name, entry)
        value = self._read(path)
        redact.register(value)
        return value

    # -- helpers --------------------------------------------------------

    def _archive_dir(self, name: str) -> Path:
        directory = self._home.archive_dir(name)
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        return directory

    def _free_stamp(self, directory: Path) -> tuple[str, datetime]:
        ts = _now()
        base = ts.strftime(_STAMP_FORMAT)
        stamp, n = base, 0
        while any(directory.glob(f"{stamp}_*.tkn")):
            n += 1
            stamp = f"{base}-{n}"
        return stamp, ts.replace(microsecond=0)

    def _move_to_archive(self, name: str, source: Path, reason: ArchiveReason) -> ArchiveEntry:
        directory = self._archive_dir(name)
        stamp, ts = self._free_stamp(directory)
        fp = self._fingerprint(name, self._read(source))
        for _ in range(_MAX_ATTEMPTS):
            try:
                _move_noclobber(source, directory / f"{stamp}_{reason}.tkn")
                return ArchiveEntry(stamp, ts, reason, fp)
            except FileExistsError:
                stamp = _bump(stamp)
        raise FileExistsError(f"no free archive slot for token {name!r}")

    def _entry_path(self, name: str, entry: ArchiveEntry) -> Path:
        return self._home.archive_dir(name) / f"{entry.id}_{entry.reason}.tkn"


def _decode(home: TokHome, path: Path) -> str:
    """The value in `path`, plain or sealed, byte for byte (see _read_exact)."""
    return vaultcrypt.read_file(home, path).decode("utf-8")


def _read_exact(path: Path) -> str:
    """The file's text byte for byte: read_text would turn CRLF into LF, so a key adopted with
    CRLF line ends would look normalized while ssh still reads the CRLF file."""
    return path.read_bytes().decode("utf-8")


def _suffix(entry_id: str) -> int:
    _, _, n = entry_id.partition("-")
    return int(n) if n else 0


def _bump(stamp: str) -> str:
    base, _, _ = stamp.partition("-")
    return f"{base}-{_suffix(stamp) + 1}"


def _move_noclobber(src: Path, dst: Path) -> None:
    """Move src to dst, raising FileExistsError instead of replacing dst."""
    os.link(src, dst)
    os.unlink(src)


def _write_noclobber(dst: Path, data: bytes) -> None:
    """Durably write data to a new file dst; never replaces an existing dst."""
    fd, tmp = tempfile.mkstemp(dir=dst.parent, prefix=".tmp.")
    try:
        with os.fdopen(fd, "wb") as f:
            os.fchmod(f.fileno(), 0o600)
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.link(tmp, dst)
    finally:
        Path(tmp).unlink(missing_ok=True)
