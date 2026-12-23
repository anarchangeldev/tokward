"""What every manifest field, setting and built-in plugin means: the one source for
`tok explain`, the fields `tok edit` may change, and the tests that keep both complete.

The parsers (manifest.py, settings.py) still do the validation; a test checks that every key
they read is described here and nothing else is.
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class Field:
    type: str
    default: str
    meaning: str
    change: str  # how to change it
    editable: bool = False  # `tok edit NAME FIELD=VALUE` may set it


@dataclass(frozen=True)
class Plugin:
    kind: str  # live / copy / manual for exposes, else the plugin type
    summary: str
    args: dict[str, str] = field(default_factory=dict)
    example: str = ""


_EDIT = "tok edit NAME {key}=VALUE (remove: tok edit NAME --unset {key})"
_MANIFEST = "edit [tokens.NAME] in config/tokens.toml by hand"

TOKEN_FIELDS: dict[str, Field] = {
    "description": Field("string", '""', "Free text: what the token is for.",
                         _EDIT.format(key="description"), editable=True),
    "kind": Field("string", '"token"', "What the secret is: token, password or ssh-key "
                  "(tok explain kinds). Fixed when the entry is added.",
                  "set when adding: tok add NAME --kind KIND"),
    "provider": Field("string", '""', "Who issued the token (e.g. github, atlassian).",
                      _EDIT.format(key="provider"), editable=True),
    "provider_name": Field("string", '""', "The token's name at the provider, as its "
                           "token list shows it, so you can find it there.",
                           _EDIT.format(key="provider_name"), editable=True),
    "retired": Field("bool", "false", "Kept for the record only: the daily job neither checks "
                     "it nor sends notices, `tok status` gives no hints, `tok list --failing` "
                     "and `--expiring` leave it out. Its exposes stay.",
                     "tok edit NAME retired=true (back: retired=false)", editable=True),
    "meta": Field("inline table", "{}", "Free notes as KEY = plain value (string, number, "
                  "bool, date): account, login URL, where the token came from. `tok show` "
                  "prints them, so never put a secret here.",
                  "tok edit NAME meta.KEY=VALUE (remove: tok edit NAME --unset meta.KEY)"),
    "clearance": Field("string", '"D"', "Access class. Only D so far; its strength "
                       "(settings clearance.enforce) decides whether the value is sealed. "
                       "Higher classes are planned (tok explain clearance).", _MANIFEST),
    "storage": Field("string", "absent", '"plain" keeps this value in a plain file even when '
                     "its class is sealed; absent = the class strength decides (tok explain "
                     "vault).", "tok edit NAME storage=plain (back: tok edit NAME --unset storage)",
                     editable=True),
    "check": Field("inline table", "none", "The check plugin that asks the provider whether "
                   "the token works, with its arguments (tok explain check).",
                   _MANIFEST + ': check = { plugin = "http-status", url = "..." }'),
    "rotate": Field("inline table", "none", "The rotate plugin `tok rotate` uses; v1 has "
                    "`manual` (tok explain rotate.manual).",
                    _MANIFEST + ': rotate = { plugin = "manual", hint = "https://..." }'),
    "expires": Field("date", "none", "Expiry date (YYYY-MM-DD), used when the check cannot "
                     "tell. The daily job warns `warn_days` before it.",
                     _EDIT.format(key="expires") + "; on a rotation: --expires",
                     editable=True),
    "warn_days": Field("array of ints", "settings defaults.warn_days ([14, 7, 3, 1])",
                       "Days before expiry when the daily job warns, one notice per crossing.",
                       _MANIFEST),
    "expose": Field("array of tables", "[]", "Every place that uses the token, one "
                    "[[tokens.NAME.expose]] table each (tok explain expose).",
                    "tok expose add / tok expose remove"),
}

SETTINGS_FIELDS: dict[str, Field] = {
    "defaults.warn_days": Field("array of ints", "[14, 7, 3, 1]", "Days before expiry to warn, "
                                "for tokens without their own warn_days.", "settings.toml"),
    "defaults.plugin_timeout": Field("int", "30", "Seconds before a plugin is killed, for "
                                     "plugin tables without their own timeout.", "settings.toml"),
    "defaults.clipboard_clear_seconds": Field("number", "30", "`tok copy` clears the clipboard "
                                              "after this many seconds.", "settings.toml"),
    "jobs.hour": Field("int", "9", "Hour of the daily job.",
                       "settings.toml, then tok setup --only jobs"),
    "jobs.minute": Field("int", "0", "Minute of the daily job.",
                         "settings.toml, then tok setup --only jobs"),
    "jobs.unverifiable_after_days": Field("int", "3", "Calendar days of 'cannot verify' "
                                          "(exit 2) before the daily job sends a notice.",
                                          "settings.toml"),
    "backup.dir": Field("string", '"~/Backups/tok"', "Folder for the daily encrypted backup; "
                        "not set: no backup. tok never creates it (tok explain backup).",
                        "tok backup --to DIR"),
    "backup.keep": Field("int", "14", "For how many days backups of this Mac stay, one a day.",
                         "settings.toml"),
    "run.mask": Field("string", '"tty-auto"', "`tok run` output masking: on (always replace the "
                      "value with ***), off (never), tty-auto (mask when not a terminal).",
                      "settings.toml"),
    "agents.env_markers": Field("inline table", '{ CLAUDECODE = "claude" }', "VAR = actor: when "
                                "VAR is set, env.zsh exports no tokens and the audit records "
                                "the actor.", "settings.toml"),
    "clearance.enforce": Field("inline table", '{ D = "sealed" }', "Strength of each class: "
                               "sealed (values encrypted, the key in the Keychain) or plain "
                               "(a plain file). guarded and present are planned (tok explain "
                               "vault).", "settings.toml, then tok vault sync"),
    "formats": Field("table", "{}", "Named output formats for `tok get --format NAME`: NAME = "
                     "a template with {token} (tok explain formats).", "settings.toml: [formats]"),
    "notify": Field("array of tables", '[[notify]] plugin = "macos"', "Where the daily job "
                    "sends notices (tok explain notify).", "settings.toml: [[notify]] tables"),
}

PLUGINS: dict[str, Plugin] = {
    "check.http-status": Plugin(
        "check", "HTTP request with the token in a header; the status code decides. Never "
                 "follows redirects, so the header cannot leak to another host.",
        {"url": "the endpoint (required)", "method": "default GET",
         "header": "default 'Authorization: Bearer {token}'",
         "ok_status": "default 200", "invalid_status": "default 401,403"},
        'check = { plugin = "http-status", url = "https://api.example.test/me" }'),
    "check.git-ls-remote": Plugin(
        "check", "`git ls-remote --heads` with the token as the HTTPS password, isolated from "
                 "your git config. Point it at a private repository: a public one accepts "
                 "any token.",
        {"url": "an HTTPS repository URL (required)"},
        'check = { plugin = "git-ls-remote", url = "https://git.example.test/team/repo.git" }'),
    "rotate.manual": Plugin(
        "rotate", "Assisted rotation: shows the hint, you create the new token by hand and "
                  "paste it; tok verifies and activates it. Declares revokes_old = false.",
        {"hint": "where to create the new token (shown first)",
         "revokes_old": "override: does creating a new token kill the old one?"},
        'rotate = { plugin = "manual", hint = "https://example.test/settings/tokens" }'),
    "expose.git-helper": Plugin(
        "live", "Git gets the token through a credential helper (plain sh, works without "
                "tok). Writes generated/git-hosts and points ~/.gitconfig at the helper.",
        {"host": "the git host, exactly as in the remote URL (required)",
         "username": "the HTTPS username the host expects"},
        "tok expose add NAME git-helper host=git.example.test username=x-token-auth"),
    "expose.env-file": Plugin(
        "live", "Your zsh gets the token as a variable: generated/env.zsh exports it from the "
                ".tkn path (never the value). Exports nothing in an agent session.",
        {"var": "the variable name (required; PATH, HOME, TOK_* and the like are refused)"},
        "tok expose add NAME env-file var=API_TOKEN"),
    "expose.ssh-config": Plugin(
        "live", "ssh reads an SSH key straight from the vault, no copy: generated/ssh_config "
                "gets a Host block whose IdentityFile is the .tkn path, and ~/.ssh/config "
                "includes it once. Only for kind = \"ssh-key\" entries.",
        {"host": "the host as you type it after ssh or in a git remote, or several patterns "
                 "separated by spaces (required; asked for at a terminal)",
         "user": "the login user, e.g. git (optional)"},
        "tok expose add NAME ssh-config host=github.com user=git"),
    "expose.file-ref": Plugin(
        "live", "Records a script or program that reads the .tkn file itself. Writes "
                "nothing; status checks that the path exists and mentions the token.",
        {"path": "the script or config (required, ~ allowed)", "note": "free text"},
        "tok expose add NAME file-ref path=~/bin/report.sh"),
    "expose.run-ref": Plugin(
        "live", "Records a file that asks tok for the token (`tok run`, `tok get` or `tok emit`). "
                "Writes nothing and "
                "the token stays sealed; status checks that the file still contains `pattern` "
                "(or names the token as a whole word).",
        {"path": "the file that names the token: script, config or lib (required, ~ allowed)",
         "pattern": "literal text that must be in the file, e.g. =API_TOKEN\" (optional)",
         "note": "free text"},
        "tok expose add NAME run-ref path=~/bin/api.sh pattern='=API_TOKEN\"'"),
    "expose.template": Plugin(
        "copy", "Renders the token into a foreign file from a template containing "
                "{{ token }}. Backs the target up before every write; a rotation rewrites it.",
        {"source": "template file in config/templates/ (required)",
         "target": "the file to write (required, ~ allowed, symlinks followed)"},
        "tok expose add NAME template source=app.conf target=~/.app/app.conf"),
    "expose.manual-note": Plugin(
        "manual", "A place tok cannot reach, such as a settings dialog. A rotation lists it "
                  "on the checklist; `tok expose confirm` records that you updated it.",
        {"where": "where the token is entered (required)"},
        'tok expose add NAME manual-note "where=IDE → Settings → Version Control"'),
    "expose.web-login": Plugin(
        "live", "A login page an agent signs in to with `tok login` (Chrome): the page gets "
                "the username and password from a one-shot local service, the agent never "
                "sees them. The value is read at login, nothing is copied (tok explain login).",
        {"url": "the login page pattern, scheme://host[:port][/path] (required); * is one "
                "whole host label, not in the last two; https, or http for localhost",
         "username": "the login name on this site (default: the token's meta.username)",
         "user_field": "CSS selector of the username field, when the default search fails",
         "password_field": "CSS selector of the password field",
         "submit": "CSS selector of the submit button (default: the form's submit button)"},
        "tok expose add NAME web-login url='https://login.*.example.com/login'"),
    "notify.macos": Plugin(
        "notify", "A macOS notification (Notification Center).", {},
        '[[notify]]\nplugin = "macos"'),
    "notify.command": Plugin(
        "notify", "Runs a shell command with the notice as JSON on stdin.",
        {"command": "the shell command (required)"},
        "[[notify]]\nplugin = \"command\"\ncommand = \"sh -c 'cat >> ~/notices.jsonl'\""),
}


def editable_fields() -> dict[str, str]:
    """Field name -> type for `tok edit` (meta has its own `meta.KEY` form)."""
    return {k: f.type for k, f in TOKEN_FIELDS.items() if f.editable}
