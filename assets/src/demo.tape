# Record with: vhs assets/src/demo.tape (from the repository root; uses a throwaway TOK_HOME)
Output assets/demo.gif
Set Shell zsh
Set FontSize 18
Set Width 1200
Set Height 620
Set Padding 28
Set WindowBar Colorful
Set BorderRadius 12
Set TypingSpeed 45ms
Set Theme { "name": "tokward", "background": "#0d1017", "foreground": "#f3ecff", "cursor": "#b68cff", "selection": "#2a3045", "black": "#1b2030", "red": "#ff6b6b", "green": "#5fe39a", "yellow": "#ffb938", "blue": "#4fd6ea", "magenta": "#b68cff", "cyan": "#4fd6ea", "white": "#f3ecff", "brightBlack": "#8a8fa3", "brightRed": "#ff8f6b", "brightGreen": "#5fe39a", "brightYellow": "#ffb938", "brightBlue": "#a9c8ff", "brightMagenta": "#d6bdf5", "brightCyan": "#9fe3dc", "brightWhite": "#ffffff" }
Env PROMPT "%F{magenta}❯%f "
Env CLAUDECODE ""
Env USER "you"

Hide
Type "export PATH=$PWD/assets/src/bin:$PATH TOK_HOME=$(mktemp -d)/tok HOME=$(mktemp -d); unset CLAUDECODE TOK_ACTOR; setopt interactivecomments; clear" Enter
Show
Sleep 600ms
Type "# store a token once (the value never hits your history)" Enter
Sleep 400ms
Type "printf '%s' 'demo_value_1234567890' | tok add github --stdin" Enter
Sleep 1600ms
Type "# hand it to one command only, as GH_TOKEN" Enter
Sleep 400ms
Type "tok run github=GH_TOKEN -- gh pr list" Enter
Sleep 2200ms
Type "# the shell itself never got it" Enter
Type `echo "GH_TOKEN is ${#GH_TOKEN} characters here"` Enter
Sleep 1800ms
Type "tok list" Enter
Sleep 2200ms
Type "# every access is audited" Enter
Type "tok audit" Enter
Sleep 3500ms
