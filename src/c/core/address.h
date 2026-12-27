#ifndef WL_ADDRESS_H
#define WL_ADDRESS_H
#include <netinet/in.h>
#include <stdbool.h>
#include <stdint.h>
#include <string.h>

union wl_inet {
    struct sockaddr sa;
    struct sockaddr_in v4;
    struct sockaddr_in6 v6;
};

/* Keys compare opaque network bytes, so no host-order conversion is needed. */
struct wl_address {
    bool v6;
    uint64_t bits;
};

static inline struct wl_address wl_address(const union wl_inet *peer)
{
    struct wl_address key = {0};
    if (peer->sa.sa_family == AF_INET) {
        key.bits = peer->v4.sin_addr.s_addr;
    } else if (IN6_IS_ADDR_V4MAPPED(&peer->v6.sin6_addr)) {
        uint32_t v4;
        memcpy(&v4, peer->v6.sin6_addr.s6_addr + 12, sizeof v4);
        key.bits = v4;
    } else {
        key.v6 = true;
        memcpy(&key.bits, peer->v6.sin6_addr.s6_addr, sizeof key.bits);
    }
    return key;
}

static inline bool wl_same_address(struct wl_address a, struct wl_address b)
{
    return a.v6 == b.v6 && a.bits == b.bits;
}
#endif
