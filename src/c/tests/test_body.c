#include "body.h"
#include <assert.h>
#include <stdio.h>
#include <string.h>

static struct wl_body body;

static void chunked(void)
{
    wl_body_begin(&body, &(struct wl_plan){.mode = WL_CHUNKS});
}

static enum wl_event drain(struct wl_cursor *c, bool eof)
{
    struct wl_span span;
    enum wl_event result;
    do {
        result = wl_body_read(&body, c, eof, &span);
        if (result == WL_PAYLOAD)
            assert(span.len && span.len <= WL_BLOCK && span.start + span.len == c->pos);
    } while (result == WL_PAYLOAD);
    return result;
}

static void lean_prefixes(void)
{
    uint8_t wire[256], data[256];
    size_t n = fread(wire, 1, sizeof wire, stdin);
    assert(n && n < sizeof wire && feof(stdin));
    chunked();
    struct wl_cursor c = {wire, 0, 0};
    size_t written = 0;
    for (size_t i = 0; i <= n; i++) {
        c.n = i;
        struct wl_span span;
        enum wl_event event;
        while ((event = wl_body_read(&body, &c, false, &span)) == WL_PAYLOAD) {
            assert(span.len == 1 && written < sizeof data);
            data[written++] = wire[span.start];
        }
        assert(c.pos == i && (event == WL_END || event == WL_INPUT));
        printf("%d ", event == WL_END);
        for (size_t j = 0; j < written; j++) printf("%02x", data[j]);
        putchar('\n');
    }
}

static void trailers(void)
{
    static const uint8_t wire[] = "1\r\na\r\n0\r\nX-N: \ta:b \r\nx-n:\xff\r\n\r\nNEXT";
    size_t end = sizeof wire - 1 - 4;
    for (size_t i = 0; i <= end; i++) {
        chunked();
        struct wl_cursor c = {wire, i, 0};
        struct wl_field field;
        if (i < end) {
            assert(drain(&c, false) == WL_INPUT && c.pos == i);
            assert(!wl_trailer(&body, 0, &field));
        }
        c.n = sizeof wire - 1;
        assert(drain(&c, false) == WL_END && c.pos == end);
        assert(body.decoded == 1 && body.metadata == 10);
        assert(wl_trailer(&body, 0, &field));
        const uint8_t *bytes = body.trailers.bytes;
        assert(field.name.len == 3 && !memcmp(bytes + field.name.start, "x-n", 3));
        assert(field.value.len == 3 && !memcmp(bytes + field.value.start, "a:b", 3));
        assert(wl_trailer(&body, 1, &field));
        assert(field.value.len == 1 && bytes[field.value.start] == 255);
        assert(!wl_trailer(&body, 2, &field));
        if (i < end) {
            chunked();
            c = (struct wl_cursor){wire, i, 0};
            assert(drain(&c, true) == WL_ABORT && body.error == 400);
            assert(!wl_trailer(&body, 0, &field));
        }
    }
}

static void reject(const char *text, unsigned status)
{
    chunked();
    struct wl_cursor c = {(const uint8_t *)text, strlen(text), 0};
    assert(drain(&c, true) == WL_ABORT && body.error == status);
    size_t stopped = c.pos;
    assert(drain(&c, false) == WL_ABORT && c.pos == stopped);
    struct wl_field field;
    assert(!wl_trailer(&body, 0, &field));
}

static void budgets(void)
{
    uint8_t line[WL_LINE + 8];
    memset(line, '0', sizeof line);
    for (int delta = -1; delta <= 1; delta++) {
        chunked();
        for (int i = 0; i < 128; i++) {
            size_t cost = i < 127 ? 8192 : 8187 + delta;
            memcpy(line + cost - 5, "1\r\nz\r\n", 6);
            struct wl_cursor c = {line, cost + 1, 0};
            assert(drain(&c, false) == WL_INPUT);
            memset(line + cost - 5, '0', 6);
        }
        struct wl_cursor last = {(const uint8_t *)"0\r\n\r\n", 5, 0};
        assert(drain(&last, false) == (delta > 0 ? WL_ABORT : WL_END));
        if (delta > 0) assert(body.error == 400);
        else assert(body.metadata == (size_t)(WL_METADATA + delta));
    }
    chunked();
    struct wl_cursor c = {line, WL_LINE + 1, 0};
    assert(drain(&c, false) == WL_ABORT && body.error == 400);
    wl_body_begin(&body, &(struct wl_plan){.mode = WL_FIXED, .length = WL_LINE + 2});
    c = (struct wl_cursor){line, sizeof line, 0};
    assert(drain(&c, true) == WL_END && c.pos == WL_LINE + 2);
}

int main(void)
{
    lean_prefixes();
    trailers();
    budgets();
    reject("1;x=y\r\na\r\n0\r\n\r\n", 400);
    reject("1\r\na\n0\r\n\r\n", 400);
    reject("0\r\nX: ok\r\nHoSt: x\r\n\r\n", 400);
    reject("0\r\nHost: x\r\n", 400);
    reject("0\r\nRange: x\r\n\r\n", 400);
    reject("1000001\r\n", 413);
    reject("ffffffffffffffffffffffff\r\n", 413);
    reject("1\r\na\r\n1000000\r\n", 413);
}
