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
