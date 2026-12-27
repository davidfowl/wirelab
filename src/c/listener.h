#ifndef WL_LISTENER_H
#define WL_LISTENER_H
#include "connection.h"
#include <netinet/in.h>

struct wl_listener;
struct wl_settings {
    struct wl_config http;
    unsigned workers, slots, per_address;
    size_t body_budget;
    unsigned grace_ms;
};

struct wl_settings wl_settings(wl_handler handler);
/* Bind before serving. A zero port asks the kernel to choose one. */
struct wl_listener *wl_bind(struct wl_settings settings, struct sockaddr_in address);
uint16_t wl_port(const struct wl_listener *listener);
/* Serve once. Stop is thread safe. Destroy only after serve has returned. */
/* Returns 0 when drained, 1 on grace expiry, -1 on listener failure.
 * Long-running handlers must cooperate by checking wl_cancelled. */
bool wl_cancelled(const struct wl_listener *listener);
int wl_serve(struct wl_listener *listener);
void wl_stop(struct wl_listener *listener);
void wl_destroy(struct wl_listener *listener);
#endif
