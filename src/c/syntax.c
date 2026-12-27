#include "syntax.h"
#include "policy.h"

bool wl_token(uint8_t b)
{
    if ((b >= '0' && b <= '9') || (b >= 'A' && b <= 'Z') ||
        (b >= 'a' && b <= 'z')) return true;
    switch (b) {
    case '!': case '#': case '$': case '%': case '&': case '\'':
    case '*': case '+': case '-': case '.': case '^': case '_':
    case 96: case '|': case '~': return true;
    default: return false;
    }
}

static bool line_cursor(const struct wl_section *s, size_t i, struct wl_cursor *c)
{
    if (i >= s->count || i > WL_FIELDS || s->used > WL_SECTION) return false;
    struct wl_span span = s->lines[i];
    if (span.start > s->used || span.len > s->used - span.start) return false;
    *c = (struct wl_cursor){s->bytes, span.start + span.len, span.start};
    return true;
}

/* Cursor is just past the first colon of this line. */
static bool split_field(size_t first, const struct wl_cursor *c, struct wl_field *field)
{
    if (c->pos - first == 1) return false;
    field->name = (struct wl_span){first, c->pos - first - 1};
    field->value = (struct wl_span){c->pos, c->n - c->pos};
    return true;
}

bool wl_field_line(const struct wl_section *s, size_t index, struct wl_field *field)
{
    struct wl_cursor c = {s->bytes, 0, 0};
    if (!line_cursor(s, index, &c)) return false;
    size_t first = c.pos;
    uint8_t b;
    while (wl_stored(&c, &b)) {
        if (b == ':') return split_field(first, &c, field);
        if (!wl_token(b)) return false;
    }
    return false;
}

/* The request line has two literal spaces. For an overlong prefix keep
 * track of which part was interrupted at the line limit. */
static unsigned words(struct wl_cursor *c, struct wl_start *out, bool over)
{
    uint8_t b;
    size_t begin = c->pos;
    while (true) {
        if (!wl_stored(c, &b)) return over && c->pos > begin ? 501 : 400;
        if (b == ' ') break;
        if (!wl_token(b)) return 400;
    }
    if (c->pos - begin == 1) return 400;
    out->method = (struct wl_span){begin, c->pos - begin - 1};
    begin = c->pos;
    while (true) {
        if (!wl_stored(c, &b)) return over && c->pos > begin ? 414 : 400;
        if (b == ' ') break;
        if (b < 33 || b > 126 || b == '#') return 400;
    }
    if (c->pos - begin == 1) return 400;
    out->target = (struct wl_span){begin, c->pos - begin - 1};
    return 0;
}

unsigned wl_long_status(const struct wl_section *s)
{
    if (s->used != WL_LINE) return 400;
    struct wl_cursor c = {s->bytes, s->used, 0};
    struct wl_start ignored;
    unsigned status = words(&c, &ignored, true);
    if (status) return status;
    /* Only a partial, correctly spelled version can be interrupted. */
    static const uint8_t pattern[] = "HTTP/0.0";
    if (c.n - c.pos >= sizeof pattern - 1) return 400;
    for (size_t i = 0; i < sizeof pattern - 1; i++) {
        uint8_t b;
        bool inside = wl_stored(&c, &b);
        if (!inside) b = s->excess;
        if (pattern[i] == '0' ? b < '0' || b > '9' : b != pattern[i]) return 400;
        if (!inside) return 414;
    }
    return 400;
}

unsigned wl_request_line(const struct wl_section *s, struct wl_start *start)
{
    struct wl_cursor c = {s->bytes, 0, 0};
    if (!line_cursor(s, 0, &c) || words(&c, start, false)) return 400;
    static const uint8_t prefix[] = "HTTP/";
    uint8_t b, major, minor;
    for (size_t i = 0; i < sizeof prefix - 1; i++)
        if (!wl_stored(&c, &b) || b != prefix[i]) return 400;
    if (!wl_stored(&c, &major) || !wl_stored(&c, &b) || b != '.' ||
        !wl_stored(&c, &minor) || c.pos != c.n ||
        major < '0' || major > '9' || minor < '0' || minor > '9') return 400;
    start->legacy = major == '1' && minor == '0';
    return start->legacy ? 0 : wl_version_table[(major - '0') * 10 + minor - '0'];
}
