#!/bin/sh
# Local changes to Iris, applied before compiling.
#
# Every patch is optional: if Iris's code changes and a patch no longer
# applies, the build carries on and Iris behaves like upstream.
#
# Usage: patch-iris.sh [source dir]   (default /opt/iris)
set -e
PATCH_DIR=$(cd "$(dirname "$0")" && pwd)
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
# tmux-placeholders: inside tmux (TMUX set) Kitty images are sent in tmux's
# passthrough sequence and drawn with Unicode placeholders (U+10EEEE), which
# tmux treats as text: pictures scroll, survive redraws and stay in the
# scrollback. Code in iris-tmux-kitty.c, appended to terminals.c. tmux needs
# "set -g allow-passthrough on"; the cockpit sets TERM to the terminal tmux is
# attached to (#{client_termname}) and IRIS_CELL_SIZE to its cell size.
# --------------------------------------------------------------------------
if grep -q -F 'iris_tmux_kitty_send' terminals.c; then
    echo "patch tmux-placeholders: already applied"
elif [ -f "$PATCH_DIR/iris-tmux-kitty.c" ] \
   && [ "$(grep -c -F 'int format, int width, int height) {' terminals.c)" = 1 ] \
   && grep -q -F 'static char *base64_encode(const unsigned char *data, size_t len, size_t *out_len)' terminals.c \
   && grep -q -F 'static int terminal_zoom' terminals.c \
   && grep -q -F '#include <unistd.h>' terminals.c; then
    awk '
        { print }
        $0 == "#include <unistd.h>" {
            print ""
            print "/* iris-cockpit: Kitty images inside tmux (see the end of this file) */"
            print "static int iris_in_tmux(void) {"
            print "    const char *t = getenv(\"TMUX\");"
            print "    return t && *t;"
            print "}"
            print "static int iris_tmux_kitty_send(const unsigned char *data, size_t size,"
            print "                                int format, int width, int height);"
        }
        index($0, "int format, int width, int height) {") {
            print "    if (iris_in_tmux()) return iris_tmux_kitty_send(data, size, format, width, height);"
        }
    ' terminals.c > terminals.c.new
    cat "$PATCH_DIR/iris-tmux-kitty.c" >> terminals.c.new
    mv terminals.c.new terminals.c
    echo "patch tmux-placeholders: applied"
else
    echo "WARNING patch tmux-placeholders: Iris code changed, not applied (no images inside tmux)"
fi
