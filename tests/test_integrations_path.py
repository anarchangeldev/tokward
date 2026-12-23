"""The guard path written into Claude Code settings."""

from tokward import integrations


def test_guard_path_keeps_a_version_free_symlink(tmp_path, monkeypatch):
    """Homebrew links opt/tokward to Cellar/tokward/VERSION: the hook must name the link, or
    `brew upgrade` leaves it pointing at a directory that is gone."""
    real = tmp_path / "Cellar" / "1.0"
    (real / "data").mkdir(parents=True)
    (real / "data" / integrations.GUARD_NAME).touch()
    link = tmp_path / "opt"
    link.symlink_to(real)
    monkeypatch.setattr(integrations, "files", lambda _: link)
    assert integrations.guard_path() == link / "data" / integrations.GUARD_NAME
    assert "Cellar" not in str(integrations.guard_path())
