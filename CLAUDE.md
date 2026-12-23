# tokward — working rules

## Every user-visible change, in the same commit

- **Help text.** `tok --help` and `tok help` are generated from the command docstrings and
  option `help=` strings. A new or changed command or option gets an accurate one; a test
  fails on a command or option without help text.
- **README, both languages.** `README.md` and `README_CZ.md`: the command table, the
  command reference and the manifest reference. A test fails when a command is missing
  from `README.md`, and the bash blocks must be identical in both files.
- **CHANGELOG.** One line under `## Unreleased` at the top of `CHANGELOG.md`.
- **`tok explain`.** A new or changed manifest field, setting or built-in plugin goes into
  `src/tokward/schema.py` (tests fail on anything the parsers read that is not described
  there); `tok edit` takes its editable fields from it. A new concept, or a changed
  behaviour a topic describes, updates `src/tokward/data/explain/*.md`. Tests fail on a
  command or `tok explain` reference that does not exist.

## Release

1. Set `version` in `pyproject.toml` and run `uv lock`.
2. Rename `## Unreleased` to `## X.Y.Z — YYYY-MM-DD`. A test fails when `CHANGELOG.md`
   has no section for the version in `pyproject.toml`.
3. Commit on `v1`, fast-forward `main`, tag `vX.Y.Z`, push all three.
4. Reinstall the local tool: `uv tool install --force --editable .`

## Tokens

Never read the tok home or `.tkn` files directly, not even a test home; use `tok` commands
(`tok show --json`, `tok list --json`). Tests run against a temporary `TOK_HOME`.
