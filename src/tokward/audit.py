"""Append-only, hash-chained audit log (JSONL). Never contains token values."""

from __future__ import annotations

import hashlib
import json
import os
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from tokward import redact
from tokward.system import get_system

GENESIS = "genesis"
_REQUIRED = ("ts", "actor", "action", "token", "fingerprint", "result", "details", "prev", "hash")


def current_actor() -> str:
    """Declared actor: TOK_ACTOR, else USER, else 'unknown' (a declaration, not proof)."""
    return os.environ.get("TOK_ACTOR") or os.environ.get("USER") or "unknown"


@dataclass
class VerifyResult:
    ok: bool
    count: int
    first_bad: int | None  # 1-based line number
    reason: str | None  # "hash mismatch" | "broken chain" | "invalid json"


def _hash(rec: dict[str, Any]) -> str:
    body = {k: v for k, v in rec.items() if k != "hash"}
    canon = json.dumps(body, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canon.encode()).hexdigest()


def _scrub(obj: Any) -> Any:
    """Redact every string (keys and values) in nested dicts/lists."""
    if isinstance(obj, str):
        return redact.redact(obj)
    if isinstance(obj, dict):
        return {str(_scrub(k)): _scrub(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_scrub(v) for v in obj]
    return obj


def _parse(line: str | bytes) -> dict[str, Any] | None:
    try:
        if isinstance(line, bytes):
            line = line.decode("utf-8")
        rec = json.loads(line)
    except ValueError:  # includes UnicodeDecodeError
        return None
    if not isinstance(rec, dict) or any(k not in rec for k in _REQUIRED):
        return None
    return rec


def _last_line(path: Path) -> bytes | None:
    """Last non-empty line of the file, reading only the tail."""
    try:
        f = open(path, "rb")
    except FileNotFoundError:
        return None
    with f:
        size = f.seek(0, os.SEEK_END)
        buf = b""
        pos = size
        while pos > 0:
            step = min(65536, pos)
            pos -= step
            f.seek(pos)
            buf = f.read(step) + buf
            stripped = buf.rstrip(b"\n")
            if b"\n" in stripped or pos == 0:
                break
    stripped = buf.rstrip(b"\n")
    if not stripped:
        return None
    return stripped.rsplit(b"\n", 1)[-1]


class AuditLog:
    def __init__(self, path: Path):
        self.path = path
        self._lock_path = path.with_name(path.name + ".lock")

    def append(self, action: str, *, token: str | None = None, fingerprint: str | None = None,
               result: str = "ok", details: dict | None = None,
               actor: str | None = None) -> dict:
        self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        with get_system().file_lock(self._lock_path):
            last = _last_line(self.path)
            if last is None:
                prev = GENESIS
            else:
                prev_rec = _parse(last)
                # A corrupt tail must not block logging; verify() reports the corruption.
                prev = prev_rec["hash"] if prev_rec else "corrupt"
            rec: dict[str, Any] = {
                "ts": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ"),
                "actor": actor if actor is not None else current_actor(),
                "action": action,
                "token": token,
                "fingerprint": fingerprint,
                "result": result,
                "details": _scrub(details or {}),
                "prev": prev,
            }
            rec["hash"] = _hash(rec)
            line = json.dumps(rec, sort_keys=True, separators=(",", ":")) + "\n"
            fd = os.open(self.path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
            try:
                data = line.encode()
                if os.fstat(fd).st_size > 0 and not self._ends_with_newline():
                    # A crash left a partial line: keep it as its own (invalid) line.
                    data = b"\n" + data
                while data:
                    data = data[os.write(fd, data):]
                os.fsync(fd)
            finally:
                os.close(fd)
        return rec

    def _ends_with_newline(self) -> bool:
        with open(self.path, "rb") as f:
            f.seek(-1, os.SEEK_END)
            return f.read(1) == b"\n"

    def read(self, token: str | None = None) -> list[dict]:
        """Valid records in order, optionally for one token; invalid lines are skipped."""
        try:
            raw = self.path.read_bytes()
        except FileNotFoundError:
            return []
        out = []
        for line in raw.split(b"\n"):
            rec = _parse(line) if line else None
            if rec is not None and (token is None or rec["token"] == token):
                out.append(rec)
        return out

    def verify(self) -> VerifyResult:
        try:
            raw = self.path.read_bytes()
        except FileNotFoundError:
            return VerifyResult(True, 0, None, None)
        lines = raw.split(b"\n")
        if lines and lines[-1] == b"":
            lines.pop()  # the single trailing newline
        prev = GENESIS
        for n, line in enumerate(lines, start=1):
            rec = _parse(line) if line else None
            if rec is None:
                return VerifyResult(False, n - 1, n, "invalid json")
            if _hash(rec) != rec["hash"]:
                return VerifyResult(False, n - 1, n, "hash mismatch")
            if rec["prev"] != prev:
                return VerifyResult(False, n - 1, n, "broken chain")
            prev = rec["hash"]
        return VerifyResult(True, len(lines), None, None)
