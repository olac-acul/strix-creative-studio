
/* ======================================================================
 * iris-cockpit: Kitty images inside tmux, with Unicode placeholders.
 *
 * Appended to terminals.c by patch-iris.sh. Inside tmux, the image is
 * transmitted once (wrapped in tmux's passthrough sequence, quiet mode q=2)
 * as a virtual placement (U=1), then drawn by printing the placeholder
 * character U+10EEEE with the image id in the foreground colour. tmux sees
 * ordinary text: the picture scrolls, survives window switches and redraws,
 * and stays in the scrollback. Needs Kitty >= 0.28 or Ghostty, and
 * "set -g allow-passthrough on" in tmux.
 *
 * Cell size in pixels: IRIS_CELL_SIZE=WxH (set by the cockpit from tmux's
 * #{client_cell_width}x#{client_cell_height}), else TIOCGWINSZ, else 10x20.
 * ====================================================================== */

#include <sys/ioctl.h>
#include <time.h>

/* Row/column diacritics, from kitty's gen/rowcolumn-diacritics.txt (first 256). */
static const unsigned int iris_tk_diacritics[256] = {
    0x0305, 0x030D, 0x030E, 0x0310, 0x0312, 0x033D, 0x033E, 0x033F,
    0x0346, 0x034A, 0x034B, 0x034C, 0x0350, 0x0351, 0x0352, 0x0357,
    0x035B, 0x0363, 0x0364, 0x0365, 0x0366, 0x0367, 0x0368, 0x0369,
    0x036A, 0x036B, 0x036C, 0x036D, 0x036E, 0x036F, 0x0483, 0x0484,
    0x0485, 0x0486, 0x0487, 0x0592, 0x0593, 0x0594, 0x0595, 0x0597,
    0x0598, 0x0599, 0x059C, 0x059D, 0x059E, 0x059F, 0x05A0, 0x05A1,
    0x05A8, 0x05A9, 0x05AB, 0x05AC, 0x05AF, 0x05C4, 0x0610, 0x0611,
    0x0612, 0x0613, 0x0614, 0x0615, 0x0616, 0x0617, 0x0657, 0x0658,
    0x0659, 0x065A, 0x065B, 0x065D, 0x065E, 0x06D6, 0x06D7, 0x06D8,
    0x06D9, 0x06DA, 0x06DB, 0x06DC, 0x06DF, 0x06E0, 0x06E1, 0x06E2,
    0x06E4, 0x06E7, 0x06E8, 0x06EB, 0x06EC, 0x0730, 0x0732, 0x0733,
    0x0735, 0x0736, 0x073A, 0x073D, 0x073F, 0x0740, 0x0741, 0x0743,
    0x0745, 0x0747, 0x0749, 0x074A, 0x07EB, 0x07EC, 0x07ED, 0x07EE,
    0x07EF, 0x07F0, 0x07F1, 0x07F3, 0x0816, 0x0817, 0x0818, 0x0819,
    0x081B, 0x081C, 0x081D, 0x081E, 0x081F, 0x0820, 0x0821, 0x0822,
    0x0823, 0x0825, 0x0826, 0x0827, 0x0829, 0x082A, 0x082B, 0x082C,
    0x082D, 0x0951, 0x0953, 0x0954, 0x0F82, 0x0F83, 0x0F86, 0x0F87,
    0x135D, 0x135E, 0x135F, 0x17DD, 0x193A, 0x1A17, 0x1A75, 0x1A76,
    0x1A77, 0x1A78, 0x1A79, 0x1A7A, 0x1A7B, 0x1A7C, 0x1B6B, 0x1B6D,
    0x1B6E, 0x1B6F, 0x1B70, 0x1B71, 0x1B72, 0x1B73, 0x1CD0, 0x1CD1,
    0x1CD2, 0x1CDA, 0x1CDB, 0x1CE0, 0x1DC0, 0x1DC1, 0x1DC3, 0x1DC4,
    0x1DC5, 0x1DC6, 0x1DC7, 0x1DC8, 0x1DC9, 0x1DCB, 0x1DCC, 0x1DD1,
    0x1DD2, 0x1DD3, 0x1DD4, 0x1DD5, 0x1DD6, 0x1DD7, 0x1DD8, 0x1DD9,
    0x1DDA, 0x1DDB, 0x1DDC, 0x1DDD, 0x1DDE, 0x1DDF, 0x1DE0, 0x1DE1,
    0x1DE2, 0x1DE3, 0x1DE4, 0x1DE5, 0x1DE6, 0x1DFE, 0x20D0, 0x20D1,
    0x20D4, 0x20D5, 0x20D6, 0x20D7, 0x20DB, 0x20DC, 0x20E1, 0x20E7,
    0x20E9, 0x20F0, 0x2CEF, 0x2CF0, 0x2CF1, 0x2DE0, 0x2DE1, 0x2DE2,
    0x2DE3, 0x2DE4, 0x2DE5, 0x2DE6, 0x2DE7, 0x2DE8, 0x2DE9, 0x2DEA,
    0x2DEB, 0x2DEC, 0x2DED, 0x2DEE, 0x2DEF, 0x2DF0, 0x2DF1, 0x2DF2,
    0x2DF3, 0x2DF4, 0x2DF5, 0x2DF6, 0x2DF7, 0x2DF8, 0x2DF9, 0x2DFA,
    0x2DFB, 0x2DFC, 0x2DFD, 0x2DFE, 0x2DFF, 0xA66F, 0xA67C, 0xA67D,
    0xA6F0, 0xA6F1, 0xA8E0, 0xA8E1, 0xA8E2, 0xA8E3, 0xA8E4, 0xA8E5,
};

static void iris_tk_put_utf8(unsigned int cp) {
    char b[4];
    int n;
    if (cp < 0x80) { b[0] = cp; n = 1; }
    else if (cp < 0x800) { b[0] = 0xC0 | (cp >> 6); b[1] = 0x80 | (cp & 0x3F); n = 2; }
    else if (cp < 0x10000) {
        b[0] = 0xE0 | (cp >> 12); b[1] = 0x80 | ((cp >> 6) & 0x3F);
        b[2] = 0x80 | (cp & 0x3F); n = 3;
    } else {
        b[0] = 0xF0 | (cp >> 18); b[1] = 0x80 | ((cp >> 12) & 0x3F);
        b[2] = 0x80 | ((cp >> 6) & 0x3F); b[3] = 0x80 | (cp & 0x3F); n = 4;
    }
    fwrite(b, 1, n, stdout);
}

static void iris_tk_cell_size(int *cw, int *ch, int *cols, int *rows) {
    struct winsize ws;
    *cw = 0; *ch = 0; *cols = 80; *rows = 24;
    if (ioctl(STDOUT_FILENO, TIOCGWINSZ, &ws) == 0 && ws.ws_col > 0 && ws.ws_row > 0) {
        *cols = ws.ws_col;
        *rows = ws.ws_row;
        if (ws.ws_xpixel > 0 && ws.ws_ypixel > 0) {
            *cw = ws.ws_xpixel / ws.ws_col;
            *ch = ws.ws_ypixel / ws.ws_row;
        }
    }
    const char *env = getenv("IRIS_CELL_SIZE");
    int w = 0, h = 0;
    if (env && sscanf(env, "%dx%d", &w, &h) == 2 && w >= 2 && w <= 200 && h >= 2 && h <= 400) {
        *cw = w;
        *ch = h;
    }
    if (*cw <= 0 || *ch <= 0) { *cw = 10; *ch = 20; }
}

static int iris_tmux_kitty_send(const unsigned char *data, size_t size,
                                int format, int width, int height) {
    if (width <= 0 || height <= 0) return -1;

    int cw, ch, term_cols, term_rows;
    iris_tk_cell_size(&cw, &ch, &term_cols, &term_rows);

    /* Size in cells: like upstream (pixels * zoom), but within the window. */
    double pw = (double)width * terminal_zoom, ph = (double)height * terminal_zoom;
    int max_cols = term_cols > 1 ? term_cols - 1 : 1;
    int max_rows = term_rows > 3 ? term_rows - 2 : 1;
    if (max_rows > 256) max_rows = 256;
    double cols = pw / cw, rows = ph / ch;
    if (cols > max_cols) { rows *= max_cols / cols; cols = max_cols; }
    if (rows > max_rows) { cols *= max_rows / rows; rows = max_rows; }
    int c = (int)(cols + 0.5), r = (int)(rows + 0.5);
    if (c < 1) c = 1;
    if (r < 1) r = 1;

    /* Image id: low byte in the 256-colour foreground (16..255, so tmux
     * doesn't turn it into a basic ANSI colour), high byte as third diacritic. */
    struct timespec ts;
    clock_gettime(CLOCK_REALTIME, &ts);
    srand((unsigned)(ts.tv_nsec ^ ts.tv_sec ^ (getpid() << 16)));
    unsigned int lo = 16 + rand() % 240, hi = 1 + rand() % 255;
    unsigned int id = (hi << 24) | lo;

    size_t b64_len;
    char *b64 = base64_encode(data, size, &b64_len);
    if (!b64) return -1;

    const size_t chunk_size = 4096;
    size_t off = 0;
    int first = 1;
    while (off < b64_len || first) {
        size_t n = b64_len - off < chunk_size ? b64_len - off : chunk_size;
        int more = off + n < b64_len;
        fputs("\033Ptmux;\033\033_G", stdout);
        if (first) {
            if (format == 100)
                printf("a=T,U=1,q=2,i=%u,f=100,c=%d,r=%d,m=%d;", id, c, r, more);
            else
                printf("a=T,U=1,q=2,i=%u,f=%d,s=%d,v=%d,c=%d,r=%d,m=%d;",
                       id, format, width, height, c, r, more);
            first = 0;
        } else {
            printf("m=%d;", more);
        }
        fwrite(b64 + off, 1, n, stdout);
        fputs("\033\033\\\033\\", stdout);
        off += n;
    }
    free(b64);

    /* Placeholders: the first cell of each row carries row, column 0 and the
     * id's high byte; the following cells inherit them. */
    for (int y = 0; y < r; y++) {
        printf("\033[38;5;%um", lo);
        iris_tk_put_utf8(0x10EEEE);
        iris_tk_put_utf8(iris_tk_diacritics[y]);
        iris_tk_put_utf8(iris_tk_diacritics[0]);
        iris_tk_put_utf8(iris_tk_diacritics[hi]);
        for (int x = 1; x < c; x++) iris_tk_put_utf8(0x10EEEE);
        fputs("\033[39m", stdout);
        if (y < r - 1) fputs("\n", stdout);
    }
    fflush(stdout);
    return 0;
}
