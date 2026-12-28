#define _POSIX_C_SOURCE 200809L
#include "listener.h"
#include <arpa/inet.h>
#include <assert.h>
#include <pthread.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

struct host {
    struct wl_listener *listener;
    bool restarted;
    atomic_bool release;
    atomic_uint next;
    int result;
};

enum { UNUSED = -1 };
static struct {
    atomic_int outcome;
    uint8_t data[WL_BODY_LIMIT];
} writers[4];

static void pause_once(void)
{
    nanosleep(&(struct timespec){.tv_nsec = 1000000}, NULL);
}

static bool path(const struct wl_head *h, const char *text)
{
    struct wl_span p = h->target.path;
    return p.len == strlen(text) && !memcmp(h->section.bytes + p.start, text, p.len);
}

static bool stream(void *ctx, struct wl_writer *w, size_t offset)
{
    struct host *host = ctx;
    if (!offset) return wl_write(w, (struct wl_bytes){(const uint8_t *)"d", 1});
    if (offset == 4) return true;
    while (!atomic_load(&host->release)) {
        if (wl_cancelled(host->listener)) return false;
        pause_once();
    }
    return wl_write(w, (struct wl_bytes){(const uint8_t *)"one", 3});
}

static struct wl_reply handle(void *context, const struct wl_head *head,
                              const struct wl_body *body, struct wl_bytes bytes)
{
    (void)body;
    struct host *host = context;
    struct wl_reply r = {.status = 200};
    if (path(head, "/next")) {
        atomic_fetch_add(&host->next, 1);
    } else if (path(head, "/probe")) {
        r.content = host->restarted ? (struct wl_bytes){(const uint8_t *)"new", 3}
                                    : (struct wl_bytes){(const uint8_t *)"ok", 2};
    } else if (path(head, "/echo")) {
        r.content = bytes;
    } else if (path(head, "/stream")) {
        r.stream = (struct wl_stream){.produce = stream, .context = host, .length = SIZE_MAX};
    } else if (path(head, "/held")) {
        puts("entered");
        while (!atomic_load(&host->release) && !wl_cancelled(host->listener)) pause_once();
        r.content = (struct wl_bytes){(const uint8_t *)"done", 4};
    } else {
        const char *paths[] = {"/write", "/write/1", "/write/2", "/write/3"};
        unsigned i = 0;
        while (i < 4 && !path(head, paths[i])) i++;
        if (i == 4) return (struct wl_reply){.status = 404};
        r.outcome = &writers[i].outcome;
        assert(atomic_exchange(r.outcome, WL_PENDING) == UNUSED);
        memset(writers[i].data, i ? '0' + (int)i : 'w', WL_BODY_LIMIT);
        r.content = (struct wl_bytes){writers[i].data, WL_BODY_LIMIT};
        puts("writing");
    }
    return r;
}

static struct wl_reply pull(void *ctx, const struct wl_head *h, struct wl_upload *upload,
                            const struct wl_body *body)
{
    if (!path(h, "/pull")) return handle(ctx, h, body, (struct wl_bytes){0});
    uint8_t bytes[4];
    assert(wl_read(upload, bytes, 1) == 1 && bytes[0] == 'd');
    puts("reading");
    int n;
    size_t used = 1;
    while ((n = wl_read(upload, bytes, sizeof bytes)) > 0) {
        assert((size_t)n <= 4 - used && !memcmp(bytes, &"done"[used], (size_t)n));
        used += (size_t)n;
    }
    if (n < 0) {
        assert(wl_read(upload, bytes, sizeof bytes) < 0);
        puts("failed");
    } else {
        assert(used == (h->plan.mode == WL_CHUNKS ? 1u : 4u));
        printf("complete %zu\n", body->trailers.count);
    }
    return (struct wl_reply){.status = 200, .content = {(const uint8_t *)"done", 4}};
}

static void *serve(void *arg)
{
    struct host *host = arg;
    host->result = wl_serve(host->listener);
    return NULL;
}

static bool command(const char *text)
{
    char line[32];
    return fgets(line, sizeof line, stdin) && !strcmp(text, line);
}

int main(int argc, char **argv)
{
    if (argc != 3 && argc != 4) return 2;
    setvbuf(stdout, NULL, _IONBF, 0);
    struct sockaddr_in addr = {.sin_family = AF_INET, .sin_port = htons(atoi(argv[1])),
                               .sin_addr.s_addr = htonl(INADDR_LOOPBACK)};
    for (unsigned generation = 0; generation < 2; generation++) {
        struct host host = {.restarted = generation != 0};
        struct wl_settings settings = wl_settings(handle);
        settings.http.context = &host;
        settings.slots = 3;
        settings.grace_ms = (unsigned)atoi(argv[2]);
        if (argc == 4 && !strcmp(argv[3], "--watch")) {
            settings.slots = settings.workers;
        } else if (argc == 4 && !generation) {
            settings.http.body_ms = (unsigned)atoi(argv[3]);
            settings.pull = pull;
        }
        for (unsigned i = 0; i < 4; i++) atomic_store(&writers[i].outcome, UNUSED);
        host.listener = wl_bind(settings, addr);
        assert(host.listener);
        pthread_t thread;
        assert(!pthread_create(&thread, NULL, serve, &host));
        puts("ready");
        assert(command("stop\n"));
        for (unsigned i = 0; i < 4; i++) assert(atomic_load(&writers[i].outcome) <= WL_PENDING);
        wl_stop(host.listener);
        if (!generation) {
            puts("draining");
            atomic_store(&host.release, command("release\n"));
            bool reported[4] = {false};
            bool pending;
            do {
                pending = false;
                for (unsigned i = 1; i < 4; i++) {
                    int result = atomic_load(&writers[i].outcome);
                    if (result == WL_PENDING) pending = true;
                    if (result > WL_PENDING && !reported[i]) {
                        printf("%s %u\n", result == WL_WRITTEN ? "written" : "interrupted", i);
                        reported[i] = true;
                    }
                }
                if (pending) pause_once();
            } while (pending);
        }
        assert(!pthread_join(thread, NULL) && host.result >= 0);
        int result = atomic_load(&writers[0].outcome);
        assert(result == UNUSED || result == (host.result ? WL_INTERRUPTED : WL_WRITTEN));
        wl_destroy(host.listener);
        printf("stopped %s %u\n", host.result ? "TimedOut" : "Drained", atomic_load(&host.next));
        if (!generation) assert(command("restart\n"));
    }
    return 0;
}
