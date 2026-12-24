"""git variables inherited from the caller must not steer the git tok runs."""

import subprocess
from pathlib import Path

import pytest

from tokward import gitenv, migrate
from tokward.manifest import PluginRef
from tokward.plugins import PluginRunner

HOSTILE = {"GIT_CONFIG": "/nonexistent", "GIT_CONFIG_COUNT": "bogus",
           "GIT_COMMON_DIR": "/nonexistent", "GIT_DIR": "/nonexistent",
           "GIT_ALLOW_PROTOCOL": "ssh", "GIT_OBJECT_DIRECTORY": "/nonexistent"}


def test_clean_drops_repository_config_and_trace_variables():
    env = {**HOSTILE, "GIT_TRACE_CURL": "/tmp/x", "GIT_TRACE_REDACT": "0", "PATH": "/bin"}
    assert gitenv.clean(env) == {"PATH": "/bin"}


def test_clean_keeps_what_reaching_a_company_server_needs():
    env = {"GIT_SSL_CAINFO": "/ca.pem", "GIT_HTTP_PROXY_AUTHMETHOD": "basic",
           "GIT_PROXY_SSL_CAINFO": "/p.pem", "HTTPS_PROXY": "http://p"}
    assert gitenv.clean(env) == env


def test_clean_keeps_the_choice_of_global_config():
    env = {"GIT_CONFIG_GLOBAL": "/g", "GIT_CONFIG_NOSYSTEM": "1"}
    assert gitenv.clean(env) == env


@pytest.mark.parametrize("var", sorted(HOSTILE))
def test_check_ignores_inherited_git_variables(tok_home, tmp_path, monkeypatch, var):
    repo = tmp_path / "r.git"
    subprocess.run(["git", "init", "--bare", "-q", str(repo)], check=True)
    monkeypatch.setenv(var, HOSTILE[var])
    ref = PluginRef(plugin="git-ls-remote", args={"url": f"file://{repo}"}, timeout=30)
    res = PluginRunner(tok_home).run("check", ref, "check", token="svc", value="TOKENVALUE")
    assert res.exit_code == 0, res.data


def test_check_does_not_let_git_trace_the_token_to_a_file(tok_home, tmp_path, monkeypatch):
    bindir = tmp_path / "bin"
    bindir.mkdir()
    (bindir / "git").write_text(f"#!/bin/sh\nenv > {tmp_path}/env\n")
    (bindir / "git").chmod(0o755)
    monkeypatch.setenv("PATH", f"{bindir}:/usr/bin:/bin")
    monkeypatch.setenv("GIT_TRACE_CURL", str(tmp_path / "trace"))
    monkeypatch.setenv("GIT_TRACE_REDACT", "0")
    ref = PluginRef(plugin="git-ls-remote", args={"url": "https://example.test/x"}, timeout=30)
    PluginRunner(tok_home).run("check", ref, "check", token="svc", value="TOKENVALUE")
    assert "GIT_TRACE" not in (tmp_path / "env").read_text()


@pytest.mark.parametrize("var", ["GIT_CONFIG", "GIT_CONFIG_COUNT", "GIT_COMMON_DIR"])
def test_git_helper_expose_ignores_inherited_git_variables(tok_home, monkeypatch, var):
    tok_home.manifest.write_text(
        '[tokens.svc]\n[[tokens.svc.expose]]\nplugin = "git-helper"\n'
        'host = "example.test"\nusername = "u"\n')
    tok_home.token_file("svc").write_text("v")
    monkeypatch.setenv(var, HOSTILE[var])
    ref = PluginRef("git-helper", {"host": "example.test", "username": "u"})
    runner = PluginRunner(tok_home)
    assert runner.run("expose", ref, "apply", token="svc").data["state"] == "ok"
    assert runner.run("expose", ref, "status", token="svc").data["state"] == "ok"


def test_migrate_reads_gitconfig_despite_inherited_git_variables(tmp_path, monkeypatch):
    path = tmp_path / "gc"
    path.write_text('[credential "https://h.test"]\n\thelper = x\n')
    monkeypatch.setenv("GIT_CONFIG", "/nonexistent")
    monkeypatch.setenv("GIT_CONFIG_COUNT", "bogus")
    assert migrate._helper_keys(Path(path)) == ["credential.https://h.test.helper"]
