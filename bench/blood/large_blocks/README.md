# Can Blood return the memory of large messages?

[Issue #381](https://github.com/davidfowl/wirelab/issues/381) · [Trial](trim.patch) · [The same question for Rattle](../../soak/rattle/worker_recovery/ceiling/)

**Not from the library. A host can, with one setting.** Upload bodies already go back, because [the library maps them separately](../../../spec/CONNECTIONS.md#does-returning-the-charge-return-the-memory). What stays is what the handler builds: here the `store` program's own copy of each upload. glibc keeps such a block with the thread that used it, up to 32 MiB each, since the Blood runtime raises its limit.

Resident memory after 100 waves of eight 4 MiB uploads on new connections and 1.5 s of rest, eight workers, one run each. The process starts at 3.8 MB:

| | At rest | Highest while resting between waves |
|---|---:|---:|
| As it is | 54.7 MB | 54.7 MB |
| The watchdog calls `std.mem.trim_heap()` 500 ms after the last large message | 45.2 MB | 58.0 MB |
| `MALLOC_MMAP_THRESHOLD_=131072` | 5.1 MB | 5.1 MB |
| `MALLOC_ARENA_MAX=1` | 8.5 MB | 12.5 MB |

The second row is the rule that works in Rattle. It does little here, because glibc's `malloc_trim` returns the free space at the top of an arena [only for the main one](https://sourceware.org/git/?p=glibc.git;a=blob;f=malloc/malloc.c;hb=refs/tags/glibc-2.39), and the workers use others. Memory maps showed one 4 MiB block left in each. We did not adopt it.

**What the setting costs.** Every block of 128 KiB or more then needs new pages. CPU per upload that the program copies and stores, medians of five starts each, in turn:

| Upload | As it is | With the threshold |
|---|---:|---:|
| 200 KB | 167 µs | 300 µs |
| 1 MiB | 0.93 ms | 1.33 ms |
| 4 MiB | 3.6 ms | 5.0 ms |

Set it for a server that seldom handles large bodies and shares its machine. A handler that [streams](../../../src/blood/README.md) large replies, or keeps the request body instead of a copy, does not need it.
