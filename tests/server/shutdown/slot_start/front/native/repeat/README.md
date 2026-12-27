# Does precompilation help the next listener?

## Expectation before measuring

The [fresh process result](../) includes runtime initialization. Test
whether the same deployment choice reduces the [#234](https://github.com/davidfowl/wirelab/issues/234)
cost after the process has already served requests. Start with an
unmodified Http11 library and its ordinary 128-slot gate. Keep
[borrowed listener ownership](../../../../../../../spec/SHUTDOWN.md#when-is-a-listener-ready).
A repeated listener must serve every queued request exactly once in
aggregate, reply 200 with the correct Date format and exactly two
payload bytes (RFC 9112 §6.3), drain, and leave every peer at EOF before
the next launch. Require one front handler on the designated request.

Use the existing two reader placements and six rotated triples of
processes per placement, with two JIT controls and one Native AOT
candidate per triple. In each process queue one GET then 128, with
five warmups and 25 measured launches at each depth. Retain warmups
separately. Require both differences against the controls to exceed
their spread. Judge complete front reply and last handler from the
listener call together, with send to reply as a separate check. Keep
the fresh and repeated results separate, including when they disagree.
Report tails, server CPU, managed allocation and reader scheduling.

## Two independent builds agreed on memory

Keep the ordinary JIT measurements for latency. AOT reduced end-of-batch
RSS beyond the two controls' spread in all 24 triples on each build. It
also reduced allocated bytes in all 12 full-queue triples on each build.
Only **two of 24** triples on each build improved both front reply and
last handler medians. The same total hides a different distribution.
The [first archive](cycles.jsonl) ran after the other local timing jobs
ended. The [independent one](review.jsonl) from shutdown_review ran
alongside builds. Keep both and the [initial six processes](smoke.jsonl)
separate. These are short, shared-host observations.

Each entry shows JIT then Native AOT. Times in µs run from Listen to
the client reading the complete front reply or to the last handler's
entry. The reply stamp precedes Date validation. Take the median of 25
launches per process, then report the median across processes. The last
column compares within each triple. A lower aggregate can still lose
against one control or fall within the spread.

| Archive | Clients | Reader | Front reply | Last handler | RSS KiB | Joint wins |
|---|---:|---|---:|---:|---:|---:|
| First | 1 | shared | 320 / 466 | 200 / 173 | 42108 / 11176 | 1/6 |
| First | 1 | separate | 384 / 401 | 249 / 155 | 42054 / 11244 | 0/6 |
| First | 128 | shared | 1500 / 610 | 6561 / 5224 | 44648 / 13314 | 0/6 |
| First | 128 | separate | 522 / 397 | 5662 / 3804 | 44302 / 12614 | 1/6 |
| Independent | 1 | shared | 533 / 246 | 284 / 134 | 42050 / 11158 | 0/6 |
| Independent | 1 | separate | 573 / 499 | 317 / 254 | 42080 / 11294 | 1/6 |
| Independent | 128 | shared | 2664 / 1475 | 7815 / 4043 | 45386 / 13056 | 0/6 |
| Independent | 128 | separate | 1077 / 570 | 6856 / 5620 | 45510 / 12292 | 1/6 |

For the first full queue with separate readers, median process CPU per
launch was 24.28 / 15.35 ms. AOT cleared the spread in only two of six.
Client CPU was 9.35 / 8.17 ms and send to reply 4.95 / 4.14 ms.
For one client with shared CPUs the front p95 got worse in five of six
(1047 / 2832 µs). Replay uses observation 24 of 25 for p95. This is
too few for a production tail estimate.

Each full capture checked 2,160 listeners and 139,320 replies including
warmups. Aggregate handler counts plus one distinguished Host do not
establish a unique handler identity per follower. Each full queue
follows 30 one-client launches. CPU includes runtime work and any JIT
compilation. RSS includes the apphost. JSON serialization follows both
batches. The server runs on CPUs 0–1, the client on 0–1 or 2–3.
Reader CPU plus runnable time exceeded its observation window on 598
and 438 of 1,800 measured launches respectively. Task accounting and
wall stamps have different boundaries. Retain the excess and avoid
inferring blocked time by subtraction.

## Decision and controls

[Joint.lean](Joint.lean) proves the strict two-threshold predicate and
that two majorities among 25 samples can guarantee only one shared
success. The tests construct exactly this case. The one full-queue
joint win in the first archive had just 12 cycles beating both JIT
medians past the spread on both clocks. Replay compares the Lean
counts and [single-clock rule](../../watch/Launch.lean) against all
52 triples across the three archives. The arithmetic assumes the
recorded times and grouping. It proves no scheduler or runtime behavior.
The [startup and socket checks](../#scope-and-reproduction) retain the same
bounds and counterexamples. No server code or concurrency rule changed.

On d127a88e independent replay rejected a missing process, wrong call
count, changed JIT flag or single binary hash, empty reader interval
and duplicate series. It accepted a copied warmup. Replay now checks
every start/join pair for duplication including warmups. A consistent
rewrite of a binary hash still passes. These are consistency checks,
not authentication.

## Reproduce

Use the [parent prerequisites](../) with .NET 11.0.101 on Linux x64,
runtime 11.0.1, server GC, two processors. Both builds used the harness
at d127a88e. Here network isolation was unavailable and the runs used
ephemeral loopback directly.

```bash
source env.sh
export DOTNET_PROCESSOR_COUNT=2 UseSharedCompilation=false
m=tests.server.shutdown.slot_start.front.native.repeat
q=tests/server/shutdown/slot_start/front/native/repeat
python -B -m unittest "$m.test_repeat"
python -B -m "$m.replay"
python -B -m "$m.replay" "$q/review.jsonl"
python -B -m "$m.replay" "$q/smoke.jsonl" --smoke
out=$(mktemp -d)
python -B -m "$m.build" "$out/tree"
python tools/netns.py python -B -m "$m.capture" "$out/tree" >"$out/results.jsonl"
python -B -m "$m.replay" "$out/results.jsonl"
```
