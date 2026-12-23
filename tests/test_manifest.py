from datetime import date

import pytest

from tokward.manifest import Manifest, ManifestError, PluginRef, TokenSpec, expose_id
from tokward.paths import TokHome

SAMPLE = '''# my tokens
[tokens.svc_a]  # inline comment
description = "A"
clearance = "D"
check = { plugin = "http-status", url = "https://example.test/api", timeout = 5 }
rotate = { plugin = "manual", revokes_old = false, hint = "https://example.test/tokens" }
expires = 2027-11-02
custom_key = "kept"

[[tokens.svc_a.expose]]
plugin = "env-file"
var = "SVC_A"
'''


def load(tmp_path, text):
    path = tmp_path / "tokens.toml"
    path.write_text(text)
    return Manifest.load(path)


def test_manifest_path_is_tokens_toml():
    assert TokHome.from_env().manifest.name == "tokens.toml"


def test_parse_full_token(tmp_path):
    m = load(tmp_path, SAMPLE)
    t = m.tokens["svc_a"]
    assert t.check == PluginRef("http-status", {"url": "https://example.test/api"}, timeout=5)
    assert t.rotate.revokes_old is False and t.rotate.hint.endswith("/tokens")
    assert t.expires == date(2027, 11, 2) and t.warn_days == [14, 7, 3, 1]
    assert t.expose == [PluginRef("env-file", {"var": "SVC_A"})]


def test_save_preserves_comments_and_unknown_keys(tmp_path):  # Review Focus 3
    m = load(tmp_path, SAMPLE)
    m.add_token(TokenSpec(name="svc_b", description="B"))
    m.add_expose("svc_a", PluginRef("file-ref", {"path": "/x"}))
    m.save()
    text = (tmp_path / "tokens.toml").read_text()
    assert "# my tokens" in text and "# inline comment" in text and 'custom_key = "kept"' in text
    reloaded = Manifest.load(tmp_path / "tokens.toml")
    assert reloaded.tokens["svc_b"].description == "B"
    assert [r.plugin for r in reloaded.tokens["svc_a"].expose] == ["env-file", "file-ref"]


def test_toml_syntax_error_has_line(tmp_path):
    with pytest.raises(ManifestError) as e:
        load(tmp_path, '[tokens.a]\ndescription = \n')
    assert e.value.line == 2
    assert "tokens.toml:2: " in str(e.value)  # the file and the line
    assert str(e.value).endswith(e.value.message)


def test_unsupported_clearance_reports_token_header_line(tmp_path):
    with pytest.raises(ManifestError, match="clearance 'C' is not supported in v1") as e:
        load(tmp_path, '\n[tokens.a]\nclearance = "C"\n')
    assert e.value.line == 2


def test_invalid_token_name_and_missing_plugin(tmp_path):
    with pytest.raises(ManifestError):
        load(tmp_path, '[tokens.Bad]\n')
    with pytest.raises(ManifestError, match="plugin"):
        load(tmp_path, '[tokens.a]\ncheck = { url = "x" }\n')


def test_agents_and_notify_defaults_and_overrides(tmp_path):
    assert load(tmp_path, "").agent_markers == {"CLAUDECODE": "claude"}
    assert load(tmp_path, "").notify == [PluginRef("macos", {})]
    m = load(tmp_path, '[agents]\nenv_markers = { CLAUDECODE = "claude", CODEX = "codex" }\n'
                       '[[notify]]\nplugin = "command"\ncommand = "say hi"\n')
    assert m.agent_markers["CODEX"] == "codex" and m.notify == [PluginRef("command", {"command": "say hi"})]


def test_expose_id_stable_and_args_sensitive():
    a = PluginRef("env-file", {"var": "X"})
    assert expose_id(a) == expose_id(PluginRef("env-file", {"var": "X"})) != expose_id(PluginRef("env-file", {"var": "Y"}))
    assert expose_id(a).startswith("env-file:")
    assert expose_id(PluginRef("p", {"a": 1, "b": 2})) == expose_id(PluginRef("p", {"b": 2, "a": 1}))


def test_missing_file_is_empty_manifest(tmp_path):
    m = Manifest.load(tmp_path / "tokens.toml")
    assert m.tokens == {}
    m.add_token(TokenSpec(name="a"))
    m.save()
    assert (tmp_path / "tokens.toml").stat().st_mode & 0o777 == 0o600
    assert "a" in Manifest.load(tmp_path / "tokens.toml").tokens


def test_add_token_roundtrips_all_fields_and_rejects_duplicates(tmp_path):
    m = load(tmp_path, "")
    spec = TokenSpec(name="x", description="d", provider="p",
                     check=PluginRef("http-status", {"url": "u"}, timeout=7),
                     expires=date(2030, 1, 2), warn_days=[5, 1])
    m.add_token(spec)
    m.save()
    assert Manifest.load(tmp_path / "tokens.toml").tokens["x"] == spec
    with pytest.raises(ManifestError, match="already exists"):
        m.add_token(TokenSpec(name="x"))
    with pytest.raises(ManifestError):
        m.add_token(TokenSpec(name="Bad"))


def test_set_expires_set_and_clear(tmp_path):
    m = load(tmp_path, SAMPLE)
    m.set_expires("svc_a", date(2028, 1, 1))
    assert m.tokens["svc_a"].expires == date(2028, 1, 1)
    m.set_expires("svc_a", None)
    assert m.tokens["svc_a"].expires is None
    m.save()
    assert "# inline comment" in (tmp_path / "tokens.toml").read_text()
    with pytest.raises(ManifestError, match="unknown token"):
        m.set_expires("nope", None)


def test_add_and_remove_expose(tmp_path):
    m = load(tmp_path, '[tokens.a]\n')
    assert m.add_expose("a", PluginRef("env-file", {"var": "A"})) == 0
    assert m.add_expose("a", PluginRef("file-ref", {"path": "/p"}, timeout=9)) == 1
    m.save()
    m = Manifest.load(tmp_path / "tokens.toml")
    assert m.tokens["a"].expose[1] == PluginRef("file-ref", {"path": "/p"}, timeout=9)
    assert m.remove_expose("a", 0) == PluginRef("env-file", {"var": "A"})
    assert [r.plugin for r in m.tokens["a"].expose] == ["file-ref"]
    m.remove_expose("a", 0)
    assert m.tokens["a"].expose == []
    with pytest.raises(ManifestError, match="no expose"):
        m.remove_expose("a", 0)


INLINE = '''# keep me
[tokens.a]  # and me
expose = [{ plugin = "env-file", var = "A" }]
'''


def test_add_expose_to_inline_array_stays_valid(tmp_path):
    m = load(tmp_path, INLINE)
    assert m.add_expose("a", PluginRef("file-ref", {"path": "/x"})) == 1
    m.save()
    text = (tmp_path / "tokens.toml").read_text()
    assert "# keep me" in text and "# and me" in text
    exposes = Manifest.load(tmp_path / "tokens.toml").tokens["a"].expose
    assert exposes == [PluginRef("env-file", {"var": "A"}), PluginRef("file-ref", {"path": "/x"})]
    m.remove_expose("a", 0)
    m.save()
    assert Manifest.load(tmp_path / "tokens.toml").tokens["a"].expose == [
        PluginRef("file-ref", {"path": "/x"})]


@pytest.mark.parametrize("text", [
    "tokens = 5\n",
    "notify = 5\n",
    "agents = 5\n",
    "[agents]\nenv_markers = 5\n",
    "tokens.a = 5\n",
    "[tokens.a]\nexpose = 5\n",
    "[tokens.a]\nexpose = [5]\n",
    "[tokens.a]\nwarn_days = \"x\"\n",
    "notify = [5]\n",
])
def test_wrong_typed_shapes_raise_manifest_error(tmp_path, text):
    with pytest.raises(ManifestError):
        load(tmp_path, text)


def test_failed_mutations_leave_document_untouched(tmp_path):
    m = load(tmp_path, SAMPLE)
    before = (tmp_path / "tokens.toml").read_text()
    with pytest.raises(ManifestError):
        m.add_expose("svc_a", PluginRef("p", {}, timeout=0))
    with pytest.raises(ManifestError):
        m.add_token(TokenSpec(name="c", clearance="C"))
    with pytest.raises(ManifestError):
        m.set_expires("nope", None)
    with pytest.raises(ManifestError):
        m.remove_expose("svc_a", 5)
    assert "c" not in m.tokens and len(m.tokens["svc_a"].expose) == 1
    m.save()
    assert (tmp_path / "tokens.toml").read_text() == before


def test_non_utf8_file_is_manifest_error(tmp_path):
    (tmp_path / "tokens.toml").write_bytes(b"\xff\xfe\x00bad")
    with pytest.raises(ManifestError, match="UTF-8"):
        Manifest.load(tmp_path / "tokens.toml")


def test_kind_defaults_to_token(tmp_path):
    m = load(tmp_path, '[tokens.a]\nclearance = "D"\n')
    assert m.tokens["a"].kind == "token"


def test_kind_round_trips_through_add_token(tmp_path):
    m = load(tmp_path, "")
    m.add_token(TokenSpec(name="pw", kind="password"))
    m.add_token(TokenSpec(name="plain"))
    m.save()
    text = (tmp_path / "tokens.toml").read_text()
    assert 'kind = "password"' in text
    assert text.count("kind =") == 1
    again = Manifest.load(tmp_path / "tokens.toml")
    assert again.tokens["pw"].kind == "password"
    assert again.tokens["plain"].kind == "token"


def test_unknown_kind_is_a_manifest_error(tmp_path):
    with pytest.raises(ManifestError, match="token, password, ssh-key") as e:
        load(tmp_path, '\n[tokens.a]\nkind = "cert"\n')
    assert e.value.line == 2


def test_set_expose_arg_aot_and_inline(tmp_path):
    p = tmp_path / "tokens.toml"
    p.write_text('# top\n[tokens.a]\n[[tokens.a.expose]]\nplugin = "run-ref"\npath = "/x"\n'
                 'pattern = "a=X" # keep me\n\n'
                 '[tokens.b]\nexpose = [{ plugin = "run-ref", path = "/y", pattern = "b=Y" }]\n')
    m = Manifest.load(p)
    m.set_expose_arg("a", 0, "pattern", "z=X")
    m.set_expose_arg("b", 0, "pattern", "z=Y")
    m.save()
    text = p.read_text()
    assert "# top" in text
    reloaded = Manifest.load(p)
    assert reloaded.tokens["a"].expose[0].args["pattern"] == "z=X"
    assert reloaded.tokens["b"].expose[0].args["pattern"] == "z=Y"
    with pytest.raises(ManifestError):
        m.set_expose_arg("a", 5, "pattern", "q")
    with pytest.raises(ManifestError):
        m.set_expose_arg("nope", 0, "pattern", "q")
