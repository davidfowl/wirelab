/* The shared tests must make progress with just one worker. */
#include "listener.h"
#include "echo.h"
#include <arpa/inet.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static uint8_t octet[256];
static struct wl_listener *listener;
static bool stopping;
static atomic_int upload_result, stop_result;

static bool path(const struct wl_head *h, const char *name)
{
    struct wl_span p = h->target.path;
    return p.len == strlen(name) && !memcmp(h->section.bytes + p.start, name, p.len);
}

static bool echo(void *context, struct wl_writer *w, enum wl_record event,
                 struct wl_bytes data, const struct wl_body *body)
{
    if (event == WL_OPEN_RECORD)
        return !context || wl_write(w, (struct wl_bytes){context, 1});
    if (event == WL_DATA_RECORD) return wl_write(w, data);
    char text[32];
    int n = snprintf(text, sizeof text, "end:%zu", (size_t)body->trailers.count);
    return n > 0 && (size_t)n < sizeof text &&
           wl_write(w, (struct wl_bytes){(const uint8_t *)text, (size_t)n});
}

static bool ahead(void *context, struct wl_writer *w, enum wl_record event,
                  struct wl_bytes data, const struct wl_body *body)
{
    (void)context; (void)data; (void)body;
    if (event == WL_DATA_RECORD) return true;
    const char *text = event == WL_OPEN_RECORD ? "a" : "b";
    return wl_write(w, (struct wl_bytes){(const uint8_t *)text, 1});
}

static bool fail_after_one(void *context, struct wl_writer *w, enum wl_record event,
                           struct wl_bytes data, const struct wl_body *body)
{
    (void)context;
    if (event == WL_OPEN_RECORD) return true;
    if (event == WL_END_RECORD || body->decoded > data.len) return false;
    return wl_write(w, (struct wl_bytes){data.data, 1});
}

static struct wl_reply response(void *context, unsigned index)
{
    (void)context; (void)index;
    return (struct wl_reply){.status = 200, .stream = {
        .duplex = echo, .length = SIZE_MAX, .trailer = {"X-Complete", "yes"}}};
}

static struct wl_reply buffered(void *context, const struct wl_head *head,
                                const struct wl_body *body, struct wl_bytes content)
{
    (void)head; (void)body; (void)content;
    return response(context, 0);
}

static struct wl_reply pull(void *context, const struct wl_head *h,
                            struct wl_upload *upload, const struct wl_body *body)
{
    (void)body;
    static const struct wl_header link = {"Link", "</style.css>; rel=preload; as=style"};
    if (path(h, "/next")) return (struct wl_reply){.status = 204};
    struct wl_reply r = response(context, 0);
    if (stopping) {
        if (path(h, "/stop")) {
            r.outcome = &stop_result;
            wl_stop(listener);
        } else r.outcome = &upload_result;
    }
    if (path(h, "/first") || path(h, "/take")) {
        size_t left = path(h, "/first") ? 1 : 65536;
        uint8_t bytes[WL_BLOCK];
        while (left) {
            int n = wl_read(upload, bytes, left < sizeof bytes ? left : sizeof bytes);
            if (n <= 0) return (struct wl_reply){.status = 400, .close = true};
            left -= (size_t)n;
        }
        if (path(h, "/first")) r.stream.context = &octet[bytes[0]];
    }
    if (path(h, "/ahead")) r.stream.duplex = ahead;
    if (path(h, "/fail")) r.stream.duplex = fail_after_one;
    if (path(h, "/status")) r.status = 204;
    if (path(h, "/reset")) r.status = 205;
    if (path(h, "/unchanged")) r.status = 304;
    if (path(h, "/hint")) {
        uint8_t bytes[WL_BLOCK];
        while (wl_read(upload, bytes, sizeof bytes) > 0) {}
        return (struct wl_reply){.status = 103, .fields = &link, .count = 1, .next = response};
    }
    return r;
}

int main(int argc, char **argv)
{
    if (argc != 4 || strcmp(argv[1], "--duplex")) return 2;
    for (unsigned i = 0; i < 256; i++) octet[i] = (uint8_t)i;
    char *end;
    long port = strtol(argv[2], &end, 10);
    if (*end || port < 1 || port > 65535) return 2;
    struct wl_settings cfg = wl_settings(buffered);
    cfg.workers = 1;
    cfg.http.selection.authority = "example.org:443";
    if (strcmp(argv[3], "buffered")) cfg.pull = pull;
    if (!strcmp(argv[3], "body")) cfg.http.body_ms = 600;
    if (!strcmp(argv[3], "write")) cfg.http.write_ms = 600;
    struct sockaddr_in addr = {.sin_family = AF_INET, .sin_port = htons((uint16_t)port),
                               .sin_addr.s_addr = htonl(INADDR_LOOPBACK)};
    bool expire = !strcmp(argv[3], "expire");
    stopping = expire || !strcmp(argv[3], "stop");
    if (expire) cfg.grace_ms = 600;
    listener = wl_bind(cfg, addr);
    if (!listener) return 1;
    int result = wl_serve(listener);
    wl_destroy(listener);
    if (!stopping) return result ? 1 : 0;
    if (result != expire || stop_result != WL_WRITTEN) return 1;
    return upload_result != (expire ? WL_INTERRUPTED : WL_WRITTEN);
}
