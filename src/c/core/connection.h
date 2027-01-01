#ifndef WL_CONNECTION_H
#define WL_CONNECTION_H

#include "exchange.h"
#include <stdatomic.h>

struct wl_bytes { const uint8_t *data; size_t len; };
struct wl_header { const char *name, *value; };
enum wl_outcome { WL_PENDING, WL_WRITTEN, WL_INTERRUPTED };
struct wl_writer;
/* One nonempty block of at most WL_BLOCK per call. Empty writes are
 * ignored. Return true with no block to finish, false to abort. */
bool wl_write(struct wl_writer *writer, struct wl_bytes data);
enum wl_record { WL_OPEN_RECORD, WL_DATA_RECORD, WL_END_RECORD };
struct wl_stream {
    bool (*produce)(void *context, struct wl_writer *writer, size_t offset);
    void *context;
    size_t length; /* SIZE_MAX for unknown length */
    struct wl_header trailer;
    /* Pull handlers may transfer an unfinished upload to this callback
     * instead of produce. Request bytes are borrowed for one call only. */
    bool (*duplex)(void *context, struct wl_writer *writer, enum wl_record event,
                   struct wl_bytes input, const struct wl_body *body);
};

struct wl_transport {
    void *context;
    int (*read)(void *, uint8_t *, size_t);
    bool (*send)(void *, struct wl_bytes);
    bool (*flush)(void *);
};

struct wl_channel;
int wl_receive(struct wl_channel *channel, uint8_t *data, size_t size);
bool wl_send(struct wl_channel *channel, struct wl_bytes bytes);
typedef bool (*wl_owner)(void *context, struct wl_channel *channel);

struct wl_reply;
typedef struct wl_reply (*wl_continue)(void *context, unsigned index);

struct wl_reply {
    /* A 103 takes Link fields and a continuation only. The index starts at 1. */
    wl_continue next;
    void *next_context;
    wl_owner owner;
    struct wl_stream stream;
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

enum wl_admission { WL_ADMIT, WL_FORBID, WL_NOT_FOUND };

struct wl_config {
    unsigned max_interim; /* 1..16, including 100 Continue */
    wl_handler handle;
    void *context;
    size_t requests, body_limit;
    uint64_t head_ms, body_ms, write_ms;
    struct wl_selection selection;
    /* Called before a body reservation or grant. Refusal closes the connection. */
    enum wl_admission (*admit)(void *, const struct wl_head *, bool eligible);
};

enum wl_io { WL_READ, WL_WRITE, WL_FLUSH, WL_AGAIN, WL_FINISH, WL_DROP };
enum wl_stage { WL_READING_HEAD, WL_GRANT, WL_READING_BODY, WL_REPLY_HEAD,
                WL_REPLY_DATA, WL_HINT, WL_HINT_FLUSH, WL_RESUME, WL_SWITCHING,
                WL_DUPLEX_FLUSH, WL_DUPLEX, WL_CLOSING, WL_BROKEN };

struct wl_connection {
    struct wl_config config;
    wl_continue next;
    void *next_context;
    unsigned interim, hints;
    struct wl_exchange exchange;
    wl_owner owner;
    struct wl_head head;
    struct wl_body body;
    uint8_t *storage;
    size_t capacity, size, charge;
    /* Optional transport callback for a handler that pulls its body. */
    struct wl_reply (*pull)(void *, struct wl_connection *, uint64_t *);
    void *transport;
    atomic_size_t *available;
    atomic_int *outcome;
    const atomic_uint_fast64_t *stop_at;
    uint8_t header[WL_SECTION + 1];
    struct wl_bytes output, pending;
    struct wl_stream stream;
    size_t produced;
    bool chunked;
    bool partial; /* The client has the start of a reply, and the rest is still owed. */
    enum { WL_START_RECORDS, WL_READ_RECORDS, WL_LAST_CHUNK, WL_RECORDS_DONE } records;
    enum wl_stage stage;
    uint64_t deadline, body_start;
};

struct wl_config wl_defaults(wl_handler handler);
bool wl_open(struct wl_connection *c, struct wl_config config, uint64_t now);
void wl_dispose(struct wl_connection *c);

/* Use monotonic milliseconds. Preserve the unconsumed suffix across writes.
 * On WL_WRITE send at most output.len, then report the actual count once.
 * WL_AGAIN requires another drive with fresh time before any I/O.
 * WL_FINISH requests staged output shutdown. WL_DROP ends the transport. */
enum wl_io wl_drive(struct wl_connection *c, struct wl_cursor *input, bool eof, uint64_t now);
/* On WL_FLUSH, publish only after the transport confirms the entire head.
 * A hint resumes on the next drive. A switch lends the channel through
 * the owner call and never resumes HTTP. */
bool wl_publish(struct wl_connection *c, struct wl_cursor *input, struct wl_transport transport);
bool wl_written(struct wl_connection *c, size_t sent, uint64_t now);
#endif
