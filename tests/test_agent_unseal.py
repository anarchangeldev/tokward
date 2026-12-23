"""An agent session cannot turn a sealed token plain (file-ref, ssh-config, storage=plain)."""

import pytest
from typer.testing import CliRunner

from tokward import vaultcrypt
from tokward.cli import app
from tokward.vaultcrypt import is_sealed

V = "TESTVALUE_abcdefghij0123"
UNSEAL = "turning a sealed token plain is the user's call"


@pytest.fixture
def cli():
    runner = CliRunner()

    def invoke(*args, input=None):
        return runner.invoke(app, list(args), input=input)

    return invoke


@pytest.fixture
def sealed_svc(cli, tok_home):
    vaultcrypt.init(tok_home)
    assert cli("add", "svc", "--stdin", input=V + "\n").exit_code == 0
    assert is_sealed(tok_home.token_file("svc").read_bytes())
    return tok_home


@pytest.fixture
def agent(monkeypatch):
    monkeypatch.setenv("CLAUDECODE", "1")


def unchanged(home, before):
    assert home.manifest.read_text() == before
    assert is_sealed(home.token_file("svc").read_bytes())


def test_agent_cannot_add_file_ref_to_sealed_token(cli, sealed_svc, agent, tmp_path):
    script = tmp_path / "s.sh"
    script.write_text("cat svc.tkn\n")
    before = sealed_svc.manifest.read_text()
    r = cli("expose", "add", "svc", "file-ref", f"path={script}")
    assert r.exit_code == 1 and UNSEAL in r.stderr
    unchanged(sealed_svc, before)


def test_agent_cannot_add_ssh_config_to_sealed_key(cli, tok_home, agent, monkeypatch,
                                                   make_ssh_key):
    vaultcrypt.init(tok_home)
    monkeypatch.delenv("CLAUDECODE")
    assert cli("add", "k", "--kind", "ssh-key", "--from-file",
               str(make_ssh_key())).exit_code == 0
    monkeypatch.setenv("CLAUDECODE", "1")
    before = tok_home.manifest.read_text()
    r = cli("expose", "add", "k", "ssh-config", "host=github.com")
    assert r.exit_code == 1 and UNSEAL in r.stderr
    assert tok_home.manifest.read_text() == before


def test_agent_cannot_edit_storage_plain(cli, sealed_svc, agent):
    before = sealed_svc.manifest.read_text()
    r = cli("edit", "svc", "storage=plain")
    assert r.exit_code == 1 and UNSEAL in r.stderr
    unchanged(sealed_svc, before)


def test_user_can_still_unseal(cli, sealed_svc):
    assert cli("edit", "svc", "storage=plain").exit_code == 0
    assert not is_sealed(sealed_svc.token_file("svc").read_bytes())


def test_agent_can_add_file_ref_when_vault_off(cli, tok_home, agent, tmp_path):
    assert cli("add", "svc", "--stdin", input=V + "\n").exit_code == 0
    script = tmp_path / "s.sh"
    script.write_text("cat svc.tkn\n")
    assert cli("expose", "add", "svc", "file-ref", f"path={script}").exit_code == 0


def test_agent_can_add_file_ref_to_token_already_plain(cli, sealed_svc, agent, monkeypatch,
                                                      tmp_path):
    monkeypatch.delenv("CLAUDECODE")
    assert cli("edit", "svc", "storage=plain").exit_code == 0
    monkeypatch.setenv("CLAUDECODE", "1")
    script = tmp_path / "s.sh"
    script.write_text("cat svc.tkn\n")
    assert cli("expose", "add", "svc", "file-ref", f"path={script}").exit_code == 0


def test_agent_can_unset_storage(cli, sealed_svc, agent, monkeypatch):
    monkeypatch.delenv("CLAUDECODE")
    assert cli("edit", "svc", "storage=plain").exit_code == 0
    monkeypatch.setenv("CLAUDECODE", "1")
    assert cli("edit", "svc", "--unset", "storage").exit_code == 0
    assert is_sealed(sealed_svc.token_file("svc").read_bytes())
