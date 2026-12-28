# When should a chunked upload reserve its final buffer?

RFC 9112 §7.1 supplies the decoded body incrementally. A chunk size
does not establish the final length. Use only positive reads of
decoded content for this [#257](https://github.com/davidfowl/wirelab/issues/257)
trial. Preserve the request credit until completion, socket ordering,
checksum, trailers, pipelined successors, worker availability and stop.
A returned credit does not establish a reduction in resident memory.

Compare the previous [guarded fixed stage](../stage_owners/guard/)
with the same binary inputs plus [chunk.patch](chunk.patch). For
the 4 MiB decoded limit only, request 384 KiB after 24 KiB of data
and 4 MiB after 320 KiB. This leaves room for one 64 KiB direct
offer and lets a 300,000-byte body finish on the smaller stage.
The working hypothesis is that removing intermediate growth steps
reduces the active mixed peak. A request ending just after a threshold
may have too much spare capacity. Apply the historical capacity check
separately to both arms, including bodies that finish at either threshold.

Reject either missed limit (first quiet reading plus 10% or startup
plus 64 MiB), excess capacity, failed operation or missed progress
criterion. Keep every miss. Test fixed and chunked rotations with
20 independent GETs, eight 4 MiB uploads, exact sums and successors.
Use the original three cold periods in both orders. Run the original
short mixed, fixed credit pressure and small reuse/reconnect controls
separately. Dispatch delay precedes the client call. Exchange time
includes both ends. A wall-clock cap alone cannot attribute delay.

## Smaller peaks did not buy a safe reservation rule

Reject this patch. In [126 pairs](edges.csv) the guard exceeded the
existing capacity ceiling zero times and the candidate 17 times. At
24,576 decoded bytes, one body went from 32,744 to 393,216 bytes of
capacity against a 49,151 byte ceiling. At 300,000 the new reservation
saved space (524,096 to 393,216). At 327,680 it jumped from 524,260 to
4,194,304. A sender can finish at any of these sizes.

[Lean](Stage.lean) proves the requested reservation fits the decoded
limit, stays within 16 times the decoded prefix and covers the next
64 KiB offer below the second threshold. It also gives the exact
intervals where this request alone exceeds max(8, 2n − 1), inclusive
of 24,576–196,608 and 327,680–2,097,152 bytes. The replay passes every
native final capacity into Lean and checks the same offending rows.
The proof assumes natural number arithmetic. It cannot bound allocator
rounding, simultaneous live buffers or how long pages stay resident.

| Chunked rotation | Peak KiB, guard → chunk | CPU µs/op, guard → chunk | Candidate quiet RSS in KiB | Worst scheduled GET on candidate, delay + exchange in ms |
|---|---:|---:|---|---:|
| [Forward](forward/) | 40,796 → 36,596 | 3,045 → 4,669 | 2,264 → **2,564** → 2,392 | 299.469 + 10.792 |
| [Independent reverse](reverse/) | 43,756 → 36,556 | 2,771 → 2,262 | 2,356 → 2,272 → 2,324 | 56.718 + 4.791 |

The middle reading breaks the first quiet limit even though the final
one fits. Across both rotations, both arms and both orders, all 72 waves
restored credit. The 2,592 replies included 1,440 independent GETs.
All fixed rotations passed. Neither the CPU direction nor the quiet
result repeated. Client delay includes time before issuing the call.

In the [short mixed runs](short/) peak RSS went from 73,364 to 68,524
KiB and from 84,292 to 86,936 KiB. Both candidate peaks exceeded their
plans and quiet growth reached 129.6% and 168.3%. CPU per success fell
from 296.0 to 275.8 and from 306.7 to 277.3 µs while p99 went from
19.52 to 14.70 and 24.35 to 16.75 ms. Completed work differed.
All four short fixed runs missed growth, including the unchanged
path. All eight small controls passed. Keep the longer failures open.

No credit or scheduling rule changed. The existing parked-worker and
idle-return TLC checks still exercise two completion orders and the
missing refund, duplicate grant, timeout and skip counterexamples.
Vigil checks the abstract credit rule at its configured budget. Native
waves check the actual 32 MiB case. These checks cannot establish RSS
recovery or a general latency guarantee.

## Reproduce

From the repository root with the pinned tools, replay offline.
Both capacity commands, forward and short return 1 for the retained
misses. Reverse and the standalone controls return 0.

```bash
source env.sh
s=bench/soak/rattle/worker_recovery
t=$s/chunk_stage
m=bench.soak.rattle.worker_recovery
python -B -m unittest "$m.chunk_stage.test_edges" "$m.chunk_stage.test_trial"
python -B -m "$m.chunk_stage.edges" "$t/edges.csv"
python -B -m "$m.chunk_stage.trial" "$t/edges.csv" --capacities
python -B -m "$m.chunk_stage.trial" "$t/forward"
python -B -m "$m.chunk_stage.trial" "$t/reverse" --reverse
python -B -m "$m.chunk_stage.trial" "$t/short" --short
python -B -m "$m.stage_owners.guard.control" "$t/controls" --digest c60f83eba4d0aa48b4150ddcd8727a370f2728d2d0aa5ce71572b4b335f1ced5
```

For fresh binaries use the [guard recipe](../stage_owners/#reproduce)
with four separate 5d56c669 archives and Rattle 3237c149. Apply
`buffer_trial/fixed.patch` then `stage_owners/guard/room.patch` to all
four. Apply `chunk_stage/chunk.patch` only to chunk and chunk_sizes.
Append `last_growth/capacity.patch` only to guard_sizes and chunk_sizes.
Build :soak with the lockfile in error mode and compare each binary
with its verdict before copying both under the arm name in "$out".
For this capture memory_direction reused unchanged inputs of the audited
Bazel graph. All four publications matched their verdicts.

Use fresh destinations. Pass `--builds "$out"` to each rotation and
short capture, `--builds "$out/guard_sizes" "$out/chunk_sizes"` to
edges, and `--build "$out/chunk"` to control. Run serially with
`taskset -c 1-3 python tools/netns.py` before each Python command.
This host denied namespaces so we serialized access with a host lock.
independent_wave repeated the rotation in reverse from an independent
archive using the same binaries. These bounded checks leave sustained
runs to CI.
