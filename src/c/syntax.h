#ifndef WL_SYNTAX_H
#define WL_SYNTAX_H

#include "reader.h"

struct wl_start {
    struct wl_span method, target;
    bool legacy;
};

struct wl_field {
    struct wl_span name, value;
};

/* Offsets are relative to section.bytes. Call after structural scanning.
 * The caller must still validate target form and field semantics. */
bool wl_token(uint8_t b);
unsigned wl_request_line(const struct wl_section *s, struct wl_start *start);
unsigned wl_long_status(const struct wl_section *s);
bool wl_field_line(const struct wl_section *s, size_t index, struct wl_field *field);

#endif
