"""config/settings.toml: global settings, defaults = the behaviour before it existed."""

import os
import plistlib
from datetime import datetime, timedelta
from pathlib import Path

import pytest
from fakeplugins import make_plugin
from typer.testing import CliRunner

from tokward import cli as cli_module
from tokward import clipboard, expose, jobs
from tokward.cli import app
from tokward.context import Ctx
from tokward.manifest import Manifest, PluginRef, TokenSpec
from tokward.settings import Settings, SettingsError

V = "TESTVALUE_abcdefghij0123"


@pytest.fixture
def cli():
    runner = CliRunner()
    return lambda *a, input=None: runner.invoke(app, list(a), input=input)


def write_settings(home, text):
    home.settings.parent.mkdir(parents=True, exist_ok=True)
    home.settings.write_text(text)


def test_missing_file_means_todays_defaults(tok_home):
    s = Settings.load(tok_home)
    assert s.warn_days == [14, 7, 3, 1]
    assert s.plugin_timeout == 30
    assert s.clipboard_clear_seconds == 30
    assert (s.jobs_hour, s.jobs_minute) == (9, 0)
    assert s.unverifiable_after_days == 3
    assert s.run_mask == "tty-auto"
    assert s.notify == [PluginRef("macos", {})]
    assert s.agent_markers == {"CLAUDECODE": "claude"}
    assert s == Settings()


def test_every_key_can_be_overridden(tok_home):
    write_settings(tok_home, """
[defaults]
warn_days = [30, 5]
plugin_timeout = 45
clipboard_clear_seconds = 12

[jobs]
hour = 7
minute = 30
unverifiable_after_days = 5

[run]
mask = "on"

[[notify]]
plugin = "command"
command = "logger"

[agents.env_markers]
AIDER = "aider"
""")
    s = Settings.load(tok_home)
    assert s.warn_days == [30, 5]
    assert s.plugin_timeout == 45
    assert s.clipboard_clear_seconds == 12
    assert (s.jobs_hour, s.jobs_minute) == (7, 30)
    assert s.unverifiable_after_days == 5
    assert s.run_mask == "on"
    assert s.notify == [PluginRef("command", {"command": "logger"}, 45)]
    assert s.agent_markers == {"AIDER": "aider"}


@pytest.mark.parametrize(("text", "line", "words"), [
    ("[defaults]\nwarn_days = [0]\n", 2, "warn_days"),
    ("[defaults]\nplugin_timeout = -1\n", 2, "plugin_timeout"),
    ("[defaults]\nclipboard_clear_seconds = \"soon\"\n", 2, "clipboard_clear_seconds"),
    ("[jobs]\nhour = 24\n", 2, "hour"),
    ("[jobs]\n\nminute = 60\n", 3, "minute"),
    ("[jobs]\nunverifiable_after_days = 0\n", 2, "unverifiable_after_days"),
    ("[run]\nmask = \"sometimes\"\n", 2, "mask"),
    ("[defaults\n", 1, ""),
    ("notify = 3\n", 1, "notify"),
    ("[agents]\nenv_markers = 3\n", 2, "env_markers"),
])
def test_invalid_file_is_a_clear_error_with_the_line(tok_home, text, line, words):
    write_settings(tok_home, text)
    with pytest.raises(SettingsError) as exc:
        Settings.load(tok_home)
    assert exc.value.line == line
    assert f"config/settings.toml:{line}: " in str(exc.value)  # names the file
    assert words in str(exc.value)


def test_invalid_settings_stop_commands_with_the_message(cli, tok_home):
    write_settings(tok_home, "[run]\nmask = \"sometimes\"\n")
    r = cli("list")
    assert r.exit_code == 1
    assert "settings.toml:2" in r.output


# ---- manifest defaults ---------------------------------------------------------------------


def test_manifest_token_defaults_come_from_settings(tok_home):
    write_settings(tok_home, "[defaults]\nwarn_days = [10, 2]\nplugin_timeout = 60\n")
    tok_home.manifest.write_text('[tokens.a]\ncheck = { plugin = "x" }\n'
                                 '[[tokens.a.expose]]\nplugin = "y"\n'
                                 '[tokens.b]\nwarn_days = [1]\n'
                                 'check = { plugin = "x", timeout = 5 }\n')
    m = Manifest.load(tok_home.manifest, Settings.load(tok_home))
    assert m.tokens["a"].warn_days == [10, 2]
    assert m.tokens["a"].check.timeout == 60 and m.tokens["a"].expose[0].timeout == 60
    assert m.tokens["b"].warn_days == [1] and m.tokens["b"].check.timeout == 5


def test_add_token_does_not_write_settings_defaults(tok_home):
    write_settings(tok_home, "[defaults]\nwarn_days = [10, 2]\nplugin_timeout = 60\n")
    m = Manifest.load(tok_home.manifest, Settings.load(tok_home))
    m.add_token(TokenSpec(name="a", check=PluginRef("x", {}, 60)))
    m.add_token(TokenSpec(name="b", warn_days=[14, 7, 3, 1], check=PluginRef("x", {}, 30)))
    text = m._doc.as_string()
    a, b = text.split("[tokens.b]")
    assert "warn_days" not in a and "timeout" not in a
    assert "warn_days = [14, 7, 3, 1]" in b and "timeout = 30" in b
    assert m.tokens["a"].warn_days == [10, 2]


def test_expose_add_uses_settings_timeout(cli, tok_home):
    write_settings(tok_home, "[defaults]\nplugin_timeout = 60\n")
    assert cli("add", "svc", "--stdin", input=V + "\n").exit_code == 0
    r = cli("expose", "add", "svc", "manual-note", "where=somewhere")
    assert r.exit_code == 0, r.output
    assert "timeout" not in tok_home.manifest.read_text()
    assert Ctx.load().manifest.tokens["svc"].expose[0].timeout == 60


# ---- notify and agents: settings first, tokens.toml deprecated -----------------------------


def test_notify_and_markers_from_settings(tok_home):
    write_settings(tok_home, '[[notify]]\nplugin = "rec"\n[agents.env_markers]\nAIDER = "aider"\n')
    ctx = Ctx.load()
    assert ctx.manifest.notify == [PluginRef("rec", {})]
    assert ctx.manifest.agent_markers == {"AIDER": "aider"}
    assert ctx.warnings == [] and ctx.config_warnings == []
    assert "AIDER" in expose.render_env_zsh(ctx.home, ctx.manifest)


def test_tokens_toml_notify_and_agents_still_work_but_warn(cli, tok_home):
    tok_home.manifest.write_text('[[notify]]\nplugin = "rec"\n'
                                 '[agents.env_markers]\nAIDER = "aider"\n')
    ctx = Ctx.load()
    assert ctx.manifest.notify == [PluginRef("rec", {})]
    assert ctx.manifest.agent_markers == {"AIDER": "aider"}
    assert ctx.warnings == [] and len(ctx.config_warnings) == 2
    assert all("settings.toml" in w and "\n" not in w for w in ctx.config_warnings)
    # shown by 'tok status' and 'tok setup' (also --check), not by every command
    for args in (["status"], ["setup", "--check"]):
        r = cli(*args)
        assert "[notify]" in r.stderr and "[agents]" in r.stderr and "settings.toml" in r.stderr
    r = cli("list")
    assert r.exit_code == 0 and "settings.toml" not in r.stderr


def test_settings_win_over_tokens_toml(tok_home):
    tok_home.manifest.write_text('[[notify]]\nplugin = "old"\n[agents.env_markers]\nOLD = "o"\n')
    write_settings(tok_home, '[[notify]]\nplugin = "new"\n[agents.env_markers]\nNEW = "n"\n')
    ctx = Ctx.load()
    assert ctx.manifest.notify == [PluginRef("new", {})]
    assert ctx.manifest.agent_markers == {"NEW": "n"}
    assert len(ctx.config_warnings) == 2 and all("ignored" in w for w in ctx.config_warnings)


def test_env_file_plugin_uses_settings_markers(tok_home):
    from tokward.plugins import PluginRunner
    write_settings(tok_home, '[agents.env_markers]\nAIDER = "aider"\n')
    tok_home.manifest.write_text('[tokens.svc]\n[[tokens.svc.expose]]\nplugin = "env-file"\n'
                                 'var = "SVC_TOKEN"\n')
    res = PluginRunner(tok_home).run("expose", PluginRef("env-file", {"var": "SVC_TOKEN"}),
                                     "apply", token="svc")
    assert res.exit_code == 0, res.data
    text = tok_home.env_zsh.read_text()
    assert "AIDER" in text and "CLAUDECODE" not in text


# ---- clipboard, jobs, run ------------------------------------------------------------------


def test_clipboard_delay_from_settings_env_overrides(tok_home, monkeypatch):
    write_settings(tok_home, "[defaults]\nclipboard_clear_seconds = 12\n")
    monkeypatch.delenv("TOK_CLIP_DELAY", raising=False)
    assert clipboard.clear_delay(Settings.load(tok_home).clipboard_clear_seconds) == 12
    assert clipboard.clear_delay() == 30
    monkeypatch.setenv("TOK_CLIP_DELAY", "2")
    assert clipboard.clear_delay(12) == 2


@pytest.fixture
def fake_tok(tmp_path, monkeypatch):
    bin_dir = tmp_path / "tokbin"
    bin_dir.mkdir()
    tok = bin_dir / "tok"
    tok.write_text("#!/bin/sh\nexit 0\n")
    tok.chmod(0o755)
    monkeypatch.setenv("PATH", f"{bin_dir}:/usr/bin:/bin")
    return tok


def _plist():
    return plistlib.loads((Path(os.environ["TOK_LAUNCHAGENTS_DIR"])
                           / f"{jobs.LABEL}.plist").read_bytes())


def test_jobs_time_from_settings_and_installed_compares_it(cli, tok_home, fake_tok):
    assert cli("jobs", "install").exit_code == 0
    assert _plist()["StartCalendarInterval"] == {"Hour": 9, "Minute": 0}
    assert jobs.installed(tok_home, Settings.load(tok_home))
    write_settings(tok_home, "[jobs]\nhour = 7\nminute = 30\n")
    assert not jobs.installed(tok_home, Settings.load(tok_home))
    assert cli("jobs", "install").exit_code == 0
    assert _plist()["StartCalendarInterval"] == {"Hour": 7, "Minute": 30}
    assert jobs.installed(tok_home, Settings.load(tok_home))


def test_jobs_installed_compares_tok_home(cli, tok_home, fake_tok, tmp_path):
    from tokward.paths import TokHome
    assert cli("jobs", "install").exit_code == 0
    assert _plist()["EnvironmentVariables"] == {"TOK_HOME": str(tok_home.root)}
    assert jobs.installed(tok_home, Settings())
    assert not jobs.installed(TokHome(tmp_path / "elsewhere"), Settings())


def test_unverifiable_after_days_from_settings(cli, tok_home, tmp_path):
    write_settings(tok_home, '[jobs]\nunverifiable_after_days = 1\n[[notify]]\nplugin = "rec"\n')
    out = tmp_path / "notices.jsonl"
    make_plugin(tok_home, "notify", "rec", f"cat >> {out}; echo >> {out}; echo '{{}}'")
    make_plugin(tok_home, "check", "vpn", 'cat >/dev/null; echo \'{"message": "vpn"}\'; exit 2')
    assert cli("add", "u", "--stdin", input=V + "\n").exit_code == 0
    with tok_home.manifest.open("a") as f:
        f.write('check = { plugin = "vpn" }\n')
    now = datetime.now().astimezone()
    assert jobs.run_due(Ctx.load(), now) == []
    assert [n.level for n in jobs.run_due(Ctx.load(), now + timedelta(days=1))] == ["warning"]


@pytest.mark.parametrize(("mask", "tty", "masked"), [
    ("tty-auto", False, True), ("tty-auto", True, False),
    ("on", True, True), ("on", False, True),
    ("off", False, False), ("off", True, False),
])
def test_run_mask_setting(cli, tok_home, monkeypatch, capfd, mask, tty, masked):
    write_settings(tok_home, f'[run]\nmask = "{mask}"\n')
    monkeypatch.setattr(cli_module, "_stdout_is_tty", lambda: tty)
    assert cli("add", "svc", "--stdin", input=V + "\n").exit_code == 0
    r = cli("run", "svc", "--", "sh", "-c", "echo $TOK_SVC")
    assert r.exit_code == 0, r.output
    passed_through = capfd.readouterr().out  # unmasked: the child writes to the real stdout
    if masked:
        assert "***" in r.stdout and V not in r.stdout + passed_through
    else:
        assert "***" not in r.stdout and V in passed_through
    assert ("not masked" in r.stderr) is (mask == "tty-auto" and tty)



@pytest.mark.parametrize("text", ['[run]\nmaks = "on"\n', '[colours]\nx = 1\n',
                                  'future = true\n'])
def test_unknown_keys_warn_instead_of_failing(cli, tok_home, text):
    """config/ may come from a newer tok: unknown keys are a warning, bad values an error."""
    write_settings(tok_home, text + '[run]\nmask = "on"\n' if "[run]" not in text else text)
    s = Settings.load(tok_home)
    assert len(s.warnings) == 1 and "settings.toml:" in s.warnings[0]
    assert s.warnings[0].split()[0].rstrip(":").split(":")[-1].isdigit()  # names the line
    assert cli("list").exit_code == 0
    assert "unknown" in cli("status").stderr
