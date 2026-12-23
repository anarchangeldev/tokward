"""Recovery through a passphrase: vault/.recovery holds the vault key sealed with it."""

import tempfile
from pathlib import Path

import pytest
from typer.testing import CliRunner

from tokward import cli as cli_module
from tokward import vaultcrypt
from tokward.cli import app

V = "TESTVALUE_abcdefghij0123"
PASS = "correct horse battery staple"


@pytest.fixture
def cli():
    runner = CliRunner()

    def invoke(*args, input=None):
        return runner.invoke(app, list(args), input=input)

    return invoke


@pytest.fixture
def tty(monkeypatch):
    monkeypatch.setattr(cli_module, "_interactive", lambda: True)
    monkeypatch.setattr(cli_module, "_tty_out", lambda: True)


def value_of(cli, name):
    out = Path(tempfile.mkdtemp()) / "out"
    r = cli("run", f"{name}=T", "--", "sh", "-c", f'printf %s "$T" > {out}')
    assert r.exit_code == 0, r.output
    return out.read_text()


def identity_of(home):
    return vaultcrypt.keystore().get(vaultcrypt.account(home))


def lose_key(home):
    vaultcrypt.keystore().delete(vaultcrypt.account(home))
    vaultcrypt.forget_identity()


def test_init_with_passphrase(cli, tok_home, tty):
    cli("add", "svc", "--stdin", input=V + "\n")
    r = cli("vault", "init", input=f"p\n{PASS}\n{PASS}\n")
    assert r.exit_code == 0, r.output
    identity = identity_of(tok_home)
    assert identity not in r.output and PASS not in r.output
    data = tok_home.recovery_file.read_bytes()
    assert vaultcrypt.is_sealed(data) and identity.encode() not in data
    assert tok_home.recovery_confirmed.is_file()


def test_short_passphrase_asked_again(cli, tok_home, tty):
    r = cli("vault", "init", input=f"p\nshort\n{PASS}\n{PASS}\n")
    assert r.exit_code == 0, r.output
    assert "at least 12" in r.output
    assert tok_home.recovery_file.is_file()


def test_init_choosing_key_writes_no_recovery_file(cli, tok_home, tty):
    r = cli("vault", "init", input="k\ny\n")
    assert r.exit_code == 0, r.output
    assert identity_of(tok_home) in r.output
    assert not tok_home.recovery_file.exists()


def test_recover_with_passphrase(cli, tok_home, tty):
    cli("vault", "init", input=f"p\n{PASS}\n{PASS}\n")
    cli("add", "svc", "--stdin", input=V + "\n")
    lose_key(tok_home)
    r = cli("vault", "recover", input=PASS + "\n")
    assert r.exit_code == 0, r.output
    assert value_of(cli, "svc") == V


def test_recover_with_passphrase_and_lost_recipient(cli, tok_home, tty):
    cli("vault", "init", input=f"p\n{PASS}\n{PASS}\n")
    cli("add", "svc", "--stdin", input=V + "\n")
    tok_home.recipient_file.unlink()
    lose_key(tok_home)
    r = cli("vault", "recover", input=PASS + "\n")
    assert r.exit_code == 0, r.output
    assert vaultcrypt.initialised(tok_home)
    assert value_of(cli, "svc") == V


def test_recover_wrong_passphrase(cli, tok_home, tty):
    cli("vault", "init", input=f"p\n{PASS}\n{PASS}\n")
    lose_key(tok_home)
    r = cli("vault", "recover", input="not the passphrase at all\n")
    assert r.exit_code != 0
    assert "passphrase" in r.output and "not the passphrase" not in r.output
    assert identity_of(tok_home) is None


def test_recover_with_key_still_works(cli, tok_home, tty):
    cli("vault", "init", input=f"p\n{PASS}\n{PASS}\n")
    saved = identity_of(tok_home)
    lose_key(tok_home)
    assert cli("vault", "recover", input=saved + "\n").exit_code == 0
    assert identity_of(tok_home) == saved


def test_recovery_passphrase_sets_and_replaces(cli, tok_home, tty):
    cli("vault", "init", input="k\nn\n")
    assert not tok_home.recovery_confirmed.exists()
    r = cli("vault", "recovery", "--passphrase", input=f"{PASS}\n{PASS}\n")
    assert r.exit_code == 0, r.output
    assert tok_home.recovery_confirmed.is_file()
    other = "another long passphrase here"
    r = cli("vault", "recovery", "--passphrase", input=f"{other}\n{other}\n")
    assert r.exit_code == 0, r.output
    lose_key(tok_home)
    assert cli("vault", "recover", input=PASS + "\n").exit_code != 0
    assert cli("vault", "recover", input=other + "\n").exit_code == 0


def test_recovery_file_is_not_a_vault_file(cli, tok_home, tty):
    cli("vault", "init", input=f"p\n{PASS}\n{PASS}\n")
    assert tok_home.recovery_file not in list(vaultcrypt.sealed_files(tok_home))
    assert "nothing to convert" in cli("vault", "sync").output


def test_setup_on_tty_offers_passphrase(cli, tok_home, tty):
    r = cli("setup", "--only", "vault", input=f"y\np\n{PASS}\n{PASS}\n")
    assert r.exit_code == 0, r.output
    assert tok_home.recovery_file.is_file()
    assert cli("setup", "--check", "--only", "vault").exit_code == 0
