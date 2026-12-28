# Can the grouped listener keep a crowded connection reusable?

The [parked candidate](../../../../tests/server/admission/handover/window/watch/batch/qualification/parked/README.md)
lost one reused request in each of the second crowded and fixed-count
checks. RFC 9112 §9.5 permits asynchronous closure. Local #303 policy
keeps the stronger no-loss requirement. Count an attempted reused GET
that receives no complete reply separately from an EOF seen before
sending, and separately from failure on a fresh connection. All three
fail the original workload. Preserve the 100 ms minimum client interval before
observing a close, every completion and all original checks.

Use the [armed example](armed_move.md) without the experimental cost
rule. Fix the total at eight slots and eight workers. Repeat only the
two affected checks from the original schedule at one, two and four
watches. Use its 16 clients, seed 1 and pause distribution. Crowded
shares CPU 0 for three seconds. Fixed count uses CPU 0 for the client,
CPU 1 for the server and 128 successful responses per client with the
original 60 second ceiling. Start a fresh process for each case.
Reverse watch order on an independent build for block two. Retain
every miss without retrying. Do not infer server decision times from
an uninstrumented executable, or a throughput ranking from these checks.

In a separate diagnostic, keep the same two original client checks
and add the existing per-connection events. Match each admission by
watch, local place, acceptance stamp and client port. Record every
attempt at forced retirement, bracketing the last readiness poll
through the decision. Emit the handover decision after the worker visit returns.
Check it against the actual closing response. A worker mark alone
cannot establish delivery. Compare actual wake times to requested
pauses. Preserve the original diagnostic's missing-evidence checks.

## Reuse passed, with a cost for extra watches

[First order](armed-reuse.jsonl) and [independently rebuilt reverse](armed-reuse-reverse.jsonl)
verified 16,314 responses and 3,195 announced closes. All 12 checks
passed. No lost request, early EOF or cut batch was observed. The
shortest client interval from starting a connection to verifying a
closing response was 124.075 ms. Both orders used the same
[example pin](vacancy_gate.py). The old [two losses](../../../../tests/server/admission/handover/window/watch/batch/qualification/parked/wide-controls.jsonl)
still fail on replay. Those observations came from another build
with different timing. Their cause cannot be deduced from these runs.

For the same 2,048 checked GETs, four watches cost 74% more server CPU
in the first order and 50% more in reverse than one. All six took
9.46–9.77 s including the clients' pauses. There is no case here for
adding watches to a single server CPU. This says little about adding
cores under continuous demand. All times in the table are ms. CPU
is process time. Peak is server RSS in KiB. The p99s run from connect
start or reuse attempt through client verification, respectively.

| Order | Watches | Server CPU | Client CPU | Peak | First p99 | Reused p99 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| First | 1 | 445.713 | 620.462 | 2676 | 233.83 | 2.76 |
| First | 2 | 533.572 | 633.406 | 2832 | 248.16 | 5.75 |
| First | 4 | 774.987 | 676.564 | 3100 | 249.58 | 5.00 |
| Reverse | 4 | 749.934 | 717.124 | 3088 | 219.67 | 2.62 |
| Reverse | 2 | 549.777 | 636.684 | 2832 | 220.08 | 2.03 |
| Reverse | 1 | 499.344 | 659.162 | 2704 | 238.70 | 2.43 |

## Which close did the client see?

In the [separate diagnostic](armed-reuse.jsonl.gz) all 1,583
worker offers matched a verified announcement on the same connection
and request number. No final watcher poll was recorded. This exercises
ordinary worker handover. It leaves the forced-retirement path untested
here. An omitted watcher mark cannot be excluded. In 109 cases the
client had already verified the response when the worker emitted its
mark. The timestamps cannot establish the instant the choice was made.

The [build](armed_reuse_build.py) stamps admission A after placing the
guest and C on visit return if hand_over set the close flag. C can
include a parked or failed write. S means the final check kept the guest,
including on a poll error. R means the watcher vacated its place.
Logging and address lookup add work and can affect dispatch.

[Replay](armed_reuse_trace.py) rejects the one-watch fixed-count trace
under the original unique-port rule. **Thirteen ports occurred twice.**
In one case even watch and seat repeated. Keep this rejection. A
separate lifetime analysis requires a unique admission on the same
port between connect start and first response, plus a terminal event
strictly before a port is used again. Each of the 13 first connections
ended with an announced close at least 871 ms before the next connect.
This projection passes the original stream checks with a distinct key
for each lifetime. It assumes comparable monotonic clocks on one host
and exactly one earlier startup probe. Reviewer rattle_watches
independently rebuilt the marked binary and checked the joins.

Measured p99 wake delay beyond the requested pause on connections
kept open was 2.55, 4.67 and 34.89 ms for crowded and 2.95, 16.57 and
2.66 ms for fixed count in ascending watch order. The four-watch
crowded trace had a 4.02 ms p99 reuse exchange. The client could be
late to start a fast exchange. The percentiles describe different
samples and cannot be added.

[Lean](ReuseCounts.lean) checks the fixed-count equations in
[check_cost](../../../../tests/server/admission/handover/window/watch/replay.py).
One additional fresh loss and reconnect preserves both equations
and all 2,048 completions. The [test](test_armed_reuse.py) makes
this change on all 11 fixed-count records including the old misses.
The separate no-loss check rejects every changed row. The proof
assumes the counters. It cannot establish that all events were logged.

Keep the [armed handover model and deadline failures](armed_move.md).
This reuses the same local policy, native composition tests, TLC
interleavings and Vigil handover traces. No new connection to a
formal timing model is claimed for these six diagnostics. The unchanged
split gate still misses 12 of 24 trials. No shipping change or
qualification follows. This test identifies Blood-specific watches
and offers. See the [other servers' split observations](eight_split.md) separately.

## Repeat

Use the [same toolchain, preimage and timing lock](release_move.md#repeat).
Use a fresh output directory. For the reverse order rebuild the
example independently. Omit capture arguments to replay existing files.
The first diagnostic replay below deliberately rejects the repeated port.

```bash
m=bench.blood.current_refill.global_watch
python -B -m "$m.armed_move" "$out/example"
taskset -c 0,1 python -B -m "$m.armed_reuse" "$out/first.jsonl" --capture "$out/example"
python -B -m "$m.armed_move" "$out/second"
taskset -c 0,1 python -B -m "$m.armed_reuse" "$out/reverse.jsonl" --reverse --capture "$out/second"
python -B -m "$m.armed_reuse_build" "$out/observed"
taskset -c 0,1 python -B -m "$m.armed_reuse_trace" "$out/marks.jsonl.gz" --capture "$out/observed"
python -B -m "$m.armed_reuse_trace" "$out/marks.jsonl.gz" --lifetimes
python -B -m unittest "$m.test_armed_reuse" "$m.test_armed_move" "$m.test_armed_move_native" "$m.test_armed_move_model"
```
