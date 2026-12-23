# vault — values encrypted on disk

Once the vault is initialised (`tok setup`), tok seals every value it stores with `age`:
the active `vault/NAME.tkn`, staging, the archive, template backups, the trash and the
password fingerprint key. The public half of the key is `vault/.recipient`, so writing a
value needs no secret; the private half lives in the macOS Keychain and tok reads it without
a prompt. Day to day nothing changes: `tok run`, `tok get` and every expose work as before.

What it protects against: `cat` or `grep` on the tok home (an agent's too), backups, sync
and a directory committed by mistake. What it does not: a program running as you that calls
`tok` or reads the key from the Keychain. Real separation needs clearance classes (tok
explain clearance).

A file is sealed when it starts with `age-encryption.org/v1`; every reader takes sealed and
plain files, so a half-converted vault keeps working. (So a value that itself is an age file
cannot be stored plain: it would be taken for sealed.)

The Keychain item is named after the tok home's full path: after moving the home (or a new
TOK_HOME), tok says the key is missing; put it back with `tok vault recover`.

Plain on purpose:

- **Exposes** are your explicit choice to put a value somewhere: a template target holds it
  in plain text.
- **`ssh-config` and `file-ref`**: ssh or the program reads `vault/NAME.tkn` itself, so that
  token stays plain automatically; `tok show` says why.
- **`run-ref`** does not count: its consumer asks tok for the value (`tok run`, `tok get`), so the token
  stays sealed.
- **`storage = "plain"`** on a token (`tok edit NAME storage=plain`), or a whole class with
  `clearance.enforce = { D = "plain" }` in settings.toml.

Live exposes keep working: once the vault is initialised the git helper map holds `@NAME`
and env.zsh runs one `generated/bin/tok-reveal env-zsh`; tok-reveal opens only the values
those two already hand out, and env.zsh still exports nothing in an agent session.

Recovery: `tok setup` (or `tok vault init`) offers a passphrase, kept as the vault key
sealed with it in `vault/.recovery` (pick a long one: a copy of the tok home lets anyone try
guesses offline, slowed by scrypt), or the recovery key shown once to store off this Mac.
`tok vault recovery` shows the key again, `--passphrase` sets or replaces the passphrase.
`tok vault recover` takes the key or the passphrase and puts the key back into the Keychain on a
new Mac or after the item was lost, and writes `vault/.recipient` back if that was lost too
(tok never makes a second key over a vault that has one); without it a sealed vault cannot
be opened. A password needs the key even to be added (its fingerprint key is sealed). `tok vault
decrypt PATH` prints one sealed file, e.g. a template backup.

The passphrase also opens your backups (tok explain backup).

`tok vault sync` brings every file to its storage. tok runs it for a token by itself when
its `storage` or exposes change; run it after changing `clearance.enforce`. It is safe to
run again after an interruption; `--dry-run` only lists.
