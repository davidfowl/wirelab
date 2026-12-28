/* Port. Each reply says when the handler ran, in ns on CLOCK_MONOTONIC, and
 * repeats the method, the target and the body that it saw. Public API only. */
#define _POSIX_C_SOURCE 200809L
#include "listener.h"
#include <arpa/inet.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

static struct wl_reply handle(void *context, const struct wl_head *head,
                              const struct wl_body *body, struct wl_bytes content)
{
    (void)context; (void)body;
    /* The reply is written after the handler returns, on the same worker. */
    static _Thread_local uint8_t text[4096];
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    struct wl_span method = head->plan.request.method, path = head->target.path;
    int n = snprintf((char *)text, sizeof text, "%lld %.*s %.*s ",
                     (long long)t.tv_sec * 1000000000LL + t.tv_nsec,
                     (int)method.len, (const char *)head->section.bytes + method.start,
                     (int)path.len, (const char *)head->section.bytes + path.start);
    if (n < 0 || (size_t)n + content.len > sizeof text) return (struct wl_reply){.status = 500};
    if (content.len) memcpy(text + n, content.data, content.len);
    return (struct wl_reply){.status = 200, .content = {text, (size_t)n + content.len}};
}

int main(int argc, char **argv)
{
    if (argc != 2) return 2;
    struct sockaddr_in addr = {.sin_family = AF_INET, .sin_port = htons((uint16_t)atoi(argv[1])),
                               .sin_addr.s_addr = htonl(INADDR_LOOPBACK)};
    struct wl_listener *listener = wl_bind(wl_settings(handle), addr);
    if (!listener) return 1;
    int result = wl_serve(listener);
    wl_destroy(listener);
    return result ? 1 : 0;
}
