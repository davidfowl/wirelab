#include "body.h"
#include "field.h"

static bool forbidden(struct wl_cursor name)
{
    static const char deny[][24] = {
        "host", "content-length", "transfer-encoding", "connection", "te",
        "trailer", "upgrade", "expect", "authorization", "proxy-authorization",
        "content-type", "content-encoding", "range", "if-range", "if-match",
        "if-none-match", "if-modified-since", "if-unmodified-since"
    };
    for (size_t i = 0; i < sizeof deny / sizeof *deny; i++)
        if (wl_matches(name, deny[i])) return true;
    return false;
}

static bool normalize(struct wl_body *body, size_t i)
{
    struct wl_section *s = &body->trailers;
    if (i >= WL_FIELDS) return false;
    struct wl_field field = {0};
    if (!wl_field_line(s, i, &field)) return false;
    struct wl_cursor name = wl_view(s, field.name);
    if (forbidden(name)) return false;
    uint8_t b;
    while (name.pos < name.n) {
        size_t at = name.pos;
        if (at >= WL_SECTION || !wl_stored(&name, &b)) return false;
        s->bytes[at] = wl_lower(b);
    }
    struct wl_cursor value = wl_trim(wl_view(s, field.value));
    field.value = (struct wl_span){value.pos, value.n - value.pos};
    body->normalized[i] = field;
    return true;
}

bool wl_trailer(const struct wl_body *body, size_t i, struct wl_field *field)
{
    if (body->phase != WL_FINISHED || i >= body->trailers.count || i >= WL_FIELDS)
        return false;
    *field = body->normalized[i];
    return true;
}

static enum wl_event fail(struct wl_body *body, unsigned status)
{
    body->phase = WL_FAILED;
    body->error = status;
    return WL_ABORT;
}

void wl_body_begin(struct wl_body *body, const struct wl_plan *plan)
{
    /* Old trailer storage is unreachable until overwritten and validated. */
    body->decoded = body->metadata = body->digits = body->left = 0;
    body->error = 0;
    struct wl_section *s = &body->trailers;
    s->used = s->start = s->count = 0;
    s->skipped = s->cr = false;
    s->trailers = true;
    switch (plan->mode) {
    case WL_EMPTY: body->phase = WL_FINISHED; break;
    case WL_FIXED:
        if (plan->length > WL_BODY_LIMIT) {
            fail(body, 413);
            return;
        }
        body->left = plan->length;
        body->phase = body->left ? WL_FIXED_DATA : WL_FINISHED;
        break;
    case WL_CHUNKS: body->phase = WL_SIZE; break;
    default: fail(body, 400); break;
    }
}

/* Each size line reserves both CRLF pairs, including the final blank line.
 * Trailers have an independent section budget. */
static unsigned framing_byte(struct wl_body *body, uint8_t b)
{
    unsigned digit;
    switch (body->phase) {
    case WL_SIZE:
        if (b == '\r') {
            if (!body->digits) return 400;
            body->phase = WL_SIZE_LF;
            return 0;
        }
        if (body->digits == WL_LINE) return 400;
        if (b >= '0' && b <= '9') digit = b - '0';
        else if (wl_lower(b) >= 'a' && wl_lower(b) <= 'f') digit = wl_lower(b) - 'a' + 10;
        else return 400;
        body->digits++;
        if (body->left <= WL_BODY_LIMIT) body->left = 16 * body->left + digit;
        return 0;
    case WL_SIZE_LF:
        if (b != '\n' || body->digits + 4 > WL_METADATA - body->metadata) return 400;
        if (body->left > WL_BODY_LIMIT - body->decoded) return 413;
        body->metadata += body->digits + 4;
        body->digits = 0;
        body->phase = body->left ? WL_CHUNK_DATA : WL_TRAILERS;
        return 0;
    case WL_DATA_CR:
        if (b != '\r') return 400;
        body->phase = WL_DATA_LF;
        return 0;
    case WL_DATA_LF:
        if (b != '\n') return 400;
        body->phase = WL_SIZE;
        return 0;
    default: return 400;
    }
}

static void take_block(struct wl_body *body, struct wl_cursor *input, struct wl_span *out)
{
    size_t n = input->n - input->pos;
    if (n > WL_BLOCK) n = WL_BLOCK;
    if (n > body->left) n = body->left;
    *out = (struct wl_span){input->pos, n};
    input->pos += n;
    body->decoded += n;
    body->left -= n;
    if (!body->left)
        body->phase = body->phase == WL_FIXED_DATA ? WL_FINISHED : WL_DATA_CR;
}

enum wl_event wl_body_read(struct wl_body *body, struct wl_cursor *input,
                           bool eof, struct wl_span *payload)
{
    *payload = (struct wl_span){0};
    for (;;) {
        if (body->phase == WL_FINISHED) return WL_END;
        if (body->phase == WL_FAILED) return WL_ABORT;
        if (input->pos >= input->n) return eof ? fail(body, 400) : WL_INPUT;
        if (body->phase == WL_FIXED_DATA || body->phase == WL_CHUNK_DATA) {
            take_block(body, input, payload);
            return WL_PAYLOAD;
        }
        if (body->phase == WL_TRAILERS) {
            enum wl_scan result = wl_scan_line(&body->trailers, input);
            if (result == WL_MORE) continue;
            if (result == WL_TOO_MANY) return fail(body, 431);
            if (result == WL_LINE_READY) {
                if (!normalize(body, body->trailers.count - 1)) return fail(body, 400);
                continue;
            }
            if (result != WL_COMPLETE) return fail(body, 400);
            body->phase = WL_FINISHED;
            return WL_END;
        }
        uint8_t b;
        if (!wl_take(input, &b)) return fail(body, 400);
        unsigned status = framing_byte(body, b);
        if (status) return fail(body, status);
    }
}
