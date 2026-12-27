#include "head.h"
#include <assert.h>
#include <stdio.h>
#include <string.h>

static void check(const char *method, const char *target, const char *host,
                  unsigned expected, const char *selected, const char *path)
{
    uint8_t wire[1024];
    int n = snprintf((char *)wire, sizeof wire, "%s %s HTTP/1.1\r\nHost: %s\r\n\r\n",
                     method, target, host);
    assert(n > 0 && (size_t)n < sizeof wire);
    struct wl_head h = {0};
    struct wl_cursor c = {wire, (size_t)n, 0};
    unsigned status = wl_head_read(&h, &c);
    assert(status == (expected ? expected : WL_COMPLETE));
    struct wl_target t = h.target;
    if (expected) return;
    assert(t.authority.len == strlen(selected));
    assert(!memcmp(h.section.bytes + t.authority.start, selected, t.authority.len));
    if (t.form == WL_ABSOLUTE)
        assert(h.plan.host.start == t.authority.start && h.plan.host.len == t.authority.len);
    assert(t.path.len == strlen(path));
    assert(!memcmp(h.section.bytes + t.path.start, path, t.path.len));
    assert(t.https == (strncmp(target, "https:", 6) == 0));
    if (strcmp(method, "CONNECT") == 0) assert(t.form == WL_AUTHORITY);
    if (strcmp(target, "*") == 0) assert(t.form == WL_STAR);
}

int main(void)
{
    check("GET", "/a%2500?x=/?", "a.", 0, "a.", "/a%2500");
    check("GET", "HtTp://A%2Fb:00443/authority?x=/?", "ignored", 0, "A%2Fb:00443", "/authority");
    check("GET", "https://abc?x", "x", 0, "abc", "");
    check("GET", "https://abc?x", "a..b", 400, NULL, NULL);
    check("OPTIONS", "*", "x", 0, "x", "");
    check("CONNECT", "[v1.a]:80", "x", 0, "[v1.a]:80", "");
    check("CONNECT", "x:", "x", 400, NULL, NULL);
    check("CONNECT", "x", "x", 400, NULL, NULL);
    const char *valid[] = {"a:", "[::1]:", "[v0.!]", "[Vf.x,y:z]:", "[v1..]:00443",
                           "[::ffff:192.0.2.1]", "[2001:db8::1]:65535", "a.b.c:0080"};
    for (size_t i = 0; i < sizeof valid / sizeof *valid; i++)
        check("GET", "/", valid[i], 0, valid[i], "/");
    const char *hosts[] = {"", "a,b", "a:65536", "bad%", "[1::2::3]", "[::1]x",
                           "[::1%1]", "[::ffff:01.0.0.1]", "[v.abc]", "[V0.]", "[v01]",
                           "[v0.%20]", "[vG.x]", "[v1.a@b]", "[v1.x]::", "[]", ".x",
                           "a..b", "x..", "x%00", "a:b"};
    for (size_t i = 0; i < sizeof hosts / sizeof *hosts; i++)
        check("GET", "http://good/authority", hosts[i], 400, NULL, NULL);
    const char *targets[] = {"*", "host:80", "/a%", "/a%2", "/a%zx", "/x?q=%00", "/a#b",
                             "/a\\b", "/[x]", "http:///x", "http://@a/x", "http://a:65536/x",
                             "https://[x]/x", "http://a%zz/", "/%000", "http://x%00/"};
    for (size_t i = 0; i < sizeof targets / sizeof *targets; i++)
        check("GET", targets[i], "x", 400, NULL, NULL);
    puts("target checks passed");
}
