#ifndef WL_HEAD_H
#define WL_HEAD_H

#include "target.h"
#include "options.h"

struct wl_head {
    struct wl_section section;
    struct wl_plan plan;
    struct wl_target target;
    struct wl_options options;
    unsigned transfer, length_kind;
    bool unsupported;
};

/* Zero initialize per request. Resume only on WL_MORE. Returns WL_COMPLETE
 * at the body boundary, or an HTTP error status requiring closure. Apply
 * endpoint policy, configured body limit and HTTPS refusal before a grant. */
unsigned wl_head_read(struct wl_head *h, struct wl_cursor *input);

#endif
