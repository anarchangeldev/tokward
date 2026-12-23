import os
import subprocess
from pathlib import Path

import pytest

from tokward.builtin.expose.git_helper import helper_value
from tokward.manifest import Manifest, PluginRef
from tokward.paths import TokHome
from tokward.plugins import PluginRunner

HELPER_SRC = Path(__file__).parent.parent / "src" / "tokward" / "data" / "git-credential-tok"
V = "s3cr3t-value"
STDIN = "protocol=https\nhost=example.test\n\n"


def write_manifest(home, tokens):
    """tokens: {name: [(host, user), ...]}"""
    out = []
    for name, exposes in tokens.items():
        out.append(f'[tokens.{name}]\n')
        for host, user in exposes:
            out.append(f'[[tokens.{name}.expose]]\nplugin = "git-helper"\nhost = "{host}"\nusername = "{user}"\n')
    home.manifest.write_text("\n".join(out))
    for name in tokens:
        home.token_file(name).write_text(V)
        home.token_file(name).chmod(0o600)


def ref(host="example.test", user="u"):
    return PluginRef("git-helper", {"host": host, "username": user})


def run_op(home, op, r=None, token="svc", **extra):
    return PluginRunner(home).run("expose", r or ref(), op, token=token, extra_env=extra or None)


def setup_helper(root, host="example.test", user="u", content=V):
    """Lay out generated/bin/git-credential-tok, generated/git-hosts and vault/svc.tkn."""
    home = TokHome(root)
    home.ensure()
    helper = home.git_helper
    helper.write_bytes(HELPER_SRC.read_bytes())
    helper.chmod(0o755)
    tkn = home.token_file("svc")
    tkn.write_text(content)
    home.git_hosts.write_text(f"{host}\t{user}\t{tkn}\n")
    return helper, tkn


def run_helper(helper, stdin=STDIN, op="get", env=None):
    return subprocess.run(["/bin/sh", str(helper), op], input=stdin, capture_output=True, text=True,
                          env=env or {"PATH": "/usr/bin:/bin", "HOME": "/nonexistent"})


def test_helper_returns_credentials_for_known_host(tmp_path):
    helper, _ = setup_helper(tmp_path / "t")
    r = run_helper(helper)
    assert r.returncode == 0
    assert r.stdout == f"username=u\npassword={V}\n"


def test_helper_strips_port_and_ignores_other_ops(tmp_path):
    helper, _ = setup_helper(tmp_path / "t")
    r = run_helper(helper, "protocol=https\nhost=example.test:8443\n\n")
    assert r.stdout == f"username=u\npassword={V}\n"
    assert run_helper(helper, op="store").stdout == ""
    assert run_helper(helper, op="erase").stdout == ""


def test_helper_silent_for_foreign_host_http_and_missing_file(tmp_path):
    helper, tkn = setup_helper(tmp_path / "t")
    for stdin in ("protocol=https\nhost=other.test\n\n", "protocol=http\nhost=example.test\n\n", ""):
        r = run_helper(helper, stdin)
        assert (r.returncode, r.stdout) == (0, "")
    tkn.unlink()
    r = run_helper(helper)
    assert (r.returncode, r.stdout) == (0, "")
    TokHome(tmp_path / "t").git_hosts.unlink()
    r = run_helper(helper)
    assert (r.returncode, r.stdout) == (0, "")


def test_helper_works_with_space_and_apostrophe_in_tok_home(tmp_path):
    helper, _ = setup_helper(tmp_path / "to k's" / "tokens")
    r = run_helper(helper)
    assert r.returncode == 0
    assert r.stdout == f"username=u\npassword={V}\n"


def test_helper_does_not_invoke_python(tmp_path):
    helper, _ = setup_helper(tmp_path / "t")
    r = run_helper(helper, env={"PATH": "/usr/bin:/bin", "HOME": str(tmp_path)})
    assert r.stdout == f"username=u\npassword={V}\n"
    text = HELPER_SRC.read_text()
    assert "python" not in text.lower()
    assert "tok " not in text
    assert text.startswith("#!/bin/sh\n")


def test_apply_sets_gitconfig_and_status_ok_then_remove(tok_home):
    write_manifest(tok_home, {"svc": [("example.test", "u")]})
    res = run_op(tok_home, "apply")
    assert res.exit_code == 0, res.data
    helper = tok_home.bin_dir / "git-credential-tok"
    assert os.access(helper, os.X_OK) and (helper.stat().st_mode & 0o777) == 0o755
    assert (tok_home.git_hosts.stat().st_mode & 0o777) == 0o600
    assert tok_home.git_hosts.read_text() == f"example.test\tu\t{tok_home.token_file('svc')}\n"
    got = subprocess.run(["git", "config", "--global", "--get-all", "credential.https://example.test.helper"],
                         capture_output=True, text=True).stdout.splitlines()
    assert got == ["", helper_value(helper)]
    assert run_op(tok_home, "apply").exit_code == 0  # idempotent
    assert run_op(tok_home, "status").data["state"] == "ok"
    res = run_op(tok_home, "remove", TOK_REMOVING="1")
    assert res.exit_code == 0, res.data
    assert tok_home.git_hosts.read_text() == ""
    assert run_op(tok_home, "status").data["state"] == "missing"
    left = subprocess.run(["git", "config", "--global", "--get-all", "credential.https://example.test.helper"],
                          capture_output=True, text=True)
    assert left.stdout == ""


def test_status_missing_when_gitconfig_drifted(tok_home):
    write_manifest(tok_home, {"svc": [("example.test", "u")]})
    run_op(tok_home, "apply")
    subprocess.run(["git", "config", "--global", "--unset-all", "credential.https://example.test.helper"])
    res = run_op(tok_home, "status")
    assert res.data["state"] == "missing" and "gitconfig" in res.data["message"]


def test_conflicting_hosts_on_two_tokens_fail(tok_home):
    write_manifest(tok_home, {"a": [("example.test", "u")], "b": [("example.test", "v")]})
    res = run_op(tok_home, "apply", token="a")
    assert res.exit_code == 1 and "example.test" in res.data["message"]


def test_regenerate_covers_all_tokens_and_skip(tok_home):
    from tokward.expose import regenerate_git_hosts, skip_key
    from tokward.manifest import expose_id
    write_manifest(tok_home, {"a": [("h1.test", "u1")], "b": [("h2.test", "u2")]})
    m = Manifest.load(tok_home.manifest)
    regenerate_git_hosts(tok_home, m)
    assert tok_home.git_hosts.read_text().splitlines() == [
        f"h1.test\tu1\t{tok_home.token_file('a')}", f"h2.test\tu2\t{tok_home.token_file('b')}"]
    regenerate_git_hosts(tok_home, m, skip=skip_key("a", expose_id(m.tokens["a"].expose[0])))
    assert tok_home.git_hosts.read_text().splitlines() == [f"h2.test\tu2\t{tok_home.token_file('b')}"]


def test_describe_is_live(tok_home):
    assert run_op(tok_home, "describe").data == {"kind": "live"}


def test_git_credential_fill_end_to_end(tok_home, tmp_path):
    write_manifest(tok_home, {"svc": [("example.test", "u")]})
    tok_home.token_file("svc").write_text(V)
    assert run_op(tok_home, "apply").exit_code == 0
    cwd = tmp_path / "cwd"
    cwd.mkdir()
    env = {"PATH": os.environ["PATH"], "HOME": os.environ["HOME"],
           "GIT_CONFIG_GLOBAL": os.environ["GIT_CONFIG_GLOBAL"],
           "GIT_CONFIG_NOSYSTEM": "1", "GIT_TERMINAL_PROMPT": "0"}
    r = subprocess.run(["git", "credential", "fill"], input=STDIN, capture_output=True, text=True,
                       cwd=cwd, env=env)
    assert r.returncode == 0, r.stderr
    assert f"password={V}" in r.stdout and "username=u" in r.stdout


def test_git_credential_fill_with_space_and_apostrophe_in_tok_home(tmp_path, monkeypatch):
    monkeypatch.setenv("TOK_HOME", str(tmp_path / "to k's" / "tokens"))
    home = TokHome.from_env()
    home.ensure()
    write_manifest(home, {"svc": [("example.test", "u")]})
    assert run_op(home, "apply").exit_code == 0
    assert run_op(home, "status").data["state"] == "ok"
    cwd = tmp_path / "cwd"
    cwd.mkdir()
    env = {"PATH": os.environ["PATH"], "HOME": os.environ["HOME"],
           "GIT_CONFIG_GLOBAL": os.environ["GIT_CONFIG_GLOBAL"],
           "GIT_CONFIG_NOSYSTEM": "1", "GIT_TERMINAL_PROMPT": "0"}
    r = subprocess.run(["git", "credential", "fill"], input=STDIN, capture_output=True, text=True,
                       cwd=cwd, env=env)
    assert r.returncode == 0, r.stderr
    assert f"password={V}" in r.stdout


def test_bare_path_entry_is_not_ok_and_apply_rewrites(tok_home):
    write_manifest(tok_home, {"svc": [("example.test", "u")]})
    run_op(tok_home, "apply")
    key = "credential.https://example.test.helper"
    subprocess.run(["git", "config", "--global", "--unset-all", key])
    for v in ("", str(tok_home.bin_dir / "git-credential-tok")):
        subprocess.run(["git", "config", "--global", "--add", key, v])
    assert run_op(tok_home, "status").data["state"] == "missing"
    run_op(tok_home, "apply")
    assert run_op(tok_home, "status").data["state"] == "ok"
