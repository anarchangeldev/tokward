import json
import os
import subprocess
import sys
import time
from datetime import date, timedelta

import pytest
from fakeplugins import make_plugin
from typer.testing import CliRunner

from tokward import authz
from tokward.cli import app
from tokward.values import fingerprint

V = "TESTVALUE_abcdefghij0123"
V2 = "SECONDVALUE_klmnopqrst4567"


@pytest.fixture
def cli():
    runner = CliRunner()

    def invoke(*args, input=None, env=None):
        return runner.invoke(app, list(args), input=input, env=env)

    return invoke


@pytest.fixture
def added(cli, tok_home):
    r = cli("add", "svc", "--stdin", input=V + "\n")
    assert r.exit_code == 0, r.output
    return tok_home


class Clip:
    def __init__(self, path):
        self.path = path

    def read(self):
        return self.path.read_text() if self.path.exists() else ""

    def write(self, text):
        self.path.write_text(text)


@pytest.fixture
def clip(tmp_path, monkeypatch):
    """A file-backed clipboard through TOK_CLIP_COPY / TOK_CLIP_PASTE."""
    store = tmp_path / "clipboard"
    bin_dir = tmp_path / "clipbin"
    bin_dir.mkdir()
    (bin_dir / "copy").write_text(f'#!/bin/sh\ncat > "{store}"\n')
    (bin_dir / "paste").write_text(f'#!/bin/sh\ncat "{store}" 2>/dev/null\n')
    for f in bin_dir.iterdir():
        f.chmod(0o755)
    monkeypatch.setenv("TOK_CLIP_COPY", str(bin_dir / "copy"))
    monkeypatch.setenv("TOK_CLIP_PASTE", str(bin_dir / "paste"))
    return Clip(store)


def _poll(condition, timeout: float, step: float = 0.05) -> bool:
    """Wait until `condition()` holds or `timeout` seconds pass; return the last result."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if condition():
            return True
        time.sleep(step)
    return condition()


def audit_records(home):
    return [json.loads(line) for line in home.audit_log.read_text().splitlines() if line]


def append_manifest(home, text):
    with home.manifest.open("a") as f:
        f.write(text)


# ---- add ---------------------------------------------------------------------------------


def test_add_stdin_strips_trailing_newline(cli, tok_home):  # Review Focus 1
    assert cli("add", "svc", "--stdin", input=V + "\r\n").exit_code == 0
    assert tok_home.token_file("svc").read_text() == V


def test_add_rejects_inner_newline(cli, tok_home):
    r = cli("add", "svc", "--stdin", input="abc\ndef\n")
    assert r.exit_code != 0
    assert not tok_home.token_file("svc").exists()
    assert "svc" not in tok_home.manifest.read_text() if tok_home.manifest.exists() else True


def test_add_records_manifest_state_and_audit(cli, tok_home):
    r = cli("add", "svc", "--stdin", "--description", "demo token", "--provider", "acme",
            "--expires", "2030-01-02", input=V)
    assert r.exit_code == 0, r.output
    text = tok_home.manifest.read_text()
    assert "demo token" in text and "acme" in text and "2030-01-02" in text
    st = json.loads(tok_home.state_file("svc").read_text())
    assert st["versions"][-1]["fingerprint"] == fingerprint(V)
    assert st["versions"][-1]["expires"] == "2030-01-02"
    rec = audit_records(tok_home)[-1]
    assert rec["action"] == "add" and rec["details"]["source"] == "stdin"
    assert V not in r.output


def test_add_existing_token_is_an_error(cli, added):
    r = cli("add", "svc", "--stdin", input=V2)
    assert r.exit_code == 1 and "already exists" in r.stderr
    assert added.token_file("svc").read_text() == V


def test_add_refuses_existing_file_without_adopt(cli, tok_home):
    tok_home.token_file("svc").write_text(V)
    r = cli("add", "svc", "--stdin", input=V2)
    assert r.exit_code == 1 and "--adopt" in r.stderr
    assert tok_home.token_file("svc").read_text() == V


def test_add_adopt_existing_file(cli, tok_home):
    tok_home.token_file("svc").write_text(V + "\n")
    r = cli("add", "svc", "--adopt")
    assert r.exit_code == 0, r.output
    assert tok_home.token_file("svc").read_text() == V
    assert "warning" in r.stderr and V not in r.output
    assert audit_records(tok_home)[-1]["details"]["source"] == "adopt"


def test_add_adopt_requires_the_file(cli, tok_home):
    r = cli("add", "svc", "--adopt")
    assert r.exit_code == 1 and "no value file" in r.stderr


def test_add_from_clipboard(cli, tok_home, clip):
    clip.write(V + "\n")
    assert cli("add", "svc", "--from-clipboard").exit_code == 0
    assert tok_home.token_file("svc").read_text() == V


def test_add_value_sources_are_exclusive(cli, tok_home):
    r = cli("add", "svc", "--stdin", "--adopt", input=V)
    assert r.exit_code == 1


def test_invalid_name_does_not_echo_it(cli, tok_home):
    r = cli("add", "Not-A-Name!", "--stdin", input=V)
    assert r.exit_code == 1 and "Not-A-Name!" not in r.output


# ---- get / list / show -------------------------------------------------------------------


def test_get_prints_value_without_newline_when_piped(cli, added):
    r = cli("get", "svc")
    assert r.exit_code == 0 and r.stdout == V
    rec = audit_records(added)[-1]
    assert rec["action"] == "get" and rec["fingerprint"] == fingerprint(V)


def test_get_unknown_token(cli, tok_home):
    r = cli("get", "nope")
    assert r.exit_code == 1 and "unknown token" in r.stderr


def test_list_shows_missing_file_without_crash(cli, added):  # Review Focus 4
    added.token_file("svc").unlink()
    r = cli("list")
    assert r.exit_code == 0 and "missing" in r.stdout
    s = cli("show", "svc")
    assert s.exit_code == 0 and "missing" in s.stdout


def test_list_columns(cli, added):
    r = cli("list")
    header, row = r.stdout.splitlines()
    assert header.split() == ["NAME", "CLASS", "CHECK", "EXPIRES", "EXPOSE", "STATE"]
    assert row.split() == ["svc", "D", "-", "unknown", "0/0", "ok"]


def test_list_expires_days_and_expiring_filter(cli, tok_home):
    soon = (date.today() + timedelta(days=10)).isoformat()
    later = (date.today() + timedelta(days=100)).isoformat()
    assert cli("add", "soon", "--stdin", "--expires", soon, input=V).exit_code == 0
    assert cli("add", "later", "--stdin", "--expires", later, input=V2).exit_code == 0
    r = cli("list")
    assert f"{soon} (10d)" in r.stdout
    r = cli("list", "--expiring", "30d")
    names = [line.split()[0] for line in r.stdout.splitlines()[1:]]
    assert names == ["soon"]


def test_list_json_and_failing(cli, added, tok_home):
    assert cli("add", "other", "--stdin", input=V2).exit_code == 0
    added.token_file("other").unlink()
    data = json.loads(cli("list", "--json").stdout)
    assert {d["name"]: d["state"] for d in data} == {"svc": "ok", "other": "missing"}
    assert data[0]["expose"] == {"ok": 0, "total": 0}
    r = cli("list", "--failing")
    assert [line.split()[0] for line in r.stdout.splitlines()[1:]] == ["other"]


def test_list_check_column_from_state(cli, added, tmp_path):
    append_manifest(added, 'check = { plugin = "chk" }\n')
    assert cli("list").stdout.splitlines()[1].split()[2] == "?"
    st = json.loads(added.state_file("svc").read_text())
    st["last_check"] = {"ts": "x", "exit": 1, "valid": False, "message": "bad",
                        "fingerprint": st["versions"][-1]["fingerprint"]}
    added.state_file("svc").write_text(json.dumps(st))
    assert cli("list").stdout.splitlines()[1].split()[2] == "invalid"


def test_show_masks_value(cli, added):
    r = cli("show", "svc")
    assert r.exit_code == 0
    assert "TESTV…0123" in r.stdout and V not in r.stdout
    assert fingerprint(V) in r.stdout and "24" in r.stdout
    data = json.loads(cli("show", "svc", "--json").stdout)
    assert data["value"] == "TESTV…0123" and data["length"] == 24 and data["versions"] == 1


# ---- set / rotate / restore / history ------------------------------------------------------


def test_set_then_history_and_restore(cli, added):
    r = cli("set", "svc", "--stdin", "--yes", input=V2 + "\n")
    assert r.exit_code == 0, r.output
    assert added.token_file("svc").read_text() == V2
    h = cli("history", "svc")
    rows = h.stdout.splitlines()[1:]
    assert h.stdout.splitlines()[0].split() == ["TS", "REASON", "FINGERPRINT", "CHECK"]
    assert [row.split()[1] for row in rows] == ["active", "replaced"]
    assert fingerprint(V) in h.stdout and fingerprint(V2) in h.stdout
    r = cli("restore", "svc", "--yes")
    assert r.exit_code == 0, r.output
    assert added.token_file("svc").read_text() == V
    reasons = [d["reason"] for d in json.loads(cli("history", "svc", "--json").stdout)]
    assert reasons == ["active", "restored-from", "replaced"]
    assert V not in h.stdout + r.output


def test_restore_explicit_version_and_bad_reference(cli, added):
    cli("set", "svc", "--stdin", "--yes", input=V2)
    r = cli("restore", "svc", fingerprint(V), "--yes")
    assert r.exit_code == 0, r.output
    assert added.token_file("svc").read_text() == V
    r = cli("restore", "svc", V2, "--yes")  # a pasted secret as reference
    assert r.exit_code == 1 and V2 not in r.output
    assert V2 not in added.audit_log.read_text()


def test_restore_without_replaced_version(cli, added):
    r = cli("restore", "svc", "--yes")
    assert r.exit_code == 1 and "no replaced version" in r.stderr


def test_set_without_check_needs_yes_when_not_interactive(cli, added):
    r = cli("set", "svc", "--stdin", input=V2)
    assert r.exit_code == 1
    assert added.token_file("svc").read_text() == V
    assert any(e.name.endswith("_rejected.tkn") for e in added.archive_dir("svc").iterdir())


def test_set_with_check_rejects_invalid_candidate(cli, added, tmp_path):
    make_plugin(added, "check", "chk",
                'v=$(cat); echo "{\\"valid\\": false, \\"message\\": \\"bad $v\\"}"; exit 1')
    append_manifest(added, 'check = { plugin = "chk" }\n')
    r = cli("set", "svc", "--stdin", input=V2)
    assert r.exit_code == 1 and "rejected" in r.stderr
    assert V2 not in r.output and "***" in r.stderr
    assert added.token_file("svc").read_text() == V


def test_set_expires_option_updates_manifest(cli, added):
    r = cli("set", "svc", "--stdin", "--yes", "--expires", "2031-05-06", input=V2)
    assert r.exit_code == 0, r.output
    assert "expires = 2031-05-06" in added.manifest.read_text()


def test_set_non_interactive_clears_old_expires_and_warns(cli, tok_home):
    assert cli("add", "svc", "--stdin", "--expires", "2030-01-01", input=V).exit_code == 0
    r = cli("set", "svc", "--stdin", "--yes", input=V2)
    assert r.exit_code == 0, r.output
    assert "expiry unknown" in r.stderr
    assert "under [tokens.svc] in tokens.toml" in r.stderr
    assert "--expires" not in r.stderr  # a hint to run 'tok set' again would start a rotation
    assert "expires" not in tok_home.manifest.read_text()


def test_set_dry_run_changes_nothing(cli, added):
    before = added.audit_log.read_text()
    r = cli("set", "svc", "--dry-run")
    assert r.exit_code == 0, r.output
    assert "dry run" in r.output
    assert added.token_file("svc").read_text() == V
    assert added.audit_log.read_text() == before


def test_set_resume_without_journal_is_an_error(cli, added):
    r = cli("set", "svc", "--resume")
    assert r.exit_code == 1 and "no pending rotation" in r.stderr


def test_resume_and_abort_are_exclusive(cli, added):
    assert cli("set", "svc", "--resume", "--abort").exit_code == 1


def test_rotate_without_rotate_plugin(cli, added):
    r = cli("rotate", "svc", "--stdin", input=V2)
    assert r.exit_code == 1
    assert "no rotate plugin configured; use 'tok set'" in r.stderr


def test_rotate_rejects_non_manual_plugin(cli, added):
    append_manifest(added, 'rotate = { plugin = "acme-api" }\n')
    r = cli("rotate", "svc", "--stdin", input=V2)
    assert r.exit_code == 1
    assert "only the 'manual' rotate plugin is supported in v1" in r.stderr


def test_rotate_manual_prints_hint_and_rotates(cli, added):
    append_manifest(added, 'rotate = { plugin = "manual", hint = "https://example.test/keys" }\n')
    r = cli("rotate", "svc", "--stdin", "--yes", input=V2)
    assert r.exit_code == 0, r.output
    assert "https://example.test/keys" in r.stdout
    assert added.token_file("svc").read_text() == V2
    assert any(rec["action"] == "rotate" and rec["result"] == "ok"
               for rec in audit_records(added))


def test_set_resume_after_pending_journal(cli, added, tok_home):
    # A copy expose that fails while the flag file exists, with revokes_old via rotate.
    flag = tok_home.root.parent / "fail"
    make_plugin(tok_home, "expose", "copyx", f'''
case "$1" in
  describe) echo '{{"kind": "copy"}}' ;;
  status) echo '{{"state": "ok"}}' ;;
  apply) cat > /dev/null; if [ -f "{flag}" ]; then echo '{{"message": "nope"}}'; exit 2; fi
         echo '{{}}' ;;
esac''')
    append_manifest(tok_home, 'rotate = { plugin = "manual", revokes_old = true }\n'
                    '[[tokens.svc.expose]]\nplugin = "copyx"\n')
    flag.write_text("")
    r = cli("rotate", "svc", "--stdin", "--yes", input=V2)
    assert r.exit_code == 1 and "--resume" in r.stderr
    assert "rotation pending" in cli("list").stdout
    flag.unlink()
    r = cli("rotate", "svc", "--resume")
    assert r.exit_code == 0, r.output
    assert not tok_home.journal_file("svc").exists()


# ---- copy / run ----------------------------------------------------------------------------


def test_copy_clears_clipboard_only_if_unchanged(cli, added, clip):  # Review Focus 5
    assert cli("copy", "svc", env={"TOK_CLIP_DELAY": "0.3"}).exit_code == 0
    assert clip.read() == V
    clip.write("something else")
    # the clearer (due after 0.3 s) must leave changed content alone: watch it for 2 s
    time.sleep(0.3)
    assert not _poll(lambda: clip.read() != "something else", timeout=2.0)
    r = cli("copy", "svc", env={"TOK_CLIP_DELAY": "0.3"})
    assert V not in r.output
    assert _poll(lambda: clip.read() == "", timeout=10.0)
    assert audit_records(added)[-1]["action"] == "copy"


def test_run_injects_default_var_and_masks(cli, added):
    r = cli("run", "svc", "--", "sh", "-c", 'echo "len=${#TOK_SVC} v=$TOK_SVC"')
    assert r.exit_code == 0, r.output
    assert "len=24" in r.stdout and V not in r.stdout and "***" in r.stdout
    rec = audit_records(added)[-1]
    assert rec["action"] == "run" and rec["details"] == {"command": "sh"}


def test_run_masks_stderr_too(cli, added):
    r = cli("run", "svc", "--", "sh", "-c", 'echo "e=$TOK_SVC" >&2')
    assert "e=***" in r.stderr and V not in r.output


def test_run_custom_var_and_exit_code(cli, added):
    r = cli("run", "svc=MY_VAR", "--", "sh", "-c", 'echo "n=${#MY_VAR}"; exit 3')
    assert r.exit_code == 3 and "n=24" in r.stdout


def test_run_default_var_from_env_file_expose(cli, added):
    append_manifest(added, '[[tokens.svc.expose]]\nplugin = "env-file"\nvar = "SVC_TOKEN"\n')
    r = cli("run", "svc", "--", "sh", "-c", 'echo "n=${#SVC_TOKEN}"')
    assert "n=24" in r.stdout


def test_run_name_with_dash_maps_to_underscore(cli, tok_home):
    assert cli("add", "my-svc", "--stdin", input=V).exit_code == 0
    r = cli("run", "my-svc", "--", "sh", "-c", 'echo "n=${#TOK_MY_SVC}"')
    assert "n=24" in r.stdout


def test_run_requires_command(cli, added):
    assert cli("run", "svc").exit_code == 1
    r = cli("run", "svc", "--", "definitely-not-a-command-xyz")
    assert r.exit_code == 1 and "not found" in r.stderr


def test_run_no_mask_passes_value_through(added):
    r = subprocess.run([sys.executable, "-m", "tokward.cli", "run", "svc", "--no-mask", "--",
                        "sh", "-c", "echo $TOK_SVC"], capture_output=True, text=True, check=False,
                       stdin=subprocess.DEVNULL, env={**os.environ})
    assert r.returncode == 0, r.stderr
    assert r.stdout.strip() == V


def test_get_copy_run_go_through_authorize(cli, added, clip, monkeypatch):
    calls = []

    def deny(actor, token, action):
        calls.append(action)
        raise authz.Denied(f"{action} denied")

    monkeypatch.setattr(authz, "authorize", deny)
    for args in (["get", "svc"], ["copy", "svc"], ["run", "svc", "--", "sh", "-c", "echo $TOK_SVC"]):
        r = cli(*args)
        assert r.exit_code != 0 and V not in r.stdout and "denied" in r.stderr
    assert calls == [authz.Action.GET, authz.Action.COPY, authz.Action.RUN]
    assert clip.read() == ""


# ---- audit, errors, warnings ---------------------------------------------------------------


def test_audit_lists_records(cli, added):
    r = cli("audit")
    assert r.exit_code == 0 and "add" in r.stdout
    data = json.loads(cli("audit", "svc", "--json").stdout)
    assert data and all(d["token"] == "svc" for d in data)


def test_audit_verify_cli(cli, added, tok_home):
    r = cli("audit", "verify")
    assert r.exit_code == 0, r.output
    assert json.loads(tok_home.global_state_file.read_text())["audit_verify"]["ok"] is True
    lines = tok_home.audit_log.read_text().splitlines()
    lines[0] = lines[0].replace('"result":"ok"', '"result":"no"')
    tok_home.audit_log.write_text("\n".join(lines) + "\n")
    r = cli("audit", "verify")
    assert r.exit_code == 1 and "line 1" in r.output
    assert json.loads(tok_home.global_state_file.read_text())["audit_verify"]["ok"] is False


def test_pending_rotation_warning_on_any_command(cli, added, tok_home):
    tok_home.journal_file("svc").write_text("{}")
    r = cli("list")
    assert ("warning: unfinished rotation of svc; run 'tok set svc --resume' or '--abort'"
            in r.stderr)
    assert "rotation pending" in r.stdout


def test_manifest_error_exits_2_and_is_audited(cli, tok_home):
    tok_home.manifest.write_text("[tokens.svc\n")
    r = cli("list")
    assert r.exit_code == 2 and "tokens.toml" in r.stderr
    rec = audit_records(tok_home)[-1]
    assert rec["action"] == "error" and rec["details"]["command"] == "list"


def test_errors_are_audited_with_command(cli, added):
    cli("get", "nope")
    rec = audit_records(added)[-1]
    assert rec["action"] == "error" and rec["result"] == "error"
    assert rec["details"]["command"] == "get" and "unknown token" in rec["details"]["error"]


def test_corrupt_state_exits_2(cli, added):
    added.state_file("svc").write_text("{not json")
    r = cli("list")
    assert r.exit_code == 2 and "state file" in r.stderr


# ---- fix round 1 ---------------------------------------------------------------------------


def _tok_popen(*args, **kw):
    return subprocess.Popen([sys.executable, "-m", "tokward.cli", *args],
                            stdin=subprocess.DEVNULL, env={**os.environ}, **kw)


def test_masked_run_exits_when_stdout_reader_closes(added):
    # The child writes ~2 MB; the reader takes one line and goes away (like `| head -1`).
    p = _tok_popen("run", "svc", "--", "sh", "-c", "yes x | head -c 2000000",
                   stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    assert p.stdout.readline() == b"x\n"
    p.stdout.close()
    try:
        code = p.wait(timeout=10)
    except subprocess.TimeoutExpired:
        p.kill()
        pytest.fail("tok run hung after its stdout reader closed")
    assert code == 141
    assert b"Exception ignored" not in p.stderr.read()


def test_masked_run_keeps_non_utf8_bytes(cli, added):
    r = cli("run", "svc", "--", "sh", "-c", r'printf "\377\376%s\n" "$TOK_SVC"')
    assert r.exit_code == 0, r.output
    assert r.stdout_bytes == b"\xff\xfe***\n"


def test_ctrl_c_during_masked_run_stops_child_and_exits_130(added):
    import signal
    p = _tok_popen("run", "svc", "--", "sh", "-c", "echo started; exec sleep 30",
                   stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    assert p.stdout.readline() == b"started\n"
    p.send_signal(signal.SIGINT)
    try:
        assert p.wait(timeout=10) == 130
    except subprocess.TimeoutExpired:
        p.kill()
        pytest.fail("tok run did not stop on Ctrl-C")


def test_rotate_revoking_archives_malformed_raw_value(cli, added):
    append_manifest(added, 'rotate = { plugin = "manual", revokes_old = true }\n')
    r = cli("rotate", "svc", "--stdin", input="abc\ndef")
    assert r.exit_code == 1
    assert added.token_file("svc").read_text() == V
    rejected = [p.read_text() for p in added.archive_dir("svc").glob("*_rejected.tkn")]
    assert rejected == ["abc\ndef"]
    assert "abc" not in r.output and "def" not in r.output


def test_set_malformed_value_is_not_archived(cli, added):
    r = cli("set", "svc", "--stdin", "--yes", input="abc\ndef")
    assert r.exit_code == 1 and "single line" in r.stderr
    assert not added.archive_dir("svc").exists() or not list(added.archive_dir("svc").iterdir())


def test_json_outputs_are_redacted(cli, added, tok_home):
    # A description that happens to contain the value must not come out through --json.
    text = tok_home.manifest.read_text().replace('[tokens.svc]',
                                                 f'[tokens.svc]\ndescription = "x {V} y"')
    tok_home.manifest.write_text(text)
    for args in (["show", "svc", "--json"], ["list", "--json"], ["audit", "--json"],
                 ["history", "svc", "--json"]):
        r = cli(*args, env={})
        assert r.exit_code == 0, (args, r.output)
        if args[0] == "show":
            assert "x *** y" in r.stdout
        assert V not in r.stdout


def test_rotation_records_the_check_of_the_new_version(cli, added, tmp_path):
    """I1: status shows the new version's check (and its expiry), not the old version's."""
    mode = tmp_path / "mode"
    mode.write_text("invalid")
    make_plugin(added, "check", "chk", f'cat >/dev/null\nif [ "$(cat {mode})" = invalid ]; '
                'then echo \'{"valid": false}\'; exit 1; fi\n'
                'echo \'{"valid": true, "expires": "2031-03-04"}\'\n')
    append_manifest(added, 'check = { plugin = "chk" }\n')
    assert cli("check", "svc").exit_code == 1
    r = cli("status", "svc", "--json")
    assert json.loads(r.stdout)["tokens"][0]["check"] == "invalid"
    mode.write_text("valid")
    r = cli("set", "svc", "--stdin", input=V2 + "\n")
    assert r.exit_code == 0, r.output
    t = json.loads(cli("status", "svc", "--json").stdout)["tokens"][0]
    assert t["check"] == "ok"
    assert t["expires"] == "2031-03-04" and t["expires_source"] == "check"


def test_status_ignores_a_check_made_for_another_version(cli, added, tmp_path):
    st_path = added.state_file("svc")
    st = json.loads(st_path.read_text())
    st["last_check"] = {"ts": "2026-01-01T00:00:00Z", "fingerprint": "000000000000", "exit": 1,
                        "valid": False, "message": "", "expires": "2020-01-01"}
    st_path.write_text(json.dumps(st))
    append_manifest(added, 'check = { plugin = "chk" }\n')
    t = json.loads(cli("status", "svc", "--json").stdout)["tokens"][0]
    assert t["check"] == "?" and t["expires"] is None


def test_version_prints_the_package_version(cli):
    from importlib.metadata import version
    r = cli("--version")
    assert r.exit_code == 0
    assert r.stdout == f"tok {version('tokward')}\n"


@pytest.mark.parametrize("args", [["status"], ["status", "--json"], ["list"], ["list", "--json"]])
def test_read_only_commands_create_no_home_on_a_fresh_machine(cli, args):
    from tokward.paths import TokHome
    home = TokHome.from_env()
    assert not home.root.exists()
    r = cli(*args)
    assert r.exit_code == 0, r.output
    assert not home.root.exists()


def test_edit_sets_and_unsets_plain_fields_and_keeps_comments(cli, added):
    manifest = added.manifest
    manifest.write_text("# my notes\n" + manifest.read_text())
    r = cli("edit", "svc", "expires=2027-11-02", "description=Git host token")
    assert r.exit_code == 0, r.output
    shown = cli("show", "svc").output
    assert "2027-11-02" in shown and "Git host token" in shown
    r = cli("edit", "svc", "--unset", "description")
    assert r.exit_code == 0, r.output
    assert "Git host token" not in cli("show", "svc").output
    assert manifest.read_text().startswith("# my notes\n")
    log = cli("audit", "svc", "--json").output
    edits = [e["details"] for e in json.loads(log) if e["action"] == "edit"]
    assert edits == [{"set": ["description", "expires"], "unset": []},
                     {"set": [], "unset": ["description"]}]
    assert V not in manifest.read_text() and V not in log


@pytest.mark.parametrize("args, message", [
    (["check=x"], "cannot edit check"),
    (["value=x"], "cannot edit value"),
    (["--unset", "expose"], "cannot edit expose"),
    (["expires=2027-13-01"], "invalid date"),
    (["expires"], "expected FIELD=VALUE"),
    ([], "nothing to change"),
])
def test_edit_refuses_without_writing(cli, added, args, message):
    before = added.manifest.read_bytes()
    r = cli("edit", "svc", *args)
    assert r.exit_code == 1
    assert message in r.output
    assert added.manifest.read_bytes() == before


def test_edit_unknown_token(cli, added):
    r = cli("edit", "nope", "expires=2027-11-02")
    assert r.exit_code == 1 and "unknown token" in r.output


def test_edit_retired_and_provider_name(cli, added):
    r = cli("edit", "svc", "retired=yes", "provider_name=claude_token", "expires=2020-01-01")
    assert r.exit_code == 0, r.output
    assert "svc: retired = true" in r.output
    assert "retired = true" in added.manifest.read_text()
    shown = cli("show", "svc").output
    assert "claude_token" in shown and "retired" in shown
    assert "svc" in cli("list").output
    assert "svc" not in cli("list", "--expiring", "30d").output
    assert "svc" not in cli("list", "--failing").output
    status = json.loads(cli("status", "--json").stdout)
    assert status["tokens"][0]["state"] == "retired" and status["hints"] == []
    assert cli("edit", "svc", "retired=no").exit_code == 0
    assert "svc" in cli("list", "--expiring", "30d").output


def test_edit_retired_takes_a_boolean(cli, added):
    before = added.manifest.read_bytes()
    r = cli("edit", "svc", "retired=maybe")
    assert r.exit_code == 1 and "true or false" in r.output
    assert added.manifest.read_bytes() == before


def test_manifest_rejects_a_non_boolean_retired(cli, added):
    with added.manifest.open("a") as f:
        f.write('retired = "yes"\n')
    r = cli("list")
    assert r.exit_code == 2 and "retired must be true or false" in r.output


def test_edit_meta_entries(cli, added):
    r = cli("edit", "svc", "meta.account=alice@example.test", "meta.site=https://x.example.test")
    assert r.exit_code == 0, r.output
    data = json.loads(cli("show", "svc", "--json").stdout)
    assert data["meta"] == {"account": "alice@example.test", "site": "https://x.example.test"}
    assert "meta.account: alice@example.test" in cli("show", "svc").output
    assert cli("edit", "svc", "--unset", "meta.site", "--unset", "meta.account").exit_code == 0
    assert "meta" not in added.manifest.read_text()
    assert cli("edit", "svc", "meta.=x").exit_code == 1


def test_manifest_rejects_nested_meta(cli, added):
    with added.manifest.open("a") as f:
        f.write('meta = { login = { user = "x" } }\n')
    r = cli("list")
    assert r.exit_code == 2 and "meta must be a table of plain values" in r.output


# ---- kinds: --kind and --from-file -----------------------------------------------------------


def _env_is(cli, name, expected):
    """True when `tok run NAME=TOK_X` hands the child exactly `expected`."""
    code = f"import os,sys; sys.exit(os.environ['TOK_X'] != {expected!r})"
    return cli("run", f"{name}=TOK_X", "--", sys.executable, "-c", code).exit_code == 0


def test_add_password_from_stdin_keeps_spaces(cli, tok_home):
    r = cli("add", "db", "--kind", "password", "--stdin", input="  p w  \r\n")
    assert r.exit_code == 0, r.output
    assert _env_is(cli, "db", "  p w  ")


def test_add_token_still_trims(cli, tok_home):
    assert cli("add", "t", "--stdin", input="  " + V + "  \n").exit_code == 0
    assert _env_is(cli, "t", V)


def test_add_unknown_kind_is_a_usage_error(cli, tok_home):
    r = cli("add", "x", "--kind", "pgp", "--stdin", input=V)
    assert r.exit_code == 2


def test_add_ssh_key_from_file(cli, tok_home, make_ssh_key):
    key = make_ssh_key()
    text = key.read_text()
    key.write_text(text.rstrip("\n"))  # no final newline
    r = cli("add", "k", "--kind", "ssh-key", "--from-file", str(key))
    assert r.exit_code == 0, r.output
    assert f"you can delete {key} once ssh works through tok (tok never deletes it)" in r.stderr
    assert key.exists()
    assert _env_is(cli, "k", text.rstrip("\n") + "\n")
    show = cli("show", "k")
    assert show.exit_code == 0 and "ED25519 SHA256:" in show.stdout
    assert tok_home.manifest.read_text().count('kind = "ssh-key"') == 1


def test_add_public_key_refused_without_echo(cli, tok_home, make_ssh_key):
    pub = make_ssh_key().with_suffix(".pub")
    r = cli("add", "k", "--kind", "ssh-key", "--from-file", str(pub))
    assert r.exit_code == 1 and "not an SSH private key" in r.stderr
    body = pub.read_text().split()[1]
    assert body not in r.output
    assert json.loads(cli("list", "--json").stdout) == []
    assert not tok_home.token_file("k").exists()


def test_add_ssh_key_needs_a_file_or_stdin(cli, tok_home):
    r = cli("add", "k", "--kind", "ssh-key")
    assert r.exit_code == 1 and "an SSH key needs --from-file or --stdin" in r.stderr


def test_add_from_file_token(cli, tok_home, tmp_path):
    f = tmp_path / "t.txt"
    f.write_text(V + "\n")
    assert cli("add", "t", "--from-file", str(f)).exit_code == 0
    assert _env_is(cli, "t", V)


def test_from_file_not_utf8_names_no_content(cli, tok_home, tmp_path):
    f = tmp_path / "bin"
    f.write_bytes(b"SECRETPART\xff\xfe")
    r = cli("add", "t", "--from-file", str(f))
    assert r.exit_code == 1 and "UTF-8" in r.stderr and "SECRETPART" not in r.output


def test_from_file_missing(cli, tok_home, tmp_path):
    r = cli("add", "t", "--from-file", str(tmp_path / "nope"))
    assert r.exit_code == 1 and "cannot read" in r.stderr


def test_from_file_excludes_stdin(cli, tok_home, tmp_path):
    f = tmp_path / "t.txt"
    f.write_text(V)
    r = cli("add", "t", "--from-file", str(f), "--stdin", input=V)
    assert r.exit_code == 2 and "use only one of" in r.stderr
    r = cli("add", "t", "--from-file", str(f), "--adopt")
    assert r.exit_code == 2
    assert cli("add", "t", "--stdin", input=V).exit_code == 0
    r = cli("set", "t", "--from-file", str(f), "--from-clipboard")
    assert r.exit_code == 2
    r = cli("rotate", "t", "--from-file", str(f), "--resume")
    assert r.exit_code == 1 and "take no new value" in r.stderr


def test_set_from_file(cli, added, tmp_path):
    f = tmp_path / "v"
    f.write_text(V2 + "\n")
    r = cli("set", "svc", "--from-file", str(f), "--yes")
    assert r.exit_code == 0, r.output
    assert _env_is(cli, "svc", V2)


def test_set_password_keeps_spaces(cli, tok_home):
    assert cli("add", "db", "--kind", "password", "--stdin", input="first\n").exit_code == 0
    r = cli("set", "db", "--stdin", "--yes", input=" second one \n")
    assert r.exit_code == 0, r.output
    assert _env_is(cli, "db", " second one ")


def test_rotation_rejects_garbage_ssh_key(cli, tok_home, tmp_path, make_ssh_key):
    key = make_ssh_key()
    assert cli("add", "k", "--kind", "ssh-key", "--from-file", str(key)).exit_code == 0
    bad = tmp_path / "bad"
    bad.write_text("GARBAGE_NOT_A_KEY\nsecond line\n")
    r = cli("set", "k", "--from-file", str(bad), "--yes")
    assert r.exit_code == 1 and "not an SSH private key" in r.stderr
    assert "GARBAGE" not in r.output
    assert _env_is(cli, "k", key.read_text())
    hist = cli("history", "k")
    assert hist.exit_code == 0
    assert [line.split()[1] for line in hist.stdout.splitlines()[1:]] == ["active", "rejected"]


def test_set_ssh_key_from_file_rotates(cli, tok_home, make_ssh_key):
    first, second = make_ssh_key("a"), make_ssh_key("b")
    assert cli("add", "k", "--kind", "ssh-key", "--from-file", str(first)).exit_code == 0
    r = cli("set", "k", "--from-file", str(second), "--yes")
    assert r.exit_code == 0, r.output
    assert _env_is(cli, "k", second.read_text())


def test_adopt_password_keeps_spaces(cli, tok_home):
    tok_home.token_file("db").write_text(" p w \n")
    r = cli("add", "db", "--kind", "password", "--adopt")
    assert r.exit_code == 0, r.output
    assert _env_is(cli, "db", " p w ")


# ---- kinds: display ----------------------------------------------------------------------------


def test_show_password_is_stars(cli, tok_home):
    pw = "Zq7!" + "abcdefghij" * 3 + "w9#K"
    assert len(pw) == 38
    assert cli("add", "db", "--kind", "password", "--stdin", input=pw + "\n").exit_code == 0
    r = cli("show", "db")
    assert r.exit_code == 0, r.output
    lines = {ln.split(":")[0]: ln.split(":", 1)[1].strip() for ln in r.stdout.splitlines()}
    assert lines["value"] == "****" and lines["kind"] == "password"
    assert lines["length"] == "-"
    for frag in (pw, pw[:5], pw[-4:]):
        assert frag not in r.output
    # the length (38) must not show; the fingerprint is random hex and may contain "38"
    assert not any("38" in v for k, v in lines.items() if k != "fingerprint")
    data = json.loads(cli("show", "db", "--json").stdout)
    assert data["value"] == "****" and data["kind"] == "password" and data["length"] is None
    assert pw[:5] not in json.dumps(data)


def test_show_ssh_key_fingerprint(cli, tok_home, make_ssh_key):
    key = make_ssh_key()
    assert cli("add", "k", "--kind", "ssh-key", "--from-file", str(key)).exit_code == 0
    r = cli("show", "k")
    assert r.exit_code == 0, r.output
    assert "ED25519 SHA256:" in r.stdout and "kind:" in r.stdout
    body = [ln for ln in key.read_text().splitlines() if ln and not ln.startswith("-----")]
    assert not any(ln in r.output for ln in body)
    data = json.loads(cli("show", "k", "--json").stdout)
    assert data["kind"] == "ssh-key" and data["value"].startswith("ED25519 SHA256:")


def test_show_token_has_kind(cli, added):
    assert json.loads(cli("show", "svc", "--json").stdout)["kind"] == "token"
    assert "kind:" in cli("show", "svc").stdout


def test_list_json_has_kind(cli, added):
    assert cli("add", "db", "--kind", "password", "--stdin", input="pw1\n").exit_code == 0
    data = {d["name"]: d["kind"] for d in json.loads(cli("list", "--json").stdout)}
    assert data == {"svc": "token", "db": "password"}


def test_copy_ssh_key_warns(cli, tok_home, clip, make_ssh_key):
    key = make_ssh_key()
    assert cli("add", "k", "--kind", "ssh-key", "--from-file", str(key)).exit_code == 0
    r = cli("copy", "k")
    assert r.exit_code == 0, r.output
    assert ("warning: this puts a copy of a private SSH key outside the vault; "
            "the ssh-config expose needs none") in r.stderr
    assert clip.read() == key.read_text()


def test_copy_token_does_not_warn(cli, added, clip):
    r = cli("copy", "svc")
    assert r.exit_code == 0, r.output
    assert "SSH" not in r.stderr


# ---- kinds: keyed password fingerprint ----------------------------------------------------------


def test_password_fingerprint_is_keyed_and_stable(cli, tok_home):
    import stat

    pw, pw2 = "correct horse battery", "second horse battery"
    r = cli("add", "db", "--kind", "password", "--stdin", input=pw + "\n")
    assert r.exit_code == 0, r.output
    fp = r.stdout.strip().rsplit("(", 1)[1].rstrip(")")
    assert len(fp) == 12 and fp != fingerprint(pw)
    key = tok_home.fingerprint_key
    assert key.is_relative_to(tok_home.vault_dir) and stat.S_IMODE(key.stat().st_mode) == 0o600
    assert json.loads(cli("show", "db", "--json").stdout)["fingerprint"] == fp
    assert json.loads(cli("history", "db", "--json").stdout)[0]["fingerprint"] == fp
    assert audit_records(tok_home)[-1]["fingerprint"] == fp
    assert cli("audit", "db").stdout.count(fp) == 1
    assert _env_is(cli, "db", pw)
    assert audit_records(tok_home)[-1]["fingerprint"] == fp  # run
    assert cli("set", "db", "--stdin", "--yes", input=pw2 + "\n").exit_code == 0
    rows = json.loads(cli("history", "db", "--json").stdout)
    assert rows[1]["fingerprint"] == fp and rows[0]["fingerprint"] != fingerprint(pw2)
    # The archived password is found by its keyed fingerprint prefix.
    r = cli("restore", "db", fp[:6], "--yes")
    assert r.exit_code == 0, r.output
    assert _env_is(cli, "db", pw)
    assert json.loads(cli("show", "db", "--json").stdout)["fingerprint"] == fp


def test_token_fingerprint_stays_plain_sha256(cli, added):
    assert json.loads(cli("show", "svc", "--json").stdout)["fingerprint"] == fingerprint(V)
    assert not added.fingerprint_key.exists()


def test_copy_password_clears_clipboard_with_keyed_fingerprint(cli, tok_home, clip):
    pw = "  spaced pass  "
    assert cli("add", "db", "--kind", "password", "--stdin", input=pw + "\n").exit_code == 0
    r = cli("copy", "db", env={"TOK_CLIP_DELAY": "0.3"})
    assert r.exit_code == 0, r.output
    assert clip.read() == pw
    assert _poll(lambda: clip.read() == "", timeout=10.0)


# ---- kinds: no key copy outside the vault -------------------------------------------------------


@pytest.fixture
def empty_tmpdir(tmp_path, monkeypatch):
    """TMPDIR pointed at an empty directory (and tempfile's cached choice reset)."""
    import tempfile

    d = tmp_path / "systmp"
    d.mkdir()
    monkeypatch.setenv("TMPDIR", str(d))
    monkeypatch.setattr(tempfile, "tempdir", None)
    return d


def _keygen_fingerprint(key):
    out = subprocess.run(["ssh-keygen", "-l", "-f", str(key)], capture_output=True, text=True,
                         check=True).stdout.split()
    return f"{out[-1].strip('()')} {out[1]}"


def test_ssh_key_add_and_show_write_nothing_to_tmpdir(cli, tok_home, make_ssh_key, empty_tmpdir):
    key = make_ssh_key()
    assert cli("add", "k", "--kind", "ssh-key", "--from-file", str(key)).exit_code == 0
    assert list(empty_tmpdir.iterdir()) == []
    st = json.loads(tok_home.state_file("k").read_text())
    assert st["versions"][-1]["ssh_key"] == dict(zip(("type", "fingerprint"),
                                                     _keygen_fingerprint(key).split()))
    shown = json.loads(cli("show", "k", "--json").stdout)["value"]
    assert shown == _keygen_fingerprint(key)
    # Without the cached entry show reads the vault file in place, still no copy in TMPDIR.
    del st["versions"][-1]["ssh_key"]
    tok_home.state_file("k").write_text(json.dumps(st))
    assert json.loads(cli("show", "k", "--json").stdout)["value"] == shown
    assert list(empty_tmpdir.iterdir()) == []
    assert not any(tok_home.scratch_dir.iterdir())


def test_ssh_key_rotation_caches_new_key_and_checks_inside_the_home(cli, tok_home, make_ssh_key,
                                                                    empty_tmpdir):
    first, second = make_ssh_key("a"), make_ssh_key("b")
    assert cli("add", "k", "--kind", "ssh-key", "--from-file", str(first)).exit_code == 0
    assert cli("set", "k", "--from-file", str(second), "--yes").exit_code == 0
    assert list(empty_tmpdir.iterdir()) == []
    st = json.loads(tok_home.state_file("k").read_text())
    cached = st["versions"][-1]["ssh_key"]
    assert f"{cached['type']} {cached['fingerprint']}" == _keygen_fingerprint(second)
    assert json.loads(cli("show", "k", "--json").stdout)["value"] == _keygen_fingerprint(second)
    assert tok_home.scratch_dir.is_dir() and not any(tok_home.scratch_dir.iterdir())


def test_add_whitespace_only_password_refused(cli, tok_home):
    r = cli("add", "db", "--kind", "password", "--stdin", input="    \n")
    assert r.exit_code == 1 and "only whitespace" in r.stderr
    assert json.loads(cli("list", "--json").stdout) == []


# ---- kinds: adopting an ssh-key .tkn ------------------------------------------------------------


@pytest.mark.parametrize("damage", [lambda t: t.replace("\n", "\r\n"),
                                    lambda t: t.rstrip("\n"),
                                    lambda t: t + "\n\n"],
                         ids=["crlf", "no-final-newline", "extra-newlines"])
def test_adopt_ssh_key_rewrites_to_stored_form(cli, tok_home, make_ssh_key, damage):
    key = make_ssh_key()
    tok_home.token_file("k").write_bytes(damage(key.read_text()).encode())
    tok_home.token_file("k").chmod(0o600)
    r = cli("add", "k", "--kind", "ssh-key", "--adopt")
    assert r.exit_code == 0, r.output
    assert "warning: rewrote k.tkn in the stored form of an ssh-key (line ends)" in r.stderr
    assert tok_home.token_file("k").read_bytes() == key.read_bytes()  # what ssh reads
    assert _env_is(cli, "k", key.read_text())
    assert json.loads(cli("show", "k", "--json").stdout)["value"].startswith("ED25519 SHA256:")


def test_adopt_ssh_key_already_in_stored_form_is_left_alone(cli, tok_home, make_ssh_key):
    key = make_ssh_key()
    tok_home.token_file("k").write_text(key.read_text())
    r = cli("add", "k", "--kind", "ssh-key", "--adopt")
    assert r.exit_code == 0, r.output
    assert "rewrote" not in r.stderr


@pytest.mark.parametrize("what", ["public", "garbage"])
def test_adopt_non_private_key_refused_file_untouched(cli, tok_home, make_ssh_key, what):
    key = make_ssh_key()
    raw = (key.with_suffix(".pub").read_bytes() if what == "public"
           else b"GARBAGE_NOT_A_KEY\r\nsecond line")
    tok_home.token_file("k").write_bytes(raw)
    r = cli("add", "k", "--kind", "ssh-key", "--adopt")
    assert r.exit_code == 1 and "not an SSH private key" in r.stderr
    assert tok_home.token_file("k").read_bytes() == raw
    assert json.loads(cli("list", "--json").stdout) == []
    assert "GARBAGE" not in r.output and raw.split()[1].decode() not in r.output


def test_from_file_refuses_a_device(cli, tok_home):
    r = cli("add", "t", "--from-file", os.devnull)
    assert r.exit_code == 1 and "is not a regular file" in r.stderr
    assert json.loads(cli("list", "--json").stdout) == []


def test_from_file_refuses_a_fifo(cli, tok_home, tmp_path):
    fifo = tmp_path / "pipe"
    os.mkfifo(fifo)
    r = cli("add", "t", "--from-file", str(fifo))  # must not block waiting for a writer
    assert r.exit_code == 1 and "is not a regular file" in r.stderr


def test_from_file_refuses_more_than_1_mib(cli, tok_home, tmp_path):
    big = tmp_path / "big"
    big.write_bytes(b"BIGSECRET" + b"x" * (1024 * 1024))
    r = cli("add", "t", "--from-file", str(big))
    assert r.exit_code == 1 and "larger than 1 MiB" in r.stderr and "BIGSECRET" not in r.output
    exact = tmp_path / "exact"
    exact.write_bytes(b"x" * (1024 * 1024))
    r = cli("add", "u", "--from-file", str(exact))
    assert "larger than" not in r.stderr and r.exit_code == 0, r.output
