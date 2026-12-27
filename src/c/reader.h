#ifndef WL_READER_H
#define WL_READER_H

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

enum { WL_LINE = 8192, WL_SECTION = 65536, WL_FIELDS = 100 };

/* A cursor borrows n bytes. Its owner keeps the backing memory stable. */
struct wl_cursor {
    const uint8_t *data;
    size_t n, pos;
};

static inline bool wl_take(struct wl_cursor *c, uint8_t *out)
{
    if (c->pos >= c->n) {
        *out = 0;
        return false;
    }
    *out = c->data[c->pos++];
    return true;
}

/* A cursor over a saved line also has the section's physical bound.
 * The transport cursor can span larger buffers and multiple requests. */
static inline bool wl_stored(struct wl_cursor *c, uint8_t *out)
{
    if (c->pos >= WL_SECTION) {
        *out = 0;
        return false;
    }
    return wl_take(c, out);
}

struct wl_span { size_t start, len; };

/* Zero initialize once per section. The scanner owns its copy of the bytes.
 * Only WL_COMPLETE exposes a complete set of spans. No semantic validation
 * or permission to dispatch is implied by structural completion. */
struct wl_section {
    uint8_t bytes[WL_SECTION];
    struct wl_span lines[WL_FIELDS + 1];
    size_t used, start, count;
    bool cr, trailers, skipped;
    uint8_t excess;
};

enum wl_scan {
    WL_MORE, WL_COMPLETE, WL_LINE_READY, WL_LONG_START, WL_BAD = 400, WL_TOO_MANY = 431
};

/* Yield each nonempty line once for early semantic checks. */
enum wl_scan wl_scan_line(struct wl_section *s, struct wl_cursor *input);

/* Resume only on WL_MORE. On every return, input.pos names the first byte
 * not consumed in this call's buffer, including any pipelined suffix. */
enum wl_scan wl_scan_section(struct wl_section *s, struct wl_cursor *input);

#endif
