// Experiment only. Puts large blocks at a chosen offset in their page (AT) and
// can turn writev into sendmsg (MSG=1), to see which of the two costs CPU.
#define _GNU_SOURCE
#include <dlfcn.h>
#include <stddef.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/socket.h>
#include <sys/uio.h>
#define BIG (1 << 19)
#define SLOTS 64
extern void *__libc_malloc(size_t), *__libc_realloc(void *, size_t);
extern void __libc_free(void *);
static struct { char *at, *map; size_t size, room; } big[SLOTS];
static volatile int lock;
static long offset = -1;
static void take(void) { while (__sync_lock_test_and_set(&lock, 1)) ; }
static void give(void) { __sync_lock_release(&lock); }
static int find(void *p) { for (int i = 0; i < SLOTS; i++) if (big[i].at == p) return i; return -1; }
static void *place(size_t n) {
    if (offset < 0) { char *s = getenv("AT"); offset = s ? atol(s) : 16; }
    // Two MiB alignment, as both allocators happen to give for this size.
    size_t room = n + (4 << 20); char *map = mmap(0, room, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
    if (map == MAP_FAILED) return 0;
    char *at = (char *)(((uintptr_t)map + (2 << 20) - 1) & ~(uintptr_t)((2 << 20) - 1)) + offset;
    take(); int i = find(0); if (i < 0) abort(); big[i].at = at; big[i].map = map; big[i].size = n; big[i].room = room; give();
    return at;
}
void *malloc(size_t n) { return n >= BIG ? place(n) : __libc_malloc(n); }
void free(void *p) {
    if (!p) return;
    if (((uintptr_t)p & 4095) == (uintptr_t)offset) {
        take(); int i = find(p);
        if (i >= 0) { char *m = big[i].map; size_t r = big[i].room; big[i].at = 0; give(); munmap(m, r); return; }
        give();
    }
    __libc_free(p);
}
void *realloc(void *p, size_t n) {
    size_t had = 0;
    if (p) { take(); int i = find(p); if (i >= 0) had = big[i].size; give(); }
    if (!had && n < BIG) return __libc_realloc(p, n);
    void *q = malloc(n); if (!q) return 0;
    if (p) { if (!had) { extern size_t malloc_usable_size(void *); had = malloc_usable_size(p); } memcpy(q, p, had < n ? had : n); free(p); }
    return q;
}
ssize_t writev(int fd, const struct iovec *v, int n) {
    static int as_message = -1; static ssize_t (*real)(int, const struct iovec *, int);
    if (as_message < 0) as_message = getenv("MSG") != 0;
    if (as_message) { struct msghdr m = { .msg_iov = (struct iovec *)v, .msg_iovlen = n }; return sendmsg(fd, &m, MSG_NOSIGNAL); }
    if (!real) real = dlsym(RTLD_NEXT, "writev");
    return real(fd, v, n);
}
