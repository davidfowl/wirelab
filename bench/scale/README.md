[Performance experiments](../README.md) / [Architecture](../../docs/ARCHITECTURE.md)

# What happens with large replies and many connections?

[C17 and nginx](#how-many-workers-help-with-four-senders) compares one,
four and eight C workers with nginx. See the [C#, Blood and C17 trials](#compare-the-redesigned-c-listener)
for the same store workload without native Rattle. Those trials used
four senders even at 1,000 open connections.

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

**Most cases send only `Host`.** They say little about the cost of
reading a request. The case `browser` sends the 12 more header lines of
a page load and asks for the same 3 bytes. CI runs it for every server.

**What does a run keep?** Enough to explain itself, so that nobody has to
measure again on another machine. See [what each run records](#what-does-each-run-record).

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

**After 200,000 warmup GETs** (20,000 at 1 MiB), when .NET has [usually](#when-has-net-finished-compiling) finished compiling:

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

### What does each run record?

Until January 2027 a run kept speed, CPU per request, two latencies and two memory readings. To explain a difference we had to run the servers again, on a machine that was not the one in the table. Now there are two kinds of run:

| | `bench.scale.run --details FILE` | `bench.scale.collect --out DIRECTORY` |
|---|---|---|
| Use its speeds? | Yes | **No.** perf slows the servers down |
| For each trial | User and kernel CPU, times a thread slept or was interrupted, page faults, TCP segments, threads, open files, peak and resident memory, CPU of the load client, and every latency in a histogram | The same, and the count of each system call, memory by mapping, processor events if the machine shows them, and a second run with a profile by library and by function |
| Once | Processor, caches, kernel, mitigations, network settings, versions, commit and the digest of every program | The same |
| In CI | Every `compare` and `sendfile` run | The `collect` workload: three short measured rounds, then the collection |

`bench.scale.summary` then does what we used to do by hand. It writes the medians, the ratios to nginx, what one request costs, and with `--earlier` each figure beside the range of archived runs on the same processor. `--json` keeps all of it for a chart.

- **The details are read outside the clock,** just before the first measured request and just after the last.
- **User and kernel time come in steps of 10 ms,** about 4% of a small case. They only split the exact total.
- **Segments count both directions,** because both ends share the machine.
- **A virtual machine often hides cycles and cache misses.** Then they are `null`.

### Where does each server spend a request?

**Mostly in the kernel, and how much depends on how often a thread goes to sleep.** At f441af65 we [recorded what each request costs](#what-does-each-run-record) ([data](costs-f441af65/)): five rounds for the speeds, then one counted run for the system calls. A 4-core Intel Xeon at 2.3 GHz, with the clients on the same machine. At 3 bytes nginx answered more requests here than ours, in most rounds. On every CI machine it was the other way round, so take the speeds from [the CI run](#all-servers-at-c4aa66c7-with-c17s-new-reply-ending).

Replies of 3 bytes, four connections, per request:

| | Rattle | Blood | C# AOT | C17 | nginx |
|---|---:|---:|---:|---:|---:|
| User CPU, µs | 3.2 | 3.5 | 3.3 | 2.7 | 1.8 |
| Kernel CPU, µs | 7.3 | 5.7 | 4.0 | 20.0 | 6.4 |
| Times a server thread slept | 0.96 | 0.12 | 0.11 | 1.52 | 0.04 |
| System calls | 2.0 | 4.3 | 2.6 | 6.5 | 5.4 |

- **The language hardly shows in our own code.** User time is within 0.8 µs for all four. With a browser's 12 more lines it grows by 2.0 µs in Rattle, 2.5 in Blood, 2.7 in C# AOT and 2.8 in C17, and by 4.1 in nginx.
- **Fewer calls do not mean less kernel time.** Rattle makes two, the fewest, but each worker waits in its read. With 100 connections it sleeps 0.24 times per request and its kernel time falls to 5.8 µs, although it makes two more calls.
- **C17 sleeps three times for every two requests, and that is not all.** Its workers wait on one set that hands out one event at a time. Each takes a common lock before and after a request and [arms the connection again](../../src/c/core/listener.c) inside it. A thread changed processor on 37% of requests, against 9% in Rattle and 1% in Blood, and about half the requests made a `futex` call. It also reads twice, sends head and body apart and closes a connection after 100 requests instead of 1,000. We have not measured how much each of these costs. [One send alone](#can-one-send-replace-two-for-fixed-c-replies) did not help.
- **Blood looks for the next request before it waits.** That costs a second `recvfrom` and an `fcntl` on nearly every small request, and the read almost always finds nothing. We have not measured what leaving them out would save.
- **nginx opens, sends and closes a file each time,** in the configuration we compare with, so it uses twice as many packets.

Replies of 1 MiB:

| | Rattle | Blood | C# AOT | C17 | nginx |
|---|---:|---:|---:|---:|---:|
| User CPU, µs | 9.9 | 15.1 | 39.5 | 5.0 | 9.9 |
| Kernel CPU, µs | 164 | 156 | 172 | 135 | 296 |
| `futex` calls | 0.00 | 0.04 | 1.36 | 0.07 | 0.00 |
| `sched_yield` calls | 0.00 | 0.00 | 0.71 | 0.00 | 0.00 |

- **C# hands these to its thread pool.** A reply that costs more than 50 µs [does not stay on the watching thread](../../spec/CONNECTIONS.md#who-waits-for-a-quiet-connection). Each one wakes a worker of the pool, and a worker that runs out of work spins before it sleeps. Spinning alone is 6% of the profile, the largest part outside the kernel.
- **Copying the content is most of the rest,** and no language changes that.

**What this cannot show.** The machine hides cycles and cache misses. Samples of the kernel gather where it allows interrupts again, so trust its total more than its functions. We warmed the JIT build of C# up with 300,000 requests, and 100,000 before the counts, where it needs [500,000](#when-has-net-finished-compiling): at 1,000 connections it was still compiling, 13.1 µs of user time against 4.2 for AOT, and the compiler fills most of its profiles.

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
- Our servers closed a connection after 100 requests in these runs and nginx after 1,000. They now [allow 1,000 too](../../spec/CONNECTIONS.md#how-many-requests-may-a-connection-carry). The client opens a new one and the cost is included. With 1,000 open none reached the limit.
- C# got as many slots as connections, plus 24. Its default is 128. Blood and Rattle allow 512 connections on 8 workers by default, and 1,024 here with 1,000 open.
- Kestrel runs the store's `Results.Bytes` handler. Another way of writing may cost less.
- Each trial lasts about a second. [Sustained load](../soak) is measured separately.

Memory is what the process holds after the last request, with shared pages counted once. 1 MB is 1,024 KiB.

[Run it in CI](../../docs/guide.md#benchmarks-in-ci), on three machines at once.

[Run it](run.py): `python -m bench.scale.run --go-origin PATH --nginx PATH`. Add `--warmup 500000` for a server that has run for a while, or `--server Rattle` to measure only some, or `--aot` to add the .NET servers with Native AOT

### All servers at 63c49838, with C17

The same run again, with the C17 listener beside the others for the first time ([trials](main-63c49838.csv), first second included). Medians of 5 rounds. The machine was faster than in the run before. Compare numbers only within this run.

**We ran the warm rounds twice.** During the first set the whole machine slowed: nginx went from 43,248 to 58,780 small replies per second between rounds. We repeated all of that set and report the repeat. The first set stays in the file as `warm, slow machine`. The 1 MiB and first second rounds are from the first pass.

Requests per second:

| Warm | Rattle | Blood | C# | C# AOT | C17 | nginx | nginx x4 | Go | Node | Kestrel | Kestrel AOT |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 3 B | 75,767 | 69,587 | 68,906 | 70,600 | 62,025 | 67,411 | 62,489 | 43,676 | 44,047 | 43,979 | 44,915 |
| 64 KiB | 60,546 | 54,325 | 35,984 | 35,529 | 45,748 | 39,043 | 45,061 | 20,928 | 36,045 | 16,051 | 16,220 |
| 1 MiB | 7,373 | 7,070 | 5,115 | 5,027 | 7,283 | 3,288 | 4,404 | 4,660 | 4,267 | 2,098 | 2,062 |
| 100 open | 60,400 | 65,984 | 63,786 | 65,048 | 61,650 | 62,322 | 50,195 | 40,689 | 38,813 | 41,064 | 38,070 |
| 1000 open | 65,809 | 61,475 | 60,106 | 62,705 | 58,977 | 51,269 | 48,319 | 38,547 | 35,389 | 34,756 | 34,745 |

CPU µs per request:

| Warm | Rattle | Blood | C# | C# AOT | C17 | nginx | nginx x4 | Go | Node | Kestrel | Kestrel AOT |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 3 B | 13.8 | 11.2 | 11.8 | 11.6 | 26.9 | 12.2 | 15.1 | 36.6 | 21.8 | 41.4 | 40.4 |
| 64 KiB | 18.9 | 21.5 | 21.3 | 21.4 | 31.5 | 17.5 | 21.1 | 88.2 | 26.0 | 127.0 | 123.8 |
| 1 MiB | 191.7 | 208.7 | 264.0 | 262.1 | 182.7 | 299.2 | 338.1 | 374.4 | 233.0 | 1,218.0 | 1,225.3 |
| 100 open | 13.4 | 11.4 | 12.8 | 12.8 | 28.2 | 13.1 | 19.6 | 40.1 | 25.3 | 42.8 | 47.1 |
| 1000 open | 13.2 | 12.5 | 14.0 | 13.5 | 28.9 | 16.3 | 20.7 | 43.1 | 28.1 | 51.2 | 50.5 |

- **1 MiB replies:** Rattle, C17 and Blood are level, 52% to 58% ahead of Go. They use 30% to 39% less CPU than one nginx process.
- **64 KiB replies:** Rattle leads, then Blood. C17 is level with four nginx workers. C# is 8% to 9% behind one nginx process, and uses 22% more CPU. C17 uses 80% more.
- **1,000 connections open:** all four are at least 15% ahead of nginx, with one process or four. Rattle, Blood and C# use less CPU than nginx. C17 uses 77% more.
- **3 byte replies:** Rattle is 12% ahead of one nginx process and the others are within 10%. C17 needs 2.2 times nginx's CPU.
- **C# rounds that cost twice as much:** in three rounds of the slow set, C# used 37 to 47 µs per request with 1,000 connections open, against 16 to 17 in the other two. The repeat stayed between 13 and 17. The run at bd5c8d55 had two such rounds, at 26 and 30. The likely cause is [.NET compiling during the measurement](#when-has-net-finished-compiling).

#### When has .NET finished compiling?

Not always after 200,000 GETs. We put counters in a copy of the C# server and varied the warmup in four rounds, with 1,000 connections open and 40,000 measured GETs ([28 trials](csharp-warmup.csv)).

| Trials | CPU µs per request | Compile time reported while measuring |
|---|---:|---:|
| 4 | 21.8 to 23.5 | 335 to 617 ms |
| 23 | 12.2 to 17.2 | 1 to 103 ms |
| 1 | 14.5 | 305 ms |

- **What happens:** one large burst of compilation runs on its own thread, a few seconds after the start. When it falls inside the measurement, which lasts about 0.6 s, its CPU counts as request CPU. .NET may add a method's time only when it finishes, which would explain the last row.
- **When:** the burst hit three of four trials after 100,000 GETs and one of four after 230,000. After 300,000 and 500,000 GETs it hit none.
- **Not the cause:** the thread that waits for sockets gave 1.5% to 3.4% of the work to the thread pool in every trial, cheap or expensive. Competing processes did not raise the cost either.
- **Not shown:** we did not reproduce 37 to 47 µs. A slower machine makes both the burst and the warmup longer, but we did not count compilation in that run.

Use `--warmup 500000` from now on. The builds with Native AOT have nothing to compile and never showed this.

### All servers at e5ca4181, with 1,000 requests per connection

C#, Blood and Rattle now close a connection after [1,000 requests](../../spec/CONNECTIONS.md#how-many-requests-may-a-connection-carry) instead of 100. C17 still closes after 100. Each server got 500,000 warmup GETs instead of 200,000. Medians of 5 rounds ([trials](main-e5ca4181.csv), first second included).

**The machine slowed again.** On small replies nginx served about 74,000 per second in the first two rounds and 55,000 in the last two. We did not repeat the set. Trust a difference from nginx only where the range over the rounds, below, stays on one side of 1.

Requests per second:

| Warm | Rattle | Blood | C# | C# AOT | C17 | nginx | nginx x4 | Go | Node | Kestrel | Kestrel AOT |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 3 B | 77,464 | 75,640 | 77,289 | 73,097 | 60,375 | 68,900 | 60,698 | 42,805 | 43,605 | 42,129 | 39,523 |
| 64 KiB | 69,895 | 60,449 | 36,249 | 36,260 | 43,233 | 37,018 | 43,043 | 20,327 | 37,378 | 15,916 | 15,437 |
| 1 MiB | 5,664 | 6,229 | 4,471 | 4,613 | 6,547 | 2,968 | 4,090 | 3,985 | 3,885 | 1,946 | 1,860 |
| 100 open | 60,456 | 65,553 | 65,411 | 66,104 | 57,718 | 59,255 | 49,089 | 39,363 | 39,734 | 38,537 | 36,496 |
| 1000 open | 61,777 | 59,608 | 56,060 | 58,960 | 58,966 | 53,825 | 44,177 | 36,844 | 35,161 | 33,666 | 29,848 |

CPU µs per request:

| Warm | Rattle | Blood | C# | C# AOT | C17 | nginx | nginx x4 | Go | Node | Kestrel | Kestrel AOT |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 3 B | 14.0 | 10.8 | 9.8 | 10.3 | 27.0 | 11.7 | 15.9 | 37.2 | 22.1 | 41.7 | 45.9 |
| 64 KiB | 16.7 | 19.2 | 19.3 | 19.3 | 31.7 | 18.5 | 22.1 | 92.3 | 24.8 | 126.7 | 130.4 |
| 1 MiB | 242.3 | 236.1 | 303.6 | 285.3 | 194.2 | 328.0 | 376.9 | 421.9 | 255.1 | 1,289.1 | 1,362.2 |
| 100 open | 13.8 | 11.9 | 12.1 | 11.8 | 29.5 | 13.8 | 20.2 | 41.2 | 24.7 | 46.0 | 48.7 |
| 1000 open | 13.3 | 12.8 | 15.5 | 13.6 | 29.3 | 15.3 | 22.5 | 44.5 | 28.4 | 52.9 | 58.0 |

Lowest and highest ratio to one nginx process in the same round:

| | Rattle | Blood | C# | C# AOT | C17 |
|---|---:|---:|---:|---:|---:|
| 3 B, requests/s | 1.01 to 1.40 | 1.03 to 1.13 | 1.03 to 1.16 | 1.01 to 1.23 | 0.82 to 0.98 |
| 64 KiB, requests/s | 1.76 to 2.18 | 1.54 to 1.85 | 0.90 to 1.00 | 0.95 to 1.11 | 1.08 to 1.30 |
| 1 MiB, requests/s | 1.70 to 2.79 | 1.97 to 2.89 | 1.35 to 2.20 | 1.42 to 2.36 | 2.02 to 3.22 |
| 100 open, requests/s | 1.00 to 1.11 | 1.03 to 1.30 | 0.96 to 1.31 | 0.93 to 1.28 | 0.90 to 1.07 |
| 1000 open, requests/s | 1.14 to 1.49 | 0.89 to 1.55 | 0.86 to 1.27 | 0.96 to 1.57 | 0.99 to 1.49 |
| 3 B, CPU | 0.97 to 1.25 | 0.86 to 0.96 | 0.82 to 0.93 | 0.78 to 0.92 | 2.05 to 2.40 |
| 64 KiB, CPU | 0.77 to 0.97 | 0.95 to 1.09 | 1.02 to 1.26 | 0.96 to 1.06 | 1.56 to 1.84 |
| 1 MiB, CPU | 0.51 to 0.81 | 0.51 to 0.77 | 0.64 to 1.03 | 0.58 to 0.95 | 0.41 to 0.66 |
| 100 open, CPU | 0.92 to 1.02 | 0.75 to 0.89 | 0.74 to 1.02 | 0.75 to 1.03 | 1.95 to 2.29 |
| 1000 open, CPU | 0.70 to 0.88 | 0.60 to 0.99 | 0.83 to 1.17 | 0.64 to 1.00 | 1.40 to 2.04 |

- **Small replies:** Rattle, Blood and C# served more than one nginx process in every round. Blood and C# also used less CPU in every round: 4% to 14% less for Blood, 7% to 18% for C#. Rattle used 20% more at the median.
- **64 KiB replies:** Rattle used less CPU than nginx in every round, for the first time. Blood is level. C# is level or up to 26% above. On throughput C# is level or up to 10% behind.
- **1 MiB replies:** all four served more than nginx in every round. The three without a runtime are at least 40% ahead of Go at the median.
- **1,000 connections open:** Rattle is ahead on both in every round. Blood is ahead on CPU in every round. C# is level with nginx.
- **C17** needs about twice nginx's CPU on small replies.

#### What did the higher limit change?

We built each server twice, with only the limit different, and ran the pairs in mixed order. Medians, CPU µs per request:

| | 100 | 1,000 | Change |
|---|---:|---:|---:|
| C#, 3 B | 11.5 | 9.9 | −14% |
| C#, 64 KiB | 20.1 | 18.1 | −10% |
| Blood, 3 B | 13.2 | 12.0 | −9% |
| Blood, 64 KiB | 23.2 | 19.5 | −16% |
| Rattle, 3 B | 15.9 | 15.3 | −4% |
| Rattle, 64 KiB | 21.7 | 19.0 | −13% |

C# had 5 rounds, in an [earlier session](https://github.com/davidfowl/wirelab/issues/350). Blood and Rattle had 6, with 50,000 warmup and 60,000 measured GETs on four connections ([trials](requests-per-connection.csv)). That Rattle pair was built with `rustc`, not the native compiler. On small replies the rounds of Blood's two builds overlap. Compare only within a pair.

### All servers at 33f09d0b, with replies in pieces

Since the last run Blood and Rattle can [make a reply in pieces](../../spec/CONNECTIONS.md#what-if-a-handler-makes-its-reply-as-it-goes). These GETs do not use that. The run checks that nothing got slower. Same method and machine type, medians of 5 rounds warm and 3 cold ([trials](main-33f09d0b.csv), first second included).

**The machine was not steady.** On small replies one nginx process served between 51,000 and 77,000 per second from round to round. So a median beside another median says little there. Trust a difference from nginx only where the range over the rounds, below, stays on one side of 1. Apart from the small replies, most servers were faster than in the last run whether their code had changed or not, so do not compare the two.

Requests per second:

| Warm | Rattle | Blood | C# | C# AOT | C17 | nginx | nginx x4 | Go | Node | Kestrel | Kestrel AOT |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 3 B | 75,712 | 73,567 | 75,791 | 74,003 | 61,849 | 56,980 | 62,676 | 42,745 | 44,909 | 44,242 | 43,914 |
| 64 KiB | 71,457 | 65,106 | 37,988 | 37,699 | 44,859 | 39,797 | 43,788 | 20,856 | 37,070 | 15,918 | 16,061 |
| 1 MiB | 7,042 | 7,570 | 5,394 | 5,495 | 7,752 | 3,231 | 4,831 | 4,897 | 4,413 | 2,142 | 2,131 |
| 100 open | 65,232 | 74,560 | 71,442 | 70,459 | 61,173 | 65,071 | 51,868 | 41,865 | 39,869 | 41,866 | 40,408 |
| 1000 open | 67,747 | 67,414 | 60,755 | 64,772 | 60,841 | 59,322 | 48,710 | 39,723 | 36,427 | 36,291 | 34,738 |

CPU µs per request:

| Warm | Rattle | Blood | C# | C# AOT | C17 | nginx | nginx x4 | Go | Node | Kestrel | Kestrel AOT |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 3 B | 14.0 | 11.1 | 10.2 | 10.4 | 26.6 | 14.4 | 14.9 | 37.2 | 21.5 | 40.9 | 42.2 |
| 64 KiB | 16.3 | 18.2 | 18.2 | 18.9 | 31.7 | 17.2 | 20.5 | 88.6 | 25.1 | 123.2 | 124.9 |
| 1 MiB | 196.6 | 206.1 | 254.7 | 249.6 | 165.9 | 303.7 | 331.6 | 352.0 | 226.0 | 1,190.0 | 1,205.8 |
| 100 open | 12.8 | 10.7 | 11.4 | 11.2 | 28.2 | 12.6 | 19.0 | 38.9 | 24.8 | 43.0 | 44.0 |
| 1000 open | 12.7 | 11.6 | 14.2 | 12.6 | 28.2 | 14.2 | 20.5 | 41.1 | 27.5 | 49.9 | 52.6 |

Lowest and highest ratio to one nginx process in the same round:

| | Rattle | Blood | C# | C# AOT | C17 |
|---|---:|---:|---:|---:|---:|
| 3 B, requests/s | 1.05 to 1.49 | 0.96 to 1.49 | 1.05 to 1.49 | 1.08 to 1.46 | 0.81 to 1.20 |
| 64 KiB, requests/s | 1.65 to 2.19 | 1.40 to 1.89 | 0.95 to 1.04 | 0.87 to 1.01 | 1.10 to 1.21 |
| 1 MiB, requests/s | 1.95 to 2.47 | 1.85 to 2.63 | 1.47 to 1.79 | 1.52 to 1.81 | 2.12 to 2.58 |
| 100 open, requests/s | 0.82 to 1.10 | 1.08 to 1.35 | 1.01 to 1.24 | 1.06 to 1.24 | 0.89 to 1.05 |
| 1000 open, requests/s | 1.12 to 1.36 | 1.10 to 1.33 | 0.94 to 1.25 | 1.07 to 1.25 | 1.00 to 1.24 |
| 3 B, CPU | 0.83 to 1.21 | 0.64 to 1.00 | 0.60 to 0.87 | 0.62 to 0.89 | 1.61 to 2.40 |
| 64 KiB, CPU | 0.78 to 1.00 | 0.96 to 1.18 | 1.00 to 1.06 | 1.03 to 1.18 | 1.64 to 1.84 |
| 1 MiB, CPU | 0.57 to 0.78 | 0.59 to 0.78 | 0.79 to 0.95 | 0.77 to 0.92 | 0.50 to 0.63 |
| 100 open, CPU | 0.93 to 1.29 | 0.73 to 0.89 | 0.78 to 0.95 | 0.80 to 0.90 | 1.95 to 2.28 |
| 1000 open, CPU | 0.74 to 0.91 | 0.68 to 0.84 | 0.80 to 1.08 | 0.75 to 0.92 | 1.60 to 2.06 |

Just after launch, requests per second:

| Cold | Rattle | Blood | C# | C# AOT | C17 | nginx | nginx x4 | Go | Node | Kestrel | Kestrel AOT |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 3 B | 78,863 | 74,780 | 34,988 | 81,958 | 62,953 | 74,459 | 65,011 | 44,554 | 47,353 | 26,967 | 44,027 |
| 64 KiB | 75,820 | 61,823 | 28,245 | 38,520 | 47,232 | 41,256 | 42,637 | 21,683 | 38,544 | 10,900 | 16,868 |
| 1 MiB | 7,773 | 8,325 | 4,973 | 5,673 | 7,472 | 3,800 | 4,758 | 4,976 | 3,347 | 1,734 | 2,152 |
| 100 open | 66,687 | 72,890 | 35,627 | 73,424 | 66,077 | 66,279 | 52,610 | 42,257 | 41,740 | 25,720 | 41,324 |
| 1000 open | 69,617 | 69,031 | 38,725 | 69,033 | 63,676 | 60,856 | 53,358 | 41,243 | 37,478 | 24,714 | 36,465 |

- **Small replies:** C# used 13% to 40% less CPU than one nginx process, in every round, and served more. Rattle served more in every round, with about the same CPU. Blood never used more CPU.
- **64 KiB replies:** Rattle never used more CPU than nginx. Blood is level, and C# is level or up to 6% above, or 18% with AOT. On throughput Rattle and Blood are 40% or more ahead in every round, and C# is level, or up to 13% behind with AOT.
- **1 MiB replies:** all four beat one nginx process on throughput and CPU in every round.
- **1,000 connections open:** Rattle, Blood and C# with Native AOT are ahead on throughput and CPU in every round. C# without AOT is level.
- **100 connections open:** Blood is ahead on both in every round, and so is C# with or without AOT. Rattle is level.
- **Just after launch:** C# with Native AOT beat nginx in all three rounds on small replies and with connections open.
- **C17** still needs about twice nginx's CPU on small replies.

### All servers at c4b7d29c, with uploads in pieces

Since the last run a Blood or Rattle handler can [take an upload in pieces](../../spec/CONNECTIONS.md#what-if-a-handler-reads-its-upload-as-it-arrives). These GETs do not use that. The run looks for a slowdown and shows none. Same method and machine type, medians of 5 rounds warm and 3 cold ([trials](main-c4b7d29c.csv), first second included).

**It corrects the last run on small replies.** There one nginx process swung between 51,000 and 77,000 per second. Here it stayed between 68,000 and 78,000, and Rattle and C# are level with it on throughput.

Requests per second:

| Warm | Rattle | Blood | C# | C# AOT | C17 | nginx | nginx x4 | Go | Node | Kestrel | Kestrel AOT |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 3 B | 75,413 | 74,103 | 79,602 | 77,056 | 62,164 | 75,470 | 63,727 | 44,279 | 47,221 | 45,140 | 43,660 |
| 64 KiB | 77,857 | 64,305 | 38,564 | 38,375 | 45,382 | 40,720 | 47,409 | 21,578 | 39,203 | 16,776 | 16,414 |
| 1 MiB | 7,574 | 7,600 | 5,661 | 5,649 | 7,935 | 3,362 | 4,837 | 5,079 | 4,476 | 2,235 | 2,236 |
| 100 open | 65,884 | 71,401 | 72,641 | 71,758 | 61,918 | 64,452 | 52,206 | 42,129 | 42,499 | 42,174 | 42,087 |
| 1000 open | 68,796 | 69,123 | 64,710 | 67,675 | 61,781 | 62,198 | 51,187 | 40,975 | 39,105 | 36,908 | 36,707 |

CPU µs per request:

| Warm | Rattle | Blood | C# | C# AOT | C17 | nginx | nginx x4 | Go | Node | Kestrel | Kestrel AOT |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 3 B | 14.0 | 10.9 | 9.5 | 9.8 | 26.5 | 11.1 | 15.1 | 36.0 | 20.4 | 41.3 | 42.3 |
| 64 KiB | 15.0 | 18.5 | 17.9 | 18.1 | 30.7 | 16.9 | 20.2 | 86.0 | 23.4 | 120.5 | 124.1 |
| 1 MiB | 188.3 | 198.3 | 244.3 | 241.0 | 162.8 | 291.3 | 316.6 | 345.9 | 222.3 | 1,173.0 | 1,184.5 |
| 100 open | 12.6 | 10.9 | 10.9 | 10.8 | 27.7 | 12.5 | 18.9 | 38.1 | 23.2 | 41.9 | 43.8 |
| 1000 open | 12.2 | 11.4 | 13.1 | 11.7 | 27.9 | 13.2 | 19.4 | 39.9 | 25.6 | 49.5 | 49.7 |

Lowest and highest ratio to one nginx process in the same round:

| | Rattle | Blood | C# | C# AOT | C17 |
|---|---:|---:|---:|---:|---:|
| 3 B, requests/s | 1.00 to 1.08 | 0.96 to 1.08 | 0.97 to 1.18 | 0.97 to 1.17 | 0.82 to 0.90 |
| 64 KiB, requests/s | 1.79 to 2.07 | 1.49 to 1.85 | 0.92 to 1.01 | 0.91 to 0.99 | 1.03 to 1.25 |
| 1 MiB, requests/s | 2.00 to 2.66 | 2.05 to 2.50 | 1.51 to 1.83 | 1.53 to 1.75 | 2.15 to 2.61 |
| 100 open, requests/s | 0.95 to 1.03 | 1.02 to 1.14 | 1.08 to 1.16 | 1.04 to 1.15 | 0.85 to 1.00 |
| 1000 open, requests/s | 1.05 to 1.23 | 1.08 to 1.20 | 0.98 to 1.11 | 1.03 to 1.15 | 0.96 to 1.06 |
| 3 B, CPU | 1.18 to 1.26 | 0.94 to 1.01 | 0.78 to 0.92 | 0.81 to 0.96 | 2.28 to 2.44 |
| 64 KiB, CPU | 0.86 to 0.97 | 0.97 to 1.13 | 1.00 to 1.10 | 1.03 to 1.11 | 1.69 to 1.88 |
| 1 MiB, CPU | 0.55 to 0.75 | 0.62 to 0.78 | 0.78 to 0.94 | 0.77 to 0.93 | 0.52 to 0.63 |
| 100 open, CPU | 0.99 to 1.03 | 0.85 to 0.95 | 0.84 to 0.91 | 0.83 to 0.91 | 2.14 to 2.42 |
| 1000 open, CPU | 0.83 to 0.95 | 0.80 to 0.87 | 0.91 to 1.02 | 0.84 to 0.92 | 2.00 to 2.14 |

Just after launch, requests per second:

| Cold | Rattle | Blood | C# | C# AOT | C17 | nginx | nginx x4 | Go | Node | Kestrel | Kestrel AOT |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 3 B | 78,323 | 76,209 | 35,172 | 81,519 | 62,450 | 76,105 | 64,879 | 43,606 | 47,733 | 26,941 | 44,736 |
| 64 KiB | 76,562 | 67,330 | 26,851 | 37,517 | 47,708 | 40,315 | 43,890 | 21,059 | 39,070 | 11,148 | 16,515 |
| 1 MiB | 7,723 | 7,460 | 4,817 | 5,586 | 7,499 | 3,304 | 4,923 | 4,781 | 3,388 | 1,741 | 2,096 |
| 100 open | 68,034 | 75,376 | 33,897 | 72,966 | 63,864 | 68,660 | 53,282 | 42,134 | 40,729 | 25,030 | 42,625 |
| 1000 open | 72,002 | 69,591 | 38,628 | 70,639 | 61,012 | 59,603 | 50,011 | 39,787 | 37,276 | 24,476 | 36,227 |

- **Small replies:** Rattle, Blood and C# are level with one nginx process on throughput. C# used 4% to 22% less CPU, in every round. Blood is level, Rattle used 18% to 26% more, and C17 more than twice as much, while it served 10% to 18% less.
- **64 KiB replies:** Rattle served 79% or more above nginx in every round and Blood 49% or more. Rattle used less CPU in every round, Blood and C# about the same.
- **1 MiB replies:** all four beat one nginx process on throughput and CPU in every round.
- **1,000 connections open:** Rattle, Blood and C# with Native AOT are ahead on throughput and CPU in every round. C# without AOT is level.
- **100 connections open:** Blood and C#, with or without AOT, are ahead on both in every round. Rattle is level.
- **Just after launch:** C# with Native AOT beat nginx in all three rounds on small replies and with connections open.

### Rattle keeps its socket timeouts

A Rattle worker sets a read and a write timeout on the socket and remembers them, so that it need not set the same ones again. It forgot them whenever it left a connection. With many open that was nearly every request, so 20,000 GETs with 100 open made about 38,000 `setsockopt` calls. Now they [go with the connection](../../spec/CONNECTIONS.md#who-waits-for-a-quiet-connection) ([#367](https://github.com/davidfowl/wirelab/issues/367)). Medians of ten rounds in random order beside the build before, `rustc` builds of Rattle ([trials](rattle-timeouts.csv)):

| | Before, requests/s | After | Before, CPU µs | After | CPU ratio in each round |
|---|---:|---:|---:|---:|---:|
| 3 B | 74,828 | 72,792 | 14.6 | 14.9 | 0.97 to 1.07 |
| 64 KiB | 65,594 | 64,630 | 17.8 | 18.1 | 0.87 to 1.14 |
| 1 MiB | 7,224 | 7,022 | 200.4 | 207.7 | 0.89 to 1.07 |
| 100 open | 58,134 | 62,248 | 15.2 | 13.6 | 0.84 to 0.95 |
| 1000 open | 60,476 | 64,350 | 14.2 | 12.9 | 0.82 to 1.01 |

With 100 open it used less CPU in all ten rounds. The first three cases stay with their worker, so nothing changes there, and what they show is noise.

**An idea that failed.** Blood uses less CPU than Rattle on small replies, and after one its worker leaves the client at once. A Rattle that does the same used twice the CPU per request in all seven rounds, with 4, 100 and 1,000 open. Its free workers all sleep on one epoll set, so nearly every request wakes one. In Blood and C# one thread serves what it finds and rarely sleeps.

### Should one Rattle worker serve everything it finds?

With four connections each Rattle worker waits for its own client, so it sleeps and wakes once per request. In Blood and C# one thread has the watch and serves what it finds. We [tried that in Rattle](rattle-one-watch.patch) ([#367](https://github.com/davidfowl/wirelab/issues/367)). A second worker takes the watch after 1 ms if a handler holds it up, the watch is shared once requests cost more than 50 µs, and a worker stays with its client after a reply of 32 KiB or more. Medians of five paired rounds against the server at `3c4a16e3`, `rustc` builds of Rattle ([trials](rattle-one-watch.csv), build `watch`). The brackets give the lowest and the highest round:

| | Rattle, CPU | Rattle, requests/s | Blood, CPU | Blood, requests/s |
|---|---:|---:|---:|---:|
| 3 B | 0.85 (0.82 to 0.93) | 0.89 (0.84 to 0.92) | 0.79 | 0.92 |
| 64 KiB | 1.05 (0.96 to 1.21) | 0.95 (0.81 to 1.05) | 1.04 | 0.96 |
| 1 MiB | 0.99 (0.95 to 1.03) | 0.99 (0.94 to 1.10) | 1.05 | 0.98 |
| 100 open | 0.95 (0.77 to 1.06) | 1.03 (0.93 to 1.29) | 0.88 | 1.08 |
| 1000 open | 1.05 (0.87 to 1.30) | 0.97 (0.79 to 1.20) | 0.95 | 1.02 |

**We leave Rattle as it is.** One thread for four clients saves 15% of the CPU and answers 11% fewer requests, in every round. The other cases show no clear change. Blood has had this design for longer and makes the same trade against Rattle. Rattle keeps the higher throughput, which is level with nginx, and stays behind nginx on CPU here. The change would also let a handler that blocks delay other clients by up to a millisecond. The patch is a trial. It has no model and did not run the tests.

### All servers at 3c4a16e3, with the timeouts kept in Rattle

The run after [the change above](#rattle-keeps-its-socket-timeouts). Same method and machine type, medians of 5 rounds warm and 3 cold ([trials](main-3c4a16e3.csv), first second included). One nginx process slowed down in one round of the 3 B, 100 open and 1,000 open cases, to about 17% below its median. So a wide range below says more about that round than about our servers.

Requests per second:

| Warm | Rattle | Blood | C# | C# AOT | C17 | nginx | nginx x4 | Go | Node | Kestrel | Kestrel AOT |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 3 B | 78,478 | 72,878 | 77,849 | 79,668 | 61,557 | 72,478 | 63,254 | 43,803 | 46,188 | 45,770 | 44,929 |
| 64 KiB | 75,262 | 64,001 | 37,642 | 38,238 | 43,388 | 38,858 | 43,860 | 21,139 | 38,446 | 16,566 | 16,389 |
| 1 MiB | 6,842 | 7,049 | 5,322 | 5,372 | 8,098 | 3,169 | 4,657 | 4,714 | 4,310 | 2,040 | 2,102 |
| 100 open | 67,579 | 71,210 | 71,953 | 70,800 | 60,635 | 66,188 | 51,212 | 40,892 | 41,019 | 42,266 | 40,777 |
| 1000 open | 71,032 | 69,969 | 61,669 | 64,039 | 60,232 | 59,675 | 48,961 | 39,450 | 37,883 | 33,525 | 34,744 |

CPU µs per request:

| Warm | Rattle | Blood | C# | C# AOT | C17 | nginx | nginx x4 | Go | Node | Kestrel | Kestrel AOT |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 3 B | 13.5 | 11.1 | 9.8 | 9.6 | 26.6 | 11.6 | 14.8 | 36.7 | 20.9 | 40.0 | 41.0 |
| 64 KiB | 15.4 | 18.5 | 18.4 | 18.3 | 31.7 | 17.5 | 21.7 | 87.7 | 23.7 | 120.1 | 123.9 |
| 1 MiB | 204.0 | 208.3 | 255.1 | 246.9 | 160.9 | 307.5 | 317.9 | 369.4 | 231.5 | 1,222.5 | 1,223.8 |
| 100 open | 12.0 | 11.0 | 10.9 | 11.2 | 28.1 | 12.5 | 19.2 | 39.8 | 24.0 | 42.4 | 44.0 |
| 1000 open | 11.8 | 11.3 | 14.1 | 12.7 | 28.1 | 14.0 | 20.6 | 41.6 | 26.5 | 52.6 | 52.1 |

Lowest and highest ratio to one nginx process in the same round:

| | Rattle | Blood | C# | C# AOT | C17 |
|---|---:|---:|---:|---:|---:|
| 3 B, requests/s | 1.01 to 1.32 | 0.94 to 1.22 | 1.00 to 1.36 | 1.07 to 1.34 | 0.82 to 1.03 |
| 64 KiB, requests/s | 1.85 to 2.04 | 1.61 to 1.69 | 0.95 to 1.03 | 0.94 to 1.00 | 1.07 to 1.18 |
| 1 MiB, requests/s | 1.85 to 2.67 | 2.06 to 2.46 | 1.68 to 1.78 | 1.66 to 1.77 | 2.48 to 2.74 |
| 100 open, requests/s | 0.97 to 1.07 | 1.06 to 1.17 | 0.82 to 1.13 | 1.06 to 1.11 | 0.89 to 1.10 |
| 1000 open, requests/s | 1.17 to 1.25 | 1.05 to 1.18 | 0.97 to 1.13 | 0.92 to 1.31 | 0.99 to 1.17 |
| 3 B, CPU | 0.97 to 1.24 | 0.79 to 1.04 | 0.68 to 0.91 | 0.69 to 0.86 | 1.91 to 2.39 |
| 64 KiB, CPU | 0.87 to 0.92 | 0.99 to 1.09 | 0.95 to 1.08 | 1.03 to 1.10 | 1.70 to 1.87 |
| 1 MiB, CPU | 0.58 to 0.77 | 0.62 to 0.73 | 0.80 to 0.86 | 0.79 to 0.82 | 0.49 to 0.56 |
| 100 open, CPU | 0.94 to 0.98 | 0.82 to 0.89 | 0.86 to 1.26 | 0.88 to 0.90 | 1.88 to 2.30 |
| 1000 open, CPU | 0.76 to 0.85 | 0.81 to 0.90 | 0.90 to 1.07 | 0.69 to 1.10 | 1.70 to 2.08 |

Just after launch, requests per second:

| Cold | Rattle | Blood | C# | C# AOT | C17 | nginx | nginx x4 | Go | Node | Kestrel | Kestrel AOT |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 3 B | 77,775 | 70,804 | 37,592 | 73,986 | 61,315 | 72,314 | 65,393 | 43,173 | 45,896 | 25,986 | 42,852 |
| 64 KiB | 70,353 | 62,091 | 24,886 | 36,823 | 47,618 | 39,647 | 41,549 | 20,646 | 32,845 | 10,415 | 15,203 |
| 1 MiB | 7,222 | 6,640 | 4,435 | 5,146 | 7,529 | 3,285 | 4,223 | 4,514 | 3,378 | 1,630 | 1,920 |
| 100 open | 65,839 | 70,243 | 33,400 | 69,466 | 63,138 | 62,300 | 51,734 | 40,615 | 39,822 | 24,978 | 40,203 |
| 1000 open | 69,304 | 68,823 | 40,387 | 58,716 | 59,860 | 53,460 | 48,595 | 39,035 | 34,740 | 22,890 | 33,513 |

- **Small replies:** Rattle, Blood and C# are level with one nginx process on throughput. C# used 9% to 32% less CPU, in every round. Blood is level. Rattle used 17% more at the median. C17 used more than twice as much, and served 15% less.
- **64 KiB replies:** Rattle served 85% or more above nginx in every round and Blood 61% or more. Rattle used less CPU in every round, Blood and C# about the same.
- **1 MiB replies:** all four beat one nginx process on throughput and CPU in every round.
- **100 connections open:** Rattle used 2% to 6% less CPU than one nginx process, in every round. In the run before it was level. Its throughput is still level. Blood and C# with Native AOT are ahead on both in every round. C# without AOT is ahead in four rounds of five.
- **1,000 connections open:** Rattle used 15% to 24% less CPU and served 17% to 25% more, in every round. Blood is ahead on both in every round too. C#, with or without AOT, is level.
- **Just after launch:** Rattle and C# with Native AOT beat nginx in all three rounds on small replies and with connections open.

### All servers at 5e515661, with large blocks given back in Rattle

The run after [the change to Rattle's memory](../soak/rattle/worker_recovery/ceiling). Same method and machine type, medians of 5 rounds warm and 3 cold ([trials](main-5e515661.csv), first second included). Most servers were a few percent slower than in the last run, nginx and the unchanged ones included, so compare the ratios within a round. The change shows no clear cost.

Requests per second:

| Warm | Rattle | Blood | C# | C# AOT | C17 | nginx | nginx x4 | Go | Node | Kestrel | Kestrel AOT |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 3 B | 77,644 | 69,996 | 75,778 | 75,318 | 61,730 | 68,526 | 58,113 | 43,040 | 43,673 | 44,865 | 41,848 |
| 64 KiB | 74,411 | 63,650 | 36,372 | 36,591 | 44,665 | 38,625 | 44,874 | 20,622 | 33,657 | 15,902 | 14,957 |
| 1 MiB | 6,503 | 6,914 | 4,972 | 4,701 | 7,275 | 3,354 | 4,483 | 4,326 | 4,378 | 1,896 | 1,918 |
| 100 open | 66,360 | 68,807 | 67,316 | 69,470 | 59,899 | 61,293 | 50,154 | 40,923 | 39,101 | 40,974 | 41,175 |
| 1000 open | 67,255 | 64,155 | 57,027 | 58,820 | 58,067 | 57,604 | 48,362 | 38,282 | 35,210 | 35,675 | 34,869 |

CPU µs per request:

| Warm | Rattle | Blood | C# | C# AOT | C17 | nginx | nginx x4 | Go | Node | Kestrel | Kestrel AOT |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 3 B | 13.6 | 11.6 | 10.1 | 10.3 | 26.9 | 12.0 | 16.6 | 37.2 | 22.2 | 41.1 | 43.3 |
| 64 KiB | 16.0 | 18.4 | 19.5 | 19.2 | 30.8 | 17.7 | 21.7 | 89.1 | 26.8 | 127.2 | 131.9 |
| 1 MiB | 216.4 | 222.2 | 271.9 | 275.7 | 178.9 | 284.7 | 344.3 | 392.7 | 227.4 | 1,270.0 | 1,254.9 |
| 100 open | 12.4 | 11.6 | 12.1 | 11.6 | 28.9 | 13.3 | 19.7 | 39.8 | 25.1 | 44.2 | 43.2 |
| 1000 open | 12.4 | 12.3 | 15.1 | 13.7 | 29.0 | 14.7 | 20.8 | 42.9 | 28.2 | 49.4 | 50.4 |

Lowest and highest ratio to one nginx process in the same round:

| | Rattle | Blood | C# | C# AOT | C17 |
|---|---:|---:|---:|---:|---:|
| 3 B, requests/s | 1.05 to 1.19 | 0.95 to 1.12 | 0.98 to 1.27 | 1.00 to 1.19 | 0.82 to 0.98 |
| 64 KiB, requests/s | 1.69 to 2.20 | 1.44 to 1.76 | 0.88 to 1.07 | 0.90 to 0.98 | 1.11 to 1.24 |
| 1 MiB, requests/s | 1.66 to 2.44 | 1.73 to 2.46 | 1.32 to 1.67 | 1.29 to 1.56 | 1.99 to 2.36 |
| 100 open, requests/s | 1.05 to 1.16 | 1.08 to 1.29 | 1.01 to 1.22 | 1.11 to 1.14 | 0.93 to 1.05 |
| 1000 open, requests/s | 1.14 to 1.40 | 1.05 to 1.29 | 0.97 to 1.12 | 0.95 to 1.30 | 1.00 to 1.17 |
| 3 B, CPU | 1.06 to 1.17 | 0.93 to 1.02 | 0.74 to 0.96 | 0.79 to 0.92 | 2.06 to 2.40 |
| 64 KiB, CPU | 0.79 to 1.02 | 0.96 to 1.17 | 0.95 to 1.19 | 1.05 to 1.15 | 1.60 to 1.84 |
| 1 MiB, CPU | 0.61 to 0.89 | 0.60 to 0.89 | 0.81 to 1.05 | 0.84 to 1.10 | 0.57 to 0.64 |
| 100 open, CPU | 0.85 to 0.95 | 0.78 to 0.90 | 0.80 to 0.97 | 0.85 to 0.88 | 1.98 to 2.23 |
| 1000 open, CPU | 0.70 to 0.87 | 0.70 to 0.88 | 0.89 to 1.07 | 0.72 to 1.04 | 1.66 to 2.03 |

Just after launch, requests per second:

| Cold | Rattle | Blood | C# | C# AOT | C17 | nginx | nginx x4 | Go | Node | Kestrel | Kestrel AOT |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 3 B | 75,214 | 64,415 | 35,669 | 72,023 | 60,043 | 65,535 | 62,829 | 43,253 | 40,613 | 23,448 | 42,037 |
| 64 KiB | 66,660 | 64,042 | 25,462 | 36,972 | 45,791 | 37,398 | 42,242 | 19,089 | 34,241 | 9,645 | 15,307 |
| 1 MiB | 7,316 | 6,951 | 4,354 | 4,856 | 6,927 | 3,005 | 4,602 | 4,555 | 3,047 | 1,667 | 1,960 |
| 100 open | 65,369 | 62,161 | 36,111 | 66,319 | 61,608 | 53,488 | 50,819 | 41,144 | 40,082 | 23,455 | 40,312 |
| 1000 open | 63,678 | 55,627 | 36,463 | 64,540 | 59,658 | 50,158 | 46,957 | 36,574 | 33,551 | 21,771 | 33,051 |

- **Small replies:** Rattle served 5% to 19% more than one nginx process, with 6% to 17% more CPU, in every round. Blood is level on both. C# used 4% to 26% less CPU in every round and is level on throughput. C17 used more than twice as much CPU and served 13% less at the median.
- **64 KiB replies:** Rattle served 69% or more above nginx in every round and Blood 44% or more. Rattle used 10% less CPU at the median, but not in every round. Blood is level. C# used 12% more at the median, 8% with Native AOT, and is level on throughput.
- **1 MiB replies:** all four beat one nginx process on throughput in every round. Rattle, Blood and C17 used less CPU in every round. C# is level there.
- **100 connections open:** Rattle, Blood and C#, with or without AOT, are ahead on throughput and CPU in every round.
- **1,000 connections open:** Rattle and Blood are ahead on both in every round. C#, with or without AOT, is level.
- **Just after launch:** Rattle and C# with Native AOT beat nginx in all three rounds on small replies and with connections open.

### All servers at ac763390, with large blocks given back during uploads

The run after [the second change to Rattle's memory](../soak/rattle/worker_recovery/ceiling#what-did-ten-minutes-of-mixed-traffic-show). Same method and machine type, medians of 5 rounds warm and 3 cold ([trials](main-ac763390.csv), first second included). Only Rattle changed since the last run. The machine varied more: nginx served 18% less on small replies and with 1,000 connections open, and the ratios spread more between rounds. Compare the ratios within a round, and trust a lead only where every round shows it.

Requests per second:

| Warm | Rattle | Blood | C# | C# AOT | C17 | nginx | nginx x4 | Go | Node | Kestrel | Kestrel AOT |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 3 B | 73,254 | 67,077 | 60,582 | 73,064 | 60,434 | 56,509 | 60,101 | 43,137 | 44,358 | 42,995 | 43,191 |
| 64 KiB | 69,220 | 55,358 | 36,066 | 36,239 | 42,220 | 37,631 | 43,493 | 20,028 | 30,534 | 14,747 | 14,217 |
| 1 MiB | 6,820 | 7,123 | 5,130 | 5,052 | 7,473 | 3,181 | 4,510 | 4,534 | 4,373 | 2,098 | 2,060 |
| 100 open | 59,041 | 59,389 | 59,607 | 64,231 | 60,367 | 54,530 | 49,276 | 39,561 | 35,289 | 39,547 | 38,806 |
| 1000 open | 60,499 | 54,952 | 55,623 | 57,518 | 58,397 | 47,439 | 45,074 | 38,066 | 34,400 | 33,736 | 31,568 |

CPU µs per request:

| Warm | Rattle | Blood | C# | C# AOT | C17 | nginx | nginx x4 | Go | Node | Kestrel | Kestrel AOT |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 3 B | 14.5 | 12.2 | 12.8 | 10.4 | 27.2 | 14.6 | 16.1 | 37.2 | 21.8 | 41.7 | 42.4 |
| 64 KiB | 17.0 | 20.6 | 20.0 | 20.0 | 32.1 | 18.2 | 22.7 | 92.4 | 29.8 | 130.6 | 136.3 |
| 1 MiB | 212.6 | 201.7 | 258.6 | 263.7 | 182.3 | 308.9 | 334.4 | 379.4 | 227.8 | 1,221.7 | 1,232.0 |
| 100 open | 13.9 | 13.5 | 13.6 | 12.6 | 28.6 | 15.2 | 19.9 | 41.8 | 27.7 | 44.5 | 45.8 |
| 1000 open | 13.4 | 14.6 | 15.6 | 13.9 | 29.1 | 18.0 | 22.1 | 43.0 | 28.8 | 51.7 | 56.2 |

Lowest and highest ratio to one nginx process in the same round:

| | Rattle | Blood | C# | C# AOT | C17 |
|---|---:|---:|---:|---:|---:|
| 3 B, requests/s | 1.22 to 1.51 | 1.04 to 1.42 | 1.07 to 1.31 | 1.14 to 1.47 | 0.99 to 1.20 |
| 64 KiB, requests/s | 1.62 to 1.92 | 1.35 to 1.65 | 0.93 to 1.01 | 0.84 to 1.06 | 1.07 to 1.19 |
| 1 MiB, requests/s | 1.78 to 2.56 | 2.17 to 2.63 | 1.36 to 1.87 | 1.48 to 1.82 | 1.93 to 2.80 |
| 100 open, requests/s | 1.00 to 1.15 | 1.01 to 1.19 | 1.01 to 1.18 | 0.97 to 1.30 | 0.96 to 1.14 |
| 1000 open, requests/s | 1.20 to 1.40 | 1.09 to 1.24 | 1.09 to 1.28 | 1.08 to 1.29 | 1.23 to 1.32 |
| 3 B, CPU | 0.84 to 1.07 | 0.69 to 0.95 | 0.71 to 0.88 | 0.64 to 0.83 | 1.67 to 2.04 |
| 64 KiB, CPU | 0.90 to 1.04 | 1.04 to 1.22 | 1.03 to 1.14 | 0.98 to 1.27 | 1.69 to 1.89 |
| 1 MiB, CPU | 0.59 to 0.83 | 0.63 to 0.69 | 0.71 to 1.01 | 0.75 to 0.91 | 0.49 to 0.67 |
| 100 open, CPU | 0.85 to 1.01 | 0.80 to 0.95 | 0.80 to 0.95 | 0.71 to 1.00 | 1.75 to 2.14 |
| 1000 open, CPU | 0.67 to 0.78 | 0.70 to 0.85 | 0.78 to 0.90 | 0.72 to 0.90 | 1.51 to 1.64 |

Just after launch, requests per second:

| Cold | Rattle | Blood | C# | C# AOT | C17 | nginx | nginx x4 | Go | Node | Kestrel | Kestrel AOT |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 3 B | 74,237 | 66,032 | 33,209 | 72,732 | 59,785 | 54,137 | 61,879 | 42,672 | 40,995 | 24,600 | 43,639 |
| 64 KiB | 75,625 | 65,146 | 26,212 | 36,314 | 45,213 | 39,580 | 43,421 | 20,477 | 29,914 | 8,767 | 15,329 |
| 1 MiB | 6,416 | 7,042 | 4,733 | 5,430 | 7,071 | 3,125 | 4,567 | 4,684 | 3,345 | 1,703 | 2,018 |
| 100 open | 62,034 | 60,898 | 36,691 | 62,259 | 60,625 | 62,735 | 50,118 | 41,870 | 41,201 | 23,876 | 39,420 |
| 1000 open | 70,216 | 67,222 | 35,377 | 58,538 | 62,296 | 57,135 | 50,765 | 40,660 | 35,523 | 22,778 | 34,475 |

- **Small replies:** Rattle, Blood and C# served more than one nginx process in every round. Blood and C# also used less CPU in every round. Rattle is level on CPU.
- **64 KiB replies:** Rattle served 62% or more above nginx in every round and Blood 35% or more. Rattle is level on CPU. Blood used 4% to 22% more, C# 3% to 14% more and level with Native AOT. C# is level on throughput. C17 served 7% or more above nginx on 1.7 to 1.9 times the CPU.
- **1 MiB replies:** all four beat one nginx process on throughput in every round. Rattle, Blood, C17 and C# with Native AOT used less CPU in every round.
- **100 connections open:** Blood and C# are ahead on throughput and CPU in every round. Rattle is level on both, where the last run had it ahead.
- **1,000 connections open:** Rattle, Blood and C#, with or without AOT, are ahead on both in every round.
- **C17** used 1.5 to 2.1 times the CPU of nginx on small replies and with connections open.
- **Just after launch:** C# with Native AOT beat nginx in all three rounds on small replies and with 1,000 open. Rattle and Blood did with 1,000 open.

### What is sendfile worth to nginx?

**At 1 MiB it halves nginx's CPU or better on most machines, and it explains why nginx leads there on Intel.** Six hosted machines each ran five rounds at d7332538 with nginx's `sendfile` on and off ([trials](sendfile-d7332538/)). Turning it off cost nginx more CPU in all 60 rounds. Medians, CPU µs per 1 MiB reply:

| Processor | nginx | nginx without sendfile | Rattle, rustc | Blood | C# AOT | C17 |
|---|---:|---:|---:|---:|---:|---:|
| AMD EPYC 9V45 | 190 | 366 | 152 | 156 | 180 | 145 |
| AMD EPYC 9V74 | 190 | 503 | 201 | 205 | 226 | 193 |
| AMD EPYC 9V74 | 181 | 496 | 197 | 204 | 219 | 191 |
| Intel Xeon 6975P-C | 105 | 254 | 171 | 178 | 194 | 166 |
| Intel Xeon 6975P-C | 107 | 258 | 179 | 182 | 201 | 173 |
| AMD EPYC 7763 | 288 | 608 | 259 | 265 | 289 | 249 |

- **Our servers use less CPU than an nginx that copies**, on every machine. The gap on Intel is the copy that `sendfile` avoids, not how we write.
- **Not a like-for-like copy.** Without `sendfile` nginx reads the file into its own small buffers and then sends them. Ours send bytes that are already in memory, once.
- **At 64 KiB** turning it off cost nginx 14% to 85% more CPU. Rattle and C# are about level with nginx there on Intel.
- **What follows:** a handler should be able to [reply with a file](https://github.com/davidfowl/wirelab/issues/417). nginx, Go and Kestrel can, and ours cannot. This test keeps bodies in memory, so its own numbers would not change.

One local round had pointed the other way, with nginx cheaper without `sendfile`. It did not repeat on any hosted machine.

### What does replying with a file save C#?

**At 1 MiB it closes most of nginx's lead in CPU on Intel. At 64 KiB it can cost more than it saves.** C# with Native AOT replied [from a file](../../spec/CONNECTIONS.md#can-a-handler-reply-with-a-file) and from memory in the same five rounds, at 0d4e5910 on six hosted machines ([trials](sendfile-0d4e5910/)). nginx also opens its file for each request. Medians, CPU µs per reply:

| 1 MiB | nginx | C# file | C# from memory | C# file against nginx, by round |
|---|---:|---:|---:|---|
| Intel Xeon 6973P-C | 121 | 138 | 192 | 1.02 to 1.24 |
| Intel Xeon 6975P-C | 106 | 117 | 199 | 1.06 to 1.24 |
| Intel Xeon 8370C | 195 | 192 | 275 | 0.94 to 1.17 |
| AMD EPYC 9V74 | 188 | 204 | 228 | 1.05 to 1.11 |
| AMD EPYC 7763 | 276 | 292 | 298 | 0.92 to 1.13 |
| AMD EPYC 7763 | 301 | 288 | 293 | 0.91 to 1.08 |

| 64 KiB | nginx | C# file | C# from memory | C# file against nginx, by round |
|---|---:|---:|---:|---|
| Intel Xeon 6973P-C | 15.7 | 16.2 | 16.1 | 0.88 to 1.15 |
| Intel Xeon 6975P-C | 14.2 | 15.0 | 14.3 | 1.02 to 1.06 |
| Intel Xeon 8370C | 21.9 | 33.7 | 21.9 | 1.46 to 1.57 |
| AMD EPYC 9V74 | 24.5 | 34.5 | 25.0 | 1.22 to 1.50 |
| AMD EPYC 7763 | 49.7 | 84.1 | 33.9 | 1.57 to 1.77 |
| AMD EPYC 7763 | 49.1 | 85.4 | 33.9 | 1.64 to 1.81 |

- **1 MiB:** C# from a file served more than nginx in every round on every machine. It also used less CPU than from memory in all 30 rounds, though by 4% at most on the EPYC 7763.
- **64 KiB:** a file costs up to 2.6 times what memory does, and up to 1.8 times nginx. We have not found out where that goes. Keep small content in memory.

**Native Rattle is slow on one processor** at 1 MiB, and [where the content lies in memory](#why-is-native-rattle-slow-on-one-processor) is why.

### What does replying with a file save in all three?

**At 1 MiB it takes up to 34% off the CPU of Blood and 28% off that of Rattle on Intel, and it avoids Rattle's slow copy on the EPYC 7763. At 64 KiB it costs those two 12% to 54% more than memory.** Blood and native Rattle at 7aa91aeb replied from a file and from memory in the same five rounds, with C# (Native AOT) and nginx, on six hosted machines ([trials](sendfile-7aa91aeb/)). Here the head still went out alone. Medians, CPU µs per reply, file / memory:

| 1 MiB | nginx | Blood | Rattle | C# |
|---|---:|---:|---:|---:|
| Intel Xeon 8573C | 158 | 150 / 218 | 156 / 213 | 172 / 245 |
| AMD EPYC 9V74 | 188 | 179 / 205 | 197 / 212 | 204 / 226 |
| AMD EPYC 9V74 | 188 | 174 / 204 | 194 / 210 | 207 / 225 |
| AMD EPYC 9V45 | 176 | 161 / 155 | 169 / 158 | 196 / 182 |
| AMD EPYC 7763 | 309 | 253 / 274 | 282 / 723 | 294 / 295 |
| AMD EPYC 7763 | 296 | 255 / 274 | 286 / 723 | 294 / 297 |

| 64 KiB | nginx | Blood | Rattle | C# |
|---|---:|---:|---:|---:|
| Intel Xeon 8573C | 20.1 | 26.3 / 22.7 | 25.4 / 21.6 | 22.1 / 20.5 |
| AMD EPYC 9V74 | 25.6 | 40.4 / 30.8 | 39.4 / 27.9 | 30.7 / 25.5 |
| AMD EPYC 9V74 | 25.9 | 40.4 / 30.7 | 39.5 / 28.0 | 35.7 / 24.9 |
| AMD EPYC 9V45 | 21.7 | 29.2 / 20.6 | 28.9 / 19.3 | 27.2 / 16.2 |
| AMD EPYC 7763 | 48.8 | 61.9 / 44.4 | 61.2 / 41.0 | 83.8 / 33.4 |
| AMD EPYC 7763 | 48.9 | 61.8 / 44.1 | 61.3 / 41.0 | 85.2 / 33.2 |

- **1 MiB against nginx:** all three served more from a file in every round on every machine: Blood 1.40 to 2.22 times nginx, Rattle 1.42 to 2.19, C# 1.15 to 1.70. Blood also used less CPU in 29 of 30 rounds, at 0.79 to 1.01 times nginx. Rattle used 0.87 to 1.09 times and C# 0.92 to 1.15.
- **1 MiB against memory:** on the EPYC 9V45 a file costs Blood up to 5% and Rattle 6% to 15% more CPU, so memory is better there.
- **64 KiB:** memory won every round for Blood and Rattle, on throughput and on CPU. Both still served more files than nginx in every round, for 1.19 to 1.71 times its CPU. Keep small content in memory.

### What does one packet for head and file save?

**7% to 20% less server CPU for files up to 64 KiB.** `sendfile` cannot send the head, so it went out alone and the client woke up for it before the content came. C# and Rattle now send it with `MSG_MORE`, which tells the kernel that more follows. The builds before and after ran in turn, six times each, with four connections on a shared 4-core Intel Xeon at 2.1 GHz. Rattle was built with rustc. Medians:

| File | C# CPU µs, before → after | C# replies/s | Rattle CPU µs | Rattle replies/s |
|---|---:|---:|---:|---:|
| 1 KiB | 19.3 → 16.3 | 50,319 → 56,868 | 20.1 → 16.9 | 64,459 → 69,738 |
| 16 KiB | 16.6 → 15.4 | 55,198 → 57,973 | 19.0 → 17.3 | 66,091 → 66,947 |
| 64 KiB | 18.4 → 16.6 | 42,033 → 40,743 | 19.7 → 15.9 | 64,396 → 75,545 |
| 1 MiB | 318 → 324 | 4,468 → 4,466 | 293 → 304 | 5,725 → 5,719 |

CPU was lower in 35 of the 36 pairs up to 64 KiB, and in 3 of 6 at 1 MiB for each server. C# replies per second at 64 KiB fell by 3%, which we cannot explain. The table above is from before this change.

**Blood copies up to 8 KiB into the write that carries the head**, because its network layer has no `MSG_MORE`. The kernel still sends larger files itself. Same machine and method, six rounds:

| File | Blood CPU µs, before → after | Blood replies/s | From memory, CPU µs |
|---|---:|---:|---:|
| 1 KiB | 22.4 → 18.0 | 42,850 → 51,258 | 14.3 |
| 4 KiB | 21.4 → 18.2 | 44,586 → 50,172 | 14.5 |
| 8 KiB | 22.2 → 19.4 | 42,690 → 48,414 | 15.3 |

Both figures were better in every round. With no limit on the copy, 12 KiB gained 2%, 16 KiB was even and 64 KiB cost 17% more CPU.

**On hosted machines it narrows the gap at 64 KiB and does not close it.** The run above was repeated at 5666acc6 ([trials](sendfile-5666acc6/)). GitHub picks the machines, so only three models came up in both runs. nginx and Blood did not change and serve as the control. Medians at 64 KiB, CPU µs per reply from a file, one figure per machine:

| 64 KiB from a file | | nginx | Blood | Rattle | C# |
|---|---|---:|---:|---:|---:|
| AMD EPYC 7763 | before | 48.8, 48.9 | 61.9, 61.8 | 61.2, 61.3 | 83.8, 85.2 |
| | after | 48.5 | 60.4 | 50.7 | 64.9 |
| AMD EPYC 9V74 | before | 25.6, 25.9 | 40.4, 40.4 | 39.4, 39.5 | 30.7, 35.7 |
| | after | 25.3, 24.7, 26.9 | 39.6, 40.1, 40.7 | 33.9, 34.2, 34.1 | 30.4, 30.7, 28.7 |
| AMD EPYC 9V45 | before | 21.7 | 29.2 | 28.9 | 27.2 |
| | after | 23.7 | 31.0 | 26.7 | 23.6 |

- **Rattle** takes 13% to 17% less CPU on the EPYC 7763 and 9V74, and **C#** 23% less on the EPYC 7763. C# on the 9V74 varied too much before to give a figure. On the 9V45 both fell although the control rose, with one machine per run.
- **Against nginx after the change**, on all six machines: Rattle used 1.04 to 1.43 times its CPU and C# 0.97 to 1.43. C# on the EPYC 7763 now serves more than nginx in every round, 1.10 to 1.15 times.
- **Against memory:** a file still costs C# up to twice as much on the EPYC 7763. On an Intel Xeon 6975P-C both servers were 1% to 4% cheaper from a file.
- **At 1 MiB** the medians of C# and Rattle moved by less than nginx's own on the 7763 and 9V45, so there is no gain to claim.

#### Files on Intel and on AMD

**On Intel a file closes nginx's lead at 1 MiB, and at 64 KiB it costs C# and Rattle about what memory does.** Six more hosted machines ran at 7baaac8d ([trials](sendfile-7baaac8d/)), three of them with Intel processors. Five rounds each, medians, CPU µs per reply, file / memory:

| | 64 KiB: nginx | Blood | Rattle | C# | 1 MiB: nginx | Blood | Rattle | C# |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Intel Xeon 6975P-C | 14.1 | 18.8 / 16.4 | 15.1 / 15.0 | 13.6 / 14.3 | 105 | 104 / 175 | 111 / 171 | 120 / 194 |
| Intel Xeon 6975P-C | 14.0 | 18.6 / 16.3 | 15.0 / 15.5 | 13.6 / 14.4 | 105 | 104 / 165 | 107 / 168 | 115 / 190 |
| Intel Xeon 8573C | 17.5 | 22.7 / 19.1 | 18.5 / 17.8 | 17.1 / 18.6 | 141 | 130 / 184 | 135 / 183 | 150 / 213 |
| AMD EPYC 9V74 | 24.8 | 40.4 / 30.3 | 34.2 / 28.0 | 28.1 / 24.9 | 188 | 176 / 204 | 190 / 211 | 197 / 225 |
| AMD EPYC 9V45 | 23.2 | 31.1 / 21.9 | 26.6 / 20.2 | 24.0 / 17.1 | 207 | 168 / 161 | 177 / 165 | 184 / 181 |
| AMD EPYC 9V45 | 21.9 | 28.6 / 20.4 | 24.5 / 19.0 | 22.2 / 16.1 | 178 | 159 / 145 | 161 / 149 | 178 / 174 |

- **1 MiB:** all three served more from a file than nginx in every round on every machine, 1.08 to 2.40 times as much. Against memory, by round, a file takes 24% to 45% off the CPU on Intel and 8% to 15% on the EPYC 9V74. On the 9V45 memory is as good or better.
- **64 KiB on Intel:** C# used no more CPU than nginx in any round, and less than from memory. Rattle used 1.04 to 1.08 times nginx's CPU and served 1.47 to 1.63 times as much.
- **64 KiB on AMD:** memory is cheaper for all three, in every round. Blood is behind nginx on CPU at 64 KiB on every machine, by 26% to 72%, because its head still goes out alone. `MSG_MORE` and `TCP_CORK` would fix that, but Blood offers them only through its raw system calls. Every application that uses our library would then have to grant those. That is not worth it, so we keep the cost.
- **So:** send files of 1 MiB with the file reply. For 64 KiB it depends on the processor, and memory is the safer choice.

### Why does native Rattle need more CPU on AMD?

**Many small calls, not one slow place.** A profile on 16 hosted machines put native Rattle's own code at 8.1 to 8.7 µs per 3-byte reply on an EPYC 9V74, where the same source built with rustc took 6.2 to 6.7. On Intel the two were closer. The native compiler leaves small functions as separate calls that rustc builds into their callers. Several ran for every byte of a field name or value.

The parser now finds the colon, checks the name and lowercases it in one loop with a table. Old and new native builds ran in turn, ten times each, on a shared Intel Xeon. With a browser's 12 extra header lines the median went from 17.9 to 17.1 µs with 4 connections and from 20.1 to 19.5 with 100, and it was lower in 8 of 10 rounds each time. With only `Host` there was no difference. A second profile on 16 hosted machines shows the same for AMD: 8.0 to 8.7 µs on the EPYC 9V74 before and after.

**A third profile sent the browser's lines, and they cost 3 to 9 µs per request in our own code.** Finding the end of each line took the most, under both compilers, so this was our algorithm. The reader looked every byte up in a table. It now tests eight at a time for a control byte or DEL and asks [the table](../../lean/StrictLine.lean) only about those. A second check of each value for control bytes is gone, because the first had refused them. Old and new native builds in turn, ten rounds each, on a shared Intel Xeon:

| Request | Connections | CPU µs, before → after | Replies/s | Lower CPU |
|---|---:|---:|---:|---:|
| With a browser's 12 lines | 4 | 17.2 → 15.7 | 68,312 → 72,414 | 10 of 10 |
| | 100 | 16.9 → 14.9 | 57,838 → 62,292 | 10 of 10 |
| With only `Host` | 4 | 12.8 → 12.4 | 80,291 → 83,901 | 8 of 10 |
| | 100 | 11.4 → 11.1 | 67,050 → 68,046 | 8 of 10 |

A [test](../../src/rattle/compat_tests.rs) compares the reader with the table for every byte at every place in lines of 7 to 23 bytes, also where a read or the limit cuts them. Reserving room for 16 fields at once gave nothing we could measure, so it is not in.

**It also read the clock twice for each header line, and the line was already here.** One look before a read says how long it may take, and [one after it](../../spec/TEARDOWN.md#can-the-correct-remaining-time-give-the-wrong-answer) refuses bytes that came too late. Both also ran for bytes that an earlier read had brought. Callgrind counted 41 clock reads for a browser's request and 17 for one with only `Host`. It is 11 for both now. The parser now takes [bytes at hand](../../spec/vigil/at_hand.vigil) without asking, and every real read still looks twice. Native builds in turn, ten rounds each, on a shared Intel Xeon:

| Request | Connections | CPU µs, before → after | Replies/s | Lower CPU |
|---|---:|---:|---:|---:|
| With a browser's 12 lines | 4 | 16.5 → 15.2 | 69,337 → 72,410 | 10 of 10 |
| | 100 | 15.8 → 14.1 | 59,316 → 62,718 | 10 of 10 |
| With only `Host` | 4 | 12.6 → 12.1 | 80,758 → 84,534 | 7 of 10 |
| | 100 | 11.3 → 10.8 | 67,840 → 69,029 | 9 of 10 |

**Storing the header lines in one block is worth little, so we did not do it.** Rattle keeps a name and a value per line, each in memory of its own. Callgrind blamed that for up to 39% of the instructions of a browser's request, but it cannot run the native build and had counted rustc's. We wrote a version with one block for all names and one for all values, and measured both compilers. Median CPU µs per request, 100 open, ten rounds in turn on the same shared Xeon:

| Build | Headers | Before | One block | No field kept at all |
|---|---|---:|---:|---:|
| rustc | A browser's 12 lines | 15.8 | 13.3 | 12.8 |
| Native | A browser's 12 lines | 14.0 | 13.7 | 13.3 |
| Native | Host only | 11.6 | 11.7 | 11.6 |

The native build brings its own allocator, and small blocks cost little there. Even keeping nothing would save it only 5%. The one block saves about half of that, costs 1% with no headers, and changes a public type.

**A profile of the shipped build found nothing large that is left.** With the [clock reads](../../spec/TEARDOWN.md#can-the-correct-remaining-time-give-the-wrong-answer) gone, a browser's request spends 7 to 8 µs in our own code and its runtime (the 15 of 16 machines that we read, [run 52461674851](https://github.com/davidfowl/wirelab/actions/runs/52461674851)). No function takes more than 6% of a request, and all of the header reader together takes 6% to 11%. The allocator takes 3% to 7%. rustc's build needs about as much user time on Intel and up to 23% less on AMD, again spread over many small functions. We stop here until the compiler itself changes.

**Blood had the same loop, and looked each `-` of a field name up in a list of 15 characters.** Both are gone. Instructions per request with the browser's lines, counted by Callgrind, fell from 62,000 to 51,000. Same machine and method:

| Request | Connections | Blood CPU µs, before → after | Replies/s | Lower CPU |
|---|---:|---:|---:|---:|
| With a browser's 12 lines | 4 | 17.4 → 15.7 | 54,088 → 57,688 | 9 of 10 |
| | 100 | 17.0 → 14.9 | 55,100 → 60,780 | 10 of 10 |
| With only `Host` | 4 | 11.3 → 11.3 | 75,116 → 73,182 | 7 of 10 |
| | 100 | 11.1 → 10.7 | 73,139 → 74,861 | 5 of 10 |

With only `Host` we claim no difference. C# already searched for the end of a line with vector instructions.

### Why is native Rattle slow on one processor?

On an AMD EPYC 7763 native Rattle needs about 620 µs of system time for a 1 MiB reply, and the same source built with rustc about 230. Two builds differ in many ways, so we took the rustc build and changed one thing at a time, on 16 hosted machines and in two rounds each ([trials](page_offset/trials.csv)). A small [preloaded library](page_offset/shim.c) placed the content at a chosen offset in its page, or sent with `sendmsg` instead of `writev`.

| Content starts at | EPYC 7763, 3 machines | EPYC 9V74, 5 | Others, 8 |
|---|---:|---:|---:|
| 16, as with rustc | 220 to 230 | 170 to 178 | 143 to 205 |
| 48 | 228 to 235 | 168 to 178 | 145 to 202 |
| 64, as in native Rattle | **615 to 640** | 177 to 188 | 145 to 205 |
| 80 | **608 to 642** | **455 to 497** | 147 to 210 |
| 96 and above | 220 to 232 | 167 to 182 | 142 to 208 |

System time in µs per reply. The system call makes no difference.

The kernel copies head and content into pages one after another. The head is 81 bytes, so content at 64 or 80 lands 17 bytes or 1 byte further into its page than it came from. These AMD processors copy slowly then, and at 33 bytes they no longer do. The allocator of native Rattle starts large blocks at 64, and the one that rustc uses at 16.

**It is not a fault in the server, and other servers can meet it too.** It needs a head that ends just after the place where the content starts. Ours is that short because the benchmark sends no `Content-Type`. With one, a head is longer than 96 bytes and native Rattle is out of the slow range. A server cannot move content that belongs to the application, and we do not want to pad heads. We leave the benchmark as it is.

We had ruled this out earlier, wrongly. That test sent from a Python program and never got slow, so it had not reproduced the problem. The profile said that both builds were alike because the one of native Rattle was mostly empty. In the one that worked, the copy took 60% of the time instead of 15%.

To repeat it on Linux with glibc, with a rustc build of the store:

```sh
gcc -O2 -shared -fPIC -o shim.so bench/scale/page_offset/shim.c -ldl
LD_PRELOAD=$PWD/shim.so AT=64 python3 -B -m bench.scale.profile "at 64" ./store 18931
```

### All servers with a browser's headers, at 7baaac8d

A [run in CI](../../docs/guide.md#benchmarks-in-ci) on 29 December 2026 ([trials](ci-7baaac8d/)), and the first that also sends a browser's 12 header lines to every server. All three machines had an Intel Xeon 6975P-C with four CPUs. Their hosts took less than 0.02% of the CPU time away. Rattle came from its native compiler.

- **With a browser's headers** all of ours serve more than one nginx process in every round. On CPU C# is well ahead, at 0.63 to 0.76 times nginx, and Blood slightly, at 0.94 to 0.99. **Rattle is behind, at 1.15 to 1.19 times**, and so is C17, at 1.45 to 1.49.
- **Headers cost Rattle the most.** The 12 lines add 4.6 µs per request there, 3.7 in C17, 3.2 in Blood, 2.3 in C# with AOT, 0.9 without, and 2.0 in nginx. Rattle and Blood here still [looked at a line one byte at a time](#why-does-native-rattle-need-more-cpu-on-amd).
- **Small replies, and 100 or 1,000 open:** Rattle, Blood and C# beat one nginx process on throughput and CPU in every round, for the fourth run in a row. C17 did on throughput.
- **64 KiB:** Rattle, Blood and C17 are ahead on throughput in every round. nginx used least CPU: Rattle needs up to 20% more, C# up to 14%, Blood 12% to 39%, C17 36% to 42%.
- **1 MiB** from memory: nginx used 106 µs of CPU and ours 172 to 202. C# also served less in every round. On this processor [a file closes that gap](#files-on-intel-and-on-amd).
- **Just after launch** C# without AOT is behind nginx on CPU everywhere. With AOT it leads on small replies, open connections and browser requests.

For the figures just after launch, run `python3 -B -m bench.scale.summary bench/scale/ci-7baaac8d/machine-*`.

#### Warmed up: Requests per second, median

| | Rattle | Blood | C# | C# AOT | C17 | nginx | nginx x4 | Go | Node | Kestrel | Kestrel AOT |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 3 B | 188,841 | 141,231 | 156,591 | 172,476 | 140,732 | 114,058 | 118,713 | 91,004 | 92,952 | 86,050 | 82,033 |
| 64 KiB | 101,466 | 94,114 | 67,478 | 67,985 | 76,790 | 68,905 | 82,684 | 33,171 | 56,417 | 24,218 | 23,667 |
| 1 MiB | 9,616 | 9,436 | 7,796 | 7,770 | 9,132 | 9,259 | 11,388 | 6,105 | 6,479 | 2,578 | 2,582 |
| 100 open | 127,073 | 142,273 | 136,806 | 141,627 | 136,557 | 113,658 | 95,805 | 84,683 | 89,285 | 79,252 | 76,098 |
| 1000 open | 134,990 | 136,953 | 132,839 | 132,263 | 142,139 | 109,204 | 94,409 | 86,267 | 87,812 | 73,347 | 72,153 |
| browser | 144,020 | 97,410 | 144,633 | 126,766 | 116,715 | 92,384 | 107,559 | 78,154 | 72,021 | 82,225 | 77,230 |

Against one nginx process in the same round. Lowest to highest ratio, and in how many rounds ours was better:

| | Rattle | Blood | C# | C# AOT | C17 |
|---|---|---|---|---|---|
| 3 B | 1.50 to 1.77, ahead | 1.22 to 1.26, ahead | 1.35 to 1.45, ahead | 1.46 to 1.56, ahead | 1.19 to 1.24, ahead |
| 64 KiB | 1.33 to 1.61, ahead | 1.23 to 1.43, ahead | 0.94 to 1.00, 1 of 15 | 0.89 to 1.02, 4 of 15 | 1.08 to 1.14, ahead |
| 1 MiB | 0.94 to 1.09, 12 of 15 | 0.92 to 1.07, 7 of 15 | 0.75 to 0.86, behind | 0.75 to 0.86, behind | 0.87 to 1.00, behind |
| 100 open | 1.09 to 1.15, ahead | 1.21 to 1.28, ahead | 1.17 to 1.23, ahead | 1.20 to 1.33, ahead | 1.19 to 1.23, ahead |
| 1000 open | 1.20 to 1.33, ahead | 1.20 to 1.31, ahead | 1.15 to 1.27, ahead | 1.13 to 1.28, ahead | 1.23 to 1.35, ahead |
| browser | 1.53 to 1.62, ahead | 1.03 to 1.08, ahead | 1.55 to 1.60, ahead | 1.35 to 1.39, ahead | 1.24 to 1.29, ahead |

#### Warmed up: CPU µs per request, median

| | Rattle | Blood | C# | C# AOT | C17 | nginx | nginx x4 | Go | Node | Kestrel | Kestrel AOT |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 3 B | 8.0 | 7.0 | 6.0 | 5.7 | 12.1 | 8.7 | 11.2 | 20.1 | 10.8 | 25.2 | 27.1 |
| 64 KiB | 15.3 | 16.8 | 15.0 | 14.9 | 19.9 | 14.3 | 16.6 | 62.9 | 17.8 | 103.3 | 106.2 |
| 1 MiB | 174.4 | 179.8 | 201.5 | 200.8 | 172.3 | 106.3 | 102.4 | 344.1 | 155.3 | 1,158.2 | 1,161.9 |
| 100 open | 8.4 | 7.0 | 6.9 | 6.7 | 13.0 | 8.7 | 13.5 | 22.2 | 11.2 | 27.1 | 29.4 |
| 1000 open | 7.4 | 7.2 | 7.1 | 7.0 | 12.5 | 9.1 | 13.6 | 21.2 | 11.5 | 29.2 | 30.6 |
| browser | 12.6 | 10.2 | 6.9 | 8.0 | 15.8 | 10.7 | 13.2 | 25.9 | 13.9 | 26.9 | 28.8 |

Against one nginx process in the same round. Lowest to highest ratio, and in how many rounds ours was better:

| | Rattle | Blood | C# | C# AOT | C17 |
|---|---|---|---|---|---|
| 3 B | 0.88 to 1.00, ahead | 0.80 to 0.82, ahead | 0.67 to 0.71, ahead | 0.65 to 0.68, ahead | 1.38 to 1.44, behind |
| 64 KiB | 1.00 to 1.20, behind | 1.12 to 1.39, behind | 1.02 to 1.09, behind | 1.00 to 1.14, behind | 1.36 to 1.42, behind |
| 1 MiB | 1.60 to 1.90, behind | 1.61 to 1.99, behind | 1.86 to 2.20, behind | 1.83 to 2.21, behind | 1.59 to 1.90, behind |
| 100 open | 0.94 to 0.98, ahead | 0.78 to 0.82, ahead | 0.77 to 0.84, ahead | 0.73 to 0.79, ahead | 1.42 to 1.51, behind |
| 1000 open | 0.76 to 0.84, ahead | 0.75 to 0.81, ahead | 0.76 to 0.82, ahead | 0.74 to 0.82, ahead | 1.29 to 1.41, behind |
| browser | 1.15 to 1.19, behind | 0.94 to 0.99, ahead | 0.63 to 0.66, ahead | 0.73 to 0.76, ahead | 1.45 to 1.49, behind |

### All servers on three hosted machines at b1ab0552

A [run in CI](../../docs/guide.md#benchmarks-in-ci) on 29 December 2026 ([trials](ci-b1ab0552/)). Machine 1 had an AMD EPYC 7763, machines 2 and 3 an Intel Xeon 6975P-C, with four CPUs each. Rattle came from its native compiler. Their hosts took less than 0.1% of the CPU time away.

- **Small replies, and 100 or 1,000 open:** Rattle, Blood and C# with or without AOT beat one nginx process on throughput and CPU in every round, as in both runs before. That is now nine machines with four kinds of processor. C17 did on throughput.
- **64 KiB:** Rattle, Blood and C17 are ahead on throughput in every round. C# is on the EPYC and level on the Intel machines. On CPU nginx wins every round on the Intel machines, by 1% to 23%, or up to 52% for C17. On the EPYC Rattle and C# win every round.
- **1 MiB:** on the Intel machines nginx used 100 to 104 µs of CPU and ours 167 to 198. C# also served less there. On the EPYC all but Rattle beat nginx on throughput in every round. Rattle still used [far more CPU there](#why-is-native-rattle-slow-on-one-processor), 712 µs against 310. nginx sends from a file and ours from memory. [Replying with a file](#what-does-replying-with-a-file-save-in-all-three) is the like-for-like comparison.
- **Just after launch** C# without AOT is behind nginx on CPU in every round but one. With AOT it leads on small replies and open connections.

Two of three machines have the same processor, so the medians lean towards it. Do not compare them with the run below, which leans towards another. For the figures just after launch, run `python3 -B -m bench.scale.summary bench/scale/ci-b1ab0552/machine-*`.

#### Warmed up: Requests per second, median

| | Rattle | Blood | C# | C# AOT | C17 | nginx | nginx x4 | Go | Node | Kestrel | Kestrel AOT |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 3 B | 186,632 | 142,146 | 152,593 | 173,308 | 140,887 | 114,169 | 117,954 | 91,338 | 93,526 | 85,003 | 82,213 |
| 64 KiB | 102,893 | 92,337 | 68,839 | 68,993 | 77,427 | 69,123 | 82,613 | 33,303 | 56,215 | 24,487 | 23,807 |
| 1 MiB | 9,803 | 9,721 | 8,013 | 7,926 | 9,286 | 9,527 | 11,412 | 6,250 | 6,627 | 2,627 | 2,610 |
| 100 open | 127,871 | 142,982 | 138,260 | 141,937 | 136,658 | 114,088 | 95,926 | 85,779 | 89,475 | 77,440 | 75,217 |
| 1000 open | 134,131 | 137,335 | 130,350 | 132,707 | 142,361 | 108,925 | 94,325 | 85,400 | 88,416 | 70,071 | 69,290 |

Against one nginx process in the same round. Lowest to highest ratio, and in how many rounds ours was better:

| | Rattle | Blood | C# | C# AOT | C17 |
|---|---|---|---|---|---|
| 3 B | 1.56 to 2.16, ahead | 1.24 to 1.79, ahead | 1.33 to 2.39, ahead | 1.48 to 2.68, ahead | 1.20 to 2.00, ahead |
| 64 KiB | 1.43 to 2.05, ahead | 1.28 to 1.89, ahead | 0.97 to 1.61, 9 of 15 | 0.99 to 1.56, 10 of 15 | 1.02 to 1.69, ahead |
| 1 MiB | 0.95 to 1.23, 9 of 15 | 0.98 to 2.29, 12 of 15 | 0.80 to 1.82, 5 of 15 | 0.80 to 1.84, 5 of 15 | 0.92 to 2.24, 8 of 15 |
| 100 open | 1.08 to 1.88, ahead | 1.21 to 1.84, ahead | 1.16 to 2.42, ahead | 1.19 to 2.49, ahead | 1.16 to 2.09, ahead |
| 1000 open | 1.22 to 2.02, ahead | 1.24 to 2.05, ahead | 1.17 to 2.17, ahead | 1.17 to 2.19, ahead | 1.29 to 1.95, ahead |

#### Warmed up: CPU µs per request, median

| | Rattle | Blood | C# | C# AOT | C17 | nginx | nginx x4 | Go | Node | Kestrel | Kestrel AOT |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 3 B | 8.0 | 7.0 | 6.1 | 5.7 | 12.2 | 8.7 | 11.3 | 20.1 | 10.7 | 25.6 | 27.0 |
| 64 KiB | 15.3 | 16.9 | 14.7 | 14.6 | 19.5 | 14.2 | 16.5 | 63.1 | 17.8 | 102.7 | 104.9 |
| 1 MiB | 170.3 | 175.5 | 197.5 | 193.7 | 168.1 | 103.8 | 102.6 | 333.9 | 151.7 | 1,139.2 | 1,149.2 |
| 100 open | 8.4 | 7.0 | 6.8 | 6.7 | 12.7 | 8.7 | 13.4 | 21.9 | 11.2 | 28.1 | 28.9 |
| 1000 open | 7.4 | 7.1 | 7.2 | 7.1 | 12.4 | 9.1 | 13.7 | 21.5 | 11.4 | 29.8 | 31.2 |

Against one nginx process in the same round. Lowest to highest ratio, and in how many rounds ours was better:

| | Rattle | Blood | C# | C# AOT | C17 |
|---|---|---|---|---|---|
| 3 B | 0.67 to 0.99, ahead | 0.56 to 0.81, ahead | 0.41 to 0.72, ahead | 0.38 to 0.67, ahead | 0.85 to 1.43, 5 of 15 |
| 64 KiB | 0.79 to 1.10, 5 of 15 | 0.86 to 1.23, 4 of 15 | 0.63 to 1.05, 5 of 15 | 0.65 to 1.04, 5 of 15 | 0.98 to 1.52, 2 of 15 |
| 1 MiB | 1.59 to 2.65, behind | 0.83 to 1.80, 4 of 15 | 0.90 to 2.03, 3 of 15 | 0.88 to 1.98, 3 of 15 | 0.79 to 1.75, 5 of 15 |
| 100 open | 0.58 to 1.00, ahead | 0.55 to 0.83, ahead | 0.41 to 0.83, ahead | 0.41 to 0.80, ahead | 0.83 to 1.54, 5 of 15 |
| 1000 open | 0.50 to 0.83, ahead | 0.49 to 0.80, ahead | 0.46 to 0.80, ahead | 0.46 to 0.80, ahead | 0.88 to 1.39, 5 of 15 |

### All servers on three hosted machines at f1bed81e, with native Rattle

A [run in CI](../../docs/guide.md#benchmarks-in-ci) on 28 December 2026 ([trials](ci-f1bed81e/)), and the first there with **Rattle from its native compiler**. Machines 1 and 3 had an AMD EPYC 7763 and machine 2 an EPYC 9V74, with four CPUs each. Their hosts took no measurable CPU time away. A server counts as ahead only when every round on all three machines shows it.

- **Small replies, and 100 or 1,000 open:** Rattle, Blood and C# with or without AOT beat one nginx process on throughput and CPU in every round. C17 did on throughput. The [run before](#all-servers-on-three-hosted-machines-at-ef9522b3) on other machines said the same.
- **64 KiB:** Rattle, Blood, C# with AOT and C17 are ahead on throughput. On the EPYC 9V74 only C# with or without AOT used less CPU than nginx in the median. C17 used more in every round everywhere.
- **1 MiB:** Blood, C17 and C# are ahead on throughput, and CPU is mixed.
- **Rattle at 1 MiB on the EPYC 7763 is far behind on CPU**, at about 710 µs against 295 for nginx, and only level on throughput. On the EPYC 9V74 it does as well as Blood. [The cause](#why-is-native-rattle-slow-on-one-processor) is the place of the content in memory, together with our very short head.
- **Just after launch** C# without AOT is behind nginx on CPU, except with 1,000 open, where it is mixed.

Two of three machines have the same processor, so the medians lean towards it.

#### Warmed up: Requests per second, median

| | Rattle | Blood | C# | C# AOT | C17 | nginx | nginx x4 | Go | Node | Kestrel | Kestrel AOT |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 3 B | 58,976 | 47,805 | 60,865 | 68,461 | 52,621 | 29,527 | 34,456 | 31,868 | 26,820 | 28,880 | 26,096 |
| 64 KiB | 39,947 | 36,913 | 31,007 | 30,087 | 33,178 | 21,062 | 27,338 | 16,520 | 18,409 | 14,475 | 13,833 |
| 1 MiB | 3,697 | 6,887 | 5,488 | 5,501 | 6,821 | 3,640 | 6,500 | 3,751 | 4,441 | 2,482 | 2,493 |
| 100 open | 48,459 | 47,739 | 64,273 | 65,768 | 54,594 | 29,207 | 31,374 | 31,376 | 27,761 | 27,407 | 25,048 |
| 1000 open | 52,915 | 48,556 | 66,878 | 65,915 | 56,437 | 32,654 | 31,105 | 31,153 | 26,375 | 24,737 | 22,212 |

Against one nginx process in the same round. Lowest to highest ratio, and in how many rounds ours was better:

| | Rattle | Blood | C# | C# AOT | C17 |
|---|---|---|---|---|---|
| 3 B | 1.86 to 2.20, ahead | 1.44 to 1.76, ahead | 1.69 to 2.24, ahead | 1.75 to 2.51, ahead | 1.49 to 1.94, ahead |
| 64 KiB | 1.33 to 2.02, ahead | 1.19 to 1.89, ahead | 0.92 to 1.58, 14 of 15 | 1.00 to 1.53, ahead | 1.08 to 1.65, ahead |
| 1 MiB | 0.95 to 1.71, 14 of 15 | 1.39 to 2.25, ahead | 1.12 to 1.82, ahead | 1.12 to 1.82, ahead | 1.40 to 2.23, ahead |
| 100 open | 1.45 to 1.84, ahead | 1.35 to 1.79, ahead | 1.71 to 2.50, ahead | 1.64 to 2.47, ahead | 1.45 to 2.07, ahead |
| 1000 open | 1.48 to 1.92, ahead | 1.35 to 1.89, ahead | 1.56 to 2.32, ahead | 1.57 to 2.27, ahead | 1.53 to 1.96, ahead |

#### Warmed up: CPU µs per request, median

| | Rattle | Blood | C# | C# AOT | C17 | nginx | nginx x4 | Go | Node | Kestrel | Kestrel AOT |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 3 B | 25.0 | 21.0 | 15.9 | 14.7 | 31.8 | 33.8 | 44.5 | 60.1 | 37.3 | 66.9 | 76.3 |
| 64 KiB | 40.6 | 44.3 | 32.6 | 33.8 | 49.5 | 47.4 | 55.9 | 130.7 | 54.4 | 148.9 | 157.5 |
| 1 MiB | 709.2 | 271.4 | 297.3 | 294.5 | 250.8 | 274.4 | 260.5 | 636.8 | 225.4 | 1,176.9 | 1,178.7 |
| 100 open | 22.6 | 21.1 | 15.6 | 15.3 | 31.9 | 34.2 | 47.2 | 62.0 | 36.1 | 69.9 | 79.2 |
| 1000 open | 19.2 | 20.8 | 14.9 | 15.3 | 30.9 | 30.6 | 47.8 | 62.0 | 38.1 | 74.7 | 84.3 |

Against one nginx process in the same round. Lowest to highest ratio, and in how many rounds ours was better:

| | Rattle | Blood | C# | C# AOT | C17 |
|---|---|---|---|---|---|
| 3 B | 0.67 to 0.79, ahead | 0.57 to 0.70, ahead | 0.43 to 0.57, ahead | 0.40 to 0.58, ahead | 0.86 to 1.13, 10 of 15 |
| 64 KiB | 0.82 to 1.23, 10 of 15 | 0.88 to 1.37, 10 of 15 | 0.64 to 1.10, 13 of 15 | 0.67 to 1.01, 14 of 15 | 1.01 to 1.54, behind |
| 1 MiB | 1.06 to 2.67, behind | 0.83 to 1.34, 8 of 15 | 0.90 to 1.43, 5 of 15 | 0.90 to 1.44, 5 of 15 | 0.76 to 1.25, 11 of 15 |
| 100 open | 0.60 to 0.76, ahead | 0.57 to 0.75, ahead | 0.40 to 0.59, ahead | 0.41 to 0.61, ahead | 0.84 to 1.17, 10 of 15 |
| 1000 open | 0.53 to 0.68, ahead | 0.53 to 0.75, ahead | 0.43 to 0.64, ahead | 0.44 to 0.63, ahead | 0.89 to 1.14, 7 of 15 |

#### Just after launch: Requests per second, median

| | Rattle | Blood | C# | C# AOT | C17 | nginx | nginx x4 | Go | Node | Kestrel | Kestrel AOT |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 3 B | 58,816 | 47,512 | 30,198 | 67,966 | 52,913 | 28,192 | 34,065 | 31,991 | 27,761 | 18,687 | 26,156 |
| 64 KiB | 39,060 | 38,355 | 17,963 | 30,712 | 33,561 | 20,967 | 27,967 | 16,444 | 16,060 | 9,734 | 13,821 |
| 1 MiB | 3,759 | 6,968 | 5,075 | 5,525 | 6,678 | 3,571 | 6,606 | 3,724 | 3,689 | 2,010 | 2,442 |
| 100 open | 48,543 | 47,604 | 35,294 | 66,768 | 54,644 | 29,992 | 31,376 | 31,196 | 25,600 | 18,380 | 25,120 |
| 1000 open | 50,611 | 48,039 | 39,043 | 67,124 | 57,117 | 27,400 | 31,086 | 31,102 | 24,138 | 17,904 | 22,411 |

Against one nginx process in the same round. Lowest to highest ratio, and in how many rounds ours was better:

| | Rattle | Blood | C# | C# AOT | C17 |
|---|---|---|---|---|---|
| 3 B | 1.88 to 2.15, ahead | 1.39 to 1.81, ahead | 0.95 to 1.21, 8 of 9 | 1.74 to 2.53, ahead | 1.50 to 2.00, ahead |
| 64 KiB | 1.42 to 1.89, ahead | 1.25 to 1.86, ahead | 0.62 to 0.86, behind | 0.94 to 1.50, 7 of 9 | 1.19 to 1.64, ahead |
| 1 MiB | 0.94 to 1.68, 8 of 9 | 1.69 to 2.37, ahead | 1.25 to 1.69, ahead | 1.31 to 1.88, ahead | 1.63 to 2.28, ahead |
| 100 open | 1.47 to 1.74, ahead | 1.39 to 1.72, ahead | 0.93 to 1.29, 7 of 9 | 1.69 to 2.40, ahead | 1.50 to 1.95, ahead |
| 1000 open | 1.54 to 1.92, ahead | 1.54 to 1.82, ahead | 0.93 to 1.62, 6 of 9 | 1.69 to 2.58, ahead | 1.62 to 2.14, ahead |

#### Just after launch: CPU µs per request, median

| | Rattle | Blood | C# | C# AOT | C17 | nginx | nginx x4 | Go | Node | Kestrel | Kestrel AOT |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 3 B | 25.2 | 21.2 | 42.7 | 14.8 | 31.8 | 35.4 | 44.6 | 60.0 | 36.2 | 126.8 | 75.9 |
| 64 KiB | 40.9 | 43.7 | 114.4 | 33.1 | 49.1 | 47.6 | 56.1 | 130.5 | 69.0 | 260.4 | 156.0 |
| 1 MiB | 682.3 | 271.4 | 342.1 | 298.8 | 256.0 | 279.9 | 260.1 | 628.0 | 287.5 | 1,560.3 | 1,191.7 |
| 100 open | 22.6 | 21.2 | 46.1 | 15.0 | 32.0 | 33.3 | 47.1 | 61.9 | 39.3 | 127.8 | 78.4 |
| 1000 open | 19.9 | 21.0 | 34.3 | 14.9 | 31.1 | 36.5 | 47.0 | 61.8 | 41.9 | 124.4 | 83.3 |

Against one nginx process in the same round. Lowest to highest ratio, and in how many rounds ours was better:

| | Rattle | Blood | C# | C# AOT | C17 |
|---|---|---|---|---|---|
| 3 B | 0.69 to 0.79, ahead | 0.56 to 0.72, ahead | 1.01 to 1.28, behind | 0.40 to 0.58, ahead | 0.84 to 1.14, 6 of 9 |
| 64 KiB | 0.84 to 1.16, 6 of 9 | 0.89 to 1.33, 6 of 9 | 2.20 to 2.63, behind | 0.68 to 1.08, 6 of 9 | 1.00 to 1.44, behind |
| 1 MiB | 1.12 to 2.72, behind | 0.81 to 1.09, 5 of 9 | 1.07 to 1.37, behind | 0.88 to 1.23, 2 of 9 | 0.76 to 1.04, 5 of 9 |
| 100 open | 0.63 to 0.74, ahead | 0.59 to 0.72, ahead | 1.21 to 1.59, behind | 0.42 to 0.59, ahead | 0.89 to 1.17, 5 of 9 |
| 1000 open | 0.53 to 0.64, ahead | 0.55 to 0.65, ahead | 0.86 to 1.40, 5 of 9 | 0.39 to 0.59, ahead | 0.82 to 1.08, 6 of 9 |

### All servers on three hosted machines at ef9522b3

The first [run in CI](../../docs/guide.md#benchmarks-in-ci), on 28 December 2026 ([trials](ci-ef9522b3/)). Each machine measured every server. The table counts a server as ahead only when every round on all three shows it, so 15 rounds warm and nine after launch. Machine 1 had an AMD EPYC 9V45, machine 2 an EPYC 7763 and machine 3 an Intel Xeon 6975P-C, with four CPUs each. Their hosts took no measurable CPU time away.

**Rattle is built with rustc here**, not with its native compiler, so its columns do not describe the native build.

- **Small replies, and 100 or 1,000 open:** Rattle, Blood and C# with or without AOT beat one nginx process on throughput and on CPU in every round on every machine. C17 did on throughput.
- **64 KiB:** Rattle, Blood and C17 are ahead on throughput everywhere. CPU depends on the machine. C# used about 30% less than nginx on the two AMD machines and 4% more on the Intel one.
- **1 MiB:** Rattle and Blood are ahead on throughput everywhere, by 6% to 9% on the Intel machine and more than twice on the others. **On the Intel machine all four of ours used 58% to 86% more CPU than nginx**, and C# served 14% less. On the AMD machines they used the same or less. [`sendfile` explains it](#what-is-sendfile-worth-to-nginx).
- **Just after launch** C# without AOT leads in none of the five cases by this rule. With AOT it is, for small replies and open connections.

Earlier sections come from one machine of another type. Do not compare their numbers with these.

#### Warmed up: Requests per second, median

| | Rattle | Blood | C# | C# AOT | C17 | nginx | nginx x4 | Go | Node | Kestrel | Kestrel AOT |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 3 B | 140,021 | 102,327 | 114,542 | 117,133 | 98,202 | 58,064 | 76,179 | 81,372 | 83,287 | 70,891 | 70,189 |
| 64 KiB | 84,761 | 76,162 | 61,082 | 60,299 | 63,310 | 44,280 | 56,184 | 32,980 | 46,681 | 24,552 | 23,930 |
| 1 MiB | 9,895 | 9,749 | 7,873 | 7,970 | 9,198 | 5,249 | 10,187 | 6,159 | 6,582 | 2,585 | 2,621 |
| 100 open | 102,956 | 97,390 | 108,456 | 109,696 | 95,506 | 56,566 | 64,354 | 74,263 | 74,115 | 63,880 | 61,873 |
| 1000 open | 107,195 | 102,143 | 109,820 | 106,108 | 98,436 | 61,035 | 64,864 | 73,315 | 67,990 | 58,741 | 58,529 |

Against one nginx process in the same round. Lowest to highest ratio, and in how many rounds ours was better:

| | Rattle | Blood | C# | C# AOT | C17 |
|---|---|---|---|---|---|
| 3 B | 1.78 to 2.54, ahead | 1.24 to 1.93, ahead | 1.32 to 2.27, ahead | 1.51 to 2.49, ahead | 1.17 to 1.95, ahead |
| 64 KiB | 1.51 to 2.14, ahead | 1.24 to 1.82, ahead | 0.98 to 1.55, 11 of 15 | 0.98 to 1.52, 12 of 15 | 1.08 to 1.67, ahead |
| 1 MiB | 1.04 to 2.55, ahead | 1.03 to 2.45, ahead | 0.84 to 1.89, 10 of 15 | 0.84 to 2.00, 10 of 15 | 0.97 to 2.39, 13 of 15 |
| 100 open | 1.13 to 2.02, ahead | 1.20 to 1.79, ahead | 1.16 to 2.34, ahead | 1.20 to 2.41, ahead | 1.15 to 2.05, ahead |
| 1000 open | 1.26 to 2.34, ahead | 1.24 to 1.81, ahead | 1.17 to 2.27, ahead | 1.16 to 2.25, ahead | 1.25 to 1.93, ahead |

#### Warmed up: CPU µs per request, median

| | Rattle | Blood | C# | C# AOT | C17 | nginx | nginx x4 | Go | Node | Kestrel | Kestrel AOT |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 3 B | 10.6 | 9.8 | 8.6 | 8.6 | 17.2 | 17.2 | 20.2 | 20.7 | 12.0 | 27.9 | 27.7 |
| 64 KiB | 19.0 | 21.4 | 16.6 | 16.8 | 25.8 | 22.6 | 26.2 | 62.2 | 21.4 | 102.8 | 104.8 |
| 1 MiB | 170.7 | 171.6 | 198.1 | 196.6 | 171.7 | 190.3 | 165.4 | 347.6 | 152.7 | 1,162.0 | 1,149.2 |
| 100 open | 10.3 | 10.3 | 9.0 | 9.1 | 18.4 | 17.4 | 22.2 | 22.7 | 13.5 | 28.6 | 29.7 |
| 1000 open | 9.4 | 9.8 | 9.0 | 9.4 | 17.9 | 16.4 | 21.7 | 23.5 | 14.8 | 33.4 | 34.5 |

Against one nginx process in the same round. Lowest to highest ratio, and in how many rounds ours was better:

| | Rattle | Blood | C# | C# AOT | C17 |
|---|---|---|---|---|---|
| 3 B | 0.59 to 0.86, ahead | 0.52 to 0.81, ahead | 0.42 to 0.70, ahead | 0.41 to 0.66, ahead | 0.87 to 1.45, 7 of 15 |
| 64 KiB | 0.77 to 1.05, 11 of 15 | 0.90 to 1.32, 9 of 15 | 0.65 to 1.05, 10 of 15 | 0.67 to 1.05, 11 of 15 | 1.00 to 1.43, behind |
| 1 MiB | 0.72 to 1.64, 10 of 15 | 0.74 to 1.63, 9 of 15 | 0.91 to 1.88, 5 of 15 | 0.85 to 1.89, 8 of 15 | 0.71 to 1.64, 10 of 15 |
| 100 open | 0.52 to 0.92, ahead | 0.56 to 0.82, ahead | 0.41 to 0.83, ahead | 0.42 to 0.80, ahead | 0.85 to 1.50, 6 of 15 |
| 1000 open | 0.43 to 0.78, ahead | 0.55 to 0.79, ahead | 0.44 to 0.81, ahead | 0.45 to 0.80, ahead | 0.90 to 1.41, 1 of 15 |

#### Just after launch: Requests per second, median

| | Rattle | Blood | C# | C# AOT | C17 | nginx | nginx x4 | Go | Node | Kestrel | Kestrel AOT |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 3 B | 144,517 | 101,562 | 79,805 | 113,322 | 95,877 | 57,841 | 73,981 | 78,238 | 73,436 | 43,759 | 68,090 |
| 64 KiB | 85,923 | 77,434 | 39,275 | 58,477 | 62,617 | 43,969 | 58,448 | 33,040 | 40,844 | 15,500 | 23,260 |
| 1 MiB | 9,719 | 9,811 | 7,333 | 7,901 | 9,268 | 5,533 | 10,558 | 6,191 | 6,245 | 2,168 | 2,552 |
| 100 open | 104,323 | 100,234 | 71,057 | 110,680 | 95,217 | 59,347 | 65,823 | 76,773 | 75,337 | 42,856 | 61,406 |
| 1000 open | 114,352 | 102,611 | 67,912 | 111,366 | 101,393 | 59,145 | 67,047 | 70,965 | 68,184 | 37,032 | 58,032 |

Against one nginx process in the same round. Lowest to highest ratio, and in how many rounds ours was better:

| | Rattle | Blood | C# | C# AOT | C17 |
|---|---|---|---|---|---|
| 3 B | 1.72 to 2.70, ahead | 1.24 to 1.83, ahead | 0.80 to 1.42, 5 of 9 | 1.50 to 2.46, ahead | 1.21 to 1.93, ahead |
| 64 KiB | 1.51 to 2.31, ahead | 1.28 to 1.91, ahead | 0.57 to 1.00, 1 of 9 | 0.96 to 1.53, 7 of 9 | 1.13 to 1.69, ahead |
| 1 MiB | 1.00 to 2.50, 8 of 9 | 1.03 to 2.41, ahead | 0.77 to 1.75, 6 of 9 | 0.84 to 1.89, 6 of 9 | 0.99 to 2.32, 7 of 9 |
| 100 open | 1.13 to 2.02, ahead | 1.23 to 1.77, ahead | 0.78 to 1.27, 6 of 9 | 1.19 to 2.61, ahead | 1.21 to 2.00, ahead |
| 1000 open | 1.27 to 2.23, ahead | 1.19 to 1.89, ahead | 0.79 to 1.50, 6 of 9 | 1.18 to 2.29, ahead | 1.34 to 2.06, ahead |

#### Just after launch: CPU µs per request, median

| | Rattle | Blood | C# | C# AOT | C17 | nginx | nginx x4 | Go | Node | Kestrel | Kestrel AOT |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 3 B | 10.5 | 9.9 | 13.3 | 8.8 | 17.6 | 17.3 | 20.2 | 21.3 | 13.9 | 59.5 | 29.8 |
| 64 KiB | 18.9 | 20.8 | 49.9 | 17.4 | 26.4 | 22.7 | 27.4 | 63.4 | 28.7 | 175.8 | 106.7 |
| 1 MiB | 170.0 | 176.6 | 231.9 | 201.3 | 170.8 | 180.7 | 169.6 | 344.6 | 170.9 | 1,453.5 | 1,145.3 |
| 100 open | 10.1 | 10.0 | 16.9 | 8.9 | 18.6 | 16.8 | 21.4 | 22.7 | 13.5 | 59.5 | 30.8 |
| 1000 open | 8.8 | 9.8 | 15.5 | 8.9 | 17.5 | 16.9 | 21.0 | 23.7 | 15.0 | 68.1 | 36.4 |

Against one nginx process in the same round. Lowest to highest ratio, and in how many rounds ours was better:

| | Rattle | Blood | C# | C# AOT | C17 |
|---|---|---|---|---|---|
| 3 B | 0.56 to 0.90, ahead | 0.55 to 0.81, ahead | 0.77 to 1.41, 3 of 9 | 0.41 to 0.67, ahead | 0.87 to 1.44, 3 of 9 |
| 64 KiB | 0.73 to 1.03, 7 of 9 | 0.86 to 1.20, 6 of 9 | 1.57 to 3.53, behind | 0.67 to 1.07, 6 of 9 | 0.99 to 1.39, 2 of 9 |
| 1 MiB | 0.75 to 1.61, 6 of 9 | 0.80 to 1.66, 6 of 9 | 0.98 to 2.18, 2 of 9 | 0.88 to 1.90, 6 of 9 | 0.76 to 1.61, 6 of 9 |
| 100 open | 0.52 to 0.92, ahead | 0.57 to 0.80, ahead | 0.99 to 1.69, 2 of 9 | 0.39 to 0.79, ahead | 0.87 to 1.49, 3 of 9 |
| 1000 open | 0.45 to 0.75, ahead | 0.53 to 0.80, ahead | 0.87 to 1.59, 4 of 9 | 0.44 to 0.79, ahead | 0.85 to 1.32, 3 of 9 |

### All servers at 2b71bc0e, with separate reply limits and a cheaper Date

The run after a day of changes to all three servers. Rattle writes its [Date](../rattle/date/) more directly, Rattle and Blood can limit waiting replies [apart from uploads](../rattle/writer_reuse/), and C# holds [fewer](../deployment/footprint/) and [smaller](../dotnet/borrowed-chunks/) buffers. Same method and machine type as before, medians of 5 rounds warm and 3 cold ([trials](main-2b71bc0e.csv), first second included). Apart from a few short status checks, nothing else ran on the machine. One round still differs from the next by up to a third, so compare ratios within a round. A lead counts when every round shows it, and more when the [last run](#all-servers-at-ac763390-with-large-blocks-given-back-during-uploads) did too.

Requests per second:

| Warm | Rattle | Blood | C# | C# AOT | C17 | nginx | nginx x4 | Go | Node | Kestrel | Kestrel AOT |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 3 B | 76,846 | 64,101 | 71,092 | 75,195 | 60,299 | 52,996 | 55,237 | 42,333 | 42,765 | 43,853 | 41,517 |
| 64 KiB | 74,326 | 61,238 | 37,187 | 36,693 | 44,952 | 40,034 | 44,594 | 20,642 | 31,920 | 14,683 | 14,997 |
| 1 MiB | 6,305 | 5,866 | 4,445 | 4,419 | 7,042 | 2,698 | 3,933 | 4,008 | 4,355 | 1,979 | 1,955 |
| 100 open | 61,863 | 63,776 | 63,240 | 58,996 | 59,342 | 51,216 | 50,674 | 41,168 | 37,737 | 39,911 | 38,432 |
| 1000 open | 56,328 | 61,965 | 50,123 | 61,184 | 57,604 | 54,171 | 50,286 | 39,911 | 35,638 | 33,694 | 35,079 |

CPU µs per request:

| Warm | Rattle | Blood | C# | C# AOT | C17 | nginx | nginx x4 | Go | Node | Kestrel | Kestrel AOT |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 3 B | 13.3 | 12.7 | 10.8 | 10.3 | 26.9 | 15.7 | 17.0 | 37.8 | 22.7 | 39.8 | 42.7 |
| 64 KiB | 15.4 | 19.2 | 19.7 | 19.3 | 30.4 | 17.3 | 21.8 | 89.0 | 28.7 | 131.5 | 129.8 |
| 1 MiB | 226.1 | 247.2 | 299.8 | 298.5 | 185.5 | 358.5 | 378.6 | 421.9 | 228.3 | 1,277.1 | 1,297.7 |
| 100 open | 13.1 | 12.3 | 12.9 | 13.5 | 28.5 | 16.2 | 19.3 | 39.9 | 25.8 | 44.0 | 45.5 |
| 1000 open | 13.9 | 12.8 | 17.1 | 12.9 | 29.4 | 15.5 | 19.7 | 40.5 | 27.5 | 52.6 | 49.6 |

Lowest and highest ratio to one nginx process in the same round:

| | Rattle | Blood | C# | C# AOT | C17 |
|---|---:|---:|---:|---:|---:|
| 3 B, requests/s | 1.22 to 1.53 | 0.93 to 1.36 | 1.09 to 1.44 | 1.12 to 1.50 | 0.89 to 1.18 |
| 64 KiB, requests/s | 1.70 to 1.92 | 1.45 to 1.62 | 0.85 to 1.00 | 0.89 to 0.94 | 1.07 to 1.18 |
| 1 MiB, requests/s | 2.05 to 2.55 | 1.92 to 2.22 | 1.42 to 1.87 | 1.42 to 1.71 | 2.34 to 2.77 |
| 100 open, requests/s | 1.00 to 1.24 | 1.00 to 1.29 | 1.08 to 1.28 | 1.07 to 1.20 | 0.97 to 1.21 |
| 1000 open, requests/s | 0.91 to 1.15 | 1.00 to 1.32 | 0.89 to 1.07 | 1.04 to 1.23 | 1.01 to 1.16 |
| 3 B, CPU | 0.80 to 1.02 | 0.74 to 1.05 | 0.68 to 0.86 | 0.63 to 0.83 | 1.64 to 2.20 |
| 64 KiB, CPU | 0.84 to 0.98 | 1.05 to 1.18 | 1.02 to 1.24 | 1.09 to 1.15 | 1.66 to 1.86 |
| 1 MiB, CPU | 0.61 to 0.74 | 0.65 to 0.78 | 0.73 to 0.97 | 0.80 to 0.95 | 0.51 to 0.56 |
| 100 open, CPU | 0.79 to 0.97 | 0.74 to 0.96 | 0.77 to 0.89 | 0.81 to 0.89 | 1.74 to 2.19 |
| 1000 open, CPU | 0.80 to 1.09 | 0.70 to 0.94 | 0.94 to 1.15 | 0.76 to 0.91 | 1.72 to 2.07 |

Just after launch, requests per second:

| Cold | Rattle | Blood | C# | C# AOT | C17 | nginx | nginx x4 | Go | Node | Kestrel | Kestrel AOT |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 3 B | 76,379 | 57,915 | 32,431 | 60,979 | 60,235 | 51,983 | 55,363 | 41,075 | 37,787 | 20,461 | 36,782 |
| 64 KiB | 62,299 | 61,111 | 23,646 | 34,859 | 44,214 | 36,819 | 38,072 | 20,035 | 26,829 | 8,369 | 12,575 |
| 1 MiB | 6,515 | 6,740 | 4,237 | 4,753 | 6,859 | 3,187 | 4,164 | 4,472 | 3,227 | 1,620 | 1,979 |
| 100 open | 59,569 | 57,815 | 33,715 | 56,688 | 61,713 | 49,654 | 51,541 | 39,761 | 35,268 | 20,955 | 35,772 |
| 1000 open | 55,735 | 54,184 | 36,323 | 53,681 | 58,474 | 43,835 | 45,316 | 37,352 | 31,223 | 20,642 | 32,268 |

- **In every round of both runs:** Rattle and C# serve more small replies than one nginx process, and C# on less CPU. Rattle and Blood serve more at 64 KiB. All four serve more at 1 MiB, where Rattle, Blood, C17 and C# with Native AOT also use less CPU. With 100 open C# leads on both. With 1,000 open C# with Native AOT leads on both, Blood on CPU and C17 on throughput.
- **Small replies:** Blood served more in four rounds of five, and in every round last time. Rattle used less CPU in three.
- **64 KiB replies:** Rattle used 2% to 16% less CPU than nginx. It was level last time. Blood used 5% to 18% more and C# 2% to 24% more. C# served 5% less at the median, and up to 15% less.
- **1 MiB replies:** C17 used the least CPU. Rattle is level with Node there.
- **1,000 connections open:** C# without AOT is level with nginx on throughput and CPU, as it was two runs ago. It led in every round last time. Rattle led in four rounds of five.
- **C17** used 1.6 to 2.2 times the CPU of nginx on small replies and with connections open.
- **Just after launch:** Rattle, Blood, C17 and C# with Native AOT beat nginx in all three rounds on small replies and with 100 or 1,000 open.

## Measure the C17 port

[Issue 333](https://github.com/davidfowl/wirelab/issues/333) adds C17 as
an opt-in target of the four-sender runner. Prepare the other stores and
the pinned nginx and Go binaries as in [the build steps](active/#reproduce).
From the root, with env.sh loaded, run

```sh
src/c/build.sh
python tools/netns.py python -m bench.scale.run \
  --go-origin "$job/go-origin" --nginx "$job/nginx-build/objs/nginx" \
  --c17 src/c/bin/listener --server C17 --server nginx --server 'nginx x4' \
  --server 'C#' --server Blood --server Rattle > "$job/c17.csv"
```

The C fixture stores the initial PUT in memory and keeps those bytes
immutable while serving concurrent GETs. The listener uses eight workers
and the larger of 512 slots or the requested connections plus 24. As with
the other engines, the load generator verifies each complete response.
On kernels without the per-task children file the runner uses PPid from
each process status file and still requires the expected process count.

### Preliminary C17 comparison

[Three rounds](c17-partial.csv) at [2419650f](https://github.com/davidfowl/wirelab/commit/2419650f)
checked 2,130,000 measured GETs across five workloads on Linux x86-64.
Four senders kept four requests in flight even with 1,000 sockets open.
The Rattle bootstrap and verification shared the four-CPU quota. Native
Rattle was unavailable. These medians describe that run. They cannot
establish a language ranking or a result for #332.

| Server | 3 B GET/s | 64 KiB GET/s | 1 MiB GET/s | 100 open GET/s | 1,000 open GET/s | 1,000 open end PSS KiB |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| C17 | 38,258 | 30,880 | 3,860 | 40,137 | 32,461 | 143,318 |
| nginx | 28,015 | 47,799 | 1,774 | 21,430 | 28,179 | 3,305 |
| nginx ×4 | 51,852 | 41,701 | 1,787 | 23,372 | 30,087 | 8,897 |
| C# | 19,571 | 13,374 | 2,948 | 25,408 | 18,819 | 41,511 |
| Blood | 48,825 | 24,365 | 4,134 | 32,726 | 33,209 | 2,384 |

At 64 KiB C used 35.94 µs of server CPU per GET and one-process nginx
used 17.51. At 1 MiB the order reversed, with 207.56 and 385.95 µs.
The clearest cost to investigate is [session storage](../../docs/ARCHITECTURE.md#how-much-memory-does-a-c-connection-reserve).
With 1,000 connections the three C end PSS readings ranged from 143,314
to 143,318 KiB while throughput varied from 24,540 to 36,709 GET/s.

Use the command above with `--trials 3` and omit `--server Rattle` to
repeat this subset. The run used shared loopback because this host denied
network namespaces. Replay throughput, CPU, p99 latency and PSS with

```sh
python -m bench.scale.c17 bench/scale/c17-partial.csv --trials 3 --without-rattle
```

Without the last flag replay requires native Rattle in every round.
Repeat the full comparison on a quiet host before drawing conclusions.

### What does a quiet C socket retain?

[Four alternating rounds](c17-quiet.csv) compared
[2419650f](https://github.com/davidfowl/wirelab/commit/2419650f)
with [e3684a36](https://github.com/davidfowl/wirelab/commit/e3684a36).
Both used eight workers. Each sample warmed up with 20,000 GETs then
measured 40,000 more with three-byte replies and four senders. At 1,000
open sockets every sample made zero new connections during measurement.
The server builds shared the host with verification and compiler jobs.

| Open | End PSS KiB before → after | GET/s before → after | CPU µs/GET before → after | p99 µs before → after |
| ---: | ---: | ---: | ---: | ---: |
| 4 | 1,158.5 → 2,838 | 24,503.5 → 20,055 | 35.33 → 32.03 | 2,306 → 3,072 |
| 100 | 21,475.5 → 2,585 | 27,166 → 24,405 | 36.96 → 38.08 | 1,415 → 2,197 |
| 1,000 | 143,310 → 1,531.5 | 20,612 → 17,707.5 | 55.01 → 40.93 | 2,085 → 3,420 |

These are medians. At 1,000 open the [new listener](../../docs/ARCHITECTURE.md#how-much-memory-does-a-c-connection-reserve)
used under 1,600 KiB in all four rounds. It served more GETs per second
in the first two rounds and fewer in the last two. With four connections,
keeping up to eight spare sessions can cost more than keeping four live
ones. The memory saving depends on how many sockets can release their
buffers. This run tells us little about 1,000 simultaneous uploads.

An earlier C-only run was interrupted by another build replacing its
binary. Use distinct paths outside the build directories. Build once
in each checkout with `src/c/build.sh "$job/before"` or
`src/c/build.sh "$job/after"`, respectively. Then run from the current
checkout with the environment loaded.

```sh
python tools/netns.py python -m bench.scale.c17_pair "$job/before" "$job/after" > "$job/quiet.csv"
python -m bench.scale.c17_pair --replay bench/scale/c17-quiet.csv
```

The recorded run used shared loopback. Replay checks the workload,
the number of samples and the reversed order in even rounds.

### Does clearing fewer bytes help?

A [second alternating comparison](c17-reset.csv) used the same procedure
with [e3684a36](https://github.com/davidfowl/wirelab/commit/e3684a36)
as the baseline. At [7516801a](https://github.com/davidfowl/wirelab/commit/7516801a)
the connection clears the portion of the request area that the scanner
filled, plus its metadata. The rest started zeroed and stayed untouched.
A cached session starts the next head without a second clear.
Replay with `python -m bench.scale.c17_pair --replay bench/scale/c17-reset.csv`.

| Open | End PSS KiB before → after | GET/s before → after | CPU µs/GET before → after | p99 µs before → after |
| ---: | ---: | ---: | ---: | ---: |
| 4 | 2,542 → 2,727.5 | 30,817.5 → 22,738.5 | 25.63 → 30.94 | 1,420 → 3,248 |
| 100 | 2,869.5 → 2,087 | 22,440 → 28,394 | 38.43 → 26.01 | 2,225 → 1,286 |
| 1,000 | 1,527 → 1,589 | 17,556 → 24,651.5 | 37.46 → 31.31 | 2,904 → 2,307 |

The 1,000-socket median stayed below 1.6 MiB. Median throughput rose
with 100 and 1,000 sockets but fell with four. The same baseline varied
between the two comparisons. Repeat under controlled load before
attributing the changes in throughput or latency to the reset alone.

### Compare the redesigned C listener

[Three new rounds](c17-reuse.csv) at [21d8ba7e](https://github.com/davidfowl/wirelab/commit/21d8ba7e)
used the same five workloads and four senders as the preliminary run.
The C executable matched the one used for the reset comparison byte
for byte. C# and Blood were rebuilt from this checkout. The nginx
build stayed pinned. Each row below gives the medians at 1,000 open
connections with three-byte replies. All 15 samples made zero new
connections during measurement.

| Server | GET/s | CPU µs/GET | p99 µs | End PSS KiB |
| --- | ---: | ---: | ---: | ---: |
| C17 | 36,084 | 26.02 | 857 | 1,588 |
| nginx | 18,019 | 24.43 | 2,735 | 3,312 |
| nginx ×4 | 24,024 | 28.64 | 1,892 | 8,857 |
| C# | 15,220 | 61.11 | 3,635 | 52,965 |
| Blood | 40,259 | 14.08 | 847 | 2,372 |

C had the lowest median end PSS in this case. At 64 KiB it used
41.28 µs of CPU per GET against 20.11 for one-process nginx.
For 1 MiB replies the median trial p99 was 31.38 ms in C and
11.86 ms in C#. Compiler and verification jobs shared the four-CPU
quota, so these latency and throughput differences need a quiet repeat.
Native Rattle was still building.

Replay all five workloads with
`python -m bench.scale.c17 bench/scale/c17-reuse.csv --trials 3 --without-rattle`.
Use the preliminary capture command and give `--c17` its own binary path.

### What did we learn from nginx?

[Three rounds](c17-date.csv) after [caching Date per worker](../../src/c/README.md#buffered-connection-and-socket-checks)
at [f69a4cc3](https://github.com/davidfowl/wirelab/commit/f69a4cc3) used
four senders and the same scale command restricted to C17, nginx and nginx x4.
The table gives median GET/s and CPU µs per GET, in that order.

| Workload | C17 | nginx | nginx ×4 |
| --- | ---: | ---: | ---: |
| 3 B | 36,339 / 30.56 | 29,168 / 24.39 | 40,201 / 23.42 |
| 64 KiB | 31,429 / 38.45 | 38,551 / 19.76 | 28,307 / 37.63 |
| 1 MiB | 5,438 / 257.34 | 2,170 / 412.42 | 3,198 / 451.16 |
| 100 open | 36,296 / 33.90 | 16,977 / 25.65 | 19,830 / 40.05 |
| 1,000 open | 32,456 / 35.21 | 23,354 / 25.65 | 14,186 / 37.17 |

At 1,000 open connections C used 1,532 KiB end PSS against 3,334 for
single-process nginx, but its p99 was 1,602 µs against 1,405. That latency
ordering reversed from the previous run. Builds and verification shared
the same four CPUs. These runs cannot isolate the effect of the date cache.
At 64 KiB nginx again used about half the CPU. The harness explicitly
enables [nginx sendfile](https://github.com/nginx/nginx/blob/52f869bc2629281372a8cf5756881d467afec23b/src/os/unix/ngx_linux_sendfile_chain.c#L177-L202)
for its files. C serves immutable memory. nginx also reopens fewer
connections at four senders because the request quotas differ.

Replay just this comparison from the repository root.

```sh
python - <<'PY'
import csv
from bench.scale.c17 import summarize
with open("bench/scale/c17-date.csv") as f:
    for row in summarize(csv.DictReader(f), 3, ("C17", "nginx", "nginx x4")):
        print(*row)
PY
```

### How many workers help with four senders?

Use the [same executable](https://github.com/davidfowl/wirelab/commit/f7af8be7)
for each C pool. The adapter accepts `--scale PORT SLOTS [WORKERS]`.
The ordinary C17 entry keeps eight workers. C17 x1 and C17 x4 are opt-in.
They change only the worker count. Every C pool shares one epoll set and
has a separate acceptor. nginx x4 uses four worker processes. Equal counts
do not imply the same scheduling model.

```sh
src/c/build.sh "$PWD/src/c/bin/scale"
python -m bench.scale.run --go-origin "$GO_ORIGIN" --nginx "$NGINX" \
  --c17 src/c/bin/scale --trials 3 --server C17 --server 'C17 x1' \
  --server 'C17 x4' --server nginx --server 'nginx x4' > pools.csv
python -m bench.scale.c17 pools.csv --trials 3 --worker-comparison
```

The [worker check](../../src/c/tests/listener_checks.py) counts Linux tasks
after a successful PUT, including the acceptor and, under TSan, its helper.
Replay requires all five configurations on every workload in every round.

[Three rounds](c17-pools.csv) measured 2,130,000 GETs across 75 samples.
Each cell gives median GET/s and CPU µs per GET. Four senders ran throughout.
The build and verification jobs shared the four-CPU quota.

| Configuration | 3 B | 64 KiB | 1 MiB | 100 open | 1,000 open |
| --- | ---: | ---: | ---: | ---: | ---: |
| C17 ×1 | 59,939 / 9.62 | 19,113 / 33.88 | 3,520 / 260.14 | 48,531 / 11.05 | 61,170 / 8.78 |
| C17 ×4 | 68,373 / 17.04 | 36,513 / 34.04 | 6,339 / 213.89 | 56,073 / 20.74 | 39,629 / 22.78 |
| C17 ×8 (default) | 54,036 / 25.34 | 38,315 / 32.32 | 6,558 / 197.61 | 44,859 / 28.13 | 37,748 / 27.08 |
| nginx | 46,445 / 16.58 | 39,561 / 20.30 | 1,727 / 508.86 | 29,614 / 21.20 | 31,177 / 21.11 |
| nginx ×4 | 44,835 / 24.20 | 30,859 / 27.13 | 2,246 / 481.71 | 31,145 / 22.05 | 15,268 / 48.95 |

At 1,000 open connections no sample needed a new connection. One C worker
beat both nginx configurations on throughput and CPU per GET in each round.
Its median trial p99 was 321 µs and end PSS was 505 KiB, against 1,044 µs
and 3,321 KiB for single-process nginx. The same C worker managed less than
half the nginx throughput at 64 KiB. Eight workers helped with large replies
but spent more CPU on small ones. Keep the general default unchanged.
These results cover a memory store and four active senders. Repeat with the
intended handler and concurrency before choosing a pool size.

### Should a single worker collect more ready sockets?

The [nginx epoll loop](https://github.com/nginx/nginx/blob/52f869bc2629281372a8cf5756881d467afec23b/src/event/modules/ngx_epoll_module.c#L800-L843)
requests a list of events and dispatches them in turn. The upstream
[keepalive test](https://github.com/nginx/nginx-tests/blob/a4a6bbd1163ea0dc833ef5d22dcbe635c505833b/http_keepalive.t#L92-L97)
checks reuse limits. It does not measure event dispatch. We read both
sources and ran the WireLab workload. We did not run that upstream test.

Two local prototypes started from [ed40abb2](https://github.com/davidfowl/wirelab/commit/ed40abb2).
Both used one C worker. The paired runner started each binary through
a wrapper that appended `1` after the slot count, equivalent to C17 x1.
Four senders requested 3-byte replies. The native compiler build and
compatibility checks shared the four CPUs. Compare only within each run.

* [Batch](c17-batch.csv) collected up to 16 events per wait, keeping the
  generation and ownership checks on every event.
* [Level](c17-level.csv) collected one event, kept level-triggered
  notifications enabled and skipped the epoll modification when the
  socket was already waiting for reads and still needed reads.

Replay now reports the median of the within-round changes alongside the
separate build medians. For example, at 100 open connections the batch
prototype won three rounds with a median paired gain of 20.6%. Its
separate throughput median fell from 31,793 to 31,345 GET/s. A slow
round moved the two summaries in different directions. At four connections
it lost every round. At 1,000 it lost three. We kept one event per wait.

Keeping read notifications enabled initially looked promising. The
[six-round repeat](c17-level-repeat.csv) used the same two executables.
Each cell shows rounds with higher throughput, median paired throughput
change and median paired CPU time change per GET. Lower CPU time is better.

| Level vs original | 4 open | 100 open | 1,000 open |
| --- | ---: | ---: | ---: |
| First run | 4/4, +19.4%, −18.7% | 1/4, −12.7%, +11.8% | 3/4, +23.4%, −20.7% |
| Repeat | 2/6, −12.8%, +14.4% | 2/6, −18.9%, +8.3% | 2/6, −13.6%, +11.9% |

The gains did not repeat. Keep the same one-shot registration for all
worker counts. The changing load limits what we can infer about the
cost of an individual system call. Neither experiment measured nginx.

```sh
python -m bench.scale.c17_pair --replay bench/scale/c17-batch.csv
python -m bench.scale.c17_pair --replay bench/scale/c17-level.csv
python -m bench.scale.c17_pair --pairs 3 --replay bench/scale/c17-level-repeat.csv
```

### What do the C release protections cost?

**These trials cannot resolve a consistent cost.** Keep the
[release protections](../../src/c/core/release.sh) enabled. The
[timing probe](../../src/c/README.md#when-did-the-idle-clock-start)
is a separate question. Adding it left the release binaries byte-identical.

We compared the ordinary builds at [c1fe2e02](https://github.com/davidfowl/wirelab/commit/c1fe2e02)
and [75ada16b](https://github.com/davidfowl/wirelab/commit/75ada16b).
Their C core, echo handler and scale fixture sources match. GCC 14.2
built both with `src/c/build.sh "$job/server"` in separate directories.
The second requests libc
fortification, stack protection, stack clash protection, PIE, full RELRO
and a non-executable stack. This measures the combined flag change on
one toolchain. Some protections may already be defaults.

Four senders requested three-byte replies from one C worker. Each trial
warmed up with 20,000 GETs and measured 40,000. The [runner](c17_pair.py)
reversed launch order each round. Each cell below shows the median of
eight within-round percentage changes in GET/s and server CPU per GET,
respectively. Higher throughput and lower CPU are better.

| Comparison | 4 open | 100 open | 1,000 open |
| --- | ---: | ---: | ---: |
| [Hardened vs earlier](c17-hardening.csv) | −20.3%, +17.4% | +9.2%, −7.3% | +6.3%, −3.8% |
| [Repeat](c17-hardening-repeat.csv) | −0.4%, +1.8% | +2.5%, −2.4% | −15.8%, +23.7% |
| [Two copies of the hardened binary](c17-hardening-identical.csv) | +6.7%, −1.2% | +11.6%, −3.1% | −6.6%, +8.5% |

The 1,000-socket result changed sign. At 100 sockets even the identical
copies differed by more than either comparison. The control illustrates
run variation. It cannot bound that variation or establish zero overhead.

The Linux host had a four-CPU quota. The compiler bootstrap and repository
checks used CPUs 0 and 1. A separate .NET check shared the host during
the first comparison. For each binary we used a distinct executable
wrapper containing `exec taskset -c 3 /absolute/path/to/listener "$@" 1`.
We ran `taskset -c 2 python -m bench.scale.c17_pair --pairs 4 BEFORE AFTER`
with the wrapper paths. The last run used two copies checked with `cmp`.
Replay the summaries for 5,760,000 measured requests
with the following commands.

```sh
for run in hardening hardening-repeat hardening-identical; do
    python -m bench.scale.c17_pair --pairs 4 --replay "bench/scale/c17-$run.csv"
done
```

### Can one send replace two for fixed C replies?

The [nginx Linux output path](https://github.com/nginx/nginx/blob/52f869bc2629281372a8cf5756881d467afec23b/src/os/unix/ngx_linux_sendfile_chain.c#L87-L101)
collects memory buffers. WireLab serves a stored body from memory, while
nginx can use sendfile for the file. We tried [two iovecs](c17-sendmsg.patch)
for the already validated header and fixed body in a disposable C build.
A partial send advances the header first and then the body. The body
remains borrowed and charged in full while parked. Replies without a
pending body keep the single send.

[Five shuffled rounds](c17-sendmsg.csv), four senders. Each cell gives
median GET/s and server CPU µs/GET. On the short 3-byte workload nginx
varied from 36,594 to 74,805 GET/s. Treat this as a screen for further
work. The shorter warmup and CPU placement differ from the all-server run.

| Workload | Original, 8 workers | sendmsg, 8 | Original, 1 | sendmsg, 1 | nginx, 1 process |
| --- | ---: | ---: | ---: | ---: | ---: |
| 3 B | 55,283 / 20.45 | 34,080 / 27.08 | 106,315 / 5.67 | 92,481 / 6.29 | 64,084 / 14.71 |
| 1,000 open | 55,516 / 19.34 | 57,838 / 20.18 | 77,250 / 7.96 | 76,991 / 8.42 | 44,779 / 17.86 |
| 64 KiB | 43,916 / 25.19 | 30,129 / 32.38 | 44,358 / 19.15 | 40,309 / 20.26 | 55,091 / 14.83 |
| 1 MiB | 8,003 / 152.38 | 6,898 / 180.90 | 5,837 / 156.43 | 3,617 / 247.47 | 2,845 / 334.05 |

Keep the original writes. No row saved median CPU with sendmsg. For 3 B
and eight workers the median p99 rose from 444 to 1,378 µs, while end PSS
fell from 2,616 to 2,404 KiB. PSS includes shared pages proportionally and
does not measure allocations. One worker had lower CPU on small replies,
but gave up throughput at 1 MiB. Try reducing worker handoffs while keeping
the pool available for blocking handlers. No sustained-load claim.

GCC 14.2, Go 1.27.5, nginx 1.31.12, Linux x86-64. The client and servers
shared CPUs 1–3, with a compiler bootstrap on CPU 0. The host denied
network namespaces, so these ran alone on the loopback ports. Replay
also checks all 100 rows and reports p99 and end PSS.

```sh
python -m bench.scale.c17_trial --replay bench/scale/c17-sendmsg.csv
job=$(mktemp -d)
git archive 96d0c4e7 src/c | tar -x -C "$job"
"$job/src/c/build.sh" "$job/before"
(cd "$job" && git apply --unidiff-zero) < bench/scale/c17-sendmsg.patch
"$job/src/c/build.sh" "$job/after"
taskset -c 1-3 python tools/netns.py python -m bench.scale.c17_trial \
    --run "$job/before" "$job/after" "$WIRELAB_NGINX" > "$job/run.csv"
```

### All servers at c4aa66c7, with C17's new reply ending

A [run in CI](../../docs/guide.md#benchmarks-in-ci) on 1 January 2027 ([trials](ci-c4aa66c7/)), on three machines with four CPUs each: two with an Intel Xeon 6975P-C and one with an AMD EPYC 9V74. Since [the last one](#all-servers-at-fb565d2a-after-the-change-to-how-a-reply-ends) C17 also [resets a reply it gives up on](../../spec/TEARDOWN.md#what-if-we-give-up-on-a-reply). C# times exactly when a full server may announce a last reply, which this benchmark never reaches, because it leaves slots free. Blood and Rattle are the same as last time.

**These are faster machines than last time**, so most medians below are higher. Compare them with other runs only for the same processor.

- **C17's change shows no clear cost.** Median CPU per request over five rounds, in all earlier runs on each processor, and now:

| µs, C17 | 6975P-C | 9V74 |
|---|---:|---:|
| 3 B | 11.8 to 12.5, now 12.0 and 12.2 | 21.3 to 22.1, now 21.5 |
| 100 open | 12.5 to 13.4, now 12.9 twice | 21.8 to 22.4, now 22.0 |
| 1,000 open | 12.2 to 13.0, now 12.5 and 12.6 | 21.3 to 21.9, now 22.1 |
| browser | 15.5 to 16.0, now 15.7 and 16.0 | 24.7 to 25.4, now 25.5 |

  The two readings above the earlier range are less than 1% over it.
- **C# on the processors it was not measured on last time** stays within 1% of earlier runs too: 10.8 µs at 3 bytes and 11.4 with 100 open on the EPYC 9V74, after 10.8 to 11.1 and 11.1 to 11.3. Last time we could not rule out a small cost on the EPYC 7763. That processor did not come up, so the question stays open there.
- **Up to 1,000 open connections and with a browser's headers** Rattle, Blood and C# beat one nginx process on throughput and on CPU in every round on all three machines, as before.
- **At 64 KiB** Rattle, Blood and C17 served more than nginx in every round. C# was about level, at 0.93 to 1.16 times. Only C# on the EPYC needed less CPU than nginx in most rounds. Blood needed 10% to 29% more.
- **At 1 MiB from memory** all of ours served 1.33 to 1.83 times as much as nginx on the EPYC 9V74, C17 for about the same CPU and the others for up to 22% more. On the Intel machines Rattle, Blood and C17 were about level on throughput, at 0.88 to 1.11 times, and C# 14% to 24% behind, for 1.5 to 2.2 times nginx's CPU.
- **C17 needs more CPU than nginx** for small replies: 1.25 to 1.50 times on the Intel machines and 1.02 to 1.24 times on the EPYC.
- **Over all sixteen runs** on 48 machines all of ours served more 3-byte replies than one nginx process in all 240 rounds.

For the figures just after launch, run `python3 -B -m bench.scale.summary bench/scale/ci-c4aa66c7/machine-*`.

#### Warmed up: Requests per second, median

| | Rattle | Blood | C# | C# AOT | C17 | nginx | nginx x4 | Go | Node | Kestrel | Kestrel AOT |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 3 B | 202,965 | 142,642 | 157,396 | 170,692 | 137,742 | 113,191 | 116,759 | 90,703 | 92,053 | 83,710 | 79,359 |
| 64 KiB | 105,175 | 96,321 | 68,553 | 69,875 | 77,826 | 68,877 | 81,543 | 33,412 | 56,303 | 24,223 | 23,657 |
| 1 MiB | 9,792 | 9,623 | 7,909 | 7,904 | 9,363 | 9,418 | 11,301 | 6,225 | 6,642 | 2,664 | 2,635 |
| 100 open | 128,857 | 141,088 | 136,647 | 144,776 | 136,180 | 113,395 | 95,267 | 84,395 | 88,653 | 77,973 | 74,316 |
| 1000 open | 132,099 | 135,740 | 126,935 | 128,539 | 139,993 | 103,950 | 91,800 | 81,443 | 87,280 | 64,133 | 65,836 |
| browser | 159,295 | 106,254 | 143,825 | 126,088 | 114,718 | 91,612 | 103,291 | 77,905 | 71,629 | 81,674 | 75,878 |

Against one nginx process in the same round. Lowest to highest ratio, and in how many rounds ours was better:

| | Rattle | Blood | C# | C# AOT | C17 |
|---|---|---|---|---|---|
| 3 B | 1.76 to 2.11, ahead | 1.23 to 1.53, ahead | 1.35 to 1.87, ahead | 1.49 to 1.93, ahead | 1.19 to 1.59, ahead |
| 64 KiB | 1.41 to 1.70, ahead | 1.26 to 1.50, ahead | 0.93 to 1.16, 8 of 15 | 0.96 to 1.15, 12 of 15 | 1.08 to 1.34, ahead |
| 1 MiB | 0.93 to 1.77, 12 of 15 | 0.89 to 1.83, 12 of 15 | 0.76 to 1.43, 5 of 15 | 0.75 to 1.42, 5 of 15 | 0.88 to 1.75, 8 of 15 |
| 100 open | 1.12 to 1.53, ahead | 1.24 to 1.47, ahead | 1.18 to 1.83, ahead | 1.23 to 1.73, ahead | 1.19 to 1.50, ahead |
| 1000 open | 1.25 to 1.70, ahead | 1.24 to 1.64, ahead | 1.15 to 1.67, ahead | 1.20 to 1.59, ahead | 1.27 to 1.68, ahead |
| browser | 1.70 to 2.00, ahead | 1.14 to 1.45, ahead | 1.55 to 2.02, ahead | 1.34 to 1.68, ahead | 1.22 to 1.61, ahead |

#### Warmed up: CPU µs per request, median

| | Rattle | Blood | C# | C# AOT | C17 | nginx | nginx x4 | Go | Node | Kestrel | Kestrel AOT |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 3 B | 7.6 | 6.9 | 6.0 | 5.8 | 12.3 | 8.7 | 11.6 | 20.4 | 10.9 | 25.9 | 28.3 |
| 64 KiB | 15.1 | 16.6 | 14.7 | 14.5 | 19.7 | 14.2 | 16.9 | 62.7 | 17.8 | 104.0 | 106.2 |
| 1 MiB | 168.3 | 174.4 | 199.2 | 195.4 | 169.6 | 105.0 | 104.0 | 339.1 | 151.8 | 1,136.0 | 1,143.0 |
| 100 open | 8.2 | 7.0 | 6.9 | 6.6 | 12.9 | 8.7 | 13.5 | 22.3 | 11.3 | 27.9 | 29.5 |
| 1000 open | 7.4 | 7.2 | 7.4 | 7.2 | 12.7 | 9.6 | 13.9 | 22.4 | 11.6 | 33.7 | 32.8 |
| browser | 10.1 | 9.4 | 7.0 | 8.0 | 16.0 | 10.8 | 13.3 | 26.0 | 14.0 | 27.3 | 29.2 |

Against one nginx process in the same round. Lowest to highest ratio, and in how many rounds ours was better:

| | Rattle | Blood | C# | C# AOT | C17 |
|---|---|---|---|---|---|
| 3 B | 0.71 to 0.88, ahead | 0.66 to 0.81, ahead | 0.53 to 0.70, ahead | 0.53 to 0.67, ahead | 1.06 to 1.46, behind |
| 64 KiB | 0.95 to 1.17, 3 of 15 | 1.10 to 1.29, behind | 0.88 to 1.09, 4 of 15 | 0.89 to 1.06, 6 of 15 | 1.27 to 1.49, behind |
| 1 MiB | 1.03 to 1.86, behind | 1.00 to 1.93, behind | 1.11 to 2.22, behind | 1.13 to 2.16, behind | 0.97 to 1.86, 2 of 15 |
| 100 open | 0.72 to 0.95, ahead | 0.68 to 0.80, ahead | 0.55 to 0.83, ahead | 0.58 to 0.77, ahead | 1.14 to 1.50, behind |
| 1000 open | 0.60 to 0.79, ahead | 0.61 to 0.80, ahead | 0.60 to 0.81, ahead | 0.63 to 0.78, ahead | 1.02 to 1.40, behind |
| browser | 0.76 to 0.96, ahead | 0.70 to 0.88, ahead | 0.50 to 0.66, ahead | 0.60 to 0.76, ahead | 1.10 to 1.50, behind |

### All servers at fb565d2a, after the change to how a reply ends

A [run in CI](../../docs/guide.md#benchmarks-in-ci) on 1 January 2027 ([trials](ci-fb565d2a/)), on three machines with four CPUs each: two with an AMD EPYC 7763 and one with an Intel Xeon 6975P-C. Since [the last one](#all-servers-at-d2e3bd47-with-the-reset-in-every-blood-program) C# and native Rattle [note when a reply's last byte has gone out](../../spec/TEARDOWN.md#what-if-we-give-up-on-a-reply), which touches every reply. The Blood and C17 servers measured here are the same as last time.

**Two of the three machines are slower ones**, so the medians below are lower than last time for every server. Compare them with other runs only for the same processor.

- **C# may cost a little more on the EPYC 7763, and we can't tell.** Median CPU per request over five rounds, in all earlier runs on each processor, and now:

| µs, C# | 6975P-C | 7763 |
|---|---:|---:|
| 3 B | 5.9 to 6.0, now 5.9 | 15.5 to 16.0, now 16.0 and 16.1 |
| 100 open | 6.6 to 7.0, now 6.8 | 15.4 to 16.1, now 15.8 and 16.2 |
| 1,000 open | 6.7 to 7.5, now 7.1 | 14.9 to 16.7, now 16.1 and 18.4 |
| browser | 6.9 to 7.0, now 6.9 | 15.8 to 16.7, now 16.3 and 16.4 |

- **Side by side it did not show.** We ran C# from before and after the change in turn, ten times each, on a shared Xeon at 2.1 GHz. Median CPU went up 4.6% at 3 bytes, 1.6% with 100 open and 2.5% at 64 KiB, and down 5.0% with 1,000 open. The ranges overlap every time, so this could have missed a cost of a few percent. We kept only these medians and did not repeat it: a reply that is cut must not look complete, whatever that costs.
- **Rattle shows no cost.** On the EPYC 7763 it needed 24.7 and 24.1 µs at 3 bytes, where earlier native runs took 24.5 to 25.6, and 29.2 and 28.8 µs with a browser's headers, after 29.2 to 29.8.
- **Up to 1,000 open connections and with a browser's headers** Rattle, Blood and C# beat one nginx process on throughput and on CPU in every round on all three machines, as before.
- **At 64 KiB** Rattle, Blood and C17 served more than nginx in every round. C# served 1.30 to 1.53 times as much on the AMD machines and 1% to 4% less on the Intel one. For CPU C# and Rattle beat nginx on both AMD machines, and Blood needed from 12% less to 5% more. On the Intel one C# needed 4% to 7% more, Rattle from 2% less to 11% more and Blood 11% to 19% more.
- **At 1 MiB from memory** the processor decides. On the EPYC 7763 Blood, C# and C17 served 1.52 to 2.26 times as much as nginx, and native Rattle 1.02 to 1.21 times for 2.1 to 2.5 times the CPU, for [a reason we know](#why-is-native-rattle-slow-on-one-processor). On the Intel one all of ours served 10% to 28% less, for 1.8 to 2.2 times the CPU. They needed 6% to 11% more CPU there than in any earlier run on that processor. That holds for Blood and C17 too, whose code did not change, so we put it down to the machine.
- **C17 needs more CPU than nginx** for small replies on the Intel machine, 1.37 to 1.53 times, and 0.81 to 1.09 times on the EPYC 7763.
- **Over all fifteen runs** on 45 machines all of ours served more 3-byte replies than one nginx process in all 225 rounds.

For the figures just after launch, run `python3 -B -m bench.scale.summary bench/scale/ci-fb565d2a/machine-*`.

#### Warmed up: Requests per second, median

| | Rattle | Blood | C# | C# AOT | C17 | nginx | nginx x4 | Go | Node | Kestrel | Kestrel AOT |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 3 B | 60,886 | 47,092 | 61,024 | 66,532 | 52,047 | 28,257 | 34,340 | 31,760 | 25,607 | 29,376 | 26,354 |
| 64 KiB | 41,492 | 37,040 | 30,820 | 30,931 | 33,952 | 21,502 | 28,065 | 16,363 | 19,587 | 14,599 | 13,885 |
| 1 MiB | 3,668 | 6,970 | 5,534 | 5,423 | 6,828 | 3,378 | 6,483 | 3,696 | 4,080 | 2,428 | 2,363 |
| 100 open | 49,862 | 47,181 | 64,135 | 62,867 | 53,753 | 28,692 | 31,397 | 31,161 | 29,176 | 27,655 | 25,140 |
| 1000 open | 56,286 | 54,478 | 63,992 | 61,212 | 55,454 | 31,552 | 30,807 | 30,220 | 25,464 | 23,722 | 21,779 |
| browser | 53,021 | 36,863 | 62,604 | 43,030 | 46,732 | 26,299 | 32,976 | 28,662 | 22,765 | 28,243 | 25,387 |

Against one nginx process in the same round. Lowest to highest ratio, and in how many rounds ours was better:

| | Rattle | Blood | C# | C# AOT | C17 |
|---|---|---|---|---|---|
| 3 B | 1.62 to 2.33, ahead | 1.24 to 1.80, ahead | 1.32 to 2.44, ahead | 1.49 to 2.54, ahead | 1.21 to 1.97, ahead |
| 64 KiB | 1.42 to 2.08, ahead | 1.31 to 1.88, ahead | 0.96 to 1.53, 10 of 15 | 0.98 to 1.61, 10 of 15 | 1.06 to 1.68, ahead |
| 1 MiB | 0.83 to 1.21, 10 of 15 | 0.85 to 2.26, 10 of 15 | 0.74 to 1.76, 10 of 15 | 0.72 to 1.80, 10 of 15 | 0.81 to 2.19, 10 of 15 |
| 100 open | 1.09 to 1.91, ahead | 1.21 to 1.86, ahead | 1.15 to 2.57, ahead | 1.20 to 2.44, ahead | 1.16 to 2.11, ahead |
| 1000 open | 1.26 to 2.04, ahead | 1.23 to 1.93, ahead | 1.18 to 2.34, ahead | 1.16 to 2.23, ahead | 1.28 to 2.03, ahead |
| browser | 1.71 to 2.35, ahead | 1.15 to 1.55, ahead | 1.54 to 2.71, ahead | 1.36 to 1.85, ahead | 1.24 to 2.06, ahead |

#### Warmed up: CPU µs per request, median

| | Rattle | Blood | C# | C# AOT | C17 | nginx | nginx x4 | Go | Node | Kestrel | Kestrel AOT |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 3 B | 24.1 | 21.4 | 15.9 | 15.2 | 31.9 | 35.3 | 44.4 | 60.2 | 39.1 | 62.8 | 73.9 |
| 64 KiB | 39.4 | 43.7 | 32.9 | 32.9 | 48.9 | 46.4 | 55.4 | 132.2 | 51.1 | 146.6 | 155.3 |
| 1 MiB | 711.7 | 272.1 | 299.0 | 302.9 | 258.4 | 295.9 | 252.7 | 657.9 | 246.8 | 1,206.2 | 1,224.9 |
| 100 open | 22.1 | 21.4 | 15.7 | 16.0 | 31.8 | 34.8 | 47.1 | 62.4 | 34.3 | 65.3 | 74.5 |
| 1000 open | 18.1 | 18.5 | 16.1 | 16.4 | 31.5 | 31.7 | 48.4 | 63.5 | 39.4 | 74.2 | 83.8 |
| browser | 28.8 | 27.4 | 16.3 | 23.6 | 37.3 | 37.9 | 47.6 | 69.7 | 44.0 | 66.9 | 76.3 |

Against one nginx process in the same round. Lowest to highest ratio, and in how many rounds ours was better:

| | Rattle | Blood | C# | C# AOT | C17 |
|---|---|---|---|---|---|
| 3 B | 0.63 to 0.92, ahead | 0.56 to 0.80, ahead | 0.41 to 0.71, ahead | 0.40 to 0.67, ahead | 0.83 to 1.42, 10 of 15 |
| 64 KiB | 0.79 to 1.11, 11 of 15 | 0.88 to 1.19, 9 of 15 | 0.67 to 1.07, 10 of 15 | 0.63 to 1.05, 10 of 15 | 1.00 to 1.41, 1 of 15 |
| 1 MiB | 1.86 to 2.54, behind | 0.84 to 2.02, 9 of 15 | 0.95 to 2.18, 5 of 15 | 0.92 to 2.18, 4 of 15 | 0.80 to 1.97, 10 of 15 |
| 100 open | 0.58 to 0.97, ahead | 0.54 to 0.82, ahead | 0.39 to 0.82, ahead | 0.41 to 0.79, ahead | 0.81 to 1.53, 10 of 15 |
| 1000 open | 0.50 to 0.79, ahead | 0.52 to 0.80, ahead | 0.44 to 0.80, ahead | 0.45 to 0.80, ahead | 0.86 to 1.41, 8 of 15 |
| browser | 0.66 to 0.94, ahead | 0.65 to 0.87, ahead | 0.37 to 0.65, ahead | 0.55 to 0.75, ahead | 0.85 to 1.49, 8 of 15 |

### All servers at d2e3bd47, with the reset in every Blood program

A [run in CI](../../docs/guide.md#benchmarks-in-ci) on 31 December 2026 ([trials](ci-d2e3bd47/)), on three machines with four CPUs each: an Intel Xeon 6975P-C, an AMD EPYC 7763 and an AMD EPYC 9V74. Since [the last one](#all-servers-at-603fbe4d-after-the-tenth-candidate) one thing changed in the servers: every Blood program now [says how to end a reply that its client stopped reading](https://github.com/davidfowl/wirelab/commit/bec336e1), and the one here resets it. Our benchmark had not covered that before.

**The machines differ more than the servers.** The medians below mix a fast processor with a slow one, so compare them with other runs only for the same processor.

- **The reset costs Blood nothing that we can see.** Median CPU per request over five rounds, in the last runs on each processor, and now:

| µs, Blood | 6975P-C | 7763 | 9V74 |
|---|---:|---:|---:|
| 3 B | 6.8, 6.9, now 6.9 | 21.3, 21.4, now 21.3 | 13.3, 13.6, now 13.5 |
| browser | 9.2, 9.4, now 9.3 | 27.9, 27.7, now 27.7 | 16.7, 16.6, now 16.8 |
| 1,000 open | 7.0, 7.4, now 7.1 | 20.3, 20.8, now 20.8 | 12.8, 12.7, now 13.1 |

- **Up to 1,000 open connections and with a browser's headers** Rattle, Blood and C# beat one nginx process on throughput and on CPU in every round on all three machines, as before.
- **At 64 KiB** Rattle, Blood and C17 served more than nginx in every round. C# served more on both AMD machines and 1% to 4% less on the Intel one. For CPU all of ours but C17 beat nginx on the EPYC 7763. On the other two C# needed from 15% less to 6% more, Rattle from 1% less to 9% more and Blood 10% to 24% more.
- **At 1 MiB from memory** the processor decides. On the EPYC 9V74 all of ours served 1.36 to 1.83 times as much as nginx. On the Intel one they served 1% to 30% less, for 1.7 to 2.5 times the CPU. On the EPYC 7763 Blood, C# and C17 served 1.48 to 2.25 times as much, and native Rattle about the same for 2.2 to 2.7 times the CPU, for [a reason we know](#why-is-native-rattle-slow-on-one-processor).
- **C17 needs more CPU than nginx** for small replies on two of the machines, 1.07 to 1.51 times, and 0.84 to 1.07 times on the EPYC 7763.
- **Over all fourteen runs** on 42 machines all of ours served more 3-byte replies than one nginx process in all 210 rounds.

For the figures just after launch, run `python3 -B -m bench.scale.summary bench/scale/ci-d2e3bd47/machine-*`.

#### Warmed up: Requests per second, median

| | Rattle | Blood | C# | C# AOT | C17 | nginx | nginx x4 | Go | Node | Kestrel | Kestrel AOT |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 3 B | 99,915 | 74,131 | 91,205 | 90,559 | 77,796 | 51,321 | 54,607 | 50,408 | 51,245 | 48,116 | 42,240 |
| 64 KiB | 58,526 | 54,728 | 43,532 | 40,735 | 48,191 | 37,328 | 42,161 | 24,112 | 29,116 | 19,855 | 18,616 |
| 1 MiB | 8,742 | 8,772 | 7,025 | 6,972 | 8,512 | 5,039 | 8,632 | 4,768 | 4,661 | 2,558 | 2,583 |
| 100 open | 79,044 | 74,089 | 89,675 | 88,045 | 79,672 | 53,464 | 49,622 | 48,929 | 48,517 | 44,110 | 40,478 |
| 1000 open | 82,543 | 76,503 | 88,147 | 85,783 | 82,495 | 54,173 | 49,098 | 46,869 | 42,707 | 39,800 | 35,682 |
| browser | 83,921 | 59,850 | 87,697 | 72,282 | 70,575 | 46,036 | 53,071 | 45,277 | 39,309 | 46,571 | 40,076 |

Against one nginx process in the same round. Lowest to highest ratio, and in how many rounds ours was better:

| | Rattle | Blood | C# | C# AOT | C17 |
|---|---|---|---|---|---|
| 3 B | 1.71 to 2.20, ahead | 1.24 to 1.80, ahead | 1.33 to 2.38, ahead | 1.53 to 2.60, ahead | 1.21 to 1.95, ahead |
| 64 KiB | 1.50 to 1.94, ahead | 1.32 to 1.80, ahead | 0.96 to 1.46, 10 of 15 | 0.96 to 1.51, 9 of 15 | 1.11 to 1.56, ahead |
| 1 MiB | 0.85 to 1.77, 9 of 15 | 0.81 to 2.24, 10 of 15 | 0.70 to 1.84, 10 of 15 | 0.68 to 1.81, 10 of 15 | 0.80 to 2.25, 10 of 15 |
| 100 open | 1.12 to 1.82, ahead | 1.21 to 1.77, ahead | 1.21 to 2.41, ahead | 1.19 to 2.45, ahead | 1.17 to 2.02, ahead |
| 1000 open | 1.23 to 2.07, ahead | 1.24 to 1.95, ahead | 1.25 to 2.39, ahead | 1.23 to 2.46, ahead | 1.28 to 2.09, ahead |
| browser | 1.69 to 2.09, ahead | 1.15 to 1.46, ahead | 1.56 to 2.58, ahead | 1.35 to 1.73, ahead | 1.24 to 1.88, ahead |

#### Warmed up: CPU µs per request, median

| | Rattle | Blood | C# | C# AOT | C17 | nginx | nginx x4 | Go | Node | Kestrel | Kestrel AOT |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 3 B | 14.9 | 13.5 | 10.9 | 11.1 | 21.6 | 19.4 | 27.0 | 36.6 | 19.6 | 41.6 | 48.4 |
| 64 KiB | 27.3 | 30.3 | 23.3 | 24.9 | 34.6 | 26.7 | 35.5 | 87.2 | 34.4 | 113.6 | 121.2 |
| 1 MiB | 213.0 | 206.7 | 228.6 | 231.5 | 200.4 | 198.4 | 187.4 | 487.7 | 214.8 | 1,165.7 | 1,169.2 |
| 100 open | 13.8 | 13.6 | 11.2 | 11.4 | 21.9 | 18.7 | 29.5 | 38.5 | 20.6 | 43.9 | 49.6 |
| 1000 open | 12.2 | 13.1 | 11.3 | 11.8 | 21.5 | 18.4 | 29.7 | 39.9 | 23.6 | 49.0 | 55.3 |
| browser | 17.9 | 16.8 | 11.6 | 14.0 | 25.4 | 21.7 | 29.4 | 42.8 | 25.5 | 43.0 | 51.9 |

Against one nginx process in the same round. Lowest to highest ratio, and in how many rounds ours was better:

| | Rattle | Blood | C# | C# AOT | C17 |
|---|---|---|---|---|---|
| 3 B | 0.66 to 0.89, ahead | 0.56 to 0.81, ahead | 0.41 to 0.70, ahead | 0.39 to 0.66, ahead | 0.86 to 1.41, 5 of 15 |
| 64 KiB | 0.84 to 1.09, 6 of 15 | 0.92 to 1.24, 5 of 15 | 0.69 to 1.06, 10 of 15 | 0.67 to 1.06, 8 of 15 | 1.05 to 1.40, behind |
| 1 MiB | 1.06 to 2.68, behind | 0.83 to 2.29, 5 of 15 | 0.90 to 2.53, 3 of 15 | 0.91 to 2.41, 3 of 15 | 0.77 to 2.12, 6 of 15 |
| 100 open | 0.60 to 0.95, ahead | 0.57 to 0.82, ahead | 0.41 to 0.78, ahead | 0.41 to 0.79, ahead | 0.86 to 1.51, 5 of 15 |
| 1000 open | 0.49 to 0.81, ahead | 0.52 to 0.80, ahead | 0.42 to 0.76, ahead | 0.41 to 0.76, ahead | 0.84 to 1.41, 4 of 15 |
| browser | 0.73 to 0.94, ahead | 0.69 to 0.88, ahead | 0.39 to 0.65, ahead | 0.59 to 0.76, ahead | 0.95 to 1.50, 4 of 15 |

### All servers at 603fbe4d, after the tenth candidate

A [run in CI](../../docs/guide.md#benchmarks-in-ci) on 31 December 2026 ([trials](ci-603fbe4d/)), on two machines with an AMD EPYC 9V74 and one with an Intel Xeon Platinum 8573C, with four CPUs each. Since [the last one](#all-servers-at-1b9c934e-the-sixth-release-candidate) one thing changed in the servers: Blood can [reset a reply that its client stopped reading](https://github.com/davidfowl/wirelab/commit/fcf922e4), when the program around it asks for that. No program here does. The servers are those of the tenth release candidate, b9923a21.

- **Nothing changed that we can see.** Median CPU per request over five rounds on the EPYC 9V74, at f1bed81e, c82c42b1, 75667cb5, and now on both machines. The first did not send a browser's headers:

| µs | nginx | Rattle | Blood | C# | C17 |
|---|---:|---:|---:|---:|---:|
| 3 B | 19.4, 19.1, 19.9, 19.7, 19.9 | 15.0, 14.4, 14.8, 14.5, 14.7 | 13.5, 13.4, 13.6, 13.4, 13.6 | 10.8, 10.9, 11.1, 10.9, 11.0 | 21.6, 21.5, 21.9, 21.3, 22.1 |
| browser | –, 22.2, 22.0, 21.6, 22.1 | –, 17.6, 17.8, 17.4, 17.6 | –, 16.6, 16.9, 16.7, 16.6 | –, 11.6, 11.9, 11.6, 11.7 | –, 25.2, 25.4, 24.7, 25.4 |
| 1,000 open | 19.3, 19.5, 20.5, 20.2, 19.5 | 12.5, 12.3, 13.3, 12.7, 12.7 | 13.1, 12.8, 12.8, 12.8, 12.7 | 11.6, 12.1, 13.3, 12.5, 12.8 | 21.3, 21.5, 21.9, 21.3, 21.9 |

- **Up to 1,000 open connections and with a browser's headers** Rattle, Blood and C# beat one nginx process on throughput and on CPU in every round on all three machines, as before.
- **At 64 KiB** Rattle, Blood and C17 served more than nginx in every round. C# served 0.87 to 1.14 times as much. For CPU C# needed from 11% less to 17% more than nginx, Rattle from 2% less to 18% more, Blood 8% to 26% more and C17 24% to 42% more.
- **At 1 MiB from memory** Rattle, Blood and C17 served more than nginx in every round, by 8% to 80%. C# served more on both AMD machines and 4% to 8% less on the Intel one. For CPU Rattle and Blood needed 2% to 17% more than nginx on AMD and 30% to 41% more on Intel. C# needed 13% to 29% and 58% to 65% more.
- **C17 needs more CPU than nginx** in every round, 1.02 to 1.45 times for small replies.
- **Over all thirteen runs** on 39 machines all of ours served more 3-byte replies than one nginx process in all 195 rounds.

For the figures just after launch, run `python3 -B -m bench.scale.summary bench/scale/ci-603fbe4d/machine-*`.

#### Warmed up: Requests per second, median

| | Rattle | Blood | C# | C# AOT | C17 | nginx | nginx x4 | Go | Node | Kestrel | Kestrel AOT |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 3 B | 103,069 | 75,579 | 90,290 | 90,962 | 79,048 | 51,490 | 56,181 | 51,112 | 48,368 | 51,196 | 44,497 |
| 64 KiB | 59,406 | 54,350 | 42,542 | 41,561 | 48,143 | 39,323 | 42,820 | 23,864 | 27,197 | 19,572 | 18,526 |
| 1 MiB | 8,700 | 8,865 | 6,949 | 6,941 | 8,668 | 5,278 | 8,454 | 4,767 | 5,049 | 2,805 | 2,859 |
| 100 open | 78,857 | 73,184 | 89,666 | 88,580 | 80,372 | 53,399 | 49,597 | 50,562 | 46,033 | 46,801 | 42,785 |
| 1000 open | 82,948 | 80,160 | 81,217 | 81,819 | 81,984 | 51,156 | 47,248 | 46,634 | 42,330 | 39,301 | 36,616 |
| browser | 88,692 | 61,275 | 87,754 | 71,794 | 70,850 | 46,167 | 53,611 | 45,516 | 38,566 | 48,674 | 42,109 |

Against one nginx process in the same round. Lowest to highest ratio, and in how many rounds ours was better:

| | Rattle | Blood | C# | C# AOT | C17 |
|---|---|---|---|---|---|
| 3 B | 1.50 to 2.06, ahead | 1.20 to 1.52, ahead | 1.39 to 1.84, ahead | 1.51 to 1.82, ahead | 1.15 to 1.58, ahead |
| 64 KiB | 1.29 to 1.65, ahead | 1.31 to 1.51, ahead | 0.87 to 1.14, 12 of 15 | 0.92 to 1.12, 9 of 15 | 1.01 to 1.31, ahead |
| 1 MiB | 1.17 to 1.77, ahead | 1.13 to 1.80, ahead | 0.92 to 1.40, 10 of 15 | 0.93 to 1.41, 10 of 15 | 1.08 to 1.71, ahead |
| 100 open | 1.25 to 1.60, ahead | 1.19 to 1.51, ahead | 1.31 to 1.84, ahead | 1.40 to 1.85, ahead | 1.22 to 1.68, ahead |
| 1000 open | 1.25 to 1.70, ahead | 1.19 to 1.71, ahead | 1.24 to 1.72, ahead | 1.25 to 1.67, ahead | 1.20 to 1.67, ahead |
| browser | 1.54 to 1.98, ahead | 1.08 to 1.47, ahead | 1.49 to 2.03, ahead | 1.33 to 1.66, ahead | 1.29 to 1.63, ahead |

#### Warmed up: CPU µs per request, median

| | Rattle | Blood | C# | C# AOT | C17 | nginx | nginx x4 | Go | Node | Kestrel | Kestrel AOT |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 3 B | 14.4 | 13.3 | 10.9 | 11.1 | 21.3 | 19.3 | 26.7 | 34.8 | 20.6 | 37.3 | 42.5 |
| 64 KiB | 27.3 | 30.2 | 23.9 | 24.4 | 33.8 | 25.4 | 34.6 | 86.3 | 36.8 | 113.0 | 121.5 |
| 1 MiB | 209.3 | 203.4 | 230.5 | 227.7 | 194.6 | 189.4 | 183.9 | 476.9 | 199.2 | 1,018.9 | 1,019.9 |
| 100 open | 13.8 | 13.7 | 11.2 | 11.3 | 21.8 | 18.7 | 28.6 | 36.0 | 21.7 | 38.4 | 42.7 |
| 1000 open | 12.2 | 12.5 | 12.4 | 12.2 | 21.3 | 19.5 | 30.0 | 38.5 | 23.8 | 45.9 | 48.7 |
| browser | 17.3 | 16.4 | 11.6 | 14.1 | 24.7 | 21.6 | 28.2 | 42.2 | 26.0 | 38.2 | 44.7 |

Against one nginx process in the same round. Lowest to highest ratio, and in how many rounds ours was better:

| | Rattle | Blood | C# | C# AOT | C17 |
|---|---|---|---|---|---|
| 3 B | 0.72 to 0.89, ahead | 0.66 to 0.83, ahead | 0.54 to 0.68, ahead | 0.55 to 0.66, ahead | 1.08 to 1.45, behind |
| 64 KiB | 0.98 to 1.18, 2 of 15 | 1.08 to 1.26, behind | 0.89 to 1.17, 10 of 15 | 0.91 to 1.10, 8 of 15 | 1.24 to 1.42, behind |
| 1 MiB | 1.06 to 1.38, behind | 1.02 to 1.41, behind | 1.13 to 1.65, behind | 1.12 to 1.65, behind | 0.97 to 1.39, 5 of 15 |
| 100 open | 0.68 to 0.83, ahead | 0.66 to 0.84, ahead | 0.55 to 0.73, ahead | 0.54 to 0.69, ahead | 1.05 to 1.36, behind |
| 1000 open | 0.59 to 0.80, ahead | 0.59 to 0.84, ahead | 0.59 to 0.79, ahead | 0.59 to 0.77, ahead | 1.02 to 1.37, behind |
| browser | 0.76 to 0.89, ahead | 0.69 to 0.93, ahead | 0.50 to 0.68, ahead | 0.61 to 0.76, ahead | 1.07 to 1.34, behind |

### All servers at 1b9c934e, the sixth release candidate

A [run in CI](../../docs/guide.md#benchmarks-in-ci) on 30 December 2026 ([trials](ci-1b9c934e/)), on two machines with an Intel Xeon 6975P-C and one with an Intel Xeon Platinum 8573C, with four CPUs each. Since [the last one](#all-servers-at-f3ab9f60-after-the-shutdown-fixes) one thing changed in the servers: a full Rattle listener [waits longer before it closes a quiet connection](../../spec/CONNECTIONS.md#can-a-full-listener-warn-a-client-first) (#478). No listener here is full.

- **Nothing changed that we can see.** Median CPU per request over five rounds on the Xeon 6975P-C, at da920115, f3ab9f60, and now on both machines:

| µs | nginx | Rattle | Blood | C# | C17 |
|---|---:|---:|---:|---:|---:|
| 3 B | 8.6, 8.6, 8.7, 8.8 | 7.4, 7.6, 7.4, 7.8 | 6.8, 6.8, 6.8, 6.9 | 5.9, 5.9, 6.0, 6.0 | 11.9, 11.8, 12.0, 12.5 |
| browser | 10.7, 10.7, 10.8, 10.8 | 9.8, 10.2, 9.8, 10.4 | 9.2, 9.1, 9.2, 9.4 | 6.9, 6.9, 6.9, 7.0 | 15.5, 15.6, 15.7, 16.0 |
| 1,000 open | 9.0, 9.0, 8.9, 9.1 | 7.0, 7.1, 7.0, 7.5 | 7.0, 7.0, 7.0, 7.4 | 6.9, 7.3, 6.9, 7.5 | 12.2, 12.6, 12.6, 13.0 |

  Two machines of one kind differ by up to 9% here. The 4% more that Rattle used with a browser's headers last time, and the 6% more of C# with 1,000 open, came back on one of the two and not on the other. That is the machine and not the server. The 8573C was 11% to 19% faster this time for nginx, and for ours too.
- **Up to 1,000 open connections and with a browser's headers** Rattle, Blood and C# beat one nginx process on throughput and on CPU in every round on all three machines, as before.
- **At 64 KiB** Rattle, Blood and C17 served more than nginx in every round. C# was level, at 0.95 to 1.02 times. For CPU C# needed up to 8% more than nginx, Rattle from 3% less to 9% more, Blood 6% to 22% more and C17 36% to 43% more.
- **At 1 MiB from memory** ours needed 1.3 to 2.1 times nginx's CPU. Rattle and Blood served about as much as nginx or up to 20% more, C# 3% to 22% less.
- **C17 needs more CPU than nginx** in every round, 1.27 to 1.54 times for small replies.
- **Over all twelve runs** on 36 machines all of ours served more 3-byte replies than one nginx process in all 180 rounds.

For the figures just after launch, run `python3 -B -m bench.scale.summary bench/scale/ci-1b9c934e/machine-*`.

#### Warmed up: Requests per second, median

| | Rattle | Blood | C# | C# AOT | C17 | nginx | nginx x4 | Go | Node | Kestrel | Kestrel AOT |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 3 B | 197,368 | 142,053 | 154,614 | 167,549 | 135,501 | 112,337 | 115,235 | 89,508 | 92,584 | 82,423 | 77,164 |
| 64 KiB | 108,277 | 94,619 | 67,309 | 67,445 | 76,476 | 68,340 | 84,225 | 32,885 | 56,237 | 23,839 | 23,386 |
| 1 MiB | 9,644 | 9,389 | 7,661 | 7,747 | 8,925 | 9,430 | 11,194 | 6,062 | 6,536 | 2,563 | 2,574 |
| 100 open | 126,072 | 142,877 | 135,978 | 140,491 | 132,526 | 112,135 | 94,640 | 84,430 | 88,674 | 76,934 | 73,022 |
| 1000 open | 128,469 | 130,949 | 125,059 | 125,896 | 131,620 | 108,532 | 89,874 | 77,322 | 84,747 | 60,916 | 59,098 |
| browser | 157,045 | 106,435 | 144,250 | 124,538 | 113,883 | 91,768 | 100,053 | 76,265 | 70,464 | 79,577 | 75,206 |

Against one nginx process in the same round. Lowest to highest ratio, and in how many rounds ours was better:

| | Rattle | Blood | C# | C# AOT | C17 |
|---|---|---|---|---|---|
| 3 B | 1.59 to 1.82, ahead | 1.17 to 1.28, ahead | 1.34 to 1.49, ahead | 1.44 to 1.60, ahead | 1.13 to 1.25, ahead |
| 64 KiB | 1.49 to 1.66, ahead | 1.33 to 1.51, ahead | 0.96 to 1.02, 4 of 15 | 0.95 to 1.01, 6 of 15 | 1.02 to 1.14, ahead |
| 1 MiB | 0.98 to 1.20, 13 of 15 | 0.95 to 1.20, 11 of 15 | 0.79 to 0.97, behind | 0.78 to 0.96, behind | 0.90 to 1.14, 8 of 15 |
| 100 open | 1.10 to 1.26, ahead | 1.15 to 1.29, ahead | 1.20 to 1.39, ahead | 1.19 to 1.45, ahead | 1.12 to 1.24, ahead |
| 1000 open | 1.15 to 1.35, ahead | 1.11 to 1.32, ahead | 1.08 to 1.29, ahead | 1.15 to 1.36, ahead | 1.19 to 1.36, ahead |
| browser | 1.57 to 1.80, ahead | 1.03 to 1.22, ahead | 1.44 to 1.59, ahead | 1.32 to 1.40, ahead | 1.19 to 1.31, ahead |

#### Warmed up: CPU µs per request, median

| | Rattle | Blood | C# | C# AOT | C17 | nginx | nginx x4 | Go | Node | Kestrel | Kestrel AOT |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 3 B | 7.8 | 6.9 | 6.0 | 5.9 | 12.5 | 8.8 | 11.6 | 20.7 | 10.8 | 26.7 | 28.8 |
| 64 KiB | 14.9 | 16.8 | 15.0 | 15.0 | 20.1 | 14.5 | 16.6 | 63.7 | 17.8 | 105.2 | 107.8 |
| 1 MiB | 176.6 | 179.1 | 204.5 | 203.0 | 178.0 | 104.8 | 100.7 | 350.2 | 153.3 | 1,159.0 | 1,164.0 |
| 100 open | 8.3 | 6.9 | 6.9 | 6.7 | 13.4 | 8.8 | 13.5 | 22.3 | 11.3 | 28.5 | 30.1 |
| 1000 open | 7.5 | 7.4 | 7.5 | 7.3 | 13.0 | 9.2 | 14.2 | 23.8 | 11.9 | 34.0 | 36.5 |
| browser | 10.5 | 9.4 | 7.0 | 8.1 | 16.0 | 10.8 | 13.4 | 26.4 | 14.2 | 28.0 | 29.6 |

Against one nginx process in the same round. Lowest to highest ratio, and in how many rounds ours was better:

| | Rattle | Blood | C# | C# AOT | C17 |
|---|---|---|---|---|---|
| 3 B | 0.81 to 0.91, ahead | 0.78 to 0.85, ahead | 0.66 to 0.70, ahead | 0.63 to 0.69, ahead | 1.35 to 1.44, behind |
| 64 KiB | 0.97 to 1.09, 3 of 15 | 1.06 to 1.22, behind | 1.01 to 1.08, behind | 1.01 to 1.07, behind | 1.36 to 1.43, behind |
| 1 MiB | 1.30 to 1.79, behind | 1.32 to 1.86, behind | 1.55 to 2.10, behind | 1.56 to 2.04, behind | 1.33 to 1.82, behind |
| 100 open | 0.83 to 0.96, ahead | 0.78 to 0.86, ahead | 0.70 to 0.79, ahead | 0.68 to 0.80, ahead | 1.40 to 1.52, behind |
| 1000 open | 0.74 to 0.85, ahead | 0.75 to 0.86, ahead | 0.73 to 0.87, ahead | 0.71 to 0.81, ahead | 1.27 to 1.46, behind |
| browser | 0.86 to 0.98, ahead | 0.83 to 0.98, ahead | 0.64 to 0.71, ahead | 0.73 to 0.77, ahead | 1.34 to 1.54, behind |

### All servers at f3ab9f60, after the shutdown fixes

A [run in CI](../../docs/guide.md#benchmarks-in-ci) on 30 December 2026 ([trials](ci-f3ab9f60/)), on an Intel Xeon 6975P-C, an Intel Xeon Platinum 8573C and an AMD EPYC 9V45 with four CPUs each. Since [the last one](#all-servers-at-da920115-with-an-intel-machine-again) Blood and Rattle gained the option to [share connection slots between listeners](../../spec/CONNECTIONS.md), and C# to share a limit on requests between applications. They are off here, as by default. Rattle got two fixes in how a forced stop ends an exchange ([#436](https://github.com/davidfowl/wirelab/issues/436), [#460](https://github.com/davidfowl/wirelab/issues/460)).

- **None of that made them slower that we can see.** Median CPU per request over five rounds, on the EPYC 9V45 at 4884ec8d, da920115 and now, and on the Xeon 6975P-C at 40bdc53f, da920115 and now:

| µs | nginx | Rattle | Blood | C# | C17 |
|---|---:|---:|---:|---:|---:|
| 9V45, 3 B | 17.4, 21.4, 17.9 | 11.7, 14.2, 11.8 | 9.9, 12.0, 10.2 | 9.1, 11.0, 8.8 | 18.2, 21.6, 17.8 |
| 9V45, browser | 18.8, 22.6, 18.7 | 13.8, 16.6, 13.6 | 11.7, 14.7, 11.5 | 9.2, 11.6, 9.2 | 21.2, 25.0, 20.8 |
| 9V45, 1,000 open | 17.5, 21.8, 17.3 | 9.6, 12.8, 9.1 | 9.9, 12.2, 9.7 | 9.2, 12.6, 8.9 | 18.1, 22.7, 17.6 |
| 6975P-C, 3 B | 8.7, 8.6, 8.6 | 7.7, 7.4, 7.6 | 6.8, 6.8, 6.8 | 6.0, 5.9, 5.9 | 12.2, 11.9, 11.8 |
| 6975P-C, browser | 10.7, 10.7, 10.7 | 11.0, 9.8, 10.2 | 9.2, 9.2, 9.1 | 6.9, 6.9, 6.9 | 15.8, 15.5, 15.6 |
| 6975P-C, 1,000 open | 9.0, 9.0, 9.0 | 7.3, 7.0, 7.1 | 7.0, 7.0, 7.0 | 6.9, 6.9, 7.3 | 12.7, 12.2, 12.6 |

  The slow numbers on the EPYC last time came from that machine: they are back where they were. On the Xeon C# without AOT used 6% more with 1,000 open, from two rounds of five. The others were at 7.0 to 7.3. With AOT it did not change. Rattle used 4% more with a browser's headers than last time, and less than at 40bdc53f.
- **Up to 1,000 open connections and with a browser's headers** Rattle, Blood and C# beat one nginx process on throughput and on CPU in every round on all three machines, as last time.
- **At 64 KiB** Rattle, Blood and C17 served more than nginx in every round. C# was level on the Xeon 6975P-C, and served 2% to 6% less on the 8573C. On both Xeons ours mostly needed more CPU than nginx: C# and Rattle up to 9%, Blood up to 19%, C17 up to 44%. On the EPYC all but C17 needed less.
- **At 1 MiB from memory** ours needed 1.3 to 2.1 times nginx's CPU on the Xeons, and C# served up to 18% less. On the EPYC all served at least one and a half times as much, Rattle for less CPU in every round and C# for about the same.
- **C17 needs more CPU than nginx** in every round on the Xeons. On the EPYC it is about level for small replies and with 1,000 open.
- **Over all eleven runs** on 33 machines all of ours served more 3-byte replies than one nginx process in all 165 rounds.

For the figures just after launch, run `python3 -B -m bench.scale.summary bench/scale/ci-f3ab9f60/machine-*`.

#### Warmed up: Requests per second, median

| | Rattle | Blood | C# | C# AOT | C17 | nginx | nginx x4 | Go | Node | Kestrel | Kestrel AOT |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 3 B | 127,636 | 97,910 | 112,345 | 113,252 | 94,632 | 72,412 | 75,193 | 75,766 | 77,935 | 67,298 | 66,318 |
| 64 KiB | 80,502 | 74,873 | 60,225 | 58,416 | 62,659 | 49,268 | 55,276 | 32,720 | 44,397 | 24,371 | 24,105 |
| 1 MiB | 10,226 | 9,936 | 8,261 | 8,286 | 9,660 | 6,320 | 10,550 | 5,968 | 6,556 | 2,638 | 2,679 |
| 100 open | 101,135 | 101,863 | 111,924 | 112,929 | 98,039 | 71,521 | 67,032 | 77,088 | 78,720 | 62,397 | 62,330 |
| 1000 open | 110,718 | 103,770 | 111,593 | 109,507 | 100,593 | 69,203 | 65,528 | 72,540 | 75,572 | 60,296 | 60,554 |
| browser | 114,355 | 87,492 | 110,222 | 97,421 | 86,198 | 56,488 | 69,645 | 70,757 | 65,385 | 68,453 | 64,501 |

Against one nginx process in the same round. Lowest to highest ratio, and in how many rounds ours was better:

| | Rattle | Blood | C# | C# AOT | C17 |
|---|---|---|---|---|---|
| 3 B | 1.51 to 2.39, ahead | 1.22 to 1.92, ahead | 1.34 to 2.06, ahead | 1.48 to 2.13, ahead | 1.16 to 1.73, ahead |
| 64 KiB | 1.35 to 1.98, ahead | 1.34 to 1.80, ahead | 0.94 to 1.43, 9 of 15 | 0.88 to 1.42, 8 of 15 | 1.01 to 1.50, ahead |
| 1 MiB | 0.99 to 2.37, 14 of 15 | 1.02 to 2.40, ahead | 0.82 to 1.88, 5 of 15 | 0.83 to 1.90, 7 of 15 | 0.97 to 2.30, 13 of 15 |
| 100 open | 1.09 to 1.77, ahead | 1.21 to 1.81, ahead | 1.19 to 2.02, ahead | 1.23 to 1.97, ahead | 1.17 to 1.75, ahead |
| 1000 open | 1.24 to 1.96, ahead | 1.21 to 1.89, ahead | 1.12 to 2.00, ahead | 1.09 to 2.02, ahead | 1.23 to 1.84, ahead |
| browser | 1.55 to 2.47, ahead | 1.09 to 1.73, ahead | 1.52 to 2.26, ahead | 1.35 to 2.03, ahead | 1.25 to 1.77, ahead |

#### Warmed up: CPU µs per request, median

| | Rattle | Blood | C# | C# AOT | C17 | nginx | nginx x4 | Go | Node | Kestrel | Kestrel AOT |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 3 B | 11.4 | 10.2 | 8.8 | 8.7 | 17.8 | 13.6 | 17.1 | 22.3 | 12.8 | 26.7 | 29.4 |
| 64 KiB | 20.1 | 21.6 | 17.1 | 17.4 | 26.0 | 20.1 | 24.9 | 62.3 | 22.6 | 102.7 | 105.4 |
| 1 MiB | 163.2 | 168.6 | 192.4 | 188.9 | 163.8 | 156.8 | 148.7 | 368.9 | 153.8 | 1,120.2 | 1,126.4 |
| 100 open | 10.7 | 9.9 | 8.9 | 8.8 | 18.2 | 13.9 | 20.0 | 22.7 | 12.7 | 30.7 | 31.8 |
| 1000 open | 9.1 | 9.7 | 8.9 | 9.1 | 17.6 | 14.4 | 20.8 | 24.0 | 13.3 | 33.5 | 36.0 |
| browser | 13.6 | 11.5 | 9.2 | 10.4 | 20.8 | 17.6 | 20.5 | 26.0 | 15.3 | 29.9 | 32.5 |

Against one nginx process in the same round. Lowest to highest ratio, and in how many rounds ours was better:

| | Rattle | Blood | C# | C# AOT | C17 |
|---|---|---|---|---|---|
| 3 B | 0.64 to 0.91, ahead | 0.53 to 0.81, ahead | 0.49 to 0.70, ahead | 0.48 to 0.67, ahead | 0.98 to 1.42, 3 of 15 |
| 64 KiB | 0.84 to 1.09, 6 of 15 | 0.90 to 1.19, 5 of 15 | 0.71 to 1.09, 5 of 15 | 0.72 to 1.15, 6 of 15 | 1.10 to 1.44, behind |
| 1 MiB | 0.77 to 1.66, 5 of 15 | 0.78 to 1.69, 4 of 15 | 0.94 to 2.09, 2 of 15 | 0.93 to 1.92, 2 of 15 | 0.74 to 1.64, 5 of 15 |
| 100 open | 0.62 to 0.98, ahead | 0.55 to 0.83, ahead | 0.49 to 0.78, ahead | 0.51 to 0.78, ahead | 1.02 to 1.50, behind |
| 1000 open | 0.51 to 0.80, ahead | 0.54 to 0.81, ahead | 0.50 to 0.97, ahead | 0.50 to 0.85, ahead | 0.97 to 1.42, 2 of 15 |
| browser | 0.65 to 0.98, ahead | 0.59 to 0.92, ahead | 0.46 to 0.67, ahead | 0.51 to 0.76, ahead | 1.04 to 1.49, behind |

### All servers at da920115, with an Intel machine again

A [run in CI](../../docs/guide.md#benchmarks-in-ci) on 30 December 2026 ([trials](ci-da920115/)), on an AMD EPYC 7763, an Intel Xeon 6975P-C and an AMD EPYC 9V45 with four CPUs each. Since [the last one](#all-servers-at-75667cb5-the-second-release-candidate) the servers gained options to [turn work away under pressure](../../spec/OVERLOAD.md) and to [share a limit on connections](../../spec/CONNECTIONS.md). They are off here, as by default.

- **The options cost nothing that we could measure while off.** All three processors were in earlier runs. CPU per request, medians of five rounds, on the EPYC 7763 at 4884ec8d, on two at 75667cb5 and now, on the Xeon at 40bdc53f and now, and on the EPYC 9V45 at 4884ec8d and now:

| µs | nginx | Rattle | Blood | C# | C17 |
|---|---:|---:|---:|---:|---:|
| 7763, 3 B | 34.9, 35.9, 37.8, 35.1 | 24.6, 24.5, 24.9, 24.6 | 21.6, 21.1, 21.3, 21.4 | 15.7, 15.8, 15.7, 15.5 | 31.9, 31.8, 32.0, 31.7 |
| 7763, browser | 36.9, 37.1, 38.0, 38.0 | 29.3, 29.2, 29.5, 29.4 | 27.8, 27.5, 27.9, 27.7 | 16.7, 16.0, 15.8, 16.1 | 37.8, 37.1, 37.5, 37.8 |
| 7763, 1,000 open | 32.7, 32.9, 36.1, 32.0 | 18.0, 18.2, 19.2, 18.9 | 18.8, 18.4, 20.3, 20.8 | 16.7, 15.7, 15.1, 15.3 | 31.8, 31.2, 31.0, 31.4 |
| 6975P-C, 3 B | 8.7, 8.6 | 7.7, 7.4 | 6.8, 6.8 | 6.0, 5.9 | 12.2, 11.9 |
| 6975P-C, browser | 10.7, 10.7 | 11.0, 9.8 | 9.2, 9.2 | 6.9, 6.9 | 15.8, 15.5 |
| 6975P-C, 1,000 open | 9.0, 9.0 | 7.3, 7.0 | 7.0, 7.0 | 6.9, 6.9 | 12.7, 12.2 |
| 9V45, 3 B | 17.4, 21.4 | 11.7, 14.2 | 9.9, 12.0 | 9.1, 11.0 | 18.2, 21.6 |
| 9V45, browser | 18.8, 22.6 | 13.8, 16.6 | 11.7, 14.7 | 9.2, 11.6 | 21.2, 25.0 |
| 9V45, 1,000 open | 17.5, 21.8 | 9.6, 12.8 | 9.9, 12.2 | 9.2, 12.6 | 18.1, 22.7 |

  This EPYC 9V45 was slower for every server. nginx used 20% to 25% more there and Node 21% to 37%, and neither changed. Ours used 18% to 37% more, so that machine cannot show a small cost. The other two can. On the 7763 Blood used 20.8 µs with 1,000 open, 2% above the highest before. The Xeon's earlier run is several changes older.
- **Up to 1,000 open connections and with a browser's headers** Rattle, Blood and C# beat one nginx process on throughput and on CPU in every round on all three machines. On the Xeon Rattle needed 4% to 10% less CPU than nginx with a browser's headers. It was level there at 40bdc53f.
- **At 64 KiB on the Xeon** ours needed more CPU than nginx, Rattle and C# up to 6% and Blood up to 24%. C# served 1% to 2% less than nginx there. On the EPYCs all three needed less, except Blood in one round.
- **At 1 MiB from memory** ours needed 1.6 to 2.0 times nginx's CPU on the Xeon, and C# served 14% to 17% less. On the EPYC 7763 Rattle again needed 2.1 to 2.8 times, [for a known reason](#why-is-native-rattle-slow-on-one-processor).
- **C17 needs more CPU than nginx** on the Xeon in every case, by 29% to 74%. On the EPYCs it is about level for small replies.
- **Over all ten runs** on 30 machines all of ours served more 3-byte replies than one nginx process in all 150 rounds.

For the figures just after launch, run `python3 -B -m bench.scale.summary bench/scale/ci-da920115/machine-*`.

#### Warmed up: Requests per second, median

| | Rattle | Blood | C# | C# AOT | C17 | nginx | nginx x4 | Go | Node | Kestrel | Kestrel AOT |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 3 B | 107,654 | 83,772 | 89,722 | 91,586 | 78,915 | 46,696 | 58,248 | 62,356 | 64,307 | 57,405 | 56,047 |
| 64 KiB | 68,569 | 61,434 | 48,268 | 49,700 | 51,291 | 37,008 | 45,280 | 27,822 | 35,560 | 21,517 | 21,305 |
| 1 MiB | 9,888 | 9,713 | 7,766 | 7,835 | 9,349 | 4,009 | 8,616 | 5,101 | 5,519 | 2,659 | 2,628 |
| 100 open | 82,947 | 84,691 | 88,555 | 87,698 | 78,789 | 48,111 | 52,572 | 59,532 | 59,197 | 52,749 | 52,420 |
| 1000 open | 78,980 | 82,275 | 79,248 | 83,394 | 77,984 | 45,927 | 49,687 | 52,139 | 50,599 | 42,127 | 41,610 |
| browser | 94,518 | 68,257 | 87,086 | 79,975 | 71,613 | 43,999 | 55,973 | 57,571 | 51,862 | 56,575 | 53,062 |

Against one nginx process in the same round. Lowest to highest ratio, and in how many rounds ours was better:

| | Rattle | Blood | C# | C# AOT | C17 |
|---|---|---|---|---|---|
| 3 B | 1.73 to 2.42, ahead | 1.26 to 1.90, ahead | 1.39 to 2.35, ahead | 1.51 to 2.44, ahead | 1.23 to 1.92, ahead |
| 64 KiB | 1.53 to 2.05, ahead | 1.35 to 1.88, ahead | 0.98 to 1.51, 10 of 15 | 0.99 to 1.56, 11 of 15 | 1.08 to 1.71, ahead |
| 1 MiB | 0.95 to 2.68, 14 of 15 | 1.02 to 2.66, ahead | 0.83 to 2.03, 10 of 15 | 0.81 to 2.04, 10 of 15 | 0.96 to 2.57, 11 of 15 |
| 100 open | 1.13 to 1.91, ahead | 1.23 to 1.83, ahead | 1.21 to 2.49, ahead | 1.21 to 2.55, ahead | 1.20 to 2.09, ahead |
| 1000 open | 1.27 to 1.89, ahead | 1.24 to 1.86, ahead | 1.22 to 2.23, ahead | 1.22 to 2.09, ahead | 1.30 to 1.88, ahead |
| browser | 1.74 to 2.22, ahead | 1.17 to 1.64, ahead | 1.56 to 2.55, ahead | 1.35 to 2.22, ahead | 1.27 to 2.11, ahead |

#### Warmed up: CPU µs per request, median

| | Rattle | Blood | C# | C# AOT | C17 | nginx | nginx x4 | Go | Node | Kestrel | Kestrel AOT |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 3 B | 14.2 | 12.0 | 11.0 | 10.8 | 21.6 | 21.4 | 25.1 | 27.3 | 15.6 | 31.9 | 33.7 |
| 64 KiB | 24.2 | 26.9 | 20.9 | 20.3 | 31.7 | 26.9 | 34.0 | 71.1 | 28.2 | 104.6 | 106.8 |
| 1 MiB | 191.2 | 187.1 | 215.2 | 212.7 | 178.7 | 249.0 | 210.4 | 443.5 | 182.6 | 1,127.7 | 1,135.0 |
| 100 open | 13.1 | 11.9 | 11.3 | 11.4 | 22.4 | 20.8 | 26.9 | 29.6 | 16.9 | 34.7 | 35.1 |
| 1000 open | 12.8 | 12.2 | 12.6 | 12.0 | 22.7 | 21.8 | 27.9 | 33.7 | 19.9 | 44.0 | 45.2 |
| browser | 16.6 | 14.7 | 11.6 | 12.7 | 25.0 | 22.6 | 26.5 | 31.8 | 19.2 | 33.2 | 35.6 |

Against one nginx process in the same round. Lowest to highest ratio, and in how many rounds ours was better:

| | Rattle | Blood | C# | C# AOT | C17 |
|---|---|---|---|---|---|
| 3 B | 0.65 to 0.88, ahead | 0.53 to 0.80, ahead | 0.42 to 0.69, ahead | 0.41 to 0.67, ahead | 0.87 to 1.40, 7 of 15 |
| 64 KiB | 0.80 to 1.06, 10 of 15 | 0.87 to 1.24, 9 of 15 | 0.67 to 1.05, 10 of 15 | 0.65 to 1.04, 10 of 15 | 0.98 to 1.41, 2 of 15 |
| 1 MiB | 0.71 to 2.78, 5 of 15 | 0.70 to 1.74, 9 of 15 | 0.83 to 2.02, 9 of 15 | 0.82 to 1.93, 8 of 15 | 0.69 to 1.74, 9 of 15 |
| 100 open | 0.58 to 0.95, ahead | 0.55 to 0.81, ahead | 0.40 to 0.79, ahead | 0.40 to 0.79, ahead | 0.82 to 1.48, 5 of 15 |
| 1000 open | 0.54 to 0.79, ahead | 0.54 to 0.78, ahead | 0.46 to 0.77, ahead | 0.48 to 0.77, ahead | 0.92 to 1.37, 5 of 15 |
| browser | 0.71 to 0.96, ahead | 0.61 to 0.86, ahead | 0.40 to 0.65, ahead | 0.46 to 0.76, ahead | 0.85 to 1.46, 3 of 15 |

### All servers at 75667cb5, the second release candidate

A [run in CI](../../docs/guide.md#benchmarks-in-ci) on 29 December 2026 ([trials](ci-75667cb5/)), on an AMD EPYC 9V74 and two AMD EPYC 7763 with four CPUs each. Since [the last one](#all-servers-at-4884ec8d-after-the-fixes-from-the-four-hour-soak) C# and Rattle [reset a connection when they give up on its reply](../../spec/TEARDOWN.md#what-if-we-give-up-on-a-reply).

**This run flatters us.** GitHub gave it no Intel processor, and that is where our leads are smallest. Read it with the last one, not in its place.

- **The reset cost nothing that we could measure.** Both processors were in earlier runs. CPU per request, medians of five rounds, on the EPYC 9V74 at c82c42b1 and now, and on the EPYC 7763 at 4884ec8d and on two now:

| µs | nginx | Rattle | Blood | C# | C17 |
|---|---:|---:|---:|---:|---:|
| 9V74, 3 B | 19.1, 19.9 | 14.4, 14.8 | 13.4, 13.6 | 10.8, 11.1 | 21.5, 21.9 |
| 9V74, browser | 22.2, 22.0 | 17.6, 17.8 | 16.6, 16.9 | 11.6, 11.9 | 25.2, 25.4 |
| 9V74, 1,000 open | 19.4, 20.5 | 12.3, 13.3 | 12.8, 12.8 | 12.1, 13.3 | 21.5, 21.9 |
| 7763, 3 B | 34.9, 35.9, 37.8 | 24.6, 24.5, 24.9 | 21.6, 21.1, 21.3 | 15.7, 15.8, 15.7 | 31.9, 31.8, 32.0 |
| 7763, browser | 36.9, 37.1, 38.0 | 29.3, 29.2, 29.5 | 27.8, 27.5, 27.9 | 16.7, 16.0, 15.8 | 37.8, 37.1, 37.5 |
| 7763, 1,000 open | 32.7, 32.9, 36.1 | 18.0, 18.2, 19.2 | 18.8, 18.4, 20.3 | 16.7, 15.7, 15.1 | 31.8, 31.2, 31.0 |

  With 1,000 open on the 9V74, Rattle and C# used 8% and 10% more than before. nginx, which did not change, used 6% more. On the 7763 C# used less.
- **Up to 64 KiB** every server of ours beat one nginx process on throughput in every round of every case. Rattle, Blood and C# also needed less CPU in every round for the small replies, the open connections and a browser's headers.
- **At 64 KiB on the 9V74** Rattle and Blood needed up to 13% and 23% more CPU than nginx. On the 7763 they needed less.
- **At 1 MiB from memory** Rattle again needed 2.1 to 2.8 times nginx's CPU on the 7763, [for a known reason](#why-is-native-rattle-slow-on-one-processor). C# needed up to 22% more on the 9V74.
- **Over all nine runs** on 27 machines all of ours served more 3-byte replies than one nginx process in all 135 rounds.

For the figures just after launch, run `python3 -B -m bench.scale.summary bench/scale/ci-75667cb5/machine-*`.

#### Warmed up: Requests per second, median

| | Rattle | Blood | C# | C# AOT | C17 | nginx | nginx x4 | Go | Node | Kestrel | Kestrel AOT |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 3 B | 60,107 | 48,085 | 63,342 | 69,817 | 52,617 | 27,797 | 34,544 | 32,025 | 25,428 | 29,030 | 26,234 |
| 64 KiB | 40,684 | 37,838 | 31,569 | 30,535 | 33,935 | 21,664 | 28,006 | 16,380 | 16,945 | 14,756 | 13,893 |
| 1 MiB | 3,724 | 7,007 | 5,611 | 5,614 | 6,992 | 3,603 | 6,579 | 3,726 | 4,022 | 2,498 | 2,495 |
| 100 open | 49,333 | 47,351 | 65,108 | 67,509 | 54,950 | 27,889 | 31,499 | 31,433 | 24,028 | 27,712 | 24,998 |
| 1000 open | 55,777 | 54,851 | 66,729 | 67,541 | 57,022 | 30,351 | 31,322 | 31,494 | 27,373 | 24,678 | 22,466 |
| browser | 52,509 | 36,763 | 64,169 | 42,971 | 47,627 | 26,988 | 33,444 | 29,085 | 22,565 | 28,141 | 25,375 |

Against one nginx process in the same round. Lowest to highest ratio, and in how many rounds ours was better:

| | Rattle | Blood | C# | C# AOT | C17 |
|---|---|---|---|---|---|
| 3 B | 1.95 to 2.26, ahead | 1.44 to 1.82, ahead | 1.71 to 2.44, ahead | 1.68 to 2.69, ahead | 1.50 to 2.03, ahead |
| 64 KiB | 1.48 to 1.97, ahead | 1.33 to 1.82, ahead | 1.02 to 1.55, ahead | 1.02 to 1.53, ahead | 1.14 to 1.66, ahead |
| 1 MiB | 0.96 to 1.73, 14 of 15 | 1.66 to 2.48, ahead | 1.32 to 1.89, ahead | 1.27 to 1.89, ahead | 1.63 to 2.39, ahead |
| 100 open | 1.45 to 1.86, ahead | 1.34 to 1.78, ahead | 1.64 to 2.50, ahead | 1.63 to 2.55, ahead | 1.47 to 2.10, ahead |
| 1000 open | 1.43 to 1.94, ahead | 1.47 to 1.91, ahead | 1.43 to 2.58, ahead | 1.38 to 2.58, ahead | 1.38 to 2.11, ahead |
| browser | 1.86 to 2.11, ahead | 1.29 to 1.51, ahead | 1.83 to 2.58, ahead | 1.48 to 1.75, ahead | 1.46 to 1.94, ahead |

#### Warmed up: CPU µs per request, median

| | Rattle | Blood | C# | C# AOT | C17 | nginx | nginx x4 | Go | Node | Kestrel | Kestrel AOT |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 3 B | 24.5 | 20.9 | 15.5 | 14.4 | 31.5 | 35.9 | 44.3 | 59.8 | 39.4 | 66.1 | 75.8 |
| 64 KiB | 39.5 | 43.2 | 32.1 | 33.1 | 48.8 | 46.1 | 54.6 | 133.4 | 59.1 | 147.7 | 156.5 |
| 1 MiB | 706.1 | 266.1 | 293.5 | 291.7 | 251.8 | 277.1 | 256.1 | 647.3 | 248.8 | 1,174.6 | 1,183.1 |
| 100 open | 22.1 | 21.3 | 15.4 | 15.1 | 31.8 | 35.8 | 47.2 | 62.1 | 41.7 | 68.5 | 78.9 |
| 1000 open | 18.2 | 18.4 | 15.1 | 15.0 | 30.7 | 32.9 | 47.5 | 61.0 | 36.7 | 74.6 | 83.9 |
| browser | 29.0 | 27.4 | 15.8 | 23.6 | 37.1 | 37.0 | 47.7 | 69.1 | 44.4 | 69.5 | 79.5 |

Against one nginx process in the same round. Lowest to highest ratio, and in how many rounds ours was better:

| | Rattle | Blood | C# | C# AOT | C17 |
|---|---|---|---|---|---|
| 3 B | 0.65 to 0.76, ahead | 0.55 to 0.70, ahead | 0.40 to 0.57, ahead | 0.38 to 0.60, ahead | 0.83 to 1.12, 10 of 15 |
| 64 KiB | 0.82 to 1.13, 11 of 15 | 0.90 to 1.23, 10 of 15 | 0.66 to 1.01, 14 of 15 | 0.66 to 0.99, ahead | 1.01 to 1.43, behind |
| 1 MiB | 1.09 to 2.75, behind | 0.78 to 1.09, 9 of 15 | 0.87 to 1.22, 2 of 15 | 0.87 to 1.23, 2 of 15 | 0.75 to 1.05, 11 of 15 |
| 100 open | 0.59 to 0.75, ahead | 0.57 to 0.75, ahead | 0.40 to 0.61, ahead | 0.40 to 0.62, ahead | 0.83 to 1.19, 10 of 15 |
| 1000 open | 0.52 to 0.71, ahead | 0.53 to 0.68, ahead | 0.39 to 0.71, ahead | 0.39 to 0.72, ahead | 0.83 to 1.20, 9 of 15 |
| browser | 0.72 to 0.85, ahead | 0.67 to 0.78, ahead | 0.39 to 0.55, ahead | 0.58 to 0.69, ahead | 0.91 to 1.23, 6 of 15 |

### All servers at 4884ec8d, after the fixes from the four-hour soak

A [run in CI](../../docs/guide.md#benchmarks-in-ci) on 29 December 2026 ([trials](ci-4884ec8d/)), on an Intel Xeon 6973P-C, an AMD EPYC 9V45 and an AMD EPYC 7763 with four CPUs each. Since [the last one](#all-servers-at-c82c42b1-on-three-other-processors) Rattle waits again after a read that ends early ([#434](https://github.com/davidfowl/wirelab/issues/434)), Blood hands on the rest of a batch ([#433](https://github.com/davidfowl/wirelab/issues/433)) and C# ends its grace period on a thread of its own.

- **The fixes cost at most 5% on the EPYC 9V45,** where nginx, which did not change, moved as much. The run at 6cfa5836 had two of these processors. CPU per request, medians of five rounds, on those two and now:

| EPYC 9V45, µs | nginx | Rattle | Blood | C# | C17 |
|---|---:|---:|---:|---:|---:|
| 3 B | 17.0, 16.8, 17.4 | 11.4, 11.5, 11.7 | 9.7, 9.7, 9.9 | 8.8, 8.9, 9.1 | 17.6, 17.9, 18.2 |
| Browser | 18.4, 18.7, 18.8 | 13.4, 13.5, 13.8 | 11.2, 11.6, 11.7 | 9.2, 9.5, 9.2 | 20.1, 20.8, 21.2 |
| 1,000 open | 17.6, 16.5, 17.5 | 10.1, 9.8, 9.6 | 10.1, 9.6, 9.9 | 9.8, 8.7, 9.2 | 18.6, 17.5, 18.1 |
| 64 KiB | 22.7, 22.6, 23.2 | 19.5, 20.1, 20.0 | 21.5, 21.7, 21.8 | 16.8, 17.5, 16.6 | 25.3, 26.2, 26.8 |

- **On both EPYCs** every server of ours beats one nginx process on throughput in every round of every case. Rattle, Blood and C# also need less CPU in every round for everything up to 64 KiB.
- **On the Xeon 6973P-C leads are smaller, and some rounds are lost.** Rattle needed more CPU than nginx in two of five rounds with 3 bytes, by up to 7%, and in two with a browser's headers, by up to 6%. Its medians are below nginx's. Blood was level in one round with a browser's headers. C# served 1% and 3% less than nginx in one round each with 100 and 1,000 open, and C17 5% less in one with 100.
- **Large replies from memory:** on that Xeon ours need 1.3 to 2.2 times nginx's CPU at 1 MiB. On the EPYC 7763 Rattle needs 2.2 to 2.5 times as much, [as before](#why-is-native-rattle-slow-on-one-processor), and the others are level or below.
- **Over all eight runs** on 24 machines all of ours served more 3-byte replies than one nginx process in all 120 rounds.

For the figures just after launch, run `python3 -B -m bench.scale.summary bench/scale/ci-4884ec8d/machine-*`.

#### Warmed up: Requests per second, median

| | Rattle | Blood | C# | C# AOT | C17 | nginx | nginx x4 | Go | Node | Kestrel | Kestrel AOT |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 3 B | 128,361 | 101,553 | 108,474 | 110,104 | 93,163 | 57,332 | 71,273 | 73,281 | 60,213 | 68,036 | 65,731 |
| 64 KiB | 79,744 | 76,853 | 58,721 | 58,957 | 61,936 | 43,071 | 54,544 | 30,482 | 46,330 | 23,221 | 22,884 |
| 1 MiB | 9,380 | 9,128 | 7,356 | 7,393 | 8,726 | 5,402 | 9,575 | 6,027 | 6,483 | 2,657 | 2,600 |
| 100 open | 99,997 | 95,709 | 107,264 | 108,995 | 93,992 | 57,439 | 64,534 | 69,373 | 56,846 | 62,568 | 59,676 |
| 1000 open | 105,496 | 101,991 | 107,973 | 107,896 | 97,895 | 57,117 | 64,355 | 66,815 | 52,023 | 54,333 | 55,186 |
| browser | 109,276 | 85,028 | 109,124 | 97,177 | 85,167 | 53,216 | 70,490 | 64,107 | 48,017 | 64,293 | 61,467 |

Against one nginx process in the same round. Lowest to highest ratio, and in how many rounds ours was better:

| | Rattle | Blood | C# | C# AOT | C17 |
|---|---|---|---|---|---|
| 3 B | 1.23 to 2.31, ahead | 1.11 to 1.79, ahead | 1.11 to 2.30, ahead | 1.45 to 2.48, ahead | 1.01 to 1.94, ahead |
| 64 KiB | 1.27 to 1.95, ahead | 1.25 to 1.85, ahead | 0.84 to 1.50, 10 of 15 | 0.92 to 1.49, 10 of 15 | 0.91 to 1.61, 13 of 15 |
| 1 MiB | 1.00 to 2.43, 14 of 15 | 0.94 to 2.45, 14 of 15 | 0.78 to 1.92, 10 of 15 | 0.79 to 1.92, 10 of 15 | 0.92 to 2.43, 14 of 15 |
| 100 open | 1.03 to 1.85, ahead | 1.17 to 1.90, ahead | 0.99 to 2.40, 14 of 15 | 1.09 to 2.40, ahead | 0.95 to 2.04, 14 of 15 |
| 1000 open | 1.10 to 2.03, ahead | 1.16 to 1.93, ahead | 0.97 to 2.13, 14 of 15 | 1.10 to 2.04, ahead | 1.09 to 1.95, ahead |
| browser | 1.24 to 2.28, ahead | 0.99 to 1.68, 14 of 15 | 1.36 to 2.52, ahead | 1.31 to 1.86, ahead | 1.08 to 1.93, ahead |

#### Warmed up: CPU µs per request, median

| | Rattle | Blood | C# | C# AOT | C17 | nginx | nginx x4 | Go | Node | Kestrel | Kestrel AOT |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 3 B | 11.7 | 9.9 | 9.1 | 9.1 | 18.2 | 17.4 | 20.7 | 23.4 | 16.6 | 29.5 | 31.1 |
| 64 KiB | 20.0 | 21.8 | 17.1 | 16.8 | 26.8 | 23.2 | 28.5 | 64.6 | 21.6 | 102.2 | 104.4 |
| 1 MiB | 159.8 | 169.3 | 211.3 | 199.1 | 167.7 | 185.1 | 167.9 | 351.4 | 154.5 | 1,085.9 | 1,103.6 |
| 100 open | 10.8 | 10.4 | 9.2 | 9.1 | 18.7 | 17.4 | 22.3 | 25.4 | 17.6 | 31.0 | 33.4 |
| 1000 open | 9.6 | 9.9 | 9.2 | 9.2 | 18.1 | 17.5 | 22.2 | 26.4 | 19.3 | 35.5 | 36.6 |
| browser | 13.8 | 11.8 | 9.2 | 10.4 | 21.2 | 18.8 | 22.4 | 29.2 | 20.8 | 32.0 | 32.4 |

Against one nginx process in the same round. Lowest to highest ratio, and in how many rounds ours was better:

| | Rattle | Blood | C# | C# AOT | C17 |
|---|---|---|---|---|---|
| 3 B | 0.66 to 1.07, 13 of 15 | 0.56 to 0.87, ahead | 0.42 to 0.83, ahead | 0.41 to 0.67, ahead | 0.88 to 1.58, 5 of 15 |
| 64 KiB | 0.84 to 1.15, 13 of 15 | 0.91 to 1.19, 10 of 15 | 0.68 to 1.18, 10 of 15 | 0.69 to 1.07, 10 of 15 | 1.01 to 1.53, behind |
| 1 MiB | 0.77 to 2.50, 5 of 15 | 0.76 to 1.75, 10 of 15 | 0.89 to 2.15, 4 of 15 | 0.87 to 2.01, 6 of 15 | 0.73 to 1.70, 10 of 15 |
| 100 open | 0.58 to 0.97, ahead | 0.53 to 0.83, ahead | 0.41 to 0.93, ahead | 0.42 to 0.84, ahead | 0.83 to 1.74, 5 of 15 |
| 1000 open | 0.51 to 0.91, ahead | 0.53 to 0.82, ahead | 0.47 to 0.99, ahead | 0.49 to 0.84, ahead | 0.89 to 1.53, 5 of 15 |
| browser | 0.69 to 1.06, 13 of 15 | 0.60 to 1.02, 14 of 15 | 0.40 to 0.73, ahead | 0.55 to 0.77, ahead | 0.91 to 1.59, 1 of 15 |

### All servers at c82c42b1, on three other processors

A [run in CI](../../docs/guide.md#benchmarks-in-ci) on 29 December 2026 ([trials](ci-c82c42b1/)), on an Intel Xeon Platinum 8370C, an AMD EPYC 9V74 and an Intel Xeon Platinum 8573C with four CPUs each. Since [the last one](#all-servers-at-6cfa5836-with-fewer-clock-reads-in-rattle) C# checks how many files it may open, Blood fills freed places in a new way and C17 counts its grace period to the end.

- **None of these changes cost speed.** The 8370C is in both runs. CPU per request, medians of five rounds, then and now:

| Xeon 8370C, µs | nginx | Rattle | Blood | C# | C17 |
|---|---:|---:|---:|---:|---:|
| 3 B | 18.5, 18.6 | 14.8, 14.7 | 14.2, 14.2 | 9.7, 10.1 | 20.5, 19.6 |
| Browser | 22.9, 22.8 | 18.9, 18.6 | 20.4, 20.3 | 13.3, 13.8 | 25.1, 24.2 |
| 64 KiB | 21.7, 21.8 | 24.7, 24.8 | 27.4, 26.8 | 21.3, 21.5 | 32.1, 31.9 |
| 1 MiB | 169, 165 | 222, 221 | 229, 223 | 262, 262 | 218, 219 |

- **Small replies, 100 or 1,000 open and a browser's headers:** Rattle, Blood and C# again beat one nginx process on throughput and CPU in every round on all three machines. C17 does on throughput, and needs 3% to 44% more CPU.
- **Large replies from memory:** Rattle and Blood serve more than nginx in every round. All of ours need more CPU for it at 1 MiB on both Xeons, by 26% to 72%. On the EPYC it is between 3% less and 21% more.

For the figures just after launch, run `python3 -B -m bench.scale.summary bench/scale/ci-c82c42b1/machine-*`.

#### Warmed up: Requests per second, median

| | Rattle | Blood | C# | C# AOT | C17 | nginx | nginx x4 | Go | Node | Kestrel | Kestrel AOT |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 3 B | 101,972 | 74,814 | 96,870 | 90,111 | 81,885 | 53,218 | 59,426 | 51,138 | 46,663 | 49,950 | 45,786 |
| 64 KiB | 62,686 | 57,004 | 47,208 | 45,171 | 47,724 | 45,476 | 47,148 | 23,543 | 26,940 | 19,519 | 18,710 |
| 1 MiB | 8,637 | 8,416 | 6,939 | 6,922 | 8,098 | 5,984 | 8,659 | 4,669 | 5,218 | 2,376 | 2,404 |
| 100 open | 81,602 | 73,772 | 96,667 | 88,397 | 82,997 | 54,706 | 52,328 | 49,919 | 50,205 | 46,827 | 42,696 |
| 1000 open | 84,252 | 80,370 | 83,545 | 82,075 | 82,988 | 56,656 | 49,961 | 46,356 | 42,667 | 40,004 | 37,384 |
| browser | 86,753 | 60,350 | 87,340 | 73,191 | 72,114 | 44,959 | 55,719 | 45,468 | 42,546 | 48,468 | 43,273 |

Against one nginx process in the same round. Lowest to highest ratio, and in how many rounds ours was better:

| | Rattle | Blood | C# | C# AOT | C17 |
|---|---|---|---|---|---|
| 3 B | 1.56 to 2.04, ahead | 1.18 to 1.46, ahead | 1.42 to 1.89, ahead | 1.51 to 1.80, ahead | 1.17 to 1.59, ahead |
| 64 KiB | 1.32 to 1.70, ahead | 1.20 to 1.56, ahead | 0.92 to 1.20, 11 of 15 | 0.92 to 1.13, 8 of 15 | 0.97 to 1.31, 14 of 15 |
| 1 MiB | 1.14 to 1.77, ahead | 1.13 to 1.77, ahead | 0.89 to 1.42, 5 of 15 | 0.89 to 1.44, 6 of 15 | 1.09 to 1.78, ahead |
| 100 open | 1.19 to 1.54, ahead | 1.22 to 1.43, ahead | 1.28 to 1.87, ahead | 1.31 to 1.72, ahead | 1.17 to 1.55, ahead |
| 1000 open | 1.33 to 1.66, ahead | 1.18 to 1.57, ahead | 1.03 to 1.78, ahead | 1.25 to 1.71, ahead | 1.20 to 1.67, ahead |
| browser | 1.56 to 1.96, ahead | 1.06 to 1.40, ahead | 1.45 to 2.00, ahead | 1.29 to 1.69, ahead | 1.29 to 1.73, ahead |

#### Warmed up: CPU µs per request, median

| | Rattle | Blood | C# | C# AOT | C17 | nginx | nginx x4 | Go | Node | Kestrel | Kestrel AOT |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 3 B | 14.4 | 13.4 | 10.1 | 11.1 | 19.6 | 18.6 | 23.3 | 35.6 | 21.5 | 36.9 | 44.3 |
| 64 KiB | 24.8 | 26.8 | 21.5 | 22.4 | 31.9 | 21.8 | 30.8 | 88.2 | 37.1 | 118.7 | 121.0 |
| 1 MiB | 208.7 | 199.1 | 225.3 | 225.5 | 194.1 | 165.0 | 167.7 | 470.6 | 192.0 | 1,237.4 | 1,225.3 |
| 100 open | 13.2 | 13.6 | 10.4 | 11.2 | 20.1 | 18.3 | 26.0 | 36.7 | 20.0 | 39.9 | 47.0 |
| 1000 open | 11.9 | 12.4 | 12.0 | 11.9 | 20.3 | 17.6 | 27.5 | 39.4 | 23.6 | 48.5 | 51.0 |
| browser | 17.6 | 16.6 | 11.6 | 13.9 | 24.2 | 22.2 | 26.7 | 42.4 | 23.5 | 38.1 | 45.7 |

Against one nginx process in the same round. Lowest to highest ratio, and in how many rounds ours was better:

| | Rattle | Blood | C# | C# AOT | C17 |
|---|---|---|---|---|---|
| 3 B | 0.72 to 0.85, ahead | 0.69 to 0.84, ahead | 0.52 to 0.68, ahead | 0.56 to 0.66, ahead | 1.04 to 1.39, behind |
| 64 KiB | 0.96 to 1.17, 3 of 15 | 1.05 to 1.30, behind | 0.85 to 1.10, 9 of 15 | 0.90 to 1.11, 5 of 15 | 1.23 to 1.51, behind |
| 1 MiB | 1.04 to 1.35, behind | 0.99 to 1.44, 1 of 15 | 1.11 to 1.72, behind | 1.12 to 1.64, behind | 0.97 to 1.39, 3 of 15 |
| 100 open | 0.70 to 0.87, ahead | 0.71 to 0.82, ahead | 0.53 to 0.77, ahead | 0.58 to 0.73, ahead | 1.09 to 1.44, behind |
| 1000 open | 0.61 to 0.75, ahead | 0.64 to 0.83, ahead | 0.56 to 0.92, ahead | 0.58 to 0.76, ahead | 1.05 to 1.41, behind |
| browser | 0.78 to 0.87, ahead | 0.73 to 0.95, ahead | 0.51 to 0.70, ahead | 0.61 to 0.80, ahead | 1.03 to 1.34, behind |

### All servers at 6cfa5836, with fewer clock reads in Rattle

A [run in CI](../../docs/guide.md#benchmarks-in-ci) on 29 December 2026 ([trials](ci-6cfa5836/)), on three machines with four CPUs each: two with an AMD EPYC 9V45 and one with an Intel Xeon Platinum 8370C. Their hosts took none of the CPU time away. Rattle came from its native compiler and no longer [asks for the time twice per header line](#why-does-native-rattle-need-more-cpu-on-amd). C# now states lengths in 64 bits.

- **With a browser's headers Rattle, Blood and C# need less CPU than nginx in every round on all three machines.** It is the first run where Rattle does: 0.69 to 0.75 times nginx on the EPYCs and 0.82 or 0.83 on the Xeon. C17 needs 7% to 15% more than nginx.
- **Small replies, 100 or 1,000 open and a browser's headers:** Rattle, Blood and C# beat one nginx process on throughput and CPU in every round. C17 does on throughput.
- **Large replies** still depend on the processor. On the EPYCs Rattle and Blood serve about twice as much as nginx at 1 MiB for less CPU. On the Xeon 8370C all of ours need 14% to 60% more there. At 64 KiB on the Xeon C# is level, Rattle is up to 16% behind on CPU and Blood up to 29%.

**Do not compare these medians with the next section's.** The machines differ. The EPYC 9V45 is in both runs, and there we can. CPU µs per request, medians of five rounds, with both of this run's EPYCs:

| | nginx | Rattle | Blood | C# |
|---|---:|---:|---:|---:|
| Browser, at 40bdc53f | 19.2 | 14.8 | 11.8 | 9.5 |
| Browser, now | 18.4, 18.7 | 13.4, 13.5 | 11.2, 11.6 | 9.2, 9.5 |
| 3 B, at 40bdc53f | 17.7 | 11.9 | 10.1 | 9.1 |
| 3 B, now | 17.0, 16.8 | 11.4, 11.5 | 9.7, 9.7 | 8.8, 8.9 |

nginx did not change, and moved by 3% to 5%. Rattle's 9% on a browser's headers is more than that, and close to the 8% to 11% measured for the clock reads alone. The longer lengths cost C# nothing we can see on small replies. At 1 MiB it took 198 and 213 µs after 190, which one run cannot tell from noise.

For the figures just after launch, run `python3 -B -m bench.scale.summary bench/scale/ci-6cfa5836/machine-*`.

#### Warmed up: Requests per second, median

| | Rattle | Blood | C# | C# AOT | C17 | nginx | nginx x4 | Go | Node | Kestrel | Kestrel AOT |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 3 B | 128,784 | 100,210 | 111,451 | 109,921 | 94,122 | 57,970 | 70,984 | 75,828 | 79,228 | 68,167 | 67,068 |
| 64 KiB | 77,828 | 75,574 | 57,244 | 57,944 | 62,688 | 44,616 | 54,433 | 33,372 | 43,653 | 25,342 | 24,672 |
| 1 MiB | 11,688 | 11,725 | 8,403 | 9,256 | 11,568 | 5,466 | 9,684 | 6,030 | 6,117 | 3,369 | 3,328 |
| 100 open | 101,343 | 97,845 | 109,688 | 109,304 | 95,305 | 56,506 | 63,983 | 74,271 | 73,794 | 63,102 | 60,147 |
| 1000 open | 100,009 | 99,071 | 101,707 | 98,820 | 94,493 | 56,467 | 60,735 | 64,523 | 60,958 | 49,688 | 48,990 |
| browser | 112,868 | 86,502 | 106,209 | 94,372 | 85,522 | 53,121 | 66,595 | 68,321 | 61,060 | 66,721 | 62,844 |

Against one nginx process in the same round. Lowest to highest ratio, and in how many rounds ours was better:

| | Rattle | Blood | C# | C# AOT | C17 |
|---|---|---|---|---|---|
| 3 B | 1.72 to 2.46, ahead | 1.28 to 1.78, ahead | 1.71 to 2.02, ahead | 1.56 to 1.98, ahead | 1.48 to 1.67, ahead |
| 64 KiB | 1.30 to 2.07, ahead | 1.20 to 1.80, ahead | 1.01 to 1.45, ahead | 0.99 to 1.41, 14 of 15 | 0.97 to 1.47, 14 of 15 |
| 1 MiB | 1.20 to 2.46, ahead | 1.15 to 2.52, ahead | 0.97 to 1.89, 12 of 15 | 0.99 to 1.96, 14 of 15 | 1.17 to 2.42, ahead |
| 100 open | 1.51 to 1.81, ahead | 1.30 to 1.84, ahead | 1.78 to 1.97, ahead | 1.59 to 1.95, ahead | 1.54 to 1.77, ahead |
| 1000 open | 1.48 to 1.99, ahead | 1.34 to 1.97, ahead | 1.52 to 2.02, ahead | 1.58 to 1.97, ahead | 1.56 to 1.82, ahead |
| browser | 1.80 to 2.22, ahead | 1.12 to 1.73, ahead | 1.67 to 2.13, ahead | 1.33 to 1.90, ahead | 1.57 to 1.68, ahead |

#### Warmed up: CPU µs per request, median

| | Rattle | Blood | C# | C# AOT | C17 | nginx | nginx x4 | Go | Node | Kestrel | Kestrel AOT |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 3 B | 11.5 | 10.0 | 8.9 | 9.1 | 17.9 | 17.2 | 20.7 | 22.4 | 12.7 | 29.3 | 30.7 |
| 64 KiB | 20.4 | 21.7 | 17.6 | 17.5 | 26.2 | 22.4 | 27.9 | 58.8 | 22.9 | 92.3 | 92.3 |
| 1 MiB | 160.8 | 156.4 | 234.8 | 187.2 | 149.8 | 182.9 | 171.0 | 359.1 | 164.6 | 878.8 | 900.8 |
| 100 open | 10.6 | 10.3 | 9.2 | 9.2 | 18.6 | 17.6 | 22.0 | 23.3 | 13.6 | 31.0 | 31.9 |
| 1000 open | 10.1 | 10.1 | 9.8 | 10.1 | 18.6 | 17.7 | 23.1 | 27.0 | 16.6 | 40.0 | 38.6 |
| browser | 13.6 | 11.6 | 9.5 | 10.7 | 20.9 | 18.7 | 22.0 | 26.7 | 16.4 | 29.9 | 31.6 |

Against one nginx process in the same round. Lowest to highest ratio, and in how many rounds ours was better:

| | Rattle | Blood | C# | C# AOT | C17 |
|---|---|---|---|---|---|
| 3 B | 0.63 to 0.82, ahead | 0.56 to 0.79, ahead | 0.50 to 0.56, ahead | 0.51 to 0.64, ahead | 1.01 to 1.14, behind |
| 64 KiB | 0.84 to 1.16, 10 of 15 | 0.93 to 1.29, 8 of 15 | 0.70 to 1.00, 14 of 15 | 0.72 to 1.03, 13 of 15 | 1.10 to 1.55, behind |
| 1 MiB | 0.78 to 1.36, 10 of 15 | 0.75 to 1.40, 10 of 15 | 0.93 to 1.60, 3 of 15 | 0.84 to 1.52, 7 of 15 | 0.72 to 1.32, 10 of 15 |
| 100 open | 0.59 to 0.72, ahead | 0.54 to 0.77, ahead | 0.50 to 0.55, ahead | 0.51 to 0.63, ahead | 1.00 to 1.12, 1 of 15 |
| 1000 open | 0.51 to 0.68, ahead | 0.51 to 0.75, ahead | 0.50 to 0.64, ahead | 0.51 to 0.62, ahead | 0.96 to 1.10, 1 of 15 |
| browser | 0.69 to 0.83, ahead | 0.58 to 0.90, ahead | 0.48 to 0.60, ahead | 0.53 to 0.76, ahead | 1.07 to 1.15, behind |

### All servers at 40bdc53f, with faster header scans

A [run in CI](../../docs/guide.md#benchmarks-in-ci) on 29 December 2026 ([trials](ci-40bdc53f/)), on three different processors with four CPUs each: an AMD EPYC 9V45, an Intel Xeon 6975P-C and an Intel Xeon 6973P-C. Their hosts took less than 0.01% of the CPU time away. Rattle came from its native compiler. It and Blood now [check a header line eight bytes at a time](#why-does-native-rattle-need-more-cpu-on-amd). Rattle's fewer clock reads landed later and are not in here.

- **With a browser's headers Rattle has caught up.** It needed 1.15 to 1.19 times nginx's CPU on the Xeon 6975P-C [before](#all-servers-with-a-browsers-headers-at-7baaac8d), and 0.99 to 1.03 now. On the EPYC it needs 0.77 to 0.80. **Blood went from 0.94 to 0.99 down to 0.85 or 0.86** on that Xeon and is ahead in every round of all three. C17 is still behind on CPU.
- **Small replies, and 100 or 1,000 open:** Rattle and Blood beat one nginx process on throughput and CPU in every round, for the fifth run in a row. C# did too, except for one round of 15 with 1,000 open, where it served 4% less.
- **64 KiB:** Rattle, Blood and C17 are ahead on throughput in every round. On the EPYC Rattle, Blood and C# also need less CPU. On the two Xeons Rattle is level, C# up to 8% behind and Blood up to 26%.
- **1 MiB** from memory: on the EPYC Rattle and Blood serve twice as much as nginx for less CPU. On the Xeons nginx uses the least, and ours 1.3 to 2.0 times as much.

For the figures just after launch, run `python3 -B -m bench.scale.summary bench/scale/ci-40bdc53f/machine-*`.

#### Warmed up: Requests per second, median

| | Rattle | Blood | C# | C# AOT | C17 | nginx | nginx x4 | Go | Node | Kestrel | Kestrel AOT |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 3 B | 126,279 | 101,844 | 111,580 | 134,056 | 93,552 | 90,358 | 80,328 | 71,828 | 73,978 | 68,537 | 66,492 |
| 64 KiB | 81,214 | 74,117 | 58,180 | 58,252 | 60,288 | 53,425 | 62,831 | 32,409 | 46,992 | 24,301 | 23,564 |
| 1 MiB | 9,199 | 9,051 | 7,664 | 7,638 | 8,823 | 7,206 | 9,582 | 5,915 | 6,544 | 2,586 | 2,584 |
| 100 open | 98,155 | 105,711 | 107,189 | 106,598 | 96,709 | 90,920 | 64,970 | 72,135 | 68,207 | 62,375 | 61,974 |
| 1000 open | 97,434 | 94,240 | 93,656 | 93,693 | 96,946 | 73,021 | 60,879 | 63,243 | 55,553 | 49,295 | 48,607 |
| browser | 105,708 | 84,383 | 107,102 | 95,131 | 85,301 | 67,763 | 71,549 | 68,268 | 61,467 | 66,579 | 62,429 |

Against one nginx process in the same round. Lowest to highest ratio, and in how many rounds ours was better:

| | Rattle | Blood | C# | C# AOT | C17 |
|---|---|---|---|---|---|
| 3 B | 1.26 to 2.23, ahead | 1.09 to 1.76, ahead | 1.17 to 2.00, ahead | 1.35 to 1.99, ahead | 1.02 to 1.66, ahead |
| 64 KiB | 1.46 to 1.90, ahead | 1.23 to 1.87, ahead | 0.94 to 1.43, 6 of 15 | 0.97 to 1.43, 7 of 15 | 1.02 to 1.48, ahead |
| 1 MiB | 0.95 to 2.25, 10 of 15 | 0.91 to 2.29, 10 of 15 | 0.78 to 1.76, 5 of 15 | 0.78 to 1.84, 5 of 15 | 0.90 to 2.29, 9 of 15 |
| 100 open | 1.05 to 1.77, ahead | 1.11 to 1.78, ahead | 1.02 to 2.01, ahead | 1.10 to 1.96, ahead | 1.03 to 1.77, ahead |
| 1000 open | 1.08 to 1.82, ahead | 1.03 to 1.77, ahead | 0.96 to 1.76, 14 of 15 | 0.97 to 1.77, 14 of 15 | 1.05 to 1.81, ahead |
| browser | 1.29 to 2.07, ahead | 1.10 to 1.70, ahead | 1.42 to 2.09, ahead | 1.22 to 1.84, ahead | 1.21 to 1.67, ahead |

#### Warmed up: CPU µs per request, median

| | Rattle | Blood | C# | C# AOT | C17 | nginx | nginx x4 | Go | Node | Kestrel | Kestrel AOT |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 3 B | 10.5 | 9.4 | 8.1 | 7.2 | 16.4 | 10.8 | 14.6 | 23.6 | 13.5 | 25.8 | 27.8 |
| 64 KiB | 17.8 | 19.7 | 17.4 | 17.4 | 24.3 | 18.1 | 21.4 | 62.6 | 21.3 | 103.1 | 106.3 |
| 1 MiB | 180.0 | 186.2 | 206.2 | 203.8 | 181.1 | 136.4 | 125.3 | 373.8 | 152.9 | 1,161.0 | 1,158.4 |
| 100 open | 10.2 | 9.1 | 9.2 | 9.1 | 16.6 | 10.9 | 18.2 | 24.1 | 14.7 | 29.1 | 30.8 |
| 1000 open | 10.1 | 10.3 | 10.4 | 10.3 | 16.6 | 13.4 | 19.5 | 27.4 | 18.1 | 37.7 | 38.4 |
| browser | 14.5 | 11.8 | 9.4 | 10.6 | 20.0 | 14.6 | 17.6 | 26.6 | 16.3 | 28.4 | 30.0 |

Against one nginx process in the same round. Lowest to highest ratio, and in how many rounds ours was better:

| | Rattle | Blood | C# | C# AOT | C17 |
|---|---|---|---|---|---|
| 3 B | 0.67 to 0.99, ahead | 0.57 to 0.88, ahead | 0.51 to 0.76, ahead | 0.51 to 0.70, ahead | 1.03 to 1.55, behind |
| 64 KiB | 0.86 to 1.05, 9 of 15 | 0.92 to 1.26, 6 of 15 | 0.71 to 1.08, 5 of 15 | 0.71 to 1.07, 6 of 15 | 1.09 to 1.41, behind |
| 1 MiB | 0.81 to 1.81, 5 of 15 | 0.80 to 1.84, 5 of 15 | 0.97 to 2.00, 2 of 15 | 0.94 to 1.99, 3 of 15 | 0.78 to 1.77, 5 of 15 |
| 100 open | 0.61 to 0.97, ahead | 0.56 to 0.86, ahead | 0.50 to 0.91, ahead | 0.51 to 0.85, ahead | 1.01 to 1.57, behind |
| 1000 open | 0.56 to 0.84, ahead | 0.57 to 0.87, ahead | 0.57 to 0.99, ahead | 0.56 to 0.96, ahead | 0.98 to 1.48, 2 of 15 |
| browser | 0.77 to 1.04, 8 of 15 | 0.59 to 0.91, ahead | 0.49 to 0.71, ahead | 0.55 to 0.83, ahead | 1.08 to 1.48, behind |
