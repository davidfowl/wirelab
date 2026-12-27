#ifndef WL_FRAMING_H
#define WL_FRAMING_H

#include "syntax.h"
#include "policy.h"

enum { WL_BODY_LIMIT = 16 * 1024 * 1024 };

struct wl_plan {
    struct wl_start request;
    enum wl_mode mode;
    size_t length;
    struct wl_span host;
};

/* Structural completion is a prerequisite. Success establishes the framing
 * plan only. Authority, target, and other admission rules are independent. */
unsigned wl_framing(const struct wl_section *s, struct wl_plan *plan);

#endif
