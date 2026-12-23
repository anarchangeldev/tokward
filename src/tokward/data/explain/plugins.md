# plugins — how tok talks to the world

Checks, exposes, rotation and notifications are plugins. A plugin is any executable:

- **Value on stdin only**, never in argv or the environment.
- **Arguments in the environment** as TOK_ARG_KEY (from the manifest table), plus the
  operation as the first argument (`check`, `apply`, `status`, `remove`, `describe`, ...).
- **Reply**: exit code (0 ok, 1 failed, 2 could not tell) and one JSON object on stdout.
  tok redacts the value from stdout and stderr anyway.

Your own plugin goes to `config/plugins/TYPE/NAME` (executable). It is preferred over a
built-in one with the same name, so you can replace any of them.

Built-in plugins (each: `tok explain TYPE.NAME`) are listed below. The README section
"Writing plugins" has the full contract and a worked example.
