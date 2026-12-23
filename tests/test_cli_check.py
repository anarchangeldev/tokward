import json

import pytest
from fakeplugins import make_plugin
from typer.testing import CliRunner

from tokward.cli import app

V = "TESTVALUE_abcdefghij0123"


@pytest.fixture
def cli():
    runner = CliRunner()
    return lambda *a, input=None: runner.invoke(app, list(a), input=input)


def setup(cli, home, name, body):
    assert cli("add", name, "--stdin", input=V + "\n").exit_code == 0
    make_plugin(home, "check", f"chk-{name}", body)
    with home.manifest.open("a") as f:
        f.write(f'check = {{ plugin = "chk-{name}" }}\n')


def test_cli_check_stores_state_and_exit_codes(cli, tok_home):
    setup(cli, tok_home, "good", 'cat >/dev/null; echo \'{"valid": true, "expires": "2031-01-02"}\'')
    r = cli("check", "good")
    assert r.exit_code == 0, r.output
    st = json.loads(tok_home.state_file("good").read_text())
    assert st["last_check"]["valid"] is True and st["last_check"]["exit"] == 0
    assert st["versions"][-1]["expires"] == "2031-01-02"
    assert st["versions"][-1]["expires_source"] == "check"
    assert st["unverifiable_since"] is None
    log = tok_home.audit_log.read_text()
    assert '"action":"check"' in log and V not in log


def test_cli_check_invalid_and_unverifiable(cli, tok_home):
    setup(cli, tok_home, "bad", 'cat >/dev/null; echo \'{"valid": false, "message": "nope"}\'; exit 1')
    assert cli("check", "bad").exit_code == 1
    assert cli("list", "--failing").stdout.splitlines()[1].split()[0] == "bad"

    make_plugin(tok_home, "check", "chk-bad", 'cat >/dev/null; echo \'{"message": "vpn down"}\'; exit 2')
    assert cli("check", "bad").exit_code == 2
    st = json.loads(tok_home.state_file("bad").read_text())
    assert st["unverifiable_since"] and st["last_check"]["exit"] == 2
    first = st["unverifiable_since"]
    cli("check", "bad")
    assert json.loads(tok_home.state_file("bad").read_text())["unverifiable_since"] == first

    make_plugin(tok_home, "check", "chk-bad", 'cat >/dev/null; echo \'{"valid": false}\'; exit 1')
    assert cli("check", "bad").exit_code == 1
    assert json.loads(tok_home.state_file("bad").read_text())["unverifiable_since"] is None


def test_cli_check_all_aggregates_and_failing_only_invalid(cli, tok_home):
    for n, v in (("a", V), ("b", V + "x"), ("c", V + "y")):
        assert cli("add", n, "--stdin", input=v).exit_code == 0
    make_plugin(tok_home, "check", "ok", 'cat >/dev/null; echo \'{"valid": true}\'')
    make_plugin(tok_home, "check", "inv", 'cat >/dev/null; echo \'{"valid": false}\'; exit 1')
    make_plugin(tok_home, "check", "unv", 'cat >/dev/null; echo \'{}\'; exit 2')
    text = tok_home.manifest.read_text()
    for n, p in (("a", "ok"), ("b", "unv"), ("c", "inv")):
        text = text.replace(f"[tokens.{n}]\n", f'[tokens.{n}]\ncheck = {{ plugin = "{p}" }}\n')
    tok_home.manifest.write_text(text)
    r = cli("check", "--json")
    assert r.exit_code == 1  # invalid wins over unverifiable
    data = json.loads(r.stdout)
    assert {d["name"]: d["result"] for d in data} == {"a": "valid", "b": "unverifiable", "c": "invalid"}
    rows = cli("list", "--failing").stdout.splitlines()[1:]
    assert [x.split()[0] for x in rows] == ["c"]


def test_cli_check_only_unverifiable_exits_2(cli, tok_home):
    setup(cli, tok_home, "u", 'cat >/dev/null; echo \'{}\'; exit 2')
    assert cli("check").exit_code == 2


def test_cli_check_without_check_plugin(cli, tok_home):
    assert cli("add", "plain", "--stdin", input=V).exit_code == 0
    r = cli("check", "plain")
    assert r.exit_code == 0 and "no check" in r.output
