#include "head.h"
#include <assert.h>
#include <stdio.h>
#include <string.h>

#define START "POST / HTTP/1.1\r\n"
#define POST START "Host: x\r\n"

static struct wl_head h;

static void check(const char *wire, unsigned expected)
{
    h = (struct wl_head){0};
    for (size_t i = 0; wire[i]; i++) {
        struct wl_cursor c = {(const uint8_t *)wire + i, 1, 0};
        unsigned status = wl_head_read(&h, &c);
        assert(c.pos == 1);
        if (wire[i+1]) assert(status == WL_MORE);
        else assert(status == expected);
    }
}

int main(void)
{
    check("GET ? HTTP/1.1", WL_MORE);
    check("GET ? HTTP/1.1\r\n", 400);
    check("GET ? HTTP/2.0\r\n", 505);
    check(POST "Host: y\r\n", 400);
    check(START "Content-Length: 16777217\r\n", 413);
    check(POST "Transfer-Encoding: chunked,\r\n", 400);
    check(POST "Transfer-Encoding: custom ; x = \"a,b;\\\"c\" , chunked\r\n\r\n", 501);
    check(POST "TE: chunked\r\n", 400);
    check(POST "Upgrade: a/\r\n", 400);
    check(POST "Connection: a b\r\n", 400);
    check(POST "Expect: a b\r\n", 400);
    check(POST "Expect: x\r\nHost: x\r\n", 400);
    check(POST "Expect: x\r\nTransfer-Encoding: gzip, chunked\r\n\r\n", 501);
    check(POST "Expect: 100-continue\r\nExpect: x=\"a,b\";p=ok\r\n\r\n", 417);
    check(POST "Expect: 100-continue;bad\r\n", 400);
    check(POST "Expect: ,100-Continue,\r\nContent-Length: 1\r\n\r\n", WL_COMPLETE);
    assert(h.options.invitation == 1 && !h.options.close);
    check(POST "Connection: ,,,,,,,,,,,,,,,,CLOSE\r\n\r\n", WL_COMPLETE);
    assert(h.options.close);
    check(POST "Connection: ,,,,,,,,,,,,,,,,,close\r\n", 400);
    check(POST "Connection: TE, UpGrade\r\nTE: gzip;q=0.8, Trailers\r\n\r\n", WL_COMPLETE);
    assert(h.options.te && h.options.upgrade && h.options.trailers);
    check(POST "TE: foo;p=\"a, trailers, b\"\r\n\r\n", WL_COMPLETE);
    assert(!h.options.trailers);
    check(POST "Authorization: Basic a, Basic b\r\n", 400);
    check(POST "Authorization: Basic a\r\nAuthorization: Basic b\r\n", 400);
    check(POST "Authorization: Digest a=\"a,b\", nc=1, qop = auth\r\n\r\n", WL_COMPLETE);
    check(POST "Authorization: AWS4-HMAC-SHA256 Credential=AK/test, SignedHeaders=host;range, Signature=abc\r\n\r\n", WL_COMPLETE);
    check("GET / HTTP/1.0\r\nExpect: 100-continue\r\nTE: chunked\r\n\r\n", WL_COMPLETE);
    assert(h.options.close && !h.options.invitation);
    static const uint8_t wire[] = POST "Host: y\r\nNEXT";
    struct wl_cursor input = {wire, sizeof wire - 1, 0};
    h = (struct wl_head){0};
    assert(wl_head_read(&h, &input) == 400 && input.n - input.pos == 4);
    puts("early admission checks passed");
}
