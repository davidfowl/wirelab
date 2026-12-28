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

A worker that has handled a message of 256 KiB or more leaves the time when its visit ends. The keeper, the thread that serves nobody, returns the cache 500 ms after the last such time. This is the first version, 5e515661. [The rule changed later](#what-did-ten-minutes-of-mixed-traffic-show). No worker is away for it, so it also works with one worker, and small requests may go on meanwhile. [Earlier trials](../keep_one/) cleaned up in the workers. They had to keep one back and did nothing with a pool of one.

| 200 waves | Before, after 1.5 s of rest | After |
|---|---:|---:|
| 8 workers, 8 uploads at once | 58.0 MB | 3.7 MB |
| 1 worker, 1 upload | 5.5 MB | 1.4 MB |

**What it costs.** The first large message after a pause needs new pages. With 0.7 s between them, one 4 MiB upload took 4.1 to 4.8 ms, against 2.3 to 2.5 before ([gap.py](gap.py), three runs of 20 each, in turn). The server used about 160 ms of CPU for the 20 instead of 110 to 120. A client that sent small requests meanwhile saw no difference. In [twelve paired rounds](pairs.csv) 1 MiB replies took 1.02 of the CPU (0.87 to 1.14) and small replies with 1,000 open connections 0.99 (0.95 to 1.04).

## Which limit applies?

The earlier checks asked that resting memory grow by at most 10% over the first reading. The process starts near 1.6 MB, so a build that rested at 2.6 and then 4.9 MB [failed with 88%](../shared_idle/), while the ordinary one kept 53 MB. That limit rejected the improvement it was meant to find. For this issue we replace it with an absolute one: after a rest, at most 6 MiB more than before the uploads. This is a new criterion. The earlier results stay as recorded, and they fail the old one.

The peak under load has not changed. It still follows the uploads in progress and their buffers.

## Does it level off after many uploads?

The [long run](../long_run/) could not tell. It uses 64 workers, and each of its 12 periods is three waves of eight uploads of 4 MiB. We [repeated it](longer.py) with the build before the change (3c4a16e3) and the one after (4a98b299) in turn, two starts each. The table shows resting memory after the last period, and the highest reading of either start ([every period](periods.csv)). In this section 1 MB is 1,000 KiB, the unit of the readings.

| Uploads | Rest before | Rest after | Highest before | Highest after |
|---|---:|---:|---:|---:|
| Fixed length, connections kept | 66.9 and 72.0 MB | 17.0 and 17.4 | 72.0 | 52.6 |
| Fixed length, new connections | 70.9 and 72.6 | 16.9 and 17.7 | 72.6 | 60.9 |
| Chunked, connections kept | 53.0 and 56.2 | 11.4 and 11.7 | 56.2 | 43.8 |
| Chunked, new connections | 51.9 and 59.2 | 11.6 and 11.7 | 59.2 | 52.9 |

The limit for the highest reading is 67.3 MB. The old build went over it in three starts of eight and the new one in none. All requests succeeded. The new build used 6% more CPU over the whole run at the median.

**It levels off, with 64 workers near 20 MB.** The new build still rose in its twelfth period, so we ran it for 60. With fixed lengths it rested at 18.7 MB after 20 periods and 19.8 after 60. With chunks it was 12.2 and 12.6. What remains fits memory below 256 KiB that each worker keeps for itself, about 0.2 to 0.3 MB per worker. We have not traced it. A server with 64 workers therefore misses the 6 MiB limit above, which we set and tested with 8.

**One reading went over.** In the run of 60 periods the highest reading with fixed lengths was 68.6 MB, 2% over its limit. The 10% growth check still fails too, because the first period rests at 5 to 7 MB. These runs last minutes and use one machine.

## What did ten minutes of mixed traffic show?

Native Rattle had never run the [mixed soak](../../../README.md#workload) in full. At 4a98b299 it served 4,638,881 requests in 20 periods of 30 seconds with no wrong or missing reply. Its slowest small GET took 47 ms, the whole budget came back after each period and it stopped cleanly. Resting memory grew within its 10% limit. **Peak memory missed its limit**, at 112,920 KiB against 67,288.

The first version of the rule had two gaps.

* It counted from the last large message. While new clients kept uploading there was always a recent one, so nothing went back.
* It noted a large message when the worker left the client. With few clients a worker stays, so a client that uploaded and went on with small requests held the memory for as long as it went on.

Now the first large message since the last return sets the time, and a worker notes it when that message is gone. The [test](../../../../../tests/library/large_messages.py) covers both. At rest, with 3.2 MB before the uploads:

| While this goes on | First version | Now |
|---|---:|---:|
| Nothing large | 4.9 to 5.2 MB | 5.4 to 5.7 |
| New clients that upload 300 KB | 26.7 to 31.7 | 6.0 |
| Four clients that uploaded and stay | 16.4 to 19.5 | 5.7 |

In two pairs of 50 seconds of the mixed soak the peak fell from 100 and 109 MB to 75 and 77. A full run of ten minutes at ebab0e5f got 4,759,591 correct replies and peaked at 79,168 KiB instead of 112,920. That is still over the limit of 67,284. About 44 MB of it is there at rest too, in blocks below 256 KiB that the 64 workers keep, near 0.7 MB each. The limit allows 0.5. [Cleaning up in idle workers](../idle_return/) reduces those and has costs of its own.

**What it costs.** Uploads sent back to back are the worst case. With 300 KB and 4 MiB from one client or eight, CPU per upload was 0.98 to 1.03 of the first version at the median of six pairs. Returning the memory after 100 ms instead of 500 cost 1.08 with eight clients at 4 MiB and lowered the mixed peak no further.
