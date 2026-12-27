#include "target.h"
#include "field.h"
#include <arpa/inet.h>
#include <string.h>

static bool hex(uint8_t b)
{
    return (b >= '0' && b <= '9') || (wl_lower(b) >= 'a' && wl_lower(b) <= 'f');
}

static bool escaped(struct wl_cursor *c)
{
    uint8_t a, b;
    return wl_take(c, &a) && wl_take(c, &b) && hex(a) && hex(b) &&
           (a != '0' || b != '0');
}

static bool reg_char(uint8_t b)
{
    return (b >= '0' && b <= '9') || (wl_lower(b) >= 'a' && wl_lower(b) <= 'z') ||
           (b && strchr("-._~!$&'()*+;=", b));
}

static bool literal(struct wl_cursor c)
{
    uint8_t b;
    struct wl_cursor peek = c;
    if (!wl_take(&peek, &b)) return false;
    if (wl_lower(b) == 'v') {
        unsigned state = 0;
        while (wl_take(&c, &b)) {
            if (b >= 128) return false;
            state = wl_literal_table[128 * state + b];
            if (state == 5) return false;
        }
        return state == 4;
    }
    char text[INET6_ADDRSTRLEN];
    size_t len = 0;
    while (wl_take(&c, &b)) {
        if (len >= sizeof text - 1 || !b || b >= 128) return false;
        text[len++] = (char)b;
    }
    text[len] = 0;
    struct in6_addr address;
    return inet_pton(AF_INET6, text, &address) == 1;
}

static bool port(struct wl_cursor c, bool required)
{
    if (required && c.pos == c.n) return false;
    unsigned value = 0;
    uint8_t b;
    while (wl_take(&c, &b)) {
        if (b < '0' || b > '9') return false;
        value = value * 10 + b - '0';
        if (value > 65535) return false;
    }
    return true;
}

static bool authority(struct wl_cursor c, bool require_port)
{
    uint8_t b;
    struct wl_cursor peek = c;
    if (!wl_take(&peek, &b)) return false;
    if (b == '[') {
        struct wl_cursor inside = peek;
        while (wl_take(&peek, &b)) {
            if (b != ']') continue;
            inside.n = peek.pos - 1;
            if (!literal(inside)) return false;
            if (!wl_take(&peek, &b)) return !require_port;
            return b == ':' && port(peek, require_port);
        }
        return false;
    }
    bool dot = true, any = false;
    while (wl_take(&c, &b)) {
        if (b == ':') return any && port(c, require_port);
        if (b == '.') {
            if (dot) return false;
            dot = true;
        } else {
            if (b == '%' ? !escaped(&c) : !reg_char(b)) return false;
            dot = false;
            any = true;
        }
    }
    return any && !require_port;
}

static bool scheme(struct wl_cursor *target, const char *prefix)
{
    struct wl_cursor c = *target;
    uint8_t b;
    while (*prefix) {
        if (!wl_take(&c, &b) || wl_lower(b) != (uint8_t)*prefix++) return false;
    }
    *target = c;
    return true;
}

static bool path_query(struct wl_cursor c, struct wl_target *out)
{
    size_t start = c.pos;
    out->path = (struct wl_span){start, c.n - start};
    bool query = false;
    uint8_t b;
    while (wl_take(&c, &b)) {
        if (b == '?' && !query) {
            query = true;
            out->path.len = c.pos - 1 - start;
            out->query = (struct wl_span){c.pos, c.n - c.pos};
        } else if (b == '%') {
            if (!escaped(&c)) return false;
        } else if (!reg_char(b) && !(b && strchr(",/:@?", b))) return false;
    }
    return true;
}

static bool method(struct wl_cursor c, const char *word)
{
    uint8_t b;
    while (wl_take(&c, &b))
        if (!*word || b != (uint8_t)*word++) return false;
    return !*word;
}

unsigned wl_target_parse(const struct wl_section *s, const struct wl_plan *plan,
                         struct wl_target *out)
{
    *out = (struct wl_target){.authority = plan->host};
    if (plan->host.len && !authority(wl_view(s, plan->host), false)) return 400;
    struct wl_cursor m = wl_view(s, plan->request.method);
    struct wl_cursor c = wl_view(s, plan->request.target);
    if (method(m, "CONNECT")) {
        if (plan->request.legacy || !authority(c, true)) return 400;
        out->form = WL_AUTHORITY;
        out->authority = plan->request.target;
        return 0;
    }
    struct wl_cursor peek = c;
    uint8_t b;
    if (!wl_take(&peek, &b)) return 400;
    if (b == '*') {
        if (peek.pos != peek.n || !method(m, "OPTIONS")) return 400;
        out->form = WL_STAR;
        return 0;
    }
    if (b != '/') {
        if (!scheme(&c, "http://")) {
            if (!scheme(&c, "https://")) return 400;
            out->https = true;
        }
        out->form = WL_ABSOLUTE;
        struct wl_cursor host = c;
        while (wl_take(&c, &b)) {
            if (b == '/' || b == '?') {
                host.n = --c.pos;
                break;
            }
        }
        if (!authority(host, false)) return 400;
        out->authority = (struct wl_span){host.pos, host.n - host.pos};
    }
    return path_query(c, out) ? 0 : 400;
}
