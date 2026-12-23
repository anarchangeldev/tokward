"""Helpers for built-in plugins: read the TOK_* contract, answer with JSON."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import NoReturn

from tokward.paths import TokHome


def home() -> TokHome:
    """TOK_HOME as handed over by the plugin runner (always set for a plugin)."""
    return TokHome(Path(os.environ["TOK_HOME"]))


def arg(key: str, default: str | None = None) -> str | None:
    return os.environ.get("TOK_ARG_" + key.upper().replace("-", "_"), default)


def recorded() -> dict:
    try:
        data = json.loads(os.environ.get("TOK_RECORDED") or "{}")
    except json.JSONDecodeError:
        return {}
    return data if isinstance(data, dict) else {}


def read_value() -> str:
    return sys.stdin.read()


def reply(data: dict, code: int = 0) -> NoReturn:
    sys.stdout.write(json.dumps(data))
    sys.stdout.flush()
    sys.exit(code)
