// What C# calls: bytes in, bytes out, with one crossing for each step. It is for measuring only.
#include "rustls.h"
#include <string.h>
struct span { uint8_t *at; size_t left; };
static rustls_io_result feed(void *to, uint8_t *buf, size_t n, size_t *out) { struct span *s = to; *out = n < s->left ? n : s->left; memcpy(buf, s->at, *out); s->at += *out; s->left -= *out; return 0; }
static rustls_io_result take(void *to, const uint8_t *buf, size_t n, size_t *out) { struct span *s = to; *out = n < s->left ? n : s->left; memcpy(s->at, buf, *out); s->at += *out; s->left -= *out; return *out ? 0 : 11; }
const void *w_client(const char *roots) {
    struct rustls_root_cert_store_builder *b = rustls_root_cert_store_builder_new();
    const struct rustls_root_cert_store *store; struct rustls_server_cert_verifier *v; const struct rustls_client_config *c;
    if (rustls_root_cert_store_builder_load_roots_from_file(b, roots, true) != RUSTLS_RESULT_OK || rustls_root_cert_store_builder_build(b, &store) != RUSTLS_RESULT_OK) return 0;
    if (rustls_web_pki_server_cert_verifier_builder_build(rustls_web_pki_server_cert_verifier_builder_new(store), &v) != RUSTLS_RESULT_OK) return 0;
    struct rustls_client_config_builder *k = rustls_client_config_builder_new(); rustls_client_config_builder_set_server_verifier(k, v);
    return rustls_client_config_builder_build(k, &c) == RUSTLS_RESULT_OK ? c : 0;
}
const void *w_server(const uint8_t *pem, size_t n, const uint8_t *key, size_t m, size_t tickets) {
    const struct rustls_certified_key *k; const struct rustls_server_config *c;
    if (rustls_certified_key_build(pem, n, key, m, &k) != RUSTLS_RESULT_OK) return 0;
    struct rustls_server_config_builder *b = rustls_server_config_builder_new();
    rustls_server_config_builder_set_certified_keys(b, &k, 1); rustls_server_config_builder_set_send_tls13_tickets(b, tickets);
    return rustls_server_config_builder_build(b, &c) == RUSTLS_RESULT_OK ? c : 0;
}
void *w_connect(const void *c, const char *name) { struct rustls_connection *r; return rustls_client_connection_new(c, name, &r) == RUSTLS_RESULT_OK ? r : 0; }
void *w_accept(const void *c) { struct rustls_connection *r; return rustls_server_connection_new(c, &r) == RUSTLS_RESULT_OK ? r : 0; }
static size_t drain(struct rustls_connection *c, uint8_t *out, size_t room) { struct span s = { out, room }; size_t w; while (s.left && rustls_connection_wants_write(c)) if (rustls_connection_write_tls(c, take, &s, &w)) break; return room - s.left; }
// Everything one handshake flight needs. Returns the bytes to send, or -1.
int64_t w_shake(struct rustls_connection *c, const uint8_t *in, size_t n, uint8_t *out, size_t room, int32_t *shaking) {
    struct span s = { (uint8_t *)in, n }; size_t got;
    while (s.left) { if (rustls_connection_read_tls(c, feed, &s, &got) || rustls_connection_process_new_packets(c) != RUSTLS_RESULT_OK) return -1; }
    *shaking = rustls_connection_is_handshaking(c); return drain(c, out, room);
}
// Ciphertext in, plaintext out, in one crossing. used says how much of the input was taken.
int64_t w_open(struct rustls_connection *c, const uint8_t *in, size_t n, size_t *used, uint8_t *out, size_t room) {
    struct span s = { (uint8_t *)in, n }; size_t got, total = 0;
    for (;;) {
        size_t g = 0; rustls_result r = rustls_connection_read(c, out + total, room - total, &g);
        if (r == RUSTLS_RESULT_OK) { total += g; if (!g || total == room) break; continue; }
        if (r != RUSTLS_RESULT_PLAINTEXT_EMPTY) return -1;
        if (!s.left) break;
        if (rustls_connection_read_tls(c, feed, &s, &got) || rustls_connection_process_new_packets(c) != RUSTLS_RESULT_OK) return -1;
    }
    *used = n - s.left; return total;
}
int64_t w_seal(struct rustls_connection *c, const uint8_t *in, size_t n, size_t *used, uint8_t *out, size_t room) {
    size_t g, at = 0; *used = 0;
    while (*used < n) { if (rustls_connection_write(c, in + *used, n - *used < 16384 ? n - *used : 16384, &g) != RUSTLS_RESULT_OK) return -1; *used += g; at += drain(c, out + at, room - at); if (!g) break; }
    return at;
}
void w_free(struct rustls_connection *c) { rustls_connection_free(c); }
