# Does disabling huge pages rescue either Rattle gate?

## Expected behavior

Keep the two native [§635 gates](../worker_accept/) and change
only whether the listener process may use transparent huge pages
(THP). [§630](../worker_pages/) tested earlier code. Run inherited
and disabled eligibility with the same executables in both orders.
Do not change the driver, global policy, runtime or shipping server.

The reverse mixed runs in §635 exceeded their limits by less than the added huge
pages on both builds. If those pages are necessary for such a miss,
there should be no mixed growth miss without them. Conversely both
partial-upload misses on the wider gate came with zero huge pages.
We expect disabling THP alone to leave a risk of growth there.
Compare the same-size waves before interpreting the variable-work
mixed results. Check distinct workers and returning readers along
with residency. A different schedule can change all three.

Apply #257 to each cold start separately. Allow up to 10% growth
from the first quiet reading at every later reading, peak RSS at
most startup plus 64 MiB, and the existing two-second GET limit.
Keep the credit, exact reply, per-client progress, stop and
sampler checks. Compare active replies per second and process
CPU per reply. Keep driver scheduling separate. A memory reduction
that costs progress or CPU is insufficient for promotion.

## What held up in reverse?

**The wider gate can miss without a single huge page or a new
reader.** In the first disabled mixed run it grew from 4,140 to
4,700 KiB. The entire 560 KiB increase appeared in anonymous
mappings marked `nh`. All 56 tasks that had read by the end had
already read in the first period. A task is a reader here when
Linux reports a positive `rchar` count. The probes count too.
Neither the task counts nor the map flags identify an allocation.

The narrower gate exposed fewer distinct readers in all 16
matched starts and met the memory checks in all 16. Keep its
[prior mixed miss](../worker_accept/review/inherit/quiet.jsonl).
It lost mixed throughput in both §635 orders and one of these
four. Narrowing eligibility does not give a reliable speedup.
These are disposable builds. No change to the shipping listener.

| Quiet growth misses | First inherited | First disabled | Reverse disabled | Reverse inherited |
|---|---|---|---|---|
| Wider (port) | mixed | partial, mixed | fixed | fixed, partial, mixed |
| Narrow | none | none | none | none |

Each column contains fixed, tiny, partial and mixed work for each
build. The first three workloads delivered 144 replies per start.
No peak exceeded startup plus 64 MiB. The maximum recorded peak
was 49,528 KiB. The largest sampler gap was 461 ms. Short spikes
can escape sampling. The 88 periods recorded 88,383 successes,
8,103 resets, 480 cuts, 1,109 refusals and zero unexpected errors.
Every steady client in mixed completed at least 67 requests per
period. The slowest small GET took 936.25 ms.

In [reverse inherited fixed](review/inherit/work/samples.csv),
the wider gate went 2,544 → 2,828 → 2,672 KiB. The middle
reading failed by 30 KiB after integer rounding. Checking only
the endpoints would lose that failure. The [first disabled
partial](first/disable/work/samples.csv) miss was just 6 KiB.
The same criteria apply to both.

## What did the client and server do?

Mixed starts only. Rates cover active time. CPU is server process
time per completed reply during those intervals. Driver CPU and
runnable wait are seconds for the client thread, measured separately
from the concurrent memory sampler. GET p99 is the worst period.

| Order | Policy | Gate | Replies | Replies/s | CPU µs/reply | GET p99 ms | Driver CPU / wait s |
|---|---|---|---:|---:|---:|---:|---:|
| First | Inherit | Port | 11,363 | 851 | 1,355 | 277 | 6.39 / 3.16 |
| First | Inherit | Narrow | 12,803 | 997 | 1,359 | 128 | 6.17 / 3.59 |
| First | Disable | Port | 16,242 | 1,323 | 1,077 | 131 | 6.38 / 3.50 |
| First | Disable | Narrow | 13,676 | 1,116 | 1,271 | 119 | 6.00 / 3.94 |
| Reverse | Disable | Narrow | 11,945 | 968 | 1,327 | 181 | 5.94 / 3.71 |
| Reverse | Disable | Port | 4,637 | 362 | 3,032 | 356 | 4.84 / 4.83 |
| Reverse | Inherit | Narrow | 8,293 | 639 | 1,907 | 180 | 5.49 / 4.42 |
| Reverse | Inherit | Port | 5,968 | 444 | 2,348 | 540 | 5.37 / 4.18 |

The largest apparent gain came when the port did the least work.
The driver's runnable wait then approached its CPU time. The host
was shared with other builds. The request mix, timing and amount
of work differed. Narrow used less active CPU per reply in two of
four mixed comparisons and seven of twelve fixed-count comparisons.
Do not infer a runtime tuning recommendation from these observations.

## Why subtraction is insufficient

[Balance.lean](Balance.lean) measures signed excess as
`10 × later − 11 × first`, in tenths of a KiB. Positive means
failure. Subtracting huge pages at **both** endpoints helps exactly
when ten times the later huge reading exceeds eleven times the first.
Removing a constant reduces the allowance. Compare the same period
indices, including each middle period. The model subtracts the whole
huge-page count for illustration. Disabling THP can leave ordinary
pages resident and change allocation, scheduling and delivered work.

| Wider mixed | Inherited excess KiB | After subtraction | Measured disabled excess |
|---|---:|---:|---:|
| First | +2,106.4 | +58.4 | +146.0 |
| Reverse | +2,174.8 | +126.8 | −647.2 |

[Replay](replay.py) checks that the difference between projected
and measured excess equals the signed change in the two remaining
readings. It executes Lean over 28 pairs and the original growth
and wire-byte proofs over the raw blocks. The 72 fixed-count
periods imply six to seven credit checks each, assuming only
the modeled requests contribute bytes. See [§635](../worker_accept/CHECKS.md)
for the wake and registration assumptions. The two TLC models passed
at 3,080 and 1,593 states for the prior gate and 3,128 and 1,605
for narrow, with the original failures and witnesses. They do not
model memory residency or elapsed time.

The [observer](../burst/observer.py) accumulates rollup completion
intervals starting at zero. Their count times the maximum gap
must cover the observed span. Lean proves the bound. The tests
reject a one-nanosecond gap and an impossible count that previously
passed individual clock checks. They also check that the driving
thread's CPU and runnable delay fit the enclosing wall interval,
and that client process CPU covers driver and sampler CPU.
These are consistency checks for Linux clocks on this host.
A tiny positive server CPU value can still pass the lifetime
upper bound. Trust in the process clock and its recorded values
is required.

## Reproduce

Use Linux x86-64, Python 3.12.14, Lean 4.19 and the pinned TLC jar.
Source `env.sh` and set `TLC_JAR`. The first sandboxed TLC run could
not open its Java RMI socket. Both models completed outside the
sandbox with the same jar and configuration.

```sh
p=bench.soak.rattle.worker_recovery
m=$p.paired_pages
python -B -m unittest "$m.test_pairs" "$p.worker_accept.test_gate" "$p.worker_accept.test_replay"
python -B -m "$p.active_return.model"
python -B -m "$p.worker_accept.model"
python -B -m "$p.worker_accept.replay"  # retains 11 failed starts out of 24
python -B -m "$m.replay"                # retains 7 failed starts out of 32
```

Follow the [native build procedure](../worker_accept/CHECKS.md#reproduction)
for the 2164d601 adapters. Use the directory with `port`, `narrow`
and `launch` as `bin`. Require [the exact hashes](../worker_accept/hashes)
even when replaying another directory. The Rattle library did not
change from 2164d601 to 9f587a2d. We verified the original native
verdicts and independently rebuilt the C launcher. Reviewer
`native_build` verified all six adapter digests and verdict copies
and ran the reverse order from a separate ffde1800 archive on this
host. The same binaries were used in both orders. The reviewer
also checked 9c453c97 against both captures. All 18 archived data
files match the raw output.

Use a fresh directory. The host denied network namespace creation,
so we omitted the launcher under a shared exclusive loopback lock.
Both capture commands returned 1. Preserve the complete output
and run both orders even after a failed limit.

```sh
out=$(mktemp -d)
python tools/netns.py taskset -c 2-4 python -B -m "$m.capture" "$bin" "$out/first"
python tools/netns.py taskset -c 2-4 python -B -m "$m.capture" "$bin" "$out/review" --reverse
python -B -m "$m.replay" "$out"
```

The next useful comparison is equal completed mixed work on the
same builds, keeping these timed windows as separate checks. Do
not trade a pause in useful work for a lower quiet reading.
