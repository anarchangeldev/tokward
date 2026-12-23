"""tok delete / resurrect / purge / list --deleted: the trash."""

import hashlib
import json
import stat
import sys
from datetime import UTC, datetime, timedelta

import pytest
from typer.testing import CliRunner

from tokward import cli as cli_module
from tokward import trash as trash_module
from tokward.cli import app
from tokward.paths import TokHome

V1 = "TRASHVALUE_first_0001112"
V2 = "TRASHVALUE_second_222333"
OTHER = "TRASHOTHER_value_4445556"
SHA = "import hashlib, os; print(hashlib.sha256(os.environ['V'].encode()).hexdigest())"


@pytest.fixture
def cli():
    runner = CliRunner()

    def invoke(*args, input=None):
        return runner.invoke(app, list(args), input=input)

    return invoke


@pytest.fixture
def svc(cli, tok_home):
    """svc with two versions (one archived) and a commented manifest, plus a token `other`."""
    assert cli("add", "svc", "--stdin", input=V1 + "\n").exit_code == 0
    assert cli("set", "svc", "--stdin", "--yes", input=V2 + "\n").exit_code == 0
    assert cli("add", "other", "--stdin", input=OTHER + "\n").exit_code == 0
    text = tok_home.manifest.read_text()
    tok_home.manifest.write_text("# my tokens\n" + text.replace(
        "[tokens.svc]", "[tokens.svc]  # the service\n# inside the table").replace(
        "[tokens.other]", "# about other\n[tokens.other]  # other one"))
    return tok_home


def _sha(value):
    return hashlib.sha256(value.encode()).hexdigest()


def _value_sha(cli, name):
    r = cli("run", f"{name}=V", "--", sys.executable, "-c", SHA)
    assert r.exit_code == 0, r.output
    return r.stdout.strip()


def _snapshot(home: TokHome):
    """Manifest bytes and the list of file names (never their contents) under TOK_HOME."""
    files = sorted(str(p.relative_to(home.root)) for p in home.root.rglob("*")
                   if p.name != "audit.log" and not p.name.endswith(".lock"))
    return home.manifest.read_bytes(), files


def _trash_dirs(home):
    return sorted(p for p in home.trash_root.iterdir()) if home.trash_root.is_dir() else []


def _audit(cli, action):
    return [x for x in json.loads(cli("audit", "--json").stdout) if x["action"] == action]


# ---- delete to the trash -------------------------------------------------------------------


def test_delete_moves_everything_to_the_trash(cli, svc):
    before_other = svc.manifest.read_text().split("# about other")[1]
    r = cli("delete", "svc", "--yes")
    assert r.exit_code == 0, r.output
    assert "deleted svc" in r.stdout and "tok resurrect svc" in r.stdout
    for p in (svc.token_file("svc"), svc.archive_dir("svc"), svc.state_file("svc")):
        assert not p.exists()
    [entry] = _trash_dirs(svc)
    assert entry.name.startswith("svc-") and entry.name.endswith("Z")
    assert stat.S_IMODE(entry.stat().st_mode) == 0o700
    assert stat.S_IMODE(svc.trash_root.stat().st_mode) == 0o700
    rel = lambda p: entry / p.relative_to(svc.root)
    assert rel(svc.token_file("svc")).is_file()
    assert len(list(rel(svc.archive_dir("svc")).glob("*.tkn"))) == 1
    assert rel(svc.state_file("svc")).is_file()
    assert stat.S_IMODE((entry / "entry.toml").stat().st_mode) == 0o600
    saved = (entry / "entry.toml").read_text()
    assert "[tokens.svc]  # the service\n# inside the table" in saved
    assert 'name = "svc"' in saved and "deleted_at" in saved and "actor" in saved
    assert not (entry / "deleting").exists()

    after = svc.manifest.read_text()
    assert after.startswith("# my tokens\n") and "tokens.svc" not in after
    assert after.split("# about other")[1] == before_other

    assert "svc" not in [t["name"] for t in json.loads(cli("list", "--json").stdout)]
    assert cli("status").stdout.count("svc") == 0
    deleted = json.loads(cli("list", "--deleted", "--json").stdout)
    assert deleted == [{"name": "svc", "deleted": deleted[0]["deleted"], "kind": "token",
                        "versions": 1, "state": "deleted", "trash": entry.name}]
    assert "svc" in cli("list", "--deleted").stdout
    [rec] = _audit(cli, "delete")
    assert rec["token"] == "svc" and rec["details"] == {"trash": entry.name}
    assert _audit(cli, "set")  # earlier records stay
    assert V1 not in r.output and V2 not in r.output


def test_delete_summary_and_answer_no_changes_nothing(cli, svc, monkeypatch):
    assert cli("expose", "add", "svc", "env-file", "var=SVC_TOKEN").exit_code == 0
    monkeypatch.setattr(cli_module, "_interactive", lambda: True)
    before = _snapshot(svc)
    r = cli("delete", "svc", input="n\n")
    assert r.exit_code == 1
    assert "archived versions: 1" in r.stdout and "env-file var=SVC_TOKEN" in r.stdout
    assert "svc.tkn" in r.stdout and "nothing changed" in r.stdout
    assert _snapshot(svc) == before

    r = cli("delete", "svc", input="y\n")
    assert r.exit_code == 0, r.output
    assert len(_trash_dirs(svc)) == 1


def test_delete_without_terminal_or_flags_is_refused(cli, svc):
    before = _snapshot(svc)
    r = cli("delete", "svc")
    assert r.exit_code == 1
    assert "--yes" in r.stderr and "--force" in r.stderr
    assert _snapshot(svc) == before


def test_delete_yes_and_force_together_refused(cli, svc):
    before = _snapshot(svc)
    r = cli("delete", "svc", "--yes", "--force")
    assert r.exit_code == 2
    assert _snapshot(svc) == before


@pytest.mark.parametrize("case", ["unknown", "rotation", "rename"])
def test_delete_refusals_change_nothing(cli, svc, case, monkeypatch):
    name = "svc"
    if case == "unknown":
        name = "nope"
    elif case == "rotation":
        svc.journal_file("svc").write_text(json.dumps({"step": "staged", "source": "set"}))
    else:
        from tokward import rename as rename_module
        with monkeypatch.context() as m:
            m.setattr(rename_module, "_rename_manifest", lambda *a, **kw: 1 / 0)
            assert cli("rename", "svc", "svc_api").exit_code == 1
        name = "svc"
    before = _snapshot(svc)
    for args in (("delete", name, "--yes"), ("delete", name, "--force"),
                 ("delete", name, "--dry-run")):
        r = cli(*args)
        assert r.exit_code == 1, (args, r.output)
        assert _snapshot(svc) == before
    assert {"unknown": "unknown token", "rotation": "--resume",
            "rename": "unfinished rename"}[case] in r.stderr


def test_delete_dry_run_changes_nothing(cli, svc):
    before = _snapshot(svc)
    r = cli("delete", "svc", "--dry-run")
    assert r.exit_code == 0, r.output
    assert "dry run, nothing changed" in r.stdout and "trash" in r.stdout
    assert _snapshot(svc) == before
    assert not _audit(cli, "delete")


def test_delete_force_removes_for_good(cli, svc):
    r = cli("delete", "svc", "--force")
    assert r.exit_code == 0, r.output
    assert "for good" in r.stdout
    assert not svc.token_file("svc").exists() and not svc.archive_dir("svc").exists()
    assert not svc.state_file("svc").exists()
    assert _trash_dirs(svc) == []
    assert "tokens.svc" not in svc.manifest.read_text()
    [rec] = _audit(cli, "delete")
    assert rec["details"] == {"force": True}
    assert json.loads(cli("list", "--deleted", "--json").stdout) == []


# ---- exposes ---------------------------------------------------------------------------------


def test_delete_regenerates_env_file_and_git_hosts(cli, svc):
    assert cli("expose", "add", "svc", "env-file", "var=SVC_TOKEN").exit_code == 0
    assert cli("expose", "add", "other", "env-file", "var=OTHER_TOKEN").exit_code == 0
    assert cli("expose", "add", "svc", "git-helper", "host=example.test",
               "username=u").exit_code == 0
    assert "SVC_TOKEN" in svc.env_zsh.read_text()
    assert cli("delete", "svc", "--yes").exit_code == 0
    env = svc.env_zsh.read_text()
    assert "SVC_TOKEN" not in env and "OTHER_TOKEN" in env
    assert svc.git_hosts.read_text() == ""


def test_delete_regenerates_ssh_config(cli, tok_home, make_ssh_key):
    assert cli("add", "github_ssh", "--kind", "ssh-key", "--from-file",
               str(make_ssh_key())).exit_code == 0
    assert cli("expose", "add", "github_ssh", "ssh-config", "host=github.com").exit_code == 0
    assert "github.com" in tok_home.ssh_config.read_text()
    r = cli("delete", "github_ssh", "--yes")
    assert r.exit_code == 0, r.output
    assert "github.com" not in tok_home.ssh_config.read_text()


def test_delete_warns_for_foreign_copies_and_leaves_them(cli, svc, tmp_path):
    (svc.templates_dir / "svc.tmpl").write_text("token={{ token }}\n")
    target = tmp_path / "rendered.conf"
    assert cli("expose", "add", "svc", "template", f"target={target}",
               "source=svc.tmpl").exit_code == 0
    script = tmp_path / "deploy.sh"
    script.write_text(f'cat "{svc.token_file("svc")}"\n')
    assert cli("expose", "add", "svc", "file-ref", f"path={script}").exit_code == 0
    rendered, ref = target.read_bytes(), script.read_bytes()

    r = cli("delete", "svc", "--yes")
    assert r.exit_code == 0, r.output
    assert f"template target={target}" in r.stdout  # listed before the delete
    warnings = [line for line in r.stderr.splitlines() if line.startswith("warning:")]
    assert any(str(target) in w and "still holds the value" in w for w in warnings)
    assert any(str(script) in w and "reference" in w for w in warnings)
    assert target.read_bytes() == rendered and script.read_bytes() == ref
    assert V2 not in r.output


# ---- crash safety ----------------------------------------------------------------------------


def test_delete_crash_before_the_manifest_is_finished_by_a_rerun(cli, svc, monkeypatch):
    assert cli("expose", "add", "svc", "env-file", "var=SVC_TOKEN").exit_code == 0

    def crash(*a, **kw):
        raise OSError("simulated crash")

    with monkeypatch.context() as m:
        m.setattr(trash_module, "_remove_from_manifest", crash)
        assert cli("delete", "svc", "--yes").exit_code == 1
    # The value is in the trash, not lost; the manifest still names svc.
    [entry] = _trash_dirs(svc)
    assert (entry / svc.token_file("svc").relative_to(svc.root)).is_file()
    assert (entry / "deleting").exists() and (entry / "entry.toml").exists()
    assert "[tokens.svc]" in svc.manifest.read_text()
    assert "unfinished delete of svc" in cli("status").stderr
    # Meanwhile nothing else may touch svc.
    r = cli("set", "svc", "--stdin", "--yes", input="TRASHVALUE_third_7778889\n")
    assert r.exit_code == 1 and "unfinished delete" in r.stderr
    assert json.loads(cli("list", "--deleted", "--json").stdout)[0]["state"] == "deleting"

    r = cli("delete", "svc", "--yes")
    assert r.exit_code == 0, r.output
    assert "interrupted" in r.stdout
    assert _trash_dirs(svc) == [entry] and not (entry / "deleting").exists()
    assert "tokens.svc" not in svc.manifest.read_text()
    assert "SVC_TOKEN" not in svc.env_zsh.read_text()
    assert len(_audit(cli, "delete")) == 1

    assert cli("resurrect", "svc").exit_code == 0
    assert _value_sha(cli, "svc") == _sha(V2)


# ---- resurrect -------------------------------------------------------------------------------


def test_resurrect_round_trip(cli, svc):
    assert cli("expose", "add", "svc", "env-file", "var=SVC_TOKEN").exit_code == 0
    history = json.loads(cli("history", "svc", "--json").stdout)
    manifest = svc.manifest.read_text()
    assert cli("delete", "svc", "--yes").exit_code == 0
    [entry] = _trash_dirs(svc)

    r = cli("resurrect", "svc")
    assert r.exit_code == 0, r.output
    assert entry.name in r.stdout and "env-file" in r.stdout
    assert _value_sha(cli, "svc") == _sha(V2)
    assert json.loads(cli("history", "svc", "--json").stdout) == history
    assert "SVC_TOKEN" in svc.env_zsh.read_text()
    restored = svc.manifest.read_text()
    assert "[tokens.svc]  # the service\n# inside the table" in restored
    table = manifest[manifest.index("[tokens.svc]"):manifest.index("# about other")]
    assert table.strip() in restored
    assert _trash_dirs(svc) == []
    [rec] = _audit(cli, "resurrect")
    assert rec["token"] == "svc" and rec["details"] == {"trash": entry.name}
    assert V1 not in r.output and V2 not in r.output


def test_resurrect_refuses_when_the_name_exists_again(cli, svc):
    assert cli("delete", "svc", "--yes").exit_code == 0
    assert cli("add", "svc", "--stdin", input="TRASHVALUE_new_000999888\n").exit_code == 0
    before = _snapshot(svc)
    r = cli("resurrect", "svc")
    assert r.exit_code == 1
    assert "tok rename svc" in r.stderr
    assert _snapshot(svc) == before


def test_resurrect_refuses_an_orphan_path_and_unknown_name(cli, svc):
    assert cli("delete", "svc", "--yes").exit_code == 0
    svc.archive_dir("svc").mkdir(mode=0o700)
    before = _snapshot(svc)
    assert cli("resurrect", "svc").exit_code == 1
    r = cli("resurrect", "nope")
    assert r.exit_code == 1 and "no trash entry" in r.stderr
    assert _snapshot(svc) == before


def test_resurrect_picks_the_newest_entry(cli, svc, monkeypatch):
    t0 = datetime(2026, 1, 1, tzinfo=UTC)
    monkeypatch.setattr(trash_module, "_now", lambda: t0)
    assert cli("delete", "svc", "--yes").exit_code == 0
    assert cli("add", "svc", "--stdin", input="TRASHVALUE_newer_0001234\n").exit_code == 0
    monkeypatch.setattr(trash_module, "_now", lambda: t0 + timedelta(days=1))
    assert cli("delete", "svc", "--yes").exit_code == 0
    assert len(_trash_dirs(svc)) == 2
    assert cli("resurrect", "svc").exit_code == 0
    assert _value_sha(cli, "svc") == _sha("TRASHVALUE_newer_0001234")
    [left] = _trash_dirs(svc)
    assert "20260101T" in left.name


def test_resurrect_and_purge_complete_trash_names(cli, svc):
    assert cli("delete", "svc", "--yes").exit_code == 0

    def offers(line):
        r = CliRunner().invoke(app, [], prog_name="tok",
                               env={"_TOK_COMPLETE": "complete_tokzsh",
                                    "_TYPER_COMPLETE_ARGS": line})
        return [x.split("\t")[0] for x in r.stdout.splitlines() if x]

    assert offers("tok resurrect ") == ["svc"]
    assert offers("tok purge ") == ["svc"]
    assert offers("tok delete ") == ["other"]


# ---- purge -----------------------------------------------------------------------------------


def _two_deleted(cli, svc, monkeypatch):
    t0 = datetime.now(UTC) - timedelta(days=40)
    with monkeypatch.context() as m:
        m.setattr(trash_module, "_now", lambda: t0)
        assert cli("delete", "svc", "--yes").exit_code == 0
    assert cli("delete", "other", "--yes").exit_code == 0
    return _trash_dirs(svc)


def test_purge_all_with_yes(cli, svc, monkeypatch):
    entries = _two_deleted(cli, svc, monkeypatch)
    r = cli("purge", "--yes")
    assert r.exit_code == 0, r.output
    assert _trash_dirs(svc) == []
    recs = _audit(cli, "purge")
    assert sorted(x["token"] for x in recs) == ["other", "svc"]
    assert sorted(x["details"]["trash"] for x in recs) == sorted(e.name for e in entries)
    r = cli("purge", "--yes")
    assert r.exit_code == 0 and "nothing to purge" in r.stdout


def test_purge_by_name_and_older_than(cli, svc, monkeypatch):
    _two_deleted(cli, svc, monkeypatch)
    assert cli("purge", "--older-than", "30d", "--yes").exit_code == 0
    assert [e.name for e in trash_module.entries(svc)] == ["other"]
    assert cli("purge", "svc", "--yes").stdout.strip() == "nothing to purge"
    assert cli("purge", "other", "--yes").exit_code == 0
    assert _trash_dirs(svc) == []


def test_purge_needs_terminal_or_yes(cli, svc, monkeypatch):
    _two_deleted(cli, svc, monkeypatch)
    before = _snapshot(svc)
    r = cli("purge")
    assert r.exit_code == 1 and "--yes" in r.stderr
    assert cli("purge", "--dry-run").exit_code == 0
    assert _snapshot(svc) == before
    monkeypatch.setattr(cli_module, "_interactive", lambda: True)
    assert cli("purge", input="n\n").exit_code == 1
    assert _snapshot(svc) == before
    assert cli("purge", "svc", input="y\n").exit_code == 0
    assert [e.name for e in trash_module.entries(svc)] == ["other"]


def test_purge_skips_an_unfinished_delete(cli, svc, monkeypatch):
    with monkeypatch.context() as m:
        m.setattr(trash_module, "_remove_from_manifest", lambda *a, **kw: 1 / 0)
        assert cli("delete", "svc", "--yes").exit_code == 1
    r = cli("purge", "--yes")
    assert r.exit_code == 0
    assert "skipping" in r.stderr and "nothing to purge" in r.stdout
    assert len(_trash_dirs(svc)) == 1


# ---- the rest of tok ignores the trash -------------------------------------------------------


def test_trashed_files_are_not_tokens(cli, svc):
    assert cli("delete", "svc", "--yes").exit_code == 0
    from tokward import jobs
    from tokward.context import Ctx
    from tokward.setup import unregistered

    ctx = Ctx.load()
    assert ctx.storage.names() == ["other"]
    assert unregistered(ctx) == []
    assert ctx.home.problems() == []
    r = cli("setup", "--check")
    assert "svc" not in r.output
    notices = jobs.run_due(ctx, datetime.now(UTC))
    assert all("svc" not in str(n) for n in notices)
    assert cli("audit", "verify").exit_code == 0


def test_add_refused_during_unfinished_delete(cli, svc, monkeypatch):
    from tokward import tokenops

    with monkeypatch.context() as m:  # crash after the manifest edit
        m.setattr(tokenops, "regenerate_maps", lambda *a, **kw: 1 / 0)
        assert cli("delete", "svc", "--yes").exit_code == 1
    assert "tokens.svc" not in svc.manifest.read_text()
    before = _snapshot(svc)
    r = cli("add", "svc", "--stdin", input="TRASHVALUE_x_00011122233\n")
    assert r.exit_code == 1 and "unfinished delete" in r.stderr
    r = cli("delete", "svc", "--force")
    assert r.exit_code == 1 and "--yes" in r.stderr
    assert cli("resurrect", "svc").exit_code == 1
    assert _snapshot(svc) == before
    assert cli("delete", "svc", "--yes").exit_code == 0
    assert len(_audit(cli, "delete")) == 1


# ---- manifest table removal ------------------------------------------------------------------


@pytest.mark.parametrize("entry", [
    'svc = { description = "inline" }\n',
    'svc.description = "dotted"\n',
])
def test_delete_refuses_an_unremovable_entry_before_moving_anything(cli, svc, entry):
    svc.manifest.write_text("[tokens]\n" + entry)
    before = _snapshot(svc)
    r = cli("delete", "svc", "--yes")
    assert r.exit_code != 0 and "by hand" in r.stderr
    assert _snapshot(svc) == before


def test_manifest_remove_and_insert_round_trip(tok_home):
    from tokward.manifest import Manifest

    text = ('# head\n[tokens.a]\ndescription = "A"\n\n[tokens.svc]  # s\n# in\n'
            'description = "S"\n[tokens.svc.rotate]\nplugin = "manual"\n'
            '[[tokens.svc.expose]]\nplugin = "env-file"\nvar = "X"\n\n# about z\n'
            '[tokens.z]\ndescription = "Z"\n')
    tok_home.manifest.write_text(text)
    m = Manifest.load(tok_home.manifest)
    entry = m.remove_token("svc", {"name": "svc"})
    assert list(m.tokens) == ["a", "z"]
    assert "# about z\n[tokens.z]" in m._doc.as_string()
    assert entry.startswith('[trash]\nname = "svc"\n')
    m.insert_token("svc", entry)
    assert m.tokens["svc"].rotate.plugin == "manual"
    assert m._doc.as_string().endswith(
        "\n\n" + text[text.index("[tokens.svc]"):text.index("\n# about z")])


def test_delete_the_only_token_and_resurrect_it(cli, tok_home):
    assert cli("add", "solo", "--stdin", input="TRASHVALUE_solo_00099988\n").exit_code == 0
    assert cli("delete", "solo", "--yes").exit_code == 0
    assert json.loads(cli("list", "--json").stdout) == []
    assert cli("resurrect", "solo").exit_code == 0
    assert _value_sha(cli, "solo") == _sha("TRASHVALUE_solo_00099988")


def test_resurrect_crash_before_the_manifest_is_finished_by_a_rerun(cli, svc, monkeypatch):
    assert cli("delete", "svc", "--yes").exit_code == 0
    with monkeypatch.context() as m:
        m.setattr(trash_module, "_insert_into_manifest", lambda *a, **kw: 1 / 0)
        assert cli("resurrect", "svc").exit_code == 1
    assert svc.token_file("svc").is_file() and "tokens.svc" not in svc.manifest.read_text()
    assert "unfinished resurrect of svc" in cli("status").stderr
    assert cli("purge", "--yes").stdout.strip() == "nothing to purge"
    r = cli("resurrect", "svc")
    assert r.exit_code == 0, r.output
    assert _value_sha(cli, "svc") == _sha(V2)
    assert _trash_dirs(svc) == []


# ---- fix round 1 -------------------------------------------------------------------------------


def _crash_resurrect_before_manifest(cli, monkeypatch):
    with monkeypatch.context() as m:
        m.setattr(trash_module, "_insert_into_manifest", lambda *a, **kw: 1 / 0)
        assert cli("resurrect", "svc").exit_code == 1


def test_setup_does_not_adopt_a_token_mid_resurrect(cli, svc, monkeypatch):
    from tokward.context import Ctx
    from tokward.setup import unregistered

    assert cli("expose", "add", "svc", "env-file", "var=SVC_TOKEN").exit_code == 0
    assert cli("delete", "svc", "--yes").exit_code == 0
    _crash_resurrect_before_manifest(cli, monkeypatch)
    assert svc.token_file("svc").is_file()
    assert unregistered(Ctx.load()) == []
    assert "register svc" not in cli("setup", "--check").output
    r = cli("resurrect", "svc")
    assert r.exit_code == 0, r.output
    assert "[[tokens.svc.expose]]" in svc.manifest.read_text()


def test_resurrect_resume_keeps_entry_when_the_manifest_table_differs(cli, svc, monkeypatch):
    assert cli("expose", "add", "svc", "env-file", "var=SVC_TOKEN").exit_code == 0
    assert cli("delete", "svc", "--yes").exit_code == 0
    _crash_resurrect_before_manifest(cli, monkeypatch)
    [entry] = _trash_dirs(svc)
    # Someone registered svc by hand meanwhile: a bare table, not the saved one.
    with svc.manifest.open("a") as f:
        f.write('\n[tokens.svc]\ndescription = "bare"\n')
    r = cli("resurrect", "svc")
    assert r.exit_code == 1 and "differs" in r.stderr
    assert (entry / "entry.toml").is_file()
    assert "SVC_TOKEN" in (entry / "entry.toml").read_text()


def test_resurrect_resume_after_the_insert_finishes(cli, svc, monkeypatch):
    from tokward import tokenops

    assert cli("delete", "svc", "--yes").exit_code == 0
    with monkeypatch.context() as m:
        m.setattr(tokenops, "regenerate_maps", lambda *a, **kw: 1 / 0)
        assert cli("resurrect", "svc").exit_code == 1
    assert "[tokens.svc]" in svc.manifest.read_text()
    r = cli("resurrect", "svc")
    assert r.exit_code == 0, r.output
    assert _trash_dirs(svc) == []
    assert len(_audit(cli, "resurrect")) == 1


@pytest.mark.parametrize("args", [("svc", "svc_api"), ("other", "svc")])
def test_rename_refused_during_unfinished_delete(cli, svc, monkeypatch, args):
    from tokward import tokenops

    with monkeypatch.context() as m:  # crash after the manifest edit
        m.setattr(tokenops, "regenerate_maps", lambda *a, **kw: 1 / 0)
        assert cli("delete", "svc", "--yes").exit_code == 1
    before = _snapshot(svc)
    r = cli("rename", *args)
    assert r.exit_code == 1 and "unfinished delete of 'svc'" in r.stderr
    assert _snapshot(svc) == before


def test_rename_refused_before_the_manifest_edit_too(cli, svc, monkeypatch):
    with monkeypatch.context() as m:
        m.setattr(trash_module, "_remove_from_manifest", lambda *a, **kw: 1 / 0)
        assert cli("delete", "svc", "--yes").exit_code == 1
    r = cli("rename", "svc", "x")
    assert r.exit_code == 1 and "unfinished delete" in r.stderr
    assert cli("delete", "svc", "--yes").exit_code == 0


def test_trash_permissions_checked_and_repaired(cli, svc):
    assert cli("delete", "svc", "--yes").exit_code == 0
    [entry] = _trash_dirs(svc)
    value = entry / svc.token_file("svc").relative_to(svc.root)
    svc.trash_root.chmod(0o755)
    entry.chmod(0o755)
    value.chmod(0o644)
    (entry / "entry.toml").chmod(0o644)
    problems = svc.problems()
    assert any(str(svc.trash_root) in p for p in problems)
    assert any(str(entry) in p and "directory" in p for p in problems)
    assert any("svc.tkn" in p for p in problems) and any("entry.toml" in p for p in problems)
    svc.ensure()
    assert svc.problems() == []
    assert stat.S_IMODE(value.stat().st_mode) == 0o600
    assert stat.S_IMODE(entry.stat().st_mode) == 0o700


@pytest.mark.parametrize("args", [("delete", "svc", "--force"), ("delete", "svc", "--dry-run"),
                                  ("resurrect", "svc"), ("purge", "--yes")])
def test_agent_session_is_refused(cli, svc, monkeypatch, args):
    before = _snapshot(svc)
    monkeypatch.setenv("CLAUDECODE", "1")
    r = cli(*args)
    assert r.exit_code == 1
    assert "deleting or restoring tokens is the user's call" in r.stderr
    assert _snapshot(svc) == before


def test_custom_agent_marker_is_refused(cli, svc, monkeypatch):
    (svc.config_dir / "settings.toml").write_text('[agents]\nenv_markers = { MYAGENT = "x" }\n')
    monkeypatch.setenv("CLAUDECODE", "1")  # not a marker any more
    monkeypatch.setenv("MYAGENT", "yes")
    assert cli("delete", "svc", "--yes").exit_code == 1
    monkeypatch.setenv("MYAGENT", "")  # empty is unset, as in env.zsh
    assert cli("delete", "svc", "--yes").exit_code == 0


@pytest.mark.parametrize("value", ["99999999999999d", "3000000d", "36501d"])
def test_older_than_out_of_range_is_a_clean_error(cli, svc, value):
    r = cli("purge", "--older-than", value, "--yes")
    assert r.exit_code == 1 and "number of days" in r.stderr


def test_delete_keeps_a_multiline_array_of_arrays(cli, svc):
    text = svc.manifest.read_text().replace(
        "[tokens.svc]  # the service\n", '[tokens.svc]  # the service\nnotes = [\n  ["a", "b"],\n]\n')
    svc.manifest.write_text(text)
    assert cli("delete", "svc", "--yes").exit_code == 0
    assert cli("resurrect", "svc").exit_code == 0
    assert '  ["a", "b"],' in svc.manifest.read_text()


def test_trailing_comments_travel_with_the_table(tok_home):
    from tokward.manifest import Manifest

    text = ('[tokens.svc]\ndescription = "S"\n# old_key = 1\n\n'
            '# about z\n[tokens.z]\ndescription = "Z"\n')
    tok_home.manifest.write_text(text)
    m = Manifest.load(tok_home.manifest)
    entry = m.remove_token("svc")
    assert "# old_key = 1" in entry and "# about z" not in entry
    assert m._doc.as_string() == '\n# about z\n[tokens.z]\ndescription = "Z"\n'


def test_resurrect_skips_an_entry_without_entry_toml(cli, svc, monkeypatch):
    t0 = datetime(2026, 1, 1, tzinfo=UTC)
    with monkeypatch.context() as m:
        m.setattr(trash_module, "_now", lambda: t0)
        assert cli("delete", "svc", "--yes").exit_code == 0
    shell = svc.trash_root / "svc-20991231T000000Z"  # a newer leftover with nothing in it
    shell.mkdir(mode=0o700)
    r = cli("resurrect", "svc")
    assert r.exit_code == 0, r.output
    assert _value_sha(cli, "svc") == _sha(V2)
    assert _trash_dirs(svc) == [shell]
    assert cli("purge", "svc", "--yes").exit_code == 0
    assert _trash_dirs(svc) == []


def test_delete_crash_after_the_audit_writes_one_record(cli, svc, monkeypatch):
    real = trash_module._audited

    def crash_after(ctx, action, name, entry):
        done = real(ctx, action, name, entry)
        if not done:
            ctx.audit.append(action, token=name, details={"trash": entry})
            raise OSError("simulated crash")
        return done

    with monkeypatch.context() as m:
        m.setattr(trash_module, "_audited", crash_after)
        assert cli("delete", "svc", "--yes").exit_code == 1
    assert cli("delete", "svc", "--yes").exit_code == 0
    assert len(_audit(cli, "delete")) == 1
