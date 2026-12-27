#ifndef WL_ECHO_H
#define WL_ECHO_H
#include "connection.h"
struct wl_reply wl_echo(void *context, const struct wl_head *head, const struct wl_body *body,
                        struct wl_bytes content);
#endif
