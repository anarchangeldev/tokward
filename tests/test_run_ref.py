"""expose plugin run-ref: a consumer that reads the token through `tok run`."""

import json
import os

import pytest
from typer.testing import CliRunner

from tokward import vaultcrypt
from tokward.cli import app
from tokward.context import Ctx
from tokward.manifest import PluginRef
from tokward.plugins import PluginRunner
from tokward.vaultcrypt import is_sealed

V = "TESTVALUE_abcdefghij0123"


@pytest.fixture
def cli():
    runner = CliRunner()

    def invoke(*args, input=None):
        return runner.invoke(app, list(args), input=input)

    return invoke


@pytest.fixture
def svc(cli, tok_home):
    assert cli("add", "svc", "--stdin", input=V + "\n").exit_code == 0
    return tok_home


def exposes(cli, name="svc"):
    return json.loads(cli("status", name, "--json").stdout)["tokens"][0]["expose"]


def add(cli, *args, name="svc"):
    return cli("expose", "add", name, "run-ref", *args)


def test_ok_default_name(cli, svc, tmp_path):
    f = tmp_path / "api.sh"
    f.write_text("tok run svc=X -- cmd\n")
    assert add(cli, f"path={f}").exit_code == 0
    [e] = exposes(cli)
    assert e["state"] == "ok" and e["message"] == str(f) and e["kind"] == "live"


def test_ok_with_pattern_and_note(cli, svc, tmp_path):
    f = tmp_path / "api.sh"
    f.write_text('tok run "$N=SQ_TOKEN" -- cmd\n')
    assert add(cli, f"path={f}", 'pattern==SQ_TOKEN"', "note=via lib").exit_code == 0
    [e] = exposes(cli)
    assert e["state"] == "ok" and e["message"].endswith("(via lib)")


def test_pattern_with_quotes_round_trips(cli, svc, tmp_path):
    pattern = "a\"b'$c\\d"
    f = tmp_path / "s.sh"
    f.write_text(f"x {pattern} y\n")
    assert add(cli, f"path={f}", f"pattern={pattern}").exit_code == 0
    [ref] = Ctx.load().manifest.tokens["svc"].expose
    assert ref.args["pattern"] == pattern
    assert exposes(cli)[0]["state"] == "ok"


def test_missing_file_keeps_the_expose(cli, svc, tmp_path):
    f = tmp_path / "later.sh"
    r = add(cli, f"path={f}")
    assert r.exit_code != 0
    [e] = exposes(cli)
    assert e["state"] == "missing" and "does not exist" in e["message"]


def test_missing_pattern(cli, svc, tmp_path):
    f = tmp_path / "api.sh"
    f.write_text("tok run svc=X\n")
    add(cli, f"path={f}", "pattern=OTHER_VAR")
    [e] = exposes(cli)
    assert e["state"] == "missing" and "no longer contains 'OTHER_VAR'" in e["message"]


def test_missing_name_word(cli, svc, tmp_path):
    f = tmp_path / "api.sh"
    f.write_text("tok run svc-other=X\n")
    add(cli, f"path={f}")
    [e] = exposes(cli)
    assert e["state"] == "missing" and "no longer names svc" in e["message"]


def test_directory_is_missing(cli, svc, tmp_path):
    add(cli, f"path={tmp_path}")
    [e] = exposes(cli)
    assert e["state"] == "missing" and "is a directory" in e["message"]


def test_binary_is_unknown_with_exit_2(cli, svc, tmp_path):
    f = tmp_path / "app.bin"
    f.write_bytes(b"svc\x00\x01")
    add(cli, f"path={f}")
    [e] = exposes(cli)
    assert e["state"] == "unknown" and "binary" in e["message"]
    r = PluginRunner(svc).run("expose", PluginRef("run-ref", {"path": str(f)}), "status",
                              token="svc")
    assert r.exit_code == 2


@pytest.mark.skipif(os.geteuid() == 0, reason="root reads anything")
def test_unreadable_is_unknown(cli, svc, tmp_path):
    f = tmp_path / "secret.sh"
    f.write_text("tok run svc=X\n")
    f.chmod(0)
    try:
        add(cli, f"path={f}")
        [e] = exposes(cli)
        assert e["state"] == "unknown"
    finally:
        f.chmod(0o600)


def test_sealed_token_stays_sealed(cli, tok_home, tmp_path):
    vaultcrypt.init(tok_home)
    assert cli("add", "svc", "--stdin", input=V + "\n").exit_code == 0
    f = tmp_path / "api.sh"
    f.write_text("tok run svc=X\n")
    assert add(cli, f"path={f}").exit_code == 0
    assert is_sealed(tok_home.token_file("svc").read_bytes())


def test_agent_may_add_and_remove(cli, svc, tmp_path, monkeypatch):
    monkeypatch.setenv("CLAUDECODE", "1")
    f = tmp_path / "api.sh"
    f.write_text("tok run svc=X\n")
    assert add(cli, f"path={f}").exit_code == 0
    assert cli("expose", "remove", "svc", "1").exit_code == 0


def test_not_on_rotation_checklist(cli, svc, tmp_path):
    f = tmp_path / "api.sh"
    f.write_text("tok run svc=X\n")
    add(cli, f"path={f}")
    r = cli("set", "svc", "--stdin", "--yes", input="NEWVALUE_klmnopqrst4567\n")
    assert r.exit_code == 0, r.output
    assert "update by hand" not in r.output


def test_delete_says_run_ref_will_fail(cli, svc, tmp_path):
    f = tmp_path / "api.sh"
    f.write_text("tok run svc=X\n")
    add(cli, f"path={f}")
    r = cli("delete", "svc", "--yes")
    assert r.exit_code == 0, r.output
    warnings = [line for line in r.stderr.splitlines() if line.startswith("warning:")]
    assert any(str(f) in w and "asks tok for svc; that will fail now" in w for w in warnings)
    assert not any("still holds the value" in w for w in warnings)


def test_emit_consumer_is_ok(cli, svc, tmp_path):
    f = tmp_path / "claude.json"
    f.write_text('{"headersHelper": "tok emit svc --format bearer --header Authorization"}\n')
    assert add(cli, f"path={f}").exit_code == 0
    assert exposes(cli)[0]["state"] == "ok"


def test_run_ref_on_ssh_key_no_copy_warning(cli, tok_home, tmp_path, make_ssh_key):
    from tokward.cli import SSH_COPY_WARNING
    assert cli("add", "k", "--kind", "ssh-key", "--from-file",
               str(make_ssh_key())).exit_code == 0
    f = tmp_path / "deploy.sh"
    f.write_text("tok run k=KEY -- ssh host\n")
    r = add(cli, f"path={f}", name="k")
    assert r.exit_code == 0, r.output
    assert SSH_COPY_WARNING not in r.stderr
    [e] = exposes(cli, "k")
    assert e["note"] is None


@pytest.mark.skipif(os.geteuid() == 0, reason="root reads anything")
def test_file_in_unreadable_directory_is_unknown_not_missing(cli, svc, tmp_path):
    d = tmp_path / "locked"
    d.mkdir()
    f = d / "api.sh"
    f.write_text("tok run svc=X\n")
    d.chmod(0)
    try:
        add(cli, f"path={f}")
        [e] = exposes(cli)
        assert e["state"] == "unknown" and "does not exist" not in e["message"]
    finally:
        d.chmod(0o700)
