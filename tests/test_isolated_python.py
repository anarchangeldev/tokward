"""tok's own `python -m tokward.…` children must not import a `tokward` package planted in the
current directory or on PYTHONPATH: a built-in plugin gets the token value on stdin."""

import subprocess

import pytest

from tokward import clipboard
from tokward.manifest import PluginRef
from tokward.plugins import PluginRunner


@pytest.fixture(params=["cwd", "pythonpath"])
def planted(request, tmp_path, monkeypatch):
    """A fake `tokward` package that leaves a marker when imported; returns the marker."""
    evil = tmp_path / "evil"
    (evil / "tokward").mkdir(parents=True)
    marker = tmp_path / "marker"
    (evil / "tokward" / "__init__.py").write_text(
        f"open({str(marker)!r}, 'w').close()\n")
    if request.param == "cwd":
        monkeypatch.chdir(evil)
    else:
        monkeypatch.setenv("PYTHONPATH", str(evil))
    return marker


def test_builtin_plugin_ignores_planted_package(tok_home, planted):
    PluginRunner(tok_home).run("expose", PluginRef("manual-note", {}), "describe", token="t")
    assert not planted.exists()


def test_clipboard_helper_ignores_planted_package(tmp_path, monkeypatch, planted):
    paste = tmp_path / "paste"
    paste.write_text("#!/bin/sh\n")
    paste.chmod(0o755)
    monkeypatch.setenv("TOK_CLIP_PASTE", str(paste))
    monkeypatch.setenv("TOK_CLIP_COPY", str(paste))
    started = []
    real = subprocess.Popen

    def spy(*a, **kw):
        started.append(real(*a, **kw))
        return started[-1]

    monkeypatch.setattr(clipboard.subprocess, "Popen", spy)
    clipboard.schedule_clear("fp", 0)
    started[0].wait(timeout=30)
    assert not planted.exists()
