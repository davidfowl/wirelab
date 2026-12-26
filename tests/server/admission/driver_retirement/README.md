# Which selected connections still answered?

[WireLab #207](https://github.com/davidfowl/wirelab/issues/207) pairs the
[#155 drivers](../drivers/) with [worker events](../../../library/busy_timeline.py)
on an instrumented .NET 11 example. Across 80 launches the watcher claimed
35 idle slots. **Twelve selected clients verified another reply. The other
23 saw EOF.** All 80 waiters got replies. The 23 lost requests prevented
265 later attempts. [Busy-client progress](https://github.com/davidfowl/wirelab/issues/4)
remains open.

## Can the client pause predict which reply we lose?

In [the fifth capture](paired.json), block 3, a single poll selected 15
connections. The waiter took slot 107. Twelve selected clients lost a
reply. The other three continued after their workers rechecked for input.
Consider three of those clients at follow-up 35, all using the threaded
driver and whole GETs. Each retirement decision fell strictly between
verification of the previous reply and the next send attempt.

| Client | Slot | Verification to attempt | Result |
|---:|---:|---:|---|
| 84 | 85 | 174.619491 ms | Verified |
| 123 | 124 | 181.007484 ms | EOF |
| 51 | 52 | 216.163129 ms | Verified |

[Replay](order.py) groups by launch, poll, scan tick, request number and
decision order. [Lean](Order.lean) subtracts the measured timestamps,
checks the strict inequalities and proves that a monotone rule on pause
duration alone cannot fit these three outcomes, in either direction.
The proof trusts the grouping, reply verification and clock samples.
It does not show what a different server timeout would do.

In the same poll, client 40 began its send 63.105 ms after verification,
before selection. The send returned 169.783 ms after it began, after the
server logged shutdown. Its EOF illustrates why a send attempt cannot
tell us when the bytes arrived.

## Which slot did the waiter use?

In block 3 of [confirm](confirm.json), clients 10 and 72 both lost their
next reply. Slot 11 logged release **1.771 ms before** the waiter took it.
Slot 73 logged release **10.495 ms after** acceptance on slot 11.
[Release and accept markers](../busy_probe.py) identify the worker.
Only the accepting slot requires a prior release for that admission.
This does not establish which replies a smaller retirement batch would
have saved.

Compact replay now rejects a changed waiter timestamp, duplicate owners,
a release too late for reuse of that slot, an observation outside the
meter interval or more long pauses than slept follow-ups. Multiple
selections of one socket stay unmatched and keep the report incomplete.

One altered record assigned the waiter to slot 5 in the fifth capture.
The previous owner dispatched another reply 5.14 ms after that alleged
acceptance. The first check missed this because only EOF records included
release. Replay now requires dispatch before reuse on a surviving slot.
Checking client verification instead would be too strong. A client can
read the last reply after the worker has already left.

## Where the time went in the first four captures

At 14465c4 the first four captures recorded seven claims, all with whole
GETs on the threaded driver. The watcher samples a candidate,
tries to claim it with compare-exchange,
then logs the result. In all four losses that entire interval fell between
the previous client verification and the next send attempt. In all three
successful continuations the attempt preceded the candidate, a worker
recheck read bytes and the next reply verified. A send attempt alone
cannot date kernel delivery.

The clock starts at the worker's idle mark. The client starts measuring its
pause when it verifies the previous reply. Times below are in milliseconds.
Request 0 is the initial GET. The last column is positive if the send-side
shutdown marker preceded the attempt.

| Capture | Block | Client | Request | Scan age in ticks | Mark to verification | Verification to attempt | Shutdown to attempt |
|---|---:|---:|---:|---:|---:|---:|---:|
| drained | 4 | 67 | 15 | 114 | 96.396 | 30.100 | 4.547 |
| confirm | 1 | 3 | 36 | 162 | 147.597 | 30.109 | 4.730 |
| confirm | 3 | 10 | 13 | 111 | 0.302 | 124.576 | −13.283 |
| confirm | 3 | 72 | 12 | 111 | 0.152 | 138.921 | −38.472 |

For the first row the [overlap bound](../../../../lean/BusyGap.lean)
requires at least 68,900,485 ns of the selected interval before verification.
The recorded 96,396,447 ns exceeds that bound. A 30 ms client pause is
compatible with an eligible 100-tick wait. The measurements do not locate
that earlier time within transport, client scheduling or verification.

## Paired workload and limits

Each capture uses a fresh build, held fixed across 16 launches. Each block
runs both drivers with both write schedules, rotating each combination
through each position once across four blocks. The client used CPU 2 and
the server CPU 4. Each of 128 incumbents verifies an initial GET and sends
up to 40 follow-ups, requesting 30 ms sleeps before follow-ups 2 through 40.
In the split schedule the prior write carries the next GET's first byte.
The waiter joins 200 ms after submission of the workers or tasks.

| Capture | Verified | EOF | Unattempted | Verified after claim | Confirmed pressure | Waiters ≥1 s |
|---|---:|---:|---:|---:|---:|---:|
| [first](first.json) | 83,968 | 0 | 0 | 2 | 14/16 | 16 |
| [repeat](repeat.json) | 83,968 | 0 | 0 | 0 | 14/16 | 15 |
| [drained](drained.json) | 83,942 | 1 | 25 | 0 | 16/16 | 14 |
| [confirm](confirm.json) | 83,906 | 3 | 59 | 1 | 16/16 | 14 |
| [paired](paired.json) | 83,768 | 19 | 181 | 9 | 16/16 | 14 |

The separate idle admission limit of one second
does not grade busy admission. Four event-loop launches lacked an incumbent
close marker needed to confirm pressure. The three later captures kept the
server alive for up to a second **after** the meter stopped, until the log
contained 130 releases including the readiness probe and waiter. Replay
still checks identities. The later runs cannot repair the earlier records.

In confirm, whole requests with threads versus the event loop used median
client CPU of 808 versus 740 ms, server CPU of 670 versus 627 ms and peak
RSS of 44.87 versus 44.68 MiB. Median per-launch p99 pause was 108 versus
64 ms. The repeat had p99 pauses of 68 ms for both. Replay prints all
groups including managed allocations, replies per measured second and
reply latency. The meter includes instrumentation. The first four
captures shared a host
with a compiler bootstrap and recorded cgroup throttling. The fifth run
at [35d0d12](https://github.com/davidfowl/wirelab/commit/35d0d12) recorded
no throttling increments. It lost 19 whole GETs with threads. The
event-loop driver verified a continuation without a logged recheck.
Every split GET succeeded in these runs. The drivers differ in buffering,
submission timing and scheduling.
These observations cannot rank server performance or close #4.

## Reproduce on Linux

Use the project environment, Python 3.12, .NET 11 and Lean 4. From the
repository root, run the offline tests and replay each compact file.

```bash
source env.sh
m=tests.server.admission.driver_retirement
d=tests/server/admission/driver_retirement
python -B -m unittest "$m.test_order" "$m.test_loss" "$m.test_report" "$m.test_survivors"
for name in first repeat drained confirm paired; do
  python -B -u -m "$m.report" "$d/$name.json"
done
```

All five reports deliberately exit 1 after printing
`Loss or incomplete observation retained`. The first two lack full pressure
evidence. The last three retain losses. An earlier failure needs investigation.

For fresh captures choose two available CPUs. Run sequentially with exclusive
use of the test port. Keep raw observations outside the checkout.

```bash
out=$(mktemp -d)
python -B -m "$m.run" --keep "$out/base" --cpus 2 4
python -B -m "$m.report" "$out/base" --export "$out/base.json"
python -B -m "$m.run" --keep "$out/drain" --cpus 2 4 --drain
python -B -m "$m.report" "$out/drain" --export "$out/drain.json"
```

Raw replay joins socket, slot, idle stamp and exchange ordinal. Ambiguous
multiple selections on a socket can prevent attribution. Compact replay
checks the retained fields and totals. It cannot reconstruct omitted events.
[Lean](Order.lean) proves the strict classifications for every instant in
the logged bracket, or gives a possible tie for unresolved order. It assumes
a shared monotonic clock, correct instrumentation and event matching.
For a split GET the attempt is the suffix write. A one-byte read of
`G` can precede it. The [split controls](test_survivors.py) also cover
a buffered first byte in the previous exchange and require a suffix
attempt for a longer read. No split retirement was observed live.
Synthetic tests also cover ties, changed clocks, mismatched clients,
missing launches, a wrong label and reversed pause order. No listener
policy changed.
