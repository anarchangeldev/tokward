import os
import time

import pytest
from fakeplugins import make_plugin

from tokward import authz, redact
from tokward.manifest import PluginRef
from tokward.plugins import PluginNotFound, PluginRunner


def test_user_plugin_overrides_builtin(tok_home):
    p = make_plugin(tok_home, "check", "http-status", 'echo \'{"valid": true, "message": "user"}\'')
    assert PluginRunner(tok_home).resolve("check", "http-status") == [str(p)]


def test_non_executable_user_file_is_ignored(tok_home):
    p = make_plugin(tok_home, "check", "nope", "echo {}")
    p.chmod(0o644)
    with pytest.raises(PluginNotFound):
        PluginRunner(tok_home).resolve("check", "nope")


def test_bad_plugin_names_are_not_found(tok_home):
    for name in ("../x", "a/b", "..", ""):
        with pytest.raises(PluginNotFound):
            PluginRunner(tok_home).resolve("check", name)


def test_builtin_resolution_maps_dashes(tok_home, monkeypatch):
    import importlib.util
    import sys

    seen = []
    real = importlib.util.find_spec

    def fake(name, *a):
        seen.append(name)
        return object() if name == "tokward.builtin.check.git_ls_remote" else real(name, *a)

    monkeypatch.setattr(importlib.util, "find_spec", fake)
    argv = PluginRunner(tok_home).resolve("check", "git-ls-remote")
    assert argv == [sys.executable, "-I", "-m", "tokward.builtin.check.git_ls_remote"]


def test_args_env_and_value_on_stdin_only(tok_home, tmp_path):
    out = tmp_path / "seen"
    make_plugin(tok_home, "check", "spy", f'env > "{out}.env"; echo "$@" > "{out}.argv"; cat > "{out}.stdin"; echo "{{}}"')
    r = PluginRunner(tok_home).run("check", PluginRef("spy", {"url": "u", "my-key": 3}), "check",
                                   token="t", value="SECRETVALUE123", fingerprint="fp")
    assert r.ok and (tmp_path / "seen.stdin").read_text() == "SECRETVALUE123"
    env = (tmp_path / "seen.env").read_text()
    assert "TOK_ARG_URL=u" in env and "TOK_ARG_MY_KEY=3" in env and "TOK_NAME=t" in env
    assert "TOK_FINGERPRINT=fp" in env and "TOK_RECORDED={}" in env and "TOK_HOME=" in env
    assert "SECRETVALUE123" not in env and "SECRETVALUE123" not in (tmp_path / "seen.argv").read_text()
    assert (tmp_path / "seen.argv").read_text().strip() == "check"


def test_stdin_json_recorded_and_extra_env(tok_home, tmp_path):
    out = tmp_path / "seen"
    make_plugin(tok_home, "expose", "spy", f'env > "{out}.env"; cat > "{out}.stdin"; echo "{{}}"')
    PluginRunner(tok_home).run("expose", PluginRef("spy", {"l": [1, 2]}), "apply", token="t",
                               stdin_json={"a": 1}, recorded={"k": "v"}, extra_env={"X_Y": "z"})
    env = (tmp_path / "seen.env").read_text()
    assert (tmp_path / "seen.stdin").read_text() == '{"a": 1}'
    assert 'TOK_ARG_L=[1, 2]' in env and 'TOK_RECORDED={"k": "v"}' in env and "X_Y=z" in env


def test_value_trailing_newline_stripped(tok_home, tmp_path):
    out = tmp_path / "stdin"
    make_plugin(tok_home, "check", "nl", f'cat > "{out}"; echo "{{}}"')
    PluginRunner(tok_home).run("check", PluginRef("nl", {}), "check", token="t", value="abc\n")
    assert out.read_text() == "abc"


def test_exit_codes_and_invalid_json(tok_home):
    make_plugin(tok_home, "check", "one", 'echo \'{"valid": false, "message": "bad"}\'; exit 1')
    make_plugin(tok_home, "check", "seven", 'echo \'{}\'; exit 7')
    make_plugin(tok_home, "check", "junk", 'echo "not json"')
    make_plugin(tok_home, "check", "list", 'echo "[1]"')
    run = PluginRunner(tok_home).run
    r = run("check", PluginRef("one", {}), "check", token="t")
    assert r.exit_code == 1 and not r.ok and r.message == "bad" and r.data["valid"] is False
    assert run("check", PluginRef("seven", {}), "check", token="t").exit_code == 2
    for n in ("junk", "list"):
        r = run("check", PluginRef(n, {}), "check", token="t")
        assert r.exit_code == 2 and r.message == "invalid JSON from plugin"


def test_timeout_kills_process_group(tok_home, tmp_path):
    make_plugin(tok_home, "check", "slow", f'sleep 30 & echo $! > "{tmp_path}/child"; wait')
    r = PluginRunner(tok_home).run("check", PluginRef("slow", {}, timeout=1), "check", token="t")
    assert r.timed_out and r.exit_code == 2 and r.message == "timed out after 1s"
    child = int((tmp_path / "child").read_text())
    time.sleep(0.2)
    with pytest.raises(ProcessLookupError):
        os.kill(child, 0)


def test_stderr_is_redacted(tok_home):
    make_plugin(tok_home, "check", "leaky", 'v=$(cat); echo "token=$v" >&2; echo "{}"')
    r = PluginRunner(tok_home).run("check", PluginRef("leaky", {}), "check", token="t", value="SECRETVALUE123")
    assert "SECRETVALUE123" not in r.stderr and "***" in r.stderr


def test_value_passing_goes_through_authorize(tok_home, monkeypatch):
    monkeypatch.setattr(authz, "authorize", lambda *a: (_ for _ in ()).throw(authz.Denied("no")))
    make_plugin(tok_home, "check", "ok", 'echo "{}"')
    with pytest.raises(authz.Denied):
        PluginRunner(tok_home).run("check", PluginRef("ok", {}), "check", token="t", value="v")
    assert redact.redact("v") == "v"  # denied: value never registered


def test_missing_plugin(tok_home):
    with pytest.raises(PluginNotFound):
        PluginRunner(tok_home).run("check", PluginRef("ghost", {}), "check", token="t")


def test_stdout_json_is_redacted(tok_home):
    make_plugin(tok_home, "check", "echoer",
                'v=$(cat); echo "{\\"message\\": \\"bad $v\\", \\"n\\": {\\"x\\": [\\"$v\\"], \\"$v\\": 1}}"')
    r = PluginRunner(tok_home).run("check", PluginRef("echoer", {}), "check", token="t", value="SECRETVALUE123")
    assert "SECRETVALUE123" not in r.message and "SECRETVALUE123" not in str(r.data)
    assert "***" in r.message


def test_unexecutable_plugin_returns_exit_2(tok_home):
    p = tok_home.plugins_dir / "check" / "garbage"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(b"\x00\x01garbage")
    p.chmod(0o755)
    r = PluginRunner(tok_home).run("check", PluginRef("garbage", {}), "check", token="t")
    assert r.exit_code == 2


def test_stale_tok_env_not_inherited(tok_home, tmp_path, monkeypatch):
    monkeypatch.setenv("TOK_ARG_STALE", "1")
    out = tmp_path / "env"
    make_plugin(tok_home, "check", "e", f'env > "{out}"; echo "{{}}"')
    PluginRunner(tok_home).run("check", PluginRef("e", {}), "check", token="t")
    assert "TOK_ARG_STALE" not in out.read_text()


def test_value_and_stdin_json_are_exclusive(tok_home):
    make_plugin(tok_home, "check", "ok", 'echo "{}"')
    with pytest.raises(ValueError):
        PluginRunner(tok_home).run("check", PluginRef("ok", {}), "check", token="t",
                                   value="v", stdin_json={})


def test_tok_config_env_is_inherited(tok_home, tmp_path):
    out = tmp_path / "env"
    make_plugin(tok_home, "check", "e2", f'env > "{out}"; echo "{{}}"')
    PluginRunner(tok_home).run("check", PluginRef("e2", {}), "check", token="t")
    assert "TOK_ZSHRC=" in out.read_text()
