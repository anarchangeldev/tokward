import stat

import pytest

from tokward.atomic import atomic_write


def test_atomic_write_mode_and_no_temp_left(tmp_path):
    d = tmp_path / "d"
    d.mkdir()
    p = d / "x.tkn"
    atomic_write(p, b"v")
    assert p.read_bytes() == b"v" and stat.S_IMODE(p.stat().st_mode) == 0o600
    assert list(d.iterdir()) == [p]


def test_atomic_write_failure_leaves_original_and_no_temp(tmp_path):
    d = tmp_path / "d"
    d.mkdir()
    p = d / "x.tkn"
    atomic_write(p, b"old")
    with pytest.raises(TypeError):
        atomic_write(p, "not bytes")  # type: ignore[arg-type]
    assert p.read_bytes() == b"old"
    assert list(d.iterdir()) == [p]
