"""Helpers shared by the operations that move a whole token by its name: `tok rename`,
`tok delete`, `tok resurrect` and `tok purge` (the rotation lock, the live maps)."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path

from tokward import expose
from tokward.manifest import Manifest
from tokward.paths import TokHome, display
from tokward.system import LockBusy, get_system

FILE_REF = "file-ref"
RUN_REF = "run-ref"
# Live maps that embed vault paths, with the expose plugin that puts lines into each.
MAPS = ((expose.GIT_HELPER, "git_hosts", expose.regenerate_git_hosts, expose.render_git_hosts),
        (expose.ENV_FILE, "env_zsh", expose.write_env_zsh, expose.render_env_zsh),
        (expose.SSH_CONFIG, "ssh_config", expose.write_ssh_config, expose.render_ssh_config))
MAP_PLUGINS = frozenset(plugin for plugin, *_ in MAPS)


def live_maps(home: TokHome, manifest: Manifest) -> list[tuple[Path, Callable, Callable]]:
    """(path, write, render) of each map an expose of the manifest uses or that exists."""
    used = {ref.plugin for spec in manifest.tokens.values() for ref in spec.expose}
    return [(getattr(home, attr), write, render) for plugin, attr, write, render in MAPS
            if plugin in used or getattr(home, attr).exists()]


def check_maps(home: TokHome, manifest: Manifest, error: type[Exception]) -> None:
    """Raise `error` when a live map would not render from `manifest` (nothing written)."""
    for path, _, render in live_maps(home, manifest):
        try:
            render(home, manifest)
        except ValueError as e:
            raise error(f"{display(path)} cannot be regenerated: {e}") from None


def regenerate_maps(home: TokHome, manifest: Manifest) -> None:
    for _, write, _ in live_maps(home, manifest):
        write(home, manifest)


def exists(path: Path) -> bool:
    """The path is there, a dangling symlink included."""
    return path.exists() or path.is_symlink()


@contextmanager
def name_lock(home: TokHome, name: str, error: type[Exception]) -> Iterator[None]:
    """Hold the rotation lock of `name` (rotation.py takes the same one); `error` when busy."""
    path = home.lock_file(name)
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    lock = get_system().file_lock(path, blocking=False)
    try:
        lock.__enter__()
    except LockBusy:
        raise error(f"a rotation of {name!r} is running") from None
    try:
        yield
    finally:
        lock.__exit__(None, None, None)
