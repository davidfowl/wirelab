#include "reader.h"
#include "policy.h"

/* One transition has no loops. Keep the cursor and section bounds local
 * so the proof can use an arbitrary position instead of unrolling 64 KiB. */
static enum wl_scan advance(struct wl_section *s, uint8_t b)
{
    if (s->used >= WL_SECTION) return WL_TOO_MANY;
    if (s->start > s->used) return WL_BAD;
    size_t len = s->used - s->start;
    unsigned action = wl_line_table[2u * b + s->cr];
    if (action == 0) return WL_BAD;
    if (action == 1 && len >= WL_LINE) {
        s->excess = b;
        return !s->trailers && !s->count ? WL_LONG_START : WL_BAD;
    }

    s->bytes[s->used++] = b;
    s->cr = action == 2;
    if (action == 3) {
        if (len == 0) return WL_BAD;
        if (len == 1) {
            if (s->trailers || s->count) return WL_COMPLETE;
            if (s->skipped) return WL_BAD;
            s->skipped = true;
            s->used = s->start = 0;
            return WL_MORE;
        }
        if (s->count >= WL_FIELDS + (size_t)!s->trailers) return WL_TOO_MANY;
        s->lines[s->count++] = (struct wl_span){s->start, len - 1};
        s->start = s->used;
    }
    return s->used == WL_SECTION ? WL_TOO_MANY : WL_MORE;
}

enum wl_scan wl_scan_line(struct wl_section *s, struct wl_cursor *input)
{
    uint8_t b;
    while (wl_take(input, &b)) {
        enum wl_scan result = advance(s, b);
        if (result != WL_MORE) return result;
        if (s->used && s->start == s->used) return WL_LINE_READY;
    }
    return WL_MORE;
}

enum wl_scan wl_scan_section(struct wl_section *s, struct wl_cursor *input)
{
    enum wl_scan result;
    do {
        result = wl_scan_line(s, input);
    } while (result == WL_LINE_READY);
    return result;
}
