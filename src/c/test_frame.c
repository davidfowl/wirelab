/* Shared subset of lean/Frame.lean. Read length-prefixed test cases from
 * stdin so one instrumented process exercises the entire corpus. */
#include "body.h"
#include <assert.h>
#include <stdio.h>
#include <string.h>

static void check(const char *fields, unsigned expected, enum wl_mode mode, size_t length)
{
    uint8_t wire[512];
    int n = snprintf((char *)wire, sizeof wire, "POST / HTTP/1.1\r\nHost: x\r\n%s\r\n", fields);
    assert(n > 0 && (size_t)n < sizeof wire);
    struct wl_cursor input = {wire, (size_t)n, 0};
    struct wl_section s = {0};
    struct wl_plan plan;
    assert(wl_scan_section(&s, &input) == WL_COMPLETE);
    assert(wl_framing(&s, &plan) == expected);
    if (!expected) assert(plan.mode == mode && plan.length == length);
}

static void framing(void)
{
    check("", 0, WL_EMPTY, 0);
    check("content-Length:\t005 \r\n", 0, WL_FIXED, 5);
    check("Content-Length: 16777216\r\n", 0, WL_FIXED, WL_BODY_LIMIT);
    check("Transfer-Encoding: ChUnKeD\t\r\n", 0, WL_CHUNKS, 0);
    check("Transfer-Encoding: gzip, chunked\r\n", 501, WL_REJECT, 0);
    check("Content-Length: 16777217\r\n", 413, WL_REJECT, 0);
    const char *bad[] = {
        "Host: y\r\n", "Name : x\r\n", "Content-Length: 16777217x\r\n",
        "Content-Length: 5,5\r\n", "Content-Length: 5\r\nContent-Length: 5\r\n",
        "Transfer-Encoding: chunked\r\nContent-Length: 1\r\n",
        "Transfer-Encoding: chunked, gzip\r\n", "Transfer-Encoding: chunked,\r\n",
        "Transfer-Encoding: chunked, chunked\r\n", "Transfer-Encoding: ,chunked\r\n",
        "Transfer-Encoding: gzip\r\nTransfer-Encoding: chunked\r\n",
    };
    for (size_t i = 0; i < sizeof bad / sizeof *bad; i++)
        check(bad[i], 400, WL_REJECT, 0);
}

static void report(struct wl_cursor c)
{
    struct wl_section s = {0};
    struct wl_plan plan;
    enum wl_scan result = wl_scan_section(&s, &c);
    if (result == WL_MORE) {
        printf("incomplete %zu\n", c.pos);
        return;
    }
    if (result != WL_COMPLETE || wl_framing(&s, &plan)) {
        printf("reject %zu\n", c.pos);
        return;
    }
    assert(plan.mode == WL_FIXED || plan.mode == WL_EMPTY);
    struct wl_body body;
    struct wl_span payload;
    wl_body_begin(&body, &plan);
    enum wl_event event;
    do {
        event = wl_body_read(&body, &c, false, &payload);
    } while (event == WL_PAYLOAD);
    assert(event == WL_END || event == WL_INPUT);
    printf("%s %zu\n", event == WL_END ? "done" : "incomplete", c.pos);
}

int main(void)
{
    framing();
    uint8_t wire[8192];
    size_t n;
    while (scanf("%zu", &n) == 1) {
        assert(getchar() == '\n' && n <= sizeof wire);
        assert(fread(wire, 1, n, stdin) == n);
        report((struct wl_cursor){wire, n, 0});
    }
    assert(feof(stdin));
}
