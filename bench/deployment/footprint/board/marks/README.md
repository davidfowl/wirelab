# Where was the server at the deadline?

[Plan](https://github.com/davidfowl/wirelab/issues/296#issuecomment-8145425624) · [Diagnostic records](marks.jsonl) · [Previous timing experiment](../cpus/)

**7,432 of 9,572 late GETs had yet to start writing on the client.**
For another 1,617 the server had already returned from writing the
response. The client had yet to finish checking it. Calling the whole
delay server time would misattribute both groups.

Each wave of 1,000 requests has 50 ms from its scheduled start.
A previous wave can delay the next release. Eleven of 288 waves were
late. Six started a run of misses and five continued one. All 288,000
timed requests eventually passed response validation.

| Client observation at the deadline | GETs |
| --- | ---: |
| Wave still waiting for release | 4,000 |
| Released, client write yet to start | 3,432 |
| Client write in progress | 3 |
| Client write returned, reply check outstanding | 2,137 |
| Reply checked | 278,428 |

## What happened to those 2,137?

The [server patch](server.patch) records four marks on the same connection.
We look at the last one definitely reached by each GET at its original
deadline. A mark exactly on the boundary counts as reached.

| Last mark | GETs | What we can say |
| --- | ---: | --- |
| None | 514 | The server had yet to resume from its first successful input fill. Bytes may already have been queued. |
| First input | 0 | No definite observation between that fill and application dispatch. |
| Dispatch | 2 | The application or response preparation was still in progress. |
| Before writing | 2 | The final write had yet to return to the server code. |
| After writing | 1,617 | The server resumed from its write before the deadline. Client receipt and validation are separate events. |
| Uncertain | 2 | The feasible clock origins disagree about the last mark. |

One GET in original round 4, wave 9 is particularly useful. The client
finished checking the response **0.471 ms** after the deadline. The
server recorded write completion **1.608–1.619 ms** after the deadline.
Even the closest possible times put the check over a millisecond before
the server resumed. A rule that orders these events the other way would
reject a successful exchange.

## How can we compare two clocks?

The Go client records elapsed time from a new monotonic origin per
process. The server records .NET Stopwatch ticks at 1 GHz on the same
Linux host. Assume the two clocks have a common rate and a constant
offset during the group. Pair a request by the TCP peer port and its
ordinal on the connection. Each socket sends one request at a time.
There are exactly 18 exchanges per socket, including a warmup and a
final reuse check. The joined measurements discard the port numbers.

Let `x` be server time minus client time. Two observations constrain it.

- The first server input mark follows the start of the client write.
- The server reaches its response write before the client checks the reply.

For each request this gives an inclusive interval in nanoseconds.

```text
beforeWrite − checked ≤ x ≤ firstInput − clientStart
```

Intersect all 16,000 intervals per process, including on-time requests.
Widths ranged from 9.409 to 22.964 µs with median 11.973 µs. An empty
intersection fails the run. A nonempty one checks consistency under the
assumptions. It cannot establish clock stability or verify the join.

[Offset.lean](Offset.lean) proves the intersection specifies exactly
the offsets satisfying the two inequalities. It also proves that if
the endpoint counts agree, every offset inside gives the same count.
We checked all 2,137 classifications against Lean. The archive keeps
each wave's two extrema and the individual waiting records, normalized
relative to the deadline and lower offset. It supports replay of these
classifications. It cannot reconstruct the original socket joins or
recompute every extremum from individual on-time requests.

## A mistake the verifier missed

The [Vigil scenario](../../../../../vigil/models/board_progress.vigil)
allows the server to see input before the client's write returns and
allows the client to check the response before the server resumes.
[Replay](replay.py) judges all 4,274 endpoint traces. A separate
[pacing check](../../../../../vigil/models/pacing.vigil) judged all
270 adjacent wave pairs. Lean also replayed 288 deadline decisions
and 18 counts of first and continued misses.

In one deliberate mistake the recorder dates input at the client write
start. In the model, input should first appear at 51 ms. The mistake
moves that mark to 5 ms. The original `mutants` command reported a pass
because the change added no new violation. Yet it erased the expected
`input_seen` miss. The corrected command reports `missing input_seen`.
It checks both directions and refuses an incomplete exploration. This is
a change to the verifier. The shipping HTTP implementations are unchanged.

## Limits and reproduction

These are separate diagnostic builds. Each of six rounds runs a different
permutation of the original, cached and duplicate original apps. Each
launch runs one group instead of three. Only four of 18 launches had late
GETs. No group recorded quota throttling. With warmup and reuse, all
324,000 GETs passed. The server stores four timestamps per exchange and
the client exports port order after timing. The cost of recording was
not isolated. Do not use this run to rank builds, explain previous
misses retrospectively or override the [failed gates](../cpus/).

Run at repository root with the [board toolchain](../#reproduce), Linux
x64, four CPUs of shared cgroup v2 quota, server CPUs 0–1 and driver CPUs
3–4 with one Go slot. The recorded runs used the shared loopback lock.
The board build extracts revision `94f36137` and applies the diagnostic
changes only to temporary trees.

```bash
set -e
source env.sh
m=bench.deployment.footprint.board.marks
d=bench/deployment/footprint/board/marks
bash scripts/ci/vigil.sh
vigil/bin/vigil mutants vigil/models/board_progress.vigil
python -B -m "$m.report"
python -B -m unittest "$m.test_capture" "$m.test_offset" "$m.test_report"

umask 077
ulimit -c 0
export DOTNET_PROCESSOR_COUNT=2
out=$(mktemp -d)
for arm in stock cached; do bash "$d/build.sh" "$out" "$arm"; done
bash "$d/client.sh" "$out"
taskset -c 0,1 python -B -m "$m.check" "$out"
taskset -c 0,1 python -B -m "$m.capture" "$out"
python -B -m "$m.report" "$out"
```
