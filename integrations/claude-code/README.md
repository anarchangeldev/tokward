# Claude Code integration

`tok_guard.py` is a Claude Code `PreToolUse` hook. It is a safety net against
mistakes, not a security boundary: it stops an agent from reading the tokens
directory by accident, so values never land in a transcript.

It denies:

- `Read`, `Edit`, `Write`, `NotebookEdit` on a file under a guarded directory (see below)
- `Grep`, `Glob` with a `path` or `pattern` under a guarded directory
- `Bash` commands that mention a guarded directory (`~/.tokward`, `~/.config/tokens`, their
  `$HOME/…` forms, the resolved `TOK_HOME`), `$TOK_HOME` or `${TOK_HOME}`, except in a segment that starts with `tok` (or `uv run tok`) and contains
  no `--` argument, `(` or backtick (so it cannot run another command)
- `Bash` with `tok get` or `tok copy`; use `tok run NAME -- cmd` instead
- `Bash` with `tok delete`, `tok purge` or `tok resurrect`: deleting or restoring tokens is
  the user's call, so the agent gives them the exact command (`tok list --deleted` is allowed)

Guarded directories: `TOK_HOME` from the environment (default `~/.tokward`), plus always
`~/.tokward` and the legacy `~/.config/tokens`, so an install that has not been migrated yet
stays protected. Unreadable
hook input is allowed (the error goes to stderr), so the hook never breaks Claude.
It needs only `python3`; it does not import tokward.

Known bypasses, out of scope: `"$HOME"/...` quoting, `cd` plus a relative path, and globbing.

## Install

`tok setup` offers to add the hook (`[y/N]`, with a backup of the settings file
first); `tok setup --only claude` runs just that step. Otherwise `tok` never edits
`~/.claude/settings.json`. To do it by hand, print the snippet:

    tok integrations claude

and merge it into the `hooks` section of `~/.claude/settings.json`. The snippet
holds the absolute path of the installed `tok_guard.py`; after upgrading or
reinstalling tokward, run `tok setup --check`, since the path may change.

How agents should use tokens (`tok run`), and what the hook does not protect
against: [the main README](../../README.md#claude-code-the-hook-tok-run-and-why-not-tok-get)
and its [Security model](../../README.md#security-model).
