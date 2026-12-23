"""Snippets that hook tok into other tools.

`tok integrations` prints them; `tok setup` merges them, with consent.
"""

from __future__ import annotations

import shlex
import sys
from importlib.resources import files
from pathlib import Path

GUARD_NAME = "tok_guard.py"
CLAUDE_MATCHER = "Read|Edit|Write|NotebookEdit|Grep|Glob|Bash"


def stable_path(path: Path) -> Path:
    """PATH as it stays valid after an upgrade. Homebrew deletes Cellar/FORMULA/VERSION when it
    upgrades and keeps opt/FORMULA pointing at the current one. Its Python resolves the opt
    link at start, so the path has to be put back here."""
    parts = path.parts
    if "Cellar" in parts and len(parts) > (i := parts.index("Cellar")) + 3:
        linked = Path(*parts[:i], "opt", parts[i + 1], *parts[i + 3:])
        if linked.exists() and linked.samefile(path):
            return linked
    return path


def python_path() -> str:
    """The Python tok runs on (uv's own or Homebrew's), for files that outlive an upgrade."""
    return str(stable_path(Path(sys.executable)))


def guard_path() -> Path:
    """Installed location of the Claude Code guard hook shipped in the package."""
    return stable_path(Path(str(files("tokward") / "data" / GUARD_NAME)).absolute())


def claude_command() -> str:
    # The interpreter tok runs on (uv's own Python), not whatever `python3` is on PATH.
    return f"{shlex.quote(python_path())} {shlex.quote(str(guard_path()))}"


def claude_snippet() -> dict:
    """The PreToolUse hook entry for ~/.claude/settings.json."""
    return {"hooks": {"PreToolUse": [{
        "matcher": CLAUDE_MATCHER,
        "hooks": [{"type": "command", "command": claude_command()}],
    }]}}
