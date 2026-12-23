import re
from pathlib import Path

import pytest

import tokward
from tokward.system import LockBusy, get_system


@pytest.fixture
def fake_osascript(tmp_path, monkeypatch):
    """Put a recording osascript first on PATH; returns (argv_log, set_exit_code)."""
    bin_dir = tmp_path / "fakebin"
    bin_dir.mkdir()
    log = tmp_path / "osascript.argv"
    code = tmp_path / "osascript.code"
    code.write_text("0")
    script = bin_dir / "osascript"
    script.write_text(f'#!/bin/sh\nfor a in "$@"; do printf "%s\\n" "$a" >> {log}; done\nexit $(cat {code})\n')
    script.chmod(0o755)
    monkeypatch.setenv("PATH", f"{bin_dir}:/usr/bin:/bin")
    return log, lambda n: code.write_text(str(n))


def test_file_lock_nonblocking_busy(tmp_path):
    s = get_system()
    p = tmp_path / "x.lock"
    with s.file_lock(p):
        with pytest.raises(LockBusy):
            with s.file_lock(p, blocking=False):
                pass
    with s.file_lock(p, blocking=False):
        pass


def test_platform_calls_only_in_system_module():  # Global Constraint
    src = Path(tokward.__file__).parent
    pattern = re.compile(r"\b(fcntl|pbcopy|pbpaste|osascript|launchctl)\b")
    offenders = [str(p.relative_to(src)) for p in src.rglob("*.py")
                 if p.name != "system.py" and pattern.search(p.read_text())]
    assert offenders == []


def test_notify_passes_text_as_separate_argv_after_double_dash(fake_osascript):
    log, _ = fake_osascript
    get_system().notify("My title", "my message")
    args = log.read_text().splitlines()
    assert "on run argv" in args
    assert args[args.index("--") + 1:] == ["my message", "My title"]


def test_notify_raises_on_failure_without_leaking_text(fake_osascript):
    _, set_code = fake_osascript
    set_code(1)
    with pytest.raises(RuntimeError) as exc:
        get_system().notify("t", "secret-message")
    assert "secret-message" not in str(exc.value)
