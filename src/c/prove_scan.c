/* CBMC only. Check the same functions compiled into the reader. */
#include "reader.c"
#include <assert.h>

extern size_t nondet_size_t(void);
extern uint8_t nondet_uchar(void);

int main(void)
{
    struct wl_section s;
    s.used = nondet_size_t();
    s.start = nondet_size_t();
    s.count = nondet_size_t();
    s.cr = nondet_uchar() != 0;
    s.trailers = nondet_uchar() != 0;
    s.skipped = nondet_uchar() != 0;
    size_t old_count = s.count;
    __CPROVER_assume(s.start <= s.used && s.used <= WL_SECTION);
    __CPROVER_assume(s.count <= WL_FIELDS + (size_t)!s.trailers);
    advance(&s, nondet_uchar());
    assert(s.start <= s.used && s.used <= WL_SECTION);
    assert(s.count <= WL_FIELDS + (size_t)!s.trailers);
    if (s.count != old_count) {
        struct wl_span line = s.lines[old_count];
        assert(line.start <= s.used && line.len <= s.used - line.start);
    }

    uint8_t bytes[WL_SECTION], out;
    struct wl_cursor c = {bytes, nondet_size_t(), nondet_size_t()};
    __CPROVER_assume(c.pos <= c.n && c.n <= sizeof bytes);
    size_t old = c.pos;
    bool taken = wl_take(&c, &out);
    assert(taken == (old < c.n));
    assert(c.pos == old + taken && c.pos <= c.n);
}
