/* Standalone loopback consumer. No conformance or benchmark routes. */
#include "echo.h"
#include "listener.h"
#include <arpa/inet.h>
#include <stdlib.h>

int main(int argc, char **argv)
{
    if (argc != 2 && argc != 3) return 2;
    char *end;
    long port = strtol(argv[1], &end, 10);
    if (*end || port < 1 || port > 65535) return 2;
    struct wl_settings settings = wl_settings(wl_echo);
    if (argc == 3) {
        long limit = strtol(argv[2], &end, 10);
        if (end == argv[2] || *end || limit < 0 || limit > 65535) return 2;
        settings.per_address = (unsigned)limit;
    }
    struct sockaddr_in addr = {.sin_family = AF_INET, .sin_port = htons((uint16_t)port),
                               .sin_addr.s_addr = htonl(INADDR_LOOPBACK)};
    struct wl_listener *listener = wl_bind(settings, addr);
    if (!listener) return 1;
    int result = wl_serve(listener);
    wl_destroy(listener);
    return result ? 1 : 0;
}
