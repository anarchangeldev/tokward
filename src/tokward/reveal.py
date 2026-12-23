"""Lean entry point for the live exposes of a sealed vault: `python -m tokward.reveal`.

Run by generated/bin/tok-reveal (TOK_HOME baked in) from the git helper and env.zsh, so it
imports only paths and vaultcrypt: no CLI, no manifest. It reveals only what an expose
already hands out: the token of a host in generated/git-hosts, the variables listed in
generated/env-vars. There is no general "print NAME" mode.

  git-credential HOST   username=…/password=… for HOST from git-hosts (silent if unknown)
  env-zsh               one `export VAR='value'` line per env-vars entry

Errors go to stderr with exit 1; a value never does.
"""

from __future__ import annotations

import sys

from tokward import vaultcrypt
from tokward.paths import TokHome


def _value(home: TokHome, name: str) -> str:
    return vaultcrypt.read_file(home, home.token_file(name)).decode("utf-8")


def _rows(path) -> list[list[str]]:
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return []
    return [line.split("\t") for line in text.splitlines() if line]


def git_credential(home: TokHome, host: str) -> str:
    for row in _rows(home.git_hosts):
        if len(row) == 3 and row[0] == host and row[2].startswith("@"):
            value = _value(home, row[2][1:])
            return f"username={row[1]}\npassword={value}\n"
    return ""


def _quote(s: str) -> str:
    return "'" + s.replace("'", "'\\''") + "'"


def env_zsh(home: TokHome) -> str:
    lines = []
    for row in _rows(home.env_vars):
        if len(row) == 2:
            try:
                lines.append(f"export {row[0]}={_quote(_value(home, row[1]))}\n")
            except FileNotFoundError:
                continue  # like `cat` of a missing file before: the variable stays unset
    return "".join(lines)


def main(argv: list[str]) -> int:
    home = TokHome.from_env()
    try:
        if len(argv) == 2 and argv[0] == "git-credential":
            out = git_credential(home, argv[1])
        elif argv == ["env-zsh"]:
            out = env_zsh(home)
        else:
            print("usage: tok-reveal git-credential HOST | env-zsh", file=sys.stderr)
            return 2
    except (vaultcrypt.VaultLocked, vaultcrypt.NoVault, OSError, UnicodeError) as e:
        print(f"tok-reveal: {type(e).__name__}: {e}" if isinstance(
            e, (vaultcrypt.VaultLocked, vaultcrypt.NoVault)) else "tok-reveal: cannot read a "
              "value file", file=sys.stderr)
        return 1
    sys.stdout.write(out)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
