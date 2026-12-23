# completion — Tab completion in zsh

Install it once with `tok setup --only completion`, then open a new terminal. Tab offers,
each with a one-line description:

- commands, subcommands and options: `tok ⇥`, `tok expose ⇥`, `tok set NAME --⇥`;
- token names wherever a token goes; after `tok run NAME -- ` the command completes as usual;
- expose plugins, built-in and yours, and their KEY= arguments;
- `tok edit` fields (`expires=`, `retired=true|false`, `meta.KEY=`), `tok restore` versions,
  expose numbers, `tok explain` entries and `tok help` commands.

With fzf-tab installed, a preview pane shows the highlighted entry: a token's metadata, an
explain entry, a plugin or a field. Never a value: completion reads only the manifest,
state and plugin descriptions.

Your own plugin can join in: add `"args": {"KEY": "what it means"}` to its `describe` reply
and `tok expose add NAME PLUGIN ⇥` offers those keys (tok explain plugins).

It needs zsh with compinit. A terminal with its own completion engine (Warp) does not use
shell completion, so it shows nothing there. `tok completion zsh` prints the script;
`tok setup --check` tells you when a newer tok ships a newer one.
