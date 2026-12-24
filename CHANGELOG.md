# Changelog

## 1.3.0 — 2026-12-24

- `tok doctor`: checks setup, every token with its provider, every expose, the audit log and the
  backup for real, looks for token values in tok's own files outside `vault/`, and changes nothing
  (tok explain doctor).
- `tok scan [PATH...]`: finds tokens written straight into shell, git and tool configs or into a
  directory, remote URLs included, without printing them (tok explain scan).
- Fix: git variables exported by a hook, an IDE or a script (`GIT_CONFIG`, `GIT_ALLOW_PROTOCOL`,
  `GIT_TRACE_CURL` and others) no longer break the `git-ls-remote` check and the `git-helper`
  expose, and cannot make git write the checked token to a trace file.
- `tok status` tells when a token has an `env-file` expose but no zsh startup file loads
  `env.zsh`.

## 1.2.0 — 2026-12-24

- `tok backup --to DIR`: the whole tok home in one encrypted file in a folder you choose, now and
  then daily (the last 14 days stay, `[backup]` in settings.toml). `tok export FILE` writes the same
  file anywhere, `tok import FILE` restores it, e.g. on a new Mac. It opens with the recovery
  passphrase (tok explain backup).
- Fix: two `tok` commands at once could drop a token from `tokens.toml`. `tok add` reads it again
  after you type the value, and any command refuses to save over a change it has not seen.
- README: the comparison is checked against the vendors' documentation, and the Planned list is
  up to date.

## 1.1.2 — 2026-12-23

- Fix: with a Homebrew install, the Claude Code hook and the git helper of an encrypted vault
  still named the version directory that `brew upgrade` deletes; they now go through `opt`.

## 1.1.1 — 2026-12-23

- Install with Homebrew: `brew install anarchangeldev/tap/tokward`. The Claude Code hook keeps the
  version-free path of such an install, so `brew upgrade` does not break the guard.
- README: a terminal demo and a comparison with other tools.
- Fix: `tok login` no longer fails with "the login service did not start" on a Mac with slow
  DNS; the service looked up its own host name when it started.
- Help text and code comments no longer point at the internal design spec.

## 1.1.0 — 2026-12-23

- Public release prep: Apache-2.0 license (`LICENSE`, `NOTICE`), `SECURITY.md`, a README banner and badges, install from the public
  HTTPS repo, examples and tests use neutral hosts, design notes moved out of the repo.
- New topic `tok explain apps`: `tok run` for one-off commands and scheduled jobs, `tok get`
  called by the code of a long-running app (why, what the app must look after, a getter);
  `tok help run`, `tok help get`, the overview, `agents` and the README point to it.
- `run-ref` records any file that asks tok for the token (`tok run`, `tok get` or
  `tok emit`), not only `tok run`. Fix: `tok explain formats` and the MCP recipe advised a
  `file-ref` for a `headersHelper` that runs `tok emit`, which made a sealed token plain for
  nothing; they now advise `run-ref`.
- New live expose `run-ref` (`path`, `pattern`, `note`): records a file that uses the token
  through `tok run`, keeps the token sealed and stays off the rotation checklist;
  `tok status` turns it ✗ when the file is gone or no longer contains the pattern (without one,
  the token's name as a whole word). Renaming names each run-ref file to change and
  rewrites OLD in its `pattern`; deleting the token says its `tok run` will fail.
- `file-ref` matches the token name as a whole word: `svc` no longer counts as found in a
  file that only says `svc-other`.
- Fix: an agent session could make a sealed token plain by adding a `file-ref` or
  `ssh-config` expose or by `tok edit NAME storage=plain`; tok now refuses those there, as
  it refuses delete and the vault key commands.
- `tok login --url URL [NAME]` signs an agent in to a web page in Chrome without the agent
  seeing the password: a one-shot service on 127.0.0.1, bound to the page's origin, hands the
  username and password to a printed JavaScript snippet that fills and submits the form. New
  live expose `web-login` (`url` pattern, `username`, selectors); in an agent session tok and
  the guard refuse to change where an agent may sign in. `tok explain login`.
- Fix: built-in plugins and the clipboard-clearing helper run Python isolated (`-I`), so a
  `tokward` package in the current directory or on `PYTHONPATH` can no longer run in their
  place and read a token value.
- Encrypted vault: once the vault is initialised, values, the archive, staging and the
  password fingerprint key are sealed with `age` (the key in the macOS Keychain, read without
  a prompt). Settings `clearance.enforce` (`{ D = "sealed" }` by default, or `"plain"`) and the
  manifest field `storage = "plain"` keep chosen values in plain files. New dependency `pyrage`.
- `tok vault sync [--dry-run]` converts every file holding a value (active, staging, archive,
  template backups, trash, fingerprint key) to its storage, verifying each before replacing
  it; tok runs it per token when `storage` or the exposes change, and after an adopt or a
  resurrect. `tok explain vault`.
- `tok vault init`, `recovery`, `recover` and `decrypt PATH`, and a new `tok setup` step
  `vault` (key in the Keychain, recovery key shown once, everything sealed). `--check` fails
  when the key is missing or a file is not in its storage. The guard denies the four key
  commands and `security` reads of tok's Keychain item; tok refuses them in an agent session.
- Recovery by passphrase: `tok setup` / `tok vault init` offer a passphrase (vault key sealed
  with it in `vault/.recovery`, age scrypt) or the key shown once; `tok vault recovery
  --passphrase` sets or replaces it, and `tok vault recover` takes the key or the passphrase.
- Fix: turning the vault on left the old git helper in `generated/bin`, which cannot read the
  new `@NAME` lines, so git asked for a password until `tok expose apply`. Every tok run now
  replaces an outdated helper, and `tok status` checks the git-helper and env-file exposes in
  their sealed-vault form (they showed ✗ missing).
- The guard also denies `security find-generic-password`/`find-internet-password` with `-w`
  or `-g` and `security export`; tok rewrites `generated/bin/tok-reveal` by itself when the
  Python it names is gone.
- On a sealed vault the git helper map holds `@NAME` and env.zsh calls
  `generated/bin/tok-reveal` once, a lean entry point that opens only what those exposes hand
  out. `ssh-config` and `file-ref` tokens stay plain (ssh reads the file); template backups are
  sealed; `tok show` prints the storage and why.
- `tok delete NAME [--yes | --force] [--dry-run]` moves a token (value, archive, state,
  backups, its `tokens.toml` table) into `vault/trash/` and regenerates the live maps;
  `tok resurrect NAME` brings it back, `tok purge [NAME] [--older-than Nd]` empties the
  trash, `tok list --deleted` lists it. `--force` deletes for good. The Claude Code guard
  denies all three to agents, and tok refuses them while an `agents.env_markers` variable
  is set. `tok setup` checks and repairs the trash permissions.
- The Claude Code guard also catches `tok get`/`copy`/`emit` behind `env`, `sudo`, `time`,
  `VAR=value`, `uv run --project …` or a path to tok.

## 1.0.5 — 2026-11-04

- `tok run` help, README and `tok explain agents` say why `-- echo $VAR` prints nothing
  (the calling shell expands it first) and show `sh -c '…'`.
- Every option has a help text (`tok add --description`, `--provider`, `--expires`,
  `--from-clipboard` had none); a test now fails on an option without one.
- `tok rename OLD NEW [--dry-run]` (also `tok edit OLD name=NEW`): the value file, archive,
  state, backups, the `[tokens.OLD]` table and the generated git-hosts, env.zsh and
  ssh_config follow the new name; a `file-ref` gets a warning; rerun finishes an
  interrupted rename.
- Credential kinds: every entry has a `kind` (`token`, `password`, `ssh-key`), set with
  `tok add NAME --kind KIND`. A password is kept exactly and always shown `****`; an SSH key is
  validated by `ssh-keygen` and shown as type and SHA256 fingerprint. `tok explain kinds`.
- A password's fingerprint is keyed (HMAC-SHA256 with `vault/.fingerprint-key`), so show,
  history and the audit log give no offline guessing oracle; tokens keep the plain SHA-256.
- `--from-file PATH` on `tok add`, `set` and `rotate` (a regular file of at most 1 MiB); tok
  never deletes the source file.
- Copying an SSH key out of the vault warns (not for `ssh-config` and `file-ref`, which read
  the `.tkn` in place); `tok status` notes it; `get`/`emit` refuse any `--format` other than
  `raw` for it.
- `ssh-config` expose: ssh reads the key straight from the vault through
  `generated/ssh_config`, no copy. New `tok setup` step `ssh` (`--only ssh`) adds the
  `Include` line to `~/.ssh/config`, backup first.
- `tok get --format` (raw, bearer, basic, `[formats]` names in settings.toml, or a
  template with `{token}`, `{username}`, `{meta.KEY}`, `{base64:…}`) and `--header NAME`;
  `tok emit` as its alias, e.g. for an MCP server's `headersHelper`.
- Tab completion for zsh (`tok setup --only completion`, `tok completion zsh`): commands,
  options, token names, plugins and their arguments (your plugins too, through `describe`),
  `tok edit` fields, versions, explain entries; fzf-tab preview without values.
- `tok explain [TOPIC|FIELD|PLUGIN]`: the concepts, every manifest and settings field and
  every built-in plugin, from one schema that `tok edit` shares; `--list` names them all.
- `tok help [COMMAND]...`: same output as `--help`, for tok or any command.
- `tok edit NAME FIELD=VALUE` / `--unset FIELD`: change `description`, `provider`,
  `provider_name`, `expires`, `retired` and `meta.KEY` without a rotation.
- Manifest: `provider_name` (the token's name at the provider), `retired` (no checks,
  notices or hints) and a free `meta` table.

## 1.0.0 — 2026-11-03

First release. macOS only.

- **Inventory.** One `.tkn` file per token in the tok home (`~/.tokward` by default), a
  manifest in `config/tokens.toml`. `tok add`, `set`, `list`, `show`, `get`, `copy`
  (clipboard cleared after 30 s) and `run` (token only in one process's environment).
- **Archive.** Every change keeps the previous value; `tok history` and `tok restore`.
  Nothing is ever deleted.
- **Exposes.** Track every place a token is used: `git-helper` (plain `sh`, works without
  `tok`), `env-file` (generated `env.zsh`), `template` (rendered config file with a backup
  before every write), `file-ref` and `manual-note` with `tok expose confirm`.
- **Checks.** `http-status` and `git-ls-remote` plugins; results and expiry dates feed
  `tok status`.
- **Rotation as a transaction.** The new value is checked before activation, copies are
  rewritten, any failure rolls back; interrupted rotations resume or abort with
  `tok set NAME --resume` / `--abort`.
- **Expiry watch.** A daily launchd job (`tok jobs run-due`) with macOS and command
  notifications.
- **Audit.** Every action in an append-only log with a hash chain; `tok audit verify`.
- **Agents.** `env.zsh` withholds exports inside agent sessions; a Claude Code guard hook
  keeps agents from reading token files directly.
- **Plugins.** Executables with the value on stdin and a JSON reply, for checks, exposes,
  rotation, notifications and storage.
- **Install and setup.** `install.sh`, `tok setup` (shell, daily job, Claude hook, adopting
  existing `.tkn` files, migration from `~/.config/tokens`), `tok setup --check`,
  `tok --version`.
