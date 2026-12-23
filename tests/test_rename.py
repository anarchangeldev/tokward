"""tok rename OLD NEW (and tok edit OLD name=NEW): every name-derived path follows the name."""

import hashlib
import json
import sys

import pytest
from typer.testing import CliRunner

from tokward import rename as rename_module
from tokward.cli import app
from tokward.paths import TokHome

V1 = "RENAMEVALUE_first_000111"
V2 = "RENAMEVALUE_second_22233"
SHA = "import hashlib, os; print(hashlib.sha256(os.environ['V'].encode()).hexdigest())"


@pytest.fixture
def cli():
    runner = CliRunner()

    def invoke(*args, input=None):
        return runner.invoke(app, list(args), input=input)

    return invoke


@pytest.fixture
def svc(cli, tok_home):
    assert cli("add", "svc", "--stdin", input=V1 + "\n").exit_code == 0
    return tok_home


def _sha(value):
    return hashlib.sha256(value.encode()).hexdigest()


def _value_sha(cli, name):
    r = cli("run", f"{name}=V", "--", sys.executable, "-c", SHA)
    assert r.exit_code == 0, r.output
    return r.stdout.strip()


def _name_paths(home, name):
    return [home.token_file(name), home.archive_dir(name), home.staging_file(name),
            home.token_backups_dir(name), home.state_file(name), home.journal_file(name)]


def _snapshot(home: TokHome):
    """Manifest bytes and the list of file names (never their contents) under TOK_HOME."""
    files = sorted(str(p.relative_to(home.root)) for p in home.root.rglob("*")
                   if p.name != "audit.log" and not p.name.endswith(".lock"))
    return home.manifest.read_bytes(), files


def test_rename_moves_value_history_state_and_env_file(cli, svc):
    assert cli("set", "svc", "--stdin", "--yes", input=V2 + "\n").exit_code == 0
    assert cli("expose", "add", "svc", "env-file", "var=SVC_TOKEN").exit_code == 0
    text = svc.manifest.read_text()
    svc.manifest.write_text("# my tokens\n" + text.replace(
        "[tokens.svc]", "[tokens.svc]  # the service\n# inside the table"))

    r = cli("rename", "svc", "svc_api")
    assert r.exit_code == 0, r.output
    assert V1 not in r.output and V2 not in r.output

    assert _value_sha(cli, "svc_api") == _sha(V2)
    rows = json.loads(cli("history", "svc_api", "--json").stdout)
    assert [row["reason"] for row in rows] == ["active", "replaced"]
    env = svc.env_zsh.read_text()
    assert str(svc.token_file("svc_api")) in env and str(svc.token_file("svc")) not in env
    assert not any(p.exists() for p in _name_paths(svc, "svc"))
    assert svc.state_file("svc_api").exists() and svc.archive_dir("svc_api").is_dir()
    after = svc.manifest.read_text()
    assert after.startswith("# my tokens\n")
    assert "[tokens.svc_api]  # the service\n# inside the table" in after
    assert "[[tokens.svc_api.expose]]" in after and "tokens.svc]" not in after
    assert cli("show", "svc").exit_code != 0
    records = json.loads(cli("audit", "svc_api", "--json").stdout)
    [rec] = [x for x in records if x["action"] == "rename"]
    assert rec["details"] == {"from": "svc", "to": "svc_api"} and rec["result"] == "ok"
    assert not list(svc.journal_dir.glob("*.rename"))


def test_rename_keeps_table_order(cli, svc):
    assert cli("add", "zzz", "--stdin", input="ZZZVALUE_abcdef0123\n").exit_code == 0
    assert cli("rename", "svc", "aaa").exit_code == 0
    text = svc.manifest.read_text()
    assert text.index("[tokens.aaa]") < text.index("[tokens.zzz]")


def test_rename_ssh_key_rewrites_ssh_config(cli, tok_home, make_ssh_key):
    assert cli("add", "github_ssh", "--kind", "ssh-key", "--from-file",
               str(make_ssh_key())).exit_code == 0
    assert cli("expose", "add", "github_ssh", "ssh-config", "host=github.com").exit_code == 0
    r = cli("rename", "github_ssh", "personal_github_ssh")
    assert r.exit_code == 0, r.output
    config = tok_home.ssh_config.read_text()
    assert f'IdentityFile "{tok_home.token_file("personal_github_ssh")}"' in config
    assert str(tok_home.token_file("github_ssh")) not in config
    assert "ssh-config" in r.stdout  # the expose status after the rename


def test_rename_git_helper_rewrites_git_hosts(cli, svc):
    r = cli("expose", "add", "svc", "git-helper", "host=example.test", "username=u")
    assert r.exit_code == 0, r.output
    assert cli("rename", "svc", "svc_git").exit_code == 0
    assert svc.git_hosts.read_text() == f"example.test\tu\t{svc.token_file('svc_git')}\n"


def test_rename_warns_for_each_file_ref(cli, svc, tmp_path):
    script = tmp_path / "deploy.sh"
    script.write_text(f'cat "{svc.token_file("svc")}"\n')
    assert cli("expose", "add", "svc", "file-ref", f"path={script}").exit_code == 0
    r = cli("rename", "svc", "svc2")
    assert r.exit_code == 0, r.output
    assert "warning" in r.stderr
    assert str(script) in r.stderr and str(svc.token_file("svc2")) in r.stderr


@pytest.mark.parametrize("args", [
    ("nope", "svc2"),          # unknown OLD
    ("svc", "Bad Name"),       # invalid NEW
    ("svc", "svc"),            # same name
    ("svc", "other"),          # NEW already in the manifest
    ("svc", "orphan"),         # a NEW-named path exists
    ("busy", "busy2"),         # a rotation of OLD is pending
])
def test_rename_refusals_change_nothing(cli, svc, args):
    assert cli("add", "other", "--stdin", input="OTHERVALUE_abcdef01\n").exit_code == 0
    assert cli("add", "busy", "--stdin", input="BUSYVALUE_abcdef012\n").exit_code == 0
    svc.journal_file("busy").write_text(json.dumps({"step": "staged", "source": "set"}))
    svc.archive_dir("orphan").mkdir(mode=0o700)
    before = _snapshot(svc)
    r = cli("rename", *args)
    assert r.exit_code != 0
    assert r.output.startswith("error:") or "error:" in r.output
    assert _snapshot(svc) == before
    if args[0] == "busy":
        assert "--resume" in r.output


def test_rename_pending_rotation_message(cli, svc):
    svc.journal_file("svc").write_text(json.dumps({"step": "staged", "source": "set"}))
    r = cli("rename", "svc", "svc2")
    assert r.exit_code == 1
    assert "--resume" in r.stderr and "--abort" in r.stderr


def test_rename_dry_run_changes_nothing(cli, svc):
    assert cli("expose", "add", "svc", "env-file", "var=SVC_TOKEN").exit_code == 0
    before = _snapshot(svc)
    r = cli("rename", "svc", "svc2", "--dry-run")
    assert r.exit_code == 0, r.output
    assert "svc.tkn" in r.stdout and "svc2.tkn" in r.stdout and "env.zsh" in r.stdout
    assert _snapshot(svc) == before
    assert not [x for x in json.loads(cli("audit", "--json").stdout) if x["action"] == "rename"]


def test_edit_name_renames_then_sets_fields(cli, svc):
    r = cli("edit", "svc", "name=svc_new", "description=x")
    assert r.exit_code == 0, r.output
    shown = json.loads(cli("show", "svc_new", "--json").stdout)
    assert shown["description"] == "x"
    assert _value_sha(cli, "svc_new") == _sha(V1)
    assert cli("show", "svc", "--json").exit_code != 0


def test_edit_name_refused_leaves_fields_alone(cli, svc):
    before = _snapshot(svc)
    r = cli("edit", "svc", "name=Bad", "description=x")
    assert r.exit_code != 0
    assert _snapshot(svc) == before


def test_rename_resumes_after_a_crash_before_the_manifest(cli, svc, monkeypatch):
    assert cli("set", "svc", "--stdin", "--yes", input=V2 + "\n").exit_code == 0
    assert cli("expose", "add", "svc", "env-file", "var=SVC_TOKEN").exit_code == 0

    def crash(*a, **kw):
        raise OSError("simulated crash")

    with monkeypatch.context() as m:
        m.setattr(rename_module, "_rename_manifest", crash)
        r = cli("rename", "svc", "svc_api")
    assert r.exit_code == 1
    # The value moved in one rename: exactly one of the two files exists.
    assert svc.token_file("svc_api").is_file() and not svc.token_file("svc").exists()
    assert "[tokens.svc]" in svc.manifest.read_text()
    assert "rename" in cli("status").stderr  # the unfinished rename is reported

    r = cli("rename", "svc", "svc_api")
    assert r.exit_code == 0, r.output
    assert _value_sha(cli, "svc_api") == _sha(V2)
    assert len(json.loads(cli("history", "svc_api", "--json").stdout)) == 2
    assert str(svc.token_file("svc_api")) in svc.env_zsh.read_text()
    assert not any(p.exists() for p in _name_paths(svc, "svc"))
    assert not list(svc.journal_dir.glob("*.rename"))


def test_rename_resumes_after_a_crash_after_the_manifest(cli, svc, monkeypatch):
    assert cli("expose", "add", "svc", "env-file", "var=SVC_TOKEN").exit_code == 0

    def crash(*a, **kw):
        raise OSError("simulated crash")

    with monkeypatch.context() as m:
        m.setattr(rename_module, "_regenerate_maps", crash)
        assert cli("rename", "svc", "svc_api").exit_code == 1
    assert "[tokens.svc_api]" in svc.manifest.read_text()

    r = cli("rename", "svc", "svc_api")
    assert r.exit_code == 0, r.output
    assert str(svc.token_file("svc_api")) in svc.env_zsh.read_text()
    records = json.loads(cli("audit", "svc_api", "--json").stdout)
    assert [x["action"] for x in records].count("rename") == 1


def test_unfinished_rename_to_another_name_is_refused(cli, svc, monkeypatch):
    with monkeypatch.context() as m:
        m.setattr(rename_module, "_rename_manifest", lambda *a, **kw: 1 / 0)
        assert cli("rename", "svc", "svc_api").exit_code == 1
    r = cli("rename", "svc", "other_name")
    assert r.exit_code == 1
    assert "svc_api" in r.stderr
    assert not svc.archive_dir("other_name").exists()


def test_rename_completes_token_names(svc):
    r = CliRunner().invoke(app, [], prog_name="tok",
                           env={"_TOK_COMPLETE": "complete_tokzsh",
                                "_TYPER_COMPLETE_ARGS": "tok rename "})
    assert r.exit_code == 0
    assert [line.split("\t")[0] for line in r.stdout.splitlines() if line] == ["svc"]


def test_edit_completes_name_but_unset_does_not(svc):
    def offers(line):
        r = CliRunner().invoke(app, [], prog_name="tok",
                               env={"_TOK_COMPLETE": "complete_tokzsh",
                                    "_TYPER_COMPLETE_ARGS": line})
        return {x.split("\t")[0] for x in r.stdout.splitlines() if x}

    assert "name=" in offers("tok edit svc ")
    assert "name" not in offers("tok edit svc --unset ")


def test_manifest_rename_refuses_an_inline_entry(tok_home):
    from tokward.manifest import Manifest, ManifestError

    tok_home.manifest.write_text('[tokens]\nsvc = { description = "inline" }\n')
    m = Manifest.load(tok_home.manifest)
    with pytest.raises(ManifestError, match="by hand"):
        m.rename_token("svc", "svc2")
    assert list(m.tokens) == ["svc"]


def test_manifest_rename_keeps_sub_tables_and_ignores_lookalike_strings(tok_home):
    from tokward.manifest import Manifest

    tok_home.manifest.write_text(
        '[tokens.svc]\ndescription = "see [tokens.svc] below"\n'
        '[tokens.svc.rotate]\nplugin = "manual"\n'
        '[[tokens.svc.expose]]\nplugin = "env-file"\nvar = "A"\n')
    m = Manifest.load(tok_home.manifest)
    m.rename_token("svc", "svc2")
    spec = m.tokens["svc2"]
    assert spec.description == "see [tokens.svc] below"
    assert spec.rotate.plugin == "manual" and spec.expose[0].args == {"var": "A"}


# ---- fix round 1 -------------------------------------------------------------------------------

@pytest.mark.parametrize("entry", [
    'svc = { description = "inline" }\n',
    'svc.description = "dotted"\n',
])
def test_rename_refuses_an_unrenameable_entry_before_moving_anything(cli, svc, entry):
    # Replace the header-style entry by one tok cannot rename; the value file stays.
    svc.manifest.write_text("[tokens]\n" + entry)
    before = _snapshot(svc)
    r = cli("rename", "svc", "svc2")
    assert r.exit_code != 0
    assert "by hand" in r.stderr
    assert _snapshot(svc) == before
    assert svc.token_file("svc").is_file() and not svc.token_file("svc2").exists()
    assert not list(svc.journal_dir.glob("*.rename"))


def _crash_before_manifest(cli, monkeypatch, old="svc", new="svc_api"):
    with monkeypatch.context() as m:
        m.setattr(rename_module, "_rename_manifest", lambda *a, **kw: 1 / 0)
        assert cli("rename", old, new).exit_code == 1


@pytest.mark.parametrize("args", [
    ("set", "svc", "--stdin", "--yes"),
    ("expose", "add", "svc", "env-file", "var=SVC_TOKEN"),
    ("edit", "svc", "description=x"),
])
def test_unfinished_rename_blocks_rotation_expose_and_edit(cli, svc, monkeypatch, args):
    _crash_before_manifest(cli, monkeypatch)
    before = _snapshot(svc)
    r = cli(*args, input=V2 + "\n")
    assert r.exit_code != 0
    assert "error: an unfinished rename of 'svc' to 'svc_api' is pending" in r.stderr
    assert _snapshot(svc) == before


def test_rename_refuses_a_new_name_with_its_own_unfinished_rename(cli, svc, tok_home):
    assert cli("add", "b", "--stdin", input="BVALUE_abcdef012345\n").exit_code == 0
    tok_home.rename_file("svc2").write_text(json.dumps({"from": "svc2", "to": "x"}) + "\n")
    before = _snapshot(svc)
    r = cli("rename", "b", "svc2")
    assert r.exit_code == 1
    assert "svc2.rename" in r.stderr
    assert _snapshot(svc) == before


# ---- run-ref ---------------------------------------------------------------------------------

def _run_ref(cli, path, *args, name="svc"):
    assert cli("expose", "add", name, "run-ref", f"path={path}", *args).exit_code == 0


def _patterns(name):
    from tokward.context import Ctx
    return [r.args.get("pattern") for r in Ctx.load().manifest.tokens[name].expose]


def test_rename_run_ref_names_old(cli, svc, tmp_path):
    f = tmp_path / "api.sh"
    f.write_text("tok run svc=X -- cmd\n")
    _run_ref(cli, f)
    r = cli("rename", "svc", "new")
    assert r.exit_code == 0, r.output
    assert f"run-ref {f} names svc; change it to new" in r.stderr


def test_rename_run_ref_without_old(cli, svc, tmp_path):
    f = tmp_path / "api.sh"
    f.write_text('tok run "$N=SQ_TOKEN" -- cmd\n')
    _run_ref(cli, f, 'pattern==SQ_TOKEN"')
    r = cli("rename", "svc", "new")
    assert r.exit_code == 0, r.output
    assert "uses svc without naming it; check that it still finds new" in r.stderr
    assert _patterns("new") == ['=SQ_TOKEN"']


def test_rename_rewrites_whole_word_in_pattern(cli, svc, tmp_path):
    f = tmp_path / "api.sh"
    f.write_text("tok run svc=X svc-other\n")
    _run_ref(cli, f, "pattern=tok run svc=X")
    _run_ref(cli, f, "pattern=svc-other")
    assert cli("rename", "svc", "new").exit_code == 0
    assert _patterns("new") == ["tok run new=X", "svc-other"]


def test_rename_rewrites_inline_entry(cli, svc, tmp_path):
    f = tmp_path / "api.sh"
    f.write_text("tok run svc=X\n")
    text = svc.manifest.read_text()
    svc.manifest.write_text(text.replace(
        "[tokens.svc]\n",
        f'[tokens.svc]\nexpose = [{{ plugin = "run-ref", path = "{f}", pattern = "svc=X" }}]\n',
        1))
    assert cli("rename", "svc", "new").exit_code == 0
    assert _patterns("new") == ["new=X"]


def test_rename_tilde_path(cli, svc, tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    (tmp_path / "api.sh").write_text("tok run svc=X\n")
    _run_ref(cli, "~/api.sh")
    r = cli("rename", "svc", "new")
    assert r.exit_code == 0, r.output
    assert "names svc; change it to new" in r.stderr


def test_rename_dry_run_lists_rewrite(cli, svc, tmp_path):
    f = tmp_path / "api.sh"
    f.write_text("tok run svc=X\n")
    _run_ref(cli, f, "pattern=svc=X")
    before = svc.manifest.read_text()
    r = cli("rename", "svc", "new", "--dry-run")
    assert r.exit_code == 0, r.output
    assert "set pattern of run-ref" in r.stdout and "'svc=X' -> 'new=X'" in r.stdout
    assert svc.manifest.read_text() == before


def test_rename_resume_keeps_rewrite(cli, svc, tmp_path, monkeypatch):
    f = tmp_path / "api.sh"
    f.write_text("tok run svc=X\n")
    _run_ref(cli, f, "pattern=svc=X")

    def crash(*a, **kw):
        raise OSError("simulated crash")

    with monkeypatch.context() as m:
        m.setattr(rename_module, "_rename_manifest", crash)
        assert cli("rename", "svc", "new").exit_code == 1
    assert cli("rename", "svc", "new").exit_code == 0
    assert _patterns("new") == ["new=X"]
