"""tok vault init / recovery / recover / decrypt, the setup step `vault` and its checks."""

import json
import tempfile
from pathlib import Path

import pytest
from test_tok_guard import payload, run_guard
from typer.testing import CliRunner

from tokward import cli as cli_module
from tokward import vaultcrypt
from tokward.cli import app
from tokward.vaultcrypt import is_sealed

V = "TESTVALUE_abcdefghij0123"


@pytest.fixture
def cli():
    runner = CliRunner()

    def invoke(*args, input=None):
        return runner.invoke(app, list(args), input=input)

    return invoke


@pytest.fixture
def tty(monkeypatch):
    """Pretend stdin and stdout are a terminal."""
    monkeypatch.setattr(cli_module, "_interactive", lambda: True)
    monkeypatch.setattr(cli_module, "_tty_out", lambda: True)


def value_of(cli, name):
    out = Path(tempfile.mkdtemp()) / "out"
    r = cli("run", f"{name}=T", "--", "sh", "-c", f'printf %s "$T" > {out}')
    assert r.exit_code == 0, r.output
    return out.read_text()


def identity_of(home):
    return vaultcrypt.keystore().get(vaultcrypt.account(home))


def test_vault_init_shows_recovery_once(cli, tok_home, tty):
    cli("add", "svc", "--stdin", input=V + "\n")
    r = cli("vault", "init", input="k\ny\n")
    assert r.exit_code == 0, r.output
    identity = identity_of(tok_home)
    assert r.output.count(identity) == 1
    assert tok_home.recovery_confirmed.is_file()
    assert is_sealed(tok_home.token_file("svc").read_bytes())
    assert value_of(cli, "svc") == V


def test_vault_init_unconfirmed(cli, tok_home, tty):
    r = cli("vault", "init", input="k\nn\n")
    assert r.exit_code == 0, r.output
    assert vaultcrypt.initialised(tok_home)
    assert not tok_home.recovery_confirmed.exists()
    assert "tok vault recovery" in r.output


def test_vault_init_refuses_without_tty(cli, tok_home):
    r = cli("vault", "init")
    assert r.exit_code != 0
    assert "terminal" in r.output
    assert not vaultcrypt.initialised(tok_home)


def test_vault_init_refuses_twice(cli, tok_home, tty):
    cli("vault", "init", input="k\ny\n")
    r = cli("vault", "init", input="k\ny\n")
    assert r.exit_code != 0 and "already" in r.output
    assert "tok vault sync" in r.output  # an interrupted init is finished by a sync


def test_vault_recovery_shows_key(cli, tok_home, tty):
    cli("vault", "init", input="k\nn\n")
    r = cli("vault", "recovery", input="y\n")
    assert r.exit_code == 0, r.output
    assert identity_of(tok_home) in r.output
    assert tok_home.recovery_confirmed.is_file()


def test_vault_recover_roundtrip(cli, tok_home):
    vaultcrypt.init(tok_home)
    cli("add", "svc", "--stdin", input=V + "\n")
    saved = identity_of(tok_home)
    vaultcrypt.keystore().delete(vaultcrypt.account(tok_home))
    vaultcrypt.forget_identity()
    assert cli("run", "svc=T", "--", "true").exit_code != 0
    r = cli("vault", "recover", input=saved + "\n")
    assert r.exit_code == 0, r.output
    assert saved not in r.output
    assert value_of(cli, "svc") == V


def test_vault_recover_rejects_wrong_identity(cli, tok_home):
    vaultcrypt.init(tok_home)
    saved = identity_of(tok_home)
    from pyrage import x25519
    other = str(x25519.Identity.generate())
    r = cli("vault", "recover", input=other + "\n")
    assert r.exit_code != 0
    assert "does not match" in r.output
    assert other not in r.output
    assert identity_of(tok_home) == saved


def test_vault_recover_rejects_garbage(cli, tok_home):
    vaultcrypt.init(tok_home)
    r = cli("vault", "recover", input="not-a-key\n")
    assert r.exit_code != 0
    assert "not-a-key" not in r.output


def test_vault_decrypt_file(cli, tok_home):
    vaultcrypt.init(tok_home)
    path = tok_home.backups_dir / "svc" / "20261113T000000Z_settings.xml"
    path.parent.mkdir(parents=True)
    path.write_bytes(vaultcrypt.seal(tok_home, b"<token>old</token>"))
    r = cli("vault", "decrypt", str(path))
    assert r.exit_code == 0, r.output
    assert r.output == "<token>old</token>"


def test_vault_decrypt_refuses_outside_home(cli, tok_home, tmp_path):
    vaultcrypt.init(tok_home)
    outside = tmp_path / "x.age"
    outside.write_bytes(vaultcrypt.seal(tok_home, b"x"))
    r = cli("vault", "decrypt", str(outside))
    assert r.exit_code != 0 and "tok home" in r.output


@pytest.mark.parametrize("args", [["vault", "init"], ["vault", "recovery"],
                                  ["vault", "recover"], ["vault", "decrypt", "x"]])
def test_vault_commands_refuse_in_agent_session(cli, tok_home, tty, monkeypatch, args):
    vaultcrypt.init(tok_home) if args[1] != "init" else None
    monkeypatch.setenv("CLAUDECODE", "1")
    r = cli(*args, input="y\n")
    assert r.exit_code != 0
    assert "your own terminal" in r.output
    assert "AGE-SECRET-KEY" not in r.output


def test_setup_vault_step_new_home(cli, tok_home):
    cli("add", "svc", "--stdin", input=V + "\n")
    r = cli("setup", "--only", "vault", "--yes")
    assert r.exit_code == 0, r.output
    assert vaultcrypt.initialised(tok_home)
    assert is_sealed(tok_home.token_file("svc").read_bytes())
    assert "AGE-SECRET-KEY" not in r.output  # no terminal: no recovery display
    assert "tok vault recovery" in r.output


def test_setup_vault_step_shows_recovery_on_tty(cli, tok_home, tty):
    r = cli("setup", "--only", "vault", input="y\nk\ny\n")
    assert r.exit_code == 0, r.output
    assert identity_of(tok_home) in r.output
    assert tok_home.recovery_confirmed.is_file()


def test_setup_check_reports_missing_identity(cli, tok_home):
    vaultcrypt.init(tok_home)
    tok_home.recovery_confirmed.parent.mkdir(parents=True, exist_ok=True)
    tok_home.recovery_confirmed.touch()
    vaultcrypt.keystore().delete(vaultcrypt.account(tok_home))
    r = cli("setup", "--check", "--only", "vault")
    assert r.exit_code == 1
    assert "✗" in r.output and "tok vault recover" in r.output


def test_setup_check_reminds_unconfirmed_recovery(cli, tok_home):
    vaultcrypt.init(tok_home)
    r = cli("setup", "--check", "--only", "vault")
    assert r.exit_code == 0, r.output
    assert "✓" in r.output and "tok vault recovery" in r.output


def test_setup_check_reports_pending_sync(cli, tok_home):
    cli("add", "svc", "--stdin", input=V + "\n")
    vaultcrypt.init(tok_home)
    tok_home.recovery_confirmed.parent.mkdir(parents=True, exist_ok=True)
    tok_home.recovery_confirmed.touch()
    r = cli("setup", "--check", "--only", "vault")
    assert r.exit_code == 1
    assert "tok vault sync" in r.output


def test_setup_check_vault_ok(cli, tok_home, tty):
    cli("vault", "init", input="k\ny\n")
    r = cli("setup", "--check", "--only", "vault")
    assert r.exit_code == 0, r.output
    assert "✓" in r.output


def _guard(th, command):
    r = run_guard(payload("Bash", command=command), th)
    return json.loads(r.stdout)["hookSpecificOutput"]["permissionDecision"] if r.stdout else "allow"


@pytest.fixture
def th(tmp_path):
    home = tmp_path / "tokhome"
    home.mkdir()
    return home


@pytest.mark.parametrize("cmd", ["tok vault recovery", "env tok vault decrypt x",
                                 "uv run tok vault recover",
                                 "security find-generic-password -s tokward-vault -w",
                                 "security dump-keychain"])
def test_guard_denies_vault_secrets(th, cmd):
    assert _guard(th, cmd) == "deny"


@pytest.mark.parametrize("cmd", ["security find-generic-password -a ~/.tokward -w",
                                 "security find-generic-password -g -a x",
                                 "security find-internet-password -s example.test -w",
                                 "security export -k login.keychain -o out.p12"])
def test_guard_denies_keychain_secret_reads(th, cmd):
    assert _guard(th, cmd) == "deny"


@pytest.mark.parametrize("cmd", ["tok vault sync", "tok vault sync --dry-run",
                                 "tok explain vault", "security list-keychains",
                                 "security find-generic-password -s some-service"])
def test_guard_allows_vault_sync(th, cmd):
    assert _guard(th, cmd) == "allow"
