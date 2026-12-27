#ifndef WL_FIELD_H
#define WL_FIELD_H

#include "syntax.h"

/* Use only with spans returned by the section syntax pass. */
static inline struct wl_cursor wl_view(const struct wl_section *s, struct wl_span span)
{
    if (span.start > WL_SECTION || span.len > WL_SECTION - span.start)
        return (struct wl_cursor){s->bytes, 0, 0};
    return (struct wl_cursor){s->bytes, span.start + span.len, span.start};
}

static inline uint8_t wl_lower(uint8_t b)
{
    return b >= 'A' && b <= 'Z' ? b + ('a' - 'A') : b;
}

static inline bool wl_matches(struct wl_cursor c, const char *lower)
{
    uint8_t b;
    while (wl_stored(&c, &b)) {
        if (!*lower || wl_lower(b) != (uint8_t)*lower++) return false;
    }
    return *lower == 0;
}

static inline struct wl_cursor wl_trim(struct wl_cursor c)
{
    size_t begin = c.n, end = c.n;
    uint8_t b;
    while (wl_stored(&c, &b)) {
        if (b == ' ' || b == '\t') continue;
        if (begin == c.n) begin = c.pos - 1;
        end = c.pos;
    }
    return (struct wl_cursor){c.data, end, begin};
}

#endif
