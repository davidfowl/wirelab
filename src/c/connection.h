#ifndef WL_CONNECTION_H
#define WL_CONNECTION_H

#include "exchange.h"
#include <stdatomic.h>

struct wl_bytes { const uint8_t *data; size_t len; };
struct wl_header { const char *name, *value; };
enum wl_outcome { WL_PENDING, WL_WRITTEN, WL_INTERRUPTED };
struct wl_reply {
    unsigned status;
    struct wl_bytes content;
    const struct wl_header *fields;
    size_t count;
    bool close;
    atomic_int *outcome;  /* Optional, initialize to WL_PENDING before returning. */
};

/* Request storage belongs to the connection through final write completion.
 * Reply pointers must remain live until then. Copy any input retained longer. */
typedef struct wl_reply (*wl_handler)(void *context, const struct wl_head *head,
                                      const struct wl_body *body, struct wl_bytes content);

struct wl_config {
    wl_handler handle;
    void *context;
    size_t requests, body_limit;
    uint64_t head_ms, body_ms, write_ms;
};

enum wl_io { WL_READ, WL_WRITE, WL_FINISH, WL_DROP };
enum wl_stage { WL_READING_HEAD, WL_GRANT, WL_READING_BODY, WL_REPLY_HEAD,
                WL_REPLY_DATA, WL_CLOSING, WL_BROKEN };

struct wl_connection {
    struct wl_config config;
    struct wl_exchange exchange;
    struct wl_head head;
    struct wl_body body;
    uint8_t *storage;
    size_t capacity, size, charge;
    atomic_size_t *available;
    atomic_int *outcome;
    const atomic_uint_fast64_t *stop_at;
    uint8_t header[WL_SECTION + 1];
    struct wl_bytes output, pending;
    enum wl_stage stage;
    uint64_t deadline, body_start;
};

struct wl_config wl_defaults(wl_handler handler);
bool wl_open(struct wl_connection *c, struct wl_config config, uint64_t now);
void wl_dispose(struct wl_connection *c);

/* Use monotonic milliseconds. Preserve the unconsumed suffix across writes.
 * On WL_WRITE send at most output.len, then report the actual count once.
 * WL_FINISH requests staged output shutdown. WL_DROP ends the transport. */
enum wl_io wl_drive(struct wl_connection *c, struct wl_cursor *input, bool eof, uint64_t now);
bool wl_written(struct wl_connection *c, size_t sent, uint64_t now);
#endif
