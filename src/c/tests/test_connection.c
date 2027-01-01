#define _POSIX_C_SOURCE 200809L
#include "echo.h"
#include "http_date.h"
#include <assert.h>
#include <stdio.h>
#include <string.h>

static struct wl_connection c;
static unsigned calls;
static uint8_t retained[16];

static struct wl_reply handler(void *context, const struct wl_head *head,
                               const struct wl_body *body, struct wl_bytes content)
{
    assert(context == &calls);
    calls++;
    if (calls == 1 && content.len == 3) memcpy(retained, content.data, 3);
    return wl_echo(NULL, head, body, content);
}

static struct wl_cursor bytes(const char *s)
{
    return (struct wl_cursor){(const uint8_t *)s, strlen(s), 0};
}

static void start(unsigned quota)
{
    calls = 0;
    struct wl_config cfg = wl_defaults(handler);
    cfg.requests = quota;
    cfg.context = &calls;
    assert(wl_open(&c, cfg, 0));
}

static void partial(struct wl_cursor *in, uint64_t now)
{
    size_t pos = in->pos;
    while (c.stage == WL_REPLY_HEAD || c.stage == WL_REPLY_DATA || c.stage == WL_GRANT) {
        assert(wl_drive(&c, in, false, now) == WL_WRITE);
        assert(in->pos == pos && c.output.len);
        assert(wl_written(&c, 1, now));
    }
}

#define POST "POST /echo HTTP/1.1\r\nHost: x\r\n"
#define GET "GET / HTTP/1.1\r\nHost: x\r\n\r\n"
static void pipeline(void)
{
    start(2);
    struct wl_cursor in = bytes(POST "Expect: 100-continue\r\nContent-Length: 3\r\n\r\nabc"
                                POST "Content-Length: 3\r\n\r\ndef" GET);
    assert(wl_drive(&c, &in, false, 1) == WL_WRITE && c.stage == WL_GRANT);
    assert(c.output.len == 25 && !memcmp(c.output.data, "HTTP/1.1 100 Continue\r\n\r\n", 25));
    assert(!calls && in.data[in.pos] == 'a');
    partial(&in, 2);
    assert(wl_drive(&c, &in, false, 3) == WL_WRITE && calls == 1);
    assert(!memcmp(c.pending.data, "abc", 3));
    partial(&in, 4);
    assert(c.exchange.remaining == 1 && c.stage == WL_READING_HEAD);
    assert(wl_drive(&c, &in, false, 5) == WL_WRITE && calls == 2);
    assert(!memcmp(c.pending.data, "def", 3));
    assert(strstr((const char *)c.header, "Connection: close\r\n"));
    partial(&in, 6);
    assert(wl_drive(&c, &in, false, 7) == WL_FINISH);
    assert(in.n - in.pos == sizeof GET - 1);
    wl_dispose(&c);
    assert(!memcmp(retained, "abc", 3) && !c.storage);
}

static void deadlines(void)
{
    start(1);
    struct wl_cursor in = bytes("GET / HTTP/1.1\r\n");
    assert(wl_drive(&c, &in, false, 9999) == WL_READ && c.deadline == 10000);
    in = bytes("Host: x\r\n\r\n");
    assert(wl_drive(&c, &in, false, 10000) == WL_DROP && !calls && !in.pos);
    wl_dispose(&c);

    static const uint8_t data[65536];
    for (unsigned late = 0; late <= 1; late++) {
        start(1);
        in = bytes(POST "Content-Length: 65537\r\n\r\n");
        assert(wl_drive(&c, &in, false, 1) == WL_READ && c.deadline == 30001);
        in = (struct wl_cursor){data, sizeof data - 1, 0};
        assert(wl_drive(&c, &in, false, 29999) == WL_READ && c.deadline == 30001);
        in = bytes("a");
        if (late) {
            assert(wl_drive(&c, &in, false, 30001) == WL_DROP && !in.pos);
        } else {
            assert(wl_drive(&c, &in, false, 30000) == WL_READ && c.deadline == 31001);
            in = bytes("b");
            assert(wl_drive(&c, &in, false, 31000) == WL_WRITE && calls == 1);
            assert(wl_written(&c, 1, 60999));
            assert(!wl_written(&c, 1, 61000) && c.stage == WL_BROKEN);
        }
        wl_dispose(&c);
    }
}

static struct wl_reply invalid(void *ctx, const struct wl_head *head,
                               const struct wl_body *body, struct wl_bytes content)
{
    (void)ctx; (void)head; (void)body; (void)content;
    static const struct wl_header field = {"Content-Length", "1"};
    return (struct wl_reply){.status = 200, .fields = &field, .count = 1};
}

static void replies(void)
{
    start(1);
    struct wl_cursor version = bytes("GET / HTTP/2.0\r\nHost: x\r\n\r\n");
    assert(wl_drive(&c, &version, false, 1) == WL_WRITE && !calls);
    assert(!memcmp(c.output.data, "HTTP/1.1 505 ", 13) && c.exchange.closing);
    static const char required[] = "HTTP/1.1 required\n";
    assert(c.pending.len == sizeof required - 1);
    assert(!memcmp(c.pending.data, required, c.pending.len));
    wl_dispose(&c);

    assert(wl_open(&c, wl_defaults(invalid), 0));
    struct wl_cursor in = bytes(GET);
    assert(wl_drive(&c, &in, false, 0) == WL_WRITE);
    assert(!memcmp(c.output.data, "HTTP/1.1 500 ", 13) && c.exchange.closing);
    wl_dispose(&c);
    start(2);
    in = bytes("HEAD / HTTP/1.1\r\nHost: x\r\n\r\n" GET);
    assert(wl_drive(&c, &in, false, 1) == WL_WRITE && !c.pending.len);
    assert(strstr((const char *)c.header, "Content-Length: 12\r\n"));
    partial(&in, 2);
    assert(wl_drive(&c, &in, false, 3) == WL_WRITE && c.pending.len == 12);
    wl_dispose(&c);
}

static enum wl_admission refuse_upload(void *ctx, const struct wl_head *head, bool eligible)
{
    assert(!eligible && head->options.invitation && head->plan.length == 3);
    return *(const enum wl_admission *)ctx;
}

static void admission(void)
{
    enum wl_admission choices[] = {WL_FORBID, WL_NOT_FOUND};
    const char *expected[] = {"HTTP/1.1 403 ", "HTTP/1.1 404 "};
    for (size_t i = 0; i < 2; i++) {
        start(2);
        atomic_size_t left = 3;
        c.available = &left;
        c.config.admit = refuse_upload;
        c.config.context = &choices[i];
        struct wl_cursor in = bytes(POST "Expect: 100-continue\r\nContent-Length: 3\r\n\r\nabc" GET);
        assert(wl_drive(&c, &in, false, 1) == WL_WRITE);
        assert(c.stage == WL_REPLY_HEAD && !memcmp(c.output.data, expected[i], 13));
        assert(!calls && left == 3 && !c.storage && in.n - in.pos == 3 + sizeof GET - 1);
        partial(&in, 2);
        assert(wl_drive(&c, &in, false, 3) == WL_FINISH);
        wl_dispose(&c);
    }
}

static void budget(void)
{
    atomic_size_t left = 3;
    start(1);
    c.available = &left;
    struct wl_cursor last = bytes(POST "Content-Length: 3\r\n\r\nabc");
    assert(wl_drive(&c, &last, false, 1) == WL_WRITE && left == 0);
    partial(&last, 2);
    assert(c.stage == WL_CLOSING && left == 3 && !c.storage);
    wl_dispose(&c);
    assert(left == 3);
    for (unsigned size = 3; size <= 4; size++) {
        start(2);
        c.available = &left;
        struct wl_cursor in = bytes(size == 3 ?
            POST "Content-Length: 3\r\nExpect: 100-continue\r\n\r\nabc" :
            POST "Content-Length: 4\r\nExpect: 100-continue\r\n\r\nabcd");
        assert(wl_drive(&c, &in, false, 1) == WL_WRITE);
        if (size == 3) {
            assert(c.stage == WL_GRANT && left == 0);
            partial(&in, 2);
            assert(wl_drive(&c, &in, false, 3) == WL_WRITE && left == 0);
            assert(c.capacity == 3);
            partial(&in, 4);
            assert(left == 3 && !c.storage && calls == 1);
        } else {
            assert(c.stage == WL_REPLY_HEAD && !memcmp(c.output.data, "HTTP/1.1 503 ", 13));
            assert(left == 3 && !calls && in.n - in.pos == 4);
        }
        wl_dispose(&c);
        assert(left == 3);
    }
}

static struct wl_reply finish_hint(void *context, unsigned index)
{
    assert(context == &calls && index == 1);
    calls++;
    return (struct wl_reply){.status = 200};
}

static struct wl_reply propose(void *context, const struct wl_head *head,
                               const struct wl_body *body, struct wl_bytes content)
{
    (void)head;
    (void)body;
    (void)content;
    static const struct wl_header link = {"Link", "</main.css>"};
    return (struct wl_reply){.status = 103, .fields = &link, .count = 1,
                             .next = finish_hint, .next_context = context};
}

static bool confirm(void *ok)
{
    return *(bool *)ok;
}

static struct wl_reply repeat_hint(void *context, unsigned index)
{
    assert(context == &calls && index == calls + 1);
    calls++;
    struct wl_reply r = propose(context, NULL, NULL, (struct wl_bytes){0});
    r.next = repeat_hint;
    return r;
}

static struct wl_reply legacy_hint(void *context, const struct wl_head *head,
                                   const struct wl_body *body, struct wl_bytes content)
{
    struct wl_reply r = propose(context, head, body, content);
    r.next = repeat_hint;
    return r;
}

static void legacy_limit(void)
{
    calls = 0;
    struct wl_config cfg = wl_defaults(legacy_hint);
    cfg.context = &calls;
    cfg.max_interim = 1;
    assert(wl_open(&c, cfg, 0));
    struct wl_cursor in = bytes("GET / HTTP/1.0\r\n\r\n");
    assert(wl_drive(&c, &in, false, 1) == WL_AGAIN && !calls);
    assert(wl_drive(&c, &in, false, 2) == WL_AGAIN && calls == 1);
    assert(wl_drive(&c, &in, false, 3) == WL_WRITE && calls == 1);
    assert(!memcmp(c.header, "HTTP/1.1 500 ", 13));
    assert(wl_written(&c, c.output.len, 4) && c.stage == WL_CLOSING);
    wl_dispose(&c);
}

static void hints(void)
{
    struct wl_config cfg = wl_defaults(propose);
    cfg.context = &calls;
    cfg.write_ms = 100;
    for (unsigned mode = 0; mode < 4; mode++) {
        calls = 0;
        assert(wl_open(&c, cfg, 0));
        struct wl_cursor in = bytes(GET GET);
        assert(wl_drive(&c, &in, false, 1) == WL_WRITE && c.stage == WL_HINT);
        assert(wl_written(&c, 8, 2));
        assert(wl_drive(&c, &in, false, 3) == WL_WRITE && !calls);
        if (!mode) {
            assert(!wl_written(&c, c.output.len, 101));
        } else {
            assert(wl_written(&c, c.output.len, 4));
            assert(wl_drive(&c, &in, false, 5) == WL_FLUSH && !calls);
            bool ok = mode > 1;
            assert(wl_publish(&c, &in, (struct wl_transport){.context = &ok, .flush = confirm}) == ok);
            if (ok) {
                assert(wl_drive(&c, &in, false, 6) == WL_AGAIN && calls == 1);
                assert(c.deadline == 101 && c.stage == WL_REPLY_HEAD);
                assert(wl_drive(&c, &in, false, 100) == WL_WRITE);
                if (mode == 3) {
                    assert(wl_written(&c, c.output.len, 100));
                    assert(c.stage == WL_READING_HEAD && !c.interim && !c.hints);
                } else assert(wl_drive(&c, &in, false, 101) == WL_DROP);
            }
        }
        if (mode < 2) assert(!calls && wl_drive(&c, &in, false, 102) == WL_DROP);
        assert(in.pos == sizeof GET - 1);
        wl_dispose(&c);
    }
}

static atomic_int outcome;
static unsigned events;

static bool consume(void *context, struct wl_writer *w, enum wl_record event,
                    struct wl_bytes data, const struct wl_body *body)
{
    assert(context == &events && (unsigned)event == events++);
    if (event == WL_END_RECORD) assert(body->phase == WL_FINISHED);
    return wl_write(w, data);
}

static struct wl_reply transfer(void *context, struct wl_connection *conn, uint64_t *now)
{
    (void)context;
    assert(conn == &c && *now == 1);
    return (struct wl_reply){.status = 200, .outcome = &outcome,
        .stream = {.length = SIZE_MAX, .duplex = consume, .context = &events}};
}

static void duplex(void)
{
    for (unsigned mode = 0; mode < 4; mode++) {
        events = 0;
        outcome = WL_PENDING;
        struct wl_config cfg = wl_defaults(wl_echo);
        cfg.body_ms = mode ? 20 : 10;
        cfg.write_ms = mode ? 10 : 20;
        assert(wl_open(&c, cfg, 0));
        c.pull = transfer;
        struct wl_cursor in = bytes(POST "Content-Length: 1\r\n\r\n");
        assert(wl_drive(&c, &in, false, 1) == WL_WRITE && c.deadline == 11);
        struct wl_transport transport = {.flush = confirm};
        bool ok = true;
        transport.context = &ok;
        assert(wl_written(&c, c.output.len, 2));
        assert(wl_drive(&c, &in, false, 2) == WL_FLUSH && events == 0);
        assert(wl_publish(&c, &in, transport));
        assert(wl_drive(&c, &in, false, 3) == WL_AGAIN && events == 1);
        assert(wl_drive(&c, &in, false, 3) == WL_READ);
        if (!mode) {
            assert(wl_drive(&c, &in, false, 11) == WL_DROP);
        } else {
            in = bytes("x" GET);
            assert(wl_drive(&c, &in, false, 4) == WL_AGAIN && events == 2);
            assert(wl_drive(&c, &in, false, 4) == WL_WRITE && c.output.len == 6);
            assert(!memcmp(c.output.data, "1\r\nx\r\n", 6));
            assert(wl_written(&c, 6, 5));
            ok = mode != 1;
            assert(wl_publish(&c, &in, transport) == ok);
            if (ok) {
                assert(wl_drive(&c, &in, false, 6) == WL_AGAIN && events == 3);
                assert(wl_drive(&c, &in, false, 7) == WL_AGAIN);
                assert(wl_drive(&c, &in, false, 8) == WL_WRITE && c.output.len == 5);
                assert(!memcmp(c.output.data, "0\r\n\r\n", 5));
                assert(wl_written(&c, 5, 9) && outcome == WL_PENDING);
                ok = mode == 3;
                assert(wl_publish(&c, &in, transport) == ok);
                if (ok) {
                    assert(wl_drive(&c, &in, false, 10) == WL_AGAIN);
                    assert(c.stage == WL_READING_HEAD && outcome == WL_WRITTEN);
                }
            }
            assert(in.pos == 1);
        }
        /* Mode 2 ends after the last chunk, so nothing is missing. */
        assert(c.partial == (mode < 2));
        wl_dispose(&c);
        assert(outcome == (mode == 3 ? WL_WRITTEN : WL_INTERRUPTED));
    }
}

static bool short_writer(void *context, struct wl_writer *writer, size_t offset)
{
    (void)context;
    return offset || wl_write(writer, (struct wl_bytes){(const uint8_t *)"a", 1});
}

static struct wl_reply short_reply(void *context, const struct wl_head *head,
                                   const struct wl_body *body, struct wl_bytes content)
{
    (void)context; (void)head; (void)body; (void)content;
    return (struct wl_reply){.status = 200, .outcome = &outcome, .stream = {
        .produce = short_writer, .length = 3, .trailer = {"X-End", "yes"}}};
}

static void short_close(void)
{
    outcome = WL_PENDING;
    struct wl_cursor in = bytes("GET / HTTP/1.1\r\nHost: x\r\nConnection: TE\r\nTE: trailers\r\n\r\n" GET);
    assert(wl_open(&c, wl_defaults(short_reply), 0));
    assert(wl_drive(&c, &in, false, 1) == WL_WRITE);
    assert(wl_written(&c, c.output.len, 2));
    assert(c.output.len == 6 && !memcmp(c.output.data, "1\r\na\r\n", 6));
    assert(wl_written(&c, 6, 3));
    assert(wl_drive(&c, &in, false, 4) == WL_FINISH && !c.output.len);
    /* Our producer failed. The client may still be reading. */
    assert(!c.partial && outcome == WL_INTERRUPTED && in.n - in.pos == sizeof GET - 1);
    wl_dispose(&c);
}

static bool letters(void *context, struct wl_writer *writer, size_t offset)
{
    (void)context;
    return offset == 3 || wl_write(writer, (struct wl_bytes){(const uint8_t *)"abc" + offset, 1});
}

/* The body is the kind of reply: plain, empty, counted, chunked or with a trailer. */
static struct wl_reply kinds(void *context, const struct wl_head *head,
                             const struct wl_body *body, struct wl_bytes content)
{
    (void)head; (void)body;
    struct wl_reply r = {.status = 200};
    char kind = *(const char *)context;
    if (kind == 'p') r.content = (struct wl_bytes){(const uint8_t *)"abc", 3};
    if (strchr("nct", kind)) {
        r.stream.produce = letters;
        r.stream.length = kind == 'n' ? 3 : SIZE_MAX;
    }
    if (kind == 't') r.stream.trailer = (struct wl_header){"X-End", "yes"};
    assert(!content.len);
    return r;
}

/* Send a reply by the byte. Time runs out as byte `late` goes out.
 * Return the bytes sent, and leave the connection as the deadline found it. */
static size_t cut_at(const char *kind, const char *request, size_t late)
{
    struct wl_config cfg = wl_defaults(kinds);
    cfg.context = (void *)kind;
    assert(wl_open(&c, cfg, 0));
    struct wl_cursor in = bytes(request);
    assert(wl_drive(&c, &in, false, 1) == WL_WRITE && !c.partial);
    size_t sent = 0;
    while (c.stage == WL_REPLY_HEAD || c.stage == WL_REPLY_DATA) {
        bool last = ++sent == late;
        assert(wl_written(&c, 1, last ? c.deadline : 2) == !last);
        if (last) {
            assert(c.stage == WL_BROKEN);
            break;
        }
    }
    return sent;
}

static void cut(void)
{
#define ASK " / HTTP/1.1\r\nHost: x\r\nConnection: TE\r\nTE: trailers\r\n\r\n"
    static const char *const requests[] = {"GET" ASK, "HEAD" ASK};
    for (const char *kind = "pentc"; *kind; kind++)
        for (unsigned i = 0; i < 2; i++) {
            size_t size = cut_at(kind, requests[i], 0);
            assert(c.stage == WL_READING_HEAD && !c.partial);
            wl_dispose(&c);
            for (size_t late = 1; late <= size; late++) {
                assert(cut_at(kind, requests[i], late) == late);
                assert(c.partial == (late < size));
                wl_dispose(&c);
            }
        }
    /* Only the close ends this one, so the client cannot tell which byte is last. */
    static const char old[] = "GET / HTTP/1.0\r\n\r\n";
    size_t size = cut_at("c", old, 0);
    assert(c.stage == WL_CLOSING && !c.partial);
    wl_dispose(&c);
    for (size_t late = 1; late <= size; late++) {
        assert(cut_at("c", old, late) == late && c.partial);
        wl_dispose(&c);
    }
}

int main(void)
{
    assert(!wl_http_date(-1));
    assert(!strcmp(wl_http_date(0), "Thu, 01 Jan 1970 00:00:00 GMT"));
    assert(!strcmp(wl_http_date(0), "Thu, 01 Jan 1970 00:00:00 GMT"));
    assert(!strcmp(wl_http_date(86400), "Fri, 02 Jan 1970 00:00:00 GMT"));
    assert(!strcmp(wl_http_date(86399), "Thu, 01 Jan 1970 23:59:59 GMT"));
    admission();
    budget();
    pipeline();
    deadlines();
    replies();
    legacy_limit();
    hints();
    cut();
    duplex();
    short_close();
    puts("connection checks passed");
}
