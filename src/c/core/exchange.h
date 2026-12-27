#ifndef WL_EXCHANGE_H
#define WL_EXCHANGE_H

#include "head.h"
#include "body.h"

enum wl_next { WL_CLOSE, WL_REUSE, WL_HANDOVER };

/* The application supplies an allowed local CONNECT authority or an
 * Upgrade protocol. Names ignore ASCII case, versions match exactly.
 * A null choice disables that transition. */
struct wl_selection {
    const char *authority;
    const char *protocol;
};

struct wl_exchange {
    size_t remaining;  /* includes this request */
    bool closing, peer_closed;
    bool eligible, accepted, written, flushed;
};

bool wl_can_switch(const struct wl_head *h, const struct wl_exchange *x,
                   struct wl_selection selection);
enum wl_next wl_after_reply(const struct wl_head *h, const struct wl_body *body,
                            const struct wl_exchange *x);

#endif
