[Performance experiments](../README.md) / [Architecture](../../docs/ARCHITECTURE.md)

# What happens with large replies and many connections?

[Five rounds with Hyper](hyper/) checked 1,791,000 responses across
710 trials. At 1,000 active clients Hyper spent the least CPU per GET.
At 10,000 quiet clients native Rattle held the least process memory.
[Replay those measurements](hyper/#where-should-we-spend-the-next-cpu-budget)
separately from the older series below.

**How many clients are asking for a reply?** The tables below keep
four GETs in flight. The [active-client comparison](active/) releases
100 or 1,000 clients together on warmed sockets. It checked 890,000
replies. Repeating the same nginx build reversed the throughput
comparison with C# and Rattle at 1,000 clients. The original runs
skipped Blood at that size. The [eight-worker repeat](workers/)
checked 1,000 active and 10,000 quiet connections. Blood used less
CPU per GET than four-worker nginx and served fewer GETs per second.

[What does an idle connection cost?](idle/) compares an empty
listener, a pause on up to 10,000 warmed sockets and the next
GET on each. After a separate 100-client burst we sampled memory
at 1, 10 and 60 seconds and checked a fresh GET.

[Can the next GET return a stale value?](requests/) checks every
byte after 4,050 fixed or chunked uploads. It also compares one
field with 50 and times a fresh connection through EOF.

[Does sendfile explain the 64 KiB CPU gap?](copy_path/) The gap
persisted in short trials after disabling it on pinned nginx. With
the C# reader at 51223297, nginx without sendfile used clearly less
CPU than both C# controls in three of five rounds. Keep these trials
separate from the long warmup and the active-client comparisons.

[Which CPU targets have evidence?](targets/) At 64 KiB all three
servers tied four-worker nginx in the longer warmup and cost more CPU
than single-process nginx. Replay the paired comparisons separately
from the live matrix with `python -m bench.scale.targets.report`.

## Replay the scale comparisons

From the repository root, `python -m bench.scale.matrix` checks the
original active, idle, recovery and request series. It reports all four
even if one fails. The historical four-sender results below use
different concurrency and clock boundaries and stay separate.

For fresh measurements, follow the [build steps](active/#reproduce)
through the native store build. Add the pinned [Hyper store](hyper/) and
use a new output directory. Capture runs each series in sequence for
five rounds, then replays the records. The multi-server series repeat
four-worker nginx as a control. Allow time for the quiet periods and
60-second recovery samples. Use `--legacy` to replay a directory
captured before Hyper joined the schedule.

```sh
cargo build --locked --release --manifest-path bench/scale/hyper/Cargo.toml --target-dir "$job/hyper"
python tools/netns.py python -m bench.scale.matrix --capture "$job/results" \
  --go-origin "$job/go-origin" --nginx "$job/nginx-build/objs/nginx" \
  --hyper "$job/hyper/release/hyper-store"
python -m bench.scale.matrix --replay "$job/results"
```

A successful replay validates the records. It leaves unsupported
workloads visible in the archives. Fresh captures attempt those Blood
rows. Replay the focused comparison with `python -m bench.scale.workers.report`.
See the [release criteria](../../docs/READINESS.md#production-exit-criteria)
for the additional deployment evidence.

## All servers

Medians of 10 rounds in random order, four requests in flight. [All 400 trials](watch.csv) passed. Blood and Rattle ran 8 workers in every case.

| Requests per second | 3 B | 64 KiB | 1 MiB | 100 open | 1,000 open |
|---|---:|---:|---:|---:|---:|
| nginx, 1 process | 135,658 | 50,968 | 3,476 | 99,204 | 89,731 |
| nginx, 4 workers | 93,852 | 56,668 | 5,685 | 63,538 | 62,810 |
| Rattle | 86,854 | 70,014 | 6,520 | 78,600 | 95,179 |
| Blood | 93,007 | 49,935 | 5,874 | 95,386 | 89,704 |
| Go | 53,565 | 28,726 | 6,703 | 51,902 | 50,226 |
| Node | 58,825 | 55,229 | 4,872 | 54,842 | 51,128 |
| C# | 52,956 | 34,360 | 5,784 | 57,766 | 56,820 |
| Kestrel | 35,308 | 15,600 | 2,295 | 34,137 | 32,654 |

| CPU µs per request | 3 B | 64 KiB | 1 MiB | 100 open | 1,000 open | Memory with 1,000 open |
|---|---:|---:|---:|---:|---:|---:|
| nginx, 1 process | 6.7 | 12.6 | 280 | 8.2 | 8.8 | 4 MB |
| nginx, 4 workers | 9.9 | 15.4 | 299 | 14.6 | 13.9 | 9 MB |
| Rattle | 11.7 | 16.5 | 246 | 9.6 | 8.5 | 2 MB |
| Blood | 7.6 | 14.4 | 279 | 7.3 | 7.7 | 2 MB |
| Go | 27.3 | 62.8 | 260 | 29.0 | 30.1 | 41 MB |
| Node | 16.2 | 16.5 | 220 | 17.6 | 19.5 | 82 MB |
| C# | 37.5 | 51.7 | 259 | 34.7 | 35.5 | 88 MB |
| Kestrel | 63.6 | 152 | 1,218 | 64.1 | 67.3 | 109 MB |

**What changed.** Blood and Rattle used a thread per connection until [#270](https://github.com/davidfowl/wirelab/issues/270). Medians of the last build before the change and the first one after it, from two separate runs:

| | Requests per second | CPU µs per request | Memory |
|---|---:|---:|---:|
| Rattle, 1,000 open | 54,039 → 75,494 | 23.0 → 10.1 | 56 → 1.6 MB |
| Blood, 1,000 open | cannot → 85,312 | cannot → 7.9 | cannot → 2.0 MB |
| Blood, 100 open | 69,047 → 100,558 | 16.9 → 7.2 | 16 → 1.9 MB |
| Blood, 3 B | 83,354 → 95,883 | 14.1 → 7.5 | |
| Blood, 1 MiB | 6,636 → 5,977 | 238 → 275 | |

Earlier runs are in [quiet.csv](quiet.csv) and [trials.csv](trials.csv).

### C# after its own socket watch

[How much of the Kestrel gap comes from the app?](kestrel/) The
archived Kestrel route computes an ETag over the full value for every
stored GET. C# returns the stored bytes without that work. The source
walkthrough and separate six-round comparison include a minimal
Kestrel delegate and WireLab's portable transport. Keep the original
numbers below as comparisons of the complete stores.

The tables above are from before [#295](https://github.com/davidfowl/wirelab/issues/295). The C# listener now [waits for its connections itself](../../spec/CONNECTIONS.md#who-waits-for-a-quiet-connection). We ran the build before and after in turn, with controls, for 7 warm rounds and 5 short ones. [All 540 trials](csharp-watch.csv) passed. C# and Kestrel both used server GC. Medians:

**After 200,000 warmup GETs** (20,000 at 1 MiB), when .NET has finished compiling:

| | 3 B | 64 KiB | 1 MiB | 100 open | 1,000 open |
|---|---:|---:|---:|---:|---:|
| C# before, CPU µs per request | 37.7 | 55.1 | 296 | 38.6 | 47.5 |
| **C# after** | **13.0** | **23.0** | **268** | **13.8** | **15.3** |
| nginx, 1 process | 12.7 | 19.0 | 305 | 14.2 | 16.1 |
| nginx, 4 workers | 17.0 | 23.6 | 344 | 21.4 | 23.1 |
| Go | 41.2 | 96.9 | 403 | 44.7 | 47.2 |
| Kestrel | 45.2 | 136.7 | 1266 | 50.4 | 58.5 |
| C# before, requests per second | 45,314 | 26,767 | 4,357 | 43,170 | 40,609 |
| **C# after** | **60,771** | **33,264** | **4,946** | **60,788** | **55,547** |
| nginx, 1 process | 64,582 | 35,353 | 3,163 | 57,994 | 50,384 |
| nginx, 4 workers | 58,043 | 39,783 | 4,348 | 47,108 | 44,194 |
| Go | 39,700 | 19,304 | 4,396 | 37,526 | 35,472 |
| Kestrel | 39,135 | 14,021 | 1,993 | 35,167 | 30,580 |

**With the short warmup** of the tables above, 20,000 GETs or fewer. About a second into its life a .NET process still runs unoptimized code and compiles the rest:

| | 3 B | 64 KiB | 1 MiB | 100 open | 1,000 open |
|---|---:|---:|---:|---:|---:|
| C# before, CPU µs per request | 54.7 | 74.0 | 371 | 57.5 | 53.2 |
| **C# after** | **55.5** | **63.8** | **355** | **57.2** | **58.4** |
| nginx, 1 process | 13.4 | 19.1 | 281 | 14.2 | 16.1 |
| nginx, 4 workers | 16.9 | 23.4 | 355 | 21.8 | 21.2 |
| Go | 41.3 | 98.9 | 397 | 45.9 | 47.1 |
| Kestrel | 95.0 | 247.8 | 1724 | 98.3 | 108.2 |
| C# before, requests per second | 34,462 | 22,750 | 4,038 | 32,401 | 34,420 |
| **C# after** | **32,482** | **25,718** | **4,340** | **31,462** | **32,285** |
| nginx, 1 process | 61,797 | 35,225 | 3,431 | 56,444 | 49,549 |
| nginx, 4 workers | 55,917 | 38,248 | 4,235 | 45,973 | 44,889 |
| Go | 39,172 | 18,852 | 4,286 | 36,821 | 35,488 |
| Kestrel | 22,690 | 9,545 | 1,592 | 21,600 | 20,586 |

In that first second small replies are up to 6% **slower** than before the change, and larger ones 7% to 13% faster. Memory did not improve. With 1,000 open after the long warmup C# held 130 MB, the old build 135, Kestrel 97 and one nginx process 4 ([#296](https://github.com/davidfowl/wirelab/issues/296)).

Every server was slower here than in the tables above, so compare within a table only.

### All three after the slow client and buffer changes

[4cb5e4b4](https://github.com/davidfowl/wirelab/commit/4cb5e4b4) has slow clients that hold no worker in Blood and Rattle, and C# connections that give their buffers back while quiet. We ran all eight servers again, with native Rattle, for 5 warm rounds and 3 short ones. [All 320 trials](main-4cb5e4b4.csv) passed. Medians after the long warmup, requests per second:

| Server | 3 B | 64 KiB | 1 MiB | 100 open | 1,000 open | MB held, 1,000 open |
|---|---:|---:|---:|---:|---:|---:|
| Rattle | 66,191 | 50,303 | 4,322 | 59,268 | 63,976 | 1.9 |
| Blood | 62,621 | 33,797 | 3,562 | 61,252 | 52,902 | 2.4 |
| C# | 63,728 | 33,863 | 4,730 | 59,767 | 53,465 | 85 |
| nginx | 60,133 | 36,576 | 2,929 | 56,983 | 46,297 | 3.5 |
| nginx, 4 workers | 56,789 | 40,635 | 4,169 | 48,296 | 42,860 | 9.3 |
| Go | 39,934 | 19,470 | 4,157 | 37,514 | 35,033 | 40 |
| Node | 38,423 | 33,313 | 4,021 | 35,550 | 32,956 | 82 |
| Kestrel | 41,287 | 15,083 | 1,865 | 36,239 | 30,792 | 96 |

In its first second C# still serves about half as many small replies as nginx: 29,346 against 57,431. Rattle and Blood start at full speed. Compare numbers only within one run. This one has no build from before the changes.

### C# compiled ahead of time

.NET normally compiles a server while it runs, which made C# slow in its first second. With [Native AOT](https://learn.microsoft.com/dotnet/core/deploying/native-aot/) it is compiled before. We ran both builds beside nginx, and Kestrel both ways too, for 7 short rounds and 5 with the long warmup. [All 360 trials](native-aot.csv) passed. Medians:

| First second | 3 B | 64 KiB | 1 MiB | 100 open | 1,000 open | MB held, 1,000 open |
|---|---:|---:|---:|---:|---:|---:|
| C#, requests per second | 29,230 | 21,339 | 3,770 | 28,643 | 28,126 | 55 |
| **C# with AOT** | **59,320** | **30,392** | **4,435** | **55,387** | **45,872** | **23** |
| nginx, 1 process | 59,746 | 32,812 | 3,115 | 50,356 | 43,762 | 3.6 |
| Kestrel | 20,931 | 8,206 | 1,411 | 19,328 | 18,260 | 116 |
| Kestrel with AOT | 34,538 | 12,404 | 1,766 | 29,772 | 27,871 | 81 |

| After the long warmup | 3 B | 64 KiB | 1 MiB | 100 open | 1,000 open | MB held, 1,000 open |
|---|---:|---:|---:|---:|---:|---:|
| C#, requests per second | 54,309 | 29,251 | 4,217 | 50,720 | 47,928 | 75 |
| **C# with AOT** | **51,193** | **29,975** | **4,024** | **50,201** | **48,397** | **43** |
| nginx, 1 process | 56,480 | 31,095 | 2,965 | 49,750 | 42,283 | 3.6 |

In the first second a small reply costs 14.6 µs of CPU with AOT, 64.4 without and 13.6 in nginx. With four connections AOT holds 12 MB instead of 45 to 59.

**What it costs.** After a long warmup small replies were 6% slower and their p99 rose from 256 to 301 µs. .NET can tune code while it runs, and AOT cannot. Other cases differed by 5% or less in either direction, about the noise here. Building takes longer and the result runs on one platform.

Compiling only the library and the store ahead (ReadyToRun) changed little in a short trial: 29,559 small replies in the first second against 30,792 without.

**Since then** the server keeps a 64 KiB reply on the thread that read the request, and no longer peeks at the socket before each request ([#295](https://github.com/davidfowl/wirelab/issues/295)). Medians of 9 rounds with the short warmup and AOT, both builds in turn:

| CPU µs per request | 3 B | 64 KiB | 1 MiB | 100 open | 1,000 open |
|---|---:|---:|---:|---:|---:|
| Before | 16.9 | 37.4 | 330 | 17.9 | 18.8 |
| **After** | **16.1** | **29.0** | **343** | **17.2** | **18.1** |

Requests per second stayed within 3%. This hour the machine was slower than in the tables above, so compare the two rows only. Handing a request to another thread costs about 30 µs, and the server now does it from 50 instead of 30. In a short trial a handler that computed for 20 µs served 15% fewer requests, for 31% less CPU. At 40 and 80 µs nothing changed.

### Blood after it stays with a client

A Blood worker now [stays with its client](../../spec/CONNECTIONS.md#who-waits-for-a-quiet-connection) for up to 5 ms after a large reply, and the store copies a value outside its lock ([#297](https://github.com/davidfowl/wirelab/issues/297)). Medians of 15 rounds in random order on a quiet machine:

| | 3 B | 64 KiB | 1 MiB | 100 open | 1,000 open |
|---|---:|---:|---:|---:|---:|
| Blood before, requests per second | 62,427 | 35,062 | 4,098 | 64,078 | 55,595 |
| **Blood after** | **64,140** | **47,341** | **5,147** | **63,357** | **55,075** |
| Rattle | 66,646 | 48,213 | 4,795 | 57,435 | 61,174 |
| Blood before, CPU µs per request | 12.2 | 22.8 | 403 | 11.8 | 13.0 |
| **Blood after** | **12.0** | **25.9** | **316** | **12.0** | **13.2** |
| Rattle | 16.6 | 24.7 | 326 | 14.9 | 13.7 |

In a shorter run on a busy machine the first change gave about half of the gain at 64 KiB and more than half at 1 MiB. The rest came from the store, so an application with its own lock around large values may not see it. Rattle was built with rustc here, and the other servers did not run beside this version.

### All servers at 6300dd02

One run of every server on 27 December 2026 with [`run.py --aot`](run.py), on a quiet machine: medians of 5 rounds warm and 3 in the first second ([trials](main-6300dd02.csv)). The Rattle program was built at b71e003c, and its source is the same. Compare numbers only within this run.

Requests per second:

| Warm | Rattle | Blood | C# | C# AOT | nginx | nginx x4 | Go | Kestrel | Kestrel AOT |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 3 B | 60,295 | 57,243 | 59,090 | 56,954 | 57,475 | 52,393 | 35,586 | 35,860 | 35,694 |
| 64 KiB | 44,557 | 38,454 | 27,899 | 28,679 | 31,459 | 35,068 | 15,951 | 12,687 | 12,489 |
| 1 MiB | 3,635 | 4,352 | 4,234 | 4,336 | 3,183 | 4,218 | 3,828 | 1,717 | 1,704 |
| 100 open | 51,687 | 57,936 | 55,829 | 54,217 | 53,992 | 40,452 | 32,645 | 29,813 | 30,377 |
| 1000 open | 56,346 | 50,429 | 49,422 | 52,948 | 44,575 | 38,385 | 30,640 | 27,410 | 25,749 |

| First second | Rattle | Blood | C# | C# AOT | nginx | nginx x4 | Go | Kestrel | Kestrel AOT |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 3 B | 60,447 | 57,585 | 27,009 | 58,618 | 61,687 | 52,560 | 36,360 | 20,767 | 35,858 |
| 64 KiB | 44,190 | 40,542 | 21,505 | 28,637 | 32,493 | 35,299 | 16,338 | 8,872 | 12,873 |
| 1 MiB | 3,650 | 4,567 | 3,814 | 4,389 | 3,413 | 3,951 | 3,697 | 1,369 | 1,720 |
| 100 open | 54,031 | 58,185 | 30,086 | 57,478 | 53,748 | 42,173 | 33,188 | 19,524 | 29,372 |
| 1000 open | 55,657 | 49,553 | 36,809 | 52,324 | 44,701 | 38,784 | 31,072 | 17,842 | 26,106 |

CPU µs per request:

| Warm | Rattle | Blood | C# | C# AOT | nginx | nginx x4 | Go | Kestrel | Kestrel AOT |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 3 B | 18.3 | 13.5 | 14.1 | 14.6 | 14.0 | 19.1 | 46.1 | 49.6 | 51.1 |
| 64 KiB | 27.1 | 31.8 | 29.4 | 28.0 | 21.6 | 26.6 | 118.0 | 155.0 | 157.8 |
| 1 MiB | 453.3 | 373.6 | 307.6 | 321.8 | 301.9 | 357.5 | 474.0 | 1,485.1 | 1,486.6 |
| 100 open | 16.2 | 13.4 | 15.4 | 16.0 | 15.1 | 25.3 | 51.3 | 60.1 | 58.3 |
| 1000 open | 15.4 | 14.8 | 18.1 | 16.2 | 18.5 | 26.7 | 55.2 | 65.3 | 70.2 |

- **64 KiB replies:** Rattle and Blood serve more than nginx. C# serves about 10% fewer than one nginx process. nginx uses the least CPU, 21.6 µs against 27 to 32 for ours.
- **1 MiB replies:** Rattle is behind Blood, C# and nginx with four workers here. In the run at 4cb5e4b4 it was level with C#.
- **Memory with 1,000 open:** C# holds 74 MiB, and 35 with AOT. Go holds 40, Kestrel 97 and one nginx process 3.6.

### Blood without a copy of stored content

A Blood handler can now [return stored content](../../src/blood/README.md#sending-stored-content) that the server sends without a copy ([#297](https://github.com/davidfowl/wirelab/issues/297)). Medians of 13 rounds in random order on a quiet machine:

| | 3 B | 64 KiB | 1 MiB | 100 open | 1,000 open |
|---|---:|---:|---:|---:|---:|
| Blood before, requests per second | 58,235 | 42,022 | 4,779 | 58,533 | 49,751 |
| **Blood after** | **59,151** | **44,869** | **6,164** | **57,828** | **49,512** |
| Rattle | 61,240 | 41,980 | 4,284 | 54,124 | 55,611 |
| Blood before, CPU µs per request | 13.2 | 28.8 | 353 | 13.1 | 14.5 |
| **Blood after** | **13.0** | **26.5** | **233** | **12.9** | **14.6** |
| Rattle | 18.2 | 28.3 | 367 | 16.0 | 14.8 |

Rattle was built with rustc here, and the other servers did not run beside this version. A handler that builds its reply for each request gains nothing from this.

### All servers at 1fa39ac0

The same run again, after Blood stopped copying stored content ([trials](main-1fa39ac0.csv), first second included). The Rattle program was built at b71e003c. Its source has changed since only around shutdown. Compare numbers only within this run.

Requests per second:

| Warm | Rattle | Blood | C# | C# AOT | nginx | nginx x4 | Go | Kestrel | Kestrel AOT |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 3 B | 65,584 | 60,840 | 61,166 | 61,939 | 61,755 | 55,490 | 37,272 | 38,134 | 36,493 |
| 64 KiB | 46,853 | 48,229 | 30,876 | 31,244 | 34,960 | 38,756 | 18,370 | 14,477 | 13,964 |
| 1 MiB | 4,570 | 6,264 | 4,851 | 4,977 | 3,475 | 4,305 | 4,375 | 1,940 | 1,970 |
| 100 open | 55,449 | 59,762 | 59,066 | 58,112 | 56,001 | 44,028 | 34,441 | 33,152 | 31,859 |
| 1000 open | 62,405 | 54,146 | 53,091 | 56,526 | 48,474 | 42,191 | 33,710 | 28,583 | 29,255 |

CPU µs per request:

| Warm | Rattle | Blood | C# | C# AOT | nginx | nginx x4 | Go | Kestrel | Kestrel AOT |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 3 B | 16.9 | 12.5 | 13.4 | 13.2 | 13.2 | 17.7 | 43.9 | 47.1 | 51.1 |
| 64 KiB | 25.3 | 24.2 | 25.1 | 24.2 | 19.4 | 23.9 | 103.3 | 136.8 | 141.4 |
| 1 MiB | 365.3 | 224.5 | 278.1 | 270.6 | 280.4 | 336.2 | 414.8 | 1,291.8 | 1,290.4 |
| 100 open | 15.2 | 12.7 | 14.5 | 14.6 | 14.7 | 23.4 | 49.4 | 53.9 | 56.2 |
| 1000 open | 13.9 | 13.6 | 15.5 | 14.9 | 16.7 | 24.5 | 49.5 | 61.2 | 62.2 |

- **1 MiB replies:** Blood serves the most of all, 26% more than the next one, and uses 20% less CPU than one nginx process.
- **64 KiB replies:** Blood and Rattle are level and ahead of nginx on throughput. C# is about 11% behind one nginx process. nginx uses the least CPU, 19.4 µs against 24 to 25 for ours.
- **1,000 open:** all three use less CPU than nginx and serve more.

### Rattle without a copy of stored content

A Rattle handler can now [return stored content](../../src/rattle/README.md#sending-stored-content) without a copy too ([#297](https://github.com/davidfowl/wirelab/issues/297)). The server also stops setting a socket timeout that the socket already has. For 90 small requests on one connection that is 6 calls, not 185. Medians of 13 rounds in random order on a quiet machine:

| | 3 B | 64 KiB | 1 MiB | 100 open | 1,000 open |
|---|---:|---:|---:|---:|---:|
| Rattle before, requests per second | 65,527 | 49,444 | 4,807 | 57,387 | 61,302 |
| **Rattle after** | **67,107** | **55,952** | **7,120** | **58,262** | **60,234** |
| Blood | 62,896 | 51,214 | 7,019 | 62,765 | 53,109 |
| Rattle before, CPU µs per request | 16.9 | 24.8 | 326 | 15.1 | 13.6 |
| **Rattle after** | **16.4** | **21.0** | **205** | **14.8** | **13.8** |
| Blood | 12.1 | 23.5 | 212 | 12.1 | 13.4 |

Rattle was built with rustc here. The other servers did not run beside this version, so for that comparison use the [next section](#all-servers-at-bd5c8d55). The small and open cases moved by less than the runs differ. A handler that builds its reply for each request gains nothing from the shared content.

### All servers at bd5c8d55

The same run again, with native Rattle and its new way to send stored content ([trials](main-bd5c8d55.csv), first second included). Medians of 5 rounds. The machine was slower than in the run before: nginx served 13% fewer 1 MiB replies with the same program. Compare numbers only within this run.

Requests per second:

| Warm | Rattle | Blood | C# | C# AOT | nginx | nginx x4 | Go | Kestrel | Kestrel AOT |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 3 B | 64,091 | 60,761 | 60,903 | 60,096 | 60,752 | 53,883 | 37,199 | 37,449 | 35,408 |
| 64 KiB | 52,246 | 46,633 | 30,514 | 30,000 | 33,285 | 38,650 | 16,915 | 13,461 | 13,263 |
| 1 MiB | 5,938 | 5,748 | 4,534 | 4,572 | 3,012 | 4,126 | 3,875 | 1,804 | 1,793 |
| 100 open | 53,571 | 56,864 | 56,393 | 55,818 | 51,446 | 42,723 | 34,323 | 29,693 | 29,627 |
| 1000 open | 57,091 | 47,967 | 51,782 | 53,391 | 45,679 | 40,714 | 32,329 | 27,016 | 26,644 |

CPU µs per request:

| Warm | Rattle | Blood | C# | C# AOT | nginx | nginx x4 | Go | Kestrel | Kestrel AOT |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 3 B | 16.6 | 12.5 | 13.5 | 13.6 | 13.2 | 18.8 | 44.2 | 49.5 | 52.5 |
| 64 KiB | 22.4 | 25.9 | 26.0 | 26.4 | 20.2 | 24.5 | 112.9 | 145.1 | 147.8 |
| 1 MiB | 233.0 | 242.9 | 297.5 | 298.9 | 320.1 | 357.8 | 455.9 | 1,384.0 | 1,411.3 |
| 100 open | 15.7 | 13.1 | 15.5 | 15.4 | 15.7 | 24.1 | 49.7 | 59.9 | 59.6 |
| 1000 open | 15.0 | 15.0 | 16.9 | 15.7 | 17.5 | 25.4 | 51.7 | 67.2 | 67.4 |

- **1 MiB replies:** Rattle and Blood are level, 26% to 30% ahead of the next one. They use 24% to 27% less CPU than one nginx process.
- **64 KiB replies:** Rattle serves the most, 57% more than one nginx process and 35% more than four. It uses 11% more CPU than one process and 9% less than four. Blood and C# use 28% to 31% more than one process. C# is 8% to 10% behind it on throughput.
- **3 B replies:** Rattle serves the most but uses 26% more CPU than nginx. Blood uses the least.
- **1,000 open:** all three use less CPU than nginx and serve more.

### Why Blood spends more on 64 KiB than Rattle

After a large reply a worker of either server first waits for that client's next request itself. In Blood that lasts [up to 5 ms](../../spec/CONNECTIONS.md#who-waits-for-a-quiet-connection). System calls for each 64 KiB reply on four connections:

| | Send | Wait | Read |
|---|---|---|---|
| Rattle | `writev` | none | `recvfrom`, which waits up to the time limit on the socket |
| Blood | `sendmsg` | `epoll_pwait2` | `recvfrom` |

To see what the extra call costs, we built a Rattle that waits the same way before each read. Medians of 13 rounds in random order on a quiet machine, rustc builds of Rattle:

| | 64 KiB, requests per second | 64 KiB, CPU µs | 3 B, CPU µs |
|---|---:|---:|---:|
| Rattle | 51,251 | 22.9 | 17.2 |
| Rattle with Blood's wait | 48,225 | 24.5 | 18.2 |
| Blood | 47,562 | 25.4 | 12.6 |

The wait accounts for about 1.6 of the 2.5 µs between them, and most of the difference in speed. Without it Blood would use less than nginx with four workers in the run above, by this estimate.

**What is missing:** in Blood 0.0.19 `std.sys.Net` has no read that waits with a time limit. Its raw `setsockopt` takes only a four-byte value, too small for `SO_RCVTIMEO`. A blocking read without a limit would let a quiet client hold a worker. So Blood keeps the extra call until its library has such a read. On small replies its workers hand connections over instead, and there it uses less CPU than Rattle. Its runtime [spins for about a microsecond](https://github.com/davidfowl/wirelab/issues/297#issuecomment-8122515251) before a thread sleeps.

## Where are we behind?

- **Slow clients.** These connections rest for some milliseconds and then send whole requests. This benchmark does not show slow ones. They need no worker in Blood and Rattle, unless a handler streams ([#291](https://github.com/davidfowl/wirelab/issues/291)). nginx has no such limit.
- **Small replies in Blood.** Since slow requests and slow readers stopped holding a worker, a reply up to 64 KiB costs 4% to 8% more CPU, about half a microsecond on a small one. Throughput fell by 4% or less, and 1 MiB replies did not change. Rattle did not change beyond the noise. [Ten rounds](slow-clients.csv) beside the build before, which ran twice in each round (`again`). Those two copies differed by up to 3%. The tables above are older than that change.
- **CPU for 64 KiB replies in Blood.** Several workers now send at once. That serves 35% more requests and costs 14% more CPU for each.
- **C# in its first second, without AOT.** Small replies cost over four times nginx's CPU until .NET has compiled the server. [With AOT](#c-compiled-ahead-of-time) they start level with nginx.
- **C# memory.** With 1,000 open it held 85 MB in the run of all servers, less than Kestrel and more than twice Go. With AOT it holds 23 to 43, still far more than nginx ([#296](https://github.com/davidfowl/wirelab/issues/296)).

## What this does not show

- One machine with four CPUs, on loopback, with the client on the same CPUs. Ranges of the closest servers overlap, so treat differences under about 10% as ties.
- nginx sends a file with `sendfile`. The others send bytes they hold in memory. One nginx process filled its one CPU at 1 MiB, which is why four workers are here too.
- Open connections took turns and each rested for some milliseconds. None was slow, and none stayed silent for long.
- Our servers close a connection after 100 requests and nginx after 1,000. The client opens a new one and the cost is included. With 1,000 open none reached the limit.
- C# got as many slots as connections, plus 24. Its default is 128. Blood and Rattle allow 512 connections on 8 workers by default, and 1,024 here with 1,000 open.
- Kestrel runs the store's `Results.Bytes` handler. Another way of writing may cost less.
- Each trial lasts about a second. [Sustained load](../soak) is measured separately.

Memory is what the process holds after the last request, with shared pages counted once. 1 MB is 1,024 KiB.

[Run it](run.py): `python -m bench.scale.run --go-origin PATH --nginx PATH`. Add `--warmup 200000` for a server that has run for a while, or `--server Rattle` to measure only some, or `--aot` to add the .NET servers with Native AOT
