import json
import os
import plistlib
import shutil
import subprocess
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fakeplugins import make_plugin
from typer.testing import CliRunner

from tokward import jobs
from tokward.cli import app
from tokward.context import Ctx
from tokward.system import MacSystem, get_system

V = "TESTVALUE_abcdefghij0123"


@pytest.fixture
def cli():
    runner = CliRunner()
    return lambda *a, input=None: runner.invoke(app, list(a), input=input)


def add_token(cli, home, name, extra="", check_body=None):
    assert cli("add", name, "--stdin", input=V + "\n").exit_code == 0
    lines = extra
    if check_body is not None:
        make_plugin(home, "check", f"chk-{name}", check_body)
        lines += f'check = {{ plugin = "chk-{name}" }}\n'
    with home.manifest.open("a") as f:
        f.write(lines)


def notify_log(home, tmp_path):
    """Install a `rec` notify plugin that appends each notice to a file; returns the file."""
    out = tmp_path / "notices.jsonl"
    make_plugin(home, "notify", "rec", f"cat >> {out}; echo >> {out}; echo '{{}}'")
    with home.manifest.open("a") as f:
        f.write('\n[[notify]]\nplugin = "rec"\n')
    return out


def notices_in(path):
    return [json.loads(x) for x in path.read_text().splitlines() if x.strip()] if path.exists() else []


def run(now):
    return jobs.run_due(Ctx.load(), now)


def test_thresholds_merge_into_one_notice(cli, tok_home, tmp_path):
    now = datetime.now().astimezone()
    exp = (now + timedelta(days=2)).date().isoformat()
    add_token(cli, tok_home, "t", f'expires = {exp}\nwarn_days = [14, 7, 3, 1]\n')
    out = notify_log(tok_home, tmp_path)
    assert len(run(now)) == 1
    st = json.loads(tok_home.state_file("t").read_text())
    assert st["warned"][st["versions"][-1]["fingerprint"]] == [14, 7, 3]
    assert run(now) == []
    assert len(run(now + timedelta(days=1))) == 1
    sent = notices_in(out)
    assert len(sent) == 2 and sent[0]["level"] == "warning" and sent[0]["token"] == "t"
    assert V not in out.read_text()
    assert V not in tok_home.audit_log.read_text()


def test_naive_now_is_accepted(cli, tok_home, tmp_path):
    exp = (datetime.now() + timedelta(days=2)).date().isoformat()
    add_token(cli, tok_home, "t", f'expires = {exp}\nwarn_days = [3]\n')
    notify_log(tok_home, tmp_path)
    assert len(run(datetime.now())) == 1


def test_invalid_token_notified_once_per_version(cli, tok_home, tmp_path):
    now = datetime.now().astimezone()
    flag = tmp_path / "accept"  # while it exists the check accepts (so `set` is not rejected)
    add_token(cli, tok_home, "bad", check_body=(
        f'cat >/dev/null; if [ -f {flag} ]; then echo \'{{"valid": true}}\'; exit 0; fi; '
        'echo \'{"valid": false}\'; exit 1'))
    out = notify_log(tok_home, tmp_path)
    assert [n.level for n in run(now)] == ["error"]
    assert run(now + timedelta(days=1)) == []
    flag.write_text("")
    assert cli("set", "bad", "--stdin", input=V + "2\n").exit_code == 0
    flag.unlink()
    assert [n.level for n in run(now + timedelta(days=2))] == ["error"]
    assert len(notices_in(out)) == 2


def test_unverifiable_only_after_three_days(cli, tok_home, tmp_path):
    now = datetime.now().astimezone()
    add_token(cli, tok_home, "u", check_body='cat >/dev/null; echo \'{"message": "vpn"}\'; exit 2')
    notify_log(tok_home, tmp_path)
    for d in (0, 1, 2):
        assert run(now + timedelta(days=d)) == []
    assert [n.level for n in run(now + timedelta(days=3))] == ["warning"]
    assert run(now + timedelta(days=4)) == []


def _set_since(home, name, since_local):
    st = json.loads(home.state_file(name).read_text())
    st["unverifiable_since"] = since_local.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    home.state_file(name).write_text(json.dumps(st))


def test_unverifiable_counts_calendar_days_not_hours(cli, tok_home, tmp_path):
    add_token(cli, tok_home, "u", check_body='cat >/dev/null; echo \'{"message": "vpn"}\'; exit 2')
    notify_log(tok_home, tmp_path)
    run(datetime.now().astimezone())
    d = datetime(2031, 5, 10, 9, 0, 5).astimezone()
    _set_since(tok_home, "u", d)
    assert run(d.replace(day=12, hour=23, minute=59)) == []
    assert [n.level for n in run(d.replace(day=13, hour=9, minute=0, second=2))] == ["warning"]


def test_collect_error_does_not_stop_other_tokens(cli, tok_home, tmp_path, monkeypatch):
    now = datetime.now().astimezone()
    exp = (now + timedelta(days=1)).date().isoformat()
    add_token(cli, tok_home, "a", f'expires = {exp}\nwarn_days = [3]\n',
              check_body='cat >/dev/null; echo \'{"valid": true}\'')
    add_token(cli, tok_home, "b", f'expires = {exp}\nwarn_days = [3]\n')
    out = notify_log(tok_home, tmp_path)
    from tokward import checks

    def boom(ctx, name):
        raise ValueError(f"leak {V}")
    monkeypatch.setattr(checks, "run_check", boom)
    got = run(now)
    assert [n.token for n in got] == ["b"] and len(notices_in(out)) == 1
    log = tok_home.audit_log.read_text()
    assert '"error":"ValueError"' in log and V not in log


def test_expired_token_has_distinct_title(cli, tok_home, tmp_path):
    now = datetime.now().astimezone()
    exp = (now - timedelta(days=2)).date().isoformat()
    add_token(cli, tok_home, "x", f'expires = {exp}\nwarn_days = [3]\n')
    notify_log(tok_home, tmp_path)
    [n] = run(now)
    assert "expired" in n.title and "expires soon" not in n.title
    assert "expired 2 days ago" in n.message


def test_run_due_skips_when_locked(cli, tok_home, tmp_path):
    exp = (datetime.now().astimezone() + timedelta(days=1)).date().isoformat()
    add_token(cli, tok_home, "x", f'expires = {exp}\nwarn_days = [3]\n')
    out = notify_log(tok_home, tmp_path)
    lock = tok_home.jobs_lock
    with get_system().file_lock(lock):
        r = cli("jobs", "run-due")
    assert r.exit_code == 0 and "in progress" in r.stdout
    assert notices_in(out) == []


def test_stale_check_of_old_version_is_ignored(cli, tok_home, tmp_path):
    now = datetime.now().astimezone()
    flag = tmp_path / "accept"
    counter = tmp_path / "count"
    add_token(cli, tok_home, "bad", check_body=(
        f'cat >/dev/null; echo x >> {counter}; '
        f'if [ -f {flag} ]; then echo \'{{"valid": true}}\'; exit 0; fi; '
        'echo \'{"valid": false}\'; exit 1'))
    out = notify_log(tok_home, tmp_path)
    assert [n.level for n in run(now)] == ["error"]
    flag.write_text("")
    assert cli("set", "bad", "--stdin", input=V + "2\n").exit_code == 0
    n_before = len(counter.read_text().split())
    assert run(now) == []  # same day, new version: no invalid notice from the old result
    # the rotation recorded the new version's check, so it counts as today's check
    assert len(counter.read_text().split()) == n_before
    assert len(notices_in(out)) == 1


def test_check_runs_at_most_once_per_day(cli, tok_home, tmp_path):
    counter = tmp_path / "count"
    now = datetime.now().astimezone()
    add_token(cli, tok_home, "c",
              check_body=f'cat >/dev/null; echo x >> {counter}; echo \'{{"valid": true}}\'')
    run(now)
    run(now)
    assert len(counter.read_text().split()) == 1
    run(now + timedelta(days=1))
    assert len(counter.read_text().split()) == 2


def test_new_version_resets_warnings(cli, tok_home, tmp_path):
    now = datetime.now().astimezone()
    exp = (now + timedelta(days=2)).date().isoformat()
    add_token(cli, tok_home, "r", f'expires = {exp}\nwarn_days = [3]\n')
    notify_log(tok_home, tmp_path)
    assert len(run(now)) == 1
    assert run(now) == []
    assert cli("set", "r", "--stdin", "--yes", "--expires", exp, input=V + "new\n").exit_code == 0
    assert len(run(now)) == 1


def test_check_expiry_overrides_manifest(cli, tok_home, tmp_path):
    now = datetime.now().astimezone()
    far = (now + timedelta(days=400)).date().isoformat()
    soon = (now + timedelta(days=1)).date().isoformat()
    add_token(cli, tok_home, "e", f'expires = {far}\n',
              check_body=f'cat >/dev/null; echo \'{{"valid": true, "expires": "{soon}"}}\'')
    notify_log(tok_home, tmp_path)
    assert len(run(now)) == 1


def test_failing_notify_is_audited_and_retried(cli, tok_home, tmp_path):
    now = datetime.now().astimezone()
    exp = (now + timedelta(days=1)).date().isoformat()
    add_token(cli, tok_home, "f", f'expires = {exp}\nwarn_days = [3]\n')
    add_token(cli, tok_home, "g", f'expires = {exp}\nwarn_days = [3]\n')
    make_plugin(tok_home, "notify", "boom", "cat >/dev/null; exit 2")
    with tok_home.manifest.open("a") as f:
        f.write('\n[[notify]]\nplugin = "boom"\n')
    assert len(run(now)) == 2  # the failure did not stop the second token
    log = tok_home.audit_log.read_text()
    assert log.count('"action":"notify"') == 2 and '"result":"error"' in log
    assert '"action":"jobs.run-due"' in log
    assert len(run(now)) == 2  # not marked as sent: retried


def test_command_notify_receives_json(cli, tok_home, tmp_path):
    now = datetime.now().astimezone()
    exp = (now + timedelta(days=1)).date().isoformat()
    add_token(cli, tok_home, "n", f'expires = {exp}\nwarn_days = [3]\n')
    sink = tmp_path / "stdin.json"
    with tok_home.manifest.open("a") as f:
        f.write(f'\n[[notify]]\nplugin = "command"\ncommand = "tee {sink}"\n')
    assert len(run(now)) == 1
    got = json.loads(sink.read_text())
    assert got["token"] == "n" and got["level"] == "warning" and got["title"] and got["message"]
    assert V not in sink.read_text()


def test_command_notify_nonzero_is_failure(cli, tok_home):
    now = datetime.now().astimezone()
    exp = (now + timedelta(days=1)).date().isoformat()
    add_token(cli, tok_home, "n", f'expires = {exp}\nwarn_days = [3]\n')
    with tok_home.manifest.open("a") as f:
        f.write('\n[[notify]]\nplugin = "command"\ncommand = "false"\n')
    run(now)
    assert '"result":"error"' in tok_home.audit_log.read_text()
    assert len(run(now)) == 1


def test_macos_notify_passes_text_via_argv(cli, tok_home, tmp_path, monkeypatch):
    bin_dir = tmp_path / "fakebin"
    bin_dir.mkdir()
    log = tmp_path / "osa.argv"
    script = bin_dir / "osascript"
    script.write_text(f'#!/bin/sh\nfor a in "$@"; do printf "%s\\n" "$a" >> {log}; done\n')
    script.chmod(0o755)
    monkeypatch.setenv("PATH", f"{bin_dir}:/usr/bin:/bin")
    now = datetime.now().astimezone()
    exp = (now + timedelta(days=1)).date().isoformat()
    add_token(cli, tok_home, "m", f'expires = {exp}\nwarn_days = [3]\n')
    assert len(run(now)) == 1  # default notify = macos
    args = log.read_text().splitlines()
    tail = args[args.index("--") + 1:]
    assert len(tail) == 2 and "m" in tail[0] + tail[1]
    assert '"result":"error"' not in tok_home.audit_log.read_text()


def test_cli_run_due(cli, tok_home, tmp_path):
    exp = (datetime.now().astimezone() + timedelta(days=1)).date().isoformat()
    add_token(cli, tok_home, "x", f'expires = {exp}\nwarn_days = [3]\n')
    notify_log(tok_home, tmp_path)
    r = cli("jobs", "run-due")
    assert r.exit_code == 0, r.output
    assert "1" in r.stdout and V not in r.output


@pytest.fixture
def fake_tok(tmp_path, monkeypatch):
    bin_dir = tmp_path / "tokbin"
    bin_dir.mkdir()
    tok = bin_dir / "tok"
    tok.write_text("#!/bin/sh\nexit 0\n")
    tok.chmod(0o755)
    monkeypatch.setenv("PATH", f"{bin_dir}:/usr/bin:/bin")
    return tok


@pytest.mark.skipif(shutil.which("plutil") is None, reason="plutil is macOS only")
def test_plist_passes_plutil_lint(cli, tok_home, fake_tok):
    r = cli("jobs", "install")
    assert r.exit_code == 0, r.output
    plist = Path(os.environ["TOK_LAUNCHAGENTS_DIR"]) / "com.tokward.run-due.plist"
    assert subprocess.run(["plutil", "-lint", str(plist)]).returncode == 0
    d = plistlib.loads(plist.read_bytes())
    assert d["Label"] == "com.tokward.run-due"
    assert d["ProgramArguments"] == [str(fake_tok), "jobs", "run-due"]
    assert d["StartCalendarInterval"] == {"Hour": 9, "Minute": 0}
    assert d["RunAtLoad"] is True
    assert d["EnvironmentVariables"] == {"TOK_HOME": str(tok_home.root)}
    log = str(tok_home.jobs_log)
    assert d["StandardOutPath"] == d["StandardErrorPath"] == log
    assert (plist.stat().st_mode & 0o777) == 0o644
    assert cli("jobs", "uninstall").exit_code == 0
    assert not plist.exists()


def test_install_without_tok_on_path_explains(cli, tok_home, monkeypatch, tmp_path):
    empty = tmp_path / "empty"
    empty.mkdir()
    monkeypatch.setenv("PATH", str(empty))
    r = cli("jobs", "install")
    assert r.exit_code == 1 and "uv tool install" in r.output


def _fake_launchctl(tmp_path, monkeypatch, body):
    bin_dir = tmp_path / "lbin"
    bin_dir.mkdir()
    script = bin_dir / "launchctl"
    script.write_text("#!/bin/sh\n" + body)
    script.chmod(0o755)
    monkeypatch.setenv("PATH", f"{bin_dir}:/usr/bin:/bin")
    monkeypatch.delenv("TOK_NO_LAUNCHCTL")


def test_bootstrap_retries_after_bootout_race(tmp_path, monkeypatch):
    calls, n = tmp_path / "calls", tmp_path / "n"
    _fake_launchctl(tmp_path, monkeypatch,
                    f'echo "$1" >> {calls}\n'
                    f'if [ "$1" = bootout ]; then exit 3; fi\n'
                    f'echo x >> {n}\nif [ $(wc -l < {n}) -lt 3 ]; then exit 5; fi\nexit 0\n')
    MacSystem().install_daily_job("com.tokward.t", ["/bin/true"], {}, 9, 0, tmp_path / "l.log")
    assert calls.read_text().split() == ["bootout", "bootstrap", "bootstrap", "bootstrap"]


def test_bootstrap_gives_up_after_retries(tmp_path, monkeypatch):
    _fake_launchctl(tmp_path, monkeypatch, "exit 5\n")
    with pytest.raises(subprocess.CalledProcessError):
        get_system().install_daily_job("com.tokward.t", ["/bin/true"], {}, 9, 0, tmp_path / "l.log")


def test_retired_token_gets_no_check_and_no_notice(cli, tok_home, tmp_path):
    now = datetime.now().astimezone()
    exp = (now - timedelta(days=2)).date().isoformat()
    calls = tmp_path / "checked"
    add_token(cli, tok_home, "old", f'expires = {exp}\nwarn_days = [3]\nretired = true\n',
              check_body=f'cat >/dev/null; echo x >> {calls}; echo \'{{"valid": false}}\'; exit 1')
    add_token(cli, tok_home, "live", f'expires = {exp}\nwarn_days = [3]\n')
    out = notify_log(tok_home, tmp_path)
    assert [n.token for n in run(now)] == ["live"]
    assert not calls.exists()
    assert [n["token"] for n in notices_in(out)] == ["live"]
