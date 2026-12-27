#include "framing.h"

static bool ows(uint8_t b)
{
    return b == ' ' || b == '\t';
}

/* The span is produced by wl_field_line and lies in the section. */
static struct wl_cursor view(const struct wl_section *s, struct wl_span span)
{
    return (struct wl_cursor){s->bytes, span.start + span.len, span.start};
}

static bool matches(struct wl_cursor c, const char *lower)
{
    uint8_t b;
    while (wl_take(&c, &b)) {
        if (b >= 'A' && b <= 'Z') b += 'a' - 'A';
        if (!*lower || b != (uint8_t)*lower++) return false;
    }
    return *lower == 0;
}

static struct wl_cursor trim(struct wl_cursor c)
{
    size_t begin = c.n, end = c.n;
    uint8_t b;
    while (wl_take(&c, &b)) {
        if (ows(b)) continue;
        if (begin == c.n) begin = c.pos - 1;
        end = c.pos;
    }
    return (struct wl_cursor){c.data, end, begin};
}

static bool length_value(struct wl_cursor c, size_t *value)
{
    if (c.pos == c.n) return false;
    size_t n = 0;
    uint8_t b;
    while (wl_take(&c, &b)) {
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
        while (wl_take(&c, &b)) {
            if (b == ',') {
                item.n = c.pos - 1;
                break;
            }
        }
        bool more = item.n < c.n;
        item = trim(item);
        if (item.pos == item.n) return 3;
        bool chunked = matches(item, "chunked");
        while (wl_take(&item, &b)) if (!wl_token(b)) return 3;
        if (!chunked) *unsupported = true;
        state = wl_coding_table[2 * state + chunked];
        if (!more) break;
    }
    /* Lean Codings.State: finalChunk, plain, nonfinal, duplicate. */
    return state == 2 ? 1 : state == 1 ? 2 : 3;
}

unsigned wl_framing(const struct wl_section *s, struct wl_plan *plan)
{
    *plan = (struct wl_plan){0};
    unsigned status = wl_request_line(s, &plan->request);
    if (status) return status;
    unsigned transfer = 0, length = 0;
    bool unsupported = false;
    for (size_t i = 1; i < s->count; i++) {
        struct wl_field field;
        if (!wl_field_line(s, i, &field)) return 400;
        struct wl_cursor name = view(s, field.name);
        if (matches(name, "host")) {
            struct wl_cursor host = trim(view(s, field.value));
            if (plan->host.len || host.pos == host.n) return 400;
            plan->host = (struct wl_span){host.pos, host.n - host.pos};
        } else if (matches(name, "content-length")) {
            struct wl_cursor value = trim(view(s, field.value));
            length = !length && length_value(value, &plan->length) ? 1 : 2;
        } else if (matches(name, "transfer-encoding")) {
            if (transfer || plan->request.legacy) return 400;
            transfer = codings(view(s, field.value), &unsupported);
        }
    }
    if (!plan->request.legacy && !plan->host.len) return 400;
    plan->mode = wl_mode_table[transfer * 3 + length];
    status = wl_capability_table[2 * plan->mode + unsupported];
    if (status) return status;
    return plan->length > WL_BODY_LIMIT ? 413 : 0;
}
