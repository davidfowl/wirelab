/* Serial loopback driver for the connection stage only. */
#define _POSIX_C_SOURCE 200809L
#include "echo.h"
#include <arpa/inet.h>
#include <errno.h>
#include <limits.h>
#include <poll.h>
#include <stdlib.h>
#include <sys/socket.h>
#include <time.h>
#include <unistd.h>

static uint64_t now(void)
{
    struct timespec t;
    if (clock_gettime(CLOCK_MONOTONIC, &t)) abort();
    return 1000u * (uint64_t)t.tv_sec + t.tv_nsec / 1000000;
}

static bool ready(int fd, short event, uint64_t deadline)
{
    struct pollfd p = {.fd = fd, .events = event};
    for (;;) {
        uint64_t start = now();
        if (start >= deadline) return false;
        int ms = deadline - start > INT_MAX ? INT_MAX : (int)(deadline - start);
        int result = poll(&p, 1, ms);
        if (result < 0 && errno == EINTR) continue;
        return result > 0 && now() < deadline;
    }
}

static void serve(int fd)
{
    struct wl_connection c;
    if (!wl_open(&c, wl_defaults(wl_echo), now())) return;
    uint8_t buffer[WL_BLOCK];
    struct wl_cursor input = {buffer, 0, 0};
    bool eof = false;
    for (;;) {
        enum wl_io io = wl_drive(&c, &input, eof, now());
        if (io == WL_DROP) break;
        if (io == WL_FINISH) {
            uint64_t deadline = now() + 100;
            if (!shutdown(fd, SHUT_WR))
                while (ready(fd, POLLIN, deadline) &&
                       recv(fd, buffer, sizeof buffer, MSG_DONTWAIT) > 0) {}
            break;
        }
        if (!ready(fd, io == WL_READ ? POLLIN : POLLOUT, c.deadline)) break;
        if (io == WL_READ) {
            ssize_t n = recv(fd, buffer, sizeof buffer, MSG_DONTWAIT);
            if (n < 0 && (errno == EINTR || errno == EAGAIN)) continue;
            if (n < 0) break;
            input = (struct wl_cursor){buffer, (size_t)n, 0};
            eof = !n;
        } else {
            ssize_t n = send(fd, c.output.data, c.output.len, MSG_NOSIGNAL | MSG_DONTWAIT);
            if (n < 0 && (errno == EINTR || errno == EAGAIN)) continue;
            if (n <= 0 || !wl_written(&c, (size_t)n, now())) break;
        }
    }
    wl_dispose(&c);
}

int main(int argc, char **argv)
{
    if (argc != 2) return 2;
    char *end;
    long port = strtol(argv[1], &end, 10);
    if (*end || port < 1 || port > 65535) return 2;
    int fd = socket(AF_INET, SOCK_STREAM, 0);
    struct sockaddr_in addr = {.sin_family = AF_INET, .sin_port = htons((uint16_t)port),
                               .sin_addr.s_addr = htonl(INADDR_LOOPBACK)};
    int one = 1;
    if (fd < 0 || setsockopt(fd, SOL_SOCKET, SO_REUSEADDR, &one, sizeof one) ||
        bind(fd, (void *)&addr, sizeof addr) || listen(fd, 32)) return 1;
    for (;;) {
        int client = accept(fd, NULL, NULL);
        if (client < 0 && errno == EINTR) continue;
        if (client < 0) return 1;
        serve(client);
        close(client);
    }
}
