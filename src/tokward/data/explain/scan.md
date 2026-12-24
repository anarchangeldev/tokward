# scan — tokens written straight into configs

`tok scan` looks through the shell, git and tool configs in your home directory (their
backups and the shell history too). `tok scan ~/work` looks through a directory instead: the
remote URLs in every .git/config, .env files, scripts. It prints the place and the kind,
never the value, and changes nothing.

It reports

- a value tok manages, with the token's name, also an archived one. A `template` target is
  left out: that copy is tok's own. Values shorter than 8 characters are not looked for.
- something that looks like a secret: a known token format, a password in a URL, a private
  key, an Authorization header, a variable named like a token with a literal value.

The second kind is a guess. It can report a harmless value, and it misses a password without
a digit or one in a place it does not know, so "nothing found" is not a proof.
It skips binary files, files over 1 MB in a directory, and dependencies (node_modules, .venv).

What to do with a finding:

1. store it: `tok add NAME`
2. put a way to get it in its place (tok explain apps, tok explain expose)
3. delete the old line, and the backup files that hold it
4. rotate it: `tok set NAME`. It was readable by every program you ran.

Exit code: 0 nothing found, 1 something found, 2 nothing found but some file or value could
not be read (named on stderr and in --json).
