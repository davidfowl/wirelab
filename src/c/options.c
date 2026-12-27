#include "options.h"
#include "field.h"
#include "policy.h"

static bool eat(struct wl_cursor *c, uint8_t ch)
{
    struct wl_cursor next = *c;
    uint8_t b;
    if (!wl_stored(&next, &b) || b != ch) return false;
    *c = next;
    return true;
}

static void space(struct wl_cursor *c)
{
    while (eat(c, ' ') || eat(c, '\t')) {}
}

static bool word(struct wl_cursor *c)
{
    size_t first = c->pos;
    struct wl_cursor next = *c;
    uint8_t b;
    while (wl_stored(&next, &b) && wl_token(b)) *c = next;
    return first != c->pos;
}

static bool quoted_tail(struct wl_cursor *c)
{
    uint8_t b;
    while (wl_stored(c, &b)) {
        if (b == '"') return true;
        if (b == '\\' && !wl_stored(c, &b)) return false;
    }
    return false;
}

static bool argument(struct wl_cursor *c)
{
    return eat(c, '"') ? quoted_tail(c) : word(c);
}

/* Credential schemes have their own grammar. Enforce the shared
 * restriction that each unquoted comma introduces another parameter. */
static bool credentials(struct wl_cursor c, bool *seen)
{
    if (*seen) return false;
    *seen = true;
    uint8_t b;
    while (wl_stored(&c, &b)) {
        if (b == '"' && !quoted_tail(&c)) return false;
        if (b != ',') continue;
        space(&c);
        if (!word(&c)) return false;
        space(&c);
        if (!eat(&c, '=')) return false;
        space(&c);
        /* SignedHeaders in the shared AWS4 case is a semicolon list. */
        if (eat(&c, '"')) {
            if (!quoted_tail(&c)) return false;
        } else {
            if (!word(&c)) return false;
            while (eat(&c, ';')) if (!word(&c)) return false;
        }
        space(&c);
        struct wl_cursor next = c;
        if (wl_stored(&next, &b) && b != ',') return false;
    }
    return true;
}

static bool parameters(struct wl_cursor *c, bool allow_space)
{
    space(c);
    while (eat(c, ';')) {
        space(c);
        if (!word(c)) continue;
        if (allow_space) space(c);
        if (!eat(c, '=')) return false;
        if (allow_space) space(c);
        if (!argument(c)) return false;
        space(c);
    }
    return true;
}

/* Parse each parameter before looking for the next separator. A quoted
 * string may contain both escaped quotes and commas. */
unsigned wl_codings(struct wl_cursor c, bool *unsupported)
{
    unsigned state = 0;
    do {
        space(&c);
        struct wl_cursor name = c;
        if (!word(&c)) return 3;
        name.n = c.pos;
        bool chunked = wl_matches(name, "chunked");
        if (chunked) space(&c);
        else {
            if (!parameters(&c, true)) return 3;
            *unsupported = true;
        }
        state = wl_coding_table[2 * state + chunked];
    } while (eat(&c, ','));
    if (c.pos != c.n) return 3;
    return state == 2 ? 1 : state == 1 ? 2 : 3;
}

static bool member(struct wl_options *o, enum wl_list kind, struct wl_cursor *c)
{
    struct wl_cursor token = *c;
    if (!word(c)) return false;
    token.n = c->pos;
    switch (kind) {
    case WL_CONNECTION:
        o->close |= wl_matches(token, "close");
        o->upgrade |= wl_matches(token, "upgrade");
        o->te |= wl_matches(token, "te");
        return true;
    case WL_EXPECT: {
        bool assigned = eat(c, '=');
        if (assigned && (!argument(c) || !parameters(c, false))) return false;
        bool bare = !assigned && wl_matches(token, "100-continue");
        o->invitation = wl_invitation_table[2 * o->invitation + bare];
        return true;
    }
    case WL_UPGRADE:
        return !eat(c, '/') || word(c);
    case WL_TE:
        if (wl_matches(token, "chunked")) return false;
        if (wl_matches(token, "trailers")) {
            o->trailers = true;
            return true;
        }
        return parameters(c, true);
    default: return false;
    }
}

bool wl_option_field(struct wl_options *o, struct wl_cursor name,
                     struct wl_cursor c, bool legacy)
{
    if (wl_matches(name, "authorization")) return credentials(c, &o->authorization);
    if (wl_matches(name, "proxy-authorization")) return credentials(c, &o->proxy_authorization);
    enum wl_list kind;
    if (wl_matches(name, "connection")) kind = WL_CONNECTION;
    else if (legacy) return true;
    else if (wl_matches(name, "expect")) kind = WL_EXPECT;
    else if (wl_matches(name, "te")) kind = WL_TE;
    else if (wl_matches(name, "upgrade")) kind = WL_UPGRADE;
    else return true;

    for (;;) {
        space(&c);
        struct wl_cursor look = c;
        if (c.pos == c.n || eat(&look, ',')) {
            if (++o->empty[kind] > 16) return false;
        } else if (!member(o, kind, &c)) return false;
        space(&c);
        if (c.pos == c.n) return true;
        if (!eat(&c, ',')) return false;
    }
}
