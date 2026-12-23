"""notify plugin `command`: run a command with the notice JSON on its stdin.

Arg `command` is split with shlex (no shell). A non-zero exit means failure; the command's
output is never echoed.
"""

from __future__ import annotations

import shlex
import subprocess
import sys

from tokward.builtin import _contract


def main() -> None:
    if len(sys.argv) < 2 or sys.argv[1] != "send":
        _contract.reply({"message": "unsupported op"}, 2)
    command = _contract.arg("command")
    if not command:
        _contract.reply({"message": "missing argument: command"}, 2)
    try:
        argv = shlex.split(command)
        if not argv:
            raise ValueError("empty")
        proc = subprocess.run(argv, input=sys.stdin.read().encode(), capture_output=True,
                              timeout=60)
    except (ValueError, OSError, subprocess.TimeoutExpired):
        _contract.reply({"message": "cannot run command"}, 2)
    if proc.returncode != 0:
        _contract.reply({"message": f"command exited with {proc.returncode}"}, 2)
    _contract.reply({})


if __name__ == "__main__":
    main()
