# notify — where notices go

The daily job (tok explain expiry) sends its notices through notify plugins, listed as
`[[notify]]` tables in settings.toml. Every table gets every notice; the default is a single
macOS notification.

    [[notify]]
    plugin = "macos"

    [[notify]]
    plugin  = "command"
    command = "sh -c 'cat >> ~/notices.jsonl'"

A notice is JSON on the plugin's stdin: token, level (warning or error), title, message.
It never contains a value. A failing plugin is audited and the notice is tried again on the
next run.

Each plugin: `tok explain notify.PLUGIN` (the list is below).
