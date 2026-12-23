"""Layout of the tokward home directory and name validation."""

from __future__ import annotations

import os
import re
import stat
from dataclasses import dataclass
from pathlib import Path

_NAME_RE = re.compile(r"^[a-z0-9_-]+$")


class InvalidName(ValueError):
    pass


def validate_name(name: str) -> str:
    if not _NAME_RE.fullmatch(name):
        raise InvalidName(f"invalid token name {name!r}: use lowercase letters, digits, '_' and '-'")
    return name


@dataclass(frozen=True)
class TokHome:
    """Every path inside TOK_HOME. No other module assembles one (layout C, task 16):

    config/     written by the user (and by tok, comments kept); no values, may be versioned
    vault/      the only place holding token values
    generated/  output tok may regenerate at any time
    var/        internal state: state files, journal, audit log, job log and lock
    """

    root: Path

    @classmethod
    def from_env(cls) -> TokHome:
        env = os.environ.get("TOK_HOME")
        # Absolute, so the paths written into gitconfig, env.zsh and the plist work anywhere.
        return cls(Path(env).expanduser().absolute() if env else default_root())

    # ---- the four top-level directories ---------------------------------------------------

    @property
    def config_dir(self) -> Path:
        return self.root / "config"

    @property
    def vault_dir(self) -> Path:
        return self.root / "vault"

    @property
    def generated_dir(self) -> Path:
        return self.root / "generated"

    @property
    def var_dir(self) -> Path:
        return self.root / "var"

    def part(self, name: str) -> Path:
        """A top-level directory by its name: what a backup walks and an import moves."""
        return {"config": self.config_dir, "vault": self.vault_dir,
                "generated": self.generated_dir, "var": self.var_dir}[name]

    # ---- config/ --------------------------------------------------------------------------

    @property
    def manifest(self) -> Path:
        return self.config_dir / "tokens.toml"

    @property
    def settings(self) -> Path:
        return self.config_dir / "settings.toml"

    @property
    def templates_dir(self) -> Path:
        return self.config_dir / "templates"

    @property
    def plugins_dir(self) -> Path:
        return self.config_dir / "plugins"

    # ---- vault/ ---------------------------------------------------------------------------

    def token_file(self, name: str) -> Path:
        return self.vault_dir / f"{name}.tkn"

    @property
    def archive_root(self) -> Path:
        return self.vault_dir / "archive"

    def archive_dir(self, name: str) -> Path:
        return self.archive_root / name

    @property
    def staging_dir(self) -> Path:
        return self.vault_dir / "staging"

    def staging_file(self, name: str) -> Path:
        return self.staging_dir / f"{name}.tkn"

    @property
    def backups_dir(self) -> Path:
        return self.vault_dir / "backups"

    def token_backups_dir(self, name: str) -> Path:
        """Backups of foreign files taken before a template write (they hold old values)."""
        return self.backups_dir / name

    def intent_file(self, name: str, key: str) -> Path:
        """Hash of what the template plugin is about to write to one target (no value)."""
        return self.token_backups_dir(name) / f"{key}.intent"

    @property
    def trash_root(self) -> Path:
        """`tok delete` moves a token here, one directory per delete (see tokward.trash).
        Nothing that lists tokens looks inside: every vault glob is non-recursive."""
        return self.vault_dir / "trash"

    @property
    def recipient_file(self) -> Path:
        """Public half of the vault's age identity (vaultcrypt); the private half is in the
        Keychain. Its presence means the vault is initialised."""
        return self.vault_dir / ".recipient"

    @property
    def recovery_file(self) -> Path:
        """The vault key sealed with your recovery passphrase (age scrypt); optional."""
        return self.vault_dir / ".recovery"

    @property
    def recovery_confirmed(self) -> Path:
        """Marker: the user said the vault recovery key is stored off this Mac."""
        return self.var_dir / "vault-recovery-confirmed"

    @property
    def fingerprint_key(self) -> Path:
        """Random key for password fingerprints (values.fingerprint_for); never printed."""
        return self.vault_dir / ".fingerprint-key"

    @property
    def scratch_dir(self) -> Path:
        """Short-lived files ssh-keygen reads while a candidate key is checked."""
        return self.vault_dir / ".scratch"

    # ---- generated/ -----------------------------------------------------------------------

    @property
    def env_zsh(self) -> Path:
        return self.generated_dir / "env.zsh"

    @property
    def completion_zsh(self) -> Path:
        return self.generated_dir / "completion.zsh"

    @property
    def git_hosts(self) -> Path:
        return self.generated_dir / "git-hosts"

    @property
    def ssh_config(self) -> Path:
        """Host blocks for the ssh-config expose; ~/.ssh/config includes it."""
        return self.generated_dir / "ssh_config"

    @property
    def bin_dir(self) -> Path:
        return self.generated_dir / "bin"

    @property
    def reveal_wrapper(self) -> Path:
        """sh wrapper running `python -m tokward.reveal` with this TOK_HOME (sealed vault)."""
        return self.bin_dir / "tok-reveal"

    @property
    def env_vars(self) -> Path:
        """VAR<TAB>NAME per env-file expose; env.zsh asks tok-reveal for them (sealed vault)."""
        return self.generated_dir / "env-vars"

    @property
    def git_helper(self) -> Path:
        # The helper finds the map as "$(dirname "$0")/../git-hosts".
        return self.bin_dir / "git-credential-tok"

    # ---- var/ -----------------------------------------------------------------------------

    @property
    def state_dir(self) -> Path:
        return self.var_dir / "state"

    def state_file(self, name: str) -> Path:
        return self.state_dir / f"{name}.json"

    @property
    def global_state_file(self) -> Path:
        return self.state_dir / "_global.json"

    @property
    def journal_dir(self) -> Path:
        return self.var_dir / "journal"

    def journal_file(self, name: str) -> Path:
        return self.journal_dir / f"{name}.json"

    def lock_file(self, name: str) -> Path:
        return self.journal_dir / f"{name}.lock"

    def rename_file(self, name: str) -> Path:
        """Marker of an unfinished `tok rename NAME NEW` (names only; not a .json, so it is
        never taken for a rotation journal)."""
        return self.journal_dir / f"{name}.rename"

    def rename_files(self) -> list[Path]:
        directory = self.journal_dir
        return sorted(p for p in directory.glob("*.rename") if p.is_file()) \
            if directory.is_dir() else []

    def name_paths(self, name: str) -> list[Path]:
        """Every path derived from a token name that `tok rename` moves (the intent files
        live inside token_backups_dir). The journal and lock are not moved: a pending
        rotation blocks a rename, and a lock file holds nothing."""
        return [self.archive_dir(name), self.staging_file(name), self.token_backups_dir(name),
                self.state_file(name), self.token_file(name)]

    @property
    def audit_log(self) -> Path:
        return self.var_dir / "audit.log"

    @property
    def jobs_log(self) -> Path:
        return self.var_dir / "jobs.log"

    @property
    def jobs_lock(self) -> Path:
        return self.var_dir / "jobs.lock"

    # ---- creation and repair --------------------------------------------------------------

    def _dirs(self) -> list[Path]:
        return [self.root, self.config_dir, self.vault_dir, self.generated_dir, self.var_dir,
                self.templates_dir, self.plugins_dir,
                self.archive_root, self.staging_dir, self.backups_dir,
                self.bin_dir, self.state_dir, self.journal_dir]

    def _archive_dirs(self) -> list[Path]:
        if not self.archive_root.is_dir():
            return []
        return [d for d in sorted(self.archive_root.iterdir()) if d.is_dir()]

    def _trash_dirs(self) -> list[Path]:
        """The trash root (only once it exists) and every directory inside it."""
        root = self.trash_root
        if not root.is_dir() or root.is_symlink():
            return []
        return [root, *sorted(d for d in root.rglob("*") if d.is_dir() and not d.is_symlink())]

    def _trash_files(self) -> list[Path]:
        """Every regular file in the trash: values, archives, entry.toml, markers (all 600)."""
        root = self.trash_root
        if not root.is_dir() or root.is_symlink():
            return []
        return sorted(f for f in root.rglob("*") if f.is_file() and not f.is_symlink())

    def _token_files(self) -> list[Path]:
        files = [f for d in [self.vault_dir, self.staging_dir, *self._archive_dirs()]
                 for f in sorted(d.glob("*.tkn")) if f.is_file()]  # skips dangling links
        files += [f for f in (self.fingerprint_key, self.recipient_file, self.recovery_file)
                  if f.is_file()]
        return (files
                + self._trash_files())

    def problems(self) -> list[str]:
        """What ensure() would create or repair, without touching anything."""
        out: list[str] = []
        for d in [*self._dirs(), *self._archive_dirs(), *self._trash_dirs()]:
            if not d.is_dir():
                out.append(f"missing directory {d}")
            elif stat.S_IMODE(d.stat().st_mode) != 0o700:
                out.append(f"directory permissions {stat.S_IMODE(d.stat().st_mode):04o}: {d}")
        for f in self._token_files():
            mode = stat.S_IMODE(f.stat().st_mode)
            if mode != 0o600:
                out.append(f"file permissions {mode:04o}: {f.relative_to(self.root)}")
        return out

    def ensure(self) -> list[str]:
        """Create the directory tree and repair permissions; return a warning per fixed file."""
        for d in self._dirs():
            d.mkdir(mode=0o700, parents=True, exist_ok=True)
            d.chmod(0o700)
        for d in [*self._archive_dirs(), *self._trash_dirs()]:
            d.chmod(0o700)

        warnings: list[str] = []
        for f in self._token_files():
            mode = stat.S_IMODE(f.stat().st_mode)
            if mode != 0o600:
                f.chmod(0o600)
                warnings.append(
                    f"fixed permissions {mode:04o} -> 0600: {f.relative_to(self.root)}")
        return warnings


def display(path: Path) -> str:
    """`path` for messages, with the home directory shortened to `~`."""
    home = Path.home()
    return f"~/{path.relative_to(home)}" if path.is_relative_to(home) else str(path)


def default_root() -> Path:
    return Path.home() / ".tokward"


def legacy_root() -> Path:
    """The default TOK_HOME before layout C (task 16)."""
    return Path.home() / ".config" / "tokens"


@dataclass(frozen=True)
class LegacyHome:
    """The flat layout tok used before layout C; read only by the migration."""

    root: Path

    @property
    def manifest(self) -> Path:
        return self.root / "tokens.toml"

    @property
    def templates_dir(self) -> Path:
        return self.root / "templates"

    @property
    def plugins_dir(self) -> Path:
        return self.root / "plugins"

    def token_files(self) -> list[Path]:
        return sorted(p for p in self.root.glob("*.tkn")
                      if p.is_file() and not p.name.startswith("."))

    @property
    def archive_root(self) -> Path:
        return self.root / "archive"

    @property
    def staging_dir(self) -> Path:
        return self.root / "staging"

    @property
    def state_dir(self) -> Path:
        return self.root / "state"

    @property
    def backups_dir(self) -> Path:
        return self.state_dir / "backups"

    @property
    def journal_dir(self) -> Path:
        return self.root / "journal"

    @property
    def audit_log(self) -> Path:
        return self.root / "audit.log"

    @property
    def jobs_log(self) -> Path:
        """Where the daily job logged (state/jobs.log; a top-level jobs.log is accepted)."""
        in_state = self.state_dir / "jobs.log"
        return in_state if in_state.is_file() else self.root / "jobs.log"

    @property
    def env_zsh(self) -> Path:
        return self.root / "env.zsh"

    @property
    def git_helper(self) -> Path:
        return self.root / "bin" / "git-credential-tok"

    def entries(self) -> list[Path]:
        """Top-level entries that only the old layout has (empty: not an old layout)."""
        names = ("tokens.toml", "templates", "plugins", "archive", "staging", "state", "journal",
                 "audit.log", "jobs.log", "env.zsh", "git-hosts", "bin")
        return [self.root / n for n in names if (self.root / n).exists()] + self.token_files()
