/* Port. Each reply repeats the target and the authority that its handler saw.
 * Public API only. */
#include "listener.h"
#include <arpa/inet.h>
#include <stdio.h>
#include <stdlib.h>

static struct wl_reply handle(void *context, const struct wl_head *head,
                              const struct wl_body *body, struct wl_bytes content)
{
    (void)context; (void)body; (void)content;
    /* The reply is written after the handler returns, on the same worker. */
    static _Thread_local uint8_t text[1024];
    struct wl_span path = head->target.path, host = head->target.authority;
    int n = snprintf((char *)text, sizeof text, "%.*s %.*s",
                     (int)path.len, (const char *)head->section.bytes + path.start,
                     (int)host.len, (const char *)head->section.bytes + host.start);
    if (n < 0 || (size_t)n >= sizeof text) return (struct wl_reply){.status = 500};
    return (struct wl_reply){.status = 200, .content = {text, (size_t)n}};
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
