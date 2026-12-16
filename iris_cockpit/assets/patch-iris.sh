#!/bin/sh
# Local changes to Iris, applied before compiling.
#
# Every patch is optional: if Iris's code changes and a patch no longer
# applies, the build carries on and Iris behaves like upstream.
#
# Usage: patch-iris.sh [source dir]   (default /opt/iris)
set -e
cd "${1:-/opt/iris}"

# --------------------------------------------------------------------------
# cli-size: the interactive session starts at the size given in
# IRIS_CLI_WIDTH / IRIS_CLI_HEIGHT. Upstream always starts at 256x256 and
# ignores -W/-H. Values outside 64..4096 are ignored; rounded down to 16.
# --------------------------------------------------------------------------
if grep -q 'state.width = CLI_DEFAULT_WIDTH;' iris_cli.c \
   && grep -q 'state.height = CLI_DEFAULT_HEIGHT;' iris_cli.c \
   && grep -q '^int iris_cli_run(' iris_cli.c; then
    awk '
        /^int iris_cli_run\(/ {
            print "/* iris-cockpit: starting size of the interactive session */"
            print "static int cli_env_size(const char *name, int def) {"
            print "    const char *v = getenv(name);"
            print "    int n = v ? atoi(v) : 0;"
            print "    return (n >= 64 && n <= 4096) ? (n / 16) * 16 : def;"
            print "}"
            print ""
        }
        { print }
    ' iris_cli.c > iris_cli.c.new && mv iris_cli.c.new iris_cli.c
    sed -i \
        -e 's|state.width = CLI_DEFAULT_WIDTH;|state.width = cli_env_size("IRIS_CLI_WIDTH", CLI_DEFAULT_WIDTH);|' \
        -e 's|state.height = CLI_DEFAULT_HEIGHT;|state.height = cli_env_size("IRIS_CLI_HEIGHT", CLI_DEFAULT_HEIGHT);|' \
        iris_cli.c
    echo "patch cli-size: applied"
else
    echo "WARNING patch cli-size: Iris code changed, not applied (interactive session starts at 256x256)"
fi

# --------------------------------------------------------------------------
# tmux-passthrough: inside tmux (TMUX set) the Kitty graphics escape codes are
# wrapped in tmux's passthrough sequence (ESC P tmux; ... ESC \, with every
# ESC doubled), so they reach the real terminal. tmux needs
# "set -g allow-passthrough on". The cockpit also sets TERM to the terminal
# tmux is attached to (#{client_termname}), so Iris recognizes Kitty.
# --------------------------------------------------------------------------
if grep -q -F 'iris_in_tmux' terminals.c; then
    echo "patch tmux-passthrough: already applied"
elif [ "$(grep -c -F 'printf("\033\\");' terminals.c)" = 1 ] \
   && [ "$(grep -c -F 'if (first) {' terminals.c)" = 1 ] \
   && grep -q -F '#include <unistd.h>' terminals.c; then
    awk '
        { line = $0 }
        index(line, "if (first) {") {
            print "        if (iris_in_tmux()) fputs(\"\\033Ptmux;\\033\", stdout);"
        }
        index(line, "printf(\"\\033\\\\\");") {
            print "        if (iris_in_tmux()) fputs(\"\\033\", stdout);"
            print line
            print "        if (iris_in_tmux()) fputs(\"\\033\\\\\", stdout);"
            next
        }
        { print }
        line == "#include <unistd.h>" {
            print ""
            print "/* iris-cockpit: inside tmux, wrap graphics in the passthrough sequence */"
            print "static int iris_in_tmux(void) {"
            print "    const char *t = getenv(\"TMUX\");"
            print "    return t && *t;"
            print "}"
        }
    ' terminals.c > terminals.c.new && mv terminals.c.new terminals.c
    echo "patch tmux-passthrough: applied"
else
    echo "WARNING patch tmux-passthrough: Iris code changed, not applied (no images inside tmux)"
fi
