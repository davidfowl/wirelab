# What sets the memory that Rattle keeps after uploads?

[Issue #257](https://github.com/davidfowl/wirelab/issues/257) · [Rule](../../../../../spec/CONNECTIONS.md#does-returning-the-charge-return-the-memory) · [Model](../../../../../vigil/models/large_blocks.vigil) · [Test](../../../../../tests/library/large_messages.py)

**The largest amount held at once, not the number of workers.** Rattle's allocator keeps freed blocks above about 256 KiB in [one cache for the whole process](https://github.com/anthropics/rattle/blob/3237c1496bb7566637d2bacf51c67d8c984d4e56/rattle/library/heap/src/alloc/kept.rt), up to about 400 MiB. It never returned them on its own.

[Waves](waves.py) of 4 MiB uploads, a new connection for each, native build at `3c4a16e3`. Resident memory after the last wave, with nothing in progress:

| Workers | Uploads at once | Waves | At rest |
|---:|---:|---:|---:|
| 8 | 1 | 600 | 5.9 MB |
| 8 | 2 | 600 | 11.6 MB |
| 8 | 4 | 600 | 42.6 MB |
| 8 | 8 | 600 | 67.7 MB |
| 4 | 8 | 800 | 55.7 MB |
| 16 | 8 | 800 | 61.4 MB |

It levels off at up to about twice what the uploads held. The default budget of 32 MiB for bodies therefore bounds it near 70 MB. It is not a leak.

## What changed?

A worker that has handled a message of 256 KiB or more leaves the time when its visit ends. The keeper, the thread that serves nobody, returns the cache 500 ms after the last such time. No worker is away for it, so it also works with one worker, and small requests may go on meanwhile. [Earlier trials](../keep_one/) cleaned up in the workers. They had to keep one back and did nothing with a pool of one.

| 200 waves | Before, after 1.5 s of rest | After |
|---|---:|---:|
| 8 workers, 8 uploads at once | 58.0 MB | 3.7 MB |
| 1 worker, 1 upload | 5.5 MB | 1.4 MB |

**What it costs.** The first large message after a pause needs new pages. With 0.7 s between them, one 4 MiB upload took 4.1 to 4.8 ms, against 2.3 to 2.5 before ([gap.py](gap.py), three runs of 20 each, in turn). The server used about 160 ms of CPU for the 20 instead of 110 to 120. A client that sent small requests meanwhile saw no difference. In [twelve paired rounds](pairs.csv) 1 MiB replies took 1.02 of the CPU (0.87 to 1.14) and small replies with 1,000 open connections 0.99 (0.95 to 1.04).

## Which limit applies?

The earlier checks asked that resting memory grow by at most 10% over the first reading. The process starts near 1.6 MB, so a build that rested at 2.6 and then 4.9 MB [failed with 88%](../shared_idle/), while the ordinary one kept 53 MB. That limit rejected the improvement it was meant to find. For this issue we replace it with an absolute one: after a rest, at most 6 MiB more than before the uploads. This is a new criterion. The earlier results stay as recorded, and they fail the old one.

The peak under load has not changed. It still follows the uploads in progress and their buffers.
