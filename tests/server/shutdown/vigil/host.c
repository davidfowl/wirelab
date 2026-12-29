/* A host for the C17 listener that records the marks of vigil/models/shutdown.vigil.
 * Public API only. GET /work/ID/MS holds a request for MS milliseconds.
 * A line on standard input stops the listener. Marks go to standard output
 * as `name(id) nanoseconds` on CLOCK_MONOTONIC, the clock the driver uses. */
#define _POSIX_C_SOURCE 200809L
#include "listener.h"
#include <arpa/inet.h>
#include <pthread.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

static struct wl_listener *listener;
static bool ignore_cancel; /* the control: a handler that does not cooperate */
static pthread_mutex_t lock = PTHREAD_MUTEX_INITIALIZER;

static long long now_ns(void)
{
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return (long long)t.tv_sec * 1000000000LL + t.tv_nsec;
}

static void mark(const char *name, long id)
{
    long long at = now_ns();
    pthread_mutex_lock(&lock);
    if (id < 0) printf("%s %lld\n", name, at);
    else printf("%s(%ld) %lld\n", name, id, at);
    fflush(stdout);
    pthread_mutex_unlock(&lock);
}

static struct wl_reply handle(void *context, const struct wl_head *head,
                              const struct wl_body *body, struct wl_bytes content)
{
    (void)context; (void)body; (void)content;
    char path[64] = {0};
    struct wl_span p = head->target.path;
    if (p.len >= sizeof path) return (struct wl_reply){.status = 404};
    memcpy(path, head->section.bytes + p.start, p.len);
    long id, ms;
    if (sscanf(path, "/work/%ld/%ld", &id, &ms) != 2) return (struct wl_reply){.status = 404};
    mark("started", id);
    long long end = now_ns() + ms * 1000000LL;
    while (now_ns() < end) {
        if (!ignore_cancel && wl_cancelled(listener)) {
            mark("cut", id);
            return (struct wl_reply){.status = 503};
        }
        nanosleep(&(struct timespec){.tv_nsec = 1000000}, NULL);
    }
    static const uint8_t done[] = "done";
    return (struct wl_reply){.status = 200, .content = {done, sizeof done - 1}};
}

static void *stopper(void *unused)
{
    (void)unused;
    char line[16];
    if (fgets(line, sizeof line, stdin)) {
        mark("stop_began", -1);
        wl_stop(listener);
    }
    return NULL;
}

int main(int argc, char **argv)
{
    if (argc < 2) return 2;
    struct wl_settings settings = wl_settings(handle);
    settings.grace_ms = (unsigned)atoi(argv[1]);
    /* The pool of shutdown.vigil. In a race of sixty clients nobody waits for a worker. */
    settings.workers = argc > 2 && !strcmp(argv[2], "race") ? 64 : 2;
    ignore_cancel = argc > 2 && !strcmp(argv[2], "ignore-cancel");
    struct sockaddr_in addr = {.sin_family = AF_INET, .sin_addr.s_addr = htonl(INADDR_LOOPBACK)};
    listener = wl_bind(settings, addr);
    if (!listener) return 1;
    printf("port %u\n", (unsigned)wl_port(listener));
    fflush(stdout);
    pthread_t thread;
    if (pthread_create(&thread, NULL, stopper, NULL)) return 1;
    int result = wl_serve(listener);
    pthread_join(thread, NULL); /* the driver always sends the stop line */
    mark("stopped", -1);
    printf("result %d\n", result);
    fflush(stdout);
    return 0;
}
