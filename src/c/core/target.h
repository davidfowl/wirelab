#ifndef WL_TARGET_H
#define WL_TARGET_H

#include "framing.h"

enum wl_form { WL_ORIGIN, WL_ABSOLUTE, WL_STAR, WL_AUTHORITY };

struct wl_target {
    enum wl_form form;
    struct wl_span authority, path, query;
    bool https;
};

bool wl_authority(struct wl_cursor c, bool require_port);

/* Call after the request line. A zero-length absolute path routes as /.
 * Apply https refusal (421) only after other admission checks. CONNECT
 * requires separate listener authorization even for valid authority form. */
unsigned wl_target_parse(const struct wl_section *s, const struct wl_plan *plan,
                         struct wl_target *out);

#endif
