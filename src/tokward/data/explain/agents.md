# agents — tokens and AI agents

An AI agent with a shell runs as you, so it can read anything you can. tok makes the safe
path the easy one:

- **`tok run NAME -- CMD`** gives the token to one process. When the output is not a
  terminal (an agent's never is), the value is masked as *** (setting run.mask).
- **env.zsh exports nothing in an agent session.** When a marker variable is set
  (CLAUDECODE by default, setting agents.env_markers), it sets TOK_ACTOR and returns
  before any export. An empty variable in an agent shell is intended.
- **The Claude Code guard hook** denies reading the tok home and `.tkn` files, and denies
  `tok get` and `tok copy`. It also denies `tok delete`, `tok purge` and `tok resurrect`:
  deleting or restoring tokens is the user's call, so the agent gives you the exact command.
- **tok refuses delete, resurrect and purge in an agent session**: when a marker variable
  (agents.env_markers) is set, those three commands stop with that same message. There is
  no flag to override it; run them in your own terminal.
  Install it with `tok setup --only claude`.
- **The vault key is yours.** The guard denies `tok vault init`, `recovery`, `recover` and
  `decrypt` and reading tok's Keychain item with `security`; tok refuses those four in an
  agent session too. A `.tkn` an agent reads is ciphertext once the vault is sealed (tok
  explain vault), and tok refuses, in an agent session, to make a sealed token plain: a
  `file-ref` or `ssh-config` expose, or `storage=plain`. A `run-ref` (tok explain
  expose.run-ref) is fine: it only records where the token is used.
- **`tok login`** signs an agent in to a web page in Chrome without the agent seeing the
  password (tok explain login). In an agent session tok refuses to add or remove a
  `web-login` expose and to change the meta.username of a token that has one; the guard
  also denies calling the login service from a shell.
- **The audit** records the actor, so you can see what an agent did.

These are guards against accidents, not walls: a determined agent can get past them.
Real separation needs clearance classes (tok explain clearance).

For agents: use `tok list`, `tok status` and `tok show NAME` to look around, and
`tok run NAME=VAR -- CMD` to use a token. The calling shell expands `$VAR` in CMD before
tok sets it (to nothing); a command that needs `$VAR` goes through
`sh -c '… $VAR …'`.

`tok get` is not for the agent but for the code of a long-running app (a server, a launchd
agent), which calls it when it needs the token (tok explain apps).
