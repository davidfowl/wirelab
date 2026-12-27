#include "echo.h"
#include "listener.h"
#include <arpa/inet.h>
#include <assert.h>
#include <stdio.h>
#include <string.h>

struct example {
    struct wl_listener *listener;
    const char *action;
    bool metadata;
};

static struct wl_reply pull(void *arg, const struct wl_head *head, struct wl_upload *upload,
                            const struct wl_body *body)
{
    struct example *example = arg;
    struct wl_reply reply = {.status = 200};
    if (head->target.path.len == 5 &&
        !memcmp(head->section.bytes + head->target.path.start, "/next", 5)) {
        puts("next");
        wl_stop(example->listener);
        return (struct wl_reply){.status = 204};
    }
    puts("head");
    uint8_t bytes[4];
    assert(wl_read(upload, bytes, 1) == 1 && bytes[0] == 'a');
    puts("first");
    if (!strcmp(example->action, "stop")) {
        puts("partial");
        wl_stop(example->listener);
        return reply;
    }
    size_t used = 1;
    int n;
    while ((n = wl_read(upload, bytes, sizeof bytes)) > 0) {
        if (example->metadata) {
            for (int i = 0; i < n; i++) assert(bytes[i] == 'z');
        } else if (!strcmp(example->action, "read"))
            assert((size_t)n <= 3 - used && !memcmp(bytes, "abc" + used, (size_t)n));
        used += (size_t)n;
    }
    if (!n) {
        assert(used == (example->metadata ? 128u : 3u));
        printf("complete %zu\n", body->trailers.count);
    }
    if (n || head->options.close) wl_stop(example->listener);
    return reply;
}

int main(int argc, char **argv)
{
    bool metadata = argc == 3 && !strcmp(argv[1], "--metadata");
    assert(argc == 2 || (metadata && !strcmp(argv[2], "drain")));
    struct example example = {.action = argv[argc - 1], .metadata = metadata};
    struct wl_settings settings = wl_settings(wl_echo);
    settings.pull = pull;
    settings.http.context = &example;
    struct sockaddr_in address = {.sin_family = AF_INET, .sin_addr.s_addr = htonl(INADDR_LOOPBACK)};
    example.listener = wl_bind(settings, address);
    assert(example.listener);
    setvbuf(stdout, NULL, _IONBF, 0);
    printf("%u\n", wl_port(example.listener));
    int status = wl_serve(example.listener);
    wl_destroy(example.listener);
    return status;
}
