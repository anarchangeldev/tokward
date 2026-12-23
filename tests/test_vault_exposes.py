"""Exposes on a sealed vault: the reveal entry point, env.zsh, the git helper, ssh keys."""

import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest
from typer.testing import CliRunner

from tokward import vaultcrypt
from tokward.cli import app
from tokward.vaultcrypt import is_sealed

V, V2 = "TESTVALUE_abcdefghij0123", "SECONDVALUE_klmnopqrst4567"


@pytest.fixture
def cli():
    runner = CliRunner()

    def invoke(*args, input=None):
        return runner.invoke(app, list(args), input=input)

    return invoke


@pytest.fixture
def sealed(tok_home):
    vaultcrypt.init(tok_home)
    return tok_home


def fill(host="example.test", env=None):
    r = subprocess.run(["git", "credential", "fill"], input=f"protocol=https\nhost={host}\n\n",
                       capture_output=True, text=True, env={**os.environ, **(env or {}),
                                                            "GIT_TERMINAL_PROMPT": "0"})
    return r.stdout


def test_reveal_imports_no_cli():
    r = subprocess.run([sys.executable, "-I", "-c",
                        "import tokward.reveal, sys; print(sorted(m for m in sys.modules if "
                        "m.split('.')[0] in ('typer', 'rich', 'click') or m == 'tokward.cli'))"],
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    assert r.stdout.strip() == "[]"


def test_git_helper_sealed_token(cli, sealed):
    cli("add", "svc", "--stdin", input=V + "\n")
    r = cli("expose", "add", "svc", "git-helper", "host=example.test", "username=u")
    assert r.exit_code == 0, r.output
    assert is_sealed(sealed.token_file("svc").read_bytes())
    assert "@svc" in sealed.git_hosts.read_text()
    out = fill()
    assert "username=u" in out and f"password={V}" in out


def test_git_helper_sealed_in_agent_session(cli, sealed):
    cli("add", "svc", "--stdin", input=V + "\n")
    cli("expose", "add", "svc", "git-helper", "host=example.test", "username=u")
    assert f"password={V}" in fill(env={"CLAUDECODE": "1"})


def test_git_helper_unknown_host_silent(cli, sealed):
    cli("add", "svc", "--stdin", input=V + "\n")
    cli("expose", "add", "svc", "git-helper", "host=example.test", "username=u")
    assert "password=" not in fill(host="other.test")


def test_git_helper_after_init_of_existing_vault(cli, tok_home):
    cli("add", "svc", "--stdin", input=V + "\n")
    cli("expose", "add", "svc", "git-helper", "host=example.test", "username=u")
    assert cli("setup", "--only", "vault", "--yes").exit_code == 0
    assert is_sealed(tok_home.token_file("svc").read_bytes())
    assert f"password={V}" in fill()


def zsh_value(home, var, env=None):
    if shutil.which("zsh") is None:
        pytest.skip("zsh not available")
    r = subprocess.run(["zsh", "-f", "-c", f'source {home.env_zsh}; printf %s "${var}"'],
                       capture_output=True, text=True, env={**os.environ, **(env or {})})
    return r.stdout


def test_env_zsh_sealed_exports_value(cli, sealed):
    cli("add", "svc", "--stdin", input=V + "\n")
    r = cli("expose", "add", "svc", "env-file", "var=SVC_TOKEN")
    assert r.exit_code == 0, r.output
    assert V not in sealed.env_zsh.read_text()
    assert zsh_value(sealed, "SVC_TOKEN") == V


def test_env_zsh_value_with_quote(cli, sealed):
    cli("add", "pw", "--kind", "password", "--stdin", input="it's $HOME `x`\n")
    cli("expose", "add", "pw", "env-file", "var=PW")
    assert zsh_value(sealed, "PW") == "it's $HOME `x`"


def test_env_zsh_agent_session_exports_nothing(cli, sealed):
    cli("add", "svc", "--stdin", input=V + "\n")
    cli("expose", "add", "svc", "env-file", "var=SVC_TOKEN")
    assert zsh_value(sealed, "SVC_TOKEN", env={"CLAUDECODE": "1"}) == ""


def test_env_zsh_follows_rotation(cli, sealed):
    cli("add", "svc", "--stdin", input=V + "\n")
    cli("expose", "add", "svc", "env-file", "var=SVC_TOKEN")
    cli("set", "svc", "--stdin", "--yes", input=V2 + "\n")
    assert zsh_value(sealed, "SVC_TOKEN") == V2


def test_ssh_config_token_stays_plain(cli, sealed, make_ssh_key):
    key = make_ssh_key()
    r = cli("add", "k", "--kind", "ssh-key", "--from-file", str(key))
    assert r.exit_code == 0, r.output
    assert is_sealed(sealed.token_file("k").read_bytes())
    r = cli("expose", "add", "k", "ssh-config", "host=github.com")
    assert r.exit_code == 0, r.output
    assert sealed.token_file("k").read_bytes() == key.read_bytes()
    r = cli("show", "k")
    assert "ssh-config reads the file" in r.output


def test_show_sealed_ssh_key_fingerprint(cli, sealed, make_ssh_key):
    key = make_ssh_key()
    cli("add", "k", "--kind", "ssh-key", "--from-file", str(key))
    expected = subprocess.run(["ssh-keygen", "-l", "-f", str(key)], capture_output=True,
                              text=True).stdout.split()[1]
    st = sealed.state_file("k")
    st.unlink()  # no cached fingerprint: show must open the sealed file
    r = cli("show", "k")
    assert expected in r.output, r.output


def test_template_backup_sealed(cli, sealed, tmp_path):
    (sealed.templates_dir / "svc.tmpl").write_text("token={{ token }}\n")
    target = tmp_path / "app.conf"
    target.write_text("hand written\n")
    cli("add", "svc", "--stdin", input=V + "\n")
    cli("expose", "add", "svc", "template", f"target={target}", "source=svc.tmpl")
    r = cli("expose", "apply", "svc", "--force")  # the hand-written target is drift
    assert r.exit_code == 0, r.output
    backups = [f for f in sealed.token_backups_dir("svc").iterdir()
               if not f.name.endswith(".intent")]
    assert len(backups) == 1 and is_sealed(backups[0].read_bytes())
    r = cli("vault", "decrypt", str(backups[0]))
    assert r.output == "hand written\n"


def test_show_names_storage(cli, sealed):
    cli("add", "svc", "--stdin", input=V + "\n")
    assert "sealed" in cli("show", "svc").output


def test_reveal_wrapper_with_missing_python_is_healed(cli, sealed):
    cli("add", "svc", "--stdin", input=V + "\n")
    cli("expose", "add", "svc", "git-helper", "host=example.test", "username=u")
    wrapper = sealed.reveal_wrapper
    wrapper.write_text(wrapper.read_text().replace(sys.executable, "/nonexistent/python3"))
    assert cli("list").exit_code == 0
    assert sys.executable in wrapper.read_text()
    assert f"password={V}" in fill()


def test_reveal_wrapper_with_other_existing_python_is_kept(cli, sealed):
    cli("add", "svc", "--stdin", input=V + "\n")
    cli("expose", "add", "svc", "git-helper", "host=example.test", "username=u")
    wrapper = sealed.reveal_wrapper
    other = shutil.which("python3") or "/usr/bin/python3"
    wrapper.write_text(wrapper.read_text().replace(sys.executable, other))
    assert cli("list").exit_code == 0
    assert other in wrapper.read_text()


def test_status_ok_for_git_helper_and_env_file_on_sealed_vault(cli, sealed):
    cli("add", "svc", "--stdin", input=V + "\n")
    cli("expose", "add", "svc", "git-helper", "host=example.test", "username=u")
    cli("expose", "add", "svc", "env-file", "var=SVC_TOKEN")
    r = cli("status", "svc")
    assert "✗" not in r.output, r.output
    assert "@svc" in sealed.git_hosts.read_text()
    assert f"password={V}" in fill()


def test_outdated_helper_is_replaced(cli, sealed):
    """The vault setup rewrote git-hosts to @NAME, but generated/bin kept a helper from before
    the vault that cannot read @NAME lines: git asked for a password (2026-11-13)."""
    cli("add", "svc", "--stdin", input=V + "\n")
    cli("expose", "add", "svc", "git-helper", "host=example.test", "username=u")
    helper = sealed.git_helper
    old = helper.read_text()
    start = old.index("    case $f in")
    end = old.index("    esac\n", start) + len("    esac\n")
    helper.write_text(old[:start] + old[end:])  # the pre-vault helper
    assert "password=" not in fill()
    assert cli("list").exit_code == 0  # any tok run brings generated/bin up to date
    assert helper.read_text() == old
    assert f"password={V}" in fill()
