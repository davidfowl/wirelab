# How much memory can a worker return while uploads still own their buffers?

[Issue #257](https://github.com/davidfowl/wirelab/issues/257) ·
[Earlier turnover](../handoff/) · [Local body budget](../../../../../src/rattle/src/lib.rs#L1122-L1154)

RFC 9112 §6.3 requires the full declared length. Pause each fixed upload
one byte short. Eight grants exhaust 32 MiB of credit before any data
arrives. The first probe must wait until all eight collectors have
actually copied 4 MiB minus one byte apiece. Keep their sockets open.
Twenty independent clients must get their replies. Only then send the
last bytes. Check each checksum and a successor on every original
socket before probing again with all credit restored.

On the same control connection, compare doing nothing with calling
the native allocator once during the pause or once after recovery.
Expect the latter to return more resident memory because the vectors
are no longer live. No worker waits for another at a barrier. Retain
the original peak, cold quiet growth and client progress checks.

## What could the control worker release?

**One release after recovery coincided with a 32,800 KiB fall in
resident memory in all 36 waves.** Releasing while eight buffers were
live had a much smaller effect. Even after the larger drop, the
process retained more memory after each period. All 12 starts exceeded
the original 10% quiet growth limit. Keep the server unchanged.

Each entry gives the [first series](records/) and the [independent
repeat](review/). Each series used three periods of three waves per
process. Every control worker used one connection throughout its
period. All treatments used the same diagnostic binary.

| When the worker called `release_kept` | RSS fell | Median fall KiB | Median call window µs | Median whole probe µs |
| --- | ---: | ---: | ---: | ---: |
| Eight prefixes held | 16/18 and 16/18 | 1,666 / 774 | 245 / 76 | 473 / 446 |
| All eight successors complete | 18/18 and 18/18 | 32,800 / 32,800 | 3,060 / 2,287 | 3,488 / 2,522 |
| Neither, measured with prefixes held | 0/18 and 0/18 | 0 / 0 | <1 / <1 | 289 / 230 |
| Neither, measured after successors | 0/18 and 0/18 | 0 / 0 | <1 / <1 | 247 / 141 |

The control worker held no upload. The [pinned runtime](https://github.com/anthropics/rattle/blob/3237c1496bb7566637d2bacf51c67d8c984d4e56/rattle/library/std/src/alloc.rt#L10-L18)
trims the calling heap and unused storage of ended threads, then
[releases shared kept blocks](https://github.com/anthropics/rattle/blob/3237c1496bb7566637d2bacf51c67d8c984d4e56/rattle/library/heap/src/alloc/kept.rt#L68-L90).
Other live upload workers have their own heaps. The fall is consistent
with eight 4 MiB payloads plus one 4 KiB page each. These are process
RSS differences. They cannot identify which pages or allocations were
unmapped. Concurrent work and observation can also change RSS.

### Why does growth still fail?

In the first series, start 2 ended its first quiet period at 10,356 KiB
and its third at 17,668 KiB. Start 1 rose from 43,156 to 50,712 KiB.
Similar absolute growth costs a much larger percentage from the lower
starting point. Keep both the relative limit and the absolute peak plan.
A useful next comparison would hold this last-byte schedule fixed and
change how the collector grows the vector. Smaller temporary allocations
made before reaching final capacity could contribute to the remaining
growth. The present probe cannot measure their lifetimes.

| Start | Release | Final quiet KiB | Growth % | Peak KiB | Active server CPU µs per success | Longest GET dispatch ms | Worst GET p99 ms |
| ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 0 | Neither | 61,484 / 51,732 | 40.7 / 18.1 | 61,484 / 51,732 | 7,562 / 3,198 | 9.29 / 1.19 | 153.69 / 5.84 |
| 1 | Live | 50,712 / 49,964 | 17.5 / 17.3 | 53,272 / 55,332 | 5,062 / 5,902 | 3.19 / 3.07 | 3.46 / 3.39 |
| 2 | Free | 17,668 / 17,400 | 70.6 / 66.9 | 50,468 / 50,200 | 6,016 / 5,195 | 6.51 / 3.00 | 5.14 / 3.21 |
| 3 | Free | 17,928 / 17,408 | 73.7 / 67.4 | 50,728 / 50,208 | 5,771 / 3,409 | 1.15 / 1.69 | 2.32 / 3.71 |
| 4 | Live | 50,464 / 50,700 | 16.8 / 17.3 | 55,816 / 53,264 | 4,128 / 3,093 | 1.84 / 1.57 | 2.04 / 1.78 |
| 5 | Neither | 62,508 / 61,740 | 22.8 / 32.0 | 62,508 / 61,740 | 5,995 / 3,921 | 7.12 / 2.10 | 8.70 / 3.28 |

Each wave counted eight upload replies, eight successors and 20 steady
GETs. All 3,888 counted replies passed. Each of 36 quiet checks found
32 MiB free, two sockets and 67 threads. No observed peak exceeded
startup plus 64 MiB. The largest sampler gap was 235 ms. Keep the
[earlier peak and EOF failures](../targeted/). Neither series qualifies
ordinary traffic or establishes a speedup.

## How does the diagnostic distinguish credit from copied bytes?

* The [patch](probe.patch) instruments the [native collector](https://github.com/davidfowl/wirelab/blob/5d74852f/src/rattle/src/request_body.rs#L90-L96).
  A worker adds the vector capacity and then counts itself immediately
  before reading the last byte. On return, including a read error, it
  removes itself and that capacity. The driver never sends the tail
  until the live probe has replied. Under that ordering, all eight
  increments are visible and no decrement can race the observation.
  These separate atomics would give no coherent snapshot in general.
* Every live probe reported 33,554,432 vector slots and zero free
  credit. [Lean](Prefix.lean) shows why eight such counted prefixes
  imply 33,554,424 copied bytes assuming one counter contribution per
  body. Zero credit alone also permits zero copied bytes. After every
  checksum and successor, both counters were zero and all credit had
  returned. That last observation depends on the [handler](https://github.com/davidfowl/wirelab/blob/5d74852f/src/rattle/checks/soak.rs#L24-L35)
  finishing with the body. A different application could retain it.
* [TLC](model/) checks the probe order and progress in 1,362 states.
  The [driver](capture.py) uses the [turnover schedule](../turnover/)
  and [steady GET timestamps](../handoff/). The two-second limit
  starts at coroutine entry. Dispatch delay ends there. Both ends
  of the probe use Linux monotonic time. Server elapsed time between
  markers includes preemption. Client elapsed time also includes
  delivery and scheduling. Active process CPU includes uncounted
  probes. CPU direction varied with order and host load.
* Reviewer `independent_wave` found that a first connect time of 1 ns
  passed replay at 9d81cade. Summing the three wave intervals missed
  setup and turnover gaps. [Replay](replay.py) now also bounds the
  interval from the earliest connection through the final probe by
  the sampler span. The [controls](test_replay.py) cover this change,
  charging without a prefix, premature tails, wrong clocks and lost
  misses. Replay trusts the recorded wire checks and cannot authenticate
  a consistent rewrite of the evidence.

## Reproduce

From the root, with Lean 4.19 and the pinned TLC 2.19 jar, replay both
series without running a listener.

```sh
source env.sh
d=bench/soak/rattle/worker_recovery/live_buffer
p=bench.soak.rattle.worker_recovery.live_buffer
lean -DwarningAsError=true "$d/Prefix.lean"
python -B "$d/model/check.py"
python -B -m unittest "$p.test_replay"
python -B -m "$p.replay" "$d/records"
python -B -m "$p.replay" "$d/review"
```

For a fresh fixed-work diagnostic use a disposable checkout. Both
captures **exited 1** for growth. The 15-second timeout bounds each
traffic period. No timer selects how much traffic to send.

```sh
git worktree add --detach ../live-buffer-native 5d74852f
git -C ../live-buffer-native apply "$PWD/$d/probe.patch"
(cd ../live-buffer-native/src/rattle && bazel build --lockfile_mode=error :soak)
binary=../live-buffer-native/src/rattle/bazel-bin/soak
out=$(mktemp -d)
python -B tools/netns.py python -B -m "$p.capture" "$binary" "$out/series"
python -B -m "$p.replay" "$out/series"
```

Reviewer `native_build` replayed the audited Bazel 9.3.1 actions with
Rattle 3237c149 on Linux x86-64. The initial adapter clock lacked two
required proofs. Moving the identical call into the disposable library
let its existing proof tactic discharge them. The library and adapter
were rebuilt with the cached standard library and eight unchanged
components. The native executable and compiler verdict matched the
[recorded SHA-256](records/attempts.csv). Reviewer `independent_wave`
ran the second series from a separate checkout of 9d81cade with the
same executable. Both used temporary loopback ports because network
namespaces were unavailable. A clean bootstrap remains separate.
The probe is specific to the native Rattle allocator. Blood and C#
do not use that allocator.
