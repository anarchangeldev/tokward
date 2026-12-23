import re
import stat
from pathlib import Path

import pytest

import tokward
from tokward.paths import InvalidName, TokHome, validate_name


def test_ensure_fixes_tkn_permissions():
    home = TokHome.from_env()
    home.vault_dir.mkdir(parents=True)
    f = home.token_file("a")
    f.write_text("x")
    f.chmod(0o644)
    warnings = home.ensure()
    assert stat.S_IMODE(f.stat().st_mode) == 0o600
    assert warnings == ["fixed permissions 0644 -> 0600: vault/a.tkn"]
    assert stat.S_IMODE(home.root.stat().st_mode) == 0o700
    assert home.ensure() == []


def test_ensure_creates_the_four_private_directories(tok_home):
    for d in (tok_home.root, tok_home.config_dir, tok_home.vault_dir, tok_home.generated_dir,
              tok_home.var_dir):
        assert d.is_dir() and stat.S_IMODE(d.stat().st_mode) == 0o700
    assert sorted(p.name for p in tok_home.root.iterdir()) == [
        "config", "generated", "var", "vault"]


def test_ensure_creates_private_directories(tok_home):
    for d in (tok_home.archive_dir("x").parent, tok_home.backups_dir, tok_home.bin_dir,
              tok_home.plugins_dir, tok_home.templates_dir, tok_home.journal_dir,
              tok_home.staging_file("x").parent):
        assert stat.S_IMODE(d.stat().st_mode) == 0o700


def test_default_root_is_dot_tokward(monkeypatch, tmp_path):
    monkeypatch.delenv("TOK_HOME")
    assert TokHome.from_env().root == Path.home() / ".tokward"


def test_paths_layout(tok_home):
    r = tok_home.root
    assert tok_home.config_dir == r / "config"
    assert tok_home.vault_dir == r / "vault"
    assert tok_home.generated_dir == r / "generated"
    assert tok_home.var_dir == r / "var"
    # config: written by the user, no values
    assert tok_home.manifest == r / "config" / "tokens.toml"
    assert tok_home.settings == r / "config" / "settings.toml"
    assert tok_home.templates_dir == r / "config" / "templates"
    assert tok_home.plugins_dir == r / "config" / "plugins"
    # vault: the only place holding values
    assert tok_home.token_file("a") == r / "vault" / "a.tkn"
    assert tok_home.archive_dir("a") == r / "vault" / "archive" / "a"
    assert tok_home.staging_file("a") == r / "vault" / "staging" / "a.tkn"
    assert tok_home.backups_dir == r / "vault" / "backups"
    assert tok_home.token_backups_dir("a") == r / "vault" / "backups" / "a"
    assert tok_home.intent_file("a", "k1") == r / "vault" / "backups" / "a" / "k1.intent"
    # generated: disposable
    assert tok_home.env_zsh == r / "generated" / "env.zsh"
    assert tok_home.git_hosts == r / "generated" / "git-hosts"
    assert tok_home.bin_dir == r / "generated" / "bin"
    assert tok_home.git_helper == r / "generated" / "bin" / "git-credential-tok"
    # var: internal state
    assert tok_home.state_file("a") == r / "var" / "state" / "a.json"
    assert tok_home.global_state_file == r / "var" / "state" / "_global.json"
    assert tok_home.journal_file("a") == r / "var" / "journal" / "a.json"
    assert tok_home.lock_file("a") == r / "var" / "journal" / "a.lock"
    assert tok_home.audit_log == r / "var" / "audit.log"
    assert tok_home.jobs_log == r / "var" / "jobs.log"
    assert tok_home.jobs_lock == r / "var" / "jobs.lock"


def test_validate_name():
    assert validate_name("work_a-1") == "work_a-1"
    for bad in ["Up", "a/b", "", "a.b", "../x"]:
        with pytest.raises(InvalidName):
            validate_name(bad)


def test_ensure_repairs_wrong_directory_mode(tok_home):
    staging = tok_home.staging_file("x").parent
    staging.chmod(0o755)
    tok_home.vault_dir.chmod(0o755)
    tok_home.ensure()
    assert stat.S_IMODE(staging.stat().st_mode) == 0o700
    assert stat.S_IMODE(tok_home.vault_dir.stat().st_mode) == 0o700


def test_ensure_fixes_tkn_in_staging_and_archive(tok_home):
    arch = tok_home.archive_dir("a")
    arch.mkdir(mode=0o755)
    arch.chmod(0o755)
    staged = tok_home.staging_file("a")
    old = arch / "20260101T000000_replaced.tkn"
    for f in (staged, old):
        f.write_text("x")
        f.chmod(0o640)
    warnings = tok_home.ensure()
    assert warnings == ["fixed permissions 0640 -> 0600: vault/staging/a.tkn",
                        "fixed permissions 0640 -> 0600: vault/archive/a/20260101T000000_replaced.tkn"]
    assert stat.S_IMODE(staged.stat().st_mode) == 0o600
    assert stat.S_IMODE(old.stat().st_mode) == 0o600
    assert stat.S_IMODE(arch.stat().st_mode) == 0o700


def test_tok_home_paths_are_assembled_only_in_paths_module():
    """Every TOK_HOME path comes from a TokHome property (task 16, layout C)."""
    src = Path(tokward.__file__).parent
    pattern = re.compile(r"\.root\s*/|Path\(os\.environ\[[\"']TOK_HOME[\"']\]\)\s*/"
                         r"|os\.environ\[[\"']TOK_HOME[\"']\]\s*\+")
    offenders = [str(p.relative_to(src)) for p in src.rglob("*.py")
                 if p.name != "paths.py" and pattern.search(p.read_text())]
    assert offenders == []


def test_static_path_check_catches_env_assembly():
    pattern = re.compile(r"\.root\s*/|Path\(os\.environ\[[\"']TOK_HOME[\"']\]\)\s*/"
                         r"|os\.environ\[[\"']TOK_HOME[\"']\]\s*\+")
    assert pattern.search('x = Path(os.environ["TOK_HOME"]) / "vault"')
    assert pattern.search("x = os.environ['TOK_HOME'] + '/vault'")
    assert not pattern.search('TokHome(Path(os.environ["TOK_HOME"]))')


@pytest.mark.parametrize("value", ["rel/home", "~/custom"])
def test_tok_home_from_env_is_absolute(monkeypatch, tmp_path, value):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("TOK_HOME", value)
    root = TokHome.from_env().root
    assert root.is_absolute()
    expected = tmp_path / "rel" / "home" if value == "rel/home" else Path.home() / "custom"
    assert root == expected
