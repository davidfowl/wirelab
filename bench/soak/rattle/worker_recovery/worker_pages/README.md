# Can an upload resume at the usual read width?

## Expected behavior

[Worker recovery #257](https://github.com/davidfowl/wirelab/issues/257).
Keep the RFC 9112 §§6.3, 7.1 and 9.3 request boundaries and ordered
successors. A charge covers the paused vector until completion or
cancellation. Keep one reservation across both pauses. Use 64 workers
and require all 64 to reach separate blocked handlers when necessary.

[On the previous listener](../resident_entry/) an upload paused after
16–32 KiB could leave the allocating worker's heap. The 256 KiB
capacity request mapped a 512 KiB unit, yet the resumed body needed
five more reads in each of four probes than the older staged build.
Once a buffered append crosses the local limit, request the space
the ordinary staged append would request then. Keep the previous
16× bound on requested capacity with the eight-byte floor. Keep the
direct-read guard and every small-grant decision unchanged.

Test the unmodified post-#323 listener and a disposable build with
that repair, the earlier guarded idle release, and the [gate for
inactive workers](../active_return/). Compare the same binaries
under inherited eligibility and the [listener-only Linux control](../process_pages/).
Read the setting back on the actual listener and keep the client
eligible throughout. Require zero anonymous huge pages in every
disabled quiet snapshot. Keep all ordinary limits regardless of
policy. No change to any machine setting.

Keep cold fixed, tiny, partial and mixed bursts. Reject a later
quiet reading above 110% of first quiet, a sampled peak above
startup plus 64 MiB, slow GETs over two seconds, lost progress or
credit, incorrect replies and unclean exits. No additional waits,
warmup, change to workloads, or sustained load.

**Retain the resumed-read repair for further tests. Reject the
combined candidate for shipping.** The unmodified listener missed
quiet growth on 15 of 16 starts. The candidate missed four of 16
and passed all sampled peaks. Every ordinary mixed start exceeded
peak. Both captures and the replay exited 1 for the 19 misses in
32 starts. The repaired append restored
the expected read widths at the selected boundaries.
No change here goes into the library.

[Design and proof limits](CHECKS.md) · [Reproduction](CHECKS.md#reproduction) ·
[All 32 cold starts](#cold-starts) · [Active CPU and progress](#work-completed-before-settlement)

## Five fewer reads at each eligible pause

[The old staged path](../resident_entry/previous-trace.jsonl)
and the [first promotion](../resident_entry/handoff-trace.jsonl)
supply historical controls. The [current shipping](shipping-trace.jsonl)
and [repaired handoff](handoff-trace.jsonl) columns use the native
binaries from this comparison. Counts include positive reads of
headers and probes. All 14 current cases retained the credit
and exact checksum through reuse, then closed both connections.
All four eligible handoff cases mapped one 512 KiB unit at the
pause, with no remap. The other three kept the staged read counts.
Neither baseline is a paired run of the new build minus this patch.

| Prefix in bytes | Shipping | Staged | First promotion | Handoff |
|---|---:|---:|---:|---:|
| Fixed 16,383 | 12 | 14 | 14 | 14 |
| Fixed 16,384 twice | 15 | 15 | 20 | 15 |
| Fixed 32,768 | 13 | 14 | 19 | 14 |
| Chunked 16,383 | 14 | 16 | 16 | 16 |
| Chunked 16,384 twice | 17 | 17 | 22 | 17 |
| Chunked 32,768 | 15 | 16 | 21 | 16 |
| Small fixed 16,384 twice | 14 | 20 | 20 | 20 |

After the last pause, the resumed offers in each eligible case
began 8, 16, 32, 64, 64, 64 KiB, followed by a shorter direct
offer. The earlier promotion fell back to 8 KiB at the sixth read.
The [controlled edit](test_pages.py) enlarges a late offer by one
byte. Mapping and credit checks still pass. The width projection
rejects the altered sequence. Conversely, the older staged listener
matches the widths without mapping at the pause. Counts depend on
how the stream is split and do not measure a speedup.

Both [shipping](shipping-waits.jsonl) and [candidate](handoff-waits.jsonl)
open-peer stops took about 117 ms. With two candidate workers the
wait trace recorded one 4,718,592-byte unmap after expiry. It
cannot identify the worker that last used that block. Both cold
policies use untraced executables and separate starts.

## Memory after the last response

In [first](first/) the unmodified build ran first in each pair.
Codex `root` independently ran [review](review/) on the same host
from a separate dc4833e0 archive. The reviewer rebuilt the launcher
byte for byte and checked both native binaries and the blocking
adapter against the saved hashes and compiler verdicts. Review
reversed both policies and builds on CPUs 2–4. The reviewer also
matched all 25 data files to the raw captures, passed all 13
worker_pages tests and reproduced all 19 misses from 7c1a4201.

In [first mixed](first/inherit/quiet.jsonl) the candidate went
from 4,500 to 14,600 KiB. Its 57 second-period readers had all
read in period one. Huge pages rose 10,240 KiB while other RSS
fell 140 KiB. Summed mapping size **fell** 2,048 KiB. This
explains the entire observed step without an increase in virtual
size. It does not show that any particular object was kept or
that a worker returned a segment.

[Disabling transparent huge pages](first/disable/quiet.jsonl)
removed that source of resident memory. On the candidate, quiet
RSS still rose 660 KiB to 4,928. All 660 KiB appeared in unnamed
`nh` regions. Six tasks began reading. The remaining gap was
234 KiB. The same build in [reverse](review/disable/quiet.jsonl)
gained two readers but fell 348 KiB to 4,420. No new readers
are necessary for growth, and their presence cannot predict it.

All four disabled candidate starts passed on review. In first,
partial and mixed failed. No disabled snapshot of either build
contained anonymous huge pages. The candidate's disabled mixed
peak was 39,468 KiB in first and 45,312 in review. It delivered
15,236 and 18,864 replies respectively. Both orders had a
different client CPU and runnable wait profile. The two runs
do not establish a deployment speedup.

The candidate also passed all four starts with inherited
eligibility in [review](review/inherit/), with no huge pages at
any quiet snapshot. Its mixed quiet value rose 308 KiB even
with no new readers. First had two misses per policy. With
inherited eligibility fixed needed 14 KiB and mixed 9,650 KiB.
With eligibility disabled partial needed 50 KiB and mixed
234 KiB. Policy alone cannot account for this variation.

Relative to shipping, active mixed throughput fell with inherited
eligibility in both orders, from 999.5 to 922.2 and 1,547.4 to
1,162.2 replies/s. With the listener-only control it rose from
714.7 to 1,234.8 and 1,044.0 to 1,322.0. The sign of the GET p99
change reversed too. In the inherited comparison active server
CPU per reply fell in first and rose in review. Fewer reads at a
forced pause do not imply better throughput across a mixed run.

Across 88 periods there were 120,664 checked successes, 9,931
resets, 470 cuts, 1,144 refusals and zero unexpected errors. The
slowest small GET took 654.25 ms. Every mixed steady client
completed at least 158 requests per period. Peak sampler gaps
reached 457.46 ms. Fixed-count byte totals imply five to seven
credit polls per period under the [measurement assumptions](CHECKS.md#checks-and-limits). The
[original](first/leaders.jsonl) and [reverse](review/leaders.jsonl)
barriers had leaders 0 with one worker and 63 with 64 both times.

The next comparison should keep the corrected append and page
policy fixed while isolating the gate. In particular, the new
readers in disabled mixed suggest measuring retained memory at
equal reader coverage. The published cold comparisons must stay
in place. Neither a warm baseline nor removing observed huge
pages arithmetically would establish recovery.

## Scope of these measurements

Both orders use the same host and the same compiler verdicts.
The shipping binary is unmodified. `handoff` means the combined
staging, idle guard, gate and resumed-read change. `inherit` and
`disable` use identical binaries within a build. Only the process
policy changes deliberately. Independent starts need not have
the same work, timing, initial memory, workers or allocation order.
Do not infer a per-allocation saving from the difference between
two processes. In particular, a lower RSS with no huge pages
can reflect a different amount of completed work.

The asynchronous observer reads status and smaps_rollup sequentially.
The highest driver value includes settlement. Sampler peak includes
cumulative high-water marks and any paused-body peaks. Gap is the
largest whole KiB saving needed at any later quiet reading, with
the actual first one held fixed. Residual applies only the arithmetic
control of removing the increase in anonymous huge pages at each
later reading before taking the maximum. The older 12 KiB
[middle-reading counterexample](../shared_idle/#how-much-could-huge-pages-explain)
and the [late unmap](../resident_entry/handoff-exit.jsonl) remain
in the regression checks.

Active rate and server CPU per reply use total completions across
the active periods and exclude settlement. Total server CPU includes
startup and shutdown as well. GET p99 is the worst period p99.
Driver CPU and time runnable but waiting cover its active thread.
Both processes share scheduling with the sampler and other jobs.
The fixed-count groups have three periods. Mixed uses two periods
of five seconds each plus completion of outstanding waves.

The incoming #276 change in 35bd8677 adds preparation state to the
room and checks around accept. Ordinary graceful startup supplies
no preparation window, but layout and loads changed. Applying the
old [activation change](../active_return/active.patch) after the
earlier overlays in a disposable 35bd8677 archive fails at
`room.rs:656`. Port the gate around the new constructor and accept
accounting before repeating. No results here cover the later source.

## Cold starts

| Order, policy, work, arm | Quiet KiB | Huge KiB | Gap / residual KiB | Driver / sampler / limit KiB |
|---|---|---|---:|---:|
| first inherit fixed shipping | 31232 → 44332 → 53096 | 0 → 0 → 0 | 18741 / 18741 | 53096 / 53092 / 67228 |
| first inherit fixed handoff | 2460 → 2568 → 2720 | 0 → 0 → 0 | 14 / 14 | 36632 / 36776 / 67252 |
| first inherit tiny shipping | 3668 → 4032 → 4368 | 0 → 0 → 0 | 334 / 334 | 4368 / 4364 / 67228 |
| first inherit tiny handoff | 2260 → 2228 → 2292 | 0 → 0 → 0 | 0 / 0 | 3396 / 3688 / 67248 |
| first inherit partial shipping | 34060 → 39460 → 46292 | 0 → 0 → 0 | 8826 / 8826 | 46292 / 46288 / 67232 |
| first inherit partial handoff | 2524 → 2404 → 2564 | 0 → 0 → 0 | 0 / 0 | 36656 / 36888 / 67252 |
| first inherit mixed shipping | 75252 → 92532 | 0 → 0 | 9755 / 9755 | 92532 / 92528 / 67192 |
| first inherit mixed handoff | 4500 → 14600 | 0 → 10240 | 9650 / 0 | 48960 / 48960 / 67148 |
| first disable fixed shipping | 19952 → 35328 → 40516 | 0 → 0 → 0 | 18569 / 18569 | 40516 / 40512 / 67228 |
| first disable fixed handoff | 2580 → 2760 → 2620 | 0 → 0 → 0 | 0 / 0 | 32716 / 32888 / 67248 |
| first disable tiny shipping | 3652 → 4064 → 4132 | 0 → 0 → 0 | 115 / 115 | 4132 / 4128 / 67224 |
| first disable tiny handoff | 2284 → 2268 → 2284 | 0 → 0 → 0 | 0 / 0 | 3424 / 3616 / 67252 |
| first disable partial shipping | 24076 → 29940 → 40780 | 0 → 0 → 0 | 14297 / 14297 | 40780 / 40776 / 67220 |
| first disable partial handoff | 2268 → 2432 → 2544 | 0 → 0 → 0 | 50 / 50 | 32344 / 32580 / 67252 |
| first disable mixed shipping | 54088 → 70700 | 0 → 0 | 11204 / 11204 | 70700 / 70696 / 66752 |
| first disable mixed handoff | 4268 → 4928 | 0 → 0 | 234 / 234 | 39000 / 39468 / 67248 |
| review disable fixed handoff | 2600 → 2560 → 2748 | 0 → 0 → 0 | 0 / 0 | 36356 / 36816 / 67252 |
| review disable fixed shipping | 29224 → 39664 → 51456 | 0 → 0 → 0 | 19310 / 19310 | 51456 / 51452 / 67224 |
| review disable tiny handoff | 2276 → 2348 → 2304 | 0 → 0 → 0 | 0 / 0 | 3564 / 3784 / 67252 |
| review disable tiny shipping | 3668 → 3808 → 4036 | 0 → 0 → 0 | 2 / 2 | 4036 / 4032 / 67180 |
| review disable partial handoff | 2472 → 2268 → 2568 | 0 → 0 → 0 | 0 / 0 | 32564 / 32976 / 67248 |
| review disable partial shipping | 33436 → 38148 → 42452 | 0 → 0 → 0 | 5673 / 5673 | 42452 / 42448 / 67224 |
| review disable mixed handoff | 4768 → 4420 | 0 → 0 | 0 / 0 | 44936 / 45312 / 67248 |
| review disable mixed shipping | 77360 → 88192 | 0 → 0 | 3096 / 3096 | 88192 / 88188 / 67228 |
| review inherit fixed handoff | 2576 → 2600 → 2632 | 0 → 0 → 0 | 0 / 0 | 36716 / 36948 / 67248 |
| review inherit fixed shipping | 33212 → 47748 → 51580 | 0 → 0 → 0 | 15047 / 15047 | 51580 / 51576 / 67224 |
| review inherit tiny handoff | 2240 → 2348 → 2320 | 0 → 0 → 0 | 0 / 0 | 5080 / 5372 / 67252 |
| review inherit tiny shipping | 3708 → 3768 → 4076 | 0 → 0 → 0 | 0 / 0 | 4076 / 4072 / 67224 |
| review inherit partial handoff | 2276 → 2260 → 2452 | 0 → 0 → 0 | 0 / 0 | 36800 / 37032 / 67252 |
| review inherit partial shipping | 33428 → 41648 → 46036 | 0 → 0 → 0 | 9266 / 9266 | 46036 / 46032 / 67224 |
| review inherit mixed handoff | 3960 → 4268 | 0 → 0 | 0 / 0 | 37664 / 37936 / 67252 |
| review inherit mixed shipping | 85472 → 94480 | 0 → 0 | 461 / 461 | 94480 / 94476 / 67228 |

### Mixed quiet snapshots

| Order, policy, work, arm | Other RSS KiB | hg RSS KiB | nh RSS KiB | VmRSS minus smaps KiB | New / returning in second |
|---|---|---|---|---|---:|
| first inherit mixed shipping | 75252 → 92532 | 0 → 0 | 33768 → 40772 | 0 → 0 | 7 / 54 |
| first inherit mixed handoff | 4500 → 4360 | 0 → 10240 | 3460 → 3320 | 0 → 0 | 0 / 57 |
| first disable mixed shipping | 54088 → 70700 | 0 → 0 | 32948 → 41028 | 0 → 0 | 2 / 56 |
| first disable mixed handoff | 4268 → 4928 | 0 → 0 | 3232 → 3892 | 0 → 0 | 6 / 47 |
| review disable mixed handoff | 4768 → 4420 | 0 → 0 | 3732 → 3384 | 0 → 0 | 2 / 51 |
| review disable mixed shipping | 77360 → 88192 | 0 → 0 | 35620 → 43348 | 0 → 0 | 0 / 58 |
| review inherit mixed handoff | 3960 → 4268 | 0 → 0 | 2924 → 3232 | 0 → 0 | 0 / 51 |
| review inherit mixed shipping | 85472 → 94480 | 0 → 0 | 36576 → 42456 | 0 → 0 | 2 / 54 |

### Work completed before settlement

| Order, policy, work, arm | Replies | Active replies/s | Active / total server µs per reply | GET p99 ms | Driver CPU / wait ms |
|---|---:|---:|---:|---:|---:|
| first inherit fixed shipping | 144 | 112.1 | 8489.1 / 9654.6 | 122.72 | 1032 / 178 |
| first inherit fixed handoff | 144 | 132.3 | 10708.9 / 12207.5 | 172.92 | 651 / 322 |
| first inherit tiny shipping | 144 | 624.0 | 1243.4 / 1815.8 | 38.34 | 137 / 21 |
| first inherit tiny handoff | 144 | 1094.3 | 535.8 / 1400.9 | 24.44 | 69 / 4 |
| first inherit partial shipping | 144 | 127.0 | 8626.0 / 9688.0 | 43.17 | 609 / 57 |
| first inherit partial handoff | 144 | 177.3 | 7637.2 / 9086.9 | 21.33 | 350 / 75 |
| first inherit mixed shipping | 12230 | 999.5 | 1480.9 / 1506.5 | 92.62 | 5986 / 4262 |
| first inherit mixed handoff | 11524 | 922.2 | 1390.0 / 1401.6 | 163.02 | 6098 / 3714 |
| first disable fixed shipping | 144 | 120.2 | 8391.8 / 8973.4 | 250.25 | 935 / 187 |
| first disable fixed handoff | 144 | 238.4 | 5601.8 / 6371.3 | 77.71 | 391 / 184 |
| first disable tiny shipping | 144 | 1307.0 | 405.4 / 987.3 | 18.07 | 55 / 10 |
| first disable tiny handoff | 144 | 1026.2 | 698.9 / 2142.3 | 20.67 | 73 / 22 |
| first disable partial shipping | 144 | 186.3 | 7072.6 / 8025.1 | 29.95 | 453 / 117 |
| first disable partial handoff | 144 | 106.8 | 10184.5 / 11060.2 | 95.25 | 654 / 211 |
| first disable mixed shipping | 9187 | 714.7 | 1593.7 / 1607.7 | 340.03 | 5820 / 4040 |
| first disable mixed handoff | 15236 | 1234.8 | 1097.8 / 1112.8 | 98.64 | 6674 / 3321 |
| review disable fixed handoff | 144 | 93.0 | 9489.5 / 11503.9 | 253.33 | 1167 / 227 |
| review disable fixed shipping | 144 | 124.1 | 10827.2 / 12569.9 | 160.64 | 900 / 113 |
| review disable tiny handoff | 144 | 640.4 | 1287.6 / 3571.2 | 26.65 | 94 / 50 |
| review disable tiny shipping | 144 | 1075.2 | 650.3 / 1228.4 | 21.14 | 66 / 26 |
| review disable partial handoff | 144 | 163.2 | 7181.9 / 8853.9 | 29.6 | 558 / 48 |
| review disable partial shipping | 144 | 182.4 | 8506.5 / 11012.7 | 36.76 | 416 / 217 |
| review disable mixed handoff | 18864 | 1322.0 | 882.1 / 894.9 | 75.62 | 6273 / 3501 |
| review disable mixed shipping | 13199 | 1044.0 | 1199.2 / 1231.2 | 190.85 | 6346 / 3628 |
| review inherit fixed handoff | 144 | 107.1 | 12341.3 / 13521.0 | 155.95 | 1012 / 222 |
| review inherit fixed shipping | 144 | 93.5 | 14952.5 / 15844.8 | 199.41 | 1000 / 394 |
| review inherit tiny handoff | 144 | 728.0 | 872.2 / 2206.9 | 28.98 | 113 / 18 |
| review inherit tiny shipping | 144 | 1056.3 | 459.9 / 1463.2 | 15.93 | 87 / 12 |
| review inherit partial handoff | 144 | 139.6 | 9371.8 / 10968.0 | 85.03 | 450 / 219 |
| review inherit partial shipping | 144 | 249.5 | 5349.8 / 5880.1 | 20.62 | 293 / 99 |
| review inherit mixed handoff | 16883 | 1162.2 | 966.4 / 972.5 | 102.63 | 6964 / 2986 |
| review inherit mixed shipping | 20085 | 1547.4 | 905.8 / 913.8 | 101.74 | 6301 / 3593 |
