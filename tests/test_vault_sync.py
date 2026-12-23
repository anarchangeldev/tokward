"""`tok vault sync`: every file holding a value matches its token's effective storage."""

import tempfile
from pathlib import Path

import pytest
from typer.testing import CliRunner

from tokward import vaultcrypt
from tokward.cli import app
from tokward.vaultcrypt import is_sealed

V, V2, V3 = "TESTVALUE_abcdefghij0123", "SECONDVALUE_klmnopqrst4567", "THIRDVALUE_uvwxyz890123"


@pytest.fixture
def cli():
    runner = CliRunner()

    def invoke(*args, input=None):
        return runner.invoke(app, list(args), input=input)

    return invoke


def value_of(cli, name):
    out = Path(tempfile.mkdtemp()) / "out"
    r = cli("run", f"{name}=T", "--", "sh", "-c", f'printf %s "$T" > {out}')
    assert r.exit_code == 0, r.output
    return out.read_text()


def value_files(home):
    return [f for f in home.vault_dir.rglob("*.tkn") if f.is_file()]


@pytest.fixture
def plain_vault(cli, tok_home):
    """Three tokens with history written while the vault was plain (not initialised)."""
    for n in ("a", "b", "c"):
        assert cli("add", n, "--stdin", input=V + "\n").exit_code == 0
        assert cli("set", n, "--stdin", "--yes", input=V2 + "\n").exit_code == 0
    assert not any(is_sealed(f.read_bytes()) for f in value_files(tok_home))
    vaultcrypt.init(tok_home)
    return tok_home


def test_sync_seals_plain_vault(cli, plain_vault):
    r = cli("vault", "sync")
    assert r.exit_code == 0, r.output
    files = value_files(plain_vault)
    assert len(files) == 6 and all(is_sealed(f.read_bytes()) for f in files)
    assert all(value_of(cli, n) == V2 for n in "abc")
    assert "a" in r.output and "sealed" in r.output


def test_sync_back_to_plain(cli, plain_vault):
    cli("vault", "sync")
    plain_vault.settings.write_text('[clearance]\nenforce = { D = "plain" }\n')
    r = cli("vault", "sync")
    assert r.exit_code == 0, r.output
    assert not any(is_sealed(f.read_bytes()) for f in value_files(plain_vault))
    assert plain_vault.token_file("a").read_text() == V2


def test_sync_dry_run_changes_nothing(cli, plain_vault):
    before = {f: f.read_bytes() for f in value_files(plain_vault)}
    r = cli("vault", "sync", "--dry-run")
    assert r.exit_code == 0, r.output
    assert "would" in r.output
    assert {f: f.read_bytes() for f in value_files(plain_vault)} == before


def test_sync_resumes_after_partial(cli, plain_vault):
    half = value_files(plain_vault)[:3]
    for f in half:
        f.write_bytes(vaultcrypt.seal(plain_vault, f.read_bytes()))
    assert all(value_of(cli, n) == V2 for n in "abc")
    assert cli("history", "a").exit_code == 0
    assert cli("vault", "sync").exit_code == 0
    assert all(is_sealed(f.read_bytes()) for f in value_files(plain_vault))
    r = cli("vault", "sync")
    assert r.exit_code == 0 and "nothing to convert" in r.output


def test_sync_trash_entry(cli, plain_vault):
    assert cli("delete", "c", "--yes").exit_code == 0
    assert cli("vault", "sync").exit_code == 0
    trashed = [f for f in plain_vault.trash_root.rglob("*.tkn")]
    assert trashed and all(is_sealed(f.read_bytes()) for f in trashed)
    assert cli("resurrect", "c").exit_code == 0
    assert value_of(cli, "c") == V2


def test_sync_fingerprint_key(cli, tok_home):
    cli("add", "pw", "--kind", "password", "--stdin", input="hunter2 x\n")
    assert not is_sealed(tok_home.fingerprint_key.read_bytes())
    vaultcrypt.init(tok_home)
    assert cli("vault", "sync").exit_code == 0
    assert is_sealed(tok_home.fingerprint_key.read_bytes())
    assert cli("show", "pw").exit_code == 0


def test_edit_storage_plain_converts_now(cli, tok_home):
    vaultcrypt.init(tok_home)
    cli("add", "svc", "--stdin", input=V + "\n")
    cli("set", "svc", "--stdin", "--yes", input=V3 + "\n")
    assert cli("edit", "svc", "storage=plain").exit_code == 0
    assert not any(is_sealed(f.read_bytes()) for f in value_files(tok_home))
    assert cli("edit", "svc", "--unset", "storage").exit_code == 0
    assert all(is_sealed(f.read_bytes()) for f in value_files(tok_home))


def test_adopt_seals_file(cli, tok_home):
    vaultcrypt.init(tok_home)
    tok_home.token_file("old").write_text(V)
    tok_home.token_file("old").chmod(0o600)
    r = cli("add", "old", "--adopt")
    assert r.exit_code == 0, r.output
    assert is_sealed(tok_home.token_file("old").read_bytes())
    assert value_of(cli, "old") == V
