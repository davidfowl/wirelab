# When did the next GET leave?

[WireLab #208](https://github.com/davidfowl/wirelab/issues/208) adds Linux
software transmit timestamps to the [eight-worker Blood workload](../blood_busy/).
In two logged losses the worker finished its final empty receive before the
next send attempt. The four other losses came from the ordinary listener.
**A transmit timestamp leaves the worker decision unknown on those sockets.**
The [earlier #203 reset](../blood_receipt/) remains unresolved.

## What changed between the attempt and transmission?

In [repeat](repeat.json), launch 12, client 6 attempted follow-up 39 at
68.078382 ms after starting the previous GET. The final byte's timestamp
was at least 128.967444 ms after that earlier start. Assuming the worker
began its idle wait no earlier than the previous request, its 100 ms floor
rules out selection before the attempt. A selection at 102 ms and retirement
at 103 ms would fit before transmission. [Lean](Tx.lean) checks both
statements. This is a possible schedule on an unlogged connection.

Times below are in ms relative to the next attempt. A negative value
precedes it. Each row refers to a single connection. The [controls](controls.json)
delay the first follow-up by 450 ms after recording the attempt and before
calling the real send. The original held runs pause before the attempt.

| Capture and launch | Client / request | Worker selected | Worker retired | Earliest TX | Latest TX |
|---|---|---:|---:|---:|---:|
| Repeat 6 | 5 / 15 | −1.351902 | −1.345162 | 0.006471 | 0.007472 |
| Repeat 11 | 6 / 9 | −4.943117 | −4.687841 | 0.049114 | 0.049695 |
| First 17, held | 0 / 1 | −150.680861 | −150.146434 | 0.007441 | 0.008233 |
| Repeat 17, held | 0 / 1 | −151.586422 | −151.563187 | 0.005298 | 0.006109 |
| Controls 1, held inside send | 0 / 1 | 299.110638 | 299.139402 | 450.314090 | 450.315162 |

The first four brackets precede the attempt. The fifth lies strictly between
attempt and transmission. The proof quantifies over every pair of instants
inside the two brackets. When an endpoint tie remains possible the classifier
leaves the order unresolved. Worker attribution requires the last verified
request on the same socket, the same idle mark and no subsequent input.

## Workload results

Each capture runs 16 regular launches in the [#195 order](../blood_busy/run.py).
Each launch has eight incumbents, one initial GET, 40 follow-ups with the
original 30 ms requested sleeps, and one waiter after 200 ms. The client
used CPU 2 and the server used CPU 2 or 4. The ordinary and logged Blood
binary hashes each matched across captures at 0580c04.

| Regular launches | Verified | EOF | Unattempted | Waiters verified | Waiters ≥1 s |
|---|---:|---:|---:|---:|---:|
| [First](first.json) | 5,235 | 1 | 12 | 16 | 15 |
| [Repeat](repeat.json) | 5,138 | 5 | 105 | 16 | 12 |

All six losses occurred with whole writes. All 5,248 split requests
verified. All 10,379 attempted incumbent writes had a matching final byte
ID. Across the logged launches, the matching TX interval preceded the
worker input marker for 5,062 follow-ups. Whole writes use the last byte
of the GET. Split writes use the preceding write's final byte, the G of the
next GET. The input marker records a worker observation, possibly of
buffered data. Neither sample timestamps arrival at the server.

The six additional control launches are excluded above. Each whole control
lost one first follow-up and left 39 requests unattempted. Each split
control verified all 328 replies. The one-second idle admission check
applies separately to silent incumbents. Keep #4 open.

The report prints per-group medians for process CPU, peak resident memory,
incumbent replies per client workload second and p99 reply time. It uses
[#195's accounting](../blood_busy/#cost-and-variability). Server CPU includes
startup and teardown. The host ran a compiler bootstrap concurrently.
Timing probes add work, and the logged binary changes scheduling. These runs
cannot measure the cost of timestamping in isolation.

## Reproduce

Run from the repository root with the project environment, Linux x86-64,
CPython 3.12 and Lean 4. Both regular reports exit 1 with
`Regular workload lost requests` after checking the saved losses.
The separate controls report exits 0 only when the expected orders hold.

```bash
source env.sh
m=tests.server.admission.blood_transmit
d=tests/server/admission/blood_transmit
python -B -m unittest "$m.test_order" "$m.test_worker" "$m.test_report"
python -B -m "$m.report" "$d/controls.json"
python -B -m "$m.report" "$d/first.json"
python -B -m "$m.report" "$d/repeat.json"
```

For live measurements choose two available CPUs. The host denied network
namespaces, so these runs used the harness lock on loopback port 18198.
Run each capture sequentially and keep the raw data outside the checkout.

```bash
(
  cd examples/blood || exit 1
  blood check && blood build -o hello
) || exit 1
out=$(mktemp -d)
rev=$(git rev-parse HEAD)
for name in first repeat; do
  python -B -m "$m.run" "$out/$name.jsonl.gz" --cpus 2 4 --revision "$rev"
done
python -B -m "$m.run" "$out/controls.jsonl.gz" --cpus 2 4 --revision "$rev" --controls
python -B -m "$m.report" "$out/controls.jsonl.gz" --controls --export "$out/controls.json"
python -B -m "$m.report" "$out/first.jsonl.gz" --export "$out/first.json"
python -B -m "$m.report" "$out/repeat.jsonl.gz" --export "$out/repeat.json"
```

The [TX observer](../transmit_time/) assumes continuous byte numbering and
a constant realtime-to-monotonic offset over each launch. The widest
converted interval was 1,262 ns. Missing IDs stay missing, and duplicate
or unexpected IDs fail replay. Raw replay joins worker histories and TCP
records. Compact replay checks counts, clock bounds and retained loss
witnesses. It trusts the summary of successful exchanges. Only live runs
verify response bytes. Lean assumes the observer recorded the right
connection and clock samples.
