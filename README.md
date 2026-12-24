<p align="center">
  <a href="https://www.anarchangel.cz/projects/tokward">
    <picture>
      <source media="(prefers-color-scheme: dark)" srcset="assets/banner-dark.svg">
      <img alt="tokward: a vault for your tokens that knows where each one is used" src="assets/banner-light.svg" width="100%">
    </picture>
  </a>
</p>

<p align="center">
  <a href="https://github.com/anarchangeldev/tokward/actions/workflows/tests.yml"><img alt="Tests" src="https://img.shields.io/github/actions/workflow/status/anarchangeldev/tokward/tests.yml?branch=main&style=flat-square&label=tests"></a>
  <a href="LICENSE"><img alt="License: Apache-2.0" src="https://img.shields.io/badge/license-Apache--2.0-b68cff?style=flat-square"></a>
  <a href="CHANGELOG.md"><img alt="Version" src="https://img.shields.io/badge/dynamic/toml?url=https%3A%2F%2Fraw.githubusercontent.com%2Fanarchangeldev%2Ftokward%2Fmain%2Fpyproject.toml&query=project.version&label=version&style=flat-square&color=4fd6ea"></a>
  <a href="https://www.python.org/"><img alt="Python 3.12+" src="https://img.shields.io/badge/python-3.12%2B-3776AB?style=flat-square&logo=python&logoColor=white"></a>
  <a href="#known-limitations"><img alt="macOS" src="https://img.shields.io/badge/platform-macOS-0d1017?style=flat-square&logo=apple&logoColor=white"></a>
  <a href="#security-model"><img alt="Encrypted with age" src="https://img.shields.io/badge/encrypted%20with-age-5fe39a?style=flat-square"></a>
  <a href="#recipes"><img alt="Built for AI agents" src="https://img.shields.io/badge/built%20for-AI%20agents-ff8f6b?style=flat-square&logo=anthropic&logoColor=white"></a>
  <a href="README_CZ.md"><img alt="Česky" src="https://img.shields.io/badge/%C4%8Desky-README__CZ-eee?style=flat-square"></a>
</p>

<p align="center">
  <a href="#quickstart-60-seconds"><b>Quickstart</b></a> · <a href="#install">Install</a> · <a href="#command-reference">Commands</a> · <a href="#security-model">Security model</a> · <a href="https://www.anarchangel.cz/projects/tokward">Project page ↗</a>
</p>

`tok` is a vault for your tokens, passwords and keys that knows **where each one is used**. Every
secret sits in one locked-down place (owner-only, private directory, archived and audited) instead
of being copied into configs, shell history and chat transcripts. Programs and AI agents get the
value only when they need it, and only for that process.

macOS only for now. Python 3.12+, installed with `uv`.

<p align="center"><img alt="Demo: tok add, tok run, tok list and tok audit in a terminal" src="assets/demo.gif" width="100%"></p>

## What & why

Every token, password or key lives somewhere: your git config, your `.zshrc`, a tool's config, a
script, an IDE dialog. Six months later nobody knows where, who has access, or when it expires.
Then one morning `git pull` fails and the hunt begins.

**tokward remembers for you, and hands out access deliberately.**

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/flow-en-dark.svg">
    <img alt="Where tok hands a token out: git, your shell, any command, an AI agent, config files" src="assets/flow-en-light.svg" width="100%">
  </picture>
</p>

- **It knows where things are.** For each credential it keeps a map of every place it's used:
  git, shell, config files, and manual places like an IDE dialog. `tok status` shows them all and
  whether each has the current version.
- **It gives access to programs, not to your clipboard.** Git gets the token through a credential
  helper, your shell through a generated `env.zsh`. Any command can get it for its own process
  only: `tok run github -- gh pr list`. The value doesn't sit around and never shows up in output.
- **It's safe for AI agents.** An agent uses a token through `tok run` without ever seeing it or
  printing it into the conversation. Every access is audited: who, when, which token, for what.
  This guards against accidents, not against an agent that sets out to get the value
  ([Security model](#security-model)).
- **Encrypted on disk.** Values are sealed with `age`; the key lives in the macOS Keychain and
  tok reads it without asking, so nothing changes day to day. A stray `cat`, a backup or a
  synced folder no longer holds a readable token (except the copies a tool needs in plain,
  see [Security model](#security-model)).
- **It survives a lost Mac.** `tok backup` keeps a daily encrypted copy of everything in a folder
  you choose; `tok import` brings it back with your recovery passphrase.
- **Access levels (clearance)** *(coming soon)*. Agents and scripts get cards with grants; the
  most sensitive classes unlock with Touch ID.
- **It knows the token is alive.** A daily check verifies it against the service and warns you
  well before expiry, or as soon as it stops working.
- **It walks you through rotation.** The new token is verified first, then written everywhere tok
  can reach. You get a checklist for the rest, and any failure rolls everything back. No version
  is ever lost. Fully automatic rotation through the provider's API *(coming soon)* plugs into the
  same transaction.

## How it compares

|                                                     | tok           | 1Password CLI | pass  | sops         | Doppler         |
| --------------------------------------------------- | ------------- | ------------- | ----- | ------------ | --------------- |
| Tracks which files and tools use a secret           | ✓             | –             | –     | –            | partly          |
| Runs a command with secrets only in its environment | ✓ `tok run`   | ✓ `op run`    | –     | ✓ `exec-env` | ✓ `doppler run` |
| Rotates the value at the provider                   | –             | –             | –     | –            | some services   |
| Updates copies after a rotation, with rollback      | ✓             | –             | –     | –            | partly          |
| On-demand check that a token still works            | ✓             | –             | –     | –            | –               |
| Claude Code hook against reading secrets            | ✓             | –             | –     | –            | –               |
| Signs an AI agent in to a website, password unseen  | ✓ `tok login` | ✓             | –     | –            | –               |
| Log of who used a secret                            | ✓ local       | ✓             | –     | optional     | ✓               |
| Encrypted at rest                                   | ✓ age         | ✓             | ✓ gpg | ✓            | ✓               |
| Works without an account or server                  | ✓             | –             | ✓     | ✓            | –               |
| Sharing in a team                                   | –             | ✓             | ✓ git | ✓ git        | ✓               |
| Platforms                                           | macOS         | all           | Unix  | all          | all             |
| Price                                               | free          | paid          | free  | free         | free tier       |

1Password has its own [Claude Code hook](https://github.com/1Password/agent-hooks), for another job:
it checks that mounted `.env` files are in place before a command runs. It also warns before an
item expires and has an SSH agent. Doppler has an MCP server, and `sops rotate` renews the key of
the encrypted file, not the secret in it.

tok is not a team secrets manager and does not try to be one. It is for the tokens, keys and
passwords on your own machine: it remembers where each one lives, hands it out without showing
it, and gets you through a rotation without breaking half your tools. It can sit next to
1Password or sops; reading values from 1Password is on the [Planned](#planned) list.

<sub>Checked against the vendors' documentation in December 2026; – means we found nothing there. Spot a mistake? Please
[open an issue](https://github.com/anarchangeldev/tokward/issues).</sub>

## Quickstart (60 seconds)

```bash
uv tool install git+https://github.com/anarchangeldev/tokward.git   # (install step)
tok setup                     # asks before each step; safe to run again
printf '%s' 'example_token_value_1234567890' | tok add svc_demo --stdin --description "Demo token"
tok run svc_demo -- sh -c 'echo "the command sees a ${#TOK_SVC_DEMO}-character token"'
tok status
```

Expected output of the last three commands:

```text
added svc_demo (bc34b2f91184)
the command sees a 30-character token
svc_demo  ok  check: -  expires: unknown
  no exposes
```

`bc34b2f91184` is the token's **fingerprint**: the first 12 hex characters of its SHA-256.
A password's fingerprint is an HMAC-SHA256 keyed with a random secret in the vault
(`vault/.fingerprint-key`), so it cannot be used to test guesses offline. `tok` shows
fingerprints everywhere instead of values. With a real token, run `tok add NAME`
without `--stdin` and paste the value at the hidden prompt, so it stays out of your shell
history.

## Install

Requirements: macOS, [uv](https://docs.astral.sh/uv/) (the installer offers to get it with
Homebrew), `git`, `zsh`.

**Installer script:**

```bash
curl -LsSf https://raw.githubusercontent.com/anarchangeldev/tokward/main/install.sh | sh
```

The script checks that you are on macOS, installs `uv` with Homebrew when it is missing, runs
`uv tool install`, then starts `tok setup`. Arguments go to `tok setup`, so `sh install.sh
--yes` accepts every setup step. `TOKWARD_SOURCE` overrides where `uv` installs from.

**Homebrew:**

```bash
brew install anarchangeldev/tap/tokward
tok setup
```

**With uv directly:**

```bash
uv tool install git+https://github.com/anarchangeldev/tokward.git
tok setup
```

If `tok: command not found` after a plain `uv tool install`, uv's bin directory is not on
your `PATH` yet. Run `uv tool update-shell`, or add `export PATH="$HOME/.local/bin:$PATH"`
to `~/.zshrc` (use the directory `uv tool dir --bin` prints), then open a new terminal.
`install.sh` prints the same advice when it applies.

Or with the installer from a clone:

```bash
git clone https://github.com/anarchangeldev/tokward.git && cd tokward
TOKWARD_SOURCE="$PWD" sh install.sh
```

**pipx** works too:

```bash
pipx install git+https://github.com/anarchangeldev/tokward.git
```

**For development**, an editable install from a checkout:

```bash
uv tool install --editable ~/src/tokward
```

**Upgrade:**

```bash
uv tool upgrade tokward       # or: brew upgrade tokward
tok setup --check             # the Claude Code hook path can change; re-run 'tok setup' if ✗
```

Coming from a version that kept everything in `~/.config/tokens`? See
[Upgrade / migration from ~/.config/tokens](#upgrade--migration-from-configtokens).

**Uninstall:**

```bash
tok jobs uninstall            # remove the daily launchd job
tok status                    # note the git-helper exposes, then for each one:
tok expose remove svc_git 1   # removes its credential.* entries from ~/.gitconfig
uv tool uninstall tokward     # or: brew uninstall tokward
```

Then delete the two lines `# tokward` and `source '…/env.zsh'` from `~/.zshrc`, and the
`tok_guard.py` hook from `~/.claude/settings.json`. Your data in `TOK_HOME`
(`~/.tokward`) stays: tokens, archive, manifest and audit log. Delete that directory
yourself if you really want them gone.

### Upgrade / migration from ~/.config/tokens

Older versions kept everything flat in `~/.config/tokens`. Now `TOK_HOME` defaults to
`~/.tokward` and is split into `config/`, `vault/`, `generated/` and `var/` (see
[Token and the `.tkn` file](#token-and-the-tkn-file)): values sit only in `vault/`, the
configuration can be versioned, and generated files can be thrown away.

**Only a directory created by tok migrates automatically**: one with `tokens.toml` at its
root. A hand-made `~/.config/tokens` (a few `.tkn` files and your own helper script) is left exactly as it is; `tok setup` shows "found tokens not managed by tok in …;
import them by hand". Import those tokens with `tok add NAME` (paste the value) and
`tok expose add`, then point git and your shell at tok and retire the old files yourself.

```bash
uv tool upgrade tokward
tok setup --check             # ✗ migrate while the old layout exists
tok setup                     # the first step, migrate, asks [y/N]
```

Until the migration is done, every command except `tok setup` and `tok status` (read only)
stops with "migrate first: run 'tok setup'", so nothing is written into the new home by
accident. The `migrate` step (also for a flat layout in a custom `TOK_HOME`, migrated in
place):

1. Refuses while a rotation is unfinished in the old layout. Finish it first with
   `tok set NAME --resume` or `--abort` from the version that started it.
2. Refuses, copying nothing, when your global git config (includes followed) or a zsh startup
   file (`.zshenv`, `.zprofile`, `.zshrc`, `.zlogin`) refers into the old directory in a way
   tok cannot rewrite, i.e. anything but tok's own git helper and the `env.zsh` source line.
   It lists each place as `file:line`.
3. Loads the old `tokens.toml` with the new rules and renders `git-hosts` and `env.zsh` in
   memory; a manifest this version rejects stops the step before anything is copied.
4. Copies everything into its new place: `tokens.toml`, `templates/` and `plugins/` to
   `config/`; `*.tkn`, `archive/`, `staging/` and `state/backups/` to `vault/`;
   `state/*.json`, `journal/`, `audit.log` and the job log to `var/`. File modes are kept. It
   refuses, changing nothing, if the new home already holds a different file at that place
   and names both: keep the new-home value and move the old file aside.
5. Verifies every copy byte for byte (every `.tkn` in the root, the archive and staging) and
   the file count of every archive directory, then regenerates `generated/`.
6. Points the `credential.https://<host>.helper` entries at
   `~/.tokward/generated/bin/git-credential-tok` in whichever global gitconfig holds them
   (`~/.gitconfig` or `~/.config/git/config`) and the `source` line in `~/.zshrc` at the new
   `env.zsh`, each after a `.bak-YYYYMMDD-HHMMSS` backup, and reinstalls an installed daily job
   with the new `TOK_HOME`.
7. Renames the old directory to `~/.config/tokens.migrated-<UTC timestamp>` with a
   `MIGRATED.txt` note inside. Nothing is deleted. If `~/.config/tokens` is a symlink, only
   the link is renamed; the summary names its target, which still holds the old values.

A failure before step 7 leaves the old directory in place and git working; running
`tok setup` again continues (`--check` keeps showing `✗ migrate` until it is done). While the
migration is pending, `tok setup` also skips the steps that would write into the new home or
point at it (`home`, `adopt`, `shell`, `jobs`, `claude`). The retired directory still holds
token values: delete it yourself once everything works. **Verify:** `tok setup --check` and
`tok status`.

## Setup

`tok setup` is a wizard you can run any number of times. Each step first checks whether it is
already done (`✓`) and asks only about the rest. The steps, in order:

- **migrate** — moves the data of an older version from `~/.config/tokens` into the new
  layout and points git and zsh at it; see
  [Upgrade / migration](#upgrade--migration-from-configtokens). Asks `[y/N]`.
- **home** — creates `TOK_HOME` (`~/.tokward`, mode `0700`) with `config/`, `vault/`,
  `generated/` and `var/`. Asks `[Y/n]`.
- **adopt** — registers `.tkn` files that are already in `TOK_HOME` but not in the manifest,
  under their own names (`tok add NAME --adopt` does the same for one file). Asks `[Y/n]`.
- **vault** — turns encryption on: creates the vault key (private half in the Keychain,
  public half `vault/.recipient`), sets up recovery on a terminal (a passphrase you choose,
  or the key shown once for you to store), then seals every stored value (`tok vault sync`) and regenerates the git
  helper map and `env.zsh`. `--check` fails while the key is missing from the Keychain or a
  file is not in its storage, and reminds you while the recovery key is unconfirmed. Asks
  `[Y/n]`.
- **shell** — generates `env.zsh` and appends `source '~/.tokward/generated/env.zsh'` to
  `~/.zshrc`. Asks `[y/N]`: `~/.zshrc` is your file, so the default is no.
- **completion** — writes `generated/completion.zsh` and appends its `source` line to
  `~/.zshrc`, for Tab completion (see below). Asks `[y/N]`.
- **ssh** — only when you have an `ssh-config` expose: inserts one `Include "<path>"` line
  for `generated/ssh_config` before the first `Host` or `Match` line of `~/.ssh/config` (at the
  top if there is none), after a backup; creates the file (`0600`) and `~/.ssh` (`0700`) when
  missing, and warns when your own `Host` block for the same host would win. Asks `[y/N]`.
- **jobs** — installs the daily launchd job (`tok jobs install`). Asks `[Y/n]`.
- **claude** — adds the guard hook to `~/.claude/settings.json`. Asks `[y/N]`.
- **status** — prints `tok status`. Never asks.

Before `tok setup` changes `~/.zshrc`, `~/.ssh/config`, `~/.claude/settings.json` or (when
migrating) the global gitconfig, it copies the file to `<file>.bak-YYYYMMDD-HHMMSS`. It never overwrites an
existing backup. Outside `tok setup`, `tok` never writes the first three files;
`tok integrations claude` and `tok expose add … env-file` only print what to add.

Options:

- **`--check`** — report `✓`/`✗` per step and change nothing; exit 1 when a step is missing.
- **`--dry-run`** — show what each missing step would do, change nothing.
- **`--yes`** / **`-y`** — answer yes to every question, including the five `[y/N]` ones.
- **`--only STEP,...`** / **`--skip STEP,...`** — limit the run to some steps
  (`migrate, home, adopt, vault, shell, completion, ssh, jobs, claude, status`).

Without a terminal (in a script, or under an agent), `tok setup` asks nothing and skips every
step that needs an answer, telling you to run `tok setup --yes`.

```bash
tok setup --check
tok setup --only shell,claude
tok setup --skip claude --yes
```

```text
$ tok setup --check
✓ migrate     Move tok data to the new layout
✓ home        Prepare the tok home directory
✓ adopt       Register existing .tkn files
✗ shell       Load env.zsh in your zsh shell: generate ~/.tokward/generated/env.zsh; append source '~/.tokward/generated/env.zsh' to ~/.zshrc (backup first)
✗ completion  Tab completion in your zsh shell: write ~/.tokward/generated/completion.zsh; append source '~/.tokward/generated/completion.zsh' to ~/.zshrc (backup first)
✓ ssh         Include tok's ssh config in ~/.ssh/config
✓ jobs        Install the daily check job
✗ claude      Add the Claude Code guard hook: add the tok guard hook to ~/.claude/settings.json (backup first)
run 'tok setup' to fix what is missing
```

(Real output prints absolute paths; they are shortened to `~` throughout this README.)

`TOK_HOME` moves the whole data directory. Tests and experiments also use `TOK_ZSHRC`,
`TOK_SSH_CONFIG`, `TOK_CLAUDE_SETTINGS`, `TOK_LAUNCHAGENTS_DIR`, `GIT_CONFIG_GLOBAL` and
`TOK_NO_LAUNCHCTL=1`, so they never touch your real files.

### Tab completion

`tok setup --only completion` writes `generated/completion.zsh` and sources it from
`~/.zshrc`. Then Tab completes, with a short description for each entry:

- commands and subcommands (`tok ⇥`, `tok expose ⇥`), and every option (`tok set NAME --⇥`);
- token names wherever a token goes, plus `NAME=VAR` for `tok run`; after `tok run … --`
  the command itself completes as usual;
- expose plugins (built-in and yours), and their `KEY=` arguments for `tok expose add`;
- `tok edit` fields (`expires=`, `retired=true|false`, `meta.KEY=`), `tok restore`
  versions, expose numbers for `tok expose remove` and `confirm`, `tok explain` entries,
  `tok help` commands.

With [fzf-tab](https://github.com/Aloxaf/fzf-tab), a preview pane shows the highlighted entry:
a token's metadata (never its value), an explain entry, or a plugin. Completion reads only the
manifest, state and plugin descriptions. `tok completion zsh` prints the script. It needs zsh's
`compinit`; terminals with their own completion engine (Warp) do not use it.

## Concepts

Everything in this section is also built into `tok`: `tok explain` shows the overview and
the topics, `tok explain rotation` one topic, `tok explain token.expires` one manifest field,
`tok explain expose.template` one plugin. `tok explain --list` names them all.

### Token and the `.tkn` file

A token has a name (`[a-z0-9_-]+`) and one active value in `TOK_HOME/vault/<name>.tkn`: one
line, no trailing newline, mode `0600`. The name is the file name. A program that cannot do anything
smarter can simply read that file.

```text
~/.tokward/                        # TOK_HOME, mode 700
├── config/                        # what you write: no values, safe to read and version
│   ├── tokens.toml                # manifest: tokens and their exposes
│   ├── settings.toml              # global settings (optional)
│   ├── templates/                 # sources for template exposes
│   └── plugins/<type>/<name>      # your own plugins, preferred over built-in ones
├── vault/                         # the ONLY place that holds values, mode 700
│   ├── <name>.tkn                 # active value, mode 600
│   ├── archive/<name>/<ts>_<reason>.tkn   # every previous and rejected value (kept until tok delete --force / tok purge)
│   ├── staging/                   # the candidate value during a rotation
│   ├── backups/                   # copies of foreign files before tok wrote them
│   ├── trash/<name>-<ts>/         # deleted tokens (tok delete, resurrect, purge)
│   └── .fingerprint-key           # keys password fingerprints, mode 600, never printed
├── generated/                     # tok rewrites these at any time; no values
│   ├── env.zsh                    # sourced by your zsh
│   ├── git-hosts                  # map host -> username -> .tkn path
│   └── bin/git-credential-tok     # the git helper, plain POSIX sh
└── var/                           # tok's own bookkeeping; no values
    ├── state/<name>.json          # what tok found out (JSON)
    ├── journal/                   # the log of a rotation in progress
    ├── audit.log                  # JSONL with a hash chain
    └── jobs.log, jobs.lock        # the daily job's log and lock
```

Only `vault/` holds values. `config/` can go into a git repository of its own, and
`generated/` can be deleted: `tok expose apply` and `tok setup` write it again.

Every write of a value is atomic: a temp file in the same directory, `fsync`, `rename`.

### Kinds: token, password, ssh-key

Every entry has a `kind`, fixed when it is added (`tok add NAME --kind KIND`; `tok edit` does
not change it). The kind decides what a value may look like and how it is shown:

- **`token`** (default) — one line, surrounding whitespace trimmed; shown masked.
- **`password`** — one line kept exactly as typed, only one trailing line break dropped;
  empty or whitespace only is refused. Always shown as `****`, the length hidden; its
  fingerprint is keyed (see above).
- **`ssh-key`** — a private key, several lines, stored with exactly one final newline and
  validated by `ssh-keygen`; passphrase-protected keys are accepted. Shown as the key type
  and its SHA256 fingerprint, never the key.

A value comes from the hidden prompt, `--stdin`, `--from-clipboard` or `--from-file PATH`
(`add`, `set`, `rotate`; the sources exclude each other). `--from-file` takes a regular file
of at most 1 MiB. A key cannot be typed at the prompt: use `--from-file`, `--stdin` or the
clipboard. `tok` never deletes the source file. `tok get` and `tok emit` refuse any
`--format` other than `raw` for an `ssh-key`. Copying a key out of the vault (`tok copy`, or
any expose except `ssh-config` and `file-ref`, whose consumers read the `.tkn` itself) works
but warns, and `tok status` notes it.

### Manifest

`tokens.toml` describes each token: description, provider, how to check it, how to rotate it,
its expiry, and where it is exposed. `tok add` and `tok expose add` edit it for you; you can
also edit it by hand. `tok` keeps your comments and key order. An invalid manifest stops with
an error that names the line; it never drops an entry silently. See
[Manifest reference](#manifest-reference) and
[`docs/examples/tokens.toml`](docs/examples/tokens.toml).

### Archive: nothing is deleted unless you delete the token

Every value that stops being active goes to `vault/archive/<name>/<ts>_<reason>.tkn`. `<ts>`
is UTC `YYYYMMDDTHHMMSSZ` (with `-1`, `-2` on a collision), and the part before `_` is the
version id. Reasons:

- **`replaced`** — the value was active and a `set` or `rotate` replaced it.
- **`restored-from`** — the value was active and `tok restore` replaced it.
- **`rejected`** — a candidate that never became active: its check failed, or the rotation
  was aborted or rolled back. Even a mistyped paste is kept.

`tok history NAME` lists the versions; `tok restore NAME VERSION` brings one back. tok
deletes archived values only together with their token: `tok delete NAME` moves the archive
to the trash, `tok delete NAME --force` and `tok purge` remove it for good.

### Expose: where a token is used

An **expose** is one place that uses a token. There are three kinds, depending on where the
value lives:

| kind   | the value lives        | after a rotation        | plugins                                                        |
|--------|------------------------|-------------------------|----------------------------------------------------------------|
| live   | only in `<name>.tkn`   | nothing: read at use    | git-helper, env-file, file-ref, run-ref, ssh-config, web-login |
| copy   | also in a foreign file | `tok` rewrites it       | template                                                       |
| manual | out of `tok`'s reach   | checklist, then confirm | manual-note                                                    |

Each expose reports one state:

- **`ok`** — the place is up to date.
- **`stale`** — it holds another (older) version.
- **`drift`** — someone changed the file outside `tok`.
- **`missing`** — the file or the source template does not exist.
- **`unknown`** — a manual place not yet confirmed for the active version, or an expose
  whose state could not be determined.

The built-in expose plugins:

- **`git-helper`** (live) — args `host`, `username`. Writes a line into `git-hosts` and points
  `~/.gitconfig` at `generated/bin/git-credential-tok`. The helper is plain `sh`: it works even
  when Python or `tok` is broken.
- **`env-file`** (live at shell start) — arg `var`. Adds
  `export VAR="$(cat '<path>.tkn')"` to `env.zsh`. The file holds paths, never values.
  Reserved names (`PATH`, `HOME`, `TOK_*`, agent markers and the like) are rejected.
- **`file-ref`** (live) — args `path`, `note`. Records a script or program that reads the
  `.tkn` file itself. Nothing is written; status checks that `path` exists and mentions the
  token.
- **`run-ref`** (live) — args `path`, `pattern`, `note`. Records a file that asks tok for
  the token (`tok run`, `tok get` or `tok emit`). Nothing is written and the token stays sealed; status checks that `path`
  still contains `pattern`, or without one names the token as a whole word.
- **`ssh-config`** (live) — args `host` (required; several hosts as a space-separated list),
  `user`. For `ssh-key` entries: writes `Host` / `IdentityFile "<vault path>"` /
  `IdentitiesOnly yes` / `User` into `generated/ssh_config`, so ssh reads the key straight
  from the vault. Never touches `~/.ssh`; prints the `Include` line when it is missing
  (`tok setup --only ssh` adds it).
- **`template`** (copy) — args `source` (a file in `TOK_HOME/config/templates/` containing
  `{{ token }}`) and `target`. Renders the value into `target`. Before every write it copies
  the target to `vault/backups/<name>/`, then writes atomically and keeps the target's mode.
  Symlinks are followed: the file the link points to gets written, and the link stays.
- **`web-login`** (live) — args `url` (required), `username`, `user_field`,
  `password_field`, `submit`. A login page an agent signs in to with `tok login`; `url` is a
  pattern `scheme://host[:port][/path]` where `*` is one whole host label (not in the last
  two). One token can have many. See [Agents](#agents).
- **`manual-note`** (manual) — arg `where`. A place `tok` cannot reach, such as a GUI
  settings dialog. A rotation turns it `unknown`; `tok expose confirm` records that you
  updated it.

### Check: exit 0, 1 or 2

A **check** plugin asks the provider whether the token works. The exit code matters:

| exit | result       | meaning                                 | daily job reports     |
|------|--------------|-----------------------------------------|-----------------------|
| 0    | valid        | the provider accepted the token         | nothing               |
| 1    | invalid      | the provider clearly rejected it        | immediately           |
| 2    | unverifiable | no answer: network, VPN, DNS, bad setup | after 3 calendar days |

1 and 2 are different on purpose: a VPN that is down must never look like an expired token.
`tok check` runs every configured check and aggregates: exit 0 when all are valid, 1 when
any is invalid, otherwise 2 when any could not be verified. Built-in checks:

- **`http-status`** — args `url`, `method` (`GET`), `header` (`Authorization: Bearer
  {token}`), `ok_status` (`200`), `invalid_status` (`401,403`). It never follows redirects,
  so the token header cannot leak to another host.
- **`git-ls-remote`** — arg `url`. Runs `git ls-remote --heads` with the token as the HTTPS
  password, isolated from your git config. Use a private repository: a public one accepts
  any token.

A check can also return the expiry date (`"expires"`); otherwise `tok` uses the manifest's
`expires`.

### Rotation as a transaction

`tok set` (you type the new value), `tok rotate` (the configured rotate plugin) and
`tok restore` (a version from the archive) all run the same transaction:

1. **Lock** the token. A second rotation of the same token fails at once instead of waiting.
2. **Journal**: `var/journal/<name>.json` records each step (names and fingerprints only).
3. **Preflight of copies, before asking for the new value.** A copy in `drift` or
   `missing`, or an expose whose plugin cannot describe its kind (`unknown`), stops the
   rotation. `--force` overrides it (the backup is still taken). Because the check comes
   first, you never revoke a token at the provider and then find out the rotation cannot
   go on.
4. **Candidate**: the new value goes straight to `vault/staging/<name>.tkn`.
5. **Verify** the candidate with the check. With `revokes_old = false` (always the case
   for `set` and `restore`) the check is a gate: an invalid candidate is archived as
   `rejected` and nothing changes; if the check cannot tell (exit 2), `tok` asks, and
   `--yes` counts as "no" here; without any check, `tok` asks for confirmation (`--yes` =
   continue with a warning). With `revokes_old = true` the old token is already dead, so
   `tok` activates the candidate anyway and only warns when the check did not confirm it
   (or when there is no check).
6. **Activate**: the old value goes to the archive (`replaced`), the candidate becomes
   `<name>.tkn`.
7. **Copies**: every `template` expose is rewritten. If a write fails, see `revokes_old`
   below.
8. **Checklist**: manual places to update, and a reminder that already-running programs
   still hold the old value in their environment.
9. **Close**: drop the journal, release the lock, write the audit record.

`--dry-run` prints the steps and changes nothing.

**`revokes_old`** says whether getting a new token at the provider kills the old one. It
decides what a failed copy write does:

- **`revokes_old = false`** — roll back: the old value becomes active again, the copies
  already written get the old value re-applied, and the candidate is archived as
  `rejected`. You end up exactly where you started.
- **`revokes_old = true`** — finish at any cost: the old value no longer works, so `tok`
  retries the write three times, then stops with a loud list of what is left. The journal
  stays open and `tok status` and `tok list` show it until you run `--resume`.

`tok set` and `tok restore` always behave as `revokes_old = false` (pasting a value revokes
nothing at the provider), so their check is always a gate. The default of `revokes_old` for
a rotate plugin is `true`. The built-in `manual` plugin declares `false`, and the manifest
can override it.

**Interrupted rotations.** If `tok` dies in the middle (crash, Ctrl-C, power loss), every
command warns about it, and a new rotation of that token is refused until you decide:

- **`tok set NAME --resume`** — continue from the last recorded step.
- **`tok set NAME --abort`** — undo it: the previous value is active again, the candidate
  goes to the archive as `rejected`. Refused when the provider already revoked the old token.

`tok set NAME --resume` and `tok set NAME --abort` work for any pending rotation, whether it
was started by `set`, `rotate` or `restore`. The journal remembers the
`--force`, `--yes` and `--expires` of the original run, so `--resume` and `--abort` behave
the same way. No value is ever lost: at every moment it is in `vault/<name>.tkn`, in
`vault/staging/` or in the archive.

**Expiry after a rotation.** A new token has a new expiry date. Pass `--expires
YYYY-MM-DD`; at a terminal `tok` asks for it. Without a terminal, the old date is removed
from the manifest and `tok` warns "expiry unknown". Set the new date later with
`tok edit NAME expires=YYYY-MM-DD` (running `tok set` again would start another rotation).

### Audit

`audit.log` is JSON Lines, one record per action: `ts`, `actor`, `action`, `token`,
`fingerprint`, `result`, `details`, `prev`, `hash`. Each `hash` is the SHA-256 of the
record's canonical JSON, and `prev` is the hash of the record before it, so the records
form a chain. `tok audit verify` recomputes the chain and reports the first broken record;
`tok status` warns while the last verification failed. Records never contain a value: `tok
run` logs only the command name, without arguments. Records keep the name a token had at
the time: after `tok rename OLD NEW`, `tok audit OLD` shows the earlier ones.

The chain makes silent edits **visible**; it does not **prevent** them.

### Agents

An AI agent with a shell runs as you, so it can read anything you can. `tok` makes the safe
path the easy one:

- **`tok run NAME -- cmd`** puts the token into the environment of one process. When the
  output is not a terminal (an agent's shell never is), every occurrence of the value in the
  output is replaced with `***` (`[run] mask` in `settings.toml` can make that always or
  never). `tok run` is for one-off commands and scheduled jobs; a long-running app calls
  `tok get` itself (`tok explain apps`).
- **`env.zsh` exports nothing in an agent session.** When a marker variable is set
  (`CLAUDECODE` by default; see `[agents]` in `settings.toml`), it sets `TOK_ACTOR=claude`
  and returns before any export, so `echo $SVC_TOKEN` gives nothing.
- **The Claude Code hook** denies reading `TOK_HOME` with file tools and shell commands, and
  denies `tok get`, `tok emit` and `tok copy`, and `tok delete`, `tok purge` and
  `tok resurrect` (deleting or restoring tokens is your call; the agent gives you the command).
  tok itself refuses those three, with no override, when an `agents.env_markers` variable
  is set, so `bash -c "…"` and other ways around the hook do not help.
- **`tok login`** signs an agent in to a web page in Chrome without the agent seeing the
  password: the page gets it from a one-shot local service bound to that page's origin.
  Where an agent may sign in is your call: in an agent session tok refuses to add or remove
  a `web-login` expose and to change the `meta.username` of a token that has one.
- **A sealed token stays sealed.** In an agent session tok refuses to add a `file-ref` or
  `ssh-config` expose to a sealed token and `tok edit NAME storage=plain`: making a value
  readable on disk is your call.
- **The audit** records `actor`, so you can see what an agent did.

## Recipes

Each recipe gives the goal, the commands, sample output, and how to verify the result. They
use the token names `svc_git`, `svc_api` and `svc_demo` and hosts under `example.test`.

### Git over HTTPS with a token (`git-helper`)

**Goal:** `git pull`/`push` to `https://git.example.test/...` uses the token, with no token
in any remote URL or in `~/.gitconfig`.

```bash
tok add svc_git --description "Git hosting token" --expires 2027-05-01
tok expose add svc_git git-helper host=git.example.test username=x-token-auth
```

```text
added expose 1 to svc_git: git-helper:e55bd9e4ff32
  [1] ✓ git-helper   ok       git helper set for git.example.test
```

What changed in `~/.gitconfig`. The empty `helper` resets the system helpers (`osxkeychain`
would answer with a stale password); the value is shell-quoted, so paths with spaces work:

```text
[credential "https://git.example.test"]
	helper =
	helper = !'/Users/you/.tokward/generated/bin/git-credential-tok'
	username = x-token-auth
```

Use the username your host expects for token logins. **Verify:**

```bash
printf 'protocol=https\nhost=git.example.test\n\n' | git credential fill | grep -c '^password='
git ls-remote https://git.example.test/team/app.git >/dev/null && echo ok
```

If remote URLs still contain an old token (`https://user:TOKEN@host/...`), reset them:
`git remote set-url origin https://git.example.test/team/app.git`. Add
`check = { plugin = "git-ls-remote", url = "https://git.example.test/team/app.git" }` to the
token in `tokens.toml` to get daily checks.

### A variable in your shell (`env-file`)

**Goal:** new terminals have `SVC_API_TOKEN` set; the token stays in one file.

```bash
tok expose add svc_api env-file var=SVC_API_TOKEN
```

```text
added expose 1 to svc_api: env-file:4e485fdb08f5
  [1] ✓ env-file     ok       SVC_API_TOKEN exported by env.zsh
```

The generated `~/.tokward/generated/env.zsh` (no values in it):

```text
# Generated by tok. Contains no token values. Do not edit.
if [ -n "${CLAUDECODE:-}" ]; then export TOK_ACTOR='claude'; return 0 2>/dev/null || exit 0; fi
export SVC_API_TOKEN="$(cat '/Users/you/.tokward/vault/svc_api.tkn' 2>/dev/null)"
```

If `tok setup` did not add the `source` line to `~/.zshrc`, `tok` prints the line to add.
**Verify** in a **new** terminal (prints the length, not the value):

```bash
zsh -ic 'echo ${#SVC_API_TOKEN}'
```

Remove any old `export SVC_API_TOKEN=...` line with the value from `~/.zshrc`. Programs
started before (IDE, GUI apps) keep the old environment until you restart them.

### Maven `settings.xml` through `${env.X}`

**Goal:** Maven authenticates to a repository server without a token in `settings.xml`.

Maven reads environment variables itself, so this is an `env-file` expose plus one line in
`~/.m2/settings.xml`:

```bash
tok add svc_maven --description "Artifact repository token"
tok expose add svc_maven env-file var=SVC_MAVEN_TOKEN
```

```xml
<server>
  <id>example-releases</id>
  <username>ci-user</username>
  <password>${env.SVC_MAVEN_TOKEN}</password>
</server>
```

**Verify** in a new terminal: `zsh -ic 'echo ${#SVC_MAVEN_TOKEN}'` prints a non-zero length
and `mvn -q dependency:resolve` succeeds. Rotation needs nothing more: the next shell reads
the new value.

### A config file that cannot read env variables (`template`)

**Goal:** a tool that only reads `~/.config/example-app/config.ini` gets the token there, and
the file is rewritten on every rotation.

The template is the **whole** target file. Copy the current file into
`~/.tokward/config/templates/` and replace the token in it with `{{ token }}`:

```bash
cat > ~/.tokward/config/templates/app-config.ini <<'EOF'
[auth]
user = me
token = {{ token }}
EOF
tok expose add svc_api template source=app-config.ini target=~/.config/example-app/config.ini
```

```text
added expose 2 to svc_api: template:3e323143f810
  [2] ✓ template     ok       wrote ~/.config/example-app/config.ini (backup: ~/.tokward/vault/backups/svc_api/20261102T181026Z_f47a147495f52bce_config.ini)
```

`tok expose add` writes the target right away; the previous file goes to `vault/backups/`
and the output prints its path. If the target already holds exactly the rendered content,
nothing is written (`already up to date`).

**Verify:** `tok status svc_api` shows `✓ template ok … up to date`. When you edit the target
by hand, it turns `drift`, and both `tok expose apply` and the next rotation stop until you
re-apply with `--force`. An expose you add by editing `tokens.toml` by hand is not applied
until you run `tok expose apply`; if its target already exists, `tok` never wrote it, so
the first `apply` or rotation over it needs `--force`. Every write leaves a backup in
`vault/backups/`, and those backups contain the old token values (see
[Security model](#security-model)).

### A script that reads the `.tkn` file (`file-ref`)

**Goal:** a script that reads the token file directly appears on the map, so you know it
exists when you rename or retire the token.

```sh
#!/bin/sh
# ~/bin/nightly-report.sh
curl -sS -H @- https://api.example.test/v1/report <<EOF
Authorization: Bearer $(cat ~/.tokward/vault/svc_api.tkn)
EOF
```

```bash
tok expose add svc_api file-ref path=~/bin/nightly-report.sh note="nightly report"
```

```text
added expose 3 to svc_api: file-ref:c8b01e3fd744
  [3] ✓ file-ref     ok       ~/bin/nightly-report.sh (nightly report)
```

**Verify:** `tok status svc_api`. The expose turns `missing` when the script disappears or no
longer mentions the token.

### A script that uses the token through `tok run` (`run-ref`)

**Goal:** a script that gets the value from `tok run` appears on the map too, while the token
stays sealed. Point `path` at the file that names the token; `pattern` is the shortest piece
of it that proves the use (without it, tok looks for the token's name as a whole word).

```bash
tok expose add svc_api run-ref path=~/bin/api.sh pattern='svc_api=API_TOKEN' note="api helper"
```

**Verify:** `tok status svc_api`. The expose turns `missing` when the file disappears or no
longer contains the pattern; a rename and a delete tell you what to change.

### SSH keys (`ssh-config`)

**Goal:** ssh and git over SSH use a key that lives in the vault; no copy of it stays in
`~/.ssh`.

```bash
tok add github_key --kind ssh-key --from-file ~/.ssh/id_ed25519 --description "GitHub key"
tok expose add github_key ssh-config host=github.com user=git
tok setup --only ssh
ssh -T git@github.com
```

The expose writes `generated/ssh_config` (`Host github.com`, `IdentityFile` pointing at the
vault file, `IdentitiesOnly yes`, `User git`); `tok setup --only ssh` adds the `Include` line to
`~/.ssh/config` once, after a backup. Without `host=` at a terminal, `tok` asks for it.

**Verify:** `ssh -T git@github.com` greets you by name. Only then delete the original
`~/.ssh/id_ed25519` yourself: `tok` never deletes the source file. If your `~/.ssh/config`
has its own `Host` block for the same host, ssh takes the first match; `tok setup` warns.

### Claude Code MCP server (`headersHelper` + `tok emit`)

An HTTP MCP server often wants the token in a header. Instead of writing the header into
`~/.claude.json` (where a rotation would leave it stale), let Claude Code ask tok for it on
every connection:

```json
"ci": {
  "type": "http",
  "url": "https://ci.example.test/mcp-server/mcp",
  "headersHelper": "tok emit svc_api --format basic --username bot --header Authorization"
}
```

`tok emit` is `tok get` under a name that says what it is for; it prints
`{"Authorization": "Basic …"}`. An app started from the Dock may not have `~/.local/bin`
on its `PATH`; then write the full path (`command -v tok` prints it). Record the place, so
`tok status` and rotations know it (`run-ref` keeps the token sealed):

```bash
tok expose add svc_api run-ref path=~/.claude.json "note=headersHelper of the ci MCP server"
```

The same works for any program that runs a command for its credential. Formats:
`tok explain formats`.

### A place in a GUI (`manual-note` + `confirm`)

**Goal:** remember the IDE dialog where the token is pasted, and get reminded after each
rotation.

```bash
tok expose add svc_git manual-note where="IDE > Settings > Version Control > git.example.test"
tok expose confirm svc_git      # after you have pasted the current value there
```

```text
  [2] ? manual-note  unknown  IDE > Settings > Version Control > git.example.test: not confirmed for this version
  [2] ✓ manual-note  ok       IDE > Settings > Version Control > git.example.test: confirmed
```

**Verify:** `tok status` lists every unconfirmed place under "what to do". `tok expose
confirm NAME N` confirms only expose number `N`.

### Rotation, step by step

**Goal:** replace an expiring token without breaking anything. The token has a check, a
manual rotate plugin, and git-helper, env-file, template, file-ref and manual-note exposes:

```toml
[tokens.svc_demo]
check  = { plugin = "http-status", url = "https://api.example.test/v1/me" }
rotate = { plugin = "manual", revokes_old = false, hint = "https://example.test/settings/tokens" }
```

1. See what will happen:

```bash
tok rotate svc_demo --dry-run
```

```text
dry run: rotate svc_demo would
  - check copies for drift
  - verify the candidate with check 'http-status'
  - archive the current value as 'replaced' and activate the candidate
  - apply the new value to template:3e323143f810
  - confirm manual places: IDE > Settings > Version Control > git.example.test
copy template:3e323143f810: would apply (status: ok)
update by hand: IDE > Settings > Version Control > git.example.test
restart programs that read the token from the environment
warning: dry run: nothing was changed
```

2. Rotate. `tok` checks the copies first, shows the hint, then asks for the new value at a
   hidden prompt (or use `--from-clipboard`):

```bash
tok rotate svc_demo --expires 2027-11-01
```

   If someone edited the template target, the rotation stops before asking for anything:

```text
error: copies need attention before rotating (use --force to overwrite): template:3e323143f810: drift (~/.config/example-app/config.ini was changed outside tok)
```

   If the new value is wrong, the check rejects it and nothing changes:

```text
error: the check rejected the new value; it was archived as 'rejected': HTTP 401
```

   A successful run, with its checklist:

```text
Create the new token by hand: https://example.test/settings/tokens
rotated svc_demo (bc34b2f91184 -> c08a300138f7)
check: ok (HTTP 200)
copy template:3e323143f810: ok
update by hand: IDE > Settings > Version Control > git.example.test
restart programs that read the token from the environment
```

3. Do the checklist, then confirm and verify:

```bash
tok expose confirm svc_demo
tok status svc_demo
```

**If it was interrupted**, every command shows the way out:

```text
warning: unfinished rotation of svc_demo; run 'tok set svc_demo --resume' or '--abort'
svc_demo  rotation pending  check: ?  expires: 2027-05-01 (180d)
  rotation pending: step activated (set)
  [3] ✗ template     stale    ~/.config/example-app/config.ini holds another version
  [5] ? manual-note  unknown  IDE > Settings > Version Control > git.example.test: not confirmed for this version
what to do: tok set svc_demo --resume (or --abort)
            tok expose apply svc_demo
            tok expose confirm svc_demo 5
```

```bash
tok set svc_demo --resume     # finish it
tok set svc_demo --abort      # or undo it
```

### Restore an old version (`history` + `restore`)

**Goal:** after the rotation above (`bc34b2f91184 -> c08a300138f7`), the new token turned out
to be the wrong one; go back to the previous value.

```bash
tok history svc_demo
tok restore svc_demo --expires 2027-05-01
```

```text
TS                    REASON    FINGERPRINT   CHECK
2026-11-02T18:10:28Z  active    c08a300138f7  ?
2026-11-02T18:10:28Z  replaced  bc34b2f91184  -
2026-11-02T18:10:27Z  rejected  1cf5d02e476d  -

restored svc_demo (c08a300138f7 -> bc34b2f91184)
check: ok (HTTP 200)
copy template:3e323143f810: ok
update by hand: IDE > Settings > Version Control > git.example.test
restart programs that read the token from the environment
```

Without `VERSION`, `tok` takes the newest `replaced` version, here `bc34b2f91184`. To pick
another one, pass an archive id (`20261102T181028Z`) or a fingerprint prefix (6+ hex
characters), e.g. `tok restore svc_demo bc34b2`. A restore is a full rotation: the candidate
is verified and every copy is rewritten. The value it replaces is archived as
`restored-from`; afterwards `tok history` shows:

```text
TS                    REASON         FINGERPRINT   CHECK
2026-11-02T18:10:29Z  active         bc34b2f91184  ?
2026-11-02T18:10:29Z  restored-from  c08a300138f7  -
2026-11-02T18:10:28Z  replaced       bc34b2f91184  -
2026-11-02T18:10:27Z  rejected       1cf5d02e476d  -
```

### Daily expiry watch and your own notifications

**Goal:** hear about an expiring or broken token before it bites.

`tok setup` installs the job. Without the wizard:

```bash
tok jobs install
tok jobs run-due              # what the job runs; safe to run by hand
```

```text
1 notice(s)
  warning: svc_short: token expires soon
```

The launchd job (`~/Library/LaunchAgents/com.tokward.run-due.plist`) runs `tok jobs run-due`
every day at 09:00 (`[jobs]` in `settings.toml`) and at login, so a sleeping laptop catches
up. Each run:

- runs each token's check at most once a day;
- warns when a `warn_days` threshold (default 14, 7, 3, 1 days) is reached, once per
  threshold per token version. Thresholds crossed together give one notice;
- reports an invalid token (exit 1) immediately, and "cannot verify" (exit 2) only after 3
  calendar days in a row (`unverifiable_after_days`).

Notices go to every `[[notify]]` plugin in `~/.tokward/config/settings.toml`; the default is a
macOS notification (`macos`). The `command` plugin runs any command with the notice as JSON on
stdin:

```toml
[[notify]]
plugin = "macos"

[[notify]]
plugin  = "command"
command = "sh -c '{ cat; echo; } >> ~/.tokward/var/notices.jsonl'"
```

```json
{"token": "svc_short", "level": "warning", "title": "svc_short: token expires soon", "message": "Token 'svc_short' expires in 3 days (2026-11-05)."}
```

`command` is split like a shell line but runs without a shell (wrap pipes in `sh -c`), and
must exit 0. It is a good place for a voice, chat or email hook of your own. **Verify:**
`tok list --expiring 30d`, and the job log in `~/.tokward/var/jobs.log`.

### Claude Code: the hook, `tok run`, and why not `tok get`

**Goal:** Claude Code can use tokens in commands without ever seeing them.

```bash
tok setup --only claude       # merges the hook into ~/.claude/settings.json (backup first)
tok integrations claude       # or print the snippet and merge it yourself
```

```json
{
  "hooks": {
    "PreToolUse": [
      {
        "matcher": "Read|Edit|Write|NotebookEdit|Grep|Glob|Bash",
        "hooks": [
          {
            "type": "command",
            "command": "python3 /Users/you/.local/share/uv/tools/tokward/.../tokward/data/tok_guard.py"
          }
        ]
      }
    ]
  }
}
```

The path above is shortened; `tok integrations claude` prints the real one for your install.

Restart Claude Code afterwards. Then tell the agent to use tokens like this:

```bash
tok run svc_api -- ./scripts/report.sh
tok run svc_api=API_TOKEN svc_git=GIT_TOKEN -- make deploy
```

The variable defaults to the token's first `env-file` var, else `TOK_<NAME>` (`TOK_SVC_API`).
The hook answers `tok get svc_api` with *"use 'tok run NAME -- cmd' so the value stays out of
the transcript"*. Printing the value would put it into the transcript, which is stored, and
may be sent to the model provider and reused by the agent later. `tok run` gives the program
the value and gives the agent only `***`.

**Verify:** ask the agent to run `echo ${#SVC_API_TOKEN}` (expect `0`) and `tok get svc_api`
(expect a denial). Details:
[integrations/claude-code/README.md](integrations/claude-code/README.md).

## Command reference

| command                        | changes values | purpose                                      |
|--------------------------------|----------------|----------------------------------------------|
| `tok add NAME`                 | yes            | register a new token                         |
| `tok set NAME`                 | yes            | new value typed by hand (a rotation)         |
| `tok rotate NAME`              | yes            | rotation through the rotate plugin           |
| `tok restore NAME [VERSION]`   | yes            | make an archived version active (rotation)   |
| `tok history NAME`             | no             | versions: time, reason, fingerprint, check   |
| `tok list`                     | no             | one line per token                           |
| `tok show NAME`                | no             | everything about a token, value masked       |
| `tok edit NAME FIELD=VALUE`    | no             | change description, provider, expires        |
| `tok rename OLD NEW`           | no             | new name; files and live maps follow         |
| `tok delete NAME`              | yes            | move a token to the trash (or `--force`)     |
| `tok resurrect NAME`           | yes            | bring a deleted token back from the trash    |
| `tok purge [NAME]`             | yes            | empty the trash for good                     |
| `tok vault sync`               | no             | bring value files to their storage           |
| `tok vault init`               | no             | turn encryption on, show the recovery key    |
| `tok vault recovery`           | no             | show the recovery key again                  |
| `tok vault recover`            | no             | put the vault key back from the recovery key |
| `tok vault decrypt PATH`       | no             | print a sealed file, e.g. a template backup  |
| `tok get NAME`                 | no             | print the value                              |
| `tok emit NAME`                | no             | `tok get` for configs that run a command     |
| `tok copy NAME`                | no             | value to the clipboard, cleared after 30 s   |
| `tok run NAME[=VAR]... -- CMD` | no             | run CMD with tokens in its environment       |
| `tok login --url URL [NAME]`   | no             | sign an agent in to a web page (Chrome)      |
| `tok check [NAME]`             | no             | run checks now, store the results            |
| `tok status [NAME]`            | no             | tokens, every expose, what to do             |
| `tok doctor`                   | no             | check every connection live, change nothing  |
| `tok scan [PATH...]`           | no             | find tokens written into config files        |
| `tok expose add/apply/remove`  | no             | manage exposes                               |
| `tok expose confirm`           | no             | confirm manual places                        |
| `tok backup [--to DIR]`        | no             | encrypted backup into a folder, also daily   |
| `tok export FILE`              | no             | the whole tok home in one encrypted file     |
| `tok import FILE`              | no             | restore it, e.g. on a new Mac                |
| `tok jobs install/uninstall`   | no             | the daily launchd job                        |
| `tok jobs run-due`             | no             | run due checks, send notices                 |
| `tok audit [NAME]`             | no             | show the audit log                           |
| `tok audit verify`             | no             | verify the hash chain                        |
| `tok integrations claude`      | no             | print the Claude Code hook snippet           |
| `tok setup`                    | no             | first-run wizard                             |
| `tok --version`                | no             | print the installed version                  |
| `tok help [COMMAND]`           | no             | same as --help, also for one command         |
| `tok explain [TOPIC]`          | no             | concepts, manifest fields, plugins           |
| `tok completion zsh`           | no             | print the zsh Tab completion script          |

Only `tok get` (alias `tok emit`) and `tok copy` ever output a value. `list`, `show`, `status`, `history`,
`audit` and all error messages never contain it. Commands that return data take `--json`.

**`tok add`** — value from a hidden prompt, `--stdin`, `--from-clipboard` or
`--from-file PATH`; `--kind token|password|ssh-key`; `--adopt` registers an existing
`NAME.tkn`.

```bash
tok add svc_api --description "Example API" --provider example.test --expires 2027-05-01
pbpaste | tok add svc_api --stdin
tok add svc_old --adopt
tok add github_key --kind ssh-key --from-file ~/.ssh/id_ed25519
```

**`tok set`** / **`tok rotate`** — both take `--from-clipboard`, `--stdin`, `--from-file`, `--expires`,
`--yes`, `--force`, `--dry-run`, `--resume`, `--abort`. `rotate` needs a `rotate` section;
without one, use `set`.

```bash
tok set svc_api --from-clipboard --expires 2027-11-01
tok rotate svc_git --dry-run
tok rotate svc_git --resume
```

**`tok restore`** — the same options except the value sources.

```bash
tok restore svc_api                   # newest 'replaced' version
tok restore svc_api 20261102T181028Z
```

**`tok edit`** — change the plain fields `description`, `provider`, `provider_name`,
`expires`, `retired` and any `meta.KEY` without a rotation; comments in `tokens.toml` are
kept. `meta` holds whatever notes you want (account, login URL, where the token came from)
and is printed by `tok show`, so never put a secret there. The value stays with `tok set`,
exposes with `tok expose`, `check` and `rotate` with the manifest itself. A retired token
keeps its exposes but gets no checks, notices or hints.

```bash
tok edit svc_api expires=2027-11-02 "description=CI API token"
tok edit svc_api provider_name=CI_TOKEN_2027 meta.account=ci-bot
tok edit svc_api retired=true
tok edit svc_api --unset expires
```

**`tok rename OLD NEW`** — the name is the token's identity, so everything derived from it
moves along: `NAME.tkn` (one atomic rename, never a copy), the archive, staging, backups
and state, the `[tokens.OLD]` table (comments and order kept), and the generated
`git-hosts`, `env.zsh` and `ssh_config`. It refuses, changing nothing, when NEW exists or
a rotation of OLD is pending. A `file-ref` consumer reads `OLD.tkn` itself: tok prints a
warning with the path to put there. A `run-ref` consumer asks tok for OLD: tok
warns which file to change, and rewrites OLD to NEW in its `pattern`. Audit records made before the rename stay under OLD.
Interrupted, it finishes when you run the same command again. `--dry-run` shows the steps;
`tok edit OLD name=NEW` renames first, then sets the other fields on NEW.

```bash
tok rename github_ssh personal_github_ssh --dry-run
tok rename github_ssh personal_github_ssh
tok edit svc_api name=svc_ci_api "description=CI API token"
```

**`tok delete NAME`** — for a token added by mistake or no longer used. It lists what goes
(the value file, archived versions, state, exposes with their targets) and asks; `--yes`
does not ask, `--dry-run` shows the steps. Everything derived from the name (`NAME.tkn`,
archive, staging, backups, state) is moved, never copied, into
`vault/trash/NAME-<UTC time>/`, together with the `[tokens.NAME]` table (comments kept) in
`entry.toml`; the table leaves `tokens.toml`, and `git-hosts`, `env.zsh` and `ssh_config`
are regenerated without it. Copies in foreign files (`template`), `file-ref` consumers and
manual places are never edited: tok prints a warning per file that the value (or the
reference) is still there. It refuses, changing nothing, while a rotation or rename of NAME
is unfinished. `--force` skips the question and the trash: the files are unlinked for good
(not overwritten). Interrupted, it finishes when you run the same command again. Without a
terminal it needs `--yes` or `--force`. In an agent session (an `agents.env_markers`
variable is set) `tok delete`, `tok resurrect` and `tok purge` refuse to run.

**`tok resurrect NAME`** brings the newest trash entry back (files, table, live maps) and
shows the expose status; copies in foreign files may be stale (`tok expose apply NAME`). It
refuses while NAME exists again (rename that one first). **`tok list --deleted`** lists the
trash (name, deleted at, kind, archived versions, never a value). **`tok purge`** removes
trash entries for good: all, one NAME's, or `--older-than 30d`; it asks unless `--yes`.

```bash
tok delete svc_old --dry-run
tok delete svc_old
tok list --deleted
tok resurrect svc_old
tok purge --older-than 30d --yes
```

**`tok vault sync`** brings every file that holds a value (the active file, staging, the
archive, template backups, the trash, the password fingerprint key) to its storage: sealed
(encrypted with the vault key) or plain. tok runs it for a token by itself when you change
its `storage` or its exposes; run it by hand after changing `clearance.enforce`. Each file
is converted, opened again and compared before it replaces the old one, so an interrupted
run is finished by running it again. `--dry-run` lists what would change.

```bash
tok vault sync --dry-run
tok vault sync
```

**`tok vault init`** turns encryption on by hand (`tok setup` does it for you): it creates
the vault key and sets up **recovery**: either a **passphrase** you choose (at least 12
characters; tok keeps the vault key sealed with it in `vault/.recovery`, age scrypt), or the
**recovery key** shown once for you to store off this Mac. Then it seals everything.
**`tok vault recovery`** shows the recovery key again; **`--passphrase`** sets or replaces
the passphrase. **`tok vault recover`** puts the vault key back into the Keychain (new Mac,
lost Keychain item) from the recovery key or the passphrase: it reads it from a hidden
prompt, or from stdin without a terminal, refuses one that does not fit this vault, and
writes `vault/.recipient` back if that was lost too. Someone with a copy of your tok home
can try passphrases offline (slowed down by scrypt), so pick a long one, a sentence. **`tok vault decrypt
PATH`** prints a sealed file under the tok home, such as a template backup you want to put
back by hand. These four refuse in an agent session; `init` and `recovery` need a terminal.

```bash
tok vault recovery
tok vault recovery --passphrase
tok vault recover < recovery-key.txt
tok vault decrypt ~/.tokward/vault/backups/svc_api/20261113T090000Z_1a2b3c4d5e6f7a8b_settings.xml
```

**`tok backup`** writes the whole tok home (values with their archive, settings, state, audit)
into one encrypted file in your backup folder. **`--to DIR`** chooses the folder and remembers
it; the daily job then makes one backup a day and keeps the last 14 days (`[backup]` in
`settings.toml`). **`tok export FILE`** writes the same file wherever you say.
**`tok import FILE`** restores it: it checks the whole file first, refuses a changed one and
never writes over a tok home that has tokens. A backup opens with
your recovery passphrase (`tok vault recovery --passphrase`), and without one tok makes none.
Whoever gets the file can try passphrases offline, so use a long one. `import` and `--to`
refuse in an agent session. More: `tok explain backup`.

```bash
tok backup --to ~/Backups/tok         # now, and daily from now on
tok export ~/Desktop/tok.tokbackup    # one file for a new Mac
tok import ~/Desktop/tok.tokbackup    # there, before 'tok setup'
```

**`tok history`**, **`tok show`**, **`tok list`**:

```bash
tok history svc_api --json
tok show svc_api                      # value: examp…7890, length: 30
tok list --failing                    # also: --expiring 30d, --json
```

**`tok get`** / **`tok copy`** — for you and for the code of your apps, not for agents. A
long-running app (a server, a daemon, a launchd agent) does not run under `tok run`: it
calls `tok get NAME` itself when it needs the token, so a failed read at start, a rotation
or a new token needs no restart. It keeps the value in memory only, calls tok with a time
limit and reads again after a 401 (`tok explain apps`, with a getter to copy). `get` adds a newline only on a
terminal, so `$(tok get NAME)` is exact. `copy` clears the clipboard after 30 s if it still
holds the same value. `get` takes `--format` (`raw`, `bearer`, `basic` with
`--username`, a `[formats]` name from `settings.toml`, or a template like `'token {token}'`)
and `--header NAME` for `{"NAME": "…"}`; `tok emit` is the same command, for configs that run
it (see the MCP recipe and `tok explain formats`).

```bash
tok copy svc_api
curl -sS -H @- https://api.example.test/v1/me <<< "Authorization: Bearer $(tok get svc_api)"
```

**`tok run`** — `--no-mask` turns masking off. On a terminal, output passes through
unmasked and `tok` prints a one-line warning. Your shell expands `$VAR` in the command
before `tok` sets it, so `tok run svc_api=T -- echo $T` prints an empty line; when the
command itself needs `$VAR`, let a shell inside expand it (`sh -c '…'`, single quotes).

```bash
tok run svc_api -- ./scripts/report.sh
tok run svc_api=API_TOKEN -- python3 client.py
tok run svc_api=T -- sh -c 'curl -H "Authorization: Bearer $T" https://api.example.test/v1/me'
```

**`tok login --url URL [NAME]`** — for the login page URL, picks the one `web-login`
expose that matches, arms a one-shot service on 127.0.0.1 (`--ttl`, default 60 s) and prints
one line of JavaScript. Run it on the page in Chrome (Claude in Chrome `javascript_tool`): it
fills the username and password and submits, and returns only a status word. The password
never reaches the output. Chrome asks once per site for access to the local network; until
then the snippet offers a button to click. Not available in the Claude desktop app's built-in
browser. `tok explain login` lists the status words.

```bash
tok edit work_ui meta.username=claude-test
tok expose add work_ui web-login url='https://login.*.example.test/login'
tok login --url https://login.demo.example.test/login
```

**`tok check`** — exit 0 / 1 / 2 as described in [Check](#check-exit-0-1-or-2).

```bash
tok check
tok check svc_git --json
```

```text
NAME      RESULT        MESSAGE
svc_demo  valid         HTTP 200
svc_ci    unverifiable  request failed (network, VPN or DNS)
```

**`tok status`** — also lists pending rotations, a failed audit verification, an `env.zsh` no
zsh startup file loads, and "what to do". Exits 0; use `tok check` for an exit code.

```bash
tok status
tok status svc_api --json
```

**`tok doctor`** — checks everything for real and changes nothing: setup, every token with its
provider, every expose, the audit log, the age of the backup, and whether a file of tok outside
`vault/` holds a token value. Exit 0 all fine, 1 problems, 2 something could not be verified.
It lists only problems; `--all` lists every token and expose. More: `tok explain doctor`.

```bash
tok doctor
tok doctor --all
```

**`tok scan`** — finds tokens written straight into config files: values `tok` manages
(archived ones too) and text that looks like a secret. It prints where and of what kind, never
the value. Without a path it looks through the shell, git and tool configs in your home
directory; a directory is searched whole, remote URLs in `.git/config` included. The guess can
be wrong in both directions. Exit 0 nothing found, 1 something found, 2 nothing found but not
everything could be read. More: `tok explain scan`.

```bash
tok scan
tok scan ~/work --json
```

**`tok expose add NAME PLUGIN KEY=VALUE...`** writes the expose into `tokens.toml` and
applies it. **`tok expose apply [NAME]`** re-applies (copies, maps, manual states);
`--force` overwrites drift. **`tok expose remove NAME N`** undoes expose `N` (numbers as in
`tok status`) without deleting anything foreign. **`tok expose confirm NAME [N]`** confirms
manual places.

```bash
tok expose add svc_api env-file var=SVC_API_TOKEN
tok expose apply --force
tok expose remove svc_api 2
tok expose confirm svc_git 3
```

**`tok jobs install`**, **`tok jobs uninstall`**, **`tok jobs run-due`**:

```bash
tok jobs install
tok jobs run-due
tok jobs uninstall
```

**`tok audit`** / **`tok audit verify`**:

```bash
tok audit svc_api
tok audit --json
tok audit verify              # audit log ok: 62 records
```

**`tok integrations claude`** prints the hook snippet and writes nothing. **`tok setup`** is
described in [Setup](#setup).

## Manifest reference

A complete example: [`docs/examples/tokens.toml`](docs/examples/tokens.toml).

**`[tokens.<name>]`** — one table per token; `<name>` matches `[a-z0-9_-]+` and is the
`.tkn` file name.

| key             | type            | default         | meaning                                                 |
|-----------------|-----------------|-----------------|---------------------------------------------------------|
| `kind`          | string          | `"token"`       | `token`, `password` or `ssh-key`; fixed at `tok add`    |
| `description`   | string          | `""`            | free text                                               |
| `provider`      | string          | `""`            | who issued the token                                    |
| `provider_name` | string          | `""`            | the token's name at the provider                        |
| `retired`       | bool            | `false`         | kept for the record: no checks, expiry notices or hints |
| `meta`          | inline table    | `{}`            | free notes, plain values only; never secrets            |
| `clearance`     | string          | `"D"`           | access class; only `"D"` so far                         |
| `storage`       | string          | absent          | `"plain"`: keep a plain file even in a sealed class     |
| `check`         | inline table    | none            | check plugin, see below                                 |
| `rotate`        | inline table    | none            | rotate plugin, see below                                |
| `expires`       | date            | none            | expiry when the check cannot tell                       |
| `warn_days`     | array of ints   | `[14, 7, 3, 1]` | days before expiry to warn                              |
| `expose`        | array of tables | `[]`            | `[[tokens.<name>.expose]]`, see below                   |

**Plugin tables** (`check`, `rotate`, each `expose`, each `[[notify]]`):

| key           | type   | default | meaning                                          |
|---------------|--------|---------|--------------------------------------------------|
| `plugin`      | string | —       | plugin name (required)                           |
| `timeout`     | int    | `30`    | seconds before the plugin is killed              |
| any other key | any    | —       | passed to the plugin as `TOK_ARG_<KEY>`          |
| `revokes_old` | bool   | plugin  | `rotate` only; plugin's own value, else `true`   |
| `hint`        | string | none    | `rotate` only; shown when asking for a new value |

Plugin arguments:

| plugin          | type   | arguments                                                              |
|-----------------|--------|------------------------------------------------------------------------|
| `http-status`   | check  | `url`, `method`, `header`, `ok_status`, `invalid_status`               |
| `git-ls-remote` | check  | `url`                                                                  |
| `manual`        | rotate | (`hint`, `revokes_old`; declares `revokes_old = false`)                |
| `git-helper`    | expose | `host`, `username`                                                     |
| `env-file`      | expose | `var`                                                                  |
| `template`      | expose | `source` (in `TOK_HOME/config/templates/`), `target` (`~` allowed)     |
| `file-ref`      | expose | `path` (`~` allowed), `note`                                           |
| `run-ref`       | expose | `path` (`~` allowed), `pattern`, `note`                                |
| `ssh-config`    | expose | `host` (required; patterns separated by spaces), `user`                |
| `web-login`     | expose | `url` (required), `username`, `user_field`, `password_field`, `submit` |
| `manual-note`   | expose | `where`                                                                |
| `macos`         | notify | none                                                                   |
| `command`       | notify | `command`                                                              |

### settings.toml

`~/.tokward/config/settings.toml` holds global settings (example:
[`docs/examples/settings.toml`](docs/examples/settings.toml)). Every key is optional; a
missing file means the defaults below. An invalid value stops `tok` with an error that names
the line (`settings.toml:3: mask must be one of ...`); an unknown key (from a newer tok, say)
is only a warning.

```toml
[defaults]
warn_days = [14, 7, 3, 1]       # for tokens without their own warn_days
plugin_timeout = 30             # seconds, for plugin tables without their own timeout
clipboard_clear_seconds = 30    # tok copy clears the clipboard after this

[jobs]
hour = 9                        # the daily job's time; 'tok setup' reinstalls it on a change
minute = 0
unverifiable_after_days = 3     # calendar days of "cannot verify" before a notice

[run]
mask = "tty-auto"               # tok run: "on" always masks, "off" never, "tty-auto" off a terminal

[backup]
# dir = "~/Backups/tok"         # daily encrypted backup; set it with 'tok backup --to DIR'
keep = 14                       # days of backups to keep, one a day

[agents]
env_markers = { CLAUDECODE = "claude" }  # VAR = "actor": env.zsh exports nothing when VAR is set

[clearance]
enforce = { D = "sealed" }      # class strength: "sealed" (encrypted, key in the Keychain) or "plain"

[[notify]]                      # notify plugins; default: one macos entry
plugin = "macos"

[formats]                       # your own --format names for tok get / tok emit
gitlab = "PRIVATE-TOKEN {token}"
```

`[agents]` and `[[notify]]` used to be in `tokens.toml`. They still work there, with a
warning in `tok status` and `tok setup`; when `settings.toml` sets them too, `settings.toml` wins.

## Writing plugins

A plugin is an **executable file in any language**. Your plugins go to
`TOK_HOME/config/plugins/<type>/<name>` (for example `~/.tokward/config/plugins/check/my-api`), must
be executable, and take precedence over a built-in plugin with the same name. That is also how
company-specific checks stay out of this repository.

**The contract:**

- **Call:** `<plugin> <operation>`, e.g. `my-api check`.
- **Arguments:** every manifest key except `plugin` and `timeout` arrives as
  `TOK_ARG_<KEY>` (upper case, `-` becomes `_`; non-strings as JSON). Also set:
  `TOK_NAME`, `TOK_HOME`, `TOK_FINGERPRINT`, `TOK_ACTOR`, and `TOK_RECORDED`.
- **Expose flags:** `TOK_FORCE=1` is set on `apply` when the user passed `--force`; without
  it, a plugin must refuse to overwrite a place in `drift`. `TOK_REMOVING=1` is set on
  `remove`.
- **The value arrives on stdin only**, never in argv or the environment (both are visible to
  other processes). Do not pass it on in argv either: use stdin or a header file.
- **Answer:** one JSON object on stdout, and an exit code: `0` ok, `1` negative result
  (invalid token, stale place), `2` cannot tell (network, VPN, bug). Any other exit code, or
  output that is not a JSON object, counts as `2`.
- **State:** plugins are stateless. An expose plugin that needs to remember something
  returns `"recorded": {...}`; `tok` stores it and passes it back next time in
  `TOK_RECORDED` (JSON).
- **Timeout:** 30 s by default (`timeout` in the manifest, `plugin_timeout` in
  `settings.toml`), then the plugin and its children
  are killed. Stderr is captured, with the value masked.
- **Never print the value**, not even in an error message.

| type     | operations                | answer (minimum)                                 |
|----------|---------------------------|--------------------------------------------------|
| `check`  | `check`                   | `{"valid": bool, "message": str, "expires"?: …}` |
| `expose` | `apply` `status` `remove` | `{"state": "ok", "message": str}` (see states)   |
| `rotate` | `describe` `obtain`       | `{"revokes_old": bool}` / `{"value": str}`       |
| `notify` | `send`                    | `{}`; the notice JSON comes on stdin             |

An expose plugin also answers `describe` with `{"kind": "live"}`, `"copy"` or `"manual"`.
Any plugin may add `"args": {"KEY": "what it means"}` to its `describe` reply; Tab
completion then offers those keys for `tok expose add`.
An expose whose `describe` fails is `unknown`, and a rotation stops on it unless `--force`.
In v1 the only rotate plugin is the built-in `manual`; `tok` handles it inside the terminal,
and the contract is ready for automatic plugins.

**A complete check plugin** in POSIX `sh`:
[`docs/examples/plugins/check/my-api`](docs/examples/plugins/check/my-api). Its core:

```sh
token=$(cat)
code=$(printf 'Authorization: Bearer %s\n' "$token" |
    curl --silent --output /dev/null --write-out '%{http_code}' \
        --max-time 20 --header @- "$url" 2>/dev/null) || code=000

case $code in
    200) reply 0 "{\"valid\": true, \"message\": \"HTTP $code\"}" ;;
    401 | 403) reply 1 "{\"valid\": false, \"message\": \"HTTP $code\"}" ;;
    000) reply 2 '{"message": "request failed (network, VPN or DNS)"}' ;;
    *) reply 2 "{\"message\": \"unexpected HTTP $code\"}" ;;
esac
```

Install and use it:

```bash
mkdir -p ~/.tokward/config/plugins/check
cp docs/examples/plugins/check/my-api ~/.tokward/config/plugins/check/
chmod +x ~/.tokward/config/plugins/check/my-api
# in tokens.toml:  check = { plugin = "my-api", url = "https://ci.example.test/me" }
tok check svc_ci
```

Test it by hand without `tok`:

```bash
printf '%s' 'example_token_value_1234567890' |
    TOK_ARG_URL=https://ci.example.test/me ~/.tokward/config/plugins/check/my-api check
echo " exit=$?"
```

## Security model

The honest version first: **`tok` is a safety net against mistakes, not a security boundary.**

- **One Unix user.** File modes (`0700`/`0600`) keep other users out, not your own
  programs. Once the vault is initialised (`tok setup`) the values on disk are sealed, so
  reading the files, a backup or a synced copy gives nothing; but the key is in your
  Keychain and tok reads it without a prompt, so a program running as you can still call
  `tok` or read the key itself. Exposes (template targets, `ssh-config` and `file-ref`
  tokens) are plain on purpose (`tok explain vault`). Access classes are planned.
- **The Claude Code hook and the agent marker in `env.zsh` are guards, not walls.** They
  stop an agent from reading a token *by accident*. An agent that wants the value can
  unset the marker, write obfuscated shell, or run a script that reads the file.
- **`actor` is a claim, not proof.** It comes from `TOK_ACTOR` (else `$USER`) and anyone can
  set it.
- **The audit detects, it does not prevent.** The hash chain shows that a record was changed
  or removed. Someone who rewrites the whole file and recomputes the chain gets past it.
- **Old values are kept on purpose.** The archive (`vault/archive/`) keeps every previous value
  forever, and the template backups (`vault/backups/`) contain old values too, because they
  are copies of files that held the token. `tok` never deletes either; they are your
  rollback insurance. Delete them yourself if a leaked old value is still live at the
  provider. `vault/staging/` holds the candidate during a rotation.

What `tok` never does:

- **print a value** anywhere except `tok get` and `tok copy` — not in errors, logs, audit,
  state, plugin stderr, `list`, `show`, `status` or `history`;
- **put a value in argv or a plugin's environment** — plugins get it on stdin;
- **revoke a token at the provider** — retiring the old token is up to you;
- **write foreign configuration without consent** — `~/.zshrc` and
  `~/.claude/settings.json` only through `tok setup` after a yes, always with a backup;
  `~/.gitconfig` only for a `git-helper` expose you added; template targets only for a
  `template` expose you added, with a backup before every write;
- **delete a token version.**

What it does protect against: tokens scattered in many files, rotations that break half of
your tools, values pasted into a transcript or a terminal log, and expiries that surprise you.

## Known limitations

- **macOS only.** Clipboard, notifications and the daily job use macOS facilities. Linux and
  Windows support is planned; the platform code sits behind one module.
- **The Claude desktop app's inherited environment bypasses the `env.zsh` guard.**
  `env.zsh` withholds exports only from variables the shell sets while sourcing it. Tokens
  that the app's own process already holds (inherited at launch, not from the shell
  snapshot) reach agent commands anyway. Fix: remove token exports from `~/.zshrc` (keep
  only the `source` line) and from the launchd environment, restart the app, and check
  from an agent Bash session that `${#VAR}` is 0 for each token variable.
- **The hook can be bypassed.** A determined agent can get past it with obfuscated shell,
  `"$HOME"/...` quoting, `cd` plus a relative path, or globbing. See the security model.
- **GUI apps and launchd services do not read `~/.zshrc`.** For apps started from the Dock,
  use a `manual-note` expose for now. GUI integration is the first item after v1.
- **Running programs keep the old value.** Anything that read the environment before a
  rotation (IDE, terminals already open) has the old token until restarted. The checklist
  reminds you.
- **A rotation rewrites only copies.** The live maps (`git-hosts`, `env.zsh`) are regenerated
  by `tok expose add/apply/remove`; they point to the file, so a rotation does not need them.
- **`template` supports whole-file templates only** (`source`); editing one line of a foreign
  file in place is planned.
- **`git-ls-remote` cannot judge public repositories:** they accept any token. Point the
  check at a private one.
- **No automatic rotation and no revocation** at the provider; v1 rotation is assisted
  (`manual`), and the plugin contract is ready for more.

## Troubleshooting / FAQ

**Git asks for a password.** Run `tok status NAME`: the `git-helper` expose must be `✓`.
Then check that the remote is plain `https://host/...` (no user or token in the URL; `git
remote -v`), that the host in the expose matches the URL exactly, and that
`git config --global --get-all credential.https://git.example.test.helper` prints an empty
line and the helper path. `tok expose apply NAME` rewrites both. An SSH remote never uses
the helper.

**The variable is empty.**

- You are in an agent session: `env.zsh` skips exports when `CLAUDECODE` (or another
  `[agents]` marker) is set. That is intended; use `tok run`.
- The shell was opened before the expose was added: open a new terminal or `exec zsh`.
- `~/.zshrc` does not source `env.zsh`: `tok setup --only shell`, or
  `grep env.zsh ~/.zshrc`.
- `tok status NAME` shows the `env-file` expose as `✗`: `tok expose apply NAME`.

**"unfinished rotation of NAME".** A rotation was interrupted. Run `tok status NAME` to see
the step, then `tok set NAME --resume` to finish it or `tok set NAME --abort` to undo it
(this works whether `set`, `rotate` or `restore` started it). No value is lost either way.
If `--abort` says the provider revoked the old token, `--resume` is the only way forward.
If it stops on a copy, fix the file and `--resume` again.

**"copies need attention before rotating".** A `template` target was changed outside `tok`
(drift), is missing, or was never written by `tok`. Look at the file, then either restore it
or rerun the rotation with `--force`: a backup is taken first.

**`tok audit verify` failed.** It names the first broken line. Something changed or removed
records after that point: an editor, a sync tool, a restore from a backup, or a person. The
records before it are intact. Keep a copy of the log for investigation, then decide whether
to trust what happened since. `tok status` warns until verification passes again.

**A check returns 2 ("unverifiable").** The check could not reach the provider: VPN off,
offline, DNS, a proxy, or a wrong `url` in the manifest. The token itself may be fine. Retry
with `tok check NAME` once the network is back. The daily job reports this only after 3
calendar days in a row. During `set`, `restore`, or a rotation with `revokes_old = false`,
`tok` asks before activating a value it could not verify, and `--yes` means "no". With
`revokes_old = true` the old token is already revoked, so `tok` activates the value anyway
and warns.

**`tok` itself is broken (Python upgrade, bad install).** Git keeps working: the helper is
plain `sh`. New shells keep their variables: `env.zsh` is plain `zsh`. Reinstall with
`uv tool install --force …` and run `tok setup --check`.

## Planned

Not there yet, roughly in order of priority. Nothing here is a promise of a date.

- **Backup straight to a server over SSH**, next to a folder.
- **GUI app integration.** Apps started from the Dock and launchd services (desktop apps,
  MCP servers) do not read `~/.zshrc`. A `launchd-env` expose would hand them the token
  through `launchctl setenv`, rewrite it on every rotation and remind you to restart the app.
- **The `file` kind.** Bytes stored unchanged (binary-safe), next to `token`, `password` and
  `ssh-key`. An SSH check plugin (an `ssh -T` probe) is also planned.
- **The username next to the secret.** `tok show` already shows the account you keep in `meta`;
  `tok run` should be able to pass it to the command too.
- **Access control (clearance).** Values are encrypted on disk, but any program you run can
  still ask tok for any of them. The plan is access classes, from the lowest to the most
  sensitive, where a higher class sees the lower ones:
  - a holder (you, an agent, a script) reads a class only with a pass, and passes are
    issued, listed, renewed and revoked separately (`tok pass …`);
  - a class unlocks through `unlock` plugins: Touch ID, password, keyfile, YubiKey;
  - the highest class needs Touch ID or a password and has a mandatory recovery pass;
  - revoking a holder rotates the keys of the affected classes and the audit reports
    what that holder read;
  - an audit log that only `tok` can append to.
- Automatic rotation through plugins (provider API, script, CLI, OAuth refresh).
- Revoking the old token at the provider as a separate, confirmed step.
- More `check` plugins for common services.
- More storage backends: 1Password (`op`), macOS Keychain.
- General jobs: any plugin on its own schedule with an `on_fail` notification chain.
- `template` with an inline regex, for editing one line of a foreign file without a template.
- A TUI.
- Linux support (clipboard, `notify-send`, systemd user timer, bash `env.zsh`).

Further out: `tok login` in the Claude desktop app's built-in browser, an API token from an
OAuth endpoint through `tok login`, and Windows support.

## License

Apache License 2.0, see [LICENSE](LICENSE). Use tokward at home and at work, change it,
pass it on; keep the copyright and license notices, and mark the files you changed.

The names **tokward** and **tok** are not part of the license (section 6 of the license
grants no rights to them): a modified version you publish needs its own name.

Bug reports and ideas are welcome as GitHub issues. Before a pull request, open an issue
so we can agree on the change first; contributions are licensed under Apache-2.0 too.
Security issues go privately, not to issues: see [SECURITY.md](SECURITY.md).
