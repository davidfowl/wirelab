# Can the first reply and the last handler both be prompt?

**Original decision at e10edc43.** Both runs met every local timing target. Both failed
the existing process memory check. No production code changed. The
[later decision](accounting/) uses two new archives and keeps both
original rejections. The
[previous launch loop](../../#two-failure-points) can accept before
registration finishes and remains a negative control.

## What counts as a prompt start?

A host lends the server an already listening socket. We queue either
one or 128 GETs before calling the ordinary 128-slot .NET 11 JIT listener.
Start the clock immediately before the call. Stop one clock when the
reader receives the complete front reply, the other when the final
handler enters. A fast first reply can hide a queue that barely moves.

The [decision recorded before capture](https://github.com/davidfowl/wirelab/issues/234#issuecomment-8124496193)
uses the [idle-slot exercise](../../../../../library/idle_slots.py) as
a local reference. Its busy cadence is 30 ms and its idle interval is
100 ms. Reserve 90% of each interval for other work on a typical start.
Allow one cadence and one interval at the tails. This is a proposed
development budget. RFC 9112 supplies no listener deadline.

| Per combination | Required | [First](starts.jsonl.gz), worst | [Repeat](repeat.jsonl.gz), worst |
|---|---:|---:|---:|
| Reply ≤3 ms **and** last handler ≤10 ms on the same start | ≥150/300 | 251 | 260 |
| p95 of the slower clock | ≤30 ms | 10.236 ms | 13.753 ms |
| p99 of the slower clock | ≤100 ms | 24.254 ms | 19.220 ms |
| Maximum including warmups | <1 s | 197.685 ms | 194.645 ms |
| Processes with decreasing reported peak memory | 0 | **1** | **2** |

Nearest ranks 285 and 297 allow 15 and three misses respectively.
One measured start per archive exceeded 100 ms. In process 3 of the
first run, the front reply arrived at 3.531 ms and the last handler
entered at 197.685 ms. In process 52 of the repeat those times were
58.572 and 117.706 ms. Neither was a process with a memory error.

## What did the front client pay?

Each row below summarizes 96 processes. Times in ms are medians of
process medians. CPU and managed bytes are medians of batch totals
divided by 25 starts, including host and shutdown work. The two endpoints
of a range can come from different processes. No subtraction for reader
scheduling. These figures describe the rejected captures.

| Run | GETs | Front reply range | Front reply | Last entry | Send to reply | Server CPU | Reader CPU | Allocated bytes |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| First | 1 | 0.135–1.113 | 0.221 | 0.150 | 0.256 | 1.794 | 0.307 | 205,759 |
| Repeat | 1 | 0.093–0.664 | 0.212 | 0.145 | 0.245 | 1.771 | 0.309 | 196,231 |
| First | 128 | 0.243–2.064 | 0.408 | 4.167 | 3.074 | 13.720 | 5.571 | 676,022 |
| Repeat | 128 | 0.210–1.927 | 0.392 | 4.243 | 3.063 | 12.705 | 5.500 | 672,601 |

At depth 128 the fastest individual observed replies took 0.120 and
0.132 ms. These sample minima establish no lower bound. Send to reply
also includes queuing the other 127 clients. The reply timestamp follows
the full read, before validating the Date. It includes reader scheduling.
The one-second screen excludes follower replies and drain.

## Why reject both captures?

The [existing check](../native/repeat/replay.py) requires a positive,
nondecreasing process peak at least as large as current RSS. On changing
from 128 GETs to one in the same process, PeakWorkingSet64 fell by 112 KiB
in process 83 and by 48 and 32 KiB in repeat processes 8 and 42. Replay
reports every timing cell and exits 1. We retained every sample and
[declared one repeat](https://github.com/davidfowl/wirelab/issues/234#issuecomment-8124552044).

[A separate client exercise](../../../../../../bench/clients/memory/)
saw Linux VmHWM decrease. The server capture cannot identify why.
Next, pause outside the timed window at both batch boundaries. Bracket
the .NET readings with Linux VmRSS and VmHWM and read smaps_rollup
RSS/PSS independently. Preserve raw values and report maximum observed
RSS separately. A running maximum would hide this disagreement.

## Scope and review

Each archive covers 96 fresh processes, 960 warmups and 4,800 measured
starts. Cross two queue orders, shared or separate reader CPUs, and
plain or schedstat reader. Reverse process order on alternate rounds.
Each combination has 12 processes, each running five warmups then 25
measurements per depth. Each start requires the expected 200 replies,
Date and two-byte payload, aggregate handler count, one designated front
handler, drain and EOF. Identical followers and aggregate counts cannot
establish individual callback identity. Starts within a process can
correlate. Steady traffic, Native AOT, arbitrary scheduling and deployment
targets remain outside this result.

[Lean](Budget.lean) proves the hit/miss partition and the relation
between a joint tail miss and either clock exceeding its bound.
[Tests](test_budget.py) compare its count-based decisions against sorted
Python ranks in all 32 combinations and boundary controls. This assumes
the timestamps and grouping. It does not verify clocks or the runtime.

At aa6f8454, reviewer `admission_gap_reviewer` independently replayed
both rejections in a separate checkout and recounted all 11,520 starts.
Reviewer `allocation_review` reproduced the peak drops and showed that
a collapsed front interval and an undersized standalone input escaped.
Replay now rejects both and tests compare build identities across
archives. Consistent replacement of all hashes remains possible.

The existing launch, cancellation, borrowed backlog and held-worker
checks passed. Omitting joins exposed 18 early returns in the async
control. The [startup model](../../Startup.tla) retains its bounds of
one to three slots. The scripted transport passed 1,000 schedules. All
48 registration traces, the extra-worker control and the live C# idle
checks passed. No release override follows from any of these checks.

## Reproduce

Linux x64 6.18.64, AMD EPYC 9V74, quota four CPUs, affinity 0–4,
server CPUs 0–1, reader 0–1 or 2–3. SDK 11.0.101, runtime 11.0.1,
server GC, Python 3.11+, Lean and TLC. Same binary across both runs.
Library sources at 0124a855, capture at aa6f8454. Use ephemeral
loopback ports on a quiet machine. Run the two replay commands
individually to see the expected nonzero exits.

```sh
source env.sh
export DOTNET_PROCESSOR_COUNT=2 UseSharedCompilation=false
s=tests.server.shutdown.slot_start
m=$s.front.budget
p=tests/server/shutdown/slot_start
python -B -m unittest "$m.test_budget" "$s.front.native.repeat.test_repeat" \
    "$s.front.native.test_native" "$s.front.cold.test_replay"
python -B -m "$m.replay"
python -B -m "$m.replay" "$p/front/budget/repeat.jsonl.gz"
```

```sh
out=$(mktemp -d)
python -B -m "$m.capture" build "$out/tree"
python -B -m "$m.capture" run "$out/tree" >"$out/start.jsonl"
python -B -m "$m.replay" "$out/start.jsonl"
```

Run controls separately with TLC_JAR pointing at tla2tools.jar.

```sh
lean -DwarningAsError=true "$p/Gate.lean"
python -B -m "$s.model"
for probe in Start Live Join; do python -B -m "$s.run" "$probe"; done
python -B tests/server/simulation/listener.py
python -B -m tests.server.admission.startup.run --live
python -B -m tests.server.admission.startup.control
dotnet build examples/csharp -c Release
python -B -m tests.library.idle_slots csharp
```
