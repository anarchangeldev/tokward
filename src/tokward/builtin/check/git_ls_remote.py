"""check plugin `git-ls-remote`: `git ls-remote --heads <url>` with the token as the password.

The token reaches git only through the child's environment (TOK_GIT_PASS) and a throwaway
askpass script; never through argv. Exit 1 only on a clear authentication failure, 2 for
everything else (network, VPN, missing git). Messages are fixed strings: git's stderr can
echo credentials and is never forwarded.

Caveat: a public repository never asks for credentials, so a bad token can still validate as
valid there.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import tempfile

from tokward.builtin import _contract

_ASKPASS = """#!/bin/sh
case "$1" in Username*) printf '%s' "$TOK_GIT_USER";; *) printf '%s' "$TOK_GIT_PASS";; esac
"""
_AUTH_FAILED = re.compile(r"Authentication failed|Invalid username or password|The requested URL returned error: 40[13]")
_STRIP_ENV = re.compile(
    r"^(GIT_DIR|GIT_WORK_TREE|GIT_CONFIG|GIT_CONFIG_COUNT|GIT_CONFIG_PARAMETERS"
    r"|GIT_CONFIG_(KEY|VALUE)_\d+)$")
_GIT_TIMEOUT = 25  # below the runner's default hard limit, so cleanup in `finally` still runs


def main() -> None:
    if len(sys.argv) < 2 or sys.argv[1] != "check":
        _contract.reply({"message": "unsupported op"}, 2)
    url = _contract.arg("url")
    if not url:
        _contract.reply({"message": "missing argument: url"}, 2)
    username = _contract.arg("username", "x-token-auth")
    token = _contract.read_value().rstrip("\n")
    tmp = tempfile.mkdtemp(prefix="tok-askpass-")
    try:
        os.chmod(tmp, 0o700)
        script = os.path.join(tmp, "askpass")
        fd = os.open(script, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o700)
        with os.fdopen(fd, "w") as f:
            f.write(_ASKPASS)
        env = {
            **{k: v for k, v in os.environ.items() if not _STRIP_ENV.match(k)},
            "LC_ALL": "C",
            "LANG": "C",
            "GIT_CONFIG_GLOBAL": "/dev/null",
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_TERMINAL_PROMPT": "0",
            "GIT_ASKPASS": script,
            "SSH_ASKPASS": script,
            "GIT_SSH_COMMAND": "ssh -o BatchMode=yes",
            "TOK_GIT_USER": username,
            "TOK_GIT_PASS": token,
        }
        try:
            proc = subprocess.run(
                ["git", "ls-remote", "--heads", url], env=env, cwd=tmp, stdin=subprocess.DEVNULL,
                capture_output=True, text=True, errors="replace", timeout=_GIT_TIMEOUT,
            )
        except (OSError, subprocess.TimeoutExpired):
            _contract.reply({"message": "git could not be run or timed out"}, 2)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    if proc.returncode == 0:
        _contract.reply({"valid": True, "message": "git ls-remote succeeded"})
    if _AUTH_FAILED.search(proc.stderr):
        _contract.reply({"valid": False, "message": "git authentication failed"}, 1)
    _contract.reply({"message": f"git ls-remote failed (exit {proc.returncode})"}, 2)


if __name__ == "__main__":
    main()
