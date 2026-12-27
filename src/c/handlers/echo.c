#include "echo.h"
#include <string.h>

static bool equals(const struct wl_section *s, struct wl_span span, const char *text)
{
    return span.len == strlen(text) && !memcmp(s->bytes + span.start, text, span.len);
}

struct wl_reply wl_echo(void *context, const struct wl_head *h, const struct wl_body *body,
                        struct wl_bytes content)
{
    (void)context;
    const struct wl_section *s = &h->section;
    struct wl_span method = h->plan.request.method;
    struct wl_span path = h->target.path;
    static const struct wl_header note = {"X-Observed-Note", "yes"};
    static const uint8_t hello[] = "Hello World!", missing[] = "Not found";
    if ((equals(s, method, "GET") || equals(s, method, "HEAD")) &&
        (!path.len || equals(s, path, "/")))
        return (struct wl_reply){.status = 200, .content = {hello, sizeof hello - 1}};
    if (equals(s, method, "POST") && equals(s, path, "/echo")) {
        struct wl_reply reply = {.status = 200, .content = content};
        struct wl_field f;
        for (size_t i = 0; wl_trailer(body, i, &f); i++) {
            if (equals(&body->trailers, f.name, "x-note") &&
                equals(&body->trailers, f.value, "end")) {
                reply.fields = &note;
                reply.count = 1;
            }
        }
        return reply;
    }
    return (struct wl_reply){.status = 404, .content = {missing, sizeof missing - 1}};
}
