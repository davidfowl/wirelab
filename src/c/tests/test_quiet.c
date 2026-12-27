/* Observe ownership between turns without adding a public inspection API. */
#include "listener.c"
#include "echo.h"
#include <assert.h>
#include <stdio.h>

static struct seat connect_pair(int *peer)
{
    int pair[2];
    assert(socketpair(AF_UNIX, SOCK_STREAM | SOCK_NONBLOCK, 0, pair) == 0);
    *peer = pair[1];
    return (struct seat){.fd = pair[0], .owned = true, .idle_since = clock_ms(), .remaining = 3};
}

static void put(int peer, const char *text)
{
    assert(send(peer, text, strlen(text), 0) == (ssize_t)strlen(text));
}

#define GET "GET / HTTP/1.1\r\nHost: x\r\n\r\n"

/* Drive the real pressure sweep with an explicit time, without relying on
 * the scheduler to wake either end of the socket on a millisecond boundary. */
static void pressure_boundary(void)
{
    struct wl_listener *l = calloc(1, sizeof *l + sizeof(struct seat));
    assert(l);
    l->settings = wl_settings(wl_echo);
    l->settings.slots = l->active = 1;
    atomic_init(&l->stop_at, 0);
    l->events = epoll_create1(EPOLL_CLOEXEC);
    l->wake = eventfd(0, EFD_NONBLOCK | EFD_CLOEXEC);
    assert(l->events >= 0 && l->wake >= 0);

    int peer;
    struct seat *seat = &l->seats[0];
    *seat = connect_pair(&peer);
    struct session *spare = NULL;
    put(peer, GET);
    assert(serve_turn(l, seat, &spare) == EPOLLIN && !seat->session);
    assert(arm(l, 0, EPOLL_CTL_ADD, EPOLLIN));
    uint64_t start = seat->idle_since;
    sweep(l, true, start + 249);
    assert(l->active == 1 && seat->idle_since == start);
    sweep(l, false, start + 250);
    assert(l->active == 1);

    /* A queued first byte prevents retirement. The peek must leave it intact. */
    put(peer, "G");
    sweep(l, true, start + 250);
    assert(l->active == 1);
    char byte;
    assert(recv(seat->fd, &byte, 1, 0) == 1 && byte == 'G');
    sweep(l, true, start + 250);
    assert(!l->active && seat->fd == -1);
    uint64_t wakes;
    assert(read(l->wake, &wakes, sizeof wakes) == sizeof wakes && wakes == 1);
    close(peer);
    close(l->wake);
    close(l->events);
    free(spare);
    free(l);
}

int main(void)
{
    pressure_boundary();
    struct wl_listener l = {.settings = wl_settings(wl_echo)};
    struct session *spare = NULL;
    int first, second;
    struct seat a = connect_pair(&first), b = connect_pair(&second);
    put(first, GET);
    assert(serve_turn(&l, &a, &spare) == EPOLLIN);
    assert(!a.session && a.remaining == 2 && spare);
    struct session *buffer = spare;
    assert(buffer->http.stage == WL_READING_HEAD);
    assert(!buffer->http.head.section.used && !buffer->http.head.section.count);
    for (size_t i = 0; i < WL_SECTION; i++) assert(!buffer->http.head.section.bytes[i]);

    /* A buffered successor keeps the same storage until the head finishes. */
    put(second, GET "GET / HTTP/1.1\r\n");
    assert(serve_turn(&l, &b, &spare) == EPOLLIN);
    assert(b.session == buffer && !spare && b.session->http.head.section.used);
    uint64_t deadline = b.session->http.deadline;
    assert(serve_turn(&l, &b, &spare) == EPOLLIN);
    assert(b.session == buffer && b.session->http.deadline == deadline);

    put(first, GET);
    assert(serve_turn(&l, &a, &spare) == EPOLLIN);
    assert(!a.session && a.remaining == 1 && spare && spare != buffer);
    struct session *cached = spare;
    put(second, "Host: x\r\n\r\n");
    assert(serve_turn(&l, &b, &spare) == EPOLLIN);
    assert(!b.session && b.remaining == 1 && spare == cached);

    /* A notification without data cannot restart a quiet peer's clock. */
    uint64_t start = a.idle_since;
    /* Advance the head by a fragment on another socket using the spare. */
    int third;
    struct seat c = connect_pair(&third);
    c.idle_since -= 10;
    put(third, "G");
    assert(serve_turn(&l, &c, &spare) == EPOLLIN);
    assert(!spare && c.session == cached && c.session->upload.fd == c.fd);
    assert(c.session->http.deadline == c.idle_since + l.settings.http.head_ms);
    assert(c.session->http.exchange.remaining == 3);
    put(third, "ET / HTTP/1.1\r\nHost: x\r\n\r\n");
    assert(serve_turn(&l, &c, &spare) == EPOLLIN && !c.session && c.remaining == 2);
    close(c.fd);
    close(third);

    assert(serve_turn(&l, &a, &spare) == EPOLLIN);
    assert(!a.session && a.idle_since == start && a.remaining == 1);
    free(spare);
    close(a.fd);
    close(b.fd);
    close(first);
    close(second);
    printf("quiet seat %zu bytes, active session %zu bytes, one spare per worker\n",
           sizeof a, sizeof(struct session));
}
