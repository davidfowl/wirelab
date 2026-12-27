#include "address.h"
#include "listener.h"
#include "echo.h"
#include <arpa/inet.h>
#include <assert.h>
#include <pthread.h>
#include <stdio.h>
#include <unistd.h>

static struct wl_address key(const char *address)
{
    union wl_inet peer = {.v6.sin6_family = AF_INET6};
    assert(inet_pton(AF_INET6, address, &peer.v6.sin6_addr) == 1);
    return wl_address(&peer);
}

static void *serve(void *arg)
{
    assert(wl_serve(arg) == 0);
    return NULL;
}

static int dial(struct sockaddr_in6 *addr)
{
    int fd = socket(AF_INET6, SOCK_STREAM, 0);
    assert(fd >= 0);
    assert(!connect(fd, (const struct sockaddr *)addr, sizeof *addr));
    return fd;
}

static void status(int fd, const char *expected)
{
    char prefix[13];
    assert(recv(fd, prefix, sizeof prefix, MSG_WAITALL) == (ssize_t)sizeof prefix);
    assert(!memcmp(prefix, expected, sizeof prefix));
}

int main(void)
{
    union wl_inet peer = {.v4.sin_family = AF_INET};
    assert(inet_pton(AF_INET, "127.0.0.1", &peer.v4.sin_addr) == 1);
    assert(wl_same_address(wl_address(&peer), key("::ffff:127.0.0.1")));
    assert(!wl_same_address(wl_address(&peer), key("::ffff:127.0.0.2")));
    assert(wl_same_address(key("2001:db8:1:2::"), key("2001:db8:1:2:ffff::1")));
    assert(!wl_same_address(key("2001:db8:1:2::"), key("2001:db8:1:3::")));
    assert(!wl_same_address(key("::ffff:0.0.0.0"), key("::1")));

    alarm(10);
    struct sockaddr_in6 addr = {.sin6_family = AF_INET6, .sin6_addr = IN6ADDR_LOOPBACK_INIT};
    struct wl_settings cfg = wl_settings(wl_echo);
    cfg.per_address = 1;
    struct wl_listener *listener = wl_bind6(cfg, addr);
    assert(listener);
    addr.sin6_port = htons(wl_port(listener));
    pthread_t thread;
    assert(!pthread_create(&thread, NULL, serve, listener));
    int first = dial(&addr);
    static const char get[] = "GET / HTTP/1.1\r\nHost: [::1]\r\n\r\n";
    assert(send(first, get, sizeof get - 1, 0) == (ssize_t)sizeof get - 1);
    status(first, "HTTP/1.1 200 ");
    int second = dial(&addr);
    status(second, "HTTP/1.1 503 ");
    close(second);
    close(first);
    wl_stop(listener);
    assert(!pthread_join(thread, NULL));
    wl_destroy(listener);
    puts("IPv4 mapping, IPv6 /64 and live loopback admission passed");
}
