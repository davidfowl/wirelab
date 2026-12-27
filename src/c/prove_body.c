/* CBMC checks individual transitions at the production limits. */
#include "body.c"
#include <assert.h>

extern size_t nondet_size_t(void);
extern uint8_t nondet_uchar(void);

int main(void)
{
    struct wl_body b;
    b.decoded = nondet_size_t();
    b.metadata = nondet_size_t();
    b.digits = nondet_size_t();
    b.left = nondet_size_t();
    b.phase = (enum wl_phase)nondet_uchar();
    __CPROVER_assume(b.decoded <= WL_BODY_LIMIT);
    __CPROVER_assume(b.metadata <= WL_METADATA);
    __CPROVER_assume(b.digits <= WL_LINE);
    __CPROVER_assume(b.left <= 16u * WL_BODY_LIMIT + 15u);

    if (b.phase == WL_FIXED_DATA || b.phase == WL_CHUNK_DATA) {
        __CPROVER_assume(b.left && b.left <= WL_BODY_LIMIT - b.decoded);
        struct wl_cursor c = {NULL, nondet_size_t(), nondet_size_t()};
        __CPROVER_assume(c.pos < c.n);
        size_t start = c.pos, old = b.left, decoded = b.decoded;
        struct wl_span out;
        take_block(&b, &c, &out);
        assert(out.start == start && out.len && out.len <= WL_BLOCK);
        assert(out.len <= c.n - start && c.pos == start + out.len);
        assert(b.left == old - out.len && b.decoded == decoded + out.len);
        assert(b.decoded <= WL_BODY_LIMIT && b.left <= WL_BODY_LIMIT - b.decoded);
        assert((b.phase == WL_FIXED_DATA || b.phase == WL_CHUNK_DATA) == (b.left != 0));
    } else {
        __CPROVER_assume(b.phase == WL_SIZE || b.phase == WL_SIZE_LF ||
                         b.phase == WL_DATA_CR || b.phase == WL_DATA_LF);
        if (b.phase == WL_DATA_CR || b.phase == WL_DATA_LF)
            __CPROVER_assume(b.left == 0 && b.digits == 0);
        if (!framing_byte(&b, nondet_uchar())) {
            assert(b.metadata <= WL_METADATA && b.digits <= WL_LINE);
            assert(b.left <= 16u * WL_BODY_LIMIT + 15u);
            if (b.phase == WL_CHUNK_DATA)
                assert(b.left && b.left <= WL_BODY_LIMIT - b.decoded);
            if (b.phase == WL_TRAILERS) assert(b.left == 0);
        }
    }
}
