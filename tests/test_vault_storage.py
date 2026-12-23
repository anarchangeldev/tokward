"""Security step 1: stored values are sealed by default once the vault is initialised."""

import pytest
from typer.testing import CliRunner

from tokward import vaultcrypt
from tokward.cli import app
from tokward.context import Ctx
from tokward.vaultcrypt import SEAL_HEADER
from tokward.vaultsync import effective_storage

V = "TESTVALUE_abcdefghij0123"
V2 = "SECONDVALUE_klmnopqrst4567"


@pytest.fixture
def cli():
    runner = CliRunner()

    def invoke(*args, input=None, env=None):
        return runner.invoke(app, list(args), input=input, env=env)

    return invoke


@pytest.fixture
def sealed(tok_home):
    vaultcrypt.init(tok_home)
    return tok_home


def run_value(cli, name, tmp_path_factory=None):
    import tempfile
    from pathlib import Path
    out = Path(tempfile.mkdtemp()) / "out"
    r = cli("run", f"{name}=T", "--", "sh", "-c", f'printf %s "$T" > {out}')
    assert r.exit_code == 0, r.output
    return out.read_text()


def test_add_writes_sealed_file(cli, sealed):
    assert cli("add", "svc", "--stdin", input=V + "\n").exit_code == 0
    data = sealed.token_file("svc").read_bytes()
    assert data.startswith(SEAL_HEADER) and V.encode() not in data
    assert run_value(cli, "svc") == V


def test_archive_and_staging_sealed(cli, sealed):
    cli("add", "svc", "--stdin", input=V + "\n")
    r = cli("set", "svc", "--stdin", "--yes", input=V2 + "\n")
    assert r.exit_code == 0, r.output
    files = list(sealed.archive_dir("svc").glob("*.tkn"))
    assert files and all(f.read_bytes().startswith(SEAL_HEADER) for f in files)
    assert run_value(cli, "svc") == V2
    r = cli("history", "svc", "--json")
    assert r.exit_code == 0 and Ctx.load().fingerprint("svc", V) in r.output


def test_plain_class_writes_plain(cli, sealed):
    sealed.settings.parent.mkdir(parents=True, exist_ok=True)
    sealed.settings.write_text('[clearance]\nenforce = { D = "plain" }\n')
    cli("add", "svc", "--stdin", input=V + "\n")
    assert sealed.token_file("svc").read_bytes() == V.encode()


def test_storage_plain_field_writes_plain(cli, sealed):
    cli("add", "svc", "--stdin", input=V + "\n")
    r = cli("edit", "svc", "storage=plain")
    assert r.exit_code == 0, r.output
    cli("set", "svc", "--stdin", "--yes", input=V2 + "\n")
    assert sealed.token_file("svc").read_bytes() == V2.encode()


def test_storage_field_rejects_other_values(cli, sealed):
    cli("add", "svc", "--stdin", input=V + "\n")
    r = cli("edit", "svc", "storage=sealed-ish")
    assert r.exit_code != 0
    assert "storage" in r.output


def test_missing_identity_clear_error(cli, sealed):
    cli("add", "svc", "--stdin", input=V + "\n")
    vaultcrypt.keystore().delete(vaultcrypt.account(sealed))
    vaultcrypt.forget_identity()
    r = cli("run", "svc=T", "--", "true")
    assert r.exit_code != 0
    assert "tok vault recover" in r.output
    assert "Traceback" not in r.output
    r = cli("add", "other", "--stdin", input=V2 + "\n")
    assert r.exit_code == 0, r.output


def test_password_fingerprint_key_sealed(cli, sealed):
    r = cli("add", "pw", "--kind", "password", "--stdin", input="hunter2 secret\n")
    assert r.exit_code == 0, r.output
    assert sealed.fingerprint_key.read_bytes().startswith(SEAL_HEADER)
    vaultcrypt.forget_identity()
    assert cli("show", "pw").exit_code == 0


def _rule(home, toml, settings=None):
    home.manifest.parent.mkdir(parents=True, exist_ok=True)
    home.manifest.write_text(toml)
    if settings:
        home.settings.write_text(settings)
    ctx = Ctx.load()
    return effective_storage(ctx.home, ctx.manifest, ctx.settings, "t")


def test_effective_storage_rules(tok_home):
    plain = "[tokens.t]\n"
    assert _rule(tok_home, plain) == ("plain", "vault not initialised")
    vaultcrypt.init(tok_home)
    assert _rule(tok_home, plain) == ("sealed", "class D")
    ssh = '[tokens.t]\nkind = "ssh-key"\n[[tokens.t.expose]]\nplugin = "ssh-config"\nhost = "h"\n'
    assert _rule(tok_home, ssh) == ("plain", "ssh-config reads the file")
    ref = '[tokens.t]\n[[tokens.t.expose]]\nplugin = "file-ref"\npath = "/x"\n'
    assert _rule(tok_home, ref) == ("plain", "file-ref reads the file")
    assert _rule(tok_home, '[tokens.t]\nstorage = "plain"\n') == ("plain", "storage = plain")
    assert _rule(tok_home, plain, '[clearance]\nenforce = { D = "plain" }\n') == (
        "plain", "class D is plain")


@pytest.mark.parametrize("strength", ["guarded", "present"])
def test_enforce_guarded_not_supported(cli, tok_home, strength):
    tok_home.settings.parent.mkdir(parents=True, exist_ok=True)
    tok_home.settings.write_text(f'[clearance]\nenforce = {{ D = "{strength}" }}\n')
    r = cli("list")
    assert r.exit_code != 0
    assert "not supported yet" in r.output
