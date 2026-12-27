#include "syntax.h"
#include <assert.h>
#include <stdio.h>
#include <string.h>

static void split(void)
{
    static const uint8_t wire[] = "GET / HTTP/1.1\r\nHost: x\r\n\r\nNEXT";
    size_t len = sizeof wire - 1, end = len - 4;
    for (size_t i = 0; i <= len; i++) {
        struct wl_section s = {0};
        struct wl_cursor c = {wire, i, 0};
        enum wl_scan result = wl_scan_section(&s, &c);
        if (i < end) {
            assert(result == WL_MORE && c.pos == i);
            c = (struct wl_cursor){wire + i, len - i, 0};
            result = wl_scan_section(&s, &c);
        }
        assert(result == WL_COMPLETE && c.data + c.pos == wire + end);
        assert(s.used == end && !memcmp(s.bytes, wire, end));
        assert(s.count == 2 && s.lines[0].len == 14);
        assert(s.lines[1].start == 16 && s.lines[1].len == 7);
    }
}

static enum wl_scan scan(const uint8_t *data, size_t n, bool trailers)
{
    struct wl_section s = {.trailers = trailers};
    struct wl_cursor c = {data, n, 0};
    return wl_scan_section(&s, &c);
}

static void limits(void)
{
    uint8_t bytes[WL_SECTION + 1];
    memset(bytes, 'a', sizeof bytes);
    assert(scan(bytes, WL_LINE + 1, false) == WL_LONG_START);
    assert(scan(bytes, WL_LINE + 1, true) == WL_BAD);
    memcpy(bytes + WL_LINE, "\r\n\r\n", 4);
    assert(scan(bytes, WL_LINE + 4, false) == WL_COMPLETE);

    for (size_t i = 0; i <= WL_FIELDS; i++)
        memcpy(bytes + 4*i, "x:\r\n", 4);
    assert(scan(bytes, WL_FIELDS * 4, true) == WL_MORE);
    assert(scan(bytes, (WL_FIELDS + 1) * 4, true) == WL_TOO_MANY);
    assert(scan(bytes, (WL_FIELDS + 1) * 4, false) == WL_MORE);
    memcpy(bytes + WL_FIELDS * 4, "\r\n", 2);
    assert(scan(bytes, WL_FIELDS * 4 + 2, true) == WL_COMPLETE);

    memset(bytes, 'x', sizeof bytes);
    for (size_t i = 1; i < 8; i++) memcpy(bytes + 8192*i - 2, "\r\n", 2);
    memcpy(bytes + WL_SECTION - 4, "\r\n\r\n", 4);
    assert(scan(bytes, WL_SECTION, false) == WL_COMPLETE);
    memcpy(bytes + WL_SECTION - 4, "x\r\n\r\n", 5);
    assert(scan(bytes, sizeof bytes, false) == WL_TOO_MANY);
}

static void syntax(void)
{
    uint8_t wire[] = "\r\nGET /a HTTP/1.1\r\nFoo: a:b \r\n\r\n";
    for (int version = 0; version < 100; version++) {
        wire[14] = '0' + version / 10;
        wire[16] = '0' + version % 10;
        struct wl_section s = {0};
        for (size_t i = 0; i < sizeof wire - 1; i++) {
            struct wl_cursor c = {wire + i, 1, 0};
            assert(wl_scan_section(&s, &c) ==
                   (i == sizeof wire - 2 ? WL_COMPLETE : WL_MORE));
        }
        struct wl_start start;
        assert(wl_request_line(&s, &start) == (version / 10 == 1 ? 0 : 505));
        assert(start.legacy == (version == 10));
        assert(start.target.len == 2 && start.target.start == 4);
        struct wl_field field;
        assert(wl_field_line(&s, 1, &field));
        assert(field.name.len == 3 && field.value.len == 5);
        assert(!memcmp(s.bytes + field.value.start, " a:b ", 5));
        assert(!wl_field_line(&s, 2, &field));
    }
    static const uint8_t one[] = "GET / HTTP/1.1\r\nX: 1\r\n\r\n";
    struct wl_section section = {0};
    struct wl_cursor cursor = {one, sizeof one - 1, 0};
    assert(wl_scan_section(&section, &cursor) == WL_COMPLETE);
    struct wl_field field;
    assert(wl_field_line(&section, 1, &field) && field.name.len == 1);
    assert(scan((const uint8_t *)"\r\n\r\n", 4, false) == WL_BAD);
}

static void long_lines(void)
{
    uint8_t bytes[WL_LINE + 10];
    for (size_t n = WL_LINE + 1; n <= sizeof bytes; n++) {
        memset(bytes, 'a', n);
        memcpy(bytes, "GET /?", 6);
        memcpy(bytes + n - 9, " HTTP/1.1", 9);
        struct wl_section s = {0};
        struct wl_cursor c = {bytes, n, 0};
        assert(wl_scan_section(&s, &c) == WL_LONG_START);
        assert(wl_long_status(&s) == 414);
        memset(s.bytes, 'M', WL_LINE);
        assert(wl_long_status(&s) == 501);
        memcpy(s.bytes, "GET / HTTP/1.1", 14);
        assert(wl_long_status(&s) == 400);
    }
}

int main(void)
{
    syntax();
    long_lines();
    split();
    limits();
    assert(scan(NULL, 0, false) == WL_MORE);
    assert(scan((const uint8_t *)"\r\n", 2, false) == WL_MORE);
    assert(scan((const uint8_t *)"\r\n", 2, true) == WL_COMPLETE);
    for (unsigned i = 0; i < 256; i++) {
        uint8_t input[] = {'x', '\r', i};
        assert(scan(input, 3, false) == (i == 10 ? WL_MORE : WL_BAD));
        bool allowed = i == 9 || i == 13 || (i >= 32 && i != 127);
        assert(scan(input + 2, 1, false) == (allowed ? WL_MORE : WL_BAD));
    }
    puts("section checks passed");
}
