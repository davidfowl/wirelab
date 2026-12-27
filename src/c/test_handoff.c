#include "connection.h"
#include <assert.h>
#include <stdio.h>
#include <string.h>

static char mode[32], hex[2 * WL_SECTION + 1];
static uint8_t source[WL_SECTION], output[WL_SECTION + 16], received[WL_SECTION];
static size_t width, length, pos, used, flushed, delivered, committed;
static unsigned calls, owners;
static int fetched;

static int receive(void *ctx, uint8_t *dst, size_t n)
{
    (void)ctx;
    if (n > width) n = width;
    if (n > length - pos) n = length - pos;
    memcpy(dst, source + pos, n);
    pos += n;
    return (int)n;
}

static bool capture(void *ctx, struct wl_bytes data)
{
    (void)ctx;
    assert(data.len <= sizeof output - used);
    memcpy(output + used, data.data, data.len);
    used += data.len;
    return true;
}

static bool flush(void *ctx)
{
    (void)ctx;
    if (!strcmp(mode, "flush-error")) return false;
    flushed = used;
    return true;
}

static bool owner(void *ctx, struct wl_channel *channel)
{
    (void)ctx;
    owners++;
    fetched = (int)pos;
    committed = flushed;
    if (!strcmp(mode, "owner-error")) return false;
    static const uint8_t greeting[] = {0, 255};
    assert(wl_send(channel, (struct wl_bytes){greeting, sizeof greeting}));
    uint8_t data[3];
    for (;;) {
        int n = wl_receive(channel, data, sizeof data);
        if (n <= 0) return n == 0;
        assert((size_t)n <= sizeof received - delivered);
        memcpy(received + delivered, data, (size_t)n);
        delivered += (size_t)n;
    }
}

static struct wl_reply accept_request(void *ctx, const struct wl_head *h,
                                      const struct wl_body *body, struct wl_bytes content)
{
    (void)ctx; (void)body; (void)content;
    calls++;
    if (!strcmp(mode, "decline")) return (struct wl_reply){.status = 403};
    static const struct wl_header field = {"X-Accept", "yes"};
    return (struct wl_reply){.status = h->target.form == WL_AUTHORITY ? 200 : 101,
                             .owner = owner, .fields = &field, .count = 1};
}

static void trial(void)
{
    static struct wl_connection c;
    struct wl_config config = wl_defaults(accept_request);
    config.selection = (struct wl_selection){"origin.test:443", "chat/Ab"};
    assert(wl_open(&c, config, 0));
    uint8_t bytes[WL_BLOCK];
    struct wl_cursor input = {bytes, 0, 0};
    bool eof = false;
    for (;;) {
        enum wl_io io = wl_drive(&c, &input, eof, 1);
        if (io == WL_READ) {
            assert(!eof && input.pos == input.n);
            input.n = (size_t)receive(NULL, bytes, sizeof bytes);
            input.pos = 0;
            eof = !input.n;
        } else if (io == WL_WRITE) {
            if (!strcmp(mode, "write-error")) {
                assert(c.output.len > 7);
                capture(NULL, (struct wl_bytes){c.output.data, 7});
                assert(wl_written(&c, 7, 1));
                assert(!wl_written(&c, 0, 1));
                break;
            }
            capture(NULL, c.output);
            assert(wl_written(&c, c.output.len, 1));
        } else {
            if (io == WL_FLUSH) {
                struct wl_transport t = {NULL, receive, capture, flush};
                wl_publish(&c, &input, t);
                assert(!wl_publish(&c, &input, t));
            }
            break;
        }
    }
    wl_dispose(&c);
}

static void print_bytes(const uint8_t *bytes, size_t n)
{
    if (!n) putchar('-');
    for (size_t i = 0; i < n; i++) printf("%02x", bytes[i]);
}

int main(void)
{
    while (scanf("%31s %zu %131072s", mode, &width, hex) == 3) {
        length = strlen(hex) / 2;
        for (size_t i = 0; i < length; i++) assert(sscanf(hex + i * 2, "%2hhx", source + i) == 1);
        pos = used = flushed = delivered = committed = calls = owners = 0;
        fetched = -1;
        trial();
        printf("%u %u %d %zu ", calls, owners, fetched, committed);
        print_bytes(received, delivered);
        putchar(' ');
        print_bytes(output, used);
        putchar('\n');
    }
    return 0;
}
