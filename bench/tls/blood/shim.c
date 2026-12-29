// The whole of the C that Blood would have to trust beside rustls: bytes in, bytes out.
#include "rustls.h"
#include <string.h>
struct span { uint8_t *at; size_t left; };
static rustls_io_result feed(void *to, uint8_t *buf, size_t n, size_t *out) {
    struct span *s = to; *out = n < s->left ? n : s->left; memcpy(buf, s->at, *out); s->at += *out; s->left -= *out; return 0;
}
static rustls_io_result take(void *to, const uint8_t *buf, size_t n, size_t *out) {
    struct span *s = to; *out = n < s->left ? n : s->left; memcpy(s->at, buf, *out); s->at += *out; s->left -= *out; return 0;
}
int32_t wire_tls_config(const char *roots, uint64_t *out) {
    struct rustls_root_cert_store_builder *b = rustls_root_cert_store_builder_new();
    const struct rustls_root_cert_store *store; struct rustls_server_cert_verifier *verifier;
    if (rustls_root_cert_store_builder_load_roots_from_file(b, roots, true) != RUSTLS_RESULT_OK) return -1;
    if (rustls_root_cert_store_builder_build(b, &store) != RUSTLS_RESULT_OK) return -2;
    if (rustls_web_pki_server_cert_verifier_builder_build(rustls_web_pki_server_cert_verifier_builder_new(store), &verifier) != RUSTLS_RESULT_OK) return -3;
    struct rustls_client_config_builder *c = rustls_client_config_builder_new();
    rustls_client_config_builder_set_server_verifier(c, verifier);
    struct rustls_slice_bytes alpn = { (const uint8_t *)"http/1.1", 8 };
    if (rustls_client_config_builder_set_alpn_protocols(c, &alpn, 1) != RUSTLS_RESULT_OK) return -4;
    const struct rustls_client_config *config;
    if (rustls_client_config_builder_build(c, &config) != RUSTLS_RESULT_OK) return -5;
    *out = (uint64_t)config; return 0;
}
int32_t wire_tls_client(uint64_t config, const char *name, uint64_t *out) {
    struct rustls_connection *c;
    if (rustls_client_connection_new((const struct rustls_client_config *)config, name, &c) != RUSTLS_RESULT_OK) return -1;
    *out = (uint64_t)c; return 0;
}
// Bytes from the peer. An empty input is the end of the transport. Returns a rustls result.
uint32_t wire_tls_feed(uint64_t c, const uint8_t *data, size_t n) {
    struct span s = { (uint8_t *)data, n };
    do {
        size_t got;
        if (rustls_connection_read_tls((struct rustls_connection *)c, feed, &s, &got)) return RUSTLS_RESULT_IO;
        rustls_result r = rustls_connection_process_new_packets((struct rustls_connection *)c);
        if (r != RUSTLS_RESULT_OK) return r;
    } while (s.left);
    return RUSTLS_RESULT_OK;
}
size_t wire_tls_take(uint64_t c, uint8_t *out, size_t n) {
    struct span s = { out, n }; size_t went;
    while (s.left && rustls_connection_wants_write((struct rustls_connection *)c)) rustls_connection_write_tls((struct rustls_connection *)c, take, &s, &went);
    return n - s.left;
}
uint32_t wire_tls_read(uint64_t c, uint8_t *out, size_t n, uint64_t *got) { size_t g = 0; uint32_t r = rustls_connection_read((struct rustls_connection *)c, out, n, &g); *got = g; return r; }
uint32_t wire_tls_write(uint64_t c, const uint8_t *data, size_t n) { size_t g; return rustls_connection_write((struct rustls_connection *)c, data, n, &g); }
int32_t wire_tls_shaking(uint64_t c) { return rustls_connection_is_handshaking((struct rustls_connection *)c); }
size_t wire_tls_error(uint32_t r, uint8_t *out, size_t n) { size_t g; rustls_error(r, (char *)out, n, &g); return g; }
void wire_tls_free(uint64_t c) { rustls_connection_free((struct rustls_connection *)c); }
