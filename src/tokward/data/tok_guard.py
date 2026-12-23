#!/usr/bin/env python3
"""Claude Code PreToolUse hook: keep agents away from the tokward home directory.

A safety net against mistakes, not a security boundary. Stdlib only; reads the
hook JSON on stdin and prints a deny decision on stdout, or nothing to allow.
"""
import json
import os
import re
import shlex
import sys
from pathlib import Path

GET_REASON = "use 'tok run NAME -- cmd' so the value stays out of the transcript"
FILE_TOOLS = ("Read", "Edit", "Write", "NotebookEdit")
SEARCH_TOOLS = ("Grep", "Glob")
DELETE_REASON = "deleting or restoring tokens is the user's call; give them the exact command"
# Where a command starts: the line start or a separator, `{`, `!`, then/do/else, after
# optional prefixes (env, sudo, time, nohup, exec, command, VAR=value), `uv run [opts]` and a
# path to tok. `bash -c "..."` and the like stay out of reach: tok itself refuses delete,
# purge and resurrect in an agent session.
CMD_START = (r"(?:^|[;&|(`{!\n]|\b(?:then|do|else)\b)\s*"
             r"(?:(?:env|sudo|time|nohup|exec|command)(?:\s+-\S+)*\s+"
             r"|[A-Za-z_][A-Za-z0-9_]*=\S*\s+)*"
             r"(?:uv\s+run\s+(?:-\S+\s+(?:[^-\s]\S*\s+)?)*)?(?:\S*/)?")
GET_COPY = re.compile(CMD_START + r"tok\s+(get|copy|emit)\b")
DELETE = re.compile(CMD_START + r"tok\s+(delete|purge|resurrect)\b")
VAULT_REASON = "the vault key is the user's business; give them the exact command"
VAULT = re.compile(CMD_START + r"tok\s+vault\s+(recovery|recover|decrypt|init)\b")
# Reading tok's Keychain item (or dumping the keychain) gives the key that opens the vault.
KEYCHAIN = re.compile(r"\bsecurity\b[^\n;|&]*(?:tokward-vault|dump-keychain|\bexport\b"
                      r"|find-(?:generic|internet)-password\b[^\n;|&]*\s-[wg]\b)")
# tok login's one-shot service hands the password to the page; calling it from a shell would
# put it in the transcript. Adding a web-login expose decides where an agent may sign in.
LOGIN_REASON = "where an agent may sign in is the user's call; give them the exact command"
LOGIN_SVC = re.compile(r"/__tok_login/")
LOGIN_SETUP = re.compile(CMD_START + r"tok\s+expose\s+add\s+\S+\s+web-login\b")
SEGMENT_SPLIT = re.compile(r"&&|\|\||;|(?<![<>])&(?!>)|\||\n")
TOK_SEGMENT = re.compile(r"^\s*(uv\s+run\s+)?tok(\s|$)")


DEFAULT_HOME = "~/.tokward"
# Old default location; guarded too, so a not-yet-migrated install stays protected.
LEGACY_HOMES = ("~/.config/tokens",)


def tok_homes() -> list[Path]:
    """Every directory that may hold token values: TOK_HOME (if set), the default, the legacy one."""
    raws = [os.environ.get("TOK_HOME") or DEFAULT_HOME, DEFAULT_HOME, *LEGACY_HOMES]
    homes: list[Path] = []
    for raw in raws:
        for p in (Path(raw).expanduser(), Path(raw).expanduser().resolve()):
            if p not in homes:
                homes.append(p)
    return homes


def inside(raw: str, homes: list[Path], cwd: Path) -> bool:
    if not raw:
        return False
    p = Path(raw).expanduser()
    if not p.is_absolute():
        p = cwd / p
    p = p.resolve()
    # `tok setup` retires an old layout to <home>.migrated-<ts>; it still holds values.
    return any(q == h or (q.parent == h.parent and q.name.startswith(h.name + ".migrated-"))
               for h in homes for q in (p, *p.parents))


def bash_mentions_home(segment: str, homes: list[Path]) -> bool:
    needles = [str(h) for h in homes] + ["$TOK_HOME", "${TOK_HOME}"]
    for raw in (DEFAULT_HOME, *LEGACY_HOMES):
        rel = raw[2:]  # strip "~/"
        needles += [raw, f"$HOME/{rel}", f"${{HOME}}/{rel}"]
    return any(n in segment for n in needles)


def tok_exempt(segment: str) -> bool:
    """A tok segment may mention TOK_HOME unless it can run another command."""
    if "(" in segment or "`" in segment:
        return False
    try:
        return "--" not in shlex.split(segment, posix=True)
    except ValueError:
        return False


def decide(data: dict) -> str | None:
    """Return a deny reason, or None to allow."""
    tool = data.get("tool_name")
    ti = data.get("tool_input") or {}
    if not isinstance(ti, dict):
        return None
    homes = tok_homes()
    cwd = Path(next((c for c in (data.get("cwd"), ti.get("cwd")) if isinstance(c, str) and c),
                    os.getcwd()))
    if tool in FILE_TOOLS:
        if inside(str(ti.get("file_path") or ""), homes, cwd):
            return "the tokens directory is off limits; use 'tok' commands instead"
    elif tool in SEARCH_TOOLS:
        for key in ("path", "pattern"):
            if inside(str(ti.get(key) or ""), homes, cwd):
                return "the tokens directory is off limits; use 'tok' commands instead"
    elif tool == "Bash":
        command = str(ti.get("command") or "")
        if GET_COPY.search(command):
            return GET_REASON
        if DELETE.search(command):
            return DELETE_REASON
        if VAULT.search(command) or KEYCHAIN.search(command):
            return VAULT_REASON
        if LOGIN_SVC.search(command) or LOGIN_SETUP.search(command):
            return LOGIN_REASON
        for segment in SEGMENT_SPLIT.split(command):
            if TOK_SEGMENT.match(segment) and tok_exempt(segment):
                continue
            if bash_mentions_home(segment, homes):
                return "the tokens directory is off limits; use 'tok' commands instead"
    return None


def main() -> int:
    try:
        data = json.loads(sys.stdin.read())
        if not isinstance(data, dict):
            raise ValueError("hook input is not a JSON object")
        reason = decide(data)
    except Exception as e:  # never break Claude because of the hook
        print(f"tok_guard: {e}", file=sys.stderr)
        return 0
    if reason:
        print(json.dumps({"hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "deny",
            "permissionDecisionReason": reason}}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
