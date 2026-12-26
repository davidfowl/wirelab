# How much memory remains when the same workers handle another upload?

[Worker recovery #257](https://github.com/davidfowl/wirelab/issues/257) · [Earlier worker counts](../workers/) · [Driver](measure.py) · [Replay](replay.py)

**The size of the upload matters even on the same connections.**
We measured resident memory (RSS) after the first and third waves,
when all eight upload replies and their successors had arrived and
all credit had returned. No socket closed between those readings.

| Payload per upload | Periods with higher RSS on the same sockets | Change from wave 1 to wave 3 | Quiet growth after closing and repeating |
| --- | ---: | ---: | ---: |
| 1 byte chunked | 0/12 | 0 KiB | 40.9% |
| 4 MiB chunked | 11/12 | 0–5,652 KiB | 25.6–58.8% |
| 4 MiB fixed length | 12/12 | 8–6,156 KiB | 21.0–33.3% |

The last column compares separate groups of connections on each
process. All 12 starts exceeded the 10% quiet growth allowance.
The largest observed peak was 59,084 KiB, within the absolute budget.
The live driver exited 1. Across 108 waves all 3,888 application
requests succeeded. Every quiet check saw two sockets, 67 threads
and all 32 MiB of free credit. The slowest measured GET took 25.39 ms.

## Where did the 32 MiB go?

One [diagnostic period](waves.csv) makes the distinction concrete.
On the first full chunked start with the barrier, we measured these
values before and after release, in KiB.

| Wave | 32 MiB held by handlers | After replies, zero bytes held |
| --- | ---: | ---: |
| 1 | 37,040 | 37,636 |
| 2 | 39,180 | 39,180 |
| 3 | 41,232 | 41,232 |

In all 36 full-size diagnostic waves the handler count went from
32 MiB to zero. RSS stayed level in 28 and rose in eight. In the
one-byte diagnostic waves those same reservations covered just
eight bytes. The server also processed 20 independent GETs and
eight successor GETs between the two observations.

This rules out new connections as a requirement for growth within a
period. The ordinary fixed-length build had the largest such increase,
from 22,124 to 28,280 KiB. The diagnostic forces all handlers to
overlap and can raise the peak. We cannot attribute individual pages
to an allocation or infer that growth continues indefinitely.

## What if the application can consume each block immediately?

Use [the streaming API](../../../../../src/rattle/#reading-a-request-as-it-arrives)
when the application only needs a running total. This
[second adapter](stream.patch) uses a 16 KiB scratch buffer for
`/sum`. It still reads to a verified message end before replying.
Streaming bypasses the buffered reservation, so all 32 MiB of that
budget must remain free even after eight grants. This tests the same
successful requests. Admission at overload is a different contract.

The [second series](paired/attempts.csv) starts ordinary, streaming,
streaming, ordinary for each workload. Neither build holds the handlers
at a barrier. Each cell gives the two starts of that build in run order.
CPU covers the process lifetime per checked success. The p99 is the
worst period for independent GETs. Each period has only 60 such GETs,
so the reported p99 equals their maximum.

| Upload | Mode | Peak KiB | Quiet growth | CPU µs/success | GET p99 ms |
| --- | --- | ---: | ---: | ---: | ---: |
| One byte | Buffered | 4,832 / 4,836 | 43.1% / 40.9% | 1,222.5 / 910.6 | 4.23 / 5.15 |
| One byte | Streaming | 5,280 / 5,288 | 44.7% / 42.8% | 1,727.8 / 2,052.9 | 5.23 / 9.47 |
| Full chunked | Buffered | 39,352 / 47,272 | 27.1% / 75.8% | 5,930.1 / 8,367.0 | 16.25 / 32.96 |
| Full chunked | Streaming | 5,288 / 5,276 | 45.0% / 44.8% | 4,052.0 / 5,857.8 | 10.91 / 17.14 |
| Full fixed | Buffered | 45,072 / 41,228 | 16.2% / 21.5% | 4,133.3 / 8,281.9 | 9.80 / 49.33 |
| Full fixed | Streaming | 5,192 / 5,188 | 43.4% / 43.5% | 4,506.9 / 6,679.1 | 9.54 / 18.24 |

In all 18 streaming periods [post-reply RSS](paired/waves.csv)
stayed flat across three waves on the same connections. On full
uploads, streaming cut observed peaks by 86–89%. On one-byte uploads
it used more CPU and memory in both pairs. CPU for fixed-length
uploads changed direction between pairs. The driver spent 11–159 ms
per start runnable but waiting during the [active periods](paired/samples.csv).
Shared-host timing and two pairs per workload leave speed rankings open.

The second series checked another 3,888 successes with zero recorded
errors and no peak excess. **All 12 starts missed quiet growth** and
the live command exited 1. Streaming helps this application avoid
holding full bodies. The buffered API still needs a solution for
applications that take ownership of the request.

## Which mistake did the benchmark miss?

The timed full payload is all zeroes. Resetting the checksum to zero
at the start of every read still gives the right length and checksum.
We built this deliberate mistake into a disposable native adapter.
It passed the 4 MiB zero upload. Two one-byte chunks exposed it.

| Decoded input | Continuing accumulator | Reset per read |
| --- | ---: | ---: |
| One block containing 1 and 2 | 33 | 33 |
| One block containing 1, then another containing 2 | 33 | 2 |

[Lean](Fold.lean) proves that a running 32-bit accumulator on any
segmentation agrees with folding the entire byte list over natural
numbers and reducing once at the end. It also checks both rows of the
table. This assumes ordered, complete decoded bytes and a length that
fits the machine word. There is no formal refinement of the compiler
or the native reader here.

The [native check](checksum.py) forces the second row using two HTTP
chunks. The [reader](../../../../../src/rattle/src/request_body.rs)
stops each read at the current chunk boundary. Both ordinary and
streaming builds returned length 2 and checksum 33. The altered build
returned length 2 and checksum 2. Each correct build also checked
16 nonuniform uploads spanning the 16,384-byte buffer and 40,000-byte
chunk boundaries. All 17 successor requests succeeded on the original
connection for each build.

## How the buffered comparison works

[Driver](measure.py) · [Checks](replay.py) · [Negative controls](test_replay.py) · [Lean](Held.lean)

Each workload starts four fresh native processes in ordinary,
diagnostic, diagnostic, ordinary order. Each process serves three
periods. Each period opens **29 sockets once** for three waves.
The [graceful listener](../../../../../src/rattle/src/shutdown.rs#L244-L276)
runs a connection on one worker until the connection ends. The driver
checks the original writer on every socket after every wave. We rely on
that mapping within a period. Across periods we close all sockets and
allow the listener to choose workers again.

1. Eight uploads ask for `100 Continue`. Each gets a grant. Before
   sending any body, require the control connection to see zero free
   credit. On the diagnostic build, also check zero held bytes.
2. Send eight one-byte chunked, 4 MiB chunked or 4 MiB fixed-length
   bodies. Each diagnostic handler records the decoded length and waits
   at the [existing test barrier](../../retention/live.patch). The driver
   waits for all expected bytes, checks zero free credit and reads RSS.
3. Twenty other clients each check a distinct echo. The diagnostic
   handlers cannot proceed until every echo succeeds. The control
   connection then releases them. On the ordinary build the uploads
   and echoes run concurrently, without a barrier or live-byte counter.
4. Verify each length and checksum, then a different echo on every
   upload connection. Require zero held bytes where measurable and all
   32 MiB of credit back. Sample RSS while all sockets are still open.
   Repeat without reconnecting. No handler requests allocator cleanup.

After three waves, close the sockets, run the original
[quiet checks](../../../run.py) and record RSS again. Only these
post-close readings enter the 10% growth check. Compare the higher
of the last two to the first. Keep the startup RSS plus 64 MiB peak
allowance and the two-second limit on a small GET. The expanded peak
also counts in-wave readings and the [background sampler](../burst/observer.py).
The sampler cannot see every transient peak. The 15-second period
watchdog bounds the driver if a participant never reaches the barrier.

## From the admission rule to the bytes

The [server](../../../../../src/rattle/src/lib.rs#L1122-L1165)
reserves the configured limit for chunked buffered input and the
declared size for known lengths. It keeps the reservation through
response output. [Lean](Held.lean) proves the sum of decoded lengths
is bounded by total charges, in turn bounded by the callback count
times the per-body limit. This assumes a distinct reservation for
each held callback and complete bodies within the configured limit.

The diagnostic reads each body after the barrier, so the length at
the barrier represents data the handler still needs. The counter
excludes spare vector capacity, worker stacks and allocator overhead.
The proof covers the arithmetic under those assumptions. The listener,
compiler, scheduler and memory allocator remain outside it.

| Record | Interpretation |
| --- | --- |
| [Attempts](attempts.csv) | Build identities, process CPU through exit, original misses and expanded peak flag. A peak miss can appear in both verdicts. |
| [Samples](samples.csv) | Period observations, including active server and client CPU, driver thread CPU and runnable wait, quiet recovery and the running high. |
| [Waves](waves.csv) | Same-socket checks and RSS while held and after replies. The ordinary build uses −1 for unavailable payload counters and zero for unused polls and hold readings. |

The 36 successes per wave count eight uploads, twenty independent
GETs and eight successor GETs. The timing distribution covers the
twenty independent GETs. Control queries are excluded from the
success count. Process CPU includes those queries, startup and
shutdown. The diagnostic adds polling and synchronization. Its timing
cannot estimate the cost of the ordinary handler.

## Reproduce on Linux

Run the offline checks at the repository root with the pinned tools installed.

```sh
source env.sh
dir=bench/soak/rattle/worker_recovery/resident
pkg=bench.soak.rattle.worker_recovery.resident
lean -DwarningAsError=true "$dir/Held.lean"
lean -DwarningAsError=true "$dir/Fold.lean"
python -B -m unittest "$pkg.test_replay"
python -B -m "$pkg.replay" "$dir"
python -B -m "$pkg.replay" "$dir/paired" --stream
```

For fresh measurements, use two sibling worktrees.

```sh
git worktree add --detach ../resident-base 7433605b
git worktree add --detach ../resident-held 7433605b
git -C ../resident-held apply "$PWD/bench/soak/rattle/retention/live.patch"
(cd ../resident-base/src/rattle && bazel build --lockfile_mode=error :soak)
(cd ../resident-held/src/rattle && bazel build --lockfile_mode=error :soak)
base=../resident-base/src/rattle/bazel-bin/soak
held=../resident-held/src/rattle/bazel-bin/soak
python -B tools/netns.py python -B -m "$pkg.measure" "$base" "$held" ../resident-results
python -B -m "$pkg.replay" ../resident-results
```

The live command exits with failure on missed limits. Preserve
the records and run replay separately. The ordinary preflight checks
[adapter routes](../../routes.py). The diagnostic requires eight
simultaneous uploads, so its preflight runs a complete tiny period.

Both binaries used [7433605b](https://github.com/davidfowl/wirelab/commit/7433605b).
We audited the Bazel action graph and replayed the native actions
on memory-backed storage using the pinned compiler and cached standard
library. We built eight dependencies and the common HTTP library once,
then built the adapter twice. Each binary matched its native verdict.
The ordinary hash matches the [worker experiment](../workers/). The
shared Linux host had a four-CPU quota and denied network namespaces.
We ran one process at a time on temporary loopback ports.

## Reproduce streaming and the controlled change

On the same checkout, build the streaming adapter and its negative
control separately. Only the second worktree resets the checksum
when a read returns data.

```sh
for variant in stream reset
do
    git worktree add --detach "../resident-$variant" 7433605b
    git -C "../resident-$variant" apply "$PWD/$dir/stream.patch"
done
sed -i '/^                Ok(n) => {/a\                    sum = 0;' ../resident-reset/src/rattle/checks/soak.rs
(cd ../resident-stream/src/rattle && bazel build --lockfile_mode=error :soak)
(cd ../resident-reset/src/rattle && bazel build --lockfile_mode=error :soak)
stream=../resident-stream/src/rattle/bazel-bin/soak
reset=../resident-reset/src/rattle/bazel-bin/soak
python -B tools/netns.py python -B -m "$pkg.checksum" "$base" "$stream" --reset "$reset"
python -B tools/netns.py python -B -m "$pkg.measure" "$base" "$stream" ../resident-stream-results --stream
python -B -m "$pkg.replay" ../resident-stream-results --stream
```

We used the same library and audited actions for both additional
adapters. Both matched their native verdicts. The altered binary had
SHA-256 `04f2ddbebf785fb40f208715aff43bbb6b285688bc5a55d04d77807e11fa3a20`.
It was used only for the checksum check. The streaming preflight runs
the one-byte period with the full credit balance available.
