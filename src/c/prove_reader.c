/* Frama-C Eva driver. Each input fragment may contain any bytes. */
#include <__fc_builtin.h>
#include "exchange.h"

static struct wl_head head;
static struct wl_body body;
static uint8_t buffer[WL_SECTION];

static struct wl_cursor fragment(void)
{
    Frama_C_make_unknown((char *)buffer, sizeof buffer);
    return (struct wl_cursor){buffer, Frama_C_interval(0, WL_SECTION), 0};
}

int main(void)
{
    struct wl_cursor c = fragment();
    unsigned result;
    while ((result = wl_head_read(&head, &c)) == WL_MORE)
        c = fragment();
    if (result != WL_COMPLETE) return 0;
    struct wl_field field;
    wl_request_field(&head, Frama_C_unsigned_long_interval(0, SIZE_MAX), &field);
    struct wl_exchange x = {
        .remaining = Frama_C_unsigned_long_interval(0, SIZE_MAX),
        .closing = Frama_C_interval(0, 1),
        .peer_closed = Frama_C_interval(0, 1),
        .accepted = Frama_C_interval(0, 1),
        .written = Frama_C_interval(0, 1),
        .flushed = Frama_C_interval(0, 1)
    };
    x.eligible = wl_can_switch(&head, &x,
        (struct wl_selection){"localhost:18094", "fixture/1"});
    wl_body_begin(&body, &head.plan);
    struct wl_span out;
    for (;;) {
        enum wl_event event = wl_body_read(&body, &c, Frama_C_interval(0, 1), &out);
        if (event == WL_INPUT) c = fragment();
        if (event == WL_END || event == WL_ABORT) break;
    }
    wl_trailer(&body, Frama_C_unsigned_long_interval(0, SIZE_MAX), &field);
    return wl_after_reply(&head, &body, &x);
}
