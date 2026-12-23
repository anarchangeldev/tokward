import os
import subprocess
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from tokward.manifest import PluginRef
from tokward.plugins import PluginRunner

GOOD = "GOOD"


class _Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        auth = self.headers.get("Authorization")
        code = 200 if auth == f"Bearer {GOOD}" else 401
        self.send_response(code)
        self.end_headers()

    def log_message(self, *a):
        pass


@pytest.fixture
def server():
    srv = HTTPServer(("127.0.0.1", 0), _Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_address[1]}/"
    srv.shutdown()


def run(tok_home, plugin, args, value):
    ref = PluginRef(plugin=plugin, args=args, timeout=30)
    return PluginRunner(tok_home).run("check", ref, "check", token="svc", value=value)


def test_http_status_valid_invalid_unreachable(tok_home, server):
    good = run(tok_home, "http-status", {"url": server}, GOOD)
    assert good.exit_code == 0 and good.data["valid"] is True
    bad = run(tok_home, "http-status", {"url": server}, "BAD")
    assert bad.exit_code == 1 and bad.data["valid"] is False
    other = run(tok_home, "http-status", {"url": server, "ok_status": "204"}, GOOD)
    assert other.exit_code == 2  # 200 is neither ok nor invalid here
    dead = run(tok_home, "http-status", {"url": "http://127.0.0.1:1/"}, GOOD)
    assert dead.exit_code == 2


def test_http_status_no_value_in_message(tok_home, server):
    res = run(tok_home, "http-status", {"url": server}, "BAD")
    assert "BAD" not in str(res.data)


def _fake_git(tmp_path, monkeypatch, body):
    bindir = tmp_path / "fakebin"
    bindir.mkdir()
    git = bindir / "git"
    git.write_text("#!/bin/sh\n" + body + "\n")
    git.chmod(0o755)
    monkeypatch.setenv("PATH", f"{bindir}:{os.environ['PATH']}")
    return bindir


def test_git_ls_remote_valid_on_local_repo(tok_home, tmp_path):
    repo = tmp_path / "r.git"
    subprocess.run(["git", "init", "--bare", "-q", str(repo)], check=True)
    res = run(tok_home, "git-ls-remote", {"url": f"file://{repo}"}, "TOKENVALUE")
    assert res.exit_code == 0 and res.data["valid"] is True


def test_git_ls_remote_auth_failure_is_invalid(tok_home, tmp_path, monkeypatch):
    _fake_git(tmp_path, monkeypatch, "echo 'fatal: Authentication failed for x' >&2; exit 128")
    res = run(tok_home, "git-ls-remote", {"url": "https://example.test/x.git"}, "TOKENVALUE")
    assert res.exit_code == 1 and res.data["valid"] is False


def test_git_ls_remote_other_failure_is_unverifiable(tok_home, tmp_path, monkeypatch):
    _fake_git(tmp_path, monkeypatch, "echo 'fatal: unable to access: timeout' >&2; exit 128")
    res = run(tok_home, "git-ls-remote", {"url": "https://example.test/x.git"}, "TOKENVALUE")
    assert res.exit_code == 2


def test_git_ls_remote_never_puts_token_in_argv(tok_home, tmp_path, monkeypatch):
    out = tmp_path / "seen"
    _fake_git(tmp_path, monkeypatch,
              f'echo "$@" > {out}.argv\n'
              f'"$GIT_ASKPASS" Password > {out}.pass\n'
              f'"$GIT_ASKPASS" Username > {out}.user\n'
              f'env > {out}.env\n'
              f'(stat -f %Lp "$GIT_ASKPASS" || stat -c %a "$GIT_ASKPASS") > {out}.mode 2>/dev/null')
    res = run(tok_home, "git-ls-remote", {"url": "https://example.test/x.git"}, "SECRETVALUE9")
    assert res.exit_code == 0
    assert "SECRETVALUE9" not in (tmp_path / "seen.argv").read_text()
    assert (tmp_path / "seen.pass").read_text() == "SECRETVALUE9"
    assert (tmp_path / "seen.user").read_text() == "x-token-auth"
    assert (tmp_path / "seen.mode").read_text().strip() == "700"
    env = dict(line.split("=", 1) for line in (tmp_path / "seen.env").read_text().splitlines()
               if "=" in line)
    assert env["GIT_CONFIG_GLOBAL"] == "/dev/null" and env["GIT_CONFIG_NOSYSTEM"] == "1"
    assert env["GIT_TERMINAL_PROMPT"] == "0" and env["SSH_ASKPASS"] == env["GIT_ASKPASS"]
    assert "BatchMode=yes" in env["GIT_SSH_COMMAND"]
    assert not os.path.exists(env["GIT_ASKPASS"])  # removed afterwards
    assert not os.path.exists(os.path.dirname(env["GIT_ASKPASS"]))


def test_git_ls_remote_network_error_is_unverifiable(tok_home):
    res = run(tok_home, "git-ls-remote", {"url": "https://nonexistent.invalid/x.git"}, "TOKENVALUE")
    assert res.exit_code == 2


def test_git_ls_remote_url_digits_in_non_auth_error_are_unverifiable(tok_home, tmp_path, monkeypatch):
    _fake_git(tmp_path, monkeypatch,
              "echo \"fatal: unable to access 'https://host/repo-401.git/': Could not resolve host\" >&2; exit 128")
    res = run(tok_home, "git-ls-remote", {"url": "https://host/repo-401.git"}, "TOKENVALUE")
    assert res.exit_code == 2


def test_git_ls_remote_http_403_is_invalid(tok_home, tmp_path, monkeypatch):
    _fake_git(tmp_path, monkeypatch,
              "echo \"fatal: unable to access 'https://h/x.git/': The requested URL returned error: 403\" >&2; exit 128")
    assert run(tok_home, "git-ls-remote", {"url": "https://h/x.git"}, "TOKENVALUE").exit_code == 1


def test_git_ls_remote_ignores_local_repo_config(tok_home, tmp_path, monkeypatch):
    repo = tmp_path / "work"
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    marker = tmp_path / "marker"
    helper = tmp_path / "helper.sh"
    helper.write_text(f"#!/bin/sh\ntouch {marker}\n")
    helper.chmod(0o755)
    subprocess.run(["git", "-C", str(repo), "config", "credential.helper", str(helper)], check=True)
    bare = tmp_path / "r.git"
    subprocess.run(["git", "init", "--bare", "-q", str(bare)], check=True)
    monkeypatch.chdir(repo)
    monkeypatch.setenv("GIT_DIR", str(repo / ".git"))
    res = run(tok_home, "git-ls-remote", {"url": f"file://{bare}"}, "TOKENVALUE")
    assert res.exit_code == 0 and not marker.exists()


def test_git_ls_remote_child_cwd_and_env_are_isolated(tok_home, tmp_path, monkeypatch):
    repo = tmp_path / "work"
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    out = tmp_path / "seen"
    _fake_git(tmp_path, monkeypatch, f'pwd -P > {out}.pwd\nenv > {out}.env')
    monkeypatch.chdir(repo)
    monkeypatch.setenv("GIT_DIR", str(repo / ".git"))
    monkeypatch.setenv("GIT_CONFIG_COUNT", "1")
    monkeypatch.setenv("GIT_CONFIG_KEY_0", "credential.helper")
    monkeypatch.setenv("GIT_CONFIG_VALUE_0", "x")
    monkeypatch.setenv("GIT_CONFIG_PARAMETERS", "'credential.helper=x'")
    res = run(tok_home, "git-ls-remote", {"url": "https://example.test/x.git"}, "TOKENVALUE")
    assert res.exit_code == 0
    cwd = (tmp_path / "seen.pwd").read_text().strip()
    assert not cwd.startswith(str(repo.resolve()))
    env = dict(line.split("=", 1) for line in (tmp_path / "seen.env").read_text().splitlines()
               if "=" in line)
    for var in ("GIT_DIR", "GIT_CONFIG_COUNT", "GIT_CONFIG_KEY_0", "GIT_CONFIG_VALUE_0",
                "GIT_CONFIG_PARAMETERS"):
        assert var not in env
    assert env["LC_ALL"] == "C"
