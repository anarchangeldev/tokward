#!/bin/sh
# Install tokward (the `tok` command) with uv, then run `tok setup`.
#
#   sh install.sh            # asks before each setup step
#   sh install.sh --yes      # accepts every setup step (arguments go to `tok setup`)
#
# TOKWARD_SOURCE overrides where uv installs from: another git URL or a local checkout path.
# This script never downloads or runs a foreign installer itself.
set -eu

if [ "$(uname -s)" != "Darwin" ]; then
    echo "tokward v1 supports macOS only; Linux and Windows are on the roadmap:" >&2
    echo "  Linux and Windows support is planned." >&2
    exit 1
fi

if ! command -v uv >/dev/null 2>&1; then
    if command -v brew >/dev/null 2>&1; then
        echo "uv not found; installing it with Homebrew"
        brew install uv
        if ! command -v uv >/dev/null 2>&1; then
            echo "Homebrew installed uv, but uv is still not on PATH (is Homebrew's bin" >&2
            echo "directory, e.g. /opt/homebrew/bin, on your PATH?). Fix PATH and run this script again." >&2
            exit 1
        fi
    else
        echo "tokward needs uv. Install it (see https://docs.astral.sh/uv/getting-started/installation/)," >&2
        echo "then run this script again." >&2
        exit 1
    fi
fi

uv tool install --force "${TOKWARD_SOURCE:-git+https://github.com/anarchangeldev/tokward.git}"

bin_dir="$(uv tool dir --bin)"
if [ ! -x "$bin_dir/tok" ]; then
    echo "tok was not found in $bin_dir after 'uv tool install'." >&2
    exit 1
fi
path_note=""
if [ "$(command -v tok 2>/dev/null || true)" != "$bin_dir/tok" ]; then
    path_note="yes"
fi
# Run the tok just installed, also on a fresh machine whose PATH lacks uv's bin dir. This
# PATH only reaches setup (its daily job records the absolute path); no shell config is edited.
PATH="$bin_dir:$PATH"
export PATH
tok_cmd="$bin_dir/tok"

# Under 'curl ... | sh' stdin is the script: ask the questions on the terminal instead.
status=0
if [ ! -t 0 ] && (: </dev/tty) 2>/dev/null; then
    "$tok_cmd" setup "$@" </dev/tty || status=$?
else
    "$tok_cmd" setup "$@" || status=$?
fi

if [ -n "$path_note" ]; then
    echo ""
    echo "note: $bin_dir is not first on your PATH, so new shells will not find this 'tok' yet."
    echo "      Run 'uv tool update-shell', or add this line to ~/.zshrc:"
    echo "        export PATH=\"$bin_dir:\$PATH\""
    echo "      then open a new terminal."
fi
exit "$status"
