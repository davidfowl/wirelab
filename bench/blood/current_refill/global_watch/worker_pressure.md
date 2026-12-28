# Can worker handovers reuse a listener registration?

## Rule before measurement

For #303, compare the disposable public Blood watch probe at
`c354b441941121670fa84a789fd4bdf23548ef8a` with the same build plus a
lazy worker probe per acceptor. Keep the watch probe independent. A
worker may share a registration with other workers of its acceptor.
Every attempted handover that previously checked the queue must still
sample the live listener at that point. Use level readiness with a fresh
zero-timeout wait. An unread client must remain visible across checks.
A client consumed by an accept must disappear, even if both ends of its
connection stay open. An absent listener yields no permission to close.

Acquire the socket mutex first and then the worker probe mutex. Release
both before taking the table for the claim. Close the probe before
returning the listener to its host and on final release if still open.
Retain the one-shot fallback on setup failure. A wait failure gives no
positive observation. Allow one extra poller and report vector per
acceptor, independent of worker count. Keep admission capacity, workers,
body budget, probe rate, epoch checks, election, deadlines and final
socket checks unchanged. No edits to the shipping server.

## Checks

Use real loopback queue changes and a handback with a queued peer.
Challenge a cached positive, an edge registration and missed cleanup.
Use the existing public and paired handover gates on CPUs 0 and 1 for
one, two and four watches. Require each split waiter strictly below one
second including client delays. Preserve traced and ordinary misses,
verify all incumbent replies on each trace, and distinguish scheduling
before the final suffix from the remaining wait. Report server CPU,
client CPU and peak server RSS separately. Compare against the pinned
watch-only results and request an independent reverse run.

The probe cannot reserve a peer. A rival may accept between the worker's
sample and its claim. The existing epoch and full-listener checks remain
necessary. Sequential fixtures cannot establish fairness, concurrent
shutdown safety or a wall-clock bound.

## Where reuse matters

[The generator](worker_pressure.py) keeps the guarded watch build and
replaces both transformations normally used by the receive scratch
experiment. It applies no changes to receive storage. The single change
in `hand_over` redirects the queue check into [the probe](worker_pressure.blood.in).
An affirmative observation still precedes the final peer read and the
guarded claim. A successful handover can announce a last reply under
RFC 9112 §9.6.

This probe cannot speed every split exchange. Until the 100-request
share is exhausted, `hand_over` returns early if the receive buffer
already contains bytes from the next request. The split client sends
that prefix with every GET before the last suffix. Its 39 requested
30 ms pauses already cost 1,170 ms against a head start of roughly
200 ms. Keep all of this time in the deadline. Buffered bytes and
requests actually offered for handover are unobserved in these trials.

The native [fixture](test_worker_pressure.py) uses the actual worker
probe, pinned nonblocking accept and handback. It trims unrelated
teardown from `Acceptor.release` to fit the miniature acceptor. On real
loopback sockets, an edge registration missed a held peer, a cached
positive survived accept and skipping cleanup left the registration
live at handback. Each change failed at the intended assertion. Final
release without handback also cleared the probe.

A separate instrumented build counted **one registration for eight
observations**. The fixture sampled an empty queue, then two clients
twice each before accept and once each after accept, then a final
queued client before handback. Reopening on every check still got the
queue answers right but failed the setup count. These counts apply to
the fixture only. Setup and wait errors are outside its coverage.

## Results

Keep the worker change experimental. [Ordinary admission and paired
handover](worker_pressure-gates.txt) passed on all three watch counts.
The quiet second waiter took 962.4, 965.9 and 966.4 ms respectively.
The descriptor loops found zero growth after 400 waits and 160
connections per watch count. They cannot tell how many pollers were
already open. The strict split check missed **13 of 24** across the
[forward](worker_pressure-split.jsonl.gz) and [reverse](worker_pressure-split-reverse.jsonl.gz)
orders. An independent build from an archive matched the binary digest.
Capture and replay exit 1 in each order.

| Order | Watches | Prior watch-only passes | Worker passes | Worst worker wait ms | Server CPU ms | Client CPU ms | Peak RSS KiB |
|---|---:|---:|---:|---:|---:|---:|---:|
| Forward | 1 | 3/4 | 1/4 | 1023.417 | 55.79 | 81.03 | 2744 |
| Forward | 2 | 4/4 | 2/4 | 1041.693 | 59.52 | 78.51 | 2880 |
| Forward | 4 | 4/4 | 3/4 | 1019.475 | 65.13 | 56.07 | 3164 |
| Reverse | 1 | 1/4 | 2/4 | 1105.546 | 63.15 | 103.86 | 2744 |
| Reverse | 2 | 2/4 | 2/4 | 1151.463 | 100.78 | 120.04 | 2868 |
| Reverse | 4 | 2/4 | 1/4 | 1144.260 | 91.49 | 97.20 | 3166 |

CPU and RSS are worker build medians across two ordinary and two
traced launches. The watch-only [forward](pressure-split.jsonl.gz)
and [reverse](pressure-split-reverse.jsonl.gz) ran separately. These
samples cannot establish a change in CPU or attribute a deadline miss
to the added worker mutex.

The first final suffix attempt already exceeded the deadline in
**all five traced misses**. Eight other misses were untraced. Each
trace verified 328 incumbent replies. The closest pass took
999.992038 ms. The last column includes network and client scheduling.

| Order | Watches | Least sleep time less head start ms | First final suffix attempt ms | Attempt through waiter verification ms |
|---|---:|---:|---:|---:|
| Forward | 1 | 976.392 | 1018.627 | 3.303 |
| Forward | 1 | 975.603 | 1002.797 | 1.419 |
| Reverse | 4 | 974.769 | 1011.055 | 2.093 |
| Reverse | 1 | 983.824 | 1027.606 | 6.628 |
| Reverse | 1 | 1017.233 | 1100.465 | 5.080 |

The final row exhausted the deadline even counting only each incumbent's
39 actual sleeps less its own head start. The first finisher spent
1,227.365 ms asleep, 11.198 ms sending and 61.827 ms waiting for verified
replies before the last suffix. The exchange includes both endpoints.
Reusing a registration at the final handover cannot recover elapsed
time if those earlier timings stay fixed.

## Reproduce

Use the existing Blood environment and shared timing lock, with the
same CPU affinity for forward and reverse. Choose fresh paths for
captures. Keep nonzero results and replay each split file even on
failure. For the independent order, add `--reverse` to split capture
and replay.

```bash
m=bench.blood.current_refill.global_watch
w=$m.worker_pressure
flock "$lock" python -B -m unittest "$m.test_worker_pressure"
flock "$lock" python -B -m "$w" --build "$out/blood-worker"
flock "$lock" taskset -c 0,1 python -B -m "$w" --binary "$out/blood-worker"
flock "$lock" taskset -c 0,1 python -B -m "$w" --binary "$out/blood-worker" --split "$out/split.jsonl.gz"
flock "$lock" python -B -m "$w" --split "$out/split.jsonl.gz"
flock "$lock" python -B -m "$w" --watch --split "$p/pressure-split.jsonl.gz"
```

Here `p` is the directory containing this note. The watch-only control
digest is `36dbaadb8be86224c3d9db676c2be42f45ced559d87ddf8ee36c08a6041307d6`.
The worker build produced `32fa47ce471da7f564b90009b9f219f17f64883e539937bd68b40549478ebdb4`.

## Racing handback

[WorkerProbe.tla](WorkerProbe.tla) treats the two nested mutexes
as one outer socket lock and gives two workers and a returning
watch one acquisition each. TLC explored 24 states and caught early
unlock, reopening an absent socket and retaining an open poller.
A separate witness reaches release after the workers finish.
[The placement check](test_worker_model.py) checks lock order,
final cleanup and the later table recheck. Run it with
`python -B -m unittest "$m.test_worker_model"`. [Vigil](../../../../vigil/models/refill_news.vigil)
models serialized samples and release. The successful-setup
[Lean bound](Pressure.lean) applies to the worker registrations
separately by indexing checks by acceptor, assuming one socket
lifetime per acceptor. The two probes together can therefore hold
two extra descriptors per watch. None of these models bounds time.
