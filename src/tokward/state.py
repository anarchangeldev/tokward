"""Per-token operational state (versions, checks, warnings) kept outside the manifest."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path
from typing import Any

from tokward.atomic import atomic_write
from tokward.paths import TokHome


@dataclass
class TokenState:
    # {"fingerprint", "created", "source", "expires", "expires_source"}, oldest first; an
    # SSH key's also "ssh_key": {"type", "fingerprint"} (its public fingerprint, for show)
    versions: list[dict] = field(default_factory=list)
    # {"ts", "exit", "valid", "message", "expires"}
    last_check: dict | None = None
    unverifiable_since: str | None = None
    warned: dict[str, list[int | str]] = field(default_factory=dict)  # fingerprint -> thresholds
    expose: dict[str, dict] = field(default_factory=dict)  # expose_id -> {"recorded": ...}
    confirmed: dict[str, dict] = field(default_factory=dict)
    # Unknown keys from a newer tok, preserved verbatim across load -> save.
    extra: dict[str, Any] = field(default_factory=dict)

    def current_version(self) -> dict | None:
        return self.versions[-1] if self.versions else None


def _dump(data: Any) -> bytes:
    return (json.dumps(data, sort_keys=True, indent=2) + "\n").encode()


class StateCorrupt(Exception):
    """A state file is unreadable; the message names the path, never the contents."""


def _read_object(path: Path) -> dict | None:
    try:
        raw = json.loads(path.read_bytes().decode("utf-8"))
    except FileNotFoundError:
        return None
    except ValueError:  # JSONDecodeError and UnicodeDecodeError
        raise StateCorrupt(f"state file is not valid JSON: {path}") from None
    if not isinstance(raw, dict):
        raise StateCorrupt(f"state file is not a JSON object: {path}")
    return raw


class StateStore:
    def __init__(self, home: TokHome):
        self.home = home

    def load(self, name: str) -> TokenState:
        """Missing file -> empty state. Unknown keys are kept in `extra` and written back."""
        raw = _read_object(self.home.state_file(name))
        if raw is None:
            return TokenState()
        known = {f.name for f in fields(TokenState)} - {"extra"}
        st = TokenState(**{k: v for k, v in raw.items() if k in known})
        st.extra = {k: v for k, v in raw.items() if k not in known}
        return st

    def save(self, name: str, st: TokenState) -> None:
        path = self.home.state_file(name)
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        data = asdict(st)
        data = {**data.pop("extra"), **data}  # known fields win over preserved extras
        atomic_write(path, _dump(data), 0o600)

    def load_global(self) -> dict:
        return _read_object(self.home.global_state_file) or {}

    def save_global(self, d: dict) -> None:
        path = self.home.global_state_file
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        atomic_write(path, _dump(d), 0o600)
