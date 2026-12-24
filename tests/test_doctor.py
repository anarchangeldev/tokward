"""`tok doctor`: checks every connection live and changes nothing but the audit log."""

import json
import os
from datetime import date, timedelta
from pathlib import Path

import pytest
from fakeplugins import make_plugin
from typer.testing import CliRunner

from tokward import redact
from tokward.cli import app

V = "DOCTOR_value_abc0123456"


def tok(*args, input=None):
    return CliRunner().invoke(app, list(args), input=input)


def items(result):
    return {(i["area"], i["name"]): i for i in json.loads(result.stdout)["items"]}


@pytest.fixture
def home(tok_home, monkeypatch):
    """A home where setup is done (jobs and vault included)."""
    bindir = Path(os.environ["HOME"]) / "bin"
    bindir.mkdir()
    (bindir / "tok").write_text("#!/bin/sh\n")
    (bindir / "tok").chmod(0o755)
    monkeypatch.setenv("PATH", f"{bindir}:{os.environ['PATH']}")
    assert tok("setup", "--yes").exit_code == 0
    return tok_home


def add(home, check="exit 0", name="svc"):
    make_plugin(home, "check", f"chk-{name}", check)
    assert tok("add", name, "--stdin", input=V + name + "\n").exit_code == 0
    with home.manifest.open("a") as f:
        f.write(f'\n[tokens.{name}.check]\nplugin = "chk-{name}"\n')


def snapshot(home):
    return {p: (p.read_bytes(), p.stat().st_mode) for p in home.root.rglob("*")
            if p.is_file() and not p.name.startswith("audit.log")}


def test_everything_fine_is_exit_0(home):
    add(home, "echo '{\"valid\": true}'")
    r = tok("doctor", "--json")
    assert r.exit_code == 0, r.output
    got = items(r)
    assert got["check", "svc"]["state"] == "ok"
    assert got["audit", "log"]["state"] == "ok"
    assert got["leaks", "tok files"]["state"] == "ok"


def test_rejected_token_is_a_problem_with_a_fix(home):
    add(home, "echo '{\"valid\": false}'; exit 1")
    r = tok("doctor")
    assert r.exit_code == 1
    assert "✗" in r.stdout and "tok set svc" in r.stdout


def test_unverifiable_token_is_exit_2(home):
    add(home, "exit 2")
    r = tok("doctor", "--json")
    assert r.exit_code == 2
    assert items(r)["check", "svc"]["state"] == "unknown"


def test_changes_nothing_but_the_audit_log(home):
    add(home, "echo '{\"valid\": false}'; exit 1")
    before = snapshot(home)
    tok("doctor")
    assert snapshot(home) == before
    last = json.loads(home.audit_log.read_text().splitlines()[-1])
    assert last["action"] == "doctor" and last["details"]["checked"] == ["svc"]


def test_does_not_repair_permissions_but_reports_them(home):
    add(home, "exit 0")
    home.token_file("svc").chmod(0o644)
    r = tok("doctor", "--json")
    assert home.token_file("svc").stat().st_mode & 0o777 == 0o644
    assert items(r)["setup", "home"]["state"] == "problem"


def test_does_not_create_a_missing_home(tmp_path, monkeypatch):
    monkeypatch.setenv("TOK_HOME", str(tmp_path / "none"))
    assert tok("doctor").exit_code == 1
    assert not (tmp_path / "none").exists()


def test_optional_setup_steps_are_not_problems(home):
    (Path.home() / ".zshrc").write_text("")
    r = tok("doctor", "--json")
    assert r.exit_code == 0, r.output
    assert items(r)["setup", "completion"]["state"] == "info"
    assert items(r)["setup", "shell"]["state"] == "info"


def test_shell_is_a_problem_once_a_token_needs_it(home):
    add(home, "exit 0")
    assert tok("expose", "add", "svc", "env-file", "var=SVC").exit_code == 0
    (Path.home() / ".zshrc").write_text("")
    r = tok("doctor", "--json")
    assert r.exit_code == 1 and items(r)["setup", "shell"]["state"] == "problem"


def test_broken_expose_is_a_problem(home):
    add(home, "exit 0")
    make_plugin(home, "expose", "gone", 'echo \'{"kind": "live", "state": "missing"}\'')
    with home.manifest.open("a") as f:
        f.write('[[tokens.svc.expose]]\nplugin = "gone"\n')
    r = tok("doctor", "--json")
    assert r.exit_code == 1
    assert items(r)["expose", "svc [1] gone"]["state"] == "problem"


def test_broken_audit_chain_is_a_problem(home):
    lines = home.audit_log.read_text().splitlines()
    home.audit_log.write_text("\n".join(lines[1:]) + "\n")
    r = tok("doctor", "--json")
    assert r.exit_code == 1 and items(r)["audit", "log"]["state"] == "problem"


@pytest.mark.parametrize("where", ["var/jobs.log", "var/state/svc.json", "config/tokens.toml"])
def test_a_value_outside_the_vault_is_a_leak(home, where):
    add(home, "exit 0")
    path = home.root / where
    text = path.read_text() if path.exists() else ""
    if where.endswith(".json"):
        path.write_text(json.dumps(json.loads(text) | {"x": V + "svc"}))
    else:
        path.write_text(text + f"\n# {V}svc\n")
    r = tok("doctor")
    assert r.exit_code == 1
    assert where in r.stdout and "svc" in r.stdout
    assert V not in r.output


def test_an_archived_value_in_a_log_is_a_leak_too(home):
    add(home, "echo '{\"valid\": true}'")
    assert tok("set", "svc", "--stdin", input="ANOTHER_value_987654\n").exit_code == 0
    home.jobs_log.write_text(f"old {V}svc\n")
    r = tok("doctor")
    assert r.exit_code == 1 and "jobs.log" in r.stdout and V not in r.output


def test_a_value_with_json_escapes_is_found(home):
    value = 'pa"ss\\word-9876'
    assert tok("add", "db", "--kind", "password", "--stdin", input=value + "\n").exit_code == 0
    home.jobs_log.write_text(json.dumps({"m": value}))
    assert "jobs.log" in tok("doctor").stdout


def test_missing_value_file_is_a_problem(home):
    add(home, "exit 0")
    home.token_file("svc").unlink()
    r = tok("doctor", "--json")
    assert r.exit_code == 1 and items(r)["token", "svc"]["state"] == "problem"


def test_corrupt_state_is_reported_not_fatal_and_stays(home):
    add(home, "exit 0")
    home.state_file("svc").write_text("{")
    home.global_state_file.write_text("{")
    r = tok("doctor", "--json")
    assert r.exit_code == 1 and items(r)["token", "svc"]["state"] == "problem"
    assert home.global_state_file.read_text() == "{"


def test_backup_never_made_is_a_problem_and_unset_is_advice(home, tmp_path):
    assert items(tok("doctor", "--json"))["backup", "daily"]["state"] == "info"
    home.settings.write_text(f'[backup]\ndir = "{tmp_path / "b"}"\n')
    r = tok("doctor", "--json")
    assert r.exit_code == 1 and items(r)["backup", "daily"]["state"] == "problem"


def test_retired_tokens_are_left_alone(home):
    add(home, "exit 1")
    assert tok("edit", "svc", "retired=true").exit_code == 0
    r = tok("doctor", "--json")
    assert r.exit_code == 0, r.output
    assert ("check", "svc") not in items(r)


def test_checks_run_side_by_side(home, tmp_path):
    """Each check waits until the other one has started."""
    for me, other in (("a", "b"), ("b", "a")):
        add(home, f"touch {tmp_path}/{me}\nfor i in $(seq 50); do\n"
                  f"[ -e {tmp_path}/{other} ] && {{ echo '{{}}'; exit 0; }}; sleep 0.1; done\nexit 2",
            name=me)
    for f in ("a", "b"):
        (tmp_path / f).unlink(missing_ok=True)
    got = items(tok("doctor", "--json"))
    assert got["check", "a"]["state"] == got["check", "b"]["state"] == "ok"


def test_a_value_that_is_a_word_in_a_name_is_not_given_away_by_the_mask(home):
    """Masking 'reader' in 'db_reader_x' would tell whoever knows the names what the value is."""
    assert tok("add", "db_readerword_x", "--kind", "password", "--stdin",
               input="readerword\n").exit_code == 0
    make_plugin(home, "check", "echoes", 'v=$(cat); echo "{\\"message\\": \\"got <$v>\\"}"')
    with home.manifest.open("a") as f:
        f.write('\n[tokens.db_readerword_x.check]\nplugin = "echoes"\n')
    for args in (["--all"], ["--json"]):
        redact.clear()  # `tok add` ran in this same process
        out = tok("doctor", *args).stdout
        assert "db_readerword_x" in out and "db_***_x" not in out
        assert "got <***>" in out  # what a plugin says is still masked


def test_the_list_is_short_unless_asked_for(home):
    add(home, "echo '{}'", name="fine")
    add(home, "echo '{}'; exit 1", name="bad")
    short = tok("doctor").stdout
    lines = [" ".join(line.split()) for line in short.splitlines()]
    assert "✓ check 1 fine" in lines and any(ln.startswith("✗ check bad") for ln in lines)
    assert "value stored" not in short
    assert "value stored" in tok("doctor", "--all").stdout


def test_short_values_are_counted_not_named(home):
    assert tok("add", "pin", "--kind", "password", "--stdin", input="ab12\n").exit_code == 0
    home.jobs_log.write_text("ab12\n")
    item = items(tok("doctor", "--json"))["leaks", "tok files"]
    assert item["state"] == "ok" and "1 too short" in item["message"]


@pytest.mark.parametrize("broken", ["value", "state-list", "state-expose", "state-mode",
                                    "config-mode", "audit-mode", "check-argument"])
def test_a_broken_piece_is_reported_and_the_rest_still_checked(home, broken):
    add(home, "echo '{}'", name="bad")
    add(home, "echo '{}'", name="good")
    state = home.state_file("bad")
    extra = home.config_dir / "extra"
    if broken == "value":
        home.token_file("bad").write_bytes(b"\xff\xfe")
    elif broken == "state-list":
        state.write_text('{"versions": ["x"]}')
    elif broken == "state-expose":
        state.write_text('{"versions": 5}')
    elif broken == "state-mode":
        state.chmod(0)
    elif broken == "config-mode":
        extra.write_text("x")
        extra.chmod(0)
    elif broken == "audit-mode":
        home.audit_log.chmod(0)
    else:
        home.manifest.write_text(home.manifest.read_text().replace(
            'plugin = "chk-bad"', 'plugin = "chk-bad"\nurl = "a\\u0000b"'))
    r = tok("doctor", "--json")
    assert r.exit_code in (1, 2), r.output
    got = items(r)
    assert got["token", "good"]["state"] == got["check", "good"]["state"] == "ok"
    assert ("leaks", "tok files") in got or r.exit_code == 1


def test_an_archived_value_in_a_plugin_message_is_masked(home):
    add(home, "echo '{\"valid\": true}'")
    assert tok("set", "svc", "--stdin", "--yes", input="ANOTHER_value_987654\n").exit_code == 0
    make_plugin(home, "expose", "talks",
                f'echo \'{{"kind": "live", "state": "ok", "message": "holds {V}svc"}}\'')
    with home.manifest.open("a") as f:
        f.write('[[tokens.svc.expose]]\nplugin = "talks"\n')
    for args in (["--all"], ["--json"]):
        redact.clear()
        r = tok("doctor", *args)
        assert "holds ***" in r.stdout and V not in r.output


def test_a_value_in_an_error_is_masked(home, monkeypatch):
    add(home, "echo '{}'")
    redact.clear()

    def boom(ctx, known):
        raise RuntimeError(f"cannot read {V}svc")

    monkeypatch.setattr("tokward.leaks.in_home", boom)
    r = tok("doctor")
    assert "cannot read ***" in r.output and V not in r.output
    monkeypatch.setattr("tokward.scan.run", lambda ctx, paths: boom(ctx, ctx.storage.read("svc")))
    redact.clear()
    r = tok("scan")
    assert r.exit_code == 1 and "cannot read ***" in r.output and V not in r.output
    assert V not in home.audit_log.read_text()


def test_a_missing_fingerprint_key_is_reported_and_not_made_again(home):
    assert tok("add", "db", "--kind", "password", "--stdin", input="pass word 9876\n").exit_code == 0
    home.fingerprint_key.unlink()
    r = tok("doctor", "--json")
    assert r.exit_code == 1 and "fingerprint-key" in items(r)["token", "db"]["message"]
    assert not home.fingerprint_key.exists()


def test_the_expiry_the_live_check_reports_counts(home):
    tomorrow = (date.today() + timedelta(days=1)).isoformat()
    add(home, f'echo \'{{"valid": true, "expires": "{tomorrow}"}}\'')
    r = tok("doctor", "--json")
    assert r.exit_code == 1 and tomorrow in items(r)["token", "svc"]["message"]


def test_a_damaged_archived_value_is_not_a_clean_result(home):
    add(home, "echo '{\"valid\": true}'")
    assert tok("set", "svc", "--stdin", "--yes", input="ANOTHER_value_987654\n").exit_code == 0
    next(home.archive_dir("svc").glob("*.tkn")).write_bytes(b"\xff\xfe")
    item = items(tok("doctor", "--json"))["leaks", "tok files"]
    assert item["state"] == "unknown" and "svc" in item["message"]
