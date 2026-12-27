#include "exchange.h"
#include <assert.h>
#include <stdio.h>
#include <string.h>

static struct wl_head head;
static struct wl_body body;

static void transitions(void)
{
    for (unsigned mask = 0; mask < 512; mask++) {
        struct wl_exchange x = {
            .remaining = (mask & 1) ? 2 : 1,
            .closing = mask & 2, .peer_closed = mask & 4,
            .eligible = mask & 8, .accepted = mask & 16,
            .written = mask & 32, .flushed = mask & 64
        };
        head.options.close = mask & 128;
        body.phase = mask & 256 ? WL_FINISHED : WL_FIXED_DATA;
        enum wl_next expected = WL_CLOSE;
        if (body.phase == WL_FINISHED && !head.options.close && !x.closing &&
            !x.peer_closed && x.remaining > 1 && x.written && x.flushed) {
            if (!x.accepted) expected = WL_REUSE;
            else if (x.eligible) expected = WL_HANDOVER;
        }
        assert(wl_after_reply(&head, &body, &x) == expected);
        body.phase = WL_FAILED;
        assert(wl_after_reply(&head, &body, &x) == WL_CLOSE);
    }
}

static void offer(const char *start, const char *fields, bool expected)
{
    uint8_t wire[512];
    int n = snprintf((char *)wire, sizeof wire, "%s HTTP/1.1\r\n%s\r\nNEXT", start, fields);
    assert(n > 0 && (size_t)n < sizeof wire);
    struct wl_cursor input = {wire, (size_t)n, 0};
    head = (struct wl_head){0};
    assert(wl_head_read(&head, &input) == WL_COMPLETE);
    assert(input.n - input.pos == 4);
    struct wl_exchange x = {.remaining = 2};
    struct wl_selection choice = {"localhost:18094", "chat/V1"};
    assert(wl_can_switch(&head, &x, choice) == expected);
    assert(!wl_can_switch(&head, &x, (struct wl_selection){0}));
    x.remaining = 1;
    assert(!wl_can_switch(&head, &x, choice));
    assert(!memcmp(input.data + input.pos, "NEXT", 4));
}

#define BASE "Host: x\r\nConnection: Upgrade\r\n"
#define OFFER BASE "Upgrade: CHAT/V1\r\n"
int main(void)
{
    transitions();
    offer("GET /", OFFER, true);
    offer("GET /", BASE "Upgrade: other/1\r\nUpgrade: ,chat/V1, x\r\n", true);
    offer("GET /", BASE "Upgrade: chat/v1\r\n", false);
    offer("GET /", OFFER "Connection: close\r\n", false);
    offer("GET /", OFFER "Expect: 100-continue\r\n", false);
    offer("GET /", OFFER "Content-Length: 0\r\n", true);
    offer("GET /", OFFER "Content-Length: 1\r\n", false);
    offer("GET /", OFFER "Transfer-Encoding: chunked\r\n", false);
    offer("GET /", "Host: x\r\nUpgrade: chat/V1\r\n", false);
    offer("POST /", OFFER, false);
    offer("CONNECT localhost:18094", "Host: localhost:18094\r\n", true);
    offer("CONNECT localhost:18094", "Host: x\r\n", false);
    offer("CONNECT x:1", "Host: x:1\r\n", false);
    puts("exchange checks passed");
}
