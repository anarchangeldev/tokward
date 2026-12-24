# tok — what it is and how it works

tok keeps every secret token in one file, remembers every place that uses it, checks that
it still works, and walks you through replacing it.

The idea in one picture:

    one token  ->  one file (vault/NAME.tkn)  ->  many places (exposes)
                                                  git, shell, config files, dialogs

Because every place reads the one file (or is rewritten from it), a new value reaches all
of them in one step, and `tok status` can tell you which place is behind.

What you do day to day:

- `tok add NAME`                    register a token (value from a hidden prompt)
- `tok expose add NAME PLUGIN ...`  tell tok where the token is used
- `tok status`                      every token and every place, with what to do
- `tok doctor`                      check all of it for real, change nothing
- `tok scan`                        find tokens still written in config files
- `tok run NAME -- CMD`             give a token to one command only (a long-running app
                                    calls `tok get` itself: tok explain apps)
- `tok set NAME`                    put in a new value (a rotation)
- `tok backup --to DIR`             a daily encrypted copy of everything (tok explain backup)
- `tok edit NAME FIELD=VALUE`       change a token's description, expiry, notes

Three promises:

- **No value is ever lost.** Every old value goes to the archive; nothing is deleted.
- **No value is ever printed** except by `tok get` and `tok copy`.
- **A rotation is all or nothing.** The new value is checked first; any failure rolls back.

Learn more: `tok explain TOPIC`, or a field (`tok explain token.expires`), or a plugin
(`tok explain expose.template`). Command options: `tok help COMMAND`.
