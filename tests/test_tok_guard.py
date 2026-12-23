import json
import os
import shlex
import subprocess
import sys
from pathlib import Path

import pytest
from typer.testing import CliRunner

import tokward
from tokward.cli import app

GUARD = Path(tokward.__file__).parent / "data" / "tok_guard.py"
LOGIN_REASON = "where an agent may sign in is the user's call; give them the exact command"
GET_REASON = "use 'tok run NAME -- cmd' so the value stays out of the transcript"


def run_guard(stdin: str, home: Path, cwd: Path | None = None):
    env = {**os.environ, "TOK_HOME": str(home)}
    return subprocess.run([sys.executable, str(GUARD)], input=stdin, text=True,
                          capture_output=True, env=env, cwd=cwd)


def payload(tool, **tool_input):
    return json.dumps({"tool_name": tool, "tool_input": tool_input})


@pytest.fixture
def th(tmp_path):
    home = tmp_path / "tokhome"
    home.mkdir()
    return home


def allowed_cases(th):
    return [
        payload("Read", file_path=str(th.parent / "other.txt")),
        payload("Bash", command="tok list"),
        payload("Bash", command="tok run svc -- curl x"),
        payload("Bash", command="tok status"),
        payload("Bash", command="git status"),
        payload("Bash", command="tok run svc -- curl https://example.test"),
        payload("Bash", command="tok status $TOK_HOME"),
        payload("Bash", command="tok list 2>&1"),
        payload("Bash", command="tok list &> /dev/null"),
        payload("Bash", command="uv run tok list && git status"),
        payload("Grep", path=str(th.parent), pattern="foo"),
        payload("Bash", command="tok login --url https://login.demo.example.com/auth/login"),
        payload("Bash", command="tok expose add a manual-note where=x"),
    ]


def test_allowed(th):
    for stdin in allowed_cases(th):
        r = run_guard(stdin, th)
        assert (r.returncode, r.stdout) == (0, ""), stdin


def denied_cases(th):
    return [
        payload("Read", file_path=str(th / "svc.tkn")),
        payload("Edit", file_path=str(th / "svc.tkn")),
        payload("Write", file_path=str(th / "sub" / ".." / "svc.tkn")),
        payload("NotebookEdit", file_path=str(th / "n.ipynb")),
        payload("Grep", path=str(th), pattern="x"),
        payload("Grep", pattern=str(th / "*.tkn")),
        payload("Glob", pattern=str(th / "*.tkn")),
        payload("Bash", command=f"cat {th}/svc.tkn"),
        payload("Bash", command="cat ~/.config/tokens/svc.tkn"),
        payload("Bash", command="ls $TOK_HOME"),
        payload("Bash", command="ls ${TOK_HOME}"),
        payload("Bash", command='tok list; cat "$TOK_HOME/svc.tkn"'),
        payload("Bash", command="tok list\ncat $TOK_HOME/svc.tkn"),
        payload("Bash", command="tok run svc -- cat $TOK_HOME/x.tkn"),
        payload("Bash", command="tok run svc -- cat ~/.config/tokens/o.tkn"),
        payload("Bash", command="tok list $(cat ~/.config/tokens/a)"),
        payload("Bash", command="tok list `cat $TOK_HOME/a`"),
        payload("Bash", command="tok list & cat $TOK_HOME/a"),
        payload("Bash", command='tok run svc "--" cat $TOK_HOME/x.tkn'),
        payload("Bash", command="tok run svc '--' cat $TOK_HOME/x.tkn"),
        payload("Bash", command="tok list <(cat $TOK_HOME/a)"),
        payload("Bash", command="tok list >(cat $TOK_HOME/a)"),
        payload("Bash", command="tok list =(cat $TOK_HOME/a)"),
        payload("Bash", command="tok list 'unterminated $TOK_HOME"),
        payload("Bash", command="curl -X POST http://127.0.0.1:5555/__tok_login/fill"),
        payload("Bash", command="tok expose add a web-login url=https://x.example.com"),
    ]


def test_denied(th):
    for stdin in denied_cases(th):
        r = run_guard(stdin, th)
        assert r.returncode == 0, stdin
        out = json.loads(r.stdout)["hookSpecificOutput"]
        assert out["hookEventName"] == "PreToolUse"
        assert out["permissionDecision"] == "deny"
        assert out["permissionDecisionReason"], stdin


@pytest.mark.parametrize("cmd", ["tok get svc", "echo x && tok copy svc", "uv run tok get svc", "echo `tok get svc`",
                                 "(tok get svc)", "tok emit svc --format bearer"])
def test_get_and_copy_denied_with_reason(th, cmd):
    r = run_guard(payload("Bash", command=cmd), th)
    out = json.loads(r.stdout)["hookSpecificOutput"]
    assert out["permissionDecision"] == "deny"
    assert out["permissionDecisionReason"] == GET_REASON


def test_relative_path_resolved_against_cwd(th):
    r = run_guard(payload("Read", file_path="svc.tkn", cwd=str(th)), th)
    assert json.loads(r.stdout)["hookSpecificOutput"]["permissionDecision"] == "deny"
    r = run_guard(payload("Read", file_path="svc.tkn", cwd=str(th.parent)), th)
    assert r.stdout == ""


def _guard_without_tok_home(tmp_path, stdin):
    env = {**os.environ, "HOME": str(tmp_path)}
    env.pop("TOK_HOME", None)
    return subprocess.run([sys.executable, str(GUARD)], input=stdin, text=True,
                          capture_output=True, env=env)


@pytest.mark.parametrize("rel", [".tokward/vault/a.tkn", ".config/tokens/a.tkn",
                                 ".config/tokens.migrated-20261102T000000Z/a.tkn"])
def test_default_and_legacy_homes_guarded_without_tok_home(tmp_path, rel):
    assert "deny" in _guard_without_tok_home(
        tmp_path, payload("Read", file_path=str(tmp_path / rel))).stdout


@pytest.mark.parametrize("cmd", ["cat ~/.tokward/vault/a.tkn", "cat $HOME/.tokward/a",
                                 "cat ~/.config/tokens/a.tkn", "ls ${HOME}/.config/tokens"])
def test_default_and_legacy_homes_guarded_in_bash(tmp_path, cmd):
    assert "deny" in _guard_without_tok_home(tmp_path, payload("Bash", command=cmd)).stdout


def test_default_and_legacy_homes_guarded_even_with_custom_tok_home(th, tmp_path):
    assert "deny" in run_guard(payload("Bash", command="cat ~/.tokward/a.tkn"), th).stdout
    assert "deny" in run_guard(payload("Bash", command="cat ~/.config/tokens/a"), th).stdout


@pytest.mark.parametrize("stdin", ["not json", "", "[1]", '{"tool_name": "Read"}',
                                   '{"tool_name": "Bash", "tool_input": null}'])
def test_garbage_input_allows(th, stdin):
    r = run_guard(stdin, th)
    assert (r.returncode, r.stdout) == (0, "")


def test_garbage_input_reports_on_stderr(th):
    assert run_guard("not json", th).stderr


def test_integrations_claude_prints_snippet():
    r = CliRunner().invoke(app, ["integrations", "claude"])
    assert r.exit_code == 0, r.output
    entry = json.loads(r.stdout)["hooks"]["PreToolUse"][0]
    assert entry["matcher"] == "Read|Edit|Write|NotebookEdit|Grep|Glob|Bash"
    hook = entry["hooks"][0]
    assert hook["type"] == "command"
    argv = shlex.split(hook["command"])
    assert argv[0] == sys.executable and Path(argv[1]).is_file()  # tok's own interpreter
    assert Path(argv[1]).name == "tok_guard.py"


def test_unresolved_tok_home_string_is_matched(tmp_path):
    real = tmp_path / "real"
    real.mkdir()
    link = tmp_path / "link"
    link.symlink_to(real)
    r = run_guard(payload("Bash", command=f"cat {link}/a"), link)
    assert "deny" in r.stdout


def test_top_level_cwd_is_used(th):
    stdin = json.dumps({"tool_name": "Read", "cwd": str(th), "tool_input": {"file_path": "a.tkn"}})
    assert "deny" in run_guard(stdin, th).stdout
    stdin = json.dumps({"tool_name": "Read", "cwd": 5, "tool_input": {"file_path": "a.tkn"}})
    assert run_guard(stdin, th, cwd=th.parent).stdout == ""


def test_integrations_claude_via_python_dash_m():
    r = subprocess.run([sys.executable, "-m", "tokward.cli", "integrations", "claude"],
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    assert "PreToolUse" in json.loads(r.stdout)["hooks"]


DELETE_REASON = "deleting or restoring tokens is the user's call; give them the exact command"


@pytest.mark.parametrize("verb", ["delete", "purge", "resurrect"])
@pytest.mark.parametrize("form", ["tok {} svc", "echo x && tok {} svc --yes", "uv run tok {} svc",
                                  "(tok {} svc)", "echo `tok {}`", "git status; tok {} --force"])
def test_delete_purge_resurrect_denied(th, verb, form):
    r = run_guard(payload("Bash", command=form.format(verb)), th)
    out = json.loads(r.stdout)["hookSpecificOutput"]
    assert out["permissionDecision"] == "deny"
    assert out["permissionDecisionReason"] == DELETE_REASON


@pytest.mark.parametrize("cmd", ["tok list --deleted", "tok list --deleted --json",
                                 "git commit -m 'tok delete docs'", "tok explain delete"])
def test_list_deleted_and_mentions_allowed(th, cmd):
    r = run_guard(payload("Bash", command=cmd), th)
    assert (r.returncode, r.stdout) == (0, "")


@pytest.mark.parametrize("cmd", [" tok delete x", "{ tok delete x; }", "! tok purge",
                                 "env tok delete x", "TOK_ACTOR=me tok delete x",
                                 "sudo tok resurrect x", "sudo -E tok delete x",
                                 "time tok purge --yes", "nohup tok delete x", "exec tok delete x",
                                 "command tok delete x", "if true; then tok delete x; fi",
                                 "uv run --project . tok delete x", "~/.local/bin/tok delete x",
                                 "env FOO=1 tok get svc", "sudo tok copy svc"])
def test_cheap_prefixes_do_not_bypass_the_guard(th, cmd):
    r = run_guard(payload("Bash", command=cmd), th)
    assert json.loads(r.stdout)["hookSpecificOutput"]["permissionDecision"] == "deny", cmd


@pytest.mark.parametrize("cmd", ["tok list --deleted", "echo tok delete x", "tok explain delete",
                                 "git log --grep 'tok purge'", "tok help delete"])
def test_hardened_guard_still_allows_plain_text(th, cmd):
    r = run_guard(payload("Bash", command=cmd), th)
    assert (r.returncode, r.stdout) == (0, ""), cmd


@pytest.mark.parametrize("cmd", ["curl -s http://127.0.0.1:5555/__tok_login/fill -d '{}'",
                                 "tok expose add a web-login url=https://x.example.com username=b",
                                 "uv run tok expose add a web-login url=https://x.example.com"])
def test_login_setup_and_service_denied_with_reason(th, cmd):
    r = run_guard(payload("Bash", command=cmd), th)
    out = json.loads(r.stdout)["hookSpecificOutput"]
    assert out["permissionDecision"] == "deny"
    assert out["permissionDecisionReason"] == LOGIN_REASON
