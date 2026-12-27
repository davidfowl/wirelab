/* One loopback exchange with observable flushes and application callbacks. */
#define _POSIX_C_SOURCE 200809L
#include "connection.h"
#include <arpa/inet.h>
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>

static const char *mode;
static unsigned callbacks, flushes, completed, refused, failed;
static struct wl_header links[101];
static char names[100][12], wide[WL_LINE + 1], last[WL_LINE + 1];
static const struct wl_header first = {"Link", "</style.css>; rel=preload; as=style"};
static const struct wl_header second = {"Link", "</app.js>; rel=preload; as=script"};

static bool is(const char *name)
{
    return !strcmp(mode, name);
}

static uint64_t now(void)
{
    struct timespec t;
    assert(!clock_gettime(CLOCK_MONOTONIC, &t));
    return (uint64_t)t.tv_sec * 1000 + t.tv_nsec / 1000000;
}

static void pause_step(void)
{
    nanosleep(&(struct timespec){.tv_nsec = 400000000}, NULL);
}

static bool late(void *ctx, struct wl_writer *writer, size_t offset)
{
    (void)ctx;
    if (offset) return true;
    pause_step();
    return wl_write(writer, (struct wl_bytes){(const uint8_t *)"x", 1});
}

static struct wl_reply resume(void *ctx, unsigned index)
{
    callbacks++;
    if (is("normal")) {
        char line[16];
        assert(fgets(line, sizeof line, stdin));
        assert(!strcmp(line, index == 1 ? "next\n" : "finish\n"));
    }
    if (is("late")) {
        pause_step();
        return (struct wl_reply){.status = 200, .stream = {.produce = late, .length = 1}};
    }
    if (is("callback") || is("count") || is("section")) return (struct wl_reply){0};
    if (index == 1)
        return (struct wl_reply){.status = 103, .fields = &second, .count = 1,
                                 .next = resume, .next_context = ctx};
    if (ctx) return (struct wl_reply){.status = 204};
    return (struct wl_reply){.status = 200, .content = {(const uint8_t *)"hello", 5}};
}

static struct wl_reply propose(void *ctx, const struct wl_head *head,
                               const struct wl_body *body, struct wl_bytes content)
{
    (void)ctx;
    (void)body;
    (void)content;
    struct wl_span p = head->target.path;
    bool successor = p.len == 5 && !memcmp(head->section.bytes + p.start, "/next", 5);
    if (successor && !is("reuse")) return (struct wl_reply){.status = 204};
    struct wl_reply r = {.status = 103, .fields = links, .count = 1, .next = resume,
                         .next_context = successor ? &callbacks : NULL};
    links[0] = first;
    if (is("invalid")) links[0].value = "bad\nvalue";
    if (is("blank")) links[0].value = " \t";
    if (is("framing")) links[0] = (struct wl_header){"Content-Length", "0"};
    if (is("body")) r.content = (struct wl_bytes){(const uint8_t *)"x", 1};
    if (is("plain")) r.next = NULL;
    if (is("extra")) {
        links[1] = (struct wl_header){"X-Test", "extra"};
        r.count++;
    }
    if (is("connection")) r.close = true;
    if (is("trailer")) r.stream.trailer = (struct wl_header){"X-End", "yes"};
    if (is("overflow") || is("count")) {
        for (unsigned i = 0; i < 100; i++) {
            snprintf(names[i], sizeof names[i], "</%u>", i);
            links[i] = (struct wl_header){"Link", names[i]};
        }
        links[100] = first;
        r.count = is("count") ? 100 : 101;
    }
    if (is("wide") || is("section")) {
        size_t width = WL_LINE - strlen("Link: ");
        memset(wide, 'x', width + is("wide"));
        links[0].value = wide;
        if (is("section")) {
            size_t overhead = strlen("HTTP/1.1 103 Early Hints\r\n\r\n") + 8 * strlen("Link: \r\n");
            memset(last, 'x', WL_SECTION - overhead - 7 * width);
            for (unsigned i = 1; i < 7; i++) links[i] = links[0];
            links[7] = (struct wl_header){"Link", last};
            r.count = 8;
        }
    }
    return r;
}

static bool flush(void *context)
{
    (void)context;
    flushes++;
    if (is("flush")) failed++;
    return !failed;
}

static void serve(int fd, struct wl_connection *c)
{
    uint8_t buffer[WL_BLOCK];
    struct wl_cursor in = {buffer, 0, 0};
    bool eof = false;
    for (;;) {
        enum wl_io io = wl_drive(c, &in, eof, now());
        if (io == WL_DROP || io == WL_FINISH) return;
        if (io == WL_AGAIN) continue;
        if (io == WL_READ) {
            ssize_t n = recv(fd, buffer, sizeof buffer, 0);
            assert(n >= 0);
            eof = !n;
            in = (struct wl_cursor){buffer, (size_t)n, 0};
        } else if (io == WL_FLUSH) {
            if (!wl_publish(c, &in, (struct wl_transport){.flush = flush})) return;
        } else {
            enum wl_stage before = c->stage;
            bool error = before == WL_REPLY_HEAD && !memcmp(c->header, "HTTP/1.1 500 ", 13);
            ssize_t n = send(fd, c->output.data, c->output.len, MSG_NOSIGNAL);
            assert(n > 0);
            if (!wl_written(c, (size_t)n, now())) return;
            if (before == WL_GRANT && c->stage != WL_GRANT) flushes++;
            if (c->stage == WL_READING_HEAD || c->stage == WL_CLOSING) {
                flushes++;
                if (error) refused++;
                else completed++;
            }
        }
    }
}

int main(int argc, char **argv)
{
    assert(argc == 4 && !strcmp(argv[1], "--early-hints"));
    mode = argv[2];
    struct wl_config cfg = wl_defaults(propose);
    struct wl_connection c;
    cfg.max_interim = (unsigned)strtoul(argv[3], NULL, 10);
    if (is("options")) {
        assert(!wl_open(&c, cfg, now()));
        cfg.max_interim = 17;
        assert(!wl_open(&c, cfg, now()));
        return 0;
    }
    if (is("late")) cfg.write_ms = 600;
    int server = socket(AF_INET, SOCK_STREAM, 0);
    struct sockaddr_in addr = {.sin_family = AF_INET, .sin_addr.s_addr = htonl(INADDR_LOOPBACK)};
    socklen_t len = sizeof addr;
    assert(server >= 0 && !bind(server, (void *)&addr, len) && !listen(server, 1));
    assert(!getsockname(server, (void *)&addr, &len));
    printf("%u\n", (unsigned)ntohs(addr.sin_port));
    fflush(stdout);
    int fd = accept(server, NULL, NULL);
    assert(fd >= 0 && wl_open(&c, cfg, now()));
    serve(fd, &c);
    wl_dispose(&c);
    close(fd);
    close(server);
    printf("%u %u %u %u %u\n", callbacks, flushes, completed, refused, failed);
}
