# How many workers need to wait ahead of demand?

## Expected behavior

Local #257 policy. Keep [§630](../worker_pages/) intact. Test native
2164d601 including #276. Count in-flight accepts before the accept
lock where preparation is possible. Preserve publication, stop,
ordered successors, body credit and RFC 9112 §§6.3, 7.1 and 9.3.
Keep the guarded wait for any worker that served a guest. All 64
workers must still be able to enter different blocking handlers
before any of them can leave.

The earlier disposable gate allowed indices below busy + 2 to enter
the poll. A burst can make another worker commit pages on its first
use. Keep two places open when quiet. Once a worker is busy, try
leaving one extra place open instead of two. No pending timer or
already waiting worker is taken off a poll. This narrows eligibility
for each given busy count. It cannot bound the actual population of
workers or their resident memory across different schedules.

Compare unmodified shipping, the port and the narrower gate in both
orders under the ordinary inherited page policy. Retain cold fixed,
tiny, partial and mixed requests, no warmup, no additional settlement
and no runtime policy changes. Reject quiet growth above 10% at any
later sample, a peak above startup plus 64 MiB, a GET over two
seconds, loss of per-client progress, credit or replies, and failed
stops. Check CPU, memory and reader coverage separately.

**Keep both experiments outside shipping.** The narrower prefix
passed both partial-upload checks that failed on the port.
It cost mixed throughput in both orders, and its reverse mixed run
still failed quiet growth. Both captures and the replay return 1.

| Native build at 2164d601 | Quiet misses / starts | Peak misses | Mixed active replies/s, first / review |
|---|---:|---:|---:|
| Shipping | 7 / 8 | 2 | 1,562 / 1,240 |
| Port of §630 | 3 / 8 | 0 | 1,186 / 1,256 |
| Narrower gate | 1 / 8 | 0 | 1,036 / 1,075 |

[Mechanism and assumptions](CHECKS.md) · [Reproduction](CHECKS.md#reproduction) ·
[All starts](#cold-starts) · [Delivery and CPU](#work-completed-before-settlement)

## What did the change cost?

In [first](first/) shipping ran before the port and then the
narrower gate on each workload. Codex `root` ran [review](review/)
in the opposite order from a separate e83365e6 archive on the
same host and checked the six native executables against their
verdicts and hashes. Both gated builds use the same library. The
only change between the two measured adapters is the choice of
eligible worker indices. The other changes relative to shipping
include buffer staging and guarded returns.

First mixed served 19,493 replies on shipping, 15,097 on the
port and 12,919 with the narrower gate. Active server CPU was
16.62, 16.15 and 16.26 seconds respectively. Thus narrowing cost
**17.7% more active server CPU per reply** relative to the port.
Worst period GET p99 went from 112 to 201 ms. The driver's active
thread spent 6.89 and 6.99 seconds on CPU and 2.87 and 2.81
seconds waiting to be scheduled. First mixed had five more
distinct readers on the port and finished just 36 KiB higher.
The narrower gate saved more on partial, ending 320 KiB lower
for the same 144 completed replies.

Reverse mixed still favored the port on delivery. Narrow served
14,115 replies to the port's 15,429. CPU per reply changed little
(1,103 vs 1,097 µs) but GET p99 again rose (129 vs 101 ms).
The driver used 6.76 vs 6.77 seconds of CPU and waited 3.00 vs
3.27 seconds to run. Rates count only active work. The host was
shared and each start had different scheduling and demand. There
is no evidence of a speedup.

## What repeated?

The change kept both partial-upload starts within the quiet
limit. The port missed by 124 KiB in first and 50 in review.
Its entire 348 and 284 KiB increases appeared in anonymous
mappings marked `nh` (no huge pages). Narrow grew 4 and 100 KiB
from first to last. In first it added eight readers after the
initial period, only one fewer than the port, yet the change in
residency was 344 KiB smaller. In review it added no readers,
against ten on the port. The two counts alone cannot explain
what those mappings contain.

All six fixed-count comparisons ended with fewer tasks that
had read bytes on narrow. In first fixed the final RSS was
still 4 KiB **higher** on narrow. Smaller worker coverage
does not guarantee a smaller working set or a larger margin.

In reverse mixed, narrow grew from **4,164 to 5,980 KiB**.
Three tasks first read bytes during the second period.
Anonymous huge pages rose 2,048 KiB and `nh` RSS fell 232.
The port also missed mixed in reverse. No new readers were
needed for growth there. Anonymous huge pages rose 4,096 KiB
and `nh` RSS rose 120. Both observations fit a zero residual
under the arithmetic check below. The actual gaps remain
1,400 and 3,777 KiB. Keep [both misses](review/inherit/quiet.jsonl).

A mapping class cannot identify a worker heap or the allocation
that made it resident. Neither order observed a switch in page
policy. To separate eligibility from delayed activation, compare
these **same** two adapters under the listener-only control from
[§630](../worker_pages/). Keep the ordinary starts, especially
the mixed delivery cost, and retain the original limits.

Across 66 periods there were 97,324 checked successes, 7,854
resets, 349 cuts, 983 refusals and zero unexpected errors.
The slowest small GET took 586.03 ms. Each steady mixed
client completed at least 208 requests in each period.
The largest sampler gap was 370.89 ms. All 90 observations
of the client and listener page flags showed inherited
eligibility. The 54 fixed-count periods imply six or seven
credit polls each under the [byte assumptions](CHECKS.md#evidence-and-counterexamples).

## Did a later poll change the handling of a guest?

[Four held connections](wake.jsonl) gave a direct check of the
intended difference. Before each connect, two, three, four and
four threads respectively had entered epoll on the port. On
the narrower gate, those counts were two, two, three and four,
matching the [Lean prefix](Prefix.lean) for that schedule.
The worker that read the fourth marker on the port entered its
first poll before the first connect. Counting readers alone
would miss that.

[Fourteen handover schedules](transfer.jsonl) passed. After
preparation the replacement served client 3 in both the spare
and racing schedules. The old generation still answered client
1. Direct stop lost its partial head. In the two-slot case
clients 1 and 3 stayed with the old generation while client 5
reached the replacement. The other partial connection ended
with EOF. These are specific executions. In particular, the
racing case could also have gone to the old generation.

The three open-peer stops took 114.59, 116.21 and 115.08 ms
on [shipping](shipping-waits.jsonl), the [port](port-waits.jsonl)
and [narrow](narrow-waits.jsonl). Each gated two-worker trace
had one 4,718,592-byte unmap after expiry. In the separate
[port](port-timers.jsonl) and [narrow](narrow-timers.jsonl)
blocking tests all four workers reached timeout before the next
wave. This cannot show that timer cleanup kept up in mixed traffic.

All 12 held-credit cases and 21 pause probes passed. In the
eligible fixed and chunked cases, each gated adapter mapped a
single 512 KiB unit at the pause and preserved resumed read
widths. Counts are positive socket reads including probes.

| Prefix in bytes | [Shipping](shipping-trace.jsonl) | [Port](port-trace.jsonl) | [Narrow](narrow-trace.jsonl) |
|---|---:|---:|---:|
| Fixed 16,383 | 12 | 14 | 14 |
| Fixed 16,384 twice | 15 | 15 | 15 |
| Fixed 32,768 | 13 | 14 | 14 |
| Chunked 16,383 | 14 | 16 | 16 |
| Chunked 16,384 twice | 17 | 17 | 17 |
| Chunked 32,768 | 15 | 16 | 16 |
| Small fixed 16,384 twice | 14 | 20 | 20 |

Both blocking adapters admitted one and 64 handlers through two
waves on reused connections. In [first](first/leaders.jsonl) the
last client led each full wave. In [review](review/leaders.jsonl)
one port wave had leader 62 instead of 63. The held probe checks
capacity, without promising an arrival order. Codex `root` also
reproduced the 13 gate tests, both TLC scopes and all seven
counterexamples from 0850bd3e. At b9e2fb07 the reviewer matched
the control files and executable hashes and independently replayed
the raw captures with Lean, retaining all 11 misses. There was
no sustained test.

## Cold starts

All sizes below are KiB. Gap is the largest saving needed to
satisfy 110% of the first quiet value at **every** subsequent
sample. Residual applies the same test after arithmetically
subtracting any increase in anonymous huge pages at each
sample separately. This does not change the verdict. Peak
includes both the driver and an independent sampler. First
reads count tasks first seen with positive read bytes in
each period, including probes. They do not identify a guest,
a specific allocation or a particular worker index.

Active rates and server CPU per reply use the sum of replies
over active periods. Total cost includes startup, settlement
and stop. The driver records active-thread CPU and time
runnable but waiting. GET p99 is the worst period. The
fixed-count groups have three periods each. Mixed has two
five-second periods plus time to complete pending work.

| Order, work, arm | Quiet KiB | Huge KiB | First reads | Gap / residual KiB | Driver / sampler / limit KiB |
|---|---|---|---|---:|---:|
| first fixed shipping | 34360 → 45128 → 56052 | 0 → 0 → 0 | 29 → 9 → 0 | 18256 / 18256 | 56052 / 56048 / 67216 |
| first fixed port | 2572 → 2688 → 2672 | 0 → 0 → 0 | 27 → 0 → 2 | 0 / 0 | 32984 / 33228 / 67248 |
| first fixed narrow | 2448 → 2488 → 2676 | 0 → 0 → 0 | 21 → 2 → 2 | 0 / 0 | 36636 / 36836 / 67252 |
| first tiny shipping | 3712 → 3800 → 3980 | 0 → 0 → 0 | 38 → 0 → 2 | 0 / 0 | 3980 / 3976 / 67228 |
| first tiny port | 2300 → 2288 → 2308 | 0 → 0 → 0 | 35 → 2 → 1 | 0 / 0 | 3460 / 3712 / 67252 |
| first tiny narrow | 2192 → 2220 → 2176 | 0 → 0 → 0 | 22 → 5 → 0 | 0 / 0 | 2864 / 3176 / 67248 |
| first partial shipping | 29804 → 39448 → 42760 | 0 → 0 → 0 | 37 → 3 → 6 | 9976 / 9976 | 42760 / 42756 / 67228 |
| first partial port | 2240 → 2512 → 2588 | 0 → 0 → 0 | 28 → 8 → 1 | 124 / 124 | 32688 / 32884 / 67256 |
| first partial narrow | 2264 → 2340 → 2268 | 0 → 0 → 0 | 22 → 6 → 2 | 0 / 0 | 35928 / 36220 / 67256 |
| first mixed shipping | 72004 → 96460 | 0 → 0 | 64 → 0 | 17256 / 17256 | 96460 / 96456 / 67232 |
| first mixed port | 4388 → 4360 | 0 → 0 | 51 → 1 | 0 / 0 | 40604 / 40828 / 67200 |
| first mixed narrow | 4092 → 4324 | 0 → 0 | 47 → 0 | 0 / 0 | 40916 / 41188 / 67256 |
| review fixed narrow | 2528 → 2496 → 2616 | 0 → 0 → 0 | 21 → 0 → 1 | 0 / 0 | 32860 / 33008 / 67248 |
| review fixed port | 2684 → 2676 → 2764 | 0 → 0 → 0 | 22 → 8 → 3 | 0 / 0 | 36952 / 37164 / 67248 |
| review fixed shipping | 37460 → 47556 → 62300 | 0 → 0 → 0 | 38 → 5 → 0 | 21094 / 21094 | 62300 / 62296 / 67224 |
| review tiny narrow | 2044 → 2084 → 2136 | 0 → 0 → 0 | 14 → 3 → 5 | 0 / 0 | 2804 / 2928 / 67252 |
| review tiny port | 2344 → 2300 → 2292 | 0 → 0 → 0 | 37 → 2 → 0 | 0 / 0 | 3488 / 3792 / 67252 |
| review tiny shipping | 3716 → 4016 → 4124 | 0 → 0 → 0 | 38 → 4 → 1 | 37 / 37 | 4124 / 4120 / 67228 |
| review partial narrow | 2272 → 2304 → 2372 | 0 → 0 → 0 | 23 → 0 → 0 | 0 / 0 | 28376 / 28584 / 67248 |
| review partial port | 2344 → 2508 → 2628 | 0 → 0 → 0 | 25 → 8 → 2 | 50 / 50 | 36612 / 36996 / 67252 |
| review partial shipping | 32848 → 35796 → 43264 | 0 → 0 → 0 | 39 → 7 → 3 | 7132 / 7132 | 43264 / 43260 / 67232 |
| review mixed narrow | 4164 → 5980 | 0 → 2048 | 43 → 3 | 1400 / 0 | 49560 / 49816 / 67248 |
| review mixed port | 4392 → 8608 | 0 → 4096 | 54 → 0 | 3777 / 0 | 42432 / 42668 / 67252 |
| review mixed shipping | 81816 → 100520 | 0 → 0 | 59 → 1 | 10523 / 10523 | 100520 / 100516 / 67228 |

### Mixed quiet snapshots

| Order, work, arm | Other RSS KiB | hg RSS KiB | nh RSS KiB | VmRSS minus smaps KiB | New / returning in second |
|---|---|---|---|---|---:|
| first mixed shipping | 72004 → 96460 | 0 → 0 | 36204 → 42844 | 0 → 0 | 0 / 60 |
| first mixed port | 4388 → 4360 | 0 → 0 | 3348 → 3320 | 0 → 0 | 1 / 51 |
| first mixed narrow | 4092 → 4324 | 0 → 0 | 3052 → 3284 | 0 → 0 | 0 / 47 |
| review mixed narrow | 4164 → 3932 | 0 → 2048 | 3128 → 2896 | 0 → 0 | 3 / 43 |
| review mixed port | 4392 → 4512 | 0 → 4096 | 3356 → 3476 | 0 → 0 | 0 / 48 |
| review mixed shipping | 81816 → 100520 | 0 → 0 | 38492 → 42452 | 0 → 0 | 1 / 55 |

### Work completed before settlement

| Order, work, arm | Replies | Active replies/s | Active / total server µs per reply | GET p99 ms | Driver CPU / wait ms |
|---|---:|---:|---:|---:|---:|
| first fixed shipping | 144 | 123.2 | 9846.3 / 10739.3 | 338.98 | 793 / 228 |
| first fixed port | 144 | 108.1 | 12046.1 / 12904.7 | 140.53 | 985 / 244 |
| first fixed narrow | 144 | 153.1 | 8702.6 / 9445.7 | 156.14 | 682 / 157 |
| first tiny shipping | 144 | 878.2 | 663.4 / 1249.7 | 27.58 | 71 / 29 |
| first tiny port | 144 | 627.9 | 1294.1 / 2033.6 | 25.15 | 109 / 32 |
| first tiny narrow | 144 | 1210.2 | 355.9 / 1502.2 | 17.88 | 54 / 17 |
| first partial shipping | 144 | 255.6 | 5664.1 / 6122.5 | 22.35 | 279 / 104 |
| first partial port | 144 | 167.7 | 8387.9 / 9275.0 | 33.34 | 461 / 176 |
| first partial narrow | 144 | 200.4 | 8242.9 / 8939.5 | 15.67 | 289 / 60 |
| first mixed shipping | 19493 | 1562.3 | 852.7 / 859.4 | 55.08 | 6709 / 3139 |
| first mixed port | 15097 | 1185.6 | 1069.8 / 1079.0 | 112.27 | 6893 / 2868 |
| first mixed narrow | 12919 | 1035.7 | 1258.7 / 1266.5 | 201.36 | 6989 / 2813 |
| review fixed narrow | 144 | 102.4 | 10673.9 / 12002.7 | 193.4 | 1146 / 162 |
| review fixed port | 144 | 151.5 | 10244.9 / 11111.2 | 253.73 | 689 / 224 |
| review fixed shipping | 144 | 266.1 | 5842.0 / 7642.0 | 89.62 | 231 / 223 |
| review tiny narrow | 144 | 842.1 | 539.6 / 1069.3 | 25.61 | 86 / 19 |
| review tiny port | 144 | 866.0 | 833.6 / 1877.8 | 23.75 | 88 / 27 |
| review tiny shipping | 144 | 1098.6 | 580.2 / 1009.0 | 21.78 | 67 / 19 |
| review partial narrow | 144 | 170.6 | 8476.4 / 9133.5 | 23.5 | 460 / 74 |
| review partial port | 144 | 96.5 | 17848.8 / 18799.5 | 57.52 | 668 / 163 |
| review partial shipping | 144 | 234.6 | 6444.3 / 7511.0 | 21.81 | 289 / 153 |
| review mixed narrow | 14115 | 1074.9 | 1103.4 / 1114.3 | 129.08 | 6756 / 3002 |
| review mixed port | 15429 | 1256.4 | 1097.4 / 1104.8 | 101.01 | 6771 / 3265 |
| review mixed shipping | 17679 | 1239.8 | 950.2 / 958.5 | 70.0 | 6439 / 3669 |
