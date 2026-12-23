"""The only module that touches platform facilities (locks, clipboard, notifications, jobs)."""

from __future__ import annotations

import ctypes
import fcntl
import os
import plistlib
import shlex
import subprocess
import sys
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import ContextManager, Protocol

from tokward.atomic import atomic_write


class LockBusy(Exception):
    pass


class System(Protocol):
    def file_lock(self, path: Path, *, blocking: bool = True) -> ContextManager[None]: ...
    def clipboard_copy(self, text: str) -> None: ...
    def clipboard_paste(self) -> str: ...
    def notify(self, title: str, message: str) -> None: ...
    def install_daily_job(self, label: str, argv: list[str], env: dict[str, str],
                          hour: int, minute: int, log_path: Path) -> Path: ...
    def uninstall_daily_job(self, label: str) -> None: ...
    def daily_job(self, label: str) -> dict | None: ...
    def machine_id(self) -> str: ...


class MacSystem:
    def machine_id(self) -> str:
        """The hardware's UUID; "" when macOS does not tell."""
        buf = (ctypes.c_ubyte * 16)()
        wait = (ctypes.c_long * 2)(1, 0)  # struct timespec: one second
        try:
            failed = ctypes.CDLL(None).gethostuuid(buf, wait)
        except (AttributeError, OSError):
            return ""
        return "" if failed else bytes(buf).hex()

    @contextmanager
    def file_lock(self, path: Path, *, blocking: bool = True) -> Iterator[None]:
        fd = os.open(path, os.O_RDWR | os.O_CREAT, 0o600)
        try:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | (0 if blocking else fcntl.LOCK_NB))
            except BlockingIOError:
                raise LockBusy(str(path)) from None
            yield
        finally:
            os.close(fd)  # closing the descriptor releases the lock

    def clipboard_copy(self, text: str) -> None:
        cmd = shlex.split(os.environ.get("TOK_CLIP_COPY", "pbcopy"))
        subprocess.run(cmd, input=text.encode(), check=True)

    def clipboard_paste(self) -> str:
        cmd = shlex.split(os.environ.get("TOK_CLIP_PASTE", "pbpaste"))
        return subprocess.run(cmd, capture_output=True, check=True).stdout.decode()

    def notify(self, title: str, message: str) -> None:
        # Text goes through argv, never interpolated into the script.
        # check=True raises CalledProcessError, whose message holds argv: scrub it.
        script = ["on run argv",
                  "display notification (item 1 of argv) with title (item 2 of argv)",
                  "end run"]
        cmd = ["osascript", *(a for line in script for a in ("-e", line)), "--", message, title]
        try:
            subprocess.run(cmd, check=True, capture_output=True)
        except subprocess.CalledProcessError as e:
            raise RuntimeError(f"notification failed (exit {e.returncode})") from None

    def install_daily_job(self, label: str, argv: list[str], env: dict[str, str],
                          hour: int, minute: int, log_path: Path) -> Path:
        plist_path = self._agents_dir() / f"{label}.plist"
        plist_path.parent.mkdir(parents=True, exist_ok=True)
        plist = {
            "Label": label,
            "ProgramArguments": argv,
            "EnvironmentVariables": env,
            "StartCalendarInterval": {"Hour": hour, "Minute": minute},
            "RunAtLoad": True,
            "StandardOutPath": str(log_path),
            "StandardErrorPath": str(log_path),
        }
        atomic_write(plist_path, plistlib.dumps(plist), mode=0o644)
        if self._launchctl_enabled():
            self._launchctl("bootout", f"{self._domain()}/{label}")  # reinstall: ignore failure
            self._bootstrap(str(plist_path))
        return plist_path

    def uninstall_daily_job(self, label: str) -> None:
        if self._launchctl_enabled():
            self._launchctl("bootout", f"{self._domain()}/{label}")
        (self._agents_dir() / f"{label}.plist").unlink(missing_ok=True)

    def daily_job(self, label: str) -> dict | None:
        """The installed job definition, or None when it is not installed (or unreadable)."""
        try:
            data = plistlib.loads((self._agents_dir() / f"{label}.plist").read_bytes())
        except (OSError, plistlib.InvalidFileException, ValueError):
            return None
        return data if isinstance(data, dict) else None

    def _bootstrap(self, plist: str, attempts: int = 5) -> None:
        # bootout right before bootstrap can race ("Input/output error" 5): retry briefly.
        delay = float(os.environ.get("TOK_RETRY_DELAY", "0.5"))
        for attempt in range(attempts):
            try:
                self._launchctl("bootstrap", self._domain(), plist, check=True)
                return
            except subprocess.CalledProcessError:
                if attempt == attempts - 1:
                    raise
                time.sleep(delay)

    @staticmethod
    def _agents_dir() -> Path:
        env = os.environ.get("TOK_LAUNCHAGENTS_DIR")
        return Path(env) if env else Path.home() / "Library" / "LaunchAgents"

    @staticmethod
    def _domain() -> str:
        return f"gui/{os.getuid()}"

    @staticmethod
    def _launchctl_enabled() -> bool:
        return not os.environ.get("TOK_NO_LAUNCHCTL")

    @staticmethod
    def _launchctl(*args: str, check: bool = False) -> None:
        subprocess.run(["launchctl", *args], capture_output=True, check=check)


def get_system() -> System:
    if sys.platform == "darwin":
        return MacSystem()
    raise NotImplementedError(f"unsupported platform {sys.platform!r}; only macOS is supported in v1")
