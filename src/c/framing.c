#include "head.h"
#include "field.h"

static bool length_value(struct wl_cursor c, size_t *value)
{
    if (c.pos == c.n) return false;
    size_t n = 0;
    uint8_t b;
    while (wl_stored(&c, &b)) {
        if (b < '0' || b > '9') return false;
        /* Saturate but validate the suffix, even on 32-bit size_t. */
        if (n <= WL_BODY_LIMIT) n = n * 10 + (b - '0');
    }
    *value = n;
    return true;
}

static unsigned codings(struct wl_cursor c, bool *unsupported)
{
    unsigned state = 0;
    for (;;) {
        struct wl_cursor item = c;
        uint8_t b;
        while (wl_stored(&c, &b)) {
            if (b == ',') {
                item.n = c.pos - 1;
                break;
            }
        }
        bool more = item.n < c.n;
        item = wl_trim(item);
        if (item.pos == item.n) return 3;
        bool chunked = wl_matches(item, "chunked");
        while (wl_stored(&item, &b)) if (!wl_token(b)) return 3;
        if (!chunked) *unsupported = true;
        state = wl_coding_table[2 * state + chunked];
        if (!more) break;
    }
    /* Lean Codings.State: finalChunk, plain, nonfinal, duplicate. */
    return state == 2 ? 1 : state == 1 ? 2 : 3;
}

static unsigned field_line(struct wl_head *h)
{
    const struct wl_section *s = &h->section;
    struct wl_plan *plan = &h->plan;
    struct wl_field field = {0};
    if (!wl_field_line(s, s->count - 1, &field)) return 400;
    struct wl_cursor name = wl_view(s, field.name);
    struct wl_cursor value = wl_trim(wl_view(s, field.value));
    if (wl_matches(name, "host")) {
        if (plan->host.len || !wl_authority(value, false)) return 400;
        plan->host = (struct wl_span){value.pos, value.n - value.pos};
        if (h->target.form == WL_ORIGIN || h->target.form == WL_STAR)
            h->target.authority = plan->host;
    } else if (wl_matches(name, "content-length")) {
        if (h->length_kind || !length_value(value, &plan->length)) return 400;
        if (plan->length > WL_BODY_LIMIT) return 413;
        h->length_kind = 1;
    } else if (wl_matches(name, "transfer-encoding")) {
        if (h->transfer || plan->request.legacy) return 400;
        h->transfer = codings(value, &h->unsupported);
        if (h->transfer == 3) return 400;
    } else if (!wl_option_field(&h->options, name, value, plan->request.legacy)) {
        return 400;
    }
    return 0;
}

unsigned wl_head_read(struct wl_head *h, struct wl_cursor *input)
{
    struct wl_section *s = &h->section;
    struct wl_plan *plan = &h->plan;
    for (;;) {
        enum wl_scan result = wl_scan_line(s, input);
        if (result == WL_COMPLETE) break;
        if (result == WL_LONG_START) return wl_long_status(s);
        if (result != WL_LINE_READY) return result;
        unsigned status;
        if (s->count == 1) {
            status = wl_request_line(s, &plan->request);
            if (!status) status = wl_target_parse(s, plan, &h->target);
            h->options.close = plan->request.legacy;
        } else {
            status = field_line(h);
        }
        if (status) return status;
    }
    if (!plan->request.legacy && !plan->host.len) return 400;
    plan->mode = wl_mode_table[h->transfer * 3 + h->length_kind];
    unsigned status = wl_capability_table[2 * plan->mode + h->unsupported];
    if (status) return status;
    return h->options.invitation == 2 ? 417 : WL_COMPLETE;
}
