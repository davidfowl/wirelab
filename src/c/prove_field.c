/* Check an arbitrary line index, and split a bounded line at any colon. */
#include "syntax.c"
#include "field.h"
#include <assert.h>

extern size_t nondet_size_t(void);

int main(void)
{
    struct wl_section s;
    s.count = nondet_size_t();
    s.used = nondet_size_t();
    size_t i = nondet_size_t();
    if (i <= WL_FIELDS) {
        s.lines[i].start = nondet_size_t();
        s.lines[i].len = nondet_size_t();
    }
    struct wl_cursor c;
    if (!line_cursor(&s, i, &c)) return 0;
    assert(i < s.count && i <= WL_FIELDS);
    assert(c.pos <= c.n && c.n <= s.used && s.used <= WL_SECTION);
    size_t first = c.pos;
    c.pos = nondet_size_t();
    __CPROVER_assume(first <= c.pos && c.pos < c.n);
    uint8_t ch;
    bool read = wl_take(&c, &ch);
    assert(read);
    struct wl_field field;
    if (!split_field(first, &c, &field)) return 0;
    struct wl_cursor name = wl_view(&s, field.name);
    struct wl_cursor value = wl_view(&s, field.value);
    assert(name.pos == first && first < name.n && name.n < c.n);
    assert(name.n + 1 == value.pos && value.pos <= value.n && value.n == c.n);
}
