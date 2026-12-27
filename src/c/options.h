#ifndef WL_OPTIONS_H
#define WL_OPTIONS_H

#include "syntax.h"

enum wl_list { WL_CONNECTION, WL_EXPECT, WL_TE, WL_UPGRADE, WL_LISTS };

struct wl_options {
    bool close, upgrade, te, trailers, authorization, proxy_authorization;
    unsigned invitation;
    unsigned empty[WL_LISTS];
};

unsigned wl_codings(struct wl_cursor value, bool *unsupported);
bool wl_option_field(struct wl_options *options, struct wl_cursor name,
                     struct wl_cursor value, bool legacy);

#endif
