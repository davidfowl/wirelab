#include "listener.h"
#include "echo.h"
#include "field.h"
#include <arpa/inet.h>
#include <stdatomic.h>
#include <pthread.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <assert.h>
#include <stdio.h>

/* The pressure profile seeds two immutable resources, then reads them
 * concurrently. They remain valid through the last response write. */
struct resource {
    atomic_int state;
    uint8_t bytes[6 * 1048576];
    size_t size;
};
static struct resource large, small;

static bool same(const struct wl_section *s, struct wl_span span, const char *word)
{
    return span.len == strlen(word) && !memcmp(s->bytes + span.start, word, span.len);
}

static struct wl_reply store(void *ctx, const struct wl_head *h, const struct wl_body *body,
                             struct wl_bytes content)
{
    (void)ctx;
    (void)body;
    const struct wl_section *s = &h->section;
    struct resource *r = (same(s, h->target.path, "/large") ||
                          same(s, h->target.path, "/stored-body")) ? &large :
                         same(s, h->target.path, "/small") ? &small : NULL;
    if (!r) return (struct wl_reply){.status = 404};
    if (same(s, h->plan.request.method, "PUT")) {
        int empty = 0;
        if (content.len > sizeof r->bytes) return (struct wl_reply){.status = 413};
        if (!atomic_compare_exchange_strong(&r->state, &empty, 1))
            return (struct wl_reply){.status = 409};
        if (content.len) memcpy(r->bytes, content.data, content.len);
        r->size = content.len;
        atomic_store(&r->state, 2);
        return (struct wl_reply){.status = 201};
    }
    if (atomic_load(&r->state) != 2) return (struct wl_reply){.status = 404};
    return (struct wl_reply){.status = 200, .content = {r->bytes, r->size}};
}

/* Only --replies allows replacement. The scale and pressure profiles keep
 * their original immutable store. One current and two older values per key. */
enum { VERSIONS = 3, READERS = 512 };
struct snapshot {
    uint8_t bytes[6 * 1048576];
    size_t size, issued;
    atomic_int writes[READERS];
    bool copying;
};

struct key {
    struct snapshot versions[VERSIONS], *current;
};

static pthread_mutex_t store_lock = PTHREAD_MUTEX_INITIALIZER;

static atomic_int *available_write(struct snapshot *value)
{
    for (size_t i = 0; i < value->issued; i++)
        if (atomic_load(&value->writes[i]) != WL_PENDING)
            return &value->writes[i];
    if (value->issued == READERS) return NULL;
    return &value->writes[value->issued++];
}

static bool busy(const struct snapshot *value)
{
    if (value->copying) return true;
    for (size_t i = 0; i < value->issued; i++)
        if (atomic_load(&value->writes[i]) == WL_PENDING) return true;
    return false;
}

static struct wl_reply replaceable(void *context, const struct wl_head *h,
                                   const struct wl_body *body, struct wl_bytes content)
{
    (void)body;
    struct key *keys = context;
    const struct wl_section *s = &h->section;
    struct wl_span p = h->target.path;
    struct key *key;
    if (same(s, p, "/large") || same(s, p, "/connections")) key = &keys[0];
    else if (same(s, p, "/small") || same(s, p, "/upload")) key = &keys[1];
    else return (struct wl_reply){.status = 404};

    if (content.len > sizeof key->versions[0].bytes) return (struct wl_reply){.status = 413};
    struct wl_reply r = {.status = 503};
    pthread_mutex_lock(&store_lock);
    if (same(s, h->plan.request.method, "PUT")) {
        for (unsigned i = 0; i < VERSIONS; i++) {
            struct snapshot *v = &key->versions[i];
            if (v == key->current || busy(v)) continue;
            v->copying = true;
            pthread_mutex_unlock(&store_lock);
            if (content.len) memcpy(v->bytes, content.data, content.len);
            pthread_mutex_lock(&store_lock);
            v->size = content.len;
            v->copying = false;
            r.status = key->current ? 204 : 201;
            key->current = v;
            break;
        }
    } else if (!key->current) {
        r.status = 404;
    } else {
        struct snapshot *v = key->current;
        atomic_int *write = available_write(v);
        if (write) {
            atomic_store(write, WL_PENDING);
            r = (struct wl_reply){.status = 200, .content = {v->bytes, v->size}, .outcome = write};
        }
    }
    pthread_mutex_unlock(&store_lock);
    return r;
}

static atomic_bool released;

static bool produce(void *ctx, struct wl_writer *w, size_t offset)
{
    const struct wl_head *h = ctx;
    const struct wl_section *s = &h->section;
    struct wl_span p = h->target.path;
    if (same(s, p, "/stream/empty")) return wl_write(w, (struct wl_bytes){0});
    if (!offset) return wl_write(w, (struct wl_bytes){(const uint8_t *)"a", 1});
    if (offset == 3) return true;
    if (!wl_write(w, (struct wl_bytes){0})) return false;
    if (same(s, p, "/hold") || same(s, p, "/hold-fail")) {
        for (unsigned i = 0; i < 5000; i++) {
            if (atomic_exchange(&released, false))
                return same(s, p, "/hold") &&
                       wl_write(w, (struct wl_bytes){(const uint8_t *)"bc", 2});
            nanosleep(&(struct timespec){.tv_nsec = 1000000}, NULL);
        }
        return false;
    }
    if (same(s, p, "/stream/fail")) return false;
    if (same(s, p, "/stream/short") || same(s, p, "/stream/tail-short")) return true;
    if (same(s, p, "/stream/over")) {
        assert(!wl_write(w, (struct wl_bytes){(const uint8_t *)"bc", 2}));
        assert(!wl_write(w, (struct wl_bytes){(const uint8_t *)"b", 1}));
        return true;
    }
    return wl_write(w, (struct wl_bytes){(const uint8_t *)"\r\n", 2});
}

static struct wl_reply streaming(void *ctx, const struct wl_head *h, const struct wl_body *body,
                                 struct wl_bytes content)
{
    (void)ctx;
    (void)body;
    const struct wl_section *s = &h->section;
    struct wl_span p = h->target.path;
    struct wl_reply r = {.status = 200};
    if (same(s, p, "/ok")) {
        r.content = content;
    } else if (same(s, p, "/release")) {
        atomic_store(&released, true);
        r.close = true;
    } else {
        r.stream = (struct wl_stream){.produce = produce, .context = (void *)h, .length = 3};
        if (same(s, p, "/stream") || same(s, p, "/stream/fail") || same(s, p, "/stream/empty"))
            r.stream.length = SIZE_MAX;
        if (same(s, p, "/stream/over")) r.stream.length = 2;
        if (same(s, p, "/stream/tail") || same(s, p, "/stream/tail-short"))
            r.stream.trailer = (struct wl_header){"X-End", "yes"};
        if (same(s, p, "/hold") || same(s, p, "/hold-fail")) r.close = true;
    }
    return r;
}

static struct wl_reply target(void *ctx, const struct wl_head *h, const struct wl_body *body,
                              struct wl_bytes content)
{
    (void)ctx; (void)body;
    static const struct wl_header ok = {"X-Test", "yes"}, planned = {"X-Test", "planned"};
    static const struct wl_header errors[] = {
        {"Content-Length", "3"}, {"Transfer-Encoding", "chunked"}, {"X-Test", "a\nb"}
    };
    const struct wl_section *s = &h->section;
    struct wl_span path = h->target.path;
    if (same(s, path, "/ok"))
        return (struct wl_reply){.status = 200, .content = content, .fields = &ok, .count = 1};
    if (same(s, path, "/name/Upgrade")) {
        static const struct wl_header upgrade = {"Upgrade", "fixture/1"};
        return (struct wl_reply){.status = 200, .fields = &upgrade, .count = 1};
    }
    if (same(s, path, "/reset")) return (struct wl_reply){.status = 205};
    const char *bad[] = {"/length", "/coding", "/newline"};
    for (unsigned i = 0; i < 3; i++)
        if (same(s, path, bad[i]))
            return (struct wl_reply){.status = 200, .fields = errors + i, .count = 1};
    const uint8_t *text = s->bytes + path.start;
    bool empty = path.len == 10 && !memcmp(text, "/empty/", 7);
    if (empty || (path.len == 4 && text[0] == '/')) {
        unsigned code = 0;
        for (size_t i = path.len - 3; i < path.len; i++) {
            if (text[i] < '0' || text[i] > '9') return (struct wl_reply){.status = 200};
            code = code * 10 + text[i] - '0';
        }
        return (struct wl_reply){.status = code, .fields = &planned, .count = 1,
                                 .content = {(const uint8_t *)"abc", empty ? 0 : 3}};
    }
    struct wl_span value = {0};
    if (same(&h->section, h->target.path, "/authority")) value = h->target.authority;
    if (same(&h->section, h->target.path, "/host")) {
        struct wl_field f;
        for (size_t i = 0; wl_request_field(h, i, &f); i++) {
            if (wl_matches(wl_view(&h->section, f.name), "host")) {
                assert(!value.len);
                value = f.value;
            }
        }
    }
    return (struct wl_reply){.status = 200, .content = {h->section.bytes + value.start, value.len}};
}

static struct wl_reply direct(void *ctx, const struct wl_head *h, const struct wl_body *body,
                              struct wl_bytes content)
{
    if (same(&h->section, h->target.path, "/health"))
        return (struct wl_reply){.status = 200, .content = {(const uint8_t *)"ok\n", 3}};
    return wl_echo(ctx, h, body, content);
}

static enum wl_admission admission(void *ctx, const struct wl_head *h, bool eligible)
{
    (void)ctx;
    if (h->target.form == WL_AUTHORITY) return eligible ? WL_ADMIT : WL_FORBID;
    if (eligible && same(&h->section, h->target.path, "/handoff")) return WL_ADMIT;
    return WL_NOT_FOUND;
}

static bool relay(void *ctx, struct wl_channel *channel)
{
    (void)ctx;
    uint8_t data[WL_BLOCK];
    int n;
    while ((n = wl_receive(channel, data, sizeof data)) > 0)
        if (!wl_send(channel, (struct wl_bytes){data, (size_t)n})) return false;
    return n == 0;
}

static struct wl_reply handoff(void *ctx, const struct wl_head *h, const struct wl_body *body,
                               struct wl_bytes content)
{
    (void)ctx; (void)body; (void)content;
    return (struct wl_reply){.status = h->target.form == WL_AUTHORITY ? 200 : 101, .owner = relay};
}

static struct wl_header planned[97];

static struct wl_reply required(void *context, unsigned index)
{
    (void)context;
    (void)index;
    return (struct wl_reply){.status = 426, .fields = planned, .count = 1,
                             .content = {(const uint8_t *)"abc", 3}};
}

static bool abc(void *context, struct wl_writer *writer, size_t offset)
{
    (void)context;
    return offset || wl_write(writer, (struct wl_bytes){(const uint8_t *)"abc", 3});
}

static struct wl_reply upgrade_required(void *ctx, const struct wl_head *h,
                                        const struct wl_body *body, struct wl_bytes content)
{
    (void)body;
    (void)content;
    static const struct wl_header link = {"Link", "</style.css>"};
    static const struct wl_header named = {"Upgrade", "fixture/1"};
    const struct wl_section *s = &h->section;
    struct wl_span p = h->target.path;
    struct wl_reply r = required(ctx, 0);
    if (same(s, p, "/hint"))
        return (struct wl_reply){.status = 103, .next = required, .fields = &link, .count = 1};
    if (same(s, p, "/other")) r.status = 200;
    if (same(s, p, "/named")) r.fields = &named;
    if (same(s, p, "/count/96")) r.count = 96;
    if (same(s, p, "/count/97")) r.count = 97;
    bool unknown = same(s, p, "/stream");
    bool tail = same(s, p, "/tail");
    if (unknown || tail || same(s, p, "/fixed")) {
        r.content = (struct wl_bytes){0};
        r.stream.produce = abc;
        r.stream.length = unknown ? SIZE_MAX : 3;
        if (tail) r.stream.trailer = (struct wl_header){"X-End", "yes"};
    }
    return r;
}

static bool upgrade_record(void *context, struct wl_writer *writer, enum wl_record event,
                           struct wl_bytes input, const struct wl_body *body)
{
    (void)input;
    (void)body;
    return event != WL_OPEN_RECORD || abc(context, writer, 0);
}

static struct wl_reply upgrade_pull(void *ctx, const struct wl_head *h,
                                    struct wl_upload *upload, const struct wl_body *body)
{
    if (same(&h->section, h->target.path, "/duplex"))
        return (struct wl_reply){.status = 426, .fields = planned, .count = 1,
                                 .stream = {.duplex = upgrade_record, .length = SIZE_MAX}};
    uint8_t bytes[WL_BLOCK];
    int n;
    while ((n = wl_read(upload, bytes, sizeof bytes)) > 0) {}
    if (n < 0) return (struct wl_reply){.status = 400, .close = true};
    return upgrade_required(ctx, h, body, (struct wl_bytes){0});
}

int main(int argc, char **argv)
{
    if (argc < 2 || argc > 5) return 2;
    struct wl_settings settings = wl_settings(wl_echo);
    char *end;
    if (argc == 5 && !strcmp(argv[1], "--upgrade-required")) {
        for (unsigned i = 0; i < 97; i++)
            planned[i] = (struct wl_header){"X-Test", "planned"};
        settings.http.handle = upgrade_required;
        if (strcmp(argv[3], "-")) settings.http.selection.protocol = argv[3];
        if (!strcmp(argv[4], "streaming")) settings.pull = upgrade_pull;
        else if (strcmp(argv[4], "buffered")) return 2;
        argv++;
        argc = 2;
    } else if (argc == 5) {
        if (strcmp(argv[1], "--scale")) return 2;
        long workers = strtol(argv[4], &end, 10);
        if (*end || workers < 1 || workers > 256) return 2;
        settings.workers = (unsigned)workers;
        argc--;
    }
    if (argc == 4 && !strcmp(argv[1], "--targets") && !strcmp(argv[2], "--server-handoff")) {
        argv++;
        argc--;
    }
    if (argc == 4 && !strcmp(argv[1], "--scale")) {
        long slots = strtol(argv[3], &end, 10);
        if (*end || slots < 1 || slots > 65535) return 2;
        settings.slots = (unsigned)slots;
        settings.http.handle = store;
        argc--;
    } else if (argc == 4) return 2;
    else if (argc == 3 && argv[1][0] != '-') {
        long limit = strtol(argv[2], &end, 10);
        if (*end || limit < 0 || limit > 65535) return 2;
        settings.per_address = (unsigned)limit;
        argc--;
    } else if (argc == 3) {
        if (!strcmp(argv[1], "--targets")) {
            settings.http.handle = target;
            settings.http.requests = 2;
            settings.http.body_limit = 3;
        } else if (!strcmp(argv[1], "--direct")) {
            settings.http.handle = direct;
        } else if (!strcmp(argv[1], "--handoff") || !strcmp(argv[1], "--server-handoff")) {
            settings.http.handle = handoff;
            settings.http.admit = admission;
        } else if (!strcmp(argv[1], "--stream")) {
            settings.http.handle = streaming;
        } else if (!strcmp(argv[1], "--admission")) {
            settings.http.handle = streaming;
            settings.http.body_limit = 3;
            settings.body_budget = 4;
        } else if (!strcmp(argv[1], "--store")) {
            settings.http.handle = store;
            settings.workers = settings.slots = 8;
        } else if (!strcmp(argv[1], "--replies")) {
            settings.http.handle = replaceable;
            settings.http.body_limit = sizeof ((struct snapshot *)0)->bytes;
            settings.slots = READERS;
        } else if (!strcmp(argv[1], "--single")) {
            settings.http.handle = store;
            settings.workers = 1;
        } else if (!strcmp(argv[1], "--small")) {
            settings.workers = 2;
            settings.slots = 8;
        } else return 2;
    }
    long port = strtol(argv[argc-1], &end, 10);
    if (*end || port < 1 || port > 65535) return 2;
    char authority[32];
    snprintf(authority, sizeof authority, "localhost:%ld", port);
    if (settings.http.handle == handoff)
        settings.http.selection = (struct wl_selection){authority, "fixture/1"};
    struct sockaddr_in addr = {.sin_family = AF_INET, .sin_port = htons((uint16_t)port),
                               .sin_addr.s_addr = htonl(INADDR_LOOPBACK)};
    struct key *keys = NULL;
    if (settings.http.handle == replaceable) {
        keys = calloc(2, sizeof *keys);
        if (!keys) return 1;
        settings.http.context = keys;
    }
    struct wl_listener *l = wl_bind(settings, addr);
    if (!l) { free(keys); return 1; }
    int result = wl_serve(l);
    wl_destroy(l);
    free(keys);
    return result ? 1 : 0;
}
