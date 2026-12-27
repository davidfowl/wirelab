#ifndef WL_BODY_H
#define WL_BODY_H

#include "framing.h"

enum { WL_METADATA = 1024 * 1024, WL_BLOCK = 8192 };
enum wl_phase {
    WL_FIXED_DATA, WL_SIZE, WL_SIZE_LF, WL_CHUNK_DATA, WL_DATA_CR,
    WL_DATA_LF, WL_TRAILERS, WL_FINISHED, WL_FAILED
};

struct wl_body {
    enum wl_phase phase;
    size_t left, decoded, metadata, digits;
    unsigned error;
    struct wl_section trailers;
    struct wl_field normalized[WL_FIELDS];
};

enum wl_event { WL_INPUT, WL_PAYLOAD, WL_END, WL_ABORT };

/* Start only with an accepted plan. PAYLOAD borrows a span from input
 * until the caller releases that input. Drain events through END even
 * after the last nonempty payload. Pass eof only for clean transport EOF.
 * ABORT is terminal and body.error gives the HTTP status before commitment. */
void wl_body_begin(struct wl_body *body, const struct wl_plan *plan);
enum wl_event wl_body_read(struct wl_body *body, struct wl_cursor *input,
                           bool eof, struct wl_span *payload);
bool wl_trailer(const struct wl_body *body, size_t i, struct wl_field *field);

#endif
