#define _POSIX_C_SOURCE 200809L
#include "connection.h"
#include "field.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "http_date.h"

static uint64_t until(uint64_t start, uint64_t ms)
{
    return ms > UINT64_MAX - start ? UINT64_MAX : start + ms;
}

struct wl_config wl_defaults(wl_handler handler)
{
    return (struct wl_config){16, handler, NULL, 100, WL_BODY_LIMIT, 10000, 30000, 30000, {0}, NULL};
}

static void reset(struct wl_connection *c, uint64_t now)
{
    c->owner = NULL;
    c->next = NULL;
    c->interim = c->hints = 0;
    c->stage = WL_READING_HEAD;
    c->deadline = until(now, c->config.head_ms);
    c->size = 0;
    c->partial = false;
    c->exchange = (struct wl_exchange){.remaining = c->exchange.remaining};
}

bool wl_open(struct wl_connection *c, struct wl_config config, uint64_t now)
{
    if (!config.max_interim || config.max_interim > 16 ||
        !config.handle || !config.requests || config.body_limit > WL_BODY_LIMIT ||
        !config.head_ms || !config.body_ms || !config.write_ms) return false;
    c->head = (struct wl_head){0};
    c->config = config;
    c->outcome = NULL;
    c->pull = NULL;
    c->transport = NULL;
    c->available = NULL;
    c->stop_at = NULL;
    c->charge = 0;
    c->storage = NULL;
    c->capacity = 0;
    c->exchange.remaining = config.requests;
    reset(c, now);
    return true;
}

static bool reserve(struct wl_connection *c)
{
    size_t bytes = c->head.plan.mode == WL_CHUNKS ? c->config.body_limit : c->head.plan.length;
    if (bytes && c->available) {
        size_t left = atomic_load(c->available);
        do {
            if (left < bytes) return false;
        } while (!atomic_compare_exchange_weak(c->available, &left, left - bytes));
    }
    c->charge = bytes;
    return true;
}

static void release(struct wl_connection *c)
{
    free(c->storage);
    c->storage = NULL;
    c->capacity = 0;
    if (c->charge && c->available) atomic_fetch_add(c->available, c->charge);
    c->charge = 0;
}

void wl_dispose(struct wl_connection *c)
{
    release(c);
    if (c->outcome) atomic_store(c->outcome, WL_INTERRUPTED);
    c->outcome = NULL;
    c->stage = WL_BROKEN;
}

static bool append(struct wl_connection *c, struct wl_bytes data)
{
    if (c->size > c->charge || data.len > c->charge - c->size) return false;
    size_t need = c->size + data.len;
    if (need > c->capacity) {
        size_t cap = c->capacity ? c->capacity : WL_BLOCK;
        while (cap < need) cap *= 2;
        if (cap > c->charge) cap = c->charge;
        uint8_t *next = realloc(c->storage, cap);
        if (!next) return false;
        c->storage = next;
        c->capacity = cap;
    }
    memcpy(c->storage + c->size, data.data, data.len);
    c->size = need;
    return true;
}

static bool is_head(const struct wl_head *h)
{
    struct wl_span m = h->plan.request.method;
    return m.len == 4 && !memcmp(h->section.bytes + m.start, "HEAD", 4);
}

static const char *reason(unsigned status)
{
    switch (status) {
    case 101: return "Switching Protocols";
    case 200: return "OK";
    case 204: return "";
    case 205: return "Reset Content";
    case 304: return "Not Modified";
    case 400: return "Bad Request";
    case 403: return "Forbidden";
    case 404: return "Not Found";
    case 405: return "Method Not Allowed";
    case 413: return "Content Too Large";
    case 414: return "URI Too Long";
    case 417: return "Expectation Failed";
    case 421: return "Misdirected Request";
    case 426: return "Upgrade Required";
    case 431: return "Request Header Fields Too Large";
    case 500: return "Internal Server Error";
    case 501: return "Not Implemented";
    case 503: return "Service Unavailable";
    case 505: return "HTTP Version Not Supported";
    default: return "";
    }
}

static bool valid_header(struct wl_header f)
{
    if (!f.name || !*f.name || !f.value) return false;
    size_t n = strnlen(f.name, WL_LINE);
    if (n > WL_LINE - 2) return false;
    for (size_t i = 0; i < n; i++) if (!wl_token((uint8_t)f.name[i])) return false;
    struct wl_cursor name = {(const uint8_t *)f.name, n, 0};
    if (wl_matches(name, "date") || wl_matches(name, "connection") ||
        wl_matches(name, "content-length") || wl_matches(name, "transfer-encoding") ||
        wl_matches(name, "upgrade") || wl_matches(name, "trailer")) return false;
    for (size_t i = 0; f.value[i]; i++) {
        uint8_t b = (uint8_t)f.value[i];
        if (i >= WL_LINE - n - 2 || (b < 32 && b != 9) || b == 127) return false;
    }
    return true;
}

static uint64_t stop_at(const struct wl_connection *c)
{
    return c->stop_at ? atomic_load(c->stop_at) : 0;
}

static bool protocol_name(const char *protocol)
{
    if (!protocol || !*protocol) return false;
    bool slash = false;
    for (size_t i = 0; protocol[i]; i++) {
        if (i >= WL_LINE - 9) return false;
        if (protocol[i] == '/' && !slash && i && protocol[i + 1]) slash = true;
        else if (!wl_token((uint8_t)protocol[i])) return false;
    }
    return true;
}

static bool stage(struct wl_connection *c, struct wl_reply reply, uint64_t now)
{
    unsigned status = reply.status;
    struct wl_stream stream = reply.stream;
    bool head = is_head(&c->head);
    if (stream.duplex && (!c->pull || head || c->hints || stream.produce ||
        stream.length != SIZE_MAX || c->head.target.form == WL_AUTHORITY)) return false;
    bool streaming = stream.produce || stream.duplex;
    bool tail = streaming && stream.trailer.name && !head && !c->head.plan.request.legacy &&
                c->head.options.te && c->head.options.trailers;
    bool unknown = streaming && stream.length == SIZE_MAX;
    bool chunked = (unknown || tail) && !head && !c->head.plan.request.legacy;
    bool switching = reply.owner != NULL;
    bool upgrade = status == 426 || (switching && c->head.target.form != WL_AUTHORITY);
    if (upgrade && !protocol_name(c->config.selection.protocol)) return false;
    bool length = !switching && status != 204 && status != 304 && !unknown && !chunked;
    if (streaming && (reply.content.len || status == 204 || status == 205 || status == 304))
        return false;
    if (tail && (!valid_header(stream.trailer) ||
        !((stream.trailer.name[0] == 'X' || stream.trailer.name[0] == 'x') &&
          stream.trailer.name[1] == '-'))) return false;
    bool close = stop_at(c) || reply.close || c->head.options.close || c->exchange.remaining <= 1 ||
                 c->exchange.closing || c->exchange.peer_closed;
    if (switching && (close || !c->exchange.eligible || streaming || reply.outcome ||
                      status != (upgrade ? 101u : 200u))) return false;
    if ((!switching && status < 200) || status > 599 || (reply.content.len && !reply.content.data) ||
        ((!length || status == 205) && reply.content.len) ||
        !wl_guard_table[(status == 204 ? 3 : 0) + length + chunked] ||
        reply.count > WL_FIELDS - 1u - length - (close && !upgrade) - chunked - tail - 2u * upgrade || (reply.count && !reply.fields))
        return false;
    const char *stamp = wl_http_date(time(NULL));
    if (!stamp) return false;
    char *dst = (char *)c->header;
    int wrote = snprintf(dst, sizeof c->header, "HTTP/1.1 %u %s\r\nDate: %s\r\n%s",
                         status, reason(status), stamp, close && !upgrade ? "Connection: close\r\n" : "");
    if (wrote < 0 || (size_t)wrote >= sizeof c->header) return false;
    size_t used = (size_t)wrote;
    if (upgrade) {
        wrote = snprintf(dst + used, sizeof c->header - used,
                         "Connection: %sUpgrade\r\nUpgrade: %s\r\n",
                         close ? "close, " : "", c->config.selection.protocol);
        if (wrote < 0 || (size_t)wrote >= sizeof c->header - used) return false;
        used += (size_t)wrote;
    }
    if (length) {
        wrote = snprintf(dst + used, sizeof c->header - used,
                         "Content-Length: %zu\r\n", stream.produce ? stream.length : reply.content.len);
        if (wrote < 0 || (size_t)wrote >= sizeof c->header - used) return false;
        used += (size_t)wrote;
    } else if (chunked) {
        wrote = snprintf(dst + used, sizeof c->header - used,
                         "Transfer-Encoding: chunked\r\n%s%s%s", tail ? "Trailer: " : "",
                         tail ? stream.trailer.name : "", tail ? "\r\n" : "");
        if (wrote < 0 || (size_t)wrote >= sizeof c->header - used) return false;
        used += (size_t)wrote;
    }
    for (size_t i = 0; i < reply.count; i++) {
        struct wl_header f = reply.fields[i];
        if (!valid_header(f)) return false;
        wrote = snprintf(dst + used, sizeof c->header - used, "%s: %s\r\n", f.name, f.value);
        if (wrote < 0 || (size_t)wrote >= sizeof c->header - used) return false;
        used += (size_t)wrote;
    }
    if (used > WL_SECTION - 2) return false;
    memcpy(dst + used, "\r\n", 3);
    c->output = (struct wl_bytes){c->header, used + 2};
    if (!tail) stream.trailer = (struct wl_header){0};
    c->owner = reply.owner;
    c->exchange.accepted = switching;
    c->stream = head ? (struct wl_stream){0} : stream;
    c->produced = 0;
    c->chunked = chunked;
    c->pending = head ? (struct wl_bytes){0} : reply.content;
    c->exchange.closing = close;
    if (stream.duplex) {
        uint64_t write_end = until(now, c->config.write_ms);
        if (write_end < c->deadline) c->deadline = write_end;
        c->records = WL_START_RECORDS;
    } else if (!c->hints) c->deadline = until(now, c->config.write_ms);
    c->stage = WL_REPLY_HEAD;
    return true;
}

static enum wl_io refuse(struct wl_connection *c, unsigned status, uint64_t now)
{
    static const uint8_t required[] = "HTTP/1.1 required\n";
    struct wl_reply reply = {.status = status, .close = true};
    if (status == 505) reply.content = (struct wl_bytes){required, sizeof required - 1};
    if (stage(c, reply, now)) return WL_WRITE;
    c->stage = WL_BROKEN;
    return WL_DROP;
}

static void begin_body(struct wl_connection *c, uint64_t now)
{
    c->stage = WL_READING_BODY;
    c->body_start = now;
    c->deadline = until(now, c->config.body_ms);
    wl_body_begin(&c->body, &c->head.plan);
}

/* Build a complete section before exposing any of it to the transport. */
static bool hint(struct wl_connection *c, struct wl_reply r, uint64_t now)
{
    if (r.status != 103 || !r.next || !r.fields || !r.count || r.count > WL_FIELDS ||
        r.close || r.content.len || r.stream.produce || r.stream.duplex || r.stream.trailer.name ||
        r.owner || r.outcome || c->head.target.form == WL_AUTHORITY ||
        c->body.phase != WL_FINISHED || c->interim >= c->config.max_interim) return false;
    static const char line[] = "HTTP/1.1 103 Early Hints\r\n";
    char *dst = (char *)c->header;
    memcpy(dst, line, sizeof line - 1);
    size_t used = sizeof line - 1;
    for (size_t i = 0; i < r.count; i++) {
        struct wl_header f = r.fields[i];
        if (!valid_header(f) || !f.value[strspn(f.value, " \t")] ||
            !wl_matches((struct wl_cursor){(const uint8_t *)f.name, strlen(f.name), 0}, "link"))
            return false;
        int n = snprintf(dst + used, sizeof c->header - used, "Link: %s\r\n", f.value);
        if (n < 0 || (size_t)n >= sizeof c->header - used) return false;
        used += (size_t)n;
    }
    if (used > WL_SECTION - 2) return false;
    memcpy(dst + used, "\r\n", 2);
    if (!c->hints) c->deadline = until(now, c->config.write_ms);
    c->interim++;
    c->hints++;
    c->next = r.next;
    c->next_context = r.next_context;
    c->output = (struct wl_bytes){c->header, used + 2};
    c->stage = c->head.plan.request.legacy ? WL_RESUME : WL_HINT;
    return true;
}

static enum wl_io respond(struct wl_connection *c, struct wl_reply reply, uint64_t now)
{
    if (reply.next || reply.status == 103) {
        if (hint(c, reply, now)) return c->stage == WL_HINT ? WL_WRITE : WL_AGAIN;
        if (reply.outcome) atomic_store(reply.outcome, WL_INTERRUPTED);
        return refuse(c, 500, now);
    }
    if (c->hints && reply.owner) return refuse(c, 500, now);
    if (reply.owner && (!c->exchange.eligible || stop_at(c) || c->body.phase != WL_FINISHED))
        return refuse(c, 403, now);
    if (!reply.owner && c->head.target.form == WL_AUTHORITY &&
        reply.status >= 200 && reply.status < 300) return refuse(c, 500, now);
    if (!stage(c, reply, now)) {
        if (reply.outcome) atomic_store(reply.outcome, WL_INTERRUPTED);
        return refuse(c, 500, now);
    }
    c->outcome = reply.outcome;
    return WL_WRITE;
}

static enum wl_io records(struct wl_connection *, struct wl_cursor *, bool, uint64_t);

enum wl_io wl_drive(struct wl_connection *c, struct wl_cursor *input, bool eof, uint64_t now)
{
    uint64_t stop = stop_at(c);
    if (stop && (now >= stop || c->stage == WL_READING_HEAD)) c->stage = WL_CLOSING;
    if (c->stage == WL_CLOSING) return WL_FINISH;
    if (c->stage == WL_BROKEN || now >= c->deadline) {
        c->stage = WL_BROKEN;
        return WL_DROP;
    }
    if (c->stage == WL_DUPLEX) return records(c, input, eof, now);
    if (c->stage == WL_SWITCHING || c->stage == WL_HINT_FLUSH ||
        c->stage == WL_DUPLEX_FLUSH) return WL_FLUSH;
    if (c->stage == WL_RESUME) {
        wl_continue next = c->next;
        c->next = NULL;
        struct wl_reply reply = next(c->next_context, c->hints);
        /* The continuation may have consumed the entire write budget. */
        return respond(c, reply, now) == WL_DROP ? WL_DROP : WL_AGAIN;
    }
    if (c->stage == WL_READING_HEAD) {
        unsigned result = wl_head_read(&c->head, input);
        if (result == WL_MORE) {
            if (!eof) return WL_READ;
            if (c->head.section.used) return refuse(c, 400, now);
            c->stage = WL_CLOSING;
            return WL_FINISH;
        }
        if (result != WL_COMPLETE) return refuse(c, result, now);
        struct wl_selection selection = c->config.selection;
        c->exchange.eligible = wl_can_switch(&c->head, &c->exchange, selection);
        if (c->head.target.form == WL_AUTHORITY) {
            if (!selection.authority) return refuse(c, 501, now);
            struct wl_span a = c->head.target.authority;
            if (a.len != strlen(selection.authority) ||
                memcmp(c->head.section.bytes + a.start, selection.authority, a.len))
                return refuse(c, 403, now);
            if (!c->exchange.eligible) return refuse(c, 400, now);
        }
        if (c->head.plan.length > c->config.body_limit) return refuse(c, 413, now);
        if (c->head.target.https) return refuse(c, 421, now);
        /* This load orders a validated head against shutdown. */
        if (stop_at(c)) {
            c->stage = WL_CLOSING;
            return WL_FINISH;
        }
        if (c->config.admit) {
            enum wl_admission choice = c->config.admit(c->config.context, &c->head,
                                                        c->exchange.eligible);
            if (choice == WL_NOT_FOUND) return refuse(c, 404, now);
            if (choice != WL_ADMIT) return refuse(c, 403, now);
        }
        if (!c->pull && !reserve(c)) return refuse(c, 503, now);
        if (c->head.options.invitation && (c->head.plan.length || c->head.plan.mode == WL_CHUNKS)) {
            static const uint8_t grant[] = "HTTP/1.1 100 Continue\r\n\r\n";
            c->output = (struct wl_bytes){grant, sizeof grant - 1};
            c->interim++;
            c->stage = WL_GRANT;
            c->deadline = until(now, c->config.write_ms);
            return WL_WRITE;
        }
        begin_body(c, now);
    }
    if (c->stage != WL_READING_BODY) return WL_WRITE;
    struct wl_reply reply;
    if (c->pull) {
        reply = c->pull(c->transport, c, &now);
        if (c->stage == WL_BROKEN) return WL_DROP;
        if (c->body.phase == WL_FAILED) return refuse(c, c->body.error, now);
        if (c->body.phase != WL_FINISHED && !reply.stream.duplex) reply.close = true;
        if (reply.stream.duplex && now >= c->deadline) {
            if (reply.outcome) atomic_store(reply.outcome, WL_INTERRUPTED);
            c->stage = WL_BROKEN;
            return WL_DROP;
        }
    } else {
        for (;;) {
            struct wl_span block;
            enum wl_event event = wl_body_read(&c->body, input, eof, &block);
            if (event == WL_INPUT) return WL_READ;
            if (event == WL_ABORT) return refuse(c, c->body.error, now);
            if (event == WL_END) break;
            if (block.len > c->config.body_limit - c->size) return refuse(c, 413, now);
            if (!append(c, (struct wl_bytes){input->data + block.start, block.len}))
                return refuse(c, 503, now);
            c->deadline = until(until(c->body_start, c->config.body_ms), (c->size / 65536) * 1000);
        }
        c->exchange.peer_closed = eof && input->pos == input->n;
        reply = c->config.handle(c->config.context, &c->head, &c->body,
                                                 (struct wl_bytes){c->storage, c->size});
    }
    return respond(c, reply, now);
}

struct wl_writer {
    struct wl_connection *c;
    bool failed, emitted;
};

bool wl_write(struct wl_writer *w, struct wl_bytes data)
{
    struct wl_connection *c = w->c;
    if (w->failed) return false;
    if (!data.len) return true;
    if (w->emitted || !data.data || data.len > WL_BLOCK ||
        data.len > c->stream.length - c->produced) {
        w->failed = true;
        return false;
    }
    uint8_t *dst = c->header;
    size_t size = 0;
    if (c->chunked) {
        int n = snprintf((char *)dst, sizeof c->header, "%zx\r\n", data.len);
        if (n < 0 || (size_t)n > sizeof c->header - WL_BLOCK - 2) {
            w->failed = true;
            return false;
        }
        size = (size_t)n;
    }
    memcpy(dst + size, data.data, data.len);
    size += data.len;
    if (c->chunked) {
        memcpy(dst + size, "\r\n", 2);
        size += 2;
    }
    c->output = (struct wl_bytes){dst, size};
    c->produced += data.len;
    w->emitted = true;
    return true;
}

static bool last_chunk(struct wl_connection *c)
{
    struct wl_stream *s = &c->stream;
    if (c->chunked) {
        struct wl_header t = s->trailer;
        int n = snprintf((char *)c->header, sizeof c->header, "0\r\n%s%s%s%s\r\n",
                         t.name ? t.name : "", t.name ? ": " : "", t.name ? t.value : "",
                         t.name ? "\r\n" : "");
        if (n < 0 || (size_t)n >= sizeof c->header) return false;
        c->output = (struct wl_bytes){c->header, (size_t)n};
    }
    return true;
}

static bool produce(struct wl_connection *c)
{
    struct wl_writer writer = {.c = c};
    struct wl_stream *s = &c->stream;
    if (!s->produce(s->context, &writer, c->produced) || writer.failed) return false;
    if (writer.emitted) return true;
    if (s->length != SIZE_MAX && c->produced != s->length) return false;
    s->produce = NULL;
    return last_chunk(c);
}

static void complete(struct wl_connection *c, uint64_t now)
{
    release(c);
    c->partial = false;
    if (c->outcome) atomic_store(c->outcome, WL_WRITTEN);
    c->outcome = NULL;
    c->exchange.written = c->exchange.flushed = true;
    if (stop_at(c) || c->exchange.closing || wl_after_reply(&c->head, &c->body, &c->exchange) != WL_REUSE)
        c->stage = WL_CLOSING;
    else {
        /* The scanner writes a prefix. Keep the whole head zero-initialized
         * for the next request without rewriting the untouched 64 KiB tail. */
        struct wl_head *h = &c->head;
        _Static_assert(offsetof(struct wl_head, section.bytes) == 0, "section bytes first");
        memset(h->section.bytes, 0, h->section.used);
        size_t start = sizeof h->section.bytes;
        memset((unsigned char *)h + start, 0, sizeof *h - start);
        c->exchange.remaining--;
        reset(c, now);
    }
}

/* Alternate one bounded input event with at most one output block. Never
 * borrow input across a wait. Only a successful END permits the terminator. */
static enum wl_io records(struct wl_connection *c, struct wl_cursor *input, bool eof, uint64_t now)
{
    if (c->records == WL_RECORDS_DONE) {
        complete(c, now);
        return WL_AGAIN;
    }
    if (c->records == WL_LAST_CHUNK) {
        if (!last_chunk(c)) goto failed;
        c->records = WL_RECORDS_DONE;
        if (c->chunked) c->stage = WL_REPLY_DATA;
        else c->partial = false;
        return WL_AGAIN;
    }
    struct wl_bytes data = {0};
    enum wl_record record = WL_OPEN_RECORD;
    if (c->records == WL_READ_RECORDS) {
        struct wl_span block;
        enum wl_event event = wl_body_read(&c->body, input, eof, &block);
        if (event == WL_INPUT) return WL_READ;
        if (event == WL_ABORT) goto failed;
        if (event == WL_PAYLOAD) {
            if (block.len > c->config.body_limit - c->size) goto failed;
            c->size += block.len;
            data = (struct wl_bytes){input->data + block.start, block.len};
            record = WL_DATA_RECORD;
        } else {
            record = WL_END_RECORD;
            c->exchange.peer_closed = eof && input->pos == input->n;
        }
    }
    struct wl_writer writer = {.c = c};
    if (!c->stream.duplex(c->stream.context, &writer, record, data, &c->body) ||
        writer.failed) goto failed;
    c->records = record == WL_END_RECORD ? WL_LAST_CHUNK : WL_READ_RECORDS;
    if (writer.emitted) c->stage = WL_REPLY_DATA;
    return WL_AGAIN;
failed:
    /* The application or the upload ended it. The client may still be reading. */
    c->partial = false;
    c->stage = WL_BROKEN;
    return WL_DROP;
}

/* Whether the last byte of a reply is out once the output is empty. */
static bool whole(const struct wl_connection *c)
{
    if (c->output.len) return false;
    if (c->owner) return true;
    if (c->stage == WL_REPLY_HEAD && c->pending.len) return false;
    if (c->stream.duplex) return c->records == WL_RECORDS_DONE;
    return !c->stream.produce || (!c->chunked && c->produced == c->stream.length);
}

bool wl_written(struct wl_connection *c, size_t sent, uint64_t now)
{
    if ((c->stage != WL_REPLY_HEAD && c->stage != WL_REPLY_DATA && c->stage != WL_GRANT &&
         c->stage != WL_HINT) ||
        !sent || sent > c->output.len) {
        c->stage = WL_BROKEN;
        return false;
    }
    c->output.data += sent;
    c->output.len -= sent;
    /* Note what is out before the clock can end it. A whole reply that
     * goes out a moment late is still whole (spec/TEARDOWN.md). */
    if (c->stage == WL_REPLY_HEAD || c->stage == WL_REPLY_DATA) c->partial = !whole(c);
    if (now >= c->deadline) {
        c->stage = WL_BROKEN;
        return false;
    }
    if (c->output.len) return true;
    if (c->stage == WL_HINT) {
        c->stage = WL_HINT_FLUSH;
    } else if (c->stage == WL_GRANT) {
        begin_body(c, now);
    } else if (c->owner) {
        c->exchange.written = true;
        c->stage = WL_SWITCHING;
    } else if (c->stream.duplex) {
        c->stage = WL_DUPLEX_FLUSH;
    } else if (c->stage == WL_REPLY_HEAD && c->pending.len) {
        c->stage = WL_REPLY_DATA;
        c->output = c->pending;
    } else {
        if (c->stream.produce) {
            if (!produce(c)) {
                /* The previous send succeeded. End HTTP without a last
                 * chunk, but still let the transport shut down and drain. */
                c->output = (struct wl_bytes){0};
                c->partial = false;
                release(c);
                if (c->outcome) atomic_store(c->outcome, WL_INTERRUPTED);
                c->outcome = NULL;
                c->stage = WL_CLOSING;
                return true;
            }
            if (c->output.len) {
                c->stage = WL_REPLY_DATA;
                return true;
            }
        }
        complete(c, now);
    }
    return true;
}

struct wl_channel {
    struct wl_cursor *input;
    struct wl_transport io;
    bool failed;
};

int wl_receive(struct wl_channel *ch, uint8_t *data, size_t size)
{
    if (ch->failed || !data || !size) return -1;
    if (size > WL_BLOCK) size = WL_BLOCK;
    size_t used = 0;
    while (used < size && ch->input->pos < ch->input->n) {
        if (!wl_take(ch->input, data + used)) return -1;
        used++;
    }
    if (used) return (int)used;
    int n = ch->io.read(ch->io.context, data, size);
    if (n < 0 || (size_t)n > size) {
        ch->failed = true;
        return -1;
    }
    return n;
}

bool wl_send(struct wl_channel *ch, struct wl_bytes bytes)
{
    if (!ch->failed && (!bytes.len || bytes.data) && ch->io.send(ch->io.context, bytes) &&
        ch->io.flush(ch->io.context)) return true;
    ch->failed = true;
    return false;
}

bool wl_publish(struct wl_connection *c, struct wl_cursor *input, struct wl_transport io)
{
    if (c->stage == WL_HINT_FLUSH || c->stage == WL_DUPLEX_FLUSH) {
        bool hint = c->stage == WL_HINT_FLUSH;
        c->stage = WL_BROKEN;
        if (!io.flush || !io.flush(io.context)) return false;
        c->stage = hint ? WL_RESUME : WL_DUPLEX;
        return true;
    }
    if (c->stage != WL_SWITCHING || !c->owner) return false;
    c->stage = WL_BROKEN;
    if (!io.read || !io.send || !io.flush || !io.flush(io.context) || stop_at(c)) return false;
    c->exchange.flushed = true;
    if (wl_after_reply(&c->head, &c->body, &c->exchange) != WL_HANDOVER) return false;
    struct wl_channel channel = {.input = input, .io = io};
    if (!c->owner(c->config.context, &channel) || channel.failed) return false;
    c->stage = WL_CLOSING;
    return true;
}
