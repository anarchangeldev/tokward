# formats — the token in the shape a program wants

Programs rarely want the bare token. `tok get` (and its alias `tok emit`) print it in the
shape you ask for:

    tok get NAME --format bearer                      Bearer <token>
    tok get NAME --format basic --username bot        Basic base64(bot:<token>)
    tok get NAME --format 'token {token}'             your own template
    tok get NAME --format bearer --header Authorization
                                                      {"Authorization": "Bearer <token>"}

Built-in formats: raw (the default), bearer, basic. In a template:

- `{token}` — the value (every format must use it);
- `{username}` — from --username, else the token's meta.username;
- `{meta.KEY}` — any note from the token's meta;
- `{base64:TEXT}` — base64 of TEXT, which may hold the other fields;
- `{{` and `}}` — literal braces.

Name your own in settings.toml and use them like the built-in ones:

    [formats]
    gitlab = "PRIVATE-TOKEN {token}"

**Programs that run a command for their credential** get it live this way, so a rotation
needs no rewrite. An MCP server in Claude Code (~/.claude.json, or .mcp.json):

    "ci": {
      "type": "http",
      "url": "https://ci.example.test/mcp-server/mcp",
      "headersHelper": "tok emit work_ci --format basic --username bot --header Authorization"
    }

An app started from the Dock may not have ~/.local/bin on its PATH; then write the full
path to tok (`command -v tok` prints it). Then tell tok where the token is used, so
`tok status` and rotations know about it (a `run-ref`: the token stays sealed):

    tok expose add work_ci run-ref path=~/.claude.json "note=headersHelper of the ci MCP server"

Agents cannot run `tok get` or `tok emit` themselves (tok explain agents); the program that
runs the command can. A format error names the field or format, never the value.
