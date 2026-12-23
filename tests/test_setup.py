import hashlib
import json
import os
import shutil
import stat
import subprocess
import sys
from pathlib import Path

import pytest
from typer.testing import CliRunner

from tokward import cli
from tokward.cli import app
from tokward.integrations import claude_snippet
from tokward.manifest import Manifest
from tokward.paths import TokHome

ROOT = Path(__file__).resolve().parents[1]
V1 = "TESTVALUE_abcdefghij0123"
V2 = "SECONDVALUE_klmnopqrst4567"
FOREIGN = {"matcher": "Bash", "hooks": [{"type": "command", "command": "echo foreign"}]}


@pytest.fixture
def env(tmp_path, monkeypatch):
    """Paths of the isolated environment; `tok` on PATH (the venv's entry point)."""
    home = Path(os.environ["HOME"])
    settings = home / ".claude" / "settings.json"
    monkeypatch.setenv("TOK_CLAUDE_SETTINGS", str(settings))
    tok = shutil.which("tok") or str(Path(sys.executable).parent / "tok")
    monkeypatch.setenv("PATH", f"{Path(tok).parent}{os.pathsep}{os.environ['PATH']}")
    return {"home": home, "tok_home": TokHome.from_env(), "zshrc": Path(os.environ["TOK_ZSHRC"]),
            "settings": settings, "agents": Path(os.environ["TOK_LAUNCHAGENTS_DIR"])}


def seed(env):
    """Two unregistered .tkn files, a zshrc with content, settings with a foreign hook."""
    env["tok_home"].vault_dir.mkdir(parents=True)
    for name, value in (("alpha", V1), ("beta", V2)):
        p = env["tok_home"].token_file(name)
        p.write_text(value + "\n")
        p.chmod(0o600)
    env["zshrc"].write_text("export EDITOR=vim\n")
    env["settings"].parent.mkdir(parents=True)
    env["settings"].write_text(json.dumps({"theme": "dark", "hooks": {"PreToolUse": [FOREIGN]}}))


def invoke(*args, input=None):
    return CliRunner().invoke(app, ["setup", *args], input=input)


def tree(root: Path) -> dict[str, str]:
    """Path -> sha256 (or 'dir') of everything under root."""
    out = {}
    for p in sorted(root.rglob("*")):
        rel = str(p.relative_to(root))
        out[rel] = "dir" if p.is_dir() else hashlib.sha256(p.read_bytes()).hexdigest()
    return out


def backups(path: Path) -> list[Path]:
    return sorted(path.parent.glob(path.name + ".bak-*"))


def our_entries(settings: Path) -> list[dict]:
    pre = json.loads(settings.read_text())["hooks"]["PreToolUse"]
    return [e for e in pre if any("tok_guard.py" in h["command"] for h in e["hooks"])]


def test_setup_yes_configures_everything_and_is_idempotent(env):
    seed(env)
    r = invoke("--yes")
    assert r.exit_code == 0, r.output

    manifest = Manifest.load(env["tok_home"].manifest)
    assert set(manifest.tokens) == {"alpha", "beta"}

    env_zsh = env["tok_home"].env_zsh
    assert env_zsh.is_file()
    text = env["zshrc"].read_text()
    assert text.startswith("export EDITOR=vim\n")
    completion_zsh = env["tok_home"].completion_zsh
    assert text.count("source ") == 2 and f"source '{env_zsh}'" in text
    assert f"source '{completion_zsh}'" in text and completion_zsh.is_file()
    zbak = sorted(backups(env["zshrc"]))[0]  # the shell step's, made before the completion step's
    assert zbak.read_text() == "export EDITOR=vim\n"
    assert stat.S_IMODE(zbak.stat().st_mode) == 0o600

    [plist] = env["agents"].glob("*.plist")
    assert subprocess.run(["plutil", "-lint", str(plist)], capture_output=True).returncode == 0

    data = json.loads(env["settings"].read_text())
    assert data["theme"] == "dark"
    assert FOREIGN in data["hooks"]["PreToolUse"]
    assert our_entries(env["settings"]) == claude_snippet()["hooks"]["PreToolUse"]
    [sbak] = backups(env["settings"])
    assert json.loads(sbak.read_text())["hooks"]["PreToolUse"] == [FOREIGN]
    assert stat.S_IMODE(sbak.stat().st_mode) == 0o600

    before = tree(env["home"])
    r2 = invoke("--yes")
    assert r2.exit_code == 0, r2.output
    assert tree(env["home"]) == before
    assert "✓" in r2.output


def test_setup_check_reports_missing_and_exit_code(env):
    seed(env)
    before = tree(env["home"])
    r = invoke("--check")
    assert r.exit_code == 1, r.output
    line = next(ln for ln in r.output.splitlines() if "shell" in ln.lower())
    assert "✗" in line
    assert tree(env["home"]) == before  # --check writes nothing

    assert invoke("--yes").exit_code == 0
    r = invoke("--check")
    assert r.exit_code == 0, r.output
    assert "✗" not in r.output


def test_setup_declined_step_changes_nothing(env, monkeypatch):
    seed(env)
    monkeypatch.setattr(cli, "_interactive", lambda: True)
    zshrc_before = env["zshrc"].read_bytes()
    # home: y, adopt: y + two descriptions, vault: n, shell: n, completion: n, jobs: n,
    # claude: n (no ssh-config expose, so the ssh step is done and asks nothing)
    r = invoke(input="y\ny\nfirst token\n\nn\nn\nn\nn\nn\n")
    assert r.exit_code == 0, r.output
    assert env["zshrc"].read_bytes() == zshrc_before
    assert backups(env["zshrc"]) == []
    assert our_entries(env["settings"]) == []
    assert list(env["agents"].glob("*.plist")) == []
    tokens = Manifest.load(env["tok_home"].manifest).tokens
    assert tokens["alpha"].description == "first token"
    assert tokens["beta"].description == ""


def test_setup_without_terminal_or_yes_answers_no(env):
    seed(env)
    zshrc_before = env["zshrc"].read_bytes()
    settings_before = env["settings"].read_bytes()
    r = invoke()
    assert r.exit_code == 0, r.output
    assert "skipped" in r.output
    assert env["zshrc"].read_bytes() == zshrc_before
    assert env["settings"].read_bytes() == settings_before
    assert not env["tok_home"].manifest.exists()


def test_setup_invalid_claude_settings_left_untouched(env):
    seed(env)
    env["settings"].write_text("{not json")
    r = invoke("--yes")
    assert r.exit_code == 1, r.output
    assert env["settings"].read_text() == "{not json"
    assert backups(env["settings"]) == []
    assert "settings" in r.output.lower()
    # the other steps still ran
    assert "source " in env["zshrc"].read_text()
    assert set(Manifest.load(env["tok_home"].manifest).tokens) == {"alpha", "beta"}


def test_setup_dry_run_writes_nothing(env):
    seed(env)
    before = tree(env["home"])
    r = invoke("--dry-run", "--yes")
    assert r.exit_code == 0, r.output
    assert tree(env["home"]) == before
    assert str(env["zshrc"]) in r.output


def test_setup_dry_run_on_empty_home_creates_nothing(env):
    before = tree(env["home"])
    r = invoke("--dry-run")
    assert r.exit_code == 0, r.output
    assert tree(env["home"]) == before


def test_setup_only_and_skip(env):
    seed(env)
    r = invoke("--yes", "--only", "home,shell")
    assert r.exit_code == 0, r.output
    assert "source " in env["zshrc"].read_text()
    assert our_entries(env["settings"]) == []
    assert not env["tok_home"].manifest.exists()

    r = invoke("--yes", "--skip", "claude,jobs")
    assert r.exit_code == 0, r.output
    assert our_entries(env["settings"]) == []
    assert set(Manifest.load(env["tok_home"].manifest).tokens) == {"alpha", "beta"}


def test_setup_rejects_unknown_step(env):
    r = invoke("--only", "home,bogus")
    assert r.exit_code != 0
    assert "bogus" in r.output


def test_setup_shell_respects_existing_source_line(env):
    seed(env)
    env["zshrc"].write_text('source "$HOME/.tokward/generated/env.zsh"\n')
    r = invoke("--yes", "--only", "home,shell")
    assert r.exit_code == 0, r.output
    assert env["zshrc"].read_text() == 'source "$HOME/.tokward/generated/env.zsh"\n'
    assert env["tok_home"].env_zsh.is_file()  # generated even though zshrc was fine


def test_setup_claude_replaces_old_guard_path_in_place(env):
    seed(env)
    old = {"matcher": "Read|Bash", "hooks": [{"type": "command",
                                               "command": "python3 /old/place/tok_guard.py"}]}
    env["settings"].write_text(json.dumps({"hooks": {"PreToolUse": [FOREIGN, old]}}))
    env["settings"].chmod(0o644)
    r = invoke("--yes", "--only", "claude")
    assert r.exit_code == 0, r.output
    pre = json.loads(env["settings"].read_text())["hooks"]["PreToolUse"]
    assert len(pre) == 2 and pre[0] == FOREIGN
    ours = claude_snippet()["hooks"]["PreToolUse"][0]["hooks"][0]["command"]
    assert pre[1]["hooks"][0]["command"] == ours
    assert stat.S_IMODE(env["settings"].stat().st_mode) == 0o644


def test_setup_claude_creates_missing_settings(env):
    r = invoke("--yes", "--only", "claude")
    assert r.exit_code == 0, r.output
    assert json.loads(env["settings"].read_text()) == claude_snippet()


def test_setup_jobs_without_tok_on_path_fails_but_continues(env, monkeypatch):
    seed(env)
    monkeypatch.setattr(shutil, "which", lambda *a, **k: None)
    r = invoke("--yes")
    assert r.exit_code == 1, r.output
    assert "uv" in r.output
    assert our_entries(env["settings"])  # claude step ran after the failed jobs step


def test_integrations_claude_prints_claude_snippet():
    r = CliRunner().invoke(app, ["integrations", "claude"])
    assert r.exit_code == 0
    assert json.loads(r.stdout) == claude_snippet()


@pytest.mark.slow
def test_install_sh_with_local_source(tmp_path):
    """Fresh machine: uv's bin dir is NOT on PATH; setup still runs and a PATH note is printed."""
    home = tmp_path / "ihome"
    home.mkdir()
    bin_dir = tmp_path / "uvbin"
    # PATH without any other `tok` (the venv's), so only the absolute path can find it.
    path = os.pathsep.join(d for d in os.environ["PATH"].split(os.pathsep)
                           if d and not (Path(d) / "tok").exists())
    env = {
        **{k: v for k, v in os.environ.items() if not k.startswith(("TOK_", "VIRTUAL_ENV", "UV_"))},
        "HOME": str(home),
        "UV_TOOL_DIR": str(tmp_path / "uvtools"),
        "UV_TOOL_BIN_DIR": str(bin_dir),
        "PATH": path,
        "TOKWARD_SOURCE": str(ROOT),
        "TOK_HOME": str(home / ".tokward"),
        "TOK_ZSHRC": str(home / ".zshrc"),
        "TOK_CLAUDE_SETTINGS": str(home / ".claude" / "settings.json"),
        "TOK_LAUNCHAGENTS_DIR": str(home / "LaunchAgents"),
        "TOK_NO_LAUNCHCTL": "1",
        "TOK_KEYSTORE_FILE": os.environ["TOK_KEYSTORE_FILE"],  # never the login Keychain
    }
    r = subprocess.run(["sh", str(ROOT / "install.sh"), "--yes"], env=env, capture_output=True,
                       text=True, timeout=300, stdin=subprocess.DEVNULL)
    if r.returncode != 0 and any(s in r.stderr.lower() for s in (
            "failed to fetch", "dns error", "network", "could not connect", "offline")):
        pytest.skip(f"uv needs network access to install dependencies: {r.stderr[-300:]}")
    assert r.returncode == 0, r.stdout + r.stderr
    assert f"note: {bin_dir} is not first on your PATH" in r.stdout
    assert "uv tool update-shell" in r.stdout
    assert "source " in (home / ".zshrc").read_text()  # setup really ran
    tok = bin_dir / "tok"
    h = subprocess.run([str(tok), "--help"], env=env, capture_output=True, text=True, timeout=60)
    assert h.returncode == 0 and "setup" in h.stdout
    c = subprocess.run([str(tok), "setup", "--check"], env=env, capture_output=True, text=True,
                       timeout=60)
    assert c.returncode == 0, c.stdout + c.stderr

def _fake_bin(tmp_path, **scripts):
    d = tmp_path / "fakebin"
    d.mkdir()
    for name, body in scripts.items():
        p = d / name
        p.write_text(f"#!/bin/sh\n{body}\n")
        p.chmod(0o755)
    return d


def _install_sh(path_dir):
    return subprocess.run(["/bin/sh", str(ROOT / "install.sh"), "--yes"], capture_output=True,
                          text=True, timeout=30, env={"PATH": str(path_dir), "HOME": "/nonexistent"})


def test_install_sh_refuses_non_macos(tmp_path):
    r = _install_sh(_fake_bin(tmp_path, uname="echo Linux"))
    assert r.returncode == 1
    assert "planned" in r.stderr


def test_install_sh_without_uv_or_brew_prints_guidance(tmp_path):
    r = _install_sh(_fake_bin(tmp_path, uname="echo Darwin"))
    assert r.returncode == 1
    assert "https://docs.astral.sh/uv/" in r.stderr


def test_install_sh_installs_uv_with_brew_and_stops_when_tok_not_installed(tmp_path):
    log = tmp_path / "calls"
    d = _fake_bin(tmp_path, uname="echo Darwin",
                  brew=f'echo "brew $*" >> {log}; /bin/cp "$0.uv" "${{0%/brew}}/uv"',
                  **{"brew.uv": f'echo "uv $*" >> {log}; [ "$1 $2" = "tool dir" ] && echo /x/bin; exit 0'})
    r = _install_sh(d)
    assert r.returncode == 1, r.stdout + r.stderr
    calls = log.read_text().splitlines()
    assert calls[0] == "brew install uv"
    assert calls[1] == "uv tool install --force git+https://github.com/anarchangeldev/tokward.git"
    assert "not found in /x/bin" in r.stderr


def test_install_sh_reads_answers_from_dev_tty_when_piped():
    # `curl ... | sh` leaves no terminal on stdin; the guarded form keeps setup interactive.
    text = (ROOT / "install.sh").read_text()
    assert 'if [ ! -t 0 ] && (: </dev/tty) 2>/dev/null; then' in text
    assert '"$tok_cmd" setup "$@" </dev/tty' in text
    # update-shell is only suggested, never run (it edits shell config)
    assert not [ln for ln in text.splitlines() if ln.strip().startswith("uv tool update-shell")]


# ---- fix round 1 -----------------------------------------------------------------------------


def test_setup_non_utf8_zshrc_stays_idempotent(env):
    seed(env)
    env["zshrc"].write_bytes(b"export X=caf\xe9\n")
    for _ in range(3):
        r = invoke("--yes", "--only", "home,shell")
        assert r.exit_code == 0, r.output
    data = env["zshrc"].read_bytes()
    assert data.startswith(b"export X=caf\xe9\n")
    assert data.count(b"# tokward") == 1
    assert len(backups(env["zshrc"])) == 1
    r = invoke("--check", "--only", "shell")
    assert r.exit_code == 0, r.output


def test_setup_uses_zdotdir_zshrc(env, monkeypatch):
    seed(env)
    zdot = env["home"] / "zdot"
    zdot.mkdir()
    monkeypatch.delenv("TOK_ZSHRC")
    monkeypatch.setenv("ZDOTDIR", str(zdot))
    r = invoke("--yes", "--only", "home,shell")
    assert r.exit_code == 0, r.output
    assert f"source '{env['tok_home'].env_zsh}'" in (zdot / ".zshrc").read_text()
    assert env["zshrc"].read_text() == "export EDITOR=vim\n"  # ~/.zshrc untouched
    assert invoke("--check", "--only", "shell").exit_code == 0


def test_zshrc_path_precedence(monkeypatch, tmp_path):
    from tokward.expose import zshrc_path
    monkeypatch.setenv("ZDOTDIR", str(tmp_path / "z"))
    monkeypatch.setenv("TOK_ZSHRC", str(tmp_path / "explicit"))
    assert zshrc_path() == tmp_path / "explicit"
    monkeypatch.delenv("TOK_ZSHRC")
    assert zshrc_path() == tmp_path / "z" / ".zshrc"
    monkeypatch.setenv("ZDOTDIR", "")
    assert zshrc_path() == Path(os.environ["HOME"]) / ".zshrc"


def test_setup_bare_enter_declines_shell_and_claude(env, monkeypatch):
    seed(env)
    monkeypatch.setattr(cli, "_interactive", lambda: True)
    zshrc_before = env["zshrc"].read_bytes()
    settings_before = env["settings"].read_bytes()
    # home: Enter (yes), adopt: Enter (yes) + two descriptions, vault: Enter (yes), shell:
    # Enter, completion: Enter, jobs: n, claude: Enter
    r = invoke(input="\n\n\n\n\n\n\nn\n\n")
    assert r.exit_code == 0, r.output
    assert "[y/N]" in r.output
    assert env["zshrc"].read_bytes() == zshrc_before
    assert env["settings"].read_bytes() == settings_before
    assert set(Manifest.load(env["tok_home"].manifest).tokens) == {"alpha", "beta"}


def test_write_env_zsh_creates_private_home(env):
    from tokward.expose import write_env_zsh
    old = os.umask(0o022)
    try:
        write_env_zsh(env["tok_home"], Manifest.load(env["tok_home"].manifest))
    finally:
        os.umask(old)
    assert stat.S_IMODE(env["tok_home"].root.stat().st_mode) == 0o700


@pytest.mark.parametrize("content", ["", "  \n"])
def test_setup_claude_empty_settings_counts_as_empty_object(env, content):
    env["settings"].parent.mkdir(parents=True)
    env["settings"].write_text(content)
    r = invoke("--yes", "--only", "claude")
    assert r.exit_code == 0, r.output
    assert json.loads(env["settings"].read_text()) == claude_snippet()
    [bak] = backups(env["settings"])
    assert bak.read_text() == content


def test_install_sh_brew_without_uv_on_path_exits_clearly(tmp_path):
    r = _install_sh(_fake_bin(tmp_path, uname="echo Darwin", brew="exit 0"))
    assert r.returncode == 1, r.stdout + r.stderr
    assert "still not on PATH" in r.stderr


# ---- ssh step --------------------------------------------------------------------------------


@pytest.fixture
def ssh_env(env, make_ssh_key):
    """A registered SSH key exposed through ssh-config for github.com; the user config is
    TOK_SSH_CONFIG (~/.ssh/config of the test home), which does not exist yet."""
    runner = CliRunner()
    assert runner.invoke(app, ["setup", "--yes", "--only", "home"]).exit_code == 0
    r = runner.invoke(app, ["add", "k", "--kind", "ssh-key", "--from-file", str(make_ssh_key())])
    assert r.exit_code == 0, r.output
    r = runner.invoke(app, ["expose", "add", "k", "ssh-config", "host=github.com"])
    assert r.exit_code == 0, r.output
    env["ssh"] = Path(os.environ["TOK_SSH_CONFIG"])
    env["include"] = f'Include "{env["tok_home"].ssh_config}"'
    return env


def test_ssh_step_inserts_include_before_first_host(ssh_env):
    ssh = ssh_env["ssh"]
    ssh.parent.mkdir(mode=0o700)
    ssh.write_text("# mine\nServerAliveInterval 30\n\nHost work\n  User me\n")
    r = invoke("--yes", "--only", "ssh")
    assert r.exit_code == 0, r.output
    text = ssh.read_text()
    include = ssh_env["include"]
    head = "# mine\nServerAliveInterval 30\n\n# tokward\n"
    assert text.startswith(head + include + "\n\nHost work")
    assert text.endswith("Host work\n  User me\n")
    [bak] = backups(ssh)
    assert bak.read_text() == "# mine\nServerAliveInterval 30\n\nHost work\n  User me\n"
    assert "setup.ssh" in ssh_env["tok_home"].audit_log.read_text()


def test_ssh_step_creates_missing_config_and_dir_private(ssh_env):
    ssh = ssh_env["ssh"]
    assert not ssh.parent.exists()
    assert invoke("--yes", "--only", "ssh").exit_code == 0
    assert ssh.read_text() == "# tokward\n" + ssh_env["include"] + "\n"
    assert stat.S_IMODE(ssh.stat().st_mode) == 0o600
    assert stat.S_IMODE(ssh.parent.stat().st_mode) == 0o700
    assert backups(ssh) == []


def test_ssh_step_done_without_ssh_exposes(env):
    seed(env)
    assert invoke("--yes", "--only", "home,adopt").exit_code == 0
    r = invoke("--check", "--only", "ssh")
    assert r.exit_code == 0, r.output
    assert "✓" in r.output
    assert invoke("--yes", "--only", "ssh").exit_code == 0
    assert not Path(os.environ["TOK_SSH_CONFIG"]).exists()


def test_ssh_step_is_idempotent(ssh_env):
    assert invoke("--check", "--only", "ssh").exit_code == 1
    assert invoke("--yes", "--only", "ssh").exit_code == 0
    assert invoke("--check", "--only", "ssh").exit_code == 0
    before = ssh_env["ssh"].read_bytes()
    assert invoke("--yes", "--only", "ssh").exit_code == 0
    assert ssh_env["ssh"].read_bytes() == before
    assert backups(ssh_env["ssh"]) == []


def test_ssh_step_scoped_include_is_not_done_and_gets_a_top_one(ssh_env):
    ssh = ssh_env["ssh"]
    ssh.parent.mkdir(mode=0o700)
    ssh.write_text("Host work\n  User me\n" + ssh_env["include"] + "\n")
    assert invoke("--check", "--only", "ssh").exit_code == 1
    assert "only applies there" in invoke("--dry-run", "--only", "ssh").output
    assert invoke("--yes", "--only", "ssh").exit_code == 0
    assert ssh.read_text().startswith("# tokward\n" + ssh_env["include"] + "\n\nHost work")
    assert invoke("--check", "--only", "ssh").exit_code == 0


def test_ssh_step_warns_on_own_host_block(ssh_env):
    ssh = ssh_env["ssh"]
    ssh.parent.mkdir(mode=0o700)
    ssh.write_text("Host github.com\n  User me\n")
    r = invoke("--yes", "--only", "ssh")
    assert r.exit_code == 0, r.output
    assert "its own Host block for github.com" in r.output
    assert "tok's block comes first and wins" in r.output


def test_ssh_step_declined_by_bare_enter(ssh_env, monkeypatch):
    monkeypatch.setattr(cli, "_interactive", lambda: True)
    r = invoke("--only", "ssh", input="\n")
    assert r.exit_code == 0, r.output
    assert "[y/N]" in r.output
    assert not ssh_env["ssh"].exists()


def test_ssh_step_without_host_line_goes_to_the_top(ssh_env):
    ssh = ssh_env["ssh"]
    ssh.parent.mkdir(mode=0o700)
    ssh.write_text("ServerAliveInterval 30\nAddKeysToAgent yes\n")
    plan = invoke("--dry-run", "--only", "ssh").output
    assert "at the top" in plan and "before its first" not in plan
    assert invoke("--yes", "--only", "ssh").exit_code == 0
    assert ssh.read_text() == ("# tokward\n" + ssh_env["include"]
                               + "\n\nServerAliveInterval 30\nAddKeysToAgent yes\n")


def test_ssh_plan_says_it_creates_the_config_and_shows_own_host_warning(ssh_env):
    plan = invoke("--dry-run", "--only", "ssh").output
    assert "create" in plan and "0600" in plan and "0700" in plan
    ssh_env["ssh"].parent.mkdir(mode=0o700)
    ssh_env["ssh"].write_text("Host github.com\n  User me\n")
    plan = invoke("--dry-run", "--only", "ssh").output
    assert "before its first Host/Match line" in plan
    assert "its own Host block for github.com" in plan
