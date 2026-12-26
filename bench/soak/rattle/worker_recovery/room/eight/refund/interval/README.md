# How long can full uploads postpone cleanup?

[Issue #257](https://github.com/davidfowl/wirelab/issues/257) · [Previous bit](../carry/)

## Expected behavior before capture

The local 32 MiB budget admits eight maximum 4 MiB charges. In the
disposable adapter request one cleanup per eight successful full-body
refunds, or on restoration of full credit with outstanding full-body
refunds. A grant never clears the count. A tiny chunked body reserves
4 MiB but contributes nothing to the count. Do not wait for another
handler or make any observable call inside the retrying atomic update.

Run a finite three-wave comparison with eight workers. In each wave
hold one tiny upload across six concurrent full uploads, 20 independent
GETs and another full upload. Before returning the tiny charge,
reserve the next wave's tiny request on the extra socket. Omit that
grant only in wave three. Require Continue before each body (RFC 9110
§10.1.1), the correct length and changing checksum, then a distinct
GET on each reused upload socket (RFC 9112 §§6.3 and 9.3).

Expect 4, 28, 24, 28, 24 and 28 MiB free, ending instead with 28
and 32 MiB in wave three. The earlier bit should select cleanup only
at the end of each period. Expect the counter to select it on full
refunds 8 and 16, then on the last tiny refund after 21 full bodies.
Compare retention before final restoration and after traffic with the
ordinary native build and the bit. Keep three periods, both fixed and
chunked full uploads, the 10% quiet growth check, startup plus 36 and
64 MiB peaks and two-second GET bound. Report server CPU, driver
execution and driver runnable wait separately. Reject any policy that
trades a lower quiet footprint for broken progress.

## An eighth or a ninth refund?

Batch snapshots alone cannot tell whether the call followed refund
8 or 9. The second batch includes both, and the third includes 16
and 18. Before a separate serial check, expect both versions to wait
through seven full refunds while a tiny upload remains charged. Mix
in a second tiny upload after the third full refund. It must neither
advance nor erase the count. Only the interval policy should call
after full refund eight. Finishing the original tiny request must
then trigger the first call on the earlier bit and no additional
call on the counter.

The [serial check](boundary.py) observed exactly those calls on both
pinned executables. The [record](boundary.txt) includes stderr because
the runner prints the hashes there. A stdout-only capture missed those
lines. The second capture matched every original stdout line.
Independent reviewer independent_wave found another indistinguishable
batch result. Resetting to one instead of zero at eight could trigger
on refunds 8 and 15 and again on the final tiny body. The serial
check rules out that extra call after exactly eight full bodies.

## Listener change during the review

The two diagnostics and ordinary comparison below refer to the
[earlier listener](https://github.com/davidfowl/wirelab/tree/c1233729).
After [#291](https://github.com/davidfowl/wirelab/issues/291), an
unfinished body can move to another worker. Do not apply the earlier
worker-ownership checks to that implementation. Repeat only the ordinary
arm, preserving every credit, successor, GET and memory check. Require
the same 324 replies per start and 32 MiB restored in each period.
Use the original growth and peak plans. Keep results separate by pin.

The [first capture](current/) and [reverse capture](current-review/)
both exited 1 on the ordinary fc62fa15 listener. These results predate
the [field storage change](https://github.com/davidfowl/wirelab/issues/315). Reviewer handoff_model
used the same native binary and a separate archive of 8d6f1797.
All 1,296 replies passed. Three starts exceeded 10% growth. One also
exceeded startup plus 36 MiB. None exceeded startup plus 64 MiB.
Sampling gaps reached 43.37 and 61.28 ms. The peak includes quiet
readings. This short comparison does not isolate a cause of retention.

| Order and framing | First → final quiet KiB | Growth | Peak / plan KiB | Server µs/reply | Worst GET ms | Driver ms | Queued ms |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| First fixed | 25,108 → 39,280 | 56.4% | 39,280 / 38,032 | 6,927 | 12.94 | 798 | 35 |
| First chunked | 24,896 → 25,696 | 3.2% | 25,696 / 38,032 | 6,018 | 14.27 | 1,057 | 38 |
| Reverse chunked | 20,556 → 25,700 | 25.0% | 25,700 / 38,036 | 3,181 | 8.17 | 478 | 4 |
| Reverse fixed | 26,588 → 30,352 | 14.2% | 30,352 / 38,064 | 4,322 | 14.24 | 530 | 24 |

The two chunked runs ended only 4 KiB apart but disagreed on growth.
Keep both the initial value and the absolute peak. A future diagnostic
must track a reservation across suspension and resumption before making
any claim about the new listener's cleanup decisions.

## What changed while one body stayed charged?

[First capture](first/) and [independent reverse order](review/) from
841db478 used the same three native binaries. Both captures exited 1.
The ordinary server missed the 10% quiet growth limit in all four starts.
The two diagnostics passed all eight. No recorded peak missed either
limit. All 3,888 replies passed. The largest sampling gaps were 241.48
and 94.26 ms. Shorter peaks can escape observation.

Each cell shows first / reverse. Midpoint is the median resident KiB
across three periods just before finishing the third tiny upload.
Server CPU covers the whole process per counted reply. The final two
columns sum client driver thread execution and runnable wait during
traffic. No one of these clocks identifies the cause of a slow GET.

| Framing | Build | Midpoint KiB | Final quiet KiB | Peak KiB | Server µs/reply | Worst GET ms | Driver ms | Queued ms |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Fixed | Ordinary | 27,612 / 26,836 | 27,880 / 29,920 | 27,880 / 29,920 | 5,189 / 4,541 | 12.38 / 8.75 | 993 / 609 | 44 / 35 |
| Fixed | Bit | 26,096 / 22,060 | 1,588 / 1,600 | 26,188 / 22,100 | 4,382 / 2,917 | 9.94 / 9.63 | 802 / 434 | 38 / 34 |
| Fixed | Counter | 13,884 / 13,888 | 1,596 / 1,600 | 26,172 / 26,196 | 6,115 / 3,946 | 11.57 / 7.26 | 969 / 415 | 42 / 36 |
| Chunked | Ordinary | 27,508 / 21,340 | 28,540 / 22,892 | 28,540 / 22,892 | 5,130 / 2,998 | 8.86 / 6.46 | 831 / 433 | 46 / 41 |
| Chunked | Bit | 21,844 / 20,840 | 3,580 / 3,568 | 22,476 / 20,932 | 3,525 / 3,556 | 6.43 / 7.42 | 513 / 438 | 25 / 16 |
| Chunked | Counter | 16,648 / 17,632 | 3,348 / 3,324 | 20,472 / 24,000 | 7,030 / 4,413 | 9.67 / 13.30 | 1,173 / 573 | 61 / 78 |

The counter lowered the third pre-restoration reading in 11 of 12
paired periods against the bit. The last reverse chunked reading rose
from 17,896 to 19,936 KiB. CPU per reply rose in all four comparisons.
Cleanup during traffic can cost more than waiting. Neither diagnostic
is a shipping change.

## What did the checks establish?

[Lean](Interval.lean) proves how the word encodes free credit and a
count from zero to seven. Successful grants preserve the count. Each
enabled full refund either advances it or selects cleanup and clears
it. The count cannot pay for an extra byte. Assume a capacity at most
one eighth of the native word maximum, one refund per live grant, an
accurate collection flag and a single atomic modification order.
Selection bounds qualifying returns only. The winner may be delayed
before it calls the allocator. [TLC](model/) checks recurring calls
with weak fairness on two workers, keeping the threshold of eight.
Tiny-only overlap can still postpone a pending call indefinitely.

[Replay](replay.py) checks 48 projected updates per period against
the corresponding Lean function. The six full returns in each batch
are interchangeable for the arithmetic. Each diagnostic snapshot
names the workers that returned bodies and made calls, with lengths,
capacities and restored credit. A missing call or transfer to an
inactive worker fails replay. independent_wave moved a call to another
active worker and adjusted later counts. That change passes. The
concurrent order and internal retry history are unobserved. No proof
establishes returned pages, absence of delay, or a production bound.

## Reproduce

Use the pinned Lean and TLC tools. The ordinary [original](../../../sha256)
from f27b9441 and [previous bit](../carry/sha256) from 1889d298 share
the same Rattle source tree as c1233729. Follow the [bit build](../carry/)
at c1233729 with [interval.patch](interval.patch) applied **after**
carry.patch to get the [third variant](sha256). For the [new ordinary
binary](listener.sha256) build the unmodified fc62fa15 tree. Both
fresh builds used Rattle 3237c149, the audited Bazel action graph, the
cached standard library and eight unchanged dependencies. Library and
adapter actions ran through native verdict and publication. Compare
each binary with its own verdict. Clean bootstrap remains under #11.

From the repository root, replay offline with the pinned jar in
TLC_JAR. Replay reports retained misses. The original capture exits
1 when a limit fails.

```sh
source env.sh
p=bench.soak.rattle.worker_recovery.room.eight.refund.interval
d=bench/soak/rattle/worker_recovery/room/eight/refund/interval
python -B -m unittest "$p.test_interval"
python -B -m "$p.model.check"
python -B -m "$p.replay" "$d/first" --lean
python -B -m "$p.replay" "$d/review" --reverse --lean
python -B -m "$p.listener" "$d/current"
python -B -m "$p.listener" "$d/current-review" --reverse
```

For fresh finite checks, set the executable paths and use a separate
output directory. Here network namespace creation was denied. Each
capture ran alone on ephemeral loopback ports.

```sh
out=$(mktemp -d)
python tools/netns.py python -B -m "$p.boundary" "$carry" "$interval"
python tools/netns.py python -B -m "$p.measure" "$ordinary" "$carry" "$interval" "$out/first"
python tools/netns.py python -B -m "$p.listener" "$out/current" --capture "$current"
```

For a reverse run add --reverse to both capture and replay and choose
new directories. For a separately built executable pass its digest to
replay with --baseline, --carry or --interval for the earlier comparison
and --sha256 for the newer listener. The serial control accepts
--carry-sha and --interval-sha.
