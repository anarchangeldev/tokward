"""Helpers for writing throwaway shell plugins in tests."""

from __future__ import annotations

from pathlib import Path

from tokward.paths import TokHome


def make_plugin(home: TokHome, kind: str, name: str, body: str) -> Path:
    """Write an executable `#!/bin/sh` plugin to plugins/<kind>/<name>."""
    path = home.plugins_dir / kind / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"#!/bin/sh\n{body}\n")
    path.chmod(0o755)
    return path
