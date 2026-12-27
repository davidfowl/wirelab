# Can the public libraries serve GETs during six incomplete uploads?

[Issue #325](https://github.com/davidfowl/wirelab/issues/325) ·
[Original scheduling experiment](../rattle/worker_recovery/progress/) ·
[Raw records](runs/) · [Checker](replay.py) · [Lean](Held.lean)

**Every GET completed during the six pauses.** The three servers
verified 5,832 counted replies, including 3,240 steady GETs across
162 waves. Every period returned all 32 MiB of credit. The slowest
GET took 124.71 ms from write entry. The longest interval from the
parent trigger through verification was 251.29 ms.

**17 of 18 starts failed a resource check.** Quiet RSS grew more than
10% in 16 of 18 starts. In two C# chunked starts the quiet thread
count rose from 22 to 27. One of those also missed memory growth.
The [thread follow-up](threads/) repeated each framing twice per
process. No start exceeded its peak budget. Keep exit status 1. Three periods
do not distinguish a rising baseline during startup from a leak.

| Framing | Server | Server µs/reply | Replies/s | GET ms | From trigger ms | Worst-period p99 ms |
|---|---|---:|---:|---:|---:|---:|
| Fixed | C# | 5,732 | 315 | 4.489 | 50.757 | 38.43 |
| Fixed | Blood | 4,246 | 405 | 1.347 | 32.632 | 13.48 |
| Fixed | Rattle | 3,314 | 425 | 0.732 | 18.926 | 9.38 |
| Chunked | C# | 7,712 | 217 | 2.010 | 44.559 | 6.89 |
| Chunked | Blood | 4,073 | 396 | 1.394 | 29.326 | 8.66 |
| Chunked | Rattle | 3,339 | 428 | 0.723 | 27.772 | 6.36 |

| Framing | Server | Peak KiB | Final quiet KiB | Growth misses | Thread misses |
|---|---|---:|---:|---:|---:|
| Fixed | C# | 134,432 | 128,636 | 3/3 | 0/3 |
| Fixed | Blood | 35,860 | 11,588 | 3/3 | 0/3 |
| Fixed | Rattle | 49,356 | 49,356 | 3/3 | 0/3 |
| Chunked | C# | 136,444 | 129,140 | 1/3 | 2/3 |
| Chunked | Blood | 37,956 | 14,016 | 3/3 | 0/3 |
| Chunked | Rattle | 48,664 | 48,664 | 3/3 | 0/3 |

Each row covers three fresh processes. For each framing every server
ran first, second and third once. GET and trigger columns use medians
over 540 requests. Other measurements are medians over three starts.
The p99 rank is the maximum of 60 GETs per period. We take the worst
of each start's three periods before taking the median.

Server CPU and reply rate divide active process CPU by 324 counted
replies and 324 by active wall seconds respectively. Both include
connection setup, controls and checksum work. The rate also reflects
the client pauses. The two client processes share the four-CPU quota
with the server. Their CPU is excluded from the server clock. Raw
[start records](runs/starts.csv) also include whole-process CPU through
shutdown. These short runs include startup effects and provide no
general speed ranking.

## What had to be true at the same time?

The [driver](capture.py) opens 29 connections for each of three periods
per fresh server process. Eight carry uploads, twenty carry GETs and
one checks the remaining body credit. All connections must survive
three waves in that period. Each wave uses a different byte pattern.

1. Hold a small chunked request open. It reserves the full 4 MiB
   allowance. Obtain 100 Continue for six 4 MiB bodies and check that
   just 4 MiB of the shared 32 MiB remains free.
2. Drain each upload prefix into the client transport and withhold
   the final payload byte. Only then signal a second process to send
   twenty distinct GETs on the existing sockets.
3. Wait for all twenty checked replies before releasing any last byte.
   Verify six lengths and checksums, then six distinct successor GETs
   on those upload connections.
4. Use the eighth socket for another full upload and successor.
   Finish the small request and its successor. In the first two waves,
   reserve the next small request before the previous one finishes.
   Check the [six credit readings](../rattle/worker_recovery/room/eight/refund/interval/measure.py)
   and require full recovery by period end.

Fixed and chunked refer to the seven full uploads per wave. The small
one always uses chunks. Each wave counts 36 final replies, including
the eight successors. Credit queries, other control messages and
interim replies are extra work outside that count.

## What can the clocks establish?

The parent trigger precedes the six body writes. The write clock
starts when a GET actually begins in the helper. Both end when the
helper verifies the echoed bytes. The helper has its own event loop
and shares the Linux monotonic clock. Changing the client schedule
can change both timings.

For every wave, Lean checks six positive pause intervals and twenty
positive GET intervals. The theorem `Held.exactCoverage` proves that
comparing the latest pause start and latest GET completion against
the other endpoints is equivalent to checking all 120 containments.
Replay checks identities, ordering, framing, credit and summary values
before supplying the clock pairs. The negative control moves one
resume a nanosecond before the last GET finishes. Lean rejects it.
This assumes the recorded timestamps
are faithful, the driver withholds the final byte and the OS preserves
the connections. The server can still be reading earlier bytes. These
adapters emit no worker dispatch timestamps.

### What did the first replay miss?

Reviewer `progress_review` shifted one complete wave a second later.
The GETs remained inside all six pauses. Lean correctly accepted those
pairs. The original replay at 83079d25 also accepted the trace even
though three waves now spanned 1,285 ms in a 321 ms active period.

The [regression](test_held.py) keeps all differences inside the moved
wave intact. Replay now checks the span of the three waves against
the sampling window. It also checks that all three active periods can
fit in the process lifetime with at least two quiet seconds after each.
It chooses the earliest feasible start at each step. The records give
durations, so this establishes a possible placement. The exact start
time of each period remains unknown.

## What was matched?

All three [adapters](../../../src/README.md) use the public server
libraries. [C#](../csharp/Program.cs) takes 64 as its connection cap.
[Blood](../blood/main.blood) and [Rattle](../../../src/rattle/checks/soak.rs)
take 64 as their worker count and allow 512 connections. We offer
identical work below every cap. This cannot decide how the servers
behave at saturation or resolve [#291](https://github.com/davidfowl/wirelab/issues/291).

The [existing soak limits](../run.py) apply. The two-second GET limit
starts at write entry. Peak memory must fit within startup plus 64 MiB
for Blood and Rattle, or 176 MiB total for C# with the original
96 MiB heap limit. We include sampled peaks and quiet rollups. The
maximum quiet RSS of periods two and three may exceed period one by
at most 10%. Quiet socket counts may not rise. The allowance for new
quiet threads is four for C# and zero for the others. Shutdown must
produce the normal drained marker and a successful exit.

All servers receive the same credit query instead of the usual
`/settle`. No collection is requested. Earlier C# results after forced
collection answer a different question.

## Reproduce on Linux

Use the repository toolchains. A normal native build uses Bazel. The
recorded run used SDK 11.0.101, Blood 0.0.19 and Rattle 3237c149 on
the sources at a11ec306. For Rattle we replayed the audited actions
with matching cached lower dependencies. We rebuilt outbound, http11
and the soak executable through its verdict and publication. No
diagnostic patches were applied. This does not test a cold build.
The capture checks the executable against the local verdict and
records binary digests. C# hashes Probe.dll followed by Http11.dll.

```bash
source env.sh
dotnet build bench/soak/csharp -c Release --disable-build-servers
(cd bench/soak/blood && blood build -o soak)
(cd src/rattle && bazel build --lockfile_mode=error :soak)
out=$(mktemp -d)
taskset -c 0-4 unshare --user --map-root-user --net python tools/netns.py \
    python -B -m bench.soak.held.capture "$out/runs"
# Preserve status 1 on missed limits. Replay even when a limit failed.
python -B -m bench.soak.held.replay "$out/runs" --lean
# Check the committed capture, including the failing verdict.
python -B -m bench.soak.held.replay --lean
python -B -m unittest bench.soak.held.test_held
```

The first attempt stopped while writing the first C# records. The
recorder used `start` for both the trial number and the upload clock.
The corrected capture starts the entire schedule afresh. In the
[body](runs/bodies.csv) and [window](runs/windows.csv) tables `trial`
joins to `start` in [starts](runs/starts.csv). In the remaining tables
`start` is the trial number. The capture writes the final status only
after all 18 starts. Replay rejects incomplete records. Replay success
means the measured outcome was reproduced from the logs, including
any recorded misses.
