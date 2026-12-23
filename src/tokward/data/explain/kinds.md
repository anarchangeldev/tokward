# kinds — what kind of secret an entry holds

Every entry has a kind, set once when it is added: `tok add NAME --kind KIND`. Without
`--kind` it is a `token`. The kind decides what a value may look like and how `tok show`
displays it. It cannot be edited afterwards (`tok edit` leaves it alone).

- **token** (default): an API token or similar. One line; spaces and line ends around it
  are trimmed. Shown masked.
- **password**: one line, kept exactly as typed (spaces inside and around it can be part of
  the password); only the final line end is dropped, and only whitespace is refused. Shown
  as `****`. Its fingerprint is an HMAC keyed with vault/.fingerprint-key, not a plain
  SHA-256, so it cannot be used to test guesses.
- **ssh-key**: a private key in OpenSSH or PEM format, several lines, kept with its
  trailing newline. `tok show` prints the key type and fingerprint, never the key.

A value comes from the hidden prompt, `--stdin`, `--from-clipboard` or `--from-file PATH`
(on `tok add`, `tok set` and `tok rotate`; a regular file of at most 1 MiB). A key cannot
be typed at the prompt; read it from its file:
`tok add NAME --kind ssh-key --from-file PATH`. tok never deletes that file; once ssh
works through tok you can. A value that does not fit its kind is refused, and the message
never contains it; a refused new SSH key shows up in `tok history` as `rejected`.

Using a key with ssh: `tok expose add NAME ssh-config host=github.com` writes a `Host`
block whose `IdentityFile` is `vault/NAME.tkn` into `generated/ssh_config`; ssh reads the
key straight from the vault, so there is no copy and a rotation needs nothing more. Add
the `Include` line tok prints to the top of `~/.ssh/config` once (tok explain
expose.ssh-config). `file-ref` makes no copy either (its consumer reads the `.tkn`
itself), nor does `run-ref` (its consumer asks tok for the key); any other expose
of an SSH key copies it out of the vault and warns.

See also: tok explain token, tok explain formats.
