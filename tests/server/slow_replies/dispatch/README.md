# Where did the five-byte GET wait?

[Issue #291](https://github.com/davidfowl/wirelab/issues/291) · [Earlier misses](../) · [Blood store](https://github.com/davidfowl/wirelab/blob/a1b4e4ad/comparison/boundary/blood/main.blood#L53-L94)

Blood can park a slow response and still delay an unrelated GET. Two
different waits showed up when 20 clients asked for 6 MiB each. A ready
socket waited for a worker. Once that worker started, the application
could wait again while another request copied its body under the store
mutex. Separating the keys removed almost all of the second wait. In
one [traced trial](immediate.jsonl.gz) the first wait alone still took
204 ms out of 211 ms (splitTrace, round 3).

## Why change the timing?

We kept the [original stall test](../../../library/slow_replies.py)
with eight workers, 20 clients, a 4 KiB receive buffer request and a
300 ms pause. Each client pipelines a small GET behind the large one.
We time another connection from just before the small exchange until
its entire response checks out. Only then do we drain and verify all
20 pairs in order (RFC 9112 §9.3.2). Late samples still drain and
fail the capture at the end. The strict limit remains **under one second**.

In 31 of 32 traced trials after the pause, every large copy had already
finished when the new GET started. This schedule exercises waiting
writers well but rarely catches the copy. We added a second schedule
that connects immediately after the burst. Some large sends can then
finish without parking because the readers have resumed by that point.

## What changed?

In a [disposable build](build.py), the last byte of the target selects
one of two maps. Each map still has a mutex and each GET still copies
under the lock. The normal pair, `/large` and `/small`, uses separate
maps. To control for build differences we repeated on **the same split
executable** with `/item1` (shares with `/large`) and `/item2` (separate).
This changes one byte in the small key. The returned bytes stay identical.
The extra branch, map occupancy and key lookup can still affect cost.

Each cell gives an uninstrumented median of eight fresh processes.
CPU includes the burst and the entire drain, in process ticks of 10 ms.
The last column counts rounds with lower latency on separate locks.

| Schedule | CPUs | Shared ms | Separate ms | Server CPU ms, shared → separate | Faster |
|---|---|---:|---:|---:|---:|
| [300 ms pause](first.jsonl.gz) | 0,1 | 0.282 | 0.326 | 835 → 795 | 4/8 |
| [300 ms pause](single.jsonl.gz) | 0 | 0.202 | 0.285 | 230 → 190 | 3/8 |
| [Immediate](immediate.jsonl.gz) | 0,1 | 101.101 | 43.875 | 640 → 710 | 8/8 |
| [Immediate, same executable](keys.jsonl.gz) | 0,1 | 75.426 | 57.668 | 750 → 855 | 6/8 |

The same-executable medians for process PSS after draining were
8,634 and 8,636 KiB. These samples exclude kernel socket memory
and say nothing about peak use. Client and server shared the assigned
CPUs. Scheduling varied. Even the ordinary two-CPU paused series ranged
from 0.24 to 296 ms. There is no worker trace for that outlier.

**All 128 probes met the limit and all 2,560 pipelined pairs checked
out.** On a separate run of all five [original checks](../../../library/slow_replies.py)
both plain builds also passed. The 100-reader crowd left 24 complete
replies on ordinary and 22 on split. This leaves the [historical
failures](../) unexplained. No Rattle rerun here.

## What the clocks mean

The trace records one initial send per first GET, identified by slot
and body size. It writes a line after leaving the handler and send path.
On Linux the Blood host clock, performance samples and client use
monotonic nanoseconds. The client separately records the end of burst,
wake, connection setup and exchange. A late client wake can change
how much work is left. It is outside the timed exchange.

| Immediate schedule | Ready to worker | Enter store lock | Overlap with large copies | Initial send |
|---|---:|---:|---:|---:|
| Ordinary | 37.10 ms | 19.42 ms | 17.22 ms | 0.021 ms |
| Separate | 43.77 ms | <0.001 ms | <0.001 ms | 0.032 ms |
| Same executable, shared | 50.52 ms | 28.26 ms | 21.56 ms | 0.025 ms |
| Same executable, separate | 37.77 ms | <0.001 ms | <0.001 ms | 0.014 ms |

These are separate medians for the **instrumented** binaries. The
instrumentation changes scheduling and layout. In the immediate test
the separate build was faster in five of eight traced pairs, down from
eight of eight plain pairs. The same-executable control won seven of
eight traced pairs.

* Ready starts when the watch selects a guest. Worker starts on entry
  to the visit. The interval includes handoff and time waiting for CPU.
* Lock entry starts before choosing a map and ends just inside the
  mutex. Copy spans surround `push_bytes`, including allocation and
  descheduling. Overlap measures coincident time within that wait.
  It cannot identify why a thread was off CPU.
* Initial send includes delivery and any decision to park. A client
  can check the response before the server records its return. We clip
  the send at client completion and count any remaining client time
  separately. Phase sums use individual trials, never sums of medians.

[Lean](Overlap.lean) proves that the overlap of a wait with any ordered,
disjoint sequence of copies fits inside that wait. It also proves the
send and remaining client time partition the final interval. The
[tests](test_dispatch.py) compare Lean's executable overlap calculation
with Python on all 64 traces. Replay checks the order inside each
mutex, trial order, identities, response sizes and accounting. Reviewer
`dispatch_review` showed that copying a trial and changing its round
passed the original checks. Replay now rejects overlapping trials.
This trusts the clocks, capture, instrumentation and build identities.
It cannot authenticate a rewritten archive or prove a scheduling bound.

**Decision.** Keep the split as a control. It costs more CPU in both
immediate plain comparisons, and unrelated keys can share a lock again.
For [#297](https://github.com/davidfowl/wirelab/issues/297), repeat both
schedules when testing [shared reply ownership](../../../../bench/blood/profile/copy/snapshot/DIRECT.md).
If lock time shrinks, check worker availability separately before
crediting the listener.

## Reproduce

Linux x86-64, Blood 0.0.19, Lean 4.19. Run at the repository root.
The first two commands replay without sockets. Each capture runs 32
processes serially and transfers 3.75 GiB of large response bodies.
Use the same CPUs for all builds in each series. On the recorded host
we also used an outer user namespace with the current UID mapped.

```bash
source env.sh
m=tests.server.slow_replies.dispatch
python -B -m "$m.report"
python -B -m unittest "$m.test_dispatch"

out=$(mktemp -d)
python -B -m "$m.build" "$out/ordinary"
python -B -m "$m.build" "$out/split" --split
python -B -m "$m.build" "$out/trace" --trace
python -B -m "$m.build" "$out/splitTrace" --trace --split
bins=("$out"/{ordinary,split,trace,splitTrace}/comparison/boundary/blood/store)
run_stall() {
    local cpus=$1
    shift
    python tools/netns.py taskset -c "$cpus" python -B -m "$m.capture" "${bins[@]}" "$@"
}
run_stall 0,1 > "$out/first.jsonl"
run_stall 0 > "$out/single.jsonl"
run_stall 0,1 --immediate > "$out/immediate.jsonl"
run_stall 0,1 --keys > "$out/keys.jsonl"
python -B -m "$m.report" "$out"
```

The ordinary executable from the preceding comparison matched a
clean rebuild at [a1b4e4ad](https://github.com/davidfowl/wirelab/tree/a1b4e4ad)
byte for byte. Each binary appears twice in each position per rotation
of the four arms, except in the key control where two arms use each binary.
