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


def guard_path() -> Path:
    """Installed location of the Claude Code guard hook shipped in the package."""
    # Not resolved: a Homebrew install is reached through a symlink that carries no version.
    return Path(str(files("tokward") / "data" / GUARD_NAME)).absolute()


def claude_command() -> str:
    # The interpreter tok runs on (uv's own Python), not whatever `python3` is on PATH.
    return f"{shlex.quote(sys.executable)} {shlex.quote(str(guard_path()))}"


def claude_snippet() -> dict:
    """The PreToolUse hook entry for ~/.claude/settings.json."""
    return {"hooks": {"PreToolUse": [{
        "matcher": CLAUDE_MATCHER,
        "hooks": [{"type": "command", "command": claude_command()}],
    }]}}
