# Can two idle buffers serve eight concurrent uploads?

[Worker recovery #257](https://github.com/davidfowl/wirelab/issues/257) · [Buffer ownership](../pool/) · [Fixed connections](../resident/) · [Reproduce](#reproduce)

**Yes, but how often they help depends on when handlers finish.**
Eight clients received permission to upload before any sent a body.
In 67 of 72 pooled waves under normal scheduling, an upload used a
vector returned earlier in that same wave. When we held all eight
bodies simultaneously, that number fell to zero.

| Scheduling | Build | Quiet growth misses | Peak misses | Reuses per 576 checkouts |
| --- | --- | ---: | ---: | ---: |
| Normal | Ordinary | 8/8 | 0/8 | — |
| Normal | Two idle slots | 3/8 | 0/8 | 303 |
| All eight bodies held | Ordinary | 8/8 | 0/8 | — |
| All eight bodies held | Two idle slots | 0/8 | 0/8 | 128 |

**Keep the pool experimental.** Against the ordinary API the pool
build lowered observed peak resident memory (RSS) in all 16 pairs. The three growth misses
under normal scheduling still count. The pool build raised CPU per
success in six pairs. These builds also differ in how they allocate
the first vector. The [zero-slot control](#did-reuse-itself-reduce-the-peak) kept
that allocation behavior. Reuse alone lowered the peak in 0/8 pairs.

The first 96 periods returned the full 32 MiB of credit. Each quiet check
saw two sockets and 67 threads. Across both series all 10,368 checked
application requests succeeded. The slowest timed GET took 45.37 ms.
The two live commands both exited 1 because of the growth misses.

## How can a run with less reuse pass more often?

Consider the two ordinary-schedule **pool** starts with rotating
fixed-length uploads. The final reading is identical.

| Start index | First quiet RSS | Second | Third | Reuses | Growth verdict |
| --- | ---: | ---: | ---: | ---: | ---: |
| 1 | 24,724 KiB | 37,648 KiB | 37,648 KiB | 32 | 52.3% · miss |
| 2 | 37,024 KiB | 37,648 KiB | 37,648 KiB | 26 | 1.7% · pass |

For each of the three workload pairs with opposing pool verdicts,
the lower initial reading led to a miss even though both starts
ended at the same RSS. Dropping the first reading would still leave a
miss on persistent chunked uploads. The second pool start went from
25,348 to 33,548 KiB between quiet readings two and three (+32.35%).

With forced overlap, all eight pool processes
already had 36,192–37,080 KiB resident at the first quiet reading.
They ended at 37,648–37,652 KiB. Forcing overlap changes how early
memory is used, along with the synchronization and request order.
The barrier cannot qualify the ordinary server.

## Trial results

Each pair uses the same framing and connection schedule. Compare
the first number in each ordinary row with the first in the pool
row, then the two second numbers. Hits count successful buffer
checkouts from the pool over 72 uploads per process.

### Normal scheduling

| Upload sockets | Build | Quiet growth % | Peak KiB | CPU µs/success | GET p99 ms | Hits |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| Fixed, keep | Ordinary | 36.2 / 21.2 | 43,284 / 41,744 | 10,555.0 / 3,893.5 | 45.37 / 11.37 | — |
| Fixed, keep | Pool | 3.9 / 4.4 | 37,648 / 33,552 | 10,859.4 / 5,098.5 | 21.89 / 10.59 | 33 / 37 |
| Fixed, rotate | Ordinary | 26.5 / 50.9 | 50,432 / 55,308 | 6,451.9 / 12,290.5 | 23.53 / 33.95 | — |
| Fixed, rotate | Pool | 52.3 / 1.7 | 37,648 / 37,648 | 6,843.4 / 7,720.3 | 19.57 / 20.03 | 32 / 26 |
| Chunked, keep | Ordinary | 88.7 / 25.5 | 47,796 / 36,300 | 7,372.4 / 5,769.1 | 16.66 / 12.42 | — |
| Chunked, keep | Pool | 4.5 / 40.1 | 33,548 / 33,548 | 5,782.4 / 5,306.8 | 21.97 / 10.93 | 46 / 44 |
| Chunked, rotate | Ordinary | 34.7 / 34.3 | 45,836 / 52,980 | 5,181.5 / 5,827.2 | 15.79 / 37.19 | — |
| Chunked, rotate | Pool | 2.2 / 19.1 | 29,452 / 29,452 | 4,834.6 / 5,422.0 | 8.65 / 20.5 | 46 / 39 |

The pool reduced CPU per success in five of eight pairs and the worst
period GET p99 in seven. Both fixed-length pairs on persistent sockets
used more CPU. The client driver spent 24–180 ms per process runnable
but waiting for CPU across the measured windows.

### Full overlap

| Upload sockets | Build | Quiet growth % | Peak KiB | CPU µs/success | GET p99 ms | Hits |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| Fixed, keep | Ordinary | 33.1 / 18.1 | 52,252 / 49,432 | 8,403.6 / 7,291.3 | 4.18 / 4.55 | — |
| Fixed, keep | Pool | 4.0 / 3.9 | 37,648 / 37,652 | 9,739.0 / 6,735.7 | 7.56 / 7.9 | 16 / 16 |
| Fixed, rotate | Ordinary | 20.6 / 22.6 | 56,076 / 51,716 | 7,476.6 / 7,416.8 | 6.29 / 5.67 | — |
| Fixed, rotate | Pool | 1.7 / 1.5 | 37,652 / 37,652 | 8,835.7 / 7,257.6 | 7.87 / 4.15 | 16 / 16 |
| Chunked, keep | Ordinary | 20.0 / 29.9 | 47,064 / 50,928 | 8,483.6 / 8,159.2 | 10.76 / 4.21 | — |
| Chunked, keep | Pool | 3.9 / 3.9 | 37,648 / 37,652 | 6,456.3 / 5,263.6 | 9.43 / 14.31 | 16 / 16 |
| Chunked, rotate | Ordinary | 13.7 / 31.1 | 61,448 / 60,184 | 6,354.9 / 7,612.7 | 3.84 / 6.61 | — |
| Chunked, rotate | Pool | 1.5 / 1.7 | 37,652 / 37,652 | 6,257.4 / 7,677.6 | 6.45 / 10.62 | 16 / 16 |

CPU per success fell in five of eight pairs, while the worst GET p99
fell in only two. The diagnostic delays upload checksum work until
the 20 independent GETs have finished. Compare within each schedule.
The lower absolute latencies here cannot predict normal service.

| Records | Normal scheduling | All eight bodies held |
| --- | --- | --- |
| Process CPU, native hashes and original verdicts | [Attempts](attempts.csv) | [Attempts](held/attempts.csv) |
| Driver and server clocks, memory and progress | [Samples](samples.csv) | [Samples](held/samples.csv) |
| Original sockets, replacements, body ownership and reuse | [Waves](waves.csv) | [Waves](held/waves.csv) |

## Did reuse itself reduce the peak?

**No reduction in any of eight matched pairs.** The first comparison
changed the allocation strategy and ownership along with reuse.
We therefore ran another 16 starts with the same borrowing handler,
pool lock, diagnostics and full-size allocation on a miss. We varied
only the idle limit. With zero slots we discard every vector. With two we use
the same binary as in the normal comparison above.

| Upload sockets | Idle limit | Quiet growth % | Peak KiB | CPU µs/success | GET p99 ms | Hits |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| Fixed, keep | Zero slots | 34.2 / 34.2 | 37,648 / 37,648 | 12,262.6 / 9,044.7 | 242.56 / 21.07 | 0 / 0 |
| Fixed, keep | Two slots | 17.1 / 4.0 | 37,652 / 37,648 | 6,984.4 / 8,515.1 | 26.29 / 15.18 | 28 / 26 |
| Fixed, rotate | Zero slots | 1.7 / 31.3 | 33,548 / 37,644 | 5,004.1 / 7,557.7 | 10.82 / 52.15 | 0 / 0 |
| Fixed, rotate | Two slots | 16.4 / 30.4 | 33,548 / 37,648 | 5,463.2 / 5,975.8 | 25.92 / 14.28 | 37 / 25 |
| Chunked, keep | Zero slots | 4.4 / 48.4 | 33,548 / 29,444 | 4,487.1 / 4,391.7 | 9.63 / 7.28 | 0 / 0 |
| Chunked, keep | Two slots | 40.1 / 5.0 | 33,548 / 29,452 | 5,758.4 / 6,426.1 | 8.71 / 18.35 | 44 / 45 |
| Chunked, rotate | Zero slots | 16.4 / 2.3 | 33,548 / 29,448 | 5,859.8 / 5,055.5 | 16.05 / 21.99 | 0 / 0 |
| Chunked, rotate | Two slots | 2.4 / 16.4 | 33,548 / 33,552 | 5,315.7 / 5,633.8 | 40.29 / 14.97 | 41 / 42 |

The two-slot build reused 288 vectors in 576 checkouts. Peak RSS tied
in four pairs, rose by 4–8 KiB in three and rose by 4,104 KiB in one.
CPU per success fell in four pairs and rose in four. Worst-period
GET p99 fell in five pairs and rose in three. Keep the 242.56 ms
outlier. Neither build missed the peak or two-second limit. Both
missed quiet growth on five of eight starts. The live command exited
1 with all 5,184 application requests verified.

Two observations change the decision. First, the two-slot binary
missed growth three times in the first ordinary series and five on
repetition. Second, the zero-slot build reached similar peaks without
reusing a single vector. These records give no basis for adding
the borrowing API and lock to reduce peak RSS. The next test should
isolate allocation timing under the ordinary owning API, keeping
cold starts, partial uploads and turnover in scope.

[Control attempts](control/attempts.csv) · [Period measurements](control/samples.csv) · [Pool counters](control/waves.csv) · [Paired comparison](compare.py)

## Why eight grants do not predict eight live bodies

The [pool](../pool/pool.patch) takes a vector only on the first
positive decoded slice. A full request returns a vector after the
borrowing callback. Two listeners can therefore report the same
free upload credit and use different numbers of buffers.

Start empty and give three clients permission to send. The
[TLA+ model](Waves.tla) produces this counterexample to the
assumption that grants imply simultaneous use.

| Action | Checked out so far | Returned so far | Idle | Reuses |
| --- | ---: | ---: | ---: | ---: |
| Start | 0 | 0 | 0 | 0 |
| A takes | 1 | 0 | 0 | 0 |
| B takes | 2 | 0 | 0 | 0 |
| A returns | 2 | 1 | 1 | 0 |
| C takes A's vector | 3 | 1 | 0 | 1 |
| B returns | 3 | 2 | 1 | 1 |
| C returns | 3 | 3 | 2 | 1 |

If C takes before A returns, there are zero reuses. Both schedules
leave two idle vectors. Looking only at the last idle count loses
the distinction.

* [Lean](Reuse.lean) checks both outcomes and proves a general rule.
  When all checkouts precede every return, a wave of `n` uploads
  reuses exactly `min(initial idle, n)` vectors. So an empty two-slot
  pool with nine such waves of eight gives zero hits, then eight
  waves of two hits each. The pool persists across quiet periods.
* [TLC](model.py) checked 1,873 distinct states, starting with one to
  eight admitted requests, zero to two idle buffers and both scheduling
  policies. Counts erase client identity. With weak fairness of the
  combined checkout or return action, every wave completes. Each
  non-stuttering step advances a finite counter. Removing fairness
  permits stuttering before completion. TLC checks
  deadlock, allows stuttering at completion and requires the exact
  seven-state counterexample above when the false rule is enabled.
* [Replay tests](test_replay.py) extend the early return to eight
  clients. They accept the extra hit only without the barrier and
  reject a first-wave hit count of eight from an empty pool.
  [The native control](early.py) checks a related order using real
  sockets. A finishes first, B takes A's vector and waits for the
  rest of its body. C finishes while B still owns that vector.
  Three simultaneous grants leave two idle vectors and one hit.

The argument assumes full payloads with exact vector capacity,
successful allocations, one synchronized take and give per request,
no other pool users, and no saturated counter. The model starts after
admission. It abstracts socket reads, cancellation, allocator behavior
and the clock. In particular, weak fairness cannot establish the
two-second client deadline. [The separate credit model](../pool/MODEL.md)
includes short and discarded bodies and the response lifetime.

## What does the counter check establish?

Let `i` be the starting number of idle vectors and `h` the increase
in the hit counter. For eight checkouts and eight full returns the
observed end count must be `min(cap, i + 8 − h)`. Start with the
idle vectors and add one for each checkout that missed. If a return
ever discards a vector because the pool is full, the remaining live
plus idle stock cannot fall below the cap in this full-return model.

[Lean](Interleaving.lean) follows all legal checkout and return
orders subject to a bound on outstanding bodies. The number of live
plus idle vectors never exceeds the larger of the initial idle count
and that bound. Here the bound is eight. That covers full-size vectors
in this model. It leaves allocator retention and all other memory
outside the argument. The [native replay](replay.py) checks the
end-count equation, the first miss from an empty pool, and the exact
hit rule where the diagnostic establishes overlap. It cannot recover
a unique history from final counters or prove that every possible
server execution follows this model.

## What did the driver vary?

[Measure](measure.py) · [Replay](replay.py) · [Regression checks](test_replay.py)

Start with the [ordinary native listener](../../../../../src/rattle/checks/soak.rs)
and the same source with the [two-slot pool](../pool/pool.patch).
The ordinary callback owns its request. The experimental callback
borrows it. The listener can therefore return the vector after the
callback. The upload credit stays charged through output. For pooled
uploads we reserve vector capacity on the first decoded data. This
comparison changes ownership and allocation as well as reuse.

For each framing and socket policy run four fresh processes in order
A, B, B, A. A is the ordinary build and B has the pool. Repeat the
entire matrix with two diagnostic builds. The [ordinary](../../retention/live.patch)
and [pooled](hold.patch) diagnostics wait inside each handler until
all eight bodies are present. No worker performs an allocator sweep.

Each process serves three periods. Within a period, 20 independent
GET clients and a control client keep their original sockets for
three waves. Eight upload clients either keep their sockets or
replace all eight before waves two and three. For each replacement
the client half-closes, waits for EOF and opens a new connection.
A replacement can reach the same worker. The comparison tests
connection turnover, without assuming a particular worker assignment.

Each wave issues eight `Expect: 100-continue` requests of 4 MiB.
The control client checks that all 32 MiB are charged before the
first body byte is sent. The payload changes with each wave to
catch stale content. We compute the expected checksums over
nonuniform bytes before starting a server. Both framing choices
use the same decoded data.

* With ordinary scheduling the uploads and the 20 independent GETs
  can complete in any order.
* With the test barrier, the client waits for exactly 32 MiB of
  complete payloads and zero free credit. All 20 independent GETs
  must finish before the control connection releases the handlers.
  The counter spans the checksum work. For the borrowing adapter
  it drops just before callback return. The pool receives the
  cleared vector only after return.

Verify all upload lengths and checksums, then a distinct successor
GET on each upload socket. Require full credit and zero held bytes
where observable. The control connection reads the pool's idle
count and cumulative hits. On builds without a pool the same path
echoes an empty query and the driver records −1 for both counters.
The [resident driver](../resident/) provides the other wave fields.

## Limits and clocks

Each period has a 15-second watchdog, 108 application successes and
60 timed independent GETs. With only 60 samples the reported p99 is
the maximum. Control requests do not count as successes. The wave
clock runs from the first grant request through the post-reply RSS
reading. Active period time also includes opening and replacing
sockets, pool queries and the [sampler](../burst/observer.py).
Whole-process server CPU per success includes startup, quiet checks
and shutdown. Client process CPU includes the sampler. Linux
schedstat measures driver-thread execution and runnable wait
separately. Wall time alone cannot assign a delay to the server.

After each period close all sockets and run the existing
[soak checks](../../../run.py). Keep the original limits.

* Compare the higher of the last two quiet RSS samples with the
  first, allowing 10% growth. Keep all cold measurements.
* Check startup RSS plus 64 MiB against the observed peak, including
  in-flight and quiet readings. The expanded peak flag can count
  the same excess as the original driver. Sampling may miss a peak.
* Require a small GET within two seconds, steady-client progress,
  full upload credit, no increase in quiet socket or thread counts
  and a clean shutdown.

These short shared-host observations cannot establish a long-term
memory plateau, allocator attribution or a throughput ranking.
Pool hits count transfers of existing vectors. They say nothing
about allocations for headers, parser buffers or application code.

## Reproduce

From the repository root with the pinned tools installed, run the
checks on the saved records.

```sh
source env.sh
dir=bench/soak/rattle/worker_recovery/turnover
pkg=bench.soak.rattle.worker_recovery.turnover
python -B -m unittest "$pkg.test_replay"
python -B -m "$pkg.replay" "$dir"
python -B -m "$pkg.replay" "$dir/held" --held
python -B -m "$pkg.replay" "$dir/control" --control
python -B -m "$pkg.compare" "$dir"
python -B -m "$pkg.model"
tmp=$(mktemp -d)
(cd "$dir" && lean -DwarningAsError=true -o "$tmp/Reuse.olean" Reuse.lean && LEAN_PATH="$tmp" lean -DwarningAsError=true Interleaving.lean)
```

Build four throwaway worktrees alongside the pinned toolchain.
The two diagnostic builds require all eight upload handlers and
the matching driver. Do not deploy them.

```sh
for kind in base pool held pooled
do
    git worktree add --detach "../turnover-$kind" 1f334130
done
for kind in pool pooled
do
    git -C "../turnover-$kind" apply "$PWD/$dir/../pool/pool.patch"
done
git -C ../turnover-held apply "$PWD/$dir/../../retention/live.patch"
git -C ../turnover-pooled apply "$PWD/$dir/hold.patch"
for kind in base pool held pooled
do
    (cd "../turnover-$kind/src/rattle" && bazel build --lockfile_mode=error :soak)
done
base=../turnover-base/src/rattle/bazel-bin/soak
pool=../turnover-pool/src/rattle/bazel-bin/soak
held=../turnover-held/src/rattle/bazel-bin/soak
pooled=../turnover-pooled/src/rattle/bazel-bin/soak
python -B tools/netns.py python -B -m "$pkg.early" "$pool"
python -B tools/netns.py python -B -m bench.soak.rattle.worker_recovery.pool.routes "$pool"
python -B tools/netns.py python -B -m bench.soak.rattle.worker_recovery.resident.checksum "$base" "$pool"
python -B tools/netns.py python -B -m "$pkg.measure" "$base" "$pool" ../turnover-results
python -B tools/netns.py python -B -m "$pkg.measure" "$held" "$pooled" ../turnover-results/held --held
python -B -m "$pkg.replay" ../turnover-results
python -B -m "$pkg.replay" ../turnover-results/held --held
```

A missed limit makes the live command exit with failure. Preserve
both attempts and run the replays separately. Each CSV directory must
be new. A replay pass checks the consistency of the records, including
failures.

The measured builds used [1f334130](https://github.com/davidfowl/wirelab/commit/1f334130).
We audited the Bazel action graph and replayed its native actions on
memory-backed storage. The pinned compiler and cached standard library
built eight shared components, two libraries and four adapters. Each
binary matched the corresponding verdict. The ordinary and pool
hashes match the earlier [two-slot experiment](../pool/). Linux had a
shared four-CPU quota and denied network namespace creation. Timed
processes used temporary loopback ports one at a time.

An initial recording stopped on the second wave because the CSV
writer lost its stream reference. That attempt produced no completed
period. A regression now checks the file after each successive write.
The complete series started over with fresh processes.

## Reproduce the zero-slot control

Use the same ordinary-schedule two-slot executable in both comparisons.
Build the additional adapter by changing only the idle limit after
applying the pool patch. This keeps the borrowing API, 4 MiB allocation
on a miss, lock, checksums and counter queries. There is no barrier.

```sh
git worktree add --detach ../turnover-zero 1f334130
git -C ../turnover-zero apply "$PWD/$dir/../pool/pool.patch"
sed -i 's/BodyPool::new(options.max_body_bytes, 2)/BodyPool::new(options.max_body_bytes, 0)/' ../turnover-zero/src/rattle/checks/soak.rs
(cd ../turnover-zero/src/rattle && bazel build --lockfile_mode=error :soak)
zero=../turnover-zero/src/rattle/bazel-bin/soak
python -B tools/netns.py python -B -m bench.soak.rattle.worker_recovery.resident.checksum "$zero" "$pool"
python -B tools/netns.py python -B -m "$pkg.measure" "$zero" "$pool" ../turnover-results/control --control
python -B -m "$pkg.replay" ../turnover-results/control --control
python -B -m "$pkg.compare" ../turnover-results
```

We reused the compiled pool library and replayed the adapter actions.
The extra executable matched its verdict. The [comparison](compare.py)
checks the two-slot hash across both ungated series and reconstructs
growth verdicts from the unrounded quiet readings. Replay rejects
a nonzero idle count or a single hit in the zero-slot build.
