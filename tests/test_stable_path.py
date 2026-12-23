"""Paths tok writes into files that outlive an upgrade carry no Homebrew version."""

import sys

from tokward import expose, integrations
from tokward.integrations import stable_path


def _brew(tmp_path, version="1.1.1"):
    """A Homebrew-like prefix: opt/tokward -> ../Cellar/tokward/VERSION."""
    keg = tmp_path / "Cellar" / "tokward" / version
    (keg / "libexec" / "bin").mkdir(parents=True)
    python = keg / "libexec" / "bin" / "python"
    python.touch()
    (tmp_path / "opt").mkdir()
    (tmp_path / "opt" / "tokward").symlink_to(keg)
    return python, tmp_path / "opt" / "tokward" / "libexec" / "bin" / "python"


def test_cellar_path_becomes_the_opt_path(tmp_path):
    python, linked = _brew(tmp_path)
    assert stable_path(python) == linked


def test_other_paths_stay(tmp_path):
    path = tmp_path / "uv" / "tools" / "tokward" / "bin" / "python"
    assert stable_path(path) == path


def test_opt_link_to_another_version_is_not_used(tmp_path):
    _brew(tmp_path)
    old = tmp_path / "Cellar" / "tokward" / "1.0.0" / "python"
    old.parent.mkdir()
    old.touch()
    (tmp_path / "Cellar" / "tokward" / "1.1.1" / "python").touch()
    assert stable_path(old) == old


def test_missing_opt_link_keeps_the_path(tmp_path):
    python, linked = _brew(tmp_path)
    (tmp_path / "opt" / "tokward").unlink()
    assert stable_path(python) == python


def test_hook_and_reveal_wrapper_use_the_stable_python(tmp_path, tok_home, monkeypatch):
    python, linked = _brew(tmp_path)
    monkeypatch.setattr(sys, "executable", str(python))
    assert str(linked) in integrations.claude_command()
    expose.write_reveal_wrapper(tok_home)
    text = tok_home.reveal_wrapper.read_text()
    assert str(linked) in text and "Cellar" not in text
