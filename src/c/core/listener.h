#ifndef WL_LISTENER_H
#define WL_LISTENER_H
#include "connection.h"
#include <netinet/in.h>

struct wl_listener;
struct wl_upload;
/* A read returns decoded bytes, zero at message end or -1 on sticky failure.
 * Positive capacity required. The upload is valid only during the callback. */
int wl_read(struct wl_upload *upload, uint8_t *buffer, size_t capacity);
typedef struct wl_reply (*wl_pull_handler)(void *context, const struct wl_head *head,
                                           struct wl_upload *upload, const struct wl_body *body);

struct wl_settings {
    struct wl_config http;
    unsigned workers, slots, per_address;
    size_t body_budget;
    unsigned grace_ms;
    wl_pull_handler pull;
};

struct wl_settings wl_settings(wl_handler handler);
/* Bind before serving. A zero port asks the kernel to choose one. */
struct wl_listener *wl_bind(struct wl_settings settings, struct sockaddr_in address);
/* IPv6 listeners inherit the system IPV6_V6ONLY default. */
struct wl_listener *wl_bind6(struct wl_settings settings, struct sockaddr_in6 address);
uint16_t wl_port(const struct wl_listener *listener);
/* Serve once. Stop is thread safe. Destroy only after serve has returned. */
/* Returns 0 when drained, 1 on grace expiry, -1 on listener failure.
 * Long-running handlers must cooperate by checking wl_cancelled. */
bool wl_cancelled(const struct wl_listener *listener);
int wl_serve(struct wl_listener *listener);
void wl_stop(struct wl_listener *listener);
void wl_destroy(struct wl_listener *listener);
#endif
