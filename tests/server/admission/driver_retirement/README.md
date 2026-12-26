# Which selected connections still answered?

[WireLab #207](https://github.com/davidfowl/wirelab/issues/207) pairs the
[#155 drivers](../drivers/) with [worker events](../../../library/busy_timeline.py)
on an instrumented .NET 11 example at 14465c4. The watcher claimed an idle
slot seven times across 64 launches. **Three claims led to verified replies
on the same socket. Four ended in EOF.** All seven involved the threaded
driver sending whole requests.

## Where the time went

The watcher samples a candidate, tries to claim it with compare-exchange,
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

All 64 waiters verified. The separate idle admission limit of one second
does not grade busy admission. Four event-loop launches lacked an incumbent
close marker needed to confirm pressure. The two later captures kept the
server alive for up to a second **after** the meter stopped, until the log
contained 130 releases including the readiness probe and waiter. Replay
still checks identities. The later runs cannot repair the earlier records.

In confirm, whole requests with threads versus the event loop used median
client CPU of 808 versus 740 ms, server CPU of 670 versus 627 ms and peak
RSS of 44.87 versus 44.68 MiB. Median per-launch p99 pause was 108 versus
64 ms. The repeat had p99 pauses of 68 ms for both. Replay prints all
groups including managed allocations, replies per measured second and
reply latency. The meter includes instrumentation. The host also ran a
compiler bootstrap, and the shared cgroup recorded throttling in all four
captures. The drivers differ in buffering, submission timing and scheduling.
These observations cannot rank server performance or close #4.

## Reproduce on Linux

Use the project environment, Python 3.12, .NET 11 and Lean 4. From the
repository root, run the offline tests and replay each compact file.

```bash
source env.sh
m=tests.server.admission.driver_retirement
d=tests/server/admission/driver_retirement
python -B -m unittest "$m.test_order" "$m.test_loss" "$m.test_report"
for name in first repeat drained confirm; do
  python -B -u -m "$m.report" "$d/$name.json"
done
```

All four reports deliberately exit 1 after printing
`Loss or incomplete observation retained`. The first two lack full pressure
evidence. The last two retain losses. An earlier failure needs investigation.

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
Synthetic tests exercise ties, changed clocks, mismatched clients, missing
launches and a deliberately incorrect label. No listener policy changed.
