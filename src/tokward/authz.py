"""Single entry point for every read or write of a token value.

Callers must use `authz.authorize(...)` through the module so tests and future
clearance passes can patch it. It is pure: it writes no audit; commands do.
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from enum import StrEnum

USER_CALL = "deleting or restoring tokens is the user's call; give them the exact command"
VAULT_CALL = ("the vault key is the user's business: run this in your own terminal, not in an "
              "agent session")


BACKUP_CALL = ("where backups go is the user's call; give them the exact command")
UNSEAL_CALL = ("turning a sealed token plain is the user's call; give them the exact command")
LOGIN_SETUP_CALL = ("where an agent may sign in is the user's call; give them the exact "
                    "command")


class Action(StrEnum):
    GET = "get"
    COPY = "copy"
    RUN = "run"
    LOGIN = "login"  # tok login: the value goes to a page, never to the output
    ROTATE = "rotate"
    SET = "set"
    RESTORE = "restore"
    PLUGIN = "plugin"


class Denied(Exception):
    pass


def agent_session(markers: Mapping[str, str],
                  environ: Mapping[str, str] | None = None) -> str | None:
    """The agent (`[agents] env_markers` VAR = actor) whose marker variable is set and not
    empty, else None: the test env.zsh makes before exporting anything."""
    env = os.environ if environ is None else environ
    return next((actor for var, actor in markers.items() if env.get(var)), None)


def authorize(actor: str, token: str, action: Action) -> None:
    """v1 allows everything; raise Denied to refuse."""
    return None
