# apps — which command gives a program its token

How a program gets its token depends on how long it runs:

- **A one-off command or a scheduled job** (a script, cron, a CI step): `tok run NAME -- CMD`.
  tok reads the token, starts the command with it in the environment, and is done when the
  command ends.
- **A long-running app** (a server, a daemon, a launchd agent, a desktop app): do not start it
  under `tok run`. Start it on its own and have its code call `tok get NAME` when it needs
  the token.
- **A program that runs a command for its credential** (an MCP `headersHelper`, a git
  credential helper): let it run `tok emit NAME`, the same command as `tok get` (tok explain
  formats).
- **An agent in a shell** uses only `tok run` (tok explain agents). `tok get` is for the
  code of an app, never for the agent: its output would land in the transcript.

Why not `tok run` for a long-running app:

- **Start.** `tok run` reads the token once, at start. If that fails or takes too long (a
  busy Mac, a locked Keychain), the app runs without it until the next restart.
- **Rotation.** After `tok set NAME` the app keeps the old value until it restarts. An app
  that calls `tok get` reads the new one again after the other side refuses the old one.
- **More tokens.** `tok run A=X B=Y -- CMD` hands out several, but adding one means a
  restart, and one that is missing stops the whole start. With `tok get` each is separate.
- **Environment.** Every child process of the app inherits a value from `tok run`.

`tok get` masks nothing, so the app looks after the value:

- keep it in memory only: not in the environment, the arguments of a child, a log or the
  text of an error (a timeout error may carry what tok printed);
- call tok with a time limit; do not remember a failure, try again on the next use;
- after a 401 (or the service's "refused"), drop the value and read it again;
- started from launchd or the Dock, the app may not have ~/.local/bin on its PATH; use the
  full path to tok (`command -v tok` prints it).

A getter in Python that does all of this:

    import subprocess

    TOK = "/Users/you/.local/bin/tok"   # full path: launchd has a short PATH
    _values: dict[str, str] = {}

    def secret(name: str) -> str:
        if name not in _values:
            try:
                p = subprocess.run([TOK, "get", name], capture_output=True, text=True,
                                   stdin=subprocess.DEVNULL, timeout=20)
            except subprocess.TimeoutExpired:
                raise RuntimeError(f"{name}: tok did not answer in 20 s") from None
            if p.returncode != 0 or not p.stdout:
                raise RuntimeError(f"{name}: tok did not give it (exit {p.returncode})")
            _values[name] = p.stdout
        return _values[name]

    def forget(name: str) -> None:      # call it after a 401
        _values.pop(name, None)

`from None` keeps the timeout error, which can hold tok's output, out of the traceback.

Record where the app names the token, so `tok status`, rotations and `tok delete` know
about it; the token stays sealed (tok explain expose.run-ref):

    tok expose add NAME run-ref path=~/apps/board/config.py "note=board server"
