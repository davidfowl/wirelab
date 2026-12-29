// Preload. Counts live malloc blocks and bytes by size class in a shared file.
#define _GNU_SOURCE
#include <dlfcn.h>
#include <fcntl.h>
#include <malloc.h>
#include <stdlib.h>
#include <sys/mman.h>
#include <unistd.h>
static long spare[128], *at = spare;
extern void *__libc_malloc(size_t); extern void *__libc_calloc(size_t,size_t); extern void *__libc_realloc(void*,size_t); extern void __libc_free(void*);
static void note(void *p, long d){ if(!p) return; size_t n=malloc_usable_size(p); int k=64-__builtin_clzl(n|1);
  __atomic_add_fetch(at+2*k,d,__ATOMIC_RELAXED); __atomic_add_fetch(at+2*k+1,d*(long)n,__ATOMIC_RELAXED); }
__attribute__((constructor)) static void start(void){ const char*f=getenv("COUNT_FILE"); if(!f) return; int fd=open(f,O_RDWR|O_CREAT,0600); if(fd<0||ftruncate(fd,4096)) return;
  long*m=mmap(0,4096,PROT_READ|PROT_WRITE,MAP_SHARED,fd,0); if(m==MAP_FAILED) return; for(int i=0;i<128;i++) m[i]=spare[i]; at=m; close(fd);}
void *malloc(size_t n){ void*p=__libc_malloc(n); note(p,1); return p; }
void *calloc(size_t a,size_t b){ void*p=__libc_calloc(a,b); note(p,1); return p; }
void *realloc(void*o,size_t n){ note(o,-1); void*p=__libc_realloc(o,n); if(p) note(p,1); else if(n) note(o,1); return p; }
void free(void*p){ note(p,-1); __libc_free(p); }
