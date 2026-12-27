#include "exchange.h"
#include "field.h"

/* The bit order is shared with Decisions.lean. */
static unsigned bit(bool set, unsigned position)
{
    return (unsigned)set << position;
}

static bool equal(struct wl_cursor c, const char *text, bool protocol)
{
    bool fold = protocol;
    uint8_t b;
    while (wl_stored(&c, &b)) {
        if (!*text) return false;
        uint8_t wanted = (uint8_t)*text++;
        if (fold ? wl_lower(b) != wl_lower(wanted) : b != wanted) return false;
        if (b == '/') fold = false;
    }
    return !*text;
}

/* The option pass has validated token syntax and the empty-member budget.
 * A comma cannot be part of a protocol name or version. */
static bool offered(const struct wl_section *s, const char *protocol)
{
    unsigned state = 0;
    for (size_t i = 1; i < s->count; i++) {
        struct wl_field field = {0};
        if (!wl_field_line(s, i, &field)) return false;
        if (!wl_matches(wl_view(s, field.name), "upgrade")) continue;
        struct wl_cursor list = wl_view(s, field.value);
        while (list.pos < list.n) {
            struct wl_cursor item = list;
            uint8_t b;
            while (wl_stored(&list, &b)) {
                if (b == ',') {
                    item.n = list.pos - 1;
                    break;
                }
            }
            item = wl_trim(item);
            if (item.pos == item.n) continue;
            bool hit = equal(item, protocol, true);
            state = wl_upgrade_table[2 * state + hit];
        }
    }
    return state == 1 || state == 3;
}

static bool keep(const struct wl_head *h, const struct wl_exchange *x)
{
    return !x->closing && !h->options.close;
}

bool wl_can_switch(const struct wl_head *h, const struct wl_exchange *x,
                   struct wl_selection selection)
{
    const struct wl_section *s = &h->section;
    bool tunnel = h->target.form == WL_AUTHORITY;
    bool get = equal(wl_view(s, h->plan.request.method), "GET", false);
    bool closing = !keep(h, x) || x->peer_closed || x->remaining <= 1;
    bool expect = h->options.invitation != 0;
    bool payload = h->plan.mode == WL_CHUNKS || h->plan.length != 0;
    bool match = tunnel && selection.authority &&
                 equal(wl_view(s, h->target.authority), selection.authority, false) &&
                 equal(wl_view(s, h->plan.host), selection.authority, false);
    bool nominated = h->options.upgrade;
    bool member = !tunnel && nominated && selection.protocol && offered(s, selection.protocol);
    unsigned index = bit(tunnel, 0) | bit(get, 1) | bit(closing, 2) | bit(expect, 3) |
                     bit(payload, 4) | bit(match, 5) | bit(nominated, 6) | bit(member, 7);
    return wl_eligible_table[index];
}

enum wl_next wl_after_reply(const struct wl_head *h, const struct wl_body *body,
                            const struct wl_exchange *x)
{
    bool done = body->phase == WL_FINISHED;
    if (x->accepted) {
        unsigned index = bit(x->eligible, 0) | bit(x->accepted, 1) |
                         bit(x->written, 2) | bit(x->flushed, 3);
        return done && keep(h, x) && !x->peer_closed && x->remaining > 1 &&
               wl_publish_table[index] ? WL_HANDOVER : WL_CLOSE;
    }
    bool sent = x->written && x->flushed;
    unsigned index = bit(done, 0) | bit(sent, 1) | bit(keep(h, x), 2) |
                     bit(x->peer_closed, 3) | bit(x->remaining > 1, 4);
    return wl_reuse_table[index] ? WL_REUSE : WL_CLOSE;
}
