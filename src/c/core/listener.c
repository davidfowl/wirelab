#define _GNU_SOURCE
#include "listener.h"
#include "address.h"
#include <errno.h>
#include <poll.h>
#include <netinet/tcp.h>
#include <pthread.h>
#include <stdatomic.h>
#include <stdlib.h>
#include <string.h>
#include <sys/epoll.h>
#include <sys/eventfd.h>
#include <sys/socket.h>
#include <time.h>
#include <unistd.h>

struct wl_upload {
    struct wl_listener *listener;
    struct session *session;
    int fd;
};

/* Only the owner accesses a session. The mutex publishes a complete session
 * and its turn before a worker can claim an event, including an immediate one. */
struct session {
    struct wl_connection http;
    struct wl_upload upload;
    uint8_t bytes[WL_BLOCK];
    struct wl_cursor input;
    uint64_t idle_since, drain_deadline;
    bool eof, idle;
};

struct seat {
    int fd;
    struct wl_address address;
    bool owned;
    uint64_t turn, parked_at;
    size_t parked;
    /* A quiet socket has no session. Keep the clock and quota across turns. */
    uint64_t idle_since;
    size_t remaining;
    struct session *session;
};

/* Scheduling policy only. None of these extend an HTTP deadline. */
enum {
    WATCH_MS = 1, QUIET_MS = 4, SWEEP_MS = 20,
    PARALLEL_BYTES = 256 * 1024, PARALLEL_MS = 20
};

struct wl_listener {
    struct wl_settings settings;
    int socket, events, wake;
    uint16_t port;
    pthread_mutex_t lock;
    /* Protected by lock. Count workers in epoll_wait separately from
     * workers serving a seat. The accept thread never takes a seat. */
    pthread_cond_t ready;
    unsigned watchers;
    bool guard_asleep;
    uint64_t busy_since, parallel_until;
    atomic_bool stopping, failed;
    atomic_uint_fast64_t stop_at;
    bool expired;
    unsigned active;
    atomic_size_t available;
    size_t waiting;
    uint64_t order;
    struct seat seats[];
};

static uint64_t clock_ms(void)
{
    struct timespec t;
    if (clock_gettime(CLOCK_MONOTONIC, &t)) abort();
    return 1000u * (uint64_t)t.tv_sec + t.tv_nsec / 1000000;
}

struct wl_settings wl_settings(wl_handler handler)
{
    return (struct wl_settings){wl_defaults(handler), 8, 512, 0, 128u * 1024 * 1024, 5000, NULL};
}

static void notify(struct wl_listener *l)
{
    uint64_t value = 1;
    while (write(l->wake, &value, sizeof value) < 0 && errno == EINTR) {}
}

void wl_stop(struct wl_listener *l)
{
    pthread_mutex_lock(&l->lock);
    if (!atomic_load(&l->stop_at)) {
        uint64_t end = clock_ms() + l->settings.grace_ms;
        atomic_store(&l->stop_at, end ? end : 1);
        if (l->socket >= 0) shutdown(l->socket, SHUT_RDWR);
    }
    pthread_mutex_unlock(&l->lock);
    notify(l);
}

bool wl_cancelled(const struct wl_listener *l)
{
    uint64_t end = atomic_load(&l->stop_at);
    return atomic_load(&l->stopping) || (end && clock_ms() >= end);
}

static void fail(struct wl_listener *l)
{
    atomic_store(&l->failed, true);
    atomic_store(&l->stopping, true);
    notify(l);
}

static struct wl_listener *bind_tcp(struct wl_settings cfg, union wl_inet addr)
{
    bool v6 = addr.sa.sa_family == AF_INET6;
    if (!cfg.slots || cfg.slots > 65535 || !cfg.workers || cfg.workers > 256 ||
        !cfg.http.max_interim || cfg.http.max_interim > 16 ||
        !cfg.http.handle || !cfg.http.requests || cfg.http.body_limit > WL_BODY_LIMIT ||
        !cfg.http.head_ms || !cfg.http.body_ms || !cfg.http.write_ms)
        return NULL;
    struct wl_listener *l = calloc(1, sizeof *l + cfg.slots * sizeof(struct seat));
    if (!l) return NULL;
    if (pthread_mutex_init(&l->lock, NULL)) {
        free(l);
        return NULL;
    }
    if (pthread_cond_init(&l->ready, NULL)) {
        pthread_mutex_destroy(&l->lock);
        free(l);
        return NULL;
    }
    atomic_init(&l->stopping, false);
    atomic_init(&l->failed, false);
    atomic_init(&l->stop_at, 0);
    atomic_init(&l->available, cfg.body_budget);
    l->settings = cfg;
    for (unsigned i = 0; i < cfg.slots; i++) l->seats[i].fd = -1;
    l->events = epoll_create1(EPOLL_CLOEXEC);
    l->wake = eventfd(0, EFD_NONBLOCK | EFD_CLOEXEC);
    l->socket = socket(addr.sa.sa_family, SOCK_STREAM | SOCK_NONBLOCK | SOCK_CLOEXEC, 0);
    int one = 1;
    socklen_t size = v6 ? sizeof addr.v6 : sizeof addr.v4;
    if (l->events < 0 || l->wake < 0 || l->socket < 0 ||
        setsockopt(l->socket, SOL_SOCKET, SO_REUSEADDR, &one, sizeof one) ||
        setsockopt(l->socket, IPPROTO_TCP, TCP_NODELAY, &one, sizeof one) ||
        bind(l->socket, &addr.sa, size) ||
        getsockname(l->socket, &addr.sa, &size) || listen(l->socket, 512)) {
        wl_destroy(l);
        return NULL;
    }
    l->port = ntohs(v6 ? addr.v6.sin6_port : addr.v4.sin_port);
    return l;
}

struct wl_listener *wl_bind(struct wl_settings cfg, struct sockaddr_in addr)
{
    if (addr.sin_family != AF_INET) return NULL;
    return bind_tcp(cfg, (union wl_inet){.v4 = addr});
}

struct wl_listener *wl_bind6(struct wl_settings cfg, struct sockaddr_in6 addr)
{
    if (addr.sin6_family != AF_INET6) return NULL;
    return bind_tcp(cfg, (union wl_inet){.v6 = addr});
}

uint16_t wl_port(const struct wl_listener *l)
{
    return l->port;
}

/* All seat transitions run under lock. The descriptor itself is never the
 * event identity. Stop on turn exhaustion instead of recycling a token. */
static bool arm(struct wl_listener *l, unsigned i, int op, unsigned interest)
{
    struct seat *seat = &l->seats[i];
    if (seat->turn == (UINT64_MAX >> 16)) {
        fail(l);
        return false;
    }
    struct epoll_event event = {.events = interest | EPOLLONESHOT};
    event.data.u64 = (++seat->turn << 16) | i;
    seat->owned = false;
    return epoll_ctl(l->events, op, seat->fd, &event) == 0;
}

static void unpark(struct wl_listener *l, struct seat *seat)
{
    l->waiting -= seat->parked;
    seat->parked = 0;
}

static void retire(struct wl_listener *l, struct seat *seat)
{
    bool full = l->active == l->settings.slots;
    epoll_ctl(l->events, EPOLL_CTL_DEL, seat->fd, NULL);
    unpark(l, seat);
    if (seat->session) wl_dispose(&seat->session->http);
    close(seat->fd);
    free(seat->session);
    seat->session = NULL;
    seat->fd = -1;
    seat->owned = false;
    l->active--;
    uint64_t end = atomic_load(&l->stop_at);
    if (end && clock_ms() >= end) l->expired = true;
    if (full || (end && !l->active)) notify(l);
}

int wl_read(struct wl_upload *u, uint8_t *buffer, size_t capacity)
{
    struct session *s = u->session;
    struct wl_connection *c = &s->http;
    if (!capacity || !buffer || c->stage != WL_READING_BODY) return -1;
    while (!wl_cancelled(u->listener) && clock_ms() < c->deadline) {
        struct wl_cursor input = s->input;
        if (input.n - input.pos > capacity) input.n = input.pos + capacity;
        struct wl_span span;
        enum wl_event event = wl_body_read(&c->body, &input, s->eof, &span);
        s->input.pos = input.pos;
        if (event == WL_ABORT) return -1;
        if (event == WL_END) return 0;
        if (event == WL_PAYLOAD) {
            if (span.len > c->config.body_limit - c->size) {
                c->body.phase = WL_FAILED;
                c->body.error = 413;
                return -1;
            }
            memcpy(buffer, input.data + span.start, span.len);
            c->size += span.len;
            c->deadline = c->body_start + c->config.body_ms + (c->size / 65536) * 1000;
            return (int)span.len;
        }
        if (input.pos < s->input.n) continue;
        ssize_t n = recv(u->fd, s->bytes, sizeof s->bytes, 0);
        if (n < 0) {
            if (errno == EINTR) continue;
            if (errno != EAGAIN && errno != EWOULDBLOCK) break;
            struct pollfd p = {u->fd, POLLIN, 0};
            if (poll(&p, 1, 10) < 0 && errno != EINTR) break;
            continue;
        }
        s->eof = !n;
        s->input = (struct wl_cursor){s->bytes, (size_t)n, 0};
    }
    c->stage = WL_BROKEN;
    return -1;
}

static struct wl_reply pull(void *arg, struct wl_connection *c, uint64_t *now)
{
    struct wl_upload *u = arg;
    struct wl_reply r = u->listener->settings.pull(c->config.context, &c->head, u, &c->body);
    *now = clock_ms();
    return r;
}

static bool admit(struct wl_listener *l)
{
    unsigned i = 0;
    while (i < l->settings.slots && l->seats[i].fd >= 0) i++;
    if (i == l->settings.slots) return false;
    union wl_inet peer = {0};
    socklen_t length = sizeof peer;
    int fd = accept4(l->socket, &peer.sa, &length, SOCK_NONBLOCK | SOCK_CLOEXEC);
    if (fd < 0) {
        if (errno != EAGAIN && errno != EINTR && errno != ECONNABORTED) fail(l);
        return false;
    }
    if ((peer.sa.sa_family != AF_INET && peer.sa.sa_family != AF_INET6) ||
        length != (peer.sa.sa_family == AF_INET ? sizeof peer.v4 : sizeof peer.v6)) {
        close(fd);
        return false;
    }
    struct wl_address key = wl_address(&peer);
    if (l->settings.per_address) {
        unsigned live = 0;
        for (unsigned j = 0; j < l->settings.slots; j++)
            if (l->seats[j].fd >= 0 && wl_same_address(l->seats[j].address, key)) live++;
        if (live >= l->settings.per_address) {
            static const char busy[] = "HTTP/1.1 503 Service Unavailable\r\n"
                "Content-Length: 0\r\nConnection: close\r\n\r\n";
            send(fd, busy, sizeof busy - 1, MSG_NOSIGNAL);
            close(fd);
            return true;
        }
    }
    struct seat *seat = &l->seats[i];
    seat->address = key;
    seat->fd = fd;
    seat->idle_since = clock_ms();
    seat->remaining = l->settings.http.requests;
    l->active++;
    if (!arm(l, i, EPOLL_CTL_ADD, EPOLLIN)) {
        retire(l, seat);
        return false;
    }
    return true;
}

static bool again(void)
{
    return errno == EAGAIN || errno == EWOULDBLOCK;
}

static bool channel_ready(struct wl_upload *u, short events)
{
    struct pollfd p = {u->fd, events, 0};
    while (!wl_cancelled(u->listener) && clock_ms() < u->session->http.deadline) {
        int n = poll(&p, 1, 10);
        if (n > 0) return true;
        if (n < 0 && errno != EINTR) return false;
    }
    return false;
}

static int channel_read(void *context, uint8_t *dst, size_t size)
{
    struct wl_upload *u = context;
    while (channel_ready(u, POLLIN)) {
        ssize_t n = recv(u->fd, dst, size, 0);
        if (n >= 0) return (int)n;
        if (!again() && errno != EINTR) break;
    }
    return -1;
}

static bool channel_send(void *context, struct wl_bytes data)
{
    struct wl_upload *u = context;
    while (data.len && channel_ready(u, POLLOUT)) {
        ssize_t n = send(u->fd, data.data, data.len, MSG_NOSIGNAL);
        if (n < 0 && (again() || errno == EINTR)) continue;
        if (n <= 0) return false;
        data.data += n;
        data.len -= (size_t)n;
    }
    return !data.len;
}

static bool channel_flush(void *context)
{
    /* TCP sends go straight to the kernel, without a user-space queue. */
    struct wl_upload *u = context;
    return !wl_cancelled(u->listener) && clock_ms() < u->session->http.deadline;
}

/* Positive interest yields ownership to epoll. Zero retires the session.
 * Limit one turn's I/O so even a continuously writable socket must yield. */
static unsigned pump(struct wl_listener *l, struct session *s, int fd)
{
    struct wl_connection *c = &s->http;
    for (unsigned step = 0; ; step++) {
        uint64_t now = clock_ms();
        if (wl_cancelled(l)) return 0;
        if (s->drain_deadline) {
            if (now >= s->drain_deadline) return 0;
            if (step >= 64) return EPOLLIN;
            ssize_t n = recv(fd, s->bytes, sizeof s->bytes, 0);
            if (n > 0 || (n < 0 && errno == EINTR)) continue;
            return n < 0 && again() ? EPOLLIN : 0;
        }
        enum wl_io io = wl_drive(c, &s->input, s->eof, now);
        if (wl_cancelled(l) || io == WL_DROP) return 0;
        if (io == WL_AGAIN) {
            if (c->stage == WL_READING_HEAD && s->input.pos == s->input.n) {
                s->idle = true;
                s->idle_since = now;
            }
            continue;
        }
        if (io == WL_FLUSH) {
            struct wl_transport io_ops = {&s->upload, channel_read, channel_send, channel_flush};
            if (!wl_publish(c, &s->input, io_ops)) return 0;
            continue;
        }
        if (io == WL_FINISH) {
            if (shutdown(fd, SHUT_WR) || s->eof) return 0;
            s->drain_deadline = now + 100;
            continue;
        }
        if (io == WL_WRITE) {
            if (step >= 64) return EPOLLOUT;
            /* For large fixed replies let the pool overlap transfers.
             * Open the window once and extend it without waking everyone
             * again for each response in a burst. */
            if (c->stage == WL_REPLY_HEAD && c->pending.len >= PARALLEL_BYTES &&
                l->settings.workers > 1) {
                pthread_mutex_lock(&l->lock);
                if (!l->parallel_until) pthread_cond_broadcast(&l->ready);
                l->parallel_until = clock_ms() + PARALLEL_MS;
                pthread_mutex_unlock(&l->lock);
            }
            int flags = MSG_NOSIGNAL;
            if (c->stage == WL_REPLY_HEAD && c->pending.len) flags |= MSG_MORE;
            ssize_t n = send(fd, c->output.data, c->output.len, flags);
            if (n < 0 && errno == EINTR) continue;
            if (n < 0 && again()) return EPOLLOUT;
            uint64_t written_at = clock_ms();
            if (n <= 0 || !wl_written(c, (size_t)n, written_at)) return 0;
            if (c->stage == WL_READING_HEAD && s->input.pos == s->input.n) {
                s->idle = true;
                s->idle_since = written_at;
            }
            continue;
        }
        if (step >= 64) return EPOLLIN;
        ssize_t n = recv(fd, s->bytes, sizeof s->bytes, 0);
        if (n < 0 && errno == EINTR) continue;
        if (n < 0) return again() ? EPOLLIN : 0;
        s->idle = false;
        s->input = (struct wl_cursor){s->bytes, (size_t)n, 0};
        s->eof = !n;
    }
}

/* Charge the whole borrowed allocation while its reply waits, even after
 * a short send. The address of its first byte must remain valid. */
static bool park(struct wl_listener *l, struct seat *seat, unsigned interest)
{
    if (interest != EPOLLOUT) return true;
    struct wl_connection *c = &seat->session->http;
    size_t bytes = (c->stage == WL_GRANT || c->stage == WL_HINT) ? 0 : c->pending.len;
    if (bytes > l->settings.body_budget) return false;
    while (l->waiting > l->settings.body_budget - bytes) {
        struct seat *oldest = NULL;
        for (unsigned i = 0; i < l->settings.slots; i++) {
            struct seat *other = &l->seats[i];
            if (other->parked && (!oldest || other->parked_at < oldest->parked_at))
                oldest = other;
        }
        if (!oldest) return false;
        retire(l, oldest);
    }
    seat->parked = bytes;
    seat->parked_at = ++l->order;
    l->waiting += bytes;
    return true;
}

/* Only the owner may attach or detach storage. Never move a live session:
 * the cursor, callbacks and pending output can point into it. */
static unsigned serve_turn(struct wl_listener *l, struct seat *seat, struct session **spare)
{
    struct session *s = seat->session;
    if (!s) {
        if (*spare) {
            /* Detach only after the connection has reset to an empty head.
             * Settings and listener pointers are constant for this worker. */
            s = *spare;
            *spare = NULL;
            uint64_t ms = l->settings.http.head_ms;
            s->http.deadline = ms > UINT64_MAX - seat->idle_since
                             ? UINT64_MAX : seat->idle_since + ms;
        } else {
            s = calloc(1, sizeof *s);
            if (!s || !wl_open(&s->http, l->settings.http, seat->idle_since)) {
                free(s);
                return 0;
            }
            s->http.available = &l->available;
            s->http.stop_at = &l->stop_at;
            if (l->settings.pull) {
                s->http.pull = pull;
                s->http.transport = &s->upload;
            }
        }
        s->http.exchange.remaining = seat->remaining;
        s->upload = (struct wl_upload){l, s, seat->fd};
        s->input = (struct wl_cursor){s->bytes, 0, 0};
        s->idle = true;
        s->idle_since = seat->idle_since;
        s->eof = false;
        s->drain_deadline = 0;
        seat->session = s;
    }
    unsigned interest = pump(l, s, seat->fd);
    if (interest == EPOLLIN && s->idle && !s->drain_deadline && !s->eof &&
        s->http.stage == WL_READING_HEAD && s->input.pos == s->input.n) {
        seat->idle_since = s->idle_since;
        seat->remaining = s->http.exchange.remaining;
        seat->session = NULL;
        if (*spare) free(s);
        else *spare = s;
    }
    return interest;
}

static void *worker(void *arg)
{
    struct wl_listener *l = arg;
    struct session *spare = NULL;
    pthread_mutex_lock(&l->lock);
    while (!atomic_load(&l->stopping)) {
        /* The returning worker can take the next event immediately.
         * A spare may do so too if the current handler is still busy.
         * Always retest after a wake, including stop and spurious wakes. */
        if (l->watchers && !l->parallel_until) {
            pthread_cond_wait(&l->ready, &l->lock);
            continue;
        }
        l->watchers++;
        pthread_mutex_unlock(&l->lock);
        struct epoll_event event;
        int n = epoll_wait(l->events, &event, 1, 50);
        if (n < 0 && errno != EINTR) fail(l);
        pthread_mutex_lock(&l->lock);
        l->watchers--;
        if (n <= 0) continue;
        unsigned i = event.data.u64 & 65535;
        struct seat *seat = &l->seats[i];
        if (seat->fd < 0 || seat->owned || seat->turn != event.data.u64 >> 16) continue;
        l->busy_since = clock_ms();
        /* The guard publishes its sleep decision under this same lock.
         * Wake it before entering a callback that might block. */
        if (l->guard_asleep) {
            l->guard_asleep = false;
            notify(l);
        }
        unpark(l, seat);
        seat->owned = true;
        pthread_mutex_unlock(&l->lock);
        unsigned interest = serve_turn(l, seat, &spare);
        pthread_mutex_lock(&l->lock);
        if (!interest || !park(l, seat, interest) || !arm(l, i, EPOLL_CTL_MOD, interest))
            retire(l, seat);
    }
    pthread_mutex_unlock(&l->lock);
    free(spare);
    return NULL;
}

static bool quiet(int fd)
{
    uint8_t byte;
    return recv(fd, &byte, 1, MSG_PEEK | MSG_DONTWAIT) < 0 && again();
}

static void sweep(struct wl_listener *l, bool pressure, uint64_t now)
{
    struct seat *oldest = NULL;
    for (unsigned i = 0; i < l->settings.slots; i++) {
        struct seat *seat = &l->seats[i];
        if (seat->fd < 0 || seat->owned) continue;
        struct session *s = seat->session;
        bool stopping = atomic_load(&l->stop_at) != 0;
        if (!s) {
            uint64_t idle = now >= seat->idle_since ? now - seat->idle_since : 0;
            if (stopping || idle >= l->settings.http.head_ms) retire(l, seat);
            else if (pressure && idle >= 250 &&
                     (!oldest || seat->idle_since < oldest->idle_since)) oldest = seat;
            continue;
        }
        uint64_t deadline = s->drain_deadline ? s->drain_deadline : s->http.deadline;
        if (now >= deadline || (stopping && (s->http.stage == WL_READING_HEAD || s->drain_deadline)))
            retire(l, seat);
    }
    if (oldest && l->active == l->settings.slots && quiet(oldest->fd)) retire(l, oldest);
}

int wl_serve(struct wl_listener *l)
{
    pthread_t threads[256];
    unsigned count = 0;
    for (; count < l->settings.workers; count++)
        if (pthread_create(&threads[count], NULL, worker, l)) {
            fail(l);
            break;
        }
    bool pending = false;
    uint64_t next_sweep = 0;
    int interval = SWEEP_MS;
    while (!atomic_load(&l->stopping)) {
        struct pollfd p[2] = {{pending ? -1 : l->socket, POLLIN, 0}, {l->wake, POLLIN, 0}};
        int n = poll(p, 2, interval);
        if (n < 0 && errno == EINTR) continue;
        if (n < 0) {
            fail(l);
            break;
        }
        if (p[1].revents) {
            uint64_t value;
            ssize_t ignored = read(l->wake, &value, sizeof value);
            (void)ignored;
        }
        if (atomic_load(&l->stopping)) break;
        pthread_mutex_lock(&l->lock);
        uint64_t now = clock_ms();
        /* Recheck even after offering the watch. No signal reserves a
         * seat, and a lost signal must never strand a ready socket. */
        if (now >= l->parallel_until) l->parallel_until = 0;
        l->guard_asleep = l->watchers && now - l->busy_since >= QUIET_MS;
        interval = l->guard_asleep || l->parallel_until || l->settings.workers == 1
                 ? SWEEP_MS : WATCH_MS;
        if (!l->watchers && now > l->busy_since)
            pthread_cond_signal(&l->ready);
        uint64_t end = atomic_load(&l->stop_at);
        if (end) {
            if (l->socket >= 0) {
                close(l->socket);
                l->socket = -1;
            }
            sweep(l, false, now);
            if (!l->active || now >= end) {
                if (l->active) l->expired = true;
                atomic_store(&l->stopping, true);
            }
            pthread_mutex_unlock(&l->lock);
            continue;
        }
        if (p[0].revents & (POLLERR | POLLHUP | POLLNVAL)) {
            pthread_mutex_unlock(&l->lock);
            fail(l);
            break;
        }
        if (pending) {
            struct pollfd listener = {l->socket, POLLIN, 0};
            pending = poll(&listener, 1, 0) == 1 && (listener.revents & POLLIN);
        } else pending = (p[0].revents & POLLIN) != 0;
        if (now >= next_sweep || (pending && l->active == l->settings.slots)) {
            sweep(l, pending && l->active == l->settings.slots, now);
            next_sweep = now + SWEEP_MS;
        }
        if (pending && l->active < l->settings.slots) {
            for (unsigned i = 0; i < 16 && admit(l); i++) {}
            pending = false;
        }
        pthread_mutex_unlock(&l->lock);
    }
    pthread_mutex_lock(&l->lock);
    pthread_cond_broadcast(&l->ready);
    pthread_mutex_unlock(&l->lock);
    for (unsigned i = 0; i < count; i++) pthread_join(threads[i], NULL);
    pthread_mutex_lock(&l->lock);
    if (l->socket >= 0) {
        close(l->socket);
        l->socket = -1;
    }
    for (unsigned i = 0; i < l->settings.slots; i++)
        if (l->seats[i].fd >= 0) retire(l, &l->seats[i]);
    pthread_mutex_unlock(&l->lock);
    return atomic_load(&l->failed) ? -1 : l->expired;
}

void wl_destroy(struct wl_listener *l)
{
    for (unsigned i = 0; i < l->settings.slots; i++)
        if (l->seats[i].fd >= 0) retire(l, &l->seats[i]);
    if (l->socket >= 0) close(l->socket);
    if (l->wake >= 0) close(l->wake);
    if (l->events >= 0) close(l->events);
    pthread_cond_destroy(&l->ready);
    pthread_mutex_destroy(&l->lock);
    free(l);
}
