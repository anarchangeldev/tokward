import os
import shutil
import subprocess

import pytest

from tokward import redact
from tokward.paths import TokHome


@pytest.fixture(autouse=True)
def isolated_env(tmp_path, monkeypatch):
    """Redirect every path tokward touches into tmp_path."""
    # Nothing from the developer's shell may leak in: every TOK_* not set below, plus the
    # variables that move config files (XDG gitconfig, zsh startup files).
    for var in [v for v in os.environ if v.startswith("TOK_")] + ["XDG_CONFIG_HOME", "ZDOTDIR",
                                                                  "CLAUDECODE"]:
        monkeypatch.delenv(var, raising=False)
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("TOK_HOME", str(home / ".tokward"))
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(home / ".gitconfig"))
    monkeypatch.setenv("TOK_ZSHRC", str(home / ".zshrc"))
    monkeypatch.setenv("TOK_SSH_CONFIG", str(home / ".ssh" / "config"))
    monkeypatch.setenv("TOK_LAUNCHAGENTS_DIR", str(home / "LaunchAgents"))
    monkeypatch.setenv("TOK_CLAUDE_SETTINGS", str(home / ".claude" / "settings.json"))
    monkeypatch.setenv("TOK_NO_LAUNCHCTL", "1")
    monkeypatch.setenv("TOK_RETRY_DELAY", "0")
    # Test hook: the vault identity lives in a file, never in the login Keychain.
    monkeypatch.setenv("TOK_KEYSTORE_FILE", str(tmp_path / "keystore.json"))
    redact.clear()
    yield
    redact.clear()


@pytest.fixture
def tok_home():
    home = TokHome.from_env()
    home.ensure()
    return home


@pytest.fixture
def make_ssh_key(tmp_path):
    """make_ssh_key(name="id_test"): a fresh unprotected ed25519 key file (and its .pub) in
    tmp_path. Skips the test without ssh-keygen."""
    if shutil.which("ssh-keygen") is None:
        pytest.skip("ssh-keygen not available")

    def make(name="id_test"):
        path = tmp_path / name
        subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-C", "", "-f", str(path)],
                       check=True)
        return path

    return make
